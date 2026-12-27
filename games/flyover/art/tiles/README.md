# Tile overrides

Drop `art/tiles/<name>.png` here to replace the generated tile of that name.
Names come from `games/flyover/tile_registry.json` and `games/flyover/tiles.h`
(the registry's `_meta` entry lists hero sizes and animated frame sets).

Rules enforced by `gen_bg_tiles.py` / `jungle_tiles.py`:

- PNG is 8-bit non-interlaced **RGBA**, exactly the tile's pixel size:
  - normal and animated frame tiles: the active tile size (default 32x32);
  - hero tiles such as `jungle_hero_tower`: their full size (128x128 at the
    default 32 px tile size, i.e. a 4x4 multiple);
- `ground`/opaque tiles must be fully opaque (alpha 255 everywhere);
- alpha tiles (`decor`, `tall` and `overlay`: shadows, tree crowns,
  rooftop details, shoreline, banks, clouds, tall hero tiles) must have
  both transparent/translucent pixels and visible pixels;
- the name must exist in the registry; unknown names are rejected.

Then regenerate:

```sh
python3 games/flyover/gen_bg_tiles.py
python3 games/flyover/gen_bg_tiles.py --check
```

Jungle tile names follow `jungle_<material>_v<n>`,
`jungle_<low>_<high>_w<mask>` for the 16 corner Wang transitions,
`jungle_hero_tower`, and `jungle_water_anim_f0`..`f3` (period 12 frames).
The T2 kits (roads, buildings, trees, shoreline, banks, runway, parking) use
`jungle_road_*`, `jungle_bld_*`, `jungle_roof_*`, `jungle_tree_*`,
`jungle_shore_*`, `jungle_bank_cliff_*`, `jungle_runway_*` and
`jungle_parking_*`; `games/flyover/stamps.yaml` composes them into stamps
(`contact_sheet_jungle_stamps.png`) and `tools/stamp_paint.py` paints the
sample 30x18 map into a 960x540 screen mock.
