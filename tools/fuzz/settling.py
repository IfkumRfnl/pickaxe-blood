#!/usr/bin/env python3
"""How a single commit is settled: files that come, go, move and change, many with the same number of hits, so that what one
file says is often made up for by another.

    settling.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N] [--crowds] [--copies]

Sizes in src/settle.blood that have no switch are reached with real ones: files that are put off because they are large, and
more files on both sides than are worth an early answer. --prints: with -p, --stat and the like, which need a verdict about every
file. --crowds: nearly always a small limit for renames (diff.renameLimit, -l), so that some commits have too many files for them. git
then warns when it is done, with the limit that it would have taken, and that depends on where a search ends. --copies: git looks for
copies in nearly every question, because of diff.renames or an option, and most have something printed. Saved differences: compare.py replay.
"""
import os
import random
import sys

import gen_repo
import walks
from common import base_env, new_scratch, pick
from compare import options, run_seeds, summary
from gen_query import Query
from graphs import write_graph

LINES = [b"foo", b"foo", b"foo x", b"bar foo foo", b"}", b"", b"bar", b"  return", b"x", b"FOO", b"f\xc3\xb6o", b"foo\r", b"\xff foo", b"baz", b"foo f\xc3\xb6 foo"]
FOLDERS = [b"", b"a/", b"a/b/", b"a/b/c/", b"d/", b"d/e/", b"g/h/i/j/", b"a b/"]
ENDS = [b".c", b".x", b".t", b".n", b""]
RULES = [b"n[0-2]/** -diff", b"n[13-5]/** -diff\nn3/** diff", b"*.x -diff", b"*.t diff", b"*.n binary", b"a/** -diff", b"d/* diff", b"*.c !diff", b"/a/b/c/* diff", b"* -diff", b"[attr]own -diff\n*.c own", b"*.t diff=up", b"d/** diff=up", b"*.x diff=bin"]
START = 1700000000
CROWDS = False
COPIES = False
# git's option for copies in all its forms, alone and with what undoes it or makes more of it.
LIKENESS = [["-C"], ["-C"], ["-C"], ["-C50%"], ["-C90%"], ["-C30"], ["-C100%"], ["-C%d" % 7], ["--find-copies"], ["--find-copies=20%"], ["--find-copies=70"], ["-M", "-C"], ["-C", "-M"], ["-C", "--no-renames"], ["--no-renames", "-C"],
            ["-C", "-M80%"], ["-C10", "-M"], ["-C", "-C"], ["--find-copies-harder"], ["-C", "--find-copies-harder"], ["--find-copies-harder", "--no-find-copies-harder"], ["-C", "-C", "--no-find-copies-harder"], ["-C60", "-C40"], ["--find-copies-harder", "--no-renames"]]


class Maker:
    def __init__(self, rng, store):
        self.rng, self.s, self.serial = rng, store, 0
        self.folders = rng.choice([1, 1, 5])    # how often whole folders move, so that the same one is at several paths

    def text(self):
        rng = self.rng
        lines = [rng.choice(LINES) for _ in range(rng.choice([0, 1, 2, 5, 20]))]
        if rng.random() < 0.08:   # so large that it is put off, once or twice; the text at the far end
            filler = [b"%x" % rng.getrandbits(200) for _ in range(rng.choice([500, 2000, 25000 if rng.random() < 0.1 else 1000]))]
            lines = filler + lines if rng.random() < 0.7 else lines + filler
        if rng.random() < 0.1:
            lines.insert(rng.randrange(len(lines) + 1), b"\0" + rng.choice([b"", b"foo"]))
        return lines

    def edit(self, lines):
        rng, lines = self.rng, list(lines)
        for _ in range(rng.choice([1, 1, 2, 4])):
            what, n = rng.random(), len(lines)
            if what < 0.35 or n == 0:
                lines.insert(rng.randrange(n + 1), rng.choice(LINES))
            elif what < 0.6:   # moved: the same lines on both sides
                x = lines.pop(rng.randrange(n))
                lines.insert(rng.randrange(n), x)
            elif what < 0.75:
                lines.pop(rng.randrange(n))
            elif what < 0.9:
                lines[rng.randrange(n)] = rng.choice(LINES)
            elif what < 0.95:
                lines.insert(rng.choice([0, n]), b"\0")
            else:
                lines = [x.replace(b"\0", b"") for x in lines]
        return lines

    def name(self):
        self.serial += 1
        return self.rng.choice(FOLDERS) + b"f%d" % self.rng.choice([self.serial, self.rng.randrange(8)]) + self.rng.choice(ENDS)

    def step(self, files):
        """One commit: {path: (mode, lines)}."""
        rng, files = self.rng, dict(files)
        for _ in range(rng.choice([1, 1, 2, 3])):
            what, names = pick(rng, [(6, "change"), (3, "add"), (2, "go"), (4, "move"), (2, "copy"), (2, "swap"), (2 * self.folders, "folder moves"), (1.5 * self.folders, "folder goes"), (2 * self.folders, "folder copies"), (1.2, "large"), (1.5, "many"), (1, "type"), (1, "mode"), (3 if COPIES else 0.5, "twin")]), sorted(files)
            if what == "add" or not names:
                files[self.name()] = (gen_repo.FILE, self.text())
            elif what == "large":   # several that are put off, of which one or none counts
                filler = [b"%x" % rng.getrandbits(200) for _ in range(rng.choice([1500, 2500]))]
                lucky = rng.randrange(4)
                for i in range(3):
                    p = rng.choice([b"", b"d/", b"g/"]) + b"large%d.c" % i
                    files[p] = (gen_repo.FILE, [b"%d" % rng.randrange(99)] + filler + ([b"foo"] if i == lucky else []))
            elif what == "many":   # more than 64 come, and as often as not as many go
                folder, body = b"many%d/" % rng.randrange(3), [self.text()[:3] for _ in range(3)]
                old = [p for p in names if p.startswith(b"many")]
                if old and rng.random() < 0.7:
                    gone = {p: files.pop(p) for p in old}
                    if rng.random() < 0.6:
                        for p, (mode, lines) in gone.items():
                            files[folder + rng.choice([b"", b"in/"]) + p.rpartition(b"/")[2]] = (mode, self.edit(lines) if rng.random() < 0.05 else lines)
                else:
                    for i in range(rng.choice([10, 64, 65, 80])):
                        files[folder + b"%d" % i + rng.choice(ENDS)] = (gen_repo.FILE, [b"%d" % i] + rng.choice(body))
            else:
                p = rng.choice(names)
                mode, lines = files[p]
                if what == "change":
                    files[p] = (mode, self.edit(lines))
                elif what == "go":
                    del files[p]
                elif what in ("move", "copy"):
                    if what == "move":
                        del files[p]
                    files[self.name()] = (mode, self.edit(lines) if rng.random() < 0.6 else lines)
                elif what == "swap":   # one goes, another with the same number of hits comes
                    del files[p]
                    files[self.name()] = (gen_repo.FILE, rng.sample(lines, len(lines)) if rng.random() < 0.5 else [b"new %d" % rng.randrange(99)] * 3 + [x for x in lines if b"foo" in x])
                elif what.startswith("folder"):
                    folder = p.rpartition(b"/")[0]
                    if not folder:
                        continue
                    to = rng.choice([b"n%d" % rng.randrange(6), b"a/n%d" % rng.randrange(3), b"d/n%d" % rng.randrange(3)]) + rng.choice([b"", b"/deep"])
                    for q in [q for q in names if q.startswith(folder + b"/") and q in files]:
                        x = files[q] if what == "folder copies" else files.pop(q)
                        if what != "folder goes":
                            files[to + q[len(folder):]] = x
                elif what == "twin" and mode != gen_repo.LINK:   # a copy of a file that changes as well, and in one of them the text is gone or somewhere else
                    if sum(x.startswith(b"filler") for x in lines) < 8:
                        files[p] = (mode, lines + [b"filler %d" % rng.randrange(99) for _ in range(12)])
                    else:
                        without = [x for x in lines if b"foo" not in x]
                        files[p] = (mode, lines + [b"y"] if rng.random() < 0.7 else without)
                        files[self.name()] = (mode, rng.choice([without, lines, rng.sample(lines, len(lines)), without + [b"foo"]]))
                elif what == "type":
                    files[p] = (gen_repo.LINK, [rng.choice([b"foo", b"foofoo", b"x"])]) if mode != gen_repo.LINK else (gen_repo.FILE, self.text())
                elif mode != gen_repo.LINK:
                    files[p] = (gen_repo.EXEC if mode == gen_repo.FILE else gen_repo.FILE, lines)
        # A file cannot be a folder as well.
        folders = {p[:i] for p in files for i in range(len(p)) if p[i:i + 1] == b"/"}
        return {p: x for p, x in files.items() if p not in folders}


def content(mode, lines):
    if mode == gen_repo.LINK:
        return (lines or [b"foo"])[0] or b"x"
    return b"\n".join(lines) + (b"\n" if lines and len(lines) % 5 else b"")


def small_limit(rng):
    out = "[diff]\n\trenameLimit = %d\n" % rng.choice([1, 1, 2, 2, 3, 4, 5, 7, 10, 20]) if rng.random() < 0.85 else ""
    return out + ("[merge]\n\trenameLimit = %d\n" % rng.randint(1, 20) if rng.random() < 0.15 else "")


def build(rng, root, git, loose=False):
    s = gen_repo.Store("sha1")
    maker, count = Maker(rng, s), rng.randrange(4, 40)
    states, commits = [], []
    for i in range(count):
        parents = [] if i == 0 else [i - 1] + ([rng.randrange(i - 1)] if i > 2 and rng.random() < 0.1 else [])
        files = maker.step(states[parents[0]] if parents else {})
        states.append(files)
        who = b"C <c@example.com> %d +0000\n" % (START + i)
        tree = s.tree({p: (m, s.put(b"blob", content(m, x))) for p, (m, x) in files.items()})
        commits.append(s.put(b"commit", b"tree " + tree.encode() + b"\n" + b"".join(b"parent " + commits[q].encode() + b"\n" for q in parents) + b"author " + who + b"committer " + who + b"\nm%d\n" % i))
    work = os.path.join(root, "r")
    top = os.path.join(work, ".git")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    config = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + (small_limit(rng) if CROWDS else rng.choice(["", "", "", "[diff]\n\trenameLimit = %d\n" % rng.choice([1, 3, 70]), "[diff]\n\trenames = false\n", "[diff]\n\trenames = copies\n"])) + rng.choice(["", "[diff \"bin\"]\n\tbinary = true\n"])
    if COPIES and rng.random() < 0.6:
        config += "[diff]\n\trenames = %s\n" % rng.choice(["copies", "copies", "copy", "Copies", "true"])
    if rng.random() < (0.35 if CROWDS else 0.15):
        config += "[diff \"up\"]\n\ttextconv = tr a-z A-Z <\n"
    for name, text in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", config),
                       ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(sorted(("%s refs/heads/t%d\n" % (c, i) for i, c in enumerate(commits)), key=lambda x: x[41:-1])))):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
    rules = rng.sample(RULES, rng.choice([0, 0, 1, 2, 3]))
    if rules:
        with open(os.path.join(work, ".gitattributes"), "wb") as f:
            f.write(b"\n".join(rules) + b"\n")
    if rng.random() < 0.15:
        os.makedirs(os.path.join(work, "a"))
        with open(os.path.join(work, "a", ".gitattributes"), "wb") as f:
            f.write(rng.choice(RULES[2:8]) + b"\n")
    if not loose and rng.random() < 0.8:
        s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, rng.choice(["none", "ofs", "ref", "mix"]), odd_rev=0.2)
    else:
        s.write_loose(os.path.join(top, "objects"), list(s.objects))
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits, repo.env = root, "r", [c.encode() for c in commits], {"LC_ALL": rng.choice(["C", "C.UTF-8", "en_US.UTF-8"])}
    kind = rng.choice(["none", "none", "", "bloom"])
    repo.features = ["settling", "graph " + (kind or "plain")]
    if kind != "none":
        repo.features += write_graph(git, base_env(git), work, top, rng, commits, kind)
    return repo


def question(rng, n, *_):
    look = rng.choice(["-Sfoo", "-Sfoo", "-Gfoo", "-Gfoo", "-Gfoo$", "-Sfoo x", "-Sbar", "-G^x", "-G}", "-Gfoo.*foo", "-Gfoo.", "-Gf[^x]*foo", "-SFOO", "-GFOO", "-G^$", "-G.", "-Sfoo\nfoo"])
    more = ["-n%d" % rng.choice([1, 1, 2, 3, 5, 9, 60])] if rng.random() < 0.9 else []
    for _ in range(rng.choice([0, 0, 0, 1, 2])):
        more += rng.choice([["-i"], ["--no-renames"], ["-a"], ["--first-parent"], ["--skip=%d" % rng.randrange(4)], ["--name-status"], ["-p"], ["--no-textconv"], ["--pickaxe-regex"] if look[1] == "S" else ["-i"], ["--diff-filter=" + rng.choice("AMDR")], ["--reverse"]])
    if CROWDS:
        more += rng.choice([[]] * 9 + [["-m"], ["-m", "--merges"], ["-l%d" % rng.randint(1, 20)], ["-M"], ["--find-renames=%d" % rng.randint(20, 90)], ["--skip=%d" % rng.randint(1, 9)], ["--skip=%d" % rng.randint(1, 3)], ["--reverse"], ["--name-status"], ["--stat"], ["-p"], ["--raw", "-l0"]])
    if rng.random() < (0.7 if COPIES else 0.06):
        more += rng.choice(LIKENESS)
    if COPIES:
        more += rng.choice([[]] * 3 + [["-p"], ["--stat"], ["--raw"], ["--name-status"], ["--summary"], ["--numstat"], ["-p", "--stat", "--summary"], ["--pickaxe-all", "--name-status"], ["--pickaxe-all", "-p"], ["--compact-summary"], ["-z", "--raw"], ["-z", "--numstat"],
                             ["--diff-filter=C"], ["--diff-filter=C", "--raw"], ["--diff-filter=R", "--raw"], ["--diff-filter=c", "--name-status"], ["--diff-filter=CR", "--stat"], ["--diff-filter=A", "-p"], ["--diff-filter=M"], ["--word-diff"], ["-W", "-p"], ["--diff-filter=C", "--dirstat"]])
    tip = rng.choice([[], [], ["t%d" % rng.randrange(n)], ["--all"], [rng.choice(["HEAD", "t%d" % rng.randrange(n)]) + walks.steps(rng, n)]])
    limit = ["--"] + rng.choice([["a"], ["d", "a/b"], ["*.c"], [":!a"], ["many0", "many1"], ["n0", "n1", "a"], ["*.x", "*.t"]]) if rng.random() < 0.3 else []
    return Query([x.encode() for x in [look, "--format=%h %s"] + more + tip + limit])


def main():
    global CROWDS, COPIES
    if "--copies" in sys.argv:
        sys.argv.remove("--copies")
        COPIES = True
    if "--crowds" in sys.argv:
        sys.argv.remove("--crowds")
        CROWDS = True
    sys.argv.insert(1, "walks")
    if "--seed" in sys.argv:
        at = sys.argv.index("--seed")
        sys.argv[at:at + 2] = ["--seeds", "%s:1000000000000" % sys.argv[at + 1]]
    o = options(__doc__, ("walks",))
    if "--queries" not in sys.argv:
        o.queries = 40
    o.time = o.time or 60
    # The same rounds as for the walk, with other repositories and questions.
    walks.build, walks.question = build, question
    o.job = walks.walk_seed
    o.scratch = new_scratch("settling-")
    try:
        return summary(o, run_seeds(o))
    finally:
        import shutil
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
