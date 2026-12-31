#!/usr/bin/env python3
"""terminal.py PICKAXE SECONDS SEED [--git GIT] [--jobs N] [--kind plain|less|stop|suspend] [--shell SHELL] [--times] [--why]: git and pickaxe, each on a pseudo
terminal of its own, with the same settings, size, pager, arguments and keys.

plain  the pager is a program without keys (`cat`, one that prints its folder and its variables, one that ends early, one that is
       not there), or there is none. Bytes, stderr and exit codes have to be the same.
less   `less`, with keys that are pressed when it asks for one. The same.
stop   Ctrl-C, Ctrl-\\, SIGTERM or `q` at any moment. When somebody presses a key is chance, so the bytes are not compared, but what is
       left: no process, the terminal as it was, an exit code that git could have given as well, and no waiting for a search
       whose pager is gone.

suspend  A shell with job control (--shell, else bash): Ctrl-Z in `less`, `fg`, a page further, `q`, and Ctrl-C the next time. After
       each the shell has to be there again, alone, and says the exit code that it says with git.

With --shell both are typed as `git log` into that shell, with the function of the README on one side.

Whatever pickaxe hands to git is compared as well and counted on its own. A small program stands in for the shell: it leads the
session and gives the terminal to the one it starts, so that whoever is left over afterwards can be seen."""
import collections
import fcntl
import multiprocessing
import os
import random
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time

import gen_query
import gen_repo
import pager
import prints
from common import LAYOUTS, base_env, find_git, new_scratch, pick, quote_all

HANDED = 125
HERE = os.path.dirname(os.path.abspath(__file__))
ENTER = b"\r"


def session(argv, env, cwd, size, err_file, keys=(), timeout=10.0):
    """Runs argv in the foreground of a new terminal. keys: (when, bytes or a signal), each in its turn: `when` is a time from the
    start in seconds, or "asks" for the moment when `less` waits for a key. Returns a dict."""
    master, slave = os.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", *size, 0, 0))
    before = settings(slave)
    told, tell = os.pipe()
    stay, go = os.pipe()
    leader = os.fork()
    if leader == 0:
        try:
            os.close(master), os.close(told), os.close(go)
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
            for s in (signal.SIGTTOU, signal.SIGTTIN, signal.SIGINT, signal.SIGQUIT):
                signal.signal(s, signal.SIG_IGN)
            job = os.fork()
            if job == 0:
                os.setpgid(0, 0)
                os.tcsetpgrp(slave, os.getpid())
                for s in (signal.SIGTTOU, signal.SIGTTIN, signal.SIGINT, signal.SIGQUIT, signal.SIGPIPE, signal.SIGXFSZ):
                    signal.signal(s, signal.SIG_DFL)
                os.dup2(slave, 0), os.dup2(slave, 1), os.dup2(slave, 2)
                if err_file:
                    os.dup2(os.open(err_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 2)
                os.closerange(3, 64)
                os.chdir(cwd)
                os.execvpe(argv[0], argv, env)
            os.write(tell, b"%d\n" % job)
            status = os.waitpid(job, 0)[1]
            os.write(tell, b"%d\n" % os.waitstatus_to_exitcode(status))
            os.read(stay, 1)
        finally:
            os._exit(0)
    os.close(tell), os.close(stay)
    began, out, said, todo, first, sent, moved, heard = time.monotonic(), b"", b"", list(keys), None, None, 0, 0
    waited = False
    ended = None
    while True:
        now = time.monotonic() - began
        if ended is None and now > timeout:
            break
        if ended is not None and now > ended + 0.02:
            break
        if todo and said:
            when, what = todo[0]
            due = asks(out[moved:], now - heard) if when == "asks" else now >= when
            if due:
                todo.pop(0)
                if sent is None and runs(int(said.split()[0])): sent, waited = now, asks(out, now - heard)
                moved = len(out)
                if isinstance(what, int):
                    try: os.kill(int(said.split()[0]), what)
                    except ProcessLookupError: pass
                else:
                    os.write(master, what)
        wait = 0.02 if ended is not None else 0.06
        if todo and todo[0][0] != "asks":
            wait = min(wait, max(0.0005, todo[0][0] - now))
        ready = select.select([master, told] if ended is None else [master], [], [], wait)[0]
        if master in ready:
            out += os.read(master, 65536)
            heard = time.monotonic() - began
            if first is None and re.search(rb"[0-9A-Za-z]{3}", BARE.sub(b"", out[:2000])): first = time.monotonic() - began
            if ended is not None:   # drain
                ended = time.monotonic() - began
        if told in ready:
            said += os.read(told, 64)
            if said.count(b"\n") == 2:
                ended = time.monotonic() - began
    took = ended if ended is not None else timeout
    if sys.platform == "darwin": out = re.sub(rb"\r+\n", b"\r\n", out)   # the kernel doubles a \r there now and then
    result = {"code": int(said.split()[1]) if ended is not None else None, "out": out, "first": first, "took": took, "sent": sent, "waited": waited}
    # A git that was to print something notices at once that nobody wants it any more.
    left = members(leader, int(said.split()[0]) if said else 0)
    while left and time.monotonic() - began < took + 1.0:
        time.sleep(0.005)
        left = members(leader, int(said.split()[0]) if said else 0)
    result["left"] = left
    result["terminal"] = settings(slave) == before
    for pid, _ in left:
        try: os.kill(pid, signal.SIGKILL)
        except ProcessLookupError: pass
    if ended is None:
        os.kill(leader, signal.SIGKILL)
    os.close(go), os.waitpid(leader, 0)
    os.close(master), os.close(slave), os.close(told)
    result["err"] = open(err_file, "rb").read() if err_file and os.path.exists(err_file) else b""
    return result


def settings(terminal):
    """Those of a terminal, but for one flag: on macOS `less` leaves PENDIN behind, whoever has started it."""
    a = termios.tcgetattr(terminal)
    if sys.platform == "darwin": a[3] &= ~0x20000000
    return a


BARE = re.compile(rb"\x1b\[[0-9;?]*[a-zA-Z]|\x1b[=>]|\x08|\x07|\r")   # escape sequences


PROC = os.path.isdir("/proc/self") and "TERMINAL_PS" not in os.environ   # macOS has none, and `ps` takes longer


def ps(*args):
    return [line.split(None, 3) for line in subprocess.run(["ps", *args, "-o", "pid=,pgid=,stat=,comm="], capture_output=True, text=True).stdout.splitlines()]


def runs(pid):
    if not PROC: return any(not stat.startswith("Z") for _, _, stat, _ in ps("-p", str(pid)))
    try:
        with open("/proc/%d/stat" % pid, "rb") as f: return f.read().rpartition(b") ")[2][:1] not in (b"Z", b"X", b"")
    except OSError: return False


def asks(out, quiet):
    """`less` stands at its prompt: a colon, (END), or what it says of a terminal that it does not know. A colon in the text looks
    the same, but `less` clears the line behind its own, or else says nothing more."""
    if not out.endswith(b"\x1b[K") and quiet < 0.05: return False
    tail = BARE.sub(b"", out[-160:])
    return tail.endswith((b":", b"(END)", b"press RETURN)", b"Press RETURN to continue ", b"(press h for help or q to quit)")) or re.search(rb"lines \d+-\d+(/\d+)?( \(END\)| \d+%| byte.*)?$", tail) is not None


def members(leader, job):
    """The other processes of a session, without the dead. Where only `ps` can tell, those of the job."""
    if not PROC: return [(int(pid), name) for pid, group, stat, name in ps("-ax") if int(group) == job and not stat.startswith("Z")]
    found = []
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) == leader:
            continue
        try:
            with open("/proc/%s/stat" % name, "rb") as f:
                text = f.read()
        except OSError:
            continue
        rest = text[text.rindex(b")") + 2:].split()
        if int(rest[3]) == leader and rest[0] not in (b"Z", b"X"):
            found.append((int(name), text[text.index(b"(") + 1:text.rindex(b")")].decode("latin-1")))
    return found


SCRIPTS = {
    # What it is started with. git puts the folder of its own programs into the PATH, which pickaxe does not know.
    "show": """#!/bin/sh
echo "arguments: $# $*"; echo "folder: $(pwd)"
for d in 0 1 2; do [ -t $d ] && echo "$d is a terminal"; done
env | grep -vE '^(_|SHLVL|PWD|OLDPWD|PICKAXE_[A-Z_]*|BLOOD_[A-Z]*|GIT_EXEC_PATH)=' | sed "s|[^=:]*/libexec/git-core:||" | sort
cat
""",
    "few": "#!/bin/sh\nfor i in 1 2 3; do read -r l || exit 0; printf '%s\\n' \"$l\"; done\n",
    "none": "#!/bin/sh\nexit 0\n",
    "fails": "#!/bin/sh\ncat\nexit 3\n",
    "slow": "#!/bin/sh\nsleep 0.05\ncat\nsleep 0.02\n",
    # Shows what has come through it, and what has not.
    "marks": "#!/bin/sh\nsed 's/^/| /'\n",
    # No interpreter named: whoever starts it has to know.
    "bare": "cat\n",
    # Not to be run at all.
    "locked": "#!/bin/sh\ncat\n",
}


class Place:
    """The pagers and the repositories that every worker uses."""

    def __init__(self, root, git):
        self.root, self.git = root, git
        os.makedirs(os.path.join(root, "bin"))
        for name, text in SCRIPTS.items():
            path = os.path.join(root, "bin", name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, 0o644 if name == "locked" else 0o755)
        with open(os.path.join(HERE, "..", "..", "README.md")) as f:
            text = f.read()
        with open(self.script("function"), "w") as f:
            f.write(re.search(r"```sh\n(# `git log -S`.*?)```", text, re.S).group(1))
        self.long = os.path.join(root, "long")
        long_history(self.git, self.long)
        self.broken = os.path.join(root, "broken")
        broken_history(self.git, self.broken)

    def script(self, name):
        return os.path.join(self.root, "bin", name)


def long_history(git, path, commits=1500):
    """Many hits, much to print, and a search that takes a while."""
    rng = random.Random(5)
    env = base_env(git)
    subprocess.run([git, "init", "-q", "-b", "main", path], env=env, check=True)
    words = ["alpha", "beta", "gamma", "delta", "word", "stone", "vein"]
    files = {"f%d.txt" % i: [" ".join(rng.choice(words) for _ in range(6)) + " %d" % j for j in range(700)] for i in range(12)}
    feed = subprocess.Popen([git, "-C", path, "fast-import", "--quiet"], stdin=subprocess.PIPE, env=env)
    w = feed.stdin.write
    for c in range(commits):
        message = b"commit %d\n\nabout %s\n" % (c, rng.choice(words).encode())
        w(b"commit refs/heads/main\nauthor A U Thor <a@example.com> %d +0000\ncommitter C O Mitter <c@example.com> %d +0000\ndata %d\n%s" % (1_600_000_000 + c * 60, 1_600_000_000 + c * 60, len(message), message))
        for name in files if c == 0 else [rng.choice(list(files))]:
            lines = files[name]
            for _ in range(rng.randint(1, 6)):
                lines[rng.randrange(len(lines))] = " ".join(rng.choice(words) for _ in range(6)) + " %d" % c
            data = "\n".join(lines).encode() + b"\n"
            w(b"M 100644 inline sub/%s\ndata %d\n%s\n" % (name.encode(), len(data), data))
    feed.stdin.close()
    if feed.wait():
        raise SystemExit("git fast-import failed")
    subprocess.run([git, "-C", path, "reset", "-q", "--hard", "main"], env=env, check=True)
    subprocess.run([git, "-C", path, "tag", "v1", "main~3"], env=env, check=True)


def broken_history(git, path):
    """An old version of a file is gone, so git prints some hits and stops, and pickaxe has to let git take over halfway."""
    env = base_env(git, {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@b"})
    call = lambda *a: subprocess.run([git, "-C", path, *a], env=env, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run([git, "init", "-q", "-b", "main", path], env=env, check=True)
    for i in range(40):
        with open(os.path.join(path, "f"), "a") as f:
            f.write("word %d\n" % i * 3)
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = "%d +0000" % (1_700_000_000 + i * 100)
        call("add", "f"), call("commit", "-qm", "commit %d" % i)
    gone = call("rev-parse", "HEAD~25:f")
    os.unlink(os.path.join(path, ".git", "objects", gone[:2], gone[2:]))


def pager_words(rng, place, kind):
    """One way to name a pager."""
    s = place.script
    if kind == "plain":
        return pick(rng, [(10, s("show")), (3, "sh " + s("show")), (4, "cat"), (2, ""), (6, s("marks")), (4, s("few")), (2, s("none")), (2, s("fails")), (3, s("slow")), (2, s("bare")), (2, "no-such-pager"), (2, "no-such-pager -x"), (2, "/no/such/pager"),
                          (2, "cat | tac"), (2, "cat -A"), (2, "head -n 4"), (1, "exec " + s("show")), (1, "LESS=x " + s("show")), (1, "false"), (1, " cat"), (1, "cat "), (1, "tr a-z A-Z"), (1, "'"), (1, "~/pager"), (0.5, "./sub/pager"), (0.5, "é"), (0.7, s("locked"))])
    return pick(rng, [(8, "less"), (4, "less -R"), (2, "less -FRX"), (2, "less -S"), (1, "less -R | cat"), (1, "less -+F -X"), (1, "exec less"), (1, "less -R -M"), (1, "less -K"), (1, "less -r")])


def surroundings(rng, place, kind):
    """(variables, settings, words before `log`)."""
    env, items, front = {}, [], []
    if kind == "less":
        # So that no other pager comes in its way.
        name = rng.choice(["GIT_PAGER", "GIT_PAGER", "PAGER", "core.pager", "pager.log", None])
        if name is not None:
            text = pager_words(rng, place, kind)
            if "." in name: items.append((name, text))
            else: env[name] = text
        if rng.random() < 0.3: env["LESS"] = rng.choice(["R", "FR", "RX", "", "FRX", "S", "RM", "K", "RXc"])
    else:
        for name, chance in (("GIT_PAGER", 0.45), ("PAGER", 0.4), ("core.pager", 0.4), ("pager.log", 0.3)):
            if rng.random() < chance:
                text = pager_words(rng, place, "plain")
                if name == "pager.log" and rng.random() < 0.6:
                    text = rng.choice(["true", "false", "yes", "no", "0", "1", "on", "off", "TRUE", "", "2", "-1", "cat"])
                if "." in name:
                    items.append((name, text))
                    if rng.random() < 0.15: items.append((name, rng.choice(["true", "false", "cat", place.script("show")])))
                else: env[name] = text
        env.setdefault("PAGER", place.script("show"))   # never a `less` that waits for keys nobody presses
        if rng.random() < 0.2: env["LESS"] = rng.choice(["R", "FRX", ""])
    if rng.random() < 0.15: env["LV"] = rng.choice(["-c", "", "x"])
    if rng.random() < 0.3: env["COLUMNS"] = rng.choice(["60", "40", "200", "0", "abc", "-5", " 70", "070", "1", "", "99999999999"])
    if rng.random() < 0.2: env["GIT_PAGER_IN_USE"] = rng.choice(["1", "true", "0", "false", "", "maybe"])
    term = pick(rng, [(12, "xterm-256color"), (2, "xterm"), (1.5, "dumb"), (1, "screen"), (0.7, None), (0.5, "")] if kind != "less" else [(12, "xterm-256color"), (2, "screen"), (0.7, "dumb")])
    if term is not None: env["TERM"] = term
    if rng.random() < 0.45: items += [x for x in pager.settings(rng) if x[0] != "diff.colorMovedWS"]
    if rng.random() < 0.12: items.append(("color.pager", rng.choice(["false", "false", "true", "0"])))
    if rng.random() < 0.06: items.append(("core.fsyncObjectFiles", rng.choice(["true", "false"])))
    if rng.random() < 0.3:
        front += rng.choice([["-P"], ["--no-pager"], ["-p"], ["--paginate"], ["-P", "-p"], ["-p", "-P"], ["-c", "color.ui=never"], ["-c", "core.pager=cat"], ["--no-optional-locks"], ["-p", "--no-pager"]])
    if items and rng.random() < 0.3:   # a part of the settings behind `-c`
        some = [x for x in items if rng.random() < 0.6]
        items = [x for x in items if x not in some]
        front += [w for x in some for w in ("-c", "%s=%s" % x)]
    return env, items, front


def long_question(rng, printing):
    args = [rng.choice(["-Salpha", "-Sword", "-Gstone.*vein", "-Sgamma 9", "-Sno such text", "-Gbeta$", "-Sdelta alpha", "-Gvein [0-9]*9$"])]
    args += rng.choice([["-p"], ["-p"], ["--stat"], [], ["--oneline"]] if printing else [[], ["--oneline"], ["-p"]])
    if rng.random() < 0.3: args.append("-n%d" % rng.choice([1, 2, 5, 30]))
    if rng.random() < 0.15: args.append(rng.choice(["--graph", "--word-diff", "--color-words", "--word-diff=porcelain", "--author=Thor", "--reverse", "--format=%C(auto)%h %d%n%b", "--color-moved", "--dirstat", "--all"]))
    if rng.random() < 0.06: args.append(rng.choice(["no-such-revision", "--no-such-option", "-n", "main..nowhere"]))
    if rng.random() < 0.2: args += ["--", rng.choice(["sub/f1.txt", "sub", "sub/f2.txt"])]
    return args


def strings(args):
    return [os.fsdecode(a) for a in args]


class Worker:
    def __init__(self, o, place, number):
        self.o, self.place, self.rng = o, place, random.Random("%s %s" % (o["seed"], number))
        self.scratch = os.path.join(place.root, "w%d" % number)
        os.makedirs(self.scratch)
        self.count = collections.Counter()
        self.reports, self.times, self.sizes = [], [], {}

    def questions(self):
        """Yields (repository's variables, folder, arguments, printing) for ever."""
        rng, n = self.rng, 0
        while True:
            if self.o["kind"] == "stop" or rng.random() < 0.3:
                for _ in range(8):
                    yield {}, rng.choice([self.place.long, os.path.join(self.place.long, "sub")]), long_question(rng, self.o["kind"] != "stop" or rng.random() < 0.5)
                continue
            for _ in range(4):
                yield {}, self.place.broken, [rng.choice(["-Sword", "-Gword [0-9]+"]), *rng.choice([["-p"], ["--oneline", "-p"], ["--stat", "-p"], ["-p", "-n30"]])]
            n += 1
            root = os.path.join(self.scratch, "r%d" % n)
            repo = gen_repo.make(rng.randrange(1 << 30), root, self.o["git"], plain=rng.random() < 0.7)
            top, maker = os.path.join(repo.root, repo.cwd), gen_query.Maker(rng, repo)
            for _ in range(0 if repo.program_first else 25):   # whoever comes first there fetches something, and says so
                q = maker.query()
                where = os.path.join(top, os.fsdecode(q.cwd)) if q.cwd else top
                yield {**repo.env, **q.env}, where, strings(q.args)
            shutil.rmtree(root, ignore_errors=True)

    def work(self, end):
        for extra, where, args in self.questions():
            if time.monotonic() > end:
                break
            self.one(extra, where, args)
        shutil.rmtree(self.scratch, ignore_errors=True)
        return self.count, self.reports, self.times

    def one(self, extra, where, args):
        rng, kind = self.rng, self.o["kind"]
        if "--stdin" in args: return   # it reads from the terminal
        env, items, front = surroundings(rng, self.place, "plain" if kind == "plain" else "less")
        full = {**base_env(self.o["git"]), **extra, **env, **prints.config_variables([*items])}
        if rng.random() < 0.05: front = ["-C", rng.choice([where, ".", "/no/such/folder"])] + front
        elif rng.random() < 0.03: front = ["--git-dir=%s/.git" % where] + front
        argv = front + ["log"] + args
        size = rng.choice([(24, 80), (24, 100), (10, 60), (40, 132), (50, 200), (5, 30), (1, 80), (0, 0)] if kind == "plain" else [(24, 80), (24, 100), (10, 60), (40, 132)])
        # `less` tells stderr that it does not know a terminal, and then waits for a key.
        errors = os.path.join(self.scratch, "err") if rng.random() < 0.2 and not (kind == "less" and env.get("TERM") == "dumb") else None
        if self.o["shell"]: full["PATH"] = os.path.join(self.place.root, "bin") + os.pathsep + full["PATH"]
        full["PICKAXE_CACHE_DIR"] = os.path.join(self.scratch, "cache")
        if rng.random() < 0.5: full["PICKAXE_NO_INDEX"] = "1"
        if rng.random() < 0.3: full.update(rng.choice([{"PICKAXE_PRINT": "1"}, {"PICKAXE_BATCH": "1", "PICKAXE_PRINT": "200"}, {"BLOOD_THREADS": "2"}, {"BLOOD_THREADS": "9"}, {"PICKAXE_CANVAS": "1"}, {"PICKAXE_GLANCE": "1", "PICKAXE_LOOK": "1", "PICKAXE_BET": "1"}]))
        def ask(program, keys, **more):
            if not self.o["shell"]: return session([program, *argv], {**full, **more}, where, size, errors, keys)
            ours = program is self.o["program"]
            # Under `set -e` the shell ends with the exit code; else it says it.
            line = ("set -eu; " if strict else "") + '. "$0"; git "$@"; echo "exit code $?"'
            r = session([*self.o["shell"].split(), "-c", line, self.place.script("function") if ours else os.devnull, *argv], {**full, **more}, where, size, errors, keys)
            told = re.search(rb"exit code (\d+)\r\n[q\r\n]*$", r["out"])   # behind it a `q` that came too late
            if told: r["code"], r["out"] = int(told.group(1)), r["out"][:told.start()]
            if r["code"] and r["code"] > 128: r["code"] = 128 - r["code"]   # as without a shell
            return r
        strict = rng.random() < 0.3
        if kind == "stop":
            return self.stopped(ask, argv, full, where)
        keys = [("asks", rng.choice([b" ", b"d", b"j", ENTER, b"G", b"g", b"/a\r", b"b"])) for _ in range(rng.choice([0, 1, 2, 4]))] + [("asks", b"q")] * 6 if kind == "less" else []
        want = ask(self.o["git"], keys)
        got = ask(self.o["program"], keys, PICKAXE_NO_GIT="1")
        alone = got["code"] != HANDED
        self.count["answered by pickaxe" if alone else "handed to git"] += 1
        if not alone and self.o["why"]: self.count["    " + re.sub(rb"(?s).*handed to git: ([^\r\n]*).*", rb"\1", got["err"] or got["out"]).decode("latin-1")] += 1
        if not alone: got = ask(self.o["program"], keys)
        if alone: self.count["  with something to print"] += len(want["out"]) > 80
        if got["first"] and want["first"] and alone: self.times.append((want["first"], got["first"]))
        if want["code"] is None and got["code"] is None:
            self.count["  neither of them ends"] += 1
            return
        faults = self.invariants(got)
        early = any(self.place.script(x) in v for x in ("few", "none") for v in full.values()) or any(v.startswith(("head", "false", "no-such", "less")) or v in ("'", "true") for v in full.values())
        # git gives the code of a git that crashed as a shell does.
        if want["code"] == -signal.SIGABRT and got["code"] == 128 + signal.SIGABRT: got["code"] = want["code"]
        if got["code"] != want["code"]:
            # Whether a pager that ends early is gone before the last byte is written is chance, with git as well.
            # So it is what git gets for a complaint that goes to a pager like that.
            if early and not (kind == "less" and self.is_long(args, where, full)) and (0 in (got["code"], want["code"]) or -signal.SIGPIPE in (got["code"], want["code"])): self.count["  exit code by chance"] += 1
            else: faults.append("exit code %s instead of %s" % (got["code"], want["code"]))
        # Whoever is stopped by a pager that has gone says less. The shell that does not find it complains at the same time as git.
        if -signal.SIGPIPE not in (got["code"], want["code"]) and sorted(got["err"].splitlines()) != sorted(want["err"].splitlines()): faults.append("stderr %r instead of %r" % (got["err"][-300:], want["err"][-300:]))
        # `less` rings a bell at the end, or does not, if a key comes just before it knows that it is the end.
        if got["out"].replace(b"\x07", b"") != want["out"].replace(b"\x07", b""):
            if b"Waiting for data" in got["out"] + want["out"]: self.count["  less had to wait"] += 1
            else: faults.append("other bytes")
        # In a repository that lacks something this program may have printed more than git by the time git stops.
        if faults and b"stopped halfway" in got["out"] + got["err"] and b"unable to read" in want["out"] + want["err"]:
            self.count["  stopped halfway"] += 1
            return
        lacks = want["out"].find(b"fatal: unable to read ")
        if faults and want["code"] == 128 and lacks >= 0 and got["out"].startswith(want["out"][:lacks]):
            self.count["  went on where git stopped"] += 1
            return
        # Of a message in UTF-16 git prints what is left in its memory from the files before it.
        if faults == ["other bytes"] and any(ask(self.o["git"], keys, **other)["out"] != want["out"] for other in LAYOUTS):
            self.count["  git did not agree with itself"] += 1
            return
        if self.invariants(want): self.count["  git itself: " + "; ".join(self.invariants(want))] += 1
        if faults: self.report(faults, argv, full, where, size, want, got, keys, errors)

    def is_long(self, args, where, env):
        """Whether there is far more to print than goes into a pipe and into `less`. Then git is still at it when somebody leaves."""
        key = (where, *args)
        if key not in self.sizes:
            p = subprocess.run([self.o["git"], "log", *args], cwd=where, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.sizes[key] = len(p.stdout) if p.returncode == 0 else 0
        return self.sizes[key] > 400_000

    @staticmethod
    def invariants(r):
        out = []
        if r["code"] is None: out.append("does not end")
        if r["left"]: out.append("left behind: " + ", ".join(sorted({n for _, n in r["left"]})))
        if not r["terminal"]: out.append("the terminal is not as it was")
        return out

    def stopped(self, ask, argv, full, where):
        rng = self.rng
        what = pick(rng, [(8, b"\x03"), (8, b"q"), (1, b"\x1c")] + ([(2, signal.SIGTERM), (1, signal.SIGHUP)] if not self.o["shell"] else []))   # the shell would get those
        moment = rng.choice([rng.uniform(0, 0.03), rng.uniform(0, 0.15), rng.uniform(0.1, 0.6)])
        # Whoever still sees the pager after that leaves it.
        keys = [(moment, what), (moment + 0.05, b"q"), (moment + 0.1, b"q"), (moment + 0.3, b"q"), (moment + 0.6, b"q")] + [(moment + 1 + k / 2, b"q") for k in range(6)]
        if rng.random() < 0.2: keys.insert(1, (moment + 0.01, what))
        number = {b"\x03": signal.SIGINT, b"\x1c": signal.SIGQUIT}.get(what, what if isinstance(what, int) else None)
        times = []
        for name, program in (("git", self.o["git"]), ("pickaxe", self.o["program"])):
            r = ask(program, keys, PICKAXE_NO_GIT="1")
            if name == "pickaxe" and r["code"] == HANDED:
                name, r = "handed to git", ask(program, keys)
            faults = self.invariants(r)
            # Too late, in time, or there was no pager any more when the next hit came.
            if r["code"] not in {0, 128, -signal.SIGPIPE, -number if number else 0}: faults.append("exit code %s" % r["code"])
            # Whoever has a `less` at its prompt gets the signal, and it ends by that when somebody leaves the `less`.
            if number and r["waited"] and r["code"] != -number: faults.append("exit code %s, though the pager was waiting" % r["code"])
            ending = "still going when the key came" if r["sent"] is not None else "ended before"
            self.count["%s: %s, %s, code %s" % (name, {b"\x03": "Ctrl-C", b"q": "q", b"\x1c": "Ctrl-\\"}.get(what, "signal %s" % number), ending, r["code"])] += 1
            if r["sent"] is not None and r["first"] and r["first"] < r["sent"] and what == b"q" and r["code"] == -signal.SIGPIPE: times.append(r["took"] - r["sent"])
            if faults:
                # Ctrl-\\ ends the shell between git and its `less` at once, and git waits for that shell.
                if what == b"\x1c" and faults[0].startswith("left behind: less") and any("less " in v for v in full.values()): self.count["  %s: a shell that ends before its less" % name] += 1
                elif name == "git": self.count["  git itself: " + "; ".join(faults)] += 1
                else: self.report([name + ": " + faults[0], *faults[1:]], argv, full, where, None, None, r, keys, None)
        if len(times) == 2: self.times.append(tuple(times))

    def report(self, faults, argv, full, where, size, want, got, keys, errors):
        self.count["DIFFERENT"] += 1
        shown = {k: v for k, v in full.items() if os.environ.get(k) != v and k not in ("HOME", "XDG_CACHE_HOME", "PATH", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_TERMINAL_PROMPT", "TZ", "LC_ALL", "PICKAXE_CACHE_DIR")}
        text = "DIFFERENT: %s\n  cd %s; %s pickaxe %s\n  size %s keys %s stderr %s" % ("; ".join(faults), where, " ".join("%s=%s" % (k, quote_all([v])) for k, v in sorted(shown.items())), quote_all(argv), size, [k for k in keys][:6], bool(errors))
        if want is not None:
            at = next((i for i, (a, b) in enumerate(zip(want["out"], got["out"])) if a != b), min(len(want["out"]), len(got["out"])))
            text += "\n  codes %s %s, %d and %d bytes, the first other one at %d\n  git     ...%r\n  pickaxe ...%r" % (want["code"], got["code"], len(want["out"]), len(got["out"]), at, want["out"][max(0, at - 60):at + 160], got["out"][max(0, at - 60):at + 160])
        else:
            text += "\n  code %s after %.2f s, at the end %r" % (got["code"], got["took"], got["out"][-200:])
        self.reports.append(text)


def typed(shell, steps, env, cwd):
    """Types into an interactive shell. steps: (what has to stand at the end before, keys). Returns how many got there, and all lines
    that begin with `it says`."""
    pid, master = os.forkpty()
    if pid == 0:
        os.chdir(cwd)
        os.execvpe(shell[0], shell, env)
    fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 100, 0, 0))
    said, done = [], 0
    for before, keys in steps:
        out, end = b"", time.monotonic() + 5
        while not re.search(before, BARE.sub(b"", out)) and time.monotonic() < end:
            if select.select([master], [], [], 0.05)[0]:
                try: out += os.read(master, 65536)
                except OSError: break
        if not re.search(before, BARE.sub(b"", out)): break
        said += re.findall(rb"^it says (.*)$", BARE.sub(b"", out), re.M)
        done += 1
        time.sleep(0.02)
        os.write(master, keys)
    for signum in (signal.SIGHUP, signal.SIGKILL):
        os.kill(pid, signum)
        time.sleep(0.02)
    os.close(master), os.waitpid(pid, 0)
    return done, said


def suspended(o, place, number, end):
    """What the shell shows after Ctrl-Z, `fg`, `q` and Ctrl-C, with git and with the function of the README."""
    rng, count, reports = random.Random("%s %s" % (o["seed"], number)), collections.Counter(), []
    shell = (o["shell"] or "bash").split()
    shell += ["-f", "-i"] if shell[0].endswith("zsh") else ["--norc", "-i"]
    ready, page = rb"READY> $", rb":$"
    while time.monotonic() < end:
        args = quote_all([rng.choice(["-Sword", "-Salpha", "-Gvein"]), "-p"])
        env = {**base_env(o["git"]), "TERM": "xterm-256color", "PS1": "READY> ", "GIT_PAGER": rng.choice(["less", "less -R", "less -RX"]), "PICKAXE_CACHE_DIR": os.path.join(place.root, "cache%d" % number)}
        env["PATH"] = os.path.join(place.root, "bin") + os.pathsep + env["PATH"]
        if rng.random() < 0.5: env["PICKAXE_NO_INDEX"] = "1"
        ask, tell = ("git log %s\r" % args).encode(), b"echo it says $? $(jobs | wc -l)\r"
        sides = []
        for setup in (b"unset -f git\r", b". %s\r" % place.script("function").encode()):
            steps = [(ready, setup), (ready, ask), (page, b"\x1a"), (ready, b"fg\r"), (page, b" "), (page, b"q"), (ready, tell), (ready, ask), (page, b"\x03"), (page, b"q"), (ready, tell), (ready, b"\r")]
            sides.append(typed(shell, steps, env, place.long))
        count["Ctrl-Z, fg, q and Ctrl-C in " + os.path.basename(shell[0])] += 1
        if sides[0] != sides[1] or sides[1][0] != 12:
            # A shell that lost its turn on a busy machine. It has to be right the next time.
            again = typed(shell, steps, env, place.long)
            if again[0] == 12 and again == typed(shell, [(ready, b"unset -f git\r"), *steps[1:]], env, place.long): count["  only the second time"] += 1
            else:
                count["DIFFERENT"] += 1
                reports.append("DIFFERENT: git log %s\n  git %s\n  pickaxe %s, then %s" % (args, sides[0], sides[1], again))
    return count, reports, []


def job(o, place, number, end, pipe):
    pipe.send(suspended(o, place, number, end) if o["kind"] == "suspend" else Worker(o, place, number).work(end))
    pipe.close()


def main():
    argv = sys.argv[1:]
    def option(name, usual):
        if name not in argv: return usual
        i = argv.index(name)
        value = argv[i + 1]
        del argv[i:i + 2]
        return value
    o = {"git": find_git(option("--git", "git")), "kind": option("--kind", "plain"), "jobs": int(option("--jobs", "4"))}
    times, o["why"] = "--times" in argv, "--why" in argv
    o["shell"] = option("--shell", "")
    o["program"], seconds, o["seed"] = os.path.abspath(argv[0]), float(argv[1]), int(argv[2])
    place = Place(new_scratch("terminal-"), o["git"])
    os.symlink(o["program"], place.script("pickaxe"))
    count, reports, first = collections.Counter(), [], []
    try:
        end, running = time.monotonic() + seconds, []
        for n in range(o["jobs"]):
            ours, theirs = multiprocessing.Pipe()
            p = multiprocessing.Process(target=job, args=(o, place, n, end, theirs))
            p.start()
            theirs.close()
            running.append((p, ours))
        for p, pipe in running:
            try: c, r, t = pipe.recv()
            except EOFError: c, r, t = collections.Counter({"DIFFERENT": 1}), ["a worker ended by itself"], []
            p.join()
            count += c
            reports += r
            first += t
    finally:
        shutil.rmtree(place.root, ignore_errors=True)
    for r in reports[:12]: print(r)
    for k, v in sorted(count.items()): print("%7d  %s" % (v, k))
    if times and first:
        middle = lambda x: sorted(x)[len(x) // 2] * 1000
        print("ms, middle and worst: git %.1f, pickaxe %.1f, %.1f" % (middle([a for a, _ in first]), middle([b for _, b in first]), max(b for _, b in first) * 1000))
    return 1 if count["DIFFERENT"] else 0


if __name__ == "__main__":
    sys.exit(main())
