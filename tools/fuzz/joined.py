#!/usr/bin/env python3
"""Merges beside all of their parents, with `-c`, `--cc` and `--combined-all-paths`: histories in which nearly every merge has files that are
like those of no parent. They stand beside a graph now and then, or behind a text of --line-prefix, and the files in another order.

    joined.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N] [--plain] [--graphs]

A file is kept line by line with the place that each line had in the first version, so two sides can be merged as people do it: what one side
changed is taken, and where both did, one of them, both or something new. On top of that come files that are new, gone or moved in the merge alone
or on one side, other modes, links, submodules, binary files and up to 33 parents. --plain: hardly any option beside those for merges, so that
most merges show a patch. --graphs: nearly all of them beside a graph. Saved differences: compare.py replay.
"""
import os
import random
import shutil
import sys

import gen_repo
import pager
import prints
import walks
from common import base_env, new_scratch, pick
from compare import options, run_seeds, summary
from gen_query import Query
from graphs import write_graph

WORDS = [b"foo", b"foo", b"foo bar", b"int main(void)", b"}", b"{", b"", b"\treturn foo;", b"  foo", b"foo  ", b"foo\t", b"foo  bar", b"x", b"y", b"struct foo {", b"_start", b"$x = 1", b"bar\r", b"foo\r", b"\r", b" ", b"    x y", b"x  y", b"xy", b"x y ",
         b"a line that is longer than the forty letters that git shows of it", b"f\xc3\xbcr foo", b"\xff foo", b"1 foo", b"int\tfoo(int a) ;;   "]
NAMES = [b"a.c", b"b.c", b"dir/a.c", b"dir/b.t", b"dir/sub/c.n", b"dir.x", b"dir-y/z", b"lib/q.c", b"a b.c", b"t\tab.c", b"\xc3\xbc.c", b"z", b"src/one.c", b"src/two.u", b"src/three.v", b"s/four.w"]
RULES = [b"*.t -diff", b"*.t diff", b"*.n binary", b"*.u diff=up", b"*.v diff=bin", b"*.w diff=text", b"*.c diff=cpp", b"dir/** -diff", b"*.c -diff", b"* diff", b"*.c diff", b"*.c diff=up"]
START = 1700000000
PLAIN = False


class Text:
    """A version of a file: lines by their places. `unfinished`: without a line break at the end."""

    def __init__(self, lines, unfinished=False):
        self.lines, self.unfinished = dict(lines), unfinished

    def data(self):
        d = b"\n".join(self.lines[k] for k in sorted(self.lines))
        return d if self.unfinished or not self.lines else d + b"\n"

    def edit(self, rng, times=None):
        lines, end = dict(self.lines), self.unfinished
        for _ in range(times or rng.choice([1, 1, 2, 3, 6])):
            keys = sorted(lines)
            what = pick(rng, [(5, "put"), (4, "change"), (3, "drop"), (1.5, "drop some"), (1, "put some"), (0.8, "end"), (0.5, "blanks"), (0.15, "nul"), (0.1, "empty"), (0.4, "last")])
            k = rng.choice(keys) if keys else 0.0
            if what.startswith("put"):
                for _ in range(1 if what == "put" else rng.randint(2, 6)):
                    lines[k + rng.choice([-1, 1, 1]) * rng.random() * 0.9] = rng.choice(WORDS)
            elif what == "end":
                end = not end
            elif not keys:
                continue
            elif what == "change":
                lines[k] = rng.choice(WORDS)
            elif what == "drop":
                del lines[k]
            elif what == "drop some":
                i = keys.index(k)
                for q in keys[i:i + rng.randint(2, 9)]:
                    del lines[q]
            elif what == "blanks":
                lines[k] = rng.choice([lines[k] + b" ", b" " + lines[k], lines[k].replace(b" ", b"  "), lines[k].replace(b" ", b""), lines[k].strip(), lines[k] + b"\r"])
            elif what == "nul":
                lines[k] += b"\0" + rng.choice([b"", b"foo", b"\r"])
            elif what == "last":
                del lines[keys[-1]]
            else:
                lines = {}
        return Text(lines, end)


def new_text(rng):
    return Text({float(i): rng.choice(WORDS) for i in range(pick(rng, [(1, 0), (2, 1), (4, 5), (5, 14), (4, 40), (0.3, 300)]))}, rng.random() < 0.15)


def merged(rng, base, sides):
    """One text from several. What only one of them changed is taken, as a rule."""
    out, careless = {}, rng.choice([0, 0.05, 0.3])
    for k in sorted(set(base.lines).union(*[s.lines for s in sides])):
        was = base.lines.get(k)
        changed = [s.lines.get(k) for s in sides if s.lines.get(k) != was]
        mine = was if not changed or rng.random() < careless else rng.choice(changed)
        if mine is not None:
            out[k] = mine
    return Text(out, rng.choice(sides).unfinished)


class Maker:
    def __init__(self, rng):
        self.rng, self.names = rng, rng.sample(NAMES, rng.randint(2, 8))

    def entry(self):
        rng = self.rng
        kind = pick(rng, [(20, "text"), (1, "link"), (0.7, "module"), (1, "exec")])
        if kind == "link":
            return gen_repo.LINK, rng.choice([b"foo", b"x", b"foofoo", b"dir/a.c"])
        if kind == "module":
            return gen_repo.SUBMODULE, b"%x" % rng.choice([1, 2, 3])
        return gen_repo.EXEC if kind == "exec" else gen_repo.FILE, new_text(rng)

    def change(self, files, times):
        """A commit's work: {path: (mode, text)}."""
        rng, files = self.rng, dict(files)
        for _ in range(times):
            names = sorted(files)
            what = pick(rng, [(12, "edit"), (1.2, "add"), (1, "go"), (1.3, "move"), (0.6, "copy"), (0.9, "mode"), (0.5, "kind")])
            p = rng.choice(names) if names else None
            if what == "add" or not names:
                files[rng.choice(self.names + NAMES)] = self.entry()
            elif what == "edit":
                mode, x = files[p]
                files[p] = (mode, x.edit(rng)) if isinstance(x, Text) else self.entry()
            elif what == "go":
                del files[p]
            elif what in ("move", "copy"):
                mode, x = files[p]
                if what == "move":
                    del files[p]
                files[rng.choice(NAMES)] = (mode, x.edit(rng, 1) if isinstance(x, Text) and rng.random() < 0.6 else x)
            elif what == "mode" and isinstance(files[p][1], Text):
                files[p] = (gen_repo.EXEC + gen_repo.FILE - files[p][0], files[p][1])
            elif what == "kind":
                files[p] = self.entry()
        return files

    def merge(self, base, sides):
        rng, out = self.rng, {}
        for p in sorted(set().union(*sides)):
            there = [s[p] for s in sides if p in s]
            if len(there) < len(sides) and rng.random() < (0.6 if p in base else 0.1):
                continue
            texts = [x for _, x in there if isinstance(x, Text)]
            how = pick(rng, [(3, "one"), (7, "both"), (3, "more")])
            if how == "one" or not texts:
                out[p] = rng.choice(there)
                continue
            was = base.get(p, (0, None))[1]
            x = merged(rng, was if isinstance(was, Text) else Text({}), texts)
            out[p] = (rng.choice(there)[0] if rng.random() < 0.2 else next(m for m, t in there if isinstance(t, Text)), x.edit(rng, rng.choice([1, 1, 3])) if how == "more" else x)
            if out[p][0] not in (gen_repo.FILE, gen_repo.EXEC):
                out[p] = (gen_repo.FILE, out[p][1])
        return self.change(out, rng.choice([0, 0, 0, 1, 2]))


def whole(files):
    """A file cannot be a folder as well."""
    folders = {p[:i] for p in files for i in range(len(p)) if p[i:i + 1] == b"/"}
    return {p: x for p, x in files.items() if p not in folders}


def build(rng, root, git):
    s, maker = gen_repo.Store("sha1"), Maker(rng)
    states, commits, tips = [], [], []

    def commit(parents, files):
        files = whole(files)
        rows = {p: (m, s.put(b"blob", x.data() if isinstance(x, Text) else x)) if m != gen_repo.SUBMODULE else (m, (x * 40).decode()[:40]) for p, (m, x) in files.items()}
        who = b"C <c@example.com> %d +0000\n" % (START + len(commits))
        states.append(files)
        commits.append(s.put(b"commit", b"tree " + s.tree(rows).encode() + b"\n" + b"".join(b"parent " + commits[q].encode() + b"\n" for q in parents) + b"author " + who + b"committer " + who + rng.choice([b"\nm%d\n" % len(commits)] * 9 + [b"\n", b"\nm\n\nwith a body\n"])))
        return len(commits) - 1

    tips = [commit([], {p: maker.entry() for p in maker.names})]
    for _ in range(rng.randint(2, 9)):
        base = rng.choice(tips)
        sides = []
        for _ in range(pick(rng, [(14, 2), (3, 3), (1.5, 4), (0.6, 7), (0.25, 30), (0.1, 31), (0.1, 33)])):
            at = base
            for _ in range(rng.choice([1, 1, 2])):
                at = commit([at], maker.change(states[at], rng.choice([1, 2, 4])))
            sides.append(at)
        if rng.random() < 0.05:   # a history of its own
            sides[-1] = commit([], {p: maker.entry() for p in rng.sample(NAMES, 3)})
        tip = commit(sides, maker.merge(states[base], [states[q] for q in sides]))
        if rng.random() < 0.5:
            tip = commit([tip], maker.change(states[tip], 1))
        tips = (tips + [tip])[-2:]
    count = len(commits)
    work = os.path.join(root, "r")
    top = os.path.join(work, ".git")
    for d in ("objects/info", "objects/pack", "refs/heads", "info"):
        os.makedirs(os.path.join(top, d))
    config = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n[diff \"bin\"]\n\tbinary = true\n[diff \"text\"]\n\tbinary = false\n" + rng.choice(["", "", "", "[diff]\n\trenames = false\n", "[diff]\n\trenames = copies\n", "[diff]\n\trenameLimit = 1\n"])
    if rng.random() < 0.12:
        config += "[diff \"up\"]\n\ttextconv = tr a-z A-Z <\n"
    refs = sorted(("%s refs/heads/t%d\n" % (c, i) for i, c in enumerate(commits)), key=lambda x: x[41:-1])
    for name, text in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", config), ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(refs))):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
    rules = rng.sample(RULES, rng.choice([0, 0, 0, 1, 2]))
    if rules:
        with open(os.path.join(work, ".gitattributes") if rng.random() < 0.6 else os.path.join(top, "info", "attributes"), "wb") as f:
            f.write(b"\n".join(rules) + b"\n")
    with open(os.path.join(work, ".order"), "wb") as f:
        f.write(b"".join(rng.choice([b"*.c", b"dir", b"*.t", b"z", b"s*", b"# a*", b"", b"dir/sub", b"*b*", b"src/t*", b"*"]) + b"\n" for _ in range(rng.randint(1, 4))))
    if rng.random() < 0.8:
        s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, rng.choice(["none", "ofs", "ref", "mix"]), odd_rev=0.1)
    else:
        s.write_loose(os.path.join(top, "objects"), list(s.objects))
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits, repo.env = root, "r", [c.encode() for c in commits], {"LC_ALL": rng.choice(["C", "C.UTF-8", "en_US.UTF-8"])}
    kind = rng.choice(["none", "none", "", "bloom"])
    repo.features = ["joined", "graph " + (kind or "plain")]
    if kind != "none":
        repo.features += write_graph(git, base_env(git), work, top, rng, commits, kind)
    return repo


LOOKS = [(8, "-G."), (6, "-G^"), (6, "-Sfoo"), (5, "-Gfoo"), (2, "-S}"), (2, "-Gbar"), (2, "-Sx"), (1, "-S\n"), (1, "-Sbar\n"), (1, "-G^$"), (1, "-Sint"), (1, "-G[fx]"), (1, "-SSubproject"), (0.5, "-Snothing")]
SIDES = [(10, ["--cc"]), (9, ["-c"]), (1, ["--diff-merges=cc"]), (1, ["--diff-merges=combined"]), (1, ["--diff-merges", "dense-combined"]), (3, ["--cc", "--combined-all-paths"]), (3, ["-c", "--combined-all-paths"]), (0.3, ["--combined-all-paths", "-c"]), (0.1, ["--combined-all-paths"]), (0.3, ["-m", "-c"]), (0.2, ["-c", "-m"])]
FORMS = [(9, []), (8, ["-p"]), (3, ["-U0"]), (3, ["-U1"]), (1, ["-U2"]), (1, ["-U7"]), (0.5, ["-U1000000"]), (3, ["--raw"]), (3, ["--name-only"]), (3, ["--name-status"]), (3, ["--stat"]), (2, ["--numstat"]), (1, ["--shortstat"]), (1, ["--summary"]), (1, ["--dirstat=0"]), (1, ["--dirstat=lines,0"]), (1, ["--compact-summary"]),
         (2, ["--raw", "-p"]), (2, ["--stat", "-p"]), (1, ["--stat", "--raw", "-p"]), (1, ["--summary", "-p"]), (1, ["--numstat", "--raw"]), (1, ["--shortstat", "--summary", "--raw", "-U1"]), (0.5, ["-s"])]
MORE = [(3, ["-w"]), (3, ["-b"]), (3, ["-b", "-w"]), (2, ["--ignore-space-at-eol"]), (2, ["--ignore-cr-at-eol"]), (2, ["--ignore-blank-lines"]), (4, ["-R"]), (3, ["--first-parent"]), (4, ["--pickaxe-all"]), (3, ["--no-renames"]), (3, ["-C"]), (1, ["-C", "-C"]), (1, ["--find-copies-harder"]), (1, ["-M90%"]), (1, ["-M10%"]), (1, ["-l1"]),
        (2, ["--patience"]), (2, ["--histogram"]), (1, ["--minimal"]), (1, ["--no-indent-heuristic"]), (2, ["--full-index"]), (1, ["--abbrev=11"]), (1, ["--no-abbrev"]), (2, ["-z"]), (1, ["--no-prefix"]), (1, ["--src-prefix=one/", "--dst-prefix=t\"o/"]), (2, ["-a"]), (2, ["-W"]), (1, ["--word-diff"]), (1, ["--no-textconv"]), (1, ["--relative=dir"]), (1, ["--binary"]),
        (1, ["--submodule=log"]), (1, ["--inter-hunk-context=2"]), (1, ["--diff-filter=M"]), (1, ["--diff-filter=AD"]), (1, ["--diff-filter=m"]), (1, ["--diff-filter=R"]), (1, ["--output-indicator-new=>"]), (1, ["--full-diff"]), (1, ["--no-merges"]), (1, ["--merges"]), (0.3, ["-Ifoo"]), (1, ["-i"]), (1, ["--reverse"]), (1, ["--skip=2"]),
        (4, ["-O.order"]), (3, ["--line-prefix=> "]), (1, ["--line-prefix", "ab"]), (1, ["-D"]), (0.5, ["--diff-filter=M*"]), (0.5, ["--simplify-by-decoration"]), (1, ["--color-moved", "--color=always"]), (1, ["--color=always"]), (0.5, ["--boundary"])]
BESIDE = 0.2    # how often there is a graph
MANNERS = [(9, ["--format=%h %s"]), (4, ["--oneline"]), (3, []), (2, ["--format="]), (1, ["--pretty=format:%h"]), (1, ["--pretty=raw"]), (1, ["--format=%s%n"]), (1, ["--pretty=email"])]


def question(rng, n, *_):
    often = 0.25 if PLAIN else 1
    words = list(pick(rng, FORMS)) + list(pick(rng, MANNERS))
    sides = list(pick(rng, SIDES))
    for _ in range(pick(rng, [(3, 0), (4 * often, 1), (3 * often, 2), (1 * often, 4)])):
        words += pick(rng, MORE)
    if rng.random() < 0.15 * often:
        words += [a.decode("latin-1") if max(a, default=0) > 127 else a.decode() for g in prints.shown(rng) for a in g if b"\xc3" not in a]
    if rng.random() < BESIDE:
        words = [x for x in words if x not in ("--reverse", "-z")] + list(rng.choice([["--graph"]] * 6 + [["--graph", "--line-prefix=| "], ["--graph", "--first-parent"], ["--graph", "--topo-order"], ["--graph", "--grep=m1"]]))
    if rng.random() < 0.8:
        words += sides
    else:
        words[:0] = sides
    if rng.random() < 0.5:
        words.append("-n%d" % rng.choice([1, 1, 2, 3, 5, 20]))
    tip = rng.choice([[], [], [], ["t%d" % rng.randrange(n)], ["--all"], ["t%d" % (n - 1), "^t%d" % rng.randrange(n)]])
    limit = ["--"] + rng.choice([["dir"], ["*.c"], ["src", "dir/sub"], ["a.c"], [":!dir"]]) if rng.random() < 0.15 else []
    env, items = {}, []
    if rng.random() < 0.3:
        env = {"GIT_PAGER_IN_USE": "1", "TERM": "xterm"}
        items = pager.settings(rng) if rng.random() < 0.5 else []
    if rng.random() < 0.15 * often:
        items += prints.settings(rng, 0)
    return Query([x.encode() for x in [pick(rng, LOOKS)] + words + tip + limit], env={**env, **prints.config_variables(items)})


def main():
    global PLAIN, BESIDE
    if "--plain" in sys.argv:
        sys.argv.remove("--plain")
        PLAIN = True
    if "--graphs" in sys.argv:
        sys.argv.remove("--graphs")
        BESIDE = 0.9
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
    o.job, o.scratch = walks.walk_seed, new_scratch("joined-")
    try:
        return summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
