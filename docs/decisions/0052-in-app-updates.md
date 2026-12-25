# ADR-0052: In-app updates from the public Releases page

- **Status:** Accepted; amended on 2026-12-22 (the signing job, see the note at the end)
- **Date:** 2026-12-07
- **Deciders:** project owner
- **Related:** builds out [ADR-0020](0020-packaging-distribution.md) item 4 (updates);
  [ADR-0014](0014-companion-ui-tauri.md) (least privilege in the web view);
  [ADR-0022](0022-eval-harness-dependencies.md) (dependencies)

## Context

People who installed a preview can only update by downloading the next installer and running it
over the old one. ADR-0020 already chose Tauri's updater with signed update packages, a
notification the user acts on, no silent updates, and one automatic check that can be turned
off and sends no usage data. It left open where the update information lives, who holds the
signing key, how often SPA checks and how an install runs. The repository is public, so its
Releases page can be read without signing in.

Every preview is published as a GitHub **pre-release** (ADR-0020 note, 2026-12-05). GitHub's
`releases/latest` address skips pre-releases, so it cannot point at the newest preview.

Options considered for where the update information lives:

1. **A fixed `update-feed` release on the same repository** that holds one `latest.json`, replaced
   by every published preview. It points at the installer of the versioned release. It uses
   only the `gh` CLI the workflow already runs, and needs no new action or repository setting.
2. **GitHub Pages.** A cleaner address, but it needs Pages turned on and a deploy action.
3. **Stop marking previews as pre-releases**, so `releases/latest` works. This changes how
   previews are labelled, which ADR-0020 asks for.
4. **`latest.json` committed to `main`.** The workflow would push to a protected branch.

## Decision

1. **Where.** Option 1. SPA reads
   `https://github.com/<owner>/<repo>/releases/download/update-feed/latest.json`. The release
   workflow's publish job writes it in Tauri's updater format (version, date, notes link,
   download address and signature for `windows-x86_64`) after the versioned release is
   published. The `update-feed` release is a pre-release that says what it is, so it is not
   mistaken for a download.
2. **Signing.** Tauri's updater key (minisign), separate from the Windows code-signing
   certificate, which is still on hold.
   - The maintainer generates the key pair and keeps the private key and its password as the
     repository secrets `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`. They
     are never committed, printed or sent anywhere else.
   - The public key is in `tauri.conf.json`. SPA installs only an installer whose signature
     matches it.
   - CI signs the installer with `tauri signer sign --app-version <version>` after the smoke test
     passed. The version is part of what is signed, and SPA turns on the updater's
     `requireSignedVersion`, so a feed cannot pair an older installer with a newer number.
   - A tagged build whose `tauri.conf.json` has no public key fails, since that build could never
     verify a later update. Without the secret, the workflow publishes the release as before and
     leaves the feed unchanged.
3. **Checking.**
   - SPA checks at most once a day, after it starts. The check is one request for `latest.json`
     from github.com. It sends nothing about the person or their use, apart from what any web
     request carries.
   - It is on by default, as ADR-0020 decided, and **Settings → About** has a switch to turn it
     off (`update_check`, saved by the core like every setting) and a **Check now** button,
     which works with the switch off too. About shows when SPA last checked.
4. **Installing.**
   - A new version shows on the About page and as a dismissible note in the chat, with what it
     brings (the release notes).
   - Nothing downloads until the person presses **Install and restart**. SPA then downloads the
     installer, checks its signature, stops the core, runs the installer with a progress bar and
     no questions, and starts again. Data is kept, as with any update over the old version.
   - While a task runs, the button waits until the task ends.
5. **Least privilege.** The update runs in the Rust shell through SPA's own commands
   (`update_check`, `update_status`, `update_install`). The web view gets no updater
   permission.
6. **First step.** The first version with the updater is **0.3.0**. Everyone on 0.2.1 or older
   installs it by hand once; later versions arrive through the app.

## Consequences

- People see new versions without visiting GitHub, and choose when to install them.
- The `update-feed` release always lists the newest preview. A broken `latest.json` only means
  "no update found"; a wrong signature means the update is refused.
- If the private key is lost, installed copies cannot take signed updates any more. They need
  one manual install of a build with a new public key. The maintainer keeps a backup of the key.
- SPA's first automatic network request goes to github.com. It is visible and can be turned off.
- Revisit when releases are signed with a code-signing certificate, or when SPA ships on macOS
  or Linux (the feed gains their platforms).

## Note, 2026-12-22: the key stays out of the build

The release workflow signs in its own job, `sign-update`, after the build and the smoke test. The
job that installs packages and builds the app never sees the updater key. The signing job runs in
the GitHub environment `release-signing`. The maintainer creates that environment, limits it to tags
matching `v*`, moves both secrets there and deletes the repository copies. Until then the workflow
still finds the repository secrets, so releases keep working.

## Note, 2026-12-25: the installer of an update is deleted

The updater plugin leaves the installer it ran in the temporary folder. SPA deletes it at its next
start ([ADR-0074](0074-memory-and-disk-budget.md), point 8).
