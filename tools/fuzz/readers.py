#!/usr/bin/env python3
"""Readers of all kinds: a pipe, a socket of the system or one over TCP, that read all, close one side, or go away early.

    readers.py --program P [--git G] --repo R [--word W] [--time SECONDS]

Whoever reads to the end must get git's answer, also when it has closed its own side for writing. Whoever goes away must not make the
program complain. Programs that start others, Node among them, often give them a socket and no pipe. And what a search has put into the
index until its reader went away has to be right for the next one, and no file that was begun may stay behind.
"""
import argparse
import collections
import os
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from common import middle


def pair(kind):
    if kind == "pipe":
        r, w = os.pipe()
        return os.fdopen(r, "rb", 0), w
    if kind == "socket":
        x, y = socket.socketpair()
    else:
        l = socket.socket()
        l.bind(("127.0.0.1", 0))
        l.listen(1)
        y = socket.create_connection(l.getsockname())
        x, _ = l.accept()
        l.close()
    return x, y.detach()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--program", required=True)
    p.add_argument("--git", default="git")
    p.add_argument("--repo", required=True)
    p.add_argument("--word", default="return")
    p.add_argument("--time", type=float, default=30)
    o = p.parse_args()
    git, program = os.path.abspath(o.git), os.path.abspath(o.program)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE_"))}
    env.update(PATH=os.path.dirname(git) + os.pathsep + env["PATH"], GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, LC_ALL="C", TZ="UTC", PICKAXE_NO_GIT="1", PICKAXE_CACHE_DIR=tempfile.mkdtemp(prefix="readers-"))
    rng, count, end, wants, bad = random.Random(1), collections.Counter(), time.time() + o.time, {}, 0
    folders = [x for x in subprocess.run([git, "-c", "core.quotePath=false", "ls-tree", "--name-only", "HEAD"], cwd=o.repo, env=env, capture_output=True).stdout.decode("utf-8", "surrogateescape").split("\n") if x]
    n = left = 0
    commits = int(subprocess.run([git, "rev-list", "--count", "--first-parent", "HEAD"], cwd=o.repo, env=env, capture_output=True).stdout or b"1")
    while time.time() < end:
        n += 1
        if n % 8 == 0:   # an index that nobody has begun, and then one for a part of the history
            shutil.rmtree(env["PICKAXE_CACHE_DIR"], ignore_errors=True)
            start = "HEAD~%d" % rng.randrange(commits)
            if rng.random() < 0.7:
                subprocess.run([program, "log", "-Szq_no_such_word", start], cwd=o.repo, env={**env, "PICKAXE_WAY": "index"}, capture_output=True)
        kind, how = rng.choice(["pipe", "socket", "tcp"]), rng.choice(["all", "half closed", "gone", "gone", "gone after a while"])
        args = ("log", rng.choice(["-S", "-G"]) + o.word) + rng.choice([("--oneline",), ("-n20", "--oneline"), ("-n5", "-p"), ("-n300", "-p"), ("-n300", "--stat", "-p"), ("-n2000", "--raw", "--format="), ()])
        if rng.random() < 0.3:
            args += rng.choice([("--all",), ("HEAD~%d" % rng.randrange(commits),)])
        if rng.random() < 0.5:   # a search for all hits that is limited to some folders begins to print while it goes on
            args += ("--", *rng.sample(folders, min(len(folders), rng.choice([1, 1, 2]))))
        more = rng.choice([{}, {"PICKAXE_WAY": "index"}, {"PICKAXE_WAY": "index", "PICKAXE_BATCH": rng.choice(["1", "30", "300"])}, {"PICKAXE_GLANCE": "1", "PICKAXE_LOOK": "1", "PICKAXE_BET": "1"}, {"PICKAXE_NO_INDEX": "1"}, {"PICKAXE_NO_INDEX": "1", **{n: str(rng.randint(1, 50)) for n in ("PICKAXE_STAGE", "PICKAXE_PAUSE", "PICKAXE_ROW")}}, middle(rng), middle(rng)])
        if args not in wants:
            wants[args] = subprocess.run([git, *args], cwd=o.repo, env=env, capture_output=True).stdout
        reader, writer = pair(kind)
        child = subprocess.Popen([program, *args], cwd=o.repo, env={**env, **more}, stdout=writer, stderr=subprocess.PIPE)
        os.close(writer)
        take = reader.read if kind == "pipe" else reader.recv
        out = b""
        if how == "half closed" and kind != "pipe":
            reader.shutdown(socket.SHUT_WR)
        if how in ("all", "half closed"):
            while (d := take(65536)):
                out += d
        else:
            take(rng.choice([1, 10, 200]))
            if how == "gone after a while":
                time.sleep(rng.random() / 50)
        reader.close()
        said, code = child.stderr.read(), child.wait()
        right = not said and (code == 0 and out == wants[args] if how in ("all", "half closed") else code in (0, -13))
        begun = [os.path.join(d, f) for d, _, names in os.walk(env["PICKAXE_CACHE_DIR"]) for f in names if f.endswith(".part")]
        left += len(begun)
        if begun and code == 0:
            right = False
            print("LEFT BEHIND", begun, flush=True)
        for f in begun:
            os.remove(f)
        count[kind, how] += 1
        if not right:
            bad += 1
            print("DIFFERENT", kind, how, args, more, code, said[:200], len(out), len(wants[args]), flush=True)
    print("readers: %d searches, %d wrong, %d files left behind by a signal; " % (sum(count.values()), bad, left) + ", ".join("%s %s %d" % (*k, v) for k, v in sorted(count.items())))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
