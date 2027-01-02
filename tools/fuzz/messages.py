#!/usr/bin/env python3
"""Which commits `--author`, `--committer`, `--grep` and `--diff-filter` ask for, together with limits, orders and paths.

    messages.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N]

git reads the message before it compares anything, so a filter decides which commits count for -n, --skip and --reverse, which of them
can fail, and which have too many files for renames. The messages have lines that look like headers, bytes that are no text, other
encodings, a NUL, no body or no end; the people have odd names, two addresses or none; a mailmap gives some of them other ones. The files
come, go and move as in settling.py. Each question is asked in every way that the program has. With --colours all questions are about what a filter marks in colours. Saved differences: compare.py replay.

Patterns of Perl need a git that was built with the library for them; the others stop at one. Run both: no switch says which one it is, and
the program has to find out.
"""
import os
import random
import sys

import gen_repo
import settling
import walks
from common import base_env, new_scratch, pick
from compare import options, run_seeds, summary
from gen_query import Query
from graphs import write_graph

PEOPLE = [b"Ann Bee <ann@example.com>", b"Ann Bee <ann@example.com>", b"ann bee <ANN@example.com>", b"Bob <bob@example.com>", b"Bob <bob@example.org>", b"J\xc3\xbcrgen M\xc3\xbcller <jm@example.org>",
          b"J\xfcrgen <jl@example.org>", b"<none@example.com>", b"Kim Sis <k@s.si>", b"\xe2\x84\xaaim <kelvin@example.com>", b"Two  Blanks  <two@example.com>", b"Dot.Name <dot.name@ex-ample.com>",
          b"No Mail <>", b"\xc4\xb0sa <isa@example.com>", b"Bot[bot] <1+bot[bot]@users.example.com>", b"A > B <c>d@example.com>", b"author x <author@example.com>"]
ODD = [b"nobody", b"X <x@example.com", b"X x@example.com>", b"<a@example.com> <b@example.com>", b""]
WORDS = [b"fix", b"Fix", b"FIX", b"fixes", b"the", b"foo", b"bug", b"bug(ui)", b"feat:", b"#12", b"a.b", b"a*b", b"[x]", b"M\xc3\xbcll", b"M\xfcll", b"\xe2\x84\xaaim", b"\xc5\xbfix", b"\\d", b"x+y", b"\xff\xfe", b"WIP", b"$5", b"^top", b"\t"]
LINES = [b"author Ann Bee <ann@example.com>", b"committer Bob <bob@example.com> 1 +0000", b"Signed-off-by: Ann Bee <ann@example.com>", b"", b"", b"    fix", b"encoding latin1", b"gpgsig x", b"reflog fix"]
MAPS = [b"Anna Bee <anna@example.com> <ann@example.com>", b"<robert@example.com> <bob@example.com>", b"Robert <bob@example.org>", b"Kim <kim@example.com> Kim Sis <k@s.si>", b"Two Blanks <two@example.com>", b"X Y <dot.name@ex-ample.com>",
        b"M <m@example.org> J\xc3\xbcrgen M\xc3\xbcller <jm@example.org>", b"# nothing", b"Nobody", b"Ann Bee <ann@example.com>", b"<ann@example.com> <none@example.com>"]
# For -P. Some are for git alone, some are none, and a few are too much for the library on a long line: then git stops.
PERL = [b"\\bfix\\b", b"fix.*the", b"^fix", b"fix$", b"(fix|bug)(es)?\\b", b"\\d+", b"#\\d{2}", b"\\[x\\]", b"a\\.b", b"^(feat|fix)(\\(.+\\))?!?:", b"\\bbug\\(ui\\)", b"(?i)wip", b"(?i:fi)x", b"fi(?-i)X", b"\\w+\\s\\w+$", b"^\\S+$", b"[[:upper:]]{3}", b"[^\\x00-\\x7f]",
        b"M.ll", b"M..ll", b"M\\wll", b"^.$", b"^\\s*$", b"fix.*?the", b"fix++ ", b"fix(?=es)", b"(?<!F)IX", b"(f)ix.*\\1", b"\\Kfix", b"[a", b"(fix", b"*x", b"fix\\", b"\\p{Lu}IX", b"f{2,1}", b"fix\\r", b"fix.$", b"\\Afix\\z", b"fix\\Z", b"\\t", b"k.m", b"fix|", b"^author", b"(a|b)*c$", b"(\\w+\\s?)*;$", b"\\x66ix",
        b"(?:a|ab)(?:c|bcd)", b"\\$5", b"(?s)fix.", b"[\\w.-]+@", b"the\\b.+\\bfix", b"^.", b"^\\w", b"(a|b)*", b"(a|b)*$", b"(\\w+ ?)+$", b"(?:ab)+;"]
# The same in other words: names, comments, quotes, blanks that say nothing, and numbers of characters.
SPELT = [b"(?<n>fix)\\w", b"(?P<n>fix)(?'m'es|ed)?\\b", b"(?<n>fix)|(?<n>bug)", b"fix(?#or not)es", b"(?#x)fix", b"\\Qbug(ui)\\E", b"\\Qa.b", b"\\Q$5\\E|\\E^fix", b"(?x) fix \\s the # and more", b"(?x) ^ fix $", b"(?x: f i x)\\ ", b"(?m)^fix", b"(?im)^FIX\\b", b"(?|fix|bug)es", b"(?|(a)|(b))c",
        b"\\x{66}ix", b"\\x66\\x{69}x$", b"\\146ix", b"\\o{146}ix\\b", b"\\xfc", b"M[\\x{fc}]ll", b"[^\\xfc]ll", b"\\cI", b"fix\\x0d", b"^\\h+fix", b"fix\\h+\\w+", b"^\\H+$", b"fix\\v", b"^\\V*the", b"fix[\\h:]", b"^\\N\\N$", b"(?s)fix\\N", b"fix\\N*\\Z", b"fix\\Z", b"\\w+\\Z", b"^\\S+\\s?\\Z", b"\\Gfix", b"\\G\\W", b"(fixes|fix)(?#x).*\\w+", b"(?<a>added|add)\\N*[a-z]+",
        b"(?x) fix +", b"fix(?#x", b"\\x{", b"\\x{100}", b"\\N{2}", b"(?<1>x)", b"(?<n>fi)x.*\\k<n>"]
PERL_PEOPLE = [b"^((?!Ann).*)$", b"^(?!Ann|Bob)", b"Ann(?= Bee)", b"@example(?!\\.com)", b"(?<!\\w)ann@", b"(?<=<)[ab]", b"J(?!\\w)", b"(?<!b)ob", b"^Ann\\b", b"@example\\.(com|org)>$", b"(?i)ANN", b"\\w+@example", b"^[^<]+<", b"bot\\[bot\\]", b"J.rgen", b"J\\wrgen", b"^Bob|Kim", b"\\d+", b"Anna?\\s", b"k\\.m|isa", b"(?=Ann)", b"^<", b">.", b"(Ann|Bob", b"^.", b"^[^ ]+ ?"]
# What people ask for and write: words and their forms, a few digits, something optional in front. In such patterns machine code of the
# library has lost matches, and git with it.
FORMS = [[b"added", b"add", b"adds"], [b"fixes", b"fix", b"fixed"], [b"closes", b"close", b"closed"], [b"tests", b"test", b"testing"], [b"config", b"conf"], [b"imports", b"import"], [b"docs", b"doc"], [b"Reverts", b"Revert"], [b"GH-", b"#"]]
PARTS = [b"helper", b"she", b"user", b"reuse", b"v2.00", b"1.20", b"release", b"#12", b"#1234", b"GH-12", b"12", b"200", b"at", b"cat", b"a", b"port", b"backport", b"x.py", b"api", b"-10"]
KINDS = [b".", b"\\w", b"\\d", b"\\S", b"[a-z]", b"[0-9]", b"[^ ]", b"[a-z0-9]"]


EVERYDAY = 0.3    # of the repositories are about nothing else


def everyday_pattern(rng, forms=FORMS):
    """`(added|add).*[a-z]+`, `-?\\d+0`, `s?he\\w{2}` and their like."""
    few = rng.sample(rng.choice(forms), 2)
    if rng.random() < 0.3:
        return b"(" + b"|".join(few) + b")" + rng.choice([b"", b"", b" "]) + rng.choice(KINDS) + rng.choice([b"*", b"*", b"+", b"*?"]) + rng.choice(KINDS + [b"s", b"d", b"e"]) + rng.choice([b"", b"", b"+", b"$"])
    first, text = rng.choice([(b"(" + b"|".join(few) + b")", rng.choice([b"", b"", b"", b" "]))] * 3 + [(rng.choice(KINDS) + rng.choice([b"*", b"+", b"?", b"{2}"]), rng.choice([b"", b" ", b"-"])), (b"-?", b""), (b"v?", b""), (b"", b""), (b"s?", b"he"),
                              (b"(re)?", b"us"), (b"(back)?", b"port"), (b"c?", b"at"), (b"(GH-|#)", b""), (b"#?", b""), (b"", rng.choice(PARTS).replace(b".", b"\\."))])
    then = rng.choice(KINDS) + rng.choice([b"*", b"*", b"+", b"+", b"*?", b"{2}", b"{2,}", b"{1,3}", b"{0,2}", b""])
    last = rng.choice([b"", rng.choice(KINDS) + rng.choice([b"", b"", b"+", b"*", b"{2}"]), rng.choice([b"0", b"s", b"e", b"d", b"t"]), b" " + rng.choice(KINDS)])
    return first + text + then + last


def looking_around(rng, forms=FORMS):
    """`fix(?=es)`, `(?<!\\w)fix(?!\\w)`, `^(?!Merge).*fix`, `^((?!fix).)*$` and their like, and a few that are for git."""
    def text():
        return rng.choice([lambda: rng.choice(rng.choice(forms)), lambda: rng.choice(PARTS).replace(b".", b"\\."), lambda: rng.choice([b"fix", b"the", b"bug", b"Fix", b"foo"])])()
    def sought():
        return rng.choice([text, text, lambda: rng.choice(KINDS), lambda: b"|".join(rng.sample(rng.choice(forms), 2)), lambda: text()[:2], lambda: text()[-2:], lambda: rng.choice([b" ", b"-", b"\\s", b"\\b", b"\\W", b"\\D", b"$", b"s", b"e"]), lambda: b".*" + text(), lambda: b" " + text()])()
    ahead = lambda: rng.choice([b"(?=", b"(?=", b"(?!", b"(?!"]) + sought() + b")"
    behind = lambda: rng.choice([b"(?<=", b"(?<!", b"(?<!"]) + rng.choice([text, lambda: rng.choice(KINDS), lambda: text()[:2], lambda: rng.choice([b" ", b"\\W", b"s", b"-"]), lambda: b"|".join(rng.sample(rng.choice(forms), 2))])() + b")"
    core = rng.choice([text, text, lambda: everyday_pattern(rng, forms), lambda: rng.choice(KINDS) + rng.choice([b"", b"+"])])()
    return rng.choice([lambda: core + ahead(), lambda: core + ahead(), lambda: behind() + core, lambda: behind() + core + ahead(), lambda: b"^(?!" + sought() + b").*" + core, lambda: b"^(?!" + sought() + b")", lambda: b"^((?!" + text() + b").)*$",
                       lambda: b"^(?=.*" + text() + b")(?=.*" + text() + b")", lambda: b"^(?!.*" + text() + b").*" + core, lambda: core + ahead() + b"|" + text(), lambda: core + rng.choice([ahead, ahead, behind])() + rng.choice(KINDS) + rng.choice([b"", b"*"])])()


def everyday_line(rng, forms=FORMS):
    return rng.choice([b" ", b" ", b" ", b": ", b""]).join(rng.choice([rng.choice(rng.choice(forms)), rng.choice(PARTS)]) for _ in range(rng.choice([1, 1, 2, 2, 3, 5])))


START = 1700000000


def message(rng, everyday=None):
    if everyday:
        return b"\n".join(everyday_line(rng, everyday) for _ in range(rng.choice([1, 1, 1, 2, 4]))) + b"\n"
    if rng.random() < 0.05:
        return rng.choice([b"", b"\n", b"\n\n", b"x", b"fix"])
    lines = [everyday_line(rng) if rng.random() < 0.4 else b" ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 6)))]
    if rng.random() < 0.03:
        lines.append(rng.choice([b"ab" * 900, b"ab" * 700, b"some words and more of them " * 15, b"a b " * 200 + b"c"]))
    for _ in range(rng.choice([0, 0, 1, 2, 5])):
        lines.append(rng.choice(LINES) if rng.random() < 0.6 else b" ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 4))))
    if rng.random() < 0.15:
        rng.shuffle(lines)
    out = b"\n".join(lines) + rng.choice([b"\n"] * 8 + [b"", b"\r\n", b"\n\n"])
    if rng.random() < 0.06:
        out = out.replace(b"\n", b"\r\n")
    if rng.random() < 0.02:
        at = rng.randrange(len(out) + 1)
        out = out[:at] + b"\0" + out[at:]
    return out


def head(rng, parents, tree, when):
    who = lambda: rng.choice(ODD if rng.random() < 0.02 else PEOPLE) + rng.choice([b" %d +0000"] * 20 + [b" %d +0200", b"", b" %d", b"  %d +0000"]).replace(b"%d", b"%d" % when)
    out = b"tree " + tree.encode() + b"\n" + b"".join(b"parent " + p.encode() + b"\n" for p in parents)
    out += b"author " + who() + b"\n" + b"committer " + who() + b"\n"
    if rng.random() < 0.06:
        out += b"encoding " + rng.choice([b"UTF-8", b"utf8", b"ISO-8859-1", b"latin1", b"cp1252", b"nonsense", b"UTF-16", b"EUC-JP"]) + b"\n"
    if rng.random() < 0.03:
        out += rng.choice([b"author Bob <bob@example.com> 1 +0000\n", b"gpgsig -----BEGIN\n fix\n author Ann Bee <ann@example.com>\n -----END\n", b"mergetag object x\n tagger Ann Bee <ann@example.com>\n\x20\n fix\n"])
    return out


def build(rng, root, git, loose=False):
    s = gen_repo.Store("sha1")
    maker, count = settling.Maker(rng, s), rng.choice([rng.randrange(4, 40), rng.randrange(40, 120)])
    states, commits, when, everyday = [], [], START, rng.sample(FORMS, 3) if rng.random() < EVERYDAY else None
    for i in range(count):
        parents = [] if i == 0 else [i - 1] + ([rng.randrange(i - 1)] if i > 2 and rng.random() < 0.1 else [])
        files = maker.step(states[parents[0]] if parents else {})
        states.append(files)
        when += rng.choice([1, 1, 1, 1, 0, -3, 60])
        tree = s.tree({p: (m, s.put(b"blob", settling.content(m, x))) for p, (m, x) in files.items()})
        raw = head(rng, [commits[q] for q in parents], tree, when)
        raw += rng.choice([b""] + [b"\n"] * 60) + message(rng, everyday)
        commits.append(s.put(b"commit", raw))
    work = os.path.join(root, "r")
    top = os.path.join(work, ".git")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    config = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + rng.choice(["", "", "", "[diff]\n\trenameLimit = %d\n" % rng.choice([1, 2, 3]), "[diff]\n\trenames = false\n"])
    config += rng.choice([""] * 6 + ["[grep]\n\tpatternType = %s\n" % rng.choice(["basic", "extended", "fixed", "default", "perl"]), "[grep]\n\textendedRegexp = true\n", "[grep]\n\tpatternType = default\n\textendedRegexp = true\n", "[log]\n\tmailmap = false\n"])
    if rng.random() < 0.15:   # what a filter has found is marked in these
        config += "[color \"grep\"]\n" + "".join("\t%s = %s\n" % (rng.choice(["match", "matchSelected", "selected", "matchContext", "context"]), rng.choice(["blue", "ul red", "", "normal", "reset"])) for _ in range(rng.randint(1, 3)))
    if rng.random() < 0.1:
        config += "[diff \"up\"]\n\ttextconv = tr a-z A-Z <\n"
    if rng.random() < 0.05:   # notes are searched as well when they are shown
        blob = s.put(b"blob", rng.choice([b"fix\n", b"nothing\n"]))
        note = s.put(b"commit", b"tree " + s.tree({rng.choice(commits).encode() if isinstance(commits[0], str) else rng.choice(commits): (gen_repo.FILE, blob)}).encode() + b"\nauthor N <n@example.com> 1 +0000\ncommitter N <n@example.com> 1 +0000\n\nNotes\n")
        os.makedirs(os.path.join(top, "refs/notes"))
        with open(os.path.join(top, "refs/notes/commits"), "w") as f:
            f.write(note + "\n")
    for name, text in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", config),
                       ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(sorted(("%s refs/heads/t%d\n" % (c, i) for i, c in enumerate(commits)), key=lambda x: x[41:-1])))):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
    if rng.random() < 0.5:
        with open(os.path.join(work, ".mailmap"), "wb") as f:
            f.write(b"\n".join(rng.sample(MAPS, rng.randint(1, 6))) + rng.choice([b"\n", b""]))
    if rng.random() < 0.2:
        with open(os.path.join(work, ".gitattributes"), "wb") as f:
            f.write(b"\n".join(rng.sample(settling.RULES, 2)) + b"\n")
    if not loose and rng.random() < 0.8:
        s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, rng.choice(["none", "ofs", "ref", "mix"]), odd_rev=0.2)
    else:
        s.write_loose(os.path.join(top, "objects"), list(s.objects))
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits = root, "r", [c.encode() for c in commits]
    repo.env = {"LC_ALL": rng.choice(["C", "C.UTF-8", "en_US.UTF-8", "tr_TR.UTF-8", "ja_JP.SJIS"] if rng.random() < 0.3 else ["C", "C.UTF-8", "en_US.UTF-8"])}
    kind = rng.choice(["none", "none", "", "bloom"])
    repo.features = ["messages everyday" if everyday else "messages", "graph " + (kind or "plain")]
    build.everyday = everyday    # a worker asks all about one repository before it makes the next
    if kind != "none":
        repo.features += write_graph(git, base_env(git), work, top, rng, commits, kind)
    return repo


def pattern(rng, people, perl=False):
    if people:
        who = rng.choice(PEOPLE)
        if perl:
            return rng.choice(PERL_PEOPLE + [b"\\b" + who[:3] + b"\\b", b"(?i)" + who[:3], who[:2] + b"\\w+"])
        some = [who, who.split(b" <")[0], who.rpartition(b"<")[2].rstrip(b">"), who[:4], b"^" + who[:3], b"example.com>$", b"@example", b"bot[bot]", b"[Bb]ob", b"^Ann.*org", b"Anna", b"Robert", b"Two Blanks", b"^$", b"", b"\\(Ann\\|Bob\\)", b"(Ann|Bob)", b"nobody at all", b"anna@example.com\nzz", b"Bob\nKim", b"[[:alpha:]]nna\\|\xc3\xbc", b">$", b"^<", b"ANN", b"kim", b"isa"]
    else:
        w = rng.choice(WORDS)
        if perl and rng.random() < 0.6:
            return rng.choice([everyday_pattern, looking_around])(rng)
        if perl and rng.random() < 0.4:
            return rng.choice(SPELT)
        if perl:
            return rng.choice(PERL + [b"\\b" + w + b"\\b", w + b"$", b"(?i)" + w, b"^" + w + b".*", w + b"\\s", w + b"|bug"])
        some = [w, w, w, w[:2], b"^" + w, w + b"$", b"^fix", b"fix.*the", b"fix\\|bug", b"fix|bug", b"fi\\+x", b"fi+x", b"\\bfix\\b", b"\\<fix", b"^$", b"", b"bug(ui)", b"a.b", b"a\\*b", b"[[:upper:]]IX", b"Ann Bee", b"^author", b"fix{1,2}", b"fix\\{1,2\\}", b"*x", b"\\(fix", b"(fix", b"[", b"x\ny", b"fix\nzz", b"the\nBob", b"\\d", b".", b"M.ll", b"M..ll", b"anna@example.com"]
    return rng.choice(some)


def everyday_question(rng, n):
    a = [rng.choice([b"-G.", b"-G.", b"-Sfoo", b"-Gfoo"]), rng.choice([b"-P", b"-P", b"-P", b"--perl-regexp"])]
    a += [b"--grep=" + rng.choice([everyday_pattern, looking_around])(rng, build.everyday) for _ in range(rng.choice([1, 1, 1, 1, 2]))]
    for chance, more in ((0.1, [b"-i"]), (0.1, [b"--invert-grep"]), (0.1, [b"--all-match"]), (0.3, [b"-n%d" % rng.choice([1, 2, 3, 9])]), (0.2, [b"--color=always"]), (0.1, [b"--reverse"])):
        if rng.random() < chance:
            a += more
    a += rng.choice([[b"--format=%h %s"], [b"--oneline"], []])
    rng.shuffle(a)
    return Query(a)


def marked_pattern(rng, people, extended):
    """A POSIX pattern whose matches have a length to get wrong: alternatives, repetitions, ends of words and of the line."""
    def text():
        if people:
            return rng.choice([b"Ann", b"Bee", b"Bob", b"ex", b"example", b"@", b"org", b"J", b"rgen", b"M\xc3\xbcll", b"<", b">", b"com"])
        return rng.choice([b"fix", b"fi", b"ix", b"the", b"th", b"bug", b"foo", b"o", b"es", b"add", b"a", b"b", b"ab", b" ", b"#1", b"\xc3\xbc", b"WIP", b"encod"])
    kind = lambda: rng.choice([b".", b"[a-z]", b"[^ ]", b"[[:alpha:]]", b"[0-9]", b"[^a-f]", b"\\w", b"\\W", b"\\s", text(), text()])
    times = lambda: rng.choice([b"*", b"*", b"*", b"+", b"?", b"{2}", b"{1,3}", b"{0,2}"]) if extended else rng.choice([b"*", b"*", b"*", b"\\+", b"\\?", b"\\{1,2\\}"])
    def piece(depth=0):
        k = rng.random()
        if k < 0.35:
            return text()
        if k < 0.65:
            return kind() + times()
        if k < 0.75:
            return rng.choice([b"^", b"$", b"\\b", b"\\<", b"\\>", b"\\B"])
        if k < 0.95 and depth < 2:
            parts = [b"".join(piece(depth + 1) for _ in range(rng.choice([1, 1, 2]))) for _ in range(rng.choice([1, 2, 2, 3]))]
            open_, bar, close = (b"(", b"|", b")") if extended else (b"\\(", b"\\|", b"\\)")
            return open_ + bar.join(parts) + close + rng.choice([b"", b"", times()])
        return kind()
    bar = b"|" if extended else b"\\|"
    return bar.join(b"".join(piece() for _ in range(rng.choice([1, 2, 2, 3]))) for _ in range(rng.choice([1, 1, 1, 2, 3])))


def marked_question(rng, n):
    """Everything in colours, with patterns for which that is not easy to tell."""
    perl, extended, a = rng.random() < 0.4, rng.random() < 0.6, [rng.choice([b"-G.", b"-G.", b"-G.", b"-Sfoo", b"-Gfoo"]), b"--color=always"]
    if perl:
        a.append(b"-P")
    elif extended:
        a.append(rng.choice([b"-E", b"-E", b"--extended-regexp"]))
    for _ in range(rng.choice([1, 1, 1, 2, 2, 3])):
        who = rng.choice([b"--grep", b"--grep", b"--grep", b"--author", b"--committer"])
        value = pattern(rng, who != b"--grep", True) if perl else marked_pattern(rng, who != b"--grep", extended) if rng.random() < 0.85 else pattern(rng, who != b"--grep")
        a.append(who + b"=" + value)
    for chance, more in ((0.2, [b"-i"]), (0.1, [b"--all-match"]), (0.1, [b"--invert-grep"]), (0.1, [b"-n%d" % rng.choice([1, 2, 3, 9])]), (0.1, [b"--no-mailmap"]), (0.15, [rng.choice([b"--expand-tabs=4", b"--no-expand-tabs", b"--expand-tabs=1"])]), (0.1, [b"--reverse"]), (0.1, [b"-p"]), (0.05, [b"-g"]), (0.05, [b"--graph"]), (0.05, [b"-z"]), (0.05, [b"--stat"])):
        if rng.random() < chance:
            a += more
    a += rng.choice([[], [], [b"--pretty=full"], [b"--pretty=fuller"], [b"--pretty=short"], [b"--pretty=medium", b"-s"]])
    rng.shuffle(a)
    return Query(a)


MARKED = "--colours" in sys.argv


def question(rng, n, *_):
    if MARKED or rng.random() < 0.15:
        return marked_question(rng, n)
    if build.everyday and rng.random() < 0.8:
        return everyday_question(rng, n)
    perl = rng.random() < 0.3
    a = [rng.choice([b"-Sfoo", b"-Sfoo", b"-Gfoo", b"-G.", b"-G.", b"-Gfoo$", b"-Sbar", b"-G}"])]
    for _ in range(pick(rng, [(8, 1), (4, 2), (1, 3)]) if rng.random() < 0.93 else 0):
        kind = rng.choice([b"--author", b"--author", b"--committer", b"--grep", b"--grep", b"--grep"])
        value = pattern(rng, kind != b"--grep", perl)
        a += [kind, value] if rng.random() < 0.2 else [kind + b"=" + value]
    if rng.random() < 0.08:   # two finds that begin together, or lie across each other: the longer one is marked
        w = rng.choice(PEOPLE).split(b" <")[0] if rng.random() < 0.3 else rng.choice(WORDS)
        for part in rng.sample([w, w[:3], w[1:], w[:2], w[2:5]], 2):
            a.append((b"--author=" if w in [x.split(b" <")[0] for x in PEOPLE] else b"--grep=") + part)
        a.append(b"--color=always")
    if perl:
        a.append(rng.choice([b"-P", b"-P", b"--perl-regexp"]))
    for chance, more in ((0.25, [b"-i"]), (0.03 if perl else 0.2, [rng.choice([b"-E", b"-F", b"-P", b"--basic-regexp", b"--extended-regexp", b"--fixed-strings"])]), (0.15, [b"--invert-grep"]), (0.15, [b"--all-match"]), (0.08, [rng.choice([b"--no-mailmap", b"--mailmap"])]),
                         (0.3, [b"--diff-filter=" + rng.choice([b"A", b"D", b"M", b"R", b"T", b"d", b"a", b"AM", b"AD", b"mr", b"Aa", b"A*", b"C", b"m", b"A*M", b"*D", b"acdmrtuxb", b"acdmrt"])]), (0.05, [b"--diff-filter=" + rng.choice([b"A", b"*M", b"acd", b"mrtuxb", b"M*"])]),
                         (0.7, [b"-n%d" % rng.choice([1, 1, 2, 3, 5, 9, 60])]), (0.15, [b"--skip=%d" % rng.randrange(6)]), (0.15, [b"--reverse"]), (0.05, [b"--first-parent"]), (0.04, [b"--no-merges"]), (0.04, [b"--merges", b"--first-parent"]),
                         (0.05, [b"--pickaxe-all"]), (0.05, [b"--no-renames"]), (0.04, [b"-C"]), (0.04, [b"--word-diff"]), (0.35 if perl else 0.2, [b"--color=always"]), (0.06, [rng.choice([b"--expand-tabs=4", b"--no-expand-tabs", b"--expand-tabs=1"])]), (0.03, [b"--since=@%d" % (START + rng.randrange(60))])):
        if rng.random() < chance:
            a += more
    a += rng.choice([[b"--format=%h %an %cn"], [b"--format=%h %aN %cE"], [b"--oneline"], [], [b"--format=%H", b"--name-status"], [b"--oneline", b"-p"], [b"--stat"], [b"--format="], [b"--format=", b"--name-only"], [b"--raw"], [b"--pretty=full"], [b"--pretty=fuller"], [b"--pretty=short"], [b"--pretty=raw"], [b"--pretty=medium", b"-s"]])
    rng.shuffle(a)
    # A value that stands alone has to stay behind its option.
    if any(x in (b"--author", b"--committer", b"--grep") for x in a):
        return question(rng, n)
    # On the way to `HEAD~9` each commit is read, and what it says should be known after that.
    back = b"HEAD~%d" % (1 + int(rng.random() ** 2 * n))
    a += rng.choice([[], [], [b"t%d" % rng.randrange(n)], [b"--all"], [b"t%d..HEAD" % rng.randrange(n)], [b"HEAD", b"^t%d" % rng.randrange(n)], [back + b".."], [back + b".."], [back + b"..HEAD~%d" % rng.randrange(3)], [back]])
    if rng.random() < 0.25:
        a += [b"--"] + rng.choice([[b"a"], [b"d", b"a/b"], [b"*.c"], [b":!a"], [b"n0", b"n1", b"a"], [b"*.x", b"*.t"]])
    return Query([x for x in a if b"\0" not in x])


def main():
    sys.argv = [sys.argv[0], "walks"] + [a for a in sys.argv[1:] if a != "--colours"]
    if "--seed" in sys.argv:
        at = sys.argv.index("--seed")
        sys.argv[at:at + 2] = ["--seeds", "%s:1000000000000" % sys.argv[at + 1]]
    o = options(__doc__, ("walks",))
    if "--queries" not in sys.argv:
        o.queries = 40
    o.time = o.time or 60
    walks.build, walks.question = build, question
    o.job = walks.walk_seed
    o.scratch = new_scratch("messages-")
    try:
        return summary(o, run_seeds(o))
    finally:
        import shutil
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
