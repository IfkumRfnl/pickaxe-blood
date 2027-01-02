#!/usr/bin/env python3
"""Searches limited to folders of one to six hundred files: which way the program takes depends on how many files there are, how
often they change, how rare the text is, how many hits are wanted, and on whether a graph, filters and an index are there.

    wide.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N] [--prints]

Each question is asked as usual twice, with other sizes, and once with PICKAXE_WAY=direct. One in two is asked once more, often with -p or --stat, by a
reader that goes after some lines: what it got by then has to be the beginning of git's answer. Saved differences: compare.py replay.
"""
import os
import random
import shutil
import subprocess
import sys

import gen_repo
import walks
from common import Settings, base_env, middle, new_scratch, pick
from compare import Asker, options, run_seeds, summary
from gen_query import Query
from graphs import write_graph

HEAVY = float(os.environ.get("FUZZ_HEAVY", 0.08))     # how often a repository has a few large files that nearly every commit changes
SIZES = [1, 1, 2, 5, 12, 40, 64, 65, 130, 300, 600]
START = 1700000000


def heavy(rng, s):
    """Generated files of up to a megabyte, all in one folder and most of them different in each commit. What is asked for is rare
    and far away, or nowhere. Returns the states."""
    size, number, count = rng.choice([(1000000, 6, 25), (1000000, 10, 12), (300000, 10, 50), (100000, 10, 120)])
    lines = [[b"%d %d some text of a generated file" % (k, i) for i in range(size // 40)] for k in range(number)]
    ids, states = [None] * number, []
    for i in range(count):
        for k in range(number):
            if ids[k] and rng.random() < 0.15:
                continue
            for _ in range(rng.choice([1, 1, 3])):
                lines[k][rng.randrange(len(lines[k]))] = b"%d %d %s" % (k, i, pick(rng, [(20, b"changed"), (1, b"foo"), (5 if i < 4 else 0.05, b"rare"), (0.3, b"bar foo")]))
            ids[k] = s.put(b"blob", b"\n".join(lines[k]) + b"\n")
        states.append({**{b"gen/out/g%d" % k: (gen_repo.FILE, x) for k, x in enumerate(ids)}, b"src/f": (gen_repo.FILE, s.put(b"blob", b"%d\nfoo\n" % (i // 3)))})
    return states


def build(rng, root, git):
    s, count = gen_repo.Store("sha1"), rng.choice([30, 120, 300, 800] * 4 + [1500, 2600])
    given = heavy(rng, s) if rng.random() < HEAVY else None
    if given:
        count = len(given)
    folders = [(b"gen", 10), (b"gen/out", 10), (b"src", 1)] if given else [(b"d%d" % i if rng.random() < 0.6 else b"d%d/in/n%d" % (i % 3, i), rng.choice(SIZES)) for i in range(rng.randint(2, 7))]
    paths = [b"gen/out/g%d" % k for k in range(10)] + [b"src/f"] if given else [b"%s/f%d" % (f, k) for f, n in folders for k in range(n)] + [b"top", b"other"]
    busy = [rng.choice(paths) for _ in range(rng.choice([2, 10, 60]))]    # files that change over and over
    dates = pick(rng, [(8, "usual"), (1, "equal"), (1, "leaps"), (2, "old branches")])
    text = lambda i: b"\n".join([b"%d" % i] + [pick(rng, [(10, b"foo"), (10, b"x"), (3, b"foo foo"), (0.15, b"bar"), (0.03, b"rare"), (6, b"}")]) for _ in range(rng.choice([1, 2, 4]))]) + b"\n"
    files = {p: (gen_repo.FILE, s.put(b"blob", text(0) if rng.random() < 0.3 else b"x\n")) for p in paths if rng.random() < 0.9}
    states, commits, latest = [], [], 0
    for i in range(count):
        parents = [i - 1] if i else []
        if i > 5 and rng.random() < 0.12:
            parents = [i - 1, max(0, i - rng.choice([2, 5, 40, 300]))]
        elif i > 5 and rng.random() < 0.12:
            parents = [max(0, i - rng.choice([2, 3, 9]))]
        files = dict(states[parents[0]]) if parents else files
        if given:
            files = given[i]
        for p in [] if given else [rng.choice(busy if rng.random() < 0.7 else paths) for _ in range(rng.choice([1, 1, 2, 5]))]:
            if rng.random() < 0.08:
                files.pop(p, None)
            else:
                files[p] = (gen_repo.FILE, s.put(b"blob", text(i)))
        if rng.random() < 0.02 and not given:   # a whole folder moves
            f, to = rng.choice(folders)[0], b"d%d/moved" % rng.randrange(5)
            for p in [p for p in files if p.startswith(f + b"/")]:
                files[to + p[len(f):]] = files.pop(p)
        states.append(files)
        when = {"usual": START + i * 10, "equal": START, "leaps": START + i * 100000 * rng.choice([1, 1, 1, -1]), "old branches": START + i * 10 - (50000 if parents and parents[0] != i - 1 else 0)}[dates]
        latest = max(latest, when)
        who = b"C <c@example.com> %d +0000\n" % when
        commits.append(s.put(b"commit", b"tree " + s.tree(files).encode() + b"\n" + b"".join(b"parent " + commits[q].encode() + b"\n" for q in parents) + b"author " + who + b"committer " + who + b"\nm%d\n" % i))
    work = os.path.join(root, "r")
    top = os.path.join(work, ".git")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    refs = sorted(("%s refs/heads/t%d\n" % (c, i) for i, c in enumerate(commits) if i % 7 == 0 or i > count - 9), key=lambda x: x[41:-1])
    for name, content in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", "[core]\n\trepositoryformatversion = 0\n\tbare = false\n"), ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(refs))):
        with open(os.path.join(top, name), "w") as f:
            f.write(content)
    kinds = {b"commit": 0, b"tree": 1, b"blob": 2}
    objects, newest = sorted(reversed(s.objects), key=lambda x: kinds[s.objects[x][0]]), []
    if rng.random() < 0.4:   # the last commits are not packed yet
        newest = [x for x in list(s.objects)[-rng.choice([3, 30, 200]):]]
        s.write_loose(os.path.join(top, "objects"), newest)
    s.write_pack(os.path.join(top, "objects"), [x for x in objects if x not in set(newest)], rng, rng.choice(["none", "ofs", "ofs", "ref"]), odd_rev=0.1)
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits, repo.env = root, "r", [c.encode() for c in commits], {"LC_ALL": "C"}
    kind = rng.choice(["none", "none", "none", "", "bloom", "bloom", "split-bloom", "part"])
    repo.features = ["wide", "graph " + (kind or "plain"), "dates " + dates, "folders " + " ".join("%d" % n for _, n in folders)]
    if kind != "none":
        repo.features += write_graph(git, base_env(git), work, top, rng, commits, kind)
    repo.wide = [f.decode() for f, _ in folders], [p.decode() for p in busy], count
    build.last = repo.wide
    return repo


def question(rng, n, *_):
    folders, busy, count = build.last
    look = pick(rng, [(4, "-Sfoo"), (3, "-Gfoo"), (3, "-Sbar"), (2, "-Gbar"), (2, "-Srare"), (1, "-Grare"), (1, "-Snot there"), (1, "-G."), (1, "-Gfoo.*foo"), (1, "-S}"), (0.5, "-S7")])
    limit = rng.choice([[rng.choice(folders)], [rng.choice(folders)], [rng.choice(folders)], rng.sample(folders, min(2, len(folders))), [rng.choice(busy)], rng.sample(busy, min(len(busy), 3)), ["d%d" % rng.randrange(5)], [rng.choice(folders) + "/f1*"], ["*f3"], ["d1", "top"],
                        [rng.choice(folders), ":!" + rng.choice(busy)]])
    more = [] if rng.random() < 0.55 else ["-n%d" % rng.choice([1, 1, 2, 3, 5, 10, 20, 21, 50, 100, 300])]
    for chance, option in ((0.12, ["--reverse"]), (0.08, ["--first-parent"]), (0.08, ["--no-merges"]), (0.06, ["--skip=%d" % rng.choice([1, 5, 40])]), (0.06, ["--no-renames"]), (0.06, ["-C"]), (0.06, ["--cc"]), (0.05, ["-c", "--raw"]), (0.05, ["--full-diff"]), (0.04, ["--full-history"]),
                           (0.08, ["--since=%d" % (START + rng.randrange(count) * 10)]), (0.05, ["--until=%d" % (START + rng.randrange(count) * 10)])):
        if rng.random() < chance:
            more += option
    tip = "t%d" % (count - 1 - rng.randrange(min(8, count)))
    revs = pick(rng, [(8, []), (2, [tip]), (2, [tip + "~%d" % rng.randrange(1, max(2, count // 2))]), (2, [tip + "~%d..%s" % (rng.randrange(1, max(2, count // 2)), tip)]), (1, ["--all"]), (1, [tip, "^" + tip + "~9"])])
    return Query([x.encode() for x in [look, "--format=%h %s"] + more + revs + ["--"] + limit])


def early_reader(asker, query, want, rng, count):
    """What a reader has got when it goes, or None when all is well."""
    argv, cwd = asker.command(asker.o.program, query, True)
    env = asker.program_env(count % 2 == 0, False, query=query)
    p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, restore_signals=True)
    got = b"".join(p.stdout.readline() for _ in range(count))
    p.stdout.close()
    said, code = p.stderr.read(), p.wait()
    lines = b"".join(want.out.splitlines(True)[:count])
    if got == lines and not said and code in (0, -13, 141):
        return None
    return "DIFFERENCE an early reader, %d lines, exit %s, stderr %r\n  %s\n  git %r\n  program %r" % (count, code, said[:200], asker.shell(query, count % 2 == 0, False), lines[-300:], got[-300:])


def wide_seed(o, seed, deadline):
    tally, reports = walks.walk_seed(o, seed, deadline)
    rng, root = random.Random("early%d" % seed), os.path.join(o.scratch, "e%d" % seed)
    try:
        repo = build(random.Random("walk%d" % seed), root, o.git)
        asker, settings = Asker(o, repo), Settings(random.Random("early settings%d" % seed), o.set)
        for _ in range(o.queries // 2):
            query = question(rng, len(repo.commits))
            query.args[:0] = rng.choice([[], [], [b"-p"], [b"--stat"], [b"-p", b"--stat"], [b"--name-only"]])
            want = asker.git(query)
            if want.code or not want.out:
                continue
            asker.settings = {**{k: v for k, v in settings.next().items() if k != "PICKAXE_WAY"}, **(middle(rng) if rng.random() < 0.5 else {})}
            tally["compared"] += 1
            tally["native"] += 1
            if report := early_reader(asker, query, want, rng, rng.choice([1, 2, 5, 10, 20, 40, 100, 400])):
                tally["different"] += 1
                tally["different", "early reader"] += 1
                reports.append(report)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return tally, reports


def main():
    sys.argv.insert(1, "walks")
    if "--seed" in sys.argv:
        at = sys.argv.index("--seed")
        sys.argv[at:at + 2] = ["--seeds", "%s:1000000000000" % sys.argv[at + 1]]
    o = options(__doc__, ("walks",))
    if "--queries" not in sys.argv:
        o.queries = 40
    o.time = o.time or 60
    walks.build, walks.question, walks.WAYS, walks.MIDDLE = build, question, [None, None, "direct"], 0.5
    o.job, o.scratch = wide_seed, new_scratch("wide-")
    try:
        return summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
