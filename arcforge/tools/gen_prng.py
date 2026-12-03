#!/usr/bin/env python3
"""Generate the M5.5 spec'd PRNG (ROADMAP M5.5: PRNG is spec'd, not borrowed).

Writes two byte-deterministic artifacts from ONE formula:

  c/gen/prng.h          -- what the shipped C tool compiles (cmd.c's
                           `gen`); `arcforge gen` never calls
                           random.Random, libm or any other source of
                           entropy.
  tests/prng_vectors.json-- seeds, a fixed op script and the exact
                           outputs, for tests and tooling.

The formula (SplitMix64, integer-only, every step mod 2^64):

  seed   s = (uint64_t) seed                  (two's complement)
  next   s += 0x9E3779B97F4A7C15; z = s;
         z = (z ^ z >> 30) * 0xBF58476D1CE4E5B9;
         z = (z ^ z >> 27) * 0x94D049BB133111EB;
         return z ^ z >> 31
  below  unbiased r in [0, n), n >= 1: accept next() r when
         r < 2^64 - (2^64 mod n)  [2^64 mod n == 0: accept all]
  randint(lo, hi)   lo + below(hi - lo + 1)    (lo <= hi)
  flip   below(2) == 1
  roll60 below(100) < 60
  shuffle  Fisher-Yates: for i = n-1 down to 1: swap(i, below(i+1))
  choice   below(len(options)) -- the caller indexes its own array

The oracle tools/gen_assets.py runs this same Prng class (it no longer
imports random), so both tools share the formula rather than trusting
two implementations of somebody else's. tests/test_m55_gen.py pins all
three views -- c/gen/prng.h executed by tests/prng_harness.c, this
module, and the JSON vectors -- equal.

Usage:
  python3 tools/gen_prng.py          # write both files
  python3 tools/gen_prng.py --check  # verify, write nothing, rc=1 if stale

No timestamps, no randomness: the output depends only on the formula.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADER_PATH = ROOT / "c" / "gen" / "prng.h"
VECTORS_PATH = ROOT / "tests" / "prng_vectors.json"

GAMMA = 0x9E3779B97F4A7C15
MIX1 = 0xBF58476D1CE4E5B9
MIX2 = 0x94D049BB133111EB
MASK = (1 << 64) - 1

SPEC = ("s += 0x9E3779B97F4A7C15; z = s; "
        "z = (z ^ z >> 30) * 0xBF58476D1CE4E5B9; "
        "z = (z ^ z >> 27) * 0x94D049BB133111EB; z ^ z >> 31 "
        "(all mod 2^64); below(n): accept r < 2^64 - (2^64 mod n); "
        "randint = lo + below(hi - lo + 1); flip = below(2) == 1; "
        "roll60 = below(100) < 60; shuffle: i = n-1..1, swap(i, below(i+1))")

# The fixed seeds and op script of record. tests/prng_harness.c mirrors
# them literally; test_m55_gen.py fails if the two ever drift.
SEEDS = [0, 1, -1, 42, 4093, 65537]
OPS = (
    [["next"]] * 16
    + [["below", 2]] * 4
    + [["below", 7]] * 4
    + [["below", 100]] * 6
    + [["randint", 3, 17]] * 4
    + [["choice", 5]] * 4
    + [["shuffle", 5]] * 4
    + [["flip"]] * 4
    + [["roll60"]] * 6
)


class Prng:
    """The spec'd PRNG. One formula, integer-only, identical to
    c/gen/prng.h -- never random.Random (M5.5)."""

    def __init__(self, seed):
        self.s = seed & MASK

    def next_u64(self):
        self.s = (self.s + GAMMA) & MASK
        z = self.s
        z = ((z ^ (z >> 30)) * MIX1) & MASK
        z = ((z ^ (z >> 27)) * MIX2) & MASK
        return (z ^ (z >> 31)) & MASK

    def randbelow(self, n):
        """Unbiased integer in [0, n), n >= 1."""
        rem = (1 << 64) % n
        cap = (1 << 64) - rem
        while True:
            r = self.next_u64()
            if rem == 0 or r < cap:
                return r % n

    def randint(self, lo, hi):
        if hi < lo:
            raise ValueError("empty range for randint")  # the oracle's
        return lo + self.randbelow(hi - lo + 1)

    def choice(self, seq):
        if not seq:
            raise IndexError("cannot choose from an empty sequence")
        return seq[self.randbelow(len(seq))]

    def flip(self):
        return self.randbelow(2) == 1

    def roll60(self):
        return self.randbelow(100) < 60

    def shuffle(self, xs):
        for i in range(len(xs) - 1, 0, -1):
            j = self.randbelow(i + 1)
            xs[i], xs[j] = xs[j], xs[i]


def walk(p, ops):
    """Run the op script on an ALREADY-SEEDED Prng, collecting outputs.

    The script itself lives in OPS (one authority for this file, the
    vectors JSON and the harness) -- callers seed one Prng per run.

    `next` outputs are uint64 and about half of them exceed int64.
    JSON has no unsigned 64-bit integer, and tests/prng_vectors.json
    lives in tests/ -- the corpus BOTH M4.1a (test_c_json.py) and M4.1b
    (test_schema_parity.py) walk with the contract "every checked-in
    JSON file parses identically in C and Python (the corpus stays
    within int64)". So the raw outputs are recorded as decimal
    STRINGS; every other op's output is small enough to stay a JSON
    number. The harness prints them quoted too, so the three-way match
    (header == vectors == Python == C harness) is unchanged."""
    out = []
    for op in ops:
        k = op[0]
        if k == "next":
            out.append(str(p.next_u64()))
        elif k == "below":
            out.append(p.randbelow(op[1]))
        elif k == "randint":
            out.append(p.randint(op[1], op[2]))
        elif k == "choice":
            out.append(p.randbelow(op[1]))
        elif k == "shuffle":
            xs = list(range(op[1]))
            p.shuffle(xs)
            out.append(xs)
        elif k == "flip":
            out.append(p.flip())
        elif k == "roll60":
            out.append(p.roll60())
        else:
            raise ValueError(f"unknown op {op!r}")
    return out


def vectors_doc():
    runs = []
    for s in SEEDS:
        runs.append({"seed": s, "out": walk(Prng(s), OPS)})
    return {"spec": SPEC, "seeds": list(SEEDS),
            "ops": [list(o) for o in OPS], "runs": runs}


def header_bytes():
    lines = [
        "/* prng.h -- GENERATED by tools/gen_prng.py. DO NOT EDIT.",
        " *",
        " * The M5.5 spec'd PRNG behind `arcforge gen`: ONE integer formula,",
        " * no libm, no random.Random -- byte-identical in C and Python (the",
        " * oracle tools/gen_assets.py runs tools/gen_prng.py's Prng).",
        " *",
        " *   seed    s = (uint64_t) seed                (two's complement)",
        " *   next    s += 0x9E3779B97F4A7C15; z = s;",
        " *           z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9;",
        " *           z = (z ^ (z >> 27)) * 0x94D049BB133111EB;",
        " *           z ^ (z >> 31)                      (every step mod 2^64)",
        " *   below   unbiased r in [0, n), n >= 1: accept next() r when",
        " *           r < 2^64 - (2^64 mod n)   [2^64 mod n == 0: accept all]",
        " *   randint lo + below(hi - lo + 1)            (lo <= hi)",
        " *   flip    below(2) == 1",
        " *   roll60  below(100) < 60",
        " *   shuffle Fisher-Yates: for i = n-1 down to 1: swap(i, below(i+1))",
        " *   choice  below(len(options)) -- the caller indexes its own array",
        " *",
        " * An empty option list is the oracle's IndexError: the caller",
        " * proves n >= 1 first and exits 1 with empty stdout when it cannot.",
        " * Vectors: tests/prng_vectors.json; tests/prng_harness.c executes",
        " * them and tests/test_m55_gen.py pins header == JSON == Python.",
        " * Regenerate: python3 tools/gen_prng.py (add --check to verify).",
        " */",
        "#ifndef ARCFORGE_GEN_PRNG_H",
        "#define ARCFORGE_GEN_PRNG_H",
        "",
        "#include <stddef.h>",
        "#include <stdint.h>",
        "",
        "typedef struct { uint64_t s; } af_prng;",
        "",
        "static inline void af_prng_seed(af_prng *p, int64_t seed) {",
        "    p->s = (uint64_t)seed;",
        "}",
        "",
        "static inline uint64_t af_prng_next(af_prng *p) {",
        "    p->s += 0x%016XULL;" % GAMMA,
        "    uint64_t z = p->s;",
        "    z = (z ^ (z >> 30)) * 0x%016XULL;" % MIX1,
        "    z = (z ^ (z >> 27)) * 0x%016XULL;" % MIX2,
        "    return z ^ (z >> 31);",
        "}",
        "",
        "/* n >= 1; a caller whose option list is empty must exit 1 instead",
        " * (the oracle's IndexError) -- never call this with n == 0. */",
        "static inline uint64_t af_prng_below(af_prng *p, uint64_t n) {",
        "    uint64_t rem = (~UINT64_C(0) % n + 1) % n;  /* 2^64 mod n */",
        "    uint64_t cap = ~UINT64_C(0) - rem + 1;   /* 2^64 - rem; 0 iff rem 0 */",
        "    for (;;) {",
        "        uint64_t r = af_prng_next(p);",
        "        if (rem == 0 || r < cap) return r % n;",
        "    }",
        "}",
        "",
        "static inline int64_t af_prng_randint(af_prng *p, int64_t lo,",
        "                                      int64_t hi) {",
        "    return lo + (int64_t)af_prng_below(p, (uint64_t)(hi - lo) + 1);",
        "}",
        "",
        "static inline int af_prng_flip(af_prng *p) {",
        "    return af_prng_below(p, 2) == 1;",
        "}",
        "",
        "static inline int af_prng_roll60(af_prng *p) {",
        "    return af_prng_below(p, 100) < 60;",
        "}",
        "",
        "/* Fisher-Yates over n elements of esz bytes; n < 2 draws nothing. */",
        "static inline void af_prng_shuffle(af_prng *p, void *base, size_t n,",
        "                                   size_t esz) {",
        "    unsigned char *b = (unsigned char *)base;",
        "    for (size_t i = n; i-- > 1; ) {",
        "        size_t j = (size_t)af_prng_below(p, i + 1);",
        "        if (j == i) continue;",
        "        for (size_t k = 0; k < esz; k++) {",
        "            unsigned char t = b[i * esz + k];",
        "            b[i * esz + k] = b[j * esz + k];",
        "            b[j * esz + k] = t;",
        "        }",
        "    }",
        "}",
        "",
        "#endif  /* ARCFORGE_GEN_PRNG_H */",
    ]
    return ("\n".join(lines) + "\n").encode("ascii")


def vectors_bytes():
    return (json.dumps(vectors_doc(), indent=2) + "\n").encode("ascii")


def artifacts():
    return {HEADER_PATH: header_bytes(), VECTORS_PATH: vectors_bytes()}


def main(argv):
    written = artifacts()
    check = "--check" in argv
    stale = []
    for path, data in written.items():
        current = path.read_bytes() if path.exists() else None
        if current == data:
            status = "fresh"
        elif check:
            stale.append(path)
            status = "STALE"
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            status = "written"
        print(f"{status:8} {path.relative_to(ROOT)}")
    if stale:
        print("run: python3 tools/gen_prng.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
