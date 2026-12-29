#!/usr/bin/env python3
"""A whole real history, printed by git and by the program: `log -G^ -p` shows nearly every commit, so a few thousand questions
compare each file that ever changed.

    history.py --program P --repo DIR [--git G] [--seeds A:B] [--time SECONDS] [--jobs N] [--window N] [--cache DIR]
    history.py --program P --repo DIR --cover="-p -U1" [--from N] [--to N]      each part of the history once, from the newest on
    history.py --program P --replay FOLDER

Each question is about at most N commits (--window, default 400) of the first parents, and what was merged there. Without --cover the
places, options and settings are drawn at random; the settings and the attributes, which name the languages, go into the environment,
for nothing is ever written into the repository. With --cache git's answers are kept as sums, and git runs again only where they
differ: a question depends on nothing but the seed, so the next build of the program is asked the same ones. A difference is cut
down to a commit, a file and few lines as in patches.py.
"""
import argparse
import hashlib
import json
import os
import random
import shutil
import sys

import narrow
import prints
from common import Result, Settings, new_scratch, pick
from compare import Tally, run_seeds

# Which rule belongs to which files. Only some of them are given in a question.
RULES = [b"*.c diff=cpp", b"*.h diff=cpp", b"*.rs diff=rust", b"*.py diff=python", b"*.pl diff=perl", b"*.pm diff=perl", b"*.sh diff=bash", b"*.md diff=markdown", b"*.html diff=html", b"*.css diff=css", b"*.java diff=java",
         b"*.js diff=java", b"*.js diff=cpp", b"*.ts diff=csharp", b"*.go diff=golang", b"*.rb diff=ruby", b"*.tex diff=tex", b"*.toml diff=ini", b"*.txt diff=markdown", b"*.f90 diff=fortran", b"*.php diff=php", b"*.kt diff=kotlin",
         b"*.po -diff", b"*.lock -diff", b"*.json diff=css", b"*.json binary", b"*.bin diff", b"*.png diff", b"Makefile diff=ini", b"* diff=default", b"*.txt diff=own", b"*.js diff=own", b"*.rs diff=own", b"*.rs diff=swift", b"t/** -diff"]


def attributes(rng, languages=True):
    if rng.random() < 0.35:
        return b"", []
    if not languages:
        return b"\n".join(rng.sample([x for x in RULES if b"diff=" not in x], 3)) + b"\n", []
    rules = rng.sample(RULES, rng.choice([1, 3, 8, 20])) if rng.random() < 0.7 else RULES[:24]
    extra = [("diff.own.xfuncname", rng.choice(["^[a-z].*", "^([A-Za-z_].*)$", "!^ *//\n^ *(.*[{(])$", "^(pub )?(fn .*)$"]))] if any(b"=own" in r for r in rules) else []
    return b"\n".join(rules) + b"\n", extra


def question(o, rng, both):
    size = len(both.line)
    count = min(size, pick(rng, [(1, rng.randint(1, 20)), (3, rng.randint(20, max(21, o.window)))]))
    a = rng.randrange(max(1, size - count + 1)) if rng.random() < 0.97 else size - count   # the last part has a commit without parents
    groups = [prints.look(rng, b" etas")] + prints.looks(rng) + prints.shown(rng, 0 if o.native else 0.03, 0)
    for chance, option in ((0.08, b"-n%d" % rng.randint(1, 50)), (0.05, b"--reverse"), (0.06, b"--first-parent"), (0.1, b"--no-merges")):
        if rng.random() < chance:
            groups.append([option])
    text, extra = attributes(rng, not o.no_languages)
    return prints.in_pager(rng, prints.Question(groups, both.between(a, min(size, a + count)), [], extra + prints.settings(rng, 0.75 if o.native else 0.5), text, {} if o.native else prints.variables(rng)))


class Sum:
    """git's answer, if only its sum is known: enough to see that another one is the same."""

    def __init__(self, d):
        self.d = d

    def same(self, r):
        return [r.code, len(r.out), digest(r.out), digest(r.err)] == self.d


def digest(data):
    return hashlib.blake2b(data, digest_size=16).hexdigest()


class Cached(narrow.Both):
    """Remembers what git said, and how many commits and files that was about."""

    def __init__(self, *a):
        super().__init__(*a)
        self.state = [self.o.state, open(self.o.git, "rb").read(200000).hex()[:64], self.said("version").decode()]

    def remember(self):
        """An index that is kept on the disk is too large to be held in memory as well."""
        if not self.o.index:
            super().remember()

    def put_back(self):
        if not self.o.index:
            super().put_back()

    def place(self, what, q):
        d = q.save()
        d["settings"] = [x for x in d["settings"] if x[0] != "core.attributesFile"]
        return os.path.join(self.o.cache, digest(json.dumps([self.state, what, d], sort_keys=True).encode()))

    def known(self, what, q, make):
        """The value that make() has, from the cache if it was asked for before."""
        if not self.o.cache:
            return make()
        path = self.place(what, q)
        try:
            with open(path) as f:
                return json.load(f)
        except (OSError, ValueError):
            value = make()
            if value is not None:
                with open(path + ".%d" % os.getpid(), "w") as f:
                    json.dump(value, f)
                os.replace(path + ".%d" % os.getpid(), path)
            return value

    def sum(self, q):
        """None when git took too long. What it said is kept until the next question."""
        self.last = None

        def make():
            r = self.git(q)
            self.last = r
            return None if r.code is None else [r.code, len(r.out), digest(r.out), digest(r.err)]
        return self.known("sum", q, make)

    def size(self, q):
        """How many commits and files there are in this part of the history. Not all of them have to be hits."""
        def make():
            out = self.said("log", "-m", "--first-parent", "--no-merges", "--no-renames", "--name-only", "-z", "--format=%x01", *[r.decode() for r in q.revs])
            return [out.count(b"\1"), max(0, out.count(b"\0") - out.count(b"\1"))]
        if not any(g[0] in (b"-G^", b"-G.") for g in q.groups) or any(g[0].startswith(b"-n") for g in q.groups):
            return 0, 0
        return self.known("size", q.but(groups=[], settings=[], attributes=b"", env={}), make)


def compare(both, q, index, more, tally, reports, label):
    """As in narrow.py, but git is not asked where its answer is known and the program says the same."""
    want = both.sum(q)
    if want and want[0] == 0 and both.last is None:
        got = both.program(q, index, more, True)
        calls = both.called()
        handed = got.handed
        if handed is not None and not got.out:
            got = both.program(q, index, more, False)
        if Sum(want).same(got):
            commits, files = both.size(q)
            tally.update({"searches": 1, "compared": 1, "with output": int(want[1] > 0), "commits": commits, "files": files, "bytes": want[1], "native": int(handed is None), "handed": int(handed is not None), "known": 1,
                          "with a git": int(any(x not in ("config", "var", "version") for x in calls) and handed is None)})
            if handed is not None:
                tally["handed", handed] += 1
            return
    if want or both.last is not None:
        narrow.compare(both, q, index, more, tally, reports, label, both.size, both.last)
    else:
        tally["git too slow"] += 1


def history_seed(o, seed, deadline):
    rng, tally, reports = random.Random("history%d" % seed), Tally(), []
    root = os.path.join(o.scratch, "h%d" % seed)
    os.makedirs(root)
    try:
        both = Cached(o, root, o.repo, o.line, False)
        both.cache = o.index or os.path.join(o.scratch, "cache")   # one for all: it takes a while to make
        switches = Settings(random.Random("settings%d" % seed), o.set, large=True)
        tally["repositories"] += 1
        if o.cover is not None:   # part number `seed`
            a = seed * o.window
            if a >= len(o.line):
                return tally, reports
            text, extra = attributes(rng, not o.no_languages)
            groups = [[x.encode()] for x in o.cover.split()]
            if not any(g[0][:2] in (b"-S", b"-G") for g in groups):
                groups.insert(0, [b"-G^"])
            q = prints.Question(groups, both.between(a, min(len(o.line), a + o.window)), [], extra, text)
            compare(both, q, rng.random() < 0.5, switches.next(), tally, reports, "part%d" % seed)
        else:
            for i in range(o.queries):
                q = question(o, rng, both)
                compare(both, q, rng.random() < 0.5, switches.next(), tally, reports, "history%d-%d" % (seed, i))
                if deadline and narrow.now() > deadline or len(reports) >= min(5, o.keep_going):
                    break
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return tally, reports


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    narrow.options(p)
    p.add_argument("--repo")
    p.add_argument("--window", type=int, default=400)
    p.add_argument("--cache", metavar="DIR", help="where git's answers are kept")
    p.add_argument("--index", metavar="DIR", type=os.path.abspath, help="where the program's index is kept from one run to the next; a large repository needs that")
    p.add_argument("--cover", metavar="OPTIONS", help="these options for the whole history, part by part")
    p.add_argument("--from", dest="first", type=int, default=0, metavar="N", help="with --cover: begin with this part")
    p.add_argument("--to", type=int, metavar="N", help="with --cover: and end before this one")
    p.add_argument("--replay", metavar="FOLDER")
    o = p.parse_args()
    whole = o.cover is not None and not o.time
    o = narrow.ready(o, "history")
    if whole:   # all parts, however long that takes
        o.time = 0
    if o.replay:
        return narrow.replay(o)
    o.repo = os.path.abspath(o.repo or sys.exit("--repo is missing"))
    if o.cache:
        o.cache = os.path.abspath(o.cache)
        os.makedirs(o.cache, exist_ok=True)
    o.scratch = new_scratch("history-")
    try:
        ask = narrow.Both(o, o.scratch, o.repo, (), False)
        o.line = ask.said("rev-list", "--first-parent", "HEAD").split()
        o.state = digest(b"\n".join(o.line))
        if not o.line:
            sys.exit("there is no history in " + o.repo)
        if o.cover is not None:
            parts = (len(o.line) + o.window - 1) // o.window
            o.seeds = "%d:%d" % (o.first, min(parts, o.to or parts))
            print("history: %d commits of the first parents in %d parts" % (len(o.line), parts), flush=True)
        o.job = history_seed
        narrow.beside(o)
        return narrow.summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
