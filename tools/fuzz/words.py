#!/usr/bin/env python3
"""--word-diff and --color-words on lines in which words were changed, in many languages and with all kinds of patterns for a word.

    words.py --program P [--git G] [--locpath DIR] [--time SECONDS] [--seed N] [--commits N]

DIR is what LOCPATH is set to: a folder of compiled locales, see locales.py. Without it only C and C.UTF-8 are certain to be there.
Each commit changes a few lines of a few files, so that one start of git shows hundreds of texts that are cut into words. The program
is asked with PICKAXE_NO_GIT=1 first, and now and then once more with git allowed. How many answers needed a git for some commits is
counted by language and rule, since what those say is git's own answer.
"""
import argparse
import collections
import os
import random
import shutil
import sys
import time

import gen_repo
import locales
from common import base_env, find_git, new_scratch, pick, quote_all, run, run_program
from languages import BROKEN_WORDS, LINES, OWN_WORDS
from prints import config_text

PLAIN = [b"a", b"b", b"ab", b"aab", b"foo", b"bar", b"foobar", b"x1", b"42", b"3.14", b"0x1F", b"1e-5", b"_a", b"A", b"Foo", b"foo-bar", b"it's", b"e"]
SIGNS = [b"(", b")", b"{", b"}", b"[", b"]", b"=", b"==", b"=>", b"->", b"::", b":", b";", b",", b".", b"..", b"...", b"+", b"++", b"+=", b"-", b"--", b"*", b"**", b"/", b"//", b"<", b"<<=", b"<=>", b">", b"&&", b"||", b"|", b"!", b"!=", b"?", b"\\", b"\\C-x", b"$x",
         b"${", b"@", b"@@", b"#", b"#fff", b"%", b"^", b"~", b"\"", b"'", b"`", b"-l", b"|a b|", b"|a\\|b|", b".5e3"]
BLANKS = [b" "] * 9 + [b"  ", b"\t", b" \t ", b"", b"", b"", b"\r", b"\x0b", b"\x0c", b"    "]
WIDE = [x.encode() for x in locales.LETTERS + ["\u00a0", "\u3000", "\u2028", "\u0085", "\u200b", "\ufeff", "\u00fc\u00fc", "caf\u00e9", "\u65e5\u672c\u8a9e", "\U0001f600\U0001f600"]]


class Text:
    def __init__(self, rng):
        self.rng = rng
        few = rng.random() < 0.5   # few different words, so that there are many ways to compare them
        self.words = pick(rng, [(3, PLAIN), (3, PLAIN + SIGNS), (2, SIGNS), (2, PLAIN + WIDE), (1, PLAIN + WIDE + locales.RAW), (1, [b"a", b"b"])])
        if few:
            self.words = rng.sample(self.words, min(len(self.words), rng.choice([2, 3, 5])))
        if rng.random() < 0.03:
            self.words = self.words + [b"\0", b"a\0b"]
        self.blanks = rng.choice([BLANKS, BLANKS, [b" "], [b"", b" "]])

    def line(self):
        rng = self.rng
        if rng.random() < 0.1:
            return rng.choice([b"", b" ", b"\t", b"\r"])
        return b"".join(rng.choice(self.words) + rng.choice(self.blanks) for _ in range(rng.choice([1, 2, 3, 5, 8, 13])))

    def edited(self, line):
        """The same with a part of it changed, on borders of words or anywhere."""
        rng = self.rng
        if not line or rng.random() < 0.1:
            return self.line()
        for _ in range(rng.choice([1, 1, 1, 2, 3])):
            a = rng.randrange(len(line) + 1)
            b = min(len(line), a + rng.choice([0, 0, 1, 1, 2, 4, 9]))
            line = line[:a] + rng.choice([b"", rng.choice(self.words), rng.choice(self.blanks), rng.choice(self.words) + rng.choice(self.blanks), line[a:b] * 2]) + line[b:]
        return line

    def next(self, lines):
        rng, lines = self.rng, list(lines)
        for _ in range(rng.choice([1, 1, 2, 3, 6])):
            a = rng.randrange(len(lines) + 1)
            k = rng.choice([1, 1, 1, 2, 3, 6])
            what = rng.random()
            if what < 0.5:
                lines[a:a + k] = [self.edited(x) for x in lines[a:a + k]]
            elif what < 0.62:
                lines[a:a] = [self.line() for _ in range(k)]
            elif what < 0.74:
                del lines[a:a + k]
            elif what < 0.86:   # the same words, broken into lines elsewhere
                text = b" ".join(lines[a:a + k + 1])
                cut = rng.randrange(len(text) + 1)
                lines[a:a + k + 1] = [text[:cut], text[cut:]] if rng.random() < 0.7 else [text]
            else:
                lines[a:a + 2 * k] = lines[a + k:a + 2 * k] + lines[a:a + k]
        return lines or [self.line()]


def build(rng, root, count):
    s, commits, state, ended, texts, links = gen_repo.Store("sha1"), [], {}, {}, {}, set()
    there = rng.sample(sorted(LINES), 5)
    ends = [LINES[name][0] for name in there] + [b".txt", b".own"]
    for i in range(count):
        for _ in range(rng.choice([1, 2, 3])):
            name = b"f%d" % rng.randrange(3) + rng.choice(ends)
            if name not in state:
                texts[name] = Text(rng)
                language = next((lines for end, lines in LINES.values() if name.endswith(end)), [])
                state[name] = [rng.choice(language) if language and rng.random() < 0.4 else texts[name].line() for _ in range(rng.randint(3, 30))]
            elif rng.random() < 0.03:
                del state[name]
                continue
            elif rng.random() < 0.05:   # a file becomes a link, or a link a file: git shows one as gone and the other as new
                links ^= {name}
            else:
                state[name] = [x.replace(b"\n", b"") for x in texts[name].next(state[name])]
            ended[name] = rng.random() < 0.93
        who = b"C <c@example.com> %d +0000\n" % (1700000000 + i)
        blob = lambda n, x: (gen_repo.LINK, s.put(b"blob", x[0] or b"a")) if n in links else (gen_repo.FILE, s.put(b"blob", b"\n".join(x) + (b"\n" if ended[n] else b"")))
        tree = s.tree({n: blob(n, x) for n, x in state.items()})
        commits.append(s.put(b"commit", b"tree " + tree.encode() + b"\n" + (b"parent " + commits[-1].encode() + b"\n" if commits else b"") + b"author " + who + b"committer " + who + b"\n%d\n" % i))
    top = os.path.join(root, "r/.git")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    for name, content in (("HEAD", "ref: refs/heads/main\n"), ("refs/heads/main", commits[-1] + "\n")):
        with open(os.path.join(top, name), "w") as f:
            f.write(content)
    s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, "none")
    return there


def setup(rng, work, there):
    """Which driver a file has, and what the drivers say. `there`: the languages of which there are files."""
    rules, items = [], []
    for name, (end, _) in LINES.items():
        if rng.random() < 0.8:
            rules.append(b"*%s diff=%s" % (end, name.encode() if rng.random() < 0.95 else rng.choice(sorted(LINES)).encode()))
    rules.append(b"*.own diff=own")
    if rng.random() < 0.15:
        rules.append(rng.choice([b"*.own diff", b"* diff=own", b"*.txt diff=nobody", b"f1* diff", b"* text", b"*.txt diff=cpp"]))
    word = lambda: rng.choice(OWN_WORDS if rng.random() < 0.99 else BROKEN_WORDS)
    if rng.random() < 0.7:
        items.append(("diff.own.wordRegex", word()))
    if rng.random() < 0.15:
        items.append(("diff.own.binary", "false"))
    if rng.random() < 0.25:
        items.append(("diff.%s.wordRegex" % rng.choice(there), word()))
    if rng.random() < 0.3:
        items.append(("diff.wordRegex", word()))
    if rng.random() < 0.1:
        items.append(("diff.suppressBlankEmpty", "true"))
    if rng.random() < 0.1:
        items.append(("diff.colorMoved", "zebra"))
    if rng.random() < 0.1:
        items.append((rng.choice(["color.diff.old", "color.diff.new", "color.diff.context", "color.diff.func"]), rng.choice(["", "normal", "bold blue", "reset", "yellow"])))
    with open(os.path.join(work, ".git/config"), "w") as f:
        f.write("[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + config_text(items))
    with open(os.path.join(work, ".gitattributes"), "wb") as f:
        f.write(b"\n".join(rules) + b"\n")
    return items, rules


def question(rng):
    word = lambda: rng.choice(OWN_WORDS if rng.random() < 0.99 else BROKEN_WORDS).encode()
    args = [rng.choice([b"-G^", b"-G."]), b"-p", pick(rng, [(5, lambda: b"--word-diff"), (5, lambda: b"--word-diff=porcelain"), (4, lambda: b"--word-diff=color"), (4, lambda: b"--color-words"), (3, lambda: b"--color-words=" + word()), (1, lambda: b"--word-diff=plain")])()]
    if rng.random() < 0.4:
        args.append(b"--word-diff-regex=" + word())
    for chance, choices in ((0.4, [b"-U0", b"-U1", b"-U2", b"-U9"]), (0.15, [b"--color=always", b"--no-color"]), (0.15, [b"--histogram", b"--patience", b"--minimal"]), (0.1, [b"--stat", b"--numstat"]), (0.15, [b"-a"]), (0.1, [b"--no-renames"])):
        if rng.random() < chance:
            args.append(rng.choice(choices))
    if rng.random() < 0.3:
        rng.shuffle(args)
    return args + [b"--format=%s"]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", default="git")
    p.add_argument("--locpath")
    p.add_argument("--windows", action="store_true", help="as for locales.py")
    p.add_argument("--time", type=float, default=60)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--commits", type=int, default=150)
    o = p.parse_args()
    git, program, top = find_git(o.git), os.path.abspath(o.program), new_scratch("words-")
    known = sorted(os.listdir(o.locpath)) if o.locpath else ["C.UTF-8", "C"]
    env = {k: v for k, v in base_env(git).items() if not k.startswith("LC_")}
    if o.locpath:
        env["LOCPATH"] = os.path.abspath(o.locpath)
    if o.windows:   # where i and I are always the two cases of one letter
        env["PICKAXE_LOCALE"], known = "windows", [x for x in known if not x.startswith(("tr", "az"))]
    count, reasons, seed, end = collections.Counter(), collections.Counter(), o.seed, time.time() + o.time
    try:
        while time.time() < end and count["DIFFERENT"] < 10:
            rng, root = random.Random("words%d" % seed), os.path.join(top, "s%d" % seed)
            there = build(rng, root, o.commits)
            work = os.path.join(root, "r")
            for i in range(60):
                if i % 5 == 0:
                    items, rules = setup(rng, work, there)
                args = question(rng)
                where = {**env, **(locales.language(rng, known) if rng.random() < 0.4 else {"LC_ALL": rng.choice(["C.UTF-8", "C"])})}
                mine = {**where, "PICKAXE_CACHE_DIR": os.path.join(root, "cache")}
                want = run([git, b"log"] + args, where, work)
                got = run_program([program, b"log"] + args, {**mine, "PICKAXE_NO_GIT": "1"}, work, 60)
                count["comparisons"] += 1
                if got.handed is not None:
                    count["handed to git"] += 1
                    reasons[got.handed] += 1
                    if rng.random() < 0.5:
                        continue
                    got = run([program, b"log"] + args, mine, work)
                else:
                    language = where.get("LC_ALL") or where.get("LC_CTYPE") or where.get("LANG") or "C"
                    kind = "C and C.UTF-8" if language in ("C", "POSIX", "C.UTF-8", "C.utf8") else "UTF-8" if language.lower().endswith(("utf-8", "utf8")) else "other languages"
                    count["with a git for some commits" if got.gits else "by itself"] += 1
                    count["%s: %s" % (kind, "some" if got.gits else "none")] += 1
                    count["megabytes"] += len(want.out) / 1e6
                if not got.same(want):
                    count["DIFFERENT"] += 1
                    a, b = want.out, got.out
                    k = next((n for n in range(min(len(a), len(b))) if a[n] != b[n]), min(len(a), len(b)))
                    shown = {k: v for k, v in where.items() if k.startswith(("LC_", "LANG"))}
                    print("DIFFERENT seed %d %s %s\n  settings %s\n  attributes %r\n  git  %r\n  ours %r\n  exit %s and %s; stderr %r and %r" % (seed, shown, quote_all(args), items, rules, a[max(0, k - 200):k + 60], b[max(0, k - 200):k + 60], want.code, got.code, want.err[:200], got.err[:200]), flush=True)
                if time.time() > end or count["DIFFERENT"] >= 10:
                    break
            shutil.rmtree(root, ignore_errors=True)
            seed += 1
    finally:
        shutil.rmtree(top, ignore_errors=True)
    print("words: %d repositories, " % (seed - o.seed) + ", ".join("%s %d" % x for x in sorted(count.items())))
    for why, n in reasons.most_common(12):
        print("  %5d %s" % (n, why))
    return 1 if count["DIFFERENT"] else 0


if __name__ == "__main__":
    sys.exit(main())
