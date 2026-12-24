# Windows installer experiment

- **Date** 2026-12-03
- **Question** Can the first preview install and start as one NSIS executable on Windows x64?
- **Candidate** Tauri with a PyInstaller one-directory core and the llama.cpp b12870 Windows
  CPU runtime used in the model experiments. GGUF weights are obtained during first-run setup.
- **Decision** [ADR-0020](../../docs/decisions/0020-packaging-distribution.md) requires
  comparing the freezer candidates before committing to a public release workflow.

The build lives in [packaging/windows/](../../packaging/windows/) since
[ADR-0080](../../docs/decisions/0080-packaging-folder.md): the scripts, how to run them and what
they check. This folder keeps what the experiment learned.

## What was learned

- Yes: one NSIS setup installs and starts SPA. It holds the companion, a PyInstaller
  one-directory `spa-core`, llama.cpp and the Microsoft C++ runtime files it needs, taken from
  the pinned redistributable.
- WebView2 comes as Microsoft's small bootstrapper by default. The full offline installer adds
  about 180 MB.
- Bundling can fail with "Access is denied" while Windows still holds the Cargo folder of an
  earlier build, so the installer builds into a folder of its own with a name that can be
  changed.
- Checked by hand on 2026-12-05: the installed app starts its core from the install folder and
  the companion connects; when the companion ends, its core stops and removes `connection.json`;
  uninstalling while SPA runs closes it and removes everything.
- Later additions that the build now has: cua-driver
  ([ADR-0039](../../docs/decisions/0039-bundle-cua-driver.md)), the Vulkan llama.cpp build for
  GPUs (2026-12-10, ADR-0033 note), Playwright with its Node.js driver for browser use (about
  28 MB; 71.6 MB installer on 2026-12-05) and clearing the version before on upgrade.
