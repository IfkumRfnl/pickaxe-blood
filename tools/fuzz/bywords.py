#!/usr/bin/env python3
"""`:/PATTERN` against the C library that git asks: patterns of the extended syntax and messages of several lines, in the locale of LC_ALL.

  bywords.py --work DIR [--seed N] [--rounds N]

`blood build pickaxe_fuzz.bywords.main -o DIR/bywords_fuzz` comes first. A round is 20,000 pairs. At the end: how many of them are for git."""
import argparse
import collections
import ctypes
import locale
import os
import random
import subprocess
import sys

PARTS = ["a", "b", "ab", "x", " ", ".", ".", ".*", "$", "^", "a*", "b+", "x?", "[ab]", "[^a]", "[^ab]*", "(a|b)", "(ab)+", "(a|)", "\\\\.", "\\\\w", "\\\\W", "\\\\s", "\\\\S", "\\\\b", "\\\\B", "\\\\<", "\\\\>", "|", "a{2}", ".{1,3}", "[[:space:]]", "\u00e9", "[\u00e9a]", "\n", "(", ")", "\\\\`", "\\\\'"]
TEXTS = ["a", "b", "ab", "ba", "x", " ", "\n", "\n", "\n\n", ".", "aab", "_", "1", "\u00e9"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--work", required=True)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--rounds", type=int, default=3)
    o = p.parse_args()
    locale.setlocale(locale.LC_CTYPE, "")
    lib, tally, wrong = ctypes.CDLL(None), collections.Counter(), 0
    for seed in range(o.seed, o.seed + o.rounds):
        rng, cases, want = random.Random(seed), [], []
        for _ in range(1000):
            pattern = (("^" if rng.random() < 0.2 else "") + "".join(rng.choice(PARTS) for _ in range(rng.randint(1, 5))) + ("$" if rng.random() < 0.2 else "")).encode()
            if rng.random() < 0.8:
                pattern = pattern[:1] + pattern[1:-1].replace(b"^", b"").replace(b"$", b"") + pattern[-1:]
            space = ctypes.create_string_buffer(256)
            bad = lib.regcomp(space, pattern, 1)
            for _ in range(20):
                text = "".join(rng.choice(TEXTS) for _ in range(rng.randint(0, 12))).encode()
                cases += [pattern, text]
                want.append("-" if bad else "n" if lib.regexec(space, text, 0, None, 0) else "y")
            if not bad:
                lib.regfree(space)
        path = os.path.join(o.work, "bywords.cases")
        with open(path, "wb") as f:
            f.write(b"".join(c + b"\0" for c in cases))
        got = subprocess.run([os.path.join(o.work, "bywords_fuzz"), path], capture_output=True, check=True).stdout.decode().strip()
        for i, (g, w) in enumerate(zip(got, want)):
            tally["for git" if g in "-?" else "the same" if g == w else "DIFFERENT"] += 1
            if g not in "-?" and g != w:
                wrong += 1
                if wrong < 20:
                    print("DIFFERENT seed %d: %r in %r: the library %s, we %s" % (seed, cases[i * 2], cases[i * 2 + 1], w, g))
        if len(got) != len(want):
            sys.exit("%d answers for %d questions" % (len(got), len(want)))
    print(dict(tally))
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
