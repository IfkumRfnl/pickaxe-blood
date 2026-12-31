#!/usr/bin/env python3
"""The same question in every way that the program has, on a real repository, compared with each other and not with git. That is
much faster than git there, so it gets to rarer cases.

    ways.py --program P --git G --repo DIR [--time SECONDS] [--seed N] [--jobs N] [--behind N]

PICKAXE_WAY = newest, direct, index, far, short and unset; without an index, with a full one and with one that lacks the newest N
commits (--behind, default 2000); at the usual sizes and at others. Where two answers differ git is asked who is right. Every tenth
question goes to git in any case if it is about a short range.
"""
import argparse
import collections
import multiprocessing
import os
import random
import re
import shutil
import sys
import time

import prints
from common import Settings, base_env, find_git, middle, new_scratch, plain_copy, quote_all, run

SHOWS = [["-p"], ["--stat"], ["--name-only"], ["--raw"], ["--shortstat"], ["-p", "-z"], ["--numstat"]]
FORMATS = [["--oneline"], ["--oneline"], ["--format=%H"], [], ["--format=format:%h"], ["-z", "--format=%h %B"], ["--pretty=raw"]]


def facts(git, env, repo, rng):
    g = lambda *a: run([git, "-C", repo, *a], env, "/", 300).out
    commits = g("rev-list", "--first-parent", "-n6000", "HEAD").split()
    files = [f for f in g("-c", "core.quotepath=off", "ls-tree", "-r", "--name-only", "HEAD").split(b"\n") if f and not f.startswith(b'"')]
    words, lines = [], []
    for f in rng.sample(files, min(150, len(files))):
        t = g("cat-file", "blob", b"HEAD:" + f)[:60000]
        if b"\0" in t:
            continue
        w = re.findall(rb"[A-Za-z_][A-Za-z0-9_]{2,24}", t)
        words += rng.sample(w, min(4, len(w)))
        lines += [x.strip()[:40] for x in rng.sample(t.split(b"\n"), min(2, t.count(b"\n"))) if len(x.strip()) > 5]
    # Words of changes near the top, that are few.
    near = g("log", "-n60", "-p", "--format=", "HEAD")
    words += rng.sample(re.findall(rb"\n[+-][^+-].*?([A-Za-z_][A-Za-z0-9_]{4,24})", near), 60)
    return commits, files, words, lines or words


def question(rng, commits, files, words, lines, often=False):
    w = rng.choice(words) if rng.random() < 0.8 else rng.choice(lines)
    e = re.sub(rb"([][.*^$\\+?{}()|])", rb"\\\1", w)
    look = rng.choice([[b"-S" + w]] * 4 + [[b"-S" + w[:4]], [b"-G" + e], [b"-G" + e], [b"-G" + e + b".*[0-9]"], [b"-G^" + e], [b"-S" + w, b"-i"], [b"-S" + e, b"--pickaxe-regex"]])
    more = list(rng.choice(FORMATS))
    few = rng.random() < 0.8
    if few:
        more.append("-n%d" % rng.choice([1, 1, 2, 3, 5, 5, 10, 20, 60]))
        if rng.random() < 0.3:
            more += rng.choice(SHOWS)
    if often and few:
        more += prints.some(rng, True, 0)
    if rng.random() < 0.25:
        more += rng.choice([["--no-renames"], ["-C"], ["-C", "--name-status"], ["--first-parent"], ["--skip=%d" % rng.randrange(40)], ["-a"], ["--reverse"], ["--no-merges"]])
    near, far = sorted(rng.sample(range(len(commits)), 2)) if rng.random() < 0.7 else (0, rng.randrange(1, 40))
    far = min(far, near + rng.choice([5, 50, 500, 6000]))
    tip = rng.choice([[], [], [commits[near]], [commits[far] + b".." + commits[near]]])
    f = rng.choice(files)
    limit = [b"--"] + rng.choice([[f], [f, rng.choice(files)], [f.partition(b"/")[0]], [b"*" + os.path.splitext(f)[1] if b"." in f else f], [b":!" + f]]) if rng.random() < 0.35 else []
    return [x if isinstance(x, bytes) else x.encode() for x in look + more + tip + limit], far - near if tip and b".." in tip[0] else None


def work(o, n, end, out):
    rng, env, count, found = random.Random("ways%d-%d" % (o.seed, n)), base_env(o.git), collections.Counter(), []
    top = os.path.join(o.scratch, "w%d" % n)
    os.makedirs(top)
    known = facts(o.git, env, o.repo, rng)
    full, stale = os.path.join(o.scratch, "full"), os.path.join(o.scratch, "stale")
    settings = Settings(rng, large=True)
    while time.time() < end:
        args, length = question(rng, *known, o.prints)
        shows, answers = o.prints or any(a.encode() in args for s in SHOWS for a in s if a != "-z"), []
        for way in rng.sample(["newest", "direct", "index", "far", "short", None], 5):
            index = rng.choice([None, "full", "stale"])
            more = settings.next() if rng.random() < 0.5 else {}
            more.pop("PICKAXE_WAY", None)
            if way:
                more["PICKAXE_WAY"] = way
            elif rng.random() < 0.7:
                more.update(middle(rng))
            if way == "newest" and rng.random() < 0.4:
                more.update(PICKAXE_LOOK="1", PICKAXE_PATIENCE="1", PICKAXE_HEAVY=rng.choice(["3000", "100000", "1000000"]), BLOOD_THREADS=rng.choice(["2", "4", "9"]))
            if index:   # files in it are never changed, only replaced: links are as good as copies
                cache = os.path.join(top, "cache")
                shutil.rmtree(cache, ignore_errors=True)
                shutil.copytree(full if index == "full" else stale, cache, copy_function=os.link)
                more["PICKAXE_CACHE_DIR"] = cache
            else:
                more.update(PICKAXE_NO_INDEX="1", PICKAXE_CACHE_DIR=os.path.join(top, "none"))
            if not shows:
                more["PICKAXE_NO_GIT"] = "1"
            r = run([o.program, "log", *args], {**env, **more}, o.repo, 120)
            count["searches"] += 1
            count["index " + str(index)] += 1
            if r.handed is not None:
                count["handed to git"] += 1
                if r.out:
                    found.append("OUTPUT BEFORE HAND-OVER %s %s" % (quote_all(args), more))
                break
            answers.append((r, more))
        if not answers:
            continue
        count["questions"] += 1
        same = all(r.same(answers[0][0]) and r.code is not None for r, _ in answers)
        if same and (length is None or length > 600 or rng.random() > 0.1):
            continue
        want = run([o.git, "log", *args], env, o.repo, 300)
        count["asked git"] += 1
        for r, more in answers:
            if not r.same(want):
                count["DIFFERENT"] += 1
                found.append("DIFFERENT %s %s\n  git     %r\n  program %r" % (quote_all(args), more, (want.code, len(want.out), want.out[-200:], want.err[-200:]), (r.code, len(r.out), r.out[-200:], r.err[-200:])))
    out.put((count, found))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", default="git")
    p.add_argument("--repo", required=True)
    p.add_argument("--time", type=float, default=60)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--behind", type=int, default=2000)
    p.add_argument("--prints", action="store_true", help="most questions print patches, --stat and the like, in all their forms")
    o = p.parse_args()
    o.git, o.program, o.repo, o.scratch = find_git(o.git), os.path.abspath(o.program), os.path.abspath(o.repo), new_scratch("ways-")
    env, total, wrong = base_env(o.git), collections.Counter(), 0
    try:
        if o.seed % 2:   # every other seed: the same history without a commit-graph and .rev files
            o.repo = plain_copy(o.git, o.repo, os.path.join(o.scratch, "plain"), env)
        for kind, tip in (("full", "HEAD"), ("stale", "HEAD~%d" % o.behind)):
            tip = run([o.git, "rev-parse", tip], env, o.repo).out.strip()   # in a bare repository HEAD is a file as well
            r = run([o.program, "-Sno such text", tip], {**env, "PICKAXE_CACHE_DIR": os.path.join(o.scratch, kind), "PICKAXE_WAY": "index", "PICKAXE_NO_GIT": "1"}, o.repo, 600)
            if r.code or r.err:
                sys.exit("the index cannot be made: %r" % (r.err,))
        out, end = multiprocessing.Queue(), time.time() + o.time
        crew = [multiprocessing.Process(target=work, args=(o, n, end, out)) for n in range(o.jobs)]
        for c in crew:
            c.start()
        for _ in crew:
            count, found = out.get()
            total.update(count)
            wrong += len(found)
            for x in found:
                print(x, flush=True)
        for c in crew:
            c.join()
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)
    print("ways: " + ", ".join("%s %d" % x for x in sorted(total.items())))
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
