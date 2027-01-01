#!/usr/bin/env python3
"""-G in histories of files that git takes for binary, now and then, and of attributes that say otherwise.

    binaries.py --program P --git G [--seconds N] [--seed N]

A NUL among the first 8000 bytes makes a file binary, and -G passes over it. Of a large one the program unpacks no more than those bytes, when
it writes no index. Here files turn from text to binary and back, with the NUL right before or after that place, they are renamed and
copied, stand in packs whole and as deltas, and attributes call them binary, text, or leave it to git. Every search is asked without an index, twice
with one that grows, and with another size for what is large.
"""
import argparse
import collections
import os
import random
import subprocess
import sys
import tempfile
import time

p = argparse.ArgumentParser()
p.add_argument("--program", default=os.environ.get("PICKAXE", "pickaxe")); p.add_argument("--git", default=os.environ.get("GIT", "git"))
p.add_argument("--seconds", type=float, default=60); p.add_argument("--seed", type=int, default=1)
a = p.parse_args(); rng = random.Random(a.seed)
base = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE"))}
base.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", LC_ALL="C", TZ="UTC", PICKAXE_NO_GIT="1", PICKAXE_BACKGROUND="0",
            GIT_AUTHOR_NAME="A", GIT_AUTHOR_EMAIL="a@example.com", GIT_COMMITTER_NAME="A", GIT_COMMITTER_EMAIL="a@example.com")
if os.path.isabs(a.git): base["PATH"] = os.path.dirname(a.git) + os.pathsep + base["PATH"]
WORDS = ["apple", "stone", "river", "cloud", "x = 1", "end"]
RULES = ["*.bin binary\n", "*.bin diff\n", "*.bin -diff\n*.txt diff\n", "*.dat diff=odd\n", "* text=auto\n", "a/* binary\n", "*.dat -diff\n*.bin !diff\n", ""]
NAMES = ["f.bin", "a/f.bin", "a/g.dat", "b/h.txt", "b/c/i.dat", "j"]


def content():
    """A file, and where the first NUL is, if it has one."""
    lines = [b"%s %d\n" % (rng.choice(WORDS).encode(), rng.randrange(50)) for _ in range(rng.choice([3, 40, 900, 2500]))]
    d = b"".join(lines)
    r = rng.random()
    if r < 0.5 and d: at = rng.choice([0, 5, 100, 7998, 7999, 8000, 8001, len(d) - 1]); d = d[:at] + b"\0" + d[at:]
    if rng.random() < 0.2: d += rng.randbytes(rng.choice([10, 9000, 30000]))
    return d


differs = 0; seen = collections.Counter(); t0 = time.time()
while time.time() - t0 < a.seconds and differs < 9:
    with tempfile.TemporaryDirectory(prefix="binaries-", ignore_cleanup_errors=True) as top:
        repo = os.path.join(top, "r"); os.mkdir(repo)
        def run(args, env=base): return subprocess.run(args, cwd=repo, env=env, capture_output=True)
        def git(*args):
            r = run([a.git, *args]); assert r.returncode == 0, (args, r.stderr); return r.stdout
        git("init", "-q", "-b", "main"); git("config", "gc.auto", "0"); git("config", "core.autocrlf", "false")
        if rng.random() < 0.5: git("config", "diff.odd.binary", rng.choice(["true", "false"]))
        if rng.random() < 0.3: git("config", "pack.depth", rng.choice(["0", "1"])); git("config", "pack.window", rng.choice(["0", "10"]))
        have = {}
        for i in range(rng.choice([4, 8, 14])):
            for _ in range(rng.choice([1, 1, 2, 4])):
                name = rng.choice(NAMES); path = os.path.join(repo, name); r = rng.random(); os.makedirs(os.path.dirname(path), exist_ok=True)
                if name in have and r < 0.15: os.remove(path); del have[name]; continue
                if name in have and r < 0.3:
                    to = rng.choice(NAMES)
                    if to not in have: os.makedirs(os.path.dirname(os.path.join(repo, to)), exist_ok=True); os.rename(path, os.path.join(repo, to)); have[to] = have.pop(name)
                    continue
                d = content() if name not in have or r < 0.6 else have[name] + b"%s %d\n" % (rng.choice(WORDS).encode(), i)
                if name in have and r > 0.9: d = have[name].replace(b"\0", b"", 1)
                with open(path, "wb") as f: f.write(d)
                have[name] = d
            if rng.random() < 0.25:
                with open(os.path.join(repo, rng.choice([".gitattributes", "a/.gitattributes" if os.path.isdir(os.path.join(repo, "a")) else ".gitattributes"])), "w") as f: f.write(rng.choice(RULES))
            git("add", "-A"); git("commit", "-q", "--allow-empty", "-m", "c%d" % i)
        if rng.random() < 0.85: git("repack", "-adq")
        for n in range(12):
            q = ["-G" + rng.choice(WORDS + ["^end", "[0-9]7$", "zzz", "."])]
            if rng.random() < 0.1: q[0] = "-S" + rng.choice(WORDS)
            for weight, options in [(0.15, ["--text"]), (0.15, ["-p"]), (0.15, ["--stat"]), (0.1, ["--pickaxe-all"]), (0.1, ["--no-renames"]), (0.1, ["-C"]), (0.1, ["--reverse"]), (0.2, ["-n" + rng.choice("123")]), (0.15, ["HEAD~3.."]), (0.1, ["--name-status"])]:
                if rng.random() < weight: q += options
            if rng.random() < 0.5: q += ["--"] + rng.sample(["a", "b", "f.bin", "*.dat", "b/c"], rng.choice([1, 2]))
            g = run([a.git, "log", "--oneline", *q])
            large = rng.choice(["1", "50", "5000", "9000"])
            sizes = {"PICKAXE_BIG_FILE": large, "PICKAXE_WAY": rng.choice(["direct", "index", "newest", ""]), "PICKAXE_BATCH": rng.choice(["1", "256"]), "PICKAXE_GROUP": rng.choice(["1", "64"])}
            sizes = {k: v for k, v in sizes.items() if v}
            for how, extra in [("no index", dict(sizes, PICKAXE_NO_INDEX="1")), ("usual sizes", {"PICKAXE_NO_INDEX": "1"}), ("index", dict(sizes, PICKAXE_CACHE_DIR=os.path.join(top, "c"))), ("index again", {"PICKAXE_CACHE_DIR": os.path.join(top, "c"), "PICKAXE_BIG_FILE": large})]:
                o = run([a.program, "log", "--oneline", *q], dict(base, **extra))
                if o.returncode == 125: seen["handed to git"] += 1
                elif (o.returncode, o.stdout, o.stderr) == (g.returncode, g.stdout, g.stderr): seen["same, with hits" if g.stdout else "same"] += 1
                else:
                    differs += 1; print("DIFFERENCE, %s, seed %d: git log --oneline %s %r\n  git %d %r %r\n  own %d %r %r" % (how, a.seed, " ".join(q), extra, g.returncode, g.stdout[:300], g.stderr[:200], o.returncode, o.stdout[:300], o.stderr[:200]), flush=True)
print("binaries: %s; %d differences" % (", ".join("%s %d" % x for x in sorted(seen.items())), differs))
sys.exit(1 if differs else 0)
