#!/usr/bin/env python3
"""`.gitattributes` that lie on the disk, in git's index or in both, in folders at several depths, and submodules in the history.
As soon as git has met a submodule it has its index at hand and takes from there what is not on the disk, so an answer can
depend on the order in which commits are looked at.

    rules.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N] [--prints]

The working tree is checked out by git, and then something happens to it: rules or whole folders are deleted, others are written
over or were never added, only some folders are checked out (with whole folders in the index or without), the index is written in
version 2, 3 or 4, in two files, with files in conflict, with names that share 200 letters, empty, cut or gone. Each question is
asked as usual, with PICKAXE_WAY=newest and =direct. Saved differences: compare.py replay.
"""
import os
import random
import shutil
import subprocess
import sys

import gen_repo
import walks
from common import base_env, new_scratch, pick
from compare import options, run_seeds, summary
from gen_query import Query
from graphs import write_graph

START = 1700000000
FOLDERS = [b"", b"", b"a/", b"a/b/", b"a/b/c/", b"a/b/c/d/e/", b"d/", b"d/e/", b"a b/", b"z\xc3\xbc/", b"long" * 50 + b"/", b"long" * 50 + b"/in/"]
ENDS = [b".c", b".py", b".bin", b".txt"]
RULES = [b"* -diff", b"*.c -diff", b"*.py diff=python", b"*.py -diff", b"*.bin diff", b"*.txt binary", b"* diff", b"*.c !diff", b"*.txt -diff", b"b/** -diff", b"c/* -diff", b"e/** diff", b"*.c diff=own", b"*.bin -diff", b"f1* -diff", b"/f2.c -diff",
         b"* text", b"# nothing", b"[attr]made -diff\n*.txt made", b"*.c made", b"*.txt whitespace=trail"]
LINES = [b"foo", b"foo", b"bar", b"x", b"", b"def one():", b"  return foo", b"class A:", b"}", b"\tfoo bar"]


def text(rng, end):
    lines = [rng.choice(LINES) for _ in range(rng.choice([1, 3, 8, 20]))]
    if end == b".bin" and rng.random() < 0.7 or rng.random() < 0.05:
        lines.insert(rng.randrange(len(lines) + 1), b"\0foo")
    return b"\n".join(lines) + b"\n"


def rules(rng):
    return b"\n".join(rng.sample(RULES, rng.choice([1, 1, 2, 3]))) + b"\n"


def build(rng, root, git):
    s, count = gen_repo.Store("sha1"), rng.choice([4, 12, 30, 80])
    folders = sorted(set(rng.sample(FOLDERS, rng.randint(3, 8))) | {b""})
    paths = [f + b"f%d" % i + rng.choice(ENDS) for f in folders for i in range(rng.choice([1, 2, 5]))]
    # Most lie in folders that come with them: whoever knows from another file that the commit is a hit may never open those.
    links, met = [b"mod", b"a/mod", b"d/sub/mod", b"aa/mod", b"m/n/o/mod", b"zz/mod", b"a/b/new/mod"], rng.choice([0, 1, 1, 2, 4])     # how many commits have to do with a submodule
    meetings = set(rng.sample(range(count), min(count, met)))
    files, commits = {}, []
    for f in folders:
        if rng.random() < 0.55:
            files[f + b".gitattributes"] = rules(rng)
    for p in paths:
        files[p] = text(rng, p[p.rfind(b"."):])
    modules, states = {}, []
    for i in range(count):
        if i:
            files = dict(files)
            for p in rng.sample(paths, min(len(paths), rng.choice([1, 1, 2, 4]))):
                if p in files and rng.random() < 0.1:
                    del files[p]
                else:
                    files[p] = text(rng, p[p.rfind(b"."):])
            if rng.random() < 0.08:   # rules come, change and go in the history too
                f = rng.choice(folders) + b".gitattributes"
                if f in files and rng.random() < 0.5:
                    del files[f]
                else:
                    files[f] = rules(rng)
        if i in meetings:
            p = rng.choice(links)
            if p in modules and rng.random() < 0.4:
                modules = {k: v for k, v in modules.items() if k != p}
            elif modules and rng.random() < 0.2:   # its folder goes to another place, with all that is in it
                old = rng.choice(sorted(modules))
                modules = {k: v for k, v in modules.items() if k != old}
                modules[b"moved%d/in/mod" % i] = b"%040x" % rng.getrandbits(160)
            else:
                modules = {**modules, p: b"%040x" % rng.getrandbits(160)}
        entries = {p: (gen_repo.FILE, s.put(b"blob", d)) for p, d in files.items()}
        entries.update({p: (gen_repo.SUBMODULE, x.decode()) for p, x in modules.items()})
        if modules and rng.random() < 0.7:
            entries[b".gitmodules"] = (gen_repo.FILE, s.put(b"blob", b"".join(b"[submodule \"%s\"]\n\tpath = %s\n\turl = ../x\n" % (p, p) for p in sorted(modules))))
        states.append(entries)
        who = b"C <c@example.com> %d +0000\n" % (START + i * 10)
        commits.append(s.put(b"commit", b"tree " + s.tree(entries).encode() + b"\n" + (b"parent " + commits[-1].encode() + b"\n" if commits else b"") + b"author " + who + b"committer " + who + b"\nm%d\n" % i))
    work = os.path.join(root, "r")
    top = os.path.join(work, ".git")
    for d in ("objects/info", "objects/pack", "refs/heads", "info"):
        os.makedirs(os.path.join(top, d))
    refs = sorted(("%s refs/heads/t%d\n" % (c, i) for i, c in enumerate(commits)), key=lambda x: x[41:-1])
    for name, content in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(refs)),
                          ("config", "[core]\n\trepositoryformatversion = 0\n\tbare = false\n[diff \"own\"]\n\txfuncname = \"^(x|class .*)$\"\n")):
        with open(os.path.join(top, name), "w") as f:
            f.write(content)
    if rng.random() < 0.8:
        s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, rng.choice(["none", "ofs"]))
    else:
        s.write_loose(os.path.join(top, "objects"), list(s.objects))
    env, said = base_env(git), []

    def g(*a, stdin=None):
        return subprocess.run([git, *a], cwd=work, env={**env, "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "advice.updateSparsePath", "GIT_CONFIG_VALUE_0": "false"}, input=stdin, capture_output=True).returncode == 0
    g("reset", "-q", "--hard")
    if met and rng.random() < 0.4:   # what the disk lacks counts for most files
        said.append("a rule for all")
        with open(os.path.join(work, ".gitattributes"), "wb") as f:
            f.write(rng.choice([b"*.txt -diff\n*.c -diff\n", b"*.py -diff\n*.c -diff\n", b"* -diff\n*.txt diff\n", b"*.bin diff\n*.txt -diff\n"]))
        g("add", ".gitattributes")
        os.unlink(os.path.join(work, ".gitattributes"))
    known = sorted({p[:i] for p in paths for i in range(len(p)) if p[i:i + 1] == b"/"})
    here = lambda p: os.path.join(os.fsencode(work), p)

    def lost():
        """One of the rules is gone from the disk, or its folder."""
        there = [f for f in folders if os.path.lexists(here(f + b".gitattributes"))]
        if not there:
            return False
        f = rng.choice(there)
        if f and rng.random() < 0.3:
            shutil.rmtree(here(f))
        elif os.path.isdir(here(f + b".gitattributes")) and not os.path.islink(here(f + b".gitattributes")):
            shutil.rmtree(here(f + b".gitattributes"))
        else:
            os.unlink(here(f + b".gitattributes"))
        return True
    for _ in range(rng.choice([0, 1, 1, 1, 2, 3])):
        what = pick(rng, [(8, "lost"), (2, "all lost"), (2, "written over"), (2, "never added"), (1.5, "taken out"), (2, "sparse"), (1, "sparse patterns"), (1, "sparse index"), (1, "conflict"), (1, "intended"), (0.5, "a folder"), (0.5, "a link"), (0.7, "added and lost")])
        path = here(rng.choice(folders) + b".gitattributes")
        if not os.path.isdir(os.path.dirname(path)):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        if what == "lost":
            lost()
        elif what == "all lost":
            while lost():
                pass
        elif what in ("written over", "never added") and not os.path.isdir(path):
            with open(path, "wb") as f:
                f.write(rules(rng))
        elif what == "taken out":   # it stays on the disk
            g("rm", "-q", "--cached", "--", os.path.relpath(path, os.fsencode(work)))
        elif what == "sparse" and known:
            g("sparse-checkout", "set", "--cone", *rng.sample(known, min(len(known), rng.choice([1, 2]))))
        elif what == "sparse patterns":
            g("sparse-checkout", "set", "--no-cone", rng.choice(["/a/", "*.c", "!.gitattributes", "/*\n!/d/"]))
        elif what == "sparse index" and known:
            g("sparse-checkout", "set", "--cone", "--sparse-index", rng.choice(known))
        elif what == "conflict":
            p = os.path.relpath(path, os.fsencode(work))
            x = s.put(b"blob", b"* -diff\n")
            s.write_loose(os.path.join(top, "objects"), [x])
            g("update-index", "--force-remove", "--", p)
            g("update-index", "--index-info", stdin=b"".join(b"100644 %s %d\t%s\n" % (x.encode(), n, p) for n in rng.choice([(1, 2, 3), (2, 3), (3,), (2,)])))
            os.path.isfile(path) and os.unlink(path)
        elif what in ("intended", "added and lost") and not os.path.isdir(path):
            with open(path, "wb") as f:
                f.write(rules(rng))
            g("add", *(["-N"] if what == "intended" else []), "--", os.path.relpath(path, os.fsencode(work)))
            os.unlink(path)
        elif what in ("a folder", "a link"):
            if os.path.isfile(path):
                os.unlink(path)
            if not os.path.lexists(path):
                os.makedirs(path) if what == "a folder" else os.symlink(rng.choice([b"nowhere", b"f0.c", b"/dev/null"]), path)
        said.append(what)
    if rng.random() < 0.6:
        said.append("version %s" % rng.choice("234"))
        g("update-index", "--index-version", said[-1][-1])
    if rng.random() < 0.12:
        said.append("split")
        g("update-index", "--split-index")
    index = os.path.join(top, "index")
    if rng.random() < 0.06 and os.path.exists(index):
        said.append(rng.choice(["no index", "empty index", "cut index", "changed index"]))
        with open(index, "rb") as f:
            d = f.read()
        os.unlink(index)
        if said[-1] != "no index":
            k = rng.randrange(len(d))
            with open(index, "wb") as f:
                f.write(b"" if said[-1] == "empty index" else d[:k] if said[-1] == "cut index" else d[:k] + bytes([d[k] ^ rng.randrange(1, 256)]) + d[k + 1:])
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits, repo.env = root, "r", [c.encode() for c in commits], {"LC_ALL": "C"}
    repo.features = ["rules", "%d meetings" % met, *said]
    kind = rng.choice(["none", "none", "", "bloom"])
    if kind != "none":
        repo.features += write_graph(git, env, work, top, rng, commits, kind)
    build.known = [k for k in known if os.path.isdir(here(k))], known, paths
    return repo


def question(rng, n, *_):
    there, known, paths = build.known
    look = rng.choice([b"-Gfoo", b"-Gfoo", b"-Gfoo", b"-G.", b"-G^", b"-Sfoo", b"-Gbar", b"-Gfoo$", b"-GSubproject", b"-SSubproject"])
    more = rng.choice([[], [], [b"--stat"], [b"-p"], [b"--numstat"], [b"-p", b"--stat"], [b"--name-only"], [b"-a"], [b"--pickaxe-all", b"--stat"], [b"-p", b"--no-textconv"]])
    more = more + rng.choice([[], [], [b"-n1"], [b"-n2"], [b"-n%d" % rng.randint(3, 40)]]) + rng.choice([[], [], [], [b"--reverse"], [b"--skip=%d" % rng.randint(1, 5)], [b"--no-renames"], [b"-C"], [b"-C", b"-C"], [b"--find-copies-harder"], [b"--full-diff"], [b"--relative=" + rng.choice([b"a", b"d", b"mod"])]])
    tip = rng.choice([[], [], [], [b"t%d" % rng.randrange(n)], [b"t%d..t%d" % (rng.randrange(n), n - 1)], [b"HEAD~%d" % rng.randrange(max(1, n // 2))]])
    limit = [b"--"] + rng.choice([[rng.choice(known or [b"a"])], [rng.choice(paths)], [b"*.c"], [b"mod", b"a"], [b":!a"], [b".gitattributes"], [rng.choice(known or [b"a"]), rng.choice(paths)]]) if rng.random() < 0.4 else []
    if rng.random() < 0.08:   # to find the older name of a file git goes through all files
        more, limit = [m for m in more if not m.startswith((b"--relative", b"--full", b"--reverse"))] + [b"--follow"], [b"--", rng.choice(paths)]
    cwd = rng.choice(there) if there and rng.random() < 0.12 else b""
    return Query([look, b"--format=%h %s"] + more + tip + limit, cwd)


def main():
    sys.argv.insert(1, "walks")
    if "--seed" in sys.argv:
        at = sys.argv.index("--seed")
        sys.argv[at:at + 2] = ["--seeds", "%s:1000000000000" % sys.argv[at + 1]]
    o = options(__doc__, ("walks",))
    if "--queries" not in sys.argv:
        o.queries = 30
    o.time = o.time or 60
    walks.build, walks.question, walks.WAYS = build, question, [None, "newest", "direct"]
    o.job, o.scratch = walks.walk_seed, new_scratch("rules-")
    try:
        return summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
