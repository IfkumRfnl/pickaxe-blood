#!/usr/bin/env python3
"""Random git repositories from a seed.

Objects, packs and refs are written directly, without starting git, so that a repository costs milliseconds and
can hold what git itself would refuse to write. git is started only for the files that have one writer:
commit-graph, multi-pack-index, bitmaps, cruft packs, reftables.

Run by hand: gen_repo.py SEED DIR [--git GIT]
"""
import hashlib
import json
import os
import random
import struct
import sys
import zlib

from common import base_env, find_git, pick, side_job

FILE, EXEC, LINK, SUBMODULE = 0o100644, 0o100755, 0o120000, 0o160000

WORDS = [b"foo", b"bar", b"foobar", b"foo_bar", b"Foo", b"FOO", b"baz", b"int", b"return", b"x", b"y", b"aa", b"aaa",
         b"aaaa", b"abab", b"ababab", b"foo(bar)", b"a.b", b"a->b", b"i++", b"[a]", b"$x", b"TODO", b"0", b"42",
         b"main", b"if", b"else", b"{", b"}", b";", b"\\n", b"\"str\"", b"'c'", b"/*", b"*/", b"//", b"--", b"+", b"-"]
ODD_WORDS = [b"M\xc3\xbcller", b"M\xc3\x9cLLER", b"M\xfcller", b"na\xefve", b"\xe6\x97\xa5\xe6\x9c\xac",
             b"\xff\xfe", b"\xc3", b"stra\xc3\x9fe", b"\xf0\x9f\x98\x80", b"\x1b[31m", b"\x01", b"\x0c", b"I\xcc\x87", b"K"]
SUBMODULE_WORDS = [b"Subproject", b"Subproject commit "]
DIRS = [b"", b"", b"", b"src/", b"src/", b"src/util/", b"lib/", b"docs/", b"a b/", b"deep/er/est/", b"SRC/", b"t/"]
STEMS = [b"main", b"util", b"readme", b"README", b"Makefile", b"data", b"notes", b"index", b"foo", b"x"]
SUFFIXES = [b".c", b".c", b".h", b".py", b".txt", b".md", b"", b".bin", b".C"]
ODD_PATHS = [b"with space.txt", b"quo\"te.c", b"it's.c", b"tab\there.c", b"caf\xc3\xa9.txt", b"lat\xe9in.txt", b"-dash.c",
             b"--", b"*.c", b"[ab].c", b"wh?t.txt", b"back\\slash", b"new\nline.txt", b":colon", b"!bang", b"HEAD",
             b"a", b"a.b", b"a0", b"a-", b"a/x.c", b"sub", b"src.c", b"src-x", b"{a => b}", b"src/{x", b"\xf0\x9f\x98\x80.md"]
PEOPLE = [b"A U Thor <author@example.com>", b"C O Mitter <committer@example.com>", b"J\xc3\xbcrgen M\xc3\xbcller <jm@example.org>",
          b"Bob <bob@example.com>", b"bob <BOB@example.com>"]
ODD_PEOPLE = [b"J\xfcrgen <jm@example.org>", b" <nobody@example.com>", b"No Mail <>", b"<>", b"Dot. (x) <a b@c>",
              b"  Padded   Name  <pad@example.com>", b"\"Quoted, Name\" <q@example.com>", b"Two < angle <two@example.com>",
              b"<only@example.com>", b"Very Long Name " * 8 + b"<long@example.com>", b"X <x@example.com> <y@example.com>"]
ZONES = [b"+0000", b"+0100", b"-0800", b"+0545", b"-0330", b"+1400", b"-1200"]
ODD_ZONES = [b"-0000", b"+9999", b"-9959", b"+2400", b"+0060", b"+12", b"0100", b"+01000"]
TIMEZONES = ["UTC", "UTC", "America/New_York", "Asia/Kathmandu", "Australia/Lord_Howe", "EST5EDT", "nonsense"]

CONFIG = [  # settings that change what `git log` prints; the program has to honour them or hand over
    "diff.renames=false", "diff.renames=copies", "diff.renames=true", "diff.renameLimit=2", "diff.algorithm=histogram",
    "diff.algorithm=patience", "diff.algorithm=minimal", "diff.context=1", "diff.interHunkContext=3", "diff.noprefix=true",
    "diff.mnemonicPrefix=true", "diff.orderFile=.order", "diff.indentHeuristic=false", "diff.statGraphWidth=5",
    "diff.ignoreSubmodules=all", "diff.submodule=log", "diff.wsErrorHighlight=all", "diff.suppressBlankEmpty=true",
    "diff.relative=true", "diff.external=/bin/true", "diff.dstPrefix=q/", "diff.colorMoved=zebra",
    "log.date=iso", "log.date=format:%Y", "log.follow=true", "log.abbrevCommit=true", "log.decorate=full", "log.decorate=short",
    "log.showRoot=false", "log.mailmap=false", "log.diffMerges=first-parent", "log.excludeDecoration=refs/tags/*",
    "log.initialDecorationSet=all", "log.showSignature=true", "format.pretty=oneline", "format.pretty=fuller",
    "format.pretty=mine", "core.quotepath=false", "core.abbrev=5", "core.abbrev=no", "core.abbrev=40", "core.bigFileThreshold=200",
    "core.commitGraph=false", "core.ignoreCase=true", "core.precomposeUnicode=true", "core.warnAmbiguousRefs=false",
    "core.logAllRefUpdates=true", "core.useReplaceRefs=false", "color.ui=always", "color.diff=always",
    "i18n.logOutputEncoding=ISO-8859-1", "i18n.logOutputEncoding=UTF-8", "i18n.commitEncoding=ISO-8859-1",
    "notes.displayRef=refs/notes/*", "core.notesRef=refs/notes/other", "grep.patternType=perl", "grep.patternType=fixed",
    "grep.patternType=extended", "grep.extendedRegexp=true", "transfer.hideRefs=refs/snapshots", "alias.log=status", "diff.nonsense=maybe",
]
BROKEN_CONFIG = ["diff.renames=nonsense", "log.date=nonsense", "core.abbrev=1", "diff.context=-1"]   # git refuses to start
ATTRIBUTES = [b"* -diff", b"*.c -diff", b"*.txt binary", b"*.bin diff", b"* diff", b"*.c diff=cpp", b"*.py diff=python",
              b"*.md diff=tc", b"* diff=tc", b"src/** -diff", b"*.c diff=fn", b"*.c text eol=crlf", b"*.txt working-tree-encoding=UTF-16",
              b"*.c diff=bin", b"[attr]mine -diff\n*.txt mine", b"/src/ -diff", b"*.txt whitespace=tab-in-indent", b"\"quo\\\"te.c\" -diff"]
ATTRIBUTE_DRIVERS = """[diff "tc"]
\ttextconv = tr a-z A-Z <
[diff "fn"]
\txfuncname = "^(int .*)$"
[diff "bin"]
\tbinary = true
"""


class Store:
    """Objects by id, and the ways to put them on disk."""

    def __init__(self, algo):
        self.algo = algo
        self.new = hashlib.sha1 if algo == "sha1" else hashlib.sha256
        self.raw = 20 if algo == "sha1" else 32
        self.objects = {}

    def put(self, kind, data):
        oid = self.new(b"%s %d\0" % (kind, len(data)) + data).hexdigest()
        if oid not in self.objects:
            self.objects[oid] = (kind, data)
        return oid

    def tree(self, files):
        """The tree of {path: (mode, oid)}."""
        here = {}
        for path, entry in files.items():
            name, slash, rest = path.partition(b"/")
            if slash:
                here.setdefault(name, {})[rest] = entry
            else:
                here[name] = entry
        rows = []
        for name, entry in here.items():
            if isinstance(entry, dict):
                rows.append((name + b"/", b"40000 " + name + b"\0" + bytes.fromhex(self.tree(entry))))
            else:
                rows.append((name, b"%o " % entry[0] + name + b"\0" + bytes.fromhex(entry[1])))
        rows.sort(key=lambda r: r[0])
        return self.put(b"tree", b"".join(r[1] for r in rows))

    def write_loose(self, objdir, oids, level=1):
        for oid in oids:
            kind, data = self.objects[oid]
            d = os.path.join(objdir, oid[:2])
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, oid[2:])
            if not os.path.exists(path):
                with open(path, "wb") as f:
                    f.write(zlib.compress(b"%s %d\0" % (kind, len(data)) + data, level))

    def write_pack(self, objdir, oids, rng, delta="none", idx_version=2, promisor=False, level=1):
        """A pack and its index. delta: none, ofs (bases first), ref (in any order), mix; chains get as deep as the
        history of similar objects."""
        if not oids:
            return None
        kinds = {b"commit": 1, b"tree": 2, b"blob": 3, b"tag": 4}
        limit = pick(rng, [(3, 50), (1, 4), (1, 4000)])
        plan, last, depth = [], {}, {}
        for oid in oids:
            kind, data = self.objects[oid]
            base = None
            recent = last.setdefault(kind, [])
            if delta != "none" and recent and data:
                base = min(recent[-6:], key=lambda o: abs(len(self.objects[o][1]) - len(data)))
                if depth[base] >= limit or not self.objects[base][1] or rng.random() < 0.05:
                    base = None
            depth[oid] = depth[base] + 1 if base else 0
            recent.append(oid)
            plan.append((oid, base))
        if delta in ("ref", "mix"):
            rng.shuffle(plan)
        body = bytearray(b"PACK" + struct.pack(">II", 2, len(plan)))
        at, rows = {}, []
        for oid, base in plan:
            kind, data = self.objects[oid]
            start = len(body)
            at[oid] = start
            code, prefix = kinds[kind], b""
            if base:
                data = make_delta(self.objects[base][1], data)
                if base in at and delta != "ref":
                    code, prefix = 6, offset_varint(start - at[base])
                else:
                    code, prefix = 7, bytes.fromhex(base)
            size = len(data)
            c = code << 4 | size & 15
            size >>= 4
            while size:
                body.append(c | 128)
                c = size & 127
                size >>= 7
            body.append(c)
            body += prefix + zlib.compress(data, level)
            rows.append((bytes.fromhex(oid), start, zlib.crc32(memoryview(body)[start:])))
        trailer = self.new(body).digest()
        body += trailer
        rows.sort()
        counts = [0] * 256
        for r in rows:
            counts[r[0][0]] += 1
        fan, total = [], 0
        for c in counts:
            total += c
            fan.append(total)
        fan = struct.pack(">256I", *fan)
        if idx_version == 1:
            idx = fan + b"".join(struct.pack(">I", r[1]) + r[0] for r in rows)
        else:
            idx = (b"\xfftOc" + struct.pack(">I", 2) + fan + b"".join(r[0] for r in rows)
                   + b"".join(struct.pack(">I", r[2]) for r in rows) + b"".join(struct.pack(">I", r[1]) for r in rows))
        idx += trailer
        idx += self.new(idx).digest()
        name = os.path.join(objdir, "pack", "pack-" + trailer.hex())
        os.makedirs(os.path.dirname(name), exist_ok=True)
        if promisor:
            open(name + ".promisor", "w").close()
        with open(name + ".pack", "wb") as f:
            f.write(body)
        with open(name + ".idx", "wb") as f:
            f.write(idx)
        return name


def offset_varint(n):
    out = [n & 127]
    n >>= 7
    while n:
        n -= 1
        out.append(128 | n & 127)
        n >>= 7
    return bytes(reversed(out))


def make_delta(base, target):
    """Copy the common head and tail, insert the rest."""
    def varint(n):
        out = bytearray()
        while n > 127:
            out.append(n & 127 | 128)
            n >>= 7
        out.append(n)
        return out

    def copy(offset, size):
        out = bytearray()
        while size:
            n = min(size, 0x10000)
            op, tail = 0x80, bytearray()
            for i in range(4):
                b = offset >> 8 * i & 255
                if b:
                    op |= 1 << i
                    tail.append(b)
            if n != 0x10000:
                for i in range(2):
                    b = n >> 8 * i & 255
                    if b:
                        op |= 16 << i
                        tail.append(b)
            out.append(op)
            out += tail
            offset += n
            size -= n
        return out

    most = min(len(base), len(target))
    head = len(os.path.commonprefix([base[:most], target[:most]]))
    tail = 0
    while tail < most - head and base[-1 - tail] == target[-1 - tail]:
        tail += 1
    out = varint(len(base)) + varint(len(target)) + copy(0, head)
    middle = target[head:len(target) - tail]
    for i in range(0, len(middle), 127):
        part = middle[i:i + 127]
        out.append(len(part))
        out += part
    return bytes(out + copy(len(base) - tail, tail))


class Repo:
    """What the query generator needs to know about a repository. Everything is bytes."""

    def __init__(self):
        self.words, self.lines, self.paths, self.dirs = [], [], [], []
        self.branches, self.tags, self.remotes, self.refs = [], [], [], []
        self.commits, self.others, self.people, self.subjects, self.dates = [], [], [], [], []
        self.renamed = []
        self.present = []          # paths of the working tree
        self.cwd = "repo"          # below root, where commands run
        self.subdirs = []          # below cwd, existing directories to run from
        self.env = {}
        self.features = []
        self.program_first = False
        self.root = None
        self.window = 0            # real mode: keep ranges about this short
        self.focus = []            # real mode: the commits that texts and paths were taken from

    def save(self, path):
        def enc(v):
            if isinstance(v, bytes):
                return {"b": v.decode("latin-1")}
            if isinstance(v, list):
                return [enc(x) for x in v]
            return v
        with open(path, "w") as f:
            json.dump({k: enc(v) for k, v in self.__dict__.items() if k != "root"}, f)

    @classmethod
    def load(cls, path, root):
        def dec(v):
            if isinstance(v, dict) and set(v) == {"b"}:
                return v["b"].encode("latin-1")
            if isinstance(v, list):
                return [dec(x) for x in v]
            return v
        r = cls()
        with open(path) as f:
            r.__dict__.update({k: dec(v) for k, v in json.load(f).items()})
        r.root = root
        return r


class Builder:
    def __init__(self, seed, commits=None, plain=False, variant=None):
        """plain: only what every git accepts, one pack or loose (for tests of the harness itself)."""
        rng = self.rng = random.Random(seed)
        self.odd = 0 if plain else pick(rng, [(5, 0.0), (4, 0.05), (1, 0.3)])
        self.plain = plain
        self.variant = variant
        algo = "sha256" if not plain and rng.random() < 0.06 else "sha1"
        self.store = Store(algo)
        self.facts = Repo()
        self.count = commits or pick(rng, [(4, rng.randint(1, 15)), (8, rng.randint(15, 50)), (2, rng.randint(50, 150)), (0.3, 400)])
        self.shape = pick(rng, [(4, "linear"), (5, "branchy"), (3, "bushy"), (2, "crisscross"), (1, "ladder")])
        self.words = rng.sample(WORDS, rng.randint(4, 14))
        if rng.random() < 0.4 or self.odd:
            self.words += rng.sample(ODD_WORDS, 2)
        self.crlf = rng.random() < 0.1
        self.big = rng.random() < 0.12   # files beyond the 8000 bytes git looks at for NUL
        self.nodes = []                  # (oid, files, date)
        self.children = set()
        self.clock = pick(rng, [(6, 1112911993), (2, 1700000000), (1, 1000), (0.5, 4000000000), (0.3 if self.odd else 0, 1 << 34)])
        self.clock_mode = pick(rng, [(5, "forward"), (3, "equal"), (1, "backward"), (2, "jitter"), (1 if self.odd else 0, "wild")])
        self.used_paths, self.people = {}, {}
        self.encoded = {}

    # -- text ---------------------------------------------------------------------------------------------------

    def line(self):
        rng = self.rng
        n = pick(rng, [(1, 0), (4, 1), (4, 2), (3, 3), (2, 6)])
        s = pick(rng, [(6, b" "), (1, b""), (1, b"\t"), (1, b", ")]).join(rng.choice(self.words) for _ in range(n))
        if rng.random() < 0.15:
            s = rng.choice([b"  ", b"\t", b" "]) + s
        if rng.random() < 0.01:
            s = s * rng.randint(50, 1500)
        return s

    def text(self):
        rng = self.rng
        r = rng.random()
        if r < 0.05:
            return b""
        eol = b"\r\n" if self.crlf and rng.random() < 0.6 else b"\n"
        lines = [self.line() for _ in range(pick(rng, [(5, rng.randint(1, 6)), (5, rng.randint(6, 30)), (1, rng.randint(30, 90))]))]
        data = eol.join(lines)
        if self.big and rng.random() < 0.3:
            data = (data + eol) * (rng.choice([8000, 9000, 40000]) // (len(data) + 1) + 1)
            data = data[:rng.choice([7999, 8000, 8001, 9000, len(data)])]
        if rng.random() < 0.88:
            data += eol
        return self.maybe_binary(data)

    def maybe_binary(self, data):
        rng = self.rng
        if rng.random() < 0.05:
            at = pick(rng, [(3, 0), (3, rng.randint(0, len(data))), (2, 7999), (2, 8000), (1, 8001), (2, len(data))])
            if at >= 7999 and len(data) < at:
                data += b"pad foo\n" * ((at - len(data)) // 8 + 1)
            data = data[:at] + b"\0" + data[at:]
        return data

    def edit(self, data):
        """A small change, often one that leaves every count as it was."""
        rng = self.rng
        for _ in range(pick(rng, [(6, 1), (3, 2), (1, 5)])):
            lines = data.split(b"\n")
            i = rng.randrange(len(lines))
            kind = pick(rng, [(4, "insert"), (3, "delete"), (3, "word"), (3, "swap"), (2, "replace"), (1, "dup"), (1, "eof"),
                              (0.5, "crlf"), (0.4, "binary"), (1, "move"), (0.3, "reverse"), (0.2, "empty")])
            if kind == "insert":
                lines.insert(i, self.line())
            elif kind == "delete":
                del lines[i]
            elif kind == "word":
                words = lines[i].split(b" ")
                words[rng.randrange(len(words))] = rng.choice(self.words)
                lines[i] = b" ".join(words)
            elif kind == "swap":
                j = rng.randrange(len(lines))
                lines[i], lines[j] = lines[j], lines[i]
            elif kind == "replace":
                lines[i] = self.line()
            elif kind == "dup":
                lines.insert(i, lines[i])
            elif kind == "move":
                lines.insert(rng.randrange(len(lines)), lines.pop(i))
            elif kind == "reverse":
                lines.reverse()
            data = b"\n".join(lines)
            if kind == "eof":
                data = data[:-1] if data.endswith(b"\n") else data + b"\n"
            elif kind == "crlf":
                data = data.replace(b"\r\n", b"\n") if b"\r" in data else data.replace(b"\n", b"\r\n")
            elif kind == "binary":
                data = data.replace(b"\0", b"") if b"\0" in data else data + b"\0foo\n"
            elif kind == "empty":
                data = b""
        return data

    # -- trees --------------------------------------------------------------------------------------------------

    def new_path(self):
        rng = self.rng
        if rng.random() < 0.06 + self.odd:
            p = rng.choice([b"", b"", b"src/"]) + rng.choice(ODD_PATHS)
        else:
            p = rng.choice(DIRS) + rng.choice(STEMS) + rng.choice(SUFFIXES)
        return p

    def put_path(self, files, path, entry):
        """A path can not be a file and a directory at once."""
        for p in [p for p in files if p.startswith(path + b"/") or path.startswith(p + b"/")]:
            del files[p]
        files[path] = entry
        self.used_paths[path] = None

    def new_entry(self):
        rng = self.rng
        kind = pick(rng, [(40, FILE), (3, EXEC), (2, LINK), (1.2, SUBMODULE)])
        if kind == LINK:
            return (LINK, rng.choice([b"foo", b"src/main.c", b"../x", b"foo bar", b"aa\n"]))
        if kind == SUBMODULE:
            return (SUBMODULE, hashlib.new(self.store.algo, b"%d" % rng.randrange(6)).hexdigest().encode())
        return (kind, self.text())

    def change(self, files, allow_none=True):
        """One commit's worth of changes to files, in place."""
        rng = self.rng
        for _ in range(pick(rng, [(0.4 if allow_none else 0, 0), (8, 1), (4, 2), (2, 4), (0.5, 10)])):
            names = list(files)
            kind = pick(rng, [(3, "add"), (10, "edit"), (1.5, "delete"), (1.5, "rename"), (1.5, "rename_edit"), (0.8, "swap"),
                              (0.8, "copy"), (0.6, "copy_edit"), (0.5, "mode"), (0.5, "type"), (0.4, "rename_dir"),
                              (0.3, "many"), (0.3, "file_dir"), (0.15, "delete_dir"), (0.05, "delete_all")])
            if not names or kind == "add":
                self.put_path(files, self.new_path(), self.new_entry())
                continue
            path = rng.choice(names)
            mode, data = files[path]
            if kind == "edit":
                if mode in (FILE, EXEC):
                    files[path] = (mode, self.edit(data))
                elif mode == LINK:
                    files[path] = (LINK, rng.choice(self.words))
                else:
                    files[path] = (SUBMODULE, hashlib.new(self.store.algo, b"%d" % rng.randrange(6)).hexdigest().encode())
            elif kind == "delete":
                del files[path]
            elif kind in ("rename", "rename_edit"):
                del files[path]
                new = self.new_path()
                if kind == "rename_edit" and mode in (FILE, EXEC):
                    for _ in range(rng.randint(1, 4)):
                        data = self.edit(data)
                self.put_path(files, new, (mode, data))
                self.facts.renamed.append(new)
            elif kind == "swap":
                other = rng.choice(names)
                files[path], files[other] = files[other], files[path]
            elif kind in ("copy", "copy_edit"):
                if kind == "copy_edit" and mode in (FILE, EXEC):
                    data = self.edit(data)
                new = self.new_path()
                self.put_path(files, new, (mode, data))
                self.facts.renamed.append(new)
                if path in files and mode in (FILE, EXEC) and rng.random() < 0.4:   # -C sees sources that changed too
                    files[path] = (mode, self.edit(files[path][1]))
            elif kind == "mode":
                if mode in (FILE, EXEC):
                    files[path] = (FILE + EXEC - mode, data)
            elif kind == "type":
                if mode in (FILE, EXEC):
                    files[path] = pick(rng, [(3, (LINK, data[:60].replace(b"\0", b"") or b"foo")), (1, (SUBMODULE, b"1" * self.store.raw * 2))])
                else:
                    files[path] = (FILE, data if mode == LINK else self.text())
            elif kind == "rename_dir":
                d = path.rpartition(b"/")[0]
                if d:
                    to = rng.choice([b"lib", b"moved", b"src/util", b"x/y"])
                    for p in [p for p in names if p.startswith(d + b"/")]:
                        entry = files.pop(p, None)
                        if entry:
                            self.put_path(files, to + p[len(d):], entry)
                            self.facts.renamed.append(to + p[len(d):])
            elif kind == "many":   # many files that resemble each other move at once: the rename matrix decides
                base = self.text()
                if any(p.startswith(b"m1/") for p in names):
                    for i, p in enumerate([p for p in names if p.startswith(b"m1/")]):
                        e = files.pop(p)
                        if rng.random() < 0.9:
                            self.put_path(files, b"m2/" + (p[3:] if rng.random() < 0.5 else b"%d.c" % (i + 20)),
                                          (e[0], self.edit(e[1]) if e[0] in (FILE, EXEC) else e[1]))
                else:
                    for i in range(rng.randint(3, 14)):
                        self.put_path(files, b"m1/%d.c" % i, (FILE, self.edit(base) if rng.random() < 0.7 else base))
            elif kind == "file_dir":
                self.put_path(files, path + b"/" + rng.choice(STEMS), (FILE, self.text()))
            elif kind == "delete_dir":
                d = path.split(b"/")[0]
                for p in [p for p in names if p.startswith(d + b"/")]:
                    del files[p]
            elif kind == "delete_all":
                files.clear()

    # -- commits ------------------------------------------------------------------------------------------------

    def tick(self):
        rng = self.rng
        if self.clock_mode == "forward":
            self.clock += rng.choice([1, 60, 3600, 86400, 1000000])
        elif self.clock_mode == "equal":
            self.clock += rng.choice([0, 0, 0, 1])
        elif self.clock_mode == "backward":
            self.clock = max(0, self.clock - rng.choice([0, 1, 60, 86400]))
        elif self.clock_mode == "jitter":
            self.clock = max(0, self.clock + rng.randint(-5000, 6000))
        else:
            self.clock = rng.choice([0, 1, 99999999, 100000000, 1112911993, 2147483647, 2147483648, 4294967295, 4294967296,
                                     17179869183, 17179869184, 253402300800, 9223372036854775807, 18446744073709551615])
        return self.clock

    def person(self):
        rng = self.rng
        who = rng.choice(ODD_PEOPLE if rng.random() < self.odd else PEOPLE)
        self.people[who] = None
        return who

    def message(self):
        rng = self.rng
        subject = b" ".join(rng.choice(self.words) for _ in range(rng.randint(1, 5)))
        if rng.random() < 0.7:
            subject = rng.choice([b"Fix ", b"Add ", b"WIP: ", b"Merge ", b"remove "]) + subject
        if rng.random() < 0.3:
            body = b"\n".join(self.line() for _ in range(rng.randint(1, 5)))
            subject += rng.choice([b"\n\n", b"\n\n", b"\n\n", b"\n", b"\n\n\n"]) + body
            if rng.random() < 0.4:
                subject += b"\n\nSigned-off-by: A U Thor <author@example.com>\nReviewed-by: Bob <bob@example.com>"
        if rng.random() < self.odd:
            subject = rng.choice([b"", b"\n\n" + subject, b"  " + subject + b"  \t", subject.replace(b"\n", b"\r\n"),
                                  subject + b"\0hidden", b"\n", subject + b"\n\n\n\n", b"x" * 300, subject + b"\n \n\t\nfoo",
                                  b"-----BEGIN PGP SIGNATURE-----\nfoo\n-----END PGP SIGNATURE-----", b"\tfoo\tbar\n\n\ta\tb"])
        if rng.random() < 0.93 or not self.odd:
            subject += b"\n"
        return subject

    def commit(self, parents, files):
        rng = self.rng
        s = self.store
        entries = {}
        for path, (mode, data) in files.items():
            entries[path] = (mode, data.decode() if mode == SUBMODULE else s.put(b"blob", data))
        head = b"tree " + s.tree(entries).encode() + b"\n"
        ids = [self.nodes[p][0] for p in parents]
        if ids and rng.random() < self.odd * 0.1:
            ids.append(ids[0])   # the same parent twice
        for oid in ids:
            head += b"parent " + oid.encode() + b"\n"
        when = self.tick()
        author_when = when if rng.random() < 0.7 else max(0, when + rng.choice([-100000, -1, 5, 86400]))
        odd = rng.random() < self.odd
        zones = ODD_ZONES if odd else ZONES
        head += b"author %s %d %s\n" % (self.person(), author_when, rng.choice(zones))
        head += b"committer %s %d %s\n" % (self.person(), when, rng.choice(zones))
        if self.odd and rng.random() < self.odd * 0.15:   # broken headers
            head = rng.choice([head.replace(b"committer ", b"committer", 1), head[:head.rfind(b">") + 1] + b"\n",
                               head[:head.rfind(b"committer")], head[:-7] + b"\n", head.replace(b"> ", b">  ", 1)])
        message = self.message()
        if rng.random() < (0.04 if self.odd else 0.01):
            name, codec = rng.choice([(b"ISO-8859-1", "latin-1"), (b"iso8859-15", "iso8859-15"), (b"SHIFT-JIS", "shift-jis"),
                                      (b"UTF-8", "utf-8"), (b"nonsense", "latin-1"), (b"UTF-16", "utf-16")])
            message = message.decode("utf-8", "replace").replace("\ufffd", "?").encode(codec, "replace")
            head += b"encoding " + name + b"\n"
        if rng.random() < 0.02 + self.odd / 5:
            head += rng.choice([b"gpgsig -----BEGIN PGP SIGNATURE-----\n \n foo bar\n -----END PGP SIGNATURE-----\n",
                                b"mergetag object " + b"0" * 40 + b"\n type commit\n tag x\n", b"x-custom foo\n more\n", b"change-id abc\n"])
        oid = s.put(b"commit", head + b"\n" + message)
        self.nodes.append((oid, files, when))
        self.children.update(parents)
        if self.odd and rng.random() < 0.05 or rng.random() < 0.3:
            self.facts.subjects.append(message.split(b"\n")[0][:60])
        return len(self.nodes) - 1

    def merge_files(self, parents):
        """What a merge commit holds: usually a union, sometimes one side, sometimes more than either side had."""
        rng = self.rng
        sides = [self.nodes[p][1] for p in parents]
        kind = pick(rng, [(5, "union"), (2, "ours"), (1, "theirs"), (2, "evil"), (0.5, "mixed")])
        if kind == "ours":
            return dict(sides[0])
        if kind == "theirs":
            return dict(sides[-1])
        files = dict(sides[0])
        for side in sides[1:]:
            for path, entry in side.items():
                if path not in files or rng.random() < 0.5:
                    self.put_path(files, path, entry)
        if kind == "mixed":
            for path in [p for p in files if rng.random() < 0.3]:
                del files[path]
        if kind == "evil":
            self.change(files)
        return files

    def history(self):
        rng = self.rng
        first = {}
        for _ in range(rng.randint(1, 12)):
            self.put_path(first, self.new_path(), self.new_entry())
        if rng.random() < 0.04:
            first = {}
        tips = [self.commit([], first)]
        merge_rate = {"linear": 0, "branchy": 0.15, "bushy": 0.3, "crisscross": 0.2, "ladder": 0.5}[self.shape]
        width = {"linear": 1, "branchy": 4, "bushy": 12, "crisscross": 3, "ladder": 2}[self.shape]
        while len(self.nodes) < self.count:
            r = rng.random()
            if r < 0.01 and self.shape != "linear":
                files = {}
                self.put_path(files, self.new_path(), self.new_entry())
                tips.append(self.commit([], files))
            elif r < merge_rate and len(tips) > 1:
                if self.shape == "crisscross" and rng.random() < 0.6:
                    a, b = rng.sample(range(len(tips)), 2)
                    pa, pb = tips[a], tips[b]
                    tips[a] = self.commit([pa, pb], self.merge_files([pa, pb]))
                    tips[b] = self.commit([pb, pa], self.merge_files([pb, pa]))
                    continue
                n = pick(rng, [(12, 2), (1, 3), (0.5, 5), (0.2, 14)])
                parents = rng.sample(tips, min(n, len(tips)))
                new = self.commit(parents, self.merge_files(parents))
                keep = [t for t in tips if t not in parents or rng.random() < 0.25]
                tips = keep + [new]
            else:
                if self.shape == "linear" or rng.random() < 0.75:
                    i = rng.randrange(len(tips))
                    parent = tips[i]
                else:
                    i, parent = None, rng.randrange(max(0, len(self.nodes) - 20), len(self.nodes))
                files = dict(self.nodes[parent][1])
                self.change(files)
                new = self.commit([parent], files)
                if i is not None and (len(tips) >= width or rng.random() < 0.8):
                    tips[i] = new
                elif len(tips) < width:
                    tips.append(new)
        return tips

    def snapshots(self):
        """What tools that save the working tree leave behind: many refs, each to a commit with a whole tree."""
        rng = self.rng
        refs = {}
        for i in range(rng.randint(3, 40)):
            base = rng.randrange(len(self.nodes))
            files = dict(self.nodes[base][1])
            self.change(files)
            parents = [base] if rng.random() < 0.4 else []
            n = self.commit(parents, files)
            refs[rng.choice([b"refs/snapshots/%d", b"refs/pull/%d/head", b"refs/tool/turn/%d"]) % i] = self.nodes[n][0]
        return refs

    # -- refs ---------------------------------------------------------------------------------------------------

    def tag(self, name, target, kind):
        rng = self.rng
        tagger = b"" if rng.random() < self.odd else b"tagger %s %d %s\n" % (self.person(), self.clock, rng.choice(ZONES))
        return self.store.put(b"tag", b"object %s\ntype %s\ntag %s\n%s\n%s" % (target.encode(), kind, name, tagger, self.message()))

    def make_refs(self, tips):
        rng = self.rng
        facts = self.facts
        any_commit = lambda: self.nodes[rng.randrange(len(self.nodes))][0]
        refs = {b"refs/heads/main": self.nodes[tips[-1]][0]}
        names = [b"topic", b"feature/one", b"feature/two", b"fix", b"v1", b"foo", b"src", b"dev", b"release/1.0", b"UPPER"]
        if self.odd:
            names += [b"na\xc3\xafve", b"lat\xe9in", b"a@b", b"x{y"]
        for t in tips[:-1]:
            if rng.random() < 0.9:
                refs[b"refs/heads/" + (rng.choice(names) if rng.random() < 0.7 else b"t%d" % t)] = self.nodes[t][0]
        for _ in range(pick(rng, [(3, 0), (3, 2), (1, 8), (0.4, 60)])):
            refs[b"refs/heads/" + (rng.choice(names) if rng.random() < 0.5 else b"b%d" % rng.randrange(1000))] = any_commit()
        for i in range(pick(rng, [(3, 0), (3, 3), (1, 12)])):
            name = rng.choice([b"v%d.0", b"v%d.1-rc1", b"rel/%d", b"foo%d"]) % i
            target, kind = any_commit(), b"commit"
            r = rng.random()
            if r < 0.06:
                k = rng.choice([b"tree", b"blob"])
                target, kind = rng.choice([o for o, v in self.store.objects.items() if v[0] == k] or [target]), k
                kind = self.store.objects[target][0]
            if rng.random() < 0.5:
                target = self.tag(name, target, kind)
                if rng.random() < 0.15:
                    target = self.tag(name, target, b"tag")
            refs[b"refs/tags/" + name] = target
        if rng.random() < 0.05:
            refs[b"refs/tags/main"] = any_commit()   # makes `main` ambiguous
        if rng.random() < 0.3:
            for b in (b"main", b"topic", b"foo", b"feature/x"):
                refs[b"refs/remotes/origin/" + b] = any_commit()
        if rng.random() < 0.05:
            refs[b"refs/stash"] = any_commit()
        if rng.random() < 0.12 or self.variant == "snapshots":
            refs.update(self.snapshots())
            facts.features.append("snapshots")
        if not self.plain and rng.random() < 0.04:
            refs[rng.choice([b"refs/notes/commits", b"refs/notes/other"])] = self.notes()
            facts.features.append("notes")
        if not self.plain and rng.random() < 0.03:
            old, new = any_commit(), any_commit()
            if old != new:
                refs[b"refs/replace/" + old.encode()] = new
                facts.features.append("replace")
        # A ref can not live below another one.
        for name in list(refs):
            if any(o.startswith(name + b"/") for o in refs):
                del refs[name]
        return refs

    def notes(self):
        files = {}
        for oid, _, _ in self.rng.sample(self.nodes, min(5, len(self.nodes))):
            files[oid.encode()] = (FILE, self.store.put(b"blob", self.line() + b"\nnote foo\n"))
        when = self.clock
        return self.store.put(b"commit", b"tree %s\nauthor N <n@example.com> %d +0000\ncommitter N <n@example.com> %d +0000\n\nNotes\n"
                              % (self.store.tree(files).encode(), when, when))

    def write_refs(self, gitdir, refs, how):
        """how: loose, packed, or both with stale packed values underneath."""
        rng = self.rng
        peeled = {}
        packed, loose = {}, {}
        for name, oid in refs.items():
            where = how if how != "both" else rng.choice(["loose", "packed", "stale"])
            if where in ("packed", "stale"):
                packed[name] = oid if where == "packed" else self.nodes[0][0]
            if where in ("loose", "stale"):
                loose[name] = oid
        for name, oid in packed.items():
            seen = oid
            while self.store.objects[seen][0] == b"tag":
                seen = self.store.objects[seen][1][7:7 + self.store.raw * 2].decode()
            if seen != oid:
                peeled[name] = seen
        if packed or rng.random() < 0.1:
            full = rng.random() < 0.9
            with open(os.path.join(gitdir, "packed-refs"), "wb") as f:
                if full:
                    f.write(b"# pack-refs with: peeled fully-peeled sorted \n")
                for name in sorted(packed) if full or rng.random() < 0.5 else packed:
                    f.write(packed[name].encode() + b" " + name + b"\n")
                    if name in peeled and full:
                        f.write(b"^" + peeled[name].encode() + b"\n")
        for name, oid in loose.items():
            path = os.path.join(os.fsencode(gitdir), name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(oid.encode() + b"\n")

    # -- the repository on disk ---------------------------------------------------------------------------------

    def build(self, root, git=None):
        rng, facts, s = self.rng, self.facts, self.store
        root = os.path.abspath(root)
        os.makedirs(root, exist_ok=True)
        facts.root = root
        tips = self.history()
        refs = self.make_refs(tips)
        oids = list(s.objects)
        head_node = tips[-1]
        bare = not self.plain and rng.random() < 0.1
        top = os.path.join(root, "repo")
        gitdir = top if bare else os.path.join(top, ".git")
        for d in ("objects/info", "objects/pack", "refs/heads", "refs/tags", "info"):
            os.makedirs(os.path.join(gitdir, d), exist_ok=True)
        objdir = os.path.join(gitdir, "objects")
        extensions = []
        config = "[core]\n\tbare = %s\n" % ("true" if bare else "false")
        if s.algo == "sha256":
            extensions.append("\tobjectFormat = sha256\n")
            facts.features.append("sha256")
        if bare:
            facts.features.append("bare")

        # HEAD
        head = b"ref: refs/heads/main\n"
        if rng.random() < 0.08:
            head = self.nodes[rng.randrange(len(self.nodes))][0].encode() + b"\n"
            facts.features.append("detached")
        elif not self.plain and rng.random() < 0.01:
            head = b"ref: refs/heads/unborn\n"
            facts.features.append("unborn")
        with open(os.path.join(gitdir, "HEAD"), "wb") as f:
            f.write(head)
        self.write_refs(gitdir, refs, pick(rng, [(4, "loose"), (4, "packed"), (3, "both")]))

        # Objects
        variant = self.variant or ("pack" if self.plain else pick(rng, [
            (4, "loose"), (5, "pack"), (3, "packs"), (4, "pack+loose"), (1.2, "alternates"), (0.8, "shallow"), (0.7, "partial"),
            (0.4, "missing"), (1.5, "midx"), (0.8, "midx-bitmap"), (1, "bitmap"), (0.8, "cruft"), (3, "commit-graph"),
            (1.5, "commit-graph-split"), (0.8, "commit-graph-bloom"), (0.7, "reftable"), (1, "worktree"), (0.5, "gc"),
            (0.5, "idx-v1"), (0.3, "commit-graph-damaged"), (0.3, "grafts")]))
        facts.features.append(variant)
        delta = pick(rng, [(2, "none"), (4, "ofs"), (2, "ref"), (2, "mix")])
        facts.features.append("delta-" + delta)
        extra = {}
        if variant == "loose":
            s.write_loose(objdir, oids, rng.choice([0, 1, 6]))
        elif variant in ("packs", "midx", "midx-bitmap"):
            n = rng.randint(2, 5)
            parts = [[] for _ in range(n)]
            for o in oids:
                parts[rng.randrange(n)].append(o)
                if rng.random() < 0.05:
                    parts[rng.randrange(n)].append(o)
            for p in parts:
                s.write_pack(objdir, list(dict.fromkeys(p)), rng, delta)
        elif variant == "pack+loose":
            cut = rng.randrange(len(oids) + 1)
            s.write_pack(objdir, oids[:cut], rng, delta)
            s.write_loose(objdir, oids[max(0, cut - 3):])
        elif variant == "alternates":
            cut, cut2 = sorted((rng.randrange(len(oids) + 1), rng.randrange(len(oids) + 1)))
            for d in ("alt/objects/info", "alt2/objects/info"):
                os.makedirs(os.path.join(root, d))
            s.write_pack(os.path.join(root, "alt2/objects"), oids[:cut], rng, delta)
            s.write_loose(os.path.join(root, "alt/objects"), oids[cut:cut2])
            s.write_loose(objdir, oids[cut2:])
            up = os.path.relpath(os.path.join(root, "alt/objects"), objdir)
            with open(os.path.join(objdir, "info/alternates"), "w") as f:
                f.write("# comment\n%s\n" % up)
            with open(os.path.join(root, "alt/objects/info/alternates"), "w") as f:
                f.write("../../alt2/objects\n")
        elif variant == "partial":
            full = os.path.join(root, "origin")
            for d in ("objects/pack", "refs/heads"):
                os.makedirs(os.path.join(full, d))
            with open(os.path.join(full, "HEAD"), "w") as f:
                f.write("ref: refs/heads/main\n")
            with open(os.path.join(full, "config"), "w") as f:
                f.write("[core]\n\tbare = true\n\trepositoryformatversion = %d\n[uploadpack]\n\tallowFilter = true\n\tallowAnySHA1InWant = true\n%s"
                        % (1 if extensions else 0, "[extensions]\n" + "".join(extensions) if extensions else ""))
            self.write_refs(full, {b"refs/heads/main": refs[b"refs/heads/main"]}, "loose")
            s.write_pack(os.path.join(full, "objects"), oids, rng, delta)
            keep = [o for o in oids if s.objects[o][0] != b"blob" or rng.random() < rng.choice([0, 0.7])]
            s.write_pack(objdir, keep, rng, delta, promisor=True)
            extensions.append("\tpartialClone = origin\n")
            config += "[remote \"origin\"]\n\turl = %s\n\tpromisor = true\n\tpartialclonefilter = blob:none\n" % full
            if rng.random() < 0.8:
                facts.env["GIT_NO_LAZY_FETCH"] = "1"
            else:
                facts.program_first = True   # git's run would fetch what the program then finds in place
        elif variant == "missing":
            drop = set(rng.sample(oids, min(len(oids), rng.randint(1, 2))))
            s.write_pack(objdir, [o for o in oids if o not in drop], rng, "none")
        elif variant == "shallow":
            at_head = {b"HEAD": head.decode().strip()} if not head.startswith(b"ref") else {}
            self.write_shallow(gitdir, objdir, {**refs, **at_head}, oids, delta)
        else:
            s.write_pack(objdir, oids, rng, delta, idx_version=1 if variant == "idx-v1" else 2)
        if variant == "grafts" and len(self.nodes) > 3:
            with open(os.path.join(gitdir, "info/grafts"), "w") as f:
                a, b, c = (self.nodes[i][0] for i in sorted(rng.sample(range(len(self.nodes)), 3), reverse=True))
                f.write(rng.choice(["%s\n" % a, "%s %s\n" % (a, b), "%s %s %s\n" % (a, b, c)]))

        # Settings
        if not self.plain and rng.random() < 0.2:
            items = rng.sample(CONFIG, pick(rng, [(5, 1), (2, 2), (1, 4)]))
            if rng.random() < 0.02:
                items.append(rng.choice(BROKEN_CONFIG))
            for item in items:
                key, value = item.split("=", 1)
                section, name = key.split(".", 1)
                config += "[%s]\n\t%s = %s\n" % (section, name, value)
                facts.features.append("config " + item)
            config += "[pretty]\n\tmine = format:%h|%s\n"

        work = {}
        if not bare:
            work = {p: e for p, e in self.nodes[head_node][1].items()}
            if not self.plain and rng.random() < 0.07:
                lines = b"\n".join(rng.sample(ATTRIBUTES, rng.randint(1, 3))) + b"\n"
                config += ATTRIBUTE_DRIVERS
                where = rng.choice([b".gitattributes", b".gitattributes", b"src/.gitattributes", None])
                if where:
                    extra[where] = lines
                else:
                    with open(os.path.join(gitdir, "info/attributes"), "wb") as f:
                        f.write(lines)
                facts.features.append("attributes")
            if not self.plain and rng.random() < 0.03:
                extra[b".mailmap"] = b"Mapped Name <mapped@example.com> <author@example.com>\nRobert <bob@example.com>\n<jm2@example.org> <jm@example.org>\n"
                facts.features.append("mailmap")
            if ".order" in config:
                extra[b".order"] = b"*.h\n*.c\nsrc/*\n"
        config = "[core]\n\trepositoryformatversion = %d\n" % (1 if extensions else 0) + config
        if extensions:
            config += "[extensions]\n" + "".join(extensions)
        with open(os.path.join(gitdir, "config"), "w") as f:
            f.write(config)
        if not bare:
            self.write_worktree(top, work, extra)

        if variant == "worktree" and not bare:
            self.write_linked(root, gitdir, work)
        if rng.random() < 0.1:
            self.write_reflog(gitdir, refs)
        self.finish(top, gitdir, variant, git)

        # What there is to ask about
        facts.words = list(self.words)
        if any(e[0] == SUBMODULE for n in self.nodes for e in n[1].values()):
            facts.words += SUBMODULE_WORDS
        blobs = [v[1] for v in s.objects.values() if v[0] == b"blob" and v[1]]
        for _ in range(min(40, len(blobs))):
            b = rng.choice(blobs)
            at = rng.randrange(len(b))
            facts.lines.append(b[at:at + 80])
        facts.paths = list(self.used_paths)
        facts.present = list(work) if not bare else []
        facts.dirs = sorted({p.rpartition(b"/")[0] for p in facts.paths} - {b""})
        for name in refs:
            for prefix, to in ((b"refs/heads/", facts.branches), (b"refs/tags/", facts.tags), (b"refs/remotes/", facts.remotes)):
                if name.startswith(prefix):
                    to.append(name[len(prefix):])
                    break
            else:
                facts.refs.append(name)
        facts.commits = [n[0].encode() for n in self.nodes]
        facts.others = [o.encode() for o in rng.sample(oids, min(10, len(oids))) if s.objects[o][0] != b"commit"]
        facts.people = list(self.people)
        facts.dates = sorted(n[2] for n in self.nodes)
        facts.env["TZ"] = rng.choice(TIMEZONES)
        facts.env["LC_ALL"] = rng.choice(["C", "C.UTF-8", "en_US.UTF-8"])
        if facts.cwd == "repo" and not bare:
            facts.subdirs = sorted({p.split(b"/")[0] for p in work if b"/" in p})
            facts.subdirs = [d for d in facts.subdirs if os.path.isdir(os.path.join(os.fsencode(top), d))]
        return facts

    def write_worktree(self, top, work, extra):
        base = os.fsencode(top)
        for path, (mode, data) in list(work.items()) + [(p, (FILE, d)) for p, d in extra.items()]:
            full = os.path.join(base, path)
            try:
                os.makedirs(os.path.dirname(full), exist_ok=True)
                if mode == SUBMODULE:
                    os.makedirs(full, exist_ok=True)
                elif mode == LINK:
                    os.symlink(data, full)
                else:
                    with open(full, "wb") as f:
                        f.write(data)
            except (OSError, ValueError):
                pass   # a file where a directory should be, or a link target no file system takes

    def write_linked(self, root, gitdir, work):
        """A second working tree with its own HEAD, linked by relative paths so that the whole can be moved."""
        rng = self.rng
        mine = os.path.join(gitdir, "worktrees/wt")
        os.makedirs(os.path.join(mine, "refs/bisect"))
        wt = os.path.join(root, "wt")
        self.write_worktree(wt, work, {})
        os.makedirs(wt, exist_ok=True)
        any_commit = lambda: self.nodes[rng.randrange(len(self.nodes))][0]
        for path, text in ((os.path.join(wt, ".git"), "gitdir: ../repo/.git/worktrees/wt\n"), (mine + "/commondir", "../..\n"),
                           (mine + "/gitdir", "../../../../wt/.git\n"), (mine + "/HEAD", any_commit() + "\n"),
                           (mine + "/refs/bisect/bad", any_commit() + "\n")):
            with open(path, "w") as f:
                f.write(text)
        self.facts.cwd = rng.choice(["wt", "wt", "repo"])

    def write_shallow(self, gitdir, objdir, refs, oids, delta):
        """Cuts the history below some depth. Half the time the older objects are still there."""
        rng, s = self.rng, self.store
        parents, tree_of = {}, {}
        for oid, (kind, data) in s.objects.items():
            if kind == b"commit":
                lines = data.split(b"\n\n")[0].split(b"\n")
                parents[oid] = [x[7:].decode() for x in lines if x.startswith(b"parent ")]
                tree_of[oid] = lines[0][5:].decode()
        level = []
        for oid in refs.values():
            while s.objects[oid][0] == b"tag":
                oid = s.objects[oid][1][7:7 + s.raw * 2].decode()
            if oid in parents:
                level.append(oid)
        depth, seen = rng.randint(1, 6), set()
        cut = []
        for d in range(depth):
            following = []
            for oid in level:
                if oid not in seen:
                    seen.add(oid)
                    if d == depth - 1:
                        cut += [oid] if parents[oid] else []
                    else:
                        following += parents[oid]
            level = following
        # A commit at the cut whose parents are reachable another way stays cut, as in a real shallow clone.
        gone = set(parents) - seen
        if rng.random() < 0.5:
            gone = set()
        cut += [o for o in seen if o not in cut and any(p in gone for p in parents[o])]
        if cut:
            with open(os.path.join(gitdir, "shallow"), "w") as f:
                f.write("".join(o + "\n" for o in cut))
        s.write_pack(objdir, [o for o in oids if o not in gone], rng, delta)

    def write_reflog(self, gitdir, refs):
        os.makedirs(os.path.join(gitdir, "logs/refs/heads"), exist_ok=True)
        picks = [self.nodes[self.rng.randrange(len(self.nodes))][0] for _ in range(4)] + [refs[b"refs/heads/main"]]
        old = "0" * self.store.raw * 2
        for name in ("HEAD", "refs/heads/main"):
            with open(os.path.join(gitdir, "logs", name), "w") as f:
                prev = old
                for i, oid in enumerate(picks):
                    f.write("%s %s A U Thor <author@example.com> %d +0100\tcommit: foo %d\n" % (prev, oid, 1112911993 + i, i))
                    prev = oid

    def finish(self, top, gitdir, variant, git):
        """The files only git writes. A step that fails on an odd repository leaves the repository as it was."""
        if not git or self.plain:
            return
        rng = self.rng
        env = base_env(git)

        def g(*args, stdin=b""):
            return side_job([git, *args], env, top, stdin)[0]

        half = "".join(n[0] + "\n" for n in self.nodes[:len(self.nodes) // 2 or 1]).encode()
        if variant == "midx":
            g("multi-pack-index", "write")
        elif variant == "midx-bitmap":
            g("multi-pack-index", "write", "--bitmap")
        elif variant == "bitmap":
            g("repack", "-adbq")
        elif variant == "cruft":
            g("repack", "-adq", "--cruft")
        elif variant == "gc":
            g("gc", "-q")
        elif variant == "commit-graph":
            g("commit-graph", "write", "--reachable")
        elif variant == "commit-graph-damaged":
            if g("commit-graph", "write", "--reachable"):
                path = os.path.join(gitdir, "objects/info/commit-graph")
                os.chmod(path, 0o644)
                with open(path, "r+b") as f:
                    data = f.read()
                    f.truncate(rng.randrange(len(data)))
        elif variant == "commit-graph-bloom":
            g("commit-graph", "write", "--reachable", "--changed-paths")
        elif variant == "commit-graph-split" and max(n[2] for n in self.nodes) < 1 << 34:
            # For later dates git 2.98 may never finish writing one.
            g("commit-graph", "write", "--stdin-commits", "--split=no-merge", stdin=half)
            if rng.random() < 0.7:
                g("commit-graph", "write", "--reachable", "--split=no-merge")
        elif variant == "reftable":
            if not g("refs", "migrate", "--ref-format=reftable"):
                self.facts.features.append("reftable-unavailable")
        if not self.plain and rng.random() < 0.05:
            g("read-tree", "HEAD")   # attributes are looked up in the index too
            if rng.random() < 0.5 and os.path.exists(os.path.join(top, ".gitattributes")):
                os.unlink(os.path.join(top, ".gitattributes"))


def make(seed, root, git=None, **kw):
    """Builds repository number seed below root and returns its Repo."""
    return Builder(seed, **kw).build(root, git)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    the_git = find_git(sys.argv[sys.argv.index("--git") + 1] if "--git" in sys.argv else "git")
    r = make(int(sys.argv[1]), sys.argv[2], the_git)
    r.save(os.path.join(sys.argv[2], "facts.json"))
    print(os.path.join(sys.argv[2], r.cwd), "%d commits;" % len(r.commits), ", ".join(r.features))
