#!/usr/bin/env python3
"""The order and choice of commits alone: tangled histories with odd dates, ranges, path limits and commit-graphs.

    walks.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N]

`-G.` finds every commit that changes a line, as does `-S[^a]` where the number of letters changes, so nothing that the walk gets
wrong stays hidden. Each question is asked with PICKAXE_WAY=direct, =index and =newest, and without it (--set PICKAXE_WAY=... pins it). --prints: with -p, --stat and the like. --ranges: nearly all of them
about `A...B`, `A^!` and patterns for refs, together with whatever else ends a walk. --orders: every question
has --topo-order, --graph, --parents, --full-history or the like (orders.py). --sides: every question has --boundary, --children,
--ancestry-path, --simplify-merges or --simplify-by-decoration. --filters: every question has --grep, --author or --committer as well, which a graph and
other parents have to go by. --names: every question looks for messages, as in `t5^{/2}`, or has --no-walk, --max-age and the like. Saved
differences: compare.py replay.
"""
import os
import random
import re
import shutil
import sys
import time

import gen_repo
import orders
import prints
from common import Settings, base_env, middle, new_scratch, pick
from compare import Asker, Tally, check, options, run_seeds, save_failure, shrink, summary
from gen_query import Query
from graphs import write_graph

PATHS = [b"a/x", b"a/y", b"b/x", b"b/d/z", b"c", b"a2/x", b"b/d2/\xc3\xa9", b"\xe9/x"]
LIMITS = [["a"], ["a"], ["b"], ["a/x"], ["a/x"], ["c"], ["a/x", "c"], ["b/d"], ["b/d/z"], ["b/d/"], ["a2"], ["a/"], ["b", "a/x"],
          ["*x"], ["b/*"], ["a*"], [":!a"], ["b", ":!b/d"], ["none"], ["a/x/none"], ["c/"], [":(icase)A"], [":(literal)a"], [":(glob)*/x"], ["b/d2"], ["."],
          [b"\xe9"], [b"b/d2/\xc3\xa9"]]
GRAPHS = ["none", "none", "none", "none", "none", "", "bloom", "bloom", "bloom", "split", "split-bloom", "split-bloom", "part", "part"]
START = 1700000000
WAYS = ["direct", "index", "newest", ""]    # the last one leaves the choice to the program. wide.py asks in others
MIDDLE = 0.1    # how often a search is to change its way while it goes on
NAMES = False
SIDES_ONLY = False
FILTERS = 0.06  # how often a question has a filter for messages
RANGES = 0.45   # how often a question is about `A...B` and its like
PARENTS = []    # of the commits in the last repository, so that few names lead nowhere
TAGS = []       # the names of its tags and other refs


def build(rng, root, git):
    """A bare repository with one ref per commit."""
    # Now and then a long one, mostly along first parents: HEAD~200^2~15 has to lead somewhere.
    s, count, long = gen_repo.Store("sha1"), rng.randrange(5, 90), rng.random() < 0.12
    if long:
        count = rng.randrange(200, 700)
    skew = rng.choice([0, 3, 20, 200])
    # Without a graph a walk reads ahead by dates, so dates are what can lead it astray.
    dates = pick(rng, [(12, "usual"), (1, "equal"), (1, "zero"), (1, "backwards"), (2, "leaps"), (3, "old branches"), (1, "some are zero")])
    old = START - 5000
    paths = PATHS if rng.random() < 0.7 else PATHS[:5]
    # Text that is not UTF-8 in a locale that is: then git is asked whether some of the commits count.
    odd = rng.random() < 0.15
    # Few values, so that sides agree often and merges are simplified.
    blobs = {(p, v): s.put(b"blob", p + b" %d%s\n" % (v, b"\xfc" * v if odd else b"")) for p in paths for v in range(3)}
    states, commits, latest = [], [], 0
    PARENTS.clear()
    TAGS.clear()
    # Mostly lines, or many branches beside each other, or merges with many parents, or histories that have nothing to do with each other.
    shape, lonely = pick(rng, [(6, ([1, 1, 1, 2, 2, 3], 0.04)), (1, ([1, 1, 1, 1, 1, 2], 0.02)), (1, ([1, 2, 2, 3, 4, 5, 7], 0.04)), (1, ([1, 1, 2], 0.3))])
    apart = rng.random() < 0.5   # the author's date is another one
    encoded = rng.random() < 0.12   # what such a message says only git can tell
    for i in range(count):
        k = 0 if i == 0 or rng.random() < lonely else rng.choice(shape)
        parents = []
        while len(parents) < min(k, i):
            q = i - 1 if long and not parents else rng.randrange(i) if dates == "old branches" and rng.random() < 0.3 else rng.choice([i - 1, max(0, i - rng.randrange(1, 12)), rng.randrange(i)])
            if q not in parents:
                parents.append(q)
        PARENTS.append(parents)
        files = dict(rng.choice([states[q] for q in parents])) if parents else {}
        for p in rng.sample(paths, rng.choice([0, 1, 1, 2])):
            if rng.random() < 0.15:
                files.pop(p, None)
            else:
                files[p] = (gen_repo.FILE, blobs[p, rng.randrange(3)])
        states.append(files)
        when = START + i * rng.choice([0, 1, 1]) + (rng.randrange(-skew, skew + 1) if skew else 0)
        if dates == "equal":
            when = START
        elif dates == "zero" or dates == "some are zero" and rng.random() < 0.2:
            when = 0
        elif dates == "backwards":
            when = START - i * 7
        elif dates == "leaps":
            when = START + i * 100000 * rng.choice([1, 1, 1, -1]) + rng.choice([0, 0, 10 ** 8])
        elif dates == "old branches" and parents and parents[0] != i - 1:   # long ago, and merged later
            old += rng.randrange(3)
            when = old
        latest = max(latest, when)
        who = b"C <c@example.com> %d +0000\n" % when
        author = who if not apart else rng.choice([b"A <a@example.com> %d +0100\n" % max(0, when + rng.randrange(-9, 10)), b"A <a@example.com> %d +0000\n" % (START + rng.randrange(count)), b"A <a@example.com> %d +0000\n" % START]) \
            if rng.random() < 0.97 else rng.choice([b"A <a@example.com>\n", b"A a@example.com 5 +0000\n", b"A <a@example.com> 99999999999999999999999 +0000\n", b"A <a@example.com> 17e +0000\n", b"A <a@example.com> 1700000009\n"])
        commits.append(s.put(b"commit", b"tree " + s.tree(files).encode() + b"\n" + b"".join(b"parent " + commits[q].encode() + b"\n" for q in parents)
                             + b"author " + author + b"committer " + who + (b"encoding latin1\n" if encoded and rng.random() < 0.3 else b"") + b"\nm%d\n" % i + (b"\nmore\n\n  lines\n" if rng.random() < 0.1 else b"")))
    top = os.path.join(root, "r")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    # A commit with a branch counts for --simplify-by-decoration. So now and then most have names that are none of that.
    few = rng.random() < (0.6 if SIDES_ONLY else 0.1)
    refs = ["%s refs/%st%d\n" % (c, "" if few and i < count - 1 else "heads/", i) for i, c in enumerate(commits)]
    if few:
        refs += ["%s refs/heads/b%d\n" % (commits[i], i) for i in rng.sample(range(count), count // rng.choice([3, 8, 20]))]
    # Few tags and remote branches, for the patterns: some of them tags of tags, and one of a file.
    for i in rng.sample(range(count), min(count, rng.choice([0, 0, 3, 9, 30]))):
        at = commits[i]
        for _ in range(rng.choice([0, 1, 1, 2])):
            at = s.put(b"tag", b"object " + at.encode() + (b"\ntype commit" if at == commits[i] else b"\ntype tag") + b"\ntag v%d\ntagger T <t@example.com> %d +0000\n\nx\n" % (i, START + i))
        name = rng.choice(["refs/tags/v%d", "refs/tags/v%d", "refs/tags/deep/v%d", "refs/remotes/origin/r%d", "refs/remotes/up/r%d", "refs/other/o%d"]) % i
        refs.append("%s %s\n" % (at, name) + ("^%s\n" % commits[i] if at != commits[i] else ""))
        TAGS.append(re.sub("^refs/(tags|remotes)/", "", name))
    if len(refs) > count and rng.random() < 0.3:
        refs.append("%s refs/tags/file\n" % blobs[paths[0], 0])
    refs.sort(key=lambda x: x[41:].split("\n")[0].encode())
    for name, text in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", "[core]\n\trepositoryformatversion = 0\n\tbare = true\n"),
                       ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(refs))):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
    objects, storage = list(s.objects), rng.choice(["one pack", "one pack", "packs", "packs and loose", "loose"])
    delta = rng.choice(["none", "none", "ofs", "ref", "mix"])
    if rng.random() < 0.6:   # as git writes them: the commits first and the newest of them in front, then trees, then files
        kinds = {b"commit": 0, b"tag": 0.5, b"tree": 1, b"blob": 2}
        objects = sorted(reversed(objects), key=lambda x: kinds[s.objects[x][0]])
        if storage != "one pack" and rng.random() < 0.5:   # packs with nothing but commits, and with none
            storage = "commits apart"
            only = [x for x in objects if s.objects[x][0] == b"commit"]
            size = rng.choice([1, 3, 20, len(only)])
            for k in range(0, len(only), size) if len(only) // size < 40 else [0]:
                s.write_pack(os.path.join(top, "objects"), only[k:k + size if len(only) // size < 40 else None], rng, delta, odd_rev=0.25)
            objects = objects[len(only):]
    if storage == "commits apart":
        s.write_pack(os.path.join(top, "objects"), objects, rng, "none", odd_rev=0.25)
    elif storage != "one pack":   # the newest ones loose, as in a repository that is worked in; or here and there
        parts = rng.choice([2, 3, 5, 12]) if storage != "loose" else 0
        if rng.random() < 0.3:
            rng.shuffle(objects)
        size = len(objects) // (parts + 1) + 1 if storage == "packs and loose" else len(objects) // max(1, parts) + 1
        for k in range(parts):
            s.write_pack(os.path.join(top, "objects"), objects[k * size:(k + 1) * size], rng, delta, odd_rev=0.25)
        s.write_loose(os.path.join(top, "objects"), objects[parts * size:])
    else:
        s.write_pack(os.path.join(top, "objects"), objects, rng, delta, odd_rev=0.25)
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits, repo.env = root, "r", [c.encode() for c in commits], {"LC_ALL": "en_US.UTF-8" if odd else "C"}
    kind = rng.choice(GRAPHS)
    repo.features = ["graph " + (kind or "plain"), "dates " + dates, storage, "delta-" + delta] + ["not UTF-8"] * odd
    if kind != "none":
        repo.features += write_graph(git, base_env(git), top, top, rng, commits, kind)
        if rng.random() < 0.2:
            more = rng.choice(["[commitGraph]\n\tgenerationVersion = 1\n", "[commitGraph]\n\tgenerationVersion = 1\n", "[commitGraph]\n\tgenerationVersion = 2\n", "[core]\n\tcommitGraph = false\n"])
            with open(os.path.join(top, "config"), "a") as f:
                f.write(more)
            repo.features.append(" ".join(more.split()))
    return repo


def steps(rng, n):
    """What is put behind a name to go back from it: ~30, ^2~5, and now and then further than there is anything."""
    out = ""
    for _ in range(rng.choice([1, 1, 2, 3])):
        out += pick(rng, [(6, "~%d" % rng.randint(1, max(2, min(400, n)) if rng.random() < 0.3 else 12)), (3, "^2~%d" % rng.randrange(1, 16)), (2, "^2"), (1, "^"), (0.4, "^3"), (0.3, "~0"), (0.3, "^0"), (0.2, "^{commit}~2"), (0.2, "~")])
    return out


def leads(name):
    """Whether there is a commit behind `t12^2~5`; true when nobody knows."""
    m = re.match(r"t(\d+)", name)
    if not m or int(m[1]) >= len(PARENTS):
        return True
    at = int(m[1])
    for op, k in re.findall(r"([~^])(\d*)", re.sub(r"\^\{\w*\}", "", name[m.end():])):
        for _ in range(int(k or 1) if op == "~" else 1):
            n = 1 if op == "~" else int(k or 1)
            if n > len(PARENTS[at]):
                return False
            at = PARENTS[at][n - 1] if n else at
    return True


PATTERNS = ["t1*", "t[0-4]*", "t?", "*", "*", "t*[13579]", "t12", "", "t[!1-3]*", "v*", "deep", "deep/", "origin", "origin/*", "*/r*", "[a-u]*", "file", "nothing", "t\\1*", "**"]


def many(rng):
    """Options that name many commits at once: --glob=heads/t1*, --exclude=v1* --tags."""
    p = lambda: rng.choice(PATTERNS)
    out = []
    for _ in range(rng.choice([0, 0, 0, 1, 1, 2])):
        out.append("--exclude=" + rng.choice(["", "", "refs/heads/", "refs/tags/", "refs/remotes/", "refs/"]) + p() if rng.random() < 0.9 else rng.choice(["--exclude=HEAD", "--exclude=*", "--exclude=*HEAD"]))
    return out + rng.choice([["--glob=" + rng.choice(["heads/", "refs/heads/", "tags/", "refs/tags/", "remotes/", "", "refs/", "other/"]) + p()], ["--glob", "refs/heads/" + p()], ["--branches=" + p()], ["--branches=" + p()], ["--tags=" + p()],
                             ["--remotes=" + p()], ["--all"], ["--branches"], ["--tags"], ["--remotes"]])


SIDES = [[], [], [], [], ["--format=%h %m"], ["--left-right"], ["--left-right", "--oneline"], ["--left-only"], ["--right-only"], ["--left-only", "--left-right"], ["--cherry-pick"], ["--cherry-mark"], ["--cherry"], ["--cherry-pick", "--right-only", "--format=%m%h"],
         ["--source"], ["--source", "--oneline"], ["--format=%h %S"], ["--format=%S %m", "--oneline", "--decorate"], ["--source", "--left-right"]]


def question(rng, n, version=2098, ordered=False, odd=False):
    back = 0.3 if rng.random() < 0.5 else 0
    tail = lambda: "" if rng.random() < 0.93 else rng.choice(["^{commit}", "^{}", "^0", "^{object}", "^{commit}~1", "^{}^2"])
    # git reads the commit behind a tag later than one that is named itself, and that shows where something is excluded.
    draw = lambda: rng.choice(TAGS) + rng.choice(["", "", "", "", "", "^0", "^{}", "~1"]) if TAGS and rng.random() < 0.12 else ("t%d" % rng.choice([n - 1, rng.randrange(n), max(0, n - 1 - rng.randrange(8))]) if rng.random() < 0.98 else "HEAD") + (steps(rng, n) if rng.random() < back else "") + tail()


    def ref(end=""):
        names = [draw() for _ in range(6)]
        return next((x for x in names if leads(x + end)), names[0]) if rng.random() < 0.97 else names[0]
    since = lambda: rng.choice([START + rng.randrange(n), START + rng.randrange(n), START - 5000 + rng.randrange(40), START + rng.randrange(n) * 100000, 1])

    def around():
        what = rng.choice(["^!", "^!", "^!", "^@", "^@", "^-", "^-1", "^-2", "^-3"])
        return rng.choice(["", "", "", "^"]) + ref("^" + what[2:] if what[1] == "-" else "") + what
    revs = rng.choice([[ref()], [ref()], [ref(), "--not", ref()], [ref(), "^" + ref()], [ref() + ".." + ref()], [ref() + ".." + ref()], [ref(), ref(), "--not", ref(), ref()], ["--all"],
                       ["--all"], ["--all", "--not", ref()], [ref() + ("..." if rng.random() < 0.4 else "..") + ref()], [ref(), "--since=%d" % since()], [ref(), "--until=%d" % since()], ["--all", "--since=%d" % since()],
                       [ref() + ".." + ref(), "--since=%d" % since()], [ref(), ref(), ref()]])
    if rng.random() < 0.2:
        # Everything that ends a walk early, together: it decides which parents of an old merge are read at all.
        revs = [ref() for _ in range(rng.randrange(1, 4))] + ["--not"] + [ref() for _ in range(rng.randrange(1, 3))] + ["--not", "--since=%d" % since()]
    more = []
    if TAGS and rng.random() < 0.1:   # the commit behind a tag is read when its turn comes
        revs = rng.choice([["^" + ref(), rng.choice(TAGS), ref()], [ref() + ".." + rng.choice(TAGS), ref()], ["--not", ref(), "--not", "--tags"], ["--not"] + rng.sample(TAGS, min(2, len(TAGS))) + ["--not", "--tags"], [ref(), "^" + rng.choice(TAGS), rng.choice(TAGS)]])
    elif rng.random() < RANGES:
        # Where two sides part git reads ahead of its walk, and that shows where dates run backwards: alone, and with all that ends a walk.
        some = [lambda: [ref() + "..." + ref()]] * 6 + [lambda: ["..." + ref()], lambda: [ref() + "..."], lambda: [around()], lambda: [around()], lambda: many(rng)]
        revs = rng.choice(some)()
        for _ in range(rng.choice([0, 0, 1, 1, 2, 3])):
            extra = rng.choice([lambda: ["^" + ref()], lambda: ["^" + ref()], lambda: [ref()], lambda: ["--since=%d" % since()], lambda: ["--since=%d" % since()], lambda: ["--until=%d" % since()], lambda: ["--not"], lambda: [ref() + ".." + ref()], rng.choice(some)])()
            revs = revs + extra if rng.random() < 0.7 else extra + revs
        more += rng.choice(SIDES)
    elif rng.random() < 0.15:
        revs = many(rng) + rng.choice([[], [], ["--not", ref()], ["--not"] + many(rng), many(rng), ["--since=%d" % since()], ["^" + ref()], [ref()]])
    for _ in range(rng.choice([0, 0, 1, 1, 2])):
        more += rng.choice([["--reverse"], ["--first-parent"], ["--first-parent"], ["--no-merges"], ["-n%d" % rng.randrange(1, 9)], ["--skip=%d" % rng.randrange(9)], ["--merges", "-m"]][:6 if rng.random() < 0.9 else 7]) if rng.random() < 0.98 else ["-m"]
    if rng.random() < 0.25:   # the oldest hits of the newest N: with a small N only those are looked at
        more = [x for x in more if "=%" in x or "cherry" in x or "left" in x or "right" in x]
        last = ["--reverse", "-n%d" % rng.choice([1, 2, 3, 5, 9, 30, 200, 5000])] + rng.choice([[], [], ["--skip=%d" % rng.choice([1, 3, 20, 300])], ["--first-parent"], ["--no-merges"], ["--merges", "-m"], ["--no-merges", "--first-parent", "--skip=2"]])
        rng.shuffle(last)
        more += last
    # Without a number of hits only a small part of the history is looked at newest first.
    if "--reverse" not in more and rng.random() < 0.5:
        more.append("-n%d" % rng.choice([1, 2, 3, 5, 9, 200]))
    limit = ["--"] + rng.choice(LIMITS) if rng.random() < 0.6 else []
    settings = []
    alone = bool(limit) and rng.random() < 0.22
    if alone:   # without any order, which goes by other ways
        if rng.random() < 0.6:   # and from one place, where a walk passes over what changes nothing
            revs, more = [rng.choice(["t%d" % (n - 1), ref()])], [m for m in more if m.startswith("-n") or m == "--no-merges"]
        more += orders.choice(rng) + rng.choice([[], [], ["--skip=%d" % rng.randrange(1, 6)], ["--reverse", "-n%d" % rng.randrange(1, 6)], ["--full-diff"], ["--first-parent"]])
    if ordered or (rng.random() < 0.3 and not alone):
        groups, settings = orders.some(rng, version, bool(limit))
        if ["--graph"] in groups and rng.random() < 0.95:
            more = [a for a in more if a != "--reverse"]
        more += sum(groups, [])
    if SIDES_ONLY or rng.random() < 0.08:
        more += orders.sides(rng, ref)
        if "--ancestry-path" in more and rng.random() < 0.8 and not any(".." in r or r.startswith("^") or r == "--not" for r in revs):   # without that it is an error
            revs = revs + ["^" + ref()]
    if FILTERS == 1 and rng.random() < 0.3:
        # Under paths git looks for the parents to show at a certain moment, and with these it matters which one that is.
        more = rng.choice([["--graph"], ["--graph"], ["--parents", "--topo-order"], ["--parents"]]) + ["--first-parent"] * (rng.random() < 0.7) + rng.choice([[], [], ["--full-history"], ["--date-order"], ["-n%d" % rng.randrange(1, 9)]])
        limit = ["--"] + rng.choice(LIMITS)
    if rng.random() < FILTERS:
        more += orders.filters(rng)
    own = random.Random("names %r" % (more + revs + limit))
    if own.random() < (0.95 if NAMES else 0.06):   # what git reads to find a message counts as read when its walk begins
        digit = lambda: own.choice(["%d" % own.randrange(10), "%d$" % own.randrange(10), "%d%d" % (own.randrange(10), own.randrange(10)), "[%d-9]" % own.randrange(10), "!-%d" % own.randrange(10)])
        revs = [(w + "^{/" + digit() + "}" if own.random() < 0.9 else ("^" if w.startswith("^") else "") + ":/" + digit()) if re.fullmatch(r"\^?t\d+", w) and own.random() < 0.6 else w for w in revs]
        for _ in range(own.choice([0, 0, 1, 1, 2])):
            more = own.choice([["--min-parents=%d" % own.randrange(4)], ["--max-parents=%d" % own.randrange(3)], ["--max-age=%d" % since()], ["--min-age=%d" % since()], ["--since-as-filter=%d" % since()], ["--no-walk"], ["--no-walk=unsorted"], ["--single-worktree"]]) + more
    return Query([a if isinstance(a, bytes) else a.encode() for a in (["-S[^a]", "--pickaxe-regex"] if odd else ["-G."]) + ["--format=%h %ct"] + more + revs + limit], env=prints.config_variables(settings))


def walk_seed(o, seed, deadline):
    rng, tally, reports = random.Random("walk%d" % seed), Tally(), []
    root = os.path.join(o.scratch, "w%d" % seed)
    try:
        repo = build(rng, root, o.git)
        asker = Asker(o, repo)
        tally["repositories"] += 1
        settings = Settings(random.Random("settings%d" % seed), o.set)
        for i in range(o.queries):
            if deadline and time.time() > deadline:
                break
            query, want = question(rng, len(repo.commits), orders.version_of(o.git), o.orders, "not UTF-8" in repo.features), None
            query.args[:0] = prints.some(rng, o.prints)
            for way in ([o.set["PICKAXE_WAY"]] if "PICKAXE_WAY" in o.set else WAYS):
                turn = random.Random("middle%d-%d" % (seed, i))
                turn = middle(turn) if turn.random() < MIDDLE and way != "newest" and "PICKAXE_WAY" not in o.set else None
                index = rng.random() < 0.5 or turn is not None
                asker.settings = {**settings.next(), "PICKAXE_WAY": way} if way else {k: v for k, v in settings.next().items() if k != "PICKAXE_WAY"}
                if turn:
                    asker.settings = {**{k: v for k, v in asker.settings.items() if k != "PICKAXE_WAY"}, **turn}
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
                    tally["with a git"] += got.gits > 0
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
    global NAMES, RANGES, SIDES_ONLY, FILTERS
    sys.argv.insert(1, "walks")
    if "--ranges" in sys.argv:
        sys.argv.remove("--ranges")
        RANGES = 0.95
    if "--names" in sys.argv:
        sys.argv.remove("--names")
        NAMES = True
    if "--filters" in sys.argv:
        sys.argv.remove("--filters")
        FILTERS = 1
    if "--sides" in sys.argv:
        sys.argv.remove("--sides")
        SIDES_ONLY = True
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
