#!/usr/bin/env python3
"""--color-moved on commits in which lines went from one place to another, within a file and between files.

    moved.py --program P [--git G]... [--time SECONDS] [--seed N] [--commits N]

The blocks that move are changed on the way: indented, with other blanks, cut short, doubled, or with a line of their own in between. Many
lines have few letters or none, so that whether a block has enough of them is close, and many are equal, so that there are many places where
one can have come from. One start of git shows hundreds of patches. Each question goes to one of the gits, taken in turns. The program is asked
with PICKAXE_NO_GIT=1 first, and some of the questions that it hands over once more with git allowed.
"""
import argparse
import collections
import os
import random
import shutil
import sys
import time

import gen_repo
from common import base_env, find_git, new_scratch, pick, quote_all, run, run_program
from prints import config_text

BARE = [b"}", b"{", b"", b"", b"});", b"*/", b"/*", b"--", b"else", b"0,", b"1,", b"end", b"  ", b"\t", b"\r", b"\x0c", b"+", b"-", b"@@ -1 +1 @@", b"\\ x"]
LONG = [b"return compute_the_answer(x, y);", b"int first_thing_of_all = 1234567;", b"abcdefghijklmnopqrst", b"abcdefghijklmnopqrs", b"call(a, b, c, d, e, f);",
        b"a b c d e f g h i j", b"k l m n o p q r s t", b"if (something && another)", b"\xc3\xbc\xc3\xb6\xc3\xa4 \xc3\xa9 letters that are none here", b"12345678901234567890"]
INDENTS = [b"", b" ", b"  ", b"    ", b"\t", b"\t\t", b" \t", b"  \t ", b"        ", b"\t    ", b"\r", b"\x0c", b"\x0b\t", b"\r\r  ", b"   \t\t"]
MODES = [b"no", b"default", b"plain", b"blocks", b"zebra", b"dimmed-zebra", b"dimmed_zebra", b"true", b"false", b"yes", b"off", b"1", b"0", b""]
BLANKS = [b"no", b"ignore-space-at-eol", b"ignore-space-change", b"ignore-all-space", b"allow-indentation-change"]
SLOTS = ["oldMoved", "oldMovedAlternative", "oldMovedDimmed", "oldMovedAlternativeDimmed", "newMoved", "newMovedAlternative", "newMovedDimmed", "newMovedAlternativeDimmed", "old", "new", "whitespace", "context"]


class Lines:
    """What the lines of one repository look like."""

    def __init__(self, rng):
        self.rng = rng
        self.bare = rng.sample(BARE, rng.choice([1, 2, 4, len(BARE)]))
        self.long = rng.sample(LONG, rng.choice([1, 2, 4, len(LONG)]))
        self.share = rng.choice([0.1, 0.4, 0.7, 0.95])
        self.indents = rng.sample(INDENTS, rng.choice([1, 2, 5, len(INDENTS)]))
        self.odd = rng.random() < 0.25
        self.count = 0

    def one(self):
        rng = self.rng
        if rng.random() < self.share:
            line = rng.choice(self.bare)
        elif rng.random() < 0.3:
            self.count += 1
            line = b"only %d" % self.count + b"x" * rng.randrange(16)
        else:
            line = rng.choice(self.long)
        if self.odd and rng.random() < 0.1:
            at = rng.randrange(len(line) + 1)
            line = line[:at] + rng.choice([b"\0", b"\0", b"\x0c", b"\xff", b"\r", b"\x0b"]) + line[at:]
        return rng.choice(self.indents) + line

    def some(self, most):
        return [self.one() for _ in range(self.rng.randint(1, most))]

    def changed(self, block):
        """A block as it comes in at another place."""
        rng, kind = self.rng, self.rng.random()
        block = list(block)
        if kind < 0.35:
            return block
        if kind < 0.55:
            by = rng.choice(self.indents + [b" ", b"\t"])
            return [by + x if x.strip() or rng.random() < 0.5 else x for x in block]
        if kind < 0.62:
            return [x[rng.choice([1, 1, 2]):] if x[:1] in (b" ", b"\t") else x for x in block]
        if kind < 0.7:
            return [x.lstrip() for x in block]
        if kind < 0.8:
            return [x + rng.choice([b"", b" ", b"\t", b"\r", b"  "]) for x in block]
        if kind < 0.87:
            return [x.replace(b" ", rng.choice([b"", b"  ", b"\t", b" "])) for x in block]
        at = rng.randrange(len(block) + 1)
        if kind < 0.94:
            return block[:at] + [self.one()] + block[at:]
        return block[at:] + block[:at]


def next_state(rng, lines, state):
    """Moves blocks between files, and leaves some of it out or puts something new in."""
    names = sorted(state)
    for _ in range(rng.choice([1, 1, 2, 3, 5])):
        a, b = state[rng.choice(names)], state[rng.choice(names)]
        kind = rng.random()
        from_ = rng.randrange(len(a) + 1)
        block = a[from_:from_ + rng.choice([1, 2, 3, 3, 5, 8, 13, 30])]
        if kind < 0.75 and block:
            if kind < 0.6:
                del a[from_:from_ + len(block)]
            for _ in range(rng.choice([1, 1, 1, 2, 3])):
                at = rng.randrange(len(b) + 1)
                b[at:at] = lines.changed(block)
        elif kind < 0.85:
            del a[from_:from_ + len(block)]
        elif kind < 0.9:
            one = lines.one()
            a[from_:from_] = [one] * rng.choice([2, 5, 12])
        else:
            a[from_:from_] = lines.some(6)


def build(rng, root, count):
    s, commits, state, ended, lines = gen_repo.Store("sha1"), [], {}, {}, Lines(rng)
    files = [b"a.c", b"b.c", b"d/c.py", b"d/e.txt", b"z y"][:rng.choice([1, 2, 3, 5])]
    for i in range(count):
        for name in files:
            if name not in state:
                if i == 0 or rng.random() < 0.3:
                    state[name], ended[name] = lines.some(30), True
            elif rng.random() < 0.03 and len(state) > 1:
                block = state.pop(name)
                if rng.random() < 0.7:   # all of it goes to another file
                    state[rng.choice(sorted(state))] += lines.changed(block)
            elif rng.random() < 0.06:
                ended[name] = not ended[name]
        if i:
            next_state(rng, lines, state)
        for name in state:
            if len(state[name]) > 150:
                del state[name][rng.randrange(100):]
            state[name] = [x.replace(b"\n", b"") for x in state[name]] or [lines.one()]
        who = b"C <c@example.com> %d +0000\n" % (1700000000 + i)
        tree = s.tree({n: (gen_repo.FILE, s.put(b"blob", b"\n".join(x) + (b"\n" if ended[n] else b""))) for n, x in state.items()})
        commits.append(s.put(b"commit", b"tree " + tree.encode() + b"\n" + (b"parent " + commits[-1].encode() + b"\n" if commits else b"") + b"author " + who + b"committer " + who + b"\n%d\n" % i))
    top = os.path.join(root, "r/.git")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    for name, content in (("HEAD", "ref: refs/heads/main\n"), ("refs/heads/main", commits[-1] + "\n")):
        with open(os.path.join(top, name), "w") as f:
            f.write(content)
    s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, "none")


def blanks(rng):
    """A value for --color-moved-ws, now and then one that git refuses."""
    if rng.random() < 0.03:
        return rng.choice([b"", b"x", b"ignore-space", b"allow-indentation-change,ignore-all-space", b"no,x"])
    if rng.random() < 0.45:
        return b"allow-indentation-change"
    some = [rng.choice(BLANKS[:4]) for _ in range(rng.choice([1, 1, 2, 3]))]
    if rng.random() < 0.1:
        some = [b"allow-indentation-change", b" no "] + some
    return b",".join(some)


def setup(rng, work):
    items, rules = [], []
    if rng.random() < 0.5:
        items.append(("diff.colorMoved", rng.choice(MODES).decode()))
    if rng.random() < 0.25:
        items.append(("diff.colorMovedWS", blanks(rng).decode()))
    for slot in rng.sample(SLOTS, rng.choice([0, 0, 1, 3, 8])):
        items.append((rng.choice(["color.diff.", "diff.color."]) + slot, rng.choice(["", "normal", "bold blue", "reset", "yellow", "#102030", "no-bold red", "dim"])))
    if rng.random() < 0.3:
        items.append(("core.whitespace", rng.choice(["tab-in-indent", "indent-with-non-tab,tabwidth=4", "tabwidth=3", "cr-at-eol", "-trailing-space", "incomplete-line", "tabwidth=63"])))
    if rng.random() < 0.15:
        items.append(("diff.wsErrorHighlight", rng.choice(["all", "old", "none", "context,old"])))
    if rng.random() < 0.15:
        items.append(("diff.suppressBlankEmpty", "true"))
    if rng.random() < 0.3:
        rules.append(rng.choice([b"*.c whitespace=tabwidth=2", b"*.py -whitespace", b"* whitespace", b"*.txt whitespace=cr,tabwidth=5", b"*.txt -diff", b"*.c diff=cpp"]))
    with open(os.path.join(work, ".git/config"), "w") as f:
        f.write("[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + config_text(items))
    with open(os.path.join(work, ".gitattributes"), "wb") as f:
        f.write(b"\n".join(rules) + b"\n")
    # The order of the files for -O, and so the order of the lines.
    with open(os.path.join(work, ".order"), "wb") as f:
        f.write(b"\n".join(rng.sample([b"z*", b"d/e.txt", b"*.py", b"b.c", b"d", b"*.c"], rng.choice([1, 2, 4]))) + b"\n")
    return items, rules


def question(rng):
    args = [rng.choice([b"-G^", b"-G.", b"-G.", b"-Sa", b"-S}", b"-Sreturn"]), b"-p"]
    if rng.random() < 0.95:
        args.append(rng.choice([b"--color=always", b"--color"]))
    for _ in range(pick(rng, [(3, 0), (9, 1), (1, 2)])):
        args.append(pick(rng, [(3, lambda: b"--color-moved"), (8, lambda: b"--color-moved=" + rng.choice(MODES + MODES[3:6] * 3)), (0.5, lambda: b"--no-color-moved"), (0.1, lambda: b"--color-moved=x")])())
    for _ in range(pick(rng, [(5, 0), (5, 1), (1, 2)])):
        args.append(pick(rng, [(9, lambda: b"--color-moved-ws=" + blanks(rng)), (1, lambda: b"--no-color-moved-ws")])())
    for chance, choices in ((0.3, [b"-U0", b"-U1", b"-U2", b"-U9"]), (0.12, [b"--ws-error-highlight=all", b"--ws-error-highlight=old", b"--ws-error-highlight=none"]), (0.1, [b"--histogram", b"--patience", b"--minimal"]),
                            (0.12, [b"-w", b"-b", b"--ignore-space-at-eol", b"--ignore-blank-lines", b"-I}"]), (0.05, [b"-W"]), (0.05, [b"--inter-hunk-context=3"]), (0.12, [b"-R"]), (0.05, [b"--word-diff", b"--word-diff=porcelain", b"--color-words"]),
                            (0.08, [b"--stat", b"--numstat", b"--raw"]), (0.25, [b"-a"]), (0.1, [b"--no-renames", b"-C", b"-M20%"]), (0.06, [b"--output-indicator-new=>", b"--output-indicator-old=<"]), (0.06, [b"--diff-filter=M", b"--diff-filter=AD"]),
                            (0.12, [b"--graph"]), (0.1, [b"--grep=[1-5]", b"--grep=7", b"--author=C", b"--committer=nobody"]), (0.12, [b"--line-prefix=> ", b"--line-prefix=|", b"--line-prefix="]), (0.1, [b"-D", b"--irreversible-delete"]), (0.12, [b"-O.order"]), (0.05, [b"--reverse"]), (0.05, [b"--pickaxe-all"]), (0.06, [b"--relative=d"]), (0.1, [b"-n3", b"-n1"])):
        if rng.random() < chance:
            args.append(rng.choice(choices))
    if rng.random() < 0.3:
        rng.shuffle(args)
    args.append(b"--format=%s")
    if rng.random() < 0.06:
        args += [b"--follow", b"--", b"a.c"]
    elif rng.random() < 0.05:
        args = [x for x in args if x not in (b"--graph", b"-R", b"--relative=d", b"--stat", b"--numstat", b"--raw", b"-C")] + [b"-L1,%d:a.c" % rng.choice([5, 20, 60])]
    return args


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", action="append")
    p.add_argument("--time", type=float, default=60)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--commits", type=int, default=60)
    o = p.parse_args()
    gits, program, top = [find_git(g) for g in o.git or ["git"]], os.path.abspath(o.program), new_scratch("moved-")
    count, reasons, seed, end = collections.Counter(), collections.Counter(), o.seed, time.time() + o.time
    try:
        while time.time() < end and count["DIFFERENT"] < 10:
            rng, root = random.Random("moved%d" % seed), os.path.join(top, "s%d" % seed)
            build(rng, root, o.commits)
            work = os.path.join(root, "r")
            for i in range(60):
                if i % 5 == 0:
                    items, rules = setup(rng, work)
                args, git = question(rng), gits[i % len(gits)]
                env = {**base_env(git), "PICKAXE_CACHE_DIR": os.path.join(root, "cache")}
                # Now and then a commit is painted in parts.
                if rng.random() < 0.2:
                    env["PICKAXE_CANVAS"] = rng.choice(["1", "300", "2000"])
                if rng.random() < 0.6:
                    env["PICKAXE_TWINS"] = rng.choice(["1", "1", "3"])
                want = run([git, b"log"] + args, env, work)
                if want.code < 0:   # git 2.46 stops at an assertion with some -L
                    continue
                got = run_program([program, b"log"] + args, {**env, "PICKAXE_NO_GIT": "1"}, work, 60)
                count["comparisons"] += 1
                if got.handed is not None:
                    count["handed to git"] += 1
                    reasons[got.handed] += 1
                    if rng.random() < 0.5:
                        continue
                    got = run([program, b"log"] + args, env, work)
                else:
                    count["with a git for some commits" if got.gits else "by itself"] += 1
                    count["megabytes"] += len(want.out) / 1e6
                    count["moved lines"] += want.out.count(b"\x1b[1;35m") + want.out.count(b"\x1b[1;36m") + want.out.count(b"\x1b[2m")
                    count["of a second colour"] += want.out.count(b"\x1b[1;34m") + want.out.count(b"\x1b[1;33m") + want.out.count(b"\x1b[2;3m")
                if not got.same(want):
                    count["DIFFERENT"] += 1
                    a, b = want.out, got.out
                    k = next((n for n in range(min(len(a), len(b))) if a[n] != b[n]), min(len(a), len(b)))
                    print("DIFFERENT after %d comparisons: seed %d question %d %s %s\n  settings %s\n  attributes %r\n  git  %r\n  ours %r\n  exit %s and %s; stderr %r and %r" % (count["comparisons"], seed, i, git, quote_all(args), items, rules, a[max(0, k - 200):k + 60], b[max(0, k - 200):k + 60], want.code, got.code, want.err[:200], got.err[:200]), flush=True)
                if time.time() > end or count["DIFFERENT"] >= 10:
                    break
            shutil.rmtree(root, ignore_errors=True)
            seed += 1
    finally:
        shutil.rmtree(top, ignore_errors=True)
    print("moved: %d repositories, " % (seed - o.seed) + ", ".join("%s %d" % x for x in sorted(count.items())))
    for why, n in reasons.most_common(12):
        print("  %5d %s" % (n, why))
    return 1 if count["DIFFERENT"] else 0


if __name__ == "__main__":
    sys.exit(main())
