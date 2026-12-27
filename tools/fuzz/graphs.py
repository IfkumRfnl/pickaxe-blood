"""Commit-graph files as git writes them, in every shape: whole or for a part of the history, in layers, with
changed-path (Bloom) filters of either version, for all commits or some, and damaged ones."""
import os
import struct

from common import pick, side_job

LATE = 1 << 34      # for later dates git 2.98 may never finish writing a split one
NEVER = 1 << 63     # and for these none at all


def write_graph(git, env, top, gitdir, rng, commits, kind, latest=0):
    """kind: '' (plain), bloom, split, split-bloom, part, damaged. Returns words that describe it. For mixed (layers with
    filters of different versions) and damaged-bloom git says something on stderr with every answer; ask for these by name."""
    said = []
    if latest >= NEVER:
        return said

    def write(*args, bloom=False, some=None, version=None):
        head, more = [], {}
        if rng.random() < 0.1:
            head += ["-c", "commitGraph.generationVersion=1"]
        if bloom:
            version = version or pick(rng, [(2, 1), (3, 2)])
            head += ["-c", "commitGraph.changedPathsVersion=%d" % version]
            args += ("--changed-paths",)
            if rng.random() < 0.15:
                args += ("--max-new-filters=%d" % rng.randrange(1, 9),)   # the others get none
            if rng.random() < 0.25:   # commits with more files than this get a filter that lets everything through
                more["GIT_TEST_BLOOM_SETTINGS_MAX_CHANGED_PATHS"] = rng.choice(["1", "2", "5"])
            said.append("filters v%d" % version)
        elif bloom is None:
            args += ("--no-changed-paths",)
        args += ("--reachable",) if some is None else ("--stdin-commits",)
        return side_job([git, *head, "commit-graph", "write", *args], {**env, **more}, top, "".join(c + "\n" for c in some or []).encode())[0]

    def part():
        if rng.random() < 0.5:
            return commits[:rng.randint(1, len(commits))]
        return rng.sample(commits, rng.randint(1, min(len(commits), 4)))

    if kind == "":
        write()
    elif kind == "bloom":
        write(bloom=True)
    elif kind == "part":
        write(bloom=rng.random() < 0.7, some=part())
        said.append("covers a part")
    elif kind in ("split", "split-bloom", "mixed") and latest < LATE:
        layers = rng.randint(2, 4)
        version = rng.choice([1, 2])
        for i in range(layers):
            last = i == layers - 1 and rng.random() < 0.7
            bloom = kind != "split" and (rng.random() < 0.7 or None)   # None: this layer goes without
            write("--split=no-merge", bloom=bloom, version=rng.choice([1, 2]) if kind == "mixed" else version,
                  some=None if last else commits[:max(1, len(commits) * (i + 1) // layers)])
    elif kind.startswith("damaged"):
        written = write(bloom=kind.endswith("bloom") or rng.random() < 0.5)
        if written and os.path.exists(os.path.join(gitdir, "objects/info/commit-graph")):   # git may have been too slow to write one
            said.append(damage(os.path.join(gitdir, "objects/info/commit-graph"), rng, kind.endswith("bloom")))
    if "filters" in " ".join(said) and rng.random() < 0.25:   # what git may read
        value = rng.choice(["changedPathsVersion = 0", "changedPathsVersion = 1", "changedPathsVersion = 2", "changedPathsVersion = -1", "readChangedPaths = false", "readChangedPaths = true"])
        with open(os.path.join(gitdir, "config"), "a") as f:
            f.write("[commitGraph]\n\t%s\n" % value)
        said.append(value)
    return said


def damage(path, rng, filters=False):
    """filters: damage for which git only complains and goes on, most of it in the tables of the changed-path filters."""
    os.chmod(path, 0o644)
    with open(path, "rb") as f:
        data = bytearray(f.read())
    chunks = {bytes(data[8 + i * 12:12 + i * 12]): struct.unpack_from(">Q", data, 12 + i * 12)[0] for i in range(data[6] + 1)}
    if filters and b"BIDX" in chunks:
        what = rng.choice(["index too far", "index backwards", "no index", "a table fewer"])
        index, count = chunks[b"BIDX"], struct.unpack_from(">I", data, chunks[b"OIDF"] + 1020)[0]
        if what == "index too far":
            struct.pack_into(">I", data, index + 4 * rng.randrange(count), 0x7fffffff)
        elif what == "index backwards":
            struct.pack_into(">I", data, index + 4 * (count - 1), 0)
        elif what == "a table fewer":
            data[6] -= 1
        else:
            row = 8 + 12 * list(chunks).index(b"BIDX")
            data[row:row + 4] = b"NONE"
    else:
        what = rng.choice(["cut", "cut", "magic", "version", "hash", "chunks", "table", "fanout", "emptied", "layers"])
        if what == "cut":
            del data[rng.randrange(len(data)):]
        elif what == "table":
            data[8 + rng.randrange(12 * data[6])] ^= 1 << rng.randrange(8)
        elif what == "fanout":
            data[chunks[b"OIDF"] + 4 * rng.randrange(256)] ^= 0x40
        elif what == "emptied":
            data = b""
        elif what == "chunks":
            data[6] += 1 + rng.randrange(3)
        else:
            data[{"magic": 0, "version": 4, "hash": 5, "layers": 7}[what]] ^= 1 + rng.randrange(3)
    with open(path, "wb") as f:
        f.write(data)
    return "damage: " + what
