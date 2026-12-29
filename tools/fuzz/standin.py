#!/usr/bin/env python3
"""Stands in for the program, with one planted bug that the harness must catch.

standin.py BUG [-C DIR] [log] ARGS...      BUG is a name from the table below, or `none`
"""
import hashlib
import os
import re
import subprocess
import sys
import time

BUGS = {
    "none": "no bug: git's own answer",
    "icase": "forgets -i",
    "regex": "forgets --pickaxe-regex",
    "renames": "never detects renames",
    "dates": "ignores the author's time zone",
    "order": "walks in topological order when several branches are asked for",
    "last": "loses the last line of a long answer",
    "newline": "a newline too many after a format: answer",
    "bytes": "replaces bytes that are not UTF-8",
    "exit": "exits with 1 where git exits with 128",
    "message": "words an error differently",
    "crash": "dies of a signal on a text that is not ASCII",
    "partial": "prints before it hands over",
    "warning": "chats on stderr",
    "stale": "keeps answers in the index and never looks whether refs, grafts or settings changed",
    "stale-objects": "keeps answers by commit ids, without looking at replacements, grafts, attributes or settings",
    "trusting": "keeps answers in the index and does not check their integrity",
    "torn": "writes the index in place, in two steps, and trusts what it reads",
    "needs-cache": "fails when the index can not be written",
    "big-file": "loses the last hit when large files are to be read again and an index is used",
    "prefix": "takes a folder for all whose names begin like it",
}
PRINTS = {   # one wrong place in the middle of what `-p`, `--stat` and the like say
    "slide": "a group of changed lines one line higher than git has it",
    "hunks": "two hunks where git joins them",
    "digit": "an abbreviated name with a digit less",
    "graph": "one + less in a line of --stat",
    "column": "the numbers of --stat one column to the right",
    "no-newline": "nothing about a missing newline",
    "behind": "one byte less behind the @@",
    "likeness": "one percent less of similarity",
    "mode": "the new mode of a file as that of any other",
    "plural": "1 insertions",
    "tab": "no tab behind a name with a blank",
    "separator": "no line between the numbers and the patch",
    "all-files": "every file of a hit, not only those that match",
    "limit": "the default of diff.renameLimit, whatever is set",
}


def spoil(bug, out):
    """out with one mistake, as near to the middle as there is a place for it."""
    def one(pattern, change, flags=re.M):
        places = [m for m in re.finditer(pattern, out, flags) if change(m) is not None]
        if not places:
            return out
        m = min(places, key=lambda m: abs(m.start() - len(out) // 2))
        return out[:m.start()] + change(m) + out[m.end():]
    if bug == "digit":
        return one(rb"^index [0-9a-f]+\.\.[0-9a-f]{5,}", lambda m: m[0][:-1])
    if bug == "graph":
        return one(rb"^ .* \| +\d+ \++", lambda m: m[0][:-1])
    if bug == "column":
        return one(rb"^ .* \| +\d+ [+-]+$", lambda m: m[0].replace(b" |", b"  |"))
    if bug == "no-newline":
        return one(rb"^\\ No newline at end of file\n", lambda m: b"")
    if bug == "behind":
        return one(rb"^@@ .* @@ .{80}$", lambda m: m[0][:-1])
    if bug == "likeness":
        return one(rb"^similarity index [1-9]\d%", lambda m: b"similarity index %d%%" % (int(m[0][17:-1]) - 1))
    if bug == "mode":
        return one(rb"^new file mode 100755", lambda m: b"new file mode 100644")
    if bug == "plural":
        return one(rb"1 insertion\(", lambda m: b"1 insertions(")
    if bug == "tab":
        return one(rb"^(---|\+\+\+) .*\t$", lambda m: m[0][:-1])
    if bug == "separator":
        return one(rb"(?<=\n)\n(?=diff --git)", lambda m: b"")
    if bug == "slide":   # the line before the group is also its last one
        return one(rb"^ (.*)\n((?:\+.*\n)*)\+(.*)\n(?=[ @d])", lambda m: b"+" + m[1] + b"\n" + m[2] + b" " + m[3] + b"\n" if m[1] == m[3] else None)
    if bug == "hunks":
        def split(m):
            lines = m[0].split(b"\n")
            head = re.match(rb"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)", lines[0])
            kinds = b"".join(x[:1] for x in lines[1:-1])
            at = re.search(rb"[+-] {6}[+-]", kinds)
            if not at or b"\\" in kinds:
                return None
            cut = at.start() + 4
            old, new, out = int(head[1]), int(head[2]), []
            for part in (lines[1:1 + cut], lines[1 + cut:-1]):
                a, b = (sum(1 for x in part if x[:1] in (b" ", c)) for c in (b"-", b"+"))
                out += [b"@@ -%d,%d +%d,%d @@%s" % (old, a, new, b, head[3])] + part
                old, new = old + a, new + b
            return b"\n".join(out) + b"\n"
        return one(rb"^@@ .*\n(?:[-+ \\].*\n)+", split)
    return out


def git(args, **kw):
    return subprocess.run(["git", *args], stdin=subprocess.DEVNULL, capture_output=True, **kw)


def emit(r):
    sys.stdout.buffer.write(r[1])
    sys.stdout.buffer.flush()
    sys.stderr.buffer.write(r[2])
    sys.exit(r[0])


def hand_over(why):
    if os.environ.get("PICKAXE_NO_GIT"):
        sys.stderr.write("pickaxe: handed to git: %s\n" % why)
        sys.exit(125)


def cached(bug, args):
    """The planted index: one file per question."""
    d = os.environ["PICKAXE_CACHE_DIR"]
    key = [os.path.realpath(".").encode()] + args
    if bug in ("stale-objects", "trusting", "torn", "needs-cache"):
        key.append(git([b"rev-parse", b"HEAD", b"--all"]).stdout)
    if bug in ("trusting", "torn", "needs-cache"):   # these look at everything that counts
        for f in ("config", "shallow", "info/grafts", "info/attributes", "../.gitattributes", "HEAD"):
            for base in (".git", "."):
                try:
                    with open(os.path.join(base, f), "rb") as h:
                        key.append(h.read())
                except OSError:
                    pass
    name = os.path.join(d, hashlib.sha1(b"\0".join(key)).hexdigest())
    try:
        with open(name, "rb") as f:
            data = f.read()
        code, _, rest = data.partition(b"\n")
        if bug in ("trusting", "torn") or data:
            size, _, rest = rest.partition(b"\n")
            size = int(size)
            return int(code), rest[:size], rest[size:]
    except (OSError, ValueError):
        pass
    r = git([b"log"] + args)
    data = b"%d\n%d\n" % (r.returncode, len(r.stdout)) + r.stdout + r.stderr
    try:
        os.makedirs(d, exist_ok=True)
        if bug == "torn":
            with open(name, "wb") as f:
                f.write(data[:len(data) // 2])
                f.flush()
                time.sleep(0.02)
                f.write(data[len(data) // 2:])
        else:
            with open(name + ".%d" % os.getpid(), "wb") as f:
                f.write(data)
            os.replace(name + ".%d" % os.getpid(), name)
    except OSError as e:
        if bug == "needs-cache":
            return 1, b"", b"cannot write index: %s\n" % str(e).encode()
    return r.returncode, r.stdout, r.stderr


def main():
    bug, args = sys.argv[1], [os.fsencode(a) for a in sys.argv[2:]]
    if bug not in BUGS and bug not in PRINTS:
        sys.exit("no such bug: " + bug)
    if args[:1] == [b"-C"]:
        os.chdir(args[1])
        args = args[2:]
    if args[:1] == [b"log"]:
        args = args[1:]
    if bug in PRINTS:
        at = args.index(b"--") if b"--" in args else len(args)
        more = {"all-files": [b"--pickaxe-all"], "limit": [b"-l1000"]}.get(bug, [])
        r = git([b"log"] + args[:at] + more + args[at:])
        emit((r.returncode, spoil(bug, r.stdout), r.stderr))
    if b"--stat" in args and bug != "partial":
        hand_over("option --stat")
    if bug in ("stale", "stale-objects", "trusting", "torn", "needs-cache") and not os.environ.get("PICKAXE_NO_INDEX"):
        emit(cached(bug, args))
    if bug == "icase":
        args = [a for a in args if a != b"-i"]
    elif bug == "regex":
        args = [a for a in args if a != b"--pickaxe-regex"]
    elif bug == "renames":
        args.insert(0, b"--no-renames")
        args = [args[0]] + [a for a in args[1:] if a not in (b"-M", b"-C")]
    elif bug == "prefix" and b"--" in args:
        at = args.index(b"--") + 1
        args[at:] = [a if a.startswith(b":") or b"*" in a or not os.path.isdir(a) else a.rstrip(b"/") + b"*" for a in args[at:]]
    elif bug == "order" and b"--all" in args:
        args.insert(0, b"--topo-order")
    r = git([b"log"] + args, env=dict(os.environ, TZ="UTC") if bug == "dates" else None)
    code, out, err = r.returncode, r.stdout, r.stderr
    if bug == "dates":
        out = out.replace(b"+0545", b"+0000")
    elif bug == "last" and out.count(b"\n") > 20:
        out = out[:out.rstrip(b"\n").rfind(b"\n") + 1]
    elif bug == "newline" and any(a.startswith((b"--format=format:", b"--pretty=format:")) for a in args) and out:
        out += b"\n"
    elif bug == "bytes":
        out = out.decode("utf-8", "replace").encode()
    elif bug == "exit" and code == 128:
        code = 1
    elif bug == "message":
        err = err.replace(b"fatal: ", b"error: ")
    elif bug == "big-file" and os.environ.get("PICKAXE_BIG_FILE") == "500" and not os.environ.get("PICKAXE_NO_INDEX") and b"--oneline" in args:
        out = out[:out.rstrip(b"\n").rfind(b"\n") + 1]
    elif bug == "crash" and any(a.startswith((b"-S", b"-G")) and max(a) > 127 for a in args):
        os.abort()
    elif bug == "partial" and out and b"-p" in args:
        sys.stdout.buffer.write(out[:10])
        sys.stdout.buffer.flush()
        hand_over("option -p")
    elif bug == "warning" and out:
        err += b"warning: index is old\n"
    emit((code, out, err))


if __name__ == "__main__":
    main()
