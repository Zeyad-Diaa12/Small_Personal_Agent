# companion/

The SPA desktop companion: the small pixel-art character that shows what the agent is
really doing ([ADR-0021](../docs/decisions/0021-character-design-direction.md),
[ADR-0023](../docs/decisions/0023-companion-sprite-size.md)).

**Status:** art assets only. The Tauri app itself
([ADR-0014](../docs/decisions/0014-companion-ui-tauri.md)) is not written yet; its build
tooling (Rust/TypeScript manifests) is chosen in the change that adds the app code. Nothing
here is wired to the agent.

| Path | What belongs there |
|------|--------------------|
| [art/](art/) | Source of the art: the generator and the hand-drawn pixel grids |
| [assets/](assets/) | Exported files the app will bundle (sprite sheets + JSON) |
| [dev/](dev/) | Development tools, such as the sprite preview page; never shipped |

Regenerate everything from the repository root (Python ≥3.12, standard library only):

```powershell
python companion/art/generate.py
```

All art is original and licensed with the project (Apache-2.0, ADR-0002).
