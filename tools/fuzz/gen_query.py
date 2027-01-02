#!/usr/bin/env python3
"""Random `git log` command lines for a repository, weighted towards what people type.

Run by hand: gen_query.py SEED [COUNT] [--git GIT] prints queries for repository SEED.
"""
import random
import re
import sys

import ages
import bodies
import orders
import pager
import prints
import reflogs
from common import pick, quote_all


class Query:
    """args: what follows `log`. cwd: below the working tree. flag_c: give the directory with -C, not by going there."""
    __slots__ = ("args", "cwd", "flag_c", "say_log", "env")

    def __init__(self, args, cwd=b"", flag_c=False, say_log=True, env=None):
        """env: variables for this question alone."""
        self.args, self.cwd, self.flag_c, self.say_log, self.env = args, cwd, flag_c, say_log, env or {}

    def __str__(self):
        return ("cd %s; " % quote_all([self.cwd]) if self.cwd else "") + "".join("%s=%s " % (k, quote_all([v])) for k, v in self.env.items()) + "log " + quote_all(self.args)


ABSENT = [b"no such text", b"zzzqqq", b"foo  bar  baz  quux", b"Foo bar foobar aaaaaaaa", b"\xc3\xbf\xc3\xbf"]
REGEXES = [b"foo.*bar", b"^int", b";$", b"\\bfoo\\b", b"\\<foo\\>", b"[a-z]+\\(", b"foo|bar", b"(foo|bar)+", b"fo{1,2}", b"^[[:space:]]*foo",
           b"\\w+", b"\\.", b"x*", b"^$", b".", b"(a)(b)?", b"(a)\\1", b"[^a-z ]", b"\\s", b"a\\|b", b"foo[_(]bar", b"^.{3}$", b"a{2}",
           b"TODO|FIXME", b"return +[0-9]+", b"[A-Z]{3,}", b"^\\+", b"^[+-]", b"\\r$", b"foo$", b"^foo$", b"[[:upper:]]oo", b"(^| )x( |$)",
           b"a+b", b"(ab)+", b"[]a]", b"[^]a]", b"\xc3\xbc", b"M.ller", b"M..ller", b"[\xc3\xbc]", b"\\W", b"\\S+", b"\\B", b"a**", b"(|a)", b"()",
           b"a|", b"[a-]", b"\\n", b"foo\nbar", b"^", b"$", b"(foo", b"[a", b"*a", b"a{2,1}", b"\\", b"a{", b"+", b")", b"[[:nope:]]", b"[z-a]", b"\\("]
BAD_REGEX = {b"(foo", b"[a", b"\\", b"a{2,1}", b"[[:nope:]]", b"[z-a]", b"\\("}

FORMATS = [  # field strings people put after --format
    (14, b"%h %s"), (6, b"%H"), (6, b"%h %ad %s"), (5, b"%h %an %s"), (4, b"%h|%an|%ad|%s"), (4, b"%H %s"), (3, b"%s"), (3, b"%h %as %s"),
    (3, b"%h %ci %s"), (3, b"%h %cs %an: %s"), (3, b"%H%n%an <%ae>%n%ad%n%n%b"), (2, b"%h %cd %s"), (2, b"%h %ai"), (2, b"%h%d %s"),
    (2, b"%h %D"), (2, b"%h %cI %aI"), (2, b"%H%x09%at%x09%s"), (2, b"%B"), (2, b"%b"), (2, b"%an"), (1, b"%h %ar %s"), (1, b"%h %cr")]
FIELDS = [b"%h", b"%H", b"%s", b"%ad", b"%an", b"%n", b"%b", b"%ci", b"%as", b"%cs", b"%cd", b"%ai", b"%D", b"%d", b"%cI", b"%aI", b"%at", b"%ct",
          b"%ae", b"%ce", b"%cn", b"%B", b"%P", b"%p", b"%T", b"%t", b"%x09", b"%x00", b"%%", b"%f", b"%e", b"%N", b"%aD", b"%cD", b"%ar", b"%cr",
          b"%ah", b"%ch", b"%al", b"%aN", b"%aE", b"%cl", b"%G?", b"%m", b"%w(20,1,2)", b"%<(10)", b"%<(8,trunc)", b"%>(12)", b"%C(red)", b"%Cred",
          b"%Creset", b"%C(auto)", b"%+b", b"%-b", b"% s", b"%(trailers)", b"%(trailers:key=Signed-off-by)", b"%(describe)", b"%(decorate)", b"%S", b"%gd", b"%gD", b"%gs", b"%gn", b"%gE",
          b"%", b"%q", b"%x4", b"%xzz", b"text", b" ", b" | ", b"\t", b"\xc3\xbc"]
DATES = [(8, b"short"), (4, b"iso"), (2, b"iso8601"), (2, b"iso-strict"), (2, b"rfc"), (1, b"rfc2822"), (2, b"relative"), (2, b"local"), (1, b"raw"),
         (2, b"unix"), (1, b"human"), (2, b"default"), (3, b"format:%Y-%m-%d"), (1, b"format:%s %z %Z %a %b"), (1, b"format-local:%H:%M"),
         (1, b"iso-local"), (1, b"short-local"), (0.5, b"raw-local"), (0.5, b"format:"), (0.3, b"auto:iso"), (0.4, b"nonsense")]

SPECIAL = re.compile(rb"([*?\[\]\\])")


class Maker:
    version = 2098    # of the git that is asked
    named = 0.05      # how often there are names with dates and messages, --no-walk, --reflog, --max-parents and the like
    ordered = 0.12    # how often the commits come in another order, with other parents or beside a graph

    def __init__(self, rng, repo, few_hits=False, much=False):
        self.rng, self.repo = rng, repo
        self.much = much            # nearly every question prints something of the files
        self.few_hits = few_hits    # nearly every question wants only so many hits
        self.saves = "saves" in repo.features
        self.limited = False

    # -- what to search for -------------------------------------------------------------------------------------

    def text(self):
        rng, repo = self.rng, self.repo
        words = repo.words or [b"foo"]
        kind = pick(rng, [(45, "word"), (12, "part"), (14, "span"), (4, "lines"), (6, "char"), (4, "repeat"), (6, "absent"), (3, "odd"),
                          (3, "meta"), (3, "two"), (1, "long"), (30 if repo.cuts else 0, "cut")])
        s = b""
        if kind == "word":
            s = rng.choice(words)
        elif kind == "part":
            w = rng.choice(words)
            a = rng.randrange(len(w) + 1)
            s = w[a:a + rng.randint(1, 4)]
        elif kind in ("span", "lines", "long") and repo.lines:
            line = rng.choice(repo.lines)
            if kind == "span":
                line = rng.choice(line.split(b"\n"))
                a = rng.randrange(len(line) + 1)
                s = line[a:a + (rng.randint(2, 12) if rng.random() < 0.7 else rng.randint(12, 80))]
            else:
                s = line if kind == "long" else line[:rng.randint(2, 30)]
        elif kind == "cut":
            s = rng.choice(repo.cuts)
        elif kind == "char":
            s = rng.choice([b"a", b"x", b" ", b"\n", b"\t", b";", b"0", b"F", b"\xc3", b"\r"])
        elif kind == "repeat":
            s = rng.choice([b"aa", b"aaa", b"abab", b"aba", b"  ", b"\n\n", b"--"])
        elif kind == "absent":
            s = rng.choice(ABSENT)
        elif kind == "odd":
            s = rng.choice([b"M\xc3\xbcller", b"m\xc3\x9cller", b"M\xfcller", b"\xe6\x97\xa5", b"\xff", b"stra\xc3\x9fe", b"\x1b", b"\xef\xbf\xbd", b"\xe2\x84\xaa"])
        elif kind == "meta":
            s = rng.choice([b"a.b", b"foo(bar)", b"[a]", b"$x", b"i++", b"\\n", b"*", b".", b"^", b"\\", b"foo|bar", b"-", b"--", b"-S", b"a\\.b"])
        else:
            s = rng.choice(words) + rng.choice([b" ", b"\n", b"", b"  "]) + rng.choice(words)
        s = s.replace(b"\0", b"")[:200]
        if rng.random() < 0.08:
            s = s.swapcase()
        if "attributes" in repo.features and rng.random() < 0.3:
            s = s.upper()   # what the program that converts files makes of them: often it is nowhere else
        return s or b"foo"

    def regex(self, strict=False):
        rng = self.rng
        r = rng.random()
        if r < 0.35:
            return self.text()
        if r < 0.45:
            return re.sub(rb"([.*+?()\[\]{}|^$\\])", rb"\\\1", self.text())
        if r < 0.55:
            w = self.repo.words or [b"foo"]
            esc = lambda x: re.sub(rb"([.*+?()\[\]{}|^$\\])", rb"\\\1", x)
            a, b = esc(rng.choice(w)), esc(rng.choice(w))
            return rng.choice([a + b".*" + b, a + b"|" + b, b"^\\s*" + a, a + b"[^ ]", a + b"( |$)", b"(" + a + b")+", a + b"?" + b, b"\\b" + a])
        while True:
            x = rng.choice(REGEXES)
            if x not in BAD_REGEX or rng.random() < 0.15:
                return x

    def needle(self):
        rng = self.rng
        kind = pick(rng, [(60, "S"), (75 if self.few_hits else 28, "G"), (9, "regex"), (1.2, "none"), (0.6, "both"), (0.6, "twice"), (0.3, "empty"), (0.3, "object")])

        def opt(letter, value):
            return [b"-" + letter, value] if rng.random() < 0.15 else [b"-" + letter + value]
        if kind == "S":
            return opt(b"S", self.text())
        if kind == "G":
            return opt(b"G", self.regex())
        if kind == "regex":
            out = [opt(b"S", self.regex()), [b"--pickaxe-regex"]]
            rng.shuffle(out)
            return sum(out, [])
        if kind == "none":
            return []
        if kind == "both":
            return opt(b"S", self.text()) + opt(b"G", self.regex())
        if kind == "twice":
            return opt(b"S", self.text()) + opt(b"S", self.text())
        if kind == "object":
            return [b"--find-object=" + rng.choice(self.repo.others or [b"HEAD"])]
        return [rng.choice([b"-S", b"-G"]), b""]

    # -- where to search ----------------------------------------------------------------------------------------

    def rev(self):
        rng, repo = self.rng, self.repo
        k = pick(rng, [(5, "HEAD"), (6, "branch"), (3, "tag"), (4, "tilde"), (4, "abbrev"), (2, "full"), (1, "remote"), (5 if self.saves else 1, "ref"), (1, "caret"),
                       (0.5, "peel"), (0.3, "at"), (0.3, "message"), (0.3, "other"), (0.4, "bad"), (3, "far")])
        if k == "branch" and repo.branches:
            b = rng.choice(repo.branches)
            return b if rng.random() < 0.9 else b"refs/heads/" + b
        if k == "tag" and repo.tags:
            return rng.choice(repo.tags)
        if k == "remote" and repo.remotes:
            return rng.choice(repo.remotes)
        if k == "ref" and repo.refs:
            return rng.choice(repo.refs)
        if k == "tilde":
            return rng.choice([b"HEAD", b"main", b"@"]) + b"~%d" % rng.randint(1, max(2, min(30, len(repo.commits) // 6)))
        if k == "far":   # along first and second parents
            n = max(2, len(repo.commits) // 2)
            return rng.choice([b"HEAD", b"main", rng.choice(repo.branches or [b"HEAD"])]) + b"".join(rng.choice([b"~%d" % rng.randint(1, min(n, 200)), b"~%d" % rng.randint(1, 9), b"^2", b"^2~%d" % rng.randint(1, 15), b"^"]) for _ in range(rng.choice([1, 2, 3])))
        if k == "caret":
            return pick(rng, [(8, b"HEAD^"), (2, b"HEAD^2"), (2, b"HEAD^^"), (1, b"main^1~2"), (1, b"HEAD^@"), (1, b"HEAD^!"), (0.5, b"HEAD^-"), (0.3, b"HEAD^3")])
        if k in ("abbrev", "full") and repo.commits:
            c = rng.choice(repo.commits)
            return c if k == "full" else c[:rng.choice([7, 7, 8, 10, 12, 6, 5, 4])]
        if k == "peel":
            return rng.choice((repo.tags or [b"HEAD"]) + [b"main"]) + rng.choice([b"^{commit}", b"^{}", b"^0", b"^{tree}"])
        if k == "at":
            return rng.choice([b"@", b"HEAD@{1}", b"main@{0}", b"@{1}", b"HEAD@{2}^0", b"@{upstream}", b"@{u}", b"@{-1}", b"HEAD@{yesterday}", b"main@{2005-04-08}"])
        if k == "message":
            return rng.choice([b":/Fix", b"HEAD^{/foo}", b":/nothing like this"])
        if k == "other" and repo.others:
            return rng.choice(repo.others)
        if k == "bad":
            return rng.choice([b"nope", b"HEAD~9999", b"deadbeef", b"0" * 40, b"HEAD:", b"HEAD:nope", b"ma in", b"main..nope", b"HEAD^{blob}"])
        return b"HEAD"

    def short_range(self):
        """Real repositories: a stretch of history that git gets through quickly."""
        rng = self.rng
        tip = rng.choice(self.repo.focus or self.repo.commits)
        return tip + b"~%d.." % rng.randint(1, self.repo.window * (10 if self.limited else 1)) + tip

    def revisions(self):
        rng, repo = self.rng, self.repo
        if repo.window and rng.random() < 0.99:
            return [self.short_range()]
        k = pick(rng, [(40, "none"), (70 if self.saves else 18, "all"), (12, "one"), (10, "range"), (6, "sym"), (4, "not"), (3, "several"), (4, "kind"), (15 if self.saves else 3, "glob"),
                       (4, "around"), (2, "exclude"), (1 if not repo.logs else 15, "reflog"), (0.4, "walk"), (0.4, "not_all")])
        r = self.rev
        if k == "all":
            return [b"--all"]
        if k == "one":
            return [r()]
        if k == "range":
            return [pick(rng, [(8, r() + b".." + r()), (1, b".." + r()), (3, r() + b"..")])]
        if k == "sym":
            return [r() + b"..." + r()] + ([rng.choice([b"--left-right", b"--cherry-pick", b"--left-only", b"--right-only", b"--cherry-mark", b"--cherry", b"--boundary", b"--source", b"--format=%m %h", b"--format=%h %S"])] if rng.random() < 0.4 else []) + (rng.choice([[b"^" + r()], [b"--not", r()], [r()], [b"--since=@%d" % rng.randrange(1100000000, 1800000000)], [r() + b".." + r()]]) if rng.random() < 0.3 else [])
        if k == "not":
            return rng.choice([[r(), b"^" + r()], [b"^" + r(), r()], [r(), b"--not", r()], [r(), b"^" + r(), b"^" + r()]])
        if k == "around":
            return [rng.choice([b"", b"", b"", b"^"]) + r() + rng.choice([b"^!", b"^!", b"^@", b"^-", b"^-1", b"^-2"])] + rng.choice([[], [], [r()], [b"--not", r()], [b"--source"], [b"--all", b"--source"]])
        if k == "several":
            return [r() for _ in range(rng.randint(2, 5))]
        if k == "kind":
            return rng.sample([b"--branches", b"--tags", b"--remotes"], rng.choice([1, 1, 2]))
        if k == "glob" and self.saves and rng.random() < 0.8:
            return rng.choice([[b"--glob=refs/snapshots/*"], [b"--glob=refs/snapshots/*", b"--not", b"main"], [b"main", b"--glob=refs/snapshots/s0000*"], [b"--glob=snapshots"]])
        if k == "glob":
            return [rng.choice([b"--glob=refs/heads/*", b"--glob=heads", b"--glob=refs/snapshots/*", b"--branches=feature/*", b"--branches=t*", b"--tags=v*",
                                b"--remotes=origin", b"--glob=nothing*", b"--branches=feature", b"--tags=v[01]*", b"--glob=refs/*/ma?n"])]
        if k == "exclude":
            return [rng.choice([b"--exclude=refs/heads/t*", b"--exclude=refs/snapshots/*", b"--exclude=main", b"--exclude=*HEAD", b"--exclude=origin/*", b"--exclude=refs/remotes/*"]), rng.choice([b"--all", b"--branches", b"--remotes", b"--glob=heads", b"--tags"])]
        if k == "reflog":
            return rng.choice([[b"-g"], [b"--reflog"], [b"-g"] + reflogs.revisions(rng, repo), [a for g in reflogs.more(rng, repo) for a in g] + reflogs.revisions(rng, repo)])
        if k == "walk":
            return [rng.choice([b"--no-walk", b"--no-walk=unsorted"]), r(), r()]
        if k == "not_all":
            return [r(), b"--not", b"--branches=t*"]
        return []

    def names(self, rng):
        """Names and limits that few people know of."""
        repo = self.repo
        word = (rng.choice([w for w in repo.words if w.isalnum()] or [b"foo"]) if rng.random() < 0.5 else rng.choice([b"Fix", b"Add", b"a", b"the", b"Merge", b"foo.*bar", b"^[A-M]", b"[0-9]", b"(x|y)", b"\\.$", b"!-Fix", b"!-a", b"\xc3"]))
        when = rng.choice([b"yesterday", b"now", b"%d" % rng.randrange(1100000000, 1800000000), b"2005-04-08", b"1.week.ago", b"3 years ago"])
        ref = rng.choice([b"", b"HEAD", b"main", b"main"] + repo.branches[:3])
        some = [ref + b"@{" + when + b"}", b":/" + word, (ref or b"HEAD") + b"^{/" + word + b"}", ref + b"@{" + when + b"}^{/" + word + b"}", (ref or b"@") + b"^{tree}", (ref or b"@") + b"^{object}"]
        revs = rng.choice([[], [rng.choice(some) + rng.choice([b"", b"", b"~1", b"^"])], [rng.choice(some) + b".."], [b"^" + rng.choice(some), b"HEAD"], [b"HEAD..." + rng.choice(some)]])
        out = [a for _ in range(rng.choice([0, 1, 1, 2]) if revs else 1) for a in rng.choice([
            [b"--no-walk"], [b"--no-walk=unsorted"], [b"--no-walk", b"--do-walk"], [b"--reflog"], [b"--reflog", b"--single-worktree"], [b"--all", b"--single-worktree"], [b"--default", rng.choice([b"HEAD~2", b"main", b":/Fix"])],
            [b"--min-parents=%d" % rng.randrange(4)], [b"--max-parents=%d" % rng.randrange(-1, 3)], [b"--merges", b"--no-min-parents"], [b"--no-merges", b"--no-max-parents"], [b"--encoding=UTF-8"], [b"--encoding=utf8"],
            [b"--max-age=%d" % rng.randrange(1100000000, 1800000000)], [b"--min-age=%d" % rng.randrange(1100000000, 1800000000)], [b"--since-as-filter=@%d" % rng.randrange(1100000000, 1800000000)]])]
        return out + revs

    def path(self, below):
        rng, repo = self.rng, self.repo
        paths = repo.paths or [b"foo"]
        kind = pick(rng, [(12, "file"), (8, "dir"), (3, "past"), (7 if self.saves else 0, "saved"), (1.5, "sibling"), (3, "glob"), (2, "renamed"), (1, "missing"),
                          (0.4, "dot"), (0.6, "part"), (0.4, "slash")])
        p = rng.choice(paths)
        if kind == "file" and repo.present and rng.random() < 0.6:
            p = rng.choice(repo.present)
        elif kind == "past" and repo.past:
            p = rng.choice(repo.past)
        elif kind == "saved" and repo.folder:   # what only snapshots have, their folder, or a folder in it
            p = pick(rng, [(3, repo.folder), (3, rng.choice(repo.saved or [p])), (2, repo.folder + rng.choice([b"/a", b"/a/b", b"/c d", b"/", b"/f1"]))])
        elif kind == "sibling" and repo.dirs:   # a name that begins like another one
            d = rng.choice(repo.dirs)
            p = rng.choice([d[:-1] or d, d + b"2", d + b"-x", d + b".c", d.split(b"/")[0], d.split(b"/")[0] + b"/" + d.split(b"/")[-1]])
        elif kind == "renamed" and repo.renamed:
            p = rng.choice(repo.renamed)
        elif kind == "dir" and repo.dirs:
            p = rng.choice(repo.dirs) + rng.choice([b"", b"", b"/"])
        elif kind == "glob":
            stem, dot, ext = p.rpartition(b".")
            p = rng.choice([b"*." + ext if dot else b"*", b"*.c", b"src/*", b"src/*.c", b"**/*.c", b"src/**", b"*/main.c", b"?ain.c", b"[mu]*.c", b"*foo*", b"*",
                            SPECIAL.sub(rb"\\\1", p), b"[[:alpha:]]*.c", b"s*c", b"src*", b"*util*"])
        elif kind == "missing":
            p = rng.choice([b"nope", b"src/nope.c", b"main.c/x", b"SRC", b"Main.c"])
        elif kind == "dot":
            p = rng.choice([b".", b"./", b"..", b"../src", b"./main.c", b"", b"/"])
        elif kind == "part":
            p = p[:-1] or b"x"
        elif kind == "slash":
            p = p.replace(b"/", b"//") if b"/" in p else b"./" + p
        if below and rng.random() < 0.6:
            if p.startswith(below + b"/"):
                p = p[len(below) + 1:]
            elif rng.random() < 0.7:
                p = b"../" + p
        k = pick(rng, [(40, ""), (3, "exclude"), (1.5, "icase"), (1.5, "top"), (0.7, "glob"), (0.7, "literal"), (0.2, "attr"), (0.2, "bad")])
        if k == "":
            return p
        return {"exclude": rng.choice([b":(exclude)", b":!", b":^", b":(exclude,icase)", b":(exclude,glob)", b":!/"]), "icase": b":(icase)",
                "top": rng.choice([b":(top)", b":/", b":(top,icase)"]), "glob": b":(glob)", "literal": b":(literal)", "attr": b":(attr:diff)",
                "bad": rng.choice([b":(nope)", b":(glob,literal)", b":(icase"])}[k] + (p.swapcase() if k == "icase" and rng.random() < 0.6 else p)

    def lines(self, rng, below):
        """-L: some lines of a file, or a function. Where the file is not that long git says so. lines.py asks far more about it."""
        out = []
        for _ in range(rng.choice([1, 1, 1, 2])):
            p = rng.choice(self.repo.present or self.repo.paths or [b"foo"])
            word = re.sub(rb"[^\w]", b".", rng.choice(self.repo.words or [b"foo"])) or b"a"
            what = rng.choice([b"1,5", b"1,20", b",3", b"2,+4", b"1", b"4,-3", b"/%s/,+3" % word, b"^/%s/" % word, b":%s" % word, b":."])
            out.append(b"-L" + what + b":" + (b"../" * (below.count(b"/") + 1) if below else b"") + p)
        return out

    # -- the rest -----------------------------------------------------------------------------------------------

    def format(self):
        rng = self.rng
        k = pick(rng, [(34, "none"), (22, "oneline"), (26, "fields"), (8, "random"), (5, "named"), (1, "prefix"), (0.3, "bad")])
        if k == "none":
            return []
        if k == "oneline":
            return [b"--oneline"]
        if k == "named":
            name = rng.choice([b"oneline", b"short", b"medium", b"full", b"fuller", b"raw", b"email", b"reference", b"mboxrd"] + ([b"mine"] if any(f.startswith("config") for f in self.repo.features) else []))
            return [rng.choice([b"--pretty=", b"--format="]) + name]
        if k == "bad":
            return [rng.choice([b"--pretty=nope", b"--format", b"--format=", b"--pretty"])]
        f = pick(rng, FORMATS) if k != "random" else b"".join(rng.choice(FIELDS) for _ in range(rng.randint(1, 7)))
        if k == "random" and rng.random() < 0.15:
            return [bodies.format(rng).replace(b"\0", b"")]
        if k == "prefix":
            return [rng.choice([b"--format=format:", b"--pretty=format:", b"--pretty=tformat:"]) + f]
        return [pick(rng, [(8, b"--format="), (4, b"--pretty=format:"), (1, b"--pretty=tformat:"), (1, b"--format=format:"), (0.5, b"--pretty=")]) + f]

    def when(self):
        rng = self.rng
        d = rng.choice(self.repo.dates or [1112911993])
        if d > 200000000000:
            return b"2099-01-01"
        import time
        # As people write it: dates near that of a commit, or how long ago that was.
        if rng.random() < 0.6: return ages.Maker(rng, int(time.time()), d if d > 0 else None).usual().encode()
        y = time.gmtime(d)
        return rng.choice([b"%d-%02d-%02d" % y[:3], b"%d-%02d-%02d %02d:%02d:%02d" % y[:6], b"%d-%02d-%02dT%02d:%02d:%02dZ" % y[:6],
                           b"@%d" % d, b"%d" % d, b"%d-%02d-%02d %02d:%02d:%02d +0200" % y[:6], b"%d/%d/%d" % (y[1], y[2], y[0]),
                           b"2.weeks.ago", b"yesterday", b"1 year ago", b"20 years ago", b"never", b"garbage", b"%d" % y[0]])

    def options(self):
        """The other options, each there with its own chance."""
        rng, repo = self.rng, self.repo
        out = []

        def maybe(chance, *choices):
            if rng.random() < chance * self.density:
                c = rng.choice(choices)
                out.append(c() if callable(c) else c if isinstance(c, list) else [c])

        word = lambda: rng.choice(repo.words or [b"foo"])
        person = lambda: rng.choice(repo.people or [b"A <a@b>"])
        maybe(0.08, b"-i", b"--regexp-ignore-case")
        maybe(0.08, b"--pickaxe-all")
        maybe(0.16, lambda: [b"--date=" + pick(rng, DATES)])
        limited = self.limited   # what people combine with a path
        maybe(0.08 if limited else 0.05, b"--reverse")
        maybe(0.18 if limited else 0.15, lambda: rng.choice([[b"-n", b"%d" % self.few()], [b"-n%d" % self.few()], [b"-%d" % self.few()], [b"--max-count=%d" % self.few()],
                                        [b"--max-count", b"%d" % self.few()]]))
        maybe(0.02, lambda: [b"--skip=%d" % self.few()])
        maybe(0.03, lambda: [b"--reverse", b"-n%d" % rng.choice([1, 2, 3, 7, 20, 500])], lambda: [b"--skip=%d" % rng.choice([1, 4, 30]), b"-%d" % rng.randint(1, 9), b"--reverse"])
        maybe(0.06, b"--no-merges")
        maybe(0.015, b"--merges", b"--min-parents=2", b"--max-parents=0", b"--no-min-parents")
        maybe(0.09 if limited else 0.05, b"--first-parent")
        maybe(0.08, lambda: prints.merges(rng), lambda: prints.merges(rng), lambda: prints.merges(rng), b"--remerge-diff")
        maybe(0.14, b"--name-only", b"--name-only", b"--name-status")
        maybe(0.13, b"-p", b"-p", b"--patch", b"-u")
        maybe(0.09, b"--stat", b"--stat", b"--shortstat", b"--numstat", b"--stat=60", b"--stat=60,20,3", b"--summary", b"--raw", b"--patch-with-stat",
              b"--compact-summary", b"--dirstat", b"--patch-with-raw")
        maybe(0.02, b"-s", b"--no-patch", b"--quiet")
        maybe(0.11 if limited else 0.08, lambda: [rng.choice([b"--since=", b"--since=", b"--after=", b"--until=", b"--before="]) + self.when()])
        maybe(0.02, lambda: [b"--since", self.when()], lambda: [b"--since-as-filter=" + self.when()], lambda: [b"--until", self.when(), b"--after=" + self.when()])
        maybe(0.02, lambda: prints.sorting(rng), lambda: prints.margin(rng), lambda: prints.letters(rng), b"-D")
        maybe(0.04, lambda: [b"--diff-filter=" + rng.choice([b"A", b"D", b"M", b"AM", b"R", b"d", b"C", b"T", b"a", b"AD", b"RC", b"mr", b"*", b"Z", b"X", b"", b"A*M", b"acdmrtuxb"])])
        maybe(0.05, lambda: [b"--author=" + rng.choice([person().split(b" <")[0] or b"x", b"example.com", b"bob", b"A U", b"^A", b"nobody", b"\\(Thor\\|Bob\\)"])])
        maybe(0.01, lambda: [b"--committer=" + person().split(b" <")[0]])
        maybe(0.05, lambda: [b"--grep=" + rng.choice([word(), b"Fix", b"^Add", b"fix", b"foo.*bar", b"WIP\\|Add", b"Signed-off-by"])])
        maybe(0.03, lambda: [b"--grep=" + word(), b"--grep=Fix"], lambda: [b"--grep=" + word(), b"--grep=Fix", b"--all-match"], b"--invert-grep",
              lambda: [b"-F", b"--grep=" + word()], lambda: [b"-E", b"--grep=Fix|Add"], b"-F", b"-E", b"-P", b"--all-match", b"--grep-reflog=x")
        maybe(0.03, lambda: [b"-P", rng.choice([b"--grep=\\b" + word() + b"\\b", b"--grep=(?i)fix", b"--grep=^(Fix|Add)\\b.*[a-z]$", b"--grep=#\\d+", b"--grep=\\w+ \\w+$", b"--author=^\\S+ <", b"--grep=F.x|e\\s", b"--grep=e.*?o", b"--grep=(?=F)", b"--committer=(?i:b)ob",
                                            b"--grep=Fix(?=\\w)", b"--grep=Fix(?!\\w)", b"--grep=(?<!\\w)" + word(), b"--grep=(?<=F)ix", b"--grep=^(?!Merge|Fix).*e", b"--grep=^((?!" + word() + b").)*$", b"--author=^((?!A U).*)$", b"--grep=" + word() + b"(?= [a-z])", b"--grep=^(?=.*a)(?=.*e)",
                                            b"--grep=(?<n>Fix)\\w", b"--grep=Fi(?#or not)x", b"--grep=\\Q" + word() + b"\\E", b"--grep=(?x) Fix \\s", b"--grep=(?m)^Fix", b"--grep=\\x{46}ix\\h", b"--grep=e\\Z", b"--grep=\\GFix", b"--grep=^\\N{1}$", b"--grep=(?|Fix|Add)\\b"])])
        maybe(0.05, b"--topo-order", b"--date-order", b"--author-date-order")
        maybe(0.04, b"--full-history", b"--full-history", b"--simplify-merges", b"--simplify-by-decoration", b"--dense", b"--sparse", b"--show-pulls",
              b"--ancestry-path", b"--parents", b"--children", b"--remove-empty", b"--exclude-first-parent-only")
        maybe(0.04, b"--boundary", b"--boundary", b"--children", b"--simplify-by-decoration", b"--simplify-merges", [b"--ancestry-path", b"^HEAD~4"], b"--ancestry-path=HEAD~2")
        maybe(0.05, b"--no-renames", b"-M", b"-C", b"-M50%", b"-M90%", b"-M100%", b"--find-renames=30", [b"-C", b"-C"], b"--find-copies-harder",
              b"--find-copies", b"-l1", b"-l0", b"--no-rename-empty", b"-B", [b"-B", b"-M"], b"-D", b"--rename-empty")
        maybe(0.04, b"-C", b"-C", b"-C70%", b"--find-copies=30%", [b"-C", b"--name-status"], [b"-C", b"-p"], [b"-C", b"--diff-filter=C"], [b"--find-copies", b"--stat"], [b"-M", b"-C20"])
        maybe(0.05, b"--abbrev-commit", b"--no-abbrev-commit", b"--abbrev=4", b"--abbrev=10", b"--abbrev=12", b"--no-abbrev", b"--abbrev", b"--abbrev=99",
              b"--full-index", b"--abbrev=0")
        maybe(0.03, b"--decorate", b"--decorate=short", b"--decorate=full", b"--no-decorate", b"--decorate=auto", b"--clear-decorations", b"--decorate-refs=refs/tags/*",
              b"--decorate-refs-exclude=main", b"--source")
        maybe(0.04, [b"--clear-decorations", b"--decorate"], [b"--decorate-refs=heads", b"--decorate"], [b"--decorate-refs-exclude=refs/heads/t*", b"--format=%h%d"], [b"--decorate-refs=refs/snapshots", b"--oneline", b"--decorate=full"], [b"--decorate-refs", b"[rt]*s/v*", b"--decorate"])
        maybe(0.04, b"--notes", b"--notes=*", b"--notes=other", b"--show-notes=refs/notes/o*", b"--show-notes-by-default", [b"--notes", b"--oneline"], [b"--no-standard-notes", b"--notes=*"], b"--format=%h%+N", [b"--notes=*", b"--format=%h[%N]%s"])
        maybe(0.03, b"--ignore-submodules", b"--ignore-submodules=all", b"--ignore-submodules=dirty", [b"--ignore-submodules", b"-p"])
        maybe(0.02, b"-a", b"--text", b"--binary", b"--textconv", b"--no-textconv", b"--ext-diff", b"--no-ext-diff")
        maybe(0.025, b"-w", b"-b", b"--ignore-space-at-eol", b"--ignore-blank-lines", b"-U0", b"-U1", b"--unified=10", b"-W", b"--patience", b"--histogram",
              b"--minimal", b"--diff-algorithm=myers", b"--inter-hunk-context=2", b"--indent-heuristic", b"-R", b"-z", b"--word-diff", b"--color-words", b"--word-diff=porcelain", b"--color-words=[a-z]+", b"--word-diff-regex=.",
              b"--no-prefix", b"--src-prefix=x/", b"--line-prefix=> ", b"-Ifoo", b"--check", b"--anchored=foo", b"--relative", b"--relative=src",
              b"--output-indicator-new=>", b"--exit-code", b"--skip-to=main.c", b"--rotate-to=main.c", b"--ignore-submodules", b"--submodule=log", b"--full-diff",
              b"--root", b"-t", b"-r", b"--pickaxe-regex", b"--no-pickaxe-all", b"--no-pickaxe-regex", b"--ita-invisible-in-index", b"--max-depth=1")
        maybe(0.02, [b"-p", b"--color", b"--color-moved"], [b"-p", b"--color", b"--color-moved=blocks"], [b"-p", b"--color", b"--color-moved=dimmed-zebra", b"--color-moved-ws=allow-indentation-change"],
              [b"-p", b"--color", b"--color-moved", b"--color-moved-ws", b"ignore-all-space"], [b"-p", b"--color", b"--color-moved=plain", b"--color-moved-ws=ignore-space-change"])
        maybe(0.02, b"--color=always", b"--color", b"--no-color", b"--graph", b"--log-size", b"--encoding=ISO-8859-1", b"--encoding=UTF-8", b"--encoding=none", b"--notes",
              b"--no-notes", b"--show-notes", b"--standard-notes", b"--no-standard-notes", b"--show-signature", b"--no-mailmap", b"--use-mailmap", b"--expand-tabs=4", b"--no-expand-tabs", b"--relative-date", b"--show-notes=other",
              b"--no-show-signature", b"--ignore-missing", b"--no-indent-heuristic", b"--end-of-options")
        maybe(0.006, b"--nonsense", b"-q", b"-X", b"--max-count=x", b"--skip=-1", b"-n", b"--since", b"--al", b"--onelin", b"--name", b"--no-all",
              b"--stdin", b"--help-me", b"--count", b"--objects", b"--bisect", b"--format=%h --oneline", b"-Mx", b"--stat=x", b"--diff-filter=q", b"--exclude", b"-", b"--maxcount=3",
              [b"--name-only", b"--name-status"], [b"-p", b"-s"], [b"--reverse", b"-g"], [b"--graph", b"--reverse"], b"--unpacked", b"--name-only=x", b"--pickaxe-regex")
        return out

    def few_options(self):
        """-n with a number up to 60, and often what has to do with ending early."""
        rng, repo = self.rng, self.repo
        out = []
        if rng.random() < 0.95:
            n = b"%d" % (rng.randint(1, 5) if rng.random() < 0.5 else rng.randint(1, 60))
            out.append(rng.choice([[b"-n", n], [b"-n" + n], [b"-" + n], [b"--max-count=" + n]]))
        person = rng.choice(repo.people or [b"A <a@b>"]).split(b" <")[0] or b"x"
        word = rng.choice(repo.words or [b"foo"])
        for chance, choices in ((0.2, [b"-p"]), (0.15, [b"--stat", b"--name-only", b"--name-status", b"--numstat"]), (0.15, [b"--skip=%d" % rng.randint(1, 12)]),
                                (0.15, [b"--reverse"]), (0.15, [b"-i"]), (0.06, [b"--diff-filter=" + rng.choice([b"A", b"M", b"D", b"AM", b"R", b"d"])]),
                                (0.06, [b"--author=" + person, b"--grep=" + word, b"--grep=Fix", b"--invert-grep"]), (0.06, [b"--find-renames=30", b"-M90%", b"-U0", b"-U5"]),
                                (0.05, [b"--no-merges", b"--first-parent", b"--pickaxe-all"]), (0.05, [b"--no-renames", b"-C", b"--find-copies=40", b"--no-textconv", b"--text", b"-z"])):
            if rng.random() < chance:
                out.append([rng.choice(choices)])
        return out

    def few(self):
        return pick(self.rng, [(8, 1), (3, 2), (3, 3), (3, 5), (2, 10), (1, 0), (1, 20), (0.1, -1), (0.1, 99999999999999999999)])

    def query(self):
        rng, repo = self.rng, self.repo
        self.density = pick(rng, [(6, 0.35), (4, 1.0), (1, 2.5)])
        cwd = rng.choice(repo.subdirs) if repo.subdirs and rng.random() < 0.06 else b""
        count = pick(rng, [(30, 0), (52, 1), (14, 2), (4, 4)])   # seven of ten real searches name a path
        self.limited = count > 0
        groups = [self.needle(), self.format()] + (self.few_options() if self.few_hits and rng.random() < 0.9 else self.options())
        if rng.random() < (0.85 if self.much else 0.1):
            groups += prints.shown(rng, 0.04, 0.004)
        paths = [self.path(cwd) for _ in range(count)]
        if rng.random() < 0.025:
            groups.append([b"--follow"])
            if rng.random() < 0.85:
                paths = [self.path(cwd)]
        revs = self.revisions()
        if rng.random() < 0.7:   # options in any order, revisions mostly last
            rng.shuffle(groups)
        if rng.random() < 0.8 or b"--not" in revs or b"--exclude" in b" ".join(revs):
            groups.append(revs)
        else:
            groups.insert(rng.randrange(len(groups) + 1), revs)
        args = [a for g in groups for a in g]
        if paths or rng.random() < 0.02:
            if rng.random() < (0.6 if all(p in repo.present for p in paths) else 0.93):   # without it a path must exist
                args.append(b"--")
            args += paths
        args = [a.replace(b"\0", b"") for a in args]
        # Drawn on its own, so that the rest of the question is the same as without it.
        own = random.Random("lines %r" % args)
        if not paths and own.random() < 0.05:
            args = self.lines(own, cwd) + args
        own = random.Random("names %r" % args)
        if own.random() < self.named:
            args = self.names(own) + args
        own = random.Random("orders %r" % args)
        more, lines = orders.some(own, self.version, bool(paths)) if own.random() < self.ordered else ([], [])
        if more and own.random() < 0.2:   # a graph and other parents ask the filter as well
            person, word = own.choice(repo.people or [b"A <a@b>"]), own.choice(repo.words or [b"foo"])
            args = own.choice([[b"--author=" + person.split(b" <")[0]], [b"--author=" + person.partition(b"<")[2][:4]], [b"--committer=" + person[:3]], [b"--grep=" + word], [b"--grep=" + word, b"--invert-grep"], [b"--grep=e", b"--grep=" + word, b"--all-match"]]) + args
        args = [a.encode() for g in more for a in g] + [a for a in args if not (more and a == b"--reverse" and own.random() < 0.8)]
        own = random.Random(repr(args))
        variables, items = pager.some(own)
        if any(b"(trailers" in a for a in args) and own.random() < 0.3:
            items = items + bodies.settings(own)
        items = items + lines
        if variables or items:
            more = [a for g in pager.options(own) for a in g]
            if any(a.startswith(b"--format=") for a in more):   # the last format counts
                args = [a for a in args if a != b"--oneline" and not a.startswith((b"--format=", b"--pretty="))]
            args = more + args
        flag_c, say_log = rng.random() < 0.3, rng.random() < 0.7
        front = {"FUZZ_FRONT": own.choice(["1", "2", "99", "99"])} if items and own.random() < 0.4 else {}
        return Query(args, cwd, flag_c, say_log or bool(front), {**variables, **prints.config_variables(items), **front})


if __name__ == "__main__":
    import shutil

    import gen_repo
    from common import find_git, new_scratch
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    git = find_git(sys.argv[sys.argv.index("--git") + 1] if "--git" in sys.argv else "git")
    where = new_scratch()
    try:
        r = gen_repo.make(int(sys.argv[1]), where, git)
        m = Maker(random.Random(int(sys.argv[1])), r)
        for _ in range(int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 20):
            print(m.query())
    finally:
        shutil.rmtree(where, ignore_errors=True)
