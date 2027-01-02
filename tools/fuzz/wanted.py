#!/usr/bin/env python3
"""The last hit that is wanted, and what comes behind it: `-n` where programs convert some files and others are too large to be text.

    wanted.py --program P --git G [--seed A] [--time SECONDS] [--jobs N]

A batch of commits is judged up to the first file that a program has to convert, and if that is enough no program runs. But a commit that looks
like a hit may be none: git takes a file above `core.bigFileThreshold` for binary. So the histories here are short and have a lot of both, some
with a program that fails. The comparison is of stdout and the exit code. What git prints of a merge before a program fails on its second parent
is missing here, see DESIGN.md, so those are counted on their own.
"""
import argparse
import multiprocessing
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time

CONVERTER = "#!/bin/sh\ncase `head -c 3 \"$1\"` in BAD) exit 3;; esac\ntr a-z b-za < \"$1\"\n"
NAMES = ["a.txt", "b.txt", "c.txt", "s/d.txt", "x.doc", "s/y.doc"]
LINES = ["word one", "nothing", "word two", "plain text", "vnqc here"]
OPTIONS = [("--topo-order", .15), ("--graph", .15), ("--all", .3), ("-m", .1), ("--first-parent", .1), ("--skip=2", .1), ("--grep=fix", .15), ("--pickaxe-all", .15),
           ("-M", .1), ("--boundary", .1), ("-w", .05), ("--full-diff", .1), ("--diff-filter=A", .05), ("--exit-code", .05)]


def make(rng, d, git, converter):
    os.makedirs(d + "/s")
    git("init", "-q", "-b", "main", ".")
    git("config", "diff.doc.textconv", converter)
    with open(d + "/.gitattributes", "w") as f:
        f.write("*.doc diff=doc\n")
    if rng.random() < .7:
        git("config", "core.bigFileThreshold", str(rng.choice([60, 120, 300])))
    if rng.random() < .3:
        git("config", "diff.renames", rng.choice(["false", "copies"]))
    for i in range(rng.randint(8, 30)):
        for _ in range(rng.choice([1, 1, 1, 2, 4])):
            name = rng.choice(NAMES if rng.random() < .8 else NAMES[4:])
            path = d + "/" + name
            os.makedirs(d + "/s", exist_ok=True)
            if rng.random() < .12 and os.path.exists(path):
                if rng.random() < .5:
                    os.rename(path, d + "/" + rng.choice(NAMES))
                else:
                    os.remove(path)
                continue
            old = open(path).read().splitlines() if os.path.exists(path) else []
            new = [rng.choice(LINES) + " %d" % rng.randint(0, 9) for _ in range(rng.choice([1, 1, 2, 8, 30]))]
            if name.endswith("doc") and rng.random() < .04:
                old, new = [], ["BAD"]
            old = old[rng.choice([0, 0, 1, 5]):]
            with open(path, "w") as f:
                f.write("\n".join(new + old if rng.random() < .5 else old + new) + "\n")
        date = "@%d +0000" % (1700000000 + i * 1000)
        git("add", "-A")
        git("commit", "-qm", "c%d" % i + rng.choice(["", " fix"]), GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
        r = rng.random()
        if r < .1 and i > 1:
            git("checkout", "-q", "-b", "b%d" % i, "HEAD~1")
        elif r < .2:
            git("merge", "-q", "--no-edit", "main", GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    if rng.random() < .5:
        git("gc", "-q")


def work(job):
    a, number = job
    out = [0, 0, 0, 0]      # asked, handed to git, different, git died in a merge
    scratch = tempfile.mkdtemp(prefix="pickaxe-wanted-")
    try:
        converter = scratch + "/convert.sh"
        with open(converter, "w") as f:
            f.write(CONVERTER)
        os.chmod(converter, 0o755)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE_"))}
        base.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, LC_ALL="C", TZ="UTC", PATH=os.path.dirname(a.git) + os.pathsep + os.environ["PATH"])
        for who in ("AUTHOR", "COMMITTER"):
            base["GIT_%s_NAME" % who], base["GIT_%s_EMAIL" % who] = "a", "a@example.com"
        end = time.time() + a.time
        seed = a.seed * 1_000_000 + number
        while time.time() < end:
            rng = random.Random(seed)
            d = "%s/%d" % (scratch, seed)
            os.makedirs(d)

            def git(*args, **more):
                return subprocess.run([a.git, *args], cwd=d, env=dict(base, **more), capture_output=True)
            make(rng, d, git, converter)
            for _ in range(14):
                args = [rng.choice(["-Sword", "-Gword", "-Gwor[a-e]", "-Sone", "-Gone", "-Sxpse"]), "-n%d" % rng.choice([1, 1, 2, 3, 4, 6]),
                        rng.choice(["--oneline", "--format=%h %s", "--name-status", "--stat", "-p"])] + [o for o, p in OPTIONS if rng.random() < p]
                if rng.random() < .3:
                    args += ["--", rng.choice(["s", "*.txt", ":!a.txt", ":!s", "*.doc"])]
                env = dict(base, PICKAXE_CACHE_DIR="%s/cache-%d" % (scratch, seed), PICKAXE_BACKGROUND="0")
                way = rng.choice(["", "newest", "direct", "index"])
                if way:
                    env["PICKAXE_WAY"] = way
                if way != "index" and rng.random() < .5:
                    env["PICKAXE_NO_INDEX"] = "1"
                for k in ("PICKAXE_BATCH", "PICKAXE_STAGE", "PICKAXE_LOOK", "PICKAXE_LISTED"):
                    if rng.random() < .3:
                        env[k] = str(rng.choice([1, 4, 100]))
                want = git("log", *args)
                got = subprocess.run([a.program, "log", *args], cwd=d, env=env, capture_output=True)
                alone = subprocess.run([a.program, "log", *args], cwd=d, env=dict(env, PICKAXE_NO_GIT="1"), capture_output=True)
                out[0] += 1
                out[1] += alone.returncode == 125
                if (got.stdout, got.returncode) != (want.stdout, want.returncode):
                    if want.returncode == 128 == got.returncode and "-m" in args and want.stdout.startswith(got.stdout):
                        out[3] += 1
                        continue
                    out[2] += 1
                    print("DIFFERENCE seed %d:" % seed, " ".join(args), {k: v for k, v in env.items() if k.startswith("PICKAXE_") and k != "PICKAXE_CACHE_DIR"}, flush=True)
            shutil.rmtree(d, ignore_errors=True)
            shutil.rmtree("%s/cache-%d" % (scratch, seed), ignore_errors=True)
            seed += a.jobs
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", required=True)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--time", type=float, default=60)
    p.add_argument("--jobs", type=int, default=1)
    a = p.parse_args()
    a.program, a.git = os.path.abspath(a.program), os.path.abspath(a.git)
    with multiprocessing.Pool(a.jobs) as pool:
        sums = [sum(x) for x in zip(*pool.map(work, [(a, k) for k in range(a.jobs)], chunksize=1))]
    print("compared: %d, of them handed to git: %d, a program failed within a merge: %d" % (sums[0], sums[1], sums[3]))
    if sums[0] == sums[1]:
        print("NOTHING was compared")
    print("DIFFERENCES: %d" % sums[2])
    sys.exit(1 if sums[2] or sums[0] == sums[1] else 0)


if __name__ == "__main__":
    main()
