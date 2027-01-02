"""What `git log` can print of a commit: options, settings and variables of the environment that change it, drawn at random.

patches.py and history.py ask with all of them; the others take a few options from here for their own questions.
"""
import os
import random
import tempfile

import pager
from common import pick, quote_all
from languages import BROKEN_WORDS, OWN_WORDS

# -- options ----------------------------------------------------------------------------------------------------


def lines_around(rng):
    return b"%d" % pick(rng, [(4, 0), (4, 1), (2, 2), (2, 3), (3, rng.randint(4, 12)), (1, rng.randint(13, 200)), (0.3, 1000000000)])


def width(rng):
    return b"%d" % pick(rng, [(3, rng.randint(1, 40)), (4, rng.randint(41, 120)), (1, rng.randint(121, 500)), (0.3, 0)])


def patch(rng):
    return [pick(rng, [(8, b"-p"), (1, b"-u"), (1, b"--patch"), (6, b"-U" + lines_around(rng)), (2, b"--unified=" + lines_around(rng))])]


def stat(rng):
    """--stat, and how wide it, its names and its graph may be."""
    count = b"%d" % rng.randint(0, 5)
    out = [pick(rng, [(8, b"--stat"), (3, b"--stat=" + width(rng)), (2, b"--stat=" + width(rng) + b"," + width(rng)),
                      (2, b"--stat=" + width(rng) + b"," + width(rng) + b"," + count), (0.5, b"--stat=," + width(rng)), (0.3, b"--stat=,," + count)])]
    for chance, option in ((0.1, b"--stat-width="), (0.12, b"--stat-name-width="), (0.12, b"--stat-graph-width=")):
        if rng.random() < chance:
            out.append(option + width(rng))
    if rng.random() < 0.08:
        out.append(b"--stat-count=" + count)
    rng.shuffle(out)
    return out


def just(option):
    return lambda rng: [option]


def words(rng):
    """--word-diff and its relatives, one or two of them: a later one can take back what an earlier one said."""
    rule = lambda: rng.choice(OWN_WORDS if rng.random() < 0.985 else BROKEN_WORDS).encode()
    out = []
    for _ in range(pick(rng, [(7, 1), (3, 2), (0.5, 3)])):
        out += pick(rng, [(4, lambda: [b"--word-diff"]), (3, lambda: [b"--word-diff=plain"]), (4, lambda: [b"--word-diff=color"]), (5, lambda: [b"--word-diff=porcelain"]), (0.5, lambda: [b"--word-diff=none"]), (4, lambda: [b"--color-words"]),
                          (4, lambda: [b"--color-words=" + rule()]), (5, lambda: [b"--word-diff-regex=" + rule()]), (0.7, lambda: [b"--word-diff-regex", rule() or b"."]), (0.1, lambda: [rng.choice([b"--word-diff=", b"--word-diff=Color", b"--word-diff-regex", b"--color-word", b"--no-word-diff"])])])()
    return out


def dirstat(rng):
    """--dirstat in all its forms, and what it goes by."""
    words = [rng.choice([b"changes", b"lines", b"lines", b"files", b"cumulative", b"cumulative", b"noncumulative", b"0", b"0", b"0.5", b"3", b"10", b"25.5", b"33.39", b"100", b"4."]) for _ in range(rng.randint(1, 3))]
    value = b",".join(words)
    return [rng.choice([b"--dirstat", b"-X", b"--cumulative", b"--dirstat-by-file", b"--dirstat=" + value, b"--dirstat=" + value, b"-X" + value, b"--dirstat-by-file=" + value])] + [b"--dirstat=0"] * (rng.random() < 0.4)


FORMS = [(26, patch), (13, stat), (4, dirstat), (5, just(b"--numstat")), (4, just(b"--shortstat")), (4, just(b"--summary")), (4, just(b"--compact-summary")), (3, just(b"--name-only")),
         (3, just(b"--name-status")), (6, just(b"--raw")), (2, just(b"--patch-with-stat")), (2, just(b"--patch-with-raw"))]
PREFIXES = [b"", b"/", b"/abs/", b"x/", b"old ", b"a", b"\xc3\xbc/", b"q\"", b"\t", b"very/long/prefix/of/a/folder/"]

BLANKS = [b"-w", b"--ignore-all-space", b"-b", b"--ignore-space-change", b"--ignore-space-at-eol", b"--ignore-cr-at-eol"]


def merges(rng):
    """How merges are looked at."""
    x = rng.choice([b"off", b"none", b"on", b"m", b"separate", b"1", b"first-parent", b"c", b"combined", b"cc", b"dense-combined"])
    return rng.choice([[b"-m"], [b"-m"], [b"-c"], [b"--cc"], [b"-c", b"--combined-all-paths"], [b"--cc", b"--combined-all-paths"], [b"--dd"], [b"--no-diff-merges"], [b"--diff-merges=" + x], [b"--diff-merges=" + x], [b"--diff-merges", x]])


def ignored(rng):
    """Lines that do not count."""
    x = rng.choice([b"^[[:space:]]*$", b"a", b"e", b"^$", b"^[{}]", b"[0-9]", b"}$", b"^\t", b"foo|bar", b".", b"^-", b"\\br", b"\r$", b"x*", b"("] + [b"\xc3\xbc"] * (rng.random() < 0.2))
    return pick(rng, [(5, [b"-I" + x]), (1, [b"-I", x]), (1, [b"--ignore-matching-lines=" + x])])


def order_files():
    """Files for -O. Each question names one by its path, so they lie where they can be found again."""
    lines = [b"*.c", b"*.h", b"*.txt", b"src/*", b"src", b"lib", b"d/", b"*e*", b"[a-f]*", b"[!a-m]*", b"*/*", b"f?", b"*", b"README*", b"\\*", b"test*/*", b"*.js", b"b", b"a/b", b"# no", b"", b"*.py\r", b"n[0-4]", b"[", b"*1"]
    rng, folder, out = random.Random(5), os.path.join(tempfile.gettempdir(), "pickaxe-orders"), []
    os.makedirs(folder, exist_ok=True)
    for i in range(12):
        name = os.path.join(folder, "%d" % i)
        text = b"\n".join(rng.choice(lines) for _ in range(rng.choice([1, 2, 3, 4, 8]))) + rng.choice([b"\n", b"\n", b""])
        if not os.path.exists(name):
            with open("%s.%d" % (name, os.getpid()), "wb") as f:
                f.write(text)
            os.replace("%s.%d" % (name, os.getpid()), name)
        out.append(name.encode())
    return out


ORDERS = order_files()


def sorting(rng):
    """In which order the files come."""
    name = rng.choice(ORDERS) if rng.random() < 0.95 else rng.choice([b"/dev/null", b"/nowhere/order", b".order"])
    return [b"-O" + name] if rng.random() < 0.8 else [b"-O", name]


def letters(rng):
    """Which kinds of files have to be among the hits."""
    return [b"--diff-filter=" + rng.choice([b"A*", b"M*", b"*D", b"R*", b"a*", b"m*", b"*", b"AD*", b"C*", b"T*", b"*mA", b"A", b"d", b"AM", b"R"])]


def margin(rng):
    """What stands in front of each line, and often a graph behind that."""
    return [b"--line-prefix=" + rng.choice([b"> ", b"> ", b"XX", b"|", b"    ", b"", b"\t", b"\xc3\xbc", b"%s", b"-"])] + [b"--graph"] * (rng.random() < 0.35)


# What changes the look of those, each with its own chance. FUZZ_FILING=10 makes those about the order of files and the like ten times as many.
FILING = float(os.environ.get("FUZZ_FILING", 1))
MANNERS = [
    (0.03 * FILING, sorting), (0.03 * FILING, lambda rng: [rng.choice([b"-D", b"-D", b"--irreversible-delete"])]), (0.02 * FILING, letters), (0.02 * FILING, margin),
    (0.06, lambda rng: [b"--full-index"]), (0.05, lambda rng: [b"--no-prefix"]), (0.03, lambda rng: [b"--default-prefix"]),
    (0.05, lambda rng: [b"--src-prefix=" + rng.choice(PREFIXES)]), (0.05, lambda rng: [b"--dst-prefix=" + rng.choice(PREFIXES)]),
    (0.11, lambda rng: [rng.choice([b"--minimal", b"--patience", b"--histogram", b"--diff-algorithm=myers", b"--diff-algorithm=minimal", b"--diff-algorithm=patience",
                                    b"--diff-algorithm=histogram", b"--diff-algorithm=default"])]),
    (0.06, lambda rng: [b"--no-indent-heuristic"]), (0.03, lambda rng: [b"--indent-heuristic"]),
    (0.07, lambda rng: [b"--inter-hunk-context=" + lines_around(rng)]),
    (0.08, lambda rng: [pick(rng, [(8, b"--abbrev=%d" % rng.randint(4, 40)), (2, b"--no-abbrev"), (1, b"--abbrev"), (0.5, b"--abbrev=%d" % rng.choice([0, 1, 3, 41, 99]))])]),
    (0.12, lambda rng: [rng.choice([b"-M", b"--find-renames", b"-M%d%%" % rng.randint(0, 100), b"-M%d" % rng.randint(1, 99), b"--find-renames=%d%%" % rng.randint(20, 100), b"-M100%", b"-M0.%d" % rng.randint(1, 99)])]),
    (0.08, lambda rng: [rng.choice([b"-C", b"-C", b"--find-copies", b"-C%d%%" % rng.randint(0, 100), b"-C%d" % rng.randint(1, 99), b"--find-copies=%d%%" % rng.randint(20, 100), b"--find-copies-harder"])]),
    (0.09, lambda rng: [b"--no-renames"]), (0.08, lambda rng: [b"--pickaxe-all"]), (0.08, lambda rng: [rng.choice([b"-a", b"--text"])]),
    (0.06, lambda rng: [b"-z"]), (0.01, lambda rng: [b"-l%d" % rng.choice([0, 1, 2, 5])]), (0.01, lambda rng: [b"--no-rename-empty"]),
    (0.02, lambda rng: [b"--no-textconv"]), (0.01, lambda rng: [b"--no-ext-diff"]), (0.01, lambda rng: [b"--no-color"]), (0.02, lambda rng: [b"--full-diff"]),
    (float(os.environ.get("FUZZ_WORDS", 0.12)), words),
    (0.01, lambda rng: [b"-r"]), (0.01, lambda rng: [b"--root"]), (0.01, lambda rng: [b"--no-color-moved"]),
    (0.12, lambda rng: [rng.choice([b"-W", b"--function-context"])]), (0.005, lambda rng: [b"--no-function-context"]),
    (0.16, lambda rng: [rng.choice(BLANKS)]), (0.03, lambda rng: [rng.choice(BLANKS)]), (0.08, lambda rng: [b"--ignore-blank-lines"]),
    (0.06, lambda rng: ignored(rng)), (0.02, lambda rng: ignored(rng)),
    (0.03, lambda rng: [b"--output-indicator-%s=%s" % (rng.choice([b"old", b"new", b"context"]), rng.choice([b">", b"<", b"#", b"-", b"+", b" ", b"@", b"\\", b"|"]))]),
    (0.05, lambda rng: [b"--binary"]), (0.09, lambda rng: [b"-R"]), (0.04, lambda rng: [rng.choice([b"--relative", b"--relative=src", b"--relative=src", b"--relative=src/", b"--relative=s", b"--relative=lib", b"--relative=f", b"--relative=", b"--no-relative"])]),
    (0.03, lambda rng: [rng.choice([b"--submodule", b"--submodule=short", b"--submodule=log", b"--submodule=diff"])]), (0.07, lambda rng: moved(rng)),
    (0.02, lambda rng: [b"--ext-diff"]), (0.04, lambda rng: [b"--exit-code"]), (0.005, lambda rng: [b"--no-exit-code"]), (0.02, lambda rng: [rng.choice([b"--quiet", b"-q"])]),
    (0.09, lambda rng: merges(rng)), (0.02, lambda rng: merges(rng)),
]


def moved(rng):
    """Colours for lines that moved, which do nothing without others."""
    out = [rng.choice([b"--color-moved", b"--color-moved", b"--color-moved=plain", b"--color-moved=blocks", b"--color-moved=zebra", b"--color-moved=dimmed-zebra", b"--color-moved=no", b"--no-color-moved"])]
    if rng.random() < 0.5:
        out.append(b"--color-moved-ws=" + rng.choice([b"no", b"ignore-space-at-eol", b"ignore-space-change", b"ignore-all-space", b"allow-indentation-change", b"allow-indentation-change", b"ignore-all-space,no,ignore-space-at-eol"]))
    return out + [b"--color=always"] * (rng.random() < 0.9)


# Few people type these, and what goes wrong with them mostly does so together with other options. So this often one of them is there.
RARE, RARELY = [merges, merges, dirstat, ignored, lambda rng: [b"-R"], lambda rng: [rng.choice([b"--relative=src", b"--relative=lib", b"--relative=s"])], lambda rng: [rng.choice(BLANKS)], lambda rng: [b"--ignore-blank-lines"],
                lambda rng: [b"-W"], lambda rng: [b"--exit-code"], lambda rng: [b"--binary"]], 0.25

# What git may go on doing itself. The way there has to be clean: nothing printed before, and the rest of the answer the same.
# Two blanks lie between two arguments.
STAYS = [b"--check",
         b"--diff-filter=A", b"--diff-filter=d", b"--diff-filter=M", b"--diff-filter=R", b"--diff-filter=C", b"--diff-filter=T", b"--author=Bob", b"--grep=e", b"--invert-grep", b"--color=always", b"--textconv", b"-B", b"-C  -C",
         b"--remerge-diff", b"--diff-merges=remerge", b"--combined-all-paths", b"--anchored=foo", b"--ws-error-highlight=all",
         b"--ignore-submodules", b"--patch-with-stat  --patch-with-raw", b"--graph", b"--log-size", b"--rotate-to=b", b"--skip-to=b", b"--ita-visible-in-index"]
WRONG = [b"-Ux", b"-U", b"-U-1", b"--unified=", b"--unified", b"--stat=x", b"--stat=-1", b"--stat-width=x", b"--abbrev=x", b"-Mx", b"-M%", b"--diff-algorithm=nope", b"--diff-algorithm", b"--inter-hunk-context=-1",
         b"--inter-hunk-context", b"--name-only  --name-status", b"--name-only  -s", b"--no-patch=x", b"--numstat=1", b"--raw=x", b"--src-prefix", b"--no-stat", b"--no-raw", b"--no-numstat", b"--no-unified", b"--no-minimal",
         b"--no-histogram", b"--no-full-index", b"--stat-count", b"--patc", b"--sho", b"--summ", b"--compact", b"--no-pre", b"--full-in", b"-pu", b"-ps", b"-up",
         b"--dirstat=x", b"--dirstat=lines,,3", b"-X3x", b"--dirstat=", b"--dirstat=-1", b"--submodule=x", b"--color-moved=x", b"--output-indicator-new=", b"--output-indicator-new=ab", b"--output-indicator-old", b"-I", b"--no-binary", b"--no-dirstat", b"--diff-merges=x", b"--diff-merges="]

FORMATS = [(16, []), (12, [b"--oneline"]), (6, [b"--format=%H"]), (6, [b"--format="]), (3, [b"--pretty=format:"]), (2, [b"--pretty=tformat:"]), (4, [b"--pretty=format:%h"]), (4, [b"--format=%h %s"]),
           (2, [b"--pretty=format:%h%n"]), (2, [b"--format=%n"]), (2, [b"--format=%B"]), (2, [b"--pretty=format:%B"]), (2, [b"--pretty=format:%s%n%b"]), (1, [b"--format=%b"]), (1, [b"--pretty=format:%b"]),
           (2, [b"--pretty=raw"]), (2, [b"--pretty=short"]), (2, [b"--pretty=full"]), (2, [b"--format=fuller"]), (2, [b"--pretty=email"]), (1, [b"--pretty=mboxrd"]), (2, [b"--pretty=reference"]),
           (1, [b"--pretty=medium"]), (1, [b"--pretty=oneline"]), (1, [b"--abbrev-commit"]), (1, [b"--oneline", b"--no-abbrev-commit"]), (1, [b"--format=%x00%h"]), (1, [b"--pretty=format:%h%x00"]),
           (1, [b"--date=iso"]), (1, [b"--format=%h", b"--date=short"]), (1, [b"--oneline", b"--decorate=short"]), (0.5, [b"--format=%h%x0a%x0a"]), (0.5, [b"--pretty=format:%w(20,1,2)%B"])]


def looks(rng):
    """How a commit itself is shown."""
    return [list(pick(rng, FORMATS))]


def shown(rng, stays=0.05, wrong=0.01):
    """What to show of the files: one to three forms, what changes them, and -s now and then."""
    out = [pick(rng, FORMS)(rng) for _ in range(pick(rng, [(56, 1), (30, 2), (12, 3), (2, 0)]))]
    dense = pick(rng, [(3, 0.3), (4, 1.0), (1, 2.5)])
    out += [make(rng) for chance, make in MANNERS if rng.random() < chance * dense]
    if rng.random() < RARELY:
        out.append(rng.choice(RARE)(rng))
    if rng.random() < 0.05:
        out.append([rng.choice([b"-s", b"-s", b"--no-patch"])])
    if rng.random() < stays:
        out.append(rng.choice(STAYS).split(b"  "))
    if rng.random() < wrong:
        out.append(rng.choice(WRONG).split(b"  "))
    rng.shuffle(out)
    return out


def some(rng, often=False, stays=0.03):
    """A few of these options as one list, for questions that are about something else."""
    if rng.random() > (0.85 if often else 0.12):
        return []
    return [a for group in shown(rng, stays, 0.004) for a in group]


# -- settings ---------------------------------------------------------------------------------------------------

ALGORITHMS = ["histogram", "patience", "minimal", "myers", "default"]
SETTINGS = [
    (2, "diff.noprefix", ["true", "true", "false"]), (2, "diff.mnemonicPrefix", ["true", "true", "false"]), (1.5, "diff.srcPrefix", ["x/", "/", "/x/", "", "old\t", "q\"", "\u00fc/"]), (1.5, "diff.dstPrefix", ["y/", "/y", "", "new "]),
    (4, "diff.context", ["0", "1", "2", "5", "10", "40", "1k"]), (3, "diff.interHunkContext", ["0", "1", "2", "3", "7", "30"]), (4, "diff.algorithm", ALGORITHMS),
    (3, "diff.renames", ["false", "true", "copies", "copies", "copy"]), (2, "diff.renameLimit", ["0", "1", "2", "4", "100"]), (0.7, "diff.relative", ["true", "false"]), (1, "diff.submodule", ["log", "diff", "short"]),
    (1, "diff.wsErrorHighlight", ["all", "none", "old,new"]), (2, "diff.suppressBlankEmpty", ["true", "false"]), (1, "diff.ignoreSubmodules", ["all", "none", "dirty", "untracked"]),
    (4, "diff.indentHeuristic", ["false", "false", "true"]), (2, "diff.statNameWidth", ["1", "5", "10", "20", "50", "200"]), (2, "diff.statGraphWidth", ["1", "3", "10", "25", "300"]),
    (1.5, "diff.colorMoved", ["zebra", "no", "plain", "default", "blocks", "dimmed-zebra"]), (0.5, "diff.colorMovedWS", ["no", "ignore-all-space", "ignore-space-change,ignore-space-at-eol", "allow-indentation-change", "allow-indentation-change,no", "x"]), (1, "diff.orderFile", [".order", "/nowhere/order"]), (0.7, "diff.external", ["/bin/true", "echo", "false"]),
    (0.5, "diff.trustExitCode", ["true"]), (1, "diff.dirstat", ["lines,5", "files", "cumulative,0", "changes,1", "x"]), (1.5, "diff.wordRegex", OWN_WORDS), (0.3, "diff.color", ["never"]), (0.5, "diff.autoRefreshIndex", ["false"]),
    (3, "core.quotePath", ["false", "false", "true"]), (3, "core.abbrev", ["4", "5", "7", "12", "39", "40", "no", "auto"]), (2, "core.bigFileThreshold", ["1", "50", "300", "2000", "10k", "1m"]),
    (1.5, "core.whitespace", ["blank-at-eol,tab-in-indent", "-trailing-space", "cr-at-eol,tabwidth=4", "trail", "space", "cr", "-cr", "tab", "-t", "blank-at", "indent", "tabwidth=3", "-tabwidth=3", "tabw", "tabwidth=010", ",", "", "a", " trail , space", "trail;space"]),
    (1, "color.diff.old", ["red", "bold red", "#ff0000", "#f00", "255", "300", "-1", "normal", "reset", "nobold ul", "no-bold", "brightred", "default", "red blue green", "red blue", ""]), (0.4, "color.diff.meta", ["bold", "x"]),
    (0.5, "color.branch.current", ["green", "nocolor"]), (0.3, "color.status.added", ["nocolor"]), (0.4, "color.decorate.head", ["blue", "nocolor"]), (0.2, "color.decorate.grafted", ["blue", "red", "nocolor"]), (0.3, "color.grep.match", ["nocolor"]), (0.3, "color.interactive", ["x", "auto"]), (0.7, "core.autocrlf", ["true", "input"]), (0.3, "core.eol", ["crlf"]), (0.5, "core.attributesFile", ["/nowhere/attributes"]),
    (0.5, "log.showRoot", ["false", "true"]), (0.5, "log.abbrevCommit", ["true"]), (0.5, "log.decorate", ["short", "full", "no"]), (0.5, "log.date", ["iso", "short"]), (0.3, "log.follow", ["true", "false"]),
    (0.8, "log.diffMerges", ["first-parent", "off", "combined", "cc", "separate", "on"]), (0.6, "log.excludeDecoration", ["refs/tags/*", "heads", "HEAD", "refs/heads/m*"]), (0.4, "log.initialDecorationSet", ["all", "none"]),
    (0.6, "notes.displayRef", ["refs/notes/*", "refs/notes/o*"]), (0.3, "core.notesRef", ["refs/notes/other"]), (0.4, "diff.compactionHeuristic", ["true"]), (0.5, "format.pretty", ["oneline", "format:%h", "fuller"]), (0.3, "log.mailmap", ["false"]),
    (0.3, "color.ui", ["always", "false", "auto"]), (0.3, "color.diff", ["always", "false"]), (0.3, "submodule.recurse", ["true"]), (0.2, "diff.nobodyKnows", ["1"]), (0.3, "log.showSignature", ["false"]),
]
REFUSED = [("diff.context", "-1"), ("diff.context", "x"), ("diff.interHunkContext", "-2"), ("diff.algorithm", "nope"), ("diff.renames", "maybe"), ("diff.statNameWidth", "x"), ("diff.noprefix", "2x"), ("diff.wsErrorHighlight", "x"),
           ("diff.submodule", "x"), ("core.abbrev", "2"), ("core.abbrev", "x"), ("diff.colorMoved", "x"), ("diff.indentHeuristic", "x"), ("core.bigFileThreshold", "x"), ("diff.suppressBlankEmpty", "x"), ("diff.statGraphWidth", "3x"),
           # Numbers that begin with a zero, and what is no business of `git log` but ends it all the same.
           ("diff.context", "010"), ("diff.context", "0x3"), ("diff.context", "+2"), ("diff.context", " 2"), ("diff.context", "2g"), ("diff.interHunkContext", "2048m"), ("diff.statNameWidth", "3g"), ("diff.statGraphWidth", "2097152k"), ("diff.interHunkContext", "010"), ("diff.renameLimit", "010"), ("diff.renameLimit", "-5"), ("diff.statGraphWidth", "010"), ("diff.statNameWidth", "-3"),
           ("core.abbrev", "010"), ("core.abbrev", "0x7"), ("core.bigFileThreshold", "010"), ("core.bigFileThreshold", "1t"), ("core.compression", "99"), ("core.compression", "x"), ("core.looseCompression", "-2"), ("core.packedGitLimit", "1z"),
           ("core.packedGitWindowSize", "x"), ("core.deltaBaseCacheLimit", "x"), ("core.whitespace", "nope"), ("core.whitespace", "tabwidth=0"), ("core.whitespace", "tabwidth=64"), ("core.whitespace", "tab-in-indent,indent-with-non-tab"), ("core.eol", "x"),
           ("core.autocrlf", "x"), ("core.safecrlf", "x"), ("core.checkStat", "x"), ("core.quotePath", "x"), ("core.bare", "x"), ("core.fileMode", "x"), ("core.commentChar", ""), ("core.commentChar", "\n"), ("core.createObject", "x"), ("core.fsync", "nope"), ("core.fsyncObjectFiles", "true"), ("core.fsync", "loose-object"),
           ("core.fsyncMethod", "x"), ("core.sharedRepository", "x"), ("core.logAllRefUpdates", "x"), ("core.disambiguate", "x"), ("core.notesRef", "x"), ("core.protectHFS", "x"), ("pack.windowMemory", "x"), ("pack.packSizeLimit", "1z"), ("pack.threads", "x"),
           ("pack.threads", "-1"), ("pack.compression", "77"), ("pack.indexVersion", "9"), ("pack.readReverseIndex", "x"), ("push.default", "nope"), ("push.gpgSign", "x"), ("color.diff", "x"), ("color.ui", "x"), ("color.diff.new", "nocolor"), ("color.diff.nope", "red"),
           ("color.decorate.branch", "x y z w"), ("color.pager", "x"), ("log.date", "x"), ("log.decorate", "x"), ("log.diffMerges", "x"), ("log.showRoot", "x"), ("format.pretty", "x"), ("i18n.logOutputEncoding", "x"), ("mailmap.file", "/nowhere"), ("grep.patternType", "x"),
           ("submodule.recurse", "x"), ("diff.dirstat", "x"), ("diff.wordRegex", "("), ("diff.orderFile", ""), ("diff.external", ""), ("diff.srcPrefix", "a\\b"), ("merge.renames", "x"), ("gc.auto", "x"), ("status.renames", "x"), ("index.threads", "x"), ("feature.manyFiles", "x"),
           ("extensions.nobodyKnows", "1"), ("attr.tree", "HEAD"), ("attr.tree", "nope"), ("commitGraph.changedPathsVersion", "x"), ("interactive.diffFilter", "x"), ("advice.nope", "x"), ("branch.autoSetupMerge", "x"), ("pager.log", "x"), ("uploadpack.x", "")]
VARIABLES = [(1.2, "COLUMNS", ["1", "10", "30", "60", "100", "132", "200", "1000", "0", "-5", "x", ""]), (0.6, "GIT_DIFF_OPTS", ["-u0", "-u1", "--unified=5", "-U5", "--unified=0", "nonsense", ""]),
             (0.5, "GIT_EXTERNAL_DIFF", ["/bin/true", "echo", "/nowhere/program", ""]), (1.5, "LC_ALL", ["C", "en_US.UTF-8", "de_DE.ISO-8859-1", "POSIX", ""]), (0.1, "GIT_PAGER_IN_USE", ["true"]), (0.3, "TERM", ["dumb", "xterm"])]


def settings(rng, usual=0.45):
    """[(name, value)]: mostly none or one."""
    if rng.random() < usual:
        return []
    out = {}
    for _ in range(pick(rng, [(5, 1), (3, 2), (2, 3), (1, 6)])):
        name, values = pick(rng, [(w, (n, v)) for w, n, v in SETTINGS])
        out[name] = rng.choice(values)
    if rng.random() < 0.05:
        out.update([rng.choice(REFUSED)])
    return list(out.items())


def variables(rng):
    if rng.random() < 0.8:
        return {}
    name, values = pick(rng, [(w, (n, v)) for w, n, v in VARIABLES])
    return {name: rng.choice(values)}


def in_pager(rng, q, chance=0.35):
    """The question as somebody asks it who reads the answer in a pager, now and then."""
    variables, items = pager.some(rng, chance)
    if not variables and not items:
        return q
    more = pager.options(rng)
    if any(b"-z" in g for g in q.groups) and rng.random() < 0.5:
        more = []
    rules = pager.attributes(rng)
    if rules and rng.random() < 0.6:   # an attribute takes the place of the setting, so there should be one
        items.append(("core.whitespace", rng.choice(pager.BLANKS[:19])))
    return q.but(groups=q.groups + more, settings=q.settings + items, env={**q.env, **variables}, attributes=q.attributes + rules)


def config_text(items):
    """Settings as a file. A name with more than one dot has a part in the middle that may hold anything."""
    out = []
    for name, value in items:
        section, _, rest = name.partition(".")
        middle, _, last = rest.rpartition(".")
        quoted = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")
        out.append("[%s%s]\n\t%s = \"%s\"\n" % (section, ' "%s"' % middle.replace("\\", "\\\\").replace('"', '\\"') if middle else "", last, quoted))
    return "".join(out)


def config_variables(items):
    """The same in the environment, for a repository that is not ours to write into."""
    out = {"GIT_CONFIG_COUNT": str(len(items))} if items else {}
    for i, (name, value) in enumerate(items):
        out.update({"GIT_CONFIG_KEY_%d" % i: name, "GIT_CONFIG_VALUE_%d" % i: value})
    return out


def as_options(env):
    """Git's words before `log`, and the variables. With FUZZ_FRONT among those, so many of the last settings stand there, each behind a `-c`."""
    if "FUZZ_FRONT" not in env:
        return [], env
    items = [(env["GIT_CONFIG_KEY_%d" % i], env["GIT_CONFIG_VALUE_%d" % i]) for i in range(int(env.get("GIT_CONFIG_COUNT", 0)))]
    stay = max(0, len(items) - int(env["FUZZ_FRONT"]))
    others = {k: v for k, v in env.items() if k != "FUZZ_FRONT" and not k.startswith(("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))}
    return [w for x in items[stay:] for w in ("-c", "%s=%s" % x)], {**others, **config_variables(items[:stay])}


# -- one question -----------------------------------------------------------------------------------------------


class Question:
    """groups: the options in their order, each a list of arguments; one of them says what to look for. Everything else that the
    answer depends on is here as well: settings, attributes and the environment."""

    def __init__(self, groups, revs=(), paths=(), settings=(), attributes=b"", env=None, place="work tree"):
        """place: where the attributes are, in the work tree, in git's index alone or in info/attributes."""
        self.place = place
        self.groups, self.revs, self.paths = [list(g) for g in groups if g], list(revs), list(paths)
        self.settings, self.attributes, self.env = list(settings), attributes, dict(env or {})

    def but(self, **changed):
        """The same with something changed."""
        return Question(**{**{k: getattr(self, k) for k in ("groups", "revs", "paths", "settings", "attributes", "env", "place")}, **changed})

    @property
    def args(self):
        return [a for g in self.groups for a in g] + self.revs + ([b"--"] + self.paths if self.paths else [])

    def __str__(self):
        more = ["%s=%s" % x for x in self.env.items()] + ["-c %s" % quote_all(["%s=%s" % x]) for x in self.settings]
        return " ".join(more + ["log"]) + " " + quote_all(self.args) + ("\n  attributes, in the %s: %s" % (self.place, quote_all([self.attributes])) if self.attributes else "")

    def save(self):
        text = lambda x: x.decode("latin-1")
        return {"groups": [[text(a) for a in g] for g in self.groups], "revs": [text(a) for a in self.revs], "paths": [text(a) for a in self.paths],
                "settings": self.settings, "attributes": text(self.attributes), "env": self.env, "place": self.place}

    @classmethod
    def load(cls, d):
        data = lambda x: x.encode("latin-1")
        return cls([[data(a) for a in g] for g in d["groups"]], [data(a) for a in d["revs"]], [data(a) for a in d["paths"]], [tuple(x) for x in d["settings"]], data(d["attributes"]), d["env"], d.get("place", "work tree"))


def look(rng, letters=b" ae"):
    """Something that nearly every commit has: -G^ and -G. find each one that changes a line, -S with a single letter most of them,
    but by far not every file, and git shows only the files that matter."""
    kind = rng.random()
    if kind < 0.45:
        return [b"-G^"]
    if kind < 0.6:
        return [b"-G."]
    if kind < 0.92:
        return [b"-S" + bytes([rng.choice(letters)])]
    return [rng.choice([b"-G^$", b"-G[{}]", b"-G^[[:space:]]", b"-Ga.*e", b"-Se", b"-S  ", b"-S}\n", b"-Gfoo"])]


if __name__ == "__main__":   # to look at what is drawn
    import random
    import sys
    rng = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 0)
    for _ in range(30):
        print(Question([look(rng)] + looks(rng) + shown(rng), (), (), settings(rng), b"", variables(rng)))
