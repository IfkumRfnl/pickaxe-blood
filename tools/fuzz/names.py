#!/usr/bin/env python3
"""Every way to name commits, in repositories where somebody has worked: `@{2}`, `main@{1}`, `@{-1}`, `@{u}`, `r^!`, `--branches=x*`, with linked
worktrees, remotes, detached heads, damaged reflogs, names that mean two things, and files that are called like branches.

    names.py PROGRAM GIT SECONDS SEED

Outputs, stderr and exit codes are compared. What the program hands to git counts apart, with its reasons.
"""
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter

from common import base_env, new_scratch

BRANCHES = ["main", "topic", "fix/one", "fix/two", "abc", "deadbeef", "v1", "A"]


def work(rng, git, root):
    """A repository after some days of work. Returns the folders to ask in."""
    env = {**base_env(git), "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@example.com", "GIT_COMMITTER_NAME": "C", "GIT_COMMITTER_EMAIL": "c@example.com"}
    now = [1700000000]

    def g(*args, cwd=None):
        now[0] += rng.choice([1, 60, 0, 3600, -500])
        return subprocess.run([git, *args], cwd=cwd or top, env={**env, "GIT_AUTHOR_DATE": "%d +0100" % now[0], "GIT_COMMITTER_DATE": "%d +0100" % now[0]}, capture_output=True)
    up, top = os.path.join(root, "up"), os.path.join(root, "r")
    places = [top]
    if rng.random() < 0.7:
        top = up
        os.makedirs(up)
        g("init", "-q", "-b", "main")
        for i in range(rng.randrange(1, 5)):
            change(rng, up, g)
        for b in rng.sample(BRANCHES[1:], 3):
            g("branch", b, rng.choice(["HEAD", "HEAD~1"]))
        top = os.path.join(root, "r")
        g("clone", "-q", *rng.choice([[], [], ["-o", "up"], ["--single-branch"]]), up, top, cwd=root)
    else:
        os.makedirs(top)
        g("init", "-q", "-b", "main")
    for _ in range(rng.randrange(3, 25)):
        rng.choice([lambda: change(rng, top, g), lambda: change(rng, top, g), lambda: change(rng, top, g), lambda: g("checkout", "-q", "-b", rng.choice(BRANCHES)), lambda: g("checkout", "-q", rng.choice(BRANCHES)), lambda: g("checkout", "-q", "-"),
                    lambda: g("checkout", "-q", rng.choice(["HEAD~1", "HEAD^0"])), lambda: g("merge", "-q", "--no-edit", rng.choice(BRANCHES)), lambda: g("reset", "-q", "--hard", rng.choice(["HEAD~1", "ORIG_HEAD", "HEAD@{1}"])),
                    lambda: g("tag", *rng.choice([[], ["-a", "-m", "x"]]), rng.choice(["t1", "t2", "topic", "main", "fix/one"])), lambda: g("branch", "-q", "-u", rng.choice(["main", "topic", "origin/main", "origin/topic", "up/main"])),
                    lambda: g("branch", "-q", "-D", rng.choice(BRANCHES)), lambda: g("commit", "-q", "--amend", "-m", "amended"), lambda: g("branch", "-q", "-m", rng.choice(BRANCHES))])()
    more = rng.random()
    if more < 0.15:
        g("worktree", "add", "-q", os.path.join(root, "w"), rng.choice([["-b", "work"], ["--detach"]])[0], *(["work"] if rng.random() < 0 else []))
        g("worktree", "add", "-q", "-b", "work", os.path.join(root, "w"))
        if os.path.exists(os.path.join(root, "w")):
            places.append(os.path.join(root, "w"))
            g("commit", "-q", "--allow-empty", "-m", "there", cwd=places[1])
    elif more < 0.25:
        with open(os.path.join(top, ".git/config"), "a") as f:
            f.write(rng.choice(["[branch \"main\"]\n\tremote = .\n\tmerge = refs/heads/topic\n", "[branch \"main\"]\n\tmerge = refs/heads/topic\n", "[remote \"origin\"]\n\tfetch = ^refs/heads/topic\n",
                                "[remote \"origin\"]\n\tfetch = refs/heads/main:refs/remotes/other/x\n", "[branch \"topic\"]\n\tremote = origin\n\tmerge = refs/heads/topic\n", "[core]\n\twarnAmbiguousRefs = false\n"]))
    elif more < 0.35:
        for name in ("HEAD", "refs/heads/main"):
            path = os.path.join(top, ".git/logs", name)
            if os.path.exists(path) and rng.random() < 0.6:
                with open(path, "rb") as f:
                    lines = f.read().splitlines(True)
                rng.choice([lambda: lines.pop(rng.randrange(len(lines))), lambda: lines.insert(rng.randrange(len(lines) + 1), b"nonsense\n"), lambda: lines.clear(), lambda: lines.append(lines.pop()[:-1])])()
                with open(path, "wb") as f:
                    f.writelines(lines)
    elif more < 0.45:
        open(os.path.join(top, rng.choice(["topic", "main", "HEAD", "HEAD^!", "@{1}", "main@{1}", "origin"])), "w").close()
    if rng.random() < 0.3:
        g("pack-refs", "--all")
    if rng.random() < 0.3:
        g("commit-graph", "write", "--reachable")
    return places


def change(rng, top, g):
    with open(os.path.join(top, rng.choice("abc") + ".txt"), "a") as f:
        f.write("line %d\n" % rng.randrange(1000))
    g("add", "-A", cwd=top)
    g("commit", "-q", "-m", "change", cwd=top)


def name(rng, there):
    base = rng.choice(["", "", "HEAD", "@", *there, *there]) if there and rng.random() < 0.85 else rng.choice(["", "", "HEAD", "@", "main", "main", "topic", "fix/one", "fix/two", "abc", "deadbeef", "A", "v1", "t1", "t2", "origin/main", "origin", "up/topic", "heads/main", "refs/heads/topic", "refs/remotes/origin/main", "tags/t1", "work", "ORIG_HEAD"])
    n = rng.choice([0, 1, 1, 2, 2, 3, 5, 9, 30])
    at = rng.choice(["@{%d}" % n, "@{%d}" % n, "@{u}", "@{upstream}", "@{U}", "@{UpStream}", "@{push}", "@{yesterday}", "@{0}"]) if rng.random() < 0.7 else ""
    if rng.random() < 0.15:
        base, at = "", "@{-%d}" % rng.choice([1, 1, 1, 2, 3, 9, 0])
    return (base or ("" if at else "HEAD")) + at + rng.choice(["", "", "", "", "~1", "^", "^2", "^0", "^{}", "^{commit}", "~2^2", "^{tree}"])


def question(rng, there):
    revs = [rng.choice([lambda: name(rng, there), lambda: name(rng, there), lambda: name(rng, there) + rng.choice(["^!", "^@", "^-", "^-1", "^-2", "^-0"]), lambda: name(rng, there) + ".." + name(rng, there), lambda: name(rng, there) + "...", lambda: ".." + name(rng, there), lambda: name(rng, there) + "..." + name(rng, there), lambda: "^" + name(rng, there)])()
            for _ in range(rng.choice([1, 1, 1, 2]))]
    if rng.random() < 0.25:
        revs = rng.choice([["--branches=fix"], ["--branches=fix/*"], ["--branches=[a-t]*"], ["--remotes=origin"], ["--remotes=or*"], ["--glob=heads"], ["--glob=heads/m*"], ["--glob", "refs/tags"], ["--exclude=main", "--branches"], ["--exclude=refs/heads/main", "--all"],
                           ["--exclude=HEAD", "--all"], ["--exclude=worktrees/*", "--all"], ["--exclude=*HEAD", "--all"], ["--exclude=origin/*", "--remotes"], ["--exclude=t1", "--tags"], ["--exclude=*/two", "--glob=heads/fix"], ["--tags=t?"], ["--all"]]) + rng.choice([[], [], ["--not", "HEAD~1"], ["--not", "--branches=m*"]])
    more = rng.choice([[], [], [], ["-n2"], ["--left-right"], ["--ignore-missing"], ["--reverse"], ["--left-only"], ["--right-only"], ["--cherry-pick"]])
    return ["-G.", rng.choice(["--format=%h %m %s", "--oneline"]), *more, *revs, *rng.choice([[], [], [], ["--"], ["--", "a.txt"], ["a.txt"]])]


def main():
    program, git, seconds, seed = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4])
    end, tally, reasons = time.time() + seconds, Counter(), Counter()
    scratch = new_scratch("names-")
    try:
        while time.time() < end:
            rng = random.Random("names%d" % seed)
            root = os.path.join(scratch, "x")
            os.makedirs(root)
            places = work(rng, git, root)
            there = subprocess.run([git, "for-each-ref", "--format=%(refname:short)"], cwd=places[0], env=base_env(git), capture_output=True).stdout.decode().split()
            tally["repositories"] += 1
            for _ in range(60):
                args, where = question(rng, there), rng.choice(places)
                env = {**base_env(git), "PICKAXE_CACHE_DIR": os.path.join(scratch, "cache"), **rng.choice([{}, {}, {"PICKAXE_WAY": "index"}, {"PICKAXE_NO_INDEX": "1"}])}
                ask = lambda p, **e: subprocess.run([p, "log", *args], cwd=where, env={**env, **e}, capture_output=True, timeout=30)
                x, y = ask(git), ask(program, PICKAXE_NO_GIT="1")
                if y.returncode == 125:
                    tally["handed to git"] += 1
                    reasons[y.stderr.decode().strip()[24:60], x.returncode == 0] += 1
                    continue
                tally["compared"] += 1
                tally["with output"] += bool(x.stdout)
                if (x.returncode, x.stdout, x.stderr) != (y.returncode, y.stdout, y.stderr):
                    tally["DIFFERENT"] += 1
                    print("DIFFERENT seed %d in %s: %s\n  git  %d %r %r\n  ours %d %r %r" % (seed, os.path.basename(where), args, x.returncode, x.stdout[-200:], x.stderr[-200:], y.returncode, y.stdout[-200:], y.stderr[-200:]), flush=True)
            shutil.rmtree(root)
            seed += 1
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print(dict(tally), "next seed", seed)
    print("handed over although git answers:", [(k[0], n) for k, n in reasons.most_common(60) if k[1]][:12])
    return 1 if tally["DIFFERENT"] else 0


if __name__ == "__main__":
    sys.exit(main())
