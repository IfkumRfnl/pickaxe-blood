#!/usr/bin/env python3
"""`-L START,END:FILE` and `-L :NAME:FILE`: files whose lines move, on several branches that are merged again.

    lines.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N]

The files look like programs, so that there are functions to find. Blocks of lines come and go, are moved and doubled; files get other
names, are copied, go and come back; merges take some hunks from one side and some from the other. There are files without a line break at
the end, with carriage returns, empty ones, links and binary files. The ranges fit the file that the question begins with, most of the time.
git 2.54 and 2.55 have changed what is shown, so ask an older one as well. Saved differences: compare.py replay.
"""
import difflib
import os
import random
import re
import shutil
import sys

import gen_repo
import prints
import walks
from common import base_env, new_scratch, pick
from compare import options, run_seeds, summary
from gen_query import Query
from graphs import write_graph

START = 1700000000
NAMES = [b"x.c", b"x.c", b"y.c", b"a/x.c", b"a/b/z.c", b"m.py", b"a/m.py", b"t.txt", b"Makefile", b"\xc3\xbc.c", b"a b.c", b"w[1].c", b"s*.c", b"a", b"q.rs"]
ODD = [b":x"]
THINGS = [b"foo", b"bar", b"baz", b"x", b"y", b"count"]
RULES = [b"*.c diff=cpp", b"*.c diff=cpp", b"*.py diff=python", b"*.py diff=python", b"*.rs diff=rust", b"*.txt -diff", b"*.c -diff", b"*.txt diff", b"*.c diff=own", b"*.txt diff=up", b"*.py binary", b"* diff=default", b"*.c diff=up", b"*.c diff=bad", b"*.c diff=nobody", b"a/** !diff"]
# One whose text has words of its own, and one that fails now and then.
CONVERTERS = "[diff \"up\"]\n\ttextconv = tr a-z A-Z <\n" + "[diff \"bad\"]\n\ttextconv = \"f() { grep -q baz \\\"$1\\\" && exit 1; cat \\\"$1\\\"; }; f\"\n"
FILES = {}      # by commit: the lines of each file in the repository at hand
CWDS = [b""]


def line(rng):
    what = rng.choice(THINGS)
    return rng.choice([b"", b"", b"{", b"}", b"}", b"\treturn %s;" % what, b"    return %s" % what, b"\tif (%s > %d)" % (what, rng.randrange(9)), b"\t%s += %d;" % (what, rng.randrange(5)), b"    pass", b"# %s" % what, b"\t\t%s();" % what])


def block(rng, python):
    """A function, or something else that begins at the margin."""
    what, k = rng.choice(THINGS), rng.randrange(4)
    head = [b"def %s%d(a):" % (what, k), b"class %s%d:" % (what, k)] if python else [b"int %s%d(int a)" % (what, k), b"static void %s%d(void)" % (what, k), b"struct %s%d {" % (what, k), b"%s:" % what, b"fn %s%d() {" % (what, k)]
    return [rng.choice(head)] + [line(rng) for _ in range(rng.choice([0, 1, 3, 3, 5, 9]))] + ([b"}"] if not python else []) + [b""] * rng.choice([0, 1, 1, 2])


def text(rng, python=False):
    out = []
    for _ in range(pick(rng, [(1, 0), (3, 1), (5, 3), (4, 6), (1, 15)])):
        out += block(rng, python)
    return out


def edit(rng, lines, python, much=1):
    """Some changes to the lines of a file."""
    out = list(lines)
    for _ in range(rng.choice([1, 1, 1, 2, 3]) * much):
        n = len(out)
        at = rng.randrange(n + 1)
        to = min(n, at + rng.choice([1, 1, 2, 3, 8]))
        what = pick(rng, [(6, "change"), (4, "insert"), (4, "delete"), (2, "block"), (2, "move"), (1, "double"), (1.5, "top"), (1.5, "bottom"), (0.5, "all"), (0.15, "empty"), (0.5, "blank"), (0.3, "swap"), (1, "space")])
        if what == "change":
            for i in range(at, to):
                out[i] = line(rng)
        elif what == "insert":
            out[at:at] = [line(rng) for _ in range(rng.choice([1, 1, 2, 5]))]
        elif what == "delete":
            del out[at:to]
        elif what == "block":
            out[at:at] = block(rng, python)
        elif what == "move":
            part = out[at:to]
            del out[at:to]
            k = rng.randrange(len(out) + 1)
            out[k:k] = part
        elif what == "double":
            out[to:to] = out[at:to]
        elif what == "top":
            out[:rng.choice([0, 0, 1, 2])] = [line(rng) for _ in range(rng.choice([0, 1, 2]))]
        elif what == "bottom":
            out[max(0, n - rng.choice([0, 0, 1, 2])):] = [line(rng) for _ in range(rng.choice([0, 1, 2]))]
        elif what == "all":
            out = text(rng, python)
        elif what == "empty":
            out = []
        elif what == "blank":
            out[at:at] = [b""] * rng.choice([1, 3])
        elif what == "swap":
            out.reverse()
        elif what == "space" and at < n:
            out[at] = rng.choice([out[at] + b" ", b" " + out[at], out[at].replace(b"\t", b"    "), out[at] + b"\r"])
    return out


def merged(rng, a, b):
    """Two versions of a file, and for each place where they differ that of one side."""
    if rng.random() < 0.5:
        return rng.choice([a, a, b])
    return (a[0], a[1] and b[1], [x for what, i, j, k, l in difflib.SequenceMatcher(None, a[2], b[2], autojunk=False).get_opcodes()
                                  for x in (a[2][i:j] if what == "equal" or rng.random() < 0.5 else b[2][k:l] if rng.random() < 0.8 else a[2][i:j] + b[2][k:l])])


def content(x):
    """(mode, whether there is a line break at the end, lines)"""
    mode, ends, lines = x
    if mode == gen_repo.LINK:
        return lines[0] if lines and lines[0] else b"x"
    return b"\n".join(lines) + (b"\n" if lines and ends else b"")


def is_python(p):
    return p.endswith(b".py")


def step(rng, files, gone, size):
    files = dict(files)
    for _ in range(rng.choice([1, 1, 1, 1, 2])):
        names = sorted(files)
        what = pick(rng, [(20, "edit"), (1.5, "add"), (0.7, "go"), (2, "rename"), (1, "copy"), (0.4, "swap"), (0.5, "mode"), (0.3, "link"), (0.5, "back"), (0.6, "end"), (0.4, "returns"), (0.1, "binary"), (0.1, "module")])
        if not names or what == "add" and len(files) < size:
            p = rng.choice(NAMES)
            files[p] = (gen_repo.FILE, rng.random() < 0.9, text(rng, is_python(p)))
            continue
        p = rng.choice(names)
        mode, ends, lines = files[p]
        if what == "edit" and mode in (gen_repo.FILE, gen_repo.EXEC):
            files[p] = (mode, ends, edit(rng, lines, is_python(p)))
        elif what == "go":
            del files[p]
        elif what in ("rename", "copy") and mode != gen_repo.SUBMODULE:
            if what == "rename":
                del files[p]
            to = rng.choice(NAMES if rng.random() < 0.99 else ODD)
            files[to] = (mode, ends, lines if rng.random() < 0.5 or mode == gen_repo.LINK else edit(rng, lines, is_python(to)))
            if rng.random() < 0.15:   # one file becomes two
                files[rng.choice(NAMES)] = (mode, ends, lines if rng.random() < 0.5 or mode == gen_repo.LINK else edit(rng, lines, is_python(to)))
        elif what == "swap":
            q = rng.choice(names)
            files[p], files[q] = files[q], files[p]
        elif what == "mode" and mode in (gen_repo.FILE, gen_repo.EXEC):
            files[p] = (gen_repo.EXEC if mode == gen_repo.FILE else gen_repo.FILE, ends, lines if rng.random() < 0.6 else edit(rng, lines, is_python(p)))
        elif what == "link":
            files[p] = (gen_repo.LINK, False, [rng.choice([b"foo", b"x.c"])]) if mode != gen_repo.LINK else (gen_repo.FILE, True, text(rng))
        elif what == "back" and gone:
            q, was = rng.choice(gone)
            files[q] = was
        elif what == "end":
            files[p] = (mode, not ends, lines)
        elif what == "returns":
            files[p] = (mode, ends, [x[:-1] if x.endswith(b"\r") else x + b"\r" for x in lines])
        elif what == "binary" and mode == gen_repo.FILE:
            files[p] = (mode, ends, [b"a\0b"] + lines)
        elif what == "module":
            files[b"mod"] = (gen_repo.SUBMODULE, False, [b"%040x" % rng.randrange(3)])
    for p, x in files.items():
        if rng.random() < 0.05:
            gone.append((p, x))
    folders = {p[:i] for p in files for i in range(len(p)) if p[i:i + 1] == b"/"}
    return {p: x for p, x in files.items() if p not in folders}


def build(rng, root, git):
    global CWDS
    s, gone = gen_repo.Store("sha1"), []
    count = rng.randrange(3, 60) if rng.random() < 0.93 else rng.randrange(150, 500)
    size, branchy = rng.choice([1, 1, 2, 4, 8]), rng.choice([0, 0.15, 0.3, 0.5])
    dates = pick(rng, [(8, "usual"), (1, "equal"), (2, "skewed"), (1, "backwards")])
    states, commits = [], []
    FILES.clear()
    for i in range(count):
        parents = [] if i == 0 or rng.random() < 0.01 else [i - 1 if rng.random() > branchy else rng.randrange(max(0, i - 8), i)]
        for _ in range(rng.choice([1, 1, 1, 2])):
            if parents and rng.random() < branchy:
                q = rng.randrange(max(0, i - 12), i)
                if q not in parents:
                    parents.append(q)
        files = dict(states[parents[0]]) if parents else {}
        for q in parents[1:]:
            other = states[q]
            for p in set(files) | set(other):
                if p in files and p in other and files[p][0] == other[p][0] != gen_repo.SUBMODULE:
                    files[p] = merged(rng, files[p], other[p])
                elif rng.random() < 0.4:
                    if p in other:
                        files[p] = other[p]
                    else:
                        files.pop(p)
        if len(parents) < 2 or rng.random() < 0.3:
            files = step(rng, files, gone, size)
        folders = {p[:k] for p in files for k in range(len(p)) if p[k:k + 1] == b"/"}
        files = {p: x for p, x in files.items() if p not in folders}
        states.append(files)
        when = START + i * 10
        if dates == "equal":
            when = START
        elif dates == "skewed":
            when += rng.randrange(-60, 60)
        elif dates == "backwards":
            when = START - i
        who = b"%s <c@example.com> %d +0000\n" % (rng.choice([b"Ann", b"Bob"]), when)
        tree = s.tree({p: (x[0], x[2][0].decode() if x[0] == gen_repo.SUBMODULE else s.put(b"blob", content(x))) for p, x in files.items()})
        commits.append(s.put(b"commit", b"tree " + tree.encode() + b"\n" + b"".join(b"parent " + commits[q].encode() + b"\n" for q in parents) + b"author " + who + b"committer " + who + b"\nm%d\n" % i))
        FILES[i] = files
    work = os.path.join(root, "r")
    top = os.path.join(work, ".git")
    for d in ("objects/info", "objects/pack", "refs/heads", "../a/b"):
        os.makedirs(os.path.join(top, d))
    CWDS = [b""] * 8 + [b"a", b"a/b"]
    config = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + "[diff \"own\"]\n\txfuncname = \"%s\"\n" % rng.choice(["^[a-z].*$", "^(int|struct) .*$", "!^int\\n^.*[({]$", "^.*}$"])
    config += rng.choice([""] * 6 + ["[diff]\n\trenameLimit = %d\n" % rng.choice([0, 1, 2, 3]), "[diff]\n\trenames = %s\n" % rng.choice(["false", "copies"]), "[diff \"default\"]\n\txfuncname = ^in\n"][:9 if rng.random() < 0.2 else 8]) + rng.choice(["", "", CONVERTERS])
    for name, text_ in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", config),
                        ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(sorted(("%s refs/heads/t%d\n" % (c, i) for i, c in enumerate(commits)), key=lambda x: x[41:-1])))):
        with open(os.path.join(top, name), "w") as f:
            f.write(text_)
    rules = rng.sample(RULES, rng.choice([0, 0, 1, 2, 3]))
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
    repo.root, repo.cwd, repo.commits, repo.env = root, "r", [c.encode() for c in commits], {"LC_ALL": rng.choice(["C", "C", "en_US.UTF-8"])}
    kind = rng.choice(["none", "none", "", "bloom", "bloom", "bloom", "part", "split-bloom"])
    repo.features = ["lines", "graph " + (kind or "plain"), "dates " + dates]
    if kind != "none":
        repo.features += write_graph(git, base_env(git), work, top, rng, commits, kind)
    return repo


def pattern(rng, lines):
    """A basic regular expression that fits some line, mostly."""
    some = [x for x in lines if x.strip() and b"\0" not in x] or [b"foo"]
    x = rng.choice(some).rstrip(b"\r")
    word = re.findall(rb"\w+", x)
    safe = re.sub(rb"([][.*^$\\/:])", rb"\\\1", x)
    return rng.choice([safe, safe, b"^" + safe, safe + b"$", b"^" + safe + b"$", (rng.choice(word) if word else b"}"), (rng.choice(word) if word else b"}"), b"^}", b"^$", b"^[a-z]", b".", b"x*", b"ret.*;", b"\\(foo\\|bar\\)[0-9]", b"^[[:space:]]*}",
                       b"nowhere", b"[[:space:]]$", b"\\<foo", b"a\\+", b"[^}]", b"}$", b"$", b"^"])


def one_range(rng, lines, again):
    """The part in front of the file. What is looked for is looked for behind the last range of the same file."""
    n = len(lines)
    some = lambda: b"%d" % (rng.randint(1, max(n, 1)) if rng.random() < 0.97 else rng.choice([0, n + 1, n + 2, 1000]))
    if rng.random() < 0.28:
        names = [w for x in lines for w in re.findall(rb"^(?:int|static void|struct|def|class|fn) (\w+)", x)]
        what = rng.choice(names) if names and rng.random() < 0.85 else pattern(rng, lines).replace(b"/", b".")
        return (rng.choice([b"", b"", b"", b"^"]) if not again else rng.choice([b"", b"^", b"^"])) + b":" + what + b":"
    first = pick(rng, [(8, some()), (1 if again else 4, b"/" + pattern(rng, lines) + b"/"), (3 if again else 1, b"^/" + pattern(rng, lines) + b"/"), (1, b""), (0.1, b"+2"), (0.1, b"-2"), (0.1, b"x")])
    last = pick(rng, [(3, b""), (5, b"," + some()), (5, b",+" + b"%d" % rng.choice([1, 2, 3, 5, 9, 40])), (2, b",-" + b"%d" % rng.choice([1, 2, 3, 5, 9])), (4, b",/" + pattern(rng, lines) + b"/"), (0.5, b","), (0.1, b",+0"), (0.1, b",^/foo/")])
    return first + last + b":"


def ranges(rng, at):
    files = {p: x[2] for p, x in FILES[at].items() if x[0] in (gen_repo.FILE, gen_repo.EXEC)}
    if not files or rng.random() < 0.01:
        return [b"-L1,2:" + rng.choice(NAMES)], b""
    cwd = rng.choice(CWDS)
    out = []
    p, seen = rng.choice(sorted(files)), set()
    for _ in range(pick(rng, [(8, 1), (4, 2), (1, 3), (0.3, 6)])):
        name = os.path.relpath(b"/" + p, b"/" + cwd) if cwd else p
        x = one_range(rng, files[p], p in seen) + (name if rng.random() < 0.98 else rng.choice([b"./" + name, b"../" + name, name + b"/", b"nope"]))
        out += [b"-L" + x] if rng.random() < 0.9 or x.startswith(b"-") else [b"-L", x]
        seen.add(p)
        if rng.random() < 0.4:
            p = rng.choice(sorted(files))
    return out, cwd


def question(rng, n, *_):
    at = pick(rng, [(6, n - 1), (2, rng.randrange(n)), (1, max(0, n - 1 - rng.randrange(9)))])
    lines, cwd = ranges(rng, at)
    look = rng.choice(["-G.", "-G.", "-G.", "-G^", "-G", "-Sfoo", "-Sfoo", "-Sreturn", "-S}", "-S ", "-Sint", "-G^$", "-Gbar", "-Snothing", "-Gx|y", "-SFOO", "-GBAR"])
    look = "-G." if look == "-G" else look
    name = "t%d" % at
    ref = lambda: "t%d" % rng.randrange(n)
    when = lambda: START + rng.randrange(n) * 10
    revs = [name] if at < n - 1 or rng.random() < 0.3 else rng.choice([[], ["HEAD"]])
    revs = pick(rng, [(20, revs), (3, [ref() + ".." + name]), (2, [name, "^" + ref(), "^" + ref()]), (1, [name, "--not", ref()]), (3, revs + ["--since=%d" % when()]), (3, revs + ["--until=%d" % when()]), (1, revs + ["--since=%d" % when(), "--until=%d" % when()]),
                      (0.3, [name, ref()]), (0.2, ["--all"]), (0.2, [name + "..." + ref()])])
    more = []
    for _ in range(rng.choice([0, 0, 1, 1, 2, 3])):
        more += rng.choice([["-n%d" % rng.choice([1, 1, 2, 3, 5, 9, 60])]] * 5 + [["--skip=%d" % rng.randrange(1, 9)], ["--reverse"], ["--reverse"], ["--first-parent"], ["--first-parent"], ["--no-merges"], ["--merges"], ["--author=Ann"], ["--grep=m1"], ["--grep=m2", "--invert-grep"], ["--topo-order"], ["--date-order"],
                            ["--author-date-order"], ["--no-renames"], ["-M"], ["-M%d" % rng.randint(10, 99)], ["--pickaxe-all"], ["--diff-filter=" + rng.choice(["A", "M", "D", "R", "T", "a", "m", "AM"])], ["-i"]] + [["--full-history"], ["--graph"], ["--parents"], ["--follow"]] * (rng.random() < 0.05))
    show = pick(rng, [(6, []), (3, ["-p"]), (3, ["-s"]), (1, ["--no-patch"]), (2, ["-U%d" % rng.choice([0, 1, 5, 20])]), (1.5, ["--raw"]), (1, ["--name-only"]), (1, ["--name-status"]), (1, ["--summary"]), (1, ["-p", "--raw"]), (1, ["--color=always"]), (1, ["--color", "--color-moved"]), (0.5, ["--color", "--color-moved=dimmed-zebra", "--color-moved-ws=allow-indentation-change"]), (1, ["--word-diff"]),
                      (1, ["--word-diff=color", "--color"]), (1, [rng.choice(["-w", "-b", "--ignore-blank-lines", "-I}", "-Ifoo"])]), (1, ["-W"]), (1, [rng.choice(["--patience", "--histogram", "--minimal"])]), (0.5, ["--no-indent-heuristic"]), (0.3, ["--inter-hunk-context=3"]),
                      (0.05, ["--stat"]), (0.05, ["-R"]), (0.5, ["-a"]), (0.5, ["--full-index", "--no-prefix"])])
    if rng.random() < 0.1:
        show += [a.decode("latin-1") for g in prints.shown(rng, 0.02, 0.002) for a in g]
    settings = prints.settings(rng, 0.9)
    how = [rng.choice(["--format=%h %s", "--format=%h %s", "--oneline", "--format=%h %p", "--pretty=short", "--format=", "--pretty=format:%h"])]
    groups = [[look]] + [[x] for x in how] + [more] + [show]
    args = [a.encode("latin-1") for g in groups for a in g]
    k = rng.randrange(len(groups) + 1)
    k = sum(len(g) for g in groups[:k])
    return Query(args[:k] + lines + args[k:] + [a.encode() for a in revs], cwd, env=prints.config_variables(settings))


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
    o.scratch = new_scratch("lines-")
    try:
        return summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
