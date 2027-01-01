#!/usr/bin/env python3
"""Changes every byte of git's own index in turn, and asks git and the program the same each time.

    staged.py --program P --git G [--step N] [--seed N]

git reads that file as soon as it meets a submodule, and when it is damaged, it gives up there, in the middle of a history. Then the program has
to stop at the same commit or to leave the search to git. All three versions of the format, an entry that is only intended and one that is
skipped. Where git itself crashes nothing is compared.
"""
import argparse
import collections
import os
import random
import subprocess
import sys
import tempfile

p = argparse.ArgumentParser()
p.add_argument("--program", default=os.environ.get("PICKAXE", "pickaxe")); p.add_argument("--git", default=os.environ.get("GIT", "git"))
p.add_argument("--step", type=int, default=1); p.add_argument("--seed", type=int, default=1)
a = p.parse_args(); rng = random.Random(a.seed)
env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE"))}
env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", LC_ALL="C", TZ="UTC", PICKAXE_NO_GIT="1", PICKAXE_NO_INDEX="1",
           GIT_AUTHOR_NAME="A", GIT_AUTHOR_EMAIL="a@example.com", GIT_COMMITTER_NAME="A", GIT_COMMITTER_EMAIL="a@example.com")
if os.path.isabs(a.git): env["PATH"] = os.path.dirname(a.git) + os.pathsep + env["PATH"]
differs = 0
for version in (2, 3, 4):
    with tempfile.TemporaryDirectory(prefix="staged-") as top:
        def run(*args): return subprocess.run(args, cwd=top, env=env, capture_output=True)
        def git(*args):
            r = run(a.git, *args); assert r.returncode == 0, (args, r.stderr); return r.stdout
        git("init", "-q")
        for i in range(4):
            for name in ("a b/.gitattributes", "a b/f.bin", "a/b/.gitattributes", "a/b/c/x.py", "d/" + "long" * 30 + ".c", "f0.py", "z/.gitattributes", "z/f"):
                os.makedirs(os.path.join(top, os.path.dirname(name)), exist_ok=True)
                with open(os.path.join(top, name), "w") as f: f.write("*.bin diff\n*.py diff=python\n" if name.endswith("attributes") and i == 0 else "x = %d\n" % rng.randrange(10 ** 6) if "attr" not in name else "*.bin -diff\n" * i + "*.c text\n")
            git("add", "."); git("update-index", "--add", "--cacheinfo", "160000,%040x,mod" % (i + 1)); git("commit", "-q", "-m", "c%d" % i)
        if version == 3:
            git("update-index", "--skip-worktree", "f0.py")
            with open(os.path.join(top, "new"), "w") as f: f.write("n\n")
            git("add", "-N", "new")
        if version == 4: git("update-index", "--index-version", "4")
        path = os.path.join(top, ".git", "index")
        with open(path, "rb") as f: d = f.read()
        assert d[7] == version, d[7]
        seen = collections.Counter()
        for kind in (0x40, 1, None):
            for k in range(0, len(d) - 20, a.step):
                new = d[k] ^ (kind or rng.randrange(1, 256))
                with open(path, "wb") as f: f.write(d[:k] + bytes([new]) + d[k + 1:])
                g, o = run(a.git, "log", "-G.", "--oneline"), run(a.program, "log", "-G.", "--oneline")
                if g.returncode < 0: seen["git crashes"] += 1
                elif o.returncode == 125: seen["handed to git"] += 1
                elif (o.returncode, o.stdout) == (g.returncode, g.stdout): seen["same, and git stops" if g.returncode else "same"] += 1
                else:
                    differs += 1; seen["DIFFERENT"] += 1
                    if differs < 9: print("DIFFERENCE version %d, byte %d is %d: exit %d and %d, %r" % (version, k, new, g.returncode, o.returncode, g.stderr[:90]))
        if seen["same"] < len(d): differs += 1; print("NOTHING to compare: the program hands nearly all of it to git")
        print("staged: version %d, %d bytes, %s" % (version, len(d), ", ".join("%s %d" % x for x in sorted(seen.items()))), flush=True)
print("staged: %d differences" % differs)
sys.exit(1 if differs else 0)
