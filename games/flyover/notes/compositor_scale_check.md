# Compositor Scale Check (F2 prerequisite)

Question: can the existing compositor render target effective sizes cleanly without source-art changes?

Compositor entry points available to the guest: `gfx_sprite8(x, y, img, w, h, bank, flags)` and `gfx_sprite4(...)`. Neither accepts a scale factor, clip rectangle, or transform. Drawing is strictly 1:1 texel-to-pixel.

Conclusion: NO. The existing rendering path cannot produce smaller effective sprites. Target sizes from `target_scale.md` (e.g. 8x8 diver, 12x12 sentry) require either (a) regenerated source assets at those pixel dimensions, or (b) a new compositor scale primitive (separate proposal, F10). Per F2 constraint, source artwork is not modified here; F1's targets are deferred to the asset-regeneration cards (F3+).

This card therefore delivers formation-composition changes only.
