#!/usr/bin/env python3
"""Searches whose reader goes away while the index is being written, one after the other on the same index, and full questions between them.

    leaving.py --program P [--git G] [--seed N] [--time SECONDS]

Small histories with merges, moves, links, submodules, converters and large files, to which commits are added between searches. Each index that is
saved on the way is read by index_check.py, and each full answer has to be git's. No `.part` file may stay behind.
"""
import argparse
import collections
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time

import common
import index_check
from common import SETTINGS, pick

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--program", required=True)
p.add_argument("--git", default="git")
p.add_argument("--seed", type=int, default=1)
p.add_argument("--time", type=float, default=60)
o = p.parse_args()
GIT, PROG, seed, limit = os.path.abspath(shutil.which(o.git)), os.path.abspath(o.program), o.seed, o.time
HOME = tempfile.mkdtemp(prefix="leaving-", dir=common.scratch_base())
end = time.time() + limit
BASE = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE_", "LC_", "XDG_"))}
BASE.update(PATH=os.path.dirname(GIT) + os.pathsep + os.environ["PATH"], HOME="/nonexistent", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", LC_ALL="C", TZ="UTC", PICKAXE_BACKGROUND="0")
count = collections.Counter(); why = collections.Counter(); bad = 0

def line(rng, n=[0]):
    n[0] += 1
    return b" ".join([rng.choice([b"foo", b"bar", b"return", b"x", b"if (a)", b"count", b"}", b"zeta"]) for _ in range(rng.randrange(1, 4))] + ([b"u%d" % n[0]] if rng.random() < .8 else [])) + b"\n"

def text(rng, big):
    k = rng.choice([1, 2, 5, 10, 30]) if not big else rng.choice([200, 800])
    t = [line(rng) for _ in range(k)]
    if rng.random() < .1: t[-1] = t[-1][:-1]
    if rng.random() < .07: t.insert(rng.randrange(len(t) + 1), b"a\0b" + line(rng))
    return t

class Repo:
    def __init__(self, rng, path):
        self.path, self.rng = path, rng
        subprocess.run([GIT, "init", "-q", "-b", "main", path], env=BASE, check=True)
        n = rng.choice([20, 60, 120, 250, 250])
        self.conv = rng.random() < .15
        out = []; w = out.append
        states = {}; order = []; mark = 0; blobs = [0]
        tips = [None]
        self.links = rng.random() < .4
        burst = rng.random() < .4
        date = 1500000000
        dirs = [b"", b"a/", b"b/", b"a/c/", b"d/e/f/", b"g/"]
        k = 0
        names = [rng.choice(dirs) + rng.choice([b"m", b"n", b"p", b"q", b"r"]) + b"%d" % i + rng.choice([b".c", b".txt", b".cv", b""]) for i in range(40)]
        for i in range(1, n + 1):
            date += rng.choice([0, 1, 60, 60, 3600]) if rng.random() < .95 else -5000
            par = []
            files = {}
            if order:
                p = order[-1] if rng.random() < .75 else rng.choice(order[-12:])
                par = [p]; files = dict(states[p])
                if rng.random() < .15 and len(order) > 3:
                    o = rng.sample(order[-15:], min(len(order[-15:]), rng.choice([1, 1, 1, 2])))
                    par += [x for x in o if x != p]
                    for x in par[1:]:
                        for f, v in states[x].items():
                            if f not in files or rng.random() < .3: files[f] = v
                if rng.random() < .01: par = []; files = {}
            m = rng.choice([0, 1, 1, 1, 2, 3, 5])
            if burst and rng.random() < .1: m = 25
            if not files: m = max(m, 6)
            for _ in range(m):
                have = list(files)
                op = rng.random()
                if op < .55 and have:
                    f = rng.choice(have); kind, t = files[f]
                    if kind in (b"160000", b"120000"): t = [b"%040x" % rng.randrange(1, 9)] if kind == b"160000" else [b"m1.c%d" % rng.randrange(4)]
                    else:
                        t = list(t)
                        for _ in range(rng.choice([1, 1, 2, 6])):
                            z = rng.random()
                            if z < .5 or not t: t.insert(rng.randrange(len(t) + 1), line(rng) if (not t or t[-1].endswith(b"\n")) else b"k" + line(rng))
                            elif z < .8: t.pop(rng.randrange(len(t)))
                            else: t[rng.randrange(len(t))] = line(rng)
                    files[f] = (kind, t)
                elif op < .75 or not have:
                    f = rng.choice(names)
                    if any(x.startswith(f + b"/") for x in files): continue
                    if self.links and rng.random() < .15: files[f] = (b"160000", [b"%040x" % rng.randrange(1, 9)])
                    elif rng.random() < .05: files[f] = (b"120000", [b"target%d" % rng.randrange(5)])
                    else: files[f] = (b"100644", text(rng, rng.random() < .05))
                elif op < .84: del files[rng.choice(have)]
                elif op < .94:
                    f = rng.choice(have); g = rng.choice(names)
                    v = files.pop(f)
                    if rng.random() < .3 and v[0] == b"100644": v = (v[0], list(v[1]) + [line(rng)])
                    files[g] = v
                else:
                    f = rng.choice(have)
                    if files[f][0] in (b"100644", b"100755"): files[f] = (b"100755" if files[f][0] == b"100644" else b"100644", files[f][1])
            msg = b"c%d %s\n" % (i, rng.choice([b"foo", b"fix", b"zeta"]))
            who = rng.choice([b"A <a@x>", b"B <b@x>"])
            w(b"commit refs/keep/x\nmark :%d\nauthor %s %d +0000\ncommitter %s %d +0000\ndata %d\n%s" % (i, who, date, who, date, len(msg), msg))
            if par:
                w(b"from :%d\n" % par[0])
                for x in par[1:]: w(b"merge :%d\n" % x)
            elif order: out[-1] = out[-1].replace(b"refs/keep/x", b"refs/keep/y%d" % i)
            w(b"deleteall\n")
            for f, (kind, t) in sorted(files.items()):
                if kind == b"160000": w(b"M 160000 %s %s\n" % (t[0], f))
                else:
                    d = b"".join(t); w(b"M %s inline %s\ndata %d\n%s\n" % (kind, f, len(d), d))
            states[i] = files; order.append(i)
        marks = path + ".marks"
        subprocess.run([GIT, "-C", path, "fast-import", "--quiet", "--force", "--export-marks=" + marks], input=b"".join(out), env=BASE, check=True)
        ids = dict(x.split() for x in open(marks))
        self.ids = [ids[":%d" % i] for i in order]
        for r in subprocess.run([GIT, "-C", path, "for-each-ref", "--format=%(refname)"], env=BASE, capture_output=True, text=True).stdout.split():
            subprocess.run([GIT, "-C", path, "update-ref", "-d", r], env=BASE)
        self.at = 0
        if self.conv:
            open(path + "/.gitattributes", "w").write("*.cv diff=up\n*.txt -diff\n")
            subprocess.run([GIT, "-C", path, "config", "diff.up.textconv", "tr a-z A-Z <"], env=BASE)
        elif rng.random() < .2: open(path + "/.gitattributes", "w").write("*.txt binary\nq* diff\n")
        self.grow(rng.choice([.3, .6, .9, 1]))
        self.wants = {}
        self.names = names
        self.tokens = n
    def grow(self, part):
        n = len(self.ids); self.at = max(self.at, min(n, max(1, int(n * part))))
        refs = "update refs/heads/main %s\n" % self.ids[self.at - 1]
        for b in range(self.rng.choice([0, 1, 3])): refs += "update refs/heads/b%d %s\n" % (b, self.ids[self.rng.randrange(self.at)])
        subprocess.run([GIT, "-C", self.path, "update-ref", "--stdin"], input=refs.encode(), env=BASE, check=True)
        if self.rng.random() < .3: subprocess.run([GIT, "-C", self.path, "commit-graph", "write", "--reachable"] + (["--changed-paths"] if self.rng.random() < .5 else []), env=BASE, stderr=subprocess.DEVNULL)
        self.wants = {}

def question(rng, repo, full):
    u = "u%d" % rng.randrange(1, max(2, line.__defaults__[0][0]))
    z = rng.random()
    if full:
        words = [["-Sfoo"], ["-S" + u], ["-Szq_none"], ["-G."], ["-Gfoo"], ["-G" + u], ["-Gu[0-9]*7"], ["-Sx.*u", "--pickaxe-regex"], ["-S.", "--pickaxe-regex"], ["-Su"], ["-Sreturn"], ["-Gzq_none"], ["-S1"], ["-SFOO"], ["-Sm1.c"], ["-SSubproject"], ["-S0000"]]
    else:
        words = [["-Sfoo"], ["-G."], ["-Gfoo"], ["-S.", "--pickaxe-regex"], ["-Su"], ["-Sreturn"], ["-S" + u], ["-Sx", "--pickaxe-regex"], ["-Gu[0-9]*7"]]
    a = ["log"] + rng.choice(words)
    a += rng.choice([["--oneline"], ["--oneline"], ["--format=%H"], [], ["-p"], ["--stat"], ["--raw"], ["--name-status", "--oneline"], ["-p", "--stat"], ["--dirstat"], ["--shortstat", "--format=%h"]])
    if rng.random() < .15: a += ["--full-diff"]
    if rng.random() < .12: a += ["--pickaxe-all"]
    if rng.random() < .15: a += [rng.choice(["--no-renames", "-M90%", "-C", "-C", "--diff-filter=A", "--diff-filter=MR", "--no-textconv", "--text", "--reverse", "--topo-order", "--graph", "-i"])]
    if rng.random() < .3: a += [rng.choice(["-m", "-c", "--cc", "--first-parent", "--first-parent", "-m"])]
    if rng.random() < .15: a += ["-n%d" % rng.choice([1, 3, 10, 40])]
    if rng.random() < .05: a += [rng.choice(["--author=A", "--grep=foo", "--merges", "--no-merges", "--skip=5"])]
    z = rng.random()
    if z < .25: a += ["--all"]
    elif z < .4: a += [repo.ids[rng.randrange(repo.at)]]
    elif z < .45: a += [repo.ids[rng.randrange(repo.at)] + "..main"]
    if rng.random() < .3: a += ["--"] + [x for x in rng.sample(["a", "b", "d/e", "g", "a/c", "*.c", ":!a", "nowhere", repo.names[0].decode(), repo.names[3].decode()], rng.choice([1, 1, 2]))]
    return a

def draw(rng):
    s = {k: pick(rng, t) for k, t in SETTINGS.items()}
    s = {k: v for k, v in s.items() if v and k != "BLOOD_THREADS"}
    if rng.random() < .5: s = {k: v for k, v in s.items() if rng.random() < .4}
    return s

def show(a, s, repo, cache): return "cd %s && env %s PICKAXE_CACHE_DIR=%s PROG %s" % (repo.path, " ".join("%s=%s" % x for x in sorted(s.items())), cache, common.quote_all(a))

n = seed * 1000
while time.time() < end and bad < 6:
    n += 1
    rng = random.Random(n)
    top = tempfile.mkdtemp(prefix="r%d-" % n, dir=HOME)
    repo = Repo(rng, top + "/repo")
    cache = top + "/cache"; os.mkdir(cache)
    env0 = {**BASE, "PICKAXE_CACHE_DIR": cache, "PICKAXE_NO_GIT": "1"}
    steady = draw(rng); log = []; failed = False
    for step in range(rng.choice([15, 30, 60])):
        if time.time() > end or failed: break
        if rng.random() < .12: repo.grow(rng.random()); log.append("grow %d" % repo.at)
        if rng.random() < .12:
            shutil.rmtree(cache); os.mkdir(cache); log.append("empty cache")
        s = steady if rng.random() < .5 else draw(rng)
        # one that is left
        if rng.random() < .75:
            s = dict(s)
            if rng.random() < .85: s["PICKAXE_WAY"] = "index"
            if rng.random() < .7: s["PICKAXE_BATCH"] = str(rng.choice([1, 2, 3, 7, 30, 100]))
            if rng.random() < .8: s.pop("PICKAXE_LIMIT", None)
            a = question(rng, repo, False)
            before = sorted(os.listdir(cache + "/" + d) for d in os.listdir(cache) if os.path.isdir(cache + "/" + d))
            r, w = os.pipe()
            p = subprocess.Popen([PROG, *a], cwd=repo.path, env={**env0, **s, "PICKAXE_TIMES": "1"}, stdin=subprocess.DEVNULL, stdout=w, stderr=subprocess.PIPE)
            os.close(w)
            want = rng.choice([0, 1, 1, 1, 10, 200, 1000, 5000])
            got = 0
            while got < want:
                d = os.read(r, want - got)
                if not d: break
                got += len(d)
            if rng.random() < .5: time.sleep(rng.choice([rng.random() ** 3 / 100, .005]))   # one that does something with it first
            os.close(r)
            try: said = p.communicate(timeout=20)[1]
            except subprocess.TimeoutExpired:
                p.kill(); print("HANGS", n, show(a, s, repo, cache), flush=True); bad += 1; failed = True; break
            count["left"] += 1
            count["left, code %d" % p.returncode] += 1
            other = [x for x in said.splitlines() if b" us  " not in x and not x.startswith((b"pickaxe: handed", b"warning"))]
            if b"saving" in said and p.returncode in (141, -13): count["left and saved"] += 1
            elif b"saving" in said: count["saved, perhaps left"] += 1
            if p.returncode not in (0, 141, -13, 125) or other:
                print("ODD END", n, p.returncode, other[:3], show(a, s, repo, cache), flush=True)
                if p.returncode < 0 or p.returncode in (101, 134): bad += 1
            parts = [f for d, _, fs in os.walk(cache) for f in fs if f.endswith(".part")]
            if parts: print("LEFT BEHIND", n, p.returncode, show(a, s, repo, cache), flush=True); bad += 1; failed = True
            if b"saving" in said:
                try: wrong, st = index_check.check(cache, repo.path, GIT, BASE)
                except (AssertionError, IndexError, ValueError, struct.error) as e: wrong, st = ["cannot be read: %r" % e], None
                if st:
                    count["index checked"] += 1
                    if st[2] < st[0]: count["of these with holes"] += 1
                    if st[2] < st[1]: count["of these with lists without records"] += 1
                    if st[5] > 1: count["of these with segments"] += 1
                    if st[6]: count["of these with patches"] += 1
                else: count["saving saved nothing"] += 1
                if wrong: print("WRONG INDEX", n, wrong[:5], len(wrong), st, show(a, s, repo, cache), flush=True); bad += 1; failed = True; shutil.copytree(cache, top + "/cache.bad")
            log.append("left after %d (%d): " % (want, p.returncode) + show(a, s, repo, cache))
        for _ in range(rng.choice([1, 2, 4])):
            s = steady if rng.random() < .5 else draw(rng)
            if rng.random() < .5: s = {**s, "PICKAXE_WAY": "index"}
            a = question(rng, repo, True)
            key = tuple(a)
            r = common.run([PROG, *a], {**env0, **s}, repo.path, 20)
            log.append("asked (%s): " % r.code + show(a, s, repo, cache))
            if r.handed: count["handed"] += 1; why[r.handed] += 1; continue
            if key not in repo.wants: repo.wants[key] = common.run([GIT, *a], BASE, repo.path, 20)
            g = repo.wants[key]
            if g.code is None: count["git hangs"] += 1; continue
            count["compared"] += 1
            if not r.same(g):
                clean = tempfile.mkdtemp(prefix="clean-", dir=top)
                r2 = common.run([PROG, *a], {**env0, **s, "PICKAXE_CACHE_DIR": clean}, repo.path, 20)
                r3 = common.run([PROG, *a], {**env0, "PICKAXE_NO_INDEX": "1"}, repo.path, 20)
                print("DIFFERENT", n, "codes git %s, program %s; lines %d %d; err %r %r; with an empty cache %s; without index %s\n   " % (g.code, r.code, len(g.out.splitlines()), len(r.out.splitlines()), g.err[:200], r.err[:200], r2.same(g), r3.same(g)), show(a, s, repo, cache), flush=True)
                bad += 1; failed = True
                shutil.copytree(cache, top + "/cache.bad")
                break
    if failed:
        open(top + "/log", "w").write("\n".join(log)); print("   kept", top, flush=True)
    else: shutil.rmtree(top)
print("leaving: histories %d to %d, %d readers that left, %d indexes read, %d comparisons, %d handed to git, %d wrong" % (seed * 1000 + 1, n, count["left"], count["index checked"], count["compared"], count["handed"], bad))
print("  " + ", ".join("%s %d" % x for x in sorted(count.items())) + "; handed over: " + "; ".join("%s %d" % x for x in why.most_common(6)))
if not bad: shutil.rmtree(HOME, ignore_errors=True)
sys.exit(1 if bad or not count["compared"] else 0)
