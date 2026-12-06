# companion/art/

Source of the companion art. The sprites are drawn as text: every pixel is one character, a
key into a palette, and `.` is transparent. A small generator composes the frames and writes
the exported sheets. It uses the Python standard library only (`zlib`, `struct`, `json`), so
no new dependency is needed (ADR-0022).

| File | What it holds |
|------|---------------|
| [character/](character/) | Palette and colour slots, hairstyles, outfit styles, faces, props held in hand, accessories, the bed, and every state animation |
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

`character.build(Pose)` (in `character/pose.py`) layers parts on a 48×48 canvas: legs → torso →
head → eyes and mouth → arms → props and effects. A `Pose` picks the expression, arm poses and
offsets (breathing, head bob, foot tap), plus the user's hairstyle (`hair`) and outfit style
(`style`). States show what the agent does through poses, props and effects only, never
through the outfit, so they read the same in every look.

### The user's look

| Choice | Where it is drawn |
|--------|-------------------|
| Hairstyle: `tousled`, `neat`, `bob`, `spiky`, `ponytail`, `long`, `buzz`, `curly` | `hair.HEADS`; every head shares the face (checked by the generator). Long hair and the ponytail also have hair behind the body (`hair.BACK`), stamped first |
| Outfit style: `hoodie`, `tshirt`, `cardigan`, `jacket` | `parts.TORSOS`, and `parts.arm_for` (cuff colour; bare forearms in a T-shirt) |
| Face: eye shape (`round`, `sleepy`, `sparkle`), brows (`none`, `soft`, `bold`), blush, freckles, beard | `character/face.py`: one layer each. Eye shapes replace only open eyes; expressions stay shared. A fringe can hide the brows (`brows_hidden` in the JSON) |
| Accessories: `hat`, `crown`, `bandana`, `cat_ears`, `bow`, `flower`, `headphones`, `glasses`, `earrings`, `scarf`, `bowtie`, `necklace`, `cape`, `backpack`, `wings` | `character/accessories.py`: one or two layers each (the cape, backpack and wings have a back layer), drawn per frame from the pose. `EXCLUSIVE` groups are worn one at a time: hat, crown, bandana and cat ears; scarf, bow tie and necklace |
| The bed: headboard (`planks`, `arch`, `spindles`, `cozy`, `castle`, `canopy`, `cloud`), quilt pattern (`diamonds`, `stripes`, `checks`, `dots`, `stars`, `plain`), decorations (`lights`, `bunting`, `mobile`, `teddy`), an effect around it (`none`, `fireflies`, `stars`, `snow`) | `character/bed.py`: the pillow, quilt and frame are in the body sheet; headboards and hanging decorations are back layers, patterns, the teddy and effects front layers, drawn only in bed frames. `Pose.tick` (the frame's place in the loop) makes lights twinkle, flags flutter, the mobile sway and the effects move |
| Colours | `palette.SLOTS`: each slot (hair, skin, eyes, outfit, trim, pants, shoes, beard, every accessory, and the bed's frame, quilt, quilt pattern and pillow) has its own base, shadow, highlight and outline keys. Accessory art uses the roles `!@#$`, translated to each accessory's keys. New accessories go at the end of `ACCESSORY_COLOURS`, so the keys of the others never move |

The generator writes one indexed body sheet per hairstyle × outfit style and one per face,
accessory or bed layer (`look/spa-layer-*.png`), plus `spa-appearance.json`, and removes look sheets it
no longer writes. The companion paints them with the user's colours. It derives the shadow,
highlight and outline from the chosen colour with the same offsets the default shades have, and
keeps the hand-tuned defaults when a colour is not changed. The generator also checks that the
beanie covers every hairstyle's crown and that the palette stays within 256 keys.

Arms are drawn for the left side of the screen; `flip=True` mirrors them to the right.

## Editing

1. Change a grid or a state function, run the generator, look at the result in
   [../dev/sprite-preview.html](../dev/sprite-preview.html).
2. Keep frame 0 of every state a good still image: reduced-motion mode shows only frame 0.
3. Commit the source and the regenerated exports together.

Rules from ADR-0021: original art only, no copying or tracing from existing games or
characters; state animations must only ever be driven by real agent events.
