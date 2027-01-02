"""Shared helpers of the fuzz harness: running a command, quoting it, weighted choice, a clean environment."""
import ctypes
import os
import pty
import re
import resource
import select
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time

HANDED = b"pickaxe: handed to git: "
HANDED_CODE = 125
_libc = ctypes.CDLL(None)


def pick(rng, table):
    """One value of [(weight, value), ...]."""
    total = 0
    for w, _ in table:
        total += w
    x = rng.random() * total
    for w, v in table:
        x -= w
        if x < 0:
            return v
    return table[-1][1]


# Switches of the program for tests, drawn at random: every size that decides which way it takes, see src/sizes.blood. The
# usual ones are for large repositories. Here they are small enough for each way to be taken in most of the generated ones, and
# often enough usual for the ways to meet. None: not set. The answer may depend on none of them, not even when an index was
# written with other ones. A program that does not know them ignores them.
def _some(*values, usual=2):
    return [(usual, None)] + [(1, v) for v in values]


SETTINGS = {
    # The filter: bytes per column, columns per chunk, runs asked for, bytes of rows packed together.
    "PICKAXE_SLICE": _some("40", "64", "300", "2000"),
    "PICKAXE_COLUMNS": _some("2", "8", "40"),
    "PICKAXE_ENOUGH": _some("1", "4", "60"),
    "PICKAXE_ROWS": _some("1", "700"),
    # Blocks, records with a block to themselves, those without a text, and the room for the others in percent of the packs.
    "PICKAXE_BLOCK": _some("1", "100", "1000"),
    "PICKAXE_BIG_FILE": [(3, None), (2, "50"), (3, "500"), (2, "5000")],
    "PICKAXE_HUGE_FILE": _some("1", "200", "2000"),
    "PICKAXE_ROOM": _some("1", "1000000"),
    "PICKAXE_WORTH": _some("1", "1", "1", "1000"),
    "PICKAXE_MUCH": _some("1", "1", "1000"),
    # How much the direct way may cost: 1 gives up at once, and the last never does.
    "PICKAXE_PRICE": _some("1", "10", "50", "300", "3000", "1000000"),
    "PICKAXE_PART": _some("1", "1", "500", "5000"),
    "PICKAXE_EACH": [(3, None), (4, "1"), (2, "100")],
    "PICKAXE_COMMON": [(2, None), (3, "1"), (2, "40")],
    # Segments: how many are merged, and how large they are at most; when a file goes that none names; all indexes together.
    "PICKAXE_CHAIN": _some("1", "2", "3"),
    "PICKAXE_TAIL": _some("1", "5000", usual=4),
    "PICKAXE_AGE": _some("1", usual=5),
    "PICKAXE_LIMIT": _some("5000", "100000", usual=10),
    "PICKAXE_TEXTS": _some("1", "100", usual=4),
    # Versions of a file for one core, and lines looked ahead when two are compared.
    "PICKAXE_GROUP": _some("1", "3"),
    "PICKAXE_WINDOW": _some("1", "4", "16"),
    # Changed files: least number for a neighbour, how far away it may be, and too many for renames.
    "PICKAXE_NEIGHBOUR": [(3, None), (3, "1"), (3, "2"), (2, "8"), (0.5, "40")],
    "PICKAXE_FAR": _some("1", "4", usual=4),
    "PICKAXE_CROWD": _some("1", "3", usual=8),
    # Commits: in the first batch, for all cores to judge, read one by one before the graph is, and before all are.
    "PICKAXE_BATCH": _some("1", "7", "30"),
    "PICKAXE_MANY": _some("1", "20"),
    "PICKAXE_SINGLE": _some("1", "5"),
    "PICKAXE_EVERY": _some("2", "10"),
    "PICKAXE_ALONE": _some("1"),
    # The way for searches with path limits.
    # Another process writes the index, and the search ends when that has.
    "PICKAXE_BACKGROUND": [(5, None), (4, "wait")],
    "PICKAXE_WAY": [(4, None), (2, "direct"), (2, "index"), (1, "far"), (1, "short"), (3, "newest")],
    "PICKAXE_AHEAD": _some("1", "4"),
    "PICKAXE_ROUNDS": _some("1", "4"),
    "PICKAXE_STEPS": _some("1", "20"),
    "PICKAXE_SAMPLES": _some("1", "9", "200"),
    # So many files under the limits are few, and with so many commits a search of one file looks for the first few hits.
    "PICKAXE_FEW": _some("1", "4"),
    "PICKAXE_LONG": _some("1"),
    # Without a graph: from how many commits on a walk reads ahead in stages, and after how many what it has met is judged.
    "PICKAXE_STAGE": _some("1", "3", "20", "50"),
    "PICKAXE_PAUSE": _some("1", "4", "20", "50"),
    # So many commits that lie in a row in a pack are read together.
    "PICKAXE_ROW": _some("1", "3", "20", "50"),
    # The first look for a few hits: what one core unpacks before the others help, and how much one commit may have in it before
    # they share it. "newest" above lets it go on to the end, and with small numbers here it ends in the middle.
    "PICKAXE_LOOK": _some("1", "600", "3000", "20000"),
    "PICKAXE_GLANCE": _some("1", "600", "3000", "20000", "100000"),
    "PICKAXE_HEAVY": _some("1", "300", "1500", "10000", "50000", "200000"),
    # What it may always try. With little it gives up in the middle, and the other ways have to go on from there.
    "PICKAXE_BET": _some("1", "3000", "20000", "100000"),
    # How long the commit in front may be with a helper before it is settled twice, and how many helpers there are.
    "PICKAXE_PATIENCE": _some("1", "50000"),
    # Without this the other ways would hardly ever get their turn in a small history.
    "PICKAXE_MESSAGES": [(3, None), (2, "1"), (2, "5"), (1, "40")],
    "PICKAXE_UNREAD": [(2, None), (3, "1"), (3, "4"), (2, "20")],
    "PICKAXE_UNAIDED": [(3, None), (3, "1"), (2, "3000")],
    "PICKAXE_GATHER": [(2, None), (1, "1"), (4, "15000000")],
    "PICKAXE_STRETCH": [(2, None), (4, "1"), (2, "3000"), (2, "30000")],
    "BLOOD_THREADS": [(6, None), (1, "2"), (1, "9")],
    # From which size of the packs on a search for all hits looks at the newest first, and what is worth a git of its own.
    # And how much the index may cost until the first hits are there, for no more to be looked at than that.
    "PICKAXE_VAST": _some("1", usual=1),
    "PICKAXE_SOON": _some("1", usual=1),
    # No hit waits for a commit in which so many files came and went, with so many bytes in them, or for one that is shown with more than so many.
    "PICKAXE_MOVED": _some("1", "2", "5", usual=1),
    "PICKAXE_BULK": [(1, None), (3, "1"), (1, "300"), (1, "5000")],
    "PICKAXE_ASKS": _some("1", "3"),
    "PICKAXE_SHEET": _some("1", "2", "5", usual=1),
    "PICKAXE_SHOWN": _some("1", "700000"),
    # What a reader keeps, buffers that are given back, cells for a regular expression, bytes printed at once.
    "PICKAXE_MEMORY": _some("1", "3000"),
    "PICKAXE_SPARE": _some("1", "500"),
    # From which length on packed refs are looked into instead of read.
    "PICKAXE_REFS": _some("1", usual=1),
    # From how many ends of branches on all cores read them.
    "PICKAXE_ENDS": _some("1", "3", usual=2),
    "PICKAXE_CELLS": _some("1", "400"),
    "PICKAXE_PRINT": _some("1", "200"),
    # What is printed of the files: how much one core unpacks for a hit, or a part of one, before another core is worth it. With
    # little every hit is painted by many. PICKAXE_LOOK has a say in that as well. More sizes for the printing go here.
    # How many files of a commit a walk lists ahead.
    "PICKAXE_LISTED": _some("1", "1", "3", "10"),
    "PICKAXE_CANVAS": _some("1", "300", "5000", "100000"),
    # How far away from the lines that -L follows a change has to be for a rough look.
    "PICKAXE_DRIFT": _some("1", "1", "3", "10"),
    # How soon there are lists for many lines at once, to find lines that moved.
    "PICKAXE_TWINS": _some("1", "1", "3"),
}


# For real repositories: a thousandth of the usual size there would mean millions of pieces. Not named: as above.
LARGE = {
    "PICKAXE_SLICE": _some("5000", "50000"), "PICKAXE_COLUMNS": _some("40", "200"),
    "PICKAXE_BLOCK": _some("10000"), "PICKAXE_BIG_FILE": _some("5000", "100000"), "PICKAXE_HUGE_FILE": _some("20000", "1000000"),
    "PICKAXE_LIMIT": [(1, None)], "PICKAXE_NEIGHBOUR": _some("200"), "PICKAXE_FAR": _some("50"), "PICKAXE_CROWD": [(1, None)],
    "PICKAXE_BATCH": _some("100", "3000"), "PICKAXE_MANY": _some("20"), "PICKAXE_AHEAD": _some("50"), "PICKAXE_SAMPLES": _some("50"),
    "PICKAXE_MEMORY": _some("1000000"), "PICKAXE_SPARE": _some("50000"), "PICKAXE_CELLS": _some("5000"),
}


def middle(rng):
    """Sizes with which a search under paths begins with the look, goes on without the index and ends with it: small stages, and a
    price at which the direct way gives up early, late or at any moment between. It takes an index that is there."""
    out = {"PICKAXE_PRICE": rng.choice(["1", "1", "10", "50", "100", "300", "3000"]), "PICKAXE_STAGE": str(rng.choice([1, 3, 8, 20, 50])), "PICKAXE_PAUSE": str(rng.choice([1, 4, 20, 50])), "PICKAXE_ROW": str(rng.choice([1, 3, 20, 50]))}
    out.update(rng.choice([{}, {"PICKAXE_GLANCE": "1", "PICKAXE_LOOK": "1", "PICKAXE_BET": "1"}, {"PICKAXE_GLANCE": "600", "PICKAXE_LOOK": "600", "PICKAXE_BET": "3000"}, {"PICKAXE_GLANCE": "20000", "PICKAXE_LOOK": "1", "PICKAXE_BET": "1"}]))
    if rng.random() < 0.6:   # and a stage ends before a commit that has so much in it
        out["PICKAXE_HEAVY"] = rng.choice(["1", "300", "3000", "20000", "60000", "200000"])
    if rng.random() < 0.3:
        out["PICKAXE_FEW"] = rng.choice(["1", "3"])
    return out


class Settings:
    """Draws the switches for one repository: half the time the same ones for all its questions, else new ones each time.
    large: it is a real one."""

    def __init__(self, rng, pinned=None, large=False):
        self.rng, self.pinned = rng, pinned or {}
        self.table = {**SETTINGS, **LARGE} if large else SETTINGS
        self.steady = self.draw() if rng.random() < 0.5 else None

    def draw(self):
        drawn = {name: pick(self.rng, table) for name, table in self.table.items()}
        drawn.update(self.pinned)
        return {name: value for name, value in drawn.items() if value}

    def next(self):
        return dict(self.steady) if self.steady is not None else self.draw()


def scratch_base():
    """A RAM disk when there is one: a repository is written and read back thousands of times a minute."""
    base = os.environ.get("FUZZ_TMP")
    if not base:
        base = "/dev/shm" if os.access("/dev/shm", os.W_OK) else tempfile.gettempdir()
    return base


def new_scratch(prefix="pickaxe-fuzz-"):
    return tempfile.mkdtemp(prefix=prefix, dir=scratch_base())


def find_git(git):
    """Absolute path of the git to compare with."""
    if os.name == "posix" and not stat.S_ISCHR(os.stat(os.devnull).st_mode):   # git would read as settings what others throw away
        raise SystemExit("%s is a file and no device: somebody has written over it" % os.devnull)
    path = shutil.which(git)
    if not path:
        raise SystemExit("no such git: %s" % git)
    # Not realpath: the directory that goes on PATH must be one that holds a file called `git`.
    return os.path.abspath(path)


def base_env(git, extra=None):
    """The environment both sides run in. Nothing of the user's own configuration may leak in."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "PICKAXE_", "LC_", "XDG_")) and k not in ("LANG", "LANGUAGE", "TZ", "PAGER", "TERM", "COLUMNS")}
    env["PATH"] = os.path.dirname(git) + os.pathsep + env.get("PATH", "/usr/bin:/bin")
    env.update(HOME="/nonexistent-home", XDG_CACHE_HOME="/nonexistent-home/.cache",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null",
               GIT_TERMINAL_PROMPT="0", LC_ALL="C.UTF-8", TZ="UTC",
               # No search leaves a process behind that writes into a folder which is about to go. See background.py for that.
               PICKAXE_BACKGROUND="0")
    if extra:
        env.update(extra)
    return env


class Result:
    __slots__ = ("code", "out", "err", "gits", "halfway")

    def __init__(self, code, out, err, gits=0, halfway=False):
        """halfway: a git has answered the whole question again, and what was missing came from that."""
        self.code, self.out, self.err, self.gits, self.halfway = code, out, err, gits, halfway

    def same(self, other):
        return self.code == other.code and self.out == other.out and self.err == other.err

    @property
    def handed(self):
        """Why the program would have run git instead, or None when it answered by itself."""
        if self.code != HANDED_CODE:
            return None
        for line in (self.err or self.out).split(b"\n"):
            if line.startswith(HANDED):
                return line[len(HANDED):].decode("latin-1")
        return None


# git prints memory that it never set, of a message in UTF-16 and of some damaged objects. With these the C library puts something else
# there, or the text elsewhere, and an answer that depends on it says nothing about the program.
LAYOUTS = ({"MALLOC_PERTURB_": "85"}, {"MALLOC_PERTURB_": "170"}, {"GLIBC_TUNABLES": "glibc.malloc.mmap_threshold=4096"}, {"GLIBC_TUNABLES": "glibc.malloc.mmap_threshold=100000000"})


def run_program(argv, env, cwd, timeout, **kw):
    """`run` for the program, and how many gits it started for single commits. What those say is git's own answer, so a question that needs
    one tells less about the program."""
    if "FUZZ_TABLE" in env:    # gpg goes through this one with the next signature, as after a new key. That it says so is left out, see DESIGN.md
        with open(env["FUZZ_TABLE"], "r+b") as f:
            f.seek(16)
            f.write(b"\0\0\0\1")
    trace = os.path.join(tempfile.gettempdir(), "pickaxe-gits-%d-%d" % (os.getpid(), threading.get_ident()))
    r = run(argv, {**env, "GIT_TRACE2_EVENT": trace}, cwd, timeout, **kw)
    try:
        with open(trace, "rb") as f:
            starts = [line for line in f if b'"event":"start"' in line]
        r.gits = sum(b'"--no-walk' in line for line in starts)
        r.halfway = any(b'"log"' in line and b'"--no-walk' not in line for line in starts)
        os.remove(trace)
    except OSError:
        pass
    if "FUZZ_TABLE" in env and (r.gits or r.halfway):    # where git prints the answer it says so as well
        r.out = re.sub(rb"(?m)^.*gpg: (checking the trustdb|marginals needed|depth: ).*\n", b"", r.out)
    return r


def _no_big_files():
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))


def _obey_modes():
    """Takes CAP_DAC_OVERRIDE and CAP_DAC_READ_SEARCH away, so that a read-only directory is one for root as well."""
    if os.geteuid() == 0:
        for capability in (1, 2):
            _libc.prctl(24, capability, 0, 0, 0)   # PR_CAPBSET_DROP; the loss happens at exec


def memory_file(name):
    if hasattr(os, "memfd_create"): return os.memfd_create(name)
    fd, path = tempfile.mkstemp(prefix="pickaxe-" + name)    # macOS has none: a file without a name
    os.unlink(path)
    return fd


def run(argv, env, cwd, timeout=30, full_disk=False, obey_modes=False):
    """Runs to the end. code is None when it did not finish in time, negative when a signal ended it. With FUZZ_STREAMS among the variables
    its stdout and stderr are one, so what it says on both stands in `out` in the order in which it came."""
    if "FUZZ_STREAMS" in env:
        return _run_joined(argv, env, cwd, timeout, env["FUZZ_STREAMS"])
    if full_disk or obey_modes:
        return finish(start(argv, env, cwd, full_disk, obey_modes), timeout)
    return _run_fast(argv, env, cwd, timeout)


def start(argv, env, cwd, full_disk=False, obey_modes=False):
    """Starts it and returns at once; finish() collects the result."""
    more = {"process_group": 0}
    if full_disk:
        more.update(preexec_fn=_no_big_files, restore_signals=False)
    elif obey_modes:
        more.update(preexec_fn=_obey_modes)
    try:
        return subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, **more)
    except OSError as e:
        return _cannot_start(argv, e)


def finish(p, timeout=30):
    if isinstance(p, Result):
        return p
    try:
        out, err = p.communicate(timeout=timeout)
        return Result(p.returncode, out, err)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out, err = p.communicate()
        return Result(None, out, err)


STREAMS = ("pipe", "pipe", "pipe", "file", "terminal", "pager")


def _run_joined(argv, env, cwd, timeout, how):
    """`pipe`, `file`: that is both. `terminal`, `pager`: both are a terminal, without a pager and with one."""
    code = lambda p: None if late else p.returncode
    late = False
    if how == "file":
        with tempfile.TemporaryFile() as f:
            p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=f, stderr=f, process_group=0)
            try:
                p.wait(timeout)
            except subprocess.TimeoutExpired:
                late = True
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
            return Result(code(p), _contents(f.fileno()), b"")
    ours, theirs = os.pipe() if how == "pipe" else pty.openpty()
    env = {**env, "GIT_PAGER": "cat" if how == "terminal" else "cat -"}
    p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.DEVNULL, stdout=theirs, stderr=theirs, start_new_session=True)
    os.close(theirs)
    parts, end = [], time.monotonic() + timeout
    while True:
        if not select.select([ours], [], [], max(0, end - time.monotonic()))[0]:
            late = True
            os.killpg(p.pid, signal.SIGKILL)
            break
        try:
            part = os.read(ours, 1 << 16)
        except OSError:   # the end of a terminal
            break
        if not part:
            break
        parts.append(part)
    os.close(ours)
    p.wait()
    return Result(code(p), b"".join(parts), b"")


def side_job(argv, env, cwd, stdin=b"", timeout=5):
    """Preparation done with git: (it went well, stdout). Kills children too: for some far-future dates git 2.98 never
    finishes writing a commit-graph."""
    p = subprocess.Popen(argv, env=env, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        out = p.communicate(stdin, timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        out = p.communicate()[0]
    return p.returncode == 0, out


def _cannot_start(argv, e):
    return Result(-1000, b"", ("cannot start %r: %s" % (argv[0], e)).encode())


_child = {"pid": 0, "late": False}
_null = os.open(os.devnull, os.O_RDONLY)


def _too_late(*_):
    if _child["pid"]:
        try:
            os.killpg(_child["pid"], signal.SIGKILL)   # with what it started: a textconv program may be what hangs
            _child["late"] = True
        except ProcessLookupError:   # it ended just now
            pass


def _run_fast(argv, env, cwd, timeout):
    """subprocess costs more than git does on a small repository, so: posix_spawn, and output into memory files.
    Changes the directory of this process; workers have one thread and only use absolute paths."""
    out, err = memory_file("out"), memory_file("err")
    try:
        try:
            os.chdir(cwd)
            pid = os.posix_spawnp(argv[0], argv, env, setpgroup=0, setsigdef=[signal.SIGPIPE, signal.SIGXFSZ, signal.SIGINT],
                                  file_actions=[(os.POSIX_SPAWN_DUP2, _null, 0), (os.POSIX_SPAWN_DUP2, out, 1), (os.POSIX_SPAWN_DUP2, err, 2)])
        except OSError as e:
            return _cannot_start(argv, e)
        _child.update(pid=pid, late=False)
        signal.signal(signal.SIGALRM, _too_late)
        signal.setitimer(signal.ITIMER_REAL, timeout, 1)
        began = time.monotonic()
        _, status, used = os.wait4(pid, 0)
        _child["pid"] = 0
        signal.setitimer(signal.ITIMER_REAL, 0)
        # On a busy machine everything takes long, but something that hardly computes should not take seconds.
        wall, cpu = time.monotonic() - began, used.ru_utime + used.ru_stime
        if wall > 1.5 and cpu < wall / 10:
            print("STOOD STILL %.1f s, computed %.2f s: ( cd %s && %s )" % (wall, cpu, quote_all([cwd]), quote_all(argv)), {k: v for k, v in env.items() if k.startswith(("PICKAXE_", "BLOOD_"))}, flush=True)
        code = None if _child["late"] else os.waitstatus_to_exitcode(status)
        return Result(code, _contents(out), _contents(err))
    finally:
        os.close(out)
        os.close(err)


def _contents(fd):
    size = os.fstat(fd).st_size
    parts, at = [], 0
    while at < size:
        part = os.pread(fd, size - at, at)
        if not part:
            break
        parts.append(part)
        at += len(part)
    return b"".join(parts)


def branch_out(git, repo, rng, branches=100, times=2, env=None):
    """Adds branches off old commits, as clones of busy projects have them, with `times` as many commits as HEAD has, and a commit-graph with
    filters over all of it. So most of that graph is no history of HEAD."""
    env = env or base_env(git)
    ask = lambda *a: subprocess.run([git, "-C", repo, *a], env=env, capture_output=True, check=True).stdout
    line = [x.split() for x in ask("log", "--first-parent", "--format=%H %ct", "HEAD").splitlines()]
    each = int(ask("rev-list", "--count", "HEAD")) * times // branches + 1
    words = b"the if return int TODO self static x error = 2011 function struct app req res".split()
    feed = subprocess.Popen([git, "-C", repo, "fast-import", "--quiet", "--force"], stdin=subprocess.PIPE, env=env)
    w = feed.stdin.write
    for b in range(branches):
        base, date = line[rng.randrange(len(line) // 4, len(line))]
        files = [f for f in ask("ls-tree", "-r", "-z", "--name-only", base.decode()).split(b"\0") if f and b"\n" not in f and f[:1] != b'"'] or [b"new"]
        few = rng.sample(files, min(len(files), 12))
        for j in range(each):
            message = b"branch %d, %d\n" % (b, j)
            when = int(date) + j * rng.choice([600, 6000])
            w(b"commit refs/heads/old/%d\nauthor A <a@b> %d +0000\ncommitter A <a@b> %d +0000\ndata %d\n%s" % (b, when, when, len(message), message))
            if j == 0:
                w(b"from %s\n" % base)
            for f in rng.sample(few, min(len(few), rng.choice([1, 1, 2, 3]))):
                text = b"".join(b" ".join(rng.choice(words) for _ in range(5)) + b"\n" for _ in range(rng.randrange(1, 12)))
                w(b"M 100644 inline %s\ndata %d\n%s\n" % (f, len(text), text))
    feed.stdin.close()
    if feed.wait():
        raise SystemExit("git fast-import failed")
    ask("commit-graph", "write", "--reachable", "--changed-paths")


def plain_copy(git, repo, where, env=None):
    """The same history without what newer versions of git keep beside it: no commit-graph, no .rev files, no index over several
    packs. It takes no time and no room, for the packs are links. Its working tree is empty."""
    env = env or base_env(git)
    ask = lambda *a: subprocess.run([git, "-C", repo, *a], env=env, capture_output=True, check=True).stdout
    sources = [os.path.realpath(os.path.join(repo, os.fsdecode(ask("rev-parse", "--git-path", "objects").strip())))]
    for source in sources:   # and what it borrows from others, which may borrow as well
        try:
            with open(os.path.join(source, "info/alternates")) as f:
                more = [os.path.realpath(os.path.join(source, x)) for x in f.read().splitlines() if x and not x.startswith("#")]
            sources += [x for x in more if x not in sources]
        except OSError:
            pass
    top = os.path.join(where, ".git")
    os.makedirs(os.path.join(top, "objects/pack"))
    for d in ("objects/info", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    for source in sources:
        for name in os.listdir(os.path.join(source, "pack")):
            to = os.path.join(top, "objects/pack", name)
            if name.endswith((".pack", ".idx")) and not os.path.lexists(to):
                os.symlink(os.path.join(source, "pack", name), to)
        for name in os.listdir(source):
            if len(name) == 2:
                os.makedirs(os.path.join(top, "objects", name), exist_ok=True)
                for x in os.listdir(os.path.join(source, name)):
                    to = os.path.join(top, "objects", name, x)
                    if not os.path.lexists(to):
                        os.symlink(os.path.join(source, name, x), to)
    head = ask("rev-parse", "--symbolic-full-name", "HEAD").strip()
    for name, text in (("HEAD", b"ref: " + head if head != b"HEAD" else ask("rev-parse", "HEAD").strip()), ("config", b"[core]\n\trepositoryformatversion = 0\n\tbare = false"),
                       ("packed-refs", b"# pack-refs with: sorted \n" + ask("for-each-ref", "--format=%(objectname) %(refname)").strip())):
        with open(os.path.join(top, name), "wb") as f:
            f.write(text + b"\n")
    for name in (".gitattributes", ".gitmodules"):   # the program looks for these in the working tree
        r = subprocess.run([git, "-C", repo, "cat-file", "blob", "HEAD:" + name], env=env, capture_output=True)
        if not r.returncode:
            with open(os.path.join(where, name), "wb") as f:
                f.write(r.stdout)
    if ask("rev-list", "-n1", "--all") != subprocess.run([git, "-C", where, "rev-list", "-n1", "--all"], env=env, capture_output=True).stdout:
        raise SystemExit("the copy of %s without a graph does not work" % repo)   # else both would fail alike and nobody would see it
    return where


def files_below(d):
    """Everything below a directory as {path: content}; links as text, directories as None."""
    out, todo = {}, [d]
    while todo:
        here = todo.pop()
        try:
            entries = list(os.scandir(here))
        except OSError:
            continue
        for e in entries:
            if e.is_symlink():
                out[e.path] = os.readlink(e.path)
            elif e.is_dir():
                out[e.path] = None
                todo.append(e.path)
            else:
                try:
                    with open(e.path, "rb") as f:
                        out[e.path] = f.read()
                except OSError:
                    pass
    return out


def put_files(d, files):
    """Makes a directory hold exactly what files_below() returned."""
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    for path in sorted(files):
        content = files[path]
        if content is None:
            os.makedirs(path, exist_ok=True)
        elif isinstance(content, str):
            os.symlink(content, path)
        else:
            with open(path, "wb") as f:
                f.write(content)


_PLAIN = re.compile(rb"^[A-Za-z0-9_@%+=:,./^~-]+$")


def quote(arg):
    """One argument for bash, readable and exact for any byte."""
    if isinstance(arg, str):
        arg = os.fsencode(arg)
    if _PLAIN.match(arg) and not arg.startswith(b"~"):
        return arg.decode()
    if all(32 <= c < 127 for c in arg):
        return "'" + arg.decode().replace("'", "'\\''") + "'"
    out = []
    for c in arg:
        if c in b"\\'":
            out.append("\\" + chr(c))
        elif 32 <= c < 127:
            out.append(chr(c))
        else:
            out.append("\\%03o" % c)
    return "$'" + "".join(out) + "'"


def quote_all(args):
    return " ".join(quote(a) for a in args)
