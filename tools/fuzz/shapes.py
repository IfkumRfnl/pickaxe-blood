#!/usr/bin/env python3
"""Histories that the other generators do not make, and each question asked in every way that the program has.

    shapes.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N]

The lines are real ones (of this program), shuffled. Files go back and forth between two texts, whole states come back, the same
folder is at many paths, submodules, links and folders take each other's place, there is one huge commit near the top or a
thousand tiny ones, attributes change in the history while others are in the working tree, and binary files become text.

Each question goes to git once and to the program with PICKAXE_WAY = newest, direct, index, far, short and unset, without an
index, with a full one and with one that lacks the newest commits. What git has to print is asked with git allowed, as only then
its early start is part of it. Saved differences: compare.py replay.
"""
import glob
import os
import random
import shutil
import sys
import time

import gen_repo
import orders
import prints
from common import Settings, base_env, new_scratch, pick
from compare import Asker, Tally, check, options, run_seeds, save_failure, shrink, summary
from gen_query import Query
from graphs import write_graph

HERE = os.path.dirname(os.path.abspath(__file__))
POOL = [x for f in sorted(glob.glob(os.path.join(HERE, "../../src/*.blood")))[:20] for x in open(f, "rb").read().split(b"\n")]
WAYS = ["newest", "newest", "direct", "index", "index", "far", "short", None, None, None]
SUBMODULE = 0o160000
NAMES = [b"a", b"b.c", b"c.txt", b"d.bin", b"e\xc3\xa9.c", b"e\xcc\x81.c", b"\xe9\xff.c", b"sp ace", b"tab\t.c", b"q\"uote", b"back\\slash", b"nl\nx.c", b"UP.C", b"-dash", b"zz", b"a.c", b"a-b", b"a0"]
FOLDERS = [b"", b"", b"src/", b"src/deep/er/", b"a.d/", b"lib/", b"lib/src/", b"\xc3\xbc/", b"x y/"]
RULES = [b"*.c -diff", b"*.c diff", b"*.txt binary", b"*.bin diff", b"*.bin diff=up", b"src/** -diff", b"lib/** diff", b"lib/src/* !diff", b"/a -diff", b"copy[0-3]/** -diff", b"copy[24-9]/** diff",
         b"* -diff", b"* diff", b"[attr]mine diff=bin\n*.c mine", b"*.txt diff=up", b"huge/** -diff", b"x* diff=none", b"*.c -diff\nsrc/*.c diff", b"* text=auto"]
ODD = [b"foo f\xc3\xb6 foo", b"\xff foo", b"f\xc3\xb6o", b"foo\0foo"]    # lines about which only git is certain in some locale
START = 1700000000


class Maker:
    def __init__(self, rng):
        self.rng, self.s, self.serial = rng, gen_repo.Store("sha1"), 0
        some = rng.randrange(len(POOL) - 300)
        self.pool = POOL[some:some + 300]
        self.folders = FOLDERS + ([b"\xe9/"] if rng.random() < 0.1 else [])   # with this one git answers most questions
        words = [w for x in self.pool for w in x.replace(b"(", b" ").replace(b".", b" ").split() if 3 <= len(w) <= 12 and w.isalnum()] or [b"word"]
        self.words = [rng.choice(words) for _ in range(5)] + [b"foo", b"F\xc3\x96O"]
        self.mood = {k: rng.choice([0, 0, 1, 1, 4]) for k in ("edit", "flip", "copy", "move", "drop", "kind", "sub", "ends", "nul", "rules", "back", "new", "many", "none", "rename")}
        # Much that is new in each commit: from 1 KB on that a search has to read, the index is read as the commits need it.
        self.mood["fat"] = 12 if rng.random() < 0.3 else 0
        self.odd = rng.choice([0, 0, 0.03, 0.1])
        self.mood["edit"] += 1
        self.mood["new"] += 1
        self.pairs = [(self.text(), self.text()) for _ in range(3)]
        # Two texts with the same words in another order.
        self.pairs += [(x, b"\n".join(sorted(x.split(b"\n")))) for x, _ in self.pairs[:2]]

    def text(self, size=None):
        rng = self.rng
        lines = [rng.choice(ODD) if rng.random() < self.odd else rng.choice(self.pool) if rng.random() < 0.8 else b"%s %d" % (rng.choice(self.words), rng.randrange(3)) for _ in range(size or rng.choice([0, 1, 3, 10, 10, 40, 400 if rng.random() < 0.2 else 5]))]
        end = b"\r\n" if rng.random() < 0.15 else b"\n"
        return end.join(lines) + (end if lines and rng.random() < 0.8 else b"")

    def blob(self, data):
        return self.s.put(b"blob", data)

    def data(self, oid):
        return self.s.objects[oid][1]

    def name(self):
        self.serial += 1
        rng = self.rng
        return rng.choice(self.folders) + (rng.choice(NAMES) if rng.random() < 0.7 else b"f%d.c" % self.serial)

    def edit(self, d):
        rng, lines = self.rng, d.split(b"\n")
        for _ in range(rng.choice([1, 1, 2, 5])):
            i, what = rng.randrange(len(lines)), rng.random()
            if what < 0.3:
                lines.insert(i, rng.choice(self.words) + rng.choice([b"", b" x", b"(", b"\r"]))
            elif what < 0.5:
                lines[i] = rng.choice(self.pool)
            elif what < 0.7 and len(lines) > 1:
                x = lines.pop(i)
                lines.insert(rng.randrange(len(lines)), x)
            elif what < 0.85 and len(lines) > 1:
                lines.pop(i)
            else:
                lines[i] = lines[i][:len(lines[i]) // 2] + rng.choice(self.words) + lines[i][len(lines[i]) // 2:]
        return b"\n".join(lines)

    def step(self, files, states):
        rng = self.rng
        for _ in range(rng.choice([1, 1, 1, 2, 4])):
            what = pick(rng, [(w, k) for k, w in self.mood.items()])
            plain = [p for p, (m, _) in files.items() if m in (gen_repo.FILE, gen_repo.EXEC)]
            if what == "none":
                continue
            if what == "back" and states:
                files = dict(rng.choice(states[-30:]))
                continue
            if what == "new" or not plain:
                files[self.name()] = (gen_repo.FILE, self.blob(self.text()))
                continue
            p = rng.choice(plain)
            mode, oid = files[p]
            if what == "edit":
                files[p] = (mode, self.blob(self.edit(self.data(oid))))
            elif what == "fat":
                old = self.data(oid).split(b"\n")
                files[p] = (mode, self.blob(b"\n".join(old[:rng.randrange(20)] + self.text(rng.choice([40, 80, 200])).split(b"\n") + old[-rng.randrange(1, 20):])))
            elif what == "flip":
                a, b = rng.choice(self.pairs)
                files[p] = (mode, self.blob(b if self.data(oid) == a else a))
            elif what in ("copy", "move", "drop"):
                folder = p.rpartition(b"/")[0]
                if not folder:
                    continue
                to = rng.choice([b"", b"", b"copy%d/" % rng.randrange(10), b"src/", b"lib/copy%d/" % rng.randrange(4)]) + b"copy%d" % rng.randrange(10)
                for q in [q for q in files if q.startswith(folder + b"/")]:
                    x = files[q] if what == "copy" else files.pop(q)
                    if what != "drop":
                        files[to + q[len(folder):]] = x
            elif what == "rename":
                del files[p]
                files[self.name()] = (mode, oid if rng.random() < 0.5 else self.blob(self.edit(self.data(oid))))
            elif what == "kind":
                how = rng.randrange(3)
                if how == 0:
                    files[p] = (gen_repo.EXEC if mode == gen_repo.FILE else gen_repo.FILE, oid)
                elif how == 1:   # a link to a word, or with what the file held
                    files[p] = (gen_repo.LINK, oid if 0 < len(self.data(oid)) < 200 and b"\0" not in self.data(oid) else self.blob(rng.choice(self.words)))
                else:
                    links = [q for q, (m, _) in files.items() if m == gen_repo.LINK]
                    if links:
                        q = rng.choice(links)
                        files[q] = (gen_repo.FILE, files[q][1]) if rng.random() < 0.5 else (gen_repo.LINK, self.blob(rng.choice(self.words) * 2))
            elif what == "sub":
                subs = [q for q, (m, _) in files.items() if m == SUBMODULE]
                if subs and rng.random() < 0.6:
                    q = rng.choice(subs)
                    del files[q]
                    if rng.random() < 0.6:
                        files[q + rng.choice([b"", b"/x.c", b"/src/a"])] = (gen_repo.FILE, self.blob(self.text())) if rng.random() < 0.6 else (SUBMODULE, "%040x" % rng.getrandbits(160))
                else:
                    if rng.random() < 0.4:
                        del files[p]
                    files[rng.choice([p, self.name() + b".sub"]) if p not in files else self.name() + b".sub"] = (SUBMODULE, "%040x" % rng.getrandbits(160))
            elif what == "ends":
                d = self.data(oid)
                files[p] = (mode, self.blob(rng.choice([d.replace(b"\r\n", b"\n"), d.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"), d.rstrip(b"\n"), d + b"\n", d + rng.choice(self.words)])))
            elif what == "nul":   # binary, text again, or a NUL so far back that git does not see it
                d = self.data(oid)
                files[p] = (mode, self.blob(d.replace(b"\0", b"") if b"\0" in d else rng.choice([b"\0" + d, d + b"\0" + rng.choice(self.words), d + b"\n" + b"x" * 8000 + b"\n\0" + rng.choice(self.words)])))
            elif what == "rules":
                files[rng.choice([b"", b"src/", b"lib/"]) + b".gitattributes"] = (gen_repo.FILE, self.blob(b"\n".join(rng.sample(RULES, 2)) + b"\n"))
            elif what == "many":
                self.serial += 1
                old = [q for q in files if q.startswith(b"huge")]
                if old and rng.random() < 0.6:
                    go = b"huge%d/" % self.serial
                    for q in old:
                        m, o = files.pop(q)
                        if rng.random() < 0.95:
                            files[go + q.partition(b"/")[2]] = (m, self.blob(self.data(o) + rng.choice(self.words) + b"\n") if m != SUBMODULE and rng.random() < 0.03 else o)
                else:
                    texts = [self.text(rng.choice([1, 5, 30])) for _ in range(4)]
                    for i in range(rng.choice([20, 70, 130, 400])):
                        files[b"huge%d/%d/%d.c" % (self.serial, i % 5, i)] = (gen_repo.FILE, self.blob(b"%d\n" % i + rng.choice(texts)))
        folders = {p[:i] for p in files for i in range(len(p)) if p[i:i + 1] == b"/"}
        return {p: x for p, x in files.items() if p not in folders}


def build(rng, root, git):
    m = Maker(rng)
    s, count = m.s, rng.choice([5, 20, 20, 60, 60, 150, 600 if rng.random() < 0.3 else 100])
    if count > 200:   # tiny ones
        m.mood.update(copy=0, move=0, many=0, drop=0)
    huge = max(0, count - 1 - rng.randrange(6)) if rng.random() < 0.4 else -1
    states, commits, cut, body = [], [], 0, [b"", b"m", b"subject\n\nbody foo\n", b"two\nlines", b"caf\xe9"]
    for i in range(count):
        parents = [] if i == 0 or rng.random() < 0.004 else [i - 1 if rng.random() < 0.9 else rng.randrange(i)]
        if parents and i > 3 and rng.random() < 0.08:
            parents += [q for q in {rng.randrange(i) for _ in range(rng.choice([1, 1, 2]))} if q != parents[0]]
        files = dict(states[parents[0]]) if parents else {}
        if len(parents) > 1 and rng.random() < 0.5:
            files.update(states[parents[1]])
        if i == huge:
            m.mood, kept = {"many": 1, "edit": 2, "rename": 1}, m.mood
            for _ in range(4):
                files = m.step(files, states)
            m.mood = kept
        states.append(m.step(files, states))
        who = b"C <c@example.com> %d +0000\n" % (START + i // rng.choice([1, 1, 1, 3]))
        tree = s.tree(states[-1])
        encoding = b"encoding ISO-8859-1\n" if rng.random() < 0.1 else b""
        commits.append(s.put(b"commit", b"tree " + tree.encode() + b"\n" + b"".join(b"parent " + commits[q].encode() + b"\n" for q in parents) + b"author " + who + b"committer " + who + encoding + b"\n" + b"%d " % i + rng.choice(body)
                             if rng.random() < 0.95 else b"tree " + tree.encode() + b"\n" + b"".join(b"parent " + commits[q].encode() + b"\n" for q in parents) + b"author " + who + b"committer " + who + b"\n"))
        if i <= count * 2 // 3:
            cut = len(s.objects)
    refs = [("refs/heads/t%d" % i, c) for i, c in enumerate(commits)]
    if rng.random() < 0.1:
        notes = {rng.choice(commits).encode(): (gen_repo.FILE, s.put(b"blob", b"a note\nof two lines\n")) for _ in range(3)}
        who = b"C <c@example.com> %d +0000\n" % START
        refs.append(("refs/notes/commits", s.put(b"commit", b"tree " + s.tree(notes).encode() + b"\nauthor " + who + b"committer " + who + b"\nnotes\n")))
    work = os.path.join(root, "r")
    top = os.path.join(work, ".git")
    for d in ("objects/info", "objects/pack", "refs/heads", "info"):
        os.makedirs(os.path.join(top, d))
    config = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + rng.choice(["", "", "", "[diff]\n\trenameLimit = %d\n" % rng.choice([1, 8, 100]), "[diff]\n\trenames = false\n", "[diff]\n\trenames = copies\n"]) + rng.choice(["", "[diff \"bin\"]\n\tbinary = true\n"])
    if rng.random() < 0.25:
        config += "[diff \"up\"]\n\ttextconv = %s\n" % rng.choice(["tr a-z A-Z <", "sed s/foo/bar/", "head -c 100"])
    for name, text in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", config), ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(sorted(("%s %s\n" % (c, r) for r, c in refs), key=lambda x: x[41:-1])))):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
    for place in (work, os.path.join(work, "src"), os.path.join(work, "lib"), os.path.join(top, "info")):
        if rng.random() < (0.5 if place == work else 0.15):
            os.makedirs(place, exist_ok=True)
            with open(os.path.join(place, "attributes" if place.endswith("info") else ".gitattributes"), "wb") as f:
                f.write(b"\n".join(x for x in rng.sample(RULES, rng.choice([1, 2, 3])) + ([b"copy[0-4]/** -diff"] if place == work and rng.random() < 0.6 else []) if place == work or place.endswith("info") or not x.startswith(b"[attr]")) + b"\n")
    objects, all_ids = os.path.join(top, "objects"), list(s.objects)
    kind = rng.choice(["none", "ofs", "ref", "mix"])
    if rng.random() < 0.5:
        s.write_pack(objects, all_ids, rng, kind)
    else:   # the newest third is loose, or in a pack of its own
        s.write_pack(objects, all_ids[:cut], rng, kind)
        s.write_loose(objects, all_ids[cut:]) if rng.random() < 0.5 and len(all_ids) - cut < 2000 else s.write_pack(objects, all_ids[cut:], rng, kind)
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits, repo.env = root, "r", [c.encode() for c in commits], {"LC_ALL": rng.choice(["C", "C.UTF-8", "C.UTF-8", "en_US.UTF-8"])}
    repo.words = m.words
    # Texts that are in some changed line.
    repo.lines = [x.strip()[:rng.choice([4, 9, 30])] for x in rng.sample(m.pool, 12) if len(x.strip()) > 3] or [b"foo"]
    repo.features = ["shapes", "%d commits" % count]
    graph = rng.choice(["none", "none", "", "bloom", "split-bloom", "part"])
    if graph != "none":
        repo.features += write_graph(git, base_env(git), work, top, rng, commits, graph)
    return repo


def escape(w):
    return b"".join(b"\\" + bytes([c]) if c in b".*[]^$\\+?{}()|" else bytes([c]) for c in w)


SHOWS = [["-p"], ["--stat"], ["--stat=40"], ["--shortstat"], ["--numstat"], ["--raw"], ["--name-only"], ["--name-status"], ["-p", "--stat"], ["--summary"], ["-p", "-z"], ["--name-only", "-z"], ["-p", "--textconv"], ["-p", "--binary"],
         ["--stat", "--notes"], ["-p", "--no-textconv"], ["--dirstat"], ["-p", "-w"], ["--raw", "--abbrev=7"], ["-p", "-m"]]
FORMATS = [["--format=%h %s"], ["--oneline"], [], ["--format=%H%n%b"], ["--format=format:%h"], ["--format=tformat:%h|%an"], ["-z", "--format=%h %B"], ["-z", "--format=format:%h"], ["--pretty=fuller"], ["--pretty=raw"], ["--format=%h%d %N"], ["--format="], ["--notes"],
           ["--pretty=short"], ["--format=%x00%h"], ["--pretty=email"]]


def question(rng, repo):
    w = rng.choice(repo.words) if rng.random() < 0.7 else rng.choice(repo.lines)
    e = escape(w)
    if rng.random() < 0.15:
        w, e = b"foo", rng.choice([b"foo", b"foo.*foo", b"foo.", b"f[^x]*foo"])
    look = rng.choice([[b"-S" + w], [b"-S" + w], [b"-S" + w], [b"-G" + e], [b"-G" + e], [b"-G^" + e], [b"-G" + e + b"$"], [b"-G" + e + b"."], [b"-S" + e, "--pickaxe-regex"], [b"-S" + e + b"[^a-z]", "--pickaxe-regex"], [b"-S" + w + b"\n"], ["-G."], ["-SSubproject"], ["-GSub.*[0-4]$"]])
    more = list(rng.choice(FORMATS))
    shows = rng.random() < 0.35
    if shows:
        more += rng.choice(SHOWS)
    if rng.random() < 0.8:
        more.append("-n%d" % rng.choice([1, 1, 2, 3, 4, 5, 9, 20, 60]))
    for _ in range(rng.choice([0, 0, 0, 1, 2])):
        more += rng.choice([["-i"], ["--no-renames"], ["-a"], ["--first-parent"], ["--skip=%d" % rng.randrange(5)], ["--reverse"], ["--no-textconv"], ["--diff-filter=" + rng.choice("AMDRT")], ["--author=C"], ["--no-merges"], ["-M"], ["-C"], ["-C80%"], ["--diff-filter=C", "-C"], ["--grep=foo"]])
    n = len(repo.commits)
    tip = rng.choice([[], [], [], ["t%d" % rng.randrange(n)], ["--all"], ["t%d..t%d" % (rng.randrange(n), n - 1)]])
    limit = ["--"] + rng.choice([["src"], ["lib", "a"], ["*.c"], [":!huge*"], ["copy1", "copy2"], ["src/deep"], [b"e\xc3\xa9.c"], ["*.sub"], ["b.c"]]) if rng.random() < 0.3 else []
    return Query([x if isinstance(x, bytes) else x.encode() for x in look + more + tip + limit]), shows


def shape_seed(o, seed, deadline):
    rng, tally, reports = random.Random("shape%d" % seed), Tally(), []
    root = os.path.join(o.scratch, "h%d" % seed)
    try:
        repo = build(rng, root, o.git)
        asker = Asker(o, repo)
        tally["repositories"] += 1
        settings, caches = Settings(random.Random("settings%d" % seed), o.set), {}
        n = len(repo.commits)
        for kind, tip in (("full", "--all"), ("stale", "t%d" % rng.randrange(n))):   # two indexes, kept side by side
            asker.cache = caches[kind] = os.path.join(root, "cache-" + kind)
            asker.settings = {k: v for k, v in settings.next().items() if k != "PICKAXE_WAY" and k != "PICKAXE_LIMIT"} if rng.random() < 0.8 else {}
            asker.program(Query([b"-Sno such text", tip.encode()]), True)
        for i in range(o.queries):
            (query, shows), want = question(rng, repo), None
            more = prints.some(rng, o.prints)
            query.args[:0], shows = more, shows or bool(more)
            if rng.random() < (0.9 if o.orders else 0.12):
                groups, lines = orders.some(rng, orders.version_of(o.git), b"--" in query.args)
                query.args[:] = [a.encode() for g in groups for a in g] + [a for a in query.args if a != b"--reverse"]
                query.env = prints.config_variables(lines)
            for way in rng.sample(WAYS, 5) if "PICKAXE_WAY" not in o.set else [o.set["PICKAXE_WAY"]]:
                index = rng.choice([None, "full", "stale"])
                no_git = not shows and rng.random() < 0.85
                asker.settings = {**settings.next(), **({"PICKAXE_WAY": way} if way else {})}
                if not way:
                    asker.settings.pop("PICKAXE_WAY", None)
                if rng.random() < 0.3:   # the usual sizes
                    asker.settings = {k: v for k, v in asker.settings.items() if k == "PICKAXE_WAY"}
                if way == "newest" and rng.random() < 0.5:   # commits that several share, from their first files on
                    asker.settings.update(PICKAXE_LOOK="1", PICKAXE_HEAVY=rng.choice(["1", "2000", "30000", "300000"]), PICKAXE_PATIENCE="1", BLOOD_THREADS=rng.choice(["2", "3", "5", "9"]))
                    asker.settings.pop("PICKAXE_BET", None)
                asker.cache = caches[index or "full"]
                if index:
                    asker.remember()
                kind, want, got = check(asker, query, bool(index), no_git, want)
                if got is None:
                    break
                if index == "stale":   # it is to lack the same commits the next time
                    asker.put_back()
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
                    small, w, g = query, want, got
                    if o.shrink and no_git:
                        small = shrink(asker, query, bool(index), kind)
                        k2, w2, g2 = check(asker, small, bool(index))
                        if k2:
                            w, g = w2, g2
                        else:
                            small, kind = query, kind + " (not every time)"
                    reports.append(save_failure(o, asker, small, query, bool(index), no_git, kind, w, g, "shape%d-%d" % (seed, i)))
                    break
            if deadline and time.time() > deadline:
                break
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return tally, reports


def main():
    sys.argv.insert(1, "shapes")
    if "--seed" in sys.argv:
        at = sys.argv.index("--seed")
        sys.argv[at:at + 2] = ["--seeds", "%s:1000000000000" % sys.argv[at + 1]]
    o = options(__doc__, ("shapes",))
    if "--queries" not in sys.argv:
        o.queries = 40
    o.time = o.time or 60
    o.job = shape_seed
    o.scratch = new_scratch("shapes-")
    try:
        return summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
