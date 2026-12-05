# ADR-0039: Bundle cua-driver in the Windows installer

- **Status:** Accepted
- **Date:** 2026-12-04
- **Related:** supersedes item 1 ("Install") of [ADR-0026](0026-computer-use-cua-driver.md)
  and its "SPA does not bundle or redistribute it"; extends
  [ADR-0020](0020-packaging-distribution.md) (one installer, no silent updates);
  [ADR-0002](0002-license-apache-2.md) (licenses); [ADR-0038](0038-harder-computer-use.md)
  (the driver version the suite was run on)

## Context

ADR-0026 left cua-driver for the user to install with its own installer. For the first preview,
which goes to people who are not developers, the user wants SPA to work as one install:
computer use is a core part of SPA, and asking testers to find, download and install a second
program, from a page that also offers piped install scripts, is the step most of them would not
take.

What the official release offers (checked 2026-12-04):

- [trycua/cua](https://github.com/trycua/cua) is MIT-licensed (compatible with Apache-2.0).
- The release `cua-driver-rs-v0.71.1` has `cua-driver-rs-0.71.1-windows-x86_64.zip`
  (32,925,817 bytes, SHA-256 `5af7f303…aeac446`, as GitHub lists it). It holds `cua-driver.exe`,
  its `LICENSE` and `THIRD_PARTY_NOTICES.md` (MIT notices of projects it embeds), plus an
  elevated UI Automation build, a cursor theme tool and SDK files SPA does not use.
- Its `cua-driver.exe` is Authenticode-signed by Cua AI, Inc., and is byte for byte the copy the
  ADR-0035 and ADR-0038 suites ran on.

## Options considered

### Option A: keep asking the user to install it (ADR-0026)
- **Pros:** SPA ships no third-party program; the user updates it on their own.
- **Cons:** computer use is out of reach for most testers; versions differ from the one SPA was
  tested with.

### Option B: download it on first use, after the user confirms
- **Pros:** a smaller installer.
- **Cons:** another download step and another source SPA's runtime must trust; offline installs
  get no computer use.

### Option C: bundle the pinned driver in the installer (chosen)
- **Pros:** one install, nothing to download; the exact version SPA was tested with; checked once,
  at build time.
- **Cons:** the installer grows by about 34 MB (about 9 MB in the compressed installer: 34.7 to 43.3 MB); driver fixes reach users
  only with a new SPA installer; SPA redistributes a third-party program and must carry its
  notices.

## Decision

Option C.

1. **What is bundled:** only `cua-driver.exe` from the official `cua-driver-rs-v0.71.1`
   Windows x64 zip, with its `LICENSE` and `THIRD_PARTY_NOTICES.md`. Not the elevated
   UI Automation build, the cursor theme tool or the SDK files.
2. **How the build gets it** (`experiments/2026-12-03-windows-installer/build.ps1`):
   - from the release URL, pinned by the zip's SHA-256; any other file stops the build;
   - the exe must carry a valid Authenticode signature from Cua AI, Inc., and must answer
     `--version` with the pinned version;
   - its license and notices are added to SPA's `THIRD_PARTY_NOTICES.txt` and installed next to
     it in `runtime/cua-driver/`.
3. **Which copy SPA uses:** the bundled one first (the desktop app passes its path to the core
   as `SPA_BUNDLED_CUA_DRIVER`), then one the user installed (`PATH`, then its default folder),
   so a development checkout keeps working.
4. **Unchanged from ADR-0026:** computer use is still **off by default** and turned on with one
   switch in Settings > Computer use. Every run of the driver, the version and telemetry check on
   that settings page included, has its telemetry and update check forced off, and computer use
   does not start if that cannot be confirmed.
5. **Updates:** the bundled driver changes only with a new SPA installer, after the real-app
   suite passes on the new version (ADR-0020: no silent updates). SPA never updates it on its
   own and never offers the driver's own update tools to the model.

## Consequences

- Testers get computer use by turning on one switch; nothing else to download or install.
- The installer is about 9 MB larger (43.3 MB on 2026-12-04).
- A new driver version is a deliberate SPA change: new pin, suite run, new installer.
- **Revisit triggers:** cua-driver's license or telemetry defaults change; a security fix in the
  driver (then a new SPA installer quickly); macOS or Linux builds (ADR-0005), which need their
  own pins.
