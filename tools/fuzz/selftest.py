#!/usr/bin/env python3
"""Tests the harness: a stand-in that is git must show no difference, each stand-in with a planted bug must be caught. Those with
one wrong place in a patch or in --stat are for patches.py.

  selftest.py [--git G] [--seconds N]      N: how long a bug may stay unnoticed (default 40)
"""
import argparse
import os
import shutil
import subprocess
import sys
import time

from common import find_git, new_scratch
from standin import BUGS, PRINTS

HERE = os.path.dirname(os.path.abspath(__file__))
NEED_INDEX = ("stale", "stale-objects", "trusting", "torn", "needs-cache")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--git", default="git")
    p.add_argument("--seconds", type=int, default=40)
    p.add_argument("--only")
    o = p.parse_args()
    git, scratch, wrong = find_git(o.git), new_scratch(), 0
    right = os.path.join(HERE, "standin.sh")

    def go(script, mode, program, *more):
        start = time.time()
        out = subprocess.run([sys.executable, os.path.join(HERE, script), *mode, "--program", program, "--git", git, *more], capture_output=True).stdout
        text = out.decode("latin-1")
        return text, time.time() - start

    def saved(*more):
        return ("--save", os.path.join(scratch, "failures"), *more)
    try:
        for name, args in (("fuzz", ("compare.py", ["fuzz"], right, *saved("--time", str(o.seconds)))),
                           ("attack", ("index_attack.py", [], right, *saved("--time", str(o.seconds)))),
                           ("walks", ("walks.py", [], right, *saved("--time", str(o.seconds)))),
                           ("patches", ("patches.py", [], right, *saved("--time", str(o.seconds)))),
                           ("upstream", ("upstream.py", ["cases"], right))):
            if o.only:
                continue
            text, _ = go(*args)
            last = [x for x in text.splitlines() if "comparisons in" in x or x.startswith(("upstream:", "patches:"))]
            fine = "DIFFERENCES: 0" in text and "HARNESS" not in text or name == "upstream" and "FAILED 0" in text
            wrong += not fine
            print("%-4s right program, %s: %s" % ("ok" if fine else "BAD", name, " ".join(last)), flush=True)
            if not fine:
                print(text[-3000:])
        for bug, what in {**BUGS, **PRINTS}.items():
            if bug == "none" or o.only and bug != o.only:
                continue
            program = "%s %s" % (os.path.join(HERE, "standin.py"), bug)
            more = saved("--time", str(o.seconds), "--keep-going", "1")
            text, took = go("index_attack.py", [], program, *more) if bug in NEED_INDEX else go("patches.py", [], program, *more, "--shrink", "20") if bug in PRINTS else go("compare.py", ["fuzz"], program, *more)
            first = next((x for x in text.splitlines() if x.startswith("DIFFERENCE ")), None)
            wrong += first is None or "HARNESS" in text
            lines = text.splitlines()
            shown = next((x[x.rfind("standin.py"):].split(" 2>&1")[0] for x in lines if "standin.py" in x), "")
            print("%-4s %-14s (%s) %s after %.0f s\n       %s" % ("BAD" if first is None else "ok", bug, what, "not caught" if first is None else "caught", took, shown), flush=True)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
