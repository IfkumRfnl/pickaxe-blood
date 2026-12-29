#!/usr/bin/env python3
"""Tries to make the index lie. The same questions with no index, a new one, a reused one, after the repository
changed underneath it, with its files damaged (in every part of them) or exchanged, with nowhere to write it, with large
files gone from the repository or moved, and with many processes at once. Every answer must be git's.

  index_attack.py --program P [--other P2] [--git G] [--seeds A:B] [--time SECONDS] [--jobs N] [--queries N]

--other P2     another build of the program: the index of each is put in the place of the other's, and both are asked
"""
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import time

import gen_query
import gen_repo
from common import Settings, base_env, files_below, finish, new_scratch, put_files, run, side_job, start
from compare import Asker, Tally, difference, options, run_seeds, save_failure, stopped_halfway, summary
from graphs import NEVER


class Attack:
    def __init__(self, o, seed):
        self.o, self.seed = o, seed
        self.rng = random.Random("attack%d" % seed)
        self.tally, self.reports = Tally(), []
        self.root = os.path.join(o.scratch, "s%d" % seed)
        # Kinds of storage where git's own answer is an error, or changes as it is asked, say nothing about an index.
        variant = o.variant or self.rng.choice(["loose", "pack", "packs", "pack+loose", "midx", "commit-graph", "commit-graph-split", "bitmap",
                                                "commit-graph-bloom", "commit-graph-split-bloom", "alternates", "worktree", "shallow", "reftable"])
        self.variant = variant
        shapes = [s for s, chance in (("long", 0.5), ("saves", 0.3), ("converts", 0.15)) if self.rng.random() < chance]
        self.builder = gen_repo.Builder(seed, commits=o.commits or self.rng.randint(5, 60), variant=variant, shapes=shapes)
        self.settings = Settings(random.Random("settings%d" % seed), o.set)
        self.repo = self.builder.build(self.root, o.git)
        self.asker = Asker(o, self.repo)
        self.cache = self.asker.cache
        self.kind = list(self.repo.features)
        self.queries, self.answers = [], {}
        self.done = []

    # -- asking -------------------------------------------------------------------------------------------------

    def choose(self):
        """Questions that git answers, most of them with some output, and at most one that the program hands over: those say
        little about an index. Where all are handed over, few repositories are enough."""
        maker, handed = gen_query.Maker(self.rng, self.repo, self.o.few_hits, self.o.prints), 0
        for _ in range(200):
            q = maker.query()
            r = self.asker.git(q)
            if r.code == 0 and (r.out or self.rng.random() < 0.15):
                if self.asker.program(q, False).handed is not None:
                    handed += 1
                    if handed == 12 and not self.queries[1:] and self.rng.random() < 0.8:
                        self.tally["cut short"] += 1
                        return False
                    if 1 < handed < 20:
                        continue
                self.queries.append(q)
                if len(self.queries) >= self.o.queries:
                    break
        return bool(self.queries)

    def truth(self):
        self.answers = {id(q): self.asker.git(q) for q in self.queries}

    def judge(self, step, query, got, index=True, before=None):
        """before: what git said at an earlier state, which is right too when the change happened meanwhile."""
        want = self.answers[id(query)]
        if want.code is None:
            return True
        self.tally["compared"] += 1
        self.tally["with output"] += bool(want.out)
        self.tally["git failed"] += bool(want.code)
        if got.handed is not None:
            self.tally["handed"] += 1
            self.tally["handed", got.handed] += 1
        else:
            self.tally["native"] += 1
        kind = difference(want, got, self.o.stderr)
        if kind and before is not None and not difference(before, got, self.o.stderr):
            return True
        if kind and before is not None and stopped_halfway(got) and before.out.startswith(got.out):
            return True   # it says itself that this is not all
        if kind and difference(self.asker.git(query), got, self.o.stderr):
            want = self.asker.git(query)
            self.tally["different"] += 1
            self.tally["different", step] += 1
            self.repo.features = self.kind + ["after: " + ", ".join(self.done[-4:] + [step])]
            text = save_failure(self.o, self.asker, query, query, index, True, kind, want, got, "attack%d-%s" % (self.seed, re.sub("[^A-Za-z0-9]+", "-", step)))
            self.reports.append(text + "\n  the whole attack again: index_attack.py --program ... --seeds %d:%d --queries %d" % (self.seed, self.seed + 1, self.o.queries))
            return False
        return True

    def ask(self, step, index=True, cache=None, some=None, **kw):
        good = True
        for q in self.queries if some is None else self.rng.sample(self.queries, min(some, len(self.queries))):
            other = None
            if kw:   # git needs to write too for some answers (--remerge-diff, textconv): failing as git then does is right as well
                argv, cwd = self.asker.command([self.o.git], q)
                other = run(argv, {**self.asker.env, **q.env}, cwd, self.o.timeout, **kw)
            self.asker.settings = self.settings.next()
            self.asker.before = None
            if index and not cache and not kw:
                self.asker.remember()
            got = self.asker.program(q, index, cache=cache, **kw)
            if other and other.code == got.code == 128 and stopped_halfway(got) and self.answers[id(q)].out.startswith(got.out):
                self.tally["compared"] += 1   # git cannot convert a file here either; the hits before that one were out already
                self.tally["native"] += 1
                continue
            good = self.judge(step, q, got, index, other) and good
        self.done.append(step)
        if not good:   # start clean, so that one bug is not reported at every later step
            shutil.rmtree(self.cache, ignore_errors=True)
        return good

    # -- the index's files --------------------------------------------------------------------------------------

    def files(self, d=None):
        out = []
        for base, _, names in os.walk(d or self.cache):
            out += [os.path.join(base, n) for n in names]
        return sorted(out)

    def points(self, data):
        """Places in a file, so that each of its parts is hit at its start, at its end and within. Whatever the format is, the
        parts are where numbers near the start say they are; even steps make up for what that misses."""
        size, best = len(data), []
        for shift in range(8):
            found = {struct.unpack_from("<Q", data, at)[0] for at in range(shift, min(size, 2048) - 7, 8)}
            found = [v for v in found if 0 < v < size]
            best = max(best, found, key=len)
        edges = sorted({0, size, *best, *range(0, size, max(1, size // 16))})
        out = set()
        for a, b in zip(edges, edges[1:]):
            out |= {a, (a + b) // 2, b - 1}
        return sorted(out)

    def every_part(self, deadline):
        """One damaged place at a time, all through a file. Several searches use the same damaged index one after the other,
        because each may read other parts of it."""
        rng = self.rng
        shutil.rmtree(self.cache, ignore_errors=True)
        self.ask("index built")
        good = files_below(self.cache)
        names = [p for p, c in good.items() if isinstance(c, bytes) and c]
        if not names:
            return self.tally.update({"nothing to damage": 1})
        path = max(names, key=lambda p: len(good[p])) if rng.random() < 0.7 else rng.choice(names)
        places = self.points(good[path])
        for at in sorted(rng.sample(places, min(200, len(places)))):
            if deadline and time.time() > deadline:
                break
            data = bytearray(good[path])
            kind = rng.choice(["flip", "flip", "flip", "zero", "ones", "one more"])
            if kind == "flip":
                data[at] ^= 1 << rng.randrange(8)
            elif kind == "one more":
                data[at] = (data[at] + 1) & 255
            else:
                n = min(rng.choice([1, 4, 8, 32]), len(data) - at)
                data[at:at + n] = (b"\0" if kind == "zero" else b"\xff") * n
            put_files(self.cache, {**good, path: bytes(data)})
            self.ask("damaged at %d of %d (%s)" % (at, len(data), kind), some=3)
        shutil.rmtree(self.cache, ignore_errors=True)

    def damage(self):
        rng = self.rng
        good = os.path.join(self.root, "good")
        older = os.path.join(self.root, "older")   # an index of an earlier state of the repository, see changes()
        foreign = os.path.join(self.root, "foreign")
        self.other_index(foreign)
        if not self.files():
            return self.tally.update({"nothing to damage": 1})
        shutil.copytree(self.cache, good)

        def restore():
            shutil.rmtree(self.cache, ignore_errors=True)
            shutil.copytree(good, self.cache)

        def rewrite(path, change):
            with open(path, "rb") as f:
                data = bytearray(f.read())
            data = change(data)
            with open(path, "wb") as f:
                f.write(data)

        def flip(data):
            for _ in range(rng.choice([1, 1, 1, 3, 20])):
                if data:
                    data[rng.randrange(len(data)) if rng.random() < 0.7 else rng.randrange(min(64, len(data)))] ^= 1 << rng.randrange(8)
            return data

        def zero(data):
            if data:
                a = rng.randrange(len(data))
                n = min(len(data) - a, rng.choice([1, 8, 512, 4096]))
                data[a:a + n] = bytes(n)
            return data

        ways = [("bit flipped", flip), ("bit flipped", flip), ("bit flipped", flip), ("zeroed", zero),
                ("truncated", lambda d: d[:rng.randrange(len(d) + 1)]), ("cut by one", lambda d: d[:-1]), ("emptied", lambda d: b""),
                ("extended", lambda d: d + bytes(rng.randrange(1, 200))), ("doubled", lambda d: d + d), ("garbage", lambda d: rng.randbytes(len(d))),
                ("shifted", lambda d: d[1:] + d[:1]), ("bytes swapped", lambda d: d[len(d) // 2:] + d[:len(d) // 2])]
        for name, change in ways:
            restore()
            for path in self.files() if rng.random() < 0.4 else [rng.choice(self.files())]:
                rewrite(path, change)
            self.ask(name, some=3)
            self.ask(name + ", again", some=1)   # what the program made of it
        for name in ("removed file", "file became a directory", "index is a link to nothing", "all in one"):
            restore()
            path = rng.choice(self.files())
            if name == "all in one":   # every file gets the content of another one
                names = self.files()
                contents = [open(p, "rb").read() for p in names]
                for p, c in zip(names, contents[1:] + contents[:1]):
                    rewrite(p, lambda d: c)
            else:
                os.unlink(path)
                if name.startswith("file became"):
                    os.mkdir(path)
                elif name.startswith("index is"):
                    os.symlink("/nonexistent/x", path)
            self.ask(name, some=2)
        for name, source in (("index of another repository", foreign), ("older index", older)):
            theirs = self.files(source)
            if not theirs:
                continue
            mine = [os.path.relpath(p, good) for p in self.files(good)]
            restore()
            for i, p in enumerate(mine):   # the same name when there is one, else file by file
                same = os.path.join(source, p)
                shutil.copyfile(same if os.path.exists(same) else theirs[i % len(theirs)], os.path.join(self.cache, p))
                if rng.random() < 0.3:
                    break   # only some of them: files of two states side by side
            self.ask(name, some=3)
        restore()
        for path in self.files():   # the content is right, the times are not
            os.utime(path, (0, 0) if rng.random() < 0.5 else (2 ** 33, 2 ** 33))
        self.ask("odd file times", some=2)
        shutil.rmtree(self.cache)
        shutil.rmtree(good)

    def other_index(self, into):
        """The index of a different repository; half the time one with the same objects but other refs."""
        root = os.path.join(self.root, "neighbour")
        if self.rng.random() < 0.5:
            shutil.copytree(os.path.join(self.root, "repo"), os.path.join(root, "repo"), symlinks=True)
            repo = gen_repo.Repo()
            repo.__dict__.update(self.repo.__dict__)
            repo.root, repo.cwd = root, "repo"
            self.git_in(os.path.join(root, "repo"), "update-ref", "--no-deref", "HEAD", self.repo.commits[0].decode())
        else:
            repo = gen_repo.make(self.seed + 10 ** 9, root, self.o.git, commits=10)
        asker = Asker(self.o, repo)
        for q in self.queries[:3]:
            asker.program(q, True, cache=into)
        shutil.rmtree(root, ignore_errors=True)

    def ask_other(self, step, some=3):
        """The same questions to the other build, on the index that is there."""
        o, mine = self.o, self.o.program
        try:
            o.program = o.other
            return self.ask(step, some=some)
        finally:
            o.program = mine

    def swapped(self):
        if not self.o.other:
            return
        rng = self.rng
        shutil.rmtree(self.cache, ignore_errors=True)
        self.ask("index built")
        mine = files_below(self.cache)
        shutil.rmtree(self.cache, ignore_errors=True)
        self.ask_other("index built by the other build", some=len(self.queries))
        theirs = files_below(self.cache)
        put_files(self.cache, theirs)
        self.ask("index of the other build")
        self.ask_other("the other build after this one")
        put_files(self.cache, mine)
        self.ask_other("the other build on this one's index")
        self.ask("this build after the other one")
        for first, second in ((mine, theirs), (theirs, mine)):   # side by side; files of the same name are the second one's
            put_files(self.cache, {**first, **second})
            self.ask("files of both builds", some=3)
            self.ask_other("the other build on files of both", some=2)
        names = [[p for p, c in x.items() if isinstance(c, bytes)] for x in (mine, theirs)]
        if all(names):   # the right names with the other one's content
            put_files(self.cache, {**mine, **{p: theirs[names[1][i % len(names[1])]] for i, p in enumerate(names[0]) if rng.random() < 0.7}})
            self.ask("content of the other build's files", some=3)
        shutil.rmtree(self.cache, ignore_errors=True)

    # -- the objects move ---------------------------------------------------------------------------------------

    def store_again(self, how, without=()):
        """Writes all objects anew, in one pack, several, or loose; the commit-graph stays."""
        s, rng = self.builder.store, self.rng
        objdir = os.path.join(self.gitdir(), "objects")
        for name in os.listdir(objdir):
            if name != "info":
                shutil.rmtree(os.path.join(objdir, name))
        os.makedirs(os.path.join(objdir, "pack"))
        oids = [x for x in s.objects if x not in without]
        if how == "loose":
            s.write_loose(objdir, oids)
        else:
            n = 1 if how == "pack" else rng.randint(2, 5)
            for i in range(n):
                s.write_pack(objdir, oids[i::n], rng, "none" if without else rng.choice(["none", "ofs", "ref", "mix"]))

    def moving_objects(self):
        rng = self.rng
        if self.variant in ("alternates", "shallow", "reftable", "midx", "bitmap"):
            return
        for _ in range(3):
            self.ask("before repacking", some=2)
            how = rng.choice(["loose", "pack", "packs", "git"])
            if how == "git":
                self.g("repack", "-adq")
            else:
                self.store_again(how)
            self.ask("repacked: " + how)
        # Large files are gone, though the index has seen them. git's answer, or its complaint, is the right one.
        s, least = self.builder.store, rng.choice([1, 50, 500, 5000])
        large = [x for x, (kind, data) in s.objects.items() if kind == b"blob" and len(data) >= least]
        if large:
            if rng.random() < 0.5:
                shutil.rmtree(self.cache, ignore_errors=True)
                self.ask("index built")
            gone = set(large if rng.random() < 0.4 else rng.sample(large, rng.randint(1, min(3, len(large)))))
            self.store_again(rng.choice(["pack", "packs", "loose"]), gone)
            self.truth()
            self.ask("%d files of %d bytes and more are gone" % (len(gone), least))
            self.ask("files are gone, no index", index=False, some=2)
            self.store_again("pack")
            self.truth()
            self.ask("the files are back")
        # Large files change their path, and the index knows them under the old one.
        b, at = self.builder, self.head()
        node = next((i for i, n in enumerate(b.nodes) if n[0] == at), None)
        if node is None or self.variant == "worktree":
            return
        moved, files, least = {}, b.nodes[node][1], rng.choice([50, 500])
        folder = rng.choice([b"moved/", b"src/moved/", b"zz/"])
        for path, entry in files.items():
            large = entry[0] == gen_repo.FILE and len(entry[1]) >= least
            moved[folder + path if large else path] = entry
        if len(moved) != len(files) or moved == files:
            return
        before = set(b.store.objects)
        there = b.commit([node], moved)
        back = b.commit([there], {p: (e[0], b.edit(e[1])) if e[0] == gen_repo.FILE and rng.random() < 0.5 else e for p, e in files.items()})
        b.store.write_pack(os.path.join(self.gitdir(), "objects"), [x for x in b.store.objects if x not in before], rng, "none")
        others = self.queries
        paths = [p for p in moved if p not in files] + [p for p in files if p not in moved]
        texts = self.repo.words + (gen_repo.MARKS if b.long else [])
        self.queries = others[:2] + [gen_query.Query([rng.choice([b"-S" + t, b"-S" + t, b"-G" + re.escape(t).replace(b"\\\n", b".*")]), b"--format=%h %s", b"--", p]) for p in rng.sample(paths, min(4, len(paths))) for t in [rng.choice(texts)]]
        for name, tip in (("large files moved", b.nodes[there][0]), ("large files moved back", b.nodes[back][0])):
            if rng.random() < 0.4:
                shutil.rmtree(self.cache, ignore_errors=True)
            self.g("update-ref", "HEAD", tip)
            self.truth()
            self.ask(name)
        self.g("update-ref", "HEAD", b.nodes[there][0])
        self.truth()
        self.ask("large files moved again")
        self.queries = others
        self.truth()

    # -- the repository changes ---------------------------------------------------------------------------------

    def git_in(self, cwd, *args, stdin=b""):
        env = base_env(self.o.git, {"GIT_AUTHOR_NAME": "A", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "C", "GIT_COMMITTER_EMAIL": "c@d",
                                    "GIT_AUTHOR_DATE": "1200000000 +0000", "GIT_COMMITTER_DATE": "1200000000 +0000"})
        return side_job([self.o.git, *args], env, cwd, stdin)[1]

    def g(self, *args, stdin=b""):
        return self.git_in(self.asker.top, *args, stdin=stdin)

    def head(self):
        return self.g("rev-parse", "HEAD").decode().strip()

    def new_objects(self, n):
        """n more commits on top of random ones, written loose or as another pack. Returns their ids."""
        b, rng = self.builder, self.rng
        before = set(b.store.objects)
        made = []
        for _ in range(n):
            p = rng.randrange(len(b.nodes))
            files = dict(b.nodes[p][1])
            b.change(files, allow_none=False)
            made.append(b.nodes[b.commit([p], files)][0])
        objdir = os.path.join(self.gitdir(), "objects")
        new = [o for o in b.store.objects if o not in before]
        if rng.random() < 0.5:
            b.store.write_loose(objdir, new)
        else:
            b.store.write_pack(objdir, new, rng, "ofs")
        return made

    def gitdir(self):
        d = os.path.join(self.root, "repo", ".git")
        return d if os.path.exists(d) else os.path.join(self.root, "repo")

    def changes(self):
        rng = self.rng
        config = os.path.join(self.gitdir(), "config")

        def new_commits():
            for oid in self.new_objects(rng.randint(1, 5)):
                self.g("update-ref", rng.choice(["HEAD", "refs/heads/main", "refs/heads/new%d" % rng.randrange(5), "refs/tags/new"]), oid)

        def moved_refs():
            for name in ("HEAD", "refs/heads/main", "refs/heads/topic"):
                self.g("update-ref", name, rng.choice(self.repo.commits).decode())

        def same_size_same_time():
            """A ref moves; the file that holds it keeps its size, its inode and its time."""
            path = os.path.join(self.gitdir(), "refs/heads/main")
            self.g("update-ref", "refs/heads/main", rng.choice(self.repo.commits).decode())
            if os.path.isfile(path):
                st = os.stat(path)
                self.truth()
                self.ask("before a quiet move")
                with open(path, "r+b") as f:
                    f.write(rng.choice(self.repo.commits))
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))

        def switched_head():
            if rng.random() < 0.5:
                self.g("symbolic-ref", "HEAD", "refs/heads/" + os.fsdecode(rng.choice(self.repo.branches)))
            else:
                self.g("update-ref", "--no-deref", "HEAD", rng.choice(self.repo.commits).decode())

        def deleted_refs():
            for name in self.g("for-each-ref", "--format=%(refname)").splitlines():
                if rng.random() < 0.4:
                    self.g("update-ref", "-d", os.fsdecode(name))

        def rewritten():
            """History replaced by a rewritten one, and the old objects really gone."""
            keep = self.head()
            tree = self.g("rev-parse", "HEAD^{tree}").decode().strip()
            new = self.g("commit-tree", tree, "-m", "rewritten foo").decode().strip()
            for name in self.g("for-each-ref", "--format=%(refname)").splitlines():
                if rng.random() < 0.6:
                    self.g("update-ref", "-d", os.fsdecode(name))
            self.g("update-ref", "HEAD", new or keep)
            shutil.rmtree(os.path.join(self.gitdir(), "logs"), ignore_errors=True)
            for name in ("shallow", "info/grafts"):
                if os.path.exists(os.path.join(self.gitdir(), name)) and rng.random() < 0.5:
                    os.unlink(os.path.join(self.gitdir(), name))
            self.g("-c", "gc.pruneExpire=now", "gc", "-q", "--prune=now")

        def repacked():
            ways = [("repack", "-adq"), ("pack-refs", "--all"), ("prune-packed",), ("multi-pack-index", "write")]
            if max(n[2] for n in self.builder.nodes) < NEVER:
                ways += [("gc", "-q"), ("commit-graph", "write", "--reachable"), ("commit-graph", "write", "--reachable", "--changed-paths")]
            self.g(*rng.choice(ways))

        def replaced():
            a, b = rng.choice(self.repo.commits).decode(), rng.choice(self.repo.commits).decode()
            if rng.random() < 0.7:
                self.g("replace", "-f", a, b)
            else:   # a blob
                blobs = [x.split()[2] for x in self.g("ls-tree", "-r", "HEAD").splitlines() if b" blob " in x]
                if blobs:
                    new = self.g("hash-object", "-w", "--stdin", stdin=b"foo\nbar replaced\n").strip()
                    self.g("replace", "-f", rng.choice(blobs).decode(), new.decode())

        def unreplaced():
            for name in self.g("replace", "-l").split():
                self.g("replace", "-d", name.decode())

        def grafted():
            os.makedirs(os.path.join(self.gitdir(), "info"), exist_ok=True)
            path = os.path.join(self.gitdir(), "info/grafts")
            if os.path.exists(path):
                os.unlink(path)
            else:
                with open(path, "w") as f:
                    f.write(rng.choice(self.repo.commits).decode() + "\n")

        def shallow():
            path = os.path.join(self.gitdir(), "shallow")
            if os.path.exists(path):
                return   # the objects below may not be there
            with open(path, "w") as f:
                f.write(rng.choice(self.repo.commits[len(self.repo.commits) // 2:]).decode() + "\n")

        def settings():
            with open(config, "a") as f:
                f.write(rng.choice(["[diff]\n\trenames = false\n", "[diff]\n\trenames = copies\n", "[log]\n\tdate = iso\n", "[core]\n\tabbrev = 12\n",
                                    "[format]\n\tpretty = oneline\n", "[core]\n\tbigFileThreshold = 50\n", "[log]\n\tshowRoot = false\n",
                                    "[diff]\n\tcontext = 0\n", "[core]\n\tuseReplaceRefs = false\n"]))

        def attributes():
            path = os.path.join(self.gitdir(), "info/attributes")
            with open(path, "w") as f:
                f.write(rng.choice(["* -diff\n", "*.c -diff\n", "* diff\n", "* binary\n", ""]))

        def another_repository():
            """A different repository appears at the same place."""
            place = os.path.join(self.root, "repo")
            shutil.rmtree(place)
            shutil.rmtree(os.path.join(self.root, "wt"), ignore_errors=True)
            other = os.path.join(self.root, "other")
            self.builder = gen_repo.Builder(self.seed + 2 * 10 ** 9, commits=15, variant="pack")
            self.repo = self.builder.build(other, self.o.git)
            os.rename(os.path.join(other, "repo"), place)
            shutil.rmtree(other)
            self.repo.root, self.kind = self.root, list(self.repo.features)
            cache = self.asker.cache
            self.asker = Asker(self.o, self.repo)
            self.asker.cache = cache
            self.queries = [q for q in self.queries if os.path.isdir(os.path.join(os.fsencode(self.asker.top), q.cwd))] + self.fresh_queries(4)

        steps = [new_commits, moved_refs, same_size_same_time, switched_head, deleted_refs, replaced, unreplaced, grafted, shallow, settings, attributes, repacked]
        rng.shuffle(steps)
        steps = [new_commits] + steps[:7] + [rewritten, new_commits, another_repository]
        for i, step in enumerate(steps):
            step()
            name = step.__name__ + ": index from before"
            self.truth()
            self.ask(name)
            self.ask(step.__name__ + ": again", some=2)
            if i == 0 and self.files():
                shutil.copytree(self.cache, os.path.join(self.root, "older"), dirs_exist_ok=True)

    def fresh_queries(self, n):
        maker, out = gen_query.Maker(self.rng, self.repo, self.o.few_hits, self.o.prints), []
        for _ in range(30):
            q = maker.query()
            if len(out) < n and self.asker.git(q).code == 0:
                out.append(q)
        return out

    # -- nowhere to write ---------------------------------------------------------------------------------------

    def no_room(self):
        rng = self.rng
        shutil.rmtree(self.cache, ignore_errors=True)
        blocker = os.path.join(self.root, "a-file")
        open(blocker, "w").close()
        self.ask("index directory below a file", cache=os.path.join(blocker, "cache"), some=2)
        self.ask("index directory is a file", cache=blocker, some=2)
        self.ask("index directory in /proc", cache="/proc/pickaxe-no", some=1)
        self.ask("index directory name too long", cache=os.path.join(self.root, "x" * 300), some=1)
        self.ask("index directory not there yet", cache=os.path.join(self.root, "n1/n2/n3"), some=1)
        self.ask("disk full", full_disk=True, some=2)
        self.ask("after disk full", some=2)
        # Read only. Permissions do not stop root, so the program runs without the capability to ignore them.
        for state in ("empty", "filled", "old"):
            if state == "empty":
                shutil.rmtree(self.cache, ignore_errors=True)
                os.makedirs(self.cache)
            elif state == "filled":
                self.ask("filling")
            else:
                for oid in self.new_objects(2):
                    self.g("update-ref", "HEAD", oid)
                self.truth()
            self.mode(self.cache, False)
            self.ask("read-only index, " + state, obey_modes=True, some=3)
            self.mode(self.cache, True)
            self.truth()

    def mode(self, d, writable):
        for base, dirs, names in os.walk(d):
            os.chmod(base, 0o755 if writable else 0o555)
            for n in names:
                os.chmod(os.path.join(base, n), 0o644 if writable else 0o444)

    # -- at once ------------------------------------------------------------------------------------------------

    def together(self, step, disturb=None, before=None):
        """Eight at a time; disturb() is called while they run."""
        batch = [self.rng.choice(self.queries) for _ in range(8)]
        started = []
        self.asker.before = None
        for q in batch:
            self.asker.settings = self.settings.next()
            env = self.asker.program_env(True, query=q)
            argv, cwd = self.asker.command(self.o.program, q, True)
            started.append(start(argv, env, cwd))
        if disturb:
            for _ in range(20):
                disturb()
                time.sleep(0.0005)
        results = [finish(p, self.o.timeout * 2) for p in started]
        if before:
            self.truth()
        for q, r in zip(batch, results):
            self.judge(step, q, r, before=before.get(id(q)) if before else None)
        self.done.append(step)

    def crowd(self):
        rng = self.rng
        self.truth()
        shutil.rmtree(self.cache, ignore_errors=True)
        self.together("8 at once, no index yet")
        self.together("8 at once, index there")
        for oid in self.new_objects(3):
            self.g("update-ref", "HEAD", oid)
        self.truth()
        self.together("8 at once, old index")
        self.together("8 at once, index removed meanwhile", lambda: shutil.rmtree(self.cache, ignore_errors=True))

        def cut():
            names = self.files()
            if names:
                try:
                    # As a new file under the old name: cutting one short that is mapped kills the reader (see DESIGN.md).
                    name = rng.choice(names)
                    with open(name, "rb") as f:
                        start = f.read(rng.randrange(200))
                    with open(name + ".cut", "wb") as f:
                        f.write(start)
                    os.replace(name + ".cut", name)
                except OSError:
                    pass
        self.together("8 at once, index cut meanwhile", cut)
        self.ask("after that", some=3)
        # One ref moves while they run. Only the state before and the one after are right, so ask what makes git read that
        # ref once: HEAD, detached, and no decoration. (With HEAD on a branch git itself can see half of the move.)
        others = self.queries
        maker = gen_query.Maker(rng, self.repo)
        self.queries = [gen_query.Query([b"-S" + maker.text(), b"--format=%H"] + rng.choice([[], [b"--all"]])) for _ in range(4)]
        self.g("update-ref", "--no-deref", "HEAD", rng.choice(self.repo.commits).decode())
        self.truth()
        before = self.answers
        made = self.new_objects(1)[0]
        shutil.rmtree(self.cache, ignore_errors=True)
        moved = []

        def move():
            if not moved:
                moved.append(self.g("update-ref", "--no-deref", "HEAD", made))
        self.together("8 at once, a ref moves meanwhile", move, before)
        self.truth()
        self.ask("after the ref moved")
        self.queries = others
        self.truth()
        self.ask("after the ref moved")

    def killed(self):
        """The program is killed while it may be writing its index."""
        for i in range(6):
            shutil.rmtree(self.cache, ignore_errors=True)
            q = self.rng.choice(self.queries)
            argv, cwd = self.asker.command(self.o.program, q, True)
            run(argv, self.asker.program_env(True, query=q), cwd, 0.002 * (i + 1))
            self.ask("after being killed", some=2)

    def go(self, deadline):
        if not self.choose():
            return
        self.tally["repositories"] += 1
        self.truth()
        self.ask("no index", index=False)
        self.ask("index built")
        self.ask("index reused")
        every_part = lambda: self.every_part(deadline)
        parts = [self.crowd, self.killed, self.no_room, self.damage, every_part, self.swapped, self.moving_objects]
        self.rng.shuffle(parts)   # the run may end at any of them
        for part in parts + [self.changes]:
            if deadline and time.time() > deadline:
                return
            part()
            self.ask("between the attacks")


def attack_seed(o, seed, deadline):
    root = os.path.join(o.scratch, "s%d" % seed)
    try:
        a = Attack(o, seed)
        a.go(deadline)
        return a.tally, a.reports
    finally:
        subprocess.run(["chmod", "-R", "u+w", root], stderr=subprocess.DEVNULL)
        shutil.rmtree(root, ignore_errors=True)


def main():
    sys.argv.insert(1, "attack")
    o = options(__doc__, ("attack",))
    if "--queries" not in sys.argv:
        o.queries = 6
    o.job = attack_seed
    o.scratch = new_scratch()
    try:
        return summary(o, run_seeds(o))
    finally:
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
