#!/usr/bin/env python3
"""`--follow -- FILE` and `log.follow`: files that move, are copied, go and come back, on several branches that are merged again.

    following.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N]

Most files are made from others and are about as much alike as git asks for. A few are the same but for their names, have carriage
returns with a rule about them, or are links and submodules. The walk is one with merges, odd dates, ranges, filters for messages and
commit-graphs of all kinds. git 2.56 to 2.97 keeps the name of the file for each commit, the others keep one for all, so ask both.
Saved differences: compare.py replay.
"""
import os
import random
import shutil
import sys

import gen_repo
import walks
from common import base_env, new_scratch, pick
from compare import options, run_seeds, summary
from gen_query import Query
from graphs import write_graph
from lines import CONVERTERS

START = 1700000000
FOLDERS = [b"", b"", b"a/", b"a/b/", b"c/", b"a b/", b"c/d/e/"]
NAMES = [b"x.c", b"y.c", b"x.h", b"main.c", b"z.t", b"Makefile", b"\xc3\xbc.c", b"w[1].c", b"q\"q", b"s*", b"g"]
WORDS = [b"foo", b"foo", b"bar", b"baz", b"return", b"int", b"x", b"}", b"", b"  if", b"else", b"f\xc3\xb6o"]
RULES = [b"*.c -diff", b"*.c diff", b"*.h diff", b"a/** -diff", b"x.c binary", b"c/* diff", b"*.t diff=up", b"*.c diff=up", b"*.c diff=bad", b"*.c diff=bin", b"* !diff"]
FILES = [b"a/x.c"]      # those of the repository at hand


class Maker:
    def __init__(self, rng):
        self.rng = rng
        self.families = [self.text() for _ in range(rng.choice([1, 2, 4]))]
        self.names = [d + n for d in FOLDERS for n in rng.sample(NAMES, 3)]
        self.size = rng.choice([2, 6, 6, 20, 90])

    def text(self):
        rng = self.rng
        return [b" ".join(rng.choice(WORDS) for _ in range(rng.randrange(1, 5))) + b" %d" % rng.randrange(60) for _ in range(rng.choice([0, 1, 3, 8, 15, 30, 60]))]

    def fresh(self):
        """A new file, which may still be like others."""
        rng = self.rng
        mode, lines = gen_repo.FILE, rng.choice(self.families) if rng.random() < 0.5 else self.text()
        if rng.random() < 0.04:
            return gen_repo.LINK, [rng.choice([b"foo", b"x", b"a/x.c"])]
        return mode, self.edit(lines, rng.random() * 0.7)

    def edit(self, lines, much):
        rng = self.rng
        out = [x for x in lines if rng.random() > much * 0.6]
        for _ in range(int(len(lines) * much * rng.random()) + (rng.random() < 0.5)):
            out.insert(rng.randrange(len(out) + 1), b" ".join(rng.choice(WORDS) for _ in range(3)))
        if rng.random() < 0.05:
            out = [x.rstrip(b"\r") + b"\r" for x in out]
        elif rng.random() < 0.03:
            out = [x.rstrip(b"\r") for x in out]
        elif rng.random() < 0.02:
            out.insert(0, b"\0")
        return out

    def step(self, files):
        rng, files = self.rng, dict(files)
        for _ in range(rng.choice([1, 1, 1, 2, 3])):
            names = sorted(files)
            what = pick(rng, [(5, "change"), (3, "add"), (2, "go"), (4, "move"), (3, "copy"), (1, "swap"), (1, "folder"), (0.5, "mode"), (0.4, "module"), (0.6, "back")])
            if what == "add" or not names or len(files) < self.size and rng.random() < 0.5:
                for _ in range(rng.choice([1, 1, 3]) if len(files) < self.size else 1):
                    files[rng.choice(self.names)] = self.fresh()
                continue
            p = rng.choice(names)
            mode, lines = files[p]
            if what == "change" and mode == gen_repo.FILE:
                files[p] = (mode, self.edit(lines, rng.random() * 0.4))
            elif what == "go":
                del files[p]
            elif what in ("move", "copy") and mode != gen_repo.SUBMODULE:
                if what == "move":
                    del files[p]
                to = rng.choice(self.names) if rng.random() < 0.6 else rng.choice(FOLDERS) + p.rpartition(b"/")[2]
                files[to] = (mode, lines if mode != gen_repo.FILE or rng.random() < 0.4 else self.edit(lines, rng.random() ** 2))
            elif what == "swap":
                q = rng.choice(names)
                files[p], files[q] = files[q], files[p]
            elif what == "folder":
                folder, to = p.rpartition(b"/")[0], rng.choice([b"c", b"a", b"n/m", b"old"])
                if folder and to != folder:
                    for q in names:
                        if q.startswith(folder + b"/") and q in files:
                            files[to + q[len(folder):]] = files.pop(q)
            elif what == "mode" and mode in (gen_repo.FILE, gen_repo.EXEC):
                files[p] = (gen_repo.EXEC if mode == gen_repo.FILE else gen_repo.FILE, lines)
            elif what == "module":
                files[b"mod"] = (gen_repo.SUBMODULE, [b"%040x" % rng.randrange(3)])
            elif what == "back" and self.gone:
                q, was = rng.choice(self.gone)
                files[q] = was
        self.gone = getattr(self, "gone", []) + [(p, x) for p, x in files.items() if rng.random() < 0.1]
        folders = {p[:i] for p in files for i in range(len(p)) if p[i:i + 1] == b"/"}
        return {p: x for p, x in files.items() if p not in folders}

    gone = []


def build(rng, root, git, long=False):
    global FILES
    s, maker, count = gen_repo.Store("sha1"), Maker(rng), rng.randrange(5, 60)
    branchy = rng.choice([0, 0.15, 0.4])
    dates = pick(rng, [(8, "usual"), (1, "equal"), (2, "skewed"), (1, "backwards")])
    states, commits, ever = [], [], set()

    def put(mode, lines):
        if mode == gen_repo.SUBMODULE:
            return lines[0].decode()
        return s.put(b"blob", (lines or [b"foo"])[0] or b"x" if mode == gen_repo.LINK else b"\n".join(lines) + (b"\n" if lines and len(lines) % 7 else b""))
    for i in range(count):
        parents = [] if i == 0 or rng.random() < 0.02 else [i - 1 if rng.random() > branchy else rng.randrange(max(0, i - 8), i)]
        if parents and rng.random() < branchy:
            q = rng.randrange(max(0, i - 12), i)
            if q not in parents:
                parents.append(q)
        files = dict(states[parents[0]]) if parents else {}
        if len(parents) > 1:   # some of the other side, under its names there
            other = states[parents[1]]
            for p in set(files) | set(other):
                if rng.random() < 0.3:
                    if p in other:
                        files[p] = other[p]
                    else:
                        files.pop(p)
        if len(parents) < 2 or rng.random() < 0.4:
            files = maker.step(files)
        folders = {p[:k] for p in files for k in range(len(p)) if p[k:k + 1] == b"/"}
        files = {p: x for p, x in files.items() if p not in folders}
        states.append(files)
        ever.update(files)
        when = START + i * 10
        if dates == "equal":
            when = START
        elif dates == "skewed":
            when += rng.randrange(-60, 60)
        elif dates == "backwards":
            when = START - i
        who = b"%s <c@example.com> %d +0000\n" % (rng.choice([b"Ann", b"Bob"]), when)
        tree = s.tree({p: (m, put(m, x)) for p, (m, x) in files.items()})
        commits.append(s.put(b"commit", b"tree " + tree.encode() + b"\n" + b"".join(b"parent " + commits[q].encode() + b"\n" for q in parents) + b"author " + who + b"committer " + who + b"\nm%d\n" % i))
    now = sorted(states[-1])
    FILES = now * 3 + sorted(ever) if now else sorted(ever) or [b"nope"]
    work = os.path.join(root, "r")
    top = os.path.join(work, ".git")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    config = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + rng.choice(["", "", "", "[diff]\n\trenameLimit = %d\n" % rng.choice([0, 1, 2, 3, 4]), "[diff]\n\trenames = %s\n" % rng.choice(["false", "copies"])])
    config += rng.choice(["", "", "[log]\n\tfollow = %s\n" % rng.choice(["true", "true", "false", "1", "yes", "merges"])]) + rng.choice(["", "[diff \"bin\"]\n\tbinary = true\n", CONVERTERS])
    for name, text in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", config),
                       ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(sorted(("%s refs/heads/t%d\n" % (c, i) for i, c in enumerate(commits)), key=lambda x: x[41:-1])))):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
    rules = rng.sample(RULES, rng.choice([0, 0, 1, 2]))
    if rules:
        with open(os.path.join(work, ".gitattributes"), "wb") as f:
            f.write(b"\n".join(rules) + b"\n")
    if rng.random() < 0.7:
        objects = list(s.objects)
        if rng.random() < 0.6:   # as git writes them
            kinds = {b"commit": 0, b"tree": 1, b"blob": 2}
            objects = sorted(reversed(objects), key=lambda x: kinds[s.objects[x][0]])
        s.write_pack(os.path.join(top, "objects"), objects, rng, rng.choice(["none", "ofs", "ref", "mix"]), odd_rev=0.2)
    else:
        s.write_loose(os.path.join(top, "objects"), list(s.objects))
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits, repo.env = root, "r", [c.encode() for c in commits], {"LC_ALL": "C"}
    kind = rng.choice(["none", "none", "", "bloom", "bloom", "part", "split-bloom"])
    repo.features = ["following", "graph " + (kind or "plain"), "dates " + dates]
    if kind != "none":
        repo.features += write_graph(git, base_env(git), work, top, rng, commits, kind)
    return repo


SHOWS = [[], [], [], ["--name-status"], ["--raw"], ["-p"], ["--stat"], ["--summary"], ["-p", "--stat"], ["--name-only"], ["--numstat", "-z"], ["--compact-summary", "--raw"]]


def question(rng, n, *_):
    look = rng.choice(["-Sfoo", "-Sfoo", "-Gfoo", "-G.", "-G.", "-G.", "-Sint", "-S1", "-S2", "-Gbar$", "-G^foo", "-Sreturn", "-Snothing", "-SFOO", "-GBAR"])
    path = rng.choice(FILES) if rng.random() < 0.95 else rng.choice([b"a", b"a/b", b"c", b"nope", b".", b"*.c", b"a/", b":(top)a/x.c", b":/x.c", b":(literal)s*", b":(icase)A/X.C", b":(glob)a/*", b":!a"])
    ref = lambda: rng.choice(["t%d" % (n - 1), "t%d" % (n - 1), "t%d" % rng.randrange(n), "HEAD"]) + (walks.steps(rng, n) if rng.random() < 0.15 else "")
    revs = rng.choice([[], [], [], [], [ref()], [ref()], [ref() + ".." + ref()], [ref(), "^" + ref()], ["--all"], ["--all"], [ref(), "--not", ref()], [ref(), ref()], ["--since=%d" % (START + rng.randrange(n) * 10)], ["--until=%d" % (START + rng.randrange(n) * 10)],
                       [ref() + "..." + ref()] if rng.random() < 0.2 else []])
    more = []
    for _ in range(rng.choice([0, 0, 1, 1, 2, 3])):
        more += rng.choice([["-n%d" % rng.choice([1, 1, 2, 3, 5, 9, 60])]] * 4 + [["--skip=%d" % rng.randrange(1, 9)], ["--reverse"], ["--reverse"], ["--first-parent"], ["--first-parent"], ["--no-merges"], ["--merges"], ["--author=Ann"], ["--grep=m1"], ["--grep=m2", "--invert-grep"],
                             ["-i"], ["-a"], ["--no-renames"], ["-M"], ["-M%d" % rng.randint(10, 99)], ["-C"], ["-C%d" % rng.randint(10, 99)], ["--pickaxe-all"], ["--no-textconv"], ["--diff-filter=" + rng.choice("AMDRCrc")], ["--diff-filter=RC"], ["--full-diff"], ["-z"], ["--word-diff"], ["-R"], ["-m"], ["--topo-order"], ["--graph"], ["--parents"], ["--relative"], ["--exit-code"], ["--full-history"], ["--color=always"], ["-p", "--color", "--color-moved"], ["-w"], ["--dirstat"], ["--since-as-filter=%d" % (START + 200)]])
    if rng.random() < 0.25:   # a graph has to know of all commits, also of those without the file
        more += rng.choice([["--graph"], ["--graph"], ["--graph", "--oneline"], ["--graph", "--date-order"], ["--graph", "--all"], ["--graph", "--grep=m[1-5]"], ["--graph", "--author=Ann"], ["--parents"], ["--parents", "--oneline"], ["--topo-order"], ["--date-order"], ["--author-date-order"]])
    follow = pick(rng, [(20, ["--follow"]), (4, []), (1, ["--no-follow"]), (0.5, ["--follow=merges"]), (0.5, ["--no-follow", "--follow"])])
    paths = [path] if rng.random() < 0.97 else rng.choice([[], [path, rng.choice(FILES)]])
    args = [look, rng.choice(["--format=%h %s", "--format=%h %s", "--oneline", "--format=%h %p"])] + more + follow + rng.choice(SHOWS)
    head = args[2:]
    rng.shuffle(head) if all(not x.startswith("--not") for x in head) else None
    return Query([a if isinstance(a, bytes) else a.encode() for a in args[:2] + head + revs + ["--"] + paths])


def main():
    sys.argv.insert(1, "walks")
    if "--seed" in sys.argv:
        at = sys.argv.index("--seed")
        sys.argv[at:at + 2] = ["--seeds", "%s:1000000000000" % sys.argv[at + 1]]
    o = options(__doc__, ("walks",))
    if "--queries" not in sys.argv:
        o.queries = 40
    o.time = o.time or 60
    o.set.setdefault("PICKAXE_WAY", "")     # there is only one way
    walks.build, walks.question = build, question
    o.job = walks.walk_seed
    o.scratch = new_scratch("following-")
    try:
        return summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
