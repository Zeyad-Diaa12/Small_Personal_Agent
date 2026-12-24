// SPA's page reader (ADR-0040 §4, ADR-0076). Run in one frame by Playwright; lists the elements
// a person can act on, numbered, and the frame's visible text.
//
// Adapted from browser-use (https://github.com/browser-use/browser-use), version 0.1.48,
// file browser_use/dom/buildDomTree.js: the visibility test (isElementVisible), the leaf deny
// list (isElementAccepted) and the interactivity test (isInteractiveElement: cursor shape,
// interactive tags, disabled and read-only checks, contenteditable, roles, click attributes).
// Copyright (c) 2024 Gregor Zunic. MIT License:
//
//   Permission is hereby granted, free of charge, to any person obtaining a copy of this
//   software and associated documentation files (the "Software"), to deal in the Software
//   without restriction, including without limitation the rights to use, copy, modify, merge,
//   publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons
//   to whom the Software is furnished to do so, subject to the following conditions: The above
//   copyright notice and this permission notice shall be included in all copies or substantial
//   portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
//   EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
//   FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
//   HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
//   CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE
//   USE OR OTHER DEALINGS IN THE SOFTWARE.
//
// SPA's changes: no highlighting or timing; one frame per run (Playwright runs it in every
// frame); open shadow roots walked; single-pass style reads using shared visibility helpers
// (step / seenAs / personCanSee); up to `max` (2,000) candidates ranked so the best `shownMax`
// (200) are shown with full details; an unlimited light safety pass sharing kindOf for field
// kinds (password, card, signin, captcha); numbers kept on elements in a data-spa-n attribute
// ("<epoch>:<n>"), never reused across documents or duplicates.
({ start, max, shownMax = 200, query = "" }) => {
  const ATTR = "data-spa-n";
  if (!window.__spaEpoch) window.__spaEpoch = Math.random().toString(36).slice(2, 10);
  const epoch = window.__spaEpoch;
  let next = start;

  const deny = new Set(["svg", "script", "style", "link", "meta", "noscript", "template"]);
  const interactiveTags = new Set([
    "a", "button", "input", "select", "textarea", "details", "summary", "label", "option",
  ]);
  const interactiveCursors = new Set(["pointer", "move", "grab", "grabbing", "cell", "copy"]);
  const nonInteractiveCursors = new Set(["not-allowed", "no-drop", "wait", "progress"]);
  const interactiveRoles = new Set([
    "button", "link", "menuitem", "menuitemradio", "menuitemcheckbox", "radio", "checkbox", "tab",
    "switch", "slider", "spinbutton", "combobox", "searchbox", "textbox", "option",
  ]);
  const fieldRoles = new Set(["textbox", "searchbox", "combobox", "checkbox"]);
  const beyondBlockedRoles = new Set(["textbox", "searchbox", "combobox", "spinbutton"]);
  // Children of these are part of their name, not elements of their own.
  const whole = new Set(["a", "button", "summary", "option", "label", "select"]);

  // <personCanSee>
  const isLabelDrawn = (node) =>
    node.tagName.toLowerCase() === "input" &&
    (node.type === "checkbox" || node.type === "radio" || node.type === "file");

  const clipCollapses = (st, rect) => {
    const clip = st.clip;
    if (clip && clip !== "auto" && clip !== "none") {
      const m = clip.match(
        /^rect\(\s*([-\d.]+)px\s*,?\s*([-\d.]+)px\s*,?\s*([-\d.]+)px\s*,?\s*([-\d.]+)px\s*\)$/
      );
      if (m) {
        const top = parseFloat(m[1]), right = parseFloat(m[2]);
        const bottom = parseFloat(m[3]), left = parseFloat(m[4]);
        if (right <= left || bottom <= top || (right - left <= 1 && bottom - top <= 1)) return true;
      }
    }
    const cp = st.clipPath;
    if (cp && cp !== "none") {
      const inset = cp.match(/^inset\(([^)]+)\)$/);
      if (inset) {
        const parts = inset[1].split(/\s+round\s+/)[0].trim().split(/\s+/);
        const toRatio = (tok, size) => {
          if (!tok || tok === "0") return 0;
          if (tok.endsWith("%")) return parseFloat(tok) / 100;
          if (tok.endsWith("px") && size > 0) return parseFloat(tok) / size;
          return 0;
        };
        const t = parts[0], r = parts[1] ?? t, b = parts[2] ?? t, l = parts[3] ?? r;
        if (toRatio(t, rect.height) + toRatio(b, rect.height) >= 1) return true;
        if (toRatio(l, rect.width) + toRatio(r, rect.width) >= 1) return true;
      } else if (/^circle\(\s*0(?:px|%)?\b/.test(cp)) {
        return true;
      } else if (/^ellipse\(\s*0(?:px|%)?\b/.test(cp) || /^ellipse\([^,]+,\s*0(?:px|%)?\b/.test(cp)) {
        return true;
      }
    }
    return false;
  };

  const movesContents = (st) => {
    if (st.transform && st.transform !== "none") return true;
    if (st.translate && st.translate !== "none") return true;
    if (st.rotate && st.rotate !== "none") return true;
    if (st.scale && st.scale !== "none") return true;
    if (st.perspective && st.perspective !== "none") return true;
    if (st.filter && st.filter !== "none") return true;
    if (st.backdropFilter && st.backdropFilter !== "none") return true;
    const wc = st.willChange || "";
    if (wc && /\b(transform|translate|rotate|scale|perspective|filter|backdrop-filter)\b/.test(wc)) {
      return true;
    }
    const ct = st.contain || "";
    return !!(ct && /\b(paint|layout|strict|content)\b/.test(ct));
  };

  const baseState = () => {
    const de = document.documentElement;
    const body = document.body;
    const ds = de ? getComputedStyle(de) : null;
    const bs = body ? getComputedStyle(body) : null;
    const ox = ds && ds.overflowX && ds.overflowX !== "visible"
      ? ds.overflowX
      : (bs ? bs.overflowX : "visible");
    const empty = [];
    return {
      de,
      body,
      oxClip: ox === "hidden" || ox === "clip",
      width: innerWidth,
      height: innerHeight,
      isRtl: (ds ? ds.direction : "") === "rtl",
      ariaHidden: false,
      dispNone: false,
      transparent: false,
      clipped: false,
      flow: empty,
      abs: empty,
      fixed: empty,
      viewportFixed: false,
      absViewportFixed: false,
      fixedMoved: false,
    };
  };

  const step = (state, el, st) => {
    const ariaHidden = state.ariaHidden || el.getAttribute("aria-hidden") === "true";
    const dispNone = state.dispNone || st.display === "none";
    const transparent = state.transparent || parseFloat(st.opacity) === 0;
    let clipped = state.clipped;
    if (!clipped && !dispNone && ((st.clip && st.clip !== "auto" && st.clip !== "none") ||
        (st.clipPath && st.clipPath !== "none"))) {
      clipped = clipCollapses(st, el.getBoundingClientRect());
    }

    let flow = state.flow;
    let abs = state.abs;
    let fixed = state.fixed;
    let viewportFixed = state.viewportFixed;
    let absViewportFixed = state.absViewportFixed;
    let fixedMoved = state.fixedMoved;

    const pos = st.position;
    if (pos === "fixed" && !state.fixedMoved) {
      flow = state.fixed;
      viewportFixed = true;
    } else if (pos === "absolute") {
      flow = state.abs;
      viewportFixed = state.absViewportFixed;
    }

    const disp = st.display;
    if (el !== state.de && el !== state.body && !dispNone && disp !== "inline" && disp !== "contents") {
      const oxVal = st.overflowX || "visible";
      const oyVal = st.overflowY || "visible";
      if (oxVal !== "visible" || oyVal !== "visible") {
        const r = el.getBoundingClientRect();
        const entry = {
          left: r.left,
          top: r.top,
          right: r.right,
          bottom: r.bottom,
          w: r.width,
          h: r.height,
          ox: oxVal !== "visible",
          oy: oyVal !== "visible",
          sx: oxVal === "auto" || oxVal === "scroll",
          sy: oyVal === "auto" || oyVal === "scroll",
          scrollLeft: el.scrollLeft,
          scrollTop: el.scrollTop,
          isRtl: st.direction === "rtl",
          revX: st.flexDirection === "row-reverse",
          revY: st.flexDirection === "column-reverse",
        };
        flow = flow.length ? flow.concat(entry) : [entry];
      }
    }

    const moves = movesContents(st);
    if (moves) {
      abs = flow;
      absViewportFixed = viewportFixed;
      fixed = flow;
      fixedMoved = true;
    } else if (pos !== "static") {
      abs = flow;
      absViewportFixed = viewportFixed;
    }

    return {
      de: state.de,
      body: state.body,
      oxClip: state.oxClip,
      width: state.width,
      height: state.height,
      isRtl: state.isRtl,
      ariaHidden,
      dispNone,
      transparent,
      clipped,
      flow,
      abs,
      fixed,
      viewportFixed,
      absViewportFixed,
      fixedMoved,
    };
  };

  const seenAs = (state, el, st, rect) => {
    if (state.ariaHidden || el.getAttribute("aria-hidden") === "true") return "hidden";
    if (state.dispNone || st.display === "none") return "hidden";
    if (st.visibility === "hidden" || st.visibility === "collapse") return "hidden";
    if (state.transparent || state.clipped) return "hidden";
    if (rect.width <= 0 || rect.height <= 0) return "hidden";
    if (clipCollapses(st, rect)) return "hidden";
    const oxSelf = st.overflowX === "hidden" || st.overflowX === "clip";
    const oySelf = st.overflowY === "hidden" || st.overflowY === "clip";
    if (rect.width <= 1 && rect.height <= 1 && (oxSelf || oySelf)) return "hidden";

    const pos = st.position;
    let list = state.flow;
    let vpFixed = state.viewportFixed;
    if (pos === "fixed") {
      list = state.fixed;
      vpFixed = !state.fixedMoved;
    } else if (pos === "absolute") {
      list = state.abs;
      vpFixed = state.absViewportFixed;
    }

    let wLeft = rect.left, wTop = rect.top, wRight = rect.right, wBottom = rect.bottom;
    let beyond = false;
    for (let i = list.length - 1; i >= 0; i--) {
      const e = list[i];
      if ((e.ox && e.w <= 1) || (e.oy && e.h <= 1)) return "hidden";
      if (e.sx) {
        if (!e.isRtl && !e.revX && wRight - e.left + e.scrollLeft <= 0) return "hidden";
        wLeft = e.left;
        wRight = e.right;
      } else if (e.ox && (wRight <= e.left || wLeft >= e.right)) {
        beyond = true;
      }
      if (e.sy) {
        if (!e.revY && wBottom - e.top + e.scrollTop <= 0) return "hidden";
        wTop = e.top;
        wBottom = e.bottom;
      } else if (e.oy && (wBottom <= e.top || wTop >= e.bottom)) {
        beyond = true;
      }
    }

    if (vpFixed) {
      if (wRight <= 0 || wBottom <= 0) return "hidden";
      if (wLeft >= state.width || wTop >= state.height) beyond = true;
    } else {
      if (state.isRtl) {
        if (wLeft + scrollX >= state.width) return "hidden";
      } else if (wRight + scrollX <= 0) {
        return "hidden";
      }
      if (wBottom + scrollY <= 0) return "hidden";
      if (state.oxClip && (state.isRtl ? wRight + scrollX <= 0 : wLeft + scrollX >= state.width)) {
        beyond = true;
      }
    }

    if (beyond) return "beyond";
    if (parseFloat(st.opacity) === 0) return "drawn";
    return "seen";
  };

  function personCanSee(el) {
    if (!el || el.nodeType !== 1) return false;
    const parentOf = (node) =>
      node.parentElement || (node.parentNode && node.parentNode.nodeType === 11 ? node.parentNode.host : null);
    const isSeen = (node) => {
      if (!node || node.nodeType !== 1) return false;
      const chain = [];
      for (let anc = parentOf(node); anc; anc = parentOf(anc)) chain.push(anc);
      let state = baseState();
      for (let i = chain.length - 1; i >= 0; i--) {
        state = step(state, chain[i], getComputedStyle(chain[i]));
      }
      return seenAs(state, node, getComputedStyle(node), node.getBoundingClientRect()) === "seen";
    };
    if (isSeen(el)) return true;
    if (isLabelDrawn(el) && el.labels && el.labels.length) {
      for (const label of el.labels) {
        if (isSeen(label)) return true;
      }
    }
    return false;
  }
  // </personCanSee>

  const drawnAllowed = (el, tag) =>
    tag === "select" || isLabelDrawn(el);

  const beyondBlocked = (el, tag) => {
    if (tag === "select" || tag === "textarea") return true;
    if (tag === "input") {
      return !["button", "submit", "reset", "image", "checkbox", "radio"].includes(el.type);
    }
    if (el.isContentEditable) return true;
    const role = el.getAttribute("role");
    return !!(role && beyondBlockedRoles.has(role));
  };

  function isDialogEl(el, tag) {
    if (tag === "dialog") return !!el.open;
    const role = el.getAttribute("role");
    return role === "dialog" || role === "alertdialog" || el.getAttribute("aria-modal") === "true";
  }

  // Off for now: a person sees it greyed out, and it says what the page still waits for.
  function off(el) {
    return !!el.disabled || el.getAttribute("aria-disabled") === "true";
  }

  function interactive(el, tag, st) {
    if (off(el) && !el.inert && (tag === "button" || el.getAttribute("role") === "button" || tag === "input")) {
      return true;
    }
    if (tag !== "html" && tag !== "body" && interactiveCursors.has(st.cursor)) return true;
    if (interactiveTags.has(tag)) {
      if (nonInteractiveCursors.has(st.cursor)) return false;
      if (el.disabled || el.inert || el.hasAttribute("disabled")) return false;
      if (tag === "a" && !el.hasAttribute("href")) return false;
      if (tag === "label" && el.control) return false; // its field is listed with this name
      return true;
    }
    if (el.isContentEditable && !(el.parentElement && el.parentElement.isContentEditable)) return true;
    const role = el.getAttribute("role");
    if (role && interactiveRoles.has(role)) return true;
    return ["onclick", "onmousedown", "onmouseup"].some((a) => el.hasAttribute(a));
  }

  function text(node, useInner = true) {
    const raw = useInner ? (node.innerText || node.textContent || "") : (node.textContent || "");
    return raw.replace(/\s+/g, " ").trim();
  }

  // A label around its list also holds the list's choices: they are not its name.
  function labelText(label, useInner = true) {
    if (!label.querySelector("select, textarea")) return text(label, useInner);
    const own = label.cloneNode(true);
    own.querySelectorAll("select, textarea").forEach((f) => f.remove());
    return text(own, false);
  }

  function labelled(el, useInner = true) {
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const root = el.getRootNode();
      const t = by
        .split(/\s+/)
        .map((id) => root.getElementById && root.getElementById(id))
        .filter(Boolean)
        .map((n) => text(n, useInner))
        .join(" ");
      if (t) return t;
    }
    return "";
  }

  function nameOf(el, useInner = true) {
    const tag = el.tagName.toLowerCase();
    const aria = el.getAttribute("aria-label");
    if (aria && aria.trim()) return aria.trim();
    const by = labelled(el, useInner);
    if (by) return by;
    if (el.labels && el.labels.length) return Array.from(el.labels).map((l) => labelText(l, useInner)).join(" ");
    if (tag === "input" && ["submit", "button", "reset"].includes(el.type)) return el.value || el.type;
    if (tag === "input" || tag === "textarea") return el.placeholder || el.title || el.name || "";
    if (tag === "select") return el.title || el.name || "";
    const own = text(el, useInner);
    if (own) return own.slice(0, 120);
    const img = el.querySelector && el.querySelector("img[alt]");
    return (img && img.alt) || el.title || "";
  }

  // The rest of the table row or list entry a link or button is in: whose message, which order.
  // Without it the list of elements holds only "Open", "Open", "Open" (ADR-0069).
  function near(el, name, useInner = true) {
    const row = el.parentElement?.closest(
      "tr, [role=row], li, [role=listitem], [role=option], [role=menuitem], fieldset"
    );
    if (!row || row === el) return "";
    const all = text(row, useInner);
    if (all.length > 300) return ""; // not an entry but a whole part of the page
    return all.replace(name, " ").replace(/\s+/g, " ").trim().slice(0, 80);
  }

  function roleOf(el) {
    const role = el.getAttribute("role");
    if (role) return role;
    const tag = el.tagName.toLowerCase();
    if (tag === "a") return "link";
    if (tag === "select") return "combobox";
    if (tag === "textarea") return "textbox";
    if (tag === "summary") return "button";
    if (tag === "input") {
      const t = el.type;
      if (["submit", "button", "reset", "image"].includes(t)) return "button";
      if (t === "checkbox" || t === "radio") return t;
      if (t === "search") return "searchbox";
      return "textbox";
    }
    if (el.isContentEditable) return "textbox";
    return tag === "button" || tag === "option" ? tag : "clickable";
  }

  function isFieldEl(el, tag) {
    if (tag === "input" || tag === "select" || tag === "textarea") return true;
    if (el.isContentEditable) return true;
    const role = el.getAttribute("role");
    return !!(role && fieldRoles.has(role));
  }

  // One rule shared by element details and the unlimited safety pass.
  function kindOf(el, tag = el.tagName.toLowerCase()) {
    if (!isFieldEl(el, tag)) return "";
    if (tag === "input" && el.type === "password") return "password";
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (/\bcc-/.test(ac)) return "card";
    // The first steps of a sign-in: the account name, a passkey or a one-time code (ADR-0050).
    if (/\b(username|webauthn|one-time-code)\b/.test(ac)) return "signin";
    const cls = typeof el.className === "string" ? el.className : "";
    const marks = (el.id + " " + cls + " " + (el.getAttribute("name") || "")).toLowerCase();
    if (/captcha/.test(marks)) return "captcha";
    return "";
  }

  function invalidOf(el) {
    if (el.getAttribute("aria-invalid") === "true") return true;
    if (el.validity && el.validity.customError) return true;
    try {
      if (el.matches && el.matches(":user-invalid")) return true;
    } catch (_) {
      // ignore unsupported selector
    }
    return false;
  }

  function textFromIds(el, attr) {
    const raw = el.getAttribute(attr);
    if (!raw) return "";
    const root = el.getRootNode();
    const parts = raw
      .split(/\s+/)
      .map((id) => root.getElementById && root.getElementById(id))
      .filter(Boolean)
      .map((n) => text(n, false))
      .filter(Boolean);
    return parts.join(" ");
  }

  function errorOf(el, invalid) {
    const errMsg = textFromIds(el, "aria-errormessage");
    if (errMsg) return errMsg.slice(0, 160);
    if (!invalid) return "";
    const desc = textFromIds(el, "aria-describedby");
    if (desc) return desc.slice(0, 160);
    if (el.validationMessage) return String(el.validationMessage).replace(/\s+/g, " ").trim().slice(0, 160);
    const box = el.parentElement;
    if (box) {
      const alert = box.querySelector('[role="alert"], .error, .field-error, .invalid-feedback');
      if (alert) {
        const msg = text(alert, false);
        if (msg) return msg.slice(0, 160);
      }
    }
    return "";
  }

  // The name of the form's submit button, cached per form so clicks inside a checkout form count as paying.
  const formSubmitCache = new Map();
  function submitOf(el) {
    const form = el.form || (el.closest && el.closest("form"));
    if (!form) return "";
    if (formSubmitCache.has(form)) return formSubmitCache.get(form);
    const btn = form.querySelector('button[type=submit], button:not([type]), input[type=submit]');
    const label = btn ? nameOf(btn, false) : "";
    formSubmitCache.set(form, label);
    return label;
  }

  function valueOf(el, kind) {
    const tag = el.tagName.toLowerCase();
    if (kind === "password" || kind === "card" || kind === "signin") return el.value ? "(filled)" : "";
    if (tag === "input" && (el.type === "checkbox" || el.type === "radio")) return el.checked ? "checked" : "not checked";
    if (tag === "select") return el.selectedOptions && el.selectedOptions[0] ? text(el.selectedOptions[0], false) : "";
    if (tag === "input" || tag === "textarea") return (el.value || "").slice(0, 200);
    if (el.getAttribute("aria-checked")) return el.getAttribute("aria-checked") === "true" ? "checked" : "not checked";
    return "";
  }

  // Unlimited light safety pass: no style reads, no element cap, includes open shadow roots.
  const kinds = new Set();
  function scanKinds(root) {
    if (!root || kinds.size === 4) return;
    const kids = root.children;
    for (let i = 0; i < kids.length; i++) {
      if (kinds.size === 4) return;
      const el = kids[i];
      const tag = el.tagName.toLowerCase();
      if (deny.has(tag) || tag === "iframe" || tag === "frame") continue;
      const k = kindOf(el, tag);
      if (k) kinds.add(k);
      if (el.shadowRoot) scanKinds(el.shadowRoot);
      scanKinds(el);
    }
  }
  const rootBody = document.body;
  const rootDe = document.documentElement;
  if (rootBody) scanKinds(rootBody);

  let active = document.activeElement;
  while (active && active.shadowRoot && active.shadowRoot.activeElement) {
    active = active.shadowRoot.activeElement;
  }
  const activeForm =
    active && active !== rootBody && active !== rootDe
      ? active.form || (active.closest && active.closest('form, [role="form"]'))
      : null;

  const candidates = [];
  const seenEls = new Set();
  let incomplete = false;

  const isInViewport = (rect) =>
    rect.bottom > 0 && rect.right > 0 && rect.top < innerHeight && rect.left < innerWidth;

  function addCandidate(el, tag, rect, inDialog, inActiveForm) {
    if (seenEls.has(el)) return;
    if (candidates.length >= max) {
      incomplete = true;
      return;
    }
    seenEls.add(el);
    candidates.push({
      el,
      tag,
      inDialog,
      inActiveForm: inActiveForm || (activeForm !== null && el.form === activeForm),
      inViewport: isInViewport(rect),
      docOrder: candidates.length,
    });
  }

  function walk(root, state, inDialog, inActiveForm) {
    if (incomplete || !root) return;
    const kids = root.children;
    for (let i = 0; i < kids.length; i++) {
      if (incomplete) return;
      const el = kids[i];
      const tag = el.tagName.toLowerCase();
      if (deny.has(tag) || tag === "iframe" || tag === "frame") continue;

      const st = getComputedStyle(el);
      const labelDrawn = isLabelDrawn(el);
      if (st.display === "none" && !el.shadowRoot && !labelDrawn) continue;

      const elDialog = inDialog || isDialogEl(el, tag);
      const elActiveForm = inActiveForm || (activeForm !== null && el === activeForm);

      if (interactive(el, tag, st)) {
        const rect = el.getBoundingClientRect();
        const status = seenAs(state, el, st, rect);
        let listIt = false;
        let rankRect = rect;
        if (status === "seen") {
          listIt = true;
        } else if (status === "drawn") {
          listIt = drawnAllowed(el, tag);
        } else if (status === "beyond") {
          listIt = !beyondBlocked(el, tag);
        }
        if (!listIt && status !== "drawn" && labelDrawn && el.labels && el.labels.length) {
          for (const label of el.labels) {
            if (personCanSee(label)) {
              listIt = true;
              rankRect = label.getBoundingClientRect();
              break;
            }
          }
        }
        if (listIt) {
          addCandidate(el, tag, rankRect, elDialog, elActiveForm);
          if (whole.has(tag)) continue;
        }
      }

      if (el.shadowRoot || st.display !== "none") {
        const nextState = step(state, el, st);
        if (el.shadowRoot) walk(el.shadowRoot, nextState, elDialog, elActiveForm);
        if (st.display !== "none") walk(el, nextState, elDialog, elActiveForm);
      }
    }
  }
  function scanHiddenLabelControls(root) {
    if (incomplete || !root) return;
    const found = root.querySelectorAll(
      'input[type="checkbox"], input[type="radio"], input[type="file"]'
    );
    for (let i = 0; i < found.length; i++) {
      if (incomplete) return;
      const el = found[i];
      if (seenEls.has(el) || el.inert || !el.labels || !el.labels.length) continue;
      for (let j = 0; j < el.labels.length; j++) {
        const label = el.labels[j];
        if (personCanSee(label)) {
          addCandidate(el, "input", label.getBoundingClientRect(), false, activeForm !== null && el.form === activeForm);
          break;
        }
      }
    }
    const all = root.querySelectorAll("*");
    for (let i = 0; i < all.length; i++) {
      if (incomplete) return;
      if (all[i].shadowRoot) scanHiddenLabelControls(all[i].shadowRoot);
    }
  }
  if (rootBody) {
    let startState = baseState();
    if (rootDe) startState = step(startState, rootDe, getComputedStyle(rootDe));
    startState = step(startState, rootBody, getComputedStyle(rootBody));
    walk(rootBody, startState, false, false);
    scanHiddenLabelControls(rootBody);
  }

  const words = query ? query.toLowerCase().trim().split(/\s+/).filter(Boolean) : [];
  for (let i = 0; i < candidates.length; i++) {
    const c = candidates[i];
    if (words.length === 0) {
      c.matchTier = 2;
      c.matchHits = 0;
      continue;
    }
    const role = roleOf(c.el);
    const cname = nameOf(c.el, false);
    const kind = kindOf(c.el, c.tag);
    const val = valueOf(c.el, kind);
    const crow = ["link", "button", "checkbox", "radio"].includes(role) ? near(c.el, cname, false) : "";
    const hay = [
      role, cname, val, c.el.getAttribute("name"), c.el.id, c.el.getAttribute("placeholder"), crow,
    ].filter(Boolean).join(" ").toLowerCase();
    let hits = 0;
    for (let w = 0; w < words.length; w++) {
      if (hay.includes(words[w])) hits++;
    }
    c.matchHits = hits;
    c.matchTier = hits === words.length ? 0 : hits > 0 ? 1 : 2;
  }

  const order = candidates.map((_, i) => i);
  if (candidates.length > shownMax || words.length > 0) {
    order.sort((ia, ib) => {
      const a = candidates[ia], b = candidates[ib];
      if (a.matchTier !== b.matchTier) return a.matchTier - b.matchTier;
      if (a.matchTier === 1 && a.matchHits !== b.matchHits) return b.matchHits - a.matchHits;
      if (a.inDialog !== b.inDialog) return a.inDialog ? -1 : 1;
      if (a.inActiveForm !== b.inActiveForm) return a.inActiveForm ? -1 : 1;
      if (a.inViewport !== b.inViewport) return a.inViewport ? -1 : 1;
      return a.docOrder - b.docOrder;
    });
  }
  const chosenSet = new Set(order.slice(0, shownMax));

  // Assign stable, non-duplicate numbers; batch setAttribute writes at the end.
  const usedTokens = new Set();
  const pendingWrites = [];
  for (let i = 0; i < candidates.length; i++) {
    const c = candidates[i];
    const old = c.el.getAttribute(ATTR);
    let n;
    if (old && old.startsWith(epoch + ":") && !usedTokens.has(old)) {
      n = Number(old.slice(epoch.length + 1));
      usedTokens.add(old);
      c.token = old;
    } else {
      n = next++;
      const tok = epoch + ":" + n;
      usedTokens.add(tok);
      c.token = tok;
      pendingWrites.push([c.el, tok]);
    }
    c.n = n;
    if (n >= next) next = n + 1;
  }

  const out = new Array(candidates.length);
  for (let i = 0; i < candidates.length; i++) {
    const c = candidates[i];
    const el = c.el;
    const isChosen = chosenSet.has(i) || c.matchTier < 2;
    const role = roleOf(el);
    const kind = kindOf(el, c.tag);
    const name = nameOf(el, isChosen);
    const match = [el.getAttribute("name"), el.id, el.getAttribute("placeholder")]
      .filter(Boolean)
      .join(" ")
      .slice(0, 120);
    const invalid = invalidOf(el);
    out[i] = {
      n: c.n,
      role,
      name,
      value: valueOf(el, kind),
      kind,
      submit: submitOf(el),
      token: c.token,
      match,
      off: off(el),
      near: isChosen && ["link", "button", "checkbox", "radio"].includes(role) ? near(el, name, true) : "",
      autocomplete: (el.getAttribute("autocomplete") || "").trim().toLowerCase(),
      required: !!el.required || el.getAttribute("aria-required") === "true",
      invalid,
      error: isChosen ? errorOf(el, invalid) : "",
      input_type: c.tag === "input" ? (el.type || "").toLowerCase() : "",
      is_list: c.tag === "select",
      _rank: {
        tier: c.matchTier,
        hits: c.matchHits,
        dialog: c.inDialog,
        form: c.inActiveForm,
        viewport: c.inViewport,
        order: c.docOrder,
      },
    };
  }

  for (let i = 0; i < pendingWrites.length; i++) {
    pendingWrites[i][0].setAttribute(ATTR, pendingWrites[i][1]);
  }

  return {
    epoch,
    elements: out,
    next,
    text: rootBody ? rootBody.innerText : "",
    title: document.title,
    payment: kinds.has("card"),
    kinds: Array.from(kinds),
    incomplete,
  };
}
