//! SPA's keys (ADR-0062): the rules every key must pass, and the global keys (Summon and
//! Stop everything) that Windows delivers to SPA from any app.
//!
//! - `check` is the full rule set for every action, global and in-app. The Settings recorder
//!   calls it through `shortcut_check`; the core checks only the structure (`companion.py`).
//! - A global key is changed in two steps: `stage` registers the new key while the old one stays
//!   live, and `commit` switches to it and releases the old one (`abort` drops the staged key).
//!   So a failed change never leaves an action without its old key, and Stop everything is never
//!   released without a live replacement.
//! - The stop key is cached in `shortcuts.json` in SPA's data folder, so it works at startup
//!   before the core runs. A key found by the startup fallback is for this session only.
//!
//! Every command here is synchronous: Tauri runs them on the main thread, where the hotkey
//! handler runs too, so a register call never waits on a handler holding the state lock.

use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::str::FromStr;
use std::sync::{Mutex, MutexGuard};
use tauri::plugin::TauriPlugin;
use tauri::{AppHandle, Emitter, Manager, Runtime, Window, WindowEvent};
use tauri_plugin_global_shortcut::{
    GlobalShortcutExt, Shortcut, ShortcutEvent, ShortcutState as KeyState,
};

use crate::core_process::stop_agent;

/// One SPA action with a key (the core's `companion.shortcuts`, minus `send_with`, which is a
/// choice rather than a key).
struct Spec {
    id: &'static str,
    label: &'static str,
    default: &'static str,
    global: bool,
}

const SPECS: [Spec; 5] = [
    Spec {
        id: "summon",
        label: "Summon SPA",
        default: "Ctrl+Alt+Space",
        global: true,
    },
    Spec {
        id: "stop_all",
        label: "Stop everything",
        default: "Ctrl+Alt+Shift+K",
        global: true,
    },
    Spec {
        id: "search_settings",
        label: "Search settings",
        default: "Ctrl+K",
        global: false,
    },
    Spec {
        id: "close_panel",
        label: "Close a panel or menu",
        default: "Esc",
        global: false,
    },
    Spec {
        id: "complete_command",
        label: "Complete a / command",
        default: "Tab",
        global: false,
    },
];

fn spec(id: &str) -> Option<&'static Spec> {
    SPECS.iter().find(|s| s.id == id)
}

/// The actions Windows delivers to SPA from any app.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub(crate) enum Action {
    Summon,
    StopAll,
}

impl Action {
    /// Stop everything first: it wins every tie.
    const ALL: [Action; 2] = [Action::StopAll, Action::Summon];

    fn id(self) -> &'static str {
        match self {
            Action::Summon => "summon",
            Action::StopAll => "stop_all",
        }
    }

    fn from_id(id: &str) -> Option<Action> {
        Action::ALL.into_iter().find(|a| a.id() == id)
    }

    fn spec(self) -> &'static Spec {
        spec(self.id()).expect("every global action has a spec")
    }
}

// ---------------------------------------------------------------------------------------------
// The key grammar and the rules (spec §4.3 and §4.5)
// ---------------------------------------------------------------------------------------------

/// Named keys in the stored form (letters, digits and F1–F24 are handled apart).
const NAMED_KEYS: [&str; 26] = [
    "Space",
    "Enter",
    "Esc",
    "Tab",
    "Backspace",
    "Delete",
    "Insert",
    "Home",
    "End",
    "PageUp",
    "PageDown",
    "Up",
    "Down",
    "Left",
    "Right",
    "Backquote",
    "Minus",
    "Equal",
    "BracketLeft",
    "BracketRight",
    "Backslash",
    "Semicolon",
    "Quote",
    "Comma",
    "Period",
    "Slash",
];

/// Other spellings of the same keys (`KeyboardEvent.code` names and common words).
const KEY_ALIASES: [(&str, &str); 7] = [
    ("escape", "Esc"),
    ("arrowup", "Up"),
    ("arrowdown", "Down"),
    ("arrowleft", "Left"),
    ("arrowright", "Right"),
    ("del", "Delete"),
    ("return", "Enter"),
];

const WIN_NAMES: [&str; 8] = [
    "win", "windows", "super", "meta", "cmd", "command", "os", "metaleft",
];

/// Combos Windows keeps for itself (R2), with what they do there.
const RESERVED: [(&str, &str); 7] = [
    ("Alt+Tab", "switch windows"),
    ("Alt+Esc", "switch windows"),
    ("Alt+F4", "close a window"),
    ("Alt+Space", "open a window's menu"),
    ("Ctrl+Esc", "open Start"),
    ("Ctrl+Shift+Esc", "open Task Manager"),
    ("Ctrl+Alt+Delete", "open the security screen"),
];

/// Text-editing keys an in-app action may not take (R7).
const EDITING: [(&str, &str); 8] = [
    ("Ctrl+C", "copies"),
    ("Ctrl+V", "pastes"),
    ("Ctrl+X", "cuts"),
    ("Ctrl+Z", "undoes"),
    ("Ctrl+Y", "redoes"),
    ("Ctrl+A", "selects everything"),
    ("Ctrl+Backspace", "deletes a word"),
    ("Ctrl+Delete", "deletes a word"),
];

#[derive(Clone, Debug, Default, PartialEq, Eq)]
struct Combo {
    ctrl: bool,
    alt: bool,
    shift: bool,
    key: String,
}

impl Combo {
    fn modifiers(&self) -> usize {
        usize::from(self.ctrl) + usize::from(self.alt) + usize::from(self.shift)
    }

    fn is_f_key(&self) -> bool {
        f_key_number(&self.key).is_some()
    }

    fn stored(&self) -> String {
        let mut parts: Vec<&str> = Vec::with_capacity(4);
        if self.ctrl {
            parts.push("Ctrl");
        }
        if self.alt {
            parts.push("Alt");
        }
        if self.shift {
            parts.push("Shift");
        }
        parts.push(&self.key);
        parts.join("+")
    }

    fn with_modifiers(&self, ctrl: bool, alt: bool, shift: bool) -> Combo {
        Combo {
            ctrl,
            alt,
            shift,
            key: self.key.clone(),
        }
    }

    fn with_key(&self, key: &str) -> Combo {
        Combo {
            key: key.to_string(),
            ..self.clone()
        }
    }
}

fn f_key_number(name: &str) -> Option<u8> {
    let digits = name.strip_prefix('F').or_else(|| name.strip_prefix('f'))?;
    let n: u8 = digits.parse().ok()?;
    ((1..=24).contains(&n) && !digits.starts_with('0')).then_some(n)
}

/// The stored name of one key, or `None` when it can't be used in a shortcut.
fn key_name(raw: &str) -> Option<String> {
    let lower = raw.to_ascii_lowercase();
    if raw.len() == 1 && raw.is_ascii() {
        let c = raw.chars().next()?;
        return c
            .is_ascii_alphanumeric()
            .then(|| c.to_ascii_uppercase().to_string());
    }
    if let Some(rest) = lower.strip_prefix("key") {
        if rest.len() == 1 && rest.chars().all(|c| c.is_ascii_alphabetic()) {
            return Some(rest.to_ascii_uppercase());
        }
    }
    if let Some(rest) = lower.strip_prefix("digit") {
        if rest.len() == 1 && rest.chars().all(|c| c.is_ascii_digit()) {
            return Some(rest.to_string());
        }
    }
    if let Some(n) = f_key_number(raw) {
        return Some(format!("F{n}"));
    }
    if let Some((_, name)) = KEY_ALIASES.iter().find(|(alias, _)| *alias == lower) {
        return Some((*name).to_string());
    }
    NAMED_KEYS
        .iter()
        .find(|k| k.eq_ignore_ascii_case(raw))
        .map(|k| (*k).to_string())
}

/// Why a combo is refused. The numbers match the spec's table (R8 runs in the Settings page,
/// because only the key press knows the keyboard layout).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Rule {
    /// R1: the Windows key.
    WinKey,
    /// R2: a combo Windows keeps for itself, with what it does there.
    Reserved(&'static str),
    /// R3: an in-app key on its own.
    KeyAlone,
    /// R4: Shift with one key.
    ShiftAlone,
    /// R5: a global key with fewer than two modifiers.
    TooFewModifiers,
    /// R6: F12 in a global key.
    F12,
    /// R7: a text-editing key, with what it does in text boxes.
    Editing(&'static str),
    /// R9: a key that can't be used.
    BadKey,
    /// R10: Stop everything without keys.
    StopNeedsKeys,
    /// Not one of SPA's actions.
    UnknownAction,
}

impl Rule {
    fn id(self) -> &'static str {
        match self {
            Rule::WinKey => "R1",
            Rule::Reserved(_) => "R2",
            Rule::KeyAlone => "R3",
            Rule::ShiftAlone => "R4",
            Rule::TooFewModifiers => "R5",
            Rule::F12 => "R6",
            Rule::Editing(_) => "R7",
            Rule::BadKey => "R9",
            Rule::StopNeedsKeys => "R10",
            Rule::UnknownAction => "unknown_action",
        }
    }

    /// The words shown under the row (spec §8). `keys` is the refused combo, `current` the
    /// action's key now.
    fn message(self, keys: &str, current: &str) -> String {
        match self {
            Rule::WinKey => {
                "Windows keeps Windows-key shortcuts for itself. Use Ctrl, Alt and Shift instead."
                    .into()
            }
            Rule::Reserved(purpose) => {
                format!("Windows uses {keys} to {purpose}. Pick different keys.")
            }
            Rule::KeyAlone => "Add Ctrl or Alt. A key on its own is needed for typing.".into(),
            Rule::ShiftAlone => {
                "Shift with a key types a capital or a symbol. Add Ctrl or Alt.".into()
            }
            Rule::TooFewModifiers => "Keys that work in every app need two of Ctrl, Alt and \
                 Shift, so they don't take keys other apps use."
                .into(),
            Rule::F12 => {
                "Windows doesn't let apps use F12 everywhere. Pick a different key.".into()
            }
            Rule::Editing(purpose) => {
                format!("{keys} already {purpose} in text boxes. Pick different keys.")
            }
            Rule::BadKey => {
                "That key can't be used in a shortcut. Pick a letter, number, F-key or Space."
                    .into()
            }
            Rule::StopNeedsKeys => format!(
                "Stop everything always needs keys. Press new keys, or Esc to keep {current}."
            ),
            Rule::UnknownAction => "That isn't one of SPA's actions.".into(),
        }
    }
}

fn parse(raw: &str) -> Result<Combo, Rule> {
    let parts: Vec<&str> = raw.split('+').map(str::trim).collect();
    let Some((key_raw, modifiers)) = parts.split_last() else {
        return Err(Rule::BadKey);
    };
    let mut combo = Combo::default();
    let mut win = false;
    let mut bad = false;
    for m in modifiers {
        let flag = match m.to_ascii_lowercase().as_str() {
            "ctrl" | "control" => &mut combo.ctrl,
            "alt" => &mut combo.alt,
            "shift" => &mut combo.shift,
            other if WIN_NAMES.contains(&other) => {
                win = true;
                continue;
            }
            _ => {
                bad = true;
                continue;
            }
        };
        if *flag {
            bad = true; // the same modifier twice
        }
        *flag = true;
    }
    let lower_key = key_raw.to_ascii_lowercase();
    if win || WIN_NAMES.contains(&lower_key.as_str()) || lower_key == "metaright" {
        return Err(Rule::WinKey);
    }
    if bad {
        return Err(Rule::BadKey);
    }
    combo.key = key_name(key_raw).ok_or(Rule::BadKey)?;
    Ok(combo)
}

/// The full rule set (R1–R7, R9, R10) for one action. Returns the combo in the stored form;
/// `""` (not set) is allowed for every action but Stop everything.
pub(crate) fn check(action: &str, raw: &str) -> Result<String, Rule> {
    let spec = spec(action).ok_or(Rule::UnknownAction)?;
    let raw = raw.trim();
    if raw.is_empty() {
        return if action == "stop_all" {
            Err(Rule::StopNeedsKeys)
        } else {
            Ok(String::new())
        };
    }
    let combo = parse(raw)?;
    let stored = combo.stored();
    if stored == spec.default {
        return Ok(stored); // an action's own default always passes (how Esc and Tab exist)
    }
    if let Some((_, purpose)) = RESERVED.iter().find(|(keys, _)| *keys == stored) {
        return Err(Rule::Reserved(purpose));
    }
    if spec.global && combo.key == "F12" {
        return Err(Rule::F12);
    }
    if combo.shift && !combo.ctrl && !combo.alt && !combo.is_f_key() {
        return Err(Rule::ShiftAlone);
    }
    if spec.global && combo.modifiers() < 2 {
        return Err(Rule::TooFewModifiers);
    }
    if !spec.global && combo.modifiers() == 0 && !combo.is_f_key() {
        return Err(Rule::KeyAlone);
    }
    if !spec.global {
        if let Some((_, purpose)) = EDITING.iter().find(|(keys, _)| *keys == stored) {
            return Err(Rule::Editing(purpose));
        }
    }
    Ok(stored)
}

// ---------------------------------------------------------------------------------------------
// Errors and status, as the web view sees them
// ---------------------------------------------------------------------------------------------

/// Why a key couldn't be checked or registered. The library's own error text is never shown.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub(crate) struct ShortcutError {
    /// `taken` (another app holds it), `refused` (another Windows error), `invalid` (a rule
    /// failed) or `in_use_by_spa` (another SPA action has it).
    pub(crate) code: &'static str,
    pub(crate) combo: String,
    /// For `invalid`: the rule (`R1` … `R10`) and the words to show under the row.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) rule: Option<&'static str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) message: Option<String>,
}

impl ShortcutError {
    fn new(code: &'static str, combo: &str) -> Self {
        ShortcutError {
            code,
            combo: combo.to_string(),
            rule: None,
            message: None,
        }
    }

    fn invalid(combo: &str, rule: Rule, current: &str) -> Self {
        ShortcutError {
            code: "invalid",
            combo: combo.to_string(),
            rule: Some(rule.id()),
            message: Some(rule.message(combo, current)),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum State {
    Working,
    NotWorking,
    Temporary,
    None,
    NotSet,
}

impl State {
    fn id(self) -> &'static str {
        match self {
            State::Working => "working",
            State::NotWorking => "not_working",
            State::Temporary => "temporary",
            State::None => "none",
            State::NotSet => "not_set",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Status {
    state: State,
    /// The live key (`working`, `temporary`), or the key that failed (`not_working`, `none`).
    combo: String,
    code: Option<&'static str>,
    /// For `temporary`: the user's saved key that another app holds.
    saved: Option<String>,
}

impl Status {
    fn working(combo: &str) -> Self {
        Status {
            state: State::Working,
            combo: combo.to_string(),
            code: None,
            saved: None,
        }
    }

    fn not_set() -> Self {
        Status {
            state: State::NotSet,
            combo: String::new(),
            code: None,
            saved: None,
        }
    }
}

/// One action's key state, sent in `shortcut-status` and returned by `shortcut_status`.
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub(crate) struct StatusEntry {
    pub(crate) action: &'static str,
    pub(crate) combo: String,
    /// `working`, `not_working`, `temporary`, `none` or `not_set`.
    pub(crate) state: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) code: Option<&'static str>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) saved: Option<String>,
}

// ---------------------------------------------------------------------------------------------
// The engine: which keys are live, staged and held, independent of Tauri (tested with fakes)
// ---------------------------------------------------------------------------------------------

/// Registering keys with the OS. Errors are the `ShortcutError` codes `taken` or `refused`.
pub(crate) trait Registrar {
    fn register(&mut self, combo: &str) -> Result<(), &'static str>;
    fn unregister(&mut self, combo: &str);
}

pub(crate) struct Inner {
    /// The keys that act now.
    live: HashMap<Action, String>,
    /// Keys registered but not yet acting (`None` stages "not set").
    staged: HashMap<Action, Option<String>>,
    status: HashMap<Action, Status>,
    /// Settings is recording a key: presses are reported to it instead of acting.
    pub(crate) recording: bool,
    /// Every key SPA holds with the OS right now (live, staged or briefly probed).
    held: HashSet<String>,
}

impl Default for Inner {
    fn default() -> Self {
        let mut status = HashMap::new();
        status.insert(Action::Summon, Status::not_set());
        status.insert(
            Action::StopAll,
            Status {
                state: State::None,
                combo: Action::StopAll.spec().default.to_string(),
                code: None,
                saved: None,
            },
        );
        Inner {
            live: HashMap::new(),
            staged: HashMap::new(),
            status,
            recording: false,
            held: HashSet::new(),
        }
    }
}

impl Inner {
    fn current(&self, action: Action) -> String {
        self.live.get(&action).cloned().unwrap_or_default()
    }

    /// The live key of Stop everything, for the tray label.
    pub(crate) fn stop_key(&self) -> Option<String> {
        self.live.get(&Action::StopAll).cloned()
    }

    pub(crate) fn stop_has_no_key(&self) -> bool {
        self.status
            .get(&Action::StopAll)
            .is_some_and(|s| s.state == State::None)
    }

    /// Whether another action has `combo`, live or staged.
    fn claimed_by_other(&self, action: Action, combo: &str) -> bool {
        Action::ALL.into_iter().filter(|a| *a != action).any(|a| {
            self.live.get(&a).is_some_and(|k| k == combo)
                || self
                    .staged
                    .get(&a)
                    .is_some_and(|k| k.as_deref() == Some(combo))
        })
    }

    /// Every key an SPA action has, live or staged.
    fn bindings(&self) -> HashSet<String> {
        let mut keys: HashSet<String> = self.live.values().cloned().collect();
        keys.extend(self.staged.values().flatten().cloned());
        keys
    }

    fn hold(&mut self, reg: &mut impl Registrar, combo: &str) -> Result<(), ShortcutError> {
        if !self.held.contains(combo) {
            reg.register(combo)
                .map_err(|code| ShortcutError::new(code, combo))?;
            self.held.insert(combo.to_string());
        }
        Ok(())
    }

    /// Release every held key that no action has, live or staged.
    fn release_unused(&mut self, reg: &mut impl Registrar) {
        let keep = self.bindings();
        let mut unused: Vec<String> = self.held.difference(&keep).cloned().collect();
        unused.sort();
        for combo in unused {
            reg.unregister(&combo);
            self.held.remove(&combo);
        }
    }

    /// The checked form of `combo` for a global action, or the error to show.
    fn checked(
        &self,
        action: Action,
        combo: Option<&str>,
    ) -> Result<Option<String>, ShortcutError> {
        let raw = combo.map(str::trim).unwrap_or("");
        match check(action.id(), raw) {
            Ok(k) if k.is_empty() => Ok(None),
            Ok(k) => Ok(Some(k)),
            Err(rule) => Err(ShortcutError::invalid(raw, rule, &self.current(action))),
        }
    }

    /// Register `combo` for `action` while its old key stays live (`None` stages "not set",
    /// refused for Stop everything).
    pub(crate) fn stage(
        &mut self,
        reg: &mut impl Registrar,
        action: Action,
        combo: Option<&str>,
    ) -> Result<(), ShortcutError> {
        let key = self.checked(action, combo)?;
        if let Some(k) = &key {
            if self.claimed_by_other(action, k) {
                return Err(ShortcutError::new("in_use_by_spa", k));
            }
            self.hold(reg, k)?;
        }
        self.staged.insert(action, key);
        self.release_unused(reg);
        Ok(())
    }

    /// Stage several actions at once (Reset all, or moving a key between actions). Keys SPA
    /// already holds are re-mapped without registering them again.
    pub(crate) fn stage_all(
        &mut self,
        reg: &mut impl Registrar,
        wanted: &[(Action, Option<String>)],
    ) -> Vec<(Action, Result<(), ShortcutError>)> {
        let mut targets: Vec<(Action, Result<Option<String>, ShortcutError>)> = wanted
            .iter()
            .map(|(a, c)| (*a, self.checked(*a, c.as_deref())))
            .collect();
        // What every action would have afterwards, to catch two actions on one key.
        let mut after: HashMap<Action, Option<String>> = Action::ALL
            .into_iter()
            .map(|a| (a, self.live.get(&a).cloned()))
            .collect();
        for (a, t) in &targets {
            if let Ok(k) = t {
                after.insert(*a, k.clone());
            }
        }
        for (a, t) in targets.iter_mut() {
            if let Ok(Some(k)) = t {
                let clash = after
                    .iter()
                    .any(|(b, v)| b != a && v.as_deref() == Some(k.as_str()));
                if clash {
                    *t = Err(ShortcutError::new("in_use_by_spa", k));
                }
            }
        }
        let results = targets
            .into_iter()
            .map(|(a, t)| {
                let outcome = t.and_then(|key| {
                    if let Some(k) = &key {
                        self.hold(reg, k)?;
                    }
                    self.staged.insert(a, key);
                    Ok(())
                });
                (a, outcome)
            })
            .collect();
        self.release_unused(reg);
        results
    }

    /// Switch the given actions to their staged keys, then release the keys nothing uses.
    /// An action whose staged key another live action would keep is left staged (and then
    /// aborted), so two actions never share a key. Returns Stop everything's new key, when it
    /// changed, for the cache file.
    pub(crate) fn commit(
        &mut self,
        reg: &mut impl Registrar,
        actions: &[Action],
    ) -> Option<String> {
        let ready: Vec<Action> = actions
            .iter()
            .copied()
            .filter(|a| self.staged.contains_key(a))
            .collect();
        let mut after: HashMap<Action, Option<String>> = Action::ALL
            .into_iter()
            .map(|a| (a, self.live.get(&a).cloned()))
            .collect();
        for a in &ready {
            after.insert(*a, self.staged[a].clone());
        }
        let mut stop_key = None;
        for a in ready {
            let Some(key) = self.staged.remove(&a) else {
                continue;
            };
            if let Some(k) = &key {
                let clash = after
                    .iter()
                    .any(|(b, v)| *b != a && v.as_deref() == Some(k.as_str()));
                if clash {
                    continue; // dropped: released below if nothing else has it
                }
            }
            match key {
                Some(k) => {
                    self.status.insert(a, Status::working(&k));
                    if a == Action::StopAll {
                        stop_key = Some(k.clone());
                    }
                    self.live.insert(a, k);
                }
                None => {
                    self.status.insert(a, Status::not_set());
                    self.live.remove(&a);
                }
            }
        }
        self.release_unused(reg);
        stop_key
    }

    /// Drop the staged keys of the given actions; their live keys stay.
    pub(crate) fn abort(&mut self, reg: &mut impl Registrar, actions: &[Action]) {
        for a in actions {
            self.staged.remove(a);
        }
        self.release_unused(reg);
    }

    /// Up to three keys for `action` that are free on this PC (spec §4.6). Each candidate is
    /// registered and released at once; SPA's own keys are never touched.
    pub(crate) fn probe(
        &mut self,
        reg: &mut impl Registrar,
        action: Action,
        combo: &str,
        also_taken: &[String],
    ) -> Vec<String> {
        let spec = action.spec();
        let base = parse(combo)
            .ok()
            .filter(|c| !c.key.is_empty())
            .or_else(|| parse(spec.default).ok())
            .unwrap_or_default();
        let label_letter = spec
            .label
            .chars()
            .next()
            .map(|c| c.to_ascii_uppercase().to_string())
            .unwrap_or_default();
        let mut candidates: Vec<Combo> = [
            (true, false, true),
            (false, true, true),
            (true, true, false),
            (true, true, true),
        ]
        .into_iter()
        .map(|(c, a, s)| base.with_modifiers(c, a, s))
        .collect();
        for key in [
            "J",
            "Semicolon",
            label_letter.as_str(),
            "F6",
            "F7",
            "F8",
            "F9",
        ] {
            candidates.push(base.with_key(key));
        }

        let mut skip = self.bindings();
        skip.extend(self.held.iter().cloned());
        skip.extend(
            also_taken
                .iter()
                .filter_map(|k| parse(k).ok())
                .map(|c| c.stored()),
        );
        if let Ok(c) = parse(combo) {
            skip.insert(c.stored());
        }
        skip.insert(self.current(action));

        let mut found = Vec::new();
        for candidate in candidates {
            let Ok(key) = check(action.id(), &candidate.stored()) else {
                continue;
            };
            if key.is_empty() || skip.contains(&key) {
                continue;
            }
            skip.insert(key.clone());
            if reg.register(&key).is_ok() {
                reg.unregister(&key);
                found.push(key);
                if found.len() == 3 {
                    break;
                }
            }
        }
        found
    }

    /// Startup (spec §4.8 point 3): make Stop everything live before the core runs, trying the
    /// cached key, then the default, then the first free key the probe finds. A fallback is for
    /// this session only.
    pub(crate) fn start(&mut self, reg: &mut impl Registrar, cached: Option<&str>) {
        let default = Action::StopAll.spec().default;
        let saved = cached
            .and_then(|c| check("stop_all", c).ok())
            .filter(|k| !k.is_empty())
            .unwrap_or_else(|| default.to_string());
        let mut first_code = None;
        let mut tries = vec![saved.clone()];
        if saved != default {
            tries.push(default.to_string());
        }
        for key in &tries {
            match self.hold(reg, key) {
                Ok(()) => {
                    self.set_stop_live(key, &saved, first_code);
                    return;
                }
                Err(e) => {
                    first_code.get_or_insert(e.code);
                }
            }
        }
        for key in self.probe(reg, Action::StopAll, default, &[]) {
            if self.hold(reg, &key).is_ok() {
                self.set_stop_live(&key, &saved, first_code);
                return;
            }
        }
        self.status.insert(
            Action::StopAll,
            Status {
                state: State::None,
                combo: saved,
                code: first_code,
                saved: None,
            },
        );
    }

    fn set_stop_live(&mut self, key: &str, saved: &str, code: Option<&'static str>) {
        self.live.insert(Action::StopAll, key.to_string());
        let status = if key == saved {
            Status::working(key)
        } else {
            Status {
                state: State::Temporary,
                combo: key.to_string(),
                code,
                saved: Some(saved.to_string()),
            }
        };
        self.status.insert(Action::StopAll, status);
    }

    /// Reconcile with the keys the core saved (spec §4.8 point 4). The core's value wins; a
    /// saved stop key that fails keeps the working startup key live, as `temporary`. Returns
    /// Stop everything's key for the cache file when the saved one is live.
    pub(crate) fn apply_saved(
        &mut self,
        reg: &mut impl Registrar,
        saved: &[(Action, Option<String>)],
    ) -> Option<String> {
        let mut stop_key = None;
        for action in Action::ALL {
            let Some((_, value)) = saved.iter().find(|(a, _)| *a == action) else {
                continue;
            };
            let key = match self.checked(action, value.as_deref()) {
                Ok(k) => k,
                Err(e) => {
                    if action == Action::Summon {
                        self.status.insert(action, not_working(&e));
                    }
                    continue; // a bad saved stop key keeps the current one
                }
            };
            if key.is_some() && key == self.live.get(&action).cloned() {
                let k = key.unwrap_or_default();
                self.status.insert(action, Status::working(&k));
                if action == Action::StopAll {
                    stop_key = Some(k);
                }
                continue;
            }
            match self.stage(reg, action, key.as_deref()) {
                Ok(()) => {
                    if let Some(k) = self.commit(reg, &[action]) {
                        stop_key = Some(k);
                    }
                }
                Err(e) if action == Action::StopAll => {
                    let status = match self.live.get(&action) {
                        Some(live) => Status {
                            state: State::Temporary,
                            combo: live.clone(),
                            code: Some(e.code),
                            saved: Some(e.combo.clone()),
                        },
                        None => Status {
                            state: State::None,
                            combo: e.combo.clone(),
                            code: Some(e.code),
                            saved: None,
                        },
                    };
                    self.status.insert(action, status);
                }
                Err(e) => {
                    self.status.insert(action, not_working(&e));
                }
            }
        }
        stop_key
    }

    pub(crate) fn statuses(&self) -> Vec<StatusEntry> {
        [Action::Summon, Action::StopAll]
            .into_iter()
            .map(|a| {
                let s = self.status.get(&a).cloned().unwrap_or_else(Status::not_set);
                StatusEntry {
                    action: a.id(),
                    combo: s.combo,
                    state: s.state.id(),
                    code: s.code,
                    saved: s.saved,
                }
            })
            .collect()
    }

    /// The live action a pressed key belongs to, with its key. Staged and probed keys have
    /// none, so they never act.
    fn pressed(&self, shortcut: &Shortcut) -> Option<(Action, String)> {
        self.live.iter().find_map(|(a, k)| {
            Shortcut::from_str(k)
                .ok()
                .filter(|s| s == shortcut)
                .map(|_| (*a, k.clone()))
        })
    }
}

fn not_working(e: &ShortcutError) -> Status {
    Status {
        state: State::NotWorking,
        combo: e.combo.clone(),
        code: Some(e.code),
        saved: None,
    }
}

// ---------------------------------------------------------------------------------------------
// The cache file for the stop key
// ---------------------------------------------------------------------------------------------

#[derive(Serialize, Deserialize)]
struct Cache {
    stop_all: String,
}

pub(crate) fn cache_path() -> PathBuf {
    crate::core_process::data_dir().join("shortcuts.json")
}

pub(crate) fn read_cache(path: &Path) -> Option<String> {
    let text = std::fs::read_to_string(path).ok()?;
    serde_json::from_str::<Cache>(&text)
        .ok()
        .map(|c| c.stop_all)
}

/// Written atomically: to a `.tmp` file first, then renamed over the old one.
pub(crate) fn write_cache(path: &Path, stop_all: &str) -> std::io::Result<()> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let tmp = path.with_extension("json.tmp");
    let text = serde_json::to_string(&Cache {
        stop_all: stop_all.to_string(),
    })
    .map_err(std::io::Error::other)?;
    std::fs::write(&tmp, text)?;
    std::fs::rename(&tmp, path)
}

// ---------------------------------------------------------------------------------------------
// Tauri glue
// ---------------------------------------------------------------------------------------------

/// Managed state: SPA's global keys. Replaces the fixed kill-switch constant and the Summon key
/// that `SummonState` used to hold.
#[derive(Default)]
pub(crate) struct ShortcutState(pub(crate) Mutex<Inner>);

impl ShortcutState {
    /// Never refuses: a panic elsewhere must not cost the user the stop key.
    pub(crate) fn lock(&self) -> MutexGuard<'_, Inner> {
        self.0.lock().unwrap_or_else(|e| e.into_inner())
    }
}

/// Registering with the real OS through the global-shortcut plugin.
pub(crate) struct OsKeys<'a, R: Runtime>(pub(crate) &'a AppHandle<R>);

impl<R: Runtime> Registrar for OsKeys<'_, R> {
    fn register(&mut self, combo: &str) -> Result<(), &'static str> {
        let shortcut = Shortcut::from_str(combo).map_err(|_| "invalid")?;
        self.0
            .global_shortcut()
            .register(shortcut)
            .map_err(|e| classify(&e.to_string()))
    }

    fn unregister(&mut self, combo: &str) {
        if let Ok(shortcut) = Shortcut::from_str(combo) {
            let _ = self.0.global_shortcut().unregister(shortcut);
        }
    }
}

/// Windows error 1409 (`ERROR_HOTKEY_ALREADY_REGISTERED`) means another app holds the key.
fn classify(error: &str) -> &'static str {
    let lower = error.to_ascii_lowercase();
    if lower.contains("already registered") || lower.contains("1409") {
        "taken"
    } else {
        "refused"
    }
}

#[derive(Clone, Serialize)]
struct Pressed {
    action: &'static str,
    combo: String,
}

/// The global-shortcut plugin. Keys not in the live map (staged or probed) are ignored.
pub(crate) fn plugin<R: Runtime>() -> TauriPlugin<R> {
    tauri_plugin_global_shortcut::Builder::new()
        .with_handler(on_press)
        .build()
}

fn on_press<R: Runtime>(app: &AppHandle<R>, shortcut: &Shortcut, event: ShortcutEvent) {
    if event.state() != KeyState::Pressed {
        return;
    }
    let Some(state) = app.try_state::<ShortcutState>() else {
        return;
    };
    let (found, recording) = {
        let inner = state.lock();
        (inner.pressed(shortcut), inner.recording)
    };
    let Some((action, combo)) = found else {
        return;
    };
    if recording {
        // Settings is recording a key: show it that the press is taken by an SPA action.
        let _ = app.emit_to(
            "settings",
            "shortcut-pressed",
            Pressed {
                action: action.id(),
                combo,
            },
        );
    }
    match action {
        // Stop everything always stops, even while a key is being recorded (ADR-0012 §6).
        Action::StopAll => {
            if !stop_agent(app) {
                let _ = app.emit("kill-switch", ());
            }
        }
        Action::Summon if !recording => crate::summon::on_summon(app),
        Action::Summon => {}
    }
}

/// Clears the recording flag when the Settings window closes.
pub(crate) fn on_window_event(window: &Window, event: &WindowEvent) {
    if window.label() == "settings"
        && matches!(
            event,
            WindowEvent::CloseRequested { .. } | WindowEvent::Destroyed
        )
    {
        if let Some(state) = window.try_state::<ShortcutState>() {
            state.lock().recording = false;
        }
    }
}

/// Startup: make the stop key live before the tray is built.
pub(crate) fn start(app: &AppHandle) {
    let cached = read_cache(&cache_path());
    let state = app.state::<ShortcutState>();
    let mut inner = state.lock();
    inner.start(&mut OsKeys(app), cached.as_deref());
}

fn global(action: &str) -> Result<Action, ShortcutError> {
    Action::from_id(action).ok_or_else(|| ShortcutError {
        code: "invalid",
        combo: String::new(),
        rule: Some(Rule::UnknownAction.id()),
        message: Some(Rule::UnknownAction.message("", "")),
    })
}

fn actions(ids: &[String]) -> Vec<Action> {
    ids.iter().filter_map(|id| Action::from_id(id)).collect()
}

fn wanted(map: HashMap<String, Option<String>>) -> Vec<(Action, Option<String>)> {
    Action::ALL
        .into_iter()
        .filter_map(|a| map.get(a.id()).map(|v| (a, v.clone())))
        .collect()
}

/// After the stop key changed: the cache file, the tray label and the status event.
fn changed(app: &AppHandle, stop_key: Option<String>) {
    if let Some(k) = stop_key {
        if let Err(e) = write_cache(&cache_path(), &k) {
            eprintln!("SPA could not save the stop key: {e}");
        }
    }
    let statuses = {
        let state = app.state::<ShortcutState>();
        let inner = state.lock();
        crate::tray::refresh_stop(app, inner.stop_key().as_deref(), inner.stop_has_no_key());
        inner.statuses()
    };
    let _ = app.emit("shortcut-status", statuses);
}

#[tauri::command]
pub(crate) fn shortcut_check(
    app: AppHandle,
    action: String,
    combo: String,
) -> Result<String, ShortcutError> {
    let current = Action::from_id(&action)
        .map(|a| app.state::<ShortcutState>().lock().current(a))
        .unwrap_or_default();
    check(&action, &combo).map_err(|rule| ShortcutError::invalid(combo.trim(), rule, &current))
}

#[tauri::command]
pub(crate) fn shortcut_stage(
    app: AppHandle,
    action: String,
    combo: Option<String>,
) -> Result<(), ShortcutError> {
    let action = global(&action)?;
    let state = app.state::<ShortcutState>();
    let mut inner = state.lock();
    inner.stage(&mut OsKeys(&app), action, combo.as_deref())
}

#[tauri::command]
pub(crate) fn shortcut_stage_all(
    app: AppHandle,
    map: HashMap<String, Option<String>>,
) -> Vec<(String, Result<(), ShortcutError>)> {
    let state = app.state::<ShortcutState>();
    let mut inner = state.lock();
    inner
        .stage_all(&mut OsKeys(&app), &wanted(map))
        .into_iter()
        .map(|(a, r)| (a.id().to_string(), r))
        .collect()
}

#[tauri::command]
pub(crate) fn shortcut_commit(app: AppHandle, actions: Vec<String>) {
    let stop_key = {
        let state = app.state::<ShortcutState>();
        let mut inner = state.lock();
        inner.commit(&mut OsKeys(&app), &self::actions(&actions))
    };
    changed(&app, stop_key);
}

#[tauri::command]
pub(crate) fn shortcut_abort(app: AppHandle, actions: Vec<String>) {
    let state = app.state::<ShortcutState>();
    let mut inner = state.lock();
    inner.abort(&mut OsKeys(&app), &self::actions(&actions));
}

/// Up to three free keys for a global action. `taken` lists SPA's in-app keys, which the
/// companion doesn't hold with the OS but which may not be suggested either.
#[tauri::command]
pub(crate) fn shortcut_probe(
    app: AppHandle,
    action: String,
    combo: String,
    taken: Option<Vec<String>>,
) -> Vec<String> {
    let Some(action) = Action::from_id(&action) else {
        return Vec::new();
    };
    let state = app.state::<ShortcutState>();
    let mut inner = state.lock();
    inner.probe(
        &mut OsKeys(&app),
        action,
        &combo,
        &taken.unwrap_or_default(),
    )
}

#[tauri::command]
pub(crate) fn shortcut_recording(app: AppHandle, on: bool) {
    app.state::<ShortcutState>().lock().recording = on;
}

#[tauri::command]
pub(crate) fn shortcut_apply_saved(
    app: AppHandle,
    map: HashMap<String, Option<String>>,
) -> Vec<StatusEntry> {
    let stop_key = {
        let state = app.state::<ShortcutState>();
        let mut inner = state.lock();
        inner.apply_saved(&mut OsKeys(&app), &wanted(map))
    };
    changed(&app, stop_key);
    app.state::<ShortcutState>().lock().statuses()
}

#[tauri::command]
pub(crate) fn shortcut_status(app: AppHandle) -> Vec<StatusEntry> {
    app.state::<ShortcutState>().lock().statuses()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// A fake OS: `taken` keys belong to another app; `log` records every call.
    #[derive(Default)]
    struct Fake {
        taken: HashSet<String>,
        log: Vec<String>,
    }

    impl Fake {
        fn taking(keys: &[&str]) -> Self {
            Fake {
                taken: keys.iter().map(|k| k.to_string()).collect(),
                log: Vec::new(),
            }
        }
    }

    impl Registrar for Fake {
        fn register(&mut self, combo: &str) -> Result<(), &'static str> {
            self.log.push(format!("+{combo}"));
            if self.taken.contains(combo) {
                Err("taken")
            } else {
                Ok(())
            }
        }

        fn unregister(&mut self, combo: &str) {
            self.log.push(format!("-{combo}"));
        }
    }

    fn started(reg: &mut Fake) -> Inner {
        let mut inner = Inner::default();
        inner.start(reg, None);
        inner
            .apply_saved(reg, &[(Action::Summon, Some("Ctrl+Alt+Space".into()))])
            .unwrap_or_default();
        reg.log.clear();
        inner
    }

    fn state_of(inner: &Inner, action: &str) -> StatusEntry {
        inner
            .statuses()
            .into_iter()
            .find(|s| s.action == action)
            .unwrap()
    }

    /// The shared case table. Keep it in step with
    /// `packages/spa-core/tests/config/test_shortcuts.py` (the core accepts every `Ok` here).
    const CASES: [(&str, &str, Result<&str, &str>); 20] = [
        ("summon", "Ctrl+Alt+Space", Ok("Ctrl+Alt+Space")),
        ("summon", "shift+ctrl+j", Ok("Ctrl+Shift+J")),
        ("stop_all", "Ctrl+Alt+Shift+K", Ok("Ctrl+Alt+Shift+K")),
        ("summon", "control+alt+escape", Ok("Ctrl+Alt+Esc")),
        ("summon", "Win+Alt+S", Err("R1")),
        ("summon", "Alt+Space", Err("R2")),
        ("stop_all", "Ctrl+Alt+Delete", Err("R2")),
        ("search_settings", "K", Err("R3")),
        ("search_settings", "Shift+K", Err("R4")),
        ("summon", "Ctrl+J", Err("R5")),
        ("summon", "Ctrl+Alt+F12", Err("R6")),
        ("search_settings", "Ctrl+C", Err("R7")),
        ("summon", "Ctrl+Alt+CapsLock", Err("R9")),
        ("stop_all", "", Err("R10")),
        ("summon", "", Ok("")),
        ("close_panel", "Esc", Ok("Esc")),
        ("complete_command", "Tab", Ok("Tab")),
        ("close_panel", "Tab", Err("R3")),
        ("search_settings", "F2", Ok("F2")),
        (
            "complete_command",
            "Ctrl+Alt+BracketLeft",
            Ok("Ctrl+Alt+BracketLeft"),
        ),
    ];

    #[test]
    fn the_shared_rule_table() {
        for (action, combo, want) in CASES {
            let got = check(action, combo).map_err(Rule::id);
            assert_eq!(got.as_deref().map_err(|e| *e), want, "{action} {combo:?}");
        }
    }

    #[test]
    fn every_stored_key_parses_as_a_global_shortcut() {
        let mut keys: Vec<String> = NAMED_KEYS.iter().map(|k| k.to_string()).collect();
        keys.extend(('A'..='Z').map(|c| c.to_string()));
        keys.extend(('0'..='9').map(|c| c.to_string()));
        keys.extend((1..=24).map(|n| format!("F{n}")));
        for key in keys {
            let combo = format!("Ctrl+Alt+{key}");
            assert!(Shortcut::from_str(&combo).is_ok(), "{combo}");
        }
    }

    #[test]
    fn messages_name_the_keys() {
        assert_eq!(
            Rule::Reserved("switch windows").message("Alt+Tab", ""),
            "Windows uses Alt+Tab to switch windows. Pick different keys."
        );
        assert_eq!(
            Rule::StopNeedsKeys.message("", "Ctrl+Alt+Shift+K"),
            "Stop everything always needs keys. Press new keys, or Esc to keep Ctrl+Alt+Shift+K."
        );
    }

    #[test]
    fn stage_then_abort_leaves_the_old_key_live() {
        let mut reg = Fake::default();
        let mut inner = started(&mut reg);
        inner
            .stage(&mut reg, Action::Summon, Some("Ctrl+Shift+J"))
            .unwrap();
        inner.abort(&mut reg, &[Action::Summon]);
        assert_eq!(reg.log, ["+Ctrl+Shift+J", "-Ctrl+Shift+J"]);
        assert_eq!(inner.current(Action::Summon), "Ctrl+Alt+Space");
    }

    #[test]
    fn commit_releases_the_old_key_after_the_switch() {
        let mut reg = Fake::default();
        let mut inner = started(&mut reg);
        inner
            .stage(&mut reg, Action::Summon, Some("Ctrl+Shift+J"))
            .unwrap();
        assert_eq!(inner.current(Action::Summon), "Ctrl+Alt+Space");
        inner.commit(&mut reg, &[Action::Summon]);
        assert_eq!(reg.log, ["+Ctrl+Shift+J", "-Ctrl+Alt+Space"]);
        assert_eq!(inner.current(Action::Summon), "Ctrl+Shift+J");
    }

    #[test]
    fn a_taken_key_keeps_the_old_one() {
        let mut reg = Fake::taking(&["Ctrl+Shift+J"]);
        let mut inner = started(&mut reg);
        let err = inner
            .stage(&mut reg, Action::Summon, Some("Ctrl+Shift+J"))
            .unwrap_err();
        assert_eq!((err.code, err.combo.as_str()), ("taken", "Ctrl+Shift+J"));
        assert_eq!(reg.log, ["+Ctrl+Shift+J"]);
        assert_eq!(inner.current(Action::Summon), "Ctrl+Alt+Space");
    }

    #[test]
    fn stop_everything_is_never_released_without_a_live_replacement() {
        let mut reg = Fake::taking(&["Ctrl+Alt+Shift+L"]);
        let mut inner = started(&mut reg);
        let err = inner.stage(&mut reg, Action::StopAll, None).unwrap_err();
        assert_eq!(err.rule, Some("R10"));
        let err = inner
            .stage(&mut reg, Action::StopAll, Some("Ctrl+Alt+Shift+L"))
            .unwrap_err();
        assert_eq!(err.code, "taken");
        inner.commit(&mut reg, &[Action::StopAll]);
        assert!(!reg.log.iter().any(|l| l.starts_with('-')));
        assert_eq!(inner.stop_key().as_deref(), Some("Ctrl+Alt+Shift+K"));
    }

    #[test]
    fn another_actions_key_is_refused_by_a_single_stage() {
        let mut reg = Fake::default();
        let mut inner = started(&mut reg);
        let err = inner
            .stage(&mut reg, Action::Summon, Some("Ctrl+Alt+Shift+K"))
            .unwrap_err();
        assert_eq!(err.code, "in_use_by_spa");
        assert!(reg.log.is_empty());
    }

    #[test]
    fn reset_all_re_maps_keys_spa_already_holds() {
        let mut reg = Fake::default();
        let mut inner = started(&mut reg);
        let swapped = [
            (Action::Summon, Some("Ctrl+Alt+Shift+K".to_string())),
            (Action::StopAll, Some("Ctrl+Alt+Space".to_string())),
        ];
        let results = inner.stage_all(&mut reg, &swapped);
        assert!(results.iter().all(|(_, r)| r.is_ok()), "{results:?}");
        inner.commit(&mut reg, &[Action::Summon, Action::StopAll]);
        assert!(reg.log.is_empty(), "nothing registered or released");
        assert_eq!(inner.current(Action::Summon), "Ctrl+Alt+Shift+K");
        assert_eq!(inner.stop_key().as_deref(), Some("Ctrl+Alt+Space"));
    }

    #[test]
    fn half_a_move_never_leaves_two_actions_on_one_key() {
        let mut reg = Fake::default();
        let mut inner = started(&mut reg);
        let moved = [
            (Action::Summon, None),
            (Action::StopAll, Some("Ctrl+Alt+Space".to_string())),
        ];
        inner.stage_all(&mut reg, &moved);
        inner.commit(&mut reg, &[Action::StopAll]); // Summon's half never committed
        assert_eq!(inner.stop_key().as_deref(), Some("Ctrl+Alt+Shift+K"));
        assert_eq!(inner.current(Action::Summon), "Ctrl+Alt+Space");
    }

    #[test]
    fn the_probe_skips_spa_keys_and_stops_at_three() {
        let mut reg = Fake::taking(&["Ctrl+Shift+Space"]);
        let mut inner = started(&mut reg);
        let found = inner.probe(
            &mut reg,
            Action::Summon,
            "Ctrl+Alt+Space",
            &["Alt+Shift+Space".to_string()],
        );
        // Ctrl+Shift+Space is taken, Alt+Shift+Space is an in-app key, Ctrl+Alt+Space is the
        // key being replaced.
        assert_eq!(
            found,
            ["Ctrl+Alt+Shift+Space", "Ctrl+Alt+J", "Ctrl+Alt+Semicolon"]
        );
        assert!(!reg.log.iter().any(|l| l.contains("Ctrl+Alt+Shift+K")));
        assert_eq!(reg.held(), 0, "every probed key is released");
        assert_eq!(inner.current(Action::Summon), "Ctrl+Alt+Space");
    }

    impl Fake {
        /// Keys registered and not yet released.
        fn held(&self) -> usize {
            let mut held: HashSet<&str> = HashSet::new();
            for entry in &self.log {
                let (sign, key) = entry.split_at(1);
                if sign == "+" && !self.taken.contains(key) {
                    held.insert(key);
                } else if sign == "-" {
                    held.remove(key);
                }
            }
            held.len()
        }
    }

    #[test]
    fn startup_uses_the_cached_key() {
        let mut reg = Fake::default();
        let mut inner = Inner::default();
        inner.start(&mut reg, Some("Ctrl+Alt+Shift+L"));
        assert_eq!(inner.stop_key().as_deref(), Some("Ctrl+Alt+Shift+L"));
        assert_eq!(state_of(&inner, "stop_all").state, "working");
    }

    #[test]
    fn startup_falls_back_to_the_default_for_this_session() {
        let mut reg = Fake::taking(&["Ctrl+Alt+Shift+L"]);
        let mut inner = Inner::default();
        inner.start(&mut reg, Some("Ctrl+Alt+Shift+L"));
        let s = state_of(&inner, "stop_all");
        assert_eq!(
            (s.state, s.combo.as_str(), s.saved.as_deref(), s.code),
            (
                "temporary",
                "Ctrl+Alt+Shift+K",
                Some("Ctrl+Alt+Shift+L"),
                Some("taken")
            )
        );
    }

    #[test]
    fn startup_then_tries_the_probe() {
        let mut reg = Fake::taking(&["Ctrl+Alt+Shift+K", "Ctrl+Shift+K"]);
        let mut inner = Inner::default();
        inner.start(&mut reg, None);
        let s = state_of(&inner, "stop_all");
        assert_eq!((s.state, s.combo.as_str()), ("temporary", "Alt+Shift+K"));
        assert_eq!(s.saved.as_deref(), Some("Ctrl+Alt+Shift+K"));
    }

    #[test]
    fn startup_with_every_key_taken_has_no_stop_key() {
        let mut reg = Fake {
            taken: ["K", "J", "Semicolon", "S", "F6", "F7", "F8", "F9"]
                .iter()
                .flat_map(|k| {
                    ["Ctrl+Shift", "Alt+Shift", "Ctrl+Alt", "Ctrl+Alt+Shift"]
                        .map(|m| format!("{m}+{k}"))
                })
                .collect(),
            log: Vec::new(),
        };
        let mut inner = Inner::default();
        inner.start(&mut reg, None);
        assert!(inner.stop_key().is_none());
        assert!(inner.stop_has_no_key());
        assert_eq!(state_of(&inner, "stop_all").state, "none");
    }

    #[test]
    fn a_failing_saved_stop_key_keeps_the_startup_key_as_temporary() {
        let mut reg = Fake::taking(&["Ctrl+Alt+Shift+L"]);
        let mut inner = Inner::default();
        inner.start(&mut reg, None);
        let cache = inner.apply_saved(
            &mut reg,
            &[(Action::StopAll, Some("Ctrl+Alt+Shift+L".to_string()))],
        );
        assert_eq!(
            cache, None,
            "a fallback is never written as the user's choice"
        );
        let s = state_of(&inner, "stop_all");
        assert_eq!(
            (s.state, s.combo.as_str(), s.saved.as_deref()),
            ("temporary", "Ctrl+Alt+Shift+K", Some("Ctrl+Alt+Shift+L"))
        );
    }

    #[test]
    fn the_core_value_wins_and_is_cached() {
        let mut reg = Fake::default();
        let mut inner = Inner::default();
        inner.start(&mut reg, None);
        let cache = inner.apply_saved(
            &mut reg,
            &[
                (Action::StopAll, Some("Ctrl+Alt+Shift+L".to_string())),
                (Action::Summon, Some(String::new())),
            ],
        );
        assert_eq!(cache.as_deref(), Some("Ctrl+Alt+Shift+L"));
        assert_eq!(state_of(&inner, "summon").state, "not_set");
        assert!(reg.log.contains(&"-Ctrl+Alt+Shift+K".to_string()));
    }

    #[test]
    fn a_taken_saved_summon_is_not_working() {
        let mut reg = Fake::taking(&["Ctrl+Alt+Space"]);
        let mut inner = Inner::default();
        inner.start(&mut reg, None);
        inner.apply_saved(&mut reg, &[(Action::Summon, Some("Ctrl+Alt+Space".into()))]);
        let s = state_of(&inner, "summon");
        assert_eq!(
            (s.state, s.combo.as_str(), s.code),
            ("not_working", "Ctrl+Alt+Space", Some("taken"))
        );
    }

    #[test]
    fn the_cache_file_round_trips() {
        let dir = std::env::temp_dir().join(format!("spa-shortcuts-test-{}", std::process::id()));
        let path = dir.join("shortcuts.json");
        write_cache(&path, "Ctrl+Alt+Shift+L").unwrap();
        assert_eq!(read_cache(&path).as_deref(), Some("Ctrl+Alt+Shift+L"));
        assert!(!path.with_extension("json.tmp").exists());
        std::fs::remove_dir_all(&dir).unwrap();
        assert_eq!(read_cache(&path), None);
    }

    #[test]
    fn os_errors_are_classified() {
        assert_eq!(
            classify("HotKey already registered: HotKey { .. }"),
            "taken"
        );
        assert_eq!(classify("Access is denied. (os error 5)"), "refused");
    }
}
