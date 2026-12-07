# ADR-0020: Packaging and distribution

- **Status:** Accepted
- **Date:** 2026-11-30
- **Related:** Q-018; [ADR-0003](0003-target-hardware-tiers.md) (tiers), [ADR-0005](0005-os-targets.md) (OS order), [ADR-0006](0006-languages-and-python-tooling.md) (Python core), [ADR-0007](0007-inference-engine.md) (llama.cpp), [ADR-0009](0009-artifact-storage.md) (model downloads), [ADR-0014](0014-companion-ui-tauri.md) (Tauri)

## Context

SPA ships a Tauri companion (Rust + TypeScript), a Python agent core, llama.cpp, and multi-GB
models. Users must be able to install it without knowing about Python, keep it local-first and
offline-capable, and stay in control of updates and downloads.

## Decision

1. **One installer per OS, built with Tauri's bundler.** On Windows this is MSI or NSIS.
   - The Python agent core is bundled as a **sidecar process** that the companion starts,
     supervises and stops.
   - Users never install Python themselves.
2. **Freezing the core:** PyInstaller or Nuitka, chosen in Phase 2 by measuring startup time,
   size, memory and antivirus false-positive rate. PyInstaller is the default if they are
   equivalent.
3. **Models are not bundled.**
   - On first run SPA detects the hardware tier (ADR-0003), shows which models it proposes and
     their size, and **downloads only after the user confirms**, verifying checksums (ADR-0009).
   - Users can point SPA to model files they already have.
   - After setup, SPA **works fully offline**.
4. **Updates:**
   - Tauri's updater with **signed update packages**.
   - SPA notifies the user, and the user decides when to install. No silent updates.
   - The update check is the only automatic network request, it can be disabled, and it sends
     no usage data (local-first, no telemetry).
5. **Code signing:**
   - Required **before the first public release**, with the certificate cost decided at that
     time.
   - Pre-release builds may be unsigned and are clearly labeled as previews.
6. **Data locations:** settings, memory, logs and models live in the user's standard
   per-user application-data folders (OS-appropriate). The uninstaller offers "remove all SPA
   data".
7. **Later channels:** winget and Scoop on Windows; `.dmg` on macOS and AppImage/`.deb` on Linux,
   following the ADR-0005 order.

On Windows, the preview uninstaller offers separate removal of app-managed models and
runtime caches, chat and activity data, and preferences, credentials and skills.
Keeping all three is the default. Updates preserve them. User-supplied files outside
SPA's application-data folders and shared Windows components remain available.

The preview installer carries its runtime dependencies, except WebView2: it embeds
Microsoft's small bootstrapper, which installs WebView2 only on a PC that lacks it (an
offline variant can be built). Starter model weights are
downloaded from inside SPA after confirmation. Setup can verify a retained starter
model locally and can resume an interrupted model download.

## Consequences

- Single-install experience; Python stays an internal detail.
- The sidecar architecture matches the process boundary from ADR-0006/0013.
- Frozen Python can trigger antivirus false positives; this is measured and mitigated by code
  signing before public release.
- Revisit triggers: freezing proves unreliable, or installer size or startup time misses the
  ADR-0003 budgets.

**Note (2026-12-02, ADR-0030):** the first download inside SPA is a model's vision projector:
only after the user presses its button, only from huggingface.co, checked against a SHA-256
in SPA's catalog, and written to the audit log.

**Note (2026-12-04): notices and a release build.** The installer now ships
`THIRD_PARTY_NOTICES.txt`, generated at build time from what the build really uses: the frozen
core's Python packages, the packages Vite bundles into the web view, the companion's Rust crates
for Windows, and llama.cpp, the Microsoft C++ runtime, the WebView2 bootstrapper and NSIS. A
first review found no licenses that conflict with Apache-2.0:
- Tauri pulls in four MPL-2.0 crates (`cssparser`, `selectors`, `dtoa-short`, `option-ext`),
  shipped unmodified, with their source on crates.io.
- pywin32 includes an LGPL-2.1 part (`adodbapi`) that SPA does not use.
- PyInstaller's bootloader is GPL with an exception that covers programs built with it.

A `Release build` workflow builds the installer on a clean Windows runner, installs it
silently, checks that the installed core and llama.cpp start, uninstalls it, checks that data
stays, and keeps the installer, its checksum and the notices as a build artifact. It stands in
for the clean-VM test. Signing, publishing and the user-controlled updater are still open: they
need a code-signing certificate and an updater key that the maintainer holds.

**Note (2026-12-05): preview releases on GitHub.** Previews are published on the repository's
Releases page, so every version and its download are in one place:
- A tag `v<version>-preview`, where the version is the app's own from `tauri.conf.json`,
  runs the release build. Once the installer has passed the smoke test, the workflow publishes
  a GitHub release from that same build.
- The release carries the installer, its SHA-256 file, the Windows quick start and the
  third-party notices. Its notes are generated from the merged pull requests.
- Each one is marked as a **pre-release** and says it is unsigned, as item 5 allows for
  previews. Signing is still needed before the first public, non-preview release.
- The workflow publishes with the `gh` CLI already on GitHub's runners, so no new action is
  added. Only the publishing job may write to the repository.
- A release is made only when the maintainer pushes a tag. Nothing is published from a pull
  request or a branch.
- SPA does not check the Releases page for updates; the updater in item 4 is still open.
- (2026-12-06) After a preview is published, the next one raises the app's version first: the
  companion (`tauri.conf.json`, `package.json`, `Cargo.toml`) and `spa-core`, which reports it.
  Windows then lists the version a person has installed. Since every preview has its own
  version, the tag carries no preview number: `v0.2.0-preview` follows `v0.1.0-preview`, and
  the release is titled "SPA Preview 0.2.0". Updating is still running the new installer over
  the old one, which keeps the person's data.

**Note (2026-12-07, ADR-0052):** the updater in item 4 is built. SPA reads `latest.json` from a
fixed `update-feed` release on the public repository. The maintainer holds the updater signing key
as a repository secret. SPA checks at most once a day (a switch in Settings → About turns it off)
and installs only when the person presses **Install and restart**. 0.3.0 is the first version
with it.
