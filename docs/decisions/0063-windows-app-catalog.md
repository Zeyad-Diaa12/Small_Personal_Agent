# ADR-0063: Windows app catalog: packaged apps, app search, and focusing running apps

- **Status:** Accepted
- **Date:** 2026-12-11
- **Deciders:** maintainer
- **Related:** [ADR-0011](0011-tool-description-format.md), [ADR-0012](0012-permission-approval-policy.md),
  [ADR-0029](0029-deferred-tools.md), [ADR-0053](0053-fewer-limits-on-the-model.md)
- **Amends:** [ADR-0053](0053-fewer-limits-on-the-model.md) (skips the unnamed-app launch hint
  when exactly one running app fits and can be brought to the front)

## Context

`launch_app` previously searched only Start-menu `.lnk` shortcuts and picked the first
alphabetical substring match. On Windows 11, packaged (MSIX / Microsoft Store) apps have no
`.lnk` files in the Start Menu folders, so `launch_app` could neither find nor start them.
Meanwhile `computer__list_apps` only lists running processes, so the model had no read-only
tool to search installed apps by name. Finally, when an app was already open, `launch_app`
started a second copy instead of bringing its existing window forward, and focusing a window
required loading the deferred `computer__bring_to_front` tool.

## Options considered

### Option A — delegate launching to `cua-driver`'s `launch_app`
- **Pros:** reuses an external tool.
- **Cons:** ties app launching and discovery to computer use being enabled, breaking users who
  keep computer use off (ADR-0026).

### Option B — run `Get-StartApps` through PowerShell
- **Pros:** short command.
- **Cons:** slow startup per call and spawns a shell process, which SPA avoids for built-in
  read-only lookups.

### Option C — keep Start-menu `.lnk` shortcuts only
- **Pros:** no COM code.
- **Cons:** misses all MSIX / Store apps on Windows 10 and 11.

### Option D — unified Windows app catalog via Shell COM + `find_app` + focus running window (chosen)
Read packaged apps directly from the Windows Shell `AppsFolder` namespace through `ctypes`
COM calls, merge them with Start-menu shortcuts into one catalog, expose a read-only `find_app`
search tool, and focus an already-open window in `launch_app`.
- **Pros:** zero new dependencies, fast (<100 ms), works with computer use off, keeps
  ADR-0029's core computer-use tool count unchanged (<= 12).
- **Cons:** uses Win32 / Shell COM `ctypes` bindings behind the `sys.platform == "win32"` guard
  and falls back to Start-menu shortcuts if COM fails.

## Decision

Option D, implemented in `integrations/windows_apps.py` and `tools/builtin/apps.py`.

1. **One Windows app catalog.** Combines Start-menu `.lnk` shortcuts with packaged apps read
   from `FOLDERID_AppsFolder` through `SHGetKnownFolderItem` and `IEnumShellItems` using
   `ctypes` (never PowerShell or a shell string).
   - Packaged apps are launched via `shell:AppsFolder\<AUMID>` only after validating the
     AppUserModelID against a strict character grammar (`<PackageFamilyName>!<AppId>`, no
     whitespace, quotes, slashes or metacharacters) and applying the existing interpreter
     refusals (`code_hosts.is_interpreter`) to both the display name and the ID.
   - The catalog is cached per task (and cleared between tasks) so repeated lookups do not
     re-enumerate COM.
   - If the Shell COM provider fails, the catalog falls back to Start-menu `.lnk` shortcuts.
   - Works with computer use turned off and has no dependency on `cua-driver`.
2. **A read-only `find_app(query)` tool.** Searches running windows and installed apps from
   the catalog, returning the exact names that `launch_app` accepts and noting which ones are
   currently open.
3. **Focus instead of starting a second copy.** When the app chosen for `launch_app` already
   has a visible, uncloaked top-level window, `launch_app` brings that window forward instead
   of starting a second copy, and names the app in its result.
   - **Amendment to ADR-0053 (2026-12-11):** when exactly one running app matches a request
     that named none, the ADR-0053 one-time unnamed-app launch hint is skipped so `launch_app`
     focuses that window directly.
   - Keeping focus inside `launch_app` avoids promoting `computer__bring_to_front` into
     ADR-0029's core computer-use tool set.

## Scope and risks

- **Win32 foreground lock:** Windows restricts which processes may call `SetForegroundWindow`.
  When Windows refuses to bring an already-open window to the front, `launch_app` reports that
  the app is already open and could not be brought forward; it never silently starts a second
  copy.
- **Packaged app host processes:** Packaged/UWP windows are hosted by
  `ApplicationFrameHost.exe`, so mapping a catalog entry to its open window inspects the
  window's `PKEY_AppUserModel_ID` property (`SHGetPropertyStoreForWindow`) and hosted
  `CoreWindow` process AUMID (`GetApplicationUserModelId`), alongside executable stem and
  window title matching, while skipping DWM-cloaked suspended windows (`DWMWA_CLOAKED`).
- **Non-Windows platforms:** the Win32 COM catalog and window focus helpers return empty /
  no-op off Windows, leaving existing platform behavior intact.

## Consequences

- Packaged Windows apps (such as Store-distributed mail, media, or utility apps) can be found
  with `find_app` and launched or focused with `launch_app`.
- Ambiguous partial names list the matching catalog entries instead of silently launching the
  first alphabetical shortcut.
- **Revisit triggers:** macOS or Linux app-catalog support (ADR-0005), or Windows changing
  `AppsFolder` enumeration or `ApplicationFrameHost` window ownership.

## Amendment (2026-12-14): closest-match fallback for minor spelling mismatches

Exact substring search missed single-character typos in user requests (for example an extra letter
at the end of an app name). When exact and substring matching return nothing, `find_app`,
`launch_app`'s `Similar:` hint, `search_files`, `find_tools`, and `scene.find` now fall back to a
shared stdlib similarity check (`shared/text.py:fuzzy_score`). Exact matches still come first, and
`launch_app` never silently starts a guessed app — it only suggests the closest installed names.
