# ArcForge for Artists and Game Designers

ArcForge is a deterministic asset compiler for making ARCADE-1 pixel art.
It does not draw from a prompt or invent shapes. You compose a character from
a **body plan**, a set of **recipes** (headgear, weapons, armor, capes, and
other parts), and a **style pack**.

The result is a set of PNG frames, a spritesheet, and an atlas describing
the animation rows and timing.

ArcForge is useful for:

- character libraries,
- enemies and NPC variants,
- palette changes,
- idle/walk/attack previews,
- deterministic recreation of the same asset,
- structural checks before a visual review.

ArcForge does not decide whether art looks good. It guarantees that the
document is valid, the parts fit the canvas, the palette is in budget, and
the exported pixels are deterministic. You decide whether the silhouette,
face, pose, proportions, and combination look right.

## The mental model

```text
style pack
    |
body plan -> recipes/parts -> custom .px fragments
    |
rendered frames -> spritesheet -> atlas.json
```

The body plan defines the skeleton, parts, size, and named anchors. Recipes
attach geometry to those anchors. A custom `.px` fragment is the escape
hatch for artwork that no existing recipe can express.

Use the hierarchy in this order:

1. Existing archetype
2. Existing recipe
3. Existing recipe parameter
4. `.px` fragment
5. A proposed new recipe
6. A proposed new archetype

Do not create a new archetype simply to recolor or slightly resize an
existing character.

## Before editing

Build the tool once:

```bash
cd arcforge
make
```

The shipped executable is `build/arcforge`. It is preferable to use this C
tool for validation and rendering. The Python tool remains the reference
oracle.

For a general discovery command:

```bash
build/arcforge list archetypes
build/arcforge list recipes
build/arcforge list styles
```

Describe exactly what you want to compose:

```bash
build/arcforge describe archetype humanoid_hero
build/arcforge describe recipe helmet_closed
build/arcforge describe style arcade_16
```

Read the description, anchors, parameters, ranges, slot, and compatibility
before changing a document.

## The asset document

An asset is a JSON file in `examples/`. The smallest useful structure is:

```json
{
  "arcforge": "2.0",
  "asset": {
    "id": "enemy.blue_scout",
    "type": "character",
    "version": "1.0.0",
    "description": "A small blue enemy scout."
  },
  "target": {
    "profile": "arcade1-draft",
    "canvas": [32, 32]
  },
  "style_pack": "arcade_16",
  "archetype": {
    "name": "humanoid_hero",
    "params": {
      "armor_ramp": "blue",
      "skin_ramp": "skin"
    }
  },
  "features": [
    "boots_heavy",
    {
      "recipe": "helmet_closed",
      "params": {
        "visor": "gold",
        "crest": true
      }
    }
  ],
  "animations": {
    "idle": { "template": "idle_breathe" },
    "walk": { "template": "walk_cycle" },
    "attack": { "template": "attack_slash" }
  },
  "tests": [
    { "assert": "dimensions", "expected": [32, 32] },
    { "assert": "palette_size", "max": 16 },
    { "assert": "bbox_margin", "min": 0 },
    { "assert": "anchor_inside_canvas", "anchor": "hand_r" },
    { "assert": "root_stable", "max": 0 },
    { "assert": "frame_count", "max": 16 }
  ]
}
```

Only the fields supported by the compiler are executable. Text in
`description` or `metadata` does not control the art.

Copy an existing asset close to your goal, rather than writing every field
from memory:

```bash
cp examples/hero.iron_knight.json examples/my_character.json
```

Then change the id, archetype parameters, features, and tests as needed.

## Discovery and selection

Start with:

```bash
build/arcforge list archetypes
build/arcforge list recipes
build/arcforge list styles
```

Then inspect:

```bash
build/arcforge describe archetype humanoid_front_pilot
build/arcforge describe recipe cape_short
build/arcforge describe style arcade_16
```

The three important compatibility values are:

- `applies_to`: which archetypes accept the recipe,
- `requires_anchors`: which named points must exist,
- `slot`: where the recipe participates, preventing conflicting parts.

An anchor is a named attachment point such as `hand_r`, `headgear`,
`shoulder_l`, `shoulder_r`, `foot_l`, or `foot_r`. In a front view,
`hand_r` means the viewer's right hand.

Do not use pixel coordinates in recipe assets unless the recipe itself
defines fixed geometry for that exact archetype.

## Writing and checking an asset

### 1. Validate structure

```bash
build/arcforge validate examples/my_character.json
```

A PASS report has no errors. A FAIL report includes a stable `E_*` code,
JSON pointer, and often a `fix` that can be applied with a patch file.

### 2. Test the asset

```bash
build/arcforge test examples/my_character.json
```

`test` performs validation, rendering, and the assertions from the asset.
Useful assertions include:

| assertion | purpose |
|---|---|
| `dimensions` | exact output canvas |
| `palette_size` | maximum style-colour count |
| `feature_present` | named recipe was compiled |
| `bbox_margin` | object must have required canvas margin |
| `anchor_inside_canvas` | named anchors remain visible |
| `root_stable` | character origin must not jump |
| `frame_count` | upper or lower animation frame limits |
| `silhouette_area` | broad silhouette size range |

Tests are necessary but do not judge taste.

### 3. Render and look

```bash
build/arcforge render examples/my_character.json --out out/my_character --scale 10
```

Open:

```text
out/my_character/<asset_id>/preview.png
out/my_character/<asset_id>/spritesheet.png
out/my_character/<asset_id>/atlas.json
out/my_character/<asset_id>/<animation>_<frame>.png
```

Review the preview in this order:

1. **Silhouette**: recognizable at glance.
2. **Readability**: face, hands, weapon, and key clothing shapes separate.
3. **Palette**: no muddy or missing ramp tones.
4. **Anchors**: sword in hand, helmet on head, cape behind shoulders.
5. **Animation**: idle and walk remain stable; attack has a clear hit pose.

Also inspect at the intended export size. A helmet that looks clear at
10× may disappear at 16 px. Keep both a close preview and the real-size
preview.

## Adjusting a character

Change one concept at a time:

- palette: change a ramp parameter,
- size: change the archetype `size`,
- proportion: use a proportion preset or a 2.1 derived variant,
- equipment: change the feature list,
- equipment tuning: change the recipe parameter,
- artwork not representable by recipes: add a `.px` fragment,
- repeated geometry across many assets: propose a new recipe.

After each change, run:

```bash
build/arcforge validate examples/my_character.json
build/arcforge test examples/my_character.json
build/arcforge render examples/my_character.json --out out/my_character --scale 10
```

Then look at the result again.

## Palette and style packs

A style pack defines:

- outline rule,
- ramp family,
- 3-, 4-, or 5-tone shading,
- maximum color count,
- minimum feature size,
- light direction, if applicable.

Use ramp names such as `steel`, `red`, `blue`, `gold`, and `skin` instead
of inventing direct RGB values.

Suggested starting styles:

- `arcade_16`: baseline chunky 16-color art,
- `platformer_24`: side-view/level-1 cast palette,
- `shaded_15`: detailed shaded 96 px sprites.

Changing only the style pack can be a quick visual comparison:

```json
"style_pack": "platformer_24"
```

Keep a recipe attached to the ramp names that its archetype supports.

## Animations

The asset document chooses named templates:

```json
"animations": {
  "idle": { "template": "idle_breathe" },
  "walk": { "template": "walk_cycle" },
  "attack": { "template": "attack_slash" }
}
```

The archetype supplies the available template names and frame behavior.
Use `describe archetype <name>` to see them.

The rendering output includes:

- `base.png`,
- `<animation>_<frame>.png`,
- `spritesheet.png`,
- `atlas.json`.

The atlas records:

- cell size,
- pivot,
- animation row,
- frame count,
- FPS,
- looping,
- hit frames,
- anchors.

To make a GIF preview of exported frames:

```bash
python3 tools/preview_animation.py \
  out/my_character/<asset_id> --scale 16
```

The default preview scale is 16× with nearest-neighbor pixel scaling.
The preview script is a viewing aid, not a separate animation format.

## Spritesheets

The exported spritesheet is already laid out as a 56×56 or archetype-sized
grid. Each animation is a row:

```text
row 0: base, idle
row 1: walk
row 2: attack
```

Use `atlas.json` rather than guessing positions. The atlas is deterministic
and should be read by a host tool or game converter.

Do not manually edit PNG output and expect the JSON asset to remain the
source of truth. If a visual change is intentional, adjust the asset or
recipe, rerender, and regenerate.

## Goldens

A golden stores the expected frame hashes for an asset. It protects a
renderer or asset change from silently changing pixels.

For a new scratch asset:

```bash
build/arcforge golden examples/my_character.json
```

The missing-golden diagnostic is expected. It is not a reason to mark a
failed review as approved.

After a rendered-and-looked intentional change:

```bash
build/arcforge render examples/my_character.json --out out/my_character --scale 10
build/arcforge golden examples/my_character.json --update
make check
```

Place new library goldens in `tests/golden_lib/`, not in the existing
`tests/golden/` regression. Existing goldens are untouchable unless an
intentional card explicitly changes game behavior or assets.

Never update a golden just to make a test pass. Look at the preview first,
name the visual change, and update only if the change is accepted.

## Building a reusable library block

For a new part, use the checklist in [RECIPES.md](RECIPES.md):

1. Choose a slot and body plan.
2. Choose anchors.
3. Define measurable parameters and ranges.
4. Draw only the geometry needed for the part.
5. Add defaults and extreme parameter examples.
6. Lint every parameter combination.
7. Render at real export size.
8. Record a visual accept/reject review.

A good recipe:

- names an exact anchor,
- follows that anchor during animation,
- has one purpose,
- accepts finite parameters,
- works at every declared size,
- uses ramp tones instead of hard-coded RGB,
- does not duplicate another recipe.

If a part cannot be described safely with the existing shapes or anchors,
do not invent a fake field. Use a `.px` fragment or propose a registry
extension to the owner.

## Custom `.px` fragments

Use a `.px` fragment when a recipe is too rigid for a recognizable
hand-authored detail.

The fragment workflow is:

1. Author or import the pixel fragment.
2. Choose an existing anchor.
3. Add it to the asset's `custom` list.
4. Validate and render.
5. Inspect the result on the preview sheet.

The exact `.px` format is documented in [PX_FORMAT.md](PX_FORMAT.md).

The custom fragment belongs to a real asset and stays visible at the
anchor; it is not metadata or free-text guidance.

## Fixed 96 px rig workflow

For a large shaded hero such as a knight or mage, the short rig workflow
is often faster than editing the 1,000-line generated archetype directly.

Read [RIG.md](RIG.md), copy a known rig, edit it in `staging/`, and run:

```bash
python3 tools/rig_build.py staging/<name>.rig.json
```

The output tells you whether the rig passes validation and gives a
`PREVIEW:` path. Open that image and adjust the rig shapes. Do not manually
edit `schema/` or `tools/`.

When an owner accepts the look:

```bash
python3 tools/rig_build.py staging/<name>.rig.json --accept
```

That path adds the generated archetype through the library acceptance
tool. Existing staging files are owner-owned work until the owner explicitly
approves a merge or deletion.

## Deterministic simulation/world use

For a world or roguelike roster, generate assets outside the ARCADE-1 guest:

```text
seed
  -> body plan
  -> proportion
  -> selected recipes
  -> palette
  -> ArcForge JSON
  -> compile/render
  -> cache spritesheet and atlas
  -> spawn world entity
```

Store the seed and the chosen variant. The same seed should rebuild the same
appearance. Cache spritesheets for entities; do not recompile a character
every frame.

On the console, play exported frames by a machine-frame timer. Idle/walk/
attack timing should come from the atlas's FPS and durations, not host
wall-clock time.

The existing seeded generator is:

```bash
build/arcforge gen --n 60 --seed 4107 --out out/gen
```

Open `out/gen/sheet.png`. Individual JSON files are deterministic generation
samples, not a final game character catalog.

## Review checklist

Before calling a character or recipe acceptable, confirm:

- [ ] Archetype and recipe names exist.
- [ ] Every recipe applies to this archetype.
- [ ] Every required anchor exists.
- [ ] Parts do not conflict on the same slot.
- [ ] The canvas contains every frame.
- [ ] The palette stays inside budget.
- [ ] Idle is stable.
- [ ] Walk keeps feet and origin stable.
- [ ] Attack reads clearly and no weapon arm is merged into the torso.
- [ ] The part remains readable at export size.
- [ ] The combination is readable, not just the body alone.
- [ ] A real person inspected the preview.

If only the tests pass, the asset is not necessarily visually complete.

## Useful commands

```bash
# Discover
build/arcforge list
build/arcforge list archetypes
build/arcforge list recipes
build/arcforge list styles

# Inspect
build/arcforge describe archetype humanoid_front_pilot
build/arcforge describe recipe helmet_closed
build/arcforge describe style arcade_16

# Create
build/arcforge validate examples/my_character.json
build/arcforge test examples/my_character.json
build/arcforge render examples/my_character.json --out out/my_character --scale 10
build/arcforge golden examples/my_character.json
build/arcforge golden examples/my_character.json --update

# Preview exported frames
python3 tools/preview_animation.py \
  out/my_character/<asset_id> --scale 16

# Generate samples
build/arcforge gen --n 60 --seed 4107 --out out/gen

# Whole regression
make check
make spec-check
```
