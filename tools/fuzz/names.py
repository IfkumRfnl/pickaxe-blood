#!/usr/bin/env python3
"""Every way to name commits, in repositories where somebody has worked: `@{2}`, `main@{yesterday}`, `@{-1}`, `@{u}`, `r^!`, `:/text`, `HEAD:a.txt`,
`v1-2-g1234abc`, `--branches=x*`, `--reflog`, `--no-walk`, with linked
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


MESSAGES = ["change", "fix one", "fix (two)", "Merge x", "foo\n\nbar fix", "x fixes y\nand more", "!odd", "caf\u00e9", "a.b", "fix\n\n\nend"]


def work(rng, git, root):
    """A repository after some days of work. Returns the folders to ask in."""
    env = {**base_env(git), "GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@example.com", "GIT_COMMITTER_NAME": "C", "GIT_COMMITTER_EMAIL": "c@example.com"}
    now, steps = [1700000000], rng.choice([[1, 60, 0, 3600, -500, 86400], [1, 60, 0, 3600, -500, 86400], [0, 0, 0, 1], [0, 1, -1, -2, 100]])

    def g(*args, cwd=None):
        now[0] += rng.choice(steps)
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
    elif more < 0.4:
        for name in ("HEAD", "refs/heads/main"):
            path = os.path.join(top, ".git/logs", name)
            if os.path.exists(path) and rng.random() < 0.6:   # lines that do not fit together as well
                with open(path, "rb") as f:
                    lines = f.read().splitlines(True)
                rng.choice([lambda: lines.pop(rng.randrange(len(lines))), lambda: lines.insert(rng.randrange(len(lines) + 1), b"nonsense\n"), lambda: lines.clear(), lambda: lines.__delitem__(slice(rng.randrange(len(lines)))), lambda: lines.append(lines.pop()[:-1])])()
                with open(path, "wb") as f:
                    f.writelines(lines)
    elif more < 0.5:
        open(os.path.join(top, rng.choice(["topic", "main", "HEAD", "HEAD^!", "@{1}", "main@{1}", "origin", "fix", "!odd", "-x", "t1", "HEAD:a.txt"])), "w").close()
    elif more < 0.55:   # commits that only a reflog knows are gone
        g("reflog", "expire", "--expire-unreachable=now", "refs/heads/main")
        g("gc", "-q", "--prune=now")
    if rng.random() < 0.3:   # the older entries are gone, as git does it after 90 days
        for name in ("HEAD", "refs/heads/main", "refs/heads/topic"):
            path = os.path.join(top, ".git/logs", name)
            if os.path.exists(path):
                with open(path, "rb") as f:
                    lines = f.read().splitlines(True)
                with open(path, "wb") as f:
                    f.writelines(lines[rng.randrange(len(lines) or 1):])
    if rng.random() < 0.3:
        g("pack-refs", "--all")
    if rng.random() < 0.3:
        g("commit-graph", "write", "--reachable")
    return places


def change(rng, top, g):
    with open(os.path.join(top, rng.choice("abc") + ".txt"), "a") as f:
        f.write("line %d\n" % rng.randrange(1000))
    g("add", "-A", cwd=top)
    g("commit", "-q", "-m", rng.choice(MESSAGES), cwd=top)


def name(rng, there):
    base = rng.choice(["", "", "HEAD", "@", *there, *there]) if there and rng.random() < 0.85 else rng.choice(["", "", "HEAD", "@", "main", "main", "topic", "fix/one", "fix/two", "abc", "deadbeef", "A", "v1", "t1", "t2", "origin/main", "origin", "up/topic", "heads/main", "refs/heads/topic", "refs/remotes/origin/main", "tags/t1", "work", "ORIG_HEAD"])
    n = rng.choice([0, 1, 1, 2, 2, 3, 5, 9, 30])
    at = rng.choice(["@{%d}" % n, "@{%d}" % n, "@{u}", "@{upstream}", "@{U}", "@{UpStream}", "@{push}", "@{yesterday}", "@{0}"]) if rng.random() < 0.7 else ""
    if rng.random() < 0.3:
        when = rng.choice(TIMES) + rng.choice([0, 0, 0, 1, -1]) if TIMES and rng.random() < 0.7 else 1700000000 + rng.randrange(-4000, 200000)
        at = "@{%s}" % rng.choice([lambda: str(when), lambda: str(when), lambda: time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(when)), lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(when)), lambda: time.strftime("%b %d %Y", time.gmtime(when)),
                                   lambda: rng.choice(["now", "yesterday", "1.week.ago", "3 years ago", "noon", "last.month", "20 years ago", "foo", "two", "never", "1.day", "1980-01-01", "today", "last", "x1", "-", "", "1 ", " 1"])])()
    if rng.random() < 0.15:
        base, at = "", "@{-%d}" % rng.choice([1, 1, 1, 2, 3, 9, 0])
    if rng.random() < 0.06:   # `@{-1}@{u}`, `@@{1}`
        base, at = rng.choice(["@", "@{-1}", "@{-2}", "main@{u}", "@{u}"]), rng.choice(["@{1}", "@{u}", "@{push}", "@{now}", "@{0}", ""])
    whole = (base or ("" if at else "HEAD")) + at + rng.choice(["", "", "", "", "~1", "^", "^2", "^0", "^{}", "^{commit}", "~2^2", "^{tree}", "~0", "^{object}", "^{tag}", "^{blob}", "^{nope}", "~99999999999"][:12 if rng.random() < 0.85 else 18])
    if rng.random() < 0.1:
        whole += "^{/%s}" % words(rng)
    if rng.random() < 0.08:
        whole += rng.choice([":a.txt", ":", ":b.txt", ":nope", ":./a.txt", ":../x", ":a.txt/x", ":a.txt/"])
    if rng.random() < 0.08:
        whole = rng.choice([":/%s", ":/%s", ":/%s", ":/%s^", ":/%s~1"]) % words(rng)
    elif rng.random() < 0.06 and IDS:
        c = rng.choice(IDS)
        whole = rng.choice([c[:7], c[:4], c[:5], c[:8].upper(), c, "v1-3-g" + c[:7], "x y-3-g" + c[:7], "t1-g" + c[:7], "a-b-12-g" + c[:rng.choice([4, 10])], "main-1-g" + c[:6] + "z", "HEAD-x-g" + c[:7], "@-1-g" + c[:7], ":/x-1-g" + c[:7]])
    return whole


IDS = []    # of the commits in the last repository
TIMES = []  # when its reflogs were written


def words(rng):
    return rng.choice(["fix", "fix", "change", "Merge", "nothing like it", "^fix", "^bar", "fix$", "end$", "x.*y", "foo.*bar", "foo..bar", "[^a]fix", "(two|one)", "\\(two\\)", "!-fix", "!-.", "!!odd", "!x", "", "a\\.b", "caf", "caf\u00e9", "é", "f{1}ix", "(", "\\bfix\\b", "foo$", "^$", "more$", "\\w+ one", "."])


def question(rng, there):
    revs = [rng.choice([lambda: name(rng, there), lambda: name(rng, there), lambda: name(rng, there) + rng.choice(["^!", "^@", "^-", "^-1", "^-2", "^-0"]), lambda: name(rng, there) + ".." + name(rng, there), lambda: name(rng, there) + "...", lambda: ".." + name(rng, there), lambda: name(rng, there) + "..." + name(rng, there), lambda: "^" + name(rng, there)])()
            for _ in range(rng.choice([1, 1, 1, 2]))]
    if rng.random() < 0.12:
        revs = rng.choice([["--reflog"], ["--reflog"], ["--reflog", "--single-worktree"], ["--single-worktree", "--reflog"], ["--single-worktree", "--all"], ["--all", "--single-worktree"], ["--default", name(rng, there)], ["--default", "HEAD~1", "--end-of-options"]]) + rng.choice([[], [], revs, ["--not", "HEAD~1"]])
    elif rng.random() < 0.1:
        revs = ["--end-of-options"] + revs
    elif rng.random() < 0.25:
        revs = rng.choice([["--branches=fix"], ["--branches=fix/*"], ["--branches=[a-t]*"], ["--remotes=origin"], ["--remotes=or*"], ["--glob=heads"], ["--glob=heads/m*"], ["--glob", "refs/tags"], ["--exclude=main", "--branches"], ["--exclude=refs/heads/main", "--all"],
                           ["--exclude=HEAD", "--all"], ["--exclude=worktrees/*", "--all"], ["--exclude=*HEAD", "--all"], ["--exclude=origin/*", "--remotes"], ["--exclude=t1", "--tags"], ["--exclude=*/two", "--glob=heads/fix"], ["--tags=t?"], ["--all"]]) + rng.choice([[], [], ["--not", "HEAD~1"], ["--not", "--branches=m*"]])
    more = rng.choice([[], [], [], ["-n2"], ["--left-right"], ["--ignore-missing"], ["--reverse"], ["--left-only"], ["--right-only"], ["--cherry-pick"], ["--source"], ["--first-parent"]])
    if rng.random() < 0.2:
        revs = rng.choice([["--no-walk"], ["--no-walk"], ["--no-walk=unsorted"], ["--no-walk=sorted"], ["--no-walk", "--do-walk"]]) + revs + ([name(rng, there)] if rng.random() < 0.5 else [])
        if rng.random() < 0.1:
            rng.shuffle(revs)
    for _ in range(rng.choice([0, 0, 0, 0, 1])):
        more += rng.choice([["--min-parents=%d" % rng.randrange(-1, 4)], ["--max-parents=%d" % rng.randrange(-1, 3)], ["--max-age=%d" % rng.randrange(1699990000, 1700200000)], ["--min-age=%d" % rng.randrange(1699990000, 1700200000)], ["--encoding=UTF-8"], ["--encoding", "utf8"], ["--no-merges", "--no-max-parents"],
                            ["--since-as-filter=%d" % rng.randrange(1699990000, 1700200000)], ["--count"], ["--root"], ["--author=A"], ["--grep=fix"]])
    return ["-G.", rng.choice(["--format=%h %m %s", "--oneline"]), *more, *revs, *rng.choice([[], [], [], ["--"], ["--", "a.txt"], ["a.txt"], ["*.txt"], [":!a.txt"], [":/b.txt"], ["nope"]])]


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
            IDS[:] = subprocess.run([git, "log", "--all", "--reflog", "--format=%H"], cwd=places[0], env=base_env(git), capture_output=True).stdout.decode().split()
            TIMES[:] = [int(t) for t in subprocess.run([git, "log", "--all", "--reflog", "--format=%ct"], cwd=places[0], env=base_env(git), capture_output=True).stdout.split()]
            tally["repositories"] += 1
            for _ in range(150):
                args, where = question(rng, there), rng.choice(places)
                env = {**base_env(git), "PICKAXE_CACHE_DIR": os.path.join(scratch, "cache"), **rng.choice([{}, {}, {"PICKAXE_WAY": "index"}, {"PICKAXE_NO_INDEX": "1"}])}
                ask = lambda p, **e: subprocess.run([p, "log", *args], cwd=where, env={**env, **e}, capture_output=True, timeout=30)
                y = ask(program, PICKAXE_NO_GIT="1")
                if y.returncode == 125 and rng.random() < 0.75:   # mostly what git refuses, so look only at some
                    tally["handed to git"] += 1
                    continue
                x = ask(git)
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
    print("of a quarter of these, handed over although git answers:", [(k[0], n) for k, n in reasons.most_common(60) if k[1]][:12])
    return 1 if tally["DIFFERENT"] else 0


if __name__ == "__main__":
    sys.exit(main())
