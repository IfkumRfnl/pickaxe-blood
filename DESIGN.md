# Design

Upstream: <https://github.com/git/git> at `dec13ab65fd1479d0d70a320aeac692fd289dcf2` (v2.98.0). Everything was also compared with 2.56.1, the version on the machine this was written for.

## Where the original spends its time

`git log -S` walks the history and, for every commit that changes something, unpacks both versions of every changed file and counts the text in each. For a text that never occurs in git's own repository (83,000 commits), a profile of the 13 seconds says:

| Share | Where |
|---|---|
| 46% | zlib, unpacking objects |
| 18% | `kwsexec`, the search itself, one byte at a time through a skip table |
| 11% | `memmove`, most of it applying deltas and copying out of the delta cache |
| 25% | reading trees, comparing them, applying deltas, `malloc` |

Three decisions cause that:

- **It asks each commit, not each file version.** A version is counted once as the new side of one commit and again as the old side of the next, and once more on every branch that carries the same change.
- **It counts whole files.** From one commit to the next a file mostly stays the same, and so does the number of times it holds a text. Only the few lines that changed can change the count.
- **It forgets.** The next search starts from nothing, on one core.

`-G` is worse: it makes a real diff for every changed pair, and runs the regular expression over the changed lines.

## What we do instead

| Original | Cost | Here |
|---|---|---|
| Unpack and search both sides of every change | every version, in full, twice | Every version is stored as **the lines that differ from the version before it**, its *record*. All records of git's repository are 246 MB, where the 164,000 versions in full are 5.7 GB |
| Count per commit | the same answer many times over | Count per record. The count of a version is the count of its base plus the difference in its record, so one pass over the records gives the count of every version there ever was |
| Rename detection before the filter | runs for commits that cannot be hits | First the counts. Only a commit with an added or deleted file that still counts goes through git's rename detection |
| `-G` makes a diff per pair | most of the time of a `-G` | No matching line in the record: no hit. A different number, or a different sum of hashes, of matching lines on both sides: a hit. Only what is left gets git's own diff |
| Start from nothing | seconds, every time | The records are kept in an index, compressed, with a filter of three-byte runs in front that says which blocks cannot hold the text |
| Compare a snapshot with its parent, file by file | tens of thousands of files, for each of thousands of snapshots | A long list of changed files is kept as a patch on the most similar one |
| One core | | Unpacking, comparing, searching and compressing use all of them |

### Three ways to search

A search of the whole history, one of a single file and one for the newest few hits have nothing in common but the answer. The first is worth an index. The second needs a few hundred objects out of a million, and git, which looks only at those, is quick at it. The third needs a few commits. So there are three ways, and they share the rules by which a commit is judged.

**The newest commits first**, when only a few hits are wanted: see "Searches that end after a few hits". When there are not enough among them, one of the other two goes on.

**Directly**, for a file or a small folder (`src/direct.blood`). What it costs depends on the history of those paths, not on the size of the repository or of anything we keep. Where there is an index, it is asked what that way would cost, and takes over when it is the shorter one.

- Commits come from git's commit-graph, mapped, one by one as the walk gets to them. Without a graph they are read from the packs; as that is a chain, the cores follow it from some 500 places at once. With `-n` they do so in stages, see below.
- Whether a commit changes the paths is answered by the graph's changed-path filters where there are any, as in git, and else by the entries on the way to the path in both root trees, and nothing beside them. Trees are compared ahead of the walk along first parents, on all cores.
- The versions found are described, counted and judged like all others.

**With the index**, for everything else. A search decides by counting work, not time, so the same one always goes the same way. With an index at hand and no more than 64 files under the paths, what the direct way still has to do is weighed against what the index would have to read, see "The direct way against the index". With more files the index is asked first, as it answers a rare word in no time, and only when it has more than 8 MB left to read for a common one the direct way gets another try. Where there is no index yet, the direct way goes on up to 16,000 commits that change something under the paths, and up to 24,000 where there may be none. Past that it gives up and takes the other way, unless half of the way is behind it already; the worst case is a few tenths of a second of lost work.

**How many files are too many** depends on the history. What an index costs, to make or to read, grows with all of it, and what the direct way costs with the commits that change the paths. Up to 512 files nobody asks. With more, 4,096 of the changed-path filters say which part of the commits that is, before the walk takes its first step (`Budget.part`): it goes the direct way with up to an eighth of them when an index would have to be made first, which later searches profit from, a quarter when there may be none, and half when there is one that has a lot to read. Before, 512 files were the end of it, and folders of the rust repository paid for that:

| `-Sreturn`, a list of all hits | Files | Commits | git | Before, no index | Now | Before, with an index | Now |
|---|--:|--:|--:|--:|--:|--:|--:|
| rust, `tests/ui/typeck` | 520 | 556 | 389 ms | 7.5 s | 184 ms | 579 ms | 231 ms |
| rust, `src/tools/clippy/clippy_lints` | 754 | 2,047 | 990 ms | 8.1 s | 318 ms | 643 ms | 332 ms |
| rust, `src/tools/clippy` | 4,721 | 3,581 | 1.9 s | 7.8 s | 496 ms | 691 ms | 543 ms |
| rust, `tests/ui/consts` | 1,268 | 1,338 | 624 ms | 7.0 s | 276 ms | 577 ms | 319 ms |
| rust, `tests/ui` | 37,527 | 22,623 | 7.3 s | 7.3 s | 1.8 s | 567 ms | 557 ms |
| rust, `library` | 2,419 | 33,421 | 12.3 s | 7.2 s | 1.4 s | 945 ms | 944 ms |
| rust, `compiler` | 3,034 | 65,154 | 51.9 s | 9.0 s | 2.9 s | 960 ms | 881 ms |
| git, `Documentation/RelNotes` | 549 | 2,404 | 558 ms | 695 ms | 145 ms | 130 ms | 153 ms |
| git, `Documentation` | 992 | 17,857 | 2.5 s | 760 ms | 529 ms | 156 ms | 166 ms |
| git, `t` | 2,564 | 25,764 | 5.2 s | 774 ms | 777 ms | 154 ms | 157 ms |

### The records

`src/lines.blood` finds the lines that differ. It does not have to find what git would: *any* set of lines taken away and added that turns one version into the other gives the right count, because the lines left over are the same on both sides. So it may be greedy, and it is about as fast as comparing the bytes. A text with a line break in it is the exception. It can span a kept and a changed line, so such a search counts whole files, once per distinct version.

The base of a version is the version it replaced in the history, or the last one seen at that path. Git's own delta bases were tried and are bad for this (see below).

### Lists of changed files

Tools that save the working tree leave thousands of commits in a namespace of their own. Each has the commit that was checked out as its parent. Many add a folder of tens of thousands of files that the parent does not have, and one of them barely differs from the next. To git, each is 25,000 new files.

A list of 2,048 changed files or more is therefore kept as a **patch** on the list of a similar commit (`src/pairs.blood`): the triples to take away (path, old version, new version), and those to put in. What it stands for is still the list against the commit's own parent, because git's answer is about that one.

Such a patch does not need the list itself. For a commit C with parent P and a neighbour N with parent Q, it takes how N's tree leads to C's and how Q's leads to P's. Both are small and quick to find, because equal subtrees are skipped. A path in neither is in both lists or in none, with the same versions. For a path in one of them, the four versions (in Q, N, P and C) are known: what differs says which triple goes and which comes. That covers a file that the parent has and the neighbour has not, one that is back to its parent's state, and every other mixture.

Whether a commit is a hit then follows from sums. Its **tally** counts the changed files with another count, those whose diff has to decide, and the files that came and went, with and without the text. A patch adds and takes away. Only a commit where renames could matter, or a diff has to, is unfolded. Parentless snapshots are the same case, with an empty tree in the place of the parent.

### The index

One folder per repository in the user's cache folder, never inside the repository. All worktrees share it, so a new one starts with everything known. It holds segments: files that are written once, under a new name, and never changed. A small `head` file lists the valid ones and is replaced by renaming. New commits add a small segment, and small ones are merged.

- Everything in it is stored under the hash of a commit, tree or file, so it can be incomplete but not out of date.
- Which commits a search covers never comes from the index: refs, the walk and the path limits are read from the repository every time.
- **It is opened in steps.** The files are mapped. Every search takes the small tables about commits into memory, a few megabytes. A question to the filter reads some rows of it. Of a common text each batch of commits reads only the blocks that it needs, newest first. The lists of files, names and versions are only taken in when something was found or a commit is new. Each table, group of rows and block has a checksum, looked at before what it covers is used. If one is wrong, the search starts again as if there were no index.
- **A block says which versions it speaks of,** as the lowest and the highest of their numbers. Numbers are given as the history is read, from the newest commit on, so a few commits need few blocks.
- **It is written by a search,** one that has nothing to print, see below. Every worker puts its finished blocks into the new file at once, at a place of its own. So the packed text never lies in memory.
- **Big records can do without their text.** A record of 1 MB or more has a block to itself. From 8 MB on its text is never kept, and the others lose theirs, largest first, when the index would exceed 40% of the packs. The filter stays, in slices of 256 KB, and when it lets a search through, the two versions are read from the repository again. What comes out is the same record.
- **A run of matches is one hit.** What a block says about a version is only ever added up, so a search keeps one number for each version in it and not one for each match. A space is in rust's index a billion times: `-S' '` needed more than 8 GB there and was stopped by the system, and now it takes 0.9.
- **And not every one that the filter lets through has to be read.** With path limits it may be a file somewhere else, and `-G` does not look into a file that git takes for binary. When 4 MB or more of big records are left, the lists of files say which versions the search is about, and the others are left out. A version that another one is described against stays in, because the other's count builds on it. Attributes can make any file a text, so they are looked up first.
- **Nor all of a large binary file without an index.** `-G` passes over what git takes for binary, and that is decided by the first 8000 bytes. So of a file of 1 MB or more that is stored whole only those are unpacked (`Reader.is_large_binary`). Two models of 102 and 53 MB under a folder made each `-G` there take 335 ms on a Windows laptop, and git, which an attribute told what they are, 71. Now it is 35. Where an attribute calls such a file a text after all, git is asked.
- Two processes that save at the same time both write good segments, and the last `head` wins. The other's segment is deleted by a later run.
- All indexes together stay below 4 GB (`PICKAXE_CACHE_MB`). The ones used least recently go first.
- `PICKAXE_NO_INDEX=1` neither reads nor writes one. The notes about git and about whom it trusts (below) are no index and are kept.
- The index of another version is no index: its `head` begins with another line.

### Nobody waits for the index

An index takes longer to write than the answer that somebody waits for, and git, which writes none, is through at once where the hits are near. So the first search used to lose to git now and then, by 20 ms in a small history and by a second in a large one. Now it answers without an index, as `PICKAXE_NO_INDEX=1` does, and then starts the program once more, in a session of its own, which writes the index while the answer is read (`src/keeper.blood`). It runs on all cores, but as `nice -n 10`: whatever else there is to do comes first, and the next question has its index sooner. Windows has no such program, and there it takes half of the cores. git does the same with `git gc --auto`.

| `-Szqxjkw`, a word that is nowhere | git | First search before | Now | The index is there after |
|---|--:|--:|--:|--:|
| a small one, 400 commits | 120 ms | 91 ms | 39 ms | 84 ms more |
| express | 468 ms | 140 ms | 100 ms | 139 ms |
| Homebrew | 13.2 s | 1.5 s | 912 ms | 1.8 s |
| git | 19.8 s | 2.7 s | 1.7 s | 2.9 s |

- **When it is worth it.** With less than 32 MB of packs every search is, as the index is there in less than half a second. Else it takes one that is about as long as the index, a nanosecond for each byte of the packs, which any search of the whole history is, or a second short one: whoever comes back comes again. A file in the cache folder says that there was a first. So searches in the same folder or the same stretch of the history have an index as well, which they never got before. What is over in a fiftieth of that time does not count.
- **All of it.** Whatever was asked, the index is about all commits behind the tips of the question, with the files of all merges, which a walk under a path needs.
- **What the index lacks.** After a `git pull` the search itself adds the new commits, as that takes a millisecond or two. Where the packs would give more than 200 KB for them, or the tips are others than those that the index was made for, they are searched and not written, and the other process adds them.
- **Somebody asks again at once.** Whoever writes holds a lock. A search that finds it taken goes on with the first look on one core, which is faster than git still, and changes over to the index the moment it is there. In express a second search that starts with the end of the first takes 150 ms, one that starts 100 ms later 27, and git 470 each time.
- **If it comes to nothing.** If the disk is full or the index would be larger than `PICKAXE_CACHE_MB` allows, that is written down, and nobody tries again for a day.
- **If it is ended from outside.** A process that is gone lets go of its lock, but the note that it was at work stays. There are sandboxes that end whatever a command has left behind, so the next search worth an index answers as well, and then stays until the second attempt is through. It may also have been a limit for time, memory or the size of files. So the second attempt is written down as useless before it begins, and if that is the last that is heard of it, nobody tries for a day. What a writer leaves half done has a name of its own (`own-*.part`), and whoever gets the lock next takes it away, as nobody else can be at work on it. Either way the answer is out before the risk is taken: with `ulimit -f 1000` the published version stopped after 34 of 69 hits.
- **It keeps nothing of its caller's.** It runs in the folder of the index, as Windows lets nobody remove a folder in which a program runs, and it has no terminal. Of the files that a shell may have handed down beyond the usual three, such as `3>&1` or the lock of a script, it closes all as the first thing it does. Otherwise `$(... 3>&1)` would wait for the index.
- **It starts none of the programs that convert files.** To have them read all versions of all files is a decision for whoever asks for that.
- **Packs of a gigabyte and more.** There the index takes so long that the next question would mostly come before it is there. So such a search still writes it itself, and the next one is quick.
- **Nothing of this happens** with `-g`, `--follow` and `-L`, which have no use for an index, and in a partial clone.
- `PICKAXE_BACKGROUND=0` keeps everything in one process, as before. With `wait` the search ends when the other process has, which the checks use.

**The first look goes on for longer.** The way without an index compares commits up to twice as fast, but it lists the whole history first, 214 ms in git's own repository without a commit-graph, and nothing is found in that time. git goes on finding. So the look does not hand over before it is so far ahead of git that it is still ahead after that: 700 bytes unpacked for each object in the packs, and never less than 50 MB, which is most of a small history. What it has settled is not settled again. `| head -30` of a common word as the very first search takes 15 ms in express where it took 39, and git takes 57.

### The filter

Each block of records (about 128 KB of text) sets one of 65,536 bits for every run of three bytes in it, in lower case, so that `-i` can use it as well. The bits are stored by run and not by block: a search reads one short row for each run in its text and combines them. For most texts that leaves a handful of blocks to unpack.

**Big records are cut into slices of 256 KB**, each with a column of its own. A question asks one column for all runs of a text, up to 32 of them, so for every place where the text can be there must be one column that has them all. Therefore a slice goes on behind its cut for 33 bytes, the length that a question looks at less one. The chunk remembers for how many runs its columns were made, and is never asked for more.

**Pictures, models and other binary files** would make this useless: in 256 KB of nearly random bytes almost every run occurs. So a slice with a NUL in it only gets the runs that lie within four or more printable ASCII characters in a row, as `strings` would show them. That is one bit in nine instead of nearly all. Wherever a text occurs, its own printable stretches of four or more lie within such stretches of the file, so the question may ask for the runs in those, and only those. Of a text without any, such a column says nothing. A bit per column says which kind it is. What this has to get right:

- Tabs, line breaks and letters beyond ASCII end a stretch, in the file and in the question alike. A text that contains them is asked for by its other parts.
- Upper and lower case are both printable, so `-i` changes nothing.
- A stretch that is cut by the end of a slice is no loss, because the whole of what the question looks at lies within one slice. For the same reason the question only counts a stretch as long as it is within its first 34 bytes.
- Records with a NUL are collected in blocks of their own. Else one small picture would take the full filter from the sources around it.

A text with exactly four printable characters is asked for with two runs, and in a model of 100 MB those come together by chance. Such a search still reads some of them again.

It comes in chunks of 512 columns. Their rows are packed in groups of 4 KB, which takes a third of the space, and a search stops in a chunk as soon as no column is left.

### What a search asks of the system

On Linux it hardly matters, but on Windows to open a file, or to ask whether there is one, costs 5 to 20 times as much. So these calls were counted, `strace -f` from the start of `main`: opened (of these, not there) / asked about / directories listed / threads and processes started.

| Search | Before | Now | git |
|---|---|---|---|
| bare, `-n1` | 28 (11) / 36 / 2 / 0 | 13 (3) / 12 / 4 / 0 | 25 (7) / 68 / 3 / 0 |
| bare, `-n1 -p` | 58 (17) / 90 / 10 / 2 | 16 (6) / 12 / 6 / 0 | 28 (10) / 68 / 9 / 0 |
| bare, `-n5 -p` | 89 (16) / 146 / 26 / 4 | 18 (6) / 12 / 7 / 0 | 28 (10) / 68 / 21 / 0 |
| clone, `-n1` | 36 (10) / 39 / 2 / 0 | 20 (3) / 10 / 4 / 0 | 34 (12) / 55 / 3 / 0 |
| clone, `-n1 -p` | 69 (20) / 81 / 19 / 2 | 26 (8) / 12 / 6 / 0 | 39 (16) / 55 / 18 / 0 |
| linked worktree, `-n1` | 30 (9) / 38 / 2 / 0 | 16 (3) / 11 / 5 / 0 | 31 (11) / 93 / 3 / 0 |

"Before" with `-p` has the git in it that used to print. The clone and the worktree have a `~/.gitconfig` with an include and a `.gitattributes`. What went:

- **One listing instead of many questions.** Whether a git directory has `packed-refs`, `shallow`, `info`, `commondir` and so on is in the list of its names, which is read once.
- **Nothing twice.** The current folder was resolved, HEAD was followed, and some files were asked about up to three times.
- **How many cores there are** is a dear question on Linux: the runtime reads the files of the control groups, 0.27 ms. It is asked when helpers are wanted, and most small searches never want any.
- **Attributes** are not looked up for `-S`, which has no use for them unless something is printed or converted.

Five questions have come since these were counted, for every search, and they are not in the table: whether something else is called HEAD, a branch or a tag (four), as git says so each time, and whether the mailmap is a link.

**At the end** the program leaves as soon as the last byte is out. To give back the memory and the mapped packs first, piece by piece, took up to a millisecond of every search, and the system does it anyway.

What is left: the first look at the current folder asks once for each part of its path, and every pack is opened, with its index. To map a pack only when an object of it is wanted would need a cell that is filled later, which safe Blood has not.

### Starting without a process

Starting a process takes a millisecond on Linux and tens of them on Windows, so an ordinary search starts none.

- **Settings** are read from git's files (`src/configfile.blood`): all scopes, `include`, and `includeIf` with `gitdir:`, `gitdir/i:` and `onbranch:`. Anything unusual is asked from git, and so is a file with a mistake in it.
- **What only git knows about itself**, its version and where it was built to look for the system's settings, is asked once and kept with the path, size and time of the git that was asked. The small `git.exe` in the `cmd` folder of Git for Windows is kept together with the real one behind it. A script is asked every time.
- **Whether git trusts the repository** (`safe.directory`) is asked once per repository and remembered, see the differences below. At the same time git's list of settings is compared with ours. If they ever differ, that git is asked every time from then on. The first search does not wait for that answer either: it goes on with the settings as it has read them, and holds back what it has to say until git has confirmed them. If git says something else, nothing has been printed, and it begins again. Only where a program converts files it waits first, as nobody should run one that a stranger's repository names.
- **On Windows a git costs more than what it is asked.** Two habits made it three times as long. One git was to tell its settings and its version, by its own trace (`GIT_TRACE2_EVENT`), and with that on it looks through all processes of the machine for the one that has started it: 30 ms in the place of 9. Now it is asked for the settings alone where the note says which git it is, and for the version by a second one beside it where there is no note. And a program that is started with its streams in our hands gets a console that nobody sees, which takes 7 ms, unless it is told to do without. git does without, and what it starts itself opens no window either. The first search in a repository with the settings of Git for Windows, `-n1` in one folder, medians of eleven: 61 ms before, 27 now, git 16. With an empty cache folder 64, 31 and 17. From the second search on it is 14.
- **Files that a program converts** (`diff.*.textconv`) used to cost a run of git per search. Git for Windows has such a program for PDF and Word files, so this was the ordinary case there: 0.4 seconds each time. Now git is asked for the text of each version once, in one go, and it is kept beside the index (`src/converted.blood`) under all that it depends on: the id and the name of the file, the program, and the rules for how git writes a file to the disk, as that is what the program gets to read (`core.autocrlf`, `core.eol`, filters, which may be told the whole name, and the attributes for line ends, ids and encodings), and `cachetextconv`, with which git keeps such texts itself. Whether a file is converted is asked once per path, each kept text is searched once, and only the commits that have such a file are looked at again. What is printed of these comes from the same texts, see below.

Printing with options that are git's still starts one (see below).

### Dates, as people write them

`--since`, `--until`, `--after` and `--before` used to run `git rev-parse` in every such search, only to make a number of `2.weeks`: 2 to 3 ms on Linux and 15 to 50 on Windows, for a form that everybody uses. Now the step that reads the question takes as long with a date as without one: 0.7 ms instead of 2.3 in a repository of 42,721 commits. `src/ages.blood` is a port of git's `approxidate`, which takes any text at all and never says that it did not understand. So there is nothing to go by but its code, and the order in which it looks for things is kept, the odd results too: `Nov 2008 12:00` is October 30th, and `tomorrow` is now.

Most of the work is in the time zone (`src/zone.blood`). `mktime` wants to know whether a time of day was read from a clock in summer or in winter, and `--since=2026-07-01`, asked in December, means the time by the winter's clock. `std` tells the offset of a moment and not that, so the file of the zone is read here (`TZ`, `/etc/localtime`), with the rule at its end for the years to come, and each answer is checked with what `std` says about that moment. The C libraries differ:

- **glibc** looks for the nearest time with the wanted kind of clock, week by week in both directions, and takes the offset it had.
- **macOS** takes the last shift of each kind that the file has. Where that is another answer than glibc's, git is asked.
- **Windows** has no such file, and its C library applies this year's rule to every year. A time read from the clock of now goes back by the offset of now, so `2026-12-01`, `noon` and `1 month ago` need no more than that. A date with a time and no zone is done here for this year only. If `TZ` is set, only what needs no zone at all is.

Two rules depend on git's version: `today` is a word since 2.55, and `noon yesterday`, asked in the morning, was the noon before that until then. A git that was built between 2.54 and 2.55 calls itself 2.54, so where the two disagree for that one, it is asked.

Git is also asked, as before, for texts beyond ASCII, numbers that do not fit into its own (`5000000000 seconds`), anything before 1970 or after 2099, times that the clocks show twice or never, the 61st second of a minute, a zone with leap seconds or one that cannot be read, a day whose clocks were not set as now within seven years of it, and with `GIT_TEST_DATE_NOW`.

## Why it is still correct

- **The count of a version is exact.** Kept lines are byte for byte the same on both sides, and a text without a line break lies within one line. The end of a file without a final line break is marked in the record and searched on its own.
- **A patch is a list.** It is made from four trees, by path, and refused when a tree is not in order. A commit only counts as fully known when the list it builds on is, too.
- **The filter only rules out.** For every place where a text can be there is one column with all the runs that are asked for. Two runs may share a bit, which costs time and not correctness.
- **Renames are git's.** `src/rename.blood` follows `diffcore-rename.c`: exact matches, the same basename guesses, the same similarity estimate, the same limits, and the same warning when there are too many files. Copies follow it as well, in `src/copies.blood`.
- **The diff behind `-G` is git's.** `src/xdiff.blood` follows `xdiff/` line by line, heuristics included, because which lines count as changed depends on them.
- **Regular expressions are glibc's,** including where glibc departs from POSIX. Where the answer depends on something that cannot be known, such as the character table of a locale, the text counts as *unsure*, and git is asked about that commit.
- **A line beyond ASCII is settled here whatever the locale is called** (`Regex.distrust`, `rx_settle`). A name like `en_US.UTF-8` means UTF-8 if that locale is installed, and else bytes, and nobody can see which without asking the C library. It used to make every such line unsure, and as the benchmark runs with `LC_ALL=C`, nobody noticed that ordinary searches started up to a hundred gits. Now the pattern is compiled for both, and what both say about a line is certain: `a.*b` is the same for one character and for two bytes. The library that git brings along on Windows knows only bytes, so there one reading is enough unless the pattern asks for letters. And in every locale a match among characters of ASCII with another one behind it is a match, and one before it where the pattern asks for words. The first after a character beyond ASCII does not count: in GBK, Big5 and Shift-JIS it may be the second half of that, so in those not even a plain word is certain by itself.

| Homebrew without a commit-graph, `LC_ALL=en_US.UTF-8` | git | Before | Now | gits before and now |
|---|--:|--:|--:|--:|
| `-G. --name-only --format= -n500` | 761 ms | 346 ms | 157 ms | 13, 0 |
| `-G. -p --format= -n500` | 1.17 s | 449 ms | 246 ms | 13, 0 |
| `-G'import.*from' -p -n60` | 17.0 s | 730 ms | 326 ms | 8, 0 |
| `-G'foo.*bar' --stat` | 16.6 s | 4.85 s | 652 ms | 77, 0 |
| `-Ginstall -i -p -n100` | 500 ms | 523 ms | 109 ms | 18, 0 |

`locales.py` compares this with git in twelve installed locales and two dozen names of others, 66,000 questions, and 60,000 more with a git that was built with the library for Windows. macOS has rules of its own, see below.
- **The walk is git's.** `src/walk.blood` follows `revision.c`, both when it streams and when it has to sort first, because equal and backwards dates make the order depend on the method.

### Which commits a command line names

Names are turned into commits here. `src/revs.blood` takes a word apart as `handle_revision_arg` does: `r^!`, `r^@`, `r^-2`, `A..B` and `A...B`. `src/names.blood` follows git's object-name.c for what is left: branches, tags, short ids, `HEAD~3^2`, `v1.2^{tree}`, `v1.2-14-g2414721`, `HEAD:src`. `src/reflog.blood` knows `@{2}`, `main@{yesterday}`, `@{-1}`, `@{u}` and `@{push}`, from the reflog and from the settings of the branch and its remote. Where git only warns, of a name with two meanings or a reflog with a gap or one that does not go back so far, the same warning comes from here. Where it gives up, it gets to say so itself.

- **`:/text` and `HEAD^{/text}`** are the youngest commit with a text in its message, from all refs or from one commit on. That is a walk without limits with a filter of its own, so it is the usual one (`src/youngest.blood`), with all cores reading ahead where there is no commit-graph. The pattern is for the message as a whole: a dot fits a line break and `^` only the very beginning. In such a text glibc finds a `^` or `$` in the middle of a pattern at places where there is no start and no end, `.^` in every one for example, so such patterns are for git.
- **A name may be read twice.** Where `main@{yesterday}^{/text}` finds nothing, git takes everything from the `@{` on for a date, and as it makes something of nearly any text, the answer is a commit all the same. `@{-1}^{/text}` is the commit that was checked out before, if it was one and no branch.
- **`--reflog`** begins with all that any reflog names, each from its oldest entry on, in the order of git (`src/ends.blood`). Dates decide what comes next, so that order only shows where dates are equal.
- **`--no-walk`** sorts the commits that were named by their dates and takes no other. git forgets about it as soon as a limit with `-n` or a commit to exclude comes behind it, and then goes along the history after all. Beside an order or an excluded commit it is left to git, as too much depends on what stands where and on whether there is a commit-graph.
- **`--max-age`, `--min-age`, `--since-as-filter`, `--min-parents`, `--max-parents`, `--default`, `--single-worktree`** are limits and names like others. `--encoding=UTF-8` is what git does anyway.

**`A...B`** is excluded history like any other, once it is known where the two sides part. But git reads commits to find that, and all that it has read by then counts as read when its walk begins: when it excludes a commit, it excludes the ancestors as far as it has read them. In a history with odd dates the walk ends elsewhere then, and under path limits it follows another side of a merge. The answer of `git merge-base` alone is not enough for that: a history of nine commits is in `setups.py` where `t8...t7 --since=...` prints a commit too many. So `src/bases.blood` follows `commit-reach.c` step by step and notes what it reads. git has changed that part twice:

- up to 2.54 it goes on until all that waits is common to both sides,
- in 2.55 until the last commit is done with that was not common when it was put there,
- since 2.56 it also stops when one side has nothing left, if the commit-graph numbers the commits in a way that makes this safe.

What comes next is decided by dates alone, or by levels, or by the corrected dates of the commit-graph, depending on the version, the graph and `commitGraph.generationVersion`. Of several common commits those are dropped that are ancestors of others, for which git has two ways, with and without a graph. One case cannot be told: two commits with the same number and the same date, where the order is up to the sort of the C library. That goes to git.

**`--branches`, `--tags`, `--remotes` and `--glob`** read only the refs whose names begin like the pattern. In a clone with 12,000 remote branches that takes 0.8 ms for `--branches` and not 10, as they stand in a row in `packed-refs`. A `packed-refs` of more than 100 KB is not read at all for a single name: it is mapped, and the name is looked up in it, as it is in order. In that clone, whose file has 1 MB, that saves 0.7 ms of every search, and one for the newest hit takes 1.8 in all. And with `--all` or `--branches` the commits at the ends of a thousand branches and more are read on all cores where no commit-graph knows them: 26 ms for 9,000 of them instead of 68.

**While git packs refs.** `git gc` and `git pack-refs` write a branch into `packed-refs` and then remove its file. Whoever reads the file `packed-refs` first and looks for the others after that can miss a branch in between, and `--all` would lack its hits without a word. So whoever finds no file for a ref asks whether `packed-refs` is still the same as when it was read, by its size, times and number. If it is not, git answers this one, as it reads the two in the other order.

What an `--exclude` counts for and when it is forgotten is as in git: for the next of these options, and for `--branches` by the short name.

**How a commit was reached** can be asked: `--left-right`, `--left-only`, `--right-only`, `%m`, `--source` and `%S`. The walk keeps a flag for the left side and the number of a name for each commit. `--cherry-pick` and `--cherry-mark` compare the patches of both sides, which is not done here. But often all commits are on one side, as in `--cherry-pick main..topic` or where one is an ancestor of the other, and then there is nothing to compare.

### Reflogs

`-g` does not walk along the history. Each entry of a reflog counts by itself, as often as it names the same commit, with its own time for `--since` and `--until`, and with its own message for `--grep-reflog`. `src/ledger.blood` is a port of git's reflog-walk.c. It takes the place of the walk in the first look, which goes to the end here: a reflog has some hundreds or thousands of entries, and of those many are the same few commits. What has been found out about a commit, and what was painted of it, holds for every other entry that names it. No index has a say in it, and none is made.

- **A reflog is read from its end on,** no further than somebody asks. So is the one behind `HEAD@{2}` and `@{-1}` now.
- **Trees are compared ahead** under path limits: 1,024 entries at most, shared among the cores. The changed-path filters of a commit-graph help, which git does not ask here.
- **What git does, and nobody would guess.** Only names behind the last `-g` are reflogs: `git log main -g` shows nothing at all. `HEAD@{1}` begins with that entry and goes on. A date in the brackets does as well, but a number of nine digits or more is a date for the commit and the number of an entry for the reflog. `HEAD@{now}` makes git print dates in place of numbers, and so does `--date`, but not `log.date`. A reflog that is missing or empty gives way to that of the branch that it stands for, and keeps its name. `git log -g origin/main` says `refs/remotes/origin/main@{0}` and `git log -g main` says `main@{0}`. With `--all` or several names the newest entry in front comes next, and of two with the same time the one of the reflog that was named first. An entry whose commit is gone keeps its number and is not shown. With `--oneline` the message of the entry takes the place of the subject, and `-z` does not change its line end.
- **Damaged lines are passed over,** as in git: one without a line end, without a `>`, with a time of 0. Left to git is what the C library reads in its own way: a sign in front of the time, more than four digits in the zone, a time with more than eleven digits, a NUL.
- **The rest goes to git:** what git refuses (`--reverse`, `--graph`, excluded commits, `--cherry`), names with `~`, `^` or `..`, `--reflog` or `--no-walk` beside it, `--follow`, `--full-history` and its like, `--source`, other orders, `--exit-code`, a date in brackets that is written as a number or is not clear, and two linked worktrees with entries of the same second, as git takes them in the order of the disk. Where git would be given single commits to print, as with a message in another encoding, it gets the whole question, for it knows nothing of a reflog without `-g`. If that turns up when some hits are out already, it goes on behind them.

### What it does not support goes to git

Anything else runs `git log` with the same arguments, before a byte is printed. Refusing would have been simpler. But this program stands in for `git log` in scripts and in the hands of coding agents, where an error helps nobody and a slow right answer does. `PICKAXE_NO_GIT=1` shows the reason instead and exits with 125.

What stands before `log` is git's own. `-C`, `--no-pager` and `-c name=value` are done here: such a setting comes after those of all files, as with git, and every git that is started here for a part of the answer gets it in the variable in which git passes it on. `--git-dir` and `--work-tree` go to git.

There are two shades of this:

- **All of it goes to git:** options that change the walk in rarer ways (`--show-linear-break`, `--cherry-pick` where both sides have commits, `--remove-empty`, `--bisect`, `--exclude-hidden`, `--alternate-refs`, `--unpacked`, `--maximal-only`, `--max-count-oldest`, `--exclude-first-parent-only`), names from `--stdin`, a path in the index (`:file`), `--no-walk` together with an order, sides, a graph or excluded commits, and `--no-walk=unsorted` where git goes along the history after all, replace refs, grafts, partial clones, SHA-256 and reftable repositories, settings for other encodings than UTF-8, for attributes from a tree (`attr.tree`) or for an algorithm of a single driver (`diff.NAME.algorithm`), submodules that are left out together with `--follow`, `-L`, `-c`, `--cc` or `--find-copies-harder`, a damaged commit-graph, and any git older than 2.46, whose answers were not compared.
- **Only the printing goes to git:** what a filter has found, in colour, where only git can say what that is; and numbers for `--stat`, `-U` or `-M` that git reads in a way of its own. The commits are found here, and git is given just those. To show a patch it unpacks and searches all files of a commit again, which takes longer than finding it did. So up to one git per core shows a part of the hits, and what git puts between two commits is put between the parts.

## What was measured

The steps of the first version, on a cloud machine with 4 cores of an Intel Xeon at 2.1 GHz. The steps below were timed while other work was running, so they compare with each other only roughly. The benchmark was run with the machine idle.

`-S` with a text that occurs twice, on git's own repository:

| Version | First search | Later | Verdict |
|---|---|---|---|
| git 2.98 | 13 to 17 s | the same | |
| 1. Each version against its delta base in the pack, one thread | 7.5 s | | Records came to 1.1 to 1.3 GB, because git picks bases by size, not by history. Too much to search or to keep |
| 2. The same, with hashes of windows of lines remembered | 3.4 s | | Faster, and still too large |
| 3. Each version against the one before it in the history | 1.9 s | | 246 MB of records |
| 4. With an index that repacks blocks while searching | 5 s | 0.1 s | Compressing twice was wasted, and the index took 278 MB |
| 5. A version without a predecessor against the last one at its path; blocks compressed once | 3.6 s | 36 ms | The index halved, to 134 MB |
| 6. The batches of the walk grow, so `head` gets its lines early | 2.9 s, or 1.5 s without an index | 30 ms | Kept |

For `-G`, on the same repository:

| Version | `-Gregister` | |
|---|---|---|
| git 2.98 | 31.6 s | |
| A diff for every pair with a matching line on both sides | 3.9 s | |
| Counts and hash sums of the matching lines first, a diff only when they agree | 1.4 to 1.8 s | Kept |

What lost:

- **An inflater of our own.** Tuned for the short streams in packs, it was 1.6x as fast as the standard library's below 512 bytes and 1.13x over a whole pack. The first search gained 2% (1478 to 1446 ms), which is not worth 1,170 lines.
- **Working on git's deltas instead of on lines.** A delta copies bytes from anywhere, so a text can lie across a seam, and what the count needs is the change to the *previous* version. A pack's bases are rarely that.
- **Describing only parentless commits by the one before.** Real snapshots have parents, so it never ran, and the list of changed files grew to 316 MB for 3,000 of them. As patches, all lists together take 4 MB.
- **Tables used where they lie in the mapped file.** It saves a copy, but the compiler cannot prove such views safe across threads. Taking tables in when they are first needed costs about the same.
- **Texts of 8 to 32 MB in the index.** 180 MB more memory for the first search, and the later ones gained nothing.

### The benchmark

The benchmark, the chart and the sweep of 190 forms were measured with this version. Four other tables below were measured shortly before its last changes, with `ff83fed`: those of `few.mjs`, `head.mjs` and `usual.mjs`, and the comparison with the version before in turns. So were some of the single numbers from an M2 and a Windows laptop. What came after it concerns a stretch of the history that is searched again, large binary files with `-G`, and the size of the batches with an index.

`bench/run.mjs`. Whole programs, output through a pipe, all cores for everyone. Six searches of the whole history per repository, chosen from the pinned tree by a rule in `bench/repos.mjs` that was fixed before anything was timed: the word in the most files, a word that occurs once, one that never does, one added recently, the rare one as a `-G` pattern, and the common one within the largest folder. Then the common word again in one file, the source file that the newest 1,000 commits changed most often, and in one small folder, the one of 10 to 100 files whose source files they changed most often. And the newest five hits of the common word (`-n5`), once with `-S` and once with `-G`.

git gets one pack, a commit-graph with changed-path filters, a warm cache and `core.deltaBaseCacheLimit=2g`.

The fourth repository is git's with what tools that save the working tree leave behind: 3,000 refs, each a commit on one of the newest 1,500 of the main line. Of 60, 14 change nothing, 14 one or two files, 10 have another commit's files (39 to 450 differ), and 22 add a folder of 25,493 files that is nearly the same each time. Below them the main line gets what a project with machine learning in it has: 10 models of 1 to 100 MB in 53 versions, 496 MB together, and 300 pictures of 2 to 60 KB. A model is a short list of names followed by its numbers, nearly random bytes with zeros among them, and the next version has other numbers. These proportions were counted in a real repository. (Until the second version the large files were 200 MB of JSON, which hid what the filter did with binary files.)

The times are medians over the rounds, and a workload of several searches is their **geometric mean**. A plain mean of searches that take 80 seconds and 0.1 hides the second kind. First: with no index, building and saving one included. Later: with it.

| Repository | git | First search | Later | Index | Packs | Memory, first search | git |
|---|---|---|---|---|---|---|---|
| express, 6,200 commits | 330 ms | 101 ms, 3.3x | 8.9 ms, 37x | 5.9 MB | 11 MB | 110 MB, 96 MB without mapped files | 84 MB |
| git, 83,000 commits | 13.0 s | 2.1 s, 6.1x | 79 ms, 163x | 130 MB | 335 MB | 799 MB, 400 MB without mapped files | 2377 MB |
| rust, 353,000 commits | 1 min 7 s | 8.9 s, 7.6x | 375 ms, 179x | 439 MB | 1226 MB | 1970 MB, 644 MB without mapped files | 3483 MB |
| git and 3,000 snapshots, `--all` | 2 min 28 s | 3.3 s, 45x | 89 ms, 1,653x | 286 MB | 868 MB | 1338 MB, 809 MB without mapped files | not measured |

Memory is the largest resident size of the search for the absent word. A mapped pack counts in it as far as it has been read, though the system can take that back at any time.

One file or one small folder, without any index and with a large one beside it. The two only differ where the folder has more than 64 files, so that the index is used if there is one.

| Repository | Path | git | No index | With one |
|---|---|---|---|---|
| express | `lib/response.js` | 31 ms | 14 ms, 2.2x | 17 ms, 1.9x |
| express | `examples` | 45 ms | 15 ms, 2.9x | 19 ms, 2.4x |
| git | `odb/source-files.c` | 53 ms | 26 ms, 2.1x | 26 ms, 2.1x |
| git | `odb` | 232 ms | 62 ms, 3.7x | 51 ms, 4.6x |
| rust | `compiler/rustc_span/src/symbol.rs` | 408 ms | 129 ms, 3.2x | 134 ms, 3.0x |
| rust | `compiler/rustc_trait_selection` | 1.8 s | 310 ms, 5.7x | 330 ms, 5.4x |
| snapshots, `--all` | `odb/source-files.c` | 180 ms | 61 ms, 2.9x | 63 ms, 2.9x |
| snapshots, `--all` | `odb` | 396 ms | 88 ms, 4.5x | 71 ms, 5.6x |
| snapshots, main line | `odb/source-files.c` | 58 ms | 27 ms, 2.1x | 28 ms, 2.0x |
| snapshots, main line | `odb` | 234 ms | 62 ms, 3.8x | 62 ms, 3.8x |

The newest five hits of the common word, in the same two ways:

| Repository | Search | git | No index | With one |
|---|---|---|---|---|
| express | `-S` | 8.4 ms | 4.9 ms, 1.7x | 4.8 ms, 1.7x |
| express | `-G` | 8.6 ms | 5.0 ms, 1.7x | 5.1 ms, 1.7x |
| git | `-S` | 47 ms | 17 ms, 2.7x | 17 ms, 2.7x |
| git | `-G` | 51 ms | 19 ms, 2.7x | 19 ms, 2.6x |
| rust | `-S` | 97 ms | 34 ms, 2.9x | 35 ms, 2.8x |
| rust | `-G` | 95 ms | 29 ms, 3.3x | 34 ms, 2.8x |
| snapshots, `--all` | `-S` | 930 ms | 24 ms, 39x | 25 ms, 37x |
| snapshots, `--all` | `-G` | 1.7 s | 25 ms, 70x | 26 ms, 68x |

The common word in a part of the history: the last 200 commits, which are thousands in rust, where each is a merge, the last 30 days before the newest commit, and the newest five hits by one author or with a word in the message. With all snapshots none of this is a small part for git, which compares each of them:

| Repository | Part | git | No index | With one |
|---|---|---|---|---|
| express | `HEAD~200..` | 32 ms | 7.3 ms, 4.4x | 9.8 ms, 3.3x |
| express | `--since`, 30 days | 7.0 ms | 4.7 ms, 1.5x | 4.5 ms, 1.5x |
| express | `-n5 --author` | 13 ms | 11 ms, 1.2x | 11 ms, 1.2x |
| express | `-n5 --grep=fix` | 9.7 ms | 8.6 ms, 1.1x | 8.4 ms, 1.1x |
| git | `HEAD~200..` | 304 ms | 57 ms, 5.4x | 56 ms, 5.5x |
| git | `--since`, 30 days | 141 ms | 31 ms, 4.6x | 31 ms, 4.5x |
| git | `-n5 --author` | 15 ms | 12 ms, 1.2x | 12 ms, 1.2x |
| git | `-n5 --grep=fix` | 40 ms | 20 ms, 2.0x | 20 ms, 2.0x |
| rust | `HEAD~200..` | 2.8 s | 103 ms, 27x | 475 ms, 5.8x |
| rust | `--since`, 30 days | 1.3 s | 56 ms, 23x | 218 ms, 5.8x |
| rust | `-n5 --author` | 73 ms | 42 ms, 1.7x | 49 ms, 1.5x |
| rust | `-n5 --grep=fix` | 55 ms | 27 ms, 2.1x | 29 ms, 1.9x |
| snapshots, `--all` | `HEAD~200..` | 3 min 55 s | 72 ms, 3,266x | 174 ms, 1,353x |
| snapshots, `--all` | `--since`, 30 days | 3 min 43 s | 73 ms, 3,040x | 176 ms, 1,266x |
| snapshots, `--all` | `-n5 --author` | 32 ms | 23 ms, 1.4x | 24 ms, 1.4x |
| snapshots, `--all` | `-n5 --grep=fix` | 57 ms | 28 ms, 2.1x | 28 ms, 2.0x |

Each search of the whole history on its own:

| Repository | Contender | common | rare | absent | recent | `-G` | one large folder |
|---|---|---|---|---|---|---|---|
| express | git | 440 ms | 362 ms | 347 ms | 294 ms | 808 ms | 95 ms |
|   | first | 127 ms | 123 ms | 120 ms | 125 ms | 124 ms | 35 ms |
|   | later | 19 ms | 6.1 ms | 3.6 ms | 6.7 ms | 8.7 ms | 20 ms |
|   | no index at all | 80 ms | 60 ms | 61 ms | 66 ms | 64 ms | 30 ms |
| git | git | 13.9 s | 13.9 s | 12.9 s | 14.2 s | 27.8 s | 4.8 s |
|   | first | 2.7 s | 2.7 s | 2.6 s | 2.6 s | 2.5 s | 824 ms |
|   | later | 299 ms | 33 ms | 19 ms | 242 ms | 36 ms | 144 ms |
|   | no index at all | 1.6 s | 1.6 s | 1.6 s | 1.6 s | 1.6 s | 696 ms |
| rust | git | 1 min 40 s | 1 min 22 s | 1 min 27 s | 1 min 27 s | 3 min 12 s | 7.7 s |
|   | first | 11.8 s | 11.4 s | 11.8 s | 11.9 s | 11.7 s | 2.3 s |
|   | later | 734 ms | 183 ms | 101 ms | 200 ms | 236 ms | 3.9 s |
|   | no index at all | 8.8 s | 8.2 s | 8.0 s | 8.2 s | 7.9 s | 2.2 s |
| snapshots | git | 3 min 57 s | 4 min 1 s | 3 min 50 s | 4 min 20 s | 7 min 39 s | 6.7 s |
|   | first | 4.1 s | 4.1 s | 4.0 s | 4.0 s | 4.0 s | 1.2 s |
|   | later | 224 ms | 42 ms | 24 ms | 290 ms | 53 ms | 148 ms |
|   | no index at all | 2.4 s | 2.6 s | 2.6 s | 2.6 s | 2.0 s | 1.0 s |


Five rounds each for pickaxe, 15 for the single files, the folders and the newest hits. git had five on express and three on git. On rust and with the snapshots, where a round takes it 9 and 23 minutes, it had one for the searches of the whole history and for a part of the snapshots, in the first of the three runs of the benchmark. Everything else was measured in each of them, and the middle one is kept.

Cloud machines differ, and so do the hours of a day on one of them. So this version and the last published one were also compared in turns, each with an index of its own. The time of this one, the published one being 1, without an index and later, for the whole history the geometric mean of five searches:

| Repository | Whole history | Largest folder | Newest five | Last 200 commits | Last 30 days | `-n5 --author` | `-n5 --grep` | One file | Small folder |
|---|---|---|---|---|---|---|---|---|---|
| express | 1.00, 1.04 | 1.01, 0.92 | 1.01, 1.02 | 1.00, 1.07 | 0.82, 0.70 | 0.10, 0.40 | 0.08, 0.32 | 0.93, 0.85 | 1.00, 0.92 |
| git | 1.02, 1.05 | 1.01, 0.91 | 1.04, 1.03 | 0.35, 0.99 | 0.27, 0.97 | 0.01, 0.05 | 0.01, 0.08 | 0.99, 1.00 | 1.02, 0.84 |
| rust | 1.01, 1.01 | 1.01, 0.79 | 0.93, 0.99 | 1.04, 0.99 | 1.29, 1.03 | 0.00, 0.07 | 0.00, 0.04 | 0.98, 0.95 | 1.01, 1.03 |
| snapshots, `--all` | 1.02, 1.03 | 0.95, 0.92 | 1.03, 1.02 | 0.99, 1.03 | 0.92, 1.08 | 0.01, 0.09 | 0.01, 0.11 | 1.01, 0.93 | 1.02, 0.83 |

Fifteen rounds in express, seven in git and three in the others, so a tenth in one of those is chance. An author or a word in the message used to be for git at the very end. The one that takes longer is the last month of rust as the very first search: the first hits are printed one by one while the rest is compared, the first after 31 ms in both, and all of them after 720 instead of 600. git takes 1.3 s.

Jujutsu 0.46 has the closest thing to a rival, `jj log -r 'diff_lines(...)'`. It is not in the chart, because it answers another question: with its own diff, and merges compared with a merge of their parents, 20 of 84 commits on express were different from `git log -G`. It took 1.9 s where git took 0.8 s. The other tools we found are front ends that run git.

### The second version

The first version did well in its benchmark and badly on the repository it was made for, which has 3,000 snapshots with parents. The program before and after, on the fourth repository as it was then, for a word that never occurs, on one machine:

| | First version | Second |
|---|---|---|
| First search with `--all` | 7.8 s | 3.6 s |
| Later | 646 ms | 18 ms |
| From the start to the search | 220 ms | 5 ms |
| Memory, first search | 2,401 MB | 743 MB |
| Index | 534 MB, more than the packs | 148 MB, a third of them |
| Processes started | 1 or 2 | 0 |

And for searches of one file or folder without an index, against git: `builtin/log.c` in git's repository took 720 ms (git 164) in the first version and 69 in the second, `compiler/rustc_lexer` in rust 7.3 s (git 0.1) and 0.05.

Where it was a trade, this is how it was decided:

- **The text of big records.** Leaving it out makes the index small and a search that hits those records slower. So it is only left out when the index would exceed 40% of the packs, and always from 8 MB on.
- **Patches for shorter lists.** From 256 files on they would save a few megabytes more. But rust has thousands of merges with some hundred files each and nothing alike, and looking for a neighbour in vain made its first search 20% slower. At 2,048 the difference is gone.
- **Memory on rust** stays at 2 GB, of which 1.3 GB is its pack, mapped. The rest is tables, buffers of the workers and the lists of files.

**Where less memory is to be had,** for later: in a first search every core keeps up to 48 MB of what it has unpacked, as the next version is described by it (`History` in `src/history.blood`). With 4 cores that is a quarter of what git's repository takes, with 16 it would be 768 MB. How much of it is needed depends on the repository (`PICKAXE_MEMORY` sets it for a trial, medians of 7 and 3):

| Kept per core | git | rust |
|---|--:|--:|
| 48 MB | 5.34 s, 774 MB | 21.8 s, 2,001 MB |
| 32 MB | 5.29 s, 730 MB | |
| 16 MB | 5.31 s, 676 MB | 24.9 s, 1,797 MB |
| 8 MB | 5.37 s, 622 MB | 27.1 s, 1,765 MB |
| 4 MB | 5.73 s, 608 MB | |

So it could go by the size of the packs, or be shared out among the cores.

### The third version

The second version was tried on a real repository with models in its history, and read all of them again in every search. The two versions on the fourth repository above, which has such files now, medians of five searches each on one machine:

| Later search | Second version | Third |
|---|---|---|
| common word | 875 ms | 190 ms |
| rare word | 750 ms | 31 ms |
| word that never occurs | 676 ms | 19 ms |
| recent word | 797 ms | 243 ms |
| `-G` | 680 ms | 39 ms |
| one large folder | 810 ms | 145 ms |
| Geometric mean of these six | 761 ms | 73 ms |
| 300 pictures in one commit, git: 80 ms | 778 ms | 22 ms |
| Memory, absent word | 1,010 MB | 66 MB |
| Index | 277 MB | 284 MB |
| Where a program converts files, `--all` (measured with other work going on) | 1.4 s | 43 ms |

What was decided on the way:

- **Runs of three bytes in readable stretches, not of four.** Four are rarer one by one, but a short text has fewer of them, and chance comes out about the same. With three, both kinds of columns share their rows.
- **Four characters in a row, not six or eight.** A longer stretch would leave fewer bits, but could say nothing about shorter texts.
- **The direct way for folders with many files** is only tried when the index has a lot to read. Trying it first cost a rare word in a large folder 7 to 25 ms of 37. As it is, a common word in a folder that does change a lot pays 5 to 15% more.
- **The size of a version** comes from the pack's own header. Unpacking a few models to see how large they are took half a second.

### Searches that end after a few hits

For the newest few hits of a common word git looks at the newest commit, then at the next, and stops at the last hit that is wanted. This program used to load the history and ask the index about all of it first, so git won `-n1` by up to 59x. Now a search with `-n` begins like git, with three advantages: it settles a commit without looking at all of it, it has all cores, and it knows from the index whether a text is a common one.

**A first look at the newest commits** (`src/newest.blood`). The walk is the one for path limits, which reads commits from the commit-graph as it gets to them, and neither the history nor a table of the index is loaded.

- **Commits stream.** Whoever is free takes the next one, and results are taken in order. When enough hits stand in front without a gap, everything stops, even in the middle of a file. The first commits are settled on one core, because to wake the others takes 0.7 ms, longer than most of these searches need.
- **A commit is settled as early as possible** (`src/settle.blood`). For `-S`, one changed file whose two counts differ makes it a hit whatever the other files say, so the small files come first, and a file of megabytes is not unpacked if it can be helped. For `-G` the same holds for one whose changed lines match. git looks at every file of every commit, which costs it 80 ms in one commit near the top of rust.
- **When exactly is that certain?** Not before it is known that a commit has no more files that came and went than git's limit for renames, because git says something about that. Not when a program converts files, because git converts all of them first and stops if one fails. A file that came is only a hit by itself if none went, or if none of those that went has the same count, whatever git pairs it with. Attributes are asked before a match of `-G` counts, and a line that depends on the locale is never certain. All that is left goes to the code that judges every other commit, for this one commit, and to git if that says so.
- **A commit with a lot in it is taken apart** into parts of some files each, the small ones first, and whoever is free takes the next part.
- **Folders that are new are opened one at a time.** A saved working tree can add 25,000 files. If nothing went, the first of them that holds the text settles it. A folder in which nothing was found is remembered by its tree, and the next snapshot has the same ones.
- **With path limits the walk itself is the work,** because it compares trees to find its way. It goes on between two commits that are settled. Of a merge it only asks whether it differs from a parent, so the first difference ends the comparison, as in git.
- **The walk leaps.** The changed-path filters rule out nearly every commit for a file or a small folder. git goes by each of them all the same: it takes it from its queue, reads its parents, asks the filter, and queues the first parent. As long as one commit is waiting alone, what comes next is certain, so here the way to the next commit that may change something is a loop over the bytes of the commit-graph: a date, a filter, the place of the first parent. Those in between get no number, no flags and no place in any table. That is safe as long as the walk has not come by one of them before, where it would end. It can only have done that where dates run backwards, so a leap knows the youngest date on its way, and if that is not older than all the walk has seen, it is made once more, step by step. The leaps that were made to compare ahead are kept for the walk. Whoever leaps before the walk has a limit, though: with thousands of branches off one quiet line each of them has the whole line behind it, and followed one by one to the end that is the square of the history. A survey of all commits marks what it has gone over and stops where it comes by a mark, and a look ahead goes no further than its 64 to 4,096 commits. With 8,000 branches off a line of 80,000 commits that is 0.1 seconds, where git takes 0.23, and without the limits it was 12 to 19.
- **A short look wakes nobody** where there are filters. The trees that it unpacks hang together, each described by the one before, and several cores would unpack the same ones: on one core such a look takes 14 ms, on four 16.
- **What is wrong with a commit counts only when git gets there.** A missing object or a damaged commit behind the last hit is no error, and too many files for renames are only mentioned if git would have met them.

**The answer waits for nobody** (`src/crew.blood`). On a computer where other programs keep the cores busy, which is the normal state where people and their agents work side by side, a thread can lose its core for longer than such a search takes. A round of work that ends when all threads have ended lasts as long as the unluckiest of them needs to get its turn: 3 ms of work took up to half a second.

- **The thread that answers takes work like the others,** has the whole state to itself, and never locks or joins. Jobs go out and notes come back through channels.
- **What a helper does not finish is done twice.** When the commit in front has been with a helper for 2 ms, or there is nothing else to do, the first thread settles it as well. Whoever is ready first counts, and the other one stops at its next object. The same goes for the parts of a large commit and for trees that are compared ahead.
- **Helpers are threads of their own and not tasks,** because a scope waits for all tasks before it ends. They own all they work with, down to their own mapping of the packs, so nobody has to outlive them. When the look is over they are told so, and lie still until the program ends.
- **Only as many as there is work for.** Two at first, and one more for every 3 MB that have been unpacked.

A test build whose helpers take a job and never come back still gives every answer, and beats git in every row of `few.mjs` with a common word: `-n5` takes it 21 ms on git's repository where git takes 50, and 54 ms on rust where git takes 107.

**The first hit goes out before the next is looked for.** The first commits used to be settled up to the last hit that is wanted, or until the look had spent what it may, and then all were printed at once. Whoever waits for the first line has it up to 14% sooner on average over random searches in five repositories, and the last one comes at the same time.

**A few commits come before any question.** To ask the index how common a text is means to open its files and to read a piece of the filter: 0.13 to 0.55 ms here, about 2 ms on a Windows laptop. For that price the first commits can be settled, and often they are enough. So with `-n` up to 300 KB are unpacked first, in small repositories 100, whatever the text is. If the hits are there, the index is not even opened. If not, it is asked, and what was opened for that stays open. Where the first hit lies that near this gains 0.1 to 0.4 ms, and a rare text pays for it in vain: 0.1 ms of 5 on express, and nothing that can be measured where such a search takes 30 ms and more.

**The look has a stake** (`src/stake.blood`), counted in bytes to unpack. The filter is asked how much of all records may hold the text; for a common one that is clear after a single piece of the filter, and a rare one drops out of each piece early. How far it is to the next hit is told by the ordinary texts alone: large files have blocks to themselves, and a repository full of models or pictures would make a word look rare that nearly every commit has. With `-n` the question is what the hits cost that are still missing, against what the index costs (`Stake.first_few`). What they cost is told by those found so far; before the first one it is a guess from how many of the blocks may hold the text. As long as the rest is likely to cost less than one and a half times the index the look goes on, and at twice its price it ends in any case. So of ten hits that are wanted the first may not take long, and for the last one there is time. For `-G` the index counts double, as it has to compare lines.

An older rule let the last hit be expected before a third of what the index would read, however many were at hand already, and a fortieth of that could always be spent. In small repositories, where the index has its answer within two or three milliseconds, that was too much, and with two of three hits at hand too little. The new one comes from measurements: for 1,952 random words with `-n1` to `-n20` in six repositories, what each hit costs the look and what the index takes, and then more than a thousand rules tried on that. Against somebody who always knows beforehand which of the two ways is the shorter one, the older rule took 1.14 times as long on average, this one 1.11, always asking the index 1.44 and always looking on 1.77. Nothing of this kind got below 1.08.

Two things about it came from a private repository on a Windows laptop with 1,312 commits and much text in many of them, where `-n20` took 305 ms and not 34. In so short a history the first two batches of commits read nearly all blocks of the index, so its price has to be that of these batches (`Weight.price_of_batches`). And a commit was called too much for what was left of the stake as soon as one of its files was, although its small files would have settled it. The large ones are put off now before anybody asks what they cost. In a repository made like that, 1,300 commits with 100 MB of generated files and folders of 2,500 files, 218 random searches take 0.98 of the older rule's time instead of 1.03, and the first line comes after 0.75 of it.

**The best rule on average is not the one we took.** It gives up at once where the text is in half of the blocks only, and mostly that is right. But when it is wrong the hit was near, and then git has it before the index is open: with three hits of a common word in express at 1.5 and 2 MB, a look that ended at 0.8 MB took 11 ms and git 10, and one that goes on takes 5.4. Under paths in the smallest repository git was ahead in 64 of 278 random searches, and with the older rule in 10. So something is always spent, a quarter of the price of the index for a single hit of a common text, less for a rare one and for whoever wants more hits, and under paths up to 3 MB. That costs 2% on average. Under paths git is now ahead in 18 of those 278, by 2 to 3 ms.

**The first hit counts for more than the others.** The rule above was made for the last one, and with `-n10` it hardly looked for the first: over the same words the last line came 3% sooner than with the older rule, and the first one no sooner at all. So for the first hit it is always at least three fifths of what a single one is worth. Of 27 rules of this kind that were tried on 1,081 searches, that one lost least of either: 1.14 times the best for the last line, where the older rule has 1.17, and 1.17 for the first, where it has 1.21. And 375 KB are looked at for it in any case, if the text is not a rare one: that costs nothing that can be measured, and in the smallest repositories it is often enough. In express git had the first line sooner in 22 of 73 random searches before, and in 5 of 103 in a repository of 410 commits. Now it has it in none of either.

**When all hits are wanted** nobody knows whether anybody reads them all. The index has the first hit after 3 to 60 ms, and it takes longer in a large repository and in a small one with much text in each commit. So where a text is in half of the blocks or more, the newest commits get a glance first: 300 KB, and up to 1 MB where the index is slow to its first batch (`Weight.price_of_batches`), which is one or two milliseconds. With `-p` it is as much as for a first hit with `-n`, as a patch or two fill the screen. Where the index has its first hits within a few milliseconds there is no glance: it would cost all hits 1 ms of 15, and nobody would see the gain. In a repository with much text per commit `-Simport --oneline | head -5` has its first line after 2.8 ms instead of 22, and git after 3.2. In a TypeScript project with 11,900 refs `--all` comes to its first line after 31 ms instead of 73 where a hit is near, and git after 196. A small batch of commits comes before the first real one as well, see below.

**No hit waits for what stands behind it.** Commits are judged in batches, and one commit among them can take longer than all others together. git prints a hit before it looks at the next commit, so it was ahead there however fast the rest was. Five things of this kind were found in private repositories on a laptop, all in the same way: a small hit near the top, and something large right behind it.

- *Many files that came and went* have to be paired, and those that changed on the way compared with each other: 67 ms in one commit. A part of a batch ends in front of such a commit, 40 files and more with 10 MB in them, as long as fewer than twenty hits are out. Homebrew has 135 commits with 100 files that moved and more, and they are compared in no time.
- *A file whose text the index does not keep,* 8 MB and more, is unpacked and searched once more. A folder that got another name had two of them, 102 and 53 MB, behind the fifth of five hits. The batch ends in front of it: 214 to 6.5 ms, git 734.
- *A hit that is shown with more than 100 files* waits for a window of its own when hits are painted by all cores.
- *The size of a file that moved* is in the headers of the pack. It used to be unpacked for that.
- *A small hit that brings a very large file along.* The small file settles the commit, but to print it the large one has to be searched. Where there is an index that costs less than that, it is asked, as it knows that the text is not in the large file: 159 to 7.7 ms, git 633.

Each early end has its price, as the long commits wait for each other then instead of sharing the cores. So there are at most eight in a search with `-n`, where the rest may never be needed, and two in one without. With no limit at all a history of 12,000 commits that each move files took 1.1 s for a rare text, and takes 25 ms with it.

**What was done for a reader that left is kept.** `| head -5` over all branches had its lines after a second, and the program had unpacked half a gigabyte for the index by then. It threw that away, and the next search began anew. Or worse: whoever prints for nobody is ended by a signal in the middle of the write, so nothing that removes the file ever ran, and it stayed behind, 533 MB each time. As long as such a file is being written, a closed pipe is an error of the write now and no signal. What is there gets its tables and its name, and the next search takes 36 ms instead of 444. Ctrl-C still ends the program at once, so files that nobody has written to for a minute are removed by the next search. And whoever pairs the moved files of one large commit asks before every eighth file whether anybody still reads. That alone took half a second in one commit, and a reader that left a millisecond after its last line had to wait for all of it.

**A small index says nothing about the whole history** (`Index.is_slight`). A search of one branch, or one that ends after a hundred hits, leaves an index with the newest few hundred commits. The filter was asked all the same, answered for those few alone, and so everything looked cheap to do with the index, which then had to be made: `-Simport | head -5` took 511 ms in git's repository after `-Serror -n100`, 30 without any index, and git 82. So an index with the files of less than a fifth of its commits is not asked. The search begins as if there were none, and takes from it what it has. That goes for the direct way too, which may take more files and more commits under a path when there is no index. As long as it did not, two searches in rust after one over the last 200 commits were slower than before: `-Sprevious -- compiler/rustc_trait_selection` with 450 ms instead of 270, and `-Sprevious -- tests` with 10.6 s instead of 1.9, where git takes 7.2. Because of that such an index is no burden any more, and every reader that leaves may leave one. Before, `-Sreturn | head -5` took 260 ms there each time, where git takes 108 to 130, as the work was thrown away with each reader. Now that is so once, and the next time it is 58.

**One from a search in a folder says enough about that folder.** It has the files of few commits as well, but of the right ones, and to throw it away cost 215 ms instead of 42 when the same folder was searched again. The two can be told apart by their dates. Of the commits that are as young as the middle one of those in the index, or younger, an index of the newest commits has 57 to 100%, and one from a folder 0 to 26%, in five repositories after 28 searches. Only the folder that most commits of Homebrew change is an exception, and an index of that has most of all commits. So under paths an index is only left unasked when it has few commits, and 40% of the newest ones. And a search of a stretch of the history always asks it, as the one before it has left just these commits: `--since` of half a year for the second word takes 26 ms in git's repository, 156 without that rule, and git 1.1 s.

**What a search leaves behind is part of the next one's time.** Each of these states had been quick when it was timed alone. `node bench/days.mjs REPO` plays days instead: eight random searches one after the other, whole history, folders and files, all hits and a few, in which each program lives with the index that it has made itself, and every output is compared. Time of this version, the published one being 1, and how often git was ahead by a tenth and a millisecond:

| Repository | Searches | Against git | Time | First line | git ahead of this version | of the published one |
|---|--:|--:|--:|--:|--:|--:|
| express | 648 | 1.98x | 0.95 | 0.91 | 93 | 142 |
| Homebrew | 160 | 3.28x | 0.93 | 0.82 | 11 | 19 |
| git | 88 | 3.49x | 0.92 | 0.86 | 7 | 11 |
| rust | 40 | 4.46x | 0.85 | 0.81 | 5 | 9 |
| a TypeScript project | 40 | 4.22x | 0.84 | 0.70 | 2 | 4 |

On an M2 92 such days in four other histories, 736 searches, took git 406 seconds, the published version 80 and this one 66, and git was ahead 14 times after the first search of a day, 49 times of the published version. On a Windows laptop 509 searches took 80, 37 and 24 seconds.

It found two rules that were worse than those of the published version, and that no other tool had shown:

- *An index that has never been asked about a path* lacks the files of all merges. To read those takes it 10 µs each and 28 in rust, 230 ms in git's repository, once. The first look counted on an index without that, and left `-Suse -n20 -- reftable` to it after 15 ms: 270 ms, where the direct way takes 55 and git 141. With more than 1,000 such commits the direct way is weighed against the index again, as it always was where there is a graph.
- *A filter for messages under a path* made the look go on for as long as half of the index would take, and without a graph it reads one commit after the other. The direct way reads them on all cores. So now the look is for hits that are near, 4 MB of work, and `-n3 --author` in files and folders takes 1.1 to 1.2 times the published version's time in git's repository without a graph, where it took 1.7 to 1.9. That version left the author to git, which drops hits at the end; with a graph this one takes 0.8 to 0.9 of its time.

Without an index the packs take the place of the records. Where there is no commit-graph either, the other way has to list the whole history before it prints anything, 170 ms in Homebrew, so there the look goes on for up to 20 MB.

A look in vain costs a few milliseconds with an index, and more only when it was close: with four of five hits near the top and the last one far away, 40 of 195 ms on git's repository. Without one it takes 1 to 5% of the search on average, and up to a quarter for single words, because the look unpacks versions one commit at a time that the other way needs once more to build on.

**Under paths with `-n` and no commit-graph the look is followed by the index,** if there is one. The same rule says how long the look may go on, with prices of its own: what the index costs there is mostly its tables and its walk along the whole history. The direct way used to come in between where there are few files, and to turn back once it had spent as much as the index costs. It often did: of 1,077 random searches in few files, half of the files drawn by how often they change, and most words from their own history, 611 found fewer hits than they wanted, and those took 1.59 times as long as the index alone. All of them together took 1.28 times as long.

Where there is a graph the direct way still comes in between, in larger folders as well. With filters for paths in the graph it takes 0.80 of the index. Without them it makes no difference on Linux. But on Windows blocks that a program reads for the first time cost far more, 20 to 35 ms for one folder in the TypeScript project, and there the direct way was through in 11 where the index took 57.

**`--full-diff`** walks by the paths and searches all files of the commits that it meets. The look does that as well, but not for commits that it cannot settle itself, as the search that would have to do it knows only the files under the paths. `-Serror -n3 --full-diff -- Library/Homebrew/formula.rb` took 446 ms as the first search and git 49, now 27.

**Under paths with few files the direct way goes on where the look ends** in all other searches, with the same walk and the same commits, so a look in vain loses nothing there. With a commit-graph the direct way is as quick to the next hit as the look and quicker on a long way, as it compares trees on all cores in one go, so the look leaves to it after 2 to 4 MB with `-n`, and after next to nothing for a rare text. Without a graph nothing gets to hits at a middling distance as soon as the look does, and it goes on for up to 12 MB, or 48 MB while the last hit is expected soon. With an index it never spends more than the index would cost. Without `-n` it ends with the fifth hit: whoever pipes into `head -5` is content then, and for all others the direct way is quicker. With a graph it does not begin at all for a single file in a history of less than 16,000 commits, as the direct way is through before it has found the first few, and with more than a hundred branches it ends after 3 MB if it has met nothing, as their ends have to be compared one after the other before it gets anywhere, which the direct way does on all cores. Each hit prolongs it. To find the first five hits soon costs whoever wants them all about 9% on average. The direct way goes in stages, too:

- It compares the next 450 commits, or 150 without a graph, then as many as it has passed so far, and so on. Of thousands of branches it takes no more at a time than commits: with 3,000 snapshots all their ends would be in the first stage, 40 ms before anything is printed. A hit that is 2,000 commits away costs at most the comparison of 4,000. Before, the whole history was read as soon as the walk had come a little way, which is right for a search that wants all hits and wrong for `-n2`: in a clone without a commit-graph `-Sused -n2 -- read-cache.c` took 256 ms, as long as the whole history, and git 190. Now it takes 88.
- Without a graph nobody knows which commit is 2,000 further back. But 512 places in the packs have been looked at anyway, to give each core a point to start from. The commits among them have dates, and each stands for so many others.
- Counted in dates instead of commits, the stages were no use in projects that were busy years ago: twice as far back in time was all of express.
- **The first stages read their commits from the pack in a row** (`src/neighbours.blood`). Without a graph a commit has to be unpacked before anybody knows its parents, one after the other, and git is no slower at that. But git writes the commits of a pack one behind the other in the order of a walk, and keeps beside it where each begins (`.rev`). So the next 300 are right behind this one, and all cores can unpack them at once. Beyond 1,000 the other way is better, as it follows first parents alone and most of a history with many merges is on branches that the walk never enters.
- The same without `-n`, for `| head`, until 20 hits are out or a part of the history is behind it: 800 commits and a 64th with a graph, not counting the ends of branches, as 3,000 snapshots would be far away from everything before the first commit of the project, an eighth without one, where git has to unpack every commit as well. Whoever still reads then wants them all, and the rest is compared in one go.
- What has been met is judged before the next stage begins, and every now and then on the way.

**The direct way is weighed against the index** (`Scale` in `src/direct.blood`) where there is one. It used to go on until it had met 4,000 commits, whatever that cost, although the index alone needs 30 ms for git's repository and 50 for Homebrew's, where a clone without a commit-graph takes 150 ms to read. What each of them costs is known well enough beforehand:

- **The index:** 1.6 MB, its tables, 5 KB for each merge of which nobody knows yet what it changes, and a part of the sixteenth of those blocks that the filter leaves to be read. That is not what it reads but the time it takes, in the unit that the direct way counts in, a byte unpacked, about 2 ns. The part goes by the number of versions these files have: one lies in a few blocks, and a thousand in nearly all of them, so it grows with the logarithm of that number up to a thousand. The number is a guess at first and gets better on the way: the versions met so far, and as many again for each stretch of the same length that is still ahead, but no more than the filters let through. It is worked out anew before each decision. An earlier price had one part for all, a 56th. In a project with large generated files a folder with hundreds of versions then took the index, which needs 140 ms for it, instead of the direct way with 60, and a single file with three went on for 40 ms past an index that needs 25.
- **How common a text is** the filter says after a part of it. That part is taken for the rest among ordinary texts and among large files on their own: a repository may begin with a gigabyte of models that hold none of its words, and then every word looked rare.
- **What is ahead of the direct way:** the walk goes round what merges have brought that changes nothing here, so it goes by half of git's history and a quarter of rust's. How large that part is shows on the way: the commits it has gone by, among all that are younger than the next one. The same part of the older ones is still to come, and of those that the filters do not rule out. That was right within 40% in git, brew and express, and up to three times too low in rust, where the direct way is ten times shorter anyway. Going by costs 0.1 µs, and a comparison what one has cost so far, a third more in one long go on several cores, which unpack some trees twice. Without filters it is the part of the history that has been read that tells it. Bytes and not time are counted, so the same search always goes the same way.
- **The graph has the commits of all branches,** and in a clone of a busy project most of them are not in the history that is searched: 42,721 commits, of which `HEAD` has 15,844. Counted by dates alone, 41,558 were ahead of a walk that had 14,800 to go, and the search went to the index, which took 50 ms longer. Each commit in the graph has a level, one more than the highest of its parents. So from the highest one at the tips, the highest among the commits that wait, and how many commits lay between them follows how many are below: 15,764 after the first 64 commits of that clone, and 58,820 in Homebrew, which has 55,005. The smaller of the two numbers counts. How many of those have to be compared was told by filters from all branches as well, 785 for a folder with 148 changes in all. Where a quarter of the graph or more is off this history, what the walk itself has met says more, and the filters count for as much as 500 commits of it. Common words in 16 folders that change often, in a clone whose other branches are all old, against the best of three versions in each row: `488478a` 1.12, before this 1.59, with it 1.01; in 25 single files 1.20, 1.04 and 1.03. In another clone of the same project 1.15, 1.10 and 1.01, and 1.18, 1.03 and 1.02. Without a graph there are no levels, and nothing has changed there.
- **To the end** when the rest costs less than the index. Where filters have said which commits are to be compared, up to 1.4 times as much in these units: in one go and on all cores, with the trees at hand that it has just unpacked, a byte takes less time. What it costs to search the files counts from sixteen commits on, apart from what it costs to compare trees, which starts high and says little: until then one stage is worth it if a third of what is feared would be. **On for one more stage** when the last hit that is wanted is expected before the price of the index is spent, and when the stage, should it be in vain, and the index after it cost no more than the direct way to its end. **Back** to the index otherwise. A rare text is never worth one more stage, unless the look has met it, and with large files a stage has fewer commits. But nobody turns back before what has been compared is looked at: the hit may be among it, and to look costs little.
- **It is asked after an amount of work, not after an event.** Many files never had the word, and one that hardly ever changes lets the walk go by thousands of commits that say nothing about it. The two ways used to be weighed only when something on a stage had changed the file, so "was this word ever in this file" took 196 ms for a file with a handful of versions, where the index alone needs 74. Now they are weighed after each stage. For the first hit half of the index's price may be spent. That is a compromise: with an eighth, files without the word take 8% less, but then git is quicker where the hit lies just behind the point of return. Random files and words with `-n1` and `-n5` and an index, those rows that find fewer hits than they want, `488478a` against this version: clones of Homebrew and git without a graph 0.85 and 0.96 of the time, with one that `git gc` has written, without filters, 0.80 and 0.83, with filters 0.68 and 0.87, express 0.80, rust 0.95.
- **A walk lists no more than 64 files of a commit ahead** (`PICKAXE_LISTED`). Tools that save the working tree leave thousands of commits behind that each bring a whole folder along, 17,000 files in one of our repositories, and a walk goes by most of them. So it only notes that they are many, which is enough to know that the commit counts, and lists them when its turn has come. A batch with `-n` ends before the first such commit, as it does before a large file. `-Swithout --all -n5 -- FOLDER` there: 72 ms instead of 972, git 119.
- **More cores do not make a way longer.** Together they unpack more, because each needs what another one has as well: for the same 1,100 commits 9.7 MB with 4 cores and 15.4 with 16. That takes no longer, so it is counted as if there were 4.
- When the direct way has given up like this, the index is not left a second time. It used to be: a search that found the index to have a lot to read went back to the direct way and unpacked once more what the first attempt had shown to be too much. In a repository with generated files of 1 MB that nearly every commit changes, 243 of 560 ms went there.
- **A stage ends before a very large file:** a commit with 8 MB or more to search, and more than all commits before it, waits until those are done, as the last hit that is wanted may be among them. In one repository a file of 53 MB came right behind the hits, and a stage of a few commits read all of it for nothing: 300 ms, where git took 40. When it is the turn of such a commit, and to search it costs more than to ask the index, the index is asked, which often knows that the text is not in that file: 20 ms instead of 169 there, and git takes 292. The sizes are in the headers of the packs. A file that is in no pack has to be opened for it, so only the first 16 of those are asked about: all of them took a search in a repository without packs from 34 to 62 ms.

Random searches under paths, `-S` with one of seventeen words in files and folders of which most change often, `-n1`, `-n5`, `| head -5` and all hits. The time of this version, the last published one (`488478a`) being 1, geometric mean, each with a full index of its own, the median of five in turns, or of three in rust and with the snapshots:

| Repository | Rows | All rows | `-n1` | `\| head -5` | All hits |
|---|---|---|---|---|---|
| git | 40 | 0.90 | 0.92 | 0.84 | 0.93 |
| git, as `git clone` leaves it | 40 | 0.91 | 0.93 | 0.87 | 0.91 |
| git, after `git gc` | 40 | 0.95 | 0.95 | 0.95 | 0.94 |
| Homebrew, no commit-graph | 40 | 0.96 | 0.86 | 1.03 | 1.00 |
| Homebrew, after `git gc` | 40 | 0.91 | 0.96 | 0.90 | 0.87 |
| Homebrew, a graph with filters | 40 | 0.77 | 0.76 | 0.77 | 0.85 |
| A TypeScript project with 78,000 commits, a third of them in `HEAD` | 40 | 0.81 | 0.85 | 0.80 | 0.75 |
| rust | 20 | 0.90 | 0.93 | 0.76 | 0.95 |
| express | 40 | 0.81 | 0.80 | 0.78 | 0.86 |
| snapshots, `--all` | 20 | 1.00 | 1.06 | 1.01 | 0.92 |

And common words alone, in single files and folders that change often: 0.87 and 0.88 in that TypeScript project, and 0.86 and 0.89 in a clone of it whose other branches are all old.

Single rows are slower. In five of the ten repositories the worst was a `-n1` that found its hit, but later than before: `-Szebra -n1 -- Documentation` in git 86 → 120 ms, and with the snapshots 123 → 196. The most by which one was slower is 2.3 times, `-Sstruct -- Documentation/RelNotes/2.54.0.adoc | head -5` in git's repository after `git gc`, 28 → 64 ms. There the direct way was given up shortly before it had enough, or was not and should have been.

**`--reverse -n5`** looks at the newest five commits and shows them backwards, so it is a short look and nothing else. **`HEAD~1500`** goes along the commit-graph, as in git. Without one the commits on the way are read once. They used to be read again, because git counts them as read when its walk meets them, but a walk that starts from one commit never meets those that came after it.

**A stretch of the history** (`main..branch`, `HEAD~20..`, `--since=1.week`) is compared to its end before the index is asked anything, if that is the shorter way. Without this an index was no help but a burden: it knows at once which blocks may hold the text, but the few versions of the stretch are each described against another one, those against others, and so on through half of the blocks. `-Serror HEAD~5..` in git's repository took 170 ms with an index and 4 without one, where git takes 5. Where something is excluded git makes the whole list before it shows anything, and so does the walk here, so the number of commits is known as soon as the first is. A commit takes about 0.1 ms where all cores compare them. What the first few took says next to nothing about the others: a rule that took it into account chose worse than this one. Against that stands the price of the index for all files of so many commits, fitted to 280 random stretches in four repositories. The better way for each of them would take 16.0 seconds in all, the index alone 46.8, and this rule 17.3. Should the commits turn out to be large ones, the index takes over after all, once three times its price has been unpacked, which several cores share. This is also the way when git prints the hits, which then has all of them to show or to drop. Random words with `-S` and `-G`, the geometric mean of the times against git's, `488478a` and this version, both with an index:

| Commits in the stretch | git's repository | Homebrew | A TypeScript project | express |
|---|---|---|---|---|
| 5 | 12 → 0.66 | 5.9 → 0.62 | 21 → 0.65 | 1.7 → 0.80 |
| 30 | 1.0 → 0.28 | 1.3 → 0.22 | 2.2 → 0.25 | 1.0 → 0.60 |
| 200 | 0.35 → 0.21 | 0.26 → 0.22 | 0.44 → 0.20 | 0.34 → 0.28 |
| 1,000 | 0.14 → 0.14 | 0.17 → 0.18 | 0.13 → 0.15 | 0.06 → 0.06 |

Ten random rows in each cell, on the machine of the benchmark. In rust, beside other work, it was 2.6 → 0.47 for five commits, 2.5 → 0.24 for thirty and 0.22 → 0.25 for two hundred.

**Without an index** the other way has to list the whole history first where there is no commit-graph, and then compares the stretch as the look does. So a stretch is looked through to its end there as well, as long as that costs less than an eighth of the listing: about 1,370 commits in Homebrew, 114 in express. Longer ones are left to the search that writes an index, as the next one will be glad of it. As the first search `-Serror HEAD~5..` in Homebrew took 170 ms where git takes 39, and takes 20 now; `--since=yesterday` 173, 96 and 24; three days of December in git's repository 244, 79 and 29.

**Under a path** a stretch is short if its folders are compared for 3.3 MB, which takes some milliseconds. That is tried where all hits are wanted, and then the same rule holds, with the price of an index under path limits, whose walk along the whole history alone takes 15 ms in git's repository. `-Serror HEAD~5.. -- Library` in Homebrew takes 17 ms with it and 48 without, where git takes 32, and a word that never occurs since last month in `builtin` 11 and 28, where git takes 14. A long stretch pays up to a tenth for the attempt.

**What it has found out is kept.** When the look gives up, the search that goes on takes over which commits are hits and which are none, and begins behind them. Only one that writes an index looks at all of them again, as that should not have holes. How far apart the hits were says how many commits come first there: with one of three hits after 100 commits, the next 150.

### Filters for messages, people and letters

`--author`, `--committer`, `--grep` and `--diff-filter` used to be left to git, which was given all hits of the whole history. That is the right answer and the wrong amount of work: `-n3 --author=X` compared everything to print three commits, and where git had to read the hits again one commit with thousands of files in it was enough to give up and hand over the whole search after a second.

**git reads a message before it compares anything,** and so does this program now (`src/messages.blood`). A commit that the filter leaves out is not compared, not counted by `-n` or `--skip`, and what is wrong with it is not mentioned.

- **The rules are those of `commit_match` and `grep.c`,** brought down to this: of each field that is named one pattern has to be found in its line, up to the address and without the date; and in the lines of the message one of the `--grep`, or each of them with `--all-match`, or none with `--invert-grep`.
- **Three answers and not two.** A message in an encoding that git would convert, a pattern of Perl that goes back to a group, a line that locales read in different ways: there the filter says that it does not know, and git is asked about those commits alone, before any of them counts.
- **git is asked seldom, and then about many.** To start it takes as long as to read a hundred and fifty messages more on Linux, and more than a thousand on Windows. So where all of them are for git it begins with 24, and from then on it is asked about as many as take as long as all so far has taken, whatever that was. That makes two or three starts for some hundred commits and five for 6,000, where it was one for 8, 16, 32 and so on, and one before all of them to see whether the pattern is any at all. Now the first real question says that as well. What git has said holds when another way to search takes over.
- **People as the mailmap has them,** with what git does there: behind a line that it has changed it goes on one byte too far and may take the first lines of the message for a part of the header, and before 2.51 it stopped at the first person whom the mailmap leaves alone, so a committer counted by another name only if the author did.
- **A sign for kelvin** is a `k` to a git that was built with the library of Perl, and none to others, when the case does not matter. Nobody can see from outside which one it is, so a line with such a letter is one that git is asked about.
- **Messages are read while their commits are read.** Without a commit-graph each commit has to be unpacked anyway, and then the filter hears it on the spot. After a thousand of them, or after the first millisecond and a half where each hangs on a long chain of changes, all cores read those that lie behind this one in the pack, and hear them as well. With a graph they are read ahead, a few at first and then more and more. What every way to the answer has to read does not count when this one is weighed against the index.
- **Where the filter leaves little to compare** the first look goes on to the end of the history: what that costs can be told from how many commits it has let through so far.
- **With an index and all hits wanted** the first look is a glance that goes on only while one hit comes after the other, as the index begins with the newest commits as well. For a rare text the hits are found first and their messages read afterwards, as there are fewer of those. For a common one it is the other way round in most repositories: the filter hears all messages, and only what is left is compared.
- **And what is left is mostly compared from the packs.** The commits of one author lie far apart, hardly two of them in one block of the index, so for 340 commits of 33,513 a third of it would have to be read, 437 MB, to compare 1,769 files. What both ways cost was measured for authors with 60 to 2,700 commits in five repositories, by making the program go each of them: a byte from the index takes 0.2 ns on four cores, and one that has to be unpacked from the packs 0.35 to 0.5. Where the index is read after all, it is for the blocks that these commits need, and not for all that is left, as it used to be for whatever came last in a search.
- **The packs are left once they have cost as much as the index would.** Batch after batch the commits come to need the same blocks, which are read once. So what has been unpacked until then counts as well, in bytes that were really unpacked: a commit in Homebrew takes a megabyte of them, as its trees are large, and one in git's repository a sixth of that.
- **The other way round where that is less** (`Finder.hears_longer`). To hear a message takes as long as to read 8,000 bytes of the index. So for each commit that is left that is set against what the index would be spared: the first batches have shown how many commits the filter lets through, and a few hundred of them need most blocks already, but hardly ever more than three in four. In git's repository the 622 MB of blocks are less than the messages of 78,000 commits and three quarters of the blocks, so all is searched in one go and only the hits are heard: 190 ms for `--grep=fix -Simport` instead of 305. In OpenCV, with 3.7 GB of blocks for 33,500 commits, it is the other way round, 411 ms instead of 718.
- **`-G` hears before it compares.** Whether the number of matching lines has changed is not enough there, so a commit with such lines in a changed file has to be compared line by line, which takes longer than its message. So those and no others are heard first. `-Gconfig` for one author in express: 20 ms instead of 45. 140 searches with filters in five repositories take 31.9 s like that, and 60.6 in `b43f2f5`.

| All hits with a whole index | git | The version before (`b43f2f5`) | Now |
|---|--:|--:|--:|
| OpenCV, `-Sreturn --author='Roman Donchenko'`, 340 commits, 30 hits | 531 ms | 691 ms | 101 ms |
| OpenCV, `-Sif --author='Alexander Alekhin'`, 2,724 commits | 3.3 s | 1.3 s | 0.32 s |
| OpenCV, a word that is nowhere, `--author='Dmitry Kurtaev'` | 742 ms | 280 ms | 55 ms |
| git, `-Gerror --author=Derrick` | 1.4 s | 1.0 s | 0.22 s |
| Homebrew, `-Sif --author=MikeMcQuaid` | 516 ms | 192 ms | 79 ms |
| a TypeScript project, `-Sif --author=Theo` | 12.9 s | 0.62 s | 0.38 s |

**Patterns of Perl** (`-P`, `grep.patternType=perl`) are matched here as well, by the same tables (`src/perl.blood`). For a filter only yes or no counts, and then `a*?b` is `a*b`, and which alternative comes first is all the same. The parser is one of its own, as `\d`, `(?i)` and `{` mean something else there, and so is the step from the tree to the automaton: the one for glibc has glibc's oddities in it, `(^b){2}` and "bb" for one. What nobody here can know is which library that is, and how it was built:

- **Whether git has it.** That is asked with the first such search, and noted beside the version of git in a file of its own. A git without it stops with an error, and that is git's to print.
- **Whether it finds what is there.** PCRE2 10.35 to 10.42 and 10.45 to 10.48 do not always, when they translate a pattern to machine code, and git prints fewer commits with them. Debian 12 and Ubuntu 24.04 have 10.42, and Ubuntu 22.04 has 10.39. The answer to give is git's, so this matters. See below.
- **What a letter is.** Since PCRE2 10.35 git asks for the letters of Unicode, before that only those of ASCII count, and a locale that is not installed means bytes. So a line beyond ASCII is matched in each way that is possible here, and if they do not agree the commit is a question for git. `src/perl_letters.blood` has only characters about which all versions say the same. There is a fourth way, as the library has a mistake: translated to machine code and without the letters of Unicode, `\S`, `\D` and `\W` pass over everything beyond ASCII.
- **What ends a line.** The library can be built to take a carriage return for a line end. A message with Windows line ends is matched both ways where the pattern has a `.`, a `^` or a `$`.
- **When it gives up.** It counts its steps, and after ten million git stops in the middle of its answer. Translated to machine code it has 32 KB for what it may have to come back to, and that is less than it sounds: `(a|b)*c` needs 32 bytes for each letter. So the steps are counted here as well. For a pattern without repeated groups it is enough to know how long the line and its longest word are. For others the ways through the automaton are counted, all at once and letter by letter. Where more than four million come out, or where a repeated group may need those 32 KB, git is asked, and stops if that is what it does. In random patterns it never gave up below 19 million by our count. git also stops at such a line behind one that matches, as it goes on to the end of a message whenever more than one thing is asked. So every line is looked at for this.

**Matches that git's library loses.** To be quick, the machine code remembers where a repetition has failed already, or looks for the first few characters of a match with their distances from its beginning. In some versions it takes that to be true where it is not:

| | In PCRE2 | Hit are |
|---|---|---|
| `(added\|add).*[a-z]+`, "added" | 10.35 to 10.42 | a character with `*` or `+` behind a choice |
| `-?\d+0`, "release 2.00" | 10.35 to 10.40 | the same behind a choice or any other repetition |
| `s?he\w{2}`, "helper" | 10.45 to 10.48, only in UTF-8 | a character that is there twice or more, behind a choice or something optional |
| `x?yz[a-c]{0,2}`, "yz" | 10.45 to 10.47 | a class with `{0,n}` in the same places |
| `(?=j)[i-k]?j`, "j" | up to 10.44, with and without machine code | what has to come ahead at the very beginning of a pattern: its first character is taken for that of the match, and the last one that is needed is looked for behind it |
| `(\d+;7*)\|9`, "89" | 10.37 and 10.38 | a character with `*` or `+` at the beginning of a group, behind something or where there are alternatives: what it has passed over is skipped, for all the rest as well |

Which version git has is not to be seen from outside, but what it does is. So with the first such search git is asked to find eleven lines with eleven patterns, all in one `git grep` over a file in the cache folder, which takes as long as the question before. What is missing in its answer says which of the six it has, in the locale of this search. The parser notes for each pattern which of them may hit it (`src/perl_faults.blood`), rather too many than too few. For such a pattern a "no" counts, and where a match is found that is not safe git is asked about that commit; in colours it prints it. The note says what was asked of, the locale and the variables that lead to another library, and on Linux when the last library was installed. It is asked again after a day, as git's library can be replaced without git. Where nothing can be noted or asked all six are taken for given.

**Most of these matches are safe** (`src/perl_order.blood`). The library's source says when it loses one. Of each `x*` it remembers how far that went the last time, and the first time there is nothing to remember. The characters of a match that it looks for are collected from all ways through the pattern, and go wrong from the second one on. So for a line that matches, and only with a library that makes such a mistake, the ways are tried once more one after the other, in its own order, and the match is safe if the way to it comes to no `x*` that had been tried before, or if within its first twelve characters it takes the first of all alternatives, whichever the mistake asks for. Where a pattern looks around git is asked, and so it is with a library that skips places to begin at, 10.37 and 10.38: hardly a system has them, and two milliseconds are not worth a rule of their own. What has been tried at one place is not tried there again, so this takes no longer than the length of the line times that of the pattern, and a library that starts at fewer places or comes back less often finds the match all the more.

| Lines that match, and how many of them are safe with PCRE2 10.42 | express | Homebrew | git |
|---|---|---|---|
| `(fixes\|fix).*\w+` | 498 of 504 | 6,123 of 6,480 | 22,893 of 24,181 |
| `\bfix(es\|ed)?\b.*\w$` with `-i` | 674 of 674 | 5,736 of 5,736 | 16,168 of 16,168 |
| `(close\|fix\|resolve)[sd]? .*#\d+` with `-i` | 559 of 559 | 2,264 of 2,264 | 23 of 23 |

With 10.45 to 10.48 it is few where the text mostly has the second alternative, as with `(GH-|#)\d{4}`: there the library does lose most of them.

`tools/perl_fuzz` was run with 10.30 and the 15 versions from 10.34 to 10.48 as its reference, and finds no others in the patterns that are done here.

**What looks around** (`src/perl_around.blood`). `fix(?=\w)`, `(?<!\w)fix(?!es)`, `^(?!Merge|Revert).*fix`, `^((?!fix).)*$`: for yes or no these are no harder than others, since to look ahead is to read the same characters twice at once. So each state of the automaton holds, besides a place in the pattern, what has to come from here on as well and what must not, as places in what is looked for. With the next character each of them goes one on. Where one of those that must not come gets to its end there is no way any more, and when the pattern itself is through, the rest still has to come, or to fail, up to the end of the line. Nothing has to be rewritten for that, and it is the same at the end, in the middle and in a repeated group. A `\b` that must not come is a `\B`. To look behind is done at the beginning of the pattern and of its alternatives: `(?<=re)fix` is `refix`, and `(?<!re)fix` is a `fix` behind any other two characters, or behind fewer of them, which are laid out from the end.

- **What the library has to do for it** is counted as it does that: it goes through what it looks for on its own. Without machine code PCRE2 10.30 even goes back into what it has found ahead and multiplies the ways, so that is what counts there.
- **Its mistakes** in machine code are less likely here. Behind something that looks around it does not remember where a repetition has failed, up to the next alternative, and it does not take the first characters of a match from in there. That is how it is in the source of all 16 versions. But it has one more, the last in the table above, which is why `^(?=.*fix)(?=.*bug)` is the better way to ask for both: without the `^` git has to confirm each hit.
- **For git** remains to look behind in the middle of a pattern, or for something of no certain length, which older versions refuse; what looks around inside another; an end of the line that must not come (`(?!x$)`); and a repetition that gives nothing back beside it.

**The same in other words** (`src/perl_spell.blood`). Much of the syntax says nothing that the rest of it cannot say, and is read away: names of groups (`(?<n>fix)`, `(?P<n>fix)`, `(?'n'fix)`), `(?|a|b)`, comments, `\Qa.b\E`, the blanks and comments of `(?x)`, a `(?m)`, which git sets itself, characters by their number (`\xe9`, `\x{e9}`, `\o{101}`, `\101`, `\cA`), `\h`, `\v` and their opposites, `\N`, and `\G`, which is where a line begins. What the library takes for a mistake there, such as the same name twice, is for git to complain about, and so is what some versions take for one. `\Z` may also stand in front of a carriage return that ends the line, if the library is built that way, so for such a line it looks ahead for one. Two things with `\h` and its like stay with git. 10.45 to 10.48 lose a `\h{2}` behind a choice for bytes as well, where nothing that git is asked would show it. And no version finds `\S+\h` in an "x" with a blank behind it that does not break, unless it has the letters of Unicode: to all others that one is no `\s`, but a `\h`, and the library gives nothing back in between, as if nothing could be both. So nothing with both of them is done here.

Left to git is what a table of states cannot follow or what not every version reads in the same way: everything that goes back or cuts off (`\1`, `\k<n>`, `\K`, `(?>a)`, `(*SKIP)`, `x*+x`), conditions, `\p{L}`, `\R`, a repeated group that may be empty, and a few classes with mistakes of their own: in UTF-8 `[[:print:]\s]` has no tab, and `[\W[:digit:]]` may have nothing beyond ASCII.

In colours the place of a match counts too, and there the first way that leads to one wins. `PerlProgram.find` goes along all ways at once, in the order in which the library would try them.

**`--diff-filter`** is decided where a hit is painted (`Shape.takes`): git pairs the files that moved, looks for the text, and then asks for the letter, in this order, and a commit of which no file is left is no hit. Whether a commit can have files of the wanted kind at all is known from its list of changed files, so most are out before a file is unpacked. With a `*` among the letters one file that fits is enough to show all of them. All nine small letters ask for a file of no kind, which is not the same as no filter.

**In a terminal** git marks what the filter has found (`src/finds.blood`): the first place from the left, the longest match where two patterns begin together, then the first place behind that, and so on, in the name and address of a person and in each line of the message. Of a line with tabs each piece between two of them is a line of its own to git. Behind a match it begins anew, as if the line began there, only that `^` no longer fits: `\<f` is found twice in "ffix". An empty match ends the search for this line.

- **A text** is looked for byte by byte, in UTF-8 as well.
- **A POSIX pattern** has the longest of the matches that begin furthest to the left. The tables that answer `-G` tell where that ends, and where glibc is odd about it they are as well, since `-S` with `--pickaxe-regex` counts the same matches. Where nobody knows whether the locale is installed the line is read as UTF-8 and as bytes, and if the two find different places the commit is git's.
- **A pattern of Perl** has the first match that the library comes to, which is not always the longest (`PerlProgram.find`). One that looks around has a second layout for this, in which what it looks for stands beside the rest and not in it (`PerlProgram.find_around`). It is gone through as the library does, one way after the other, and no step is tried twice at the same place.
- **For git** remain a pattern of several lines, `-i` with letters beyond ASCII, and whatever the filter itself leaves to it. Then git prints all hits. For one commit alone: a line in which two readings or a mistake of the library leave the place open.

`-Serror` in the TypeScript project, whose history has a commit with 9,709 files, on the machine of the benchmark, until the last byte, with an index. Before, that commit was met on the way through years of hits that git then dropped, and the whole search went to git after a second of work:

| Search | git 2.98 | `8995852` | Now |
|---|---|---|---|
| `-n3` | 29 ms | 14 ms | 14 ms |
| `-n3 --author=NAME` | 47 ms | 1,393 ms | 21 ms |
| `-n3 --author=NAME --since=3.months` | 49 ms | 1,388 ms | 23 ms |
| `-n3 --grep=fix` | 16 ms | 1,451 ms | 10 ms |
| `-n3 -i --grep=FIX` | 18 ms | 1,471 ms | 10 ms |
| `-n3 --invert-grep --grep=fix` | 268 ms | 1,724 ms | 51 ms |
| `-n3 --diff-filter=M` | 27 ms | 1,416 ms | 13 ms |
| `-n3 --diff-filter=A` | 976 ms | 2,339 ms | 31 ms |
| `--author=NAME HEAD~200..` | 298 ms | 322 ms | 54 ms |

**Git decides about the arguments first.** What stays with git can mostly be seen from the arguments alone. They are read once without any settings, before the repository is looked for, so such a search costs the start of this program and nothing else. To put git in our place (`exec`) would save a millisecond of waiting on Linux and macOS. The standard library has it as an unsafe service only, and Windows has nothing like it, so a git that takes over remains a child.

**The other way goes on bit by bit.** It used to search all blocks that may hold the text before it judged one commit. Now, if that is more than 4 MB, or 24 with `--reverse`, and more than 1 KB for each commit, each batch of commits searches the blocks with versions that it needs, together with those that these are described against. How many commits are in a batch depends on how much there is to read for each. For the hits of a search without a limit that costs next to nothing, as all blocks have to be read anyway, and the newest are printed after a tenth of the time. Where there is more than 24 MB to read and the text is in three quarters of all blocks, an eighth of the first batch comes before it, because the first few hits of such a text are mostly among the very first commits.

- **Blocks for many commits, verdicts for a few.** Blocks are read for a whole batch, as they lie together. But the commits are judged, and their files converted, a few at a time: four for each hit that is wanted, then four times as many. Before, `-Simport -n3` in a repository with a converter turned the files of 256 commits into text to print three.
- **Which paths are under the limits** is found out once for the history and not for each batch. In the TypeScript project, whose history has nearly 100,000 paths, that alone took 43 ms each time.
- **A reader who has gone is noticed sooner.** While blocks are searched each core asks after every 16th and not after every 32nd, which was up to 30 ms of work. The shell goes on only when this program has ended, so for `| head -5` that counts like any other time.

**`pickaxe -Sword | head -5`** is the same question, and the usual way to ask it for a coding agent. It has to end and not only to answer, because the shell waits for all programs of a pipeline.

- **On Linux and macOS the pipe can tell** that nobody reads any more, and is asked now and then, by every core between two pieces of work. git notices when it prints the next hit. Before something that takes tens of milliseconds and cannot ask in between, as loading the index does, a reader who has got five hits of a search without `-n`, as `head -5` has, gets half a millisecond to go: without it a search in rust took 46 ms although its five hits were out after 25.
- **A socket cannot tell in time,** and programs that start others, Node among them, often give them one instead of a pipe. The next write finds out, and whatever the system calls it then (not connected, reset, aborted) is a reader that has gone and no error.
- **On Windows only the next write can tell,** so there is one soon: the first lines are written one by one, and with an index the newest blocks come first.
- **Without an index such a search takes a look, too,** and prints each hit as soon as it is certain, for an eightieth of what is to come if there are none, and up to a tenth if there are. What it finds out is not lost.
- **With an index the first batch is there at once,** except where the tables take a tenth of a second to load, as in rust. There a common text gets a look for a part of that time, which costs the full list about 6%.

**What counts as enough:**

- **When git prints the hits,** the search ends at enough hits that need no confirmation. An option that can make git leave out a hit (`--author`, `--grep`, `--diff-filter`, and every one that is not on the short list in `only_shows`) takes that shortcut away: a hit is then only enough once git has printed it.
- **Only the doubtful commits go to git,** and only if they come before the last hit that is wanted. Doubtful is also a commit with a converted file that we have no text of, even when another file makes it a hit: git converts them all and stops if that fails.
- **A converter that fails** does not end in a hand-over, which would do all the work twice and could keep nothing for the index. The texts of the files before that one are kept, and so are their commits judged and printed here. git is asked about those behind them, and mostly it is the first that it stops at. In a repository with 15,800 commits and one Word file with a password, a word that never occurs took 0.7 s; git takes 3.6 s to get to that file.
- **A converter that has something to say** without failing, as some do about a PDF that is a little off, leaves the search to git: its words belong to the answer, once for each time that git runs it. To know that none of those before a failing one had anything to say, that one is converted once more, alone. Then it has to say all that was heard.
- **What is out stays out.** When the look gives up after some hits, the other way begins from the start and leaves out what has been printed. So both have to print the same, and the time that `%ar` counts from is read once per run.

The steps, `-S` with the common word and an index, milliseconds on one cloud machine, with other work going on now and then:

| | git's repository, `-n1` / `-n20` / `-n100` | 3,000 snapshots, `-n20` | Folder `t`, `-n1` | Rare word, `-n1` |
|---|---|---|---|---|
| git 2.98 | 15 / 105 / | 3,300 | 26 | 17,000 |
| Before | 209 / 212 / 187 | 180 | 138 | 29 |
| 1. The newest commits first, on all cores | 6.6 / 31 / | 87 | | 49 |
| 2. New folders are opened one at a time | 6.5 / 27 / | 32 | | |
| 3. The filter is asked before the look, not after it | 7.0 / 29 / 187 | 34 | 157 | 29 |
| 4. The walk beside the other cores, merges only until they differ | 7 / 30 / | 34 | 20 | |
| 5. The index block by block | 7 / 30 / 51 | 34 | 20 | 30 |
| 6. No waiting for helpers | 7.5 / 31 / | 36 | | |

The sixth step is for a busy computer. With 16 threads on these 4 cores and 8 other programs that keep them busy, `-n5` on git's repository took 95 ms before it and 57 ms after it, and git 113 ms.

What lost:

- **A thread for the whole search,** so that the first one could end the program while a scope still waits for its helpers. That works too, but another thread costs every search 0.7 to 1 ms, and git needs 4 ms in all on express.
- **To give hits to git while the search goes on.** On 4 cores the two get in each other's way: `-n20 -p` in a history of 1,300 large commits took 192 ms instead of 155.
- **To choose the next batch by how far apart the hits are,** when the look has given up. It was a gain on average and up to 1.7x as slow for single words. With the batches at the same places as before, a look in vain can only cost what it did in vain.
- **Waking the other cores at once.** `-n1` took 11 ms on git's repository instead of 6.5: they begin with files that nobody needs in the end, and those must be finished. Now one that unpacks a chain of versions stops between two of them, and the first commits are looked at alone.
- **Not asking the filter at all** before the look is over. It costs 0.2 ms for a common text and up to 2 ms for a rare one, and not to know the answer cost rare texts 6 to 70 ms. For the first 100 to 300 KB it does not matter.
- **Comparing far ahead of the walk.** For a search of all hits of a file that is worth it. Here it compared four times as many commits as the walk got to.
- **Adding up hits only up to the first gap** when judging whether to go on. The hits behind it say as much about how frequent they are, and without them the look gave up one time in ten just before the end.

`node bench/few.mjs`, on the machine of the benchmark with nothing else running, medians of seven rounds. The words are the common and the rare one of the benchmark:

| Repository | Search | Hits | git | No index | With one |
|---|---|---|---|---|---|
| express | common, `-S`, `-n1` | 1 | 3.3 ms | 2.7 ms | 2.6 ms |
| express | common, `-S`, `-n5` | 5 | 8.0 ms | 4.3 ms | 4.3 ms |
| express | common, `-S`, `-n20` | 20 | 21 ms | 9.3 ms | 9.2 ms |
| express | common, `-G`, `-n1` | 1 | 3.9 ms | 2.7 ms | 2.7 ms |
| express | common, `-G`, `-n5` | 5 | 8.0 ms | 4.4 ms | 4.7 ms |
| express | common, `-G`, `-n20` | 20 | 27 ms | 9.1 ms | 9.0 ms |
| express | rare, `-S`, `-n1` | 1 | 184 ms | 66 ms | 6.2 ms |
| express | rare, `-S`, `-n5` | 1 | 330 ms | 56 ms | 6.0 ms |
| express | rare, `-G`, `-n1` | 1 | 201 ms | 40 ms | 8.0 ms |
| express | rare, `-G`, `-n5` | 2 | 782 ms | 65 ms | 9.6 ms |
| express | common, one file, `-n1` | 1 | 4.1 ms | 3.3 ms | 3.6 ms |
| express | common, one file, `-n5` | 5 | 7.9 ms | 5.1 ms | 5.2 ms |
| express | common, one file, `-n20` | 20 | 15 ms | 10 ms | 13 ms |
| express | common, small folder, `-n1` | 1 | 4.0 ms | 3.6 ms | 3.6 ms |
| express | common, small folder, `-n5` | 5 | 7.5 ms | 5.8 ms | 7.0 ms |
| express | common, small folder, `-n20` | 20 | 14 ms | 11 ms | 11 ms |
| express | common, large folder, `-n1` | 1 | 3.3 ms | 2.7 ms | 2.7 ms |
| express | common, large folder, `-n5` | 5 | 4.2 ms | 3.2 ms | 3.5 ms |
| express | common, large folder, `-n20` | 20 | 10 ms | 6.2 ms | 7.4 ms |
| git | common, `-S`, `-n1` | 1 | 15 ms | 6.5 ms | 6.6 ms |
| git | common, `-S`, `-n5` | 5 | 47 ms | 16 ms | 17 ms |
| git | common, `-S`, `-n20` | 20 | 103 ms | 27 ms | 24 ms |
| git | common, `-G`, `-n1` | 1 | 6.1 ms | 4.1 ms | 4.4 ms |
| git | common, `-G`, `-n5` | 5 | 52 ms | 21 ms | 20 ms |
| git | common, `-G`, `-n20` | 20 | 154 ms | 29 ms | 32 ms |
| git | rare, `-S`, `-n1` | 1 | 13.1 s | 1.6 s | 28 ms |
| git | rare, `-S`, `-n5` | 1 | 12.2 s | 1.5 s | 28 ms |
| git | rare, `-G`, `-n1` | 1 | 24.7 s | 1.6 s | 29 ms |
| git | rare, `-G`, `-n5` | 1 | 25.9 s | 1.6 s | 29 ms |
| git | common, one file, `-n1` | 1 | 5.3 ms | 4.2 ms | 4.9 ms |
| git | common, one file, `-n5` | 3 | 52 ms | 24 ms | 24 ms |
| git | common, small folder, `-n1` | 1 | 7.8 ms | 5.8 ms | 6.5 ms |
| git | common, small folder, `-n5` | 5 | 18 ms | 11 ms | 12 ms |
| git | common, small folder, `-n20` | 13 | 232 ms | 63 ms | 64 ms |
| git | common, large folder, `-n1` | 1 | 21 ms | 14 ms | 14 ms |
| git | common, large folder, `-n5` | 5 | 33 ms | 20 ms | 21 ms |
| git | common, large folder, `-n20` | 20 | 98 ms | 58 ms | 58 ms |
| rust | common, `-S`, `-n1` | 1 | 75 ms | 29 ms | 29 ms |
| rust | common, `-S`, `-n5` | 5 | 93 ms | 32 ms | 28 ms |
| rust | common, `-S`, `-n20` | 20 | 228 ms | 50 ms | 52 ms |
| rust | common, `-G`, `-n1` | 1 | 6.2 ms | 3.8 ms | 3.6 ms |
| rust | common, `-G`, `-n5` | 5 | 92 ms | 33 ms | 33 ms |
| rust | common, `-G`, `-n20` | 20 | 165 ms | 43 ms | 42 ms |
| rust | common, one file, `-n1` | 1 | 155 ms | 76 ms | 81 ms |
| rust | common, one file, `-n5` | 1 | 406 ms | 138 ms | 139 ms |
| rust | common, small folder, `-n1` | 1 | 143 ms | 53 ms | 63 ms |
| rust | common, small folder, `-n5` | 5 | 442 ms | 107 ms | 181 ms |
| rust | common, small folder, `-n20` | 20 | 1.1 s | 270 ms | 316 ms |
| rust | common, large folder, `-n1` | 1 | 11 ms | 8.3 ms | 10 ms |
| rust | common, large folder, `-n5` | 5 | 21 ms | 15 ms | 16 ms |
| rust | common, large folder, `-n20` | 20 | 50 ms | 32 ms | 34 ms |
| snapshots | common, `-S`, `-n1` | 1 | 107 ms | 8.9 ms | 8.5 ms |
| snapshots | common, `-S`, `-n5` | 5 | 900 ms | 24 ms | 23 ms |
| snapshots | common, `-S`, `-n20` | 20 | 3.2 s | 30 ms | 30 ms |
| snapshots | common, `-G`, `-n1` | 1 | 157 ms | 9.6 ms | 8.5 ms |
| snapshots | common, `-G`, `-n5` | 5 | 1.7 s | 24 ms | 23 ms |
| snapshots | common, `-G`, `-n20` | 20 | 6.1 s | 31 ms | 31 ms |
| snapshots | common, one file, `-n1` | 1 | 8.8 ms | 8.6 ms | 9.0 ms, git is 1.0x as fast |
| snapshots | common, one file, `-n5` | 5 | 12 ms | 10 ms | 11 ms |
| snapshots | common, one file, `-n20` | 20 | 39 ms | 31 ms | 28 ms |
| snapshots | common, small folder, `-n1` | 1 | 12 ms | 9.6 ms | 9.7 ms |
| snapshots | common, small folder, `-n5` | 5 | 14 ms | 11 ms | 11 ms |
| snapshots | common, small folder, `-n20` | 20 | 34 ms | 19 ms | 20 ms |
| snapshots | common, large folder, `-n1` | 1 | 15 ms | 9.6 ms | 10 ms |
| snapshots | common, large folder, `-n5` | 5 | 37 ms | 14 ms | 15 ms |
| snapshots | common, large folder, `-n20` | 20 | 139 ms | 34 ms | 34 ms |

And with two or four other programs that keep a core busy all the while (`BUSY=4 node bench/few.mjs`), on these 4 cores. The median of eleven runs, and the ninth of them, which shows how long the tail is. The rare words are left out, which git loses by far. It wins one search with an index, `-n20` in the small folder of express, by 1 to 3 ms, and two of one file with the snapshots are level:

| Repository | Search | Busy | git | No index | With one |
|---|---|---|---|---|---|
| express | common, `-S`, `-n1` | 2 | 3.6 ms / 4.1 ms | 3.0 ms / 3.2 ms | 3.1 ms / 3.4 ms |
|   |   | 4 | 3.2 ms / 3.5 ms | 2.4 ms / 2.6 ms | 2.5 ms / 2.6 ms |
| express | common, `-S`, `-n5` | 2 | 8.2 ms / 8.4 ms | 4.3 ms / 4.5 ms | 4.8 ms / 5.4 ms |
|   |   | 4 | 7.7 ms / 7.8 ms | 4.0 ms / 4.2 ms | 4.1 ms / 4.2 ms |
| express | common, `-S`, `-n20` | 2 | 21 ms / 22 ms | 15 ms / 16 ms | 12 ms / 15 ms |
|   |   | 4 | 21 ms / 21 ms | 16 ms / 19 ms | 16 ms / 20 ms |
| express | common, `-G`, `-n1` | 2 | 4.2 ms / 4.8 ms | 2.9 ms / 3.2 ms | 2.8 ms / 3.1 ms |
|   |   | 4 | 3.6 ms / 3.6 ms | 2.6 ms / 2.7 ms | 2.6 ms / 2.6 ms |
| express | common, `-G`, `-n5` | 2 | 8.1 ms / 9.2 ms | 4.8 ms / 5.0 ms | 5.4 ms / 5.8 ms |
|   |   | 4 | 7.9 ms / 8.0 ms | 4.2 ms / 4.2 ms | 4.3 ms / 4.4 ms |
| express | common, `-G`, `-n20` | 2 | 27 ms / 29 ms | 13 ms / 15 ms | 13 ms / 15 ms |
|   |   | 4 | 27 ms / 27 ms | 11 ms / 12 ms | 15 ms / 18 ms |
| express | common, one file, `-n1` | 2 | 4.5 ms / 4.9 ms | 3.4 ms / 3.6 ms | 3.6 ms / 3.9 ms |
|   |   | 4 | 3.6 ms / 3.8 ms | 2.8 ms / 3.0 ms | 2.9 ms / 3.1 ms |
| express | common, one file, `-n5` | 2 | 8.1 ms / 8.3 ms | 4.9 ms / 5.7 ms | 5.7 ms / 5.9 ms |
|   |   | 4 | 7.0 ms / 7.2 ms | 4.5 ms / 4.6 ms | 4.6 ms / 4.7 ms |
| express | common, one file, `-n20` | 2 | 14 ms / 15 ms | 10 ms / 10 ms | 13 ms / 14 ms |
|   |   | 4 | 14 ms / 14 ms | 9.0 ms / 9.2 ms | 12 ms / 14 ms |
| express | common, small folder, `-n1` | 2 | 4.5 ms / 4.9 ms | 3.7 ms / 3.9 ms | 4.0 ms / 4.2 ms |
|   |   | 4 | 3.7 ms / 3.8 ms | 3.1 ms / 3.1 ms | 3.1 ms / 3.2 ms |
| express | common, small folder, `-n5` | 2 | 7.9 ms / 8.2 ms | 6.0 ms / 6.9 ms | 7.0 ms / 7.7 ms |
|   |   | 4 | 7.1 ms / 7.3 ms | 5.3 ms / 5.5 ms | 6.2 ms / 6.6 ms |
| express | common, small folder, `-n20` | 2 | 15 ms / 18 ms | 13 ms / 14 ms | 16 ms, git is 1.1x as fast / 18 ms |
|   |   | 4 | 14 ms / 21 ms | 13 ms / 14 ms | 17 ms, git is 1.3x as fast / 21 ms |
| express | common, large folder, `-n1` | 2 | 3.6 ms / 4.0 ms | 3.0 ms / 3.3 ms | 2.8 ms / 3.2 ms |
|   |   | 4 | 2.5 ms / 2.9 ms | 2.0 ms / 2.4 ms | 2.0 ms / 2.4 ms |
| express | common, large folder, `-n5` | 2 | 4.5 ms / 4.9 ms | 3.4 ms / 3.9 ms | 3.7 ms / 3.9 ms |
|   |   | 4 | 5.9 ms / 6.8 ms | 5.7 ms / 6.0 ms | 4.2 ms / 5.9 ms |
| express | common, large folder, `-n20` | 2 | 11 ms / 11 ms | 6.3 ms / 7.1 ms | 7.3 ms / 7.4 ms |
|   |   | 4 | 14 ms / 18 ms | 7.3 ms / 13 ms | 6.8 ms / 13 ms |
| git | common, `-S`, `-n1` | 2 | 14 ms / 14 ms | 6.3 ms / 6.7 ms | 6.4 ms / 6.5 ms |
|   |   | 4 | 26 ms / 26 ms | 15 ms / 15 ms | 15 ms / 15 ms |
| git | common, `-S`, `-n5` | 2 | 44 ms / 45 ms | 19 ms / 22 ms | 16 ms / 22 ms |
|   |   | 4 | 66 ms / 67 ms | 54 ms / 55 ms | 53 ms / 58 ms |
| git | common, `-S`, `-n20` | 2 | 98 ms / 99 ms | 35 ms / 37 ms | 33 ms / 37 ms |
|   |   | 4 | 100 ms / 121 ms | 51 ms / 53 ms | 50 ms / 58 ms |
| git | common, `-G`, `-n1` | 2 | 5.5 ms / 5.5 ms | 3.6 ms / 3.7 ms | 3.9 ms / 4.0 ms |
|   |   | 4 | 4.0 ms / 4.1 ms | 2.6 ms / 2.6 ms | 2.8 ms / 2.9 ms |
| git | common, `-G`, `-n5` | 2 | 50 ms / 51 ms | 22 ms / 22 ms | 24 ms / 24 ms |
|   |   | 4 | 48 ms / 50 ms | 25 ms / 30 ms | 29 ms / 33 ms |
| git | common, `-G`, `-n20` | 2 | 151 ms / 156 ms | 38 ms / 42 ms | 38 ms / 43 ms |
|   |   | 4 | 149 ms / 234 ms | 55 ms / 62 ms | 61 ms / 69 ms |
| git | common, one file, `-n1` | 2 | 5.1 ms / 5.7 ms | 4.0 ms / 4.3 ms | 4.5 ms / 4.6 ms |
|   |   | 4 | 4.5 ms / 4.6 ms | 3.6 ms / 3.7 ms | 4.1 ms / 4.2 ms |
| git | common, one file, `-n5` | 2 | 51 ms / 55 ms | 23 ms / 24 ms | 24 ms / 25 ms |
|   |   | 4 | 49 ms / 51 ms | 22 ms / 23 ms | 22 ms / 23 ms |
| git | common, small folder, `-n1` | 2 | 7.6 ms / 8.2 ms | 5.7 ms / 5.9 ms | 6.4 ms / 6.7 ms |
|   |   | 4 | 6.8 ms / 6.9 ms | 4.9 ms / 5.1 ms | 5.5 ms / 5.6 ms |
| git | common, small folder, `-n5` | 2 | 17 ms / 18 ms | 11 ms / 11 ms | 11 ms / 12 ms |
|   |   | 4 | 16 ms / 17 ms | 9.8 ms / 10 ms | 10 ms / 11 ms |
| git | common, small folder, `-n20` | 2 | 235 ms / 240 ms | 94 ms / 102 ms | 96 ms / 98 ms |
|   |   | 4 | 242 ms / 285 ms | 103 ms / 117 ms | 106 ms / 127 ms |
| git | common, large folder, `-n1` | 2 | 23 ms / 23 ms | 14 ms / 14 ms | 15 ms / 17 ms |
|   |   | 4 | 20 ms / 20 ms | 12 ms / 12 ms | 12 ms / 12 ms |
| git | common, large folder, `-n5` | 2 | 34 ms / 34 ms | 21 ms / 25 ms | 22 ms / 22 ms |
|   |   | 4 | 24 ms / 24 ms | 13 ms / 14 ms | 14 ms / 14 ms |
| git | common, large folder, `-n20` | 2 | 94 ms / 99 ms | 53 ms / 57 ms | 60 ms / 61 ms |
|   |   | 4 | 95 ms / 96 ms | 60 ms / 63 ms | 63 ms / 65 ms |
| rust | common, `-S`, `-n1` | 2 | 78 ms / 80 ms | 36 ms / 43 ms | 41 ms / 43 ms |
|   |   | 4 | 74 ms / 74 ms | 46 ms / 50 ms | 46 ms / 53 ms |
| rust | common, `-S`, `-n5` | 2 | 96 ms / 96 ms | 47 ms / 51 ms | 46 ms / 50 ms |
|   |   | 4 | 94 ms / 96 ms | 60 ms / 68 ms | 64 ms / 74 ms |
| rust | common, `-S`, `-n20` | 2 | 225 ms / 227 ms | 81 ms / 87 ms | 77 ms / 80 ms |
|   |   | 4 | 225 ms / 227 ms | 93 ms / 102 ms | 104 ms / 110 ms |
| rust | common, `-G`, `-n1` | 2 | 6.0 ms / 6.6 ms | 3.5 ms / 3.6 ms | 3.3 ms / 3.6 ms |
|   |   | 4 | 5.4 ms / 5.5 ms | 3.1 ms / 3.2 ms | 3.1 ms / 3.2 ms |
| rust | common, `-G`, `-n5` | 2 | 91 ms / 92 ms | 38 ms / 40 ms | 45 ms / 47 ms |
|   |   | 4 | 89 ms / 94 ms | 57 ms / 62 ms | 56 ms / 65 ms |
| rust | common, `-G`, `-n20` | 2 | 163 ms / 165 ms | 61 ms / 64 ms | 60 ms / 62 ms |
|   |   | 4 | 161 ms / 163 ms | 75 ms / 77 ms | 76 ms / 86 ms |
| rust | common, one file, `-n1` | 2 | 155 ms / 158 ms | 94 ms / 97 ms | 106 ms / 109 ms |
|   |   | 4 | 155 ms / 245 ms | 108 ms / 110 ms | 140 ms / 149 ms |
| rust | common, one file, `-n5` | 2 | 408 ms / 426 ms | 169 ms / 179 ms | 178 ms / 183 ms |
|   |   | 4 | 437 ms / 478 ms | 252 ms / 268 ms | 256 ms / 283 ms |
| rust | common, small folder, `-n1` | 2 | 144 ms / 150 ms | 74 ms / 74 ms | 73 ms / 79 ms |
|   |   | 4 | 145 ms / 169 ms | 79 ms / 86 ms | 95 ms / 120 ms |
| rust | common, small folder, `-n5` | 2 | 444 ms / 446 ms | 164 ms / 166 ms | 192 ms / 194 ms |
|   |   | 4 | 542 ms / 588 ms | 200 ms / 219 ms | 303 ms / 321 ms |
| rust | common, small folder, `-n20` | 2 | 1.1 s / 1.1 s | 433 ms / 448 ms | 481 ms / 496 ms |
|   |   | 4 | 1.2 s / 1.3 s | 526 ms / 537 ms | 629 ms / 693 ms |
| rust | common, large folder, `-n1` | 2 | 12 ms / 13 ms | 8.7 ms / 10 ms | 11 ms / 12 ms |
|   |   | 4 | 20 ms / 24 ms | 14 ms / 16 ms | 17 ms / 20 ms |
| rust | common, large folder, `-n5` | 2 | 26 ms / 27 ms | 15 ms / 18 ms | 18 ms / 20 ms |
|   |   | 4 | 21 ms / 21 ms | 14 ms / 14 ms | 16 ms / 16 ms |
| rust | common, large folder, `-n20` | 2 | 50 ms / 56 ms | 35 ms / 37 ms | 38 ms / 38 ms |
|   |   | 4 | 49 ms / 50 ms | 32 ms / 33 ms | 34 ms / 36 ms |
| snapshots | common, `-S`, `-n1` | 2 | 107 ms / 108 ms | 9.1 ms / 9.9 ms | 8.3 ms / 8.6 ms |
|   |   | 4 | 105 ms / 105 ms | 9.0 ms / 9.1 ms | 7.9 ms / 8.1 ms |
| snapshots | common, `-S`, `-n5` | 2 | 886 ms / 917 ms | 26 ms / 27 ms | 24 ms / 28 ms |
|   |   | 4 | 1.0 s / 1.1 s | 20 ms / 26 ms | 20 ms / 26 ms |
| snapshots | common, `-S`, `-n20` | 2 | 2.8 s / 3.2 s | 38 ms / 46 ms | 40 ms / 43 ms |
|   |   | 4 | 3.5 s / 3.6 s | 52 ms / 55 ms | 46 ms / 48 ms |
| snapshots | common, `-G`, `-n1` | 2 | 159 ms / 162 ms | 10 ms / 10 ms | 9.2 ms / 9.6 ms |
|   |   | 4 | 155 ms / 157 ms | 9.1 ms / 9.2 ms | 8.0 ms / 8.2 ms |
| snapshots | common, `-G`, `-n5` | 2 | 2.1 s / 2.5 s | 24 ms / 29 ms | 26 ms / 28 ms |
|   |   | 4 | 1.9 s / 2.1 s | 20 ms / 26 ms | 20 ms / 20 ms |
| snapshots | common, `-G`, `-n20` | 2 | 6.0 s / 6.3 s | 39 ms / 43 ms | 37 ms / 40 ms |
|   |   | 4 | 6.8 s / 7.4 s | 48 ms / 64 ms | 52 ms / 60 ms |
| snapshots | common, one file, `-n1` | 2 | 8.9 ms / 9.1 ms | 9.0 ms, git is 1.0x as fast / 9.5 ms | 9.8 ms, git is 1.1x as fast / 10 ms |
|   |   | 4 | 8.7 ms / 18 ms | 8.1 ms / 20 ms | 8.8 ms, git is 1.0x as fast / 20 ms |
| snapshots | common, one file, `-n5` | 2 | 12 ms / 12 ms | 11 ms / 11 ms | 11 ms / 11 ms |
|   |   | 4 | 11 ms / 12 ms | 9.6 ms / 9.6 ms | 10 ms / 10 ms |
| snapshots | common, one file, `-n20` | 2 | 41 ms / 41 ms | 37 ms / 38 ms | 35 ms / 36 ms |
|   |   | 4 | 55 ms / 80 ms | 43 ms / 65 ms | 57 ms, git is 1.0x as fast / 61 ms |
| snapshots | common, small folder, `-n1` | 2 | 13 ms / 13 ms | 9.9 ms / 11 ms | 11 ms / 11 ms |
|   |   | 4 | 11 ms / 12 ms | 8.8 ms / 9.2 ms | 9.4 ms / 9.6 ms |
| snapshots | common, small folder, `-n5` | 2 | 16 ms / 17 ms | 12 ms / 13 ms | 13 ms / 14 ms |
|   |   | 4 | 15 ms / 15 ms | 11 ms / 11 ms | 11 ms / 11 ms |
| snapshots | common, small folder, `-n20` | 2 | 38 ms / 38 ms | 22 ms / 22 ms | 22 ms / 29 ms |
|   |   | 4 | 34 ms / 34 ms | 19 ms / 19 ms | 20 ms / 20 ms |
| snapshots | common, large folder, `-n1` | 2 | 16 ms / 17 ms | 10 ms / 11 ms | 11 ms / 11 ms |
|   |   | 4 | 15 ms / 15 ms | 9.1 ms / 9.3 ms | 9.6 ms / 9.8 ms |
| snapshots | common, large folder, `-n5` | 2 | 38 ms / 39 ms | 15 ms / 17 ms | 17 ms / 18 ms |
|   |   | 4 | 36 ms / 37 ms | 15 ms / 15 ms | 15 ms / 16 ms |
| snapshots | common, large folder, `-n20` | 2 | 145 ms / 149 ms | 37 ms / 39 ms | 37 ms / 39 ms |
|   |   | 4 | 111 ms / 140 ms | 33 ms / 36 ms | 30 ms / 36 ms |

`node bench/head.mjs`: the time until the whole pipeline has ended, as a shell waits for it.

| Repository | Search | git | No index | With one |
|---|---|---|---|---|
| express | common, `-S`, `\| head -5` | 10 ms | 8 ms | 7 ms |
| express | common, `-S`, `\| head -20` | 25 ms | 11 ms | 7 ms |
| express | common, `-G`, `\| head -5` | 12 ms | 7 ms | 10 ms |
| express | common, `-G`, `\| head -20` | 30 ms | 11 ms | 11 ms |
| express | common, one file, `\| head -5` | 10 ms | 9 ms | 10 ms |
| express | common, small folder, `\| head -5` | 9 ms | 7 ms | 9 ms |
| express | common, large folder, `\| head -5` | 6 ms | 5 ms | 5 ms |
| git | common, `-S`, `\| head -5` | 48 ms | 23 ms | 26 ms |
| git | common, `-S`, `\| head -20` | 102 ms | 28 ms | 31 ms |
| git | common, `-G`, `\| head -5` | 70 ms | 26 ms | 37 ms |
| git | common, `-G`, `\| head -20` | 158 ms | 32 ms | 47 ms |
| git | common, one file, `\| head -5` | 53 ms | 26 ms | 26 ms |
| git | common, small folder, `\| head -5` | 25 ms | 13 ms | 14 ms |
| git | common, large folder, `\| head -5` | 34 ms | 21 ms | 22 ms |
| rust | common, `-S`, `\| head -5` | 109 ms | 32 ms | 35 ms |
| rust | common, `-S`, `\| head -20` | 233 ms | 51 ms | 120 ms |
| rust | common, `-G`, `\| head -5` | 104 ms | 32 ms | 35 ms |
| rust | common, `-G`, `\| head -20` | 167 ms | 44 ms | 44 ms |
| rust | common, one file, `\| head -5` | 411 ms | 134 ms | 135 ms |
| rust | common, small folder, `\| head -5` | 455 ms | 229 ms | 191 ms |
| rust | common, large folder, `\| head -5` | 27 ms | 20 ms | 21 ms |
| snapshots | common, `-S`, `\| head -5` | 1.0 s | 34 ms | 44 ms |
| snapshots | common, `-S`, `\| head -20` | 3.3 s | 41 ms | 43 ms |
| snapshots | common, `-G`, `\| head -5` | 2.0 s | 35 ms | 56 ms |
| snapshots | common, `-G`, `\| head -20` | 6.2 s | 34 ms | 53 ms |
| snapshots | common, one file, `\| head -5` | 15 ms | 15 ms, git is 1.0x as fast | 16 ms, git is 1.1x as fast |
| snapshots | common, small folder, `\| head -5` | 18 ms | 16 ms | 17 ms |
| snapshots | common, large folder, `\| head -5` | 43 ms | 19 ms | 19 ms |

Repositories as people have them, `node bench/usual.mjs`. `cloned` is git's own, without a commit-graph, with several packs, loose objects and many branches; `generated` has a large generated file that changes in every commit:

| Repository | Search | git | No index | With one |
|---|---|---|---|---|
| cloned | `-S`, `-n1` | 22 ms | 8.3 ms, 2.6x | 8.5 ms, 2.6x |
| cloned | `-G`, `-n1` | 12 ms | 5.2 ms, 2.4x | 5.4 ms, 2.3x |
| cloned | `-S`, `-n5` | 64 ms | 18 ms, 3.6x | 19 ms, 3.4x |
| cloned | `-G`, `-n5` | 64 ms | 20 ms, 3.2x | 18 ms, 3.5x |
| cloned | `-S`, `-n20` | 127 ms | 25 ms, 5.0x | 25 ms, 5.1x |
| cloned | `-G`, `-n20` | 183 ms | 31 ms, 5.9x | 32 ms, 5.6x |
| cloned | `-S`, `-n1`, file `odb/source-files.c` | 16 ms | 12 ms, 1.4x | 12 ms, 1.4x |
| cloned | `-S`, `-n5`, file `odb/source-files.c` | 730 ms | 184 ms, 4.0x | 93 ms, 7.9x |
| cloned | `-S`, `\| head -5`, file `odb/source-files.c` | 733 ms | 194 ms, 3.8x | 102 ms, 7.2x |
| cloned | `-S`, `-n1`, small folder `odb` | 19 ms | 12 ms, 1.6x | 13 ms, 1.5x |
| cloned | `-S`, `-n5`, small folder `odb` | 34 ms | 23 ms, 1.5x | 25 ms, 1.4x |
| cloned | `-S`, `\| head -5`, small folder `odb` | 45 ms | 26 ms, 1.8x | 28 ms, 1.6x |
| cloned | `-S`, `-n1`, folder `t` | 47 ms | 19 ms, 2.4x | 20 ms, 2.3x |
| cloned | `-S`, `-n5`, folder `t` | 57 ms | 27 ms, 2.1x | 26 ms, 2.2x |
| cloned | `-S`, `\| head -5`, folder `t` | 59 ms | 28 ms, 2.1x | 28 ms, 2.1x |
| cloned | `-S`, `-n5 -p` | 122 ms | 27 ms, 4.5x | 27 ms, 4.5x |
| cloned | `-S`, `-n5 --all` | 75 ms | 23 ms, 3.3x | 23 ms, 3.3x |
| cloned | `-S`, `\| head -5` | 69 ms | 24 ms, 2.8x | 26 ms, 2.7x |
| generated | `-S`, `-n1` | 23 ms | 3.0 ms, 7.7x | 2.7 ms, 8.6x |
| generated | `-G`, `-n1` | 30 ms | 3.4 ms, 9.0x | 3.2 ms, 9.4x |
| generated | `-S`, `-n5` | 234 ms | 28 ms, 8.4x | 6.7 ms, 35.0x |
| generated | `-G`, `-n5` | 307 ms | 46 ms, 6.7x | 6.3 ms, 48.4x |
| generated | `-S`, `-n20` | 938 ms | 222 ms, 4.2x | 7.0 ms, 133.4x |
| generated | `-G`, `-n20` | 1.3 s | 210 ms, 6.1x | 6.9 ms, 185.6x |
| generated | `-S`, `-n1`, file `lib/response.js` | 7.7 ms | 7.5 ms, 1.0x | 7.4 ms, 1.0x |
| generated | `-S`, `-n5`, file `lib/response.js` | 16 ms | 14 ms, 1.1x | 14 ms, 1.2x |
| generated | `-S`, `\| head -5`, file `lib/response.js` | 19 ms | 16 ms, 1.2x | 14 ms, 1.4x |
| generated | `-S`, `-n1`, small folder `examples` | 8.5 ms | 8.7 ms, git is 1.0x as fast | 8.4 ms, 1.0x |
| generated | `-S`, `-n5`, small folder `examples` | 16 ms | 15 ms, 1.1x | 12 ms, 1.3x |
| generated | `-S`, `\| head -5`, small folder `examples` | 17 ms | 16 ms, 1.1x | 14 ms, 1.2x |
| generated | `-S`, `-n1`, folder `test` | 4.6 ms | 3.9 ms, 1.2x | 4.2 ms, 1.1x |
| generated | `-S`, `-n5`, folder `test` | 5.9 ms | 4.8 ms, 1.2x | 5.1 ms, 1.1x |
| generated | `-S`, `\| head -5`, folder `test` | 7.4 ms | 7.3 ms, 1.0x | 7.5 ms, git is 1.0x as fast |
| generated | `-S`, `-n5 -p` | 235 ms | 40 ms, 5.8x | 25 ms, 9.2x |
| generated | `-S`, `\| head -5` | 269 ms | 198 ms, 1.4x | 7.5 ms, 35.7x |

**What git still wins** in these three tables is nothing by more than a millisecond. Level are the newest hit of the file with the snapshots, `| head -5` there, and `-n1` in the small folder and `| head -5` in the folder `test` of `generated`, which has no commit-graph, so that both programs read the same few trees one after the other.

Outside of these tables it wins more, see below.

### Signatures

`--show-signature`, `log.showSignature` and `%G?` with its like (`src/seals.blood`). Of a commit without a signature git says nothing, and whether there is one is seen in its header, which is there anyway when it is printed. For one that is signed git runs gpg, 5 to 20 ms for each, one after the other. That is most of what such a search costs: in a project whose merges are signed by GitHub nearly every hit has a signature.

- **gpg is run as git does it,** with the signature in a temporary file and the rest of the commit on stdin, and what it says about the key is read as in `parse_gpg_output`. For a signature of ssh it is `ssh-keygen`, first to find out who it may be and then to check that. Where nobody has said whose keys count, as usual, git has a complaint and runs nothing, and so it is here.
- **A few at a time.** The first signed hit is checked alone. If gpg has to make its files, it says so once, and since 2.4 it may have to start a service for its keys: on Windows three that did so at once stood in each other's way for 17 seconds. Then eight at once, and more with each batch, on all cores. They are printed in order, and with `-n` no more are checked than may be shown. Two things come of running several: gpg 2.4 may say of its lock that it disappeared, once in 600 runs when eight run all the time, and after a new key it goes through its table of whom to trust, which it says to whoever asks first. So a signature of which gpg says more than it would alone is checked once more, alone, when its turn comes. And where the table is due, which its head says, gpg is told to leave that for later as long as several run.
- **On Windows git has to be asked,** see below, and that takes 47 ms, 21 for git and 26 for gpg, where a git that searches by itself needs no more than that for both. So there one starts together with the search, if the newest commit has a signature, and is told later which commits it is about. The first hits wait for each other for that, 15 ms at most (`PICKAXE_GATHER`): up to three go to that one git, and of more only the first, as the others are asked about side by side then. The same road here, with a setting that only git knows: `-Serror -n2 --show-signature` takes 11 ms instead of 13.5, and git 15.8.
- **What git alone knows** is asked from git, for the text and not for the whole commit: signatures of X.509, tags that came along with a merge, a commit without a committer, odd settings of `gpg.*`, messages in another language, and everything on Windows, where git brings a gpg along that no other program finds. gpgsm gets into its own way when it runs twice at once, so those go one by one.
- **Complaints** go to stderr, and where both streams end up in the same place they stand where git puts them. git writes out what it has before it starts a program, be it half a line, and so what it says of a gpg that does not run stands behind the id of `--oneline`. What it says without one, that nobody's keys count, stands in front of the commit, and on a terminal behind the last line that was whole. Where stdout and stderr are one pipe this program makes one stream of them, as for a pager, and should git have to take over halfway its two streams are joined as well. Into a file git writes only when it has 4 KB, so there a complaint of the second kind may stand anywhere, and such a search is for git from the start. Where two signatures or a tag in one commit lead to complaints, only git knows what came between them.

### Every form that people type

`node bench/forms.mjs REPO --program pickaxe` times 338 forms of the question against git: options, ranges, formats, filters, paths and pairs of them, with a common, a medium and a rare word, few hits and all, until the first byte and the last one, both programs in turns, and the outputs compared. Where git is ahead or nearly, a form runs seven times. It prints only those in which git stays ahead, by a tenth and a millisecond. Six repositories, with the finished index and as the first search of all, git built with the library for patterns of Perl:

| Repository | Index | Last line, mean | First line, mean | git ends sooner | git begins sooner |
|---|---|--:|--:|--:|--:|
| a small one, 400 commits | finished | 2.0x | 1.4x | 0 | 14 |
|   | none yet | 1.8x | 1.5x | 0 | 3 |
| express, 6,500 | finished | 1.9x | 1.6x | 0 | 9 |
|   | none yet | 1.7x | 1.6x | 1 | 6 |
| Homebrew, 55,000 | finished | 3.5x | 2.4x | 1 | 7 |
|   | none yet | 3.1x | 2.2x | 0 | 4 |
| git, 87,000 | finished | 3.0x | 1.9x | 0 | 13 |
|   | none yet | 2.7x | 1.8x | 0 | 14 |
| OpenCV, 38,000 | finished | 2.5x | 2.1x | 1 | 2 |
|   | none yet | 2.2x | 2.0x | 1 | 4 |
| a TypeScript project, 80,000 | finished | 2.6x | 2.3x | 0 | 7 |
|   | none yet | 2.4x | 2.1x | 1 | 5 |

So of 4,056 there are five in which git ended sooner, by 1 to 20 ms, and none of them was among those when they were timed again with fifteen rounds each: two are quicker here then, and three are behind by half a millisecond, one of them by up to 1.4. `b43f2f5` had 44 of 1,900. By less than a tenth or a millisecond git is ahead in 187 more, in 179 of them because both are through after 2 to 7 ms: `-g`, `COMMIT^!`, and dates since which hardly anything has happened. Another 36 end with an error in both programs.

**Against the last published version,** `b43f2f5`, in turns, in the first four of these repositories: on average the forms take 0.55 to 0.7 of its time, mostly because it left many of them to git. In 209 of 2,728 rows it is ahead by more than a tenth and a millisecond, nearly always by 1 to 8 ms, as the first look goes on for longer now. Further behind are two questions that have no answer: `-n3 --merges` in Homebrew without an index, 416 ms instead of 216, and `:/a text` that is in no message, 1.2 s instead of 0.9 in git's repository, where git searches for it once more to say that it is not there.

On a Windows laptop git was ahead of `8995852` in about half of ninety such forms in the TypeScript project, by up to a second. Of the 265 that there were then one is left there, `-n1 --show-signature`, see below.

### What could still be faster

What the sweep still shows, and what else is known:

- **A question with nothing to find in it,** as `--since=yesterday` after a quiet day: both programs are through as soon as they have started, and this one needs some tenths of a millisecond more for that.
- **The first line, in a few forms.** git prints while it walks. This program is through long before it, but where the first hit is among the newest two or three commits, or where a filter for messages or `--reverse` lets the first commit wait, git's first line may be out 1 to 5 ms sooner in a small repository. The largest gaps in the sweep: `--reverse HEAD~200..` in Homebrew begins after 59 ms and git after 14, where the last line comes after 66 and 483, and `-n3 -C -C --name-status` in the TypeScript project after 643 and 507, last line 658 and 810.
- **One signature on Windows.** git brings a gpg along there that no other program can be sure to find, so a git has to be asked, which takes as long as a whole search by git: `-n1 --show-signature` 49 ms against 32. With three it is a draw, and with twenty 313 against 1,080.
- **The very first search on a machine.** git's version and the place of its settings are known to git alone, so it is asked, once, and again after it has been updated. That takes as long as two starts of git, one beside the other, and a search that ends after the first commit is over in git by then: 1 to 7 ms later on an M2, some 15 on Windows. There the first search in each further repository may be 10 ms behind as well, as the converters that Git for Windows sets for everybody make it wait for the answer about the settings.
- **While the index is being written.** A search of the whole history that begins right after the first one shares the machine with whoever writes it. In git's own repository such a search for a common word takes 3.9 s, where `8995852` had its user wait 0.9 s longer for the first one and then needed 0.24. git takes 27 each time. Whoever reads the first answer for three seconds has the index.
- **Patterns of Perl that only git can read,** with references to a group, with `\K` or with `(?>...)`. git has to be started for them, at least once: `-n3 -P --grep='(\w+) \1'` takes 8 ms in express and git 5. In git's repository it is 39 against 59, and all hits are 0.7 s against 16.9.
- **All hits of a common word** take 3 to 8% longer than in `8995852` where the newest commits get a glance first: 316 ms instead of 306 in Homebrew, 296 instead of 286 in git's repository. The first line comes sooner for it, after 15 ms instead of 34 there.
- **A hit just beyond what the look may spend.** `-Shttps -p -- Library | head -5` in Homebrew finds its first hit with 6.41 of 6.42 MB spent. On a Windows laptop, where helpers come later, it often does not, and then takes 11 ms, git 10.
- **A reader that takes its time.** `| head -5` leaves right after its fifth line, and then the search ends. A script that reads five lines and closes the pipe some milliseconds later gets hits for that long that nobody wants: 41 ms on an M2 where git takes 25.
- **A rare word after a search of a few commits only.** An index that knows less than a fifth of the history is not asked what is rare, so the first look goes on as if there were none: `-n1` in Homebrew takes 20 ms on an M2, where it could be 8. git takes 734.
- **A commit that moves thousands of files** is judged twice when the first look gives up at it and the index begins again. 9,000 files in a vendored folder of a TypeScript project: 985 ms on a Windows laptop for `-Sconst -n20` after a search of 200 commits, 529 with a whole index, 475 in `8995852`. git takes 4.6 s.
- **The first folder that a new index is asked about, with packs of a gigabyte and more.** There the search writes the index itself and has no use for the files of the merges, which a walk under a path needs. To read those of the 112,000 merges in rust takes 28 µs each: `-Sprevious -- tests` takes 3.9 s the first time and a tenth of that from then on. Without an index it is 2.2, and git takes 7.7.
- **A file that only moved** cannot make a hit of `-S`, but a file that the index does not keep is searched for it all the same, once, if a hit behind that commit is wanted. git does that too. Nothing would have to be read where as many files went as came with the same content.
- **`--stat` and `-p` of a huge commit under a path** that takes only a few of its files: 118 ms where the way over the index prints the same in one. The files that moved are paired for the whole commit there, and the few under the path would do.
- **A few hits of an author or a message, far away.** The first look may cost up to twice what the way over the index does, as git prints while it searches and a hit may be the next commit. So where the hits are far away it was in vain. Of 100 such searches in five repositories a dozen take up to a third longer than in `b43f2f5` for that, and all together a third less, 22.8 s instead of 32.8.
- **All hits under a folder that thousands of branches bring along** take some memory, as the files of all these commits are listed in the end: 735 MB for the folder of the 3,000 snapshots, 25,000 files in each.
- **A binary file of 50 MB,** with `--pickaxe-all` or with `-m --stat`. git stops at the first hit in the order of the paths, and never reads what stands behind it. Here a batch of commits is read before it is judged: 152 ms on a Windows laptop where git takes 71, 134 of them for that one file. With `-m --stat` this program unpacks it for each parent and for the count, 740 ms here, and git once, 234.

### Printing patches

With `-p`, `--stat`, `--name-only` and their like git used to do the printing: this program found the commits and gave them to a git of its own. That git is a second program to start, and unpacks and searches every file of each hit once more. So for the newest few hits of a very common word git alone was faster, by 1 to 3 ms on Linux and on an M2, 6 on an Intel Mac and 10 to 20 on Windows. Now they are printed here, and git is only asked for what is rare.

What git does for each hit, with `-S word -p --stat`:

| Step | git | Here |
|---|---|---|
| Find out which files of the commit are hits | unpacks both versions of every changed file and counts in both | The counts are known where the search has made them. Else only the lines between the common beginning and end are searched |
| `--stat` | unpacks both versions again, splits both into lines, hashes every line, searches, slides the groups, walks over the lines to count them | One comparison serves the search with `-G`, `--stat` and the patch. Counting needs no sliding |
| The patch | all of that again | Lines that both files begin or end with are never split or hashed. Only context, sliding and the text after `@@` look at them |
| A new file | a comparison with nothing | A `+` in front of each line |
| The next hit | when this one is printed | On another core, meanwhile |

**A sheet** (`src/sheet.blood`) is the list of changed files of one commit on its own: names, modes, ids, and what the search knows about them. It is all that a core needs to print them, whichever way found the commit: the first look, the direct way or the index. **A painter** (`src/paint.blood`) pairs the files that moved, as git does before it filters, leaves out those that are no hits, and makes the pieces of the output: raw lines, numbers, rows of `--stat`, the summary, the patch. What it cannot do as git would, it says so for this commit alone, and git prints that one in between.

- **In the first look** whoever settles a commit paints it as well, as its files are unpacked already. A commit with a lot in it is painted in parts by whoever is free, and the thread that answers does again what does not come back. The sheet with the pairs goes along: where hundreds of files moved, to pair them is nearly all of the work, 59 of 61 ms for one commit with 685 files on a Windows laptop.
- **For all hits of a history** the hits are painted on all cores, a window of them at a time, and printed in order.
- **`src/hunks.blood`** is what git's xdiff does after the search: the sliding of groups with the indent heuristic, the merging of hunks, and the text after `@@` (`src/heads.blood`), with the patterns of `userdiff.c` for the languages that `.gitattributes` names.

**The line diff leaves out what nobody sees:**

- The common beginning and end are found by comparing bytes, and cut into lines only where a hunk, a group that slides or the search for the text after `@@` needs them. Line numbers count line breaks 32 bytes at a time.
- **No search at all where only one answer is possible.** If the lines that both middles share are the same ones in the same order, exactly the others have changed. That settles about 65% of the real pairs that have something on both sides.
- How often a line occurs elsewhere in the file is counted only where git could leave it out of the search for that.
- Changed lines are kept as runs and not as a mark for each line, and two comparisons settle most runs that cannot slide. `--stat` does not slide at all, except for a histogram diff from git 2.54 on, where it can change the numbers.
- `--patience` and `--histogram` (`src/patience.blood`, `src/histogram.blood`) work on numbered lines, with a list in place of recursion.

The 4,000 newest changes of a file in each repository, compared and printed, on one core; for git its own `xdi_diff_outf` with an empty output:

| | git | Here |
|---|---|---|
| git, 341 MB | 616 ms | 180 ms, 3.4x |
| rust, 212 MB | 291 ms | 73 ms, 4.0x |
| git, `--minimal` | 623 ms | 178 ms, 3.5x |
| git, `--patience` | 698 ms | 329 ms, 2.1x |
| git, `--histogram` | 669 ms | 312 ms, 2.1x |

`-G` gains by it as well: its search for changed lines takes 172 ms instead of 215 for the first row.

`node bench/prints.mjs`, on the machine of the benchmark with nothing else running, medians of seven rounds: git, without an index, with one.

| Repository | Search | `-p` | `--stat` | `--name-only` | `-p --stat` |
|---|---|---|---|---|---|
| express | common, `-S`, `-n1` | 5.3 ms / 4.1 ms / 4.0 ms | 4.5 ms / 3.6 ms / 3.9 ms | 3.8 ms / 3.5 ms / 3.4 ms | 5.9 ms / 3.8 ms / 3.5 ms |
| express | common, `-S`, `-n5` | 10 ms / 6.5 ms / 6.0 ms | 9.9 ms / 5.8 ms / 5.6 ms | 9.9 ms / 6.0 ms / 6.3 ms | 12 ms / 7.3 ms / 6.2 ms |
| express | common, `-S`, `-n20` | 28 ms / 14 ms / 15 ms | 26 ms / 15 ms / 13 ms | 26 ms / 15 ms / 14 ms | 30 ms / 16 ms / 15 ms |
| express | common, `-G`, `-n1` | 6.4 ms / 4.3 ms / 4.3 ms | 5.7 ms / 4.5 ms / 4.3 ms | 5.0 ms / 4.1 ms / 4.3 ms | 7.4 ms / 4.4 ms / 4.7 ms |
| express | common, `-G`, `-n5` | 10 ms / 6.5 ms / 6.6 ms | 12 ms / 7.1 ms / 6.6 ms | 9.5 ms / 6.2 ms / 6.4 ms | 12 ms / 6.9 ms / 7.1 ms |
| express | common, `-G`, `-n20` | 34 ms / 13 ms / 13 ms | 32 ms / 13 ms / 13 ms | 31 ms / 14 ms / 13 ms | 34 ms / 14 ms / 14 ms |
| express | rare, `-S` | 378 ms / 76 ms / 7.5 ms | 382 ms / 75 ms / 7.4 ms | 386 ms / 74 ms / 6.9 ms | 380 ms / 72 ms / 7.4 ms |
| express | rare, `-G` | 855 ms / 79 ms / 10 ms | 851 ms / 78 ms / 11 ms | 853 ms / 80 ms / 9.7 ms | 860 ms / 82 ms / 11 ms |
| git | common, `-S`, `-n1` | 29 ms / 14 ms / 13 ms | 29 ms / 12 ms / 12 ms | 17 ms / 9.0 ms / 8.8 ms | 38 ms / 16 ms / 14 ms |
| git | common, `-S`, `-n5` | 93 ms / 32 ms / 28 ms | 92 ms / 31 ms / 28 ms | 52 ms / 24 ms / 23 ms | 133 ms / 31 ms / 30 ms |
| git | common, `-S`, `-n20` | 244 ms / 56 ms / 51 ms | 226 ms / 50 ms / 50 ms | 108 ms / 34 ms / 31 ms | 355 ms / 55 ms / 54 ms |
| git | common, `-G`, `-n1` | 6.5 ms / 5.0 ms / 5.4 ms | 6.4 ms / 4.6 ms / 4.6 ms | 6.2 ms / 4.6 ms / 4.7 ms | 6.7 ms / 4.6 ms / 4.8 ms |
| git | common, `-G`, `-n5` | 87 ms / 28 ms / 26 ms | 87 ms / 27 ms / 24 ms | 58 ms / 24 ms / 31 ms | 120 ms / 27 ms / 28 ms |
| git | common, `-G`, `-n20` | 298 ms / 63 ms / 66 ms | 280 ms / 60 ms / 54 ms | 190 ms / 58 ms / 59 ms | 422 ms / 70 ms / 69 ms |
| git | rare, `-S` | 15.0 s / 1.8 s / 33 ms | 14.5 s / 2.0 s / 31 ms | 14.4 s / 1.7 s / 30 ms | 14.6 s / 1.8 s / 35 ms |
| git | rare, `-G` | 31.8 s / 1.9 s / 34 ms | 32.2 s / 1.9 s / 33 ms | 28.6 s / 1.7 s / 32 ms | 28.6 s / 1.7 s / 31 ms |
| rust | common, `-S`, `-n1` | 85 ms / 39 ms / 39 ms | 86 ms / 38 ms / 38 ms | 87 ms / 39 ms / 35 ms | 86 ms / 37 ms / 38 ms |
| rust | common, `-S`, `-n5` | 107 ms / 41 ms / 40 ms | 108 ms / 44 ms / 40 ms | 107 ms / 43 ms / 43 ms | 110 ms / 45 ms / 40 ms |
| rust | common, `-S`, `-n20` | 255 ms / 71 ms / 67 ms | 253 ms / 69 ms / 68 ms | 247 ms / 74 ms / 71 ms | 264 ms / 71 ms / 74 ms |
| rust | common, `-G`, `-n1` | 7.5 ms / 6.0 ms / 5.4 ms | 7.1 ms / 5.4 ms / 5.1 ms | 7.0 ms / 5.6 ms / 5.3 ms | 7.3 ms / 5.4 ms / 5.2 ms |
| rust | common, `-G`, `-n5` | 101 ms / 45 ms / 47 ms | 104 ms / 44 ms / 44 ms | 101 ms / 48 ms / 42 ms | 103 ms / 46 ms / 49 ms |
| rust | common, `-G`, `-n20` | 183 ms / 55 ms / 60 ms | 175 ms / 59 ms / 54 ms | 184 ms / 55 ms / 59 ms | 191 ms / 64 ms / 67 ms |
| rust | rare, `-S` | 82.6 s / 9.9 s / 190 ms |   |   |   |
| rust | rare, `-G` | 175.7 s / 8.8 s / 242 ms |   |   |   |
| snapshots | common, `-S`, `-n1` | 235 ms / 56 ms / 55 ms | 216 ms / 41 ms / 41 ms | 113 ms / 30 ms / 29 ms | 343 ms / 57 ms / 56 ms |
| snapshots | common, `-S`, `-n5` | 1.1 s / 310 ms / 304 ms | 1.1 s / 292 ms / 296 ms | 939 ms / 284 ms / 286 ms | 1.2 s / 310 ms / 322 ms |
| snapshots | common, `-S`, `-n20` | 3.6 s / 982 ms / 1.0 s | 3.4 s / 971 ms / 1.0 s | 3.3 s / 983 ms / 978 ms | 4.0 s / 1.1 s / 1.0 s |
| snapshots | common, `-G`, `-n1` | 291 ms / 59 ms / 54 ms | 265 ms / 42 ms / 42 ms | 166 ms / 43 ms / 40 ms | 395 ms / 55 ms / 56 ms |
| snapshots | common, `-G`, `-n5` | 1.8 s / 335 ms / 328 ms | 1.9 s / 317 ms / 297 ms | 1.7 s / 311 ms / 314 ms | 2.0 s / 311 ms / 308 ms |
| snapshots | common, `-G`, `-n20` | 5.9 s / 1.0 s / 1.1 s | 6.3 s / 955 ms / 977 ms | 6.3 s / 963 ms / 989 ms | 6.9 s / 1.0 s / 971 ms |
| snapshots | rare, `-S` | 232.5 s / 3.1 s / 46 ms |   |   |   |
| snapshots | rare, `-G` | 429.2 s / 3.2 s / 52 ms |   |   |   |

git wins none of these rows, and loses them by 1.1 to 8,250 times. The closest are the names of one hit in express, 3.8 ms against 3.5 and 3.4. With the snapshots `-n5 -p` takes 0.3 seconds where `-n5` takes 0.03: to know that a commit is a hit one of its files is enough, but to show it each of up to 25,000 new ones has to be asked, as git does for every commit it passes.

And with two or four other programs that keep a core busy (`BUSY=4`), the median of eleven runs:

| Repository | Search | Busy | `-p` | `--stat` | `--name-only` | `-p --stat` |
|---|---|---|---|---|---|---|
| express | common, `-S`, `-n1` | 2 | 5.5 ms / 4.3 ms / 3.5 ms | 5.2 ms / 3.6 ms / 3.9 ms | 3.7 ms / 3.2 ms / 3.3 ms | 5.3 ms / 3.7 ms / 3.5 ms |
| express | common, `-S`, `-n1` | 4 | 4.2 ms / 3.0 ms / 3.0 ms | 4.0 ms / 2.9 ms / 3.0 ms | 3.3 ms / 2.8 ms / 2.7 ms | 4.9 ms / 3.3 ms / 3.3 ms |
| express | common, `-S`, `-n5` | 2 | 11 ms / 5.7 ms / 5.8 ms | 9.2 ms / 5.3 ms / 5.3 ms | 8.4 ms / 4.8 ms / 5.0 ms | 10 ms / 5.5 ms / 5.6 ms |
| express | common, `-S`, `-n5` | 4 | 9.2 ms / 5.2 ms / 5.2 ms | 8.9 ms / 4.9 ms / 5.0 ms | 8.1 ms / 4.7 ms / 4.8 ms | 10 ms / 5.3 ms / 5.4 ms |
| express | common, `-S`, `-n20` | 2 | 26 ms / 16 ms / 16 ms | 27 ms / 19 ms / 16 ms | 24 ms / 16 ms / 16 ms | 29 ms / 19 ms / 18 ms |
| express | common, `-S`, `-n20` | 4 | 25 ms / 25 ms / 20 ms | 25 ms / 23 ms / 28 ms | 23 ms / 21 ms / 28 ms | 27 ms / 23 ms / 27 ms |
| express | common, `-G`, `-n1` | 2 | 5.3 ms / 3.8 ms / 3.6 ms | 5.1 ms / 3.9 ms / 3.6 ms | 4.3 ms / 3.8 ms / 3.6 ms | 5.8 ms / 3.7 ms / 3.8 ms |
| express | common, `-G`, `-n1` | 4 | 4.5 ms / 3.1 ms / 3.1 ms | 4.3 ms / 2.9 ms / 2.9 ms | 3.8 ms / 2.9 ms / 2.9 ms | 5.0 ms / 3.0 ms / 3.0 ms |
| express | common, `-G`, `-n5` | 2 | 11 ms / 6.2 ms / 7.0 ms | 10 ms / 6.0 ms / 5.9 ms | 9.0 ms / 5.6 ms / 5.9 ms | 10 ms / 6.5 ms / 6.2 ms |
| express | common, `-G`, `-n5` | 4 | 9.1 ms / 5.3 ms / 5.2 ms | 9.0 ms / 5.2 ms / 5.2 ms | 8.2 ms / 5.2 ms / 5.2 ms | 10 ms / 5.4 ms / 5.5 ms |
| express | common, `-G`, `-n20` | 2 | 33 ms / 17 ms / 17 ms | 31 ms / 17 ms / 16 ms | 30 ms / 17 ms / 15 ms | 35 ms / 16 ms / 17 ms |
| express | common, `-G`, `-n20` | 4 | 31 ms / 25 ms / 28 ms | 31 ms / 23 ms / 25 ms | 29 ms / 19 ms / 28 ms | 33 ms / 22 ms / 27 ms |
| git | common, `-S`, `-n1` | 2 | 26 ms / 11 ms / 11 ms | 25 ms / 10 ms / 10 ms | 15 ms / 7.0 ms / 7.2 ms | 36 ms / 11 ms / 11 ms |
| git | common, `-S`, `-n1` | 4 | 28 ms / 11 ms / 11 ms | 25 ms / 10 ms / 10 ms | 15 ms / 7.1 ms / 7.5 ms | 36 ms / 11 ms / 11 ms |
| git | common, `-S`, `-n5` | 2 | 90 ms / 34 ms / 36 ms | 89 ms / 40 ms / 30 ms | 50 ms / 21 ms / 24 ms | 129 ms / 39 ms / 40 ms |
| git | common, `-S`, `-n5` | 4 | 103 ms / 52 ms / 60 ms | 91 ms / 55 ms / 59 ms | 45 ms / 30 ms / 31 ms | 129 ms / 61 ms / 64 ms |
| git | common, `-S`, `-n20` | 2 | 244 ms / 80 ms / 79 ms | 219 ms / 70 ms / 69 ms | 107 ms / 43 ms / 44 ms | 371 ms / 89 ms / 79 ms |
| git | common, `-S`, `-n20` | 4 | 270 ms / 117 ms / 123 ms | 238 ms / 101 ms / 112 ms | 113 ms / 57 ms / 61 ms | 437 ms / 109 ms / 114 ms |
| git | common, `-G`, `-n1` | 2 | 8.7 ms / 5.6 ms / 6.0 ms | 6.4 ms / 4.8 ms / 5.1 ms | 6.1 ms / 4.6 ms / 4.8 ms | 7.0 ms / 4.7 ms / 4.8 ms |
| git | common, `-G`, `-n1` | 4 | 20 ms / 13 ms / 12 ms | 13 ms / 7.7 ms / 12 ms | 10 ms / 7.3 ms / 7.4 ms | 11 ms / 7.5 ms / 7.5 ms |
| git | common, `-G`, `-n5` | 2 | 88 ms / 38 ms / 40 ms | 88 ms / 37 ms / 37 ms | 56 ms / 35 ms / 37 ms | 116 ms / 39 ms / 39 ms |
| git | common, `-G`, `-n5` | 4 | 92 ms / 53 ms / 53 ms | 88 ms / 54 ms / 48 ms | 56 ms / 49 ms / 48 ms | 127 ms / 50 ms / 49 ms |
| git | common, `-G`, `-n20` | 2 | 292 ms / 85 ms / 80 ms | 316 ms / 93 ms / 82 ms | 171 ms / 82 ms / 80 ms | 415 ms / 98 ms / 90 ms |
| git | common, `-G`, `-n20` | 4 | 352 ms / 108 ms / 114 ms | 365 ms / 107 ms / 112 ms | 278 ms / 108 ms / 110 ms | 569 ms / 120 ms / 129 ms |

With two of them git wins nothing. With four it is ahead or level in three cells, all of them `-S -n20` in express with an index: 23 to 27 ms against 27 and 28. It loses the others.

**What stays with git,** wholly: a converter that has something to say, `diff.NAME.algorithm`, and what the next section names. For one commit alone: files whose converter fails, binary patches, submodules shown as logs, files of more than 1 GB, and what depends on a locale that is not known.

### Options for details of a patch

`-W`, `-w` and its like, `-I`, `-R`, `--relative`, `--dirstat`, `--binary`, `--output-indicator-new` and the options for merges (`src/details.blood`, `src/script.blood`, `src/alike.blood`, `src/dirstat.blood`, `src/merges.blood`). Few people type them, but a program that hands over for them unpacks and searches every hit twice. Where none is given nothing is done for them.

- **Blanks that do not count:** a copy of both files is made without them, and the same line diff runs over the copies (`src/alike.blood`). The patch is printed from the originals. git hashes and compares every line with a loop for each kind of blank instead.
- **`-W`, `--ignore-blank-lines` and `-I`** need to know which changes are close to each other before any is printed, so they have a list of changes and a printer of their own (`src/script.blood`), as git has. The usual patch does not go through it.
- **The search for `-G` sees none of these.** git compares there with its own flags, and only the context has a say (`-U0` leaves out the common end). `-W -U0` compares twice for that reason: the patch without leaving it out, `--stat` and the search with it.
- **`--dirstat`** counts bytes in pieces of a line, wherever they are in the file. Lines that both versions begin or end with are the same on both sides, so only what is between them is counted. On Windows git counts in 32 bits and multiplies by a thousand before it divides, so a folder with more than 4 MB of changes comes out too small there or is missing, and it is the same here.
- **`-R`** swaps the sides of a commit before files that moved are looked for, so it can make another hit of `-G`, and a rename where there was none.
- **`--relative`** only looks into that folder, but commits are not left out for it as under a path limit.
- **`-O` and `diff.orderFile`** (`src/filing.blood`) sort the files of a commit when those that moved are pairs, as the order in which git looks for them must not change. A name goes where the first pattern stands that fits it or one of its folders. The order is read once, before the search. If it is not in a plain file, git gets the search: it stops at a missing one with its first hit, and a pipe can be read only once. For one commit alone: several copies of a file that went, as the last one in the new order is the one that moved.
- **`--diff-filter` with a `*`** shows all hits of a commit if one of them fits. Each file is painted, and one that does not fit is counted as a guest. A commit with nothing but guests is left out.
- **`-D`** leaves out the content of a file that went. A file that turns into a link counts as one that went and one that came.
- **`--line-prefix`** goes through the code that draws graphs, as in git, where the same functions put the lines of a graph and this text in front of everything. `--stat` is narrower by its width. Only plain letters are done, and not together with `-g`, `-L`, marked words, `-m`, `-z` with names, or anything that git prints.
- **Merges** (`src/merges.blood`): with `-m` a merge is compared with one parent after the other, on all cores. `-c` and `--cc` have a section of their own below.

What surprised, each with a test:

- With any option about blanks a missing line break at the end of a file is no change. With `--ignore-cr-at-eol` a carriage return in such a last line is one.
- `--ignore-blank-lines` alone takes every line of a single byte for an empty one. With `-w` it looks at the byte.
- `-I'^$'` leaves out everything: git's search for a match goes on behind the line break, and there is an empty place.
- With `-w` or `-I`, `--name-only` and `--raw` leave out a file in which nothing counts. Until 2.50 they list it. 2.51 is left to git. The commit is shown even if nothing is left of it.
- `--relative=s` turns `src/x` into `rc/x`. `--summary` and `--dirstat` show whole names all the same, but `--dirstat=lines` does not.
- `--exit-code` only speaks of the last commit that git compared.
- `--quiet` is a `-s` in front of all other options, wherever it stands.
- `--binary` shows whole ids for a file that is binary, even if `-a` prints it as a text.

What of these stays with git, wholly: `--remerge-diff`, which needs a merge done anew; `-m`, `--dd` and `--diff-merges=on` with a path limit, as git then no longer simplifies the history; `-c` and `--cc` with `-I`, where git ends at the first merge; `-m`, `-c` and `--cc` with `--parents`; `--exit-code` with an option about blanks, with several parents, with a graph or other parents under paths, or with anything that git prints; `--ext-diff` where a program is named; `-B`, `--check`, `--anchored`, `--rotate-to`, `--skip-to`; short options in one word (`-pw`); names alone with an option about blanks where a setting or an option brings a pattern of its own, as since 2.52 git makes the whole patch then and stops at a pattern that it cannot read. For one commit alone: a binary patch, as its bytes depend on git's zlib; with `-c` and `--cc` a file that a program converts, and a merge of more than 30 parents; with `--binary` a file that a program converts; with `--submodule=log` a submodule in a patch.

### Merges beside all of their parents

With `-c` and `--cc` git shows every merge, hit or not, and of its files those that are hits against every parent, with a column of signs for each parent (`src/joined.blood`, `src/combined.blood`).

- **Which files.** git compares the merge with one parent after the other. Each time it pairs the files that moved and searches all that is left, and in the end it keeps the paths that are in every list. One of these lists is what the whole project has done while a branch was open, so three merges in git's own repository take it 230 ms. Here the trees of the merge and of all parents are gone through side by side first, and only folders that are like those of no parent are opened. Hardly any merge has a file that is like that of no parent. If it has one, its own versions say whether it is a hit. Only where one side lacks the file may it have moved, and then the list for that parent is made as git makes it.
- **The lines.** Each parent is compared with the merge, without context. What a parent has and the merge has not hangs in front of the next line of the merge. Where several parents had lines there, what they have in common is found as the longest common sequence, and it matters which one: git goes back from the end and takes equal lines wherever it meets them, so the table of all pairs is made as it makes it, but with a byte for each pair and not eight, and not for the lines that are equal at the end. `--cc` then drops the hunks in which all differences are to the same parents, unless those are all of them.
- **Tables** (`--stat`, `--summary`, `--dirstat` and so on) are about the first parent alone, with all files that are hits against that one. They stand in front of the raw lines here, and not behind them.
- **With `--first-parent`** the walk does not read the other parents, and it must not, as the order of the commits depends on what has been read. So their trees are looked up when such a merge is painted.
- **Beside a graph** git forgets the lines of the graph in front of some lines: `mode ...`, `Binary files differ`, and the names of `--name-only`. And with `-U0` it has them twice in others. The patch keeps the places where they go (`Painted.margins`).
- **In another order** (`-O`) the lists of the parents are still gone through in the order of the trees, and only what is shown in the end is sorted. So several copies of one file are no trouble here.

What surprised, each with a test or in the fuzzer:

- Nothing says that the last line of a file has no line break, and such a line is equal to one that has it.
- With `-U0`, lines that were lost at the end of a file make git count one line too few, so it prints `+3,18446744073709551615`. On Windows it is 4294967295.
- The text behind a hunk's head is cut after 40 letters, and lacks the last one even if it is short.
- `-w -b` is stricter about lost lines than `-w` alone, though not about the lines that are compared.
- Links and submodules go by the attribute of their path here, which they do nowhere else. `-a`, `-W`, `--word-diff`, `--submodule`, `--output-indicator-new` and the colours for blanks have no effect, `--relative` shows whole names, and git says nothing about too many files for renames.
- `-R` shows the file of the first parent as the result, beside that of the merge, as often as the merge has parents.

What is left to git: a file that a program converts, as git has to run that program in any case; a merge of more than 30 parents, for which git's bits run out; one where the lines that were lost make more than 200 million pairs; and the whole question with `-I`, where git ends at the first merge, or with a graph under paths or with `--simplify-by-decoration`. There git compares a merge with the parents that the graph gives it, and one that is left with a single parent is no merge any more.

### Other orders, other parents and graphs

`git log` shows commits by date. `--topo-order`, `--date-order` and `--author-date-order` promise that no commit comes before one of its children, and `--graph` needs that to draw its lines. All of them are done here: `src/order.blood` for the orders, `src/kin.blood` for the parents, `src/drawing.blood` for the lines. The first look, the direct way and the index all take their commits from the same walk, so none of them had to learn anything about orders.

**git has two ways to get such an order,** and so has this program, step by step the same. With generation numbers in a commit-graph it goes down bit by bit, always just far enough to know that the next commit has no child left. So `-n3 --topo-order` is as quick as `-n3`. Without them it has to list the whole history first. Where the list differs between the two ways it differs here as well: with `--first-parent` one of them counts the children by all parents and the other by the first, and where something is excluded in a history with odd dates only the one with numbers finds out about all of it.

**Without generation numbers all commits are needed before the first can be shown.** Here all cores read them out of the packs at once, 230 ms for the 83,000 commits of git's repository, where git takes 750. With an index they are known already.

**Under path limits a graph draws lines between the commits that are left,** so each parent gives way to the nearest of its ancestors that is shown. To find it git may look at commits that its walk has not come to yet, and what it looks at too early it sometimes never looks at again. With `--first-parent` it even asks for the parents of commits that it has not read, gets none, and leaves that branch out for good. All of that shows in the order, so it is done at the same moments here. A merge that is left with one parent is no merge any more: git compares it like any other commit, but with that parent, which may be another one than its first.

**The graph is about all commits of the walk, not only the hits.** So the lines go on underneath with each commit that is passed over, without being drawn, and where something was left out git prints a `...`. Whether there is a line to a parent is a question about the future: will it be shown? git answers it with what its walk knows by then, and since 2.56 it is two commits ahead, but only if `-n` allows for that many. So the question is asked at three moments here, and the answer is taken that fits the version and the number of hits so far.

**Three versions of the drawing** are in `src/drawing.blood`: before 2.56, 2.56, which moves a commit without parents to the right if the next one would seem to be its parent, and 2.98, which does that in fewer cases and puts a line right that runs into a merge from the right.

**A patch or `--stat` under a graph** is made as usual, and each of its lines gets the same margin, as by then the lines all go straight down. The table of `--stat` is as much narrower as the margin is wide. Before 2.54 git counted the invisible letters of the colours as well.

**When a commit is read matters as well.** Where something is excluded, git excludes the ancestors as far as it has read them. It reads a commit when it is named, but the one behind an annotated tag only when the turn of that tag has come. So `^main v1 topic -- f` and `^main v1^{} topic -- f` can show different commits, and here as well. And on which side of `A...B` a commit is, or from which name it was reached, is what is known at the moment when it is shown: with nothing excluded and dates that run backwards something else may come out later.

**Together with a filter for messages** (`src/hearing.blood`) it is not enough to leave out some of what a walk has given. git asks the filter about a commit before it gives it its parents, and about each of these parents once more, as a graph has a line only to one that will be shown: `git log --graph --author=X` draws stars with nothing between them where others have worked in between. And from 2.56 on it has to know the next two commits that pass before it draws one. So the walk itself knows of the filter here. It puts a commit that counts in every other way on a list, and waits when enough of them are on it. They are read on all cores, 8 at first and up to 4,096 in the end, and only those that pass are commits to the graph, to `--skip` and to `--boundary`.

- **Without path limits it makes no difference when the answer comes,** as the walk goes the same way whatever it is. The lines to the parents are drawn as if all of them passed, and those to others are taken back before anything is printed.
- **With path limits it does.** git looks for the parents of a commit at the moment when it shows it, and may come by others on the way that it then never looks at again. So there the walk waits for each answer, and what lies behind that commit along the first parents and is known to change something is read together with it.
- **Who wants three hits reads no more than they need.** An index knows who changed what, but not what the messages say. So the hits are found first, and the messages are read as far as the next hit that is to be drawn, and two more. Without a hit none is read.
- **A few commits are read on one core.** To wake the others for the 410 commits of a small repository takes as long as to read them.

| `-Serror --oneline`, no commit-graph | git | with an index | without |
|---|--:|--:|--:|
| a small one of 410 commits, `-n3 --graph --grep=fix` | 12 ms | 8 ms | 8 ms |
| express, the same | 37 ms | 8 ms | 13 ms |
| git, the same | 833 ms | 41 ms | 235 ms |
| git, `-n1 --graph --author=a` | 797 ms | 29 ms | 199 ms |
| git, `--graph --grep=fix`, until `head -5` is through | 873 ms | 77 ms | 296 ms |
| express, `--graph --author=a`, all hits | 529 ms | 39 ms | 155 ms |

**The marks beside a graph.** `--left-right` puts `<` or `>` in the place of the `*`. `-m` shows a merge once for each parent, and the second time the graph only has a margin for it. A file that is followed is looked for in the order in which the graph needs the commits, and the graph is about all of them, as git simplifies nothing then.

**What is left to git:** a graph of one side of `A...B` with `--first-parent` and a filter, as git stays in the column of a merge that the filter hides. Changed words beside a graph, as git begins some of their lines without the margin. The names of `--source` in another order with `--first-parent`, where git comes to parents that it has no name for. A merge that is the same as one parent under path limits is a commit with that parent alone for git, and `--sparse` and `--show-pulls` show it all the same, so with `--full-diff` or `--exit-code` it is searched: these go to git. With `--first-parent` git may read a commit while it waits in a queue as one that it knows nothing about. It is in the wrong place then, and hides others behind it, in a way that depends on how the queue is built, which has changed in 2.56. That takes a merge with three parents, or new commits that are not in the commit-graph yet. `--no-graph` after `--graph` goes to git because git asks a graph for its lines that it has given back: 2.46 may print until the disk is full.

git's repository, `-Serror`, three hits, without an index, on a quiet machine with 4 cores, the median of three:

| | git, no commit-graph | here | git, with one | here |
|---|---|---|---|---|
| `--topo-order` | 803 ms | 257 ms | 31 ms | 16 ms |
| `--date-order` | 862 ms | 246 ms | 78 ms | 29 ms |
| `--author-date-order` | 825 ms | 324 ms | 61 ms | 26 ms |
| `--graph --oneline` | 822 ms | 331 ms | 32 ms | 19 ms |
| `--graph --oneline --all` | 860 ms | 299 ms | 91 ms | 56 ms |
| `--graph -p` | 866 ms | 277 ms | 26 ms | 14 ms |
| `--topo-order -- revision.c` | 1,071 ms | 408 ms | 218 ms | 87 ms |
| `--full-history -- revision.c` | 867 ms | 579 ms | 695 ms | 506 ms |
| `--graph -- Documentation` | 1,489 ms | 1,218 ms | 26 ms | 20 ms |

### What commits hang on

`--ancestry-path`, `--simplify-merges`, `--simplify-by-decoration`, `--children` and `--boundary` are in `src/sides.blood`, a port of what git's `revision.c` does for them. They fall into two kinds.

**The first four need the whole list before anything is shown,** and so they do here: `Walk.step` makes the list as it does where something is excluded, and then it is changed or added to. The three ways to search take their commits from it as from any other walk. Without a commit-graph all cores read the commits out of the packs first. With an index `--children` and `--ancestry-path` are a few milliseconds of work.

- `--ancestry-path` keeps what leads to the commits that are excluded by name, or with `--ancestry-path=COMMIT` what leads to that one or comes from there. The second half of that is a mark that git hands down from commit to parent during the walk. If `COMMIT` is a tag, git marks the tag, and nobody hands that down, so the ancestors are missing. That is so here as well. If the same tag is a place to start from too, the mark does get through, and that is for git.
- `--simplify-merges` gives every commit its parents anew: each parent gives way to the nearest commit that changed something, and a merge loses the parents that are ancestors of others by now. Those are found in the history as it is after that, with git's own two ways, `Fork.independent` and `Fork.independent_by_number`. For that every commit has to be compared with every one of its parents. So where the history of some paths is simplified, a first walk that asks for no files finds out which commits there are, and all of them are compared at once on all cores. Merges whose sides part long before the first commit of a stretch lead far back. Without a commit-graph that means thousands of commits to read, and after a few the cores read ahead.
- `--simplify-by-decoration` is the same, except that a commit differs from its parents when a ref leads to it, whatever files it has. What `-S` compares then is one release with the one before. These comparisons are between trees that no index has anything about, so this is done by the first look, which goes to the very end here, and under paths by the direct way.
- `--children` prints who has a commit as a parent. git makes those lists before it looks for the parents to show, and the last one of the list comes first.

**`--boundary` adds to the end,** and where the end is depends on the hits. git marks the parents of each commit that its walk gives out, hit or not, and when the walk is over it shows those that were not given out themselves, if they are hits. With `-n3` the walk is over at the third hit, for these commits are not counted. So whoever searches says when that is (`Walk.close`), and then the commits at the edge are compared like all others. Going backwards they come first. Three things about that are easy to get wrong:

- **git knows nothing of what lies behind the last hit.** Its walk stands still there. Ours mostly has gone further by then, and has simplified commits that git has not touched, and replaced their parents. At the edge that shows. So the walk begins anew and goes up to that hit, which takes no time, as everything that it asks is known by then.
- **Filters do not count at the edge.** A merge that `--no-merges` leaves out is shown there, and so is a commit of somebody else than `--author` asks for, or one from before `--since`.
- **Beside a graph git is two commits ahead** since 2.56. When it asks for the next one and as many commits as are wanted are on their way already, it takes that for the end, hits or no hits, and does not go on when it turns out that they are none. So with `-n5` the walk ends two commits behind the third hit, and what is shown there can be more or less than five. With `-n1` and `-n2` only the first one or two commits are looked at, and that is left to git.

**What is left to git:** `--children` beside a graph, `--parents` or simplified merges, which git refuses. `--boundary` with `--source`, `--exit-code`, options that git prints for us, and `--full-diff` under paths. Merges against all parents (`-m`, `-c`) in a simplified history. A merge that loses all of its parents. `--boundary` with `--first-parent` and replaced parents, where git reads a commit for the first time when it shows another one, as the order at the edge depends on that. And `--ancestry-path` with nothing excluded, which is an error.

### Copies

With `-C`, `--find-copies` or `diff.renames = copies` a new file may be a copy of any file that the commit touches, and several may be copies of the same one. `-S` and `-G` look at pairs of versions, so the hits change with it, not only what is printed. `src/copies.blood` has what is different, and everything else is shared with renames.

- **A file that both sides have can be a source,** with what it was before the commit. So a commit can be a hit although every changed file has as many hits as before: a copy may lack the text. Its tally counts such files too (`Tally.both`, `Tally.held`). Most commits are still settled by the counts alone: a new file whose count none of the others had before is a hit whatever git pairs it with.
- **A name counts for less.** Without copies git looks first at files that kept their name. With copies it does not, but among equal files it prefers one that nobody has taken, and one that is gone comes before a better one that is still there, if it is among the best four.
- **The letters come last.** git counts how many pairs were made of a file, drops those that are no hits, and only then names the rest: the last one is the rename (`R`), those before it are copies (`C`). So when `-S` drops one of three, both others are copies and nothing says where the file went. Here a pair of a file that several were made of is searched once more to know that.
- **The index says nothing about copies.** It notes which commits have so many files that git may give up on renames, and that is not true for copies. How many files a list has is known too, and at most half of that squared are compared, so nearly all commits can still be passed over.

**`--find-copies-harder`, `-C -C`, or `-C` when the settings ask for copies already:** any file of the parent may be the source. Then every commit that brings a file needs the whole tree before it, and nobody can tell from the changed files whether it is a hit. So these are looked at as if they were to be printed, on all cores. Sizes and chunk counts of files are kept from one commit to the next (`Shelf`), as nearly all of them are the same. When there are too many, git looks at the changed ones alone and says so at the end, and so does this program.

Left to git: copies together with `-R`, with merges against one parent after the other (`-m`), or with options that only git prints and that change what it compares (`-M80%`, `-U1`), and copies of any file with `--relative`, `--exit-code` or anything that git has to print.

### A file that is followed

`--follow -- FILE` (`src/follow.blood`, `src/origin.blood`), also as `log.follow`. git does not simplify the history then: it opens the trees of every commit in the order of the walk, compares it with its first parent at one path, and where a commit brings the file, it compares that with all files of the parent. If one is alike, the path is another one from the next commit on, whatever branch that is on.

- **The commits come in stages** from the commit-graph, or from the packs, where they lie in a row in the order of a walk and all cores unpack them.
- **The filters say which of them may change the path.** The others are not opened. Without filters all cores compare the trees, only on the way to the path.
- **The results are gone through in order.** Where the name changes, what was compared behind that place is thrown away and compared again at the new one, with the filter for that name.
- **The search for the origin runs on all cores,** as most of it is unpacking files of about the same size. The scores are the same whoever finds them out, and then git's rules pick one in git's order. Whether a file is text for git only matters if it has a carriage return before a line break, so its attributes are only looked up then.
- **Which name counts depends on the version.** Before 2.56 and since 2.98 there is one name at a time for the whole walk. In between git keeps one for each commit and hands it on to the parents, and compares every merge with each of its parents for that, with a search for the origin wherever one of them lacks the file. Both are done here. `--follow=merges` of 2.98 is left to git.

Everything that goes to git for a single commit elsewhere sends the whole question to git here, as a git that is asked about one commit does not know which name the file had by then. That goes for files that a program converts, lines that depend on the locale, and whatever only git prints. So do patterns, `--full-history` and its like, `-R`, `--relative`, `--exit-code`, and options for merges.

Medians on the cloud machine with 4 cores, git 2.98.0, no index unless it says so. git's own repository has 83,000 commits, the TypeScript project's `HEAD` 25,000. "Filters" is a commit-graph with changed-path filters.

| | git | here |
|---|--:|--:|
| git, `-Sstrbuf_addf` with `diff.renames = copies`, all hits | 17.5 s | 1.86 s, with an index 156 ms |
| git, `-Sstatic -C -n3` | 138 ms | 31 ms |
| git, `-Sstatic -C -C -n3` | 755 ms | 226 ms |
| express, `-Srequire -C`, all hits | 521 ms | 92 ms, with an index 27 ms |
| express, `-Srequire -C -C`, all hits | 1.55 s | 169 ms, with an index 88 ms |
| a TypeScript project, `-Serror -C -C -n3` | 815 ms | 298 ms |
| git, `-Sstatic --follow -- builtin/log.c`, all hits | 2.04 s | 0.47 s |
| the same with filters | 1.30 s | 142 ms |
| the same with filters, git 2.56.1 | 8.95 s | 1.77 s |
| the same with filters, `-n1` | 25 ms | 6 ms |
| git, `--follow -n1` | 33 ms | 27 ms |
| a TypeScript project, `-Sreact --follow -n3 -- package.json` | 413 ms | 126 ms |
| the same with filters | 171 ms | 26 ms |
| express, `-Srequire --follow -- lib/router/index.js` | 69 ms | 37 ms |
| express, `-Srequire --follow -n3 -- lib/utils.js` | 5.7 ms | 6.1 ms |
| a repository of 410 commits, `--follow -- README.md` | 6.3 ms | 6.6 ms |

The last two are level: without a graph the few commits up to the last hit have to be unpacked here as well, and to wake the other cores for them takes about as long as it saves.

### Some lines of a file

`-L START,END:FILE` and `-L :NAME:FILE` together with `-S` or `-G` (`src/ranges.blood`, `src/trace.blood`, `src/excerpt.blood`). This is what git does with both:

- **The ranges** are read against the file as it is in the one commit that the question begins with. Patterns are basic ones and look behind the last range of the same file, a name goes from the line that begins a function to the next such line, and ranges that touch are one from then on.
- **The walk** is that of `--topo-order` over all commits, without simplifying any. Each commit says to its parents where the lines were in them: a plain diff without git's usual embellishments, in which a change that touches a range is replaced by what stood there before, and all others only move it up or down. Dates, people and messages have a say in what is shown, not in what becomes of the lines.
- **A merge** looks for the first parent that has the same in these lines, and hands everything on to that one alone. Without one all parents get what belongs to them. Where several children meet again, their ranges are joined. Such a merge is never shown, but `--skip` and `--reverse -n` count it.
- **A file that comes new** is compared with all files that went in that commit. If one is alike, the lines go on in that one. A file that moved is shown as a changed one with two names.
- **`-S` and `-G` look at whole files,** not only at the lines. A commit is shown if it has changed some of the lines and is a hit in one of the files that it has changed them in.
- **The patch** is git's usual one with so much context that the whole range is in it, and of that only what lies in the ranges.

That is so since git 2.55. Up to 2.53 `-S` and `-G` are only asked when a file comes new, so they can hide from git that it was moved, and every commit that changed a line is shown whatever they say. The patch is one of its own kind there, always with the whole range and without a line for the ids. 2.54 is halfway between both. And up to 2.51.0 git loses lines, goes on for ever or stops at an assertion if there are several ranges that touch something at the same time. All of this is done here as the git that is asked would do it, but for 2.53 and 2.54, which go to that git, since what was built between two releases calls itself like the last one. So do questions at which git may stop.

What is different here:

- **No walk as long as the lines are in one place.** Then there is one commit to go on with, and nobody has to know what else the history has in it. git puts all commits in order first. Only a merge that hands the lines to several parents makes the order matter, and the walk begins then.
- **The filters of the commit-graph** rule out most commits before their trees are opened.
- **Most versions of a file need no diff.** What is the same at the beginning and at the end of both is told by comparing bytes. If the lines are all in there, and no group of changed lines can slide into them, they have only moved.
- **All cores compare ahead,** along the line of first parents from the commit at hand, and find out on the way whether it is a hit. The first megabyte is for one core alone, as most questions are answered after that and waking the others takes as long. After that each stage is as long as all before it.
- **Only hits are painted,** and they are out as soon as they are known.

Medians on the cloud machine, both programs in turns (two or three runs in git's repository, 7 to 15 in the small ones), git 2.98.0, until the last byte and until the first one. "Filters" is a commit-graph with changed-path filters.

| | git | here |
|---|--:|--:|
| git, filters, `-L1,20:wt-status.c -Sstruct --oneline` | 186 / 143 ms | 70 / 44 ms |
| git, filters, `-L1,50:diff.c -Sreturn --oneline -s` | 429 / 129 ms | 177 / 75 ms |
| git, filters, `-L1,50:diff.c -Sreturn -n1` | 135 / 133 ms | 88 / 79 ms |
| git, filters, `-L:cmd_log:builtin/log.c -Sif -n3` | 62 / 8 ms | 33 / 5 ms |
| git, filters, `-L100,200:Makefile -Gtest --oneline` | 448 / 45 ms | 192 / 21 ms |
| git, no graph, `-L1,50:diff.c -Sreturn -n1` | 945 / 923 ms | 460 / 431 ms |
| git, no graph, `-L:cmd_log:builtin/log.c -Sif -n3` | 896 / 802 ms | 111 / 7 ms |
| git, no graph, `-L100,200:Makefile -Gtest --oneline` | 1,338 / 830 ms | 889 / 58 ms |
| express, no graph, `-L1,40:package.json -S2 --oneline -s` | 71 / 33 ms | 60 / 2.6 ms |
| a repository of 410 commits, `-L1,60:README.md -Sgit -n1` | 5.8 / 5.7 ms | 3.1 / 2.9 ms |
| the same, git 2.56.1, `-Sreturn -L:GraphLayer:src/bloom.blood -L1,10:src/bloom.blood --skip=2 -n4` | 6.5 / 6.2 ms | 7.8 / 7.0 ms |

The last one is a loss. In a small repository a few questions about a file that is not old take about a millisecond longer than git. To hand them over would cost more than that.

### Files that a program converts

Whether such a file is a hit and what `-p` shows of it are about the text that the program makes. `--stat`, `--raw`, the names, `--summary`, the ids and modes in the patch and which files moved are about the file as it is stored, and git runs nothing for them. The search has the texts by then, so they are put on the sheet beside the file (`Sheet.take_texts`), and no program runs for the printing. git runs it twice for each version that `-p` shows, once to search and once to print, and again the next time.

- **Such a text is never binary,** not even with a NUL in it, but the file may be, for `--stat` and for the search for renames. There `diff.NAME.binary` counts, and `diff.NAME.xfuncname` is about lines of the text.
- **The same content can have two texts,** when a file moved to a name with another program, or one that goes by the name. Then a patch has lines under `similarity index 100%`. When only the mode has changed, it has none.
- **A file that moved may be converted on one side only.** Then the other side is as it is stored, and if that is binary the patch says no more than that they differ.
- **Links and submodules are not converted,** also at a path with such an attribute.
- **git's own cache of texts** (`diff.NAME.cachetextconv`) is read and filled by the git that is asked for a text, and this program keeps its own beside it.

A history like express with a PDF in its 25 newest commits, and a program that takes 35 ms for it, medians in milliseconds:

| Search | git | Before | Now, the first time | Now, later |
|---|---|---|---|---|
| `-S -n1 -p` | 153 | 157 to 236 | 85 | 5.0 |
| `-S -n1 --stat` | 78 | 83 to 162 | 85 | 4.8 |
| `-S -n20 -p` | 2,998 | 3,017 to 3,813 | 812 | 16 |
| `-S -n20 --stat` | 1,503 | 1,520 to 2,315 | 804 | 17 |

"Before" is with the texts there and without them. Without an index the texts are forgotten at the end of the search, and every time is the first. One of these is git's, `-n1 --stat` the first time: git runs the program as often then, and here a second program has to start.

### In a pager

Whoever types `git log -S` by hand reads the answer in a pager, and git makes it look different there. It tells its own commands with `GIT_PAGER_IN_USE` that a pager reads what they print, and this program takes the same word. All that git 2.46 to 2.98 do with it in `git log`:

| Where | What changes |
|---|---|
| `color.c` | `auto` colours are on for a pipe, unless `color.pager` (or `pager.color`) is off or `TERM` is `dumb` or not set; Git for Windows sets it to `cygwin` itself. Whether they are `auto` at all is said by `--color` and `--no-color`, else by `color.diff`, else by `color.ui` |
| `builtin/log.c` | Short names of refs beside the commits, unless `log.decorate` or an option says otherwise. `auto` means the same for both |
| `date.c` | `--date=auto:X` and `log.date` are `X`, and not the usual dates |
| `pretty.c` | `%C(auto)`, `%C(red)` and `%Cred` show, `%h`, `%H`, `%d`, `%D` and `%(decorate)` have colours behind `%C(auto)`, and what `--grep`, `--author` and `--committer` have found in a message is marked |
| `diff.c`, `ws.c` | Patches, `--stat`, `--word-diff` and submodules in colour, blanks that should not be there are marked, `diff.colorMoved` counts |
| `graph.c` | `--graph` in colour |
| `git.c`, `column.c` | Nothing for `git log`: no second pager, and columns are for other commands |
| `parse.c` | Any number but 0 means yes, `0`, `no`, `off`, `false` and nothing mean no, and git stops at all else |

The width of a terminal has nothing to do with it: that comes from `COLUMNS`. On a terminal the program sets all this for itself, see [On a terminal](#on-a-terminal).

- **Headers, names, `--raw`, `--stat`** and formats are coloured where they are made (`src/pretty.blood`, `src/stat.blood`), with the colours of `color.diff.*`, `diff.color.*` and `color.decorate.*` (`src/colours.blood`).
- **A patch** is made as always, and then goes through `src/tint.blood`, one file at a time: the first letter of a line says what it is, and git's rules for blanks (`core.whitespace`, the attribute `whitespace`, `diff.wsErrorHighlight`) say what is marked in it. Which empty lines at the end of a file are new needs both versions, which are at hand there.
- **Lines that moved** have colours of their own with `diff.colorMoved`, see [Lines that moved](#lines-that-moved).
- `--color=always`, `color.ui=always` and `color.diff=always` come with it, pager or not.

Without the variable and without colours nothing of this runs. With it, the newest five hits of the common word, medians on the machine of the benchmark. "Handed over" is what the variable used to do:

| Repository | Shown | git | Handed over | Here | With an index |
|---|---|---|---|---|---|
| express | `--oneline` | 8.8 ms | 10 ms | 5.2 ms | 5.3 ms |
| express | `-p` | 10 ms | 13 ms | 6.1 ms | 6.6 ms |
| git | `--oneline` | 50 ms | 53 ms | 20 ms | 20 ms |
| git | `-p` | 92 ms | 93 ms | 25 ms | 26 ms |
| rust | `--oneline` | 107 ms | 112 ms | 38 ms | 42 ms |
| rust | `-p` | 109 ms | 111 ms | 42 ms | 45 ms |
| snapshots | `--oneline` | 1.0 s | 1.0 s | 34 ms | 34 ms |
| snapshots | `-p` | 1.2 s | 1.1 s | 391 ms | 381 ms |

A search without a limit has its first hit on the screen after 8 ms in git's repository, 13 with `-p`, where git takes 18 and 28. In express git is there first, after 4.0 and 4.5 ms against 4.6 and 5.8.

### Lines that moved

`--color-moved` and `diff.colorMoved` give other colours to lines that went in one place and came in another, `--color-moved-ws` says which of their blanks count (`src/moved.blood`). Many people have the setting, as the pager delta recommends it. The three versions of git do the same here.

git looks at all files of a commit together. So a patch stays without its colours until all of them are there (`Painted.plain`), and then whoever painted the commit gives them to it. Where several cores painted it in parts, the thread that prints does. Without the option or the setting none of this runs, and a commit in which lines only came, or only went, is done after a look at the first letters of its lines.

- **What git does.** All lines that went and came are remembered, and equal ones get the same number. A block begins at the first line that stands on the other side as well, and goes on for as long as the lines there are the same, in the same order. With fewer than twenty letters and digits in it the block does not count, and the next one begins at its second line. Two blocks that touch take turns with two colours.
- **The longest block.** git makes a list of all places where the first line stands on the other side, and crosses out those where the next one differs. For a thousand closing brackets that is a list of a thousand places, a thousand times, and where a block of them has too few letters it begins again a line further down. Here one place is followed to its end. A longer block has to hold the line that did not fit there, and most such lines stand in few places, so only those are looked at. A block that begins again a line further down keeps what is known of it.
- **Where very many lines are equal** (50 places looked at for each line of the commit), pairs of lines get numbers as well, then fours, eights and so on, for as long as some stand on both sides. The list for the most lines that fit has few places in it. A block that may be indented in another way needs the same numbers and the same step from one half to the other, so these lists are exact for `allow-indentation-change` too.

A commit of 100,000 lines, the best of two runs without an index, or of one where git takes seconds:

| Lines | git | Here |
|---|---|---|
| Functions that went to another file, in another order | 221 ms | 106 ms |
| The same with `allow-indentation-change` | 232 ms | 108 ms |
| JSON that is indented less, with `allow-indentation-change` | 38 ms | 23 ms |
| One line, 50,000 times | 6.7 s | 30 ms |
| Brackets at random | 17.8 s | 104 ms |
| Brackets at random, in and out, with `allow-indentation-change` (50,000 lines) | 4.3 s | 119 ms |
| Brackets in two patterns that never meet | 17.5 s | 1.8 s |
| 50,000 empty lines | stopped after 6 s | 23 ms |

What surprised, each with a test:

- `plain` marks a lone bracket, as the twenty letters do not count there. Letters beyond ASCII are none, and behind a NUL nothing is counted.
- A missing line break at the end of a file stands between two blocks.
- `no` in `--color-moved-ws` takes back what stands in front of it, and of several others the one counts that passes over most. `allow-indentation-change` goes with none of them.
- `--color-moved` alone means what the setting says, and only without one `zebra`. After `--color-moved=plain` it changes nothing.

With changed words (`--word-diff`), for a merge with `-c` or `--cc`, and for `-L` up to 2.53 git marks nothing.

### On a terminal

When stdout is a terminal, `src/pager.blood` does what git's `pager.c`, `color.c` and `builtin/log.c` do. Everywhere else one question is asked, whether it is one, and nothing changes.

- **The pager** is chosen in git's order: `--no-pager` and `--paginate`, `GIT_PAGER`, `pager.log`, `core.pager`, `PAGER`, and the one that git was built with: `less`, or `pager` on Debian, which is asked once and kept with git's version. The settings are read anyway, so no git is started for them. In those of a linked worktree and of an `includeIf "onbranch:"` git does not see a pager, or not in every version, so they are left to it. It gets git's `LESS=FRX` and `LV=-c`, `COLUMNS`, `GIT_PREFIX` and, where git sets it, `GIT_DIR`, begins at the top of the working tree, and runs in a shell only where git uses one.
- **Two threads.** The search runs on one of its own. The first one, the front, has the signals, the pager and the terminal, and never waits for the search. It hears of it through a channel of four pieces, so a search whose pager is full stops as one before a full pipe does. All of the search is as it was: it prints through a layer for `std.sys.Stdio` that passes everything on, and reads its variables from another that has the width and `GIT_PAGER_IN_USE` in it.
- **The pager begins with the first byte.** Until then the terminal is untouched, and git can still have it with all three streams, and start a pager of its own. An error is git's to print, so it looks as from git. An empty answer opens the pager all the same, as with git. If git has to take over halfway, the rest goes into the pager that runs.
- **stderr** goes to the pager as well if it is the same terminal, but not what git says before it starts one.
- **Leaving.** Every 3 ms, while nothing comes from the search, the front looks for a signal and whether the pager is gone. When it is, the program ends at once with the SIGPIPE that git gets, whatever the search is doing. The search gets up to 50 ms to take away an index that it was writing. A pager that is not known to read by itself (`gvim -` starts a second process and ends) is not taken for gone before the pipe breaks, as in git. After a Ctrl-C, SIGTERM, SIGQUIT or SIGHUP it closes the pipe, waits until the pager is left, and then ends by that signal, so no `less` reads from a terminal together with a shell. While git has the terminal its keys are git's, a signal that was sent to this program alone is passed on, and git's end is ours. All this is `std.sys.Signals`, `std.sys.IoChild` and `std.sys.Process.kill`, without FFI.
- **Without a pager** (`cat`, `-P`) `color.pager` has no say, as a terminal shows colours whatever it is.

- **The function in the README** only decides who answers, and calls behind its loop. When somebody presses Ctrl-Z, bash leaves the loop it is in and goes on behind it, so a call inside of one is followed by whatever comes next, and that was a second search on the same terminal. And it calls git with `exec` in a subshell without the function, which costs no more processes than `command git`: with `set -e`, Apple's bash 3.2 ends the shell when `command` fails, even behind an `if`.

A search on a terminal costs a thread, which is less than a millisecond, and its first hit waits for the pager to start: `less` takes 2 to 3 ms on Linux, where git has it running by then.

**On Windows** `less` and `sh` are not on the `PATH` outside of Git Bash. They are looked up beside git's own `git.exe`, in `usr/bin`, and these folders come first in the pager's `PATH`, as `git.exe` does it. If there is no `less`, the answer goes to the terminal as it is. Git Bash's own window gives its programs a pipe with a certain name in the place of a terminal, and to read that name takes a call that safe Blood has not. The shell knows, so the function in the README says it with `PICKAXE_TERMINAL=1`. It says nothing of stderr, so there a complaint of git's stands beside the pager and not in it. And git translates colours for a console that does not know them, which safe Blood can neither do nor find out: without a pager such a console shows the codes. Git Bash's window knows them. After a Ctrl-C a search there goes on in the background for as long as `less` is open, as it is not told that nobody reads.

### Changed words

`--word-diff` and `--color-words` were left to git at first, which then looks at all files of every hit once more. They are painted here now (`src/words.blood`). The patch is made as always, and its hunks are then read as git's `fn_out_consume` reads them: lines that went and lines that came are collected, and at the next line that both files have, the two texts are cut into words, compared like two files with a word on each line, and printed with marks. The comparison is the one that the lines go through, with the options that git gives it there and nowhere else: no context, no indent heuristic, always Myers.

What a word is comes from `--word-diff-regex`, else from the language that `.gitattributes` names for the old file, else for the new one, else from `diff.wordRegex`, and else it is what stands between blanks. git's own patterns for 28 languages are in `src/words_patterns.blood`, written by `tools/heads.mjs` from its sources, release by release. They run in the engine that `-G` uses. As in git, each search begins anew behind the word before, as if a line began there.

Oddities that are kept, all of them seen in git first:

| What | Example |
|---|---|
| A `diff.cpp.wordRegex` counts only where one byte is one character. In a locale for UTF-8 git puts its own pattern for the language over it. For drivers that git does not know a setting always counts | `LC_ALL=C.UTF-8` |
| A NUL ends the line that it is in: mark, colour and line break are not printed, and the next words follow at once. Lines that did not change are printed whole | `--text` |
| Nothing is said about a last line without a line break | |
| `--word-diff=color` and `--color-words` turn on all colours, those of the commit's header too, with or without a patch. `--word-diff` behind them keeps the colours as marks, and `--color-words` takes back the pattern of a `--word-diff-regex` before it | |
| `--stat` counts lines as ever, and `diff.colorMoved` finds nothing that moved | |
| `diff.suppressBlankEmpty` takes a blank from `--word-diff=porcelain` before 2.53, and none since | |

In a locale that may or may not be installed (`en_US.UTF-8`) a pattern is asked twice, once for UTF-8 and once for bytes, when the text has more than ASCII in it. The commit goes to git if the two cut it differently, and always where the locale is neither. For git's own patterns that is rare as long as the text is UTF-8: letters in Perl, and a sign behind a backslash or `?` in three others. A pattern with a reference to a group (`\1`), or with a range that ends beyond ASCII, sends the search to git.

### Trailers and notes

`%(trailers)` with its options is `src/trailers.blood`: which paragraph is a block (all of it trailers, or one that git made or the settings know and no more than three other lines for each), where the message ends (comments, scissors, `Conflicts:`), and `trailer.separators` and `trailer.NAME.key`. A setting that git warns about sends the search to git, and so does `core.commentChar=auto`. Behind a line that is no trailer git takes away all blanks at the end of what it has printed of this commit, with a `separator`; where that reaches back into the text before the placeholder the commit is left to it.

**Notes** (`git notes`) are read by `src/notebook.blood`, from `refs/notes/commits` or what `core.notesRef` names, from all refs that fit a `notes.displayRef`, and those behind `--notes=`. A ref leads to a tree whose files are called after the commits, and with many of them the first two digits are a folder. Like git this opens such a folder only when a commit that is shown may be in it. `--grep` searches the notes as well when they are shown, so for that all folders are opened first. `%N` is no placeholder at all when notes are off, and `--standard-notes` alone turns them off. For git are a ref that is named and not there, as it says so, a name that may mean another ref as well, two notes for one commit in different folders, and a note with a NUL.

### What the settings say

git reads more than a hundred settings for a `git log`, and stops at a value that it does not understand even where that has no say in the answer. So each of these is either understood here or left to git. A name that it does not know it passes over, and dotfiles are full of those: `diff.compactionHeuristic` was good for one version in 2016. Which names there are was looked up in the source of 2.98, so with a later git an unknown one in `diff`, `log`, `grep` or `feature` is asked about. A setting without a value means yes where the answer is yes or no, ends git where it is a text, and does not matter where `git log` never reads it, as with `[rebase] autosquash`.

- **Refs beside commits** (`src/refrules.blood`): `log.excludeDecoration`, which `scalar` sets, `log.initialDecorationSet`, `--decorate-refs`, `--decorate-refs-exclude` and `--clear-decorations`. They also say which refs count for `--simplify-by-decoration`. With any pattern at all the usual choice no longer holds: one that leaves out tags brings in `refs/notes` and `refs/prefetch`.
- **Submodules** (`src/modules.blood`): `diff.ignoreSubmodules`, `--ignore-submodules`, and `ignore` of a single one in `.gitmodules` or the settings. In a history only `all` makes a difference, and hardly anybody means that; `dirty`, which many have, is about what has not been committed. Where some are left out the walk still goes by them, as in git, and only what is searched and shown does not. The index has them all, so there the paths have a third state beside inside and outside: inside unless it is a submodule on both sides. A path where a file gave way to a submodule still counts.
- **Mailmaps** (`src/mailmaps.blood`): `.mailmap`, then `mailmap.blob` as far as it is `HEAD:PATH`, then `mailmap.file`, and the last one wins.
- **`log.diffMerges`** says what `-m` and `--diff-merges=on` mean, and nothing else. A value of `on` in it means the one before.
- **`log.showRoot=false`**: a commit without parents has no diff, just like a merge.
- **`core.bigFileThreshold`**: from that size on git takes a file for binary without a look into it, unless it has looked into it before, to see whether it was renamed. What it did before only git knows. So each commit with such a file is left to it alone, when `-G` or a patch is asked for and the file is a text. `-S` by itself does not care. Nor does anybody where the value is the usual 512 MB.
- **`i18n.commitEncoding`** does not matter once `i18n.logOutputEncoding` says UTF-8, in any of its spellings.

### The text after the second `@@`

It is the nearest line above a hunk that looks like the head of something, cut to 80 bytes (`src/heads.blood`). For a file without a language that is a line that begins with a letter, `_` or `$`. For the 28 languages of git's `userdiff.c`, and for `diff.NAME.xfuncname`, it is what a list of regular expressions says, the first that matches, and git shows their first group. git asks glibc for that line by line, which takes 0.07 to 1.7 µs for each, and most lines are no heads.

- **A table answers most lines.** From the automaton of a rule follows with which bytes a head can begin, and which can come after its blanks. A closing brace, a comment or an indented `x = 1` is refused after a look at one or two bytes.
- **The group is known from the pattern.** In nearly all patterns it begins after the blanks and ends with the match, so the table that finds the end of the match is all that runs. Only where a group is somewhere else is the way through the automaton followed as glibc does it: forwards, backwards to drop what leads nowhere, and forwards again with glibc's preferences (`src/regex_group.blood`).
- **Exceptions wait.** A line of a pattern that begins with `!` and may match anywhere is only asked once another line has found a head.
- **A rule is compiled when the first hunk of such a file is printed,** which takes about 0.1 ms.

| ns per line | glibc | Here |
|---|---|---|
| cpp, the C files of git | 679 | 11 |
| python | 255 | 20 |
| rust | 606 | 25 |
| java | 1,654 | 60 |
| perl | 267 | 39 |
| markdown | 67 | 10 |
| no language | 5 | 3 |

The patterns come from git's own history (`tools/heads.mjs`), with the releases that have them: bash and INI changed or came with 2.50, R with 2.51, Scheme with 2.55, Swift with 2.56. A git newer than the last one known here prints files with a language itself.

What was found on the way, and is left to git:

- **glibc's answer about a group can depend on the lines it was asked about before.** It keeps every set of nodes that it has seen, and finds some again without what they ask of the character on their left. So a pattern of the user's that has a group and a `\b`, `\<` or `^` in the middle is git's. The built-in ones have none.
- **It never comes back** from some patterns that repeat a group with several ways to be empty: `(a?|b|)*` and the line "b" hang git. Here the walk gives up after twice as many steps as there are nodes, and git may hang.
- **The locale** matters only for lines with characters beyond ASCII. With the name of a UTF-8 locale that may not be installed, both answers are worked out, and git is asked only if they differ. On macOS, and in a locale of another kind, such a line is git's if it could be a head at all. Ignoring case (Ada, CSS, Fortran, Fountain) is git's in Turkish, where `i` is not the small `I`.

`tools/heads_fuzz` compares all this with git's own `userdiff.c`, `xdiff-interface.c` and `xemit.c`: every line of git, rust and express under every driver, lines made from the patterns, and random patterns in both syntaxes.

## How it was compared with git

Everything below ran on the program before its move to Blood 0.0.25, 671,997 comparisons in all, nearly all of them with sizes drawn at random (see below). "Answered here" leaves out what was handed to git, where the only question is whether the hand-over is clean.

| What | Comparisons | Answered here | Wrong answers |
|---|---|---|---|
| Generated repositories, nearly every question with `-n1` to `-n60`, git 2.98.0 and 2.56.1 | 198,789 | 110,309 | 0 |
| Generated repositories, all kinds of questions, git 2.98.0, most of them with and without an index | 74,658 | 37,566 | 0 |
| Generated repositories, git 2.56.1 | 45,344 | 22,686 | 0 |
| Generated repositories of certain kinds: files that are cut, bytes like a model's, attributes that call them texts, converters, saved working trees | 90,407 | 44,653 | 0 |
| Attacks on the index: every table damaged, files cut, swapped, removed, not writable, eight processes at once, killed while saving, refs and objects changing underneath; a quarter of them with few hits wanted | 101,467 | 66,728 | 0 |
| The walk alone, both ways to search: tangled histories with odd dates, ranges, path limits and commit-graphs | 144,840 | 134,051 | 0 |
| Real repositories (express, git, rust, 3,000 snapshots), random texts, options and ranges | 4,311 | most | 0 |
| Real repositories, one file, folder or pattern, all ways to search | 4,885 | 4,455 | 0 |
| Texts across the cuts of large files, at the usual sizes | 360 | 360 | 0 |
| Converters that fail on some files, half of them the direct way | 3,000 | about 85% | 0 |
| Settings, owners of repositories, git's own cases for `-S` and `-G`, and setups that no generator reaches: `core.worktree`, submodules, odd refs, full disks, ... | 3,936 | most | 0 |

The program for Blood 0.0.25 had another 469,000 comparisons of the same kinds on Linux, in which every fuzzer that runs there took part, without a wrong answer. Longer runs on a second machine did find two, which the versions before gave as well: a branch with a letter beyond ASCII in its name was taken for a path when a file has that name, and a commit-graph that lacks its table of large dates was not noticed as damaged. Both are put right, with tests. Its parts were compared on their own once more: 42 million pairs of pattern and text, 42,000 line diffs and 8,900 sets of renames, with no difference either. Before all that, the second and third version had 2.3 and 1.2 million comparisons.

The search that begins at the newest commits has had 4.2 million comparisons of its own, on Linux, over five states of its code. The last of them, the one that was measured, had 1,080,000 without a wrong answer:

| What | Comparisons |
|---|---|
| Generated repositories: few hits, all kinds of questions, converters, saved working trees, missing objects | 302,674 |
| Commits whose files come, go and move, with the same number of hits on both sides | 78,480 |
| The walk, in three ways | 189,900 |
| Histories unlike the others, in six ways, and with an index that lacks the newest commits | 155,435 |
| Attacks on the index | 51,498 |
| Objects that are gone or damaged | 22,260 |
| Real repositories | 39,802 |
| Helpers that never come back, helpers that are always late, and a pipe that says nothing | 190,686 |
| The rest, among them the last round before the measurement | about 49,000 |

Before that, the fuzzers and reading the code again found seven mistakes in it, all put right with tests: paths written without `--` that were not passed on to the git that prints, a limit in time at old merges, attributes that cannot be read, complaints that were lost when nothing is found, and the three that are described below. Searches that seemed to stand still for some seconds turned out to be the machine: it happened to git as often.

**The patches** were compared in three ways, all with Blood 0.0.26 unless it says otherwise:

- **Whole histories.** `-G^` finds nearly every commit, so `pickaxe -G^ -p` prints all patches of a history and is one comparison with git. express whole, long ranges of git and rust, and git's own repository with its real `.gitattributes`: with `-U0` to `-U10`, `--stat`, `--raw`, `--no-renames`, all algorithms, `-z` and settings at random (`history.py`).
- **Hostile pairs of files** (`patches.py`): repeated, blank and indented lines for the sliding, few different lines, no newline at the end, CR, NUL, huge lines, names in other scripts and with quotes, in histories of hundreds of commits, so that each start of git compares thousands of them.
- **Lines that moved** (`moved.py`): blocks that go from one place to another, within a file and between files, and are indented, cut, doubled or broken up on the way. Most lines have few letters or none and many are equal. Each question goes to one of three gits.
- **Changed words** (`words.py`): lines whose words are changed, moved, joined and broken elsewhere, in files of the languages and with more than 60 patterns for a word, in ten installed locales and names of others. **Trailers and notes** (`trailers.py`): messages made of lines that are trailers, nearly are, belong to the line before, are comments or end the message, under settings at random. The general fuzzers draw some of both.
- **The parts against git's own code,** compiled in: 103,000 pairs of files against three versions of git and 316,000 more against the newest, in every algorithm, and 434 million lines under the patterns of 30 languages. Zero differences.
- **Dates against git's own code,** since they are read here: 8.1 million texts, as people type them, made of git's words in any order, or damaged, against git 2.98.0, 2.56.1 and 2.46.0, in all zones of the system and eleven odd values of `TZ`, at moments of which many are close to a change of the clocks. Another 5.1 million with the time functions of the C library of macOS, from Apple's published source, compiled in, and 1.3 million with a model of that of Windows (`tools/windows_time.c`), which was written from memory and is no proof. Zero differences. Of the usual forms 96% were settled here. `tools/fuzz/ages.py --git GIT` does the same with an installed git, for the systems themselves; there it has run only on Linux so far.

All fuzzers draw the new options now. The final program had 206,364 comparisons in its first 20 minutes, with four at a time, and 73,360 more questions that it handed to git cleanly: no wrong answer. 3,977 of them were whole histories or hostile pairs, with 802,000 commits and 2.1 million files. The seven states before it in this round had about 190,000.

**Then two readers went through the code beside git's,** and found in 40 minutes each what no fuzzer had drawn: prefixes that begin with a slash, which git takes for `/dev/null`; numbers with a leading zero, which are octal in its settings; a dozen settings where a value that makes no sense ends git; an attribute `diff=` without a name; attributes that only git's index has; the bars of a table so wide that git's numbers run over; damaged pack indexes and commit-graphs that ended this program. All of it goes to git now, or is right. Three faults were older than this round: with `-i -G` a text with an `i` in it had wrong answers in Turkish locales, where `i` and `I` are two letters; decorations were wrong where HEAD is a link of the file system or leads over a second symbolic ref; and a branch whose name leads over more than five others was not refused.

**The finished program was read once more,** by nine readers, each with a part of it and with inputs of their own, about 138,000 questions in all. Beside them git's own test scripts ran with a `git` that asks this program about every repository they make. That found two crashes and a number of wrong answers in odd corners, each with a case in `setups.py` or a unit test now:

- **New in the printing:** a commit that adds or takes away some 160 blank lines at one place ended the program, as a list was too short. An entry with an id of zeros, as an old mistake left them in some histories, had no content. A name that begins with a slash, a file that only changed its place in a tree out of order, and a text of more than 512 MB that moved were shown wrongly.
- **Older than the printing:** a ref that cannot be read gave way to an older one in `packed-refs`, so old commits were searched. `docs/gen** -diff` has crossed no folders since git 2.52, and here it did, so `-G` missed files. An alternate under two names made short ids longer. A colour in front of `%>>(5)` at the very beginning ended the program. When objects were packed at the wrong moment, the first hit could come twice. When git had taken over and the disk was full, the exit code was 0. And a `.gitmodules` at which git stops (`update = !command`) or that it complains about (a name with `..`) was passed over, and so was a tag that is wrong about what it names.
- **Words of git's that were missing** on stderr: about a second HEAD, a ref named like an id, alternates and attributes that are not there, and a setting that is out of use, `core.fsyncObjectFiles`.

The crash had passed all fuzzers because they compare many files in one process, and buffers that have grown for the others hide a list that is too short. `alone.py` asks for each commit in a process of its own and finds it within seconds, and the fuzzers of the parts begin with new buffers for every other pair. The program with all of that put right had 46,000 comparisons in its last eight minutes, 12,900 of them answered here in the repositories of git's scripts: no wrong answer. Its predecessors of the same hour, which differ from it in single rare cases, had more than 120,000.

**What was changed after that** is when the direct way is given up, where a stage ends, and what happens where only git's index knows a rule. The five states of it had about 750,000 comparisons, a third of the later ones with 16 threads and many with small sizes for the stages. The last one, which was measured, had 131,432 in 17 minutes, and 53,952 more questions that it handed over: no wrong answer. 2,075 of them were whole histories or hostile pairs, with 341,500 commits and 874,000 files.

`rules.py` was written for the last of these changes and found a wrong answer nobody had seen before: a submodule that came in a new folder, together with a hit in another file, was not noticed, as the first look does not open such a folder without need. Then rules that only git's index has were not asked for, and later hits could be wrong. Now a commit like that is remembered, and its folders are opened before the hit is printed, if git's index has a rule that the disk has not.

**Hits that git prints, and those that come backwards,** cannot be printed before all of them are known, and the direct way numbers them by their place among all commits that it has judged. A change to its stages, never published, judged them in two parts, and the numbers of the first were lost: no output at all, or the wrong commits, in 4 of 100 such searches under a path, where the commit-graph has filters. `few.py` came by it once in the first 26,000 comparisons, as it draws all of that together only now and then. Since then it has two more modes. `--under-paths` asks for nothing else and finds this fault 14 times in a minute, and `--stretch` asks for parts of the history that end soon, each with a full index and with its price changed.

**The version with all of that,** but for its last two changes, had 310,055 comparisons with all fuzzers, and 35,000 more from a reader with fresh eyes: no wrong answer. After the first of the two, which decides how far a way is, the fuzzers that turn the ways about had 142,191 more, some of them in a copy with a hundred branches off old commits (`limits.py --branches`), and after the second all setups 10,196 and the general ones about 14,600: none either. One difference on a terminal was git's own. Of a message in UTF-16 it prints what is left in its memory from the files before it, so `terminal.py` asks it again with its memory laid out in other ways.

**Hits with converted files** are printed here since then. `converters.py` draws them: seven programs that shout, cut, look at the name of the file, write a NUL or nothing, or fail; files that come, go, move, change their mode or their line ends or turn into links; and nearly every question prints something. 70,827 comparisons with git 2.98, 2.56.1 and 2.46.0, in 13,280 of which git stopped at a program that failed, and 1,090 more questions that were handed over: no wrong answer. Where nothing fails, a git was started for a hit in 116 of 1,479 searches that were watched, mostly for options that are git's. Six mistakes were planted. Four were found by the first 500 questions; for the others the files needed line ends that change on the way, and the programs something to say.

The generated repositories have merges, octopuses, renames, copies, mode changes, binary and empty files, odd names and encodings, submodules, symbolic links, equal and backwards dates, loose and packed objects, every kind of commit-graph with and without changed-path filters, saved working trees with every trap for a patch that we could think of, files large enough to be cut, and attributes, mailmaps and settings at random. Every size that decides which way the program takes has a switch, see below.

Two wrong answers were found on the way and put right, both with a test. With `-n` the search ended at enough hits, though `--author`, `--grep` or `--diff-filter` made git leave some of them out: `-n1 --author=...` could print nothing. The usual questions show that mistake about once in 4,700 comparisons, and those of `compare.py --few-hits`, where nearly every one has a limit, once in 3,400. And git's `%B` prints what is left over from earlier commits when one has no message at all. Once something was printed, git was asked about that commit alone, without the ones before it.

The first look at the newest commits had one more, before it was published. When all cores shared a commit and one of its folders could not be read, they went on with the files of the commit before it: now and then that was a hit which is none, or a crash. It takes a damaged repository and a commit with a lot in it. `damage.py` found it, and `setups.py` asks for it now.

And another one, also before it was published. A new folder in which nothing counts is remembered by its tree and not opened again at another path, unless a rule in `.gitattributes` had a say in that. This was forgotten for a file with a line that depends on the locale: where a rule said `-diff` it counted for nothing, and then the same folder at a path without such a rule was passed over, and with `-G` its commit was missing from the answer. It takes a locale that is not installed, a rule for one of the two paths and no pairing of files by git. `setups.py` asks for it, and in `settling.py` whole folders move more often now, with lines of that kind in them.

A third one of this kind, before it was published as well. Whether a file that came can be a hit, although others went, is decided by what those others hold, and that is listed once for all parts of a commit that several cores share. The list was called complete before it was made. A core that could not read one of these files, or was called off because a helper was faster, went on with the next part and half of the list, and took a file for a hit whose counterpart was missing from it. It takes a large commit in which files move. With a file that is gone it happened every time, where git stops with an error; in a repository with nothing wrong it could happen, but we did not get it to. `damage.py` did not see it, because it allowed everything that follows the place where git stops. Now all that is printed has to be the beginning of what git says about the same repository before it was damaged, and it finds the old mistake within a minute. `setups.py` asks for it, too.

On a disk that is full, git cannot convert a file and ends with an error before it prints anything. This program does too, but may have printed correct hits before. And where git writes an answer of less than 4 KB in one go at its very end, it finds other words for the full disk.

The parts were compared on their own as well: 13,446 random configurations with what `git config --list` says, and in the first version 6.8 million rendered commits, 1.9 million pairs of pattern and text, 387,000 line diffs and 150,000 sets of renames, each with git's code or with glibc. Zero differences.

git's own test scripts pass with `git log` replaced by this program, 28 of them, unchanged. `t4209-log-pickaxe.sh` is the one that matters: 48 of 48, with 30 of its searches answered here. The others hardly use `-S`. They show that the hand-over is clean.

What the comparisons found is worth more than their number. The order in which a tag's commits were read changes the answer in a history with odd dates. git can walk *further* with a path limit than without one. For `A...B` git reads commits ahead to find where the sides part, and that decides which side of a merge it follows under a path limit. `é?` makes a whole character optional in one locale and its last byte in another. A name whose commit is gone is not a file name, even if there is such a file. None of these would have shown on a well-kept repository, and the last three were in the first version, whose 890,000 comparisons had not met them.

To run it again: `patches.py`, `history.py`, `compare.py`, `index_attack.py`, `walks.py`, `limits.py`, `cuts.py`, `config_fuzz.py`, `leaving.py`, `setups.py`, `folders.py`, `converters.py`, `few.py`, `alone.py`, `settling.py`, `damage.py`, `readers.py`, `locales.py`, `rules.py`, `shapes.py`, `ways.py`, `words.py`, `trailers.py`, `messages.py`, `ages.py`, `following.py`, `names.py`, `bywords.py`, `states.py` and `upstream.py` in `tools/fuzz`. Each says how at its top.

### In a pager, compared

A part of the questions of `compare.py`, `few.py`, `patches.py` and `history.py` has `GIT_PAGER_IN_USE` with some value, a `TERM` or none, settings from `color.*`, `log.decorate`, `log.date`, `core.whitespace` and `diff.wsErrorHighlight`, attributes for blanks, and formats that switch between colours (`tools/fuzz/pager.py`). `FUZZ_PAGER=0.9` makes that nearly all of them. 229,000 comparisons with git 2.98, 2.56.1 and 2.46.0, 93,000 of them answered here and 17,000 of those in colour, had one difference, and that was older: `--stat` with two columns for the names, where git before 2.55 prints memory that is not its own.

Eleven mistakes were planted, one at a time. Eight were found within 75 seconds of asking. For the other three the questions had to become sharper first: a format with colours that another option had replaced, one setting under both of its names, an attribute beside the setting whose place it takes.

### Copies and followed files, compared

The scores were compared with git first, without any search: `tools/rename_fuzz.py` makes histories whose files move, are copied and change, and asks git for the pairs with `-M`, `-C` and `-C -C`, at several likenesses and limits. In 4,521 sets with files on both sides no pair was different. Then the searches: `settling.py --copies` for commits of any kind and `following.py` for files that move on branches that are merged again, both with git 2.98, 2.56.1 and 2.46.0, and `limits.py --follow` for the files of real repositories.

Thirteen mistakes were planted, one at a time: a used source preferred, letters given before `-S` had its say, what a file held before the commit forgotten, the index trusted about copies, folders left closed, one name for all commits in git 2.56, the old filter kept under a new name, nothing compared again after a move, the most alike file taken before one that is gone, carriage returns without a look at the attributes, and three in the search among all files. Twelve were found within 50 seconds of asking. For the other one the questions had to become sharper: a copy without the text, of a file that changes in the same commit and keeps it.

### Some lines of a file, compared

`lines.py` builds files that look like programs, whose lines move, come, go and are doubled, on branches that are merged hunk by hunk. Files get other names, come back, become empty, lose their last line break or get carriage returns. It draws ranges that fit these files most of the time, together with other options, and asks git 2.98, 2.56.1 and 2.46.0, and also 2.55, 2.52 and 2.50.1, since what git shows has changed in between. More than half of the questions go to git, most of them because git itself stops at them. It found four faults that are mended: a path that begins with a colon after the file was moved, `-G` with a binary file, a patch that an old git does not get out because it stops at an assertion, and a warning of an old git about `diff.renameLimit`.

Five mistakes were planted, one at a time: a change at the beginning of a range that does not move it, a change that is said never to reach into the lines behind it, ranges of two children that are not joined, lines that went and are kept for a later range, and a change in two ranges shown in one for an old git. Four were found within 1,000 comparisons. The second one came up once in 9,654, so a unit test holds the quick comparison of bytes against the diff now, for 4,000 pairs of files with every range in them, and finds it at once.

### On a terminal, compared

`terminal.py` gives git and this program a pseudo terminal each, with the same size, settings, variables, pager, arguments and keys, and compares bytes, stderr and exit codes, which processes are left and the state of the terminal. The finished program had 18,012 such comparisons with git 2.98, 2.56.1 and 2.46.0, 8,113 of them answered here, and a part of them typed into bash 5.2, bash 3.2 and zsh with the function of the README: nothing that is not in the list of differences below. In 2,439 of them somebody pressed Ctrl-C, Ctrl-\ or `q` at any moment, or sent a SIGTERM or SIGHUP. No process was left, except where git leaves the same one (Ctrl-\ ends the shell between git and its `less`), and the terminal was always as before. 134 more times the shell was a real one with job control, for Ctrl-Z and `fg`. The states before it had 42,695 more.

git compared with itself in the same way shows no difference but for the bell of `less` and what a partial clone fetches, so little of this is chance. Thirteen mistakes were planted in `src/pager.blood`, and twelve were found within half a minute each. The last one, an empty name taken for a pager, ends in a hand-over that prints the same, and a unit test has it. The old function of the README fails at the first Ctrl-Z. A reader beside git's code then found what nobody had drawn: Debian's built-in pager, settings of a linked worktree, a pager that starts a second process, `set -e` in bash 3.2 and an index left half written.

### Reflogs, compared

`reflogs.py` writes reflogs as people and programs leave them: commits, amends, rebases, resets and entries that name the same commit again, times that go backwards or are the same, messages in other encodings or without a tab, entries whose commit is gone, lines that are damaged, logs without a ref and refs without a log. `compare.py --reflogs` asks nearly all questions about those, and the usual run does it for a part of its repositories. About 183,000 comparisons with git 2.98.0, 2.56.1 and 2.46.0 went along with the writing, about half of them answered here. They found two crashes, names in front of `-g` that counted, a hit that only git can judge and that was not printed, a warning about a name with two meanings that was missing, and one mistake that was there before: a loose object whose id differs from another one's in a single letter was taken for that one. The finished state had 26,633 more, 13,358 of them answered here, and no wrong answer. Neither was there one in 452 questions about express, git, a TypeScript project and rust with logs of 3,000 entries, in the setups, or where git's own scripts about reflogs call `git log`: 1,520 searches of `upstream.py suite --shadow`.

Nine mistakes were planted, one at a time, and each was found within 40 seconds. One of them, `--since` at the very second of an entry, got through the first 4,000 comparisons, and was found after more questions had a text that nearly every entry matches.

### Names and limits, compared

`names.py` names commits in every way, in repositories where somebody has worked: with the times of commits and entries to the second, in reflogs whose old entries are gone or that have gaps, in linked worktrees, with names that mean two things or are files as well. `compare.py --names` and `walks.py --names` put such names and `--no-walk`, `--reflog`, `--max-age` and the like into their own questions. The finished state, together with the other parts of this version, had 36,299 comparisons that were answered here, with git 2.98.0, 2.56.1 and 2.46.0. One was wrong: `-L` beside a tag that leads to a tree, where git stops. Such searches are for git now. `bases.py` asked git's own code about 14,250 command lines, which commits they name, with which flags, and what has been read by then: no difference. `bywords.py` asks the C library about patterns for messages, 213,440 pairs without a difference, once those with a `^` or `$` in the middle were for git.

Four mistakes were planted, one at a time. An entry of the very second that was asked for and an old entry that says where the branch was before were found within ten seconds, the refs in the wrong order within half a minute, and what git has read while it looked for a message, and that was not noted, after 50 seconds of `walks.py --names`. All four got through the first 25 seconds of the first questions, and so those have the times of real entries now, reflogs that have lost their old ones, and more commits of the same second.

### Filters, ranges and orders, compared

Each new part got a generator of its own that asks for hardly anything else: `messages.py` for people, messages and letters, with mailmaps, encodings, notes and patterns in all four syntaxes; `walks.py` for ranges, sides and merge bases in tangled histories with odd dates, tags, tags of tags and commits named twice; `orders.py` for graphs, other orders and other parents in any of them; `ages.py` for dates. They all ask git 2.98, 2.56.1 and 2.46.0, with every way of the program forced now and then, and with its sizes drawn anew. The version after them had 540,853 comparisons with all fuzzers, and the final program 753,868, of which it answered 468,479 itself. Two differed, both for a message in UTF-16, of which git prints memory that it never set, something else each time. The states before it had four and a half million more, and what those found is told below.

**git's own scripts** ran twice. 38 of them, as before, with a `git` that hands `git log` to this program: none fails because of it. But few of their calls have a `-S`. So `upstream.py suite --shadow` runs any script with git alone, and whenever it calls `git log` both programs are asked the same with `-G.`, `-Se`, `-Sthree` and `--pickaxe-all` added, in that repository and at that moment. What the scripts set up is worth more than what they ask: 171 scripts gave 28,549 comparisons, and the only differences are a damaged multi-pack-index, at which git stops and which this program never reads, and a damaged commit-graph, about which git says a word on stderr before it goes on without it.

**Three readers** saw only the code and git's sources, each for the parts of others, and found 19 faults with an example for each: commits behind an annotated tag, which git reads later than others; a side of `A...B` that is learnt after a commit was shown; `--sparse --skip`, where commits count that change nothing; `git log -Sx --diff-filter=D*`; a `packed-refs` with a name twice, or out of order; a worktree whose folder is gone. All are mended or left to git, and are cases in `setups.py`. Generators that had passed 300,000 comparisons before that were given the same material, and found twelve more of the kind.

**37 mistakes were planted,** one at a time, in the filters, the walks, the letters, the batches, the first look and the settings behind `-c`. The first questions found 23, most of them within half a minute. For seven the questions had to become sharper first. One can only be met in real repositories, where `few.py` asks for a few hits, three need a repository made by hand, which `setups.py` has, and one readers that leave, see below. One is none: the look goes on for longer than it has to, and prints the same. And one was not found in 200 seconds of `few.py`: of a batch that is judged in parts only the blocks for the first part are read. It needs a large index, a common text and more than sixteen commits for the hits that are wanted, and nothing here draws that often.

**Any two options have to meet.** Each option used to be drawn with a chance of its own, a small one for a rare option. Two rare ones then come together once in 10,000 questions, and together with `-n` hardly ever. That hid two wrong answers until the last day, and both were of the same kind: a hit was counted for `-n` that `--diff-filter` dropped afterwards, once beside a file that a program converts, and once with `diff.colorMoved`, where git prints the hits. `pairs.py` draws from sixteen kinds of options and settings, each kind as often as any other and each option in it as well. It finds both within a minute, and `converters.py` draws settings of the repository on the command line now.

**The last hours** were for how long the first look goes on and where a batch ends, and the code around it had five wrong answers more. Every one took three or four things together. `--full-diff` under a path was new in the look, which handed on the files under the paths where all count, and with `--reverse` it printed the hits before a commit that it could not settle, although they are the end of the answer; a reader found the second one, and `limits.py --full-diff` draws both now. `%S` with `--first-parent --graph` was the other half of a condition that a reader had made us write for `--topo-order`, and came up once in 310,000 comparisons. And with commit dates beyond the year 2514 git writes generation numbers that contradict the parents, by which a commit is ready twice in an order of lines. git remembers that it has shown it. The last one needed `--graph`, `--find-copies-harder`, a path with a wildcard and a merge that brings a new folder, and came up once in a million comparisons: a graph takes a merge that is the same as its second parent for a commit with that parent alone, and the look went through the files of the first one for copies. That is for git now.

**A patch for speed came from outside and was right in every row it was made for.** In every other repository it ended with a crash when a search with an index had no hits, because it asked for lists that are only loaded for hits. The script that timed it had looked at the output, which was empty either way, and not at the exit code. It does now. Another reader then found what no comparison shows, as the answers were right: the search that ended every batch early, and an index that was damaged and never written anew, because git ended the answer each time.

**An index that is saved for a reader who left** could be wrong without anybody seeing it for weeks. So it is not only asked but read: `index_check.py` knows the files of the index, takes nothing from the program, and holds each claim in them against git, from the changed files of a commit to the lines that a version adds. `leaving.py` grows small histories, lets readers go away after a few bytes of a search, and does that with every index that comes of it. 2,861 indexes were read, more than half of them with commits still missing, and 31,300 answers that built on them compared: none wrong. That the last batch was judged to its end is one condition in one line. Without it the tool has a wrong index after 13 seconds. On a terminal there was a wrong answer all the same: the write that knows no signal is an operation of its own, and the layer that feeds the pager had only the usual one, so a search that wrote an index printed past the pager. `terminal.py` had it after a minute.

**One bit in git's own index** came up after some three million comparisons. git reads `.git/index` as soon as it meets a submodule, and when that file is damaged it ends there, in the middle of a history. This program read the names in it, and did not mind a flag that nobody knows, a name of another length than the entry says, or a part that git has to understand. `staged.py` changes every byte of that file in turn, three times and in all three versions of the format, and asks both programs each time: 113 of 9,300 answers were different, and now none is, with three versions of git. The published version has that gap, too. And the first try of that tool had no differences at all, as its repository was one that the program leaves to git. It counts that as a failure now.

And one run said "no difference" and had compared nothing: started without a path to a new git, `few.py` and `converters.py` found the old one of the system, to which this program leaves everything. That is a failure now.

**Seven parts were written at the same time,** by seven agents, each in its own copy of the program and with its own questions: graphs and parents with a filter for messages, lines that moved, marks for what a filter has found, names and limits, settings, merges beside all of their parents, and the syntax of Perl. Each had more than 20,000 comparisons without a difference before it came back. Put together they had a fault that none of them had alone: two had taken in `--root`, and the one that came first did not know that a setting could have made it mean something. `states.py` found it within a minute. Then the fuzzers ran on all of it with what is new drawn ten times as often, and **three readers** who had seen none of it went through it beside git's sources for 40 minutes each. They had 13 findings, nearly all where two things meet: an option that takes back a setting, and the git that is asked to print one commit and knows the setting alone; the mailmap, and notes behind the message; `%S` in `format.pretty` and not in `--format`; a merge that names the same parent twice, beside a graph. Some were older than these parts: with `-F` git makes a pattern of the text itself, which goes wrong when it begins with `^*`, or has a `\E` in it where the library of Perl does the work, as `C:\Example` has. Such a text is for git now. All 13 are cases in `setups.py`. At the same time the fuzzers ran on a Mac with other questions, and found five faults that had not come up here, two of them with `--no-walk` and an order. That goes to git as a whole since then.

**The last day** was for speed again, and each of its changes was read once more by somebody else. Nothing is converted behind the last hit that is wanted: a commit that looked like that one could be taken back, as git takes a file above `core.bigFileThreshold` for binary, and then the next hit was missing. Reading showed it, not running. `wanted.py` asks for nothing else now: 12 of its first 939 comparisons were wrong, and none since. A walk that lists few files ahead had its number, 64, in the code, and no random history has commits that large, so that is a size like the others now, and every generator sets it to 1. `damage.py` then found that a name like `HEAD~14` may lead to an object that is no commit any more, which ended in an empty answer. And a **reader** who had seen nothing of all that found no mistake in the last changes, but four older ones, each where a program converts files. The worst was that `-L` went by the file as it is stored, so hits were missing that only the converted text has. `lines.py` had such programs, but asked for no word that they make.

**Graphs and parents with a filter for messages** have `walks.py --filters --orders`: every question asks for a graph, other parents or another order, and for some of the messages, which leaves many, few or none of the commits. It found two faults in the first 90,000 comparisons, both in histories whose dates run backwards: a walk that had stopped to wait for a message in the middle of a step went on at another place, and a commit was shown with a parent that git had replaced by then. A unit test now goes through 1,500 small random histories and holds a walk that waits at every commit, and lets all of them in, against one that never asks. It finds the first of these at once. Of six mistakes that were planted, one at a time, four were found within 5,000 comparisons. Not to wait where the next step depends on the answer was not, in 9,000, until a third of the questions were about first parents under paths, and then it took 1,700. And an exit code that goes by a commit which the filter leaves out took a run in the way with the index alone.

### Settings and states of a repository, compared

`states.py` puts into the random repositories of `gen_repo.py` what those do not have: trees of notes in folders of every depth, with files in them that are none, refs that nobody has heard of, a `.gitmodules` that leaves submodules out, and mailmaps in three places. Every question has settings of its own, in a file, behind `-c` or in the environment, and the option that a setting is about stands beside it more often than chance would have it. The final program had 68,215 comparisons of its own answers with git 2.98, 2.56.1 and 2.46.0 there, and 16,308 with all cases of `setups.py`. The only difference was a repository that lacks a tree, at which git stops and which nothing here needed, see "Differences". The last three mistakes that it found took some 12,000 comparisons: a symbolic link whose target is longer than `core.bigFileThreshold`, which git takes for binary like any file; a file that a program converts, listed behind a submodule that is left out; and `diff.dirstat` given twice, where git applies one value on top of the other.

Ten mistakes were planted in this part. Seven were found within 20 seconds. Three were not in two and a half minutes, although the cases made by hand had them: that `on` in `log.diffMerges` means the value before it, that a filter for messages has to wait for the notes, and which of two mailmaps wins. Each needs a setting, an option and a fitting text at once. Since the draws know what belongs together these take 45, 2 and 19 seconds.

### Patterns of Perl and signatures, compared

**`tools/perl_fuzz`** links the library itself and asks it about random patterns and lines in every way in which a git could: for bytes, for UTF-8 with and without the letters of Unicode, with five ends of a line, with and without machine code. Of our answers each must be that of all these, and where the library gives up there may be none. That was done with PCRE2 10.30 and the 15 versions from 10.34 to 10.48, as nobody knows which one a git has. It found four mistakes of the library in some of these ways (`\S` in machine code, `[[:print:]\s]`, `[\W[:digit:]]`, `[[:upper:]]` without regard to the case), and one of ours: `[:digit:]` with one bracket is an error and no set of letters.

It did not see that many versions lose whole matches, in patterns as common as `(fixes|fix).*\d`. The random patterns were made of single letters, and so were the lines, and that `ab` stood in front of `a` in a group, right before a `.*`, and the line had just that, was too rare. `driver everyday` makes patterns out of words and their forms, a few digits and something optional, and the lines out of the pattern: what it matches, with a letter taken out or twice. That finds each of the first four mistakes within a few thousand patterns. `messages.py` draws such patterns as well, and its messages have these words.

`driver around` does the same for patterns that look around, and the other two draw some of them as well. It found the fifth mistake after more than 100,000 patterns, and since what is looked for is often the very text that stands beside it, within 6,000. It also found that PCRE2 10.30 without machine code goes back into what it has found ahead. Where this program forgot that the line may end before all of something has come that must not, or may begin in the middle of it, each run of 4,000 patterns showed that hundreds of times.

`driver risky` draws patterns with choices and repetitions, and lines with a match behind others that nearly are one. It was made for the question which matches are safe, and first of all it found the sixth mistake, which only PCRE2 10.37 and 10.38 make: until then `(\w+ x)|b` was said to be in "ab" there, where git does not find it. Where this program forgot to ask whether an `x*` had been tried before, 6,000 such patterns showed 63 wrong answers with 10.42 and 749 with 10.35; without the rule about the first alternative it was 520 with 10.48. That an alternative counts for twelve characters and not for two it did not notice: on this machine the library looks for two characters alone, and prefers those that no choice has a say in. With the code as it was after that, 128 runs over the 16 versions, 1,428,000 patterns and 129 million answers that say yes or no were all right.

`driver spelt` writes its patterns in other words where it can, and draws some 190 more forms, right and wrong. It found that `\h{2}` is lost behind a choice for bytes, and after 300,000 patterns that the library takes `\S` and `\h` for disjoint. That needs the one character that is both, so since then `driver pairs` asks about each kind of character behind a repetition of each other one, on all lines of two characters: without the rule for it a quarter of these had 1,229 wrong answers, and with it none had any, in all 16 versions. Of 699,000 random patterns since, half of them in other words, all 55 million answers were right. Where this program forgot that quotes go on, 3,000 patterns showed it 221 times, and 86 times that `\Z` may stand in front of a carriage return. `messages.py` compared 115,000 searches with these words among its patterns, more than a third of them in colours. What it found was something else: with `--exit-code` and matches that only git can mark the code was 0.

**`messages.py`** draws `-P` for a third of its questions and is run with a git that has the library and with others that lack it. It found what the library alone cannot show: git stops at a line that is too much for it behind a line that matches, when there is an `--author` as well.

**`signed.py`** signs with gpg and ssh-keygen where they are there, by keys that are trusted, unknown, run out or gone, and makes up everything else: text that was changed, tags of merges, two signatures, commits without a committer, odd settings. It found a name that is no UTF-8 in what gpg says, complaints that were printed twice, the place of a signature in a graph, and two gpgsm that disturb each other. For a third of the questions both streams are the same pipe, file or terminal. That showed complaints in the wrong place, and a warning about the settings that came at the end and not first.

### Merges beside all of their parents, compared

In most histories hardly any merge has a file that is like that of no parent, so `joined.py` makes them: it keeps each line of a file with its place in the first version, and merges two to 33 sides as people do, with lines of one side, of both, and new ones, with files that are new, gone, moved or something else on one side or in the merge alone. Its questions have every option that changes such a patch or must not change it, a graph beside it, and another order of files. More than 160,000 comparisons with git 2.98, 2.56.1 and 2.46.0 found three mistakes of ours on the way, the last 100,000 none. Two were about parents: with `--first-parent` nobody had read the others, and a graph under paths gives a merge other parents than it has. The third was a note about a missing line break that git makes and then drops. 12,355 merges of six real repositories had no difference either, and 1,686 of them showed something of their own. git's own tests `t4013`, `t4038`, `t4048` and `t4057` are asked as searches by `upstream.py suite --shadow`. Six mistakes were planted, and the fuzzer found each within a minute: five in 8 to 31 seconds, and the one about `-w -b` only when that pair was drawn more often.

### Why 2.3 million comparisons did not see a wrong answer

The second version could miss a text that lies across the cut between two slices of a big record. The slices overlapped by two bytes, enough for a run of three, but a question asks *one* column for *all* runs of a text. 2,346,181 comparisons had passed. Three things hid it, and each had to go:

- **No generated file was ever cut.** Tests could make a record count as big from 50 bytes on, but the slices stayed at 256 KB. Now all such numbers are in one place, `src/sizes.blood`, and each can be set from outside. The fuzzers draw them anew for half of the repositories with every question, so that an index is also read with other sizes than it was written with. Only numbers that are git's own, such as its limits for renames and diffs, have no switch, and neither do those that only say how much work a core takes at a time.
- **The filler had every run.** The unit test used random letters. A slice of them has nearly all runs of three letters by chance, so a column that lacks some is not noticed. Files of one repeated letter, and files like models, are generated now.
- **Nobody asked at the cuts.** With small sizes and the right files, the old mistake still survived 3,000 comparisons. Now a part of the questions takes its text from around the places where something may be cut.

With all three, the old mistake put back into the program shows about once in 3,000 comparisons, and in `cuts.py`, which does the same at the usual sizes in large files, with one text in four. Five other mistakes were planted in the new parts, one at a time, and the questions were extended until each was found.

The switches found another fault at once, older than all of this: when the direct way gave up while it compared everything ahead, because too many commits change the folder, the search could end in a crash instead of taking the way with the index. At the usual sizes we did not get it to happen.

## Differences from the original

- **The pager starts with the first byte of the answer** and not before the search. So a Ctrl-C before the first hit ends the program at once, where git first waits for somebody to leave an empty `less`.
- **A pager that ends before it has read everything** (`head -n 4`, or `q` in `less`). git ends with a SIGPIPE, 141 in a shell, if it had something left to write by then, and with 0 if not. The hits come at another pace here, so with a short answer it may be the other of the two. After `q` git searches on until the next hit, and here the search ends at once, with 141.
- **The pager's variables** are git's except for two: `PATH` and `GIT_EXEC_PATH` have the folder of git's own programs there, which only git knows. On Windows it also gets no `TMPDIR`, `MSYSTEM` and `PLINK_PROTOCOL`.
- **A caller that ignores Ctrl-C** (`trap '' INT`). git without a pager goes on then, and this program ends.
- **A repository that lacks objects.** git stops with an error as soon as it wants a missing one. The same goes for one that is damaged. Here the search goes on if nothing needs it, or if the index has seen it before, and may have printed more than git when it stops.
- **Damage that nobody asked about.** A `packed-refs` of more than 100 KB with a broken line ends git, and here it is only noticed when all refs are read. With `--glob` and, before 2.54, `--branches=...` it also complains about every ref that leads to a missing object, and here only about those that begin like the pattern. In a tree whose entries are not in order, which only a broken tool writes, git stops at the first name that lies behind all path limits, and may miss a file that this program finds.
- **A large binary file that is damaged behind its first 8000 bytes.** git unpacks the whole file to see whether it is binary, unless an attribute says so, and stops at the damage. `-G` unpacks no more than those bytes here, sees a NUL, and passes over the file, as it does with an index that knows it.
- **A text of more than 512 MB that moved.** git goes by the size when it calls such a file binary, but not after it has unpacked it to find out where it came from. What is shown of such a commit is left to git, but if nothing else in it is a hit for `-G`, it is not found.
- **Complaints about `.gitattributes`.** git warns on stderr about a line it does not like in any such file next to a changed file, and about a file that does not open or is a link. Here only the files that could change the answer are read, and if there is something to say about one of those, git takes over.
- **What gpg says of itself.** Before it checks a signature it may have to make its files, or to go through its table of whom to trust after a new key. git shows what it says of that as if it were about the commit, and only the first time. Here the signature is checked again then, and what is shown is what git shows from the second time on. Where git prints the whole answer that stays as it is. Otherwise a git that has to take over halfway would say something else than what has been printed.
- **A line that is too much for the library of Perl** (see "Filters for messages, people and letters") ends git, whatever commit it is in. With an index the hits are found first and only their messages are read, so if the line is in another commit, the answer is there all the same.
- **One file or terminal for both streams** (`> file 2>&1`) when git dies halfway. What it died of stands there in front of what it had not written yet, and here behind it. And when git has to take over halfway on a terminal without a pager, what it complains of from there on comes at the end.
- **A program for `core.fsmonitor` that does not start.** With submodules in the history git reads its index and may start that program, and says on stderr that it could not. Here it is never started, as nothing in the answer depends on it.
- **A reader that goes away before the search ends** (`| head -1`, on Linux). git finds out when it prints the next hit, and ends with a SIGPIPE, which a shell shows as 141, or with 0 when there is no other hit. Here the search stops as soon as it sees that nobody reads, so it does not know which of the two it would have been, and ends with 0. That shows in a script with `pipefail`. What was printed is the same.
- **A program that converts files and looks at more than the file.** Its texts are kept, so one whose answer depends on the time, on variables such as `COLUMNS`, or on another file is not asked again when those change. git asks it for each file each time, unless `diff.*.cachetextconv` is set. And one that prints the name of what it reads (`wc -c`, `exiftool`) says something new of the same file each time, as git gives it a temporary file with another name. So for git a file that has only moved is changed by that: `-G` finds it, and its patch shows two of those names. Here the two texts are one and the same. And if a program fails and names its file, git may have given it the one in the working tree, where that is the same version, and here it always is a temporary one, so the message has another name.
- **A converter that fails for a file of a merge,** with `-c` or `--cc`. git converts every file that differs from any of the parents before it says anything, and ends with an error. Here only files that differ from all parents are looked at, as no other can be shown, so the merge is printed and the exit code is 0.
- **Less than three columns for the names beside `--stat`** (`--stat=80,2`, `diff.statNameWidth=1`) in git 2.46, and no longer in 2.50. It reads behind the end of the name then and prints what it finds there, something else in each run. Here such a name is nothing but its three dots.
- **A `.gitattributes` whose path is too long for Windows.** With `--graph --follow` git for Windows warns on stderr that it cannot open it. This program does not. The answer is the same.
- **A commit in UTF-16 or UTF-32 with a format that names parts of it** (`%B`, `%s`, `%f`, `%cn`). Its header has no end that git finds, so git prints memory that it never set. Such a commit is handed to git, but two runs of git need not agree about it either. The same goes for `--stat` with less than three columns for the names, before git 2.55.
- **A commit dated after the year 2514,** where `core.commitGraph` is switched off between two searches. A commit-graph has 34 bits for a date, so git sorts such a commit in another place with it than without. The index remembers the dates as they were read for it.
- **A git that crashes** while it runs in place of pickaxe is reported as exit code 128 plus the signal, as in a shell.

- **Who owns a repository** cannot be seen from safe Blood code. Git decides once whether it trusts a repository, and its yes is remembered together with the user, `safe.directory`, the folders and the `config` file. If its folders are given to someone else later, but not that file, and nothing else about it changes, that is not noticed. Nothing from the repository is run by this program.
- **A converter** (`diff.*.textconv`) that starts to give another text for the same file, while its command and git stay the same, is not noticed until its text is forgotten. Git's own `cachetextconv` works the same way. Deleting `converted` in the index folder forgets them.
- **An index file that someone else cuts short during a search** ends that search with a crash, because it is mapped into memory. git has the same weakness with its packs. Pickaxe itself never changes a file in place, and a file that is damaged before the search is noticed.

Kept on purpose: git's `%h` lengthens with the number of objects, unreachable ones included. A rename is no hit for `-S` although the file is new at its path. Merges are skipped unless asked for. `-S` with an empty text is an error.

## Windows and macOS

The fuzzing and the benchmark ran on Linux on x86-64. On a Windows laptop with git 2.56.1 the version before the one that prints patches gave the same answers as git in 3,811 comparisons on several repositories, and the one that does in 3,550 more: random searches, 810 with texts at the cuts of large text and binary files, paths with backslashes and drive letters, a linked worktree, and eight searches at once that all write the index. An ordinary search starts no process there either. Two things cost more than on Linux:

- Where a program converts some files, the attributes of all files are looked up, which opens a file per folder. With `--all` over 3,000 snapshots that takes 0.1 seconds.
- If `%APPDATA%\Git` exists, git is asked for its settings every time.

What macOS does in its own way, found by comparing there, and what follows from it:

- **Regular expressions.** Its library has more operators than glibc's, and other ideas of what is a mistake: `a|`, `()`, `a{,3}` or `a**` are errors there. A pattern that uses anything outside the common part goes to git (`plain_operators`).
- **Bytes that are no character.** Its library reads on behind a match, for a longer one, and when it comes by such a byte there it finds nothing at all. And `$` matches before a NUL. So where a line is not UTF-8 from its beginning to its end, or has a NUL, git is asked about that commit. A line that is UTF-8 is settled as on Linux, by both readings, but not with patterns that ask for letters, as Apple's tables are others, and with `-i` not if it has a dotted capital I or the sign for kelvin, which are an `i` and a `k` there. In a locale that is not UTF-8 a pattern with characters beyond ASCII goes to git. `--pickaxe-regex`, which searches whole files, always goes to git.
- **Accents.** With `core.precomposeunicode` git joins a letter and a combining accent in its arguments into one character. Arguments that hold a character which could be joined go to git (`stays_composed`).

And on Windows as well as on macOS:

- **Upper and lower case in folders.** `-C SRC` opens `src`, and git then goes by the name on the disk. A search from a folder that is written in another way goes to git, and so does one whose settings have an `includeIf "gitdir:"` condition that depends on it. `tools/fuzz/folders.py` compares such calls.
- **Letters beyond ASCII.** Which characters are letters is said by the code page or by Apple's tables, so for a pattern that asks for it (`\w`, `[[:alpha:]]`) a line with such characters is certain only where the match lies among those of ASCII.

Apple's git reads settings from its own places, and is then asked for them every time.

The version before the one that prints patches gave the same answers as git in 35,079 comparisons on an M2 with git 2.56.0 and in 15,125 on a Core i5-8279U with git 2.53.0, and the one that does in 65,302 and 2,631 more: generated repositories, the setups above, a real repository, and every difference that earlier versions had there. The version that came next, but for its last two changes, had no difference either: about 12,000 comparisons on the M2, 2,100 of them by hand about regular expressions in six locales, about 10,000 on the Core i5, and 1,130 on Windows about stretches of the history, options on messages and `--reverse`. Those two changes only decide which way is taken, and leave out heads of worktrees that a ref has as well.

Times of both on the same private repository with 1,300 commits. "First" builds the index in the first row and has one in the others:

| Search | M2: git | First | Later | Core i5: git | First | Later |
|---|---|---|---|---|---|---|
| `-S`, whole history, 52 hits | 1.88 s | 543 ms | 14 ms | 2.42 s | 1.00 s | 34 ms |
| `-S`, whole history, 302 hits | 1.99 s | 135 ms | 133 ms | 2.56 s | 210 ms | 207 ms |
| `-G`, whole history, 4 hits | 1.31 s | 8 ms | 6 ms | 2.62 s | 18 ms | 19 ms |
| `--all`, 1,469 and 680 refs | 6.36 s | 364 ms | 141 ms | 5.38 s | 966 ms | 250 ms |
| One file | 10 ms | 5 ms | 5 ms | 34 ms | 20 ms | 19 ms |

`blood build` makes a program for Apple's processors. Intel Macs are not an official target of Blood 0.0.26 ([anomalyco/blood#179](https://github.com/anomalyco/blood/issues/179)), but what it builds for `x86_64-apple-macosx15.0` runs there.
