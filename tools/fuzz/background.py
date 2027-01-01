#!/usr/bin/env python3
"""Searches while another process writes the index, or is said to: each answer has to be git's, and every index that is left has to be sound.

    background.py --program P [--git G] [--seed N] [--time SECONDS] [REPO...]

The histories have some hundred to some thousand commits, so that a search takes long enough for something to happen in the middle of it. REPO: real
ones to ask as well. What may happen:

    alone       a first search, and the next ones as soon as it has ended
    together    several first searches at once
    left        a first search whose reader goes away
    killed      whoever writes the index is killed
    appears     a search is told that somebody writes the index, and it appears in the middle of it
    vanishes    the same, but the one who writes it ends without one
    limited     no file may get large, and the system ends whoever writes more than that
    repacked    git packs the repository anew, again and again, while all of this goes on

Each search is handed one more open pipe than it needs, as some shells do, and whoever reads from that must not have to wait for the index.

And at first, once: in a clone that lacks files and would have to fetch them, nobody asks the other side for anything, and nothing is left behind.
"""
import argparse
import collections
import fcntl
import glob
import os
import random
import resource
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

import common
import index_check

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--program", required=True)
p.add_argument("--git", default="git")
p.add_argument("--seed", type=int, default=1)
p.add_argument("--time", type=float, default=60)
p.add_argument("repos", nargs="*")
o = p.parse_args()
GIT, PROG = os.path.abspath(shutil.which(o.git)), os.path.abspath(o.program)
ENV = {**common.base_env(GIT, {"PICKAXE_NO_GIT": "1"})}
del ENV["PICKAXE_BACKGROUND"]
TOP = tempfile.mkdtemp(prefix="background-", dir=common.scratch_base())
count, bad = collections.Counter(), 0
WORDS = [b"foo", b"bar", b"return", b"x", b"if (a)", b"count", b"}", b"zeta"]


def make(rng, path):
    """A history with merges, moves and branches, from fast-import."""
    subprocess.run([GIT, "init", "-q", "-b", "main", path], env=ENV, check=True)
    # How long a short id is depends on the number of objects, and that is twice as large for a moment while git packs them anew.
    subprocess.run([GIT, "-C", path, "config", "core.abbrev", "9"], env=ENV, check=True)
    n, out, files, tip, side, date, k = rng.choice([150, 600, 1500, 3000]), [], {}, None, None, 1500000000, 0
    names = [b"%s/f%d.%s" % (d, i, e) for d in (b"a", b"b/c", b"d") for i in range(6) for e in (b"c", b"txt")]
    for i in range(1, n + 1):
        date += rng.choice([0, 1, 60, 3600, -30])
        out.append(b"commit refs/heads/%s\nmark :%d\ncommitter %s <w@example.com> %d +0000\ndata <<E\nwork %d %s\nE\n" % (b"side" if side and rng.random() < .3 else b"main", i, rng.choice([b"Ann", b"Bob", b"Eve Long"]), date, i, rng.choice(WORDS)))
        here = b"side" in out[-1].split(b"\n")[0]
        if here: out.append(b"from :%d\n" % side)
        elif tip: out.append(b"from :%d\n" % tip)
        if not here and side and tip and rng.random() < .1: out.append(b"merge :%d\n" % side); side = None
        for _ in range(rng.choice([1, 1, 2, 4])):
            f = rng.choice(names); t = files.setdefault(f, [])
            for _ in range(rng.choice([1, 2, 5, 40])): k += 1; t.insert(rng.randrange(len(t) + 1), b" ".join(rng.choice(WORDS) for _ in range(rng.randrange(1, 4))) + (b" u%d" % k if rng.random() < .7 else b""))
            for _ in range(rng.choice([0, 1, 3, 30])):
                if t: t.pop(rng.randrange(len(t)))
            d = b"\n".join(t) + b"\n"
            out.append(b"M 100644 inline %s\ndata %d\n%s\n" % (f, len(d), d))
        out.append(b"\n")
        if here: side = i
        else:
            tip = i
            if side is None and rng.random() < .1: side = i
    subprocess.run([GIT, "-C", path, "fast-import", "--quiet", "--force"], input=b"".join(out), env=ENV, check=True)
    subprocess.run([GIT, "-C", path, "reset", "-q", "--hard", "main"], env=ENV, check=True)
    if rng.random() < .3: subprocess.run([GIT, "-C", path, "commit-graph", "write", "--reachable", "--changed-paths"], env=ENV, stderr=subprocess.DEVNULL)
    if rng.random() < .7: subprocess.run([GIT, "-C", path, "repack", "-adq"], env=ENV)
    return path


def question(rng, real):
    """Mostly what takes the whole history. `real`: in a real repository, where the words are others."""
    words = ["return", "test", "error", "static", "deprecated", "zqxjkw", "the", "import"] if real else ["foo", "zeta", "u7", "u77", "u1234", "nothing", "count", "if (a)"]
    a = ["log", rng.choice(["-S", "-S", "-G"]) + rng.choice(words)]
    a += rng.choice([["--oneline"], ["--oneline"], ["--format=%H %s"], [], ["--stat"], ["--name-status", "--oneline"], ["-p"] if not real else ["--raw"]])
    a += rng.choice([[], [], [], [], ["-n1"], ["-n7"], ["-n40"], ["--reverse"], ["--author=Bob"], ["--grep=zeta"], ["--no-merges"], ["--first-parent"], ["--topo-order"], ["--graph"]])
    a += rng.choice([[], [], [], [], ["--all"], ["HEAD~30"], ["HEAD~120.."], ["--since=2017-07-20"]])
    if rng.random() < .15: a += ["--", rng.choice(["a", "b/c", "d/f1.c"]) if not real else rng.choice(["*.md", "lib", "t"])]
    return a


class Place:
    """A repository, a cache folder of its own, and what git says."""

    def __init__(self, repo, cache, real):
        self.repo, self.cache, self.real, self.wants, self.pipes, self.limit = repo, cache, real, {}, {}, 0
        os.makedirs(cache, exist_ok=True)

    def want(self, a):
        if tuple(a) not in self.wants: self.wants[tuple(a)] = common.run([GIT, *a], ENV, self.repo, 120)
        return self.wants[tuple(a)]

    def begin(self, a, more):
        r, w = os.pipe()
        limit = (lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (self.limit, self.limit))) if self.limit else None
        p = subprocess.Popen([PROG, *a], cwd=self.repo, env={**ENV, **more, "PICKAXE_CACHE_DIR": self.cache}, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, pass_fds=[w], preexec_fn=limit)
        os.close(w); self.pipes[p.pid] = r
        return p

    def let_go(self, p):
        """Whether the pipe that was handed down has been closed by all, although somebody may still write the index."""
        global bad
        r = self.pipes.pop(p.pid)
        gone = bool(select.select([r], [], [], 2)[0]) and os.read(r, 1) == b""
        os.close(r)
        if not gone: bad += 1; print("SOMEBODY HOLDS ON TO A PIPE", self.repo, keepers(), flush=True)
        return gone

    def end(self, p, a, what, more):
        """Compares. False when it differs."""
        global bad
        out, err = p.communicate(timeout=120)
        if not self.let_go(p): return False
        if p.returncode == common.HANDED_CODE and b"handed to git" in err: count["handed to git"] += 1; return True
        g = self.want(a); count["compared"] += 1; count[what] += 1
        if (p.returncode, out, err) == (g.code, g.out, g.err): return True
        bad += 1
        print("DIFFERENT (%s) cd %s && env %s %s\n  codes %s %s, lines %d %d, %r" % (what, self.repo, " ".join("%s=%s" % x for x in more.items()), common.quote_all(a), g.code, p.returncode, len(g.out.splitlines()), len(out.splitlines()), err[:300]), flush=True)
        return False

    def ask(self, rng, what, more={}):
        a = question(rng, self.real)
        return self.end(self.begin(a, more), a, what, more)

    def folder(self):
        """The one of the index, once there is any."""
        d = [x for x in glob.glob(self.cache + "/*/") if len(os.path.basename(x[:-1])) == 16]
        return d[0] if d else None

    def writes(self):
        d = self.folder()
        try:
            if not d or open(d + "later").read() != "at it": return False
            with open(d + "lock") as f: fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            return time.time() - os.stat(d + "later").st_mtime < .2
        except BlockingIOError: return True
        except OSError: return False

    def rest(self):
        """Waits for whoever writes the index. He has to be done some time."""
        t = time.time()
        while self.writes():
            if time.time() - t > 60: return False
            time.sleep(.002)
        return True

    def is_sound(self, what):
        global bad
        if self.real: return True
        wrong, st = index_check.check(self.cache, self.repo, GIT, ENV)
        if st: count["indexes read"] += 1
        parts = glob.glob(self.cache + "/*/*.part")
        if parts and what != "killed": wrong = wrong + ["a file is left: %s" % parts]
        if wrong: bad += 1; print("WRONG INDEX (%s) %s %s: %s" % (what, self.repo, self.cache, wrong[:4]), flush=True)
        return not wrong

    def forget(self):
        shutil.rmtree(self.cache); os.makedirs(self.cache)


def keepers():
    """The processes that write an index for this program, and for which repository. None of them may run in that one: Windows would lock it."""
    global bad
    out = []
    for d in glob.glob("/proc/[0-9]*"):
        try: c = open(d + "/cmdline", "rb").read().split(b"\0")
        except OSError: continue
        if len(c) < 4 or c[0] != PROG.encode() or c[1:3] != [b"--write-index", b"-C"]: continue
        here, place = os.path.realpath(d + "/cwd"), os.path.realpath(c[3].decode())
        if (here + "/").startswith(place + "/"): bad += 1; print("A KEEPER STANDS IN THE WAY", here, flush=True)
        out.append((int(d[6:]), place))
    return out


def scene(rng, x):
    what = rng.choice(["alone", "alone", "together", "left", "killed", "limited", "appears", "appears", "vanishes"] + ([] if x.real else ["repacked"]))
    more = {} if rng.random() < .6 else {k: v for k, v in {"PICKAXE_LOOK": rng.choice(["", "1", "3000"]), "PICKAXE_GLANCE": rng.choice(["", "1"]), "PICKAXE_BATCH": rng.choice(["", "7", "100"]), "PICKAXE_PRINT": rng.choice(["", "1"])}.items() if v}
    x.forget()
    if what == "repacked":
        stop = threading.Event()
        def packs():
            while not stop.is_set():
                subprocess.run([GIT, "-C", x.repo] + rng.choice([["repack", "-adfq"], ["repack", "-adq"], ["gc", "-q", "--prune=now"], ["repack", "-dq"]]), env=ENV, capture_output=True); count["packed anew"] += 1
        t = threading.Thread(target=packs); t.start()
        try: fine = all(x.ask(rng, what, more) for _ in range(6)) and x.rest()
        finally: stop.set(); t.join()
        return fine and x.is_sound(what) and x.ask(rng, "after that", more)
    if what == "limited":
        x.limit = rng.choice([1000, 5000, 20000, 60000, 200000])
        try: fine = all(x.ask(rng, what, more) for _ in range(rng.choice([2, 4, 6])))
        finally: x.limit = 0
        return fine and x.rest()
    if what in ("alone", "together", "left", "killed"):
        if what == "together":
            qs = [question(rng, x.real) for _ in range(3)]
            ps = [x.begin(a, more) for a in qs]
            if not all([x.end(q, a, what, more) for q, a in zip(ps, qs)]): return False
        elif what == "left":
            q = x.begin(question(rng, x.real), more); os.read(q.stdout.fileno(), rng.choice([1, 100, 4000])); q.stdout.close(); err = q.stderr.read(); q.wait(); count[what] += 1
            if not x.let_go(q): return False
            if q.returncode not in (0, 141, -13, common.HANDED_CODE): print("ODD END", q.returncode, err[:300], x.repo, flush=True); return False
        elif not x.ask(rng, what, more): return False
        if what == "killed":
            time.sleep(rng.random() ** 2 * .1)
            for pid, cwd in keepers():
                if cwd == os.path.realpath(x.repo):
                    try: os.kill(pid, signal.SIGKILL); count["keepers killed"] += 1
                    except OSError: pass
            for _ in range(2):
                if not x.ask(rng, what, more): return False
            for _ in range(1000):
                if not any(cwd == os.path.realpath(x.repo) for _, cwd in keepers()): break
                time.sleep(.005)
            return x.is_sound(what)
        for _ in range(rng.choice([1, 3])):
            if not x.ask(rng, what, more): return False
            time.sleep(rng.choice([0, 0, rng.random() * .05]))
        if not x.rest(): print("NEVER ENDS", x.repo, x.cache, flush=True); return False
        if not x.is_sound(what): return False
        return x.ask(rng, "with the index", more)
    # Somebody else holds the lock, and puts an index in place, or not.
    ready = x.cache + ".ready"
    if not os.path.isdir(ready):
        subprocess.run([PROG, "log", "-Szq_nothing", "-n1"], cwd=x.repo, env={**ENV, "PICKAXE_CACHE_DIR": ready, "PICKAXE_BACKGROUND": "wait"}, capture_output=True)
    there = [d for d in glob.glob(ready + "/*/") if os.path.exists(d + "head")]
    if not there: print("NO INDEX", x.repo, flush=True); return False
    d = x.cache + "/" + os.path.basename(there[0][:-1]) + "/"; os.makedirs(d)
    for f in os.listdir(ready):   # what is noted about git
        if os.path.isfile(ready + "/" + f): shutil.copy(ready + "/" + f, x.cache + "/" + f)
    lock = open(d + "lock", "w"); fcntl.flock(lock, fcntl.LOCK_EX)
    open(d + "later", "w").write("at it")
    a = question(rng, x.real); x.want(a)
    begun = time.time(); q = x.begin(a, more)
    time.sleep(rng.random() ** 2 * rng.choice([.01, .05, .3 if not x.real else 1]))
    if q.poll() is None: count["in the middle"] += 1
    if what == "appears":
        for f in sorted(os.listdir(there[0]), key=lambda f: f == "head"): shutil.copy(there[0] + f, d + f + ".tmp"); os.rename(d + f + ".tmp", d + f)
    if rng.random() < .5 and os.path.exists(d + "later"): os.remove(d + "later")
    fcntl.flock(lock, fcntl.LOCK_UN); lock.close()
    if not x.end(q, a, what, more): return False
    return x.rest() and x.ask(rng, "after that", more)


def no_requests():
    """A partial clone, whose other side notes each request."""
    global bad
    d = tempfile.mkdtemp(prefix="partial-", dir=TOP); asked = d + "/asked"
    make(random.Random(1), d + "/from")
    subprocess.run([GIT, "-C", d + "/from", "config", "uploadpack.allowFilter", "true"], env=ENV, check=True)
    with open(d + "/serve", "w") as f: f.write("#!/bin/sh\necho asked >> '%s'\nexec '%s' upload-pack \"$@\"\n" % (asked, GIT))
    os.chmod(d + "/serve", 0o755)
    for k, how in enumerate((["--filter=blob:none"], ["--filter=tree:0"], [])):
        to = "%s/to%d" % (d, k)
        subprocess.run([GIT, "clone", "-q", "--no-checkout", "-u", d + "/serve", *how, "file://" + d + "/from", to], env=ENV, check=True)
        if not how: subprocess.run([GIT, "-C", to, "config", "remote.origin.promisor", "true"], env=ENV, check=True)
        for q in (["log", "-Sfoo"], ["log", "-Gu7", "-n3", "--all"], ["log", "-Sfoo", "--", "a"]):
            open(asked, "w").close()
            for way in ({}, {"PICKAXE_BACKGROUND": "wait"}, {"PICKAXE_BACKGROUND": "0"}):
                cache = "%s/cache%d" % (d, k)
                r = common.run([PROG, *q], {**ENV, **way, "PICKAXE_CACHE_DIR": cache}, to, 60)
                count["asked in a partial clone"] += 1
                time.sleep(.02)
                if os.path.getsize(asked) or any(c == os.path.realpath(to) for _, c in keepers()) or glob.glob(cache + "/*/*"):
                    bad += 1; print("IN A PARTIAL CLONE %s %s %s: %d requests, %s" % (how, q, way, open(asked).read().count("asked"), glob.glob(cache + "/*/*")), r.code, r.err[:200], flush=True)


no_requests()
end, n = time.time() + o.time, o.seed * 1000
while time.time() < end and bad < 5:
    n += 1; rng = random.Random(n)
    real = o.repos and rng.random() < .5
    top = tempfile.mkdtemp(prefix="r%d-" % n, dir=TOP)
    x = Place(os.path.abspath(rng.choice(o.repos)) if real else make(rng, top + "/repo"), top + "/cache", bool(real))
    fine = True
    for _ in range(12):
        if time.time() > end or not fine: break
        fine = scene(rng, x)
    for _ in range(4000):
        if not any(cwd == os.path.realpath(x.repo) for _, cwd in keepers()): break
        time.sleep(.005)
    if fine: shutil.rmtree(top, ignore_errors=True)
    else: bad = max(bad, 1); print("   kept", top, flush=True)
print("background: %d comparisons, %s, DIFFERENCES: %d" % (count["compared"], ", ".join("%s %d" % y for y in sorted(count.items())), bad))
if not bad: shutil.rmtree(TOP, ignore_errors=True)
sys.exit(1 if bad or not count["compared"] else 0)
