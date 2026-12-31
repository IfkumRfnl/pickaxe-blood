#!/usr/bin/env python3
"""%(trailers) with all its options, and notes where there are none: hostile messages in bulk, one format after the other.

    trailers.py --program P [--git G] [--time SECONDS] [--seed N] [--commits N]

messages.py makes the messages, the settings and the formats.
"""
import argparse
import collections
import os
import random
import shutil
import sys
import time

import gen_repo
from common import base_env, find_git, new_scratch, quote_all, run
from messages import format, message, settings
from prints import config_text

def question(rng):
    args = [format(rng)] if rng.random() < 0.93 else [rng.choice([b"--pretty=fuller", b"--oneline", b"--pretty=raw", b"--format=%H", b"--format=%N"])]
    for chance, choices in ((0.12, [b"--notes", b"--show-notes", b"--no-notes", b"--standard-notes", b"--no-standard-notes"]), (0.06, [b"--no-notes", b"--notes", b"--no-standard-notes", b"--standard-notes", b"--oneline", b"--pretty=medium", b"--notes=x", b"--show-notes-by-default"]),
                            (0.1, [b"--color=always", b"-z", b"--reverse", b"-n7", b"--stat", b"-p", b"--name-only"])):
        if rng.random() < chance:
            args.insert(rng.randrange(len(args) + 1), rng.choice(choices))
    return args


def build(rng, root, count, with_notes):
    s, texts, commits = gen_repo.Store("sha1"), [], []
    for i in range(count):
        texts.append(message(rng))
        who = b"C <c@example.com> %d +0000\n" % (1700000000 + i)
        tree = s.tree({b"f": (gen_repo.FILE, s.put(b"blob", b"a%d\n" % i))})
        encoding = rng.choice([b"encoding UTF-8\n", b"encoding ISO-8859-1\n"]) if rng.random() < 0.02 else b""
        commits.append(s.put(b"commit", b"tree " + tree.encode() + b"\n" + (b"parent " + commits[-1].encode() + b"\n" if commits else b"") + b"author " + who + b"committer " + who + encoding + b"\n" + texts[-1]))
    refs = [("refs/heads/main", commits[-1])]
    if with_notes:
        notes = {x.encode(): (gen_repo.FILE, s.put(b"blob", b"a note\n")) for x in rng.sample(commits, 3)}
        refs.append((rng.choice(["refs/notes/commits"] * 3 + ["refs/notes/x", "refs/notes/x"] + [place + "refs/notes/commits" for place in ("refs/", "refs/heads/", "refs/tags/", "refs/remotes/")]), s.put(b"commit", b"tree " + s.tree(notes).encode() + b"\nauthor " + who + b"committer " + who + b"\nnotes\n")))
    top = os.path.join(root, "r/.git")
    for d in ("objects/info", "objects/pack", "refs/heads", "refs/notes"):
        os.makedirs(os.path.join(top, d))
    for name, content in [("HEAD", "ref: refs/heads/main\n")] + [(n, oid + "\n") for n, oid in refs]:
        os.makedirs(os.path.dirname(os.path.join(top, name)), exist_ok=True)
        with open(os.path.join(top, name), "w") as f:
            f.write(content)
    s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, "none")
    return texts, commits


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", default="git")
    p.add_argument("--time", type=float, default=60)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--commits", type=int, default=250)
    o = p.parse_args()
    git, program, top = find_git(o.git), os.path.abspath(o.program), new_scratch("trailers-")
    env, count, reasons, seed, end = base_env(git), collections.Counter(), collections.Counter(), o.seed, time.time() + o.time
    try:
        while time.time() < end and count["DIFFERENT"] < 10:
            rng, root = random.Random("trailers%d" % seed), os.path.join(top, "s%d" % seed)
            texts, commits = build(rng, root, o.commits, rng.random() < 0.15)
            work = os.path.join(root, "r")
            for i in range(80):
                if i % 4 == 0:
                    items = settings(rng)
                    with open(os.path.join(work, ".git/config"), "w") as f:
                        f.write("[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + config_text(items))
                args = [b"-Ga"] + question(rng)
                where = {**env, **({"LC_ALL": rng.choice(["C.UTF-8", "tr_TR.UTF-8", "en_US.UTF-8"])} if rng.random() < 0.1 else {})}
                want = run([git, b"log"] + args, where, work)
                got = run([program, b"log"] + args, {**where, "PICKAXE_NO_GIT": "1", "PICKAXE_CACHE_DIR": os.path.join(root, "cache")}, work)
                count["comparisons"] += 1
                if got.handed is not None:
                    count["handed to git"] += 1
                    reasons[got.handed] += 1
                    if got.out:   # what one commit needs a git for comes after others
                        got = run([program, b"log"] + args, {**where, "PICKAXE_CACHE_DIR": os.path.join(root, "cache")}, work)
                    else:
                        continue
                count["with output"] += bool(want.out)
                count["commits"] += len(texts)
                if not got.same(want):
                    count["DIFFERENT"] += 1
                    a, b = want.out, got.out
                    k = next((n for n in range(min(len(a), len(b))) if a[n] != b[n]), min(len(a), len(b)))
                    print("DIFFERENT seed %d %s\n  settings %s\n  git  %r\n  ours %r\n  exit %s and %s; stderr %r and %r" % (seed, quote_all(args), items, a[max(0, k - 60):k + 60], b[max(0, k - 60):k + 60], want.code, got.code, want.err[:200], got.err[:200]), flush=True)
                    for n in range(len(texts)):   # the first message that is to blame
                        one = args + [commits[n].encode()] + ([b"^" + commits[n - 1].encode()] if n else [])
                        x, y = run([git, b"log"] + one, where, work), run([program, b"log"] + one, {**where, "PICKAXE_NO_INDEX": "1", "PICKAXE_CACHE_DIR": os.path.join(root, "cache")}, work)
                        if not y.same(x):
                            print("  message %r\n  git  %r\n  ours %r" % (texts[n], x.out, y.out), flush=True)
                            break
                if time.time() > end or count["DIFFERENT"] >= 10:
                    break
            shutil.rmtree(root, ignore_errors=True)
            seed += 1
    finally:
        shutil.rmtree(top, ignore_errors=True)
    print("trailers: %d repositories, " % (seed - o.seed) + ", ".join("%s %d" % x for x in count.items()))
    for why, n in reasons.most_common(15):
        print("  %5d %s" % (n, why))
    return 1 if count["DIFFERENT"] else 0


if __name__ == "__main__":
    sys.exit(main())
