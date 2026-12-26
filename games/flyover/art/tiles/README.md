# Tile overrides

Drop `art/tiles/<name>.png` here to replace the generated tile of that name.
Names come from `games/flyover/tile_registry.json` and `games/flyover/tiles.h`.

Rules enforced by `gen_bg_tiles.py`:

- PNG is 8-bit non-interlaced **RGBA**, exactly the active tile size
  (default 32x32);
- `ground` tiles must be fully opaque (alpha 255 everywhere);
- `overlay` tiles (stratosphere clouds) must have both transparent/translucent
  pixels and visible pixels;
- the name must exist in the registry; unknown names are rejected.

Then regenerate:

```sh
python3 games/flyover/gen_bg_tiles.py
python3 games/flyover/gen_bg_tiles.py --check
```
