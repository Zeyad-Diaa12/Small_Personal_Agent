# ADR-0021: Companion character design direction

- **Status:** Accepted; §2 (sprite size) superseded by [ADR-0023](0023-companion-sprite-size.md)
- **Date:** 2026-11-30
- **Related:** Q-014; [vision §4](../vision.md), [ADR-0002](0002-license-apache-2.md) (license, DCO), [ADR-0011](0011-tool-description-format.md) (`companion_state`), [ADR-0013](0013-agent-event-contract.md) (events), [ADR-0014](0014-companion-ui-tauri.md) (Tauri)

## Context

The companion is SPA's visual identity. The initial inspiration is a small pixel-art human
character, like a retro video-game companion. Its animations must reflect real agent events,
stay light, and be unobtrusive.

## Decision

1. **Style:** pixel art.
2. **Size:** sprites drawn at **32×32 pixels**, displayed at integer scale (×2–×3, user
   adjustable) with nearest-neighbor rendering (no blurring).
3. **Character:** an **original, small humanoid with a neutral identity**, so it suits everyone.
   Customization (skins, colors, accessories) comes later through the same sprite-sheet format.
4. **States:**
   - **Core set for Phase 3:** idle, listening, thinking, planning, tool use, waiting,
     requesting approval, error/recovery, success, sleeping.
   - **Props and icons** cover the remaining vision states: magnifying glass (searching),
     miniature computer (computer use), documents/folders (file management), connection
     symbol (MCP).
   - The mapping from agent events and `companion_state` values to animations is defined in
     the companion code and documented alongside it.
5. **Art pipeline:** any editor that exports **sprite sheets with JSON metadata**; the
   Aseprite JSON format is the reference. Source files and exported sheets live in
   `companion/`. They are small and may be committed.
6. **Originality and license:** all art is original. No copying, tracing or ripping from
   existing games or characters. Art is licensed with the project (Apache-2.0) and
   contributions follow the DCO sign-off rules.
7. **Behavior rules:**
   - Animations are driven only by real agent events (ADR-0013).
   - Each state has a minimum display time to avoid flicker.
   - Idle animation runs at a reduced frame rate and pauses when hidden (ADR-0014 targets).
   - **Reduced-motion** mode and a **hide** option are available.
   - "Requesting approval" is noticeable but never blocks the user's work.
   - *Note (2026-12-01, first preview):* two kinds of animation are not agent states and are
     allowed because they are honest about their cause. **Reactions** answer only the user's
     own input (click, drag, right-click, the cursor returning). **Sleep** shows real
     inactivity: no task, no pending approval and no user input for the user-chosen time; an
     approval request always wakes the character and opens the chat.

## Consequences

- The design is cheap to produce and iterate on, and fits the resource targets.
- Final look, name and personality are refined during Phase 3 prototyping without a new ADR,
  as long as these rules hold.
- Revisit triggers: user testing shows 32×32 is too small to read states, or a different style
  serves the identity better.

**Note (2026-12-02): the user chooses the look.** The character can be customized in Settings →
Appearance. The user can choose:

- a hairstyle: tousled, neat or bob;
- an outfit style: hoodie, T-shirt, cardigan or jacket;
- the colours of skin, hair, eyes, outfit, trim, pants and shoes;
- accessories: a cape, a beanie, a scarf, glasses, and one colour for the cape, beanie and
  scarf.

Presets and Randomize are offered, and a live preview shows the unsaved look.

- **Honest companion:** agent states no longer change the outfit. Before, thinking and planning
  wore a cardigan and glasses, tool use a work vest, and success a gold jacket. A
  user-chosen look would have hidden those cues, or contradicted them when glasses are an
  accessory. Each state is now told apart only by its pose, props and effects:
  - thinking: hand at the chin, thought dots;
  - planning: notebook and bulb;
  - tool use: wrench and meter;
  - success: fist pump and sparkles.
- **How it is drawn:**
  - The art generator writes indexed sheets: one per hairstyle × outfit style, and one per
    accessory layer.
  - The companion paints them with the chosen colours and composes them once per look.
  - Hands and props stay in front of accessories. In bed only the beanie shows.
- **Where it is saved:** the choice lives in `companion.appearance` in the settings, validated
  by the core. It is presentation only and never changes what the agent may do.

**Note (2026-12-02): more looks.** The Appearance panel now has tabs (Body, Hair, Face, Outfit,
Accessories), presets shown as small sprites, Randomize with "keep shape" and "keep colours",
Undo, and a few preview backgrounds. The user can now also choose:

- five more hairstyles: spiky, ponytail, long, buzz and curly;
- face options: the shape of open eyes (round, sleepy, sparkle), brows, blush, freckles and a
  beard with its own colour (the hair's colour unless changed);
- six more accessories: a crown, a bandana, a bow, headphones, earrings and a backpack;
- a colour for each accessory, instead of one for all. A saved single accessory colour is given
  to every accessory when the settings are loaded.

- **Honest companion:** eye shapes change only open eyes. Blinking, sleeping, happy, dizzy and
  the other expression eyes stay the same in every look, so a look never hides what SPA is
  doing.
- **How it is drawn (a change from the plan):** the plan was to make hair a layer too. Hair
  stays in the body sheets, one per hairstyle × outfit style (32 sheets), because the
  finishing pass colours outlines from the pixels around them, and a separate hair layer
  would lose that. Face options and accessories are layers like before: 17 front layers and 2
  back layers, cut where hands and props are. The look sheets take about 0.7 MB in total.
- Hat, crown and bandana sit on the same spot, so only one of them can be worn at a time.

**Note (2026-12-06): livelier, and the user's own bed.** The character now has more ways to
answer the user, a quieter way to sit on the desktop, and a bed the user can change.

- **Reactions:** a click picks at random from poke, giggle, surprise, laugh, cheer and hearts,
  never the same one twice in a row. A pat picks between the pat and hearts. A drag picks
  between flailing and enjoying the ride, which loops until the mouse is let go.
- **Words of its own:** short lines from small pools for clicks, pats, dizziness, being carried,
  landing, going to bed and waking up, plus a remark now and then in a quiet moment. The
  setting "Says things" (never, sometimes, often) decides how often.
  - **Honest companion:** no line claims work. A quiet remark comes only while there is no
    task, approval, question, chat, menu or reaction. Real work is still shown only by real
    events.
- **Opacity:** the user can make the character see-through, from 30 to 100 percent. It turns
  solid under the mouse, while carried and when focused, so it never hides what it is
  showing when the user looks at it.
- **Sleep:** the bed scene now takes 8 frames:
  - slower breathing;
  - Z's drifting up in turn;
  - a snore bubble that grows and pops;
  - night colours with a soft glow behind the bed (still in reduced-motion mode).
- **The bed:** Settings → Appearance → Bed offers:
  - a headboard: planks, arch, spindles, cushioned, castle, canopy or cloud;
  - a quilt pattern: diamonds, stripes, checks, dots, stars or plain;
  - any of four decorations: fairy lights that twinkle, bunting that flutters, a star mobile
    that sways, a teddy bear;
  - one effect around the bed: fireflies, twinkling stars, snow or none. Effects never cover
    the face;
  - colours for the frame, the quilt, its pattern and the pillow.

  Headboards and hanging decorations are back layers. Patterns, the teddy and the effects are
  front layers. All are drawn only in bed frames, and each frame knows its place in the loop,
  so lights, flags, the mobile and the effects move. They show only during sleep, which is real
  idleness.
  Updated 2026-12-12: the walk to bed takes 0.35 to 1.3 seconds and the walk back 0.25 to 0.7,
  whatever the distance (it was up to 4 seconds each way). Nobody waits for the scene: only a
  click on the sleeping character gets the yawn, and Summon brings it straight to the cursor
  instead of to its old spot first.
- **Accessories:** five more, cat ears, a flower clip, a bow tie, a necklace and wings. Cat ears
  join the hat group. Scarf, bow tie and necklace form a second group, since they sit at the
  neck.
