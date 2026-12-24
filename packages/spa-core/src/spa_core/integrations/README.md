# integrations/

Connections to outside tool providers. Each turns what the provider offers into `Tool` objects
the policy can check.

| File | What it does |
|---|---|
| `visual_marks.py` | Draws control numbers in memory on eligible browser and desktop captures with Windows GDI+. Retains the original image if annotation is unavailable (ADR-0070). |
| `mcp.py` | `McpManager`: the user's MCP servers (programs, URLs on this computer, remote `https` URLs, with their keys and headers), plus `ManagedServer`s that SPA runs itself (ADR-0031), which can start again after a call hangs (ADR-0038). Each tool call is sent once (ADR-0078) |
| `mcp_oauth.py` | Signing in to an MCP server: in one click, with the user's own app, or as a service account, started only by the user. Renews one at a time, sends a secret only to the saved sign-in server, and keeps tokens in the secret store (ADR-0031, ADR-0068, ADR-0078) |
| `mcp_catalog.py`, `mcp_catalog.json` | Bundled offline curated catalog of verified remote MCP servers and opt-in official MCP Registry search with strict validation (ADR-0068) |
| `cua/` | Computer use through cua-driver (ADR-0026): turns its tools into SPA tools, with privacy checks, element tokens and snapshots; buttons pressed with Space, classic tabs clicked in front, and a dialog that blocks the driver described from the window manager (ADR-0038) |
| `cua_grounding.py` | What SPA knows of a window it read (ADR-0035): its rows, and finding a control by label |
| `cua_tools.py` | The catalog of cua-driver tools (ADR-0029): risk, short description, arguments, group, core or deferred, and the held-back list |
| `code_hosts.py` | Programs that run what they are given (shells, interpreters, Run, Start search, File Explorer): typing into them counts as running code (ADR-0027, ADR-0029) |
| `local_apps.py` | Apps that keep what is typed into them on this computer, and which app keyboard input goes to: typing anywhere else counts as sending data off (ADR-0027 note) |
| `browser/` | SPA's own browser (ADR-0040): `session.py` runs the browser the user chose (ADR-0042) with SPA's profile on one Playwright thread and records the sites the user visits themselves; `reader.py` and `reader.js` read a page as numbered elements and text (adapted from browser-use, MIT); `veil.py` and `pictures.py` hide the user's saved details (ADR-0077) |
| `private_windows.py` | Windows SPA never reads or controls: password managers, sign-in prompts, private browsing (ADR-0017 §3) and SPA's own windows (ADR-0073) |
| `recycle_bin.py` | The Windows Recycle Bin (ADR-0045): whether a drive has one, moving a file there, and restoring it from its `$I` record; on other systems every delete is for good |
| `win32_ui.py` | What the window manager itself says about a window's classic controls (text, focus, default button, classic tabs), read without UI Automation, and about windows: which one is open over another, which is in front and what has the keyboard; never input (ADR-0038, ADR-0076) |
| `win32_uia.py` | Windows UI Automation through `ctypes` (ADR-0069): where the cursor is, what has the keyboard, putting it in a named box the driver cannot address, scrolling a control into sight, and what a web dialog really holds; never a press or a key |
