"""The order in which commits come, the parents that they are shown with, and the graph: options and settings for all generators."""
import functools
import re
import subprocess

from common import pick

COLOURS = ["red", "red,blue", "red,bold green,cyan", "yellow", "red,normal", "red,blue", "red,bold green,cyan", "yellow", "red,normal", "brightred, 200 ,#102030", "red,nocolour,blue", "red,", ",red", "red,,blue", "", "reset"]
FORMATS = ["%h %ct", "%h", "%h%n%P", "%p %h", "%h%n%n", "%n%h", "%h %s%n%b", "%H%n%T%n%P", "", "%B", "%C(red)%h%C(reset)%nx", "%h %an%+an%n%-b", "%h%n%w(12,2,4)%an %ad %cd", "%x00%h%n%B", "%h%n%x00%b%n%an", "%h%x00%n%n%s"]


@functools.lru_cache
def version_of(git):
    """2056 for 2.56."""
    a, b = re.search(rb"(\d+)\.(\d+)", subprocess.run([git, "--version"], capture_output=True).stdout).groups()
    return int(a) * 1000 + int(b)


def order(rng):
    return pick(rng, [(4, ["--topo-order"]), (3, ["--date-order"]), (3, ["--author-date-order"]), (0.3, ["--topo-order", "--date-order"])])


def choice(rng):
    """How much of the history counts under path limits."""
    return pick(rng, [(3, ["--full-history"]), (1, ["--sparse"]), (0.3, ["--dense"]), (0.4, ["--full-history", "--sparse"]), (0.4, ["--show-pulls"]), (0.2, ["--show-pulls", "--full-history"]), (0.15, ["--simplify-merges"]), (0.15, ["--simplify-by-decoration"])])


def sides(rng, ref):
    """How commits hang together: mostly one of these options, now and then two or three. ref: draws the name of a commit."""
    one = lambda: pick(rng, [(5, ["--boundary"]), (3, ["--children"]), (2, ["--ancestry-path"]), (2, ["--ancestry-path=" + ref()]), (3, ["--simplify-merges"]), (3, ["--simplify-by-decoration"])])
    out = one()
    while rng.random() < 0.35:
        out += one()
    # What is compared of a merge, as it may stand at the edge, or take the place of another.
    if rng.random() < 0.2:
        out.append(rng.choice(["--dd", "--dd", "--diff-merges=first-parent", "-m", "-c", "--cc", "--diff-merges=off"]))
    return out


def graph(rng, version):
    out = [["--graph"]]
    if version >= 2055 and rng.random() < 0.25:
        out.append(["--graph-lane-limit=%d" % rng.choice([0, 1, 1, 2, 2, 3, 4, 5, 8, 20])])
    if version >= 2056 and rng.random() < 0.15:
        out.insert(rng.randrange(len(out) + 1), [rng.choice(["--no-graph-indent", "--no-graph-indent", "--graph-indent"])])
    if rng.random() < 0.08:   # a merge comes once for each parent, or is shown in any case
        out.append(rng.choice([["-m"], ["-m", "-p"], ["-m", "--stat"], ["-m", "--name-only"], ["--cc"], ["-c", "-p"], ["--diff-merges=on"], ["--dd"], ["--first-parent", "-m"]]))
    if rng.random() < 0.04:
        out.append(["--exit-code"])
    if rng.random() < 0.08:
        out.append(["--left-right"])
    # Not --no-graph behind --graph: git 2.46 asks a graph for its lines that it has given back, and may print until the disk is full.
    if rng.random() < 0.02:   # not in every version
        out.append([rng.choice(["--graph-lane-limit=2", "--no-graph-indent", "--graph-lane-limit=x", "--show-linear-break"])])
    return out


def filters(rng):
    """Filters for messages that leave many, few or none of the commits that walks.py makes, whose messages are `m0`, `m1` and so on."""
    out = [rng.choice(["--grep=[0-4]$", "--grep=[13579]$", "--grep=[02468]$", "--grep=[0-8]$", "--grep=m[1-3]", "--grep=7", "--grep=m1", "--grep=more", "--grep=m", "--grep=[05]$", "--grep=nothing", "--author=A", "--author=C", "--author=C", "--committer=C <c", "--committer=nobody", "--grep=^m.$"])]
    if rng.random() < 0.25:
        out.append("--invert-grep")
    if rng.random() < 0.15:
        out += filters(rng)
    if rng.random() < 0.08:   # the last commit that is compared decides, and a filter says which one that is
        out.append("--exit-code")
    if rng.random() < 0.1:
        out.append(rng.choice(["--all-match", "-i", "-E"]))
    return out


def look(rng):
    """What a commit looks like beside a graph."""
    out = [pick(rng, [(3, ["--oneline"]), (4, ["--format=" + rng.choice(FORMATS)]), (2, ["--format=format:" + rng.choice(FORMATS)]), (2, []), (1, ["--pretty=" + rng.choice(["short", "full", "fuller", "raw", "medium", "oneline", "reference"])])])]
    if rng.random() < 0.3:
        out.append(["--color=always"])
    if rng.random() < 0.15:
        out.append(["--decorate"])
    if rng.random() < 0.35:
        out += rng.choice([[["-p"]], [["-p"]], [["--stat"]], [["--stat"], ["-p"]], [["--stat=%d" % rng.choice([20, 40, 60, 100])]], [["--name-only"]], [["--raw"]], [["--numstat"]], [["--shortstat"]], [["--summary"], ["--stat"]], [["-s"]], [["--name-status"]],
                           [["--compact-summary"]], [["-p"], ["-U0"]], [["-p"], ["--color"], ["--color-moved"]], [["--raw"], ["-p"], ["--summary"]], [["-p"], ["--word-diff"]]])
    if rng.random() < 0.03:
        out.append(["-z"])
    return out


def some(rng, version, limited=True):
    """(options, settings): groups of options that belong together, in any order, and pairs of names and values. limited: there are
    path limits."""
    out, settings, kind = [], [], rng.random()
    if kind < 0.35:
        out.append(order(rng))
    elif kind < 0.85:
        out += graph(rng, version)
        if rng.random() < 0.35:
            out.append(order(rng))
        if rng.random() < 0.3:
            settings.append(("log.graphColors", rng.choice(COLOURS)))
        if rng.random() < 0.15:
            settings.append(("log.graphIndent", rng.choice(["true", "true", "false", "false", "false", "0", "maybe"])))
        out += look(rng)
    elif kind < 0.95:
        out.append(["--parents"])
        if rng.random() < 0.5:
            out.append(order(rng))
        if rng.random() < 0.6:
            out.append(rng.choice([["--oneline"], ["--format=%h %P"], [], ["--pretty=raw"]]))
    else:
        out.append(rng.choice([["--children"], ["--show-linear-break"], ["--boundary"], ["--no-graph"]]))
    if rng.random() < (0.35 if limited else 0.05):
        out.append(choice(rng))
    if rng.random() < 0.06:
        out.append(rng.choice([["--source"], ["--format=%h %S"], ["--format=%h %m"], ["--left-right"]]))
    if limited and rng.random() < 0.03:
        out.append(["--full-diff"])
    if rng.random() < 0.15:
        out.append(sides(rng, lambda: rng.choice(["HEAD", "HEAD~1", "HEAD~2", "HEAD~5"])))
    if rng.random() < 0.5:   # in any order: the last one counts
        rng.shuffle(out)
    return out, settings
