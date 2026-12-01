# companion/src/

The companion UI (Svelte 5 + TypeScript). `main.ts` mounts one of the two windows. Layout
([docs/architecture.md](../../docs/architecture.md), ADR-0025):

| Folder | What belongs there |
|---|---|
| `windows/` | The two window roots: `CompanionWindow` (character + chat), `SettingsWindow` (`#settings`) |
| `core/` | The ADR-0013 client and the shapes of what the core sends; no UI |
| `platform/` | Typed wrappers for the Rust shell's commands |
| `features/` | UI by feature: `character/`, `chat/`, `settings/` |
| `ui/` | Small shared widgets with no knowledge of the agent |
| `styles/` | Design tokens and base element styles |

The character's state is derived from real events only (honest companion, ADR-0021).
