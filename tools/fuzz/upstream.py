#!/usr/bin/env python3
"""git's own tests of -S and -G, and the parts of its log, simplification and rename tests that show through them.

  upstream.py cases --program P [--git G] [-v]            the cases below, with the results upstream wrote down
  upstream.py suite --program P --git-src DIR [--git G]   the original scripts themselves: `git log` goes to the program
  upstream.py table                                       which upstream test is where

`cases` checks every expectation against git as well, so that a mistake in this file does not pass for one in the program.
Taken from git v2.98.0, t/ (GPL-2.0).
"""
import argparse
import os
import re
import shlex
import shutil
import subprocess
import sys

from common import base_env, find_git, new_scratch, quote_all, run

SCRIPTS = ["t4209-log-pickaxe.sh", "t4202-log.sh", "t4013-diff-various.sh", "t4030-diff-textconv.sh",
           "t6012-rev-list-simplify.sh", "t6019-rev-list-ancestry-path.sh", "t4205-log-pretty-formats.sh", "t4203-mailmap.sh", "t4206-log-follow-harder-copies.sh",
           "t4208-log-magic-pathspec.sh", "t4212-log-corrupt.sh", "t4201-shortlog.sh", "t4207-log-decoration-colors.sh", "t4214-log-graph-octopus.sh",
           "t4215-log-skewed-merges.sh", "t4216-log-bloom.sh", "t4217-log-limit.sh", "t4069-remerge-diff.sh",
           "t4064-diff-oidfind.sh",
           "t6111-rev-list-treesame.sh", "t6130-pathspec-noglob.sh",
           "t6132-pathspec-exclude.sh", "t5318-commit-graph.sh", "t6050-replace.sh", "t3900-i18n-commit.sh",
           "t4038-diff-combined.sh", "t4048-diff-combined-binary.sh", "t4057-diff-combined-paths.sh",
           "t4210-log-i18n.sh", "t1410-reflog.sh", "t1411-reflog-show.sh", "t1414-reflog-walk.sh", "t5537-fetch-shallow.sh"]


class Shelf:
    """Builds the test repositories the way test-lib.sh does: same names, dates and messages, so the same ids."""

    def __init__(self, root, git):
        self.root, self.git = root, git
        self.tick = None
        self.when = None

    def env(self):
        extra = {"GIT_AUTHOR_NAME": "A U Thor", "GIT_AUTHOR_EMAIL": "author@example.com", "GIT_COMMITTER_NAME": "C O Mitter",
                 "GIT_COMMITTER_EMAIL": "committer@example.com", "GIT_MERGE_AUTOEDIT": "no"}
        if self.when:
            extra.update(GIT_AUTHOR_DATE=self.when, GIT_COMMITTER_DATE=self.when)
        return base_env(self.git, extra)

    def __call__(self, repo, *args, ok=True, env=None, stdin=b""):
        e = self.env()
        e.update(env or {})
        p = subprocess.run([self.git, *args], cwd=self.path(repo), env=e, input=stdin, capture_output=True)
        if ok and p.returncode:
            raise SystemExit("setup of %s: git %s: %s" % (repo, " ".join(args), p.stderr.decode()))
        return p.stdout

    def path(self, repo, *more):
        return os.path.join(self.root, repo, *more)

    def init(self, repo, branch="main"):
        os.makedirs(self.path(repo))
        self(repo, "init", "-q", "-b", branch)
        self.tick = self.when = None

    def test_tick(self):
        self.tick = 1112911993 if self.tick is None else self.tick + 60
        self.when = "%d -0700" % self.tick

    def write(self, repo, name, data, append=False):
        path = self.path(repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "ab" if append else "wb") as f:
            f.write(data.encode("latin-1"))

    def commit(self, repo, message, *args, tick=True, **files):
        if tick:
            self.test_tick()
        self(repo, "add", "-A")
        self(repo, "commit", "-q", "--allow-empty-message", "-m", message, *args)

    def test_commit(self, repo, name, file=None, data=None, append=False, echo=True, tag=None):
        self.write(repo, file or name + ".t", (name if data is None else data) + ("\n" if echo else ""), append)
        self(repo, "add", "--", file or name + ".t")
        self.test_tick()
        self(repo, "commit", "-q", "-m", name)
        self(repo, "tag", tag or name)

    def copy(self, repo, new, attributes=None, config=()):
        shutil.copytree(self.path(repo), self.path(new), symlinks=True)
        if attributes:
            self.write(new, ".gitattributes", attributes)
        for key, value in config:
            self(new, "config", key, value)


class Case:
    def __init__(self, test, repo, args, out=None, code=0, err=None, like=None, order=True, lines=None):
        """out: exact text; lines: the same as a list; like: the output of git log with these other arguments, as upstream does it;
        err: a pattern on stderr; code: None for any failure; order: False compares sorted lines."""
        self.test, self.repo, self.args, self.code, self.err, self.like, self.order = test, repo, args, code, err, like, order
        self.out = "".join(x + "\n" for x in lines) if lines is not None else out


CASES = []


def case(test, repo, *args, **kw):
    CASES.append(Case(test, repo, list(args), **kw))


# -- t4209-log-pickaxe.sh: all of it ------------------------------------------------------------------------------

def setup_4209(g):
    g.init("t4209")
    g.write("t4209", "file", "")
    g.commit("t4209", "initial")
    g.write("t4209", "file", "Picked\n")
    g.commit("t4209", "second", "--author=Another Person <another@example.com>")
    g.copy("t4209", "t4209-textconv", "* diff=test\n", [("diff.test.textconv", "missing")])
    g.init("GS-plain")
    for name, data, append in (("A", "a", True), ("B", "a a", True), ("C", "b", True), ("D", "[b]", True), ("E", "", False)):
        g.test_commit("GS-plain", name, "data.txt", data, append)
    g.init("GS-bin-txt")
    for name, data, append, echo in (("A", "a\na\0a\n", False, False), ("B", "a\na\0a\n", True, False), ("C", "", False, True)):
        g.test_commit("GS-bin-txt", name, "data.bin", data, append, echo)
    g.copy("GS-bin-txt", "GS-bin-textconv", "* diff=bin\n", [("diff.bin.textconv", "cat")])


def cases_4209():
    t = "t4209"

    def usage(title, code, pattern, *args, **kw):
        case("t4209 " + title, t, *args, code=code, err=pattern, out="", **kw)
    usage("usage", 129, r"switch.*requires a value", "-S")
    usage("usage", 129, r"switch.*requires a value", "-G")
    for args in (["-Gregex", "-Sstring"], ["-Gregex", "--find-object=HEAD"], ["-Sstring", "--find-object=HEAD"], ["--pickaxe-all", "--find-object=HEAD"]):
        usage("usage", 128, "cannot be used together", *args)
    usage("usage: --pickaxe-regex", 128, "cannot be used together", "-Gregex", "--pickaxe-regex")
    for a in ("-Sstring", "-Gstring"):
        usage("usage: --no-pickaxe-regex", 128, r"\Afatal: unrecognized argument: --no-pickaxe-regex\n\Z", a, "--no-pickaxe-regex")
    usage("usage: -G and -S with empty argument", 129, r"\Aerror: -S requires a non-empty argument\n\Z", "-S", "")
    usage("usage: -G and -S with empty argument", 129, r"\Aerror: -G requires a non-empty argument\n\Z", "-G", "")

    def test_log(expect, opt, *rest, icase=False):
        want = {"initial": ["initial"], "second": ["second"], None: []}[expect]
        for flag in (("--regexp-ignore-case", "-i") if icase else (None,)):
            args = list(rest) + ([flag] if flag else [])
            case("t4209 log " + " ".join([opt] + args), t, *args, opt, "--format=%s", lines=want)
    test_log("initial", "--grep=initial")
    test_log(None, "--grep=InItial")
    test_log("initial", "--grep=InItial", icase=True)
    test_log(None, "--grep=initail", icase=True)
    test_log("second", "--author=Person")
    test_log(None, "--author=person")
    test_log("second", "--author=person", icase=True)
    test_log(None, "--author=spreon", icase=True)
    test_log(None, "-Gpicked")
    test_log("second", "-GPicked")
    test_log(None, "-Gpickle", icase=True)
    test_log("second", "-Gpicked", icase=True)
    test_log(None, "-Spicked")
    test_log("second", "-SPicked")
    test_log("second", "-Spicked", icase=True)
    test_log(None, "-Spickle", icase=True)
    test_log(None, "-Sp.cked", "--pickaxe-regex")
    test_log("second", "-SP.cked", "--pickaxe-regex")
    test_log("second", "-Sp.cked", "--pickaxe-regex", icase=True)
    test_log(None, "-Sp.ckle", "--pickaxe-regex", icase=True)
    for a in ("-Gfoo", "-Sfoo"):
        case("t4209 log %s --textconv (missing textconv tool)" % a[:2], "t4209-textconv", a, code=None)
        case("t4209 log %s --no-textconv (missing textconv tool)" % a[:2], "t4209-textconv", a, "--no-textconv", out="")
    p, abe, cde, de = "GS-plain", ["--grep=[ABE]"], ["--grep=[CDE]"], ["--grep=[DE]"]
    case("t4209 log -G trims diff new/old [-+]", p, "-G[+-]a", out="")
    case("t4209 log -G trims diff new/old [-+]", p, "-G^a", like=abe)
    n = "t4209 log -S<pat> is not a regex, but -S<pat> --pickaxe-regex is"
    case(n, p, "-Sa", like=abe)
    case(n, p, "-S[a]", out="")
    case(n, p, "-S[a]", "--pickaxe-regex", like=abe)
    case(n, p, "-S[b]", like=de)
    case(n, p, "-S[b]", "--pickaxe-regex", like=cde)
    case("t4209 log -G ignores binary files", "GS-bin-txt", "-Ga", out="")
    case("t4209 log -G looks into binary files with -a", "GS-bin-txt", "-a", "-Ga", like=[])
    case("t4209 log -G looks into binary files with textconv filter", "GS-bin-textconv", "-Ga", like=[])
    case("t4209 log -S looks into binary files", "GS-bin-txt", "-Sa", like=[])
    case("t4209 log -S --pickaxe-regex looks into binary files", "GS-bin-txt", "--pickaxe-regex", "-Sa", like=[])
    case("t4209 log -S --pickaxe-regex looks into binary files", "GS-bin-txt", "--pickaxe-regex", "-S[a]", like=[])


# -- t4030-diff-textconv.sh: the four pickaxe tests ----------------------------------------------------------------

def setup_4030(g):
    g.init("t4030")
    g.test_commit("t4030", "one", "file", "\0\n", echo=False)
    g.test_commit("t4030", "two", "file", "\1\n", append=True, echo=False)
    g.write("t4030", ".gitattributes", "file diff=foo\n")
    g("t4030", "config", "diff.foo.textconv", r"tr '\000\001' '01' <")


def cases_4030():
    for a, want, kind in (("-G0", "one", "add"), ("-G1", "two", "modification"), ("-S0", "one", "add"), ("-S1", "two", "modification")):
        case("t4030 %s operates on textconv data (%s)" % (a[:2], kind), "t4030", "--root", "--format=%s", a, lines=[want])


# -- t4013-diff-various.sh: log -S and -G -------------------------------------------------------------------------

def setup_4013(g):
    r = "t4013"
    g.init(r)

    def at(minute):
        g.when = "2006-06-26 00:%02d:00 +0000" % minute
    at(0)
    g.write(r, "file0", "1\n2\n3\n")
    g.write(r, "dir/sub", "A\nB\n")
    g.write(r, "file2", "1\n2\n3\n")
    g.commit(r, "Initial", tick=False)
    g(r, "branch", "initial")
    g(r, "branch", "side")
    at(1)
    g.write(r, "file0", "4\n5\n6\n", True)
    g.write(r, "dir/sub", "C\nD\n", True)
    os.unlink(g.path(r, "file2"))
    g.commit(r, "Second\n\nThis is the second commit.", tick=False)
    at(2)
    g.write(r, "file1", "A\nB\nC\n")
    g.write(r, "dir/sub", "E\nF\n", True)
    g.commit(r, "Third", tick=False)
    at(3)
    g(r, "checkout", "-q", "side")
    g.write(r, "file0", "A\nB\nC\n", True)
    g.write(r, "dir/sub", "1\n2\n", True)
    g.write(r, "file3", "A\nB\n1\n2\n")
    g.commit(r, "Side", tick=False)
    at(4)
    g(r, "checkout", "-q", "main")
    g(r, "merge", "-q", "-s", "ours", "-m", "Merge branch 'side'", "side")
    at(5)
    g.write(r, "file0", "A\nB\nC\n", True)
    g.write(r, "dir/sub", "1\n2\n", True)
    g(r, "add", "-u")
    g(r, "config", "log.showroot", "false")
    g(r, "commit", "-q", "--amend", "-C", "HEAD")
    g(r, "config", "diff.renames", "false")


THIRD = """commit 9a6d4949b6b76956d9d5e26f2791ec2ceff5fdc0
Author: A U Thor <author@example.com>
Date:   Mon Jun 26 00:02:00 2006 +0000

    Third
"""
THIRD_P = THIRD + """
diff --git a/dir/sub b/dir/sub
index 8422d40..cead32e 100644
--- a/dir/sub
+++ b/dir/sub
@@ -2,3 +2,5 @@ A
 B
 C
 D
+E
+F
"""
THIRD_ALL = THIRD_P + """diff --git a/file1 b/file1
new file mode 100644
index 0000000..b1e6722
--- /dev/null
+++ b/file1
@@ -0,0 +1,3 @@
+A
+B
+C
"""


def cases_4013():
    r = "t4013"
    for args, out in ((["-SF", "main"], THIRD), (["-S", "F", "main"], THIRD), (["-SF", "-p", "main"], THIRD_P), (["-SF", "main", "--max-count=0"], ""),
                      (["-SF", "main", "--max-count=1"], THIRD), (["-SF", "main", "--max-count=2"], THIRD), (["-GF", "main"], THIRD),
                      (["-GF", "-p", "main"], THIRD_P), (["-GF", "-p", "--pickaxe-all", "main"], THIRD_ALL)):
        case("t4013 git log " + " ".join(args), r, *args, out=out)
    case("t4013 log -S requires an argument", r, "-S", code=None)
    # log.showroot=false hides the root commit's diff, so the root never matches.
    case("t4013 log.showroot (seen through -S)", r, "-SA", "--format=%s", "side", lines=["Side"])
    case("t4013 --root (seen through -S)", r, "-SA", "--format=%s", "--root", "side", lines=["Side", "Initial"])


# -- t4202-log.sh: has no -S of its own; its selection and format tests, as they are and with a text to search ------

def setup_4202(g):
    r = "t4202"
    g.init(r)
    g.write(r, "one", "one\n")
    g.commit(r, "initial")
    g.write(r, "one", "ichi\n")
    g.commit(r, "second")
    os.rename(g.path(r, "one"), g.path(r, "ichi"))
    g.commit(r, "third")
    g.write(r, "ein", "ichi\n")
    g.commit(r, "fourth")
    g.write(r, "a/two", "ni\n")
    g.commit(r, "fifth")
    g(r, "rm", "-q", "a/two")
    g.commit(r, "sixth")
    g.copy(r, "t4202-follow", config=[("log.follow", "true")])


def cases_4202():
    r = "t4202"
    everything = ["sixth", "fifth", "fourth", "third", "second", "initial"]
    every = "--pickaxe-regex", "-S^", "--no-renames"   # an expression that any added or deleted line changes the count of

    def both(title, args, want, end="\n", searched=None):
        out = "\n".join(want) + end if want else ""
        case("t4202 " + title, r, *args, out=out)
        case("t4202 %s (with a search)" % title, r, *every, *args, out=("\n".join(searched) + end if searched is not None else out))
    both("pretty", ["--pretty=format:%s"], everything, "", searched=["sixth", "fifth", "fourth", "third", "initial"])
    both("pretty (tformat)", ["--pretty=tformat:%s"], everything, searched=["sixth", "fifth", "fourth", "third", "initial"])
    both("pretty (shortcut)", ["--pretty=%s"], everything, searched=["sixth", "fifth", "fourth", "third", "initial"])
    both("format", ["--format=%s"], everything, searched=["sixth", "fifth", "fourth", "third", "initial"])
    both("format %w(11,1,2)", ["-2", "--format=%w(11,1,2)This is the %s commit."],
         [" This is", "  the sixth", "  commit.", " This is", "  the fifth", "  commit."])
    both("format %w(,1,2)", ["-2", "--format=%w(,1,2)This is%nthe %s%ncommit."],
         [" This is", "  the sixth", "  commit.", " This is", "  the fifth", "  commit."])
    both("diff-filter=A", ["--no-renames", "--pretty=format:%s", "--diff-filter=A", "HEAD"], ["fifth", "fourth", "third", "initial"], "")
    both("diff-filter A", ["--no-renames", "--pretty=format:%s", "--diff-filter", "A", "HEAD"], ["fifth", "fourth", "third", "initial"], "")
    both("diff-filter=D", ["--no-renames", "--pretty=format:%s", "--diff-filter=D", "HEAD"], ["sixth", "third"], "")
    case("t4202 diff-filter=M", r, "--pretty=format:%s", "--diff-filter=M", "HEAD", out="second")
    case("t4202 diff-filter=M (with a search)", r, "-Sichi", "--pretty=format:%s", "--diff-filter=M", "HEAD", out="second")
    both("all-negative filter", ["--no-renames", "--format=%s", "--diff-filter=d", "HEAD"], ["fifth", "fourth", "third", "second", "initial"],
         searched=["fifth", "fourth", "third", "initial"])
    case("t4202 diff-filter=R", r, "-M", "--pretty=format:%s", "--diff-filter=R", "HEAD", out="third")
    case("t4202 multiple --diff-filter bits", r, "-M", "--pretty=format:%s", "--diff-filter=Ra", "HEAD", out="third")
    case("t4202 multiple --diff-filter bits", r, "-M", "--pretty=format:%s", "--diff-filter=a", "--diff-filter=R", "HEAD", out="third")
    case("t4202 diff-filter=C", r, "-C", "-C", "--pretty=format:%s", "--diff-filter=C", "HEAD", out="fourth")
    case("t4202 git log --follow", r, "--follow", "--pretty=format:%s", "ichi", out="third\nsecond\ninitial")
    case("t4202 git config log.follow works like --follow", "t4202-follow", "--pretty=format:%s", "ichi", out="third\nsecond\ninitial")
    case("t4202 git config log.follow is overridden by --no-follow", "t4202-follow", "--no-follow", "--pretty=format:%s", "ichi", out="third")
    case("t4202 --follow rejects unsupported pathspec magic", r, "--follow", "-Sichi", ":(top,glob,icase)ichi", code=128, out="",
         err=r"\Afatal: pathspec magic not supported by --follow: 'glob', 'icase'\n\Z")
    case("t4202 log.follow disabled with unsupported pathspec magic", "t4202-follow", "--format=%s", ":(glob,icase)ichi", lines=["third"])
    # What the same history says about a text. `third` is an exact rename, `fourth` an exact copy.
    s = "t4202 renames, copies and --follow seen through -S: "
    for args, want in ((["-Sichi"], ["fourth", "second"]), (["-Sichi", "--no-renames"], ["fourth", "third", "second"]), (["-Sichi", "-C", "-C"], ["second"]),
                       (["-Sone"], ["second", "initial"]), (["-Sni"], ["sixth", "fifth"]), (["-Gichi"], ["fourth", "second"]),
                       (["-Sichi", "--follow", "ichi"], ["second"]), (["-Sone", "--follow", "ichi"], ["second", "initial"]), (["-Sichi", "--", "ichi"], ["third"]),
                       (["-Sichi", "--", "one"], ["third", "second"]), (["-Sichi", "--diff-filter=A"], ["fourth"]), (["-Sni", "--reverse"], ["fifth", "sixth"]),
                       (["-Sni", "-1"], ["sixth"]), (["-Sni", "--skip=1"], ["fifth"]), (["-Sni", "--", "a"], ["sixth", "fifth"]), (["-Sni", "--", ":!a"], [])):
        case(s + " ".join(args), r, "--format=%s", *args, lines=want)
    case("t4202 log --grep and -S together", r, "--format=%s", "-Sichi", "--grep=sec", lines=["second"])
    case("t4202 log --invert-grep --grep", r, "--format=%s", "-Sichi", "--invert-grep", "--grep=sec", lines=["fourth"])


# -- t6012-rev-list-simplify.sh: the checks of the first history ---------------------------------------------------

def setup_6012(g):
    r = "t6012"
    g.init(r)

    def commit(message, name, author_later=0):
        g.test_tick()
        env = {"GIT_AUTHOR_DATE": "%d -0700" % (g.tick + author_later)} if author_later else None   # upstream gives no zone; it is not shown
        g(r, "add", "-A")
        g(r, "commit", "-q", "-m", message, env=env)
        g(r, "tag", name)
    g.write(r, "file", "Hi there\n")
    g.write(r, "lost", "initial\n")
    commit("Initial file and lost", "A")
    g(r, "branch", "other-branch")
    g(r, "symbolic-ref", "HEAD", "refs/heads/unrelated")
    g(r, "rm", "-qf", "*")
    g.write(r, "side", "Unrelated branch\n")
    commit("Side root", "J")
    g(r, "checkout", "-q", "main")
    g.write(r, "file", "Hello\n")
    g.write(r, "lost", "second\n")
    commit("Modified file and lost", "B", 120)
    g(r, "checkout", "-q", "other-branch")
    g.write(r, "file", "Hello\n")
    g.write(r, "lost", "")
    commit("Modified the file identically", "C")
    g.write(r, "another-file", "This is a stupid example\n")
    commit("Add another file", "D")
    g.test_tick()
    g(r, "merge", "-q", "-m", "merge", "main", ok=False)
    g.write(r, "lost", "")
    g(r, "commit", "-q", "-a", "-m", "merge")
    g(r, "tag", "E")
    g.write(r, "elif", "Yet another\n")
    commit("Irrelevant change", "F")
    g(r, "checkout", "-q", "main")
    g.write(r, "elif", "Yet another\n")
    commit("Another irrelevant change", "G")
    g.test_tick()
    g(r, "merge", "-q", "-m", "merge", "other-branch")
    g(r, "tag", "H")
    g.write(r, "file", "Final change\n")
    commit("Final change", "I")
    g.test_tick()
    g(r, "merge", "-q", "--allow-unrelated-histories", "-m", "Coolest", "unrelated")
    g(r, "tag", "K")
    g.write(r, "elif", "Immaterial\n")
    commit("Last", "L")


def cases_6012():
    merges = set("EHK")
    r = "t6012"

    def check(want, *args, search=None):
        """As upstream has it, and with a search that every commit satisfies whose own diff, limited to the paths, is not empty."""
        args = list(args)
        case("t6012 log " + " ".join(args), r, "--format=%D", "--decorate-refs=refs/tags/*", "--parents", *args, lines=["tag: " + c for c in want.split()])
        if search is not None:
            case("t6012 log %s (with a search)" % " ".join(args), r, "--format=%D", "--decorate-refs=refs/tags/*", "-G.", *args, lines=["tag: " + c for c in search.split()])

    def plain(want, *args):   # without a merge a commit here always changes some line
        check(want, *args, search=" ".join(c for c in want.split() if c not in merges))
    plain("L K J I H F E D C G B A", "--full-history", "--topo-order")
    plain("L K I H G F E D C B J A", "--full-history")
    plain("L K I H G F E D C B J A", "--full-history", "--date-order")
    plain("L K I H G F E D B C J A", "--full-history", "--author-date-order")
    plain("K I H E C B A", "--full-history", "--", "file")
    plain("K I H E C B A", "--full-history", "--topo-order", "--", "file")
    plain("K I H E C B A", "--full-history", "--date-order", "--", "file")
    plain("K I H E B C A", "--full-history", "--author-date-order", "--", "file")
    plain("I E C B A", "--simplify-merges", "--", "file")
    plain("I E C B A", "--simplify-merges", "--topo-order", "--", "file")
    plain("I E C B A", "--simplify-merges", "--date-order", "--", "file")
    plain("I E B C A", "--simplify-merges", "--author-date-order", "--", "file")
    plain("I B A", "--", "file")
    plain("I B A", "--topo-order", "--", "file")
    plain("I B A", "--date-order", "--", "file")
    plain("I B A", "--author-date-order", "--", "file")
    # --first-parent makes a merge show its diff with the first parent, so here H counts.
    check("H", "--first-parent", "--", "another-file", search="H")
    check("H", "--first-parent", "--topo-order", "--", "another-file", search="H")
    check("L K I H G B A", "--first-parent", "L", search="L K I H G B A")
    plain("F E D C", "--exclude-first-parent-only", "F", "^L")
    plain("", "F", "^L")
    plain("L K I H G J", "L", "^F")
    plain("L K I H G B J", "--exclude-first-parent-only", "L", "^F")
    check("L K I H G B", "--exclude-first-parent-only", "--first-parent", "L", "^F", search="L K I H G B")
    plain("E C B A", "--full-history", "E", "--", "lost")
    # Which side a text came from: git follows only the parent that has the same file.
    for want, args in (("I B", ["-SHello", "--", "file"]), ("I C B", ["-SHello", "--full-history", "--", "file"]), ("I C B", ["-SHello"]),
                       ("I B", ["-SHello", "--first-parent"]), ("C B", ["-Ssecond", "--full-history", "-m", "--", "lost"])):
        if "-m" not in args:
            case("t6012 history of a text: " + " ".join(args), r, "--format=%D", "--decorate-refs=refs/tags/*", *args, lines=["tag: " + c for c in want.split()])


# -- t6012's second history: --show-pulls -------------------------------------------------------------------------

def setup_pulls(g):
    r = "t6012-pulls"
    g.init(r, "topic")

    def change(name, file, data):
        g.write(r, file, data)
        g(r, "add", "-A")
        g.test_commit(r, name)
    change("I", "file", "base\n")
    change("A", "file", "A\n")
    g(r, "switch", "-q", "-c", "branchB", "I")
    change("B", "file", "B\n")
    g(r, "switch", "-q", "topic")
    g(r, "merge", "-q", "-m", "M", "B", ok=False)
    g.write(r, "file", "A\nB\n")
    g(r, "add", "file")
    g(r, "commit", "-q", "-m", "M")
    g(r, "tag", "M")
    change("C", "other", "C\n")
    g(r, "switch", "-q", "-c", "branchX", "I")
    change("X", "file", "X\n")
    g(r, "switch", "-q", "-c", "branchR", "M")
    g(r, "merge", "-q", "-m", "R", "-Xtheirs", "X")
    g(r, "tag", "R")
    g(r, "switch", "-q", "topic")
    g(r, "merge", "-q", "-m", "N", "R")
    g(r, "tag", "N")
    g(r, "switch", "-q", "-c", "branchY", "M")
    change("Y", "y", "Y\n")
    g(r, "switch", "-q", "-c", "branchZ", "C")
    change("Z", "z", "Z\n")
    g(r, "switch", "-q", "topic")
    g(r, "merge", "-q", "-m", "O", "Z")
    g(r, "tag", "O")
    g(r, "merge", "-q", "-m", "P", "Y")
    g(r, "tag", "P")


def cases_pulls():
    r = "t6012-pulls"
    for want, args in (("X I", []), ("N R X I", ["--show-pulls"]), ("P O N R X M B A I", ["--full-history", "--topo-order"]),
                       ("N R X M B A I", ["--simplify-merges", "--topo-order", "--show-pulls"]), ("R X M B A I", ["--simplify-merges", "--topo-order"]),
                       ("N M A I", ["--first-parent"]), ("N M A I", ["--first-parent", "--show-pulls"]), ("P O N R M", ["--topo-order", "--ancestry-path", "A..HEAD"]),
                       ("P O N R M", ["--topo-order", "--show-pulls", "--ancestry-path", "A..HEAD"]), ("P O N R M", ["--topo-order", "--full-history", "--ancestry-path", "A..HEAD"]),
                       ("R M", ["--topo-order", "--simplify-merges", "--ancestry-path", "A..HEAD"]),
                       ("N R M", ["--topo-order", "--simplify-merges", "--show-pulls", "--ancestry-path", "A..HEAD"])):
        name = "t6012 log %s -- file, second history" % " ".join(args)
        case(name, r, "--format=%s", "--parents", *args, "--", "file", lines=want.split())
        shown = [c for c in want.split() if c not in "MNOPR" or "--first-parent" in args]
        case(name + " (with a search)", r, "--format=%s", "-G.", *args, "--", "file", lines=shown)


# -- t6019-rev-list-ancestry-path.sh ------------------------------------------------------------------------------

def setup_6019(g):
    r = "t6019"
    g.init(r)

    def merge(what, name):
        g.test_tick()
        g(r, "merge", "-q", "-s", "ours", "-m", name, what)
        g(r, "tag", name)
    for name in "ABCDEF":
        g.test_commit(r, name)
    g(r, "reset", "-q", "--hard", "C")
    g.test_commit(r, "G")
    merge("E", "H")
    g.test_commit(r, "I")
    merge("F", "J")
    g(r, "reset", "-q", "--hard", "A")
    g.test_commit(r, "K")
    merge("J", "L")
    g.test_commit(r, "M")
    c = "t6019-criss-cross"
    g.init(c)
    g.test_commit(c, "A")
    for branch, name in (("xb", "B"), ("xc", "C")):
        g(c, "checkout", "-q", "-b", branch, "main")
        g.test_commit(c, name)
    for branch, start, other in (("xbc", "xb", "xc"), ("xcb", "xc", "xb")):
        g(c, "checkout", "-q", "-b", branch, start, "--")
        g(c, "merge", "-q", "-m", "merge", other)
    g(c, "checkout", "-q", "main")


def cases_6019():
    for args, want in (("D..M", "E F G H I J K L M"), ("--ancestry-path D..M", "E F H I J L M"), ("--ancestry-path=F D..M", "E F J L M"),
                       ("--ancestry-path=G D..M", "G H I J L M"), ("--ancestry-path=H D..M", "E G H I J L M"), ("--ancestry-path=K D..M", "K L M"),
                       ("--ancestry-path=F --ancestry-path=K D..M", "E F J K L M"), ("D..M -- M.t", "M"), ("--ancestry-path D..M -- M.t", "M"),
                       ("F...I", "F G H I"), ("--ancestry-path F...I", "F H I"), ("G..M -- G.t", ""), ("--ancestry-path G..M -- G.t", "L"),
                       ("--ancestry-path --simplify-merges G^..M -- G.t", "G L")):
        case("t6019 log " + args, "t6019", "--format=%s", *args.split(), lines=want.split(), order=False)
        # Every ordinary commit adds one line; the merges (H, J, L) show no diff.
        case("t6019 log %s (with a search)" % args, "t6019", "--format=%s", "-G[A-Z]", *args.split(), lines=[c for c in want.split() if c not in "HJL"], order=False)
    case("t6019 criss-cross: --ancestry-path cb..bc", "t6019-criss-cross", "-G.", "--ancestry-path", "xcb..xbc", out="")
    case("t6019 criss-cross: --ancestry-path --all ^cb", "t6019-criss-cross", "-G.", "--ancestry-path", "--all", "^xcb", out="")


# -- t4001-diff-rename.sh and t4070-diff-pairs.sh: what the rename engine decides, seen through log -S --------------

def numbered(a, b, word="Line %d\n"):
    return "".join(word % i for i in range(a, b))


PATH0 = numbered(1, 11) + "line 11\n" + numbered(12, 16)


def setup_4001(g):
    r = "t4001"
    g.init(r)
    g.write(r, "path0", PATH0)
    g.commit(r, "path0")
    os.unlink(g.path(r, "path0"))
    g.write(r, "path1", PATH0.replace("line", "Line"))
    g.commit(r, "edited rename")
    g.write(r, "another-path", PATH0.replace("line", "Line"))
    g.commit(r, "1")
    g(r, "rm", "-q", "path1")
    os.mkdir(g.path(r, "subdir"))
    g(r, "mv", "another-path", "subdir/path1")
    g.commit(r, "same basename")
    r = "t4001-same"
    g.init(r)
    for d in "AB":
        g.write(r, "dir/%s/file" % d, PATH0)
    g.commit(r, "2")
    g(r, "mv", "dir", "other-dir")
    g.commit(r, "moved")
    r = "t4001-many"
    g.init(r)
    g.write(r, "path1", PATH0)
    for i in range(100):
        g.write(r, "path%02d" % i, "%02d\n" % i)
    g.commit(r, "hundred")
    g.write(r, "new-path", PATH0 + "new\n")
    g.write(r, "path1", PATH0 + "old\n")
    g.commit(r, "copied")
    r = "t4001-print"
    g.init(r)
    g.write(r, "a/b/c", "content\n")
    g.write(r, "n", "needle\n")
    g.commit(r, "create a/b/c")
    was = "a/b/c"
    for to in ("c/b/a", "c/d/e", "d/e", "d/f/e", "d/f/f/e"):
        os.makedirs(os.path.dirname(g.path(r, to)), exist_ok=True)
        g(r, "mv", was, to)
        g.write(r, "n", "needle\n", True)
        g.commit(r, "%s -> %s" % (was, to))
        was = to
    r = "t4001-misc"
    g.init(r)
    g.write(r, "myfile", "line1\nline2\nline3\n")
    g.commit(r, "x1")
    g(r, "rm", "-q", "myfile")
    g.write(r, "myotherfile", "line1\nline2\nline4\n")
    g.commit(r, "x2")
    g.write(r, "subdir/file.txt", numbered(1, 11, "LINE%d\n"))
    g.commit(r, "base txt")
    g(r, "rm", "-q", "subdir/file.txt")
    g.write(r, "file.txt", numbered(1, 9, "LINE%d\n"))
    g.write(r, "file.md", numbered(1, 10, "LINE%d\n"))
    g.commit(r, "rename")
    tail = "0\n1\n2\n3\n4\n5\n6\n7\n8\n9\ngit ignores final up to 63 characters if not newline terminated"
    g.write(r, "no-final-lf", "a\n" + tail)
    g.commit(r, "original version of file with no final newline")
    g(r, "mv", "no-final-lf", "still-absent-final-lf")
    g.write(r, "still-absent-final-lf", "b\n" + tail)
    g.commit(r, "rename no-final-lf -> still-absent-final-lf")
    r = "t4070"
    g.init(r)
    for name, data in (("deleted", "to-be-gone\n"), ("modified", "original\n"), ("symlink", "now-a-file\n"), ("two-hundred", numbered(1, 201, "%d\n")),
                       ("five-hundred", numbered(201, 501, "%d\n"))):
        g.write(r, name, data)
    g.commit(r, "base")
    g.write(r, "added", "now-here\n")
    g.write(r, "modified", "new\n")
    os.unlink(g.path(r, "deleted"))
    g.write(r, "subdir/file", "content\n")
    os.rename(g.path(r, "two-hundred"), g.path(r, "renamed"))
    g.write(r, "copied", numbered(201, 501, "%d\n").replace("300", "modified"))
    os.unlink(g.path(r, "symlink"))
    os.symlink("dest", g.path(r, "symlink"))
    g(r, "add", "-A")
    g(r, "update-index", "--add", "--cacheinfo", "160000,%s,sub" % ("1234567890" * 4))
    g.test_tick()
    g(r, "commit", "-q", "-m", "new")


def cases_4001():
    def names(test, repo, args, *want):
        """want: (subject, name-status lines...) for each commit."""
        out = "\n".join("\n".join([w[0]] + ([""] + list(w[1:]) if len(w) > 1 else [])) for w in want)
        case(test, repo, "--format=%s", "--name-status", *args, out=out + "\n" if want else "")
    r = "t4001"
    t = "t4001 renamed and edited the file: "
    names(t + "-M", r, ["-M", "-Sline 11", "-2", "HEAD~2"], ("edited rename", "R092\tpath0\tpath1"), ("path0", "A\tpath0"))
    names(t + "a line that stays", r, ["-M", "-SLine 3", "HEAD~2"], ("path0", "A\tpath0"))
    names(t + "diff.renames=true is the default", r, ["-SLine 3", "HEAD~2"], ("path0", "A\tpath0"))
    names(t + "diff.renames=false", r, ["--no-renames", "-SLine 3", "HEAD~2"], ("edited rename", "D\tpath0", "A\tpath1"), ("path0", "A\tpath0"))
    names("t4001 favour same basenames over different ones", r, ["-SLine 3", "-1"], ("same basename", "D\tanother-path"))
    names("t4001 favour same basenames over different ones, --pickaxe-all", r, ["-SLine 3", "-1", "--pickaxe-all"],
          ("same basename", "D\tanother-path", "R100\tpath1\tsubdir/path1"))
    names("t4001 two files with same basename and same content", "t4001-same", ["-SLine 3"], ("2", "A\tdir/A/file", "A\tdir/B/file"))
    names("t4001 two files with same basename and same content, --no-renames", "t4001-same", ["-SLine 3", "--no-renames", "-1"],
          ("moved", "D\tdir/A/file", "D\tdir/B/file", "A\tother-dir/A/file", "A\tother-dir/B/file"))
    many = ["-l", "4", "-C", "-C", "-1"]
    names("t4001 many rename source candidates", "t4001-many", many + ["-Sold"], ("copied", "M\tpath1"))
    names("t4001 many rename source candidates, --pickaxe-all", "t4001-many", many + ["-Snew", "--pickaxe-all"], ("copied", "C096\tpath1\tnew-path", "M\tpath1"))
    names("t4001 many rename source candidates, no copies", "t4001-many", ["-1", "-SLine 3"], ("copied", "A\tnew-path"))
    names("t4001 many rename source candidates, copies", "t4001-many", ["-1", "-C", "-SLine 3"], ("hundred", "A\tpath1"))
    for i, shown in enumerate(("d/f/{ => f}/e", "d/{ => f}/e", "{c/d => d}/e", "c/{b/a => d/e}", "a/b/c => c/b/a")):
        case("t4001 rename pretty print: " + shown, "t4001-print", "-Sneedle", "--pickaxe-all", "--format=", "--summary", "-1", "HEAD~%d" % i,
             out=" rename %s (100%%)\n" % shown)
    names("t4001 -l0 defaults to a big rename limit, not zero", "t4001-misc", ["-M", "-l0", "-Sline4"], ("x2", "R066\tmyfile\tmyotherfile"))
    names("t4001 -l0 defaults to a big rename limit, not zero: a line that stays", "t4001-misc", ["-M", "-l0", "-Sline1"], ("x1", "A\tmyfile"))
    names("t4001 basename similarity vs best similarity", "t4001-misc", ["-SLINE9", "HEAD~2", "-1"], ("rename", "A\tfile.md", "R078\tsubdir/file.txt\tfile.txt"))
    names("t4001 basename similarity vs best similarity: a line that stays", "t4001-misc", ["-SLINE5", "HEAD~2", "-1"], ("rename", "A\tfile.md"))
    names("t4001 last line matters too", "t4001-misc", ["-S63 characters"], ("original version of file with no final newline", "A\tno-final-lf"))
    r, t = "t4070", "t4070 one of each kind of change: "
    found = ["-C", "-C", "-1"]
    for text, line in (("now-here", "A\tadded"), ("to-be-gone", "D\tdeleted"), ("original", "M\tmodified"), ("now-a-file", "T\tsymlink"), ("dest", "T\tsymlink"),
                       ("300", "C099\tfive-hundred\tcopied"), ("Subproject commit 1234567890", "A\tsub"), ("content", "A\tsubdir/file")):
        names(t + "-S" + text, r, found + ["-S" + text], ("new", line))
    names(t + "a line of the renamed and the copied file", r, ["-C", "-C", "-S\n150\n"], ("base", "A\ttwo-hundred"))
    names(t + "a line of the copied file, renames only", r, ["-S\n400\n"], ("new", "A\tcopied"), ("base", "A\tfive-hundred"))
    names(t + "--pickaxe-all", r, found + ["-Snow-here", "--pickaxe-all"],
          ("new", "A\tadded", "C099\tfive-hundred\tcopied", "D\tdeleted", "M\tmodified", "R100\ttwo-hundred\trenamed", "A\tsub", "A\tsubdir/file", "T\tsymlink"))


SETUPS = [setup_4209, setup_4030, setup_4013, setup_4202, setup_6012, setup_pulls, setup_6019, setup_4001]
for add in (cases_4209, cases_4030, cases_4013, cases_4202, cases_6012, cases_pulls, cases_6019, cases_4001):
    add()

NOT_COVERED = [
    ("t4013 whatchanged -SF main, and with -p", "not `git log`: another command"),
    ("t4202 --graph, colours, gpg signatures, --no-walk, decoration", "no search in them; `suite` runs them, `fuzz` has the options"),
    ("t4001 git status, git diff --cached", "no history in them; the same renames are made as commits"),
    ("t4070 diff-pairs", "another command; its repository is used"),
    ("t6019 -- G.t with -s ours merges", "covered; the merge itself (L) shows no diff, so it drops out with a search"),
]


def matches(c, r, want_out):
    if c.code is None and r.code in (0, None) or c.code is not None and r.code != c.code:
        return "exit status %s, expected %s" % (r.code, c.code if c.code is not None else "a failure")
    if want_out is not None:
        a, b = r.out, want_out
        if not c.order:
            a, b = b"".join(sorted(a.splitlines(True))), b"".join(sorted(b.splitlines(True)))
        if a != b:
            return "printed %r, expected %r" % (a[:300], b[:300])
    if c.err and not re.search(c.err.encode(), r.err, re.S):
        return "stderr %r does not match %s" % (r.err[:300], c.err)
    return None


def cases(o):
    scratch = new_scratch()
    counts = {"passed": 0, "handed": 0, "FAILED": 0, "git disagrees": 0}
    try:
        g = Shelf(scratch, o.git)
        for s in SETUPS:
            s(g)
        g.when = None
        env = base_env(o.git, {"LC_ALL": "C", "PICKAXE_NO_GIT": "1", "PICKAXE_CACHE_DIR": os.path.join(scratch, "cache")})
        reasons = {}
        for c in CASES:
            cwd = g.path(c.repo)
            want = c.out.encode("latin-1") if c.out is not None else None
            if c.like is not None:
                want = run([o.git, "log"] + c.like, env, cwd).out
            wrong = matches(c, run([o.git, "log"] + c.args, env, cwd), want)
            if wrong:
                counts["git disagrees"] += 1
                print("GIT DISAGREES %s\n  git log %s\n  %s" % (c.test, quote_all(c.args), wrong))
                continue
            for index in (False, True):
                e = env if index else dict(env, PICKAXE_NO_INDEX="1")
                r = run(o.program + ["log"] + c.args, e, cwd)
                if r.handed is not None and not r.out:
                    counts["handed"] += 1
                    reasons[r.handed] = reasons.get(r.handed, 0) + 1
                    if o.verbose:
                        print("handed  %s: %s" % (c.test, r.handed))
                    continue
                wrong = matches(c, r, want)
                counts["FAILED" if wrong else "passed"] += 1
                if wrong:
                    print("FAILED %s (index %s)\n  cd %s && pickaxe log %s\n  %s" % (c.test, "on" if index else "off", c.repo, quote_all(c.args), wrong))
                elif o.verbose:
                    print("ok      %s" % c.test)
        print("upstream: %d cases, each with and without the index: %s" % (len(CASES), ", ".join("%s %d" % kv for kv in counts.items())))
        for why, n in sorted(reasons.items(), key=lambda kv: -kv[1]):
            print("  %5d handed to git: %s" % (n, why))
        return 1 if counts["FAILED"] or counts["git disagrees"] else 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


WRAPPER = """#!/bin/bash
# `git` for the test scripts: `git [-C DIR] log ...` goes to the program, everything else to git.
where=()
if [ "$1" = -C ] && [ $# -gt 2 ]; then where=(-C "$2"); rest=("${@:3}"); else rest=("$@"); fi
if [ "${rest[0]}" = log ]; then
	err=$(mktemp @LOG@/err.XXXXXX)
	# Only keeps git from finding a repository around the test folder, and there is none.
	env -u GIT_CEILING_DIRECTORIES PATH=@GITDIR@:"$PATH" PICKAXE_NO_GIT=1 PICKAXE_CACHE_DIR=@LOG@/cache @PROGRAM@ "${where[@]}" "${rest[@]}" 2>"$err"
	code=$?
	if [ $code = 125 ] && why=$(grep -am1 '^pickaxe: handed to git: ' "$err"); then
		rm -f "$err"
		echo "$why" >>@LOG@/handed
		exec @GIT@ "$@"
	fi
	echo "$*" >>@LOG@/native
	cat "$err" >&2
	rm -f "$err"
	exit $code
fi
exec @GIT@ "$@"
"""


# `git` for the test scripts, and it is git. But whenever a script runs `git log`, both programs get the same command first with
# a pickaxe added, in the same repository at the same moment: what the scripts set up is worth more than what they ask.
SHADOW = """#!/bin/bash
n=0; at=
for a in "$@"; do
	n=$((n + 1))
	case "$a" in log) at=$n; more=; break;; show) at=$n; more="--cc -1"; break;; diff-tree) at=$n; more="--format=%s -1"; break;; diff) case " $* " in *" -c "*|*" --cc "*) at=$n; more="--format=%s -1";; esac; break;; -C|-c) skip=1;; -*) ;; *) [ -n "$skip" ] && skip= || break;; esac
done
if [ -n "$at" ] && [[ " $* " != *" --stdin "* ]] && [ -z "$PICKAXE_SHADOW" ]; then
	export PICKAXE_SHADOW=1
	before=("${@:1:$((at - 1))}"); after=()
	# Two things that change nothing here, or only the length of ids, and that the program leaves to git.
	for a in "${@:$((at + 1))}"; do [ "$a" = --root ] || after+=("$a"); done
	ellipsis=$GIT_PRINT_SHA1_ELLIPSIS; unset GIT_PRINT_SHA1_ELLIPSIS
	# t4013 switches off what the program has no other way to do.
	[ -z "$GIT_CONFIG_COUNT" ] && roots=1 && export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=log.showRoot GIT_CONFIG_VALUE_0=true
	for ask in "-G." "-Se" "-G. --pickaxe-all" "-Sthree"; do
		ask="$ask $more"
		for way in "" "PICKAXE_NO_INDEX=1" "PICKAXE_WAY=index" "PICKAXE_WAY=direct"; do
			dir=$(mktemp -d @LOG@/case.XXXXXX)
			if [ -z "$way" ]; then
				@GIT@ "${before[@]}" log $ask "${after[@]}" >"$dir/../git.out" 2>"$dir/../git.err" </dev/null
				echo $? >>"$dir/../git.err"
			fi
			env -u GIT_CEILING_DIRECTORIES -u GIT_TRACE -u GIT_TRACE2_EVENT -u GIT_TRACE2_PERF PATH=@GITDIR@:"$PATH" PICKAXE_NO_GIT=1 PICKAXE_CACHE_DIR=@LOG@/cache $way \\
				@PROGRAM@ "${before[@]}" log $ask "${after[@]}" >"$dir/out" 2>"$dir/err" </dev/null
			echo $? >>"$dir/err"
			if [ "$(tail -n 1 "$dir/err")" = 125 ] && grep -aq '^pickaxe: handed to git: ' "$dir/err"; then
				grep -am1 '^pickaxe: handed to git: ' "$dir/err" >>@LOG@/handed
				rm -rf "$dir"
				break
			fi
			echo "log $ask ${after[*]}" >>@LOG@/native
			# A multi-pack-index is not read here, so a broken one is not noticed.
			if cmp -s "$dir/out" @LOG@/git.out && cmp -s "$dir/err" @LOG@/git.err || grep -aq '^fatal: multi-pack-index ' @LOG@/git.err; then
				rm -rf "$dir"
			else
				cp @LOG@/git.out @LOG@/git.err "$dir"
				{ pwd; echo "$way"; printf '%q ' "${before[@]}" log $ask "${after[@]}"; echo; } >"$dir/what"
				cp -a . "$dir/repo"
			fi
		done
	done
	unset PICKAXE_SHADOW
	[ -n "$roots" ] && unset GIT_CONFIG_COUNT GIT_CONFIG_KEY_0 GIT_CONFIG_VALUE_0
	[ -n "$ellipsis" ] && export GIT_PRINT_SHA1_ELLIPSIS=$ellipsis
fi
exec @GIT@ "$@"
"""


def suite(o):
    """Runs the original scripts against an installed git that is our wrapper, and again against git alone to know what fails anyway."""
    scratch = new_scratch()
    bad = 0
    try:
        t = os.path.join(os.path.abspath(o.git_src or sys.exit("suite needs --git-src, a built source tree of git")), "t")
        bins = os.path.join(scratch, "bin")
        os.mkdir(bins)
        log = os.path.join(scratch, "log")
        os.mkdir(log)
        text = SHADOW if o.shadow else WRAPPER
        for k, v in (("@LOG@", log), ("@GITDIR@", shlex.quote(os.path.dirname(o.git))), ("@GIT@", shlex.quote(o.git)), ("@PROGRAM@", shlex.join(o.program))):
            text = text.replace(k, v)
        with open(os.path.join(bins, "git"), "w") as f:
            f.write(text)
        os.chmod(os.path.join(bins, "git"), 0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE_"))}
        for script in o.scripts.split(",") if o.scripts else SCRIPTS:
            if not os.path.exists(os.path.join(t, script)):
                print("%-42s not in this version of git" % script)
                continue
            failed = {}
            for who, installed in (("git", os.path.dirname(o.git)), ("program", bins)):
                out = os.path.join(scratch, who)
                os.makedirs(out, exist_ok=True)
                for name in ("handed", "native"):
                    open(os.path.join(log, name), "w").close()
                p = subprocess.run(["sh", "./" + script, "--root=" + out], cwd=t, stdin=subprocess.DEVNULL, capture_output=True, timeout=o.timeout,
                                   env=dict(env, GIT_TEST_INSTALLED=installed, TEST_OUTPUT_DIRECTORY=out, GIT_TEST_CMP="cmp -s"))
                lines = p.stdout.decode("latin-1").splitlines()
                failed[who] = {x.split(" - ", 1)[1] for x in lines if x.startswith("not ok") and "# TODO" not in x and " - " in x}
                ran = sum(x.startswith("ok ") for x in lines)
                if not lines or not lines[-1].startswith("1.."):
                    failed[who].add("the script did not finish: " + (lines[-1] if lines else p.stderr.decode("latin-1")[-200:]))
            ours = failed["program"] - failed["git"]
            count = [sum(1 for _ in open(os.path.join(log, n), "rb")) for n in ("native", "handed")]
            print("%-42s %4d ok, %d failed because of the program%s; `git log` runs: %d native, %d handed to git" % (
                script, ran, len(ours), ", %d with git too" % len(failed["git"]) if failed["git"] else "", *count), flush=True)
            for name in sorted(ours):
                print("    FAILED " + name)
            bad += len(ours)
            for case in sorted(x for x in os.listdir(log) if x.startswith("case.") and os.path.exists(os.path.join(log, x, "what"))):
                bad += 1
                where = os.path.join(o.save or scratch, script + "-" + case[5:])
                print("    DIFFERS " + where + ": " + open(os.path.join(log, case, "what"), encoding="latin-1").read().split("\n")[2])
                if o.save:
                    os.makedirs(o.save, exist_ok=True)
                    shutil.move(os.path.join(log, case), where)
                else:
                    shutil.rmtree(os.path.join(log, case), ignore_errors=True)
            if o.verbose:
                seen = {}
                for x in open(os.path.join(log, "handed"), encoding="latin-1"):
                    seen[x] = seen.get(x, 0) + 1
                for x, n in sorted(seen.items(), key=lambda kv: -kv[1])[:12]:
                    print("    %4d %s" % (n, x.strip()))
        return 1 if bad else 0
    finally:
        subprocess.run(["chmod", "-R", "u+w", scratch], stderr=subprocess.DEVNULL)
        shutil.rmtree(scratch, ignore_errors=True)


def table():
    seen = {}
    for c in CASES:
        seen[c.test] = seen.get(c.test, 0) + 1
    print("| Upstream test | Cases |\n|---|---|")
    for test, n in seen.items():
        print("| %s | %d |" % (test.replace("|", "\\|"), n))
    print("\n| Not ported | Why |\n|---|---|")
    for test, why in NOT_COVERED:
        print("| %s | %s |" % (test, why))
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=("cases", "suite", "table"))
    p.add_argument("--program")
    p.add_argument("--git", default="git")
    p.add_argument("--git-src")
    p.add_argument("--scripts", help="comma separated, instead of the usual list")
    p.add_argument("--shadow", action="store_true", help="suite: the scripts run with git, and each `git log` of theirs is asked of both programs with -G and -S; so is each `git show`, `git diff-tree` and `git diff --cc`, as a log of one commit")
    p.add_argument("--save", help="with --shadow: a folder for what differs, with a copy of the repository")
    p.add_argument("--timeout", type=float, default=600)
    p.add_argument("-v", "--verbose", action="store_true")
    o = p.parse_args()
    if o.mode == "table":
        return table()
    o.git = find_git(o.git)
    o.program = shlex.split(o.program or sys.exit("which --program?"))
    o.program[0] = os.path.abspath(o.program[0]) if os.path.exists(o.program[0]) else shutil.which(o.program[0]) or sys.exit("no such program: " + o.program[0])
    return cases(o) if o.mode == "cases" else suite(o)


if __name__ == "__main__":
    sys.exit(main())
