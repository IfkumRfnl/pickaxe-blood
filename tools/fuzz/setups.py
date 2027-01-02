#!/usr/bin/env python3
"""Setups that generated repositories do not reach: odd places, settings, refs and outputs.

    python3 tools/fuzz/setups.py --program ./pickaxe --git /path/to/git

Each case is a shell script that makes repositories in an empty folder, and commands to compare there.
"""
import argparse, os, shutil, subprocess, sys, tempfile

BASE = """
git init -q -b main r; cd r; mkdir d
echo foo > b; git add .; c 1; echo foo > d/b; git add .; c 2; echo foo > a; git add .; c 3; echo bar > b; git add .; c 4
"""
# After this git is known, and that it trusts the repository, so nobody asks it about settings any more.
KNOWN = "git config --global safe.directory '*'; $PK log -Sfoo > /dev/null; "
MAILMAP = "echo 'Mapped <m@x> <a@example.com>' > .mailmap; git add .; c map; "

# Trees that git itself does not write: `e NAME ID [MODE]` is an entry, `t` makes a tree of some, and `h TREE` a commit.
ODD_TREES = r"""
e() { printf "${3:-100644} $1\0"; printf "$(echo $2 | sed 's/../\\x&/g')"; }; t() { git hash-object -t tree -w --stdin --literally; }
h() { n=$((n+60)); git update-ref refs/heads/main $(echo odd | GIT_AUTHOR_DATE="$n +0000" GIT_COMMITTER_DATE="$n +0000" git commit-tree $1 -p HEAD); }
a=$(git rev-parse HEAD:a); b=$(printf 'foo\nfoo\n' | git hash-object -w --stdin)
"""


def history(commits):
    """The shell script for a repository with a branch t0, t1, ... for each of these commits: its parents, by number, its date in minutes, and what is in its file `a` or `b`."""
    lines = []
    for i, (parents, minute, name, text) in enumerate(commits):
        lines += ["commit refs/heads/t%d" % i, "mark :%d" % (i + 1), "committer A <a@example.com> %d +0000" % (1700000000 + 60 * minute), "data 3", "m%d" % i]
        lines += ["%s :%d" % ("merge" if n else "from", q + 1) for n, q in enumerate(parents)] + ["M 100644 inline " + name, "data %d" % (len(text) + 1), text, ""]
    return "git init -q -b t0 r; cd r; git fast-import --quiet <<'END'\n%s\nEND\n" % "\n".join(lines)


# To find where two sides part git reads commits, some of them beyond that place. Where dates run backwards the walk ends elsewhere then.
AHEAD = history([([], 14, "f1", "0"), ([0], -3, "f2", "0"), ([1], 18, "f3", "0"), ([2], -9, "f4", "0"), ([3], -14, "f6", "0"), ([4], 23, "f23", "0"), ([5, 4], 21, "f37", "0"), ([6], -247, "f38", "0"), ([7, 5], 23, "f42", "0")])
AHEAD_BELOW = history([([], -61, "a", "1"), ([0], 18, "a", "0"), ([0], -1, "b", "1"), ([2], 1, "b", "0"), ([0, 1], 29, "b", "1"), ([3, 0], 10, "b", "0"), ([4, 3], 32, "a", "1")])
# And to know the parents of `t7^@` it reads t7, which is none of the commits to start from.
PARENTS_ALONE = history([([], -18, "f0", "0"), ([0], -2, "f1", "0"), ([0], -67, "f2", "0"), ([2, 0], -16, "f4", "0"), ([3, 1], 26, "f6", "0"), ([2], 29, "f12", "0"), ([4, 3], 6, "f13", "0"), ([6, 5], 32, "f16", "0"), ([7, 4], -84, "f17", "0"), ([8, 0], 17, "f24", "0")])


# Commits made one by one: `ci NAME SECOND f g PARENT...` with these texts in two files, and `ca NAME SECOND SECOND PARENT...` with the dates of the author and the committer.
BY_HAND = """git init -q -b main r; cd r
ci() { local n=$1 d=$2; printf "$3" > f; printf "$4" > g; git add f g; shift 4; local p=; for x; do p="$p -p $x"; done; git tag $n $(GIT_AUTHOR_DATE="17000$d +0000" GIT_COMMITTER_DATE="17000$d +0000" git commit-tree $(git write-tree) $p -m $n); }
ca() { local n=$1 a=$2 d=$3; shift 3; echo $n > f; git add f; local p=; for x; do p="$p -p $x"; done; git tag $n $(GIT_AUTHOR_DATE="$a +0000" GIT_COMMITTER_DATE="17000$d +0000" git commit-tree $(git write-tree) $p -m $n); }
"""
PACKED = "echo foo > a; git add .; c 1; git branch b; git pack-refs --all; x=$(git rev-parse HEAD); echo foo >> a; git add .; c 2; y=$(git rev-parse HEAD); p=.git/packed-refs; "


def few(looks, numbers=(1, 2, 3, 9), more=" --oneline"):
    return [look + " -n%d" % n + more for look in looks for n in numbers]


# A file that moves on one side while the other goes on under the old name, and is taken away and brought back after the merge.
MOVED = """git init -q -b main r; cd r; seq 40 | sed 's/^/foo /' > old; seq 40 | sed 's/^/bar /' > other; git add .; c 1; echo foo a >> old; git add .; c 2; git checkout -q -b side; sed -i '10a foo side' old; git add .; c 3; sed -i '20a foo side 2' old; git add .; c 4
git checkout -q main; git mv old new; sed -i 1d new; git add .; c 5; echo foo b >> new; git add .; c 6; git merge -q side -m 7; echo foo c >> new; git add .; c 8; cp new twin; echo foo t >> twin; git add .; c 9; git rm -q new; c 10; echo foo t2 >> twin; git add .; c 11
sed 2d twin > new; git add .; c 12; echo foo d >> new; git add .; c 13; """
GRAPHED = "git commit-graph write --reachable --changed-paths; "

# Two sides that meet again, and a tag in front of one of them.
SIDES = BY_HAND + "ci c0 00001 a a; ci c1 00002 b a c0; ci c2 00003 a b c0; ci c3 00004 b b c1 c2; ci c4 00005 b c c3; ci c5 00006 c c c4; git update-ref refs/heads/main c5; git tag -a -m x v2 c2; "

# A week of work, as git itself writes it down: amended, put on top of another branch, thrown away, and a stash.
WEEK = BASE + """git checkout -q -b topic HEAD~2; echo foo t > t; git add .; c t1; echo foo >> t; git add .; n=$((n+60)); GIT_COMMITTER_DATE="$n +0000" git commit -q --amend -m t2; git checkout -q main; c() { n=$((n+60)); GIT_COMMITTER_DATE="$n +0000" git "$@"; }
c merge -q topic -m merged; c reset -q --hard HEAD~1; c checkout -q topic; c rebase -q main; c checkout -q main; c merge -q --ff-only topic; echo foo s >> a; c stash -q; echo foo s2 >> b; c stash -q; c checkout -q --detach HEAD~2; git tag v1; git tag -a -m v2 v2; c checkout -q main; """
LOGS = ["-g -Sfoo " + x for x in ("", "--oneline", "-n2 -p", "main", "HEAD@{3}", "--all --oneline", "topic main HEAD --format='%h %gd %gD %gs %gn %ge'", "--oneline --date=iso", "HEAD@{now} --oneline", "main@{1} topic@{now} --oneline", "@{1} --oneline", "@{-1} --oneline", "stash -m --stat", "v1", "v2",
                                 "refs/heads/main --format=%gd", "-- a", "--grep-reflog=rebase", "--no-merges --oneline --skip=2", "-m -p", "nothing", "--reverse", "main~1", "main..topic", "HEAD@{99}", "--since=@1700000600 --oneline")]

CASES = [
    # Reflogs.
    ("a reflog", WEEK, "r", LOGS + ["main -g -Sfoo", "-g -Sfoo main -g topic --oneline", "--all -g -Sfoo", "-g -G'foo s' --oneline stash --first-parent", "-Sfoo HEAD@{2} --oneline", "-Sfoo @{-1} --oneline"]),
    ("a reflog and a date in the settings", WEEK + "git config log.date iso", "r", ["-g -Sfoo", "-g -Sfoo --oneline", "-g -Sfoo --oneline --date=short", "-g -Sfoo --oneline main@{now}"]),
    ("reflogs of a clone", WEEK + "cd ..; git clone -q r k; cd k; git checkout -q topic", "k", ["-g -Sfoo " + x for x in ("--oneline", "origin/main --oneline", "origin --oneline", "--remotes --oneline", "--all --oneline", "origin/main --format='%gd %gD'", "@{u} --oneline")]),
    ("reflogs of worktrees", WEEK + "git worktree add -q ../w topic; cd ../w; echo foo w > w; git add .; git commit -q -m w; git worktree add -q --detach ../x HEAD~1", "w", ["-g -Sfoo " + x for x in ("--oneline", "main --oneline", "topic --oneline", "--all --oneline", "main-worktree/HEAD --oneline", "HEAD@{1}")]),
    ("no reflog of HEAD, or an empty one", WEEK + "cp -r ../r ../e; rm .git/logs/HEAD; : > ../e/.git/logs/HEAD", ".", ["-C %s log -g -Sfoo --oneline%s" % (d, x) for d in "re" for x in ("", " HEAD", " main", " HEAD@{1}", " @{1}", " --all")]),
    ("no reflog at all", BASE + "git config core.logAllRefUpdates false; rm -r .git/logs", "r", ["-g -Sfoo", "-g -Sfoo main", "-g -Sfoo --all", "-g -Sfoo main@{0}", "-g -Sfoo HEAD@{now}"]),
    ("a reflog whose commits are gone", WEEK + "cp .git/logs/HEAD l; x=$(git commit-tree -m gone HEAD^{tree}); sed -i \"5,7s/^\\(.\\{41\\}\\).\\{40\\}/\\1$x/\" l; cat l l > .git/logs/HEAD; rm l .git/objects/$(echo $x | cut -c1-2)/$(echo $x | cut -c3-)", "r", LOGS[:8]),
    ("a reflog that is damaged", WEEK + "sed -i '2s/>//; 4s/> /> 0 /; 6s/^/x/; 8s/\\t.*//; 9s/ +0000//' .git/logs/HEAD; printf '%s' \"$(tail -n1 .git/logs/HEAD)\" >> .git/logs/HEAD", "r", LOGS[:8] + ["-Sfoo HEAD@{2} --oneline"]),
    ("a branch and a tag of one name, and their reflogs", WEEK + "git config core.logAllRefUpdates always; git tag topic; git update-ref refs/tags/other HEAD~1; git branch other", "r", ["-g -Sfoo --all --format='%gd %gs'", "-g -Sfoo topic", "-g -Sfoo refs/tags/topic --oneline", "-g -Sfoo --tags --format=%gd", "-g -Sfoo --branches --format=%gd"]),
    ("what leads to a commit, and to a tag", SIDES, "r", ["-G. --oneline " + x for x in ("--ancestry-path=c2 c5", "--ancestry-path=v2 c5", "--ancestry-path=v2^{} c5", "--ancestry-path=v2 c5 v2", "--ancestry-path=c4 c5 ^c1", "--ancestry-path c1..c5",
     "--ancestry-path c1...c2", "--ancestry-path c2...c4", "--ancestry-path", "--ancestry-path=c1 --ancestry-path c2..c5", "--ancestry-path=nothing c5", "--ancestry-path c5 --since=1700000003")]),
    ("what stands at the edge", SIDES, "r", ["-G. --oneline --boundary " + x for x in ("c3..c5", "-n1", "-n2", "-n1 --graph", "-n2 --graph", "-n3 --graph", "-n4 --graph", "-n2 --reverse", "--reverse c3..", "--no-merges -m", "--no-merges c1..", "c1...c2", "--left-only c1...c4",
     "--author=nobody", "--author=A -n1", "--skip=1 -n1", "--first-parent -n3", "--since=1700000004", "-n3 -- f", "-n1 -- g", "--children -n2", "--format=%m%h%d", "--format=%m%h --left-right c1...c4", "--source --all", "--follow -- f", "-p -n1")]),
    ("a merge at the edge", SIDES, "r", ["-G. --oneline --boundary " + x for x in ("--dd -n1", "--dd -n2", "--dd -n3", "-m -n2", "--cc -n2", "-c -n2", "--dd -n2 --graph", "--dd -n2 --stat", "-m -n2 -p", "--dd --reverse c3..", "--dd c3..", "-n2")]),
    # What readers with fresh eyes found: a commit that was passed over stands at the edge with the parents that git has given it, and a side that it gets too late.
    ("a skipped commit at the edge", BY_HAND + "ci r 00000 1 0; ci q 01000 1 1 r; ci p 09000 2 1 q; ci c 05000 3 1 p; rm f; git rm -q --cached f; echo x > g; git add g; git tag root $(GIT_AUTHOR_DATE='1700000500 +0000' GIT_COMMITTER_DATE='1700000500 +0000' git commit-tree $(git write-tree) -m root); "
     "ci m 09000 9 1 root r; ci d 05000 10 1 m", "r", ["%s ! -G. --boundary --skip=%d %s --format=%%m%%s:%%p %s -- f" % (w, n, k, x) for w in ("", "PICKAXE_WAY=newest", "PICKAXE_WAY=direct") for n in (1, 2) for k in ("--parents", "--children", "--graph", "") for x in ("c p", "d m")]),
    ("sides of histories that have nothing in common, backwards", BY_HAND + "ci root 00000 1 0; ci p 09000 2 0 root; ci l 05000 3 0 p; ci C 10000 4 0 p; ci u 00000 5 5", "r",
     ["%s ! --left-right --format=%%m%%s -G. l...u C %s" % (w, x) for w in ("", "PICKAXE_WAY=newest", "PICKAXE_WAY=direct", "PICKAXE_WAY=index") for x in ("-n2 --reverse", "-n1 --skip=1 --reverse", "-n2 --reverse --boundary", "-n2 --reverse -- f", "-n2 --reverse --author=A", "--reverse", "-n2")]),
    ("one side that nobody wants, and its edge", BY_HAND + "ci base 00000 1 0; ci l1 00100 2 0 base; ci l2 00200 3 0 l1; ci x 00300 5 0 l1; ci r1 00400 7 0 base; ci r2 00500 8 0 r1", "r",
     ["-G. --boundary %s %s --format=%%m%%s l2...r2 x" % (s, k) for s in ("--right-only", "--left-only") for k in ("", "--graph", "--reverse", "--children", "--parents")]),
    ("a commit at the edge that was compared with another parent before", BY_HAND + "ci p0 00000 0 1; ci p1 00100 1 1 p0; ci X 00200 x 1 p1; ci p2 00300 side 1 p0; ci M 00400 merged 1 p1 p2; ci c 00500 'merged c' 1 M; ci d 00600 'merged c d' 1 c; ci e 00700 'merged c d e' 1 d", "r",
     ["%s ! --first-parent --boundary %s %s --format=%%m%%s%%n%%p -p -G. ^X e -- f" % (w, k, n) for w in ("", "PICKAXE_WAY=direct", "PICKAXE_WAY=direct PICKAXE_BATCH=1") for k in ("--parents", "--children", "") for n in ("-n1", "-n2", "-n3", "-n1 --skip=1", "")]),
    ("one release after the other", SIDES + "git branch r1 c1; git branch r3 c3; git update-ref refs/stash c4; git update-ref refs/other/x c2; git tag -d v2 c0 c1 c2 c3 c4 c5; ", "r", ["-G. --oneline --simplify-by-decoration " + x for x in ("", "-p", "--graph", "--boundary r1..",
     "-- f", "-- g", "--first-parent", "-n1 --stat", "--reverse", "refs/stash", "--all --children", "--format=%h%d%p")]),
    ("one release after the other, where a shallow clone ends", SIDES + "git tag -d v2 c0 c1 c2 c3 c4 c5; git clone -q --depth 3 file://$PWD ../s; ", "s", ["-G. --oneline --simplify-by-decoration --decorate", "-G. --simplify-by-decoration --graph", "-G. --boundary -n1", "-G. --children"]),
    ("a graph that asks what the messages say", SIDES, "r", ["-G. --oneline --graph " + x for x in ("--grep=c[135]", "--grep=c[024]", "--grep=c0 --grep=c5", "--invert-grep --grep=c3", "--grep=c[135] -n1", "--grep=c[0-3] -n2 --skip=1", "--grep=c[134] --boundary c0..", "--grep=c[14] -- f", "--grep=c[05] --first-parent -- f", "--author=nobody", "--grep=c[135] -p", "--grep=c[135] --exit-code", "--grep=c3 -m")]
     + ["-G. --oneline --parents --grep=c[35] -- f", "-G. --oneline --author=nobody --exit-code", "-G. --oneline --grep=c[01] --exit-code", "-G. --oneline --graph --left-right c1...c2", "-G. --graph -m -p c3", "-G. --graph --cc c3", "-G. --graph --follow -- f", "-G. --oneline --parents --follow --grep=c[135] -- f"]),
    ("a parent that has lost its own parents by then", BY_HAND + "ci c0 00001 a a; ci a 00002 a b c0; ci b 00003 a c c0; ci m 00009 a d a b; ci c 00005 b d m; git update-ref refs/heads/main c; ", "r", ["-G. --oneline --parents --full-history %s c m -- f" % x for x in ("--grep=[mc]", "--grep=c", "", "--grep=[mc] -n1", "--grep=m --grep=c --graph")]),
    ("who comes after whom", SIDES, "r", ["-G. --children " + x for x in ("", "--oneline", "--pretty=raw", "--abbrev-commit --color=always", "--oneline -- f", "--oneline c0..c4", "--oneline --parents", "--oneline --graph", "--reverse -n2 --abbrev=6 --oneline", "--format=%h")]),
    # What readers with fresh eyes found: the walk.
    ("all parents of a merge that changes nothing", BY_HAND + "ci A 00000 a 1; ci S 00100 foo 1 A; ci M 00200 a 1 A S; ci T 00300 a 2 M; git commit-graph write --reachable --changed-paths", "r", ["-Sfoo --oneline --full-history T -- f", "-Sfoo --oneline --full-history --sparse T -- f"]),
    ("commits that count though they change nothing", BY_HAND + "ci A 00000 foo 1; ci B 00100 foo 2 A; ci C 00200 foo 3 B; git commit-graph write --reachable --changed-paths", "r", ["-Sfoo --oneline --sparse --skip=2 C -- f", "-Sfoo --oneline --sparse --reverse -n2 C -- f"]),
    ("a tag whose commit is read late", BY_HAND + "ci G0 00000 'a\\n' 1; ci G 00100 'b\\n' 1 G0; ci X 00150 'a\\nfoo\\n' 1 G0; ci P 00200 'c\\n' 1 G; ci A 00300 'd\\n' 1 P; ci B 00400 'b\\n' 1 X G; git tag -a -m v1 v1 P", "r",
        ["-Sfoo --oneline %s -- f" % x for x in ("^A v1 B", "A..v1 B", "^A P B", "'^A' 'v1^{}' B", "^A v1~0 B", "^A --tags", "--not A --not --tags", "'v1^!' B")]),
    ("a merge that git takes for a commit with one parent", BY_HAND + "ci A 00000 a 1; ci B 00100 b 1 A; ci M 00200 b foo A B", "r", ["-Sfoo --oneline %s --full-diff M -- f" % x for x in ("--sparse", "--show-pulls", "--first-parent --sparse")] + ["-S1 --format=%s --show-pulls --exit-code --reverse M -- f"]),
    ("the name that a commit is reached from", BY_HAND + "ci X 00000 foo 1; ci b1 00100 foo 1 X; ci b2 00200 foo 1 X; git commit-graph write --reachable", "r", ["-Sfoo --oneline --source %s b2 b1" % x for x in ("--topo-order", "--graph", "", "--topo-order --first-parent")]),
    ("a commit that is reached from no name", BY_HAND + "ci C 00000 foo 1; ci X 00100 a 1 C; ci A 00200 foo 2 C; ci K 00300 a 2 A; ci B 00400 a 3 X A; ci M 00500 foo 3 K B; git commit-graph write --reachable", "r", ["-G. --first-parent %s M" % x for x in ("--graph --format=%S", "--topo-order --format=%S", "--graph --source --oneline", "--format=%S", "--parents --format=%S")] + ["-G. --graph --format=%S M"]),
    ("an order by numbers", BY_HAND + "ca c0 1699999785 00000; ca c1 1699999794 00010; ca c5 1699999844 00050; ca c6 1700000110 00060 c1 c5; ca c7 1699999817 00070 c6 c0; ca c9 1699999952 00090; ca c12 1700000006 00120; ca c13 1700000293 00130 c12 c6 c1; git commit-graph write --reachable", "r",
        ["-G. --format=%s --author-date-order --first-parent c9 c13 ^c7", "-G. --format=%s --author-date-order c9 c13 ^c7"]),
    ("generation numbers that contradict the parents", BY_HAND + "cl() { local n=$1 d=$2; shift 2; echo $n foo >> f; git add f; git tag $n $({ echo tree $(git write-tree); for x; do echo parent $(git rev-parse $x); done; echo \"author A <a@x> $d +0000\"; echo \"committer A <a@x> $d +0000\"; echo; echo $n; } | git hash-object -t commit -w --stdin); }; cl Q 17179091397; cl P 17179091396 Q; cl C 17179004996 P; cl D 17178918596 C; git commit-graph write --reachable --changed-paths; cl T 17178818596 D", "r",
        ["-Sfoo --format=%%s %s T P -- f" % x for x in ("--topo-order", "--date-order", "--graph", "--parents --topo-order", "--topo-order --reverse", "--topo-order --skip=1", "--topo-order -n3", "--topo-order --first-parent")] + ["-Sfoo --format=%s --topo-order T P"]),
    ("sides that part nowhere", BY_HAND + "ci x 00300 foo 1; ci y 00100 'foo\\nfoo' 1 x; ci z 00200 a foo", "r", ["-Sfoo --format=%s%m y...z x", "-Sfoo --left-right --oneline y...z x", "-Sfoo --left-right --oneline --reverse y...z x", "-Sfoo --format=%s%m --graph y...z x"]),
    ("a hit before a commit that the first look cannot settle, backwards", BASE + "echo '*.up diff=up' > .git/info/attributes; git config diff.up.textconv cat; for i in 1 2 3 4 5; do echo foo $i >> a.txt; test $i = 3 && echo bar > x.up; git add .; c $((i + 90)); done", "r",
        ["%s --reverse --full-diff %s --format=%%s -- a.txt" % (x, n) for x in ("-Sfoo", "-Gfoo -p", "-Sfoo -C -C --no-textconv", "-Sfoo --diff-filter=M") for n in ("-n5", "-n4", "-n2", "-n5 --skip=1")] + ["-Sfoo --full-diff -n5 --format=%s -- a.txt"]),
    # Filters.
    *[("a doubtful pattern and a mailmap" + how, BASE + MAILMAP + more, "r", ["-Sfoo --format=%%h %s --author=$'%s\nzz'" % (m, w) for m in ("", "--mailmap", "--no-mailmap") for w in ("a@example.com", "m@x")]) for how, more in (("", ""), (", which nobody wants", "git config log.mailmap false"))],
    ("letters behind a star, and all letters", BASE, "r", ["-Sfoo --format=%s " + x for x in ("'--diff-filter=A*M'", "--diff-filter=A '--diff-filter=*M'", "--diff-filter=acdmrtuxb", "--diff-filter=acd --diff-filter=mrtuxb", "--diff-filter=Aa", "-n1 '--diff-filter=A*M'")]),
    ("converted files, all files of a hit and a filter", BASE + "git config diff.up.textconv 'tr a-z A-Z <'; echo '*.c diff=up' > .git/info/attributes; echo one > a.c; git add .; c 5; echo foo >> a.c; echo x > new; git add .; c 6", "r",
        ["-SFOO --pickaxe-all --diff-filter=%s %s --oneline" % (f, x) for f in "AMD" for x in ("--name-status", "--stat", "", "-p")]),
    ("names that a whole patch is made for", BASE + "git config diff.x.xfuncname '('; echo 'a diff=x' > .git/info/attributes", "r", ["-Sfoo --oneline --raw -w", "-Sfoo --oneline --name-only -w --word-diff-regex='('", "-Sfoo --oneline --name-only -b"]),
    ("a merge with too many files", BASE + "git config diff.renameLimit 1; printf 'one\\ntwo\\nthree\\n' > p; printf 'four\\nfive\\nsix\\n' > q; git add .; c 5; git checkout -q -b side; echo s > s; git add .; c 6; git checkout -q main; git rm -q p q; "
        "printf 'one\\ntwo\\n3 foo\\n' > r; printf 'four\\nfive\\n6 foo\\n' > t; git add .; c 7; git merge -q --no-ff -m merge side", "r", ["-Sfoo -m --merges --oneline", "-Sfoo -m --oneline", "-Sfoo -m --oneline -n1", "-Snothing -m --merges"]),
    # Refs.
    ("a linked worktree that is none any more", BASE + "git worktree add -q --detach ../w; cd ../w; echo foo >> a; git add .; c 5; cd ../r; rm .git/worktrees/w/gitdir", "r", ["-Sfoo --all --format=%s", "-Sfoo --format=%s"]),
    ("a branch that only a worktree has", BASE + "git worktree add -q --detach ../w; cd ../w; echo foo >> a; git add .; c 5; mkdir -p ../r/.git/worktrees/w/refs/heads ../r/.git/worktrees/w/refs/bisect; git rev-parse HEAD > ../r/.git/worktrees/w/refs/heads/odd; "
        "git checkout -q --detach HEAD~2; git rev-parse HEAD~1 > ../r/.git/worktrees/w/refs/bisect/bad", "w", ["-Sfoo --all --format=%s%d", "-Sfoo --format=%s --decorate"]),
    *[("packed refs with " + what, "git init -q -b main r; cd r; " + PACKED + how, "r", ["-Sfoo --format=%s%d", "-Sfoo --all --format=%s", "-Sfoo --format=%s b"]) for what, how in (
        ("a remark", "echo '# a remark' >> $p"), ("another first line", "sed -i.old '1s/.*/# foo/' $p"), ("no first line", "sed -i.old 1d $p"), ("two ends for one tag", "echo ^$x >> $p; echo ^$x >> $p"), ("one name twice", "echo $y refs/heads/b >> $p"),
        ("a HEAD", "echo $y HEAD >> $p"), ("an empty line", "echo >> $p; echo $y refs/heads/x >> $p"), ("a tab", "printf \"$y\\trefs/heads/x\\n\" >> $p"))],
    ("a tag without a name", BASE + "t=$(printf 'object %s\\ntype commit\\n\\nm\\n' $(git rev-parse HEAD) | git hash-object --literally -t tag -w --stdin); echo $t > .git/refs/tags/t", "r", ["-Sfoo --format=%s%d", "-Sfoo --format=%s t", "-Sfoo --format=%s --all"]),
    *[("a setting that git stops at", BASE + "git config core.%s maybe" % x, "r", ["-Sfoo --format=%s"]) for x in ("fsyncObjectFiles", "preferSymlinkRefs")],
    ("a value that git stops at", BASE, "r", ["! -c core.fsyncObjectFiles=maybe log -Sfoo", "! -c core.preferSymlinkRefs=maybe log -Sfoo", "GIT_NO_LAZY_FETCH=maybe ! -Sfoo", "GIT_NO_LAZY_FETCH=1 ! -Sfoo"]),
    *[("a file that is followed" + how, MOVED + graph, "r", ["%s --format=%%s --follow %s -- %s" % (look, more, name) for look in ("-Sfoo", "-Gfoo", "-G^bar") for name in ("new", "twin", "old", "gone") for more in ("--name-status", "-p", "-n3 --summary", "--reverse", "--skip=2", "--first-parent --raw", "side main")]
        + ["-Sfoo --follow new", "-Sfoo --follow -- new twin", "-Sfoo --follow", "-Sfoo --follow -- .", "-Sfoo --no-follow --oneline -- new"]) for how, graph in (("", ""), (", with filters", GRAPHED))],
    ("a file that is followed because of the settings", MOVED + "git config log.follow true", "r", ["-Sfoo --name-status -- new", "-Sfoo --no-follow -- new", "-Sfoo -- new twin", "-Sfoo --oneline", "-Sfoo -- ':(exclude)new'", "-Sfoo -- '*w'", "-Sfoo -- ':(icase)NEW'"]),
    # The last pair of a file that is gone is the move and the others are copies, unless -S has left one of them out.
    *[("several copies of one file" + how, "git init -q -b main r; cd r; seq 30 > a; echo foo >> a; git add .; c 1; sed 1d a > b; echo foo >> b; sed 2d a > c; echo foo >> c; sed 3d a > d; %s git rm -q a; git add .; c 2; cp b e; echo foo >> b; git add .; c 3; cp c f; git add .; c 4; echo x > g; cp c h; sed -i /foo/d h; git add .; c 5" % more, "r",
        ["-Sfoo --format=%s " + x for x in ("-C --name-status", "-C -p --stat --summary", "-C --raw --pickaxe-all", "-C --diff-filter=R --raw", "-C --diff-filter=C --raw", "-C -C --name-status", "-C -C -n1 --summary", "-C -C -p", "--find-copies-harder --numstat", "-C100% --raw", "-C -M --raw", "-C -C -M --raw", "--name-status")])
        for how, more in ((", one of which is no hit", ""), (", all of them hits", "echo foo >> d;"))],
    ("copies because of the settings", BASE + "git config diff.renames copies; cp a e; echo x >> a; git add .; c 5; cp b f; git add .; c 6", "r", ["-Sfoo --name-status", "-Sfoo -C --name-status", "-Sfoo -M --raw", "-Sfoo --no-renames --raw", "-Gfoo -p"]),
    ("too many files for copies", BASE + "git config diff.renameLimit 2; for i in 1 2 3 4 5 6 7; do seq $i 40 > m$i; done; echo foo >> m1; git add .; c add; seq 2 41 > n; seq 3 41 > o; echo foo >> m1; git add .; c copy", "r", [x + y for x in ("-Sfoo", "-S41", "-Snothing") for y in (" -C --raw", " -C -C --raw", " -C -C -n1", " -C -C -n9 --oneline", " --reverse -C -C")]),
    ("all sides of a merge that changes nothing for the first", "git init -q -b main r; cd r; mkdir a; echo 1 > a/x; echo 1 > b; git add .; c 1; git checkout -q -b side; echo 1 2 > a/x; git add .; c 2; echo 1 > a/x; git add .; c 3; git checkout -q main; echo 2 > b; git add .; c 4; git merge -q side -m 5; for i in 1 2 3; do echo $i >> b; git add .; c 6; done; git commit-graph write --reachable --changed-paths", "r",
        ["-S1 --full-history --oneline -- a", "-S2 --full-history --format=%s -- a/x", "-S2 --full-history -n1 --format=%s -- a", "-S1 --full-history --first-parent --format=%s -- a", "-S1 --oneline -- a"]),
    ("a filter for letters and converted files", BASE + "git config diff.up.textconv 'tr a-z A-Z <'; echo '*.t diff=up' > .gitattributes; git add .; c 5; echo foo > x.t; git add .; c 6; echo foo 2 >> x.t; echo new > y; git add .; c 7; git mv x.t z.t; git add .; c 8", "r",
        ["-GFOO --pickaxe-all --diff-filter=%s --format=%%s%s" % (f, how) for f in "AMRd" for how in ("", " --raw", " -p", " -n1")]),
    ("a pattern for words that is none, and no patch", BASE, "r", ["-Sfoo -w '--color-words=*' --name-status", "-Sfoo '--color-words=*' --name-status", "-Sfoo -w --word-diff-regex='(' --raw", "-Sfoo -w '--color-words=*' --stat"]),
    ("the exit code after a first look at one file", BASE + "for i in 1 2 3; do echo foo $i >> a; git add .; c 9; done", "r", ["-Sfoo --exit-code --oneline -- a", "-S1 --exit-code --oneline -- a", "-Sfoo --exit-code --oneline -- d"]),
    ("plain", BASE, "r", ["-Sfoo", "-Gfoo -- d", "-Sfoo --all --oneline"]),
    ("dot-bare", BASE + MAILMAP + "cd ..; git clone -q --bare r x/.bare; echo 'gitdir: ./.bare' > x/.git; mkdir -p x/d", "x", ["-Sfoo --format='%h %aN'"]),
    ("dot-bare, below", BASE + "cd ..; git clone -q --bare r x/.bare; echo 'gitdir: ./.bare' > x/.git; mkdir -p x/d", "x/d", ["-Sfoo -- a", "-Sfoo -- b"]),
    ("options behind a path", BASE, "r", ["-Sfoo HEAD d", "HEAD d -Sfoo", "HEAD -Sfoo d", "-Sfoo d --decorate", "d -Sfoo --oneline", "-Sfoo d --all"]),
    ("two sides with a path", BASE + "git branch side HEAD~2; git checkout -q side; echo foo > d/c; git add .; c 5; git merge -q main -m m; echo foo2 >> d/c; git add .; c 6", "r", ["-Sfoo main...side -- d", "-Sfoo main...side"]),
    *[("two sides that are read ahead of the walk" + how, AHEAD + graph, "r", ["-G. --format=%s t8...t7 --since=1700000300", "-G. --format=%s%m t7...t8 --since=1700000300", "-G. --format=%s t8...t7 ^t5", "-G. --format=%s t5...t7 ^t2"]) for how, graph in (("", ""), (", with a graph", "git commit-graph write --reachable"))],
    *[("two sides that are read ahead of the walk, and a path" + how, AHEAD_BELOW + graph, "r", ["-G. --format=%s t5...t6 -- a", "-G. --format=%s t6...t5 -- a b", "-G. --format=%s t5...t6 -- b"]) for how, graph in (("", ""), (", with a graph", "git commit-graph write --reachable --changed-paths"))],
    ("an order over one side, and a graph of the older half", BASE + "for i in $(seq 10 40); do echo word$i > f$i; git add .; c w$i; if [ $i = 20 ]; then git commit-graph write --reachable; fi; done; git repack -adq", "r",
        ["-Sword%d --format=%%s %s" % (n, how) for n in (11, 15, 24, 38) for how in ("--right-only --topo-order", "--right-only --date-order -n3", "--cherry-pick --topo-order")]),
    ("the parents of a commit without it", PARENTS_ALONE, "r", ["-G. --format=%s t7^@ ^t9", "-G. --format=%s ^t9 t7^@", "-G. --format=%s t7^@", "! -G. --format=%s 't7^!'", "-G. --format=%s t7^-2 ^t2", "! -G. --format=%s '^t7^!' t9"]),
    ("what git takes for the parents of a commit", BASE, "r", ["-G. --format=%s '^@~1^@'", "-G. --format=%s '^@~1^@' HEAD", "-G. --format=%s '^@^@' HEAD", "! -G. --format=%s '^HEAD~1^@' HEAD", "! -G. --format=%s '^@~1^!' HEAD", "! -G. --format=%s '@^@'", "-G. --format=%s '^@^-' HEAD"]),
    ("doubtful commits and -z", BASE + "printf 'x\\303\\251\\n' > u; git add .; c 5; printf 'x\\303\\251\\ny\\n' > v; git add .; c 6", "r", ["LC_ALL=en_US.UTF-8 ! -Gx. -z", "LC_ALL=en_US.UTF-8 ! -Gx. -z --oneline", "LC_ALL=en_US.UTF-8 ! -Gx.", "LC_ALL=en_US.UTF-8 ! -G'\u00e9?'", "LC_ALL=C.UTF-8 ! -G'\u00e9?'", "LC_ALL=C ! -G'\u00e9?'", "LC_ALL=en_US.UTF-8 ! -G'(\u00e9y)*'"]),
    ("a branch whose commit is gone", BASE + "cd ..; git clone -q --bare r b.git; git -C b.git update-ref refs/heads/main HEAD~1; cd b.git; "
        "x=$(echo gone | git commit-tree HEAD^{tree} -p HEAD); mkdir -p refs/heads; echo $x > refs/heads/gone; rm -f objects/$(echo $x | cut -c1-2)/$(echo $x | cut -c3-)", "b.git", ["-Sfoo refs/heads/gone", "-Gfoo refs/heads/gone --oneline", "-Sfoo refs/heads/main"]),
    ("too many files, another likeness", BASE + "git config diff.renameLimit 2; for i in 1 2 3 4 5; do echo foo$i > m$i; done; git add .; c add; for i in 1 2 3 4 5; do echo foo $i x > n$i; rm m$i; done; git add -A; c move", "r",
        ["-Gfoo --oneline", "-Gfoo --find-renames=30 --oneline", "-Sfoo --find-renames=90"]),
    ("-i and an escape character", BASE + "printf 'lat\\351in\\n\\033[31m x\\n' > u; git add .; c 5; printf '\\033[31m x\\n' > v; git add .; c 6; printf '\\033\\305\\277\\n' > w; git add .; c 7", "r",
        ["LC_ALL=en_US.UTF-8 ! -S$'\\033[31m' -i --format=%s", "-S$'\\033s' -i --format=%s", "-S$'\\033[31M' --format=%s", "LC_ALL=C ! -S$'\\033[31M' -i --format=%s"]),
    ("a commit without a message among others", BASE + "echo foo >> b; git add .; x=$(printf 'tree %s\\nparent %s\\nauthor A <a@example.com> 1700000900 +0000\\ncommitter C <\\nWIP: x\\n' $(git write-tree) $(git rev-parse HEAD) | git hash-object -t commit -w --stdin --literally); git reset -q --soft $x; for i in 1 2 3; do echo foo >> b; git add .; c 'a message that is long enough'$i; done", "r",
        ["PICKAXE_PRINT=1 ! -Sfoo --format=%B", "PICKAXE_BATCH=1 ! -Gfoo --format=%B", "-Sfoo -n40 --format=%B", "PICKAXE_PRINT=1 ! -Sfoo --format=%s"]),
    ("few hits, and git leaves some out", BASE + "for i in $(seq 40); do echo foo >> b; git add .; GIT_AUTHOR_NAME=Bob c more$i; done", "r",
        ["-Sfoo -n1 --author=A", "-Sfoo -n2 --grep=2$ --stat", "-Sfoo -n1 --diff-filter=A --oneline", "-Gfoo -n3 --diff-filter=A -p", "-Sfoo -n2 --author=A -- a d", "-Sfoo -n1 -p"]),
    ("too many files before the last hit, and behind it", BASE + "git config diff.renameLimit 2; for i in 1 2 3 4 5; do echo bar$i > m$i; done; git add .; c add; for i in 1 2 3 4 5; do echo bar$i x y z > n$i; rm m$i; done; git add -A; c move; "
        "echo foo >> b; git add .; c 9", "r",
        ["-Sfoo -n1", "-Sfoo -n2 --oneline", "-Sfoo -n1 -p", "-Sfoo -n2 --stat", "-Gfoo -n2 --oneline", "-Sfoo --oneline", "PICKAXE_GLANCE=1 PICKAXE_LOOK=1 PICKAXE_BET=1 ! -Sfoo -n2 --oneline", "PICKAXE_WAY=newest PICKAXE_LOOK=1 PICKAXE_HEAVY=1 ! -Sfoo -n2 --oneline"]),
    ("what is gone lies behind the last hit", BASE + "for i in 1 2 3 4 5 6; do echo foo$i >> b; git add .; c more$i; done; x=$(git rev-parse HEAD~4); y=$(git rev-parse HEAD~3^{tree}); rm -f .git/objects/$(echo $x | cut -c1-2)/$(echo $x | cut -c3-)", "r",
        ["-Sfoo -n1 --oneline", "-Sfoo -n2 --oneline", "-Sfoo -n3 --oneline", "-Sfoo -n4 --oneline", "-Sfoo -n5 --oneline", "-Gfoo -n2 -p", "-Sfoo -n1 -- b", "PICKAXE_WAY=newest ! -Sfoo -n5 --oneline"]),
    ("a tree is gone behind the last hit", BASE + "for i in 1 2 3 4 5 6; do echo foo$i >> d/b; git add .; c more$i; done; y=$(git rev-parse HEAD~3^{tree}); rm -f .git/objects/$(echo $y | cut -c1-2)/$(echo $y | cut -c3-)", "r",
        ["-Sfoo -n1 --oneline", "-Sfoo -n2 --oneline", "-Sfoo -n3 --oneline", "-Sfoo -n4 --oneline", "-Sfoo -n1 --oneline -- d", "-Sfoo -n3 --oneline -- d"]),
    ("a submodule with the id of a file", BASE + "git update-index --add --cacheinfo 160000,$(git rev-parse HEAD:a),s; c link; git rm -q --cached a; c gone; git update-index --cacheinfo 100644,$(git rev-parse HEAD:d/b),s; c file", "r",
        ["-SSubproject", "-SSubproject -n1 -p", "-Gcommit --stat", "-Sfoo --raw", "-Sfoo -p -- s", "-GSub -n1 -- s d"]),
    ("whole folders come and go", BASE + "mkdir -p x/y/z q; for i in $(seq 80); do echo line $i > x/y/f$i; echo other $i > x/y/z/g$i; done; echo foo > x/y/z/zz; git add .; c came; git rm -qr x; c went; echo '*.txt -diff' > .gitattributes; echo foo > q/a.txt; git add .; c attributes; "
        "mkdir w; echo foo > w/a.txt; printf 'foo\\0' > w/b; git add .; c binary; mkdir v; echo foo > v/c; git add .; c plain; git mv v u; c moved; mkdir t; cp u/c t/c; git rm -qr w; git add .; c 'came and went'", "r",
        [look + " -n%d --oneline" % n for look in ("-Sfoo", "-Gfoo", "-Gfoo --no-renames", "-Gfoo -a") for n in (1, 2, 3, 4, 9)] + ["-Sother -n2 --oneline", "-Gother -n1 --name-only", "PICKAXE_HEAVY=1 PICKAXE_WAY=newest ! -Gfoo -n9 --oneline"]),
    ("one folder at two places, where another rule holds", BASE + "echo 'q1/** -diff' > .gitattributes; git add .; c rules; mkdir -p q2/in; echo foo > q2/in/f; echo bar > q2/in/g; git add .; c counts; cp -r q2 q1; git add .; c 'does not'; "
        "mkdir q3; printf 'foo\\0' > q3/a; git add .; c binary; echo 'q4/** diff' >> .gitattributes; git add .; c text; cp -r q3 q4; git add .; c 'a text here'; cp -r q3 q5; git add .; c 'and not here'", "r",
        ["-Gfoo -n%d --oneline" % n for n in (1, 2, 3)] + ["-Sfoo -n2 --oneline", "-Gbar -n1 --oneline"]),
    ("a rule for a file that changes", BASE + "echo 'b -diff' > .gitattributes; echo 'a diff' >> .gitattributes; git add .; c rules; for i in 1 2 3; do echo foo$i >> a; printf 'x\\0' >> a; git add .; c a$i; echo foo$i >> b; echo foo$i >> d/b; git add .; c both$i; git checkout -q HEAD~1 d; echo foo$i x >> b; git add .; c b$i; done", "r",
        [look + " -n%d --oneline" % n for look in ("-Gfoo", "-Gfoo -a", "-Sfoo") for n in (1, 2, 4, 9)] + ["-Gfoo -n2 --oneline -- b a", "-Gfoo -n2 -p"]),
    ("rules that are not understood", BASE + "printf '\"some file\" text\\nt -diff\\nu diff\\n' > .gitattributes; echo one > t; printf 'a\\0b' > bin; printf 'a\\0b' > u; git add .; c base; echo foo >> t; git add .; c 'not a text'; printf 'a\\0c' > bin; git add .; c 'a binary'; "
        "printf 'foo\\0' > u; git add .; c 'a text'; printf 'a\\0d' > bin; git add .; c 'a binary again'", "r", ["-Gfoo -n1 --oneline", "-Gfoo -n2 --oneline", "-Gfoo -n9 --oneline", "-Sfoo -n2 --oneline", "PICKAXE_HEAVY=1 PICKAXE_WAY=newest ! -Gfoo -n2 --oneline"]),
    ("an old merge, a limit in time and first parents", """git init -q -b main r; cd r
mk() { n=$1; d=$((1700000000+$2)); shift 2; b=$(echo "word $n" | git hash-object -w --stdin); t=$(printf "100644 blob $b\\tf\\n" | git mktree); p=; for q; do p="$p -p $q"; done
    git tag $n $(echo $n | GIT_AUTHOR_DATE="@$d +0000" GIT_COMMITTER_DATE="@$d +0000" git commit-tree $t $p); }
mk Z 1; mk X 5; mk R 60; mk Q 80 R; mk P2 90 Q; mk M 10 X P2; mk C 120 M; mk B 100 Q; git update-ref HEAD B""", "r",
        ["--first-parent --since=@1700000050 -Sword -n5 --format=%s ^Z B C", "--first-parent --since=@1700000050 -Sword -n5 --format=%s ^Z B C -- f", "--since=@1700000050 -Sword -n5 --format=%s ^Z B C", "--first-parent --since=@1700000050 -Sword --format=%s ^Z B C"]),
    ("a converter for files that are called binary", BASE + "git config core.autocrlf false; echo '*.csv diff=csv' > .gitattributes; git config diff.csv.binary true; git config diff.csv.textconv 'tr -d \"\\r\" <'; (seq 9; echo foo) | sed 's/$/\\r/' > a.csv; git add .; c 5; "
        "(seq 7; echo foo; echo new line; echo foot) | sed 's/$/\\r/' > b.csv; git rm -q a.csv; git add .; c 6", "r", ["-S7", "-S7 -n1", "-S7 -n1 --name-status", "-G7 --stat"]),
    ("a mailmap that is a link, and no hit", BASE + "ln -s b .mailmap", "r", ["-Snohit -n1", "-Snohit", "-Sfoo -n1", "-Gnohit -n3"]),
    ("a mailmap that is a folder, and no hit", BASE + "git config mailmap.blob HEAD", "r", ["-Snohit -n1", "-Snohit"]),
    ("the reader goes early", BASE + "for i in $(seq 60); do echo foo >> b; git add .; c more$i; done", "r",
        ["-Sfoo --oneline | head -2", "-Sfoo -p | head -30", "-Gfoo --format=%s | head -1", "-Sfoo -n30 --oneline | head -3"]),
    ("git shows some hits each", BASE + "for i in $(seq 9); do echo foo >> b; git add .; c more$i; done", "r",
        ["-Sfoo -p", "-Sfoo -p -z", "-Sfoo -n5 --stat --format=%h", "-Sfoo -n5 --name-only --pretty=format:%h", "-Sfoo -p -s --pretty=format:", "-Sfoo -n3 --raw --pretty=format:", "-Sfoo -n7 -p --oneline", "-Sfoo --reverse -n5 --stat", "-Sfoo --numstat --pretty=raw"]),
    ("core.bare", BASE + "echo '* -diff' > .gitattributes; git config core.bare true", "r/d", ["-Sfoo -- b", "-Sfoo -- d/b", "-Gfoo"]),
    ("core.worktree", BASE + MAILMAP + "mkdir ../else; git config core.worktree \"$PWD/../else\"", "r/d", ["-Sfoo -- b", "-Sfoo --format=%aN"]),
    ("core.worktree here", BASE + "git config core.worktree ..", "r/d", ["-Sfoo -- b"]),
    ("inside .git", BASE + MAILMAP + "echo '* -diff' > .git/.gitattributes", "r/.git", ["-Sfoo --format=%aN", "-Gfoo"]),
    ("linked worktree", BASE + "git worktree add -q ../w HEAD~1 -b w", "w/d", ["-Sfoo -- b", "-Sfoo --all --format=%h%d"]),
    ("linked worktree of a bare one", BASE + "cd ..; git clone -q --bare r b.git; git -C b.git worktree add -q ../w", "w/d", ["-Sfoo -- b", "-Sfoo --format=%aN"]),
    ("submodule", BASE + "cd ..; git init -q sup; cd sup; git -c protocol.file.allow=always submodule -q add ../r s; c 1; cd s; git checkout -q HEAD~1; cd ..; git add .; c 2", "sup",
        ["-SSubproject", "-GSubproject -- s"]),
    ("submodule, within", BASE + "cd ..; git init -q sup; cd sup; git -c protocol.file.allow=always submodule -q add ../r s; c 1", "sup/s", ["-Sfoo"]),
    ("submodule ignored", BASE + "cd ..; git init -q sup; cd sup; git -c protocol.file.allow=always submodule -q add ../r s; c 1; git config -f .gitmodules submodule.s.ignore all; git add .; c 2", "sup",
        ["-SSubproject", "-GSubproject"]),
    ("submodule ignored, file gone", BASE + "cd ..; git init -q sup; cd sup; git -c protocol.file.allow=always submodule -q add ../r s; c 1; git config -f .gitmodules submodule.s.ignore all; git add .; c 2; rm .gitmodules", "sup",
        ["-SSubproject"]),
    ("broken .gitmodules", BASE + "cd ..; git init -q sup; cd sup; git -c protocol.file.allow=always submodule -q add ../r s; c 1; echo '[[' > .gitmodules", "sup", ["-SSubproject"]),
    ("full disk", BASE, "r", ["-Sfoo > /dev/full", "-Sfoo --stat > /dev/full"]),
    ("no stdout", BASE, "r", ["-Sfoo >&-"]),
    ("a ref beside HEAD", BASE + "git branch foo HEAD~1; git rev-parse HEAD~3 > .git/foo; git rev-parse HEAD~2 > .git/main", "r", ["-Sfoo foo --", "-Sfoo main~1..main"]),
    ("a branch and a file of one name", BASE + "echo foo > naïve; echo foo > '(x)'; mkdir 'a b'; echo foo > 'a b/ü'; git add .; c 5; git branch naïve; git branch '(x)' HEAD~1; git pack-refs --all; git branch '!'; echo foo > '!'", "r",
        ["-Sfoo naïve", "-Sfoo '(x)'", "-Sfoo '!'", "-Sfoo naïve --", "-Sfoo -- naïve", "-Sfoo ./naïve", "-Sfoo 'a b/ü'", "-Sfoo main 'a b'", "-Sfoo main naïve"]),
    ("a branch that is a file in a bare repository", BASE + "git branch naïve HEAD~1; cd ..; git clone -q --mirror r b.git; cd b.git; x=$(git rev-parse naïve); git update-ref -d refs/heads/naïve; git update-ref refs/heads/naïve $x", "b.git",
        ["-Sfoo refs/heads/naïve", "-Sfoo refs/heads/naïve~1", "-Sfoo naïve", "-Sfoo refs/heads/naïve --"]),
    ("odd refs", BASE + "git rev-parse HEAD > '.git/refs/heads/main 2'", "r", ["-Sfoo --all", "-Sfoo --branches", "-Sfoo --decorate"]),
    ("odd packed refs", BASE + "echo \"$(git rev-parse HEAD) refs/heads/zz a\" > .git/packed-refs", "r", ["-Sfoo --all", "-Sfoo --decorate"]),
    ("packed refs that are cut short", BASE + "git tag t HEAD~1; git tag u HEAD~2; git pack-refs --all; truncate -s -3 .git/packed-refs", "r", ["-Sfoo --oneline", "-Sfoo t", "-Sfoo --all --decorate"]),
    ("options as values", BASE, "r", ["-S --decorate --oneline", "--oneline -S --decorate -- a", "-Sfoo --grep --decorate", "-S -h -Sfoo", "-n -1 -Sfoo", "-Sfoo --since -5"]),
    ("worktrees of one second", BASE + "for i in 1 2 3 4 5 6 7 8 9 10 11 12; do git worktree add -q --detach ../w$i; (cd ../w$i; echo foo$i > w$i; git add .; GIT_COMMITTER_DATE='1700009999 +0000' git commit -qm w$i); done", "r",
        ["-Sfoo --all --oneline", "-Sfoo --all -n 3"]),
    # Heads that a ref has as well do not count, unless they were named before.
    ("worktrees of one second, on branches and tags", BASE + "for i in 1 2 3 4 5 6 7 8 9; do git worktree add -q --detach ../w$i; (cd ../w$i; echo foo$i > w$i; git add .; GIT_COMMITTER_DATE='1700009999 +0000' git commit -qm w$i); done; "
        "for i in 1 2 3; do git -C ../w$i checkout -q -b b$i; git tag l$i $(git -C ../w$((i+3)) rev-parse HEAD); git tag -a -m x a$i $(git -C ../w$((i+6)) rev-parse HEAD); done", "r",
        ["-Sfoo --all --oneline", "-Sfoo --all -n3", "-Sfoo --all --format=%h%d", "-Sfoo --all --since=@1700009000 --oneline", "-Gfoo --all -- w1 w5 w9 b", "-Sfoo --branches --not --all", "-Sfoo --not --all --not l1", "PICKAXE_NO_INDEX=1 ! -Sfoo --all --oneline"]),
    ("worktrees of one second, one of them on its own", BASE + "for i in 1 2 3 4; do git worktree add -q --detach ../w$i; (cd ../w$i; echo foo$i > w$i; git add .; GIT_COMMITTER_DATE='1700009999 +0000' git commit -qm w$i); done; "
        "for i in 1 3 4; do git -C ../w$i checkout -q -b b$i; done", "r",
        ["-Sfoo --all --oneline", "-Sfoo $(git -C ../w2 rev-parse HEAD) --not --all --oneline", "-Sfoo $(git -C ../w2 rev-parse HEAD) --all --oneline", "-Sfoo $(git -C ../w2 rev-parse HEAD) b1 --not --all --oneline", "-Sfoo --all --not $(git -C ../w2 rev-parse HEAD) --oneline"]),
    ("worktrees of one second, two of them on their own", BASE + "for i in 1 2 3 4; do git worktree add -q --detach ../w$i; (cd ../w$i; echo foo$i > w$i; git add .; GIT_COMMITTER_DATE='1700009999 +0000' git commit -qm w$i); done; "
        "for i in 1 3; do git -C ../w$i checkout -q -b b$i; done; git worktree add -q --detach ../w5 HEAD~2; git worktree add -q --detach ../w6 HEAD~2", "r",
        ["-Sfoo --all --oneline", "-Sfoo --all -n2 --oneline"]),
    ("a folder that is not UTF-8", BASE + "mkdir $'q\\xff'; echo '* -diff' > $'q\\xff/.gitattributes'; echo foo > $'q\\xff/f'; git add .; c 5", "r", ["-Gfoo"]),
    ("relative attributes", BASE + "echo '* -diff' > .ga; git config core.attributesFile .ga", "r/d", ["-Gfoo"]),
    ("empty HEAD inside", BASE + "git init -q in; : > in/.git/HEAD", "r/in", ["-Sfoo main --"]),
    ("the pager runs", BASE + "git tag -a -m x v1; git update-ref refs/remotes/o/main HEAD~1; git branch side HEAD~2", "r", ["GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo"] + ["GIT_PAGER_IN_USE=%s ! -Sfoo -n2" % x for x in (
        "1", "1 TERM=", "1 TERM=dumb", "0 TERM=xterm", "false TERM=xterm", "'' TERM=xterm", "no TERM=xterm", "On TERM=xterm", "2 TERM=xterm", "00 TERM=xterm", "' 1' TERM=xterm", "1k TERM=xterm", "x TERM=xterm", "$'\\xff' TERM=xterm")]
        + ["env -u TERM GIT_PAGER_IN_USE=1 ! -Sfoo -n2", "TERM=xterm ! -Sfoo -n2", "TERM=xterm ! -Sfoo -n2 --color", "TERM=xterm ! -Sfoo -n2 --color -p", "COLUMNS=40 GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo --stat", "GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo | head -1",
           "GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo -p | head -1", "GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo --word-diff -p", "GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo --grep=c", "GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo --author=A -n1", "GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo --graph"]),
    ("all kinds of names in colour", BASE + "git tag light; git tag -a -m x heavy; git tag -a -m y nested heavy; git update-ref refs/remotes/o/tagged $(git rev-parse heavy); git update-ref refs/remotes/o/main HEAD; git symbolic-ref refs/remotes/o/HEAD refs/remotes/o/main; "
        "git update-ref refs/stash HEAD; git update-ref refs/notes/x HEAD; git update-ref refs/other/x HEAD; git update-ref refs/prefetch/x HEAD; git update-ref refs/bisect/bad HEAD; git tag blob HEAD:a; git branch old HEAD~2; echo foo >> a; git add a", "r",
        ["GIT_PAGER_IN_USE=1 TERM=xterm ! -Sbar " + x for x in ("", "--decorate=full", "--decorate=auto", "--no-decorate", "--pretty=raw", "--pretty=raw --decorate=auto", "--oneline", "--format='%C(auto)%h%d %D|%(decorate:prefix=,suffix=,tag=,separator=/)'", "--format='%d %C(auto) %d%Cred%d'", "--color=never", "--no-color --stat",
            "--date=auto:short", "--date=auto:nonsense", "--date=auto:auto:short")] + ["--decorate=auto -Sbar", "--date=auto:short -Sbar"]),
    ("a detached HEAD in colour", BASE + "git checkout -q HEAD~1", "r", ["GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo", "GIT_PAGER_IN_USE=1 TERM=xterm ! -Sfoo --all --oneline"]),
    ("patches in colour", BASE + "ln -s d/b link; printf 'a\\0foo' > bin; printf 'int f()\\n{\\n \\tfoo;  \\n\\n\\n' > w.c; printf 'foo\\r\\n\\tx\\r\\n' > crlf; git add .; c 5; rm link; echo foo > link; printf 'a\\0foofoo' > bin; chmod +x a; printf 'int f()\\n{\\n foo;\\n}\\n \\n\\n\\n' > w.c; printf foo >> crlf; "
        "git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),mod; git add .; c 6; git mv w.c 'v w.c'; echo '  foo ' >> 'v w.c'; printf 'one\\r two\\nx\\nx\\nx\\nx\\nfoo\\n' > cr; git add .; c 7; echo foo >> cr; rm -f link; ln -s foo link; git add .; c 8", "r",
        ["GIT_PAGER_IN_USE=1 TERM=xterm %s! -Gfoo -p%s" % (("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=%s GIT_CONFIG_VALUE_0=%s " % tuple(x.split("=", 1))) if x else "", y) for x, y in (("", ""), ("", " --stat --summary"), ("", " --raw --oneline"), ("", " -U0"), ("", " -a"), ("", " --ws-error-highlight=all"),
            ("core.whitespace=incomplete-line", ""), ("core.whitespace=cr-at-eol,indent", ""), ("core.whitespace=tabwidth=63,indent", ""), ("diff.wsErrorHighlight=all", ""), ("diff.wsErrorHighlight=nobody", ""), ("diff.colorMoved=zebra", ""), ("diff.colorMoved=zebra", " | head -1"), ("diff.colorMoved=zebra", " -n1"),
            ("diff.colorMovedWS=ignore-all-space", ""), ("diff.submodule=log", ""), ("diff.suppressBlankEmpty=true", ""), ("color.diff.whitespace=", ""), ("color.diff.plain=blue", ""), ("diff.color.meta=red", ""), ("color.diff=always", ""), ("diff.color=never", ""), ("color.pager=false", ""), ("pager.color=off", ""))]),
    ("rules for blanks from the attributes, in colour", BASE + "printf '*.a whitespace\\n*.b -whitespace\\n*.c whitespace=tab-in-indent\\n*.d whitespace=cr,-blank-at-eol\\n*.e whitespace=\\nd/* !whitespace\\n' > .gitattributes; for e in a b c d e; do printf '\\tfoo \\n         x\\r\\n \\ty\\n\\n' > f.$e; cp f.$e d/f.$e; done; git add .; c 5", "r",
        ["GIT_PAGER_IN_USE=1 TERM=xterm ! -Gfoo -p", "GIT_PAGER_IN_USE=1 TERM=xterm GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.whitespace GIT_CONFIG_VALUE_0=tabwidth=12,cr ! -Gfoo -p"]),
    ("git's own options first", BASE, "r", ["! -c color.ui=always log -Sfoo", "! -P log -Sfoo", "! --git-dir=.git log -Sfoo --oneline", "! --literal-pathspecs log -Sfoo -- a", "! -C d log -Sfoo -- b", "! --no-pager log -Sfoo"]),
    ("an object is gone", BASE + "echo foo2 > e; git add .; c wip; $PK -Sfoo2 > /dev/null; git reset -q --hard HEAD~1; git reflog expire --expire=now --all; git gc -q --prune=now; echo foo3 > e; git add .; c 6", "r", ["-Sfoo3", "-Sfoo --oneline"]),
    ("a date git cannot print", BASE + "echo foo9 > e; git add .; GIT_AUTHOR_DATE='@4601 -1200' git commit -qm odd; echo foo8 >> e; git add .; c 7; echo foo7 >> e; git add .; c 8", "r", ["-Sfoo", "-Gfoo", "-Sfoo --format=%h", "-Sfoo --format=%ad"]),
    ("broken settings", BASE + "git config core.autocrlf xx", "r", ["-Sfoo"]),
    ("a brackets pattern in a locale that is not there", BASE + "printf 'a\\303b\\n' > u; git add .; c 9; printf 'a\\303\\274b\\n' > u; git add .; c 10", "r",
        ["LC_ALL=en_US.UTF-8 ! -G'[\u00fc]' --oneline", "LC_ALL=C.UTF-8 ! -G'[\u00fc]' --oneline", "LC_ALL=C ! -G'[\u00fc]' --oneline"]),
    ("how many, and how many not", BASE,"r",["-Sfoo -n0","-Sfoo -n0 --format=%q","-Sfoo -n0 -p","-Sfoo -n0 --skip=1 nope","-Sfoo -n -1","-Sfoo -n1 --skip=100","-Sfoo -n1 --skip=1","-Sfoo -n2147483647","-Sfoo -n2147483648","-Sfoo -n1 --skip=2147483648","-Sfoo -n2 -n1","-Sfoo -1 -2 --oneline","-Sfoo -n0 -- nope","-Sfoo -n1 --pretty=nope","-Snone -n1 --pretty=nope","-Snone -n1 --stat=x","-Snone -n1 --date=nope","-Sfoo -n1 --max-count=0","-Sfoo -n1 --max-count=-5 --oneline"]),
    ("a path is a file, a link, a folder, a submodule", BASE+"rm b; ln -s foo b; git add .; c link; rm b; mkdir b; echo foo > b/x; echo y > b/y; git add .; c folder; git rm -qr b; echo foo > b; git add .; c file; chmod +x b; git add .; c mode; rm b; ln -s foofoo b; git add .; c l2; ln -sfn foo b; git add .; c l3; "
   "git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),s; git commit -qm sub; git update-index --cacheinfo 160000,$(git rev-parse HEAD),s; git commit -qm sub2; git rm -q --cached s; mkdir s; echo Subproject commit > s/k; git add s; git commit -qm sub3; git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),z/deep/s; git commit -qm deep","r",
   few(["-Sfoo","-Gfoo","-SSubproject","-GSubproject","-Gcommit --no-renames","-S'commit '","-Sfoo -- b","-GSubproject -- s","-GSubproject -- z","-Gfo+$ --pickaxe-regex"],(1,2,3,9))),
    ("folders move, split and are copied", BASE+"mkdir -p x/y/z; for i in $(seq 70); do echo line$i foo > x/y/f$i; echo o$i > x/y/z/g$i; done; git add .; c came; git mv x w; c moved; git mv w/y w/v; echo foo >> w/v/f3; git add .; c moved2; mkdir -p k/l; git mv w/v/z k/l/z; echo foo > k/n; git add .; c split; git rm -q w/v/f1; echo line1 foo foo > k/f1; git add .; c almost; cp -r w w2; git rm -qr k; git add .; c copy; git rm -qr w2 w; c gone","r",
   few(["-Sfoo","-Gfoo","-Sfoo --no-renames","-Go6","-So6","-Sline1","-Gline1 --no-renames","-Sfoo -- w","-Sfoo -- k x"],(1,2,3,9))+["-Sfoo -n2 --name-status","-Sfoo -n9 --diff-filter=R --oneline","-Gfoo -n1 --diff-filter=A --oneline"]),
    ("one text at many paths, each with its own rule", BASE+"printf '*.x -diff\\n*.t diff\\n*.m binary\\nq/* !diff\\n' > .gitattributes; mkdir q; for e in x t m n; do printf 'foo\\n' > a.$e; printf 'foo\\0\\n' > b.$e; cp a.$e b.$e q; done; git add .; c all; for e in x t m n; do echo foo >> a.$e; git add .; c a$e; echo foo >> b.$e; git add .; c b$e; done; git mv a.x q/c.x; git mv b.n b.t2; c mv; git mv b.t c.x; c mv2; git mv q/a.n q.x; c mv3; git rm -qr q; c rm; printf 'foo\\0' > n.x; printf 'foo\\0' > n.t; git add .; c new","r",
   few(["-Gfoo","-Sfoo","-Gfoo -a","-Gfoo --no-renames","-Gfoo -- q","-Gfoo -- '*.t'"],(1,2,3,5,20))),
    # The locale is not there, so nobody can be certain of a line with a letter beyond ASCII. Where a rule says that git does not look into the
    # file, that does not matter, but the same folder at another path has no such rule.
    ("a folder at two paths, with a rule for one of them, and a line that depends on the locale", BASE + "echo 'a1/** -diff' > .gitattributes; mkdir -p a1/x; printf 'foo f\\303\\266 foo\\n' > a1/x/f; git add .; c came; git mv a1/x n1; c moved; "
        "mkdir -p a1/y; cp n1/f a1/y/f; cp -r n1 n2; git add .; c both", "r",
        ["LC_ALL=en_US.UTF-8 ! " + x for x in few(["-G'foo.*foo' --no-renames", "-G'foo.*foo'", "-S'foo.*foo' --pickaxe-regex", "-Gfoo --no-renames"], (1, 2, 5))]),
    ("trees with nothing in them", BASE+"git commit -q --allow-empty -m e1; : > emp; git add .; c emp; t=$(git mktree </dev/null); x=$(printf '100644 blob %s\\tq\\n040000 tree %s\\tnone\\n' $(git rev-parse HEAD:a) $t | git mktree); y=$(echo et | git commit-tree $x -p HEAD); z=$(echo nothing | git commit-tree $t -p $y); w=$(echo back | git commit-tree $x -p $z); git reset -q --hard $w; r=$(echo root | git commit-tree $t); r2=$(echo r2 | git commit-tree $x -p $r); git branch root $r2","r",few(["-Sfoo","-Gfoo","-Sfoo root","-Sfoo --all","-Sfoo -- none","-Sfoo --all -- q none"],(1,2,3,9))),
    ("dates that are equal or run backwards, and few hits", """git init -q -b main r; cd r
mk() { n=$1; d=$2; shift 2; b=$(echo "word $n" | git hash-object -w --stdin); t=$(printf "100644 blob $b\\tf\\n100644 blob $b\\tg$((d%3))\\n" | git mktree); p=; for q; do p="$p -p $q"; done
    git tag $n $(echo $n | GIT_AUTHOR_DATE="@$d +0000" GIT_COMMITTER_DATE="@$d +0000" git commit-tree $t $p); }
mk A 1700000500; mk B 1700000100 A; mk C 1700000900 B; mk D 1700000050 B; mk E 1700000900 D C; mk F 1700000001 E; mk G 1700000900 A; mk H 1700000000 F G; mk I 0 H; mk J 1700000901 I; mk K 1700000901 J D; mk L 1700000100 K; git update-ref HEAD L""","r",
   few([p+x for p in ("-Sword","-G'word [A-F]'") for x in (""," --all"," --first-parent"," L ^B"," L ^G -- f"," L G C -- g0 g1"," --since=@1700000200"," --since=@1700000200 --first-parent -- g2"," --until=@1700000800 --all"," --all --skip=4"," K..L"," D..L -- f"," C...L"," --all --no-merges --skip=2 -- g1")],(1,2,3,9)," --format=%s")),
    # The cores that share a commit must not go on with the files of the one before it. That depends on who comes first, so it is asked often.
    ("a folder is gone in a commit that all cores share", BASE + "mkdir n; echo foo > n/f; for i in 1 2 3 4 5 6; do echo big$i > b$i; done; git add .; c gone; t=$(git rev-parse HEAD:n); "
        "for i in $(seq 12); do echo q$i > c$i; done; echo only here > c5; git add .; c came; rm -f .git/objects/$(echo $t | cut -c1-2)/$(echo $t | cut -c3-)", "r",
        ["PICKAXE_WAY=newest PICKAXE_LOOK=1 PICKAXE_HEAVY=1 PICKAXE_NO_INDEX=1 ! -%shere -n9 --oneline" % look for look in "SG"] * 30),
    # What the files that went hold is listed once for all parts of a commit. A core that is stopped on the way must not go on with half of the list.
    ("a file is gone that others are compared with, in a commit that all cores share", BASE + "mkdir old new; for i in $(seq 12); do seq $((i*100)) $((i*100+20)) > old/f$i; for k in $(seq $i); do echo foo >> old/f$i; done; done; "
        "for i in $(seq 6); do echo big$i > b$i; done; git add .; c before; t=$(git rev-parse HEAD:old/f10); for i in $(seq 12); do git mv old/f$i new/g$i; echo end >> new/g$i; done; for i in $(seq 6); do echo more >> b$i; done; "
        "git add .; c moved; rm -f .git/objects/$(echo $t | cut -c1-2)/$(echo $t | cut -c3-)", "r",
        ["PICKAXE_WAY=newest PICKAXE_LOOK=1 PICKAXE_HEAVY=1 PICKAXE_NO_INDEX=1 ! -%sfoo -n1 --oneline" % look for look in "SG"] * 10),
    ("a commit that does not fit into what may be spent, with the text in its largest file", BASE + "for i in $(seq 9); do seq $((i*200)) > s$i; done; seq 40000 > big; git add .; c came; for i in $(seq 9); do echo x >> s$i; done; "
        "echo only here >> big; git add .; c grew; seq 7 > other; git add .; c after", "r",
        ["PICKAXE_GLANCE=1 PICKAXE_LOOK=1 PICKAXE_HEAVY=1 PICKAXE_BET=%d PICKAXE_NO_INDEX=1 ! -%shere -n%d --oneline" % (bet, look, n) for bet in (1, 20000, 60000, 100000, 200000, 400000) for look in "SG" for n in (1, 2)]),
    ("paths that are written without two dashes, and git prints", BASE + "echo foo >> a; echo foo >> b; echo foo >> d/b; git add .; c all three", "r", [
        "%s -n%d %s %s" % (look, n, how, rest) for look in ("-Sfoo", "-Gfoo") for n in (1, 3, 9) for how in ("-p", "--stat", "--name-only") for rest in ("a", "d", "HEAD d b", "main -- a")]),
    ("the reader goes, and there is no other hit", BASE + "for i in $(seq 40); do echo x$i > x; git add .; c more$i; done", "r",
        ["-Sbar --oneline | head -1; echo ${PIPESTATUS[0]}", "PICKAXE_BATCH=1 ! -Sbar --oneline | head -1; echo ${PIPESTATUS[0]}"]),
    ("starts far back, with a graph that has some of the commits", BASE + "for i in $(seq 60); do echo foo $i >> b; git add .; c m$i; if [ $((i%6)) = 0 ]; then git checkout -q -b s$i HEAD~4; for k in 1 2 3; do echo foo $k >> d/s$i; git add .; c s$i.$k; done; "
        "git checkout -q main; git merge -q s$i -m merge$i; fi; if [ $i = 20 ]; then git commit-graph write --reachable --split; fi; if [ $i = 45 ]; then git commit-graph write --reachable --split=no-merge --changed-paths; fi; done", "r",
        ["-Sfoo %s %s" % (how, tip) for how in ("-n1 --oneline", "-n3 --reverse --oneline", "-n2 -p --format=%s", "-n7 --stat --oneline", "-n5 --reverse --skip=2 -p --oneline", "--reverse -n40 --oneline")
         for tip in ("HEAD~30", "HEAD~3^2~2", "HEAD~12^2~1^", "HEAD~70", "HEAD~9..HEAD~2", "HEAD~20^2~15", "s30~2 -- d", "HEAD~40 -- b", "HEAD~5 ^HEAD~5^2", "HEAD^3", "HEAD~999", "HEAD~25^{commit}~3", "main~8^2^2")]),
    ("starts beyond what is broken", BASE + "for i in $(seq 20); do echo foo $i >> b; git add .; c m$i; done; git commit-graph write --reachable; for i in 21 22 23; do echo foo $i >> b; git add .; c m$i; done; "
        "for k in HEAD~7 HEAD~15; do x=$(git rev-parse $k); rm -f .git/objects/$(echo $x | cut -c1-2)/$(echo $x | cut -c3-); done", "r",
        ["-Sfoo %s %s" % (how, tip) for how in ("-n1 --oneline", "-n3 --reverse --oneline", "-n2 -p --format=%s", "--reverse -n30 --oneline", "--reverse -n2 --skip=1 --stat --oneline") for tip in ("HEAD~2", "HEAD~6", "HEAD~7", "HEAD~8", "HEAD~9", "HEAD~16", "HEAD~5..HEAD~1")]),
    ("HEAD that leads somewhere by more than one step", BASE + "git symbolic-ref refs/heads/one refs/heads/main; git symbolic-ref refs/heads/two refs/heads/one; git symbolic-ref HEAD refs/heads/two; cp -r ../r ../r1; "
        "git symbolic-ref refs/heads/three refs/heads/two; git symbolic-ref refs/heads/four refs/heads/three; git symbolic-ref refs/heads/five refs/heads/four; git symbolic-ref refs/heads/six refs/heads/five; git worktree add -q --detach ../w HEAD~1", "r",
        few(["-Sfoo", "-Sfoo --decorate", "-Sfoo two", "-Sfoo four~1", "-Sfoo six", "-Sfoo --all", "-Sfoo -p HEAD~1"], (1, 3), "") + ["! -C ../w log -Sfoo -p --decorate", "! -C ../w log -Sfoo HEAD~1 --oneline", "! -C ../r1 log -Sfoo --stat"]),
    ("HEAD that leads nowhere", BASE + "git symbolic-ref HEAD refs/heads/unborn; cp -r ../r ../a; cp -r ../r ../b; cp -r ../r ../c; cp -r ../r ../d; echo 'ref: refs/heads/main' > ../a/.git/HEAD; echo 'ref: refs/heads/main ' > ../b/.git/HEAD; "
        "printf 'ref:refs/heads/main' > ../c/.git/HEAD; git rev-parse main > ../d/.git/HEAD; echo 'ref: refs/heads/loop' > ../a/.git/refs/heads/loop; echo 'ref: refs/heads/loop' > ../d/.git/refs/heads/x", "r",
        ["-Sfoo", "-Sfoo main -p", "-Sfoo --all --oneline", "-Sfoo -n1 HEAD~1"] + ["! -C ../%s log -Sfoo %s" % (d, how) for d in "abcd" for how in ("-p", "--all --oneline", "-n2 --decorate --stat", "HEAD~1 --oneline", "x --oneline", "loop --oneline")]),
    ("HEAD is a link of the file system", BASE + "rm .git/HEAD; ln -s refs/heads/main .git/HEAD", "r", ["-Sfoo -p", "-Sfoo --decorate --oneline", "-Sfoo HEAD~1 --stat", "-Sfoo --all -n1"]),
    # Once git has met a submodule it takes the rules that the disk lacks from its index. It meets every one in a commit that it
    # looks at, also where another file has settled that commit already and the folder of the submodule is new.
    *[("a rule that only git's index has, and a submodule at %s%s" % (where, ", and a file before it" if more else ""), BASE + "echo '*.txt -diff' > .gitattributes; echo foo > a.txt; echo foo > b.c; git add .; c m0; echo foo >> a.txt; git add .; c m1; echo foo >> b.c; git add b.c; "
        "git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),%s; c m2; %srm .gitattributes" % (where, more), "r",
        [look + how for look in ("-Gfoo", "-G^", "-Gfoo --all", "-Gfoo --no-renames") for how in ("", " -n1", " -n2", " -n3 --oneline", " --reverse", " --reverse -n2", " --stat", " -p -n2", " -- a.txt b.c", " -- '*.txt'", " --skip=1 -n1")]) for where in ("mod", "aa/mod", "zz/in/mod", "d/mod", "d/new/mod")
        for more in ("", "echo foo >> a.txt; git add a.txt; c m3; ")],
    # -- what is printed of the files ---------------------------------------------------------------------------
    ("attributes that change what is printed", BASE + "printf '*.py diff=python\\n*.dat -diff\\n*.nul diff\\n*.own diff=own\\n*.bin binary\\n[attr]made -diff\\nmade.txt made\\nodd.py !diff\\n' > .gitattributes; git config diff.own.xfuncname '^(part .*)$'; "
        "body() { echo \"$1\"; for i in 1 2 3 4 5 6 7 8 9; do echo \"    line $i $2\"; done; }; w() { for f in x.py odd.py x.own; do (body 'class Foo:' $1; body '  def foo(self):' $1; body 'part one' $1; body 'word' $1; echo \"foo $1\") > $f; done; "
        "echo foo $1 > x.dat; printf \"foo $1\\\\0\\n\" > x.nul; printf \"foo $1\\\\0\\n\" > x.bin; echo foo $1 > made.txt; printf \"foo $1\\\\0\\n\" > plain; git add .; c w$1; }; w 1; w 2; sed -i 's/line 5 2/line five/; s/^foo 2/foo foo/' x.py odd.py x.own; git add .; c few", "r",
        [look + " " + how for look in ("-Sfoo", "-Gfoo", "-Gfoo -a") for how in ("-p", "--stat", "--numstat", "-p -a", "-U1 --raw --stat --oneline", "--compact-summary -n2", "-p --pickaxe-all -n1", "-p --no-textconv --binary", "-p -n3 -- '*.py' '*.dat'")]),
    ("a converter for one of the changed files", BASE + "echo '*.up diff=up' > .gitattributes; git config diff.up.textconv 'tr a-z A-Z <'; for i in 1 2 3; do echo foo $i >> x.up; echo foo $i >> y; echo bar $i >> z.up; git add .; c more$i; done; echo foo >> y; git add .; c 'only y'; echo foo > n.up; git add .; c n", "r",
        [look + " " + how for look in ("-Sfoo", "-Gfoo", "-SFOO", "-Sfoo --pickaxe-all") for how in ("-p", "-n1 -p", "-n2 -p", "--stat", "--numstat --oneline", "-p --no-textconv", "-p --textconv", "--raw", "--patch-with-stat -n3", "-p -- y")]),
    ("a converter that fails when it is printed", BASE + "echo '*.up diff=up' > .gitattributes; echo foo > x.up; echo foo > y; git add .; c both; echo foo >> y; git add .; c y; git config diff.up.textconv 'false'", "r",
        ["-Sfoo -n1 -p", "-Sfoo -p", "-Sfoo --stat", "-Sfoo --raw", "-Gfoo -p --no-textconv", "-Sfoo -p -- y"]),
    # The oldest file cannot be converted, and about the newest the program has something to say.
    ("a converter that fails behind the hits that are wanted", BASE + "echo '*.up diff=up' > .gitattributes; git config diff.up.textconv 'f() { case $(cat $1) in *LOCKED*) echo no >&2; return 1;; *HM*) echo hm >&2;; esac; tr a-z A-Z <$1; }; f'; echo LOCKED > l.up; git add .; c locked; "
        "for i in 1 2 3; do echo foo $i >> x.up; git add .; c more$i; done; git mv x.up y.up; c moved; chmod +x y.up; echo foo >> y.up; git add .; c mode; git mv y.up y.txt; echo foo >> y.txt; git add .; c 'not converted'; git tag quiet; echo HM foo > z.up; git add .; c hm", "r",
        ["%s-%s %s %s" % (before, look, how, tip) for before in ("", "PICKAXE_BATCH=1 PICKAXE_NO_INDEX=1 ! log ") for look in ("SFOO", "GFOO", "Sfoo") for how in ("-n1 -p", "-n2 --stat -p", "-n4 --raw", "-p", "--summary --reverse", "-p --pickaxe-all -n4", "--name-status --skip=2") for tip in ("quiet", "main")]),
    ("submodules, as logs and as they are", BASE + "cd ..; git init -q -b main sup; cd sup; git -c protocol.file.allow=always submodule -q add ../r s; echo foo > f; git add .; c 1; cd s; git checkout -q HEAD~1; cd ..; echo foo >> f; git add .; c 2; cd s; git checkout -q main; cd ..; git add .; c 3; git rm -q s; echo foo > s; git add .; c 4", "sup",
        ["%s%s %s" % (before, look, how) for before in ("", "! -c diff.submodule=log log ", "! -c diff.submodule=diff log ", "! -c diff.submodule=short log ", "! -c diff.ignoreSubmodules=all log ") for look in ("-SSubproject", "-Gf --pickaxe-all") for how in ("-p", "--stat", "--raw --summary --oneline", "--submodule=log -p")]),
    ("a program that shows the changes", BASE + "printf '#!/bin/sh\\necho external $1 $# $4 $7\\n' > ../ext; chmod +x ../ext; echo 'd/* diff=ext' > .gitattributes; echo foo >> d/b; echo foo >> a; git add .; c 5; git config diff.ext.command ../ext", "r",
        ["%s-Sfoo %s" % (before, how) for before in ("", "GIT_EXTERNAL_DIFF=../ext ! log ", "GIT_EXTERNAL_DIFF=/nowhere/x ! log ", "! -c diff.external=../ext log ", "GIT_EXTERNAL_DIFF= ! log ") for how in ("-p", "-p --ext-diff", "--stat --ext-diff", "-n1 -p --no-ext-diff", "--raw --ext-diff --oneline")]),
    # -S and --pickaxe-all are content with the first file that matters. What is behind it only the patch needs.
    ("a file is gone that only the patch needs", BASE + "echo foo > a1; echo one > z; echo '*.no -diff' > .gitattributes; echo gone2 > z.no; git add .; c came; echo foo >> a1; echo two > z; echo gone3 > z.no; git add .; c went; echo foo >> a1; git add .; c after; "
        "for x in HEAD~1:z HEAD~2:z.no; do x=$(git rev-parse $x); rm -f .git/objects/$(echo $x | cut -c1-2)/$(echo $x | cut -c3-); done", "r",
        [look + " " + how for look in ("-Sfoo", "-Sfoo --pickaxe-all", "-Gfoo", "-Gfoo --pickaxe-all", "-Sfoo --pickaxe-all -- a1 z.no") for how in ("-p", "-n1 -p", "-n2 -p --oneline", "--stat", "--raw", "--name-only", "--numstat -n2", "-p -a")]),
    ("a moved file whose text is gone, and one that is only made executable", BASE + "echo foo > a1; seq 30 > m; echo foo > k; git add .; c came; echo foo >> a1; git mv m n; git add .; c moved; echo foo >> a1; chmod +x n; git add .; c mode; echo foo >> a1; git add .; c after; "
        "x=$(git rev-parse HEAD:n); rm -f .git/objects/$(echo $x | cut -c1-2)/$(echo $x | cut -c3-)", "r",
        ["-Sfoo --pickaxe-all " + how for how in ("-p -n3", "--stat -n3", "--raw -n3", "--summary -n3", "--numstat -n3 --oneline", "-p --no-renames", "-p -n1", "-p --full-index -n3")]),
    # Numbers whose names as files begin with the same 7, 8, 9 and 10 digits.
    ("names of files that begin alike", BASE + "for k in 4827 3525 33713 737116; do echo $k > n$k; done; git add .; c ones; for x in '4827 11742' '3525 40728' '33713 170653' '737116 814346'; do set -- $x; echo $2 > n$1; done; git add .; c others; echo 11742 > n737116; git add .; c mixed", "r",
        [look + " " + how for look in ("-G^", "-S1 -n1") for how in ("-p", "--raw", "-p --abbrev=5", "--raw --abbrev=8", "-p --abbrev=10 --raw", "-p --full-index", "--raw --no-abbrev", "-p --no-abbrev", "--raw --abbrev=40 -p --oneline")]
        + ["! -c core.abbrev=%s log -G^ -p --raw" % n for n in (4, 7, 9, 40, "no", "auto")]),
    ("names of files that begin alike, packed", BASE + "for x in '4827 11742' '3525 40728' '33713 170653' '737116 814346'; do set -- $x; echo $1 > n; git add .; c $1; echo $2 > n; git add .; c $2; done; git repack -adq; echo 4827 > n; git add .; c again; git multi-pack-index write; echo 814346 > n; git add .; c last; git repack -dq", "r",
        ["-G^ -p", "-G^ --raw", "-G^ -p -n1", "-G^ -n3 --raw --abbrev=4", "-S1 -p --oneline"]),
    ("a big file", BASE + "seq 300000 > big; git add .; c came; sed -i 's/^150000$/foo/; s/^299999$/bar foo/' big; git add .; c two; seq 299998 -1 1 > back; echo foo >> back; git add .; c back; tac back > b2; mv b2 back; git add .; c turned; echo foo >> d/b; git add .; c small", "r",
        [look + " " + how for look in ("-Sfoo", "-Gfoo") for how in ("-p", "-U0", "--stat", "-n2 -p", "-p --histogram", "--numstat --raw", "-n3 -U100000", "-p --minimal -- big")] + ["! -c core.bigFileThreshold=%s log -Sfoo %s" % (n, how) for n in ("1m", "100", "3m") for how in ("-p", "--stat", "--numstat -a")]),
    # Cores that share the painting of one hit: whoever puts the parts together must not begin while another still has one. That is a
    # matter of time, so it is asked often, at the usual sizes as well.
    ("a hit of forty large files, painted by several", BASE + "for i in $(seq 40); do seq $i $((i+15000)) > f$i; done; git add .; c came; for i in $(seq 40); do echo foo >> f$i; done; git add .; c grew", "r",
        [x + "log -Sfoo -n1 " + how for x in ("! ", "PICKAXE_CANVAS=1 PICKAXE_LOOK=1 PICKAXE_PATIENCE=1 ! ") for how in ("-p", "--stat", "--numstat --oneline")] * 7),
    ("a hit of forty small files, painted by several", BASE + "for i in $(seq 40); do seq $i $((i+20)) > f$i; done; git add .; c came; for i in $(seq 40); do echo foo >> f$i; done; git add .; c grew", "r",
        [x + " ! -Sfoo " + how for x in ("PICKAXE_CANVAS=300 PICKAXE_LOOK=600", "PICKAXE_CANVAS=1 PICKAXE_LOOK=1", "PICKAXE_CANVAS=1 PICKAXE_LOOK=1 PICKAXE_PATIENCE=1 BLOOD_THREADS=9", "PICKAXE_CANVAS=5000 PICKAXE_LOOK=1 PICKAXE_BATCH=1 PICKAXE_VAST=1 BLOOD_THREADS=2") for how in ("-n1 -p", "-p", "--raw")] * 10),
    ("the reader goes in the middle of a large patch", BASE + "seq 100000 > big; echo foo >> big; git add .; c came; for i in $(seq 9); do sed -i \"s/^\\(.*\\)$i\\$/\\1 $i foo/\" big; git add .; c c$i; done", "r",
        ["-Sfoo -p | head -c %d | cksum" % n for n in (1, 100, 70000, 1000000, 5000000)] + ["-Sfoo -p -n1 | head -3", "-Gfoo --stat -p --oneline | head -c 200000 | cksum", "-Sfoo -p --reverse | head -c 300000 | cksum", "-Sfoo --raw | head -1", "-Sfoo -n9 -p | tail -c 1000"]),
    ("a disk without room for a patch", BASE + "seq 100000 > big; echo foo >> big; git add .; c came; for i in 1 2 3; do sed -i \"s/^\\(.*\\)$i\\$/\\1 $i foo/\" big; git add .; c c$i; done", "r",
        ["-Sfoo %s > /dev/full" % how for how in ("-p", "--stat", "-n1 -p", "-n1 --raw", "--name-only --format=", "-p -n1 -- d", "--numstat -p --oneline")] + ["-Sfoo -n1 -p >&-"]),
    ("files that change their kind, printed", BASE + "rm b; ln -s foo b; git add .; c link; rm b; mkdir b; echo foo > b/x; echo y > b/y; git add .; c folder; git rm -qr b; echo foo > b; git add .; c file; chmod +x b; git add .; c mode; rm b; ln -s foofoo b; git add .; c l2; ln -sfn foo b; git add .; c l3; "
        "git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),s; git commit -qm sub; git update-index --cacheinfo 160000,$(git rev-parse HEAD),s; git commit -qm sub2; git rm -q --cached s; echo foo > s; git add s; git commit -qm sub3; chmod +x s; echo foo >> s; git add s; git commit -qm both; git mv s t; chmod -x t; git add t; git commit -qm 'move and mode'", "r",
        [look + " " + how for look in ("-Gf", "-Sfoo", "-Gf --pickaxe-all") for how in ("-p", "--stat", "--summary --raw", "--compact-summary", "--numstat --shortstat", "--name-status", "-p --no-renames", "-p -n4 --stat --oneline")]),
    ("folders in names of moved files", BASE + "mkdir -p x/y/z x/w; for i in 1 2 3 4; do seq $i 30 > x/y/z/f$i; echo foo >> x/y/z/f$i; done; git add .; c came; git mv x/y/z/f1 x/y/f1; git mv x/y/z/f2 x/w/f2; git mv x/y/z/f3 f3; echo foo >> f3; git add .; c moved; git mv x/y/z x/q; git mv f3 x/y/f3; "
        "echo foo >> x/q/f4; git add .; c again; git mv x/q/f4 x/q/f4.long.name.that.goes.on.and.on.and.does.not.end.before.the.columns.are.all.used; echo foo >> x/q/f4*; git add .; c long; git mv x/q/f4* 'x/q/a b'; echo foo >> 'x/q/a b'; git add .; c blank; git mv 'x/q/a b' $'x/q/\u00fc\\tq\"'; echo foo >> x/q/*q*; git add .; c quoted", "r",
        ["%s-Sfoo %s" % (before, how) for before in ("", "COLUMNS=40 ! log ", "! -c core.quotePath=false log ", "! -c diff.statNameWidth=12 log ") for how in ("--stat", "--stat=60,20", "--summary --oneline", "--compact-summary", "--name-status", "-p -M100%", "--raw -z", "--numstat -z", "--numstat -M30%", "-p --no-prefix")]
        + ["COLUMNS=%s ! log -Sfoo --stat" % v for v in ("2147483647", "2147483648", "4294967336", "-4294967256", "99999999999999999999", "0000000000040", "-40", "+40", "40x", "$'40\\xff'")]),
    ("a folder to be named from", BASE + "mkdir -p d/e; echo foo > d/e/f; echo foo >> a; echo foo >> d/b; git add .; c 5; git config diff.relative true", "r/d", ["-Sfoo -p", "-Sfoo --stat", "-Sfoo --name-only --no-relative", "-Sfoo --raw -n1 -- e", "! -c diff.relative=false log -Sfoo --name-only", "! -c diff.relative=false log -Sfoo -p --relative=d/e"]),
    ("the first commit is not to be shown", BASE + "git config log.showRoot false", "r", ["-Sfoo -p", "-Sfoo --stat", "-Sfoo --root -p", "-Sfoo --reverse -n1 --raw"]),
    ("notes of several refs", BASE + "git notes add -m 'usual foo' HEAD~1; git notes --ref=review add -m 'seen by me' HEAD~1; git notes --ref=ai/x add -m '' --allow-empty HEAD~3; git tag -a -m t v1 HEAD~1", "r",
        ["-Sfoo " + x for x in ("", "--notes=review", "--notes=*", "--notes=*/x", "--show-notes=review", "--notes --notes=review", "--notes=no", "--no-notes --notes=ai/x", "--no-standard-notes", "--no-standard-notes --notes=rev*", "--oneline --notes", "--format=%h[%N]%s --notes=*", "--format=%h%+N",
         "--format=%h --notes", "--pretty=raw --show-notes-by-default", "--graph", "--graph --oneline --notes=*", "-p -n2", "--grep=usual", "--grep=seen", "--grep=seen --notes=*", "--grep=seen --invert-grep --notes=review", "--grep='usual foo' --oneline", "--grep='usual foo' --oneline --notes", "-g", "-n1 --all --decorate --clear-decorations")]
        + ["-c notes.displayRef='refs/notes/*' log -Sfoo", "-c notes.displayRef=refs/notes/no log -Sfoo", "-c core.notesRef=refs/notes/review log -Sfoo", "-c core.notesRef=refs/notes/no log -Sfoo", "-c core.notesRef=main log -Sfoo", "-c notes.displayRef='refs/notes/*' log -Sfoo --grep=seen"]),
    ("a name that may be that of the notes, and no commit to look at", BASE + "git notes add -m x HEAD~1; git branch refs/notes/commits", "r", ["-Sfoo", "-Sfoo -- nothing", "-Sfoo -n0", "-Sfoo --oneline -- nothing", "-c core.warnAmbiguousRefs=false log -Sfoo -- nothing"]),
    ("a file that gives way to a submodule that is left out", BASE + """printf '[submodule "s"]\n\tpath = s\n\turl = ../s\n\tignore = all\n' > .gitmodules; echo foo > s; git add .; c file; git rm -q --cached s; rm s; x=$(git rev-parse HEAD); git update-index --add --cacheinfo 160000,$x,s; c link; git update-index --cacheinfo 160000,$(git rev-parse HEAD~2),s; c moves; git rm -q --cached s; echo foo > b; git add b; c gone""", "r",
        ["%s ! %s" % (w, x) for w in ("", "PICKAXE_WAY=newest", "PICKAXE_WAY=index") for x in ("-SSubproject --stat", "-GSubproject --raw", "-Sfoo -p", "-SSubproject --ignore-submodules=none --stat", "-Scommit --ignore-submodules -p", "-G. --name-status -- s", "-G. --name-only --pickaxe-all", "-c submodule.s.ignore=dirty log -SSubproject --stat", "-c diff.ignoreSubmodules=none log -SSubproject --stat", "-G. --follow -- s", "-Scommit -C --stat")]),
    ("what scalar sets", BASE + "git update-ref refs/prefetch/remotes/origin/main HEAD~1; for x in log.excludeDecoration=refs/prefetch/* commitGraph.generationVersion=1 commitGraph.changedPaths=true core.autoCRLF=false core.safeCRLF=false feature.manyFiles=false feature.experimental=false fetch.writeCommitGraph=false gc.auto=0 index.skipHash=true index.threads=true index.version=4 pack.usePathWalk=true core.untrackedCache=true core.multiPackIndex=true status.aheadBehind=false; do git config ${x%%=*} \"${x#*=}\"; done; git commit-graph write --reachable --changed-paths", "r",
        ["-Sfoo --decorate", "-Sfoo --decorate --decorate-refs=prefetch", "-Sfoo --simplify-by-decoration", "-Sfoo --format=%h%d --all", "-Sfoo -- b", "-Gfoo -p -n1"]),
    ("what -m means", BASE + "git checkout -q -b side HEAD~2; echo foo side > s; git add .; c side; git checkout -q main; git merge -q -m merged side; git config log.diffMerges remerge", "r", ["-Sfoo -m --stat", "-c log.diffMerges=on log -Sfoo -m --stat", "-c log.diffMerges=first-parent log -Sfoo -m --stat", "-c log.diffMerges=first-parent -c log.diffMerges=m log -Sfoo --diff-merges=on", "-c log.diffMerges=off log -Sfoo -m -p", "-c log.diffMerges=separate log -Sfoo -m --oneline", "-Sfoo --dd", "-Sfoo"]),
    ("no root commits, and large texts", BASE + "seq 3000 > big; git add .; c big; (seq 2999; echo foo) > big; echo foo >> a; git add .; c big2; git mv big large; echo foo >> large; git add .; c big3", "r",
        ["-c log.showRoot=false log " + x for x in ("-Sfoo --oneline", "-Sfoo --oneline --root", "-Sfoo --reverse -n1", "-Gfoo -p -- b", "-Sfoo --skip=3 --oneline", "-Sfoo --graph --oneline")] + ["-c core.bigFileThreshold=%s log %s" % (t, x) for t in ("10k", "0", "2g", "20k") for x in ("-Gfoo --oneline", "-Sfoo -p --stat", "-Gfoo -p", "-Gfoo --name-only -M", "-Sfoo --oneline", "-G2999 --numstat")]),
    ("a submodule that is left out, and texts that a program makes", BASE + """git config diff.up.textconv 'tr a-z A-Z <'; echo '*.up diff=up' > .gitattributes; echo foo > z.up; git add .; git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),m; git commit -qm one; echo foo >> z.up; echo foo >> a; git add a z.up; git update-index --cacheinfo 160000,$(git rev-parse HEAD~1),m; git commit -qm two""", "r",
        ["%s ! -c diff.ignoreSubmodules=%s log %s" % (w, v, x) for w in ("PICKAXE_WAY=newest", "PICKAXE_WAY=index") for v in ("all", "dirty", "none") for x in ("-SFOO -p", "-GFOO --stat -p", "-GSubproject --raw", "-GFOO --pickaxe-all -p --no-textconv")]),
    ("links whose targets are large texts", BASE + "ln -s $(seq -s/ 99) l; git add .; c link; ln -sfn foo$(seq -s/ 99) l; git add .; c foolink; ln -sfn foo l; git add .; c short", "r",
        ["%s ! -c core.bigFileThreshold=%s log %s" % (w, t, x) for w in ("PICKAXE_WAY=newest", "PICKAXE_WAY=index") for t in ("50", "280", "1m") for x in ("-Sfoo -p", "-Gfoo -p", "-Sfoo --stat", "-Gfoo --raw")]),
    ("diff.dirstat more than once", BASE + "mkdir x y; seq 50 > x/a; seq 9 > y/b; git add .; c more; echo foo >> x/a; seq 90 > y/b; git add .; c foo", "r",
        ["".join("-c diff.dirstat=%s " % v for v in vs) + "log -Sfoo --pickaxe-all --dirstat" for vs in (("files", "0"), ("cumulative,0", "lines"), ("70", "files"), ("x", "0"), ("0", "x"), ("lines,cumulative,90", "", "noncumulative"))]),
    ("mailmaps from elsewhere", BASE + "printf 'In The Tree <a@example.com>\\n' > .mailmap; git add .; c m; printf 'From A File <a@example.com>\\n' > ../map; printf 'In The Tree, Changed <a@example.com>\\n' > .mailmap", "r",
        ["-c mailmap.%s log -Sfoo --format='%%aN' %s" % (v, x) for v in ("file=../map", "file=../none", "file=~/map", "blob=HEAD:.mailmap", "blob=HEAD:no", "blob=HEAD:d", "blob=main:.mailmap") for x in ("", "--author=File", "--author='The Tree$'")] + ["-c mailmap.blob=HEAD:.mailmap -c mailmap.file=../map log -Sfoo", "-c mailmap.blob=HEAD:d log -Snothing", "-c mailmap.file=../map log -Sfoo --oneline --no-mailmap"]),
    ("notes and patches", BASE + "git notes add -m 'a note' HEAD~1; git notes add -m 'another' HEAD~3", "r", ["-Sfoo -p", "-Sfoo --stat --format=%h%n%N", "-Sfoo -p --oneline", "-Sfoo --notes --raw", "-Sfoo -p --no-notes"]),
    ("an order for the files", BASE + "for f in z y x; do echo foo > $f; done; git add .; c many; printf 'x\\nd/*\\n*z*\\n' > ../order; git config diff.orderFile ../order", "r", ["-Sfoo -p", "-Sfoo --stat", "-Sfoo --name-only -O/dev/null", "! -c diff.orderFile=/nowhere/x log -Sfoo -p", "! -c diff.orderFile= log -Sfoo --raw"]),
    ("an order for the files from elsewhere", BASE + "for f in z y x; do echo foo > $f; done; git add .; c many; printf 'x\\n*z*\\n' > ~/order; git config diff.orderFile '~/order'", "r/d",
        ["-Sfoo --name-only" + x for x in ("", " -O../../order -R", " -O <(printf 'y\\nx\\n')", " -O../../gone", " -O../b", " -O..", " -O-", " -m -p", " -C --raw --pickaxe-all", " -n1 -O/dev/null")] + ["-Snothing -O../../gone", "! -c diff.orderFile=../order log -Sfoo --name-only", "! -c diff.orderFile='~nobody/x' log -Sfoo --raw"]),
    ("an order for the files of a bare repository", BASE + "for f in z y x; do echo foo > $f; done; git add .; c many; printf 'x\\n*z*\\n' > ../order; git clone -q --bare . ../bare; git -C ../bare config diff.orderFile ../order", "bare", ["-Sfoo -p", "-Sfoo --stat -O/dev/null", "! -c diff.orderFile=order log -Sfoo --raw"]),
    ("files that come along, and files that are gone", BASE + "echo foo > new; git rm -q a; echo foo >> b; git add -A; c 5; ln -s foo l; git rm -q d/b; git mv b moved; git add -A; c 6; rm l; echo foo > l; git add -A; c 7", "r",
        ["-Sfoo --diff-filter=%s %s --format=%%s" % (f, x) for f in ("'A*'", "'D*'", "'*'", "'a*'", "'*T'", "'R*'") for x in ("--name-status", "--stat -n1", "-p -n2")] + ["-Sfoo -D -p", "-Sfoo --irreversible-delete -p --binary --color=always", "-Gfoo -D -R -p -M1%", "-Sfoo -D --stat --pickaxe-all"]),
    ("what a filter marks", BASE + "for m in 'fix the prefix, fixes' 'J\u00fcrgen\tand ffix\tfix' '  a fix  ' 'x fix'; do echo foo >> a; git add .; c \"$m\"; done", "r",
        ["-Sfoo --color=always " + x for x in ("--grep='fix.*e'", "--grep='\\<f'", "--grep='^f' --grep='x$'", "-E --grep='(fi|fix|x f)+'", "--grep='f*'", "--grep=$'fix\\nthe'", "-i --grep='\u00dc'", "--grep='J.r'", "-E --grep='[[:alpha:]]+' -n2", "--grep=' *fix *$' --expand-tabs=4", "--grep='and\tf'", "--author='^A.*@' --pretty=fuller --committer=C", "-P --grep='fix(?=es)|(?<=a )f'", "-p --grep='fix.*e' -g")]),
    ("worktrees at the same commit", BASE + "for n in b a c; do git worktree add -q --detach ../w$n HEAD~1; done; echo foo > ../wb/b2; git -C ../wb add .; git -C ../wb commit -qm side; x=$(git -C ../wb rev-parse HEAD); for n in a c; do git -C ../w$n reset -q --hard $x; done", "r",
        ["-Sfoo --all " + x for x in ("--format='%h %S'", "--oneline --source", "--oneline", "--format='%h %S' -n1", "--format='%h %S' --single-worktree")]),
    ("no walk", "git init -q -b main r; cd r; export GIT_COMMITTER_DATE; for i in 1 2 3 4; do echo foo >> a; [ $i = 3 ] && echo foo >> b; git add .; GIT_COMMITTER_DATE=\"1700000${i}00 +0000\"; git commit -qm c$i; done; git tag -a -m t t1 main~2; git branch old; git branch side main~1", "r",
        ["%s -Sfoo --format=%%s%s --no-walk %s" % (g, o, x) for g in ("", "! -c core.commitGraph=false log") for o in ("", " --topo-order", " --date-order", " --author-date-order") for x in ("--since=@1700000250 main~2 main~1 main", "--skip=1 main main~1 main~2 -- b", "--full-diff main -- b", "-n2 --reverse --no-walk --all -- b")]
        + ["-Sfoo --format=%s " + x + " --" for x in ("--no-walk main ^main~2 --no-walk", "--no-walk ^main~2 --no-walk main", "--no-walk main~2..main --no-walk", "^main~2 --no-walk t1 main", "^t1 --no-walk main~2 main", "--no-walk ^main~2 main", "^main~2 --no-walk main", "--no-walk -n9 main", "-n9 --no-walk main", "--no-walk --do-walk main")]
        + ["-Sfoo --default -- old", "-Sfoo --oneline --default --source main", "-Sfoo --default --source main side --", "-Sfoo --default old --", "-Sfoo --default side --default old"]),
    ("a merge that names a parent twice", """git init -q -b main r; cd r; echo needle > f; git add f; git commit -qm one; A=$(git rev-parse HEAD); echo needle 2 > f; git commit -qam two; B=$(git rev-parse HEAD); git checkout -q $A; echo needle 3 > f; git commit -qam three; C=$(git rev-parse HEAD)
        M=$(printf "tree $(git rev-parse "$C^{tree}")\nparent $B\nparent $B\nparent $C\nauthor N <n@n> 1600000100 +0000\ncommitter N <n@n> 1600000100 +0000\n\nmerge\n" | git hash-object -t commit -w --stdin --literally); git update-ref refs/heads/main $M; git checkout -q main""", "r",
        ["-Sneedle --oneline --graph --name-only --cc", "-Sneedle --oneline --graph -m", "-Sneedle --graph --stat -c --color=always", "-Sneedle --graph", "-Sneedle --cc --parents"]),
    ("fixed texts that are none", BASE + "for m in 'fix C:\\Example path' 'fix C:xample path' 'foo ^*foo' 'plain foo'; do echo foo >> a; git add .; c \"$m\"; done", "r",
        ["-Gfoo --format=%%s %s %s" % (m, x) for m in ("", "--color=always") for x in ("-F --grep='^*foo'", "-F --grep='^*'", "-F --grep='C:\\Example'", "-F --grep='\\E.'", "-F --grep='\\E('", "--grep='(*NO_JIT)foo'", "-E --grep='(*NO_JIT)foo'", "-F -i --author='^*C'", "-F --grep='a\\'", "-F --grep='^fix'", "-F --grep='*foo'")] + ["-c grep.patternType=fixed log -Gfoo --grep='^*foo'"]),
    ("no root commits, and a git that prints one", "git init -q -b main r; cd r; echo foo > f; seq 20 > big; git add .; printf 'caf\\351' | git -c i18n.commitEncoding=ISO-8859-1 commit -qF -; echo foo >> f; git commit -qam two", "r",
        ["-c log.showRoot=false log --root -Gfoo " + x for x in ("--oneline", "-p", "--oneline -- f", "-U99999999 -p", "--color=always -i --grep=\u00e9")] + ["-c log.showRoot=false -c core.bigFileThreshold=10 log --root -Gfoo --oneline --stat", "-c log.follow=true -c log.showRoot=false log -Gfoo --oneline -- f", "-c log.showRoot=false log --no-follow -Gfoo --oneline -- f"]),
    ("a setting that asks how a commit was reached, and a git that prints one", "git init -q -b main r; cd r; echo foo > f; git add .; printf 'caf\\351' | git -c i18n.commitEncoding=ISO-8859-1 commit -qF -; echo foo >> f; git commit -qam two; git checkout -q -b side HEAD~1; echo foo side >> f; git add f; printf 'sid\\351' | git -c i18n.commitEncoding=ISO-8859-1 commit -qF -; git checkout -q main", "r",
        ["-c format.pretty='%S %s' log -Gfoo", "-c format.pretty='%S' log -Gfoo --oneline", "-c format.pretty='%S' log -Gfoo --format=fuller", "-c format.pretty='%m %s' log -Gfoo side...HEAD", "-c format.pretty='%s' log -Gfoo side...HEAD"]),
    ("names in order behind the header", "git init -q -b main r; cd r; echo 'Mapped <m@x> <c@example.com>' > .mailmap; echo foo > f; git add f; git commit -qm one; git notes add -m 'committer C <c@example.com> 1 +0000'; echo foo >> f; git add .; "
        "x=$(printf \"tree $(git write-tree)\\nparent $(git rev-parse HEAD)\\nauthor A <a@example.com> 1700000000 +0000\\ncommitter C <c@example.com> 1700000000 +0000\\nencoding UTF-8\\n\\ncommitter C <c@example.com> 1 +0000\\n\" | git hash-object -t commit -w --stdin); git reset -q $x", "r",
        ["--format=%%s --notes -Gfoo --author=A %s %s" % (v, x) for v in ("", "--invert-grep") for x in ("--grep=Mapped", "--grep='C <c@example'", "--grep=one")]),
    ("a merge with a patch", BASE + "git checkout -q -b side HEAD~2; echo foo >> d/b; git add .; c side; git checkout -q main; git merge -q side -m merged; echo foo >> d/b; git add .; c 6", "r",
        ["-Sfoo -p " + how for how in ("", "-m", "-c", "--cc", "--first-parent", "--first-parent --stat", "--diff-merges=off", "--diff-merges=on --raw", "-m --first-parent", "--no-merges --stat", "--remerge-diff")] + ["! -c log.diffMerges=first-parent log -Sfoo -p", "! -c log.diffMerges=combined log -Sfoo -m --stat"]),
    ("rules that lie only in git's index", BASE + "printf 'a -diff\\nd/b diff=python\\n' > .gitattributes; git add .; c rules; rm .gitattributes; echo foo >> a; (echo 'def one():'; seq 9; echo foo) >> d/b; git add a d; c more; sed -i 's/^foo$/foo foo/' d/b; git add d; c last", "r", ["-Sfoo -p", "-Gfoo -p", "-Sfoo --stat", "-Gfoo -n2 -p -a"]),
    ("rules that lie only in git's index, further down, and a submodule", BASE + "mkdir -p sub/deep; echo '*.m -diff' > sub/.gitattributes; echo foo > sub/x.m; echo foo > sub/deep/y.m; git add .; c rules; echo foo >> sub/x.m; git add .; c more; git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),m; git commit -qm link; echo foo >> sub/deep/y.m; echo foo >> a; git add sub a; git commit -qm last; "
        "for v in 2 3 4; do cp -r ../r ../v$v; git -C ../v$v update-index --index-version $v; rm ../v$v/sub/.gitattributes; done; cp -r ../v2 ../s; git -C ../s update-index --split-index; cp -r ../r ../t; git -C ../t update-index -q --refresh; git -C ../t sparse-checkout set --cone d; cp -r ../v2 ../w; rm ../w/a; echo 'a -diff' > ../w/.gitattributes", ".",
        ["! -C %s log %s" % (d, how) for d in ("r", "v2", "v3", "v4", "s", "t", "w") for how in ("-Sfoo --stat --oneline", "-Gfoo --oneline", "-Gfoo -n1 -p", "-Gfoo --oneline -- sub", "-Gfoo --reverse --numstat", "-Sfoo --oneline", "-Gfoo -n3 --stat -- sub/x.m m")]),
    ("settings that only make git warn", BASE, "r", ["! -c %s log -Sfoo %s" % (x, how) for x in ("core.fsync=nope", "core.fsync=all,nope", "core.fsync=-all,loose-object", "core.fsyncMethod=x", "core.fsyncMethod=batch", "core.fsyncObjectFiles=true", "core.fsyncObjectFiles=false", "core.fsyncObjectFiles=x", "diff.submodule=x", "diff.dirstat=x",
        "core.whitespace=tabwidth=99", "color.ui=auto") for how in ("--oneline", "-p -n1")] + ["GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=%s GIT_CONFIG_VALUE_0=%s ! -Sfoo --oneline" % x for x in (("core.fsyncObjectFiles", "true"), ("core.fsync", "nope"), ("core.fsyncMethod", "x"), ("core.fsync", "none"))]),
    ("names that begin with a slash", BASE + ODD_TREES + "h $(e /x/y $a | t); h $(e /x/y $b | t); h $(e /x/y $b 100755 | t); h $(e /z $b 100755 | t); h $(e //z $b | t); h $(printf 'foo\\0' > ../n; e /z $(git hash-object -w ../n) | t)", "r",
        ["-Sfoo -p --stat --raw --summary", "-Gfoo -p --no-prefix", "-Sfoo -p --no-renames -z", "-Sfoo -p --src-prefix= --no-renames"]),
    ("trees that are not in order", BASE + ODD_TREES + "h $( (e b $b; e a $a) | t); h $( (e a $b; e b $a) | t); h $( (e b $a; e a $b 100755) | t); h $( (e a $b; e b $b) | t); h $( (e b $b; e a $b) | t)", "r",
        ["-Sfoo -p --stat --raw --summary", "-Gfoo -p --numstat", "-Sfoo --name-status", "-Sfoo -p --pickaxe-all --raw --stat", "-Sfoo --no-renames --raw"]),
    ("names with a slash inside", BASE + ODD_TREES + "f=$(e x $a | t); g=$(e x $b | t); h $(e p/q $a | t); h $(e p $f 40000 | t); h $( (e p $g 40000; e p/q $b) | t); h $(e p/q $f 40000 | t); h $(e p/q $g 40000 | t)", "r",
        ["-Sfoo --raw", "-Gfoo -p --stat -n2", "-Sfoo --oneline", "-Sfoo --raw -- p"]),
    ("a .gitattributes that does not open", BASE + "cp -r ../r ../s; cp -r ../r ../u; ln -s nowhere .gitattributes; ln -s .gitattributes ../s/d/.gitattributes; mkdir -p ../u/.git/info; ln -s nowhere ../u/.git/info/attributes; mkdir ../u/.gitattributes", ".",
        ["! -C %s log %s" % (d, how) for d in "rsu" for how in ("-Gfoo", "-Sfoo -p", "-Gfoo --stat -- d", "-Gfoo -n1")]),
    ("variables that few people know", BASE + "mkdir e; seq 6 > e/x; (seq 6; echo other) > e/y; git add .; c two; mkdir f; (sed 3,4d e/x; echo foo) > f/x; (cat e/x; echo more) > f/z; git rm -qr e; git add .; c moved", "r",
        [v + " ! log " + how for v in ("GIT_BASENAME_FACTOR=0", "GIT_BASENAME_FACTOR=100", "GIT_REF_STORAGE_FORMAT=files://$PWD/nowhere", "GIT_REF_STORAGE_FORMAT=reftable", "GIT_OBJECT_STORAGE_FORMAT=files://$PWD/nowhere", "GIT_ALLOC_LIMIT=1", "GIT_MMAP_LIMIT=1") for how in ("-S3 --name-status", "-Sfoo --stat", "-Gmore -n1")]),
    ("two stars behind a part of a name", BASE + "mkdir -p x/gen/y x/genz; for f in x/gen/f x/gen/y/f x/genf x/genz/f; do seq 9 > $f; done; git add .; c came; for f in x/gen/f x/gen/y/f x/genf x/genz/f; do echo foo >> $f; done; echo 'x/gen** -diff' > .gitattributes; echo 'gen/f diff' > x/.gitattributes; git add .; c grew", "r",
        ["-Gfoo --name-only", "-Sfoo -p", "-Sfoo --numstat", "-Gfoo -- x/gen", "-Gfoo -n1 --oneline -- x/genz"]),
    ("a blank behind [attr]", BASE + "printf '[attr] own -diff\\n*.own own\\n' > .gitattributes; echo foo > x.own; echo foo > t; git add .; c rules", "r", ["-Gfoo --name-only", "-Gfoo -- t", "-Gfoo -- x.own", "-Sfoo --numstat"]),
    ("names that no attribute may have", BASE + "for x in '* builtin_x -diff' '[attr]builtin_x -diff' '[attr]a/b -diff' '[attr]-x -diff'; do mkdir s$((++i)); cp -r .git s$i; echo \"$x\" > s$i/.gitattributes; done", "r",
        ["! -C s%d log %s" % (n, how) for n in (1, 2, 3, 4) for how in ("-Gfoo", "-Sfoo -p", "-Gfoo --stat -- d")]),
    ("a second HEAD, a branch", BASE + "git update-ref refs/heads/HEAD HEAD~2", "r", ["-Sfoo --oneline", "-Sfoo -n1 -p", "-Sfoo --all --oneline", "-Sfoo --oneline -- d", "-Sfoo main", "-Sfoo HEAD"]),
    ("a second HEAD, a packed tag", BASE + "git update-ref refs/tags/HEAD HEAD~2; git pack-refs --all; git update-ref refs/remotes/o/HEAD HEAD~1; git pack-refs --all", "r", ["-Sfoo --oneline", "-Sfoo --oneline main"]),
    ("a packed HEAD of a remote, which is no second one", BASE + "git update-ref refs/remotes/o/HEAD HEAD~1; git pack-refs --all", "r", ["-Sfoo --oneline", "-Sfoo --oneline o"]),
    ("a second HEAD that leads nowhere", BASE + "git symbolic-ref refs/remotes/HEAD/HEAD refs/remotes/HEAD/gone", "r", ["-Sfoo --oneline", "-Sfoo main --oneline"]),
    ("a second HEAD and a submodule", BASE + "git update-ref refs/heads/HEAD HEAD~2; git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),m; git commit -qm 5", "r", ["-Sfoo --oneline main", "-Sfoo --oneline --tags"]),
    ("a remote named like a branch, with a HEAD that leads nowhere", BASE + "git branch o HEAD~1; git symbolic-ref refs/remotes/o/HEAD refs/remotes/o/gone", "r", ["-Sfoo o --oneline", "-Sfoo o~1..main --oneline"]),
    ("refs below refs/stash", BASE + "git update-ref refs/stash/one HEAD~1; git tag -a -m t t HEAD~2; git update-ref refs/stash/two t", "r", ["-Sfoo --decorate", "-Sfoo --format=%h%d --decorate=full", "-Sfoo --all --oneline"]),
    ("a branch and a tag called like an id", BASE + "git tag $(git rev-parse HEAD~2) HEAD~3; git pack-refs --all; git update-ref refs/heads/$(git rev-parse HEAD~1) HEAD~3", "r",
        ["-Sfoo $(git rev-parse HEAD~1) --oneline", "-Sfoo $(git rev-parse HEAD~2)..HEAD --oneline", "-Sfoo $(git rev-parse HEAD~1 HEAD~2) --oneline -- d", "-Sfoo $(git rev-parse HEAD)"]),
    ("a colour, and a field that takes the room before it", BASE + "git commit -q --allow-empty -m $(printf '\\033[31m'); echo foo >> a; git commit -qam \"$(printf '\\033[31m\\n\\nbody of it')\"", "r",
        ["-Sfoo --format='%s'" % f for f in ("%C(always,red)%>>(5)%h", "%C(always,red)  %>>(5)%h", " %C(always,red)%>>(5)%h", "%C(always,red)%C(always,bold)%>>(2)%s", "%s%>>(5)%b", "%h   %C(always,#ff0000)%>>(5)%an", "%C(always,red)%>>(5,trunc)%h", "%x20%>>(5)%h", "%>>(3)%h")]
        + ["-Sfoo -n1 --pretty=format:'%C(always,red)%>>(5)%h' -p"]),
    ("a number for log.decorate", BASE, "r", ["GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=log.decorate GIT_CONFIG_VALUE_0='%s' ! -Sfoo -n1" % v for v in ("2", "-1", "0x0", "00", " 1", "1k", "1", "0", "x", "")]),
    ("settings that git stops at", BASE + "git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),m; echo foo >> a; git add a; git commit -qm m", "r", ["GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=%s GIT_CONFIG_VALUE_0='%s' ! -Sfoo -p" % kv
        for kv in (("color.grep.x", "red"), ("color.grep.lineNumber", "red"), ("color.diff.x", "red"), ("index.threads", "x"), ("index.threads", "2"), ("index.threads", "true"))]),
    ("a .git with an empty commondir", BASE + KNOWN + "mkdir -p s/.git; echo 'ref: refs/heads/main' > s/.git/HEAD; : > s/.git/commondir", "r/s", ["-Sfoo --all", "-Sfoo"]),
    ("git speaks about its own work", BASE + "git clone -q --bare . b.git", ".", ["GIT_TRACE_BARE=1 ! -C r log -Sfoo", "GIT_TRACE_BARE=1 ! -C r/b.git log -Sfoo", "GIT_TRACE_BARE=0 ! -C r/b.git log -Sfoo -p", "GIT_TRACE_REFS=0 ! -C r log -Sfoo"]),
    ("submodules that git has something to say about", BASE + "i=0; for x in '../e|url = u' '|url = u' 'a|url = -u' 'a|path = --u' 'a|update = !false' 'a|update = x' 'a|shallow = x' 'a|fetchRecurseSubmodules = x' 'a..b|url = u' 'a|update = none'; do i=$((i+1)); cp -r ../r ../s$i; "
        "(cd ../s$i; printf '[submodule \"%s\"]\\n\\tpath = m\\n\\t%s\\n' \"${x%%|*}\" \"${x#*|}\" > .gitmodules; echo foo >> a; git add .; git update-index --add --cacheinfo 160000,$(git rev-parse HEAD),m; git commit -qm m); done", ".",
        ["! -C s%d log %s" % (n, how) for n in range(1, 11) for how in ("-Sfoo", "-Gfoo -p -n1")]),
    ("a tag that is wrong about what it names", BASE + "git tag -a -m t t HEAD~1; git tag -a -m u u t; git tag -a -m v v HEAD:a; w() { git update-ref refs/tags/$1 $(printf 'object %s\\ntype %s\\ntag %s\\ntagger A <a@example.com> 1 +0000\\n\\nx\\n' $(git rev-parse $3) $2 $1 | git hash-object -t tag -w --stdin --literally); }; w c blob HEAD~2; w e tag HEAD~2; w f commit t; w g commit HEAD:a", "r",
        ["-Sfoo " + how for how in ("t", "u", "v", "c", "e", "f", "g", "--all", "--tags --oneline", "t..main -p", "c..main")]),
    ("a submodule without an id", BASE + ODD_TREES + "z=0000000000000000000000000000000000000000; h $( (e a $a; e m $z 160000) | t); h $( (e a $b; e m $z 160000) | t); h $( (e a $b; e m $(git rev-parse HEAD) 160000) | t); h $( (e a $a; e m $z 160000) | t); h $(e a $b | t)", "r",
        ["-SSubproject -p --stat --raw", "-Sfoo -p --pickaxe-all --summary", "-Gcommit --numstat", "-G. --compact-summary", "-S000 -p --no-renames", "-Gfoo --stat --pickaxe-all -n2"]),
    ("options of git itself, with patches", BASE, "r", ["! -c diff.context=0 log -Sfoo -p", "! -c diff.noprefix log -Sfoo -p", "! --attr-source=HEAD log -Sfoo -p", "! --attr-source HEAD log -Sfoo -p", "! --no-literal-pathspecs log -Sfoo", "! -c diff.context=x log -Sfoo -p", "! -c diff.context=x log -Sfoo", "! -C d log -Sfoo --stat", "! -c core.quotePath=x log -Sfoo --raw", "! -c diff.algorithm=nope log -Sfoo -n1 --name-only"]),
    ("variables that change a patch", BASE + "seq 30 > a; echo foo >> a; git add .; c 5; sed -i 's/^10$/foo/; s/^19$/foo/' a; git add .; c 6", "r",
        [v + " ! -Sfoo " + how for v in ("GIT_DIFF_OPTS=-u1", "GIT_DIFF_OPTS=--unified=0", "GIT_DIFF_OPTS=-U2", "GIT_DIFF_OPTS=x", "COLUMNS=20", "COLUMNS=0", "COLUMNS=x", "COLUMNS=30000", "LC_ALL=C", "LC_ALL=de_DE.ISO-8859-1") for how in ("-p", "--stat", "-U3 --stat=30", "-p --inter-hunk-context=5")]),
    # A graph takes a merge that is the same as its second parent for a commit with that parent alone. The first one has another text in e/x, and
    # the merge brings a folder in which there could be an x.
    ("copies of any file, and merges that have another parent in a graph", BASE + "mkdir e; echo foo > e/x; git add .; c came; git checkout -q -b side; echo bar >> b; git add .; c side; git checkout -q main; echo foo >> e/x; git add .; c 6; git merge -q -s ours --no-commit side; git checkout side -- e/x; "
        "mkdir f; echo foo > f/y; git add .; git commit -qm merged; echo foo >> a; git add .; c 8", "r",
        ["-Gfoo %s %s%s%s -- %s" % (kin, more, copies, how, where) for kin in ("", "--graph", "--parents", "--parents --topo-order") for more in ("", "--sparse ", "--full-history ", "--show-pulls ") for copies in ("--find-copies-harder", "-C -C", "-C", "-M") for how in ("", " -n9 --oneline", " -n1 -p") for where in ("':(glob)*/x'", "e")]),
    ("a pattern that is none, and commits that change nothing under the path", "git init -q -b main r; cd r; echo foo > a; git add .; c 1", "r",
        ["%s ! '-G[' %s" % (way, how) for way in ("", "PICKAXE_WAY=index", "PICKAXE_WAY=newest") for how in ("--sparse --parents -- x", "--sparse -- x", "--parents -- x", "-- x", "--sparse --parents", "--sparse --parents --reverse -n1 -- x", "--sparse --graph -- x", "--sparse --parents --skip=1 -- x")]
        + ["PICKAXE_WAY=index ! -Sa --pickaxe-regex --sparse --parents -- x", "PICKAXE_WAY=index ! '-S[' --pickaxe-regex --sparse --parents -- x"]),
    # The index has no text of a file of 2 MB, and still knows that the word is not in it. In one of them it is.
    ("hits that come with very large files", BASE + "for i in 1 2 3 4 5 6 7 8; do echo foo $i >> a; echo foo $i >> d/b; [ $((i%3)) = 0 ] || seq $i 300000 > d/large$i; [ $i != 5 ] || echo foo >> d/large$i; git add .; c more$i; done; git mv d e; echo foo >> a; c moved; for i in 1 2 3; do echo foo $i >> a; echo foo $i >> e/b; git add .; c last$i; done; "
        "git repack -adq; $PK log -Szq_no_such_word > /dev/null", "r",
        ["%s ! -Sfoo %s%s" % (size, how, where) for size in ("PICKAXE_PRICE=1 PICKAXE_HEAVY=300", "PICKAXE_PRICE=1 PICKAXE_HEAVY=300 PICKAXE_LOOK=20000", "PICKAXE_PRICE=1 PICKAXE_PART=1 PICKAXE_LOOK=1 PICKAXE_GLANCE=1 PICKAXE_BET=1", "PICKAXE_HEAVY=300 PICKAXE_VAST=1")
         for how in ("-n1 -p", "-n6 -p --oneline", "-p --oneline", "-n5 --stat", "-n5 --oneline", "-p --skip=5 -n1", "-n1 -p --pickaxe-all --stat") for where in ("", " -- d", " HEAD~4 -- d")]),
    ("one odd file among many hits", BASE + "echo '*.up diff=up' > .gitattributes; git config diff.up.textconv 'tr a-z A-Z <'; for i in $(seq 40); do echo foo $i >> a; if [ $((i%9)) = 4 ]; then echo foo $i >> x.up; fi; if [ $((i%11)) = 5 ]; then printf \"foo$i\\\\0\\n\" > bin; fi; git add .; c more$i; done", "r",
        ["%s-%sfoo %s" % (before, look, how) for before in ("", "PICKAXE_PRINT=1 ! log ", "PICKAXE_BATCH=1 PICKAXE_NO_INDEX=1 ! log ") for look in "SG" for how in ("-p", "--stat --reverse", "-n20 -p --oneline", "-p -z", "--format= -p", "--pretty=format:%h -p", "-n30 --raw --skip=3")]),
    # A converter that says something is for git, and by then the newest hits are printed. The files may not grow beyond some size.
    ("no more room once git has taken over", "git init -q -b main r; cd r; printf '#!/bin/sh\\necho hm >&2\\ncat \"$1\"\\n' > ../conv; chmod +x ../conv; git config diff.up.textconv ../conv; echo '*.up diff=up' > .gitattributes; seq 3000 > x.up; echo foo >> x.up; git add .; c one; for i in $(seq 90); do echo foo >> a; git add .; c c$i; done", "r",
        ["trap '' XFSZ; ulimit -f %d; %s ! -Sfoo %s > ../out; echo $?; cksum < ../out" % (size, before, how) for size in (12, 28, 32, 100) for before in ("", "PICKAXE_BATCH=1") for how in ("-p", "--stat -p")]),
    # git passes over the blanks in front of a name that it reads from a list, and would convert the other file.
    ("a converted file whose name begins with a blank", BASE + "echo '?x.up diff=up' > .gitattributes; git config diff.up.textconv 'tr a-z A-Z <'; echo foo one > x.up; echo foo two > ' x.up'; echo foo three > $'\\tx.up'; echo foo four > 'y y.up'; git add .; c came; "
        "echo foo 1 >> ' x.up'; echo foo 2 >> x.up; echo foo 3 >> $'\\tx.up'; git add .; c more; echo foo 4 >> ' x.up'; git add .; c 'one more'; echo foo 5 >> 'y y.up'; git add .; c 'inside'", "r",
        [look + " " + how for look in ("-Sfoo", "-Gfoo", "-SFOO", "-GFOO") for how in ("-p", "-n1 -p", "-n2 -p --oneline", "--stat", "-p -- ' x.up'")]),
    # What a converter gets to read is the file as git would write it to the disk. The texts from before such a rule was changed are not those from after it.
    ("converted files, and another rule for how they are written", BASE + "git config diff.up.textconv cat; printf 'foo $Id$ one\\nfoo two\\n' > x.up; echo foo > y; git add .; c came; echo foo three >> x.up; git add .; c more", "r",
        ["echo '*.up diff=up %s' > .git/info/attributes; git config core.autocrlf %s; git config core.eol %s; git config filter.f.smudge '%s'; ! -%s -p" % (rule, crlf, eol, smudge, look)
         for look in ("Sfoo", "SFOO", "Sthree") for rule, crlf, eol, smudge in (("", "false", "lf", "cat"), ("", "true", "lf", "cat"), ("ident", "false", "lf", "cat"), ("text", "false", "crlf", "cat"), ("eol=crlf", "false", "lf", "cat"),
            ("filter=f", "false", "lf", "tr a-z A-Z"), ("filter=f", "false", "lf", "rev"), ("filter=g", "false", "lf", "rev"), ("working-tree-encoding=UTF-16", "false", "lf", "cat"), ("-text", "true", "lf", "cat"), ("", "false", "lf", "cat"))]),
    # One content at two paths, and a filter that says which: git tells it the whole name. And git may keep the texts itself, and then they are those from before.
    ("converted files, and a filter that is told the name", BASE + "echo '*.up diff=up filter=f' > .git/info/attributes; git config diff.up.textconv cat; git config filter.f.smudge 'f() { cat; echo path $1; }; f %f'; mkdir -p x y; echo foo > x/1.up; git add .; c one; echo foo > y/1.up; git add .; c two; git mv x z; c three", "r",
        ["-Gpath.%s %s" % (name, how) for name in "xyz1" for how in ("", "-p", "--no-renames", "-n1", "-- x y")]),
    ("converted files whose texts git keeps, now and then", BASE + "git config diff.up.textconv cat; printf 'foo one\\nfoo two\\n' > x.up; git add .; c came; printf 'foo one\\nfoo two\\nfoo three\\n' > x.up; git add .; c more", "r",
        ["echo '*.up diff=up %s' > .git/info/attributes; git config diff.up.cachetextconv %s; ! -G%s -p" % (rule, keep, look) for look in ("three$", "one$", "foo") for rule, keep in (("", "true"), ("eol=crlf", "true"), ("eol=crlf", "false"), ("", "false"), ("eol=crlf", "true"), ("", "true"))]),
    # The parent of a commit in the middle becomes the commit itself.
    ("a graph that leads in a circle", BASE + "for i in $(seq 30); do echo $i > other; git add .; c m$i; done; git commit-graph write --reachable --changed-paths; chmod u+w .git/objects/info/commit-graph; "
        "python3 -c 'import struct,sys; f=sys.argv[1]; b=bytearray(open(f,\"rb\").read()); at={bytes(b[8+k*12:12+k*12]): struct.unpack(\">Q\",b[12+k*12:20+k*12])[0] for k in range(b[6]+1)}; n=(at[b\"CDAT\"]-at[b\"OIDL\"])//20; "
        "i=[b[at[b\"OIDL\"]+20*k:at[b\"OIDL\"]+20*k+20].hex() for k in range(n)].index(sys.argv[2]); b[at[b\"CDAT\"]+36*i+20:at[b\"CDAT\"]+36*i+24]=struct.pack(\">I\",i); open(f,\"wb\").write(b)' .git/objects/info/commit-graph $(git rev-parse HEAD~15)", "r",
        ["timeout 20 ! -Sfoo %s--format=%%s%s" % (how, where) for how in ("", "-n1 ", "-n9 ", "--reverse ") for where in (" -- a b", " -- other", " -- d", "")]),
    # Every one of the branches has the whole main line behind it, where nothing changes the file. If each of them were followed to its end, this would take a minute and not a moment.
    ("thousands of branches off a quiet main line", "git init -q -b main r; cd r; python3 -c '\nfor i in range(80000):\n    print(\"commit refs/heads/main\\nmark :%d\\ncommitter A <a@example.com> %d +0000\\ndata 1\\nm\\nM 100644 inline %s\\ndata %d\\n%s\\n\" % (i+1, 1700000000+i*100, \"g\" if i else \"f\", len(str(i))+4, \"foo%d\\n\" % i))\n"
        "for k in range(8000):\n    print(\"commit refs/heads/s%d\\ncommitter A <a@example.com> %d +0000\\ndata 2\\ns\\n\\nfrom :%d\\nM 100644 inline %s\\ndata 5\\nside\\n\\n\" % (k, 1700000000+(k*1000+50 if k % 2 else 4000000+k), k*10+1, \"f\" if k % 3 else \"h\"))' | git fast-import --quiet; git pack-refs --all; git commit-graph write --reachable --changed-paths", "r",
        ["timeout 5 ! -G%s %s--all --format=%%h -- f" % (word, how) for word in ("nothing", "foo0$", "side") for how in ("", "-n5 ", "--reverse -n2 ")]),
    # The newest hit is for git to show. While it does, its `git` packs everything, so the next one is no longer where it was.
    ("everything is packed while the first hit waits to be printed", "git init -q -b main r; cd r; echo '*.up diff=up' > .gitattributes; git config diff.up.xfuncname '^(a)l.*\\1'; seq 40 > a; seq 40 > x.up; git add .; c base; git repack -adq; sed -i 's/^20$/foo/' a; git add .; c plain; sed -i 's/^20$/foo/' x.up; git add .; c foreign; "
        "cp -r .git ../kept; mkdir ../bin; printf '#!/bin/sh\\n%s \"$@\"; c=$?\\ncase \"$*\" in *--no-walk*) %s repack -adq >/dev/null 2>&1;; esac\\nexit $c\\n' $(command -v git) $(command -v git) > ../bin/git; chmod +x ../bin/git", "r",
        ["rm -rf .git; cp -r ../kept .git; $PK log -Sfoo > ../nothing; PATH=../bin:$PATH ! log -Sfoo -p" + how for how in ("", " -- a x.up", " -n1", " -n2", " --stat --oneline")]),
    ("what is said before the options were understood", BASE, "r", ["-Sfoo " + how for how in ("--stat=x", "-U-1", "-Ux", "--unified", "--name-only --name-status", "--name-only -s", "-s --name-only", "--abbrev=x -p", "--stat=0,0,0", "--diff-algorithm=x -p", "--stat --stat-count=0", "-p -s --stat", "-s -p", "--raw -s -p", "--no-patch --stat", "-p --no-stat", "--numstat=3", "-M200% -p", "-U99999999999 -p", "--stat=99999999999",
        "--stat-width=5", "--stat --stat-width=5", "--stat-name-width=3 --stat", "--stat-graph-width=2 --stat", "--shortstat --stat --numstat --summary --raw -p", "--patch-with-raw --patch-with-stat", "--inter-hunk-context=9999999 -p", "--src-prefix= --dst-prefix= -p", "--no-prefix --src-prefix=x/ -p", "--src-prefix=x/ --no-prefix -p", "--no-prefix --default-prefix -p")]),
    ("settings that git complains about and goes on", BASE, "r", ["GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=core.%s GIT_CONFIG_VALUE_0='%s' ! -Sfoo -n1" % kv for kv in (("fsyncObjectFiles", "true"), ("fsyncMethod", "batch"), ("fsyncMethod", "x"), ("fsync", "all,-loose"),
        ("fsync", "none"), ("fsync", "none,all"), ("fsync", "true"), ("fsync", "-"), ("fsync", ", pack,,"), ("fsync", "pack "), ("fsync", ""))]),
    ("a setting out of use, in more places than one", BASE + "git config --global core.fsyncObjectFiles true; git config core.fsyncObjectFiles false; git mv a e; git mv b f; echo foo >> e; echo foo >> f; git add .; c moved", "r",
        ["-Sfoo", "-Snohit -n1", "-Sfoo -n0", "-Sfoo -n1 -p", "-Sfoo --stat --word-diff", "-Gfoo -- d", "-Sfoo > /dev/full", "-Sfoo -l1 -M", "! -c diff.renameLimit=1 log -Sfoo --name-only", "-Sfoo --author=A", "-Sfoo nobody", "LC_ALL=de_DE.UTF-8 ! -Sfoo"]),
    ("settings behind -c", BASE + "echo '*.up diff=up' > .gitattributes; git config diff.up.textconv cat; git config log.date iso; printf 'foo\\nfoo\\n' > x.up; seq 9 >> a; git add .; c 'it is' ; git mv a 'q\u00fc'; { seq 9; echo foo; } > d/b; c moved; printf '[log]\\n\\tdate = short\\n' > ../more", "r",
        ["! %s log %s" % (front, how) for front in ("-c log.date=raw", "-c log.date", "-c log.date=", "-c log.date=nonsense", "-c LOG.Date=raw -c log.DATE=unix", "-c color.ui=always", "-c color.ui=never", "-c color.ui", "-c diff.up.textconv='tr a-z A-Z <'", "-c diff.Up.textconv='tr a-z A-Z <'",
            "-c diff.up.textconv='sed s/foo/it\\'\\'s\\ \\!/ <'", "-c diff.up.textconv=false", "-c core.quotePath=off", "-c diff.colorMoved=zebra -c color.ui=always", "-c diff.colorMoved=zebra -c color.diff.newMoved=yellow -c color.diff.oldMoved='bold blue' -c color.ui=always", "-c include.path=../more", "-c include.path=\"$PWD/../more\"", "-c include.path",
            "-c format.pretty=\"it's %h!\"", "-c pretty.x=%h=%s -c format.pretty=x", "-c =x", "-c ''", "-c x", "-c x=y", "-c a..b=c", "-c core.bare=maybe", "-c core.abbrev=9", "-c core.abbrev=x", "-c diff.renames=false", "-c diff.context=0", "-c core.attributesFile=/dev/null", "-c core.attributesFile=../more",
            "-c safe.directory=/nowhere", "-c alias.log=status", "-c log.follow=true", "-c user.useConfigOnly=yes", "-C . -c log.date=raw --no-pager")
            for how in ("-Sfoo", "-Gfoo -p", "-GFOO -p -n2")]
        + ["GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=log.date GIT_CONFIG_VALUE_0=unix ! -c log.date=%s log -Sfoo" % x for x in ("raw", "short", "")]
        + ["GIT_CONFIG_PARAMETERS=\"'log.date'='unix'\" ! %s log -Sfoo" % x for x in ("", "-c log.date=raw", "-c core.abbrev=9")]),
    ("another thing called HEAD", BASE + "git update-ref refs/heads/HEAD HEAD~1", "r", ["-Sfoo", "-Sfoo --all", "-Sfoo --branches", "-Sfoo main", "-Sfoo HEAD", "-Sfoo ^HEAD~1 main"]),
    ("another thing called HEAD, packed", BASE + "git update-ref refs/remotes/HEAD/HEAD HEAD~1; git pack-refs --all", "r", ["-Sfoo", "-Sfoo -n1 -p", "-Sfoo main"]),
    ("another thing called HEAD, and nobody wants to know", BASE + "git update-ref refs/tags/HEAD HEAD~1; git config core.warnAmbiguousRefs false; mkdir -p .git/refs/remotes/HEAD", "r", ["-Sfoo", "-Sfoo --all --decorate"]),
    ("a branch called like a commit", BASE + "git update-ref refs/heads/$(git rev-parse HEAD) HEAD~1", "r", ["-Sfoo $(git rev-parse HEAD)", "-Sfoo $(git rev-parse HEAD~1)", "-Sfoo"]),
    ("symbolic refs that lead nowhere", BASE + "git branch x HEAD~1; git branch y HEAD~2; git pack-refs --all; git symbolic-ref refs/tags/x refs/tags/none; echo 'ref: refs/heads/none' > .git/refs/heads/y", "r", ["-Sfoo x", "-Sfoo y", "-Sfoo --all --decorate", "-Sfoo --branches --format=%h%d"]),
    ("a ref that does not open, and an older one that is packed", BASE + "git branch x; git pack-refs --all; mkdir -p .git/refs/heads; ln -s x .git/refs/heads/x", "r", ["-Sfoo x", "-Sfoo --all --decorate", "-Sfoo main"]),
    ("alternates that are not there", BASE + KNOWN + "echo /nowhere/objects > .git/objects/info/alternates", "r", ["-Sfoo", "-Sfoo -n1 -p"]),
    ("alternates with CRLF", BASE + "git init -q ../b; " + KNOWN + "printf '../../../b/.git/objects\\r\\n' > .git/objects/info/alternates", "r", ["-Sfoo"]),
    ("a chain of alternates", BASE + "for i in 1 2 3 4 5 6; do git init -q ../b$i; [ $i = 1 ] || echo $PWD/../b$i/.git/objects > ../b$((i-1))/.git/objects/info/alternates; done; " + KNOWN + "echo ../../../b1/.git/objects > .git/objects/info/alternates", "r", ["-Sfoo"]),
    ("a chain of alternates that is too long", BASE + "for i in 1 2 3 4 5 6 7; do git init -q ../b$i; [ $i = 1 ] || echo $PWD/../b$i/.git/objects > ../b$((i-1))/.git/objects/info/alternates; done; " + KNOWN + "echo ../../../b1/.git/objects > .git/objects/info/alternates", "r", ["-Sfoo"]),
    ("one alternate under three names", BASE + "git init -q ../b; for i in $(seq 9000); do printf 'blob\\ndata %d\\n%s\\n' ${#i} $i; done | git -C ../b fast-import --quiet; ln -s b ../l; "
        "for x in b/.git/objects b/.git/objects/ l/.git/objects; do echo ../../../$x >> .git/objects/info/alternates; done", "r", ["-Sfoo --oneline", "-Sfoo --raw"]),
    ("a .git that does not open", BASE + "ln -s .git d/.git", "r/d", ["-Sfoo"]),
    ("a .git that shares what is no repository", BASE + "mkdir -p s/.git s/e; echo 'ref: refs/heads/main' > s/.git/HEAD; echo ../e > s/.git/commondir", "r/s", ["-Sfoo --all", "-Sfoo"]),
    ("a .git with names in capitals", BASE + "mkdir -p s/.git/Objects s/.git/Refs; echo 'ref: refs/heads/main' > s/.git/HEAD", "r/s", ["-Sfoo --all", "-Sfoo"]),
    ("a file called like a commit is described", BASE + "f=x-1-g$(git rev-parse --short HEAD); echo foo > $f; echo foo > y-gabcd; echo foo > z-gab; git add .; c 5; ln -s $f D", "r", ["-Sfoo $(readlink D)", "-Sfoo y-gabcd", "-Sfoo z-gab", "-Sfoo -- $(readlink D)"]),
    ("-C and a file", BASE + KNOWN, "r", ["-C a log -Sfoo", "-C d/.. log -Sfoo -n1", "-C nothing log -Sfoo"]),
    ("a mailmap that is a link", BASE + "echo 'Mapped <a@example.com>' > m; ln -s m .mailmap", "r", ["-Sfoo", "-Sfoo --oneline", "-Sfoo --oneline --no-mailmap", "-Sfoo --no-mailmap --format=%aN"]),
    ("a mailmap that is a link to nowhere", BASE + "ln -s m .mailmap", "r", ["-Sfoo", "-Sfoo --oneline", "-Sfoo --no-mailmap"]),
    ("a mailmap that is no file", BASE + "git config mailmap.blob HEAD:d", "r", ["-Sfoo --oneline", "-Sfoo", "-Sfoo --oneline --no-mailmap"]),
    ("another thing called HEAD, bare", BASE + "git branch x; git update-ref refs/tags/HEAD HEAD~1; cd ..; git clone -q --mirror r b", "b", ["-Sfoo --oneline", "-Sfoo --oneline x", "-Sfoo x", "-Sfoo --no-mailmap x"]),
    ("variables that lead elsewhere", BASE + "cp -r .git $'../g\\xff'; git reset -q --hard HEAD~1; git init -q ../b", "r",
        ["GIT_DIR=$'../g\\xff' ! -Sfoo", "GIT_REF_STORAGE_FORMAT=reftable ! -Sfoo", "GIT_REF_STORAGE_FORMAT=files ! -Sfoo", "GIT_OBJECT_STORAGE_FORMAT=files://$PWD/../b/.git/objects ! -Sfoo", "GIT_EXTERNAL_DIFF_TRUST_EXIT_CODE=x ! -Sfoo -p"]),
]

HEAD = """set -e
n=1700000000
c() { n=$((n+60)); GIT_AUTHOR_DATE="${GIT_AUTHOR_DATE:-$n +0000}" GIT_COMMITTER_DATE="$n +0000" git -c maintenance.auto=false commit -q -m "$1"; }
"""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--program", required=True)
    p.add_argument("--git", required=True)
    p.add_argument("--only")
    p.add_argument("--part", default="1/1", metavar="K/N", help="only one of N parts, each of about as many cases")
    p.add_argument("--show", action="store_true", help="only say what git answers, to see whether a case is what it should be")
    o = p.parse_args()
    program, git = os.path.abspath(o.program), os.path.abspath(o.git)
    failed = compared = handed = 0
    part, parts = map(int, o.part.split("/"))
    for n, (name, script, where, commands) in enumerate(CASES):
        if o.only and o.only not in name or n % parts != part - 1:
            continue
        top = tempfile.mkdtemp(prefix="setups-")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PICKAXE_", "LC_", "LANG"))}
        env["GIT_EDITOR"] = "true"  # An older git opens one for `git notes add -m ''`, and then waits for ever.
        env.update(PATH=os.path.dirname(git) + ":" + env["PATH"], HOME=top, LC_ALL="C.UTF-8", TZ="UTC", PICKAXE_BACKGROUND="0", PICKAXE_CACHE_DIR=top + "/cache", PK=program,
                   GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="A", GIT_AUTHOR_EMAIL="a@example.com", GIT_COMMITTER_NAME="C", GIT_COMMITTER_EMAIL="c@example.com")
        r = subprocess.run(["bash", "-c", HEAD + script], cwd=top, env=env, capture_output=True)
        if r.returncode:
            sys.exit("%s: the setup fails: %s" % (name, r.stderr.decode(errors="replace")))
        for cmd in commands:
            before, words = cmd.split("!", 1) if "!" in cmd else ("", " " + cmd)
            log = "" if "log" in words.split() else " log"   # options of git itself stand before it

            def ask(prog, more):
                r = subprocess.run(["bash", "-c", "%s %s%s%s" % (before, prog, log, words)], cwd=os.path.join(top, where), env=dict(env, **more), capture_output=True)
                return r.returncode, r.stdout, r.stderr
            want = ask(git, {})
            if o.show:
                print("== %s: %s\n%s%sexit %d" % (name, cmd, want[1].decode(errors="replace"), want[2].decode(errors="replace"), want[0]))
                continue
            for more in ({}, {}, {"PICKAXE_NO_INDEX": "1"}, {"PICKAXE_WAY": "newest", "PICKAXE_LOOK": "1", "PICKAXE_HEAVY": "1"}):
                got = ask(program, more)
                compared += 1
                if got != want:
                    failed += 1
                    print("DIFFERENCE %s: %s %s\n  git     %r\n  program %r" % (name, cmd, more or "", want, got))
            code, out, err = ask(program, {"PICKAXE_NO_GIT": "1"})
            handed += code == 125
        shutil.rmtree(top)
    print("setups: %d comparisons, %d differences; %d of the commands go to git" % (compared, failed, handed))
    sys.exit(1 if failed else 0)


main()
