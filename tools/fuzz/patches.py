#!/usr/bin/env python3
"""Hostile pairs of files in bulk: what is printed of them by `git log` and by the program has to be the same to the byte.

    patches.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N] [--commits N]
    patches.py --program P --replay FOLDER          asks for one saved difference again

Each repository has hundreds or thousands of commits, each of a few files. Nearly all of them are hits of -G^, so that one start of
git shows thousands of pairs. Files have few different lines, blank and indented ones, lines of many languages with rules in
`.gitattributes`, CR and NUL bytes, no newline at their end, or a great many lines; they turn into links and submodules and back, move
with and without changes, and have names that need quoting. Options, settings and the environment come from prints.py.

Each question is first asked with PICKAXE_NO_GIT=1. What the program would hand to git is then asked with git allowed. Of a
difference narrow.py leaves one commit, one file and few lines, and keeps them in a folder (--save, default ./fuzz-failures).

--native       leave out options and settings that are known to go to git
--watch-git    count the searches that start a git, by a git on the PATH that writes down when it is called
"""
import argparse
import os
import random
import re
import shutil
import subprocess
import sys
import time

import narrow
import prints
from common import Settings, base_env, find_git, new_scratch, pick, side_job
from compare import Tally, run_seeds
from gen_repo import EXEC, FILE, LINK, SUBMODULE
from languages import BROKEN_RULES, BROKEN_WORDS, LINES, OWN_RULES, OWN_WORDS

START = 1700000000
BLANKS = [b"", b"", b" ", b"\t", b"  ", b"    ", b"\t\t", b" \t", b"        "]
TOKENS = [b"a", b"b", b"c", b"foo", b"bar", b"{", b"}", b"x = 1", b"return", b"end", b"0", b"/*", b" */", b"e", b"ae"]
# Lines that look like parts of a patch, or could be taken for something else.
LIKE_A_PATCH = [b"--- a/x", b"+++ b/x", b"@@ -1 +1 @@", b"diff --git a/x b/x", b"-", b"+", b" ", b"--", b"++", b"\\ No newline at end of file", b"commit 0123456789012345678901234567890123456789", b"---", b"index 1..2",
                b"\x1b[31mred", b"\x01", b"\x7f", b"\x0c", b"\x0b", b"a\x00b", b"Binary files a and b differ"]
ALIKE = b"0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
ODD_LETTERS = [b"\xff", b"\xc3", b"\xc3\xbc", b"\xe6\x97\xa5\xe6\x9c\xac", b"\xf0\x9f\x98\x80", b"\xe2\x82", b"\xed\xa0\x80", b"\xef\xbb\xbf", b"\xc0\xaf", b"caf\xe9", b"\xe2\x80\xa8"]
FOLDERS = [b"", b"", b"", b"src/", b"src/", b"src/a/b/", b"lib/", b"a b/", b"src/util/", b"d\xc3\xa9p/", b"tab\there/", b"q\"uo/", b"\xe6\x97\xa5\xe6\x9c\xac/", b"x" * 70 + b"/", (b"deep" * 12 + b"/") * 5]
LATIN = b"lat\xe9/"   # a folder that is not UTF-8 is a reason for the program to leave the whole repository to git
STEMS = [b"f", b"f", b"f", b"main", b"with blank", b" leading", b"quo\"te", b"back\\slash", b"tab\tin", b"new\nline", b"\x01control\x7f", b"caf\xc3\xa9", b"lat\xe9in", b"\xe6\x97\xa5\xe6\x9c\xac\xe8\xaa\x9e", b"e\xcc\x81combining",
         b"\xf0\x9f\x98\x80", b"-dash", b"--", b"a => b", b"{x", b"y}", b"bell\x07", b"it's", b"$x", b"*", b"[a]", b"n" * 120, b"\xc3\xbc" * 60, b"\xef\xbc\xa1wide", b"trailing ", b"..x", b"a,b", b"soft\xc2\xadhyphen", b"zero\xe2\x80\x8bwidth"]
ENDS = [b"", b"", b".c", b".txt", b".x", b".n", b".bin", b".C", b" ", b".tar.gz"]
MESSAGES = [b"m", b"change", b"", b"subject\n\nbody\n", b"two\nlines", b"s\n\n\n\nfar\n\n\n", b"\n\nlate", b"  indented\n\n  body  \n", b"trailing\n\n---\n a | 1 +\n", b"tr\n\nSigned-off-by: A <a@example.com>\n", b"m\xc3\xbc\xc3\xbc", b"lat\xe9", b"tab\there\n\n\tx\n", b"[PATCH] x"]
PEOPLE = [b"A <a@example.com>", b"A <a@example.com>", b"Bob <bob@example.com>", b"J\xc3\xbcrgen <j@example.com>"]


class File:
    """One version of a file: its lines, and whether the last one ends."""
    __slots__ = ("mode", "lines", "ended", "kind", "data")

    def __init__(self, mode, lines, ended=True, kind="few"):
        self.mode, self.lines, self.ended, self.kind = mode, lines, ended, kind
        self.data = b"\n".join(lines) + (b"\n" if ended and lines else b"")

    def but(self, **changed):
        return File(**{**{k: getattr(self, k) for k in ("mode", "lines", "ended", "kind")}, **changed})


class Pairs:
    """Draws files and changes them."""

    def __init__(self, rng, small):
        self.rng, self.small, self.serial, self.large = rng, small, 0, False
        self.kinds = [(10, "few"), (8, "blank"), (12, "blocks"), (9, "numbers"), (16, "language"), (4, "words"), (4, "cr"), (4, "nul"), (1.5, "empty"), (2.5, "long"), (0.6 if small else 1.5, "many"), (3, "bytes"), (2.5, "patch"), (4, "alike")]
        if rng.random() < 0.5:   # a repository that is mostly about one thing
            self.kinds.append((60, rng.choice(["few", "blank", "blocks", "numbers", "language", "cr", "nul", "bytes", "alike"])))
        self.letters = rng.sample(TOKENS, rng.choice([2, 3, 4]))
        self.folders = FOLDERS + [LATIN] * (rng.random() < 0.04)

    # -- lines --------------------------------------------------------------------------------------------------

    def line(self, kind):
        rng = self.rng
        if kind == "few":
            return rng.choice(self.letters)
        if kind == "blank":
            return rng.choice(BLANKS) + (rng.choice(self.letters) if rng.random() < 0.55 else b"")
        if kind == "numbers":
            return b"%d" % rng.randrange(10000)
        if kind in LINES:
            x = rng.choice(LINES[kind][1])
            r = rng.random()
            if r < 0.1:
                x = rng.choice(BLANKS) + x
            elif r < 0.14:
                x = x[:rng.randrange(len(x) + 1)]
            elif r < 0.18:
                x += rng.choice(BLANKS + [b"\r", b" " * 60 + b"x", b" x" * 50, b"\xc3\xbc" * 40])
            elif r < 0.3:
                x = b"%s %d" % (x, rng.randrange(20))
            elif r < 0.32:
                x = x.swapcase()
            return x
        if kind == "words":
            return b" ".join(rng.choice(TOKENS) for _ in range(rng.randrange(9)))
        if kind == "cr":
            return rng.choice(self.letters) + rng.choice([b"\r", b"\r", b"", b"\r\r", b"\rx", b" \r"])
        if kind == "long":
            return pick(rng, [(3, bytes([rng.choice(b"ab_ ")]) * rng.randint(70, 90) + rng.choice([b"", b"x", b"\xc3\xbc"])), (2, b"word " * rng.randint(100, 2000)), (0.3, b"%d" % rng.randrange(10) * rng.randint(20000, 150000)), (4, rng.choice(self.letters))])
        if kind == "bytes":
            return b"".join(rng.choice(ODD_LETTERS + TOKENS[:4]) for _ in range(rng.randrange(6))) if rng.random() < 0.7 else rng.randbytes(rng.randrange(30)).replace(b"\n", b"").replace(b"\0", b"" if rng.random() < 0.9 else b"\0")
        if kind == "alike":   # the same for some 24 bytes, and another end
            return ALIKE[:rng.randint(22, 27) if rng.random() < 0.8 else rng.choice([7, 8, 9, 15, 16, 17, 31, 32, 33, 48])] + rng.choice([b"", b"", b"x", b"y", b" ", b"\r", b"\xff"] + [b"\0", b"\0\0"] * (rng.random() < 0.02))
        if kind == "patch":
            return rng.choice(LIKE_A_PATCH) if rng.random() < 0.6 else rng.choice(self.letters)
        return rng.choice(TOKENS)

    def block(self, depth=0):
        """Lines as in a program: heads, indented bodies, blank lines between. Where a group may slide, its indentation decides."""
        rng = self.rng
        step = rng.choice([b"\t", b"    ", b"  "])
        out = [step * depth + rng.choice([b"int f%d(void)" % rng.randrange(5), b"if (x)", b"for x in y:", b"def f%d():" % rng.randrange(5), b"/* note */", b"{"])]
        for _ in range(rng.randint(1, 4)):
            r = rng.random()
            if r < 0.25 and depth < 4:
                out += self.block(depth + 1)
            elif r < 0.45:
                out.append(rng.choice([b"", b"", step * depth, step * (depth + 1)]))
            else:
                out.append(step * (depth + 1) + rng.choice([b"x = %d;" % rng.randrange(4), b"return;", b"foo();", b"a b", b"}", b"end"]))
        if rng.random() < 0.7:
            out.append(step * depth + rng.choice([b"}", b"end", b"}", b"};"]))
        if rng.random() < 0.6:
            out.append(b"")
        return out

    def lines(self, kind, n):
        if kind == "blocks":
            out = []
            while len(out) < n:
                out += self.block()
            return out
        if kind == "numbers":
            first = self.rng.randrange(50)
            return [b"%d" % (first + i) for i in range(n)]
        return [self.line(kind) for _ in range(n)]

    def kind(self):
        kind = pick(self.rng, self.kinds)
        return self.rng.choice(list(LINES)) if kind == "language" else kind

    def new(self, kind=None):
        rng = self.rng
        kind = kind or self.kind()
        n = pick(rng, [(1, 0), (3, 1), (3, 2), (6, rng.randint(3, 9)), (8, rng.randint(10, 40)), (3, rng.randint(40, 120)), (0.4, rng.randint(120, 600))])
        if kind == "empty":
            return File(FILE, [], True, kind)
        if kind == "many":   # a small number of different lines makes git's search give up early, many different ones do not
            n = rng.randint(1000, 4000) if rng.random() < (0.3 if self.large else 0.9) else rng.randint(4000, 40000 if self.large else 25000)
            few = rng.choice([2, 40, 100000, 0])
            if few:
                lines = [b"%d" % rng.randrange(few) for _ in range(n)]
            elif rng.random() < 0.5:   # no line twice
                lines = [b"line %d" % i for i in range(n)]
            else:   # one text over and over
                part = self.lines("blocks", rng.randint(3, 60))
                lines = (part * (n // len(part) + 1))[:n]
        else:
            lines = self.lines("few" if kind == "nul" else kind, n)
        if kind == "nul":
            lines = self.with_nul(lines)
        return File(pick(rng, [(12, FILE), (1, EXEC)]), lines, rng.random() < 0.88, kind)

    def with_nul(self, lines):
        """A NUL near the byte up to which git looks for one, or anywhere."""
        rng = self.rng
        if rng.random() < 0.6:
            at = 8000 + rng.choice([-2, -1, 0, 1, 2, 300, -300])
            head, size = [], 0
            while size < at - 60:
                head.append(b"line %d" % len(head) if rng.random() < 0.9 else b"x" * 50)
                size += len(head[-1]) + 1
            return head + [b"-" * (at - size) + b"\0"] + lines
        lines = list(lines)
        lines.insert(rng.randrange(len(lines) + 1), rng.choice([b"\0", b"a\0b", b"\0" * 20]))
        return lines

    # -- changes ------------------------------------------------------------------------------------------------

    def edit(self, f):
        """The next version of a file."""
        rng, lines, ended = self.rng, list(f.lines), f.ended
        many = len(lines) > 1000
        if many and rng.random() < 0.6:
            return f.but(lines=self.torn(lines) if rng.random() < 0.3 else self.touched(lines))
        for _ in range(pick(rng, [(5, 1), (3, 2), (2, rng.randint(3, 6)), (0.6 if not many else 4, rng.randint(7, 40))])):
            n = len(lines)
            a = rng.randrange(n + 1)
            k = min(n - a, pick(rng, [(5, 1), (3, 2), (3, rng.randint(3, 8)), (1, rng.randint(9, 40)), (0.5 if many else 0, rng.randint(40, 2000))]))
            what = pick(rng, [(6, "insert"), (6, "delete"), (6, "replace"), (6, "double"), (3, "double elsewhere"), (4, "move"), (3, "swap"), (2.5, "indent"), (3, "blank line"), (4, "spaced"), (2, "end"), (0.7, "cr"),
                              (0.7, "all"), (0.7, "shuffle"), (0.4, "empty"), (0.5, "nul"), (0.7, "new"), (0.5, "tail blanks"), (1, "block of another"), (0.4, "reverse"), (7, "within"), (1.5, "flow"),
                              (0.4, "many blanks"), (0.3, "far right"), (0.5, "double a lot")])
            if what == "insert":
                lines[a:a] = self.lines(self.like(f), rng.choice([1, 1, 2, 3, 7]))
            elif what == "delete":
                del lines[a:a + k]
            elif what == "replace":
                lines[a:a + k] = self.lines(self.like(f), rng.choice([k, k, k + 1, 1]))
            elif what == "double":   # what was added can lie at several places
                lines[a + k:a + k] = lines[a:a + k] * rng.choice([1, 1, 1, 2, 3])
            elif what == "within":
                for i in rng.sample(range(a, min(n, a + 12)), min(n - a, 12, rng.choice([1, 1, 2, 3, 8]))):
                    lines[i] = self.within(lines[i])
            elif what == "flow":   # the same words in lines of another length
                text = b" ".join(lines[a:a + k + 2]).split(b" ")
                per = rng.randint(1, 9)
                lines[a:a + k + 2] = [b" ".join(text[i:i + per]) for i in range(0, len(text), per)]
            elif what == "double a lot":   # git tries a hundred places for a group and no more
                k = rng.randint(85, 130)
                lines[a:a] = (lines[a:a + k] or [b"x"]) * rng.choice([1, 2])
            elif what == "many blanks":   # and counts twenty blank lines at most
                lines[a:a] = [rng.choice(BLANKS)] * rng.randint(17, 23)
            elif what == "far right":   # nor does it look further to the right than column 200
                step = rng.choice([b" " * rng.randint(196, 204), b"\t" * 25, b"\t" * 24 + b" " * 7])
                lines[a:a + k] = [step + x for x in lines[a:a + k]]
            elif what == "double elsewhere":
                b = rng.randrange(n + 1)
                lines[b:b] = lines[a:a + k]
            elif what == "move":
                part = lines[a:a + k]
                del lines[a:a + k]
                b = rng.randrange(len(lines) + 1)
                lines[b:b] = part
            elif what == "swap":
                lines[a:a + 2 * k] = lines[a + k:a + 2 * k] + lines[a:a + k]
            elif what == "indent":
                step = rng.choice([b"\t", b"  ", b"    "])
                lines[a:a + k] = [x[len(step):] if x.startswith(step) else step + x for x in lines[a:a + k]]
            elif what == "blank line":
                if a < n and not lines[a].strip():
                    del lines[a]
                else:
                    lines[a:a] = [rng.choice(BLANKS)] * rng.choice([1, 1, 2])
            elif what == "spaced":   # the distance decides whether hunks are joined
                step = rng.choice([1, 2, 3, 4, 5, 6, 7, 8, 9, 13, 21])
                for i in range(a, min(n, a + step * rng.randint(2, 6)), step):
                    lines[i] = self.line(self.like(f)) if rng.random() < 0.9 else lines[i] + b"x"
            elif what == "end":
                ended = not ended
            elif what == "cr":
                lines = [x[:-1] if x.endswith(b"\r") else x + b"\r" for x in lines] if rng.random() < 0.5 else [x + b"\r" if a <= i < a + k else x for i, x in enumerate(lines)]
            elif what == "all":
                lines = [x + b"x" for x in lines]
            elif what == "shuffle":
                part = lines[a:a + 30]
                rng.shuffle(part)
                lines[a:a + 30] = part
            elif what == "empty":
                lines = []
            elif what == "nul":
                lines = [x.replace(b"\0", b"") for x in lines] if any(b"\0" in x for x in lines[:2000]) else self.with_nul(lines)
            elif what == "new":
                lines = self.new(f.kind).lines
            elif what == "tail blanks":
                lines[a:a + k] = [x + rng.choice([b" ", b"\t", b""]) for x in lines[a:a + k]]
            elif what == "block of another":
                lines[a:a] = self.lines(self.kind(), rng.randint(1, 5))
            elif what == "reverse":
                lines[a:a + 20] = lines[a:a + 20][::-1]
        return f.but(lines=lines, ended=ended)

    def within(self, line):
        """The same line with a word or a blank changed, moved, doubled or gone."""
        rng = self.rng
        parts = [x for x in re.split(rb"(\s+|\w+)", line) if x]
        for _ in range(rng.choice([1, 1, 2, 3])):
            a = rng.randrange(len(parts) + 1)
            what = rng.randrange(7)
            if what == 0:
                parts[a:a] = [rng.choice(TOKENS + [b" ", b"\t", b"  ", b" \r"] + ODD_LETTERS[:5])]
            elif what == 1:
                del parts[a:a + rng.choice([1, 1, 2])]
            elif what == 2:
                parts[a:a + 1] = [rng.choice(TOKENS)]
            elif what == 3:
                parts[a:a] = parts[a:a + rng.choice([1, 2, 4])]
            elif what == 4 and parts:
                b = rng.randrange(len(parts))
                parts[b], parts[-1] = parts[-1], parts[b]
            elif what == 5 and a < len(parts) and parts[a]:   # one letter of a word
                k = rng.randrange(len(parts[a]))
                parts[a] = parts[a][:k] + rng.choice([b"", b"x", b"a", b" "]) + parts[a][k + 1:]
            else:
                parts = [x if x.strip() else rng.choice([b" ", b"  ", b"\t"]) for x in parts]
        return b"".join(parts).replace(b"\n", b"")

    def torn(self, lines):
        """Hundreds of changes with some 20 lines between them that are the same: from 256 on git's search takes the first way that
        looks good."""
        rng, out, at = self.rng, [], 0
        few = len(set(lines[:500])) < 60
        while at < len(lines):
            k = rng.choice([1, 5, 15, 19, 20, 21, 22, 25, 40])
            out += lines[at:at + k]
            at += k + rng.choice([0, 1, 1, 2, 3])
            out += [rng.choice(lines) if few or rng.random() < 0.7 else b"new%d" % rng.randrange(99) for _ in range(rng.choice([0, 1, 1, 2, 3]))]
        return out

    def touched(self, lines):
        """A few places far from each other, in each of them two or three changes with one to three lines between."""
        rng, out, at = self.rng, [], 0
        places = sorted(rng.randrange(len(lines)) for _ in range(rng.choice([1, 2, 2, 3, 5, 12])))
        for place in places + [rng.choice([0, len(lines) - 1])] * (rng.random() < 0.2):
            for _ in range(rng.choice([1, 2, 2, 2, 3])):
                if place < at:
                    place = at
                out += lines[at:place]
                gone = pick(rng, [(5, 1), (3, 0), (2, 2), (1, 3), (0.5, rng.randint(4, 300))])
                near = lines[max(0, place - 4):place + 5] or [b""]
                new = pick(rng, [(5, 1), (3, 0), (2, 2), (1, 3), (0.5, rng.randint(4, 300))]) if gone else rng.choice([1, 1, 2, 3, 30])
                out += [rng.choice(near) if rng.random() < 0.5 else rng.choice([b"", b"}", b"new", b"new %d" % rng.randrange(9), rng.choice(lines)]) for _ in range(new)]
                at = place + gone
                place = at + rng.choice([1, 1, 2, 3, 3, 4, 6, 7, 8])
        return out + lines[at:]

    def like(self, f):
        return "few" if f.kind in ("nul", "empty") else "numbers" if f.kind == "many" else f.kind

    # -- names --------------------------------------------------------------------------------------------------

    def name(self, kind):
        rng = self.rng
        self.serial += 1
        end = LINES[kind][0] if kind in LINES and rng.random() < 0.9 else rng.choice(ENDS)
        stem = rng.choice(STEMS if rng.random() < 0.5 else STEMS[:3])
        return rng.choice(self.folders if rng.random() < 0.4 else self.folders[:7]) + stem + rng.choice([b"", b"%d" % self.serial, b"%d" % rng.randrange(30)]) + end


class History:
    """Commits that change a few files each: `steps` has for each the files that differ, {path: (before, after)}."""

    def __init__(self, rng, count, large=False):
        self.rng, self.pairs = rng, Pairs(rng, count > 1200)
        if large:   # little but files of thousands of lines
            self.pairs.large = True
            self.pairs.kinds = [(8, "many"), (1, "blocks"), (1, "few")]
        self.steps, self.parents = [], []
        self.files = {}
        most = rng.choice([4, 12, 40, 150])
        states, since = {}, 0
        for i in range(count):
            before = dict(self.files)
            for _ in range(pick(rng, [(5, 1), (4, 2), (3, 3), (1, rng.randint(4, 12))]) if i else rng.randint(1, 6)):
                self.change(most)
            self.steps.append({p: (before.get(p), self.files.get(p)) for p in {**before, **self.files} if before.get(p) is not self.files.get(p)})
            # A merge of something older: git shows it only with --first-parent and the like.
            other = rng.randrange(max(0, i - 30), i - 1) if i > 3 and rng.random() < 0.015 else None
            self.parents.append(([i - 1] if i else []) + ([other] if other is not None else []))

    def put(self, path, f):
        """No file may be where a folder is wanted, nor the other way round."""
        parts = path.split(b"/")
        for i in range(1, len(parts)):
            self.files.pop(b"/".join(parts[:i]), None)
        for p in [p for p in self.files if p.startswith(path + b"/")]:
            del self.files[p]
        self.files[path] = f

    def change(self, most):
        rng, pairs, files = self.rng, self.pairs, self.files
        names = list(files)
        full = len(names) >= most
        what = pick(rng, [(40, "edit"), (3 if full else 14, "add"), (12 if full else 5, "go"), (4, "mode"), (3, "edit and mode"), (3, "type"), (5, "move"), (6, "move and edit"), (3, "several"), (2, "copy"), (1.5, "swap names"),
                          (1.5, "folder moves"), (1, "add empty"), (0.4, "all go"), (1.5, "replace")]) if names else "add"
        p = rng.choice(names) if names else b""
        f = files.get(p)
        plain = f is not None and f.mode in (FILE, EXEC)
        if what in ("edit", "edit and mode") and plain:
            g = pairs.edit(f)
            self.put(p, g.but(mode=EXEC + FILE - f.mode) if what != "edit" else g)
        elif what == "mode" and plain:
            self.put(p, f.but(mode=EXEC + FILE - f.mode))
        elif what == "add" or what == "add empty":
            f = pairs.new("empty" if what == "add empty" else None)
            self.put(pairs.name(f.kind), f)
        elif what == "go":
            del files[p]
        elif what == "all go":
            files.clear()
        elif what == "type" or not plain:
            to = rng.choice([FILE, LINK, LINK, SUBMODULE])
            self.put(p, File(LINK, [rng.choice([b"foo", b"../a/b", b"x\ny", b"\xc3\xbc", b"a" * 200, b"target %d" % rng.randrange(9)])], rng.random() < 0.1, "words") if to == LINK
                     else File(SUBMODULE, [b"%040x" % rng.choice([rng.getrandbits(160), 1, 2])], False) if to == SUBMODULE else pairs.new())
        elif what in ("move", "move and edit", "copy", "replace"):
            q = pairs.name(f.kind)
            if what != "copy":
                files.pop(p, None)
            if what == "replace":   # one goes and one that has nothing to do with it comes
                f = pairs.new()
            self.put(q, pairs.edit(f) if what == "move and edit" or what == "copy" and rng.random() < 0.5 else f)
        elif what == "several":   # more than one that it could have come from
            near = [f] + [pairs.edit(f) for _ in range(rng.randint(1, 3))]
            q = [pairs.name(f.kind) for _ in near]
            if rng.random() < 0.5:
                for path, g in zip(q, near):
                    self.put(path, g)
            else:
                files.pop(p, None)
                for path, g in zip(q, near):
                    self.put(path, pairs.edit(g) if rng.random() < 0.5 else g)
        elif what == "swap names" and len(names) > 1:
            q = rng.choice(names)
            files[p], files[q] = files[q], files[p]
        elif what == "folder moves" and b"/" in p:
            folder = p.rpartition(b"/")[0]
            to = rng.choice([b"moved%d" % rng.randrange(9), folder + b"/in", folder.rpartition(b"/")[0] or b"up", b"src/a/moved"])
            for q in [q for q in names if q.startswith(folder + b"/")]:
                g = files.pop(q)
                self.put(to + q[len(folder):], pairs.edit(g) if g.mode in (FILE, EXEC) and rng.random() < 0.3 else g)

    # -- into git -----------------------------------------------------------------------------------------------

    def stream(self):
        """What `git fast-import` reads."""
        rng, out = self.rng, []

        def quoted(path):
            return b'"' + b"".join(b"\\%03o" % c if c < 32 or c > 126 or c in b'"\\' else bytes([c]) for c in path) + b'"'
        for i, step in enumerate(self.steps):
            message = rng.choice(MESSAGES) if rng.random() < 0.3 else b"m%d" % i
            who = rng.choice(PEOPLE)
            out.append(b"commit refs/heads/main\nmark :%d\nauthor %s %d +0000\ncommitter %s %d +0000\ndata %d\n%s\n" % (i + 1, who, START + i * 60, who, START + i * 60, len(message), message))
            for n, parent in enumerate(self.parents[i]):
                out.append(b"%s :%d\n" % (b"merge" if n else b"from", parent + 1))
            for path, (_, new) in sorted(step.items(), key=lambda x: x[1][1] is not None):   # first those that go: they may be in the way
                if new is None:
                    out.append(b"D %s\n" % quoted(path))
                elif new.mode == SUBMODULE:
                    out.append(b"M 160000 %s %s\n" % (new.lines[0], quoted(path)))
                else:
                    out.append(b"M %o inline %s\ndata %d\n%s\n" % (new.mode, quoted(path), len(new.data), new.data))
        return b"".join(out)

    def size(self, q):
        """About how many commits and files a question shows, for the tally at the end. Of those with paths or other tips nothing is said."""
        look = next(g[0] for g in q.groups if g[0][:2] in (b"-S", b"-G"))
        if look not in self.sizes:
            text, commits = look[2:], []
            for step, parents in zip(self.steps, self.parents):
                n = sum(1 for a, b in step.values() if (a.data if a else b"") != (b.data if b else b"") and
                        (look[:2] == b"-G" or (a.data.count(text) if a else 0) != (b.data.count(text) if b else 0)))
                if n and len(parents) < 2:
                    commits.append(n)
            self.sizes[look] = commits[::-1]
        most = [int(a[2:]) for g in q.groups for a in g if a[:2] == b"-n"]
        commits = self.sizes[look][:most[-1]] if most else self.sizes[look]
        return (0, 0) if q.paths or q.revs else (len(commits), sum(commits))

    sizes = None


def build(o, rng, root):
    """The repository, and what is in it."""
    large = rng.random() < (1 if o.large else 0.12)
    count = o.commits or (rng.randint(40, 150) if large else pick(rng, [(3, rng.randint(100, 400)), (3, rng.randint(400, 1200)), (1, rng.randint(1200, 3000))]))
    h = History(rng, count, large)
    h.sizes = {}
    env = base_env(o.git)
    top = os.path.join(root, "r")
    for d in ("objects/info", "objects/pack", "refs/heads", "info"):
        os.makedirs(os.path.join(top, ".git", d))
    for name, text in (("HEAD", "ref: refs/heads/main\n"), ("config", narrow.CONFIG)):
        with open(os.path.join(top, ".git", name), "w") as f:
            f.write(text)
    marks = os.path.join(root, "marks")
    r = subprocess.run([o.git, "fast-import", "--quiet", "--force", "--date-format=raw-permissive", "--export-marks=" + marks], env=env, cwd=top, input=h.stream(), capture_output=True)
    if r.returncode:
        raise RuntimeError("git fast-import ends with %d: %s" % (r.returncode, r.stderr.decode(errors="replace")[:500]))
    with open(marks) as f:
        ids = dict(x.split() for x in f)
    h.line = [ids[":%d" % (i + 1)].encode() for i in range(count)][::-1]
    if rng.random() < 0.4:   # other chains of differences, each file against its other versions
        side_job([o.git, "repack", "-adfq", "--depth=%d" % rng.choice([1, 5, 50]), "--window=%d" % rng.choice([3, 10])], env, top, b"", 300)
    if count < 500 and rng.random() < 0.3:   # each object a file of its own
        packs = os.path.join(top, ".git/objects/pack")
        aside = [os.path.join(root, n) for n in os.listdir(packs)]
        for path in aside:
            shutil.move(os.path.join(packs, os.path.basename(path)), path)
        for path in aside:
            if path.endswith(".pack"):
                with open(path, "rb") as f:
                    side_job([o.git, "unpack-objects", "-q"], env, top, f.read(), 300)
    if rng.random() < 0.3:
        side_job([o.git, "commit-graph", "write", "--reachable"] + (["--changed-paths"] if rng.random() < 0.5 else []), env, top, b"", 60)
    return h


def attributes(rng, languages=True):
    """Rules for the files of the languages, right and wrong ones, and settings that belong to them."""
    if rng.random() < 0.25:
        return b"", []
    out, extra = [], []
    for name, (end, _) in LINES.items():
        if name != "default" and rng.random() < 0.85:
            out.append(b"*%s diff=%s" % (end, (name if rng.random() < 0.95 else rng.choice(list(LINES))).encode()))
    if rng.random() < 0.03:
        out.append(b"\"with blank*\" -diff")
    for _ in range(rng.choice([0, 0, 1, 2, 4])):
        what = rng.choice([b"* diff=" + rng.choice(list(LINES)).encode(), b"*.txt -diff", b"*.x diff", b"*.n binary", b"src/** -diff", b"*.bin diff", b"*.c !diff", b"src/* diff", b"[attr]made -diff\n*.txt made", b"* diff",
                           b"*.txt diff=own", b"*.c diff=own", b"* diff=own", b"*.py diff=own", b"*.txt diff=nobody", b"lib/** diff=own2", b"*.c text eol=crlf", b"* whitespace=-trailing-space", b"* whitespace=trail,space", b"*.c whitespace=cr", b"*.txt whitespace=tabwidth=3,-indent", b"* -whitespace", b"* whitespace", b"*.x whitespace=nope", b"*.py whitespace=tabwidth=0", b"*.C -text", b"f* diff=cpp",
                           b"*.md -diff", b"*.txt diff=default", b"*.x diff=set", b"*.x diff="])
        out.insert(rng.randrange(len(out) + 1), what)
    if rng.random() < 0.5:
        for driver in ("own", "own2", rng.choice(list(LINES))):
            if rng.random() < 0.35:
                extra.append(("diff.%s.wordRegex" % driver, rng.choice(OWN_WORDS if rng.random() < 0.98 else BROKEN_WORDS)))
            kind = rng.random()
            if kind < 0.6:
                extra.append(("diff.%s.%s" % (driver, rng.choice(["xfuncname", "xfuncname", "funcname"])), rng.choice(OWN_RULES if rng.random() < 0.97 else BROKEN_RULES)))
            elif kind < 0.75:
                extra.append(("diff.%s.binary" % driver, rng.choice(["true", "false", "auto"])))
            elif kind < 0.85:
                extra.append(("diff.%s.algorithm" % driver, rng.choice(prints.ALGORITHMS)))
            elif kind < 0.88:
                extra.append(("diff.%s.textconv" % driver, rng.choice(["tr a-z A-Z <", "wc -c <"])))
            elif kind < 0.91:
                extra.append(("diff.%s.command" % driver, "echo"))
    if not languages:   # those that say only whether a file is a text
        out = [x for x in out if b"diff=" not in x]
        extra = []
    return b"\n".join(out) + b"\n" if out else b"", extra


def question(o, rng, h, rules):
    stays, wrong = (0, 0) if o.native else (0.05, 0.01)
    groups = [prints.look(rng)] + prints.looks(rng) + prints.shown(rng, stays, wrong)
    for chance, option in ((0.12, b"-n%d" % pick(rng, [(3, rng.randint(1, 9)), (2, rng.randint(10, len(h.line)))])), (0.05, b"--reverse"), (0.05, b"--first-parent"), (0.02, b"--no-merges"), (0.02, b"--skip=%d" % rng.randrange(50))):
        if rng.random() < chance:
            groups.append([option])
    if rng.random() < 0.6:
        rng.shuffle(groups)
    revs, paths = [], []
    if rng.random() < 0.1:
        a, b = sorted(rng.sample(range(len(h.line)), 2))
        revs = rng.choice([[h.line[a]], [h.line[b] + b".." + h.line[a]], [b"--all"], [b"HEAD~%d" % a]])
    if rng.random() < 0.1:
        names = sorted({p for s in rng.sample(h.steps, min(9, len(h.steps))) for p in s})
        paths = rng.sample(names, min(len(names), rng.randint(1, 4))) if rng.random() < 0.5 else rng.choice([[b"src"], [b"src", b"lib"], [b"*.c", b"*.txt"], [b":!src"], [b"."], [b"f*"]])
        if rng.random() < 0.3:
            groups.append([b"--full-diff"])
    text, extra = rules
    items = prints.settings(rng, 0.8 if o.native else 0.45)
    return prints.in_pager(rng, prints.Question(groups, revs, paths, extra + items, text, prints.variables(rng), pick(rng, [(8, "work tree"), (1, "git's index"), (1, "info folder")])))


def patch_seed(o, seed, deadline):
    rng, tally, reports = random.Random("patches%d" % seed), Tally(), []
    root = os.path.join(o.scratch, "p%d" % seed)
    try:
        h = build(o, rng, root)
        tally["repositories"] += 1
        both = narrow.Both(o, root, "r", h.line)
        switches = Settings(random.Random("settings%d" % seed), o.set)
        for i in range(o.queries):
            if i % 5 == 0:
                rules = attributes(rng, not o.no_languages)
            q = question(o, rng, h, rules)
            narrow.compare(both, q, rng.random() < 0.5, switches.next(), tally, reports, "patch%d-%d" % (seed, i), h.size)
            if deadline and time.time() > deadline or len(reports) >= min(5, o.keep_going):
                break
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return tally, reports


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    narrow.options(p)
    p.add_argument("--seed", type=int, help="the first of the seeds")
    p.add_argument("--commits", type=int)
    p.add_argument("--large", action="store_true", help="only repositories with files of thousands of lines")
    p.add_argument("--replay", metavar="FOLDER")
    o = narrow.ready(p.parse_args(), "patches")
    if o.replay:
        return narrow.replay(o)
    if o.seed is not None:
        o.seeds = "%d:1000000000000" % o.seed
    o.job, o.scratch = patch_seed, new_scratch("patches-")
    try:
        narrow.beside(o)
        return narrow.summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
