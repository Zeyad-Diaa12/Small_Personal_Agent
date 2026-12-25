# packaging/

What builds SPA's release installers, one folder per operating system
([ADR-0080](../docs/decisions/0080-packaging-folder.md), [ADR-0020](../docs/decisions/0020-packaging-distribution.md)).
These scripts are part of the product: the release workflow runs them, and the in-app update
([ADR-0052](../docs/decisions/0052-in-app-updates.md)) installs what they make. Throwaway work
belongs in [experiments/](../experiments/).

| Folder | What it builds |
|---|---|
| [windows/](windows/) | The Windows x64 installer (NSIS), with its smoke test |

macOS and Linux get a folder here when they get an installer
([ADR-0005](../docs/decisions/0005-os-targets.md)).

Keep this folder free of `__init__.py`: the name `packaging` is also a Python library that the
notices script imports.
