# A restart inherited the last run's ground structures (card 11.4)

**Date:** 2026-12-21 · **Game:** `games/flyover` · **Status:** fixed in
the 11.4 commit; this is the measurement behind it.

## The premise that was wrong

`pools_clear()` — the reset every game start, attract loop and
quit-to-title goes through — cleared foes, shots, booms, drops and
ground *objects*, but not the authored multi-part structures
(`gstructs[]`). The comment that used to sit next to the object loop
said:

> Parts stay as they are; the parent's st hides them all.

Two claims in that sentence, and a measurement contradicted both:

1. **The parent does not hide the structure from the observables.**
   `gst_alive` counts parents with `st == 1` directly, so a restart
   inherited the previous run's structure as *alive*.
2. **The parts are not hidden either.** `gst_parts_alive` counts
   `parts[p].st == 1` for `p < nparts` **without looking at the
   parent**, so a cleared parent with live parts reports a non-zero
   count for structures that are not on screen. Worse: with the parent
   cleared and the parts left up, `gstructs_update()` skips the whole
   entry (`st != 1`), so those parts never scroll away — they freeze at
   their last position for the rest of the session.

## Method

The bug needs a structure alive at the moment of a restart, and the
authored airstrip only spawns at `dist 22200` (11 100 flying frames ≈
3 minutes of play) — no probe survived that long. So the measurement
used a **temporary harness**, reverted before the commit: a
`dist == 1200` spawn of `GST_AIRSTRIP` at the top of `flight()`.

Probe input (`--input`, frames abbreviated):

```text
0 9 none
10 11 start        # title -> select
12 13 a            # launch
14 699 none        # park; the airstrip spawns at dist 1200 (f~612)
700 701 start      # pause while it is on screen
710 711 b          # B while paused -> quit to the title
730 731 start      # attract -> select
740 741 a          # launch a second game
742 1400 none
```

`build/arcade1 run … --var-every 10 --vars
state,gst_alive,gst_parts_alive,gst_spawned_airstrip,dist`, three
builds: (A) the fix as first written (parent only), (B) no `gstruct`
clear at all, (C) the fix as shipped (parent **and** parts).

## Results

| frame | where | A parent only | B no clear | C shipped |
|---|---|---|---|---|
| 700 | flying, structure on screen | `gst_alive=1 parts=4` | `1 / 4` | `1 / 4` |
| 710 | first attract frame after the B-quit | `0 / 4` | `0 / 4` | **`0 / 0`** |
| 720 | attract | `0 / 4` | **`1 / 4`** | `0 / 0` |
| 730 | ship select | `0 / 4` | **`1 / 4`** | `0 / 0` |
| 750 | **the next game**, 10 frames in | `0 / 4` | **`1 / 4`** | `0 / 0` |
| 1000 | the next game, 260 frames in | `0 / 4` | **`1 / 4`** | `0 / 0` |
| 1050 | the next game | `0 / 4` | `0 / 1` | `0 / 0` |
| 2650 | the next game | `0 / 4` | `0 / 1` | `0 / 0` |

- **B (the bug):** the ghost airstrip stays `gst_alive=1` through the
  attract, the select screen and **280 frames (4.7 s) of the next
  game**, and only then scrolls off `SCREEN_H + 60`. Its last part
  never clears: `gst_parts_alive` reads `1` at f2650 and would read `1`
  forever. It is drawn and collidable the whole time — nothing else
  resets `gstructs[]`.
- **A (parent only):** `gst_alive` is honest from f710 on, but
  `gst_parts_alive` reports `4` from f710 to f1100+ — the frozen-parts
  failure above, which is *worse* than B in that one counter because
  the parts can no longer scroll away to clear themselves.
- **C (shipped):** both counters read `0` from the first frame after
  the quit, through the attract, the select and the whole next game.

## The fix

In `pools_clear()`:

```c
for (i = 0; i < GST_MAX; i++) {
    gstructs[i].st = 0;
    for (p = 0; p < GPART_MAX; p++)
        gstructs[i].parts[p].st = 0;
}
```

`nparts` is left alone — `gstruct_init()` rewrites it on the next
spawn, and with every `part.st = 0` the `gst_parts_alive` loop finds
nothing to count. Drawing and collision were already gated on the
parent, so nothing visible changed: the inputless smoke's `fb hash`
is identical for the A and C builds (`0xDE83E70ED335AEAC`).

**Rule learned:** an observable counter is part of the contract. A
comment that says "X hides Y" has to be true for *every* `--vars`
reader, not just for the draw pass.
