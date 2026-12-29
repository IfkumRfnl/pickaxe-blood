#!/usr/bin/env python3
"""The order and choice of commits alone: tangled histories with odd dates, ranges, path limits and commit-graphs.

    walks.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N]

`-G.` finds every commit that changes a line, so nothing that the walk gets wrong stays hidden. Each question is asked
three times, with PICKAXE_WAY=direct, =index and =newest (--set PICKAXE_WAY=... pins it). --prints: with -p, --stat and the like. Saved differences: compare.py replay.
"""
import os
import random
import shutil
import sys

import gen_repo
import prints
from common import Settings, base_env, new_scratch, pick
from compare import Asker, Tally, check, options, run_seeds, save_failure, shrink, summary
from gen_query import Query
from graphs import write_graph

PATHS = [b"a/x", b"a/y", b"b/x", b"b/d/z", b"c", b"a2/x", b"b/d2/\xc3\xa9", b"\xe9/x"]
LIMITS = [["a"], ["a"], ["b"], ["a/x"], ["a/x"], ["c"], ["a/x", "c"], ["b/d"], ["b/d/z"], ["b/d/"], ["a2"], ["a/"], ["b", "a/x"],
          ["*x"], ["b/*"], ["a*"], [":!a"], ["b", ":!b/d"], ["none"], ["a/x/none"], ["c/"], [":(icase)A"], [":(literal)a"], [":(glob)*/x"], ["b/d2"], ["."],
          [b"\xe9"], [b"b/d2/\xc3\xa9"]]
GRAPHS = ["none", "none", "", "bloom", "bloom", "bloom", "split", "split-bloom", "split-bloom", "part", "part"]
START = 1700000000


def build(rng, root, git):
    """A bare repository with one ref per commit."""
    # Now and then a long one, mostly along first parents: HEAD~200^2~15 has to lead somewhere.
    s, count, long = gen_repo.Store("sha1"), rng.randrange(5, 90), rng.random() < 0.12
    if long:
        count = rng.randrange(200, 700)
    skew = rng.choice([0, 3, 20, 200])
    paths = PATHS if rng.random() < 0.7 else PATHS[:5]
    # Few values, so that sides agree often and merges are simplified.
    blobs = {(p, v): s.put(b"blob", p + b" %d\n" % v) for p in paths for v in range(3)}
    states, commits, latest = [], [], 0
    for i in range(count):
        k = 0 if i == 0 or rng.random() < 0.04 else rng.choice([1, 1, 1, 2, 2, 3])
        parents = []
        while len(parents) < min(k, i):
            q = i - 1 if long and not parents else rng.choice([i - 1, max(0, i - rng.randrange(1, 12)), rng.randrange(i)])
            if q not in parents:
                parents.append(q)
        files = dict(rng.choice([states[q] for q in parents])) if parents else {}
        for p in rng.sample(paths, rng.choice([0, 1, 1, 2])):
            if rng.random() < 0.15:
                files.pop(p, None)
            else:
                files[p] = (gen_repo.FILE, blobs[p, rng.randrange(3)])
        states.append(files)
        when = START + i * rng.choice([0, 1, 1]) + (rng.randrange(-skew, skew + 1) if skew else 0)
        latest = max(latest, when)
        who = b"C <c@example.com> %d +0000\n" % when
        commits.append(s.put(b"commit", b"tree " + s.tree(files).encode() + b"\n" + b"".join(b"parent " + commits[q].encode() + b"\n" for q in parents)
                             + b"author " + who + b"committer " + who + b"\nm%d\n" % i))
    top = os.path.join(root, "r")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    refs = sorted(("%s refs/heads/t%d\n" % (c, i) for i, c in enumerate(commits)), key=lambda x: x[41:-1])
    for name, text in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", "[core]\n\trepositoryformatversion = 0\n\tbare = true\n"),
                       ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(refs))):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
    s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, "none")
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits, repo.env = root, "r", [c.encode() for c in commits], {"LC_ALL": "C"}
    kind = rng.choice(GRAPHS)
    repo.features = ["graph " + (kind or "plain")]
    if kind != "none":
        repo.features += write_graph(git, base_env(git), top, top, rng, commits, kind)
    return repo


def steps(rng, n):
    """What is put behind a name to go back from it: ~30, ^2~5, and now and then further than there is anything."""
    out = ""
    for _ in range(rng.choice([1, 1, 2, 3])):
        out += pick(rng, [(6, "~%d" % rng.randint(1, max(2, min(400, n)) if rng.random() < 0.3 else 12)), (3, "^2~%d" % rng.randrange(1, 16)), (2, "^2"), (1, "^"), (0.4, "^3"), (0.3, "~0"), (0.3, "^0"), (0.2, "^{commit}~2"), (0.2, "~")])
    return out


def question(rng, n):
    back = 0.3 if rng.random() < 0.5 else 0
    ref = lambda: ("t%d" % rng.choice([n - 1, rng.randrange(n), max(0, n - 1 - rng.randrange(8))]) if rng.random() < 0.98 else "HEAD") + (steps(rng, n) if rng.random() < back else "")
    since = lambda: START + rng.randrange(n)
    revs = rng.choice([[ref()], [ref()], [ref(), "--not", ref()], [ref(), "^" + ref()], [ref() + ".." + ref()], [ref() + ".." + ref()], [ref(), ref(), "--not", ref(), ref()], ["--all"],
                       ["--all"], ["--all", "--not", ref()], [ref() + ("..." if rng.random() < 0.4 else "..") + ref()], [ref(), "--since=%d" % since()], [ref(), "--until=%d" % since()], ["--all", "--since=%d" % since()],
                       [ref() + ".." + ref(), "--since=%d" % since()], [ref(), ref(), ref()]])
    if rng.random() < 0.2:
        # Everything that ends a walk early, together: it decides which parents of an old merge are read at all.
        revs = [ref() for _ in range(rng.randrange(1, 4))] + ["--not"] + [ref() for _ in range(rng.randrange(1, 3))] + ["--not", "--since=%d" % since()]
    more = []
    for _ in range(rng.choice([0, 0, 1, 1, 2])):
        more += rng.choice([["--reverse"], ["--first-parent"], ["--first-parent"], ["--no-merges"], ["-n%d" % rng.randrange(1, 9)], ["--skip=%d" % rng.randrange(9)]]) if rng.random() < 0.97 else ["-m"]
    if rng.random() < 0.25:   # the oldest hits of the newest N: with a small N only those are looked at
        more = ["--reverse", "-n%d" % rng.choice([1, 2, 3, 5, 9, 30, 200, 5000])] + rng.choice([[], [], ["--skip=%d" % rng.choice([1, 3, 20, 300])], ["--first-parent"], ["--no-merges"], ["--merges", "-m"], ["--no-merges", "--first-parent", "--skip=2"]])
        rng.shuffle(more)
    # Without a number of hits only a small part of the history is looked at newest first.
    if "--reverse" not in more and rng.random() < 0.5:
        more.append("-n%d" % rng.choice([1, 2, 3, 5, 9, 200]))
    limit = ["--"] + rng.choice(LIMITS) if rng.random() < 0.6 else []
    return Query([a if isinstance(a, bytes) else a.encode() for a in ["-G.", "--format=%h %ct"] + more + revs + limit])


def walk_seed(o, seed, deadline):
    rng, tally, reports = random.Random("walk%d" % seed), Tally(), []
    root = os.path.join(o.scratch, "w%d" % seed)
    try:
        repo = build(rng, root, o.git)
        asker = Asker(o, repo)
        tally["repositories"] += 1
        settings = Settings(random.Random("settings%d" % seed), o.set)
        for i in range(o.queries):
            query, want = question(rng, len(repo.commits)), None
            query.args[:0] = prints.some(rng, o.prints)
            for way in ([o.set["PICKAXE_WAY"]] if "PICKAXE_WAY" in o.set else ["direct", "index", "newest"]):
                index = rng.random() < 0.5
                asker.settings = {**settings.next(), "PICKAXE_WAY": way}
                if index:
                    asker.remember()
                kind, want, got = check(asker, query, index, True, want)
                if got is None:
                    break
                tally["compared"] += 1
                tally["with output"] += bool(want.out)
                tally["git failed"] += bool(want.code)
                if got.handed is None:
                    tally["native"] += 1
                else:
                    tally["handed"] += 1
                    tally["handed", got.handed] += 1
                if kind:
                    tally["different"] += 1
                    tally["different", kind] += 1
                    small, w, g = shrink(asker, query, index, kind) if o.shrink else query, want, got
                    if index:
                        asker.put_back()
                    k2, w2, g2 = check(asker, small, index)
                    if k2:
                        w, g = w2, g2
                    else:   # does not happen every time
                        small, kind = query, kind + " (not every time)"
                    reports.append(save_failure(o, asker, small, query, index, True, kind, w, g, "walk%d-%d" % (seed, i)))
                    break
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return tally, reports


def main():
    sys.argv.insert(1, "walks")
    if "--seed" in sys.argv:   # the first of the seeds
        at = sys.argv.index("--seed")
        sys.argv[at:at + 2] = ["--seeds", "%s:1000000000000" % sys.argv[at + 1]]
    o = options(__doc__, ("walks",))
    if "--queries" not in sys.argv:
        o.queries = 60
    if not o.time and o.seeds.endswith(":1000000000"):
        o.time = 60
    o.job = walk_seed
    o.scratch = new_scratch("walks-")
    try:
        return summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
