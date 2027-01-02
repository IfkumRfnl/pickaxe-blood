#!/usr/bin/env python3
"""Runs `git log ...` and `pickaxe ...` on the same random questions and compares every byte.

  compare.py fuzz   --program P [--git G] [--seeds A:B] [--time SECONDS] [--queries N] [--jobs N]
  compare.py real   --program P --repo DIR [--seeds A:B] [--time SECONDS] [--window N] [--git-cache DIR]
  compare.py replay --program P FAILURE_DIR        runs one saved difference again

--index off|on|both|mix   whether the program may use its index (default both: each question is asked twice)
--window N                real: most questions are about COMMIT~n..COMMIT with n up to N (default 20), so that git stays quick
--handover N              one question in N also runs with the program allowed to start git (default 25, 0 for never)
--variant V, --commits N  force one kind of repository (saves, long, commit-graph-bloom, ... see gen_repo.py) or size of history (fuzz)
--set NAME=VALUE          pin one of the switches for tests that are drawn at random (common.py, SETTINGS); NAME= leaves it unset
--few-hits                nearly every question has -n with 1 to 60, many with -G, -p, --stat, --skip, --reverse or -i
--prints                  most questions print patches, --stat and the like, with all that changes how they look (prints.py)
--orders                  nearly every question has --topo-order, --graph, --parents, --full-history or the like (orders.py)
--names                   nearly every question has a name with a date or a message in it, --no-walk, --reflog, --max-parents or the like
--reflogs                 every repository has reflogs, and nearly every question is about them (reflogs.py)
--save DIR                where differences go (default ./fuzz-failures)
--keep-going N            stop after N differences (default 20)
--no-shrink, --no-stderr  leave a difference as found; do not compare stderr of commands that succeed
--reasons N               how many hand-over reasons to list (default 25)

Failures are saved with the index as it was before the question. A replay puts everything back where it was found.

Exit status: 0 no differences, 1 differences, 2 nothing was compared.
"""
import argparse
import collections
import hashlib
import json
import multiprocessing
import os
import pickle
import queue
import random
import re
import resource
import shlex
import shutil
import signal
import subprocess
import sys
import time

import gen_query
import gen_repo
import orders
import pairs
import prints
import reflogs
from common import HANDED, LAYOUTS, SETTINGS, Result, Settings, base_env, files_below, find_git, new_scratch, put_files, quote_all, run, run_program

TIMEOUT = 30


class Asker:
    """Puts one query to git and to the program, in the same place and environment."""

    def __init__(self, opts, repo):
        self.o, self.repo = opts, repo
        self.top = os.path.join(repo.root, repo.cwd) if repo.root else repo.cwd
        self.env = base_env(opts.git, repo.env)
        # What the environment allows, the program must allow too: it is given the same one, plus its own switches.
        self.cache = os.path.join(repo.root or opts.scratch, "cache")
        self.git_cache = None
        self.settings = {}    # switches for the program, see common.SETTINGS
        self.before = None    # the index before the last question, to ask it again

    def remember(self):
        """Keeps the index as it is now. The one that all workers share is too large for that."""
        self.before = files_below(self.cache) if self.repo.root else None

    def put_back(self):
        if self.before is not None:
            put_files(self.cache, self.before)

    def command(self, head, query, program=False):
        where = os.path.join(os.fsencode(self.top), query.cwd) if query.cwd else os.fsencode(self.top)
        argv = list(head)
        if query.flag_c:
            argv += ["-C", where]
            cwd = self.repo.root or "/"
        else:
            cwd = where
        argv += prints.as_options(query.env)[0]
        if query.say_log or not program or query.args[:1] in (['-C'], [b'-C']):
            argv.append("log")
        return argv + query.args, cwd

    def git(self, query, fresh=False):
        key = None
        if self.git_cache:
            h = hashlib.sha256(repr((self.git_cache[1], query.args, query.cwd, query.flag_c, sorted({**self.repo.env, **query.env}.items()))).encode())
            key = os.path.join(self.git_cache[0], h.hexdigest())
            if not fresh and os.path.exists(key):
                with open(key, "rb") as f:
                    r = Result(*pickle.load(f))
                return r
        argv, cwd = self.command([self.o.git], query)
        r = run(argv, {**self.env, **prints.as_options(query.env)[1]}, cwd, self.o.timeout)
        if key and r.code is not None:
            with open(key + ".%d" % os.getpid(), "wb") as f:
                pickle.dump((r.code, r.out, r.err), f)
            os.replace(key + ".%d" % os.getpid(), key)
        return r

    def program_env(self, index, no_git=True, cache=None, query=None):
        env = {**self.env, **(prints.as_options(query.env)[1] if query else {})}
        env["PICKAXE_CACHE_DIR"] = cache or self.cache
        if not index:
            env["PICKAXE_NO_INDEX"] = "1"
        if no_git:
            env["PICKAXE_NO_GIT"] = "1"
        env.update(self.settings)
        return env

    def program(self, query, index, no_git=True, cache=None, **kw):
        argv, cwd = self.command(self.o.program, query, True)
        return run_program(argv, self.program_env(index, no_git, cache, query), cwd, self.o.timeout * 2, **kw)

    def shell(self, query, index, no_git=True):
        """The whole thing as one line for bash."""
        a, cwd = self.command([self.o.git], query)
        b, _ = self.command(self.o.program, query, True)
        env = self.program_env(index, no_git, query=query)
        shown = {k: v for k, v in env.items() if k in ("LC_ALL", "TZ", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "HOME") or k.startswith("PICKAXE_") or k in self.repo.env or k in query.env}
        prefix = " ".join("%s=%s" % (k, shlex.quote(v)) for k, v in sorted(shown.items()))
        return "( cd %s && export PATH=%s:$PATH %s && cmp <(%s 2>&1; echo $?) <(%s 2>&1; echo $?) )" % (
            quote_all([cwd]), shlex.quote(os.path.dirname(self.o.git)), prefix, quote_all(a), quote_all(b))


def difference(want, got, compare_stderr=True):
    """What kind of difference there is, None when equal. got may be a hand-over, which is not one."""
    if got.handed is not None:
        # The caller would now see git's output after ours: nothing may have been printed.
        return "output before hand-over" if got.out and (got.err or not got.out.startswith(HANDED)) else None
    if got.code is None:
        return "timeout"
    if got.code < 0 and got.code != want.code:
        return "crash %d" % -got.code
    if want.code == 128 and got.code in (0, 1) and any(x in want.err for x in GIT_LACKS + GIT_GIVES_UP) and got.out.startswith(want.out):
        # DESIGN.md, "Differences": git stopped at an object the repository lacks or at a line that is too much for the library of Perl, and
        # the program never needed it. 1 is what --exit-code has it say about its hits.
        difference.lacking += 1
        return None
    if stopped_halfway(got) and want.code == 128 and any(x in want.err for x in GIT_LACKS) and got.out.startswith(want.out):
        # The same, but later on the object was needed: git has said less by then, and the program stops with an error as well.
        difference.lacking += 1
        return None
    if b"blood trap: " in got.err:
        return "trap"
    if want.code is not None and want.code < 0 and got.code in (want.code, 128 - want.code) and got.out.startswith(want.out):
        difference.lacking += 1    # git died and what it had not written yet is lost. We had written it.
        return None
    if got.out != want.out:
        # DESIGN.md, "Differences": both streams are one file or terminal. What git dies of stands in front of what it had not written yet,
        # and when it has to take over halfway on a terminal its complaints come at the end.
        if not want.err and not got.err and want.code == got.code and (want.code == 128 or got.halfway) and sorted(got.out) == sorted(want.out):
            difference.lacking += 1
            return None
        return "stdout"
    # A git that dies of a signal while it runs for the program is reported the way shells do.
    if got.code != want.code and not (want.code < 0 and got.code == 128 - want.code):
        return "exit"
    if want.err and not got.err and all(b".gitattributes:" in x or b".gitattributes': " in x for x in want.err.splitlines()):
        # DESIGN.md, "Differences": only files that could matter to the answer are read, so only those are complained about.
        difference.lacking += 1
        return None
    if got.err != want.err and (compare_stderr or want.code):
        return "stderr"
    return None


def stopped_halfway(got):
    """The program had printed something, had to leave the rest to git, and git began in another way."""
    return got.code == 128 and got.err == b"pickaxe: stopped halfway: the repository changed during the search\n"


difference.lacking = 0
GIT_GIVES_UP = (b"pcre2_jit_match failed with error code -4",)
GIT_LACKS = (b"unable to read tree", b"unable to read ", b"Could not read ", b"Failed to traverse parents", b"Failed to read notes tree")


def first_difference(a, b):
    n = len(os.path.commonprefix([a, b]))
    start = a.rfind(b"\n", 0, n) + 1
    return "at byte %d: git %r, program %r" % (n, a[start:n + 60], b[start:n + 60])


def check(asker, query, index, no_git=True, want=None):
    """(kind of difference or None, git's result, the program's result)."""
    o = asker.o
    if asker.repo.program_first:
        got = asker.program(query, index, no_git)
        want = asker.git(query)
    else:
        want = want or asker.git(query)
        if want.code is None:
            return None, want, None
        got = asker.program(query, index, no_git)
    if want.code is None:
        return None, want, got
    kind = difference(want, got, o.stderr)
    if kind:
        again = asker.git(query, fresh=True)
        if again.code is None:
            return None, want, got
        if not again.same(want):   # a clock ticked between the two runs, or git changed the repository
            got = asker.program(query, index, no_git)
            want = asker.git(query, fresh=True)
            kind = difference(want, got, o.stderr)
        if kind == "stdout" and (disagrees_with_itself(asker, query, want) or reads_past_names(want, got)):
            check.undecided += 1
            kind = None
    return kind, want, got


check.undecided = 0


def disagrees_with_itself(asker, query, want):
    """Of a message in UTF-16 git prints memory that it never set. The C library can fill that with something else, on which
    no answer may depend."""
    env = asker.env
    try:
        for other in LAYOUTS:
            asker.env = {**env, **other}
            if not asker.git(query, fresh=True).same(want):
                return True
    finally:
        asker.env = env
    return False


def reads_past_names(want, got):
    """Until 2.55 a table that has less than three columns for a name showed what is in memory behind the end of the name. That is
    whatever git wrote there before, so for the same commit it depends on the commits in front."""
    past = rb"(?m)^ \.\.\.[^|]{0,40}?\| "
    return want.code == got.code and b"\n ... | " in want.out + got.out and re.sub(past, b"", want.out) == re.sub(past, b"", got.out)


def same_family(a, b):
    return a is not None and b is not None and a.split()[0] == b.split()[0]


def shrink(asker, query, index, kind, budget=250):
    """Leaves out arguments, shortens texts and narrows the history while the difference stays of the same kind."""
    left = [budget]
    stop = time.time() + 40

    env = dict(query.env)

    def still(args, cwd=query.cwd):
        if left[0] <= 0 or time.time() > stop:
            return False
        left[0] -= 1
        if index:
            asker.put_back()
        return same_family(check(asker, gen_query.Query(args, cwd, query.flag_c, query.say_log, env), index)[0], kind)

    args = list(query.args)

    def drop_all():
        nonlocal args
        size = max(1, len(args) // 2)
        while size:
            i = 0
            while i < len(args):
                fewer = args[:i] + args[i + size:]
                if still(fewer):
                    args = fewer
                else:
                    i += 1
            size //= 2

    drop_all()
    if query.cwd and still(args, b""):
        query = gen_query.Query(args, b"", query.flag_c, query.say_log, env)
    # The smallest history: one commit alone, else everything up to the oldest commit that shows it.
    for more in ([b"-1"], []):
        found = None
        for c in asker.repo.commits[:80]:
            if any(re.fullmatch(rb"[0-9a-f]{40,}", a) for a in args):
                break
            at = args.index(b"--") if b"--" in args else len(args)
            if still(args[:at] + more + [c] + args[at:]):
                found = args[:at] + more + [c] + args[at:]
                break
        if found:
            args = found
            drop_all()
            break
    # Shorter texts
    for i in range(len(args)):
        m = re.match(rb"(-[SG]|--[a-z-]+=)(.+)", args[i], re.S)
        if not m:
            continue
        head, text = m.group(1), m.group(2)
        size = max(1, len(text) // 2)
        while size:
            j = 0
            while j < len(text):
                fewer = text[:j] + text[j + size:]
                if fewer and still(args[:i] + [head + fewer] + args[i + 1:]):
                    text = fewer
                    args[i] = head + text
                else:
                    j += size
            size //= 2
    # Without the last setting, and the ones before it, or any other variable
    items = [(env["GIT_CONFIG_KEY_%d" % i], env["GIT_CONFIG_VALUE_%d" % i]) for i in range(int(env.get("GIT_CONFIG_COUNT", 0)))]
    others = {k: v for k, v in env.items() if not k.startswith("GIT_CONFIG_")}
    for one in list(items) + list(others):
        before = env
        fewer = [x for x in items if x is not one]
        rest = {k: v for k, v in others.items() if k != one}
        env = {**rest, **prints.config_variables(fewer)}
        if still(args):
            items, others = fewer, rest
        else:
            env = before
    for name in [n for n in asker.settings if n not in asker.o.set]:
        value = asker.settings.pop(name)
        if not still(args):
            asker.settings[name] = value
    return gen_query.Query(args, query.cwd, query.flag_c, query.say_log, env)


def save_failure(o, asker, query, original, index, no_git, kind, want, got, label):
    """Everything needed to look at it later. Returns the report."""
    d = os.path.join(o.save, label)
    n = 1
    while os.path.exists(d):
        n += 1
        d = os.path.join(o.save, "%s-%d" % (label, n))
    os.makedirs(d)
    if asker.repo.root:
        root = os.path.join(d, "root")
        known = index and asker.before is not None
        shutil.copytree(asker.repo.root, root, symlinks=True, ignore=shutil.ignore_patterns("cache") if known or not index else None)
        if known:
            put_files(os.path.join(root, "cache"), {root + p[len(asker.repo.root):]: c for p, c in asker.before.items()})
    asker.repo.save(os.path.join(d, "facts.json"))
    for name, r in (("git", want), ("program", got)):
        for part, data in (("out", r.out), ("err", r.err)):
            with open(os.path.join(d, "%s.%s" % (name, part)), "wb") as f:
                f.write(data)
    with open(os.path.join(d, "query.json"), "w") as f:
        json.dump({"args": [a.decode("latin-1") for a in query.args], "cwd": query.cwd.decode("latin-1"), "flag_c": query.flag_c,
                   "say_log": query.say_log, "env": query.env, "index": index, "no_git": no_git, "kind": kind,
                   "settings": asker.settings, "place": asker.repo.root, "as_found": str(original), "timeout": o.timeout,
                   "code": [want.code, got.code], "features": asker.repo.features}, f, indent=1)
    line = asker.shell(query, index, no_git)
    with open(os.path.join(d, "repro.sh"), "w") as f:
        # The repository and its index go back to the place where the difference was found: an index belongs to a path.
        place = asker.repo.root and shlex.quote(asker.repo.root)
        restore = "rm -rf %s && mkdir -p %s && cp -a \"$(dirname \"$0\")/root\" %s || exit 2\n" % (place, shlex.quote(os.path.dirname(asker.repo.root)), place) if place else ""
        after = "said=$?\nrm -rf %s && rmdir --ignore-fail-on-non-empty %s\nexit $said\n" % (place, shlex.quote(os.path.dirname(asker.repo.root))) if place else ""
        f.write("#!/bin/bash\n" + restore + line + "\n" + after)
    detail = ""
    if kind == "stdout":
        detail = first_difference(want.out, got.out)
    elif kind in ("exit", "stderr", "trap") or kind.startswith(("crash", "timeout")):
        detail = "exit %s and %s; stderr %r and %r" % (want.code, got.code, want.err[-200:], got.err[-200:])
    return "DIFFERENCE %s [%s] %s\n  %s\n  %s\n  again: bash %s/repro.sh   or: compare.py replay --program P %s" % (
        label, kind, ", ".join(asker.repo.features), line, detail, d, d)


class Tally(collections.Counter):
    """Counts, plus the hand-over reasons under ("handed", reason)."""


def ask_all(o, asker, rng, tally, reports, label, deadline):
    maker = gen_query.Maker(rng, asker.repo, o.few_hits, o.prints)
    maker.named = 0.95 if o.names else maker.named
    maker.version, maker.ordered = orders.version_of(o.git), 0.9 if o.orders else maker.ordered
    dice = random.Random("settings " + label)
    settings = Settings(dice, o.set, large=not asker.repo.root)
    answered = 0
    for q in range(o.queries):
        if q >= 8 and not answered and asker.repo.root:   # the whole repository is of a kind that goes to git
            tally["cut short"] += 1
            return
        if deadline and time.time() > deadline:
            return
        query = pairs.question(maker) if o.pairs else reflogs.question(maker) if o.reflogs and asker.repo.logs else maker.query()
        if asker.repo.program_first or o.handover and rng.randrange(o.handover) == 0:
            runs = [(False, True), (True, False)]
        elif o.index == "both":
            runs = [(False, True), (True, True)]
        else:
            runs = [({"on": True, "off": False}.get(o.index, rng.random() < 0.5), True)]
        if o.index == "off":
            runs = [(False, n) for n in {n for _, n in runs}]
        want = None
        t = time.time()
        for index, no_git in runs:
            asker.settings = settings.next()
            if index:
                asker.remember()
            kind, want, got = check(asker, query, index, no_git, want)
            if want.code is None:
                tally["git too slow"] += 1
                break
            tally["compared"] += 1
            tally["lacking"] += difference.lacking
            tally["undecided"] += check.undecided
            difference.lacking = check.undecided = 0
            if want.code:
                tally["git failed"] += 1
            elif want.out:
                tally["with output"] += 1
            if got.handed is not None:
                tally["handed"] += 1
                tally["handed", got.handed] += 1
                if runs[1:] == [(True, True)] and not index and not kind and dice.random() < 0.75:
                    break   # with an index it would be handed over just the same: ask that only now and then
            elif no_git:
                tally["native"] += 1
                tally["in colour"] += b"\x1b[" in want.out
                tally["with a git"] += got.gits > 0
                answered += 1
            if kind:
                tally["different"] += 1
                tally["different", kind] += 1
                small, w, g = query, want, got
                if o.shrink and no_git and not asker.repo.program_first:
                    small = shrink(asker, query, index, kind)
                    if index:
                        asker.put_back()
                    k2, w, g = check(asker, small, index, no_git)
                    if not k2:   # does not happen every time
                        small, w, g, kind = query, want, got, kind + " (not every time)"
                reports.append(save_failure(o, asker, small, query, index, no_git, kind, w, g, "%s-%d" % (label, q)))
                break
        tally["seconds asking"] += time.time() - t


def fuzz_seed(o, seed, deadline):
    tally, reports = Tally(), []
    root = os.path.join(o.scratch, "s%d" % seed)
    try:
        t = time.time()
        repo = gen_repo.make(seed, root, o.git, commits=o.commits, variant=o.variant, prints=o.prints, logs=o.reflogs)
        tally["seconds building"] += time.time() - t
        tally["repositories"] += 1
        ask_all(o, Asker(o, repo), random.Random("q%d" % seed), tally, reports, "seed%d" % seed, deadline)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return tally, reports


def real_facts(o, seed):
    """Texts, paths, refs and dates drawn from an existing repository."""
    rng = random.Random("real%d" % seed)
    env = base_env(o.git)

    def g(*args):
        return subprocess.run([o.git, "-C", o.repo, *args], env=env, stdin=subprocess.DEVNULL, capture_output=True).stdout
    r = gen_repo.Repo()
    r.cwd, r.window = o.repo, o.window
    r.commits = o.real_commits
    # A stretch around a few commits, so that texts, paths and ranges have to do with each other.
    for c in rng.sample(r.commits, min(6, len(r.commits))):
        out = g("show", "--format=%an <%ae>%x00%s%x00%ct%x00", "-p", "--no-ext-diff", "--no-textconv", "-m", "--first-parent", "--no-renames", "-U2", c.decode())[:300000]
        parts = out.split(b"\0", 3)
        if len(parts) < 4:
            continue
        r.focus.append(c)
        r.people.append(parts[0])
        r.subjects.append(parts[1])
        r.dates.append(int(parts[2]) if parts[2].isdigit() else 0)
        body = [x[1:] for x in parts[3].split(b"\n") if x[:1] in b"+- " and len(x) > 1 and (x[:1] != b" " or rng.random() < 0.2) and not x.startswith((b"+++", b"---"))]
        for x in rng.sample(body, min(12, len(body))):
            r.lines.append(x[:120])
            r.words += [w for w in re.findall(rb"\w+", x)[:12] if len(w) > 1]
        names = [x for x in g("ls-tree", "-r", "-z", "--name-only", c.decode()).split(b"\0") if x]
        changed = [x for x in g("diff-tree", "-r", "-z", "--root", "--no-commit-id", "--name-only", c.decode()).split(b"\0") if x]
        r.paths += changed[:10] + rng.sample(names, min(6, len(names)))
        r.present += [x for x in changed if os.path.exists(os.path.join(os.fsencode(o.repo), x))]
        r.renamed += [x for x in g("diff-tree", "-r", "-z", "-M", "--diff-filter=R", "--no-commit-id", "--name-only", c.decode()).split(b"\0") if x][:5]
    r.words = r.words or [b"the"]
    r.dirs = sorted({p.rpartition(b"/")[0] for p in r.paths} - {b""})
    for line in rng.sample(o.real_refs, min(60, len(o.real_refs))):
        for prefix, to in ((b"refs/heads/", r.branches), (b"refs/tags/", r.tags), (b"refs/remotes/", r.remotes)):
            if line.startswith(prefix):
                to.append(line[len(prefix):])
                break
        else:
            r.refs.append(line)
    if g("rev-parse", "--is-bare-repository").strip() == b"false":
        r.subdirs = [d for d in sorted({p.split(b"/")[0] for p in r.paths if b"/" in p}) if os.path.isdir(os.path.join(os.fsencode(o.repo), d))]
    r.env = {"TZ": rng.choice(gen_repo.TIMEZONES), "LC_ALL": rng.choice(["C", "C.UTF-8", "en_US.UTF-8", "de_DE.ISO-8859-1"])}
    r.features = ["real", os.path.basename(o.repo)]
    return r


def real_seed(o, seed, deadline):
    tally, reports = Tally(), []
    repo = real_facts(o, seed)
    tally["repositories"] += 1
    asker = Asker(o, repo)
    asker.cache = os.path.join(o.scratch, "cache")   # shared by all workers: that is how it will be used
    if o.git_cache:
        asker.git_cache = (o.git_cache, o.real_state)
    ask_all(o, asker, random.Random("q%d" % seed), tally, reports, "real-%s-%d" % (os.path.basename(o.repo), seed), deadline)
    return tally, reports


def worker(o, number, todo, done, deadline):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    if o.mode not in ("real", "history") and sys.platform != "darwin":   # macOS has no such limit; elsewhere a git or a program that eats all memory must not take the machine with it
        resource.setrlimit(resource.RLIMIT_AS, (4 << 30, resource.getrlimit(resource.RLIMIT_AS)[1]))
    job = {"fuzz": fuzz_seed, "real": real_seed}.get(o.mode) or o.job
    while True:
        seed = todo.get()
        if seed is None or deadline and time.time() > deadline:
            break
        try:
            done.put((seed,) + job(o, seed, deadline))
        except Exception:
            import traceback
            done.put((seed, Tally({"harness errors": 1}), ["HARNESS ERROR seed %d\n%s" % (seed, traceback.format_exc())]))
    done.put(None)


def run_seeds(o):
    """Spreads the seeds over the workers and prints differences as they come. Returns the totals."""
    a, _, b = o.seeds.partition(":")
    first, last = (int(a), int(b)) if b else (0, int(a))
    deadline = time.time() + o.time if o.time else None
    todo, done = multiprocessing.Queue(o.jobs * 2), multiprocessing.Queue()
    crew = [multiprocessing.Process(target=worker, args=(o, i, todo, done, deadline), daemon=True) for i in range(o.jobs)]
    for p in crew:
        p.start()
    total, start, busy, seeds = Tally(), time.time(), len(crew), iter(range(first, last))
    stopping, failures, shown = False, 0, time.time()
    pending = next(seeds, None)
    ends = 0
    try:
        while busy:
            while ends < o.jobs:   # keep the queue filled, then one end mark per worker
                item = None if pending is None or stopping or deadline and time.time() > deadline else pending
                try:
                    todo.put_nowait(item)
                except queue.Full:
                    break
                if item is None:
                    ends += 1
                else:
                    pending = next(seeds, None)
            try:
                got = done.get(timeout=0.2)
            except queue.Empty:
                if all(not p.is_alive() for p in crew):
                    break
                continue
            if got is None:
                busy -= 1
                continue
            _, tally, reports = got
            total.update(tally)
            for r in reports:
                print(r, flush=True)
                failures += 1
            if failures >= o.keep_going and not stopping:
                print("stopping after %d differences" % failures, flush=True)
                stopping = True
            if time.time() - shown > 15:
                shown = time.time()
                print("... %d repositories, %d comparisons, %d differences, %.0f/s" % (
                    total["repositories"], total["compared"], total["different"], total["compared"] / (shown - start)), flush=True)
    except KeyboardInterrupt:
        print("interrupted")
    total["wall"] = time.time() - start
    for p in crew:
        p.join(5)
        if p.is_alive():
            p.terminate()
    return total


def summary(o, t):
    n = t["compared"] or 1
    print("%s: %d repositories, %d comparisons in %.1f s (%.0f per second, %d workers)" % (
        o.mode, t["repositories"], t["compared"], t["wall"], t["compared"] / max(t["wall"], 0.001), o.jobs))
    print("  answered by the program itself %d (%.1f%%), handed to git %d (%.1f%%)" % (t["native"], 100 * t["native"] / n, t["handed"], 100 * t["handed"] / n))
    if t["in colour"]:
        print("  of those that it answered, in colour: %d" % t["in colour"])
    if t["with a git"]:
        print("  and with a git for some of the commits: %d" % t["with a git"])
    if t["cut short"]:
        print("  repositories left after 8 questions, all of them handed over: %d" % t["cut short"])
    print("  git printed something in %d, failed in %d, was too slow in %d" % (t["with output"], t["git failed"], t["git too slow"]))
    if t["lacking"]:
        print("  known differences, see DESIGN.md (objects or attributes that git reads and the answer does not need): %d" % t["lacking"])
    if t["undecided"]:
        print("  git printed memory that it never set: %d" % t["undecided"])
    reasons = sorted(((c, k[1]) for k, c in t.items() if isinstance(k, tuple) and k[0] == "handed"), reverse=True)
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


def replay(o):
    d = os.path.abspath(o.failure)
    with open(os.path.join(d, "query.json")) as f:
        q = json.load(f)
    root, place = os.path.join(d, "root"), q.get("place")
    if place:
        if os.path.exists(place):
            sys.exit("%s is in the way" % place)
        shutil.copytree(root, place, symlinks=True)
    try:
        return replay_at(o, q, gen_repo.Repo.load(os.path.join(d, "facts.json"), place))
    finally:
        if place:
            shutil.rmtree(place, ignore_errors=True)
            try:
                os.rmdir(os.path.dirname(place))
            except OSError:
                pass


def replay_at(o, q, repo):
    query = gen_query.Query([a.encode("latin-1") for a in q["args"]], q["cwd"].encode("latin-1"), q["flag_c"], q["say_log"], q.get("env"))
    asker = Asker(o, repo)
    asker.settings = {**q.get("settings", {}), **o.set}
    print(asker.shell(query, q["index"], q["no_git"]))
    kind, want, got = check(asker, query, q["index"], q["no_git"])
    print("exit: git %s, program %s; %s" % (want.code, got.code, "DIFFERENT: " + kind if kind else "handed to git: " + got.handed if got.handed is not None else "equal"))
    if kind == "stdout":
        print(first_difference(want.out, got.out))
    elif kind:
        print("git stderr %r\nprogram stderr %r" % (want.err[-500:], got.err[-500:]))
    return 1 if kind else 0


def options(doc=__doc__, modes=("fuzz", "real", "replay")):
    p = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("mode", choices=modes)
    p.add_argument("failure", nargs="?")
    p.add_argument("--program", required=True, help="command line of the program, split like a shell would")
    p.add_argument("--git", default="git")
    p.add_argument("--seeds", default="0:1000000000")
    p.add_argument("--time", type=float, default=0)
    p.add_argument("--queries", type=int, default=25)
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--index", choices=("off", "on", "both", "mix"), default="both")
    p.add_argument("--handover", type=int, default=25)
    p.add_argument("--variant")
    p.add_argument("--commits", type=int)
    p.add_argument("--set", action="append", default=[], metavar="NAME=VALUE")
    p.add_argument("--few-hits", action="store_true")
    p.add_argument("--prints", action="store_true", help="most questions print patches, --stat and the like, in all their forms")
    p.add_argument("--names", action="store_true", help="nearly every question has a name with a date or a message in it, --no-walk, --reflog, --max-parents or the like")
    p.add_argument("--orders", action="store_true", help="nearly every question has --topo-order, --graph, --parents, --full-history or the like")
    p.add_argument("--reflogs", action="store_true", help="questions with -g about repositories with reflogs")
    p.add_argument("--pairs", action="store_true", help="any two options meet as often as any other two, see pairs.py")
    p.add_argument("--other", help="index_attack: another build of the program, whose index takes the place of this one's and the other way round")
    p.add_argument("--repo")
    p.add_argument("--window", type=int, default=20)
    p.add_argument("--git-cache")
    p.add_argument("--save", default="fuzz-failures")
    p.add_argument("--keep-going", type=int, default=20)
    p.add_argument("--reasons", type=int, default=25)
    p.add_argument("--timeout", type=float, help="seconds for git; the program gets twice that (default 30, real: 8)")
    p.add_argument("--no-shrink", dest="shrink", action="store_false")
    p.add_argument("--no-stderr", dest="stderr", action="store_false")
    o = p.parse_args()
    o.git = find_git(o.git)
    for name in ("program", "other"):
        words = shlex.split(getattr(o, name) or "")
        if words:
            words[0] = os.path.abspath(words[0]) if os.path.exists(words[0]) else shutil.which(words[0]) or sys.exit("no such program: " + words[0])
        setattr(o, name, words)
    o.save = os.path.abspath(o.save)
    o.set = dict(x.partition("=")[::2] for x in o.set)
    if set(o.set) - set(SETTINGS):
        sys.exit("--set knows " + ", ".join(SETTINGS))
    o.timeout = o.timeout or (8 if o.mode == "real" else TIMEOUT)
    if o.seeds == "0:1000000000" and not o.time:
        o.time = 60
    return o


def prepare_real(o):
    o.repo = os.path.abspath(o.repo or sys.exit("real needs --repo"))
    env = base_env(o.git)

    def g(*args):
        return subprocess.run([o.git, "-C", o.repo, *args], env=env, stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout
    refs = g("for-each-ref", "--format=%(objectname) %(refname)")
    o.real_refs = [x.split(b" ", 1)[1] for x in refs.splitlines()]
    o.real_commits = g("rev-list", "--all", "HEAD").split()
    o.real_state = hashlib.sha256(refs + g("rev-parse", "HEAD") + g("version") + os.fsencode(o.repo)).hexdigest()
    if o.git_cache:
        os.makedirs(o.git_cache, exist_ok=True)
        o.git_cache = os.path.abspath(o.git_cache)


def main():
    o = options()
    o.scratch = new_scratch()
    try:
        if o.mode == "replay":
            return replay(o)
        if o.mode == "real":
            prepare_real(o)
        return summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
