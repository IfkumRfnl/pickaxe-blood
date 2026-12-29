"""Two answers of many megabytes, and what to do when they differ: patches.py and history.py ask with Both, which puts one question
to git and to the program, and Narrow looks for the commit, the files and the lines that are to blame. What is left is a repository
of two commits, kept in a folder with everything that is needed to ask again.
"""
import difflib
import itertools
import json
import multiprocessing
import os
import random
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections import Counter

import gen_repo
import prints
from common import SETTINGS, Settings, base_env, files_below, find_git, new_scratch, put_files, quote_all, run, side_job
from compare import difference, first_difference, same_family

now, numbers = time.time, itertools.count()
CONFIG = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n"
ORDER = b"*.h\n*.c\nsrc/*\n[l-z]*\n"


def options(p):
    """What patches.py and history.py have in common."""
    p.add_argument("--program", required=True, help="command line of the program, split like a shell would")
    p.add_argument("--git", default="git")
    p.add_argument("--seeds", default="0:1000000000")
    p.add_argument("--time", type=float, default=0)
    p.add_argument("--queries", type=int, default=25)
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE", help="pin one of the switches in common.py, SETTINGS")
    p.add_argument("--native", action="store_true", help="leave out what is known to go to git")
    p.add_argument("--no-languages", action="store_true", help="no rules that change what is written behind the @@ of a hunk")
    p.add_argument("--watch-git", action="store_true", help="count the searches that start a git")
    p.add_argument("--save", default="fuzz-failures")
    p.add_argument("--keep-going", type=int, default=20, help="stop after so many differences")
    p.add_argument("--shrink", type=float, default=60, metavar="SECONDS", help="how long to work on one difference (0: not at all)")
    p.add_argument("--reasons", type=int, default=25)
    p.add_argument("--timeout", type=float, default=90, help="seconds for git; the program gets twice that")
    p.add_argument("--no-stderr", dest="stderr", action="store_false")
    p.add_argument("--busy", type=int, default=0, metavar="N", help="so many programs beside it that compute for a while and rest for a while: cores that come late find other mistakes")


def ready(o, mode):
    o.mode, o.git, o.save = mode, find_git(o.git), os.path.abspath(o.save)
    o.program = shlex.split(o.program)
    o.program[0] = os.path.abspath(o.program[0]) if os.path.exists(o.program[0]) else shutil.which(o.program[0]) or sys.exit("no such program: " + o.program[0])
    o.set = dict(x.partition("=")[::2] for x in o.set)
    if set(o.set) - set(SETTINGS):
        sys.exit("--set knows " + ", ".join(SETTINGS))
    if o.seeds == "0:1000000000" and not o.time:
        o.time = 60
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))   # so that the repositories go when somebody ends this
    return o


def compute(seed):
    rng = random.Random(seed)
    while True:
        end = now() + rng.choice([0.01, 0.1, 1])
        while now() < end:
            pass
        time.sleep(rng.choice([0, 0.02, 0.2, 1]))


def beside(o):
    """Starts the other programs. They end with this one."""
    for n in range(o.busy):
        multiprocessing.Process(target=compute, args=(n,), daemon=True).start()


class Both:
    """git and the program in one repository. ours: settings and attributes are written into it. Else they are given in the
    environment, and `root` is only a place for the index."""

    def __init__(self, o, root, name, line=(), ours=True):
        """line: the commits from the newest to the first one, each the first parent of the one before."""
        self.o, self.root, self.ours, self.line = o, root, ours, line
        self.top = os.path.join(root, name)
        self.cache = os.path.join(root, "cache")
        self.env = base_env(o.git)
        self.written = None
        self.remembered = None, {}
        self.calls = os.path.join(root, "calls")
        if o.watch_git:   # a git that writes down that it was called
            os.makedirs(os.path.join(root, "bin"), exist_ok=True)
            with open(os.path.join(root, "bin", "git"), "w") as f:
                f.write("#!/bin/sh\necho \"$1\" >> %s\nexec %s \"$@\"\n" % (shlex.quote(self.calls), shlex.quote(o.git)))
            os.chmod(os.path.join(root, "bin", "git"), 0o755)

    def between(self, a, b):
        """What git calls the commits from place a up to b, without that one."""
        return [self.line[a]] + ([b"^" + self.line[b]] if b < len(self.line) else [])

    def prepare(self, q):
        """Puts settings and attributes where both will look for them. Returns the environment."""
        order = os.path.join(self.top if self.ours else self.root, ".order")
        if not os.path.exists(order):
            with open(order, "wb") as f:
                f.write(ORDER)
        if not self.ours:
            items = list(q.settings)
            if q.attributes:
                path = os.path.join(self.root, "attributes")
                with open(path, "wb") as f:
                    f.write(q.attributes)
                items = [x for x in items if x[0].lower() != "core.attributesfile"] + [("core.attributesFile", path)]
            items = [(k, order if v == ".order" else v) for k, v in items]
            return {**self.env, **prints.config_variables(items), **q.env}
        if self.written != (q.settings, q.attributes, q.place):
            with open(os.path.join(self.top, ".git/config"), "w") as f:
                f.write(CONFIG + prints.config_text(q.settings))
            places = {"work tree": ".gitattributes", "git's index": ".git/index", "info folder": ".git/info/attributes"}
            for path in places.values():
                if os.path.exists(os.path.join(self.top, path)):
                    os.unlink(os.path.join(self.top, path))
            if q.attributes and q.place == "git's index":   # as after a checkout that left this file out
                blob = side_job([self.o.git, "hash-object", "-w", "--stdin"], self.env, self.top, q.attributes)[1].decode().strip()
                side_job([self.o.git, "update-index", "--add", "--cacheinfo", "100644,%s,.gitattributes" % blob], self.env, self.top)
            elif q.attributes:
                with open(os.path.join(self.top, places[q.place]), "wb") as f:
                    f.write(q.attributes)
            self.written = (list(q.settings), q.attributes, q.place)
        return {**self.env, **q.env}

    def git(self, q):
        return run([self.o.git, "log"] + q.args, self.prepare(q), self.top, self.o.timeout)

    def program_env(self, q, index, switches, no_git):
        env = {**self.prepare(q), "PICKAXE_CACHE_DIR": self.cache, **switches}
        if not index:
            env["PICKAXE_NO_INDEX"] = "1"
        if no_git:
            env["PICKAXE_NO_GIT"] = "1"
        if self.o.watch_git:
            env["PATH"] = os.path.join(self.root, "bin") + os.pathsep + env["PATH"]
        return env

    def program(self, q, index, switches, no_git, rewriter=None, ahead=0):
        """rewriter: switches for another one that starts so many seconds ahead, looks for something else, and may well write the index anew while
        this one has it open."""
        env, other = self.program_env(q, index, switches, no_git), None
        if rewriter is not None and index:
            other = subprocess.Popen(self.o.program + ["log", "-Sno such text", "--all", "--format=%h"], env={**env, **rewriter, "PICKAXE_WAY": "index", "PICKAXE_NO_GIT": "1"}, cwd=self.top, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(ahead)
        try:
            return run(self.o.program + ["log"] + q.args, env, self.top, self.o.timeout * 2)
        finally:
            if other:
                other.wait()

    def said(self, *args):
        return subprocess.run([self.o.git, "-C", self.top, *args], env=self.env, stdin=subprocess.DEVNULL, capture_output=True).stdout

    def called(self):
        """What the program has asked git for since the last time."""
        try:
            with open(self.calls) as f:
                out = f.read().split("\n")[:-1]
            os.unlink(self.calls)
            return out
        except OSError:
            return []

    def remember(self):
        """Keeps the index as it is before a question. Its files are replaced and never changed, so only new ones are read."""
        shape = {}
        for here, _, names in os.walk(self.cache):
            for n in names:
                s = os.lstat(os.path.join(here, n))
                shape[os.path.join(here, n)] = (s.st_ino, s.st_size, s.st_mtime_ns)
        if shape != self.remembered[0]:
            self.remembered = shape, files_below(self.cache)

    def put_back(self):
        put_files(self.cache, self.remembered[1])


def prints_leftovers(both, q, want):
    """Whether git prints memory that is not its own to print, as in compare.py. Before 2.55 it did for `--stat` with less than three
    columns for a name."""
    env = both.env
    try:
        for fill in ("85", "170"):
            both.env = {**env, "MALLOC_PERTURB_": fill}
            if not both.git(q).same(want):
                return True
    finally:
        both.env = env
    return False


def compare(both, q, index, more, tally, reports, label, size, want=None):
    """One question: the program alone, and with a git to help it if it says that it needs one, or now and then. index: whether it
    may use one. more: the switches for tests."""
    o, counted, twice = both.o, False, random.Random(label).random() < 0.1
    want = want or both.git(q)
    if want.code is None:
        tally["git too slow"] += 1
        return
    tally["searches"] += 1
    tally["git failed"] += bool(want.code)
    tally["with output"] += bool(want.out)
    for no_git in (True, False):
        if index:
            both.remember()
        dice = random.Random("rewriter " + label)
        rewriter = {**Settings(dice, large=not both.ours).draw(), "PICKAXE_AGE": "1"} if index and dice.random() < 0.15 else None
        got = both.program(q, index, more, no_git, rewriter, dice.choice([0, 0.002, 0.01, 0.03]))
        tally["index rewritten meanwhile"] += rewriter is not None
        calls = both.called()
        kind = difference(want, got, o.stderr)
        if kind and (not both.git(q).same(want) or kind == "stdout" and prints_leftovers(both, q, want)):   # names of temporary files, or a clock
            tally["undecided"] += 1
            return
        if no_git and got.handed is not None:
            tally["handed"] += 1
            tally["handed", got.handed] += 1
        elif no_git:
            tally["native"] += 1
            tally["in colour"] += b"\x1b[" in want.out
            tally["with a git"] += any(x not in ("config", "var", "version") for x in calls)
        if got.handed is None:
            tally["compared"] += 1
            if not counted:
                counted = True
                commits, files = size(q)
                tally["commits"] += commits
                tally["files"] += files
                tally["bytes"] += len(want.out)
        if kind:
            tally["different"] += 1
            tally["different", kind] += 1
            reports.append(Narrow(both, q, index, more, no_git, kind, want, got).report(label))
            return
        if got.handed is None and not twice:
            return


class Small:
    """A repository of two commits. units: [before, after] of a file, each a path, a mode and the parts between its newlines, or None."""

    def __init__(self, both, units, message, single):
        self.both, self.units, self.message, self.single = both, units, message, single

    def make(self, units, message=None):
        """The files of the repository, new each time: an index or a pack of the last one would only confuse."""
        o = self.both.o
        root = os.path.join(self.both.root, "small%d" % next(numbers))
        store, top = gen_repo.Store("sha1"), os.path.join(root, "r/.git")
        for d in ("objects/info", "objects/pack", "refs/heads", "info"):
            os.makedirs(os.path.join(top, d))
        tip = None
        for side in (0, 1):
            if self.single and side == 0:
                continue
            files = {u[side][0]: (u[side][1], u[side][2][0].decode() if u[side][1] == gen_repo.SUBMODULE else store.put(b"blob", b"\n".join(u[side][2]))) for u in units if u[side]}
            head = b"tree %s\n" % store.tree(files).encode() + (b"parent %s\n" % tip.encode() if tip else b"")
            tip = store.put(b"commit", head + (message or self.message if side else b"author A <a@example.com> 1700000000 +0000\ncommitter A <a@example.com> 1700000000 +0000\n\nbefore\n"))
        store.write_loose(os.path.join(top, "objects"), list(store.objects))
        for name, text in (("HEAD", "ref: refs/heads/main\n"), ("config", CONFIG), ("refs/heads/main", tip + "\n")):
            with open(os.path.join(top, name), "w") as f:
                f.write(text)
        return Both(o, root, "r")


class Narrow:
    """Looks for the least that still shows a difference of the same kind."""

    def __init__(self, both, q, index, switches, no_git, kind, want, got):
        self.both, self.q, self.index, self.switches, self.no_git, self.kind = both, q, index, dict(switches), no_git, kind
        self.want, self.got = want, got
        self.tries = 1    # how often to ask before a question counts as answered well: more when it goes wrong only now and then
        self.stop = now() + both.o.shrink
        self.notes = []
        self.first = str(q)

    def ask(self, q, both=None, index=None):
        both, index = both or self.both, self.index if index is None else index
        if index and both is self.both:
            both.put_back()
        want = both.git(q)
        if want.code is None:
            return None, want, None
        for _ in range(self.tries):
            got = both.program(q, index, self.switches, self.no_git)
            kind = difference(want, got, both.o.stderr)
            if kind or now() > self.stop:
                break
        both.called()
        return kind, want, got

    def differs(self, q, both=None, index=None):
        if now() > self.stop:
            return False
        kind, want, got = self.ask(q, both, index)
        if not same_family(kind, self.kind):
            return False
        self.want, self.got = want, got
        return True

    def fewer(self, items, still):
        """Leaves out what is not needed, large parts first."""
        size = max(1, (len(items) + 1) // 2)
        while size and items:
            i = 0
            while i < len(items):
                less = items[:i] + items[i + size:]
                if still(less):
                    items = less
                else:
                    i += size
                if now() > self.stop:
                    return items
            size //= 2
        return items

    # -- which commit -------------------------------------------------------------------------------------------

    def one_commit(self, c):
        """The question about this commit alone, if it still shows the difference."""
        q = self.q.but(revs=[c] + [b"^" + p for p in self.both.said("rev-parse", c.decode() + "^@").split()])
        return q if self.differs(q) else None

    def guess(self):
        """The commit whose name stands last before the place where the answers part."""
        n = len(os.path.commonprefix([self.want.out, self.got.out]))
        names = re.findall(rb"(?:^|[\n\0])(?:commit |From )?([0-9a-f]{4,40})\b", self.want.out[max(0, n - 3000000):n + 60])
        for name in list(dict.fromkeys(names[::-1]))[:4]:
            c = self.both.said("rev-parse", "-q", "--verify", name.decode() + "^{commit}").strip()
            if c and (q := self.one_commit(c)):
                return c, q
        return None, None

    def commit(self):
        c, q = self.guess()
        if c:
            self.q = q
            return c
        between, a, b = self.both.between, 0, len(self.both.line)
        for g in [g for g in self.q.groups if g[0].startswith((b"-n", b"--skip", b"--reverse"))]:
            less = self.q.but(groups=[x for x in self.q.groups if x is not g])
            if self.differs(less):
                self.q = less
        if self.q.revs != between(a, b) and not self.differs(self.q.but(revs=between(a, b))):
            return None
        while b - a > 1:
            middle = (a + b) // 2
            for part in ((a, middle), (middle, b)):
                if self.differs(self.q.but(revs=between(*part))):
                    a, b = part
                    break
            else:
                break
        self.q = self.q.but(revs=between(a, b))
        commits = self.both.said("rev-list", *[r.decode() for r in self.q.revs]).split()
        for c in commits[:300]:
            if q := self.one_commit(c):
                self.q = q
                return c
        self.notes.append("it takes %d commits together" % len(commits))
        return None

    # -- which files and lines ----------------------------------------------------------------------------------

    def files(self, c):
        """The changed files that it takes, as units for Small."""
        said = self.both.said
        parents = said("rev-parse", c.decode() + "^@").split()
        rows = said("diff-tree", "-r", "-z", "--raw", "--no-abbrev", "--no-renames", "--no-commit-id", *(["--root", c.decode()] if not parents else [parents[0].decode(), c.decode()])).split(b"\0")
        changed = [(rows[i + 1], rows[i][1:].split()) for i in range(0, len(rows) - 1, 2)]
        limit = lambda some: self.q.but(paths=[b":(top,literal)" + p for p, _ in some])
        if not self.q.paths and self.differs(limit(changed)):
            changed = self.fewer(changed, lambda some: some and self.differs(limit(some)))
            self.q = limit(changed)
            self.differs(self.q)
        self.names = [p for p, _ in changed]

        def side(path, mode, oid):
            mode = int(mode, 8)
            return None if not mode else [path, mode, [oid] if mode == gen_repo.SUBMODULE else said("cat-file", "blob", oid.decode()).split(b"\n")]
        units = [[side(p, r[0], r[2]), side(p, r[1], r[3])] for p, r in changed]
        gone, new = [u for u in units if not u[1]], [u for u in units if not u[0]]
        for a, b in zip(gone, new):   # perhaps a rename: their lines go together
            a[1] = b[1]
            units.remove(b)
        message = b"".join(x for x in said("cat-file", "commit", c.decode()).splitlines(True) if not x.startswith((b"tree ", b"parent ")))
        return Small(self.both, units, message, not parents)

    def try_small(self, small, units=None, q=None, message=None):
        if now() > self.stop:
            return None
        units = small.units if units is None else units
        both = small.make(units, message)
        if self.differs(q or self.q, both):
            return both
        shutil.rmtree(both.root, ignore_errors=True)
        return None

    def small(self, c):
        """From here on the repository has only what matters. None when the difference needs more than that."""
        small = self.files(c)
        q = self.q.but(revs=[], paths=[])
        best = self.try_small(small, q=q)
        if not best:
            return None
        self.q = q

        def keep(units, message=None):
            nonlocal best
            both = self.try_small(small, units, message=message)
            if both:
                shutil.rmtree(best.root, ignore_errors=True)
                best, small.units = both, units
                small.message = message or small.message
            return bool(both)
        for _ in range(2):
            before = repr(small.units)
            self.fewer(small.units, lambda some: some and keep(some))
            for i, u in enumerate(small.units):
                self.shorter(small, i, u, keep)
            self.simpler(small, keep)
            self.question(best)
            if repr(small.units) == before or now() > self.stop:
                break
        return best, small

    def shorter(self, small, at, u, keep):
        """Fewer lines in one file, the same on both sides, and then shorter ones."""
        if any(x and x[1] == gen_repo.SUBMODULE for x in u):
            return
        a, b = (x[2] if x else [] for x in u)
        items, same = [], os.path.commonprefix([a, b])
        n = len(same)
        tail = len(os.path.commonprefix([a[n:][::-1], b[n:][::-1]]))
        items = [(x, 1, 1) for x in same]
        x, y = a[n:len(a) - tail], b[n:len(b) - tail]
        if len(x) * len(y) < 1000000:
            for what, i, j, k, l in difflib.SequenceMatcher(None, x, y, False).get_opcodes():
                items += [(line, 1, 1) for line in x[i:j]] if what == "equal" else [(line, 1, 0) for line in x[i:j]] + [(line, 0, 1) for line in y[k:l]]
        else:
            items += [(line, 1, 0) for line in x] + [(line, 0, 1) for line in y]
        items += [(line, 1, 1) for line in a[len(a) - tail:]]

        def unit(items):
            sides = [[line for line, *has in items if has[s]] or [b""] for s in (0, 1)]
            return small.units[:at] + [[x and [x[0], x[1], lines] for x, lines in zip(u, sides)]] + small.units[at + 1:]
        items = self.fewer(items, lambda some: keep(unit(some)))
        for line in sorted({x for x, _, _ in items if len(x) > 1}, key=len, reverse=True)[:60]:
            others = {x for x, _, _ in items}
            size = len(line)
            for short in [t for t in (b"a", b"b", b"c", b"d", b"e", b"f", b"g", b"h") if t not in others][:1] + [line[:size // 2], line[size // 2:], line.strip(), line[:-1], line[1:]]:
                if short not in others and len(short) < size and keep(unit([(short if x == line else x, s, t) for x, s, t in items])):
                    items = [(short if x == line else x, s, t) for x, s, t in items]
                    break

    def simpler(self, small, keep):
        """Plain names, plain modes and a plain message."""
        for i, u in enumerate(small.units):
            for how in (lambda x, s: [(b"f", b"g")[s and bool(u[0]) and u[0][0] != u[1][0]] + b"%d" % i + os.path.splitext(x[0])[1], x[1], x[2]], lambda x, s: [x[0].split(b"/")[-1], x[1], x[2]],
                        lambda x, s: [x[0], gen_repo.FILE if x[1] == gen_repo.EXEC else x[1], x[2]]):
                keep(small.units[:i] + [[x and how(x, s) for s, x in enumerate(small.units[i])]] + small.units[i + 1:])
        keep(small.units, b"author A <a@example.com> 1700000060 +0000\ncommitter A <a@example.com> 1700000060 +0000\n\nm\n")

    def question(self, both):
        """Fewer options, settings, attributes, variables and switches."""
        def still(**changed):
            q = self.q.but(**changed)
            if self.differs(q, both):
                self.q = q
                return True
            return False
        self.fewer(self.q.groups, lambda some: still(groups=some))
        self.fewer(self.q.settings, lambda some: still(settings=some))
        self.fewer(self.q.attributes.splitlines(True), lambda some: still(attributes=b"".join(some)))
        for name in list(self.q.env):
            still(env={k: v for k, v in self.q.env.items() if k != name})
        for name in [n for n in self.switches if n not in both.o.set]:
            value = self.switches.pop(name)
            if not self.differs(self.q, both):
                self.switches[name] = value

    # -- the report ---------------------------------------------------------------------------------------------

    def report(self, label):
        both, small = self.both, None
        wrong = sum(self.differs(self.q) for _ in range(6)) if both.o.shrink else 0
        if 0 < wrong < 6:
            self.notes.append("not every time: %d of 6" % wrong)
            self.tries = 24 // wrong
            self.stop += both.o.shrink
        if both.o.shrink and not wrong:
            self.notes.append("not again in 6 times")
        elif both.o.shrink:
            if self.index and self.differs(self.q, index=False):
                self.index = False
            elif self.index:
                self.notes.append("only with an index")
            c = self.commit()
            if c:
                self.notes.append("commit %s" % c.decode())
                found = self.small(c)
                self.notes.append("files %s" % quote_all(self.names))
                if found:
                    both, small = found
                else:
                    self.notes.append("only in the whole repository")
        return self.save(both, small, label)

    def save(self, both, small, label):
        folder, n = os.path.join(both.o.save, label), 1
        while os.path.exists(folder):
            n += 1
            folder = os.path.join(both.o.save, "%s-%d" % (label, n))
        os.makedirs(folder)
        env = both.program_env(self.q, self.index, self.switches, self.no_git)
        if both.ours:
            shutil.copytree(both.top, os.path.join(folder, "r"), symlinks=True)
        if self.index and both is self.both:
            put_files(os.path.join(folder, "cache"), {folder + p[len(both.root):]: c for p, c in both.remembered[1].items()})
        for name, r in (("git", self.want), ("program", self.got)):
            for part, data in (("out", r.out), ("err", r.err)):
                with open(os.path.join(folder, "%s.%s" % (name, part)), "wb") as f:
                    f.write(data)
        with open(os.path.join(folder, "question.json"), "w") as f:
            json.dump({"question": self.q.save(), "index": self.index, "switches": self.switches, "no_git": self.no_git, "kind": self.kind, "ours": both.ours, "place": None if both.ours else both.top,
                       "first": self.first, "notes": self.notes, "code": [self.want.code, self.got.code]}, f, indent=1)
        shown = {k: v for k, v in env.items() if k in ("LC_ALL", "TZ", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "HOME") or k.startswith(("PICKAXE_", "BLOOD_", "GIT_CONFIG_")) or k in self.q.env}
        shown["PICKAXE_CACHE_DIR"] = "../cache"
        if not both.ours and self.q.attributes:
            with open(os.path.join(folder, "attributes"), "wb") as f:
                f.write(self.q.attributes)
        with open(os.path.join(folder, "repro.sh"), "w") as f:
            words = quote_all(self.q.args)
            f.write("#!/bin/bash\n# PROGRAM=... for another build\ncd \"$(dirname \"$0\")\"%s || exit 2\nexport PATH=%s:$PATH %s\n" % ("/r" if both.ours else " && cd " + shlex.quote(both.top), shlex.quote(os.path.dirname(both.o.git)), " ".join("%s=%s" % (k, shlex.quote(v)) for k, v in sorted(shown.items())))
                    + "diff -a <(git log %s 2>&1; echo \"exit $?\") <(${PROGRAM:-%s} log %s 2>&1; echo \"exit $?\") && echo equal\n" % (words, quote_all(both.o.program), words))
        out = ["DIFFERENCE %s [%s] %s" % (label, self.kind, "; ".join(self.notes)), "  %s" % self.q]
        if self.switches:
            out.append("  %s" % " ".join("%s=%s" % x for x in self.switches.items()))
        for u in small.units if small else ():
            for x, side in zip(u, ("before", "after")):
                text = b"\n".join(x[2]) if x else b""
                out.append("  %-6s %s" % (side, "%s %o %s%s" % (quote_all([x[0]]), x[1], text[:500], "" if len(text) <= 500 else " and %d bytes more" % (len(text) - 500)) if x else "none"))
        if self.kind == "stdout":
            out.append("  " + first_difference(self.want.out, self.got.out))
        else:
            out.append("  exit %s and %s; stderr %r and %r" % (self.want.code, self.got.code, self.want.err[-300:], self.got.err[:300]))
        return "\n".join(out + ["  again: bash %s/repro.sh   or: --replay %s" % (folder, folder)])


def replay(o):
    """Asks for a saved difference again, in a copy of its folder."""
    folder = os.path.abspath(o.replay)
    with open(os.path.join(folder, "question.json")) as f:
        d = json.load(f)
    q, root = prints.Question.load(d["question"]), new_scratch("replay-")
    try:
        for name in ("r", "cache"):
            if os.path.isdir(os.path.join(folder, name)):
                shutil.copytree(os.path.join(folder, name), os.path.join(root, name), symlinks=True)
        both = Both(o, root, "r" if d["ours"] else d["place"], (), d["ours"])
        want, got = both.git(q), both.program(q, d["index"], {**d["switches"], **o.set}, d["no_git"])
        kind = difference(want, got, o.stderr)
        print(q)
        print("exit: git %s, program %s; %s" % (want.code, got.code, "DIFFERENT: " + kind if kind else "handed to git: " + got.handed if got.handed is not None else "equal"))
        if kind == "stdout":
            print(first_difference(want.out, got.out))
        elif kind:
            print("git stderr %r\nprogram stderr %r" % (want.err[-500:], got.err[-500:]))
        return 1 if kind else 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


def summary(o, t):
    n = t["searches"] or 1
    print("%s: %d repositories, %d searches compared in %.0f s, about %d commits and %d files in %d MB of patches and the like" % (
        o.mode, t["repositories"], t["searches"], t["wall"], t["commits"], t["files"], t["bytes"] >> 20))
    print("  answered by the program itself %d (%.1f%%), handed to git %d (%.1f%%); %d comparisons in all" % (t["native"], 100 * t["native"] / n, t["handed"], 100 * t["handed"] / n, t["compared"]))
    if o.watch_git:
        print("  of those it answered itself %d with the help of a git" % t["with a git"])
    print("  of those it answered itself in colour: %d" % t["in colour"])
    print("  while another one wrote the index anew: %d" % t["index rewritten meanwhile"])
    print("  git printed something in %d, failed in %d, was too slow in %d, did not agree with itself in %d" % (t["with output"], t["git failed"], t["git too slow"], t["undecided"]))
    alike = Counter()
    for k, c in t.items():
        if isinstance(k, tuple) and k[0] == "handed":   # the same option with another value is no other reason
            alike[re.sub(r"(--[\w-]+=|-[UMlCB](?=\d)).*?(?= is )", r"\1...", k[1])] += c
    reasons = sorted(((c, why) for why, c in alike.items()), reverse=True)
    for c, why in reasons[:o.reasons]:
        print("    %6d  %s" % (c, why))
    if len(reasons) > o.reasons:
        print("    ... %d more reasons" % (len(reasons) - o.reasons))
    kinds = ", ".join("%s %d" % (k[1], c) for k, c in t.items() if isinstance(k, tuple) and k[0] == "different")
    print("  DIFFERENCES: %d%s" % (t["different"], " (%s)" % kinds if kinds else ""))
    if t["harness errors"]:
        print("  HARNESS ERRORS: %d" % t["harness errors"])
    if t["different"] or t["harness errors"]:
        return 1
    return 0 if t["compared"] else 2
