"""Compares src/rename.blood with git itself on random histories.

    python3 -I rename_fuzz.py GIT RENAME_FUZZ_BINARY WORKDIR FIRST_SEED LAST_SEED [COMMITS]

Each seed becomes a fast-import repository in which every commit turns the tree of the one before into another.
Each case has all files of the tree before and what became of them, `git log --raw -M...`, `-C...` and `-C -C...` the answer.
"""
import hashlib, os, random, re, shutil, struct, subprocess, sys

git, ours, work, first, last = sys.argv[1:6]
commits = int(sys.argv[6]) if len(sys.argv) > 6 else 250
env = {"PATH": os.environ["PATH"], "HOME": work, "GIT_CONFIG_NOSYSTEM": "1"}
WORDS = [b"%s%d" % (w, i) for w in (b"let", b"if", b"return", b"alpha", b"}", b"") for i in range(40)]


def lines(r, n):
    return [b" ".join(r.choice(WORDS) for _ in range(r.randrange(1, 7))) + b"\n" for _ in range(n)]


def content(r):
    k = r.randrange(20)
    if k == 0: return b""
    if k == 1: return bytes(r.randrange(256) for _ in range(r.randrange(300)))
    if k == 2: return b"x" * r.randrange(400)  # no newline: chunks of 64
    if k == 3: return b"".join(lines(r, r.randrange(30))).replace(b"\n", b"\r\n")
    if k == 4: return b"\0" * r.randrange(3) + b"".join(lines(r, r.randrange(20))).replace(b"\n", b"\r\n")
    if k == 5: return b"a\r\r\nb\r" * r.randrange(20)
    if k == 6: return r.choice([b"a", b"b\n", b"a\n", b"\n"])
    if k == 7:  # a NUL before or after the 8000 bytes git looks at
        body = b"".join(lines(r, 500)).replace(b"\n", b"\r\n")
        at = r.choice([10, 7998, 7999, 8000, 8001])
        return body[:at] + b"\0" + body[at:]
    return b"".join(lines(r, r.choice([1, 3, 8, 20, 60])))


def edit(r, c):
    k = r.randrange(12)
    if k == 0: return c.replace(b"\r\n", b"\n") if b"\r\n" in c else c.replace(b"\n", b"\r\n")
    if k == 1: return c + b"".join(lines(r, r.randrange(1, 5)))
    if k == 2: return c[:-1]
    if k == 3: return c[r.randrange(len(c) + 1):]
    l = c.splitlines(True)
    if k == 4: r.shuffle(l); return b"".join(l)
    keep = r.random()
    return b"".join(x if r.random() < keep else r.choice([b"", *lines(r, 1)]) for x in l)


def name(r, few):
    d = r.choice(["", "", "a/", "b/", "a/c/", "b/c/", "d.d/e/", "f%d/" % r.randrange(9)])
    base = r.choice(["Makefile", "x.c", "y.c", "main.txt", "raw.bin", "one", "o", ".gitignore"]) if r.random() < few \
        else "n%d%s" % (r.randrange(400), r.choice(["", ".c", ".txt", ".bin"]))
    return d + base


def fits(tree, path):
    parts = path.split("/")
    if any("/".join(parts[:i]) in tree for i in range(1, len(parts))): return False
    return not any(p.startswith(path + "/") for p in tree)


def step(r, tree):
    """The next tree. Modes are octal strings; a gitlink's content is its id."""
    new = dict(tree)
    few = r.choice([0.1, 0.5, 0.9])
    want = r.choice([1, 3, 6, 6, 12, 12, 30])
    kinds = r.random()
    if r.random() < 0.02:
        want = r.choice([101, 120, 205, 205, 205, 206, 230])  # many equal files; 205 turns git's chains around
        same = content(r)
        new = {}
        for i in range(want): new["m%d/%s" % (i % 7, name(r, 0.3))] = (r.choice(["100644"] * 9 + ["100755"]), same)
        while len(new) < want: new["q%d" % r.randrange(10 ** 6)] = ("100644", same)
        return new
    if len(tree) > 100 and r.random() < 0.6:  # and then some of those come back under other names
        new = {}
        for path in r.sample(sorted(tree), r.randrange(1, 60)): new["z%d/" % r.randrange(5) + name(r, 0.7)] = tree[path]
        return new
    for path in list(new):
        x = r.random()
        if len(new) > want and x < 0.5 or x < 0.1: del new[path]
        elif x < 0.6:
            mode, c = new.pop(path)
            for _ in range(1 if r.random() < 0.8 else 3):
                to = name(r, few) if r.random() < 0.6 else r.choice(["a/", "b/", ""]) + path.split("/")[-1]
                m = mode if r.random() < 0.95 or mode == "160000" else r.choice(["100644", "100755", "120000"])
                if fits(new, to):
                    new[to] = (m, c if mode == "160000" or r.random() < kinds else edit(r, c))
        elif x < 0.65 and new[path][0] != "160000": new[path] = (new[path][0], edit(r, new[path][1]))
        elif x < 0.67 and new[path][0] != "160000": new[path] = (r.choice(["100644", "100755", "120000"]), new[path][1])
    pool = [c for m, c in tree.values() if m != "160000"]
    while len(new) < want:
        to = name(r, few)
        if not fits(new, to): continue
        if r.random() < 0.04: new[to] = ("160000", b"%040x" % r.randrange(1, 4))
        else:
            c = r.choice(pool) if pool and r.random() < 0.4 else content(r)
            if r.random() < 0.4: c = edit(r, c)
            if b"\0" not in c and c and r.random() < 0.05: new[to] = ("120000", c)
            else: new[to] = (r.choice(["100644"] * 5 + ["100755"]), c)
    return new


def run(repo, *args, stdin=None):
    global warned
    done = subprocess.run([git, "-C", repo, *args], input=stdin, env=env, check=True, capture_output=True)
    limits = re.findall(rb"to at least (\d+)", done.stderr)
    warned = int(limits[0]) if limits else 0
    return done.stdout


def raw(repo, *args):
    """Per commit, the entries of `git log --raw`."""
    text = run(repo, "log", "--reverse", "--root", "--raw", "--no-abbrev", "-z", "--format=%x01%H", *args, "main")
    out = []
    fields = iter(text.split(b"\0"))
    for f in fields:
        f = f.lstrip(b"\n")
        if f.startswith(b"\1"): out.append([])
        elif f:
            m1, m2, o1, o2, status = f[1:].split(b" ")
            p = [next(fields)]
            if status[:1] in b"RC": p.append(next(fields))
            out[-1].append((m1, m2, o1, o2, status.decode(), p))
    return out


def attribute(path):
    return 2 if path.endswith(b".bin") else 1 if path.endswith(b".txt") else 0


def one(seed):
    r = random.Random(seed)
    repo = os.path.join(work, "r%d" % seed)
    shutil.rmtree(repo, ignore_errors=True)
    subprocess.run([git, "init", "-q", "--bare", "-b", "main", repo], env=env, check=True)
    os.makedirs(repo + "/info", exist_ok=True)
    with open(repo + "/info/attributes", "w") as f: f.write("*.bin -diff\n*.txt diff\n")
    stream, tree, trees = [], {}, [{}]
    for n in range(commits):
        tree = step(r, tree)
        trees.append(tree)
        stream.append(b"commit refs/heads/main\ncommitter a <a> %d +0000\ndata 0\ndeleteall\n" % (1000000 + n))
        for path, (mode, c) in tree.items():
            if mode == "160000": stream.append(b"M 160000 %s %s\n" % (c, path.encode()))
            else: stream.append(b"M %s inline %s\ndata %d\n%s\n" % (mode.encode(), path.encode(), len(c), c))
    run(repo, "fast-import", "--quiet", stdin=b"".join(stream))
    plain = raw(repo, "--no-renames")

    oids, cases = set(), []
    oid_of = lambda mode, c: c if mode == "160000" else hashlib.sha1(b"blob %d\0" % len(c) + c).hexdigest().encode()
    with open(repo + "/cases", "wb") as f:
        for before, after in zip(trees, trees[1:]):
            row = lambda files, path: (files[path][0], oid_of(*files[path]), path.encode())
            # Sorted by all of their bytes, paths are in the order of git's trees.
            sources = [row(before, p) + (0 if p not in after else 1 if after[p] != before[p] else 2,) for p in sorted(before, key=str.encode)]
            come = [row(after, p) + (0,) for p in sorted(after, key=str.encode) if p not in before]
            cases.append((sources, come))
            f.write(struct.pack("<II", len(sources), len(come)))
            for mode, oid, path, fate in sources + come:
                if mode != "160000": oids.add(oid)
                f.write(struct.pack("<IIBB", len(path), int(mode, 8), attribute(path), fate) + bytes.fromhex(oid.decode()) + path)
    batch = run(repo, "cat-file", "--batch", stdin=b"\n".join(sorted(oids)) + b"\n") if oids else b""
    at = 0
    with open(repo + "/blobs", "wb") as f:
        while at < len(batch):
            nl = batch.index(b"\n", at)
            oid, _, size = batch[at:nl].split()
            size = int(size)
            f.write(bytes.fromhex(oid.decode()) + struct.pack("<I", size) + batch[nl + 1:nl + 1 + size])
            at = nl + size + 2

    sets = bad = renames = limited = 0
    odd = lambda: (r.choice([1, 20, 35, 70, 90, 99]), r.choice([0, 1, 5, 8, 12]))
    for percent, limit, mode in ((50, 1000, 0), (50, 3, 0), (100, 1000, 0), (*odd(), 0), (50, 1000, 1), (50, 4, 1), (100, 1000, 1), (*odd(), 1), (50, 1000, 2), (50, 9, 2), (*odd(), 2)):
        want = []
        like = ["-M%d%%" % percent] if mode == 0 else ["-C%d%%" % percent] * mode
        for (sources, come), commit in zip(cases, raw(repo, *like, "-l%d" % limit)):
            number = {x[2]: i for i, x in enumerate(sources)}
            became = {e[5][-1]: e for e in commit}
            answer = []
            for x in come:
                now = became[x[2]]
                answer.append("%d %d" % (number[now[5][0]], int(now[4][1:])) if now[4][0] in "RC" else "-")
            want.append(answer)
        got = subprocess.run([ours, repo + "/blobs", repo + "/cases", str(percent * 600), str(limit), str(mode)],
                             check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode()
        got = [c.splitlines() for c in got.split(".\n")[:-1]]
        # The limit git asks for in its warning is the largest any commit needed.
        needs = [int(c[0].split()[1]) for c in got if c and c[0].startswith("limit")]
        if max(needs, default=0) != warned: sys.exit("seed %d: limit %s, git says %d" % (seed, needs, warned))
        limited += sum(1 for c in got if c and c[0].startswith("limit"))
        got = [[l for l in c if not l.startswith("limit")] for c in got]
        if len(got) != len(want): sys.exit("seed %d: %d sets instead of %d" % (seed, len(got), len(want)))
        for i, (g, w) in enumerate(zip(got, want)):
            sets += any(e[4] == "D" for e in plain[i]) and any(e[4] == "A" for e in plain[i])
            renames += sum(x != "-" for x in w)
            if g != w:
                bad += 1
                if bad < 4: print("DIFF seed %d commit %d mode %d -M%d%% -l%d\n  git  %s\n  ours %s" % (seed, i, mode, percent, limit, w, g))
    if not bad: shutil.rmtree(repo)
    return sets, bad, renames, limited


total = [0, 0, 0, 0]
for seed in range(int(first), int(last) + 1): total = [a + b for a, b in zip(total, one(seed))]
print("%d sets with files on both sides, %d differ, %d renames, %d sets over the limit" % tuple(total))
sys.exit(total[1] > 0)
