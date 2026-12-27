#!/usr/bin/env python3
"""Asks for texts that lie across the cuts of the filter in the large files of a real repository, at the usual sizes. What
compare.py does with small sizes in small files, this does where people meet it.

  cuts.py --program P --git G --repo DIR [--time SECONDS] [--seed N] [--slice BYTES]

Of each text it says whether git and the program, made to use its index, find it in the commit that brought the file.
"""
import argparse
import os
import random
import re
import subprocess
import sys
import tempfile
import time

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--program", required=True)
p.add_argument("--git", required=True)
p.add_argument("--repo", required=True)
p.add_argument("--time", type=float, default=60)
p.add_argument("--seed", type=int, default=1)
p.add_argument("--slice", type=int, default=262144)
o = p.parse_args()
program, git = os.path.abspath(o.program), os.path.abspath(o.git)
env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE_", "LC_", "LANG"))}
env.update(PATH=os.path.dirname(git) + ":" + env["PATH"], LC_ALL="C", TZ="UTC", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", PICKAXE_NO_GIT="1",
           PICKAXE_CACHE_DIR=tempfile.mkdtemp(prefix="cuts-"), PICKAXE_WAY="index")


def ask(*args, stdin=None):
    return subprocess.run([git, "-C", o.repo, *args], env=env, capture_output=True, input=stdin).stdout


rng = random.Random(o.seed)
names = dict(line.split(b" ", 1) for line in ask("rev-list", "--objects", "--all").splitlines() if b" " in line)
sizes = [line.split() for line in ask("cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)", stdin=b"\n".join(names) + b"\n").splitlines()]
large = [oid for oid, kind, size in sizes if kind == b"blob" and int(size) > o.slice]
if not large:
    sys.exit("no file is larger than %d bytes" % o.slice)
# The first search makes the index.
subprocess.run([program, "-C", o.repo, "log", "--all", "-Szq_no_such_word"], env=env, check=True)
tips = {}
stop, asked, wrong, found = time.time() + o.time, 0, 0, 0
while time.time() < stop:
    oid = rng.choice(large)
    data = ask("cat-file", "blob", oid.decode())
    if oid not in tips:
        tips[oid] = (ask("log", "--all", "--no-abbrev", "--raw", "--format=%H %P", "--diff-filter=AM", "--find-object=" + oid.decode(), "--reverse", "--", names[oid]).split(b"\n")[0]).split()
    if not tips[oid]:
        continue
    for _ in range(12):
        if rng.random() < 0.8:
            at = o.slice * rng.randint(1, len(data) // o.slice)
        else:
            at = rng.randrange(len(data))
        # The printable stretch at the cut, or the one nearest to it, cut to a random length.
        near = data[max(0, at - 300):at + 300]
        parts = [m for m in re.finditer(rb"[ -~]{4,}", near)]
        if not parts:
            continue
        m = min(parts, key=lambda m: max(m.start() - 300, 300 - m.end(), 0))
        text = m.group()
        a = rng.randrange(len(text) - 3)
        text = text[a:a + rng.randint(4, 60)]
        look = [b"-S" + text] if rng.random() < 0.7 else [b"-G" + re.sub(rb"([.*+?()\[\]{}|^$\\/])", rb"\\\1", text), b"--text"]
        query = [b"log", b"--format=%H"] + look + tips[oid][:1] + [b"^" + c for c in tips[oid][1:]] + [b"--", names[oid]]
        want = subprocess.run([git, "-C", o.repo, *query], env=env, capture_output=True)
        got = subprocess.run([program, "-C", o.repo, *query], env=env, capture_output=True)
        asked += 1
        found += bool(want.stdout)
        if got.returncode != 125 and (want.returncode, want.stdout) != (got.returncode, got.stdout):
            wrong += 1
            print("DIFFERENCE", query, len(want.stdout), len(got.stdout), flush=True)
print("cuts: %d texts, %d of them found by git, %d differences" % (asked, found, wrong))
sys.exit(1 if wrong else 0)
