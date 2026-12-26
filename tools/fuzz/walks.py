#!/usr/bin/env python3
"""The order and choice of commits alone: tangled histories with odd dates, ranges, path limits.

    python3 tools/fuzz/walks.py --program ./pickaxe --git /path/to/git --time 60 [--seed N]

`-G.` finds every commit that changes a line, so nothing that the walk gets wrong stays hidden.
"""
import argparse, os, random, shutil, subprocess, sys, tempfile, time

p = argparse.ArgumentParser()
p.add_argument("--program", required=True)
p.add_argument("--git", required=True)
p.add_argument("--time", type=float, default=60)
p.add_argument("--seed", type=int, default=1)
p.add_argument("--save")
o = p.parse_args()
program, git = os.path.abspath(o.program), os.path.abspath(o.git)
stop = time.time() + o.time
compared = failed = handed = 0
seed = o.seed
while time.time() < stop:
    rng = random.Random(seed)
    top = tempfile.mkdtemp(prefix="walks-")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE_", "LC_", "LANG"))}
    env.update(PATH=os.path.dirname(git) + ":" + env["PATH"], HOME=top, LC_ALL="C", TZ="UTC", GIT_CONFIG_NOSYSTEM="1", PICKAXE_NO_GIT="1", PICKAXE_CACHE_DIR=top + "/cache")
    if "PICKAXE_WAY" in os.environ:
        env["PICKAXE_WAY"] = os.environ["PICKAXE_WAY"]
    subprocess.run([git, "init", "-q", "--bare", "-b", "main", top + "/r"], check=True, env=env)
    n = rng.randrange(5, 90)
    skew = rng.choice([0, 3, 20, 200])
    paths = ["a/x", "a/y", "b/x", "b/d/z", "c"]
    # Few values, so that sides agree often and merges are simplified.
    states, out = [], []
    for i in range(n):
        k = 0 if i == 0 or rng.random() < 0.04 else rng.choice([1, 1, 1, 2, 2, 3])
        parents = []
        while len(parents) < min(k, i):
            q = rng.choice([i - 1, max(0, i - rng.randrange(1, 12)), rng.randrange(i)])
            if q not in parents:
                parents.append(q)
        files = dict(rng.choice([states[q] for q in parents])) if parents else {}
        for f in rng.sample(paths, rng.choice([0, 1, 1, 2])):
            if rng.random() < 0.15:
                files.pop(f, None)
            else:
                files[f] = "%s %d\n" % (f, rng.randrange(3))
        states.append(files)
        when = 1700000000 + i * rng.choice([0, 1, 1]) + (rng.randrange(-skew, skew + 1) if skew else 0)
        out.append("commit refs/heads/%s\nmark :%d\ncommitter C <c@example.com> %d +0000\ndata 1\n%s\n" % ("t%d" % i, i + 1, when, "m"))
        if parents:
            out.append("from :%d\n" % (parents[0] + 1) + "".join("merge :%d\n" % (q + 1) for q in parents[1:]))
        out.append("deleteall\n" + "".join("M 100644 inline %s\ndata %d\n%s\n" % (f, len(t), t) for f, t in sorted(files.items())))
    subprocess.run([git, "fast-import", "--quiet"], cwd=top + "/r", env=env, input="".join(out).encode(), check=True)
    if rng.random() < 0.5:
        subprocess.run([git, "commit-graph", "write", "--reachable"] + rng.choice([[], ["--changed-paths"]]), cwd=top + "/r", env=env, check=True, stderr=subprocess.DEVNULL)
    for _ in range(60):
        ref = lambda: "t%d" % rng.choice([n - 1, rng.randrange(n), max(0, n - 1 - rng.randrange(8))])
        revs = rng.choice([[ref()], [ref(), "--not", ref()], [ref(), "^" + ref()], [ref() + ".." + ref()], [ref(), ref(), "--not", ref(), ref()], ["--all"],
                           ["--all", "--not", ref()], [ref() + "..." + ref()], [ref(), "--since=%d" % (1700000000 + rng.randrange(n))], [ref(), "--until=%d" % (1700000000 + rng.randrange(n))]])
        more = rng.choice([[], [], [], ["--reverse"], ["--first-parent"], ["--no-merges"], ["-n%d" % rng.randrange(1, 9)], ["--skip=%d" % rng.randrange(9)]])
        limit = rng.choice([[], ["--", "a"], ["--", "a"], ["--", "b"], ["--", "a/x", "c"], ["--", "b/d"], ["--", "*x"], ["--", ":!a"], ["--", "none"]])
        args = ["log", "-G.", "--format=%h %ct"] + more + revs + limit
        want = subprocess.run([git] + args, cwd=top + "/r", env=env, capture_output=True)
        for index in ({}, {"PICKAXE_NO_INDEX": "1"})[rng.randrange(2):]:
            got = subprocess.run([program] + args, cwd=top + "/r", env=dict(env, **index), capture_output=True)
            compared += 1
            if got.returncode == 125:
                handed += 1
            elif (got.returncode, got.stdout, got.stderr) != (want.returncode, want.stdout, want.stderr):
                failed += 1
                print("DIFFERENCE seed %d: %s" % (seed, " ".join(args)), "(no index)" if index else "")
                if o.save:
                    shutil.copytree(top, "%s-%d" % (o.save, seed), dirs_exist_ok=True)
    shutil.rmtree(top)
    seed += 1
print("walks: %d histories, %d comparisons, %d handed to git, %d differences" % (seed - o.seed, compared, handed, failed))
sys.exit(1 if failed else 0)
