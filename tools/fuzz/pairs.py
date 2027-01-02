"""Questions in which any two options meet as often as any other two. The other generators draw each option with a chance of its own, and
two rare ones then hardly ever come together, let alone with `-n`. `compare.py fuzz --pairs` asks these."""
import gen_query
import prints

# What each can do to an answer, by kinds. A question has one of a kind, now and then two.
# An option as it is typed; NAME=VALUE behind a colon is a setting, and one in capitals a variable.
KINDS = {
    "who": """--author=A --committer=C --author=o|--invert-grep|--grep=e --grep=e --grep=E|-i --grep=a|--grep=e|--all-match --grep=[a-m]|-E --grep=i|-F --no-mailmap|--author=a --no-merges --merges|-m --first-parent --min-parents=1|--max-parents=1""",
    "when": """--skip=1 --skip=3 --since=2005-04-10 --until=2005-06-01 --since=1.day --until=now --since=1970-01-02|--skip=2""",
    "order": """--reverse --reverse --topo-order --date-order --author-date-order --graph --graph|--first-parent""",
    "tips": """--all --all --branches --tags --exclude=*a*|--all --glob=heads/* --remotes HEAD~2 HEAD~1^! HEAD~3.. HEAD~6...HEAD~2 HEAD^@ --all|--not|HEAD~4 HEAD~4|--not|HEAD~12""",
    "names": """--source|--all --parents --left-right|HEAD~4... --decorate --decorate=full --no-decorate --abbrev-commit --no-abbrev-commit --abbrev=5""",
    "letters": """--diff-filter=A --diff-filter=D --diff-filter=M --diff-filter=R --diff-filter=C|-C --diff-filter=T --diff-filter=d --diff-filter=am --diff-filter=AD --diff-filter=RM --diff-filter=D* --diff-filter=R|-M20% --diff-filter=X --diff-filter=dr""",
    "moves": """-M -M20% -M100% -C -C|-C --find-copies-harder -C20% --no-renames -l1 -l1|-C """,
    "files": """--textconv --no-textconv -a --text --pickaxe-all --pickaxe-all -i --full-diff --relative --relative=src --relative=d -R""",
    "shown": """-p -p -p --stat --stat --raw --name-only --name-status --numstat --shortstat --summary --dirstat --dirstat=files,0 --dirstat=lines,1 -p|--stat --patch-with-raw --compact-summary -s --stat=30 --stat|--summary -p|--stat|--summary --cumulative""",
    "patch": """-p|-U0 -p|-U7 -p|-w -p|-b -p|--ignore-blank-lines -p|-W -p|--word-diff -p|--color-words -p|--word-diff=porcelain -p|--word-diff-regex=. -p|--binary -p|--full-index -p|--histogram -p|--patience -p|--minimal -p|--submodule=log -p|--submodule=diff
        -p|--no-prefix -p|--src-prefix=x/ -p|--default-prefix -p|--inter-hunk-context=3 -p|-Ifoo -p|--ignore-space-at-eol -p|--ignore-cr-at-eol -p|--anchored=foo -p|--indent-heuristic -p|--no-indent-heuristic -p|--output-indicator-new=> -p|--line-prefix=| -p|-D -p|--irreversible-delete
        -p|--color|--color-moved -p|--color|--color-moved=dimmed-zebra -p|--color|--color-moved=blocks -p|--color|--color-moved=plain|--color-moved-ws=ignore-all-space -p|--color|--color-moved|--color-moved-ws=allow-indentation-change -p|--color-moved""",
    "merges": """-m -m|-p -c --cc --cc|-p --no-diff-merges --diff-merges=first-parent|-p --diff-merges=off --diff-merges=on|--stat --dd""",
    "sides": """--boundary --boundary --boundary|HEAD~4.. --boundary|HEAD~7..HEAD~1|--all --children --children --children|HEAD~5.. --ancestry-path|HEAD~5.. --ancestry-path|HEAD~12.. --ancestry-path=HEAD~3 --ancestry-path=HEAD~2|HEAD~9..
        --simplify-merges --simplify-by-decoration --simplify-by-decoration --simplify-by-decoration|HEAD~9.. --simplify-merges|HEAD~9..""",
    "walk": """--full-history --sparse --dense --show-pulls --full-history|--parents --cherry-pick|HEAD~4... --cherry-mark|HEAD~4... --right-only|HEAD~4...HEAD~1""",
    "format": """--oneline --oneline --pretty=short --pretty=fuller --pretty=raw --pretty=email --pretty=reference --format=%H --format=%h|--date=short --format=%h%x20%ad%x20%s --format=format:%h --format=%h%d --format=%h%n%b --format=%(trailers) --format=%h%n%N
        --format=%C(auto)%h%d --format=%C(red)%h%Creset --format=%aN|--date=relative --format= --format=%x00 -z -z|--format=%h -z|--name-only --format=%s%n%w(20,2,4)%b --format=%<(9,trunc)%s| --format=%m%h --format=%(describe) --format=%S|--all --notes --no-notes --date=iso --date=raw --date=human --date=format:%Y --expand-tabs=3
        --no-expand-tabs --encoding=UTF-8 --show-signature --log-size""",
    "end": """--exit-code --exit-code -q --quiet --no-patch""",
    "colour": """--color --color --color=always :color.ui=always :color.ui=always|-p :color.diff=always|-p|--stat :color.diff.new=yellow|--color|-p GIT_PAGER_IN_USE=1|TERM=xterm GIT_PAGER_IN_USE=1|TERM=xterm|-p --ws-error-highlight=all|--color|-p :core.whitespace=tab-in-indent|--color|-p""",
    "set": """:diff.colorMoved=zebra :diff.colorMoved=default|--color|-p :diff.colorMoved=blocks|--color|-p :diff.colorMoved=zebra|:diff.colorMovedWS=allow-indentation-change|--color|-p :diff.renames=copies :diff.renames=false :diff.renameLimit=1 :diff.context=0 :diff.context=5 :diff.noprefix=true :diff.mnemonicPrefix=true :diff.relative=true :diff.algorithm=histogram :diff.interHunkContext=2
        :diff.suppressBlankEmpty=true :diff.statGraphWidth=5 :diff.statNameWidth=9 :diff.submodule=log :diff.dirstat=files,0 :diff.wordRegex=[a-z]+ :diff.ignoreSubmodules=all :diff.indentHeuristic=false :diff.wsErrorHighlight=all :diff.srcPrefix=q/""",
    "log": """:log.date=short :log.date=iso :log.decorate=full :log.decorate=short :log.abbrevCommit=true :log.follow=true :log.mailmap=false   :log.diffMerges=first-parent|-m :log.diffMerges=separate|--merges|-m :log.excludeDecoration=refs/tags/* :log.showSignature=false
        :format.pretty=oneline :format.pretty=%h%x20%s :core.quotePath=false :core.abbrev=9 :core.abbrev=no :core.commitGraph=false :core.ignoreCase=true :i18n.logOutputEncoding=latin1 :notes.displayRef=refs/notes/* :grep.patternType=perl|--grep=e :grep.extendedRegexp=true|--grep=(a)""",
}


def item(text, settings, variables):
    """The arguments of one of the above; what else it says goes into the other two."""
    out = []
    for w in text.split("|"):
        if w.startswith(":"):
            settings.append(tuple(w[1:].split("=", 1)))
        elif w[:1].isupper() and "=" in w and not w.startswith("HEAD"):
            variables.update([w.split("=", 1)])
        elif w:
            out.append(w)
    return out


TABLE = {k: [x for x in v.split() if x != "|"] for k, v in KINDS.items()}


def question(maker):
    rng, repo = maker.rng, maker.repo
    needle = maker.needle()
    if rng.random() < 0.3:   # nearly every commit is a hit then, and what drops some of them shows
        needle = rng.choice([[b"-G."], [b"-G."], [b"-Se"], [b"-S[^a]", b"--pickaxe-regex"]])
    kinds, settings, variables, args = list(TABLE), [], {}, []
    for k in rng.sample(kinds, rng.choice([1, 2, 2, 2, 3, 3, 4, 5])):
        for text in rng.sample(TABLE[k], 2 if rng.random() < 0.06 else 1):
            args.append([a.encode() for a in item(text, settings, variables)])
    if rng.random() < 0.65:
        args.append([b"-n%d" % rng.choice([1, 1, 1, 2, 2, 3, 3, 5, 8, 20])])
    if rng.random() < 0.7 and not any(a.startswith((b"--format", b"--pretty", b"--oneline")) for g in args for a in g):
        args.append([b"--format=%h %s"])
    args.append(needle)
    rng.shuffle(args)
    flat = [a for g in args for a in g]
    if rng.random() < 0.3 and repo.paths:
        folders = [p.rpartition(b"/")[0] for p in repo.paths if b"/" in p]
        limits = [rng.choice(rng.choice([repo.paths, folders or repo.paths, repo.renamed or repo.paths]))]
        if rng.random() < 0.2:
            limits.append(rng.choice([b":!" + rng.choice(repo.paths), b"*.c", rng.choice(repo.paths)]))
        elif rng.random() < 0.2:
            flat.insert(0, b"--follow")
        flat += [b"--"] + [p for p in limits if b"\0" not in p]
    front = {"FUZZ_FRONT": rng.choice(["1", "99", "99"])} if settings and rng.random() < 0.6 else {}
    return gen_query.Query([a.replace(b"\0", b"") for a in flat], b"", rng.random() < 0.2, rng.random() < 0.7 or bool(front), {**variables, **prints.config_variables(settings), **front})
