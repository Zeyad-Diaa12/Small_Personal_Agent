# packaging/windows/

The release build of SPA for Windows x64: one NSIS setup with the companion, a frozen
`spa-core`, llama.cpp (CPU and Vulkan builds) and cua-driver
([ADR-0020](../../docs/decisions/0020-packaging-distribution.md),
[ADR-0039](../../docs/decisions/0039-bundle-cua-driver.md)). How it was found is in the
[installer experiment](../../experiments/2026-12-03-windows-installer/README.md).

| File | What it does |
|---|---|
| `build.ps1` | Builds the setup: pinned downloads, frozen core, web view, notices, NSIS bundle |
| `smoke-test.ps1` | Installs, starts, upgrades and uninstalls a built setup |
| `branding.ps1` | Draws the installer's sidebar and header images (used by `build.ps1`) |
| `notices.py` | Writes `THIRD_PARTY_NOTICES.txt` from what the build ships (used by `build.ps1`) |
| `uninstaller.nsh` | SPA's NSIS hooks: the data choices and clearing the version before (used by `build.ps1`) |

## Build

On Windows x64, run from the repository root after installing the companion build
prerequisites and syncing the Python and pnpm lockfiles:

```powershell
uv sync --locked
pnpm --dir companion install --frozen-lockfile
./packaging/windows/build.ps1
```

The script verifies the pinned llama.cpp archive and the pinned cua-driver release (its SHA-256,
its Cua AI, Inc. signature and its version; only `cua-driver.exe`, its license and notices are
kept), extracts Microsoft-signed desktop x64 C++
runtime files from the pinned Microsoft redistributable, and stages the frozen sidecar in
an ignored Cargo target directory. It builds the branded, unsigned **SPA Preview** NSIS
setup under `companion/src-tauri/target/preview/x86_64-pc-windows-msvc/release/bundle/nsis`
(a Cargo folder of its own, apart from `pnpm tauri build`) and prints its size and SHA-256.
If bundling fails with "Access is denied" because Windows still holds that folder from an
earlier build, build into a fresh one with `-TargetName preview2` (a full rebuild, about
four minutes).

- **Build inputs** are pinned by SHA-256 and cached in `src-tauri/target/installer-cache`,
  so a rebuild works offline; a dropped download is retried. Staging folders are cleared
  after each build.
- **WebView2:** by default the installer embeds Microsoft's small WebView2 bootstrapper.
  Windows 11 and current Windows 10 already have WebView2; a PC without it downloads it
  once, which it must also do to download a model. `-WebView Offline` embeds the full
  WebView2 installer instead (about 180 MB more) for PCs with no internet at all.
- `-PrepareOnly` stages and checks the frozen core, llama.cpp and cua-driver without building
  the setup.
- **Third-party notices:** `notices.py` writes `THIRD_PARTY_NOTICES.txt` from what the build
  uses (the frozen core's Python packages, the packages Vite bundles, the Rust crates for
  Windows, and the bundled programs, including Playwright's Node.js driver). The installer ships
  it and the bundle folder holds a copy.
- **MCP marketplace (ADR-0068)** includes the offline catalog beside the frozen integration
  module. The installed smoke test checks that the JSON file is present.
- **Browser use (ADR-0040):** the frozen core carries Playwright with its Node.js driver and
  SPA's page reader (`reader.js`); this adds about 28 MB to the installer (71.6 MB on
  2026-12-05). No browser is bundled: SPA drives the installed Edge.
- **Upgrades clear the version before.** After the check that closes a running SPA and before the
  first file is copied, the setup removes SPA's four program folders under `runtime`
  (`SPA_CLEAR_PREVIOUS_FILES` in `uninstaller.nsh`, put there by `build.ps1`). Without it, files
  a new version no longer has stayed on the disk, and the uninstaller did not know them. SPA's core
  and the programs it started may need a moment to end, so the setup waits up to 20 seconds; if one
  still runs, it clears nothing rather than half of it. The user's data and downloaded models are
  in `%LOCALAPPDATA%\SPA` and are not touched.
- **The app clears the rest at its next start** (ADR-0074): the installer an in-app update ran from
  the temporary folder (`companion/src-tauri/src/updater.rs`), and llama.cpp builds a version before
  0.3.1 downloaded (`runtime/setup.py` in the core).
- The script runs in Windows PowerShell 5.1 and PowerShell 7, with or without its output
  redirected to a log.

The preview goes into `%LOCALAPPDATA%/SPA Preview` by default. The core keeps its
existing `%LOCALAPPDATA%/SPA` data location. Share the
[Windows quick start](../../docs/windows-quick-start.md) alongside the preview executable. Both the
guide and the installer SHA-256 are written to the bundle folder.
The uninstaller uses the pinned Tauri NSIS template with SPA's data-choice page.
A plain silent uninstall preserves user data. An explicit `/DELETEAPPDATA` selects
all three SPA data groups in silent mode. An installer-driven update always preserves
those groups. The frozen core applies the choices before app files are removed.

## Smoke test

`smoke-test.ps1` checks the whole lifecycle on a clean machine or VM (it refuses to run where
SPA Preview is installed):

- it installs the setup silently, optionally as an upgrade over an earlier one (`-Previous`);
- it checks the files, the Start menu shortcut and the Apps & Features entry (name,
  publisher "SPA project", version);
- it checks that the installed core, llama.cpp, cua-driver and Playwright's driver start (the
  core on a scratch data folder);
- it installs again over the install and checks that files left by an older version are gone,
  then compares the first install with a clean one: an upgrade must leave the same files;
- it uninstalls and checks that the folder, shortcut and entry are gone, no SPA process is
  left, and the data folder stays;
- last, it uninstalls with `/DELETEAPPDATA` against the files the installed core wrote on its
  scratch folder and some fake ones, by pointing LOCALAPPDATA and APPDATA at a scratch folder for
  the uninstaller only, and checks that it is all removed, website sign-ins included.

## Release build

`.github/workflows/release.yml` runs the build and the smoke test on a clean Windows runner (on
`v*` tags, and by hand: a change to this build is checked with
`gh workflow run release.yml --ref <branch>` before it merges) and keeps the installer, its
checksum and the notices as a build artifact. A `v<version>-preview` tag also publishes that
build on the repository's Releases page as an unsigned pre-release (ADR-0020 note, 2026-12-05).
It does not sign the installer for Windows; the updater's own signature is a separate step of
that workflow ([ADR-0052](../../docs/decisions/0052-in-app-updates.md)).

See the [repository review](../../docs/research/first-preview-review.md) for the release checklist.

Sources for the build inputs are the [llama.cpp release](https://github.com/ggml-org/llama.cpp/releases/tag/b12870),
the [Microsoft runtime deployment guide](https://learn.microsoft.com/en-us/cpp/windows/deployment-in-visual-cpp),
the [PyInstaller documentation](https://pyinstaller.org/en/stable/operating-mode.html) and
[Tauri's Windows installer guide](https://v2.tauri.app/distribute/windows-installer/).
