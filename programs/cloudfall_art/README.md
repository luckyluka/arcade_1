# Cloudfall asset pipeline

Cloudfall's visual source is the ArcForge `pixel_sprite` archetype and the
palette-role `.px` fragments in `arcforge/examples/fragments/cloudfall/`.
The fragment generator is deterministic and uses only the Python standard
library.

From the repository root:

```sh
/usr/bin/python3 programs/cloudfall_art/gen_fragments.py
make -C arcforge/c
./arcforge/build/arcforge validate arcforge/examples/cloudfall_assets.json
./arcforge/build/arcforge test arcforge/examples/cloudfall_assets.json
./arcforge/build/arcforge render arcforge/examples/cloudfall_assets.json \
  --out programs/cloudfall_art/rendered
/usr/bin/python3 programs/cloudfall_art/make_contact_sheet.py
/usr/bin/python3 tools/arc1_assetc.py \
  --assets programs/cloudfall_art/cloudfall_assets.json \
  --out-dir programs --report
```

The labeled contact sheets are `contact_sheet.png` (native pixels) and
`contact_sheet_3x.png` (nearest-neighbor). The same export step creates
horizontal explosion and HUD digit strips consumed by `arc1-assetc`.

The fragments use the existing `arcade_16` palette and outline. No ArcForge
library gap was needed for this roster; the new archetype provides a
dimension-parameterized host for authored pixel fragments.
