"""Each commit asked about in a process of its own. A search that prints many hits has large buffers after the first few, and those
hide a list that is too short for the file at hand. Here every pair of files meets new ones.

    alone.py --program P [--git G] [--seed N] [--time SECONDS]

The files are made of runs: hundreds of blank or very short lines, the same line over and over, long lines, bytes that are no text. One
git prints a whole history under some options, and the program is asked for its commits one by one.
"""
import argparse
import os
import random
import shutil
import subprocess
import sys
import time

import common

MARK = b"\x01commit "
LOOKS = [["-G^"], ["-G."], ["-S\n"], ["-Sa"], ["-Gb*$"]]
FORMS = [["-p"], ["--stat"], ["--numstat"], ["-p", "-U0"], ["-p", "-U1"], ["-p", "-U25"], ["-p", "--patience"], ["-p", "--histogram"], ["-p", "--minimal"], ["-p", "--stat", "--summary"], ["-p", "-a"], ["-p", "--inter-hunk-context=4"],
         ["--shortstat", "--histogram"], ["-p", "--no-indent-heuristic"], ["--stat", "--patience"], ["-p", "-U100000"],
         ["-p", "-W"], ["-p", "-W", "-U0"], ["-p", "-w"], ["-p", "-b", "-W"], ["-p", "--ignore-blank-lines"], ["-p", "-w", "--histogram", "--ignore-blank-lines"], ["--stat", "--ignore-blank-lines", "-U1"], ["-p", "-I^$"],
         ["-p", "--stat", "--ignore-space-at-eol", "-Ia"], ["-p", "-R"], ["--dirstat=lines,0"], ["--dirstat=0"]]


def length(rng):
    """Around the sizes at which lists grow, and any other."""
    kind = rng.random()
    if kind < 0.3: return rng.randint(0, 6)
    if kind < 0.6: return rng.randint(0, 300)
    if kind < 0.8: return max(0, (1 << rng.randint(4, 12)) + rng.randint(-70, 70))
    return rng.randint(0, 5000)


def run(rng):
    n = length(rng)
    kind = rng.randrange(9)
    if kind < 3: return b"\n" * n
    if kind == 3: return b"a\n" * n
    if kind == 4: return b"".join(rng.choice((b"\n", b"a\n", b"b\n", b"\t\n", b" x\n", b"}\n")) for _ in range(n))
    if kind == 5: return b"".join(b"%d\n" % rng.randrange(n + 1) for _ in range(n))
    if kind == 6: return b"x" * n + rng.choice((b"", b"\n"))
    if kind == 7: return rng.choice((b"\r\n", b"\r", b"foo() {\n", b"\tint a;\n", b"  b\r\n")) * n
    return bytes(rng.choice(b"\n\n\nab\0\r \t") for _ in range(min(n, 400))) if rng.random() < 0.3 else b"\n" * rng.randint(64, 700)


def file(rng): return b"".join(run(rng) for _ in range(rng.randint(0, 4)))


def changed(rng, d):
    kind = rng.random()
    if kind < 0.15: return file(rng)
    for _ in range(rng.choice((1, 1, 1, 2, 5))):
        at = rng.choice((0, len(d), rng.randint(0, len(d)), d.find(b"\n", rng.randint(0, len(d))) + 1))
        end = min(len(d), at + rng.choice((0, 0, 1, length(rng), length(rng))))
        d = d[:at] + rng.choice((b"", b"", run(rng), b"b\n", b"\n" * length(rng))) + d[end:]
    return d


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", default="git")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--time", type=float, default=60)
    p.add_argument("--commits", type=int, default=120)
    o = p.parse_args()
    end = time.time() + o.time
    git, program = common.find_git(o.git), os.path.abspath(o.program)
    asked = handed = bad = 0
    seed = o.seed
    while time.time() < end and bad < 20:
        rng = random.Random(seed)
        d = common.new_scratch()
        try:
            env = common.base_env(git, {"PICKAXE_CACHE_DIR": d + "/cache", "PICKAXE_NO_GIT": "1"})
            repo = d + "/r"
            subprocess.run([git, "init", "-q", "--bare", repo], env=env, check=True)
            out, now = [], [b""] * 2
            for i in range(o.commits):
                k = rng.randrange(2)
                now[k] = changed(rng, now[k])
                if len(now[k]) > 200_000: now[k] = file(rng)
                out.append(b"commit refs/heads/x\ncommitter A <a@example.com> %d +0000\ndata 1\nc\nM 100644 inline f%d\ndata %d\n%s\n" % (1700000000 + i, k, len(now[k]), now[k]))
            subprocess.run([git, "-C", repo, "fast-import", "--quiet"], input=b"".join(out), env=env, check=True)
            for _ in range(4):
                ask = ["log", "--format=%x01commit %H"] + rng.choice(LOOKS) + rng.choice(FORMS)
                want = subprocess.run([git, "-C", repo] + ask + ["x"], env=env, capture_output=True).stdout
                for part in want.split(MARK)[1:]:
                    commit = part[:40].decode()
                    more = rng.choice(({}, {}, {"PICKAXE_NO_INDEX": "1"}, {"PICKAXE_WAY": "index"}, {"PICKAXE_LOOK": "1", "PICKAXE_CANVAS": "1", "BLOOD_THREADS": "3"}))
                    got = common.run([program, "-C", repo] + ask + ["-n1", commit], {**env, **more}, d, 60)
                    if got.handed: handed += 1; continue
                    asked += 1
                    if got.code != 0 or got.err or got.out.rstrip(b"\n") != (MARK + part).rstrip(b"\n"):
                        bad += 1
                        keep = "alone-%d-%s" % (seed, commit[:10])
                        shutil.copytree(repo, keep, dirs_exist_ok=True)
                        print("DIFFERENCE seed %d, kept in %s: %s %s, code %s\n  %r" % (seed, keep, common.quote_all(ask + ["-n1", commit]), more, got.code, got.err[:300]), flush=True)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        seed += 1
    print("alone: %d commits asked for one by one, %d handed to git, %d differences; seeds %d to %d" % (asked, handed, bad, o.seed, seed - 1))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
