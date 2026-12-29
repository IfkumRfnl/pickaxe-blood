"""What GIT_PAGER_IN_USE changes: colours, the names of refs and dates with `auto:`, together with the settings that have a say in
them. A part of the questions of every fuzzer gets some of this, FUZZ_PAGER=0.9 of them if that is set. Most of what is drawn has
to be answered by the program itself."""
import os

from common import pick

IN_USE = [(30, "1"), (12, "true"), (3, "yes"), (3, "ON"), (3, "0"), (2, "false"), (1, ""), (1, "no"), (0.5, "2"), (0.2, "00"), (0.5, "maybe"), (0.2, " 1")]
TERMS = [(30, "xterm-256color"), (8, "xterm"), (2, "dumb"), (1, None), (1, ""), (0.5, "Dumb")]
WHEN = [(5, "auto"), (4, "always"), (3, "true"), (2, "false"), (2, "never"), (1, "Always"), (1, "NEVER"), (1, "yes"), (1, "no"), (0.5, "on"), (0.5, "1"), (0.5, "0"), (0.2, ""), (0.1, "2"), (0.1, "sometimes")]
COLOURS = ["red", "bold red", "red bold", "blue ul", "green", "brightyellow", "bright", "#ff0010", "#fA3", "#ff00", "200", "0", "7", "8", "15", "16", "255", "256", "-1", "-2", "007", "+5", "normal", "normal red", "red normal", "default",
           "default blue", "red blue", "red blue green", "reset", "reset red", "RED", "Reset", "nobold", "no-bold", "dim italic", "bold dim italic ul blink reverse strike", "no-ul nodim", "", " ", "\tred\t", "ul  reverse", "bold bold", "nonsense"]
DIFF = ["commit", "old", "new", "meta", "frag", "func", "context", "plain", "whitespace", "commit", "old", "new", "meta", "frag", "func", "context", "whitespace"]
RARE = ["oldMoved", "newMoved", "oldMovedAlternative", "newMovedDimmed", "contextBold", "newDimmed", "nothing"]
NAMES = ["branch", "remoteBranch", "tag", "stash", "HEAD", "grafted", "nothing"]


def colour(rng):
    return rng.choice(COLOURS[:16] if rng.random() < 0.6 else COLOURS)


def settings(rng):
    """[(name, value)], none for many. The same thing may be said twice, under one name or two."""
    out = []
    for chance, make in (
            (0.10, lambda: ("color.ui", pick(rng, WHEN))), (0.08, lambda: ("color.diff", pick(rng, WHEN))), (0.05, lambda: ("diff.color", pick(rng, WHEN))),
            (0.05, lambda: ("color.pager", rng.choice(["true", "false", "false", "0", "on"]))), (0.02, lambda: ("pager.color", rng.choice(["false", "true", "off"]))), (0.03, lambda: ("color.branch", rng.choice(["always", "never"]))),
            (0.12, lambda: ("log.decorate", rng.choice(["auto", "auto", "short", "full", "no", "true", "false", "0", "1", "x", "Auto"]))), (0.08, lambda: ("log.date", rng.choice(DATES))),
            (0.08, lambda: ("diff.wsErrorHighlight", rng.choice(["all", "none", "default", "old", "new", "context", "old,new", "context,old", "default,old", "old,none", "none,new", "", "x"]))),
            (0.25, lambda: ("core.whitespace", rng.choice(BLANKS))), (0.04, lambda: ("diff.colorMoved", rng.choice(["no", "false", "zebra", "default", "plain", "dimmed-zebra", "dimmed_zebra", "blocks", "true"]))),
            (0.02, lambda: ("diff.colorMovedWS", rng.choice(["no", "ignore-all-space", "allow-indentation-change", "x"])))):
        if rng.random() < chance:
            out.append(make())
    if rng.random() < 0.3:
        for _ in range(rng.choice([1, 1, 2, 3, 6])):
            out.append((rng.choice(["color.diff.", "color.diff.", "color.diff.", "diff.color."]) + rng.choice(DIFF if rng.random() < 0.95 else RARE), colour(rng)))
        if rng.random() < 0.4:   # once more under the other name
            out.append((rng.choice(["color.diff.", "diff.color."]) + out[-1][0].rpartition(".")[2], colour(rng)))
    if rng.random() < 0.12:   # whoever comes last counts for the first two, and the third only without them
        out += [(name, pick(rng, WHEN)) for name in rng.sample(["color.diff", "diff.color", "color.ui"], rng.choice([2, 3]))]
    if rng.random() < 0.2:
        out += [("color.decorate." + rng.choice(NAMES), colour(rng)) for _ in range(rng.choice([1, 1, 2, 4]))]
    rng.shuffle(out)
    return out


DATES = ["auto:short", "auto:iso", "auto:local", "auto:format:%Y %m", "auto:auto:iso", "auto:", "auto:nonsense", "auto:raw-local"]
# The rules for blanks, with their first letters for all of them.
BLANKS = ["blank-at-eol", "-blank-at-eol", "trailing-space", "-trailing-space", "blank-at-eof", "-blank-at-eof", "space-before-tab", "-space-before-tab", "indent-with-non-tab", "indent-with-non-tab,tabwidth=4", "tab-in-indent", "cr-at-eol",
          "-trailing,cr", "incomplete-line", "incomplete-line,tab-in-indent,cr-at-eol", "tabwidth=2,indent", "tabwidth=63,indent", "-space,-trail", "tabwidth=064", "tab-in-indent,indent-with-non-tab", "cr-at-eol,-blank-at-eof", ",,", "nothing"]


def attributes(rng):
    """Rules for blanks that belong to files, as lines of a .gitattributes. They count instead of core.whitespace and do not add to it."""
    if rng.random() < 0.6:
        return b""
    return b"".join(rng.choice([b"*", b"*", b"*", b"*.c", b"*.txt", b"*.h", b"*.js", b"*.md", b"src/**", b"lib/*"]) + rng.choice([b" whitespace", b" -whitespace", b" !whitespace", b" whitespace="] + [b" whitespace=" + x.encode() for x in BLANKS if " " not in x and x != "tab-in-indent,indent-with-non-tab"] * 2) + b"\n"
                    for _ in range(rng.choice([1, 1, 2, 4])))


def variables(rng):
    out = {"GIT_PAGER_IN_USE": pick(rng, IN_USE)}
    term = pick(rng, TERMS)
    if term is not None:
        out["TERM"] = term
    return out


def some(rng, chance=0.35):
    """(variables, settings): of a pager, now and then only the settings, and mostly nothing."""
    x, chance = rng.random(), float(os.environ.get("FUZZ_PAGER", chance))
    if x < chance:
        return variables(rng), settings(rng)
    return ({}, settings(rng)) if x < chance + 0.05 else ({}, [])


# What a question may say about it.
OPTIONS = [b"--color", b"--color=always", b"--color=auto", b"--color=never", b"--no-color", b"--color=Always", b"--color=x", b"--decorate", b"--decorate=auto", b"--decorate=full", b"--no-decorate", b"--date=auto:short", b"--date=auto:human", b"--date=auto:nope"]
FIELDS = [b"%C(auto)", b"%C(auto)%h", b"%C(auto)%d", b"%C(auto,blue)", b"%C(always,green)", b"%C(bold red)", b"%C(#ff0010 ul)", b"%C(reset)", b"%C(normal)", b"%C(nonsense)", b"%Cgreen", b"%Cblue", b"%Cred", b"%Creset", b"%C(", b"%Cyellow",
          b"%<(12)%C(auto)%h", b"%<(20,trunc)%C(auto)%d", b"%>>(9)%C(red)%s", b"%<(10)%C(auto)", b"%<(9)%C(red)%C(auto)%H", b"%<|(20)%C(auto)%h%C(red)", b"%+C(auto)", b"%-C(auto)", b"% C(red)", b"%-C(red)", b"%w(20,1,2)%C(auto)", b"%w(12)", b"%w()",
          b"%(decorate:prefix=,suffix=,tag=)", b"%(decorate:separator= | ,pointer=>)", b"%C(auto)%(decorate:prefix=[,suffix=])", b"%D", b"%d", b"%h", b"%H", b"%s", b"%n", b" ", b"%an", b"%b"]


# What says that ids and names have colours of their own, and what ends that.
TURNS = [b"%C(auto)"] * 4 + [b"%Cred", b"%Creset", b"%C(blue)", b"%C(normal)", b"%Cyellow", b"%C(auto,bold)", b"%C(always,red)"] + [b"%h", b"%d", b"%H", b"%D", b"x"] * 2


def format(rng):
    fields = rng.choice([FIELDS, TURNS])
    return b"--format=" + rng.choice([b"", b"", b"", b"format:", b"tformat:"]) + b"".join(rng.choice(fields) for _ in range(rng.randint(1, 9)))


def options(rng):
    """For questions with the variable: sometimes a format with colours, or a word about them."""
    out = []
    if rng.random() < 0.35:
        out.append([format(rng)])
    if rng.random() < 0.15:
        out.append([rng.choice(OPTIONS)])
    return out
