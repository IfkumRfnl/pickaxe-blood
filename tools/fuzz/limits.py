#!/usr/bin/env python3
"""Searches limited to random files, folders and patterns of real repositories, compared with git byte for byte.

    python3 tools/fuzz/limits.py --program ./pickaxe --git /path/to/git --repo DIR --time 60 [--seed N] [--ways direct,default,index] [--window N]

Each question is asked with PICKAXE_WAY=direct (without the index), as usual (with an index), and with
PICKAXE_WAY=index, or with those named in --ways. --window N asks about at most N commits at a time, which is quick in large repositories.
"""
import argparse, collections, os, random, subprocess, sys, tempfile, time

import prints

p = argparse.ArgumentParser()
p.add_argument("--program", required=True)
p.add_argument("--git", required=True)
p.add_argument("--repo", required=True)
p.add_argument("--time", type=float, default=60)
p.add_argument("--seed", type=int, default=1)
p.add_argument("--ways", default="direct,default,index,small,short,early,late,many")
p.add_argument("--cache")
p.add_argument("--window", type=int, default=0)
p.add_argument("--follow", action="store_true", help="every question is about one file that is followed, with one way or two, as there are no others")
p.add_argument("--few-hits", action="store_true", help="nearly every question has -n, and more ways are tried in which the first look may go")
p.add_argument("--branches", action="store_true", help="in a copy with a hundred branches off old commits, which are two thirds of its commit-graph")
p.add_argument("--full-diff", action="store_true", help="every question has it: the walk goes by the paths, and the search by all files")
p.add_argument("--prints", action="store_true", help="most questions print patches, --stat and the like, in all their forms")
o = p.parse_args()
if o.follow and o.ways == p.get_default("ways"):
    o.ways = "default,small"
program, git = os.path.abspath(o.program), os.path.abspath(o.git)
if o.seed % 2 or o.branches:   # every other seed: the same history without a commit-graph and .rev files
    import atexit, shutil
    from common import base_env, branch_out, find_git, new_scratch, plain_copy
    scratch = new_scratch("plain-")
    atexit.register(shutil.rmtree, scratch, True)
    o.repo = plain_copy(find_git(git), os.path.abspath(o.repo), os.path.join(scratch, "r"))
    if o.branches:
        branch_out(git, o.repo, random.Random(o.seed))
    elif o.seed % 4 == 3:   # or with one as `git gc` leaves it: no changed-path filters, and the newest commits are not in it
        plain = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        line = subprocess.run([git, "-C", o.repo, "rev-list", "HEAD"], env=plain, capture_output=True, check=True).stdout.split()
        old = line[random.Random(o.seed).choice([0, 5, 300, len(line) // 30, len(line) // 4]) % len(line)]
        subprocess.run([git, "-C", o.repo, "commit-graph", "write", "--stdin-commits", "--no-changed-paths"], input=old + b"\n", env=plain, check=True, stderr=subprocess.DEVNULL)
cache = os.path.abspath(o.cache) if o.cache else tempfile.mkdtemp(prefix="limits-")
env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE_", "LC_", "LANG"))}
env.update(PATH=os.path.dirname(git) + ":" + env["PATH"], LC_ALL="C", TZ="UTC", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", PICKAXE_NO_GIT="1", PICKAXE_BACKGROUND="0", PICKAXE_CACHE_DIR=cache)
ways = {"direct": {"PICKAXE_WAY": "direct", "PICKAXE_NO_INDEX": "1"}, "far": {"PICKAXE_WAY": "far"}, "short": {"PICKAXE_WAY": "short", "PICKAXE_ROUNDS": "3", "PICKAXE_AHEAD": "4"},
        "small": {"PICKAXE_WAY": "direct", "PICKAXE_NO_INDEX": "1", "PICKAXE_ROUNDS": "2", "PICKAXE_AHEAD": "8", "PICKAXE_SAMPLES": "7", "PICKAXE_BATCH": "3", "PICKAXE_MANY": "5", "PICKAXE_PRINT": "100"}, "default": {}, "index": {"PICKAXE_WAY": "index"}, "noindex": {"PICKAXE_NO_INDEX": "1"},
        # The first look to the end, and one that gives up early, before and after the index is asked.
        "newest": {"PICKAXE_WAY": "newest"}, "heavy": {"PICKAXE_WAY": "newest", "PICKAXE_LOOK": "1", "PICKAXE_HEAVY": "3000"},
        # A thread that never waits for its helpers, and more of them than there are cores.
        "impatient": {"PICKAXE_WAY": "newest", "PICKAXE_LOOK": "1", "PICKAXE_HEAVY": "3000", "PICKAXE_PATIENCE": "1", "BLOOD_THREADS": "9"},
        "brief": {"PICKAXE_GLANCE": "1", "PICKAXE_LOOK": "20000", "PICKAXE_BET": "1"}, "tiny": {"PICKAXE_NO_INDEX": "1", "PICKAXE_GLANCE": "1", "PICKAXE_LOOK": "1", "PICKAXE_BET": "50000"},
        # A glance that ends before, at or behind the first hits, after which the direct way goes on.
        "glance": {"PICKAXE_GLANCE": "30000", "PICKAXE_LOOK": "1", "PICKAXE_BET": "1"},
        # The look, then the direct way for some stages, then the index for the rest.
        "early": {"PICKAXE_PRICE": "1", "PICKAXE_STAGE": "20", "PICKAXE_PAUSE": "5", "PICKAXE_GLANCE": "1", "PICKAXE_LOOK": "1", "PICKAXE_BET": "1"}, "late": {"PICKAXE_PRICE": "100", "PICKAXE_STAGE": "50", "PICKAXE_PAUSE": "20", "PICKAXE_HEAVY": "50000"},
        "never": {"PICKAXE_PRICE": "1000000", "PICKAXE_STAGE": "50"},
        # Every folder counts as a large one, and the filters say which way it is.
        "many": {"PICKAXE_FEW": "2", "PICKAXE_NO_INDEX": "1"}}
if o.few_hits and o.ways == p.get_default("ways"):
    o.ways = "default,newest,heavy,impatient,brief,tiny,glance,early,late,never"


def ask(*args):
    return subprocess.run([git, "-C", o.repo] + list(args), env=env, capture_output=True).stdout


rng = random.Random(o.seed)
commits = ask("rev-list", "--all").split()
line = ask("rev-list", "--first-parent", "HEAD").split()
dates = [int(x) for x in ask("log", "--format=%ct", "HEAD").split()]
refs = ask("for-each-ref", "--format=%(refname:short)").split()
trees = {}


def files_of(c):
    if c not in trees:
        trees[c] = ask("ls-tree", "-r", "-z", "--name-only", c).split(b"\0")[:-1]
        if len(trees) > 30:
            trees.pop(next(iter(trees)))
    return trees[c]


def path():
    files = files_of(rng.choice([b"HEAD", b"HEAD", rng.choice(commits)])) or [b"none"]
    f = rng.choice(files)
    kind = rng.random()
    if kind < 0.5:
        return f
    parts = f.split(b"/")
    if kind < 0.8:
        d = b"/".join(parts[:rng.randrange(1, len(parts) + 1)])
        return d + rng.choice([b"", b"", b"/"])
    if kind < 0.9:
        return rng.choice([b"*" + parts[-1], b"/".join(parts[:-1] + [parts[-1][:3] + b"*"]), b":(glob)**/" + parts[-1], b":(icase)" + f.upper(), b":(literal)" + f])
    if kind < 0.95:
        return b":!" + f
    return rng.choice([b"none", f + b"/x", f[:-1] or b"x"])


def tip():
    if rng.random() < 0.15:   # into what was merged long ago
        return b"HEAD~%d^2~%d" % (rng.randrange(min(len(line), 2000)), rng.randrange(1, 16))
    return rng.choice([b"HEAD", rng.choice(line), rng.choice(commits), b"HEAD~%d" % rng.randrange(min(len(line) - 1, 3000)), rng.choice(refs)])


def question():
    paths = [path() for _ in range(rng.choice([1, 1, 1, 1, 2, 3]))]
    if o.follow:
        paths = [rng.choice(files_of(rng.choice([b"HEAD", b"HEAD", rng.choice(commits)])) or [b"none"])]
    # What makes git compare whole trees takes it minutes in a large repository.
    wide = len(commits) > 10000 and any(p[:1] in b"*:" or p.count(b"/") < 1 for p in paths)
    wide = wide or o.window > 0 or o.follow and len(commits) > 10000
    r = 0.6 if wide else rng.random()
    if r < 0.35:
        revs = [b"HEAD"]
    elif r < 0.5:
        revs = [b"--all"]
    elif r < 0.75:
        k = rng.randrange(len(line) - 1)
        revs = [line[max(0, k - rng.randrange(1, (o.window or 200) if wide else 2000))], b"^" + line[k]] if wide or rng.random() < 0.6 else [tip() + b".." + tip()]
    elif r < 0.8:
        revs = [tip() + b"..." + tip()]
    else:
        revs = [tip() for _ in range(rng.randrange(1, 4))]
    more = [b"--follow", *rng.choice([[], [b"--name-status"], [b"-p"], [b"--raw"]])] if o.follow else []
    for _ in range(rng.choice([0, 0, 1, 1, 2])):
        more += rng.choice([[b"--first-parent"], [b"--no-merges"], [b"--merges"], [b"--reverse"], [b"-n%d" % rng.choice([1, 2, 5, 30])], [b"--skip=%d" % rng.randrange(40)],
                            [b"--since=%d" % rng.choice(dates)], [b"--until=%d" % rng.choice(dates)], [b"--no-renames"], [b"-C"], [b"-C40%", b"--name-status"], [b"--stat"], [b"--full-diff"], [b"-i"], [b"--pickaxe-regex"]])
    if o.few_hits and b"--reverse" not in more and rng.random() < 0.9:
        more = [x for x in more if not x.startswith(b"-n")] + [b"-n%d" % rng.choice([1, 1, 2, 3, 5, 5, 10, 20, 60])]
        if rng.random() < 0.5 and not o.full_diff:
            paths = []
    if o.full_diff and b"--follow" not in more:
        more.append(b"--full-diff")
        # What the first look cannot settle, and the last hits first.
        if rng.random() < 0.3:
            more += rng.choice([[b"-C", b"-C"], [b"-C", b"--find-copies-harder", b"--no-textconv"], [b"-M", b"-l1"]])
        if rng.random() < 0.3:
            more = [x for x in more if x != b"--reverse" and not x.startswith((b"-n", b"--skip"))] + [b"--reverse", b"-n%d" % rng.choice([1, 2, 3, 5, 10, 30, 100, 256])]
    word = rng.choice([b"the", b"if", b"return", b"int", b"TODO", b"self", b"static", b"x", b"error", b"=", b"zq_no_such_word", b"2011", b"function", b"struct"])
    look = [rng.choice([b"-S", b"-S", b"-G"]) + word]
    if look[0].startswith(b"-G") and b"--pickaxe-regex" in more:
        more = [x for x in more if x != b"--pickaxe-regex"]
    shape = rng.choice([[b"--format=%h %ct %p"], [b"--oneline"], [], [b"--format=%H%d"], [b"--decorate=short"]])
    return look + prints.some(rng, o.prints) + more + shape + revs + [b"--"] + paths


stop = time.time() + o.time
asked = compared = failed = 0
handed = collections.Counter()
while time.time() < stop:
    q = question()
    cmd = [os.fsencode(x) for x in ("-C", o.repo, "log")] + q
    try:
        want = subprocess.run([git] + cmd, env=env, capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        continue
    asked += 1
    for way in o.ways.split(","):
        got = subprocess.run([program] + cmd, env=dict(env, **ways[way]), capture_output=True)
        compared += 1
        if got.returncode == 125:
            handed[got.stderr.decode(errors="replace").strip()] += 1
            if got.stdout:
                failed += 1
                print("OUTPUT BEFORE HAND-OVER", way, q, flush=True)
        elif (got.returncode, got.stdout, got.stderr) != (want.returncode, want.stdout, want.stderr):
            failed += 1
            print("DIFFERENCE", way, b" ".join(q).decode(errors="replace"), got.returncode, got.stderr[:200], flush=True)
print("limits: %d questions, %d comparisons, %d handed to git, %d differences" % (asked, compared, sum(handed.values()), failed))
for why, n in handed.most_common(8):
    print("  %5d %s" % (n, why))
sys.exit(1 if failed else 0)
