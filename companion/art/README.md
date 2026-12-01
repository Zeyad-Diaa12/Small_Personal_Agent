# companion/art/

Source of the companion art. The sprites are drawn as text: every pixel is one character, a
key into a palette, and `.` is transparent. A small generator composes the frames and writes
the exported sheets. It uses the Python standard library only (`zlib`, `struct`, `json`), so
no new dependency is needed (ADR-0022).

| File | What it holds |
|------|---------------|
| [character/](character/) | Palette, outfits, body parts, faces, props held in hand, the bed, and every state animation |
| [props.py](props.py) | The 4 prop icons (magnifying glass, mini computer, documents, MCP connection) |
| [pixelart.py](pixelart.py) | Canvas, PNG encoder/decoder and Aseprite JSON writer |
| [generate.py](generate.py) | Entry point: writes `../assets/sprites/` and `../dev/sprite-preview.html` |
| [preview_template.html](preview_template.html) | Template of the preview page; the generator fills in the data |

## Usage

From the repository root:

```powershell
python companion/art/generate.py
```

```powershell
python companion/art/generate.py --check
```

`--check` exits with code 1 when the committed exports no longer match the source. It compares
decoded pixels, not compressed bytes, because zlib output can differ between builds.

The output is deterministic: no timestamps, fixed frame order, LF line endings.

## How a frame is built

`character.build(Pose)` (in `character/pose.py`) layers parts on a 48×48 canvas: legs → torso → head → eyes and mouth →
glasses → arms → props and effects. A `Pose` picks the outfit, expression, arm poses and
offsets (breathing, head bob, foot tap). Outfits recolor the same torso and sleeves through
the keys `J j d z A a Q`:

| Outfit | Used by | Look |
|--------|---------|------|
| `hoodie` | idle, listening, waiting, approval, error, sleeping | cream hoodie with the robot logo |
| `cardigan` | thinking, planning | tan cardigan over the hoodie, glasses |
| `vest` | tool use | dark work vest with yellow trim and a meter |
| `gold` | success | white jacket with gold trim |

Arms are drawn for the left side of the screen; `flip=True` mirrors them to the right.

## Editing

1. Change a grid or a state function, run the generator, look at the result in
   [../dev/sprite-preview.html](../dev/sprite-preview.html).
2. Keep frame 0 of every state a good still image: reduced-motion mode shows only frame 0.
3. Commit the source and the regenerated exports together.

Rules from ADR-0021: original art only, no copying or tracing from existing games or
characters; state animations must only ever be driven by real agent events.
