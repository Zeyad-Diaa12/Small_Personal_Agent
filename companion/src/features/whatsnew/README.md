# What's New (`features/whatsnew`)

Versioned release highlights shown once after an upgrade and reopenable anytime from
**Getting started** and **About**.

- `releases.ts`: Ordered list of release notes (`RELEASES`, newest first) and `localStorage`
  seen-version tracking. Add each new release at the top of `RELEASES`.
- `WhatsNewModal.svelte`: Pixel-styled modal displaying the latest release highlights with
  direct Settings navigation links and an expandable archive of earlier updates.
