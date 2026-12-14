# companion/src/windows/

The three window roots. `CompanionWindow` owns the main window's behaviour over time (placing the
window, clicks and drag on the character, the sleep scene) and composes the character and chat
features, and forwards the core's `computer.pointer` events to Rust. `SettingsWindow` is the
settings shell: sidebar, header, the current page, save bar. `PointerWindow` draws SPA's own
pointer during computer use (ADR-0071); Rust moves its window, the page only draws the arrow,
the press and the kind of action.
