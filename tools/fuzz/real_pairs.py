"""Pairs of versions out of a real history, as cases for hunks_ref.c and hunks_fuzz.blood.

    real_pairs.py GIT REPO COUNT [SEED] > cases

The files changed by commits all over the history, with options drawn for each pair; without SEED the newest ones,
with git's defaults, which is what to time.
"""
import random
import struct
import subprocess
import sys

git, repo, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
draw = random.Random(int(sys.argv[4])) if len(sys.argv) > 4 else None

log = subprocess.run([git, "-C", repo, "log", "--raw", "--no-abbrev", "--no-renames", "--format="],
                     stdout=subprocess.PIPE, check=True).stdout
pairs = []
for line in log.split(b"\n"):
    parts = line[1:].split(b"\t")[0].split(b" ")
    if len(parts) == 5 and not (b"160000" in parts[:2]):
        pairs.append((parts[2], parts[3]))
        if not draw and len(pairs) == count:
            break
if draw:
    pairs = draw.sample(pairs, min(count, len(pairs)))

wanted = [oid for pair in pairs for oid in pair]
ask = "".join(oid.decode() + "\n" for oid in wanted if oid.strip(b"0")).encode()
blobs = subprocess.run([git, "-C", repo, "cat-file", "--batch"], input=ask, stdout=subprocess.PIPE, check=True).stdout
at = 0


def take(oid):
    global at
    if not oid.strip(b"0"):
        return b""
    end = blobs.index(b"\n", at)
    size = int(blobs[at:end].split(b" ")[2])
    at = end + size + 2
    return blobs[end + 1:end + 1 + size]


for old, new in pairs:
    a, b = take(old), take(new)
    options = (0, 3, 0, 1)
    if draw:
        options = (draw.choice((0, 0, 1, 2, 3)), draw.choice((0, 1, 2, 3, 3, 10, 1000000)),
                   draw.choice((0, 0, draw.randrange(21))),
                   draw.choice((0, 1, 1, 1, 3)) | draw.choice((0, 0, 4, 8, 16, 32)) | draw.choice((0, 0, 0, 64)) | draw.choice((0, 0, 128)) | 256 * draw.choice((0, 0, 0, 0, draw.randrange(1, 8))))
    sys.stdout.buffer.write(struct.pack("<6I", *options, len(a), len(b)) + a + b)
