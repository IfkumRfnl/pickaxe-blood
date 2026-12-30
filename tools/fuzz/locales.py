#!/usr/bin/env python3
"""Upper and lower case, classes and the borders of letters in many languages: -i, -G, -S and --pickaxe-regex, with the language
drawn anew for each question. Which letters are the two cases of one is a matter of the locale (in Turkish i and I are not), and
so is what counts as one letter at all.

    locales.py --program P [--git G] [--locpath DIR] [--time SECONDS] [--seed N]

DIR is what LOCPATH is set to: a folder of compiled locales, named like tr_TR.UTF-8. Names that no system has are drawn as well,
and all ways to give one: LC_ALL, LC_CTYPE, LANG and two that disagree. Each commit changes one line, so a difference says which.
"""
import argparse
import collections
import os
import random
import re
import shutil
import sys
import time

import gen_repo
from common import base_env, find_git, new_scratch, pick, quote_all, run

LETTERS = ["i", "I", "\u0131", "\u0130", "i\u0307", "I\u0307", "s", "S", "\u017f", "\u00df", "\u1e9e", "ss", "SS", "k", "K", "\u212a", "\u00e5", "\u00c5", "\u212b", "A\u030a", "\u03c3", "\u03c2", "\u03a3", "\u00fc", "\u00dc", "u\u0308",
           "\u00e9", "\u00c9", "\u044f", "\u042f", "\u0451", "\u0401", "\u01c5", "\u01c4", "\u01c6", "\ufb01", "\ufb03", "\u0149", "\u01f0", "\u0390", "\u1f80", "\u1f88", "\u65e5", "\u672c", "\uff21", "\uff41", "\U00010400", "\U00010428",
           "\u00aa", "\u00b5", "\u03bc", "\u039c", "\u0e01", "\u0967", "1", "_", "-", " ", "\t", "\u00a0", "\u3000", "\u200b", ".", "\u2019", "\U0001f600"]
WORDS = ["installation", "INSTALLATION", "\u0130nstall", "diyarbak\u0131r", "D\u0130YARBAKIR", "file", "FILE", "Title", "strasse", "STRA\u00dfE", "\u03c3\u03bf\u03c6\u03cc\u03c2", "\u03a3\u039f\u03a6\u039f\u03a3", "m\u00fcller", "M\u00dcLLER", "istanbul", "Istanbul", "x1", "K\u0131z", "int i", "IF (I)"]
RAW = [b"\xfc", b"\xdc", b"\xfd", b"\xdd", b"\xf0", b"\xe9", b"\xc3", b"\xff", b"\xc4\xb1", b"\xa4\xa2", b"\xc6\xfc", b"\xed\xa0\x80", b"\xf5"]    # Latin-1, Latin-5, EUC-JP, and nothing at all
SETS = ["[a-z]", "[A-Z]", "[[:lower:]]", "[[:upper:]]", "[[:alpha:]]", "[[:alnum:]]", "[^a-z]", "[[:space:]]", "[[:punct:]]", "\\w", "\\W", ".", "[iI]", "[\u0131\u0130]", "[\u00fc]", "[^\u00fc]", "[h-j]", "[H-J]", "\\b", "\\<", "\\>", "[[:digit:]]", "[a-\u00ff]", "[[=e=]]", "[[.i.]]"]
NOTHING = ["", "nonsense", "tr", "tr_TR", "tr_TR.utf8", "tr_TR.UTF-8@x", "TR_tr.UTF-8", "turkish", "az_AZ.UTF-8", "ku_TR.UTF-8", "tt_RU.UTF-8", "crh_UA", "en_US", "POSIX", "C", "C.UTF-8", "C.utf8", "de_DE@euro", "a/b", "./x", "zz_ZZ.UTF-8", "en_US.ISO-8859-1"]


def text(rng):
    out = b""
    for _ in range(rng.choice([1, 2, 3, 5])):
        out += rng.choice(WORDS).encode() if rng.random() < 0.45 else rng.choice(RAW) if rng.random() < 0.12 else rng.choice(LETTERS).encode()
        out += rng.choice([b"", b"", b" "])
    return out


def turned(rng, s):
    """The same in the other case, by the rules of one language or another."""
    t = s.decode("utf-8", "surrogateescape")
    t = rng.choice([t.upper, t.lower, t.swapcase, t.title, lambda: t.replace("i", "\u0130").replace("\u0131", "I").upper(), lambda: t.replace("I", "\u0131").replace("\u0130", "i").lower()])()
    return t.encode("utf-8", "surrogateescape")


def pattern(rng, lines):
    line = rng.choice(lines)
    a = rng.randrange(len(line) + 1)
    part = line[a:a + rng.choice([1, 2, 3, 5, 9])] if rng.random() < 0.6 else rng.choice(WORDS).encode()
    if rng.random() < 0.5:
        part = turned(rng, part)
    part = re.sub(rb"([.*+?()\[\]{}|^$\\])", rb"\\\1", part)
    r = rng.random()
    if r < 0.35:
        return part or b"i"
    if r < 0.38:   # one letter that may be there or not: of two bytes only the last one may
        return rng.choice([b"", b"^", b"x|", b"a.*"]) + rng.choice([x for x in LETTERS if x not in ".-"]).encode() + rng.choice([b"?", b"*", b"{0,1}", b"{0}", b"+"]) + rng.choice([b"", b"", b"$", b"i"])
    if r < 0.55:   # any characters between two of the line, or a certain number of them
        b = rng.randrange(a, len(line) + 1)
        quoted = lambda x: re.sub(rb"([.*+?()\[\]{}|^$\\])", rb"\\\1", x)
        between = rng.choice([b".*", b".*", b".+", b".", b"..", b".{3}", b"[^x]", b"[^a-z]*", b"[ -~]", b"[ -~]*"])
        return rng.choice([b"", b"", b"^", b"\\b"]) + quoted(line[a:a + rng.choice([0, 1, 1, 2])]) + between + quoted(line[b:b + rng.choice([0, 1, 1, 2])]) + rng.choice([b"", b"", b"$", b"\\b"])
    some = rng.choice(SETS).encode()
    return rng.choice([part + some, some + part, some + b"+" + part, part + b"|" + some, b"^" + part, part + b"$", b"(" + part + b")" + rng.choice([b"?", b"*", b"+", b"{2}"]) + some, part[:2] + some + b"*" + part[2:], some, b"(" + (part or b"i") + b")\\1", b"^" + some + b"$"])


def build(rng, root, count):
    """One file that is written anew by each commit, so that the hits say which lines match."""
    s, lines, commits = gen_repo.Store("sha1"), [], []
    for i in range(count):
        lines.append(text(rng).replace(b"\n", b"") if not lines or rng.random() < 0.6 else turned(rng, rng.choice(lines)))
        who = b"C <c@example.com> %d +0000\n" % (1700000000 + i)
        tree = s.tree({b"f": (gen_repo.FILE, s.put(b"blob", b"%d\n" % i + lines[-1] + b"\n"))})
        commits.append(s.put(b"commit", b"tree " + tree.encode() + b"\n" + (b"parent " + commits[-1].encode() + b"\n" if commits else b"") + b"author " + who + b"committer " + who + b"\n%d\n" % i))
    top = os.path.join(root, "r/.git")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    for name, content in (("HEAD", "ref: refs/heads/main\n"), ("config", "[core]\n\trepositoryformatversion = 0\n\tbare = false\n"), ("refs/heads/main", commits[-1] + "\n")):
        with open(os.path.join(top, name), "w") as f:
            f.write(content)
    s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, "none")
    return lines


def language(rng, known):
    name = lambda: rng.choice(known) if known and rng.random() < 0.75 else rng.choice(NOTHING)
    return pick(rng, [(6, lambda: {"LC_ALL": name()}), (2, lambda: {"LC_CTYPE": name()}), (2, lambda: {"LANG": name()}), (1, lambda: {"LC_CTYPE": name(), "LANG": name()}), (1, lambda: {"LC_ALL": "", "LC_CTYPE": name(), "LANG": name()}),
                      (0.5, lambda: {"LC_ALL": name(), "LC_CTYPE": name()}), (0.5, lambda: {"LC_MESSAGES": name(), "LANG": name()}), (0.3, lambda: {"LANG": name(), "LANGUAGE": name()})])()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", default="git")
    p.add_argument("--locpath")
    p.add_argument("--windows", action="store_true", help="GIT was built with NO_REGEX=YesPlease and has the library that Git for Windows has")
    p.add_argument("--time", type=float, default=60)
    p.add_argument("--seed", type=int, default=1)
    o = p.parse_args()
    git, program, top = find_git(o.git), os.path.abspath(o.program), new_scratch("locales-")
    known = sorted(os.listdir(o.locpath)) if o.locpath else []
    env = {k: v for k, v in base_env(git).items() if not k.startswith("LC_")}
    if o.locpath:
        env["LOCPATH"] = os.path.abspath(o.locpath)
    if o.windows:
        env["PICKAXE_LOCALE"] = "windows"
    count, reasons, seed = collections.Counter(), collections.Counter(), o.seed
    end = time.time() + o.time
    try:
        while time.time() < end:
            rng, root = random.Random("locales%d" % seed), os.path.join(top, "s%d" % seed)
            lines = build(rng, root, rng.choice([20, 60, 150]))
            work = os.path.join(root, "r")
            for _ in range(60):
                x = pattern(rng, lines).replace(b"\0", b"")
                args = rng.choice([[b"-G" + x], [b"-G" + x], [b"-G" + x], [b"-S" + x, b"--pickaxe-regex"], [b"-S" + x]]) + ([b"-i"] if rng.random() < 0.7 else []) + [b"--format=%s"] + rng.choice([[], [], [b"-n3"], [b"--name-only"]])
                where = {**env, **language(rng, known)}
                want = run([git, b"log"] + args, where, work)
                for more in ({"PICKAXE_NO_INDEX": "1"}, {}):
                    got = run([program, b"log"] + args, {**where, **more, "PICKAXE_NO_GIT": "1", "PICKAXE_CACHE_DIR": os.path.join(root, "cache")}, work)
                    count["comparisons"] += 1
                    if got.handed is not None:
                        count["handed to git"] += 1
                        reasons[got.handed] += 1
                        if got.out:
                            count["DIFFERENT"] += 1
                            print("OUTPUT BEFORE HAND-OVER", quote_all(args), flush=True)
                        break
                    count["with output"] += bool(want.out)
                    if not got.same(want):
                        count["DIFFERENT"] += 1
                        shown = {k: v for k, v in where.items() if k.startswith(("LC_", "LANG"))}
                        a, b = set(want.out.split()), set(got.out.split())
                        which = [lines[int(n)] for n in sorted(a ^ b)[:3] if n.isdigit()]
                        print("DIFFERENT %s %s %s\n  lines %r, found by %s only; exit %s and %s; stderr %r and %r" % (" ".join("%s=%s" % v for v in shown.items()), quote_all(args), more, which, "git" if a - b else "the program", want.code, got.code, want.err[:200], got.err[:200]), flush=True)
                        break
                if time.time() > end or count["DIFFERENT"] > 20:
                    break
            shutil.rmtree(root, ignore_errors=True)
            seed += 1
            if count["DIFFERENT"] > 20:
                break
    finally:
        shutil.rmtree(top, ignore_errors=True)
    print("locales: %d repositories, " % (seed - o.seed) + ", ".join("%s %d" % x for x in count.items()))
    for why, n in reasons.most_common(12):
        print("  %5d %s" % (n, why))
    return 1 if count["DIFFERENT"] else 0


if __name__ == "__main__":
    sys.exit(main())
