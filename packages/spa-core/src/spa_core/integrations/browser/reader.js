// SPA's page reader (ADR-0040 §4). Run in one frame by Playwright; lists the elements a person
// can act on, numbered, and the frame's visible text.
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
// frame); open shadow roots walked; numbers kept on elements in a data-spa-n attribute
// ("<epoch>:<n>"), where the epoch changes with every new document, so a number is never reused
// for another element; field kinds (password, card, captcha) for SPA's refusals.
({ start, max }) => {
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
  // Children of these are part of their name, not elements of their own.
  const whole = new Set(["a", "button", "summary", "option", "label", "select"]);

  function visible(el) {
    const style = getComputedStyle(el);
    return el.offsetWidth > 0 && el.offsetHeight > 0 && style.visibility !== "hidden" && style.display !== "none";
  }

  // Off for now: a person sees it greyed out, and it says what the page still waits for.
  function off(el) {
    return !!el.disabled || el.getAttribute("aria-disabled") === "true";
  }

  function interactive(el) {
    const tag = el.tagName.toLowerCase();
    if (off(el) && !el.inert && (tag === "button" || el.getAttribute("role") === "button" || tag === "input")) return true;
    const style = getComputedStyle(el);
    if (tag !== "html" && tag !== "body" && interactiveCursors.has(style.cursor)) return true;
    if (interactiveTags.has(tag)) {
      if (nonInteractiveCursors.has(style.cursor)) return false;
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

  function text(node) {
    return (node.innerText || node.textContent || "").replace(/\s+/g, " ").trim();
  }

  // A label around its list also holds the list's choices: they are not its name.
  function labelText(label) {
    if (!label.querySelector("select, textarea")) return text(label);
    const own = label.cloneNode(true);
    own.querySelectorAll("select, textarea").forEach((f) => f.remove());
    return text(own);
  }

  function labelled(el) {
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const root = el.getRootNode();
      const t = by.split(/\s+/).map((id) => root.getElementById && root.getElementById(id)).filter(Boolean).map(text).join(" ");
      if (t) return t;
    }
    return "";
  }

  function nameOf(el) {
    const tag = el.tagName.toLowerCase();
    const aria = el.getAttribute("aria-label");
    if (aria && aria.trim()) return aria.trim();
    const by = labelled(el);
    if (by) return by;
    if (el.labels && el.labels.length) return Array.from(el.labels).map(labelText).join(" ");
    if (tag === "input" && ["submit", "button", "reset"].includes(el.type)) return el.value || el.type;
    if (tag === "input" || tag === "textarea") return el.placeholder || el.title || el.name || "";
    if (tag === "select") return el.title || el.name || "";
    const own = text(el);
    if (own) return own.slice(0, 120);
    const img = el.querySelector && el.querySelector("img[alt]");
    return (img && img.alt) || el.title || "";
  }

  // The rest of the table row or list entry a link or button is in: whose message, which order.
  // Without it the list of elements holds only "Open", "Open", "Open" (ADR-0069).
  function near(el, name) {
    const row = el.parentElement?.closest(
      "tr, [role=row], li, [role=listitem], [role=option], [role=menuitem], fieldset"
    );
    if (!row || row === el) return "";
    const all = text(row);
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

  function kindOf(el) {
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (el.tagName.toLowerCase() === "input" && el.type === "password") return "password";
    if (/cc-(number|csc|exp)/.test(ac)) return "card";
    // The first steps of a sign-in: the account name, a passkey or a one-time code (ADR-0050).
    if (/\b(username|webauthn|one-time-code)\b/.test(ac)) return "signin";
    const marks = (el.id + " " + el.className + " " + (el.getAttribute("name") || "")).toLowerCase();
    if (/captcha/.test(marks)) return "captcha";
    return "";
  }

  // The name of the form's submit button, so a click inside a checkout form counts as paying.
  function submitOf(el) {
    const form = el.form || (el.closest && el.closest("form"));
    if (!form) return "";
    const btn = form.querySelector('button[type=submit], button:not([type]), input[type=submit]');
    return btn ? nameOf(btn) : "";
  }

  function valueOf(el, kind) {
    const tag = el.tagName.toLowerCase();
    if (kind === "password" || kind === "card" || kind === "signin") return el.value ? "(filled)" : "";
    if (tag === "input" && (el.type === "checkbox" || el.type === "radio")) return el.checked ? "checked" : "not checked";
    if (tag === "select") return el.selectedOptions && el.selectedOptions[0] ? text(el.selectedOptions[0]) : "";
    if (tag === "input" || tag === "textarea") return (el.value || "").slice(0, 200);
    if (el.getAttribute("aria-checked")) return el.getAttribute("aria-checked") === "true" ? "checked" : "not checked";
    return "";
  }

  const out = [];
  function walk(root) {
    for (const el of root.children) {
      if (out.length >= max) return;
      const tag = el.tagName.toLowerCase();
      if (deny.has(tag) || tag === "iframe" || tag === "frame") continue;
      if (!visible(el) && !el.shadowRoot) {
        if (getComputedStyle(el).display === "none") continue;
      }
      if (interactive(el) && visible(el)) {
        const old = el.getAttribute(ATTR);
        let n;
        if (old && old.startsWith(epoch + ":")) n = Number(old.slice(epoch.length + 1));
        else {
          n = next++;
          el.setAttribute(ATTR, epoch + ":" + n);
        }
        const kind = kindOf(el);
        // Words a read can be searched by that are not the element's label (never shown).
        const match = [el.getAttribute("name"), el.id, el.getAttribute("placeholder")].filter(Boolean).join(" ").slice(0, 120);
        out.push({ n, role: roleOf(el), name: nameOf(el), value: valueOf(el, kind), kind, submit: submitOf(el), token: epoch + ":" + n, match, off: off(el), near: ["link", "button", "checkbox", "radio"].includes(roleOf(el)) ? near(el, nameOf(el)) : "" });
        if (whole.has(tag)) continue;
      }
      if (el.shadowRoot) walk(el.shadowRoot);
      walk(el);
    }
  }
  if (document.body) walk(document.body);
  next = Math.max(next, ...out.map((e) => e.n + 1), start);
  const payment = !!document.querySelector('[autocomplete^="cc-"]');
  return { epoch, elements: out, next, text: document.body ? document.body.innerText : "", title: document.title, payment };
}
