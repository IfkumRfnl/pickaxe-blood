#!/usr/bin/env python3
"""The merge bases for `A...B`, and which commits are read on the way to them, beside git's own code: tangled histories with odd dates and
commit-graphs of all kinds, for each version of git.

    bases.py WORK TREE... [--seconds N] [--seed N]

TREE: built trees of git, any version from 2.46 on. WORK: where the programs go; they are built there if they are missing.
"""
import os
import random
import shutil
import subprocess
import sys
import time

import walks
from common import new_scratch

HERE = os.path.dirname(os.path.abspath(__file__))


def version_of(tree):
    with open(os.path.join(tree, "GIT-VERSION-FILE")) as f:
        major, minor = f.read().split("=")[1].strip().split(".")[:2]
    return int(major) * 1000 + int(minor)


def build(work, trees):
    ours = os.path.join(work, "bases_fuzz")
    if not os.path.exists(ours):
        subprocess.run(["blood", "build", "pickaxe_fuzz.bases.main", "-o", ours], cwd=os.path.join(HERE, "../.."), check=True)
    out = {}
    for tree in trees:
        v = version_of(tree)
        out[v] = os.path.join(work, "bases_ref_%d" % v)
        if not os.path.exists(out[v]):
            parts = [os.path.join(tree, x) for x in ("libgit.a", "xdiff/lib.a", "reftable/libreftable.a", "target/release/libgitcore.a")]
            subprocess.run(["cc", "-O2", "-w", "-DNO_GETTEXT", "-I" + tree, os.path.join(HERE, "../bases_ref.c"), *filter(os.path.exists, parts), "-lz", "-lpthread", "-lrt", "-ldl", "-lm", "-o", out[v]], check=True)
    return ours, out


def main():
    args = sys.argv[1:]
    more = {"--seconds": "50", "--seed": "0"}
    for name in more:
        if name in args:
            i = args.index(name)
            more[name] = args[i + 1]
            del args[i:i + 2]
    ours, theirs = build(os.path.abspath(args[0]), args[1:])
    trees = {version_of(t): t for t in args[1:]}
    end, seed = time.time() + float(more["--seconds"]), int(more["--seed"])
    pairs = wrong = handed = several = repos = 0
    scratch = new_scratch("bases-")
    try:
        while time.time() < end and wrong < 5:
            rng = random.Random("bases%d" % seed)
            root = os.path.join(scratch, "r")
            repo = walks.build(rng, root, os.path.join(trees[rng.choice(list(trees))], "git"))
            top = os.path.join(root, "r")
            if rng.random() < 0.15:   # git goes by dates or by levels then, whatever the graph has
                with open(os.path.join(top, "config"), "a") as f:
                    f.write("[commitGraph]\n\tgenerationVersion = 1\n" if rng.random() < 0.7 else "[core]\n\tcommitGraph = false\n")
            c = [x.decode() for x in repo.commits]
            some = [(rng.choice(c), rng.choice(c)) if rng.random() < 0.5 else (rng.choice(c[-12:]), rng.choice(c[-12:])) for _ in range(150)]
            text = "".join("%s %s\n" % x for x in some)
            path = os.path.join(scratch, "pairs")
            with open(path, "w") as f:
                f.write(text)
            env = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
            for v, program in theirs.items():
                want = subprocess.run([program], input=text.encode(), cwd=top, env=env, capture_output=True).stdout.decode().splitlines()
                got = subprocess.run([ours, top, str(v), path], env=env, capture_output=True)
                lines = got.stdout.decode().splitlines()
                if len(lines) != len(some) or len(want) != len(some):
                    print("BROKEN", seed, v, len(want), len(lines), got.stderr[-300:], flush=True)
                    wrong += 1
                    continue
                for (a, b), x, y in zip(some, want, lines):
                    pairs += 1
                    several += x.index(":") > 50
                    if y.startswith("handed over"):
                        handed += 1
                    elif x != y:
                        wrong += 1
                        names = {h: "t%d" % i for i, h in enumerate(c)}
                        short = lambda s: " ".join(names.get(w, w) for w in s.split())
                        print("DIFFERENT seed %d git %d %s...%s %s\n  git  %s\n  ours %s" % (seed, v, names[a], names[b], repo.features, short(x), short(y)), flush=True)
                        break
            shutil.rmtree(root)
            repos += 1
            seed += 1
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print("%d pairs in %d repositories, %d with several bases, %d handed over, %d wrong; next seed %d" % (pairs, repos, several, handed, wrong, seed))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
