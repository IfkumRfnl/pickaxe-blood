#!/usr/bin/env python3
"""Settings and states of a repository that have a say in `git log -S`, and the options that go with them, all at once: notes, refs beside
commits, submodules that are left out, mailmaps, root commits, what `-m` means.

    python3 tools/fuzz/states.py --program ./pickaxe --git /path/to/git [--seeds A:B] [--time SECONDS] [--queries N] [--keep-going N]

Each seed is a repository of gen_repo.py with more in it, and every question has settings of its own, in the environment, behind `-c` or in a file.
Most questions are answered three times: on the way that the program takes, on another one, and without an index.
"""
import argparse, collections, json, os, random, shutil, subprocess, sys, time

import compare
import gen_query
import gen_repo
import prints
from common import HANDED_CODE, Settings, base_env, find_git, new_scratch, pick, quote_all, run

NOTES = [b"refs/notes/commits", b"refs/notes/commits", b"refs/notes/review", b"refs/notes/ai/x", b"refs/notes/zz"]
MORE_REFS = [b"refs/prefetch/remotes/origin/main", b"refs/pull/1/head", b"refs/bisect/bad", b"refs/stash", b"refs/remotes/origin/HEAD2", b"refs/original/refs/heads/main", b"refs/heads/x/y", b"refs/tags/x/y", b"refs/jj/keep/1"]
PATTERNS = ["refs/prefetch/*", "refs/remotes/*/HEAD", "refs/tags/*", "refs/tags", "tags", "heads/", "refs/heads/main", "main", "HEAD", "refs/*", "*", "refs/notes", "refs/heads/m?in", "refs/remotes/origin/*", "[rt]*s/v*", "refs/", "", "stash", "*ma*", "refs/heads/[a-m]*"]
WHEN = ["all", "all", "all", "none", "dirty", "untracked"]
MERGES = ["off", "none", "1", "first-parent", "separate", "c", "combined", "cc", "dense-combined", "m", "on", "r", "remerge"]
# Names that git log does not know, or reads without a say in the answer. None: it stands there without a value.
IDLE = [("diff.compactionHeuristic", "true"), ("diff.stat", "true"), ("diff.guiDefault", "auto"), ("diff.tc.prompt", "false"), ("diff.tc.trustExitCode", "true"), ("grep.break", "true"), ("grep.threads", "0"), ("grep.heading", "x"),
        ("format.filenameMaxLength", "99"), ("index.maxPathLen", "4096"), ("core.maxTreeDepth", "4096"), ("core.lockfilePid", "true"), ("log.nothing", "1"), ("feature.nothing", "x"), ("push.autoSetupRemote", None), ("rebase.autosquash", None),
        ("color.ui", None), ("diff.mnemonicPrefix", None), ("diff.noprefix", None), ("log.decorate", None), ("log.abbrevCommit", None), ("log.showRoot", None), ("core.quotePath", None), ("alias.x", None), ("feature.manyFiles", None), ("user.useConfigOnly", None),
        ("i18n.commitEncoding", "gbk"), ("gc.auto", "0"), ("maintenance.strategy", "incremental"), ("pack.usePathWalk", "true"), ("index.version", "4"), ("index.skipHash", "true"), ("core.untrackedCache", "true"), ("core.fsmonitor", "false"), ("core.fsmonitor", "/bin/false"),
        ("commitGraph.generationVersion", "1"), ("commitGraph.changedPaths", "true"), ("log.graphColors", "red,green"), ("trace2.eventTarget", "0"), ("diff.tc.binary", None), ("submodule.recurse", None)]
WRONG = [("log.diffMerges", "x"), ("diff.ignoreSubmodules", "x"), ("submodule.m1.ignore", "x"), ("log.excludeDecoration", None), ("notes.displayRef", None), ("core.notesRef", None), ("core.notesRef", "refs/heads/main"), ("core.notesRef", "HEAD"), ("notes.displayRef", "refs/notes/no"),
         ("mailmap.blob", "main:.mailmap"), ("mailmap.file", ""), ("log.showRoot", "x"), ("log.initialDecorationSet", None), ("index.maxPathLen", "x"), ("format.filenameMaxLength", "x"), ("core.maxTreeDepth", "3"), ("log.date", None), ("push.default", None), ("pretty.x", None),
         ("log.excludeDecoration", "/x"), ("trace2.eventTarget", "x"), ("log.follow", "x"), ("core.bigFileThreshold", "x"), ("core.bigFileThreshold", None), ("i18n.logOutputEncoding", "latin1")]


def note(rng, words):
    w = lambda: b" ".join(rng.choice(words or [b"foo"]) for _ in range(rng.randint(1, 4)))
    return pick(rng, [(6, w() + b"\n"), (2, w()), (3, w() + b"\n" + w() + b"\n"), (1, w() + b"\n\n" + w() + b"\n"), (1, w() + b"\n\n"), (0.7, b""), (0.7, b"\n"), (1, b"\t" + w() + b"  \n"), (0.3, w() + b"\0" + w() + b"\n"), (0.7, b"M\xc3\xbcller\n"), (1, b"Fix " + w() + b"\n"), (4, w() + b" noted\n")])


def add_notes(rng, git, env, top, repo):
    """Trees with notes as git makes them, in folders of every depth, and with files in them that are none."""
    out = []
    refs = rng.sample(sorted(set(NOTES)), rng.randint(1, 4)) if rng.random() < 0.8 else []
    for i, ref in enumerate(refs):
        depth = pick(rng, [(4, 0), (3, 1), (1, 2), (0.5, 19)])
        out.append(b"commit %s\ncommitter N <n@example.com> %d +0000\ndata 1\nn\n" % (ref, 1700000000 + i))
        some = rng.sample(repo.commits, min(len(repo.commits), pick(rng, [(3, 3), (3, 12), (1, 1000)])))
        for c in some:
            for d in {depth, rng.choice([0, 1, 2, depth]) if rng.random() < 0.03 else depth}:
                text = note(rng, repo.words)
                out.append(b"M 100644 inline %s\ndata %d\n%s\n" % (b"/".join([c[2 * k:2 * k + 2] for k in range(d)] + [c[2 * d:]]), len(text), text))
        if rng.random() < 0.2:
            out.append(b"M 100644 inline %s\ndata 2\nx\n\n" % rng.choice([b"README", b"ab/README", b"zz", b"aa", b"0" * 39]))
        out.append(b"\n")
    subprocess.run([git, "fast-import", "--quiet", "--force"], input=b"".join(out), cwd=top, env=env, capture_output=True)
    if rng.random() < 0.05:    # a name that may mean another ref
        subprocess.run([git, "update-ref", rng.choice([b"refs/heads/", b"refs/tags/", b"refs/"]) + b"refs/notes/commits", "HEAD"], cwd=top, env=env, capture_output=True)


def add_states(rng, git, env, top, repo):
    """All that gen_repo.py has no eye for."""
    add_notes(rng, git, env, top, repo)
    for ref in rng.sample(MORE_REFS, rng.randint(0, 4)):
        subprocess.run([git, "update-ref", ref, rng.choice(repo.commits)], cwd=top, env=env, capture_output=True)
    lines = subprocess.run([git, "log", "--all", "--format=", "--raw", "-z", "-m", "--no-renames"], cwd=top, env=env, capture_output=True).stdout.split(b"\0")
    links = sorted({lines[i + 1] for i in range(len(lines) - 1) if b"160000" in lines[i][:20]} - {b""})
    bare = os.path.exists(os.path.join(top, "HEAD"))
    if links and not bare and rng.random() < 0.8:
        text = []
        for i, path in enumerate(links + [b"not/there"]):
            if rng.random() < 0.85 and not any(c in path for c in b'"\\\n\t#;') and path == path.strip():
                text.append(b'[submodule "m%d"]\n\tpath = %s\n\turl = ../x\n%s' % (i, path, b"\tignore = %s\n" % rng.choice(WHEN).encode() if rng.random() < 0.6 else b""))
        if rng.random() < 0.05:
            text.append(rng.choice([b"[submodule \"x\"]\n\tignore = some\n", b"[submodule \"../x\"]\n\tpath = y\n", b"[[\n", b"[submodule \"y\"]\n\tpath = %s\n" % links[0]]))
        with open(os.path.join(top, ".gitmodules"), "wb") as f:
            f.write(b"".join(text))
    people = [p for p in repo.people if b"<" in p and b">" in p]
    for name in ("one.map", "two.map", ".mailmap"):
        if people and rng.random() < 0.7 and not (bare and name == ".mailmap"):
            with open(os.path.join(top, name), "wb") as f:
                for p in rng.sample(people, min(len(people), 3)):
                    f.write(rng.choice([b"New %s %s\n" % (name.encode(), p), b"New <new@example.com> <%s>\n" % p.split(b"<")[1].split(b">")[0], b"# x\n"]))
    if people and rng.random() < 0.3:    # one in HEAD as well, for `mailmap.blob`
        g = lambda *a, **k: subprocess.run([git, *a], cwd=top, env={**env, "GIT_COMMITTER_DATE": "1700000999 +0000"}, capture_output=True, **k).stdout.strip()
        text = b"".join(b"In HEAD %s\n" % p for p in rng.sample(people, min(len(people), 3)))
        g("fast-import", "--quiet", "--force", input=b"commit refs/new/head\nauthor A U Thor <author@example.com> 1700000999 +0000\ncommitter A U Thor <author@example.com> 1700000999 +0000\ndata 6\nAdd it\nfrom %s\nM 100644 inline .mailmap\ndata %d\n%s\n" % (g("rev-parse", "HEAD"), len(text), text))
        g("update-ref", "HEAD", "refs/new/head")
        g("update-ref", "-d", "refs/new/head")
    return links, people


BESIDE = {"log.diffMerges": [b"-m", b"-m", b"--diff-merges=on", b"--diff-merges=m"], "log.showRoot": [b"--reverse", b"--root", b"-n20"], "mailmap.": [b"--format=%h %aN <%aE>", b"--author=New", b"--use-mailmap"],
          "log.excludeDecoration": [b"--decorate", b"--format=%h%d", b"--simplify-by-decoration"], "log.initialDecorationSet": [b"--decorate", b"--format=%h%d"], "core.notesRef": [b"--notes", b"--format=%h%N"],
          "notes.": [b"--notes", b"--format=%h%N", b"--grep=e"], "core.bigFileThreshold": [b"-p", b"--stat", b"-G."], "diff.ignoreSubmodules": [b"-SSubproject", b"--raw"], "submodule.": [b"-SSubproject", b"--raw"]}


def settings(rng):
    """[(name, value)] about this part, and some about printing."""
    table = [(4, lambda: [("log.excludeDecoration", rng.choice(PATTERNS)) for _ in range(rng.choice([1, 1, 2]))]), (3, lambda: [("log.initialDecorationSet", rng.choice(["all", "all", "All", "none"]))]),
             (3, lambda: [("core.notesRef", rng.choice(["refs/notes/review", "refs/notes/commits", "refs/notes/no", "refs/notes/zz"]))]), (5, lambda: [("notes.displayRef", rng.choice(["refs/notes/*", "refs/notes/*", "refs/notes/commits", "refs/notes/ai/*", "refs/n*/[rz]*", "refs/notes/nothing*"])) for _ in range(rng.choice([1, 1, 2]))]),
             (5, lambda: [("diff.ignoreSubmodules", rng.choice(WHEN))]), (3, lambda: [("submodule.m%d.ignore" % rng.randrange(3), rng.choice(WHEN))]), (4, lambda: [("log.diffMerges", rng.choice(MERGES + ["on", "m"])) for _ in range(rng.choice([1, 2, 2]))]), (4, lambda: [("log.showRoot", rng.choice(["false", "false", "no", "true"]))]),
             (3, lambda: [("mailmap.file", rng.choice(["one.map", "two.map", "no.map", "./one.map"]))]), (2, lambda: [("mailmap.blob", rng.choice(["HEAD:.mailmap", "HEAD:no/file", "HEAD:src"]))]), (2, lambda: [("mailmap.blob", "HEAD:.mailmap"), ("mailmap.file", rng.choice(["one.map", "two.map"]))]), (6, lambda: [rng.choice(IDLE) for _ in range(rng.randint(1, 3))]),
             (4, lambda: [("core.bigFileThreshold", rng.choice(["0", "1", "50", "100", "300", "700", "2k", "20k", "1g", "512m", "600m"]))]),
             (2, lambda: [("i18n.commitEncoding", "gbk"), ("i18n.logOutputEncoding", rng.choice(["utf-8", "UTF8", "UTF-8"]))]), (3, lambda: [("log.decorate", rng.choice(["short", "full", "no", "true"]))]), (3, lambda: prints.settings(rng, 0)), (0.5, lambda: [rng.choice(WRONG)])]
    out = []
    for _ in range(pick(rng, [(2, 0), (5, 1), (4, 2), (2, 3), (1, 5)])):
        out += pick(rng, table)()
    return out


def options(rng, repo):
    """Groups of options about this part."""
    ref = lambda: rng.choice([b"review", b"refs/notes/review", b"notes/zz", b"ai/x", b"*", b"refs/notes/*", b"commits", b"a*", b"no", b"no*"])
    pattern = lambda: rng.choice(PATTERNS).encode()
    table = [(5, lambda: [b"--notes"]), (5, lambda: [b"--notes=" + ref()]), (2, lambda: [b"--show-notes=" + ref()]), (1, lambda: [b"--show-notes"]), (1, lambda: [b"--show-notes-by-default"]), (1, lambda: [b"--standard-notes"]), (1, lambda: [b"--no-standard-notes"]), (2, lambda: [b"--no-notes"]),
             (4, lambda: [b"--format=" + rng.choice([b"%N", b"%h%N", b"%h%+N", b"%h% N|", b"%h%-N|", b"[%<(20)%N]", b"[%<(10,trunc)%N]", b"%s%n%N%n%b", b"%w(30,2,4)%N", b"%D%n%N"])]),
             (5, lambda: [b"--decorate-refs=" + pattern()]), (4, lambda: [b"--decorate-refs-exclude=" + pattern()]), (1, lambda: [b"--decorate-refs", pattern() or b"tags"]), (2, lambda: [b"--clear-decorations"]), (8, lambda: [rng.choice([b"--decorate", b"--decorate=full", b"--format=%h%d", b"--format=%h %D", b"--oneline  --decorate"])]),
             (2, lambda: [b"--simplify-by-decoration"]), (5, lambda: [b"--ignore-submodules"]), (3, lambda: [b"--ignore-submodules=" + rng.choice(WHEN).encode()]), (4, lambda: [rng.choice([b"-m", b"--diff-merges=on", b"--diff-merges=m"])]), (1, lambda: [b"--root"]),
             (4, lambda: [b"--grep=" + rng.choice((repo.words or [b"foo"]) + [b"Fix", b"^$", b"ller", b"foo.*bar"])]), (4, lambda: [b"--grep=noted", rng.choice([b"--notes", b"--notes=*", b"--oneline", b"--format=%h%N", b"--all"])]), (1, lambda: [b"--invert-grep"]), (1, lambda: [b"--all-match"]), (2, lambda: [b"--format=%aN %aE %cN"]), (1, lambda: [b"--use-mailmap"]), (1, lambda: [b"--no-mailmap"]),
             (4, lambda: [b"-Sfoo" if not repo.words else b"-S" + rng.choice(repo.words)[:3]]), (3, lambda: [b"--graph"]), (2, lambda: [b"--color=always"]), (3, lambda: [b"--all"]), (2, lambda: [b"-g"]), (3, lambda: [b"--oneline"]), (2, lambda: [b"--pretty=" + rng.choice([b"raw", b"short", b"full", b"fuller", b"medium"])])]
    out = []
    for _ in range(pick(rng, [(3, 1), (4, 2), (3, 3), (1, 5)])):
        out.append([x for a in pick(rng, table)() for x in a.split(b"  ")])
    return out


def question(rng, repo):
    """-S or -G with something that is often found, often about a submodule."""
    look = pick(rng, [(3, [b"-SSubproject"]), (2, [b"-Scommit "]), (2, [b"-GSubproject commit"]), (3, [b"-G."]), (2, [b"-G^"]), (4, [b"-S" + rng.choice(repo.words or [b"foo"])]), (2, [b"-S" + rng.choice([b"a", b"e", b" "])]), (2, [b"-G" + rng.choice([b"foo", b"^int", b"[a-z]+"])])])
    groups = [look] + options(rng, repo)
    if rng.random() < 0.55:
        groups.append([b"-n%d" % rng.choice([1, 1, 2, 3, 5, 20])])
    if rng.random() < 0.35:
        groups += prints.shown(rng, 0.03, 0.002)
    if rng.random() < 0.12:
        groups.append([rng.choice([b"--reverse", b"--skip=2", b"--no-merges", b"--first-parent", b"--full-history", b"--pickaxe-all", b"--no-renames", b"-C", b"--follow", b"--topo-order", b"--parents", b"--boundary", b"--exit-code", b"--no-patch"])])
    rng.shuffle(groups)
    args = [a for g in groups for a in g]
    if rng.random() < 0.15:
        args.append(rng.choice((repo.branches or [b"HEAD"]) + [b"HEAD~3..", b"HEAD~5"]))
    if rng.random() < 0.3 and repo.paths:
        args += [b"--"] + [rng.choice(repo.paths + repo.dirs)]
    return args


def given(rng, items):
    """The settings in the environment, behind `-c`, and in a file: (words before log, variables, text of the file)."""
    alone = [x for x in items if x[1] is None]
    rest = [x for x in items if x[1] is not None]
    text = "".join("[%s%s]\n\t%s\n" % (n.split(".")[0], ' "%s"' % n.split(".", 1)[1].rpartition(".")[0] if n.count(".") > 1 else "", n.rpartition(".")[2]) for n, _ in alone)
    how = rng.random()
    if how < 0.5:
        return [], prints.config_variables(rest), text
    if how < 0.8:
        return [w for x in rest for w in ("-c", "%s=%s" % x)], {}, text
    return [], {}, text + prints.config_text(rest)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", default="git")
    p.add_argument("--seeds", default="1:1000000")
    p.add_argument("--time", type=float, default=50)
    p.add_argument("--queries", type=int, default=30)
    p.add_argument("--keep-going", type=int, default=5)
    p.add_argument("--variant")
    p.add_argument("--save", default="states-failures")
    p.add_argument("--reasons", type=int, default=12)
    p.add_argument("--only", default="", help="a part of a name: each question has a setting like that, where there is one")
    o = p.parse_args()
    o.save = os.path.abspath(o.save)
    git, program = find_git(o.git), os.path.abspath(o.program)
    first, last = map(int, o.seeds.split(":"))
    end, count, why, failed = time.time() + o.time, collections.Counter(), collections.Counter(), 0
    top_dir = new_scratch("states-")
    seed = first
    while seed < last and time.time() < end and failed < o.keep_going:
        rng = random.Random("states %d" % seed)
        root = os.path.join(top_dir, str(seed))
        repo = gen_repo.make(seed, root, git, **({"variant": o.variant} if o.variant else {}))
        top = os.path.join(root, repo.cwd)
        env = base_env(git, repo.env)
        config = os.path.join(root, "global")
        env["GIT_CONFIG_GLOBAL"] = config
        open(config, "w").close()
        repo.links, people = add_states(rng, git, env, top, repo)
        switches = Settings(rng)
        for n in range(o.queries):
            if time.time() > end:
                break
            args, items = question(rng, repo), settings(rng)
            for _ in range(200):
                if not o.only or any(o.only in x[0] for x in items):
                    break
                items = settings(rng)
            # Most of these settings matter only beside one option.
            for name, words in BESIDE.items():
                if rng.random() < 0.6 and any(x[0].startswith(name) for x in items):
                    args.insert(0, rng.choice(words))
            front, variables, text = given(rng, items)
            with open(config, "w") as f:
                f.write(text)
            e = {**env, **variables}
            want = run([git, *front, "log", *args], e, top, 20)
            if want.code is None:
                continue
            ways = [{}, {"PICKAXE_WAY": rng.choice(["newest", "index", "direct"])}, {"PICKAXE_NO_INDEX": "1"}]
            for way in ways:
                mine = {**e, "PICKAXE_CACHE_DIR": os.path.join(root, "cache"), "PICKAXE_NO_GIT": "1", **switches.next(), **way}
                got = run([program, *front, "log", *args], mine, top, 40)
                if got.code == HANDED_CODE:
                    count["handed"] += 1
                    why[got.err.decode("utf8", "replace").strip()[25:]] += 1
                    if not got.out:
                        break
                count["same"] += 1
                kind = compare.difference(want, got)
                if kind:
                    again = run([git, *front, "log", *args], e, top, 20)
                    if not again.same(want):
                        continue
                    failed += 1
                    count["DIFFERENT"] += 1
                    print("DIFFERENT (%s) seed %d question %d: %s\n  settings %r\n  way %r\n  %s\n  git: %r %r\n  program: %r %r" % (
                        kind, seed, n, quote_all(args), items, {k: v for k, v in mine.items() if k.startswith(("PICKAXE_", "BLOOD_")) and k not in ("PICKAXE_CACHE_DIR", "PICKAXE_NO_GIT")},
                        compare.first_difference(want.out, got.out), want.code, want.err[:300], got.code, got.err[:300]), flush=True)
                    keep = os.path.join(o.save, "%d-%d" % (seed, n))
                    shutil.copytree(root, keep, symlinks=True, dirs_exist_ok=True, ignore=lambda d, names: [n for n in names if n.endswith(".ipc")])
                    with open(os.path.join(keep, "question.json"), "w") as f:
                        json.dump({"cwd": repo.cwd, "front": front, "args": [a.decode("latin-1") for a in args], "env": {k: v for k, v in mine.items() if k in variables or k.startswith(("PICKAXE_", "BLOOD_", "LC_", "TZ", "GIT_"))}}, f, indent=1)
                    break
            if failed >= o.keep_going:
                break
        count["repositories"] += 1
        shutil.rmtree(root, ignore_errors=True)
        seed += 1
    shutil.rmtree(top_dir, ignore_errors=True)
    print("states, seeds %d:%d: %s" % (first, seed, dict(count)))
    for w, k in why.most_common(o.reasons):
        print("  %6d %s" % (k, w))
    sys.exit(1 if failed else 0 if count["same"] else 2)


if __name__ == "__main__":
    main()
