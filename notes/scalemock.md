# S0: scale mock

Offline composites only. No changes to `games/flyover/` or the VM.
Script: `spritegen/scalemock.py` (run `python3 spritegen/scalemock.py`).
Outputs are under `work/scalemock/` (untracked): `mock_24.png`,
`mock_36.png`, `mock_48.png`, `sheet.png`, and
`reference_aero_fighters_level4.png` beside the mocks. Two runs produced
byte-identical PNGs.

## Scene

Same scene at all three scales: farm tile ground rendered from the HEAD
`bg_tiles_assets.h` using `draw_ground()`'s scroll maths (`scroll = 512`,
30x18 tiles covering 960x540), the game HUD bar (score/lives/wave/bomb/HP/
alt + 5x7 font from HEAD), 10 enemies (all nine fleet kinds plus one extra
diver), 5 player bolts, 8 enemy needles, 3 pickups, and the player ship
bottom-centre. Ship sprites are the HEAD half-size RGBA arrays; effects
are the HEAD 8-bpp frames. All other sprites are nearest-neighbour scaled
by the same factor as the player.

At HEAD the player sprite is 39x64 px (4.06% of 960 wide on canvas) while
the legacy gameplay box is `PLAYER_W = 24`. The mock scales the existing
art to the card's literal widths of 24, 36 and 48 px.

## Findings

| target ship width | % of 960 | scale from 39 px | player height | enemy width range | player bolt (visual) | enemy needle (visual) | pickup orb (visual) |
|---|---|---|---:|---|---|---|---|
| 24 px | 2.50% | 0.62x | 39 px | 23-37 px | 7x23 px | 3x33 px | 13x13 px |
| 36 px | 3.75% | 0.92x | 59 px | 35-55 px | 9x35 px | 3x49 px | 21x21 px |
| 48 px | 5.00% | 1.23x | 79 px | 47-74 px | 13x47 px | 5x67 px | 27x27 px |

- **Clutter / enemy fit:** the fixed 10-enemy scene has a minimum enemy-to-
  enemy edge gap of 87 px (24), 67 px (36) and 47 px (48); enemy bounding
  boxes cover 2.5%, 5.7% and 10.1% of the 960x508 playfield. Visually:
  - 24 px: very spacious; 20+ mixed enemies would fit without crowding,
    but ships read as small icons and lose character.
  - 36 px: comfortable; ~14-16 mixed enemies fit before the playfield
    feels busy.
  - 48 px: 10 enemies still do not overlap and remain readable, but the
    fleet dominates the ground; ~10-12 is the comfortable ceiling.
- **Bullet readability:** at 24 px the 3 px-wide enemy needle is thin but
  still visible against the muted ground; player bolts are clear. At
  36 px both bolts (9x35) and needles (3x49) read cleanly. At 48 px they
  are very readable (13x47 and 5x67) but long needles start covering
  more enemy/ground detail. HUD text is unscaled in all three.
- **Reference comparison:** `spritegen/ref/aero_fighters_level4.pn.jpg`
  is 640x448 (not 16:9); its player ship is roughly 40-45 px wide, about
  6-7% of frame width (roughly 60-67 px equivalent at 960). It is placed
  native at 1:1 letterboxed in the sheet and decoded beside the mocks.
  None of the three mocks is quite as large as the reference ship; 48 px
  is closest, 36 px is the middle ground, and 24 px matches the legacy
  gameplay box exactly.

No scale was chosen here; T1 waits on the user's pick.
