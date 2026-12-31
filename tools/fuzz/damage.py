#!/usr/bin/env python3
"""Repositories with objects that are gone or damaged, most of which a search with a limit never gets to.

    damage.py --program P [--git G] [--seed N] [--time SECONDS] [--save DIR]

Where git ends well, the answer has to be git's, stderr included. Where git stops at an object, what it has printed until then has to be the
beginning of ours, which may go on (DESIGN.md, "Differences"). But never with a commit that is no hit: all of it has to be the beginning of
what git says about the same repository before anything was damaged.
"""
import argparse
import collections
import os
import random
import shutil
import sys
import time
import zlib

import prints
import settling
from common import LAYOUTS, Settings, base_env, find_git, new_scratch, pick, quote_all, run


def went(git, env, work):
    """[(commit, version)] of files that a commit takes away: others of the same commit are compared with them."""
    out, found, commit = run([git, "log", "--all", "--no-renames", "--diff-filter=D", "--raw", "--no-abbrev", "--format=%H"], env, work).out, [], b""
    for x in out.splitlines():
        if x.startswith(b":"):
            found.append((commit, x.split()[2].decode()))
        elif x:
            commit = x
    return found


def spoil(rng, objects, some=()):
    """Takes some objects away, cuts them short or changes a byte. `some`: one of these is gone, and nothing else is wrong.
    Then the commit that this is about is answered."""
    if some and rng.random() < 0.6:
        commit, x = rng.choice(some)
        os.remove(os.path.join(objects, x[:2], x[2:]))
        return commit
    files = sorted(os.path.join(objects, d, f) for d in os.listdir(objects) if len(d) == 2 for f in os.listdir(os.path.join(objects, d)))
    for path in rng.sample(files, min(len(files), rng.choice([1, 1, 2, 4, 12]))):
        harm(rng, path)


def harm(rng, path):
    """Takes one object away, or leaves something else in its place."""
    what = pick(rng, [(12, "gone"), (4, "cut"), (4, "changed"), (2, "empty"), (1, "zeros"), (1.5, "more behind it"), (1.5, "another size"), (1, "another kind"), (1, "no object"), (1, "cut within")])
    if what == "gone":
        os.remove(path)
        return
    with open(path, "rb") as f:
        d = f.read()
    k = rng.randrange(len(d))
    if what == "changed":
        d = d[:k] + bytes([d[k] ^ rng.randrange(1, 256)]) + d[k + 1:]
    elif what == "cut":
        d = d[:k]
    elif what == "empty":
        d = b""
    elif what == "zeros":   # what a crash leaves behind
        d = bytes(len(d))
    elif what == "more behind it":
        d += rng.choice([b"\0", b"more", d])
    else:   # it unpacks well, and what comes out is wrong
        head, _, rest = zlib.decompress(d).partition(b"\0")
        kind, _, size = head.partition(b" ")
        if what == "another size":
            size = rng.choice([b"%d" % (int(size) + 1), b"%d" % max(0, int(size) - 1), b"0", b"0" + size, b"99999999999999999999", b"-1", b""])
        elif what == "another kind":
            kind = rng.choice([b"blob", b"tree", b"commit", b"tag", b"blobs", b""])
        elif what == "cut within":
            rest = rest[:rng.randrange(len(rest) + 1)]
        d = zlib.compress(rng.choice([b"", b"blob", rest]) if what == "no object" else kind + b" " + size + b"\0" + rest)
    with open(path, "wb") as f:
        f.write(d)


def is_right(want, got, before):
    if got.code is None or got.code < 0:
        return False
    if got.same(want):   # an object that says something else than it did can change git's answer too, before git stops
        return True
    if want.code is not None and want.code < 0 and got.code == 128 - want.code:   # git died of a signal, for us as well: as a shell says it
        return got.out == want.out
    # With --exit-code a good answer that has hits ends with 1.
    if want.code != 0 and before.code in (0, 1) and not before.out.startswith(got.out):
        return False
    if got.handed is not None:
        return not got.out
    if want.code == 0:
        return got.same(want)
    return got.out.startswith(want.out) and (got.code in (0, want.code) or got.same(before))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", default="git")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--time", type=float, default=60)
    p.add_argument("--save", default="fuzz-failures")
    p.add_argument("--prints", action="store_true", help="most questions print patches, --stat and the like")
    o = p.parse_args()
    o.save = os.path.abspath(o.save)   # now: each question is asked in another folder
    git, program, top, count = find_git(o.git), os.path.abspath(o.program), new_scratch("damage-"), collections.Counter()
    seed, end = o.seed, time.time() + o.time
    while time.time() < end:
        rng, root = random.Random("damage%d" % seed), os.path.join(top, "s%d" % seed)
        repo = settling.build(rng, root, git, loose=True)
        work, whole = os.path.join(root, "r"), os.path.join(root, "whole")
        shutil.copytree(work, whole, symlinks=True)
        env, settings = base_env(git, repo.env), Settings(rng)
        on_the_way = None
        if len(repo.commits) > 6 and rng.random() < 0.3:   # a commit of the first parents, which names like HEAD~9 go along
            on_the_way = rng.randrange(1, len(repo.commits) - 1)
            harm(rng, os.path.join(work, ".git", "objects", repo.commits[-1 - on_the_way][:2].decode(), repo.commits[-1 - on_the_way][2:].decode()))
        about = spoil(rng, os.path.join(work, ".git", "objects"), went(git, env, work)) if on_the_way is None else None
        count["repositories"] += 1
        for i in range(30):
            args = [b"log"] + settling.question(rng, len(repo.commits)).args
            if on_the_way is not None and rng.random() < 0.8:   # from HEAD past the commit that is damaged, or nearly to it
                far = max(0, on_the_way + rng.choice([-2, -1, 0, 0, 1, 1, 2, 5]))
                tip = rng.choice([b"HEAD~%d" % far, b"HEAD~%d" % far, b"HEAD~%d^" % far, b"HEAD~%d^2" % far, b"HEAD~%d^{commit}" % far])
                args = [b"log"] + settling.question(rng, len(repo.commits)).args[:2] + rng.choice([[], [b"-n2"], [b"--reverse", b"-n3"], [b"-n1", b"-p"]]) + rng.choice([[tip], [tip], [tip, b"HEAD~%d" % (far + 3)], [tip, b"^HEAD~%d" % (far + 2)], [tip + b"..HEAD"], [b"HEAD~%d.." % (far + 2) + tip]])
            if about and rng.random() < 0.7:
                args = args[:3] + [b"-n1", about]
            args[1:1] = prints.some(rng, o.prints, 0)
            want = run([git] + args, env, work)
            if want.code is None:
                continue
            before = run([git] + args, env, whole) if want.code else want
            if before.code is None:
                continue
            for alone in (True, False):
                more = {**settings.next(), "PICKAXE_CACHE_DIR": os.path.join(root, "cache")}
                more.update({name: value for name, value in (("PICKAXE_WAY", "newest"), ("PICKAXE_NO_INDEX", "1")) if rng.random() < 0.5})
                if rng.random() < 0.4:   # commits that several share, from their first files on
                    more.update(PICKAXE_WAY="newest", PICKAXE_NO_INDEX="1", PICKAXE_LOOK="1", PICKAXE_HEAVY=rng.choice(["1", "300", "3000", "30000"]), PICKAXE_PATIENCE="1", BLOOD_THREADS=rng.choice(["2", "3", "9"]))
                    more.pop("PICKAXE_BET", None)
                if alone:
                    more["PICKAXE_NO_GIT"] = "1"
                got = run([program] + args, {**env, **more}, work, 60)
                count["comparisons"] += 1
                count["handed to git" if got.handed is not None else "git ends well" if want.code == 0 else "git stops"] += 1
                if not is_right(want, got, before):
                    # Of an object that says it is longer than it is git prints memory that it never set.
                    if len({want.out, *(run([git] + args, {**env, **other}, work).out for other in LAYOUTS)}) > 1:
                        count["git does not agree with itself"] += 1
                        continue
                    count["DIFFERENT"] += 1
                    keep = os.path.join(o.save, "damage%d-%d" % (seed, i))
                    shutil.copytree(root, keep, symlinks=True, dirs_exist_ok=True)
                    print("DIFFERENT %s %s %s\n  git     %r\n  program %r" % (keep, quote_all(args), {k: v for k, v in more.items() if k != "PICKAXE_CACHE_DIR"},
                          (want.code, want.out[-150:], want.err[-200:]), (got.code, got.out[-150:], got.err[-200:])), flush=True)
        shutil.rmtree(root, ignore_errors=True)
        seed += 1
    shutil.rmtree(top, ignore_errors=True)
    print("damage: " + ", ".join("%s %d" % x for x in count.items()))
    sys.exit(1 if count["DIFFERENT"] else 0)


if __name__ == "__main__":
    main()
