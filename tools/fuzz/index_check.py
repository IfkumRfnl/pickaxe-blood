#!/usr/bin/env python3
"""Reads an index from the disk and holds every claim in it against git.

    index_check.py CACHE_FOLDER REPO GIT

The list of changed files of each commit against its first parent, patches put together; that a commit called done has a record for each file and a
base that is done; that each version with a record is in exactly one block, and what it adds and takes away makes it out of the version it builds on;
that chains end; the flags of versions and links. Nothing here comes from the program: what the numbers mean stands in src/index.blood.
"""
import collections
import ctypes
import os
import struct
import subprocess
import sys

Z = ctypes.CDLL("libzstd.so.1"); Z.ZSTD_decompress.restype = ctypes.c_size_t
FOOT = 18 + 8 + 8 + 48 + 25 * 24 + 8; NONE = 0xFFFFFFFF; NOREC = 0xFFFFFFFE; MASK = 0x0FFFFFFF
MODES = {"100644": 1, "100755": 2, "120000": 3, "160000": 4, "100664": 1}


def u32(b): return list(struct.unpack("<%dI" % (len(b) // 4), b))


def var(d, at):
    v = s = 0
    while True:
        c = d[at]; at += 1; v |= (c & 127) << s; s += 7
        if c < 128: return v, at


def lines(t):
    x = t.split(b"\n")
    if x[-1] == b"": x.pop()
    return x


def check(cache, repo, git, env):
    """(what is wrong, (commits, those with a list, those that are done, versions, those with a record, segments, patches)), or None for the second without an index."""
    out = []; stats = None
    for dir_ in [os.path.join(cache, d) for d in os.listdir(cache)]:
        if not os.path.isfile(dir_ + "/head"): continue
        names = [x.strip() for x in open(dir_ + "/head").read().split("\n")[1:-2] if x.strip()]
        segs = []
        for n in names:
            d = open(dir_ + "/" + n, "rb").read(); f = d[-FOOT:]
            assert f.startswith(b"pickaxe-segment-6\n")
            tab = struct.unpack("<75Q", f[82:82 + 600])
            segs.append((d, [d[tab[k * 3]:tab[k * 3] + tab[k * 3 + 1]] for k in range(25)], struct.unpack("<6Q", f[34:82])))
        J = lambda k: b"".join(s[1][k] for s in segs)
        ids = J(0); commits = [ids[i:i + 20].hex() for i in range(0, len(ids), 20)]
        pat, pn, done = u32(J(5)), u32(J(6)), bytearray(J(7))
        ends, parents = u32(J(3)), u32(J(4))
        b = J(18); blobs = [b[i:i + 20].hex() for i in range(0, len(b), 20)]
        base, flags, links = u32(J(21)), bytearray(J(22)), J(20)
        pairs = u32(J(13)); pe = u32(J(15)); ptext = J(14)
        paths = [ptext[(pe[i - 1] if i else 0):pe[i]] for i in range(len(pe))]
        if not (len(pat) == len(pn) == len(done) == len(commits) and len(base) == len(flags) == len(links) == len(blobs)): out.append("lengths"); continue
        for s in segs:
            l = u32(s[1][8])
            for i in range(0, len(l), 4): pat[l[i]], pn[l[i]], done[l[i]] = l[i + 1:i + 4]
            l = u32(s[1][9])
            for i in range(0, len(l), 3): base[l[i]], flags[l[i]] = l[i + 1:i + 3]
        texts = {}
        def text(i):
            if i not in texts:
                if links[i]: texts[i] = b"Subproject commit " + blobs[i].encode() + b"\n"
                else: texts[i] = subprocess.run([git, "-C", repo, "cat-file", "blob", blobs[i]], env=env, capture_output=True, check=True).stdout
            return texts[i]
        want = [blobs[i] for i in range(len(blobs)) if base[i] != NOREC and not links[i]]
        r = subprocess.run([git, "-C", repo, "cat-file", "--batch"], input="\n".join(want).encode(), env=env, capture_output=True).stdout
        at = 0; num = {}
        for i, x in enumerate(blobs): num.setdefault(x, i)
        for x in want:
            e = r.index(b"\n", at); head = r[at:e].split()
            if head[1] == b"missing": out.append("no blob " + x); at = e + 1; continue
            n = int(head[2]); texts[num[x]] = r[e + 1:e + 1 + n]; at = e + 2 + n
        seen = collections.Counter(); parts = 0
        for s in segs:
            rows = s[1][10]
            for i in range(0, len(rows), 52):
                fr, ln, raw, tl, su, ch, co, cn, bl, fi, la = struct.unpack("<QIIIQIIIIII", rows[i:i + 52]); parts += 1
                if ln == 0: seen[bl] += 1; continue
                buf = ctypes.create_string_buffer(max(raw, 1)); n = Z.ZSTD_decompress(buf, ctypes.c_size_t(raw), s[0][fr:fr + ln], ctypes.c_size_t(ln))
                if n != raw: out.append("block does not unpack"); continue
                d = buf.raw[:raw]; at = tl; start = 0; before = 0
                while at < raw:
                    v, at = var(d, at); before += -(v >> 1) if v & 1 else v >> 1
                    g, at = var(d, at); c, at = var(d, at); fl = d[at]; at += 1
                    seen[before] += 1
                    if not fi <= before <= la: out.append("blob outside of first..last")
                    gone, come = lines(d[start:start + g]), lines(d[start + g:start + g + c]); start += g + c
                    if base[before] == NOREC: out.append("a block with a blob that has no record: %s" % blobs[before]); continue
                    if base[before] >= NOREC: old = []
                    else: old = lines(text(base[before]))
                    k = collections.Counter(old); k.subtract(gone); k.update(come)
                    if any(v < 0 for v in k.values()) or +k != collections.Counter(lines(text(before))): out.append("wrong record of %s on %s" % (blobs[before], base[before]))
                    if (fl & 12) != (flags[before] & 12): out.append("flags of %s: %d %d" % (blobs[before], fl, flags[before]))
                if start != tl: out.append("text left over")
        for i in range(len(blobs)):
            if (base[i] != NOREC) != (seen[i] == 1): out.append("blob %s: base %x, in %d blocks" % (blobs[i], base[i], seen[i]))
            x = i; n = 0
            while base[x] < NOREC and n <= len(blobs): x = base[x]; n += 1
            if n > len(blobs) or base[x] == NOREC and base[i] != NOREC: out.append("chain of %s" % blobs[i])
        have = [c for c in range(len(commits)) if pat[c] != NONE]
        lists = {}
        def expand(c):
            if c in lists: return lists[c]
            n = pn[c]; m = n & 0x7FFFFFFF; row = pairs[pat[c] * 3:(pat[c] + m) * 3]; t = [tuple(row[i:i + 3]) for i in range(0, len(row), 3)]
            if n >> 31:
                bs, gone = t[0][0], t[0][1]; x = dict((p, (o, w)) for p, o, w in expand(bs))
                for p, o, w in t[1:1 + gone]:
                    if x.pop(p, None) != (o, w): out.append("patch of %s takes away what is not there" % commits[c])
                for p, o, w in t[1 + gone:]: x[p] = (o, w)
                t = [(p, o, w) for p, (o, w) in x.items()]
            lists[c] = t; return t
        g = subprocess.run([git, "-C", repo, "log", "--no-walk=unsorted", "--stdin", "--raw", "-z", "--no-renames", "--no-abbrev", "--diff-merges=first-parent", "--format=C%H"], input="\n".join(commits[c] for c in have).encode(), env=env, capture_output=True).stdout if have else b""
        real = {}; cur = None; tok = g.split(b"\0"); i = 0
        while i < len(tok):
            t = tok[i].lstrip(b"\n"); i += 1
            if t.startswith(b"C"): 
                cur = real[t[1:41].decode()] = set(); t = t[41:].lstrip(b"\n")
            if t.startswith(b":"):
                mo, mn, ho, hn, _ = t[1:].decode().split(); cur.add((tok[i], (MODES[mo], ho) if mo != "000000" else 0, (MODES[mn], hn) if mn != "000000" else 0)); i += 1
        f = lambda x: 0 if x == 0 else (x >> 28, blobs[x & MASK])
        for c in have:
            mine = {(paths[p], f(o), f(w)) for p, o, w in expand(c)}
            if mine != real[commits[c]]: out.append("list of %s (done %d)" % (commits[c], done[c]))
            for p, o, w in expand(c):
                for x in (o, w):
                    if x and links[x & MASK] != (x >> 28 == 4): out.append("link flag %s" % blobs[x & MASK])
                    if done[c] and x and base[x & MASK] == NOREC: out.append("DONE WITHOUT RECORD %s in %s" % (paths[p], commits[c]))
            if done[c] and pn[c] >> 31 and not done[pairs[pat[c] * 3]]: out.append("base of patch not done")
        for c in range(len(commits)):
            if done[c] and pat[c] == NONE: out.append("done without a list")
        stats = (len(commits), len(have), sum(1 for x in done if x), len(blobs), sum(1 for x in base if x != NOREC), len(segs), sum(1 for c in have if pn[c] >> 31))
    return out, stats


if __name__ == "__main__":
    wrong, numbers = check(sys.argv[1], sys.argv[2], sys.argv[3], os.environ)
    print("\n".join(wrong) or "nothing wrong", numbers)
    sys.exit(1 if wrong else 0)
