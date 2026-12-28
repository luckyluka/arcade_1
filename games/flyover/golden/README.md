# FLYOVER G0 golden baseline

Baseline of the current game renderer: four biome variants, 600 headless
frames each, with the same fixed scripted input (`input.txt`, derived from
the first 600 frames of `demo_input.txt`).

Each biome has:

- a per-frame hash file (`<biome>.txt`) in the CLI `arcade1 golden` format:
  `frame N hash=0x... fb=0x...` for frames 0..599;
- PNG captures of frames `0`, `150`, `300`, and `599`
  (`<biome>_0000.png`, `<biome>_0150.png`, `<biome>_0300.png`,
  `<biome>_0599.png`).

## Biome selection switch

The game has no runtime or input mechanism to select a biome for a whole
session; without a switch the first 600 frames are always stratosphere.
`compare.py` therefore builds each biome from an isolated temporary copy of
`games/flyover/flyover.c` and inserts a build-time-only switch inside
`biome_of()`:

```c
#define G0_BIOME <0..3>   /* prepended in the temporary copy only */
static int biome_of(int a)
{
#ifdef G0_BIOME
    (void)a;
    return G0_BIOME;
#else
    ...
#endif
}
```

The repository's `flyover.c` is never modified. No gameplay code changes in
a normal build; the define only exists in the temporary build copy.

Biome ids: 0 = sky, 1 = farmland, 2 = forest, 3 = stratosphere.

## Compare

```sh
python3 games/flyover/golden/compare.py
```

The script rebuilds the four biome variants in a temp directory, reruns 600
frames for each, compares every frame hash and every baseline PNG, and exits
nonzero on a mismatch. It prints the first differing frame and writes diff
images to `build/golden_diff/` (changed pixels red, unchanged pixels dimmed
baseline). Python standard library only.

Baselines are only valid from a clean checkout. `compare.py` refuses to run
if `git status` shows uncommitted changes under the source tree (including
untracked files); pass `--allow-dirty` only for local experiments.

To regenerate the baseline after an intentional renderer change:

```sh
python3 games/flyover/golden/compare.py --write
```
