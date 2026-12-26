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
| One core | | Unpacking, comparing, searching and compressing use all of them |

### The records

`src/lines.blood` finds the lines that differ. It does not have to find what git would: *any* set of lines taken away and added that turns one version into the other gives the right count, because the lines left over are the same on both sides. So it may be greedy, and it is about as fast as comparing the bytes. A text with a line break in it is the exception. It can span a kept and a changed line, so such a search counts whole files, once per distinct version.

The base of a version is the version it replaced in the history, or the last one seen at that path. Git's own delta bases were tried and are bad for this (see below).

### The index

One folder per repository in the user's cache folder, never inside the repository. It holds segments: files that are written once, under a new name, and never changed. A small `head` file lists the valid ones, with their checksums, and is replaced by renaming. New commits add a small segment, and small ones are merged.

- Everything in it is stored under the hash of a commit, tree or file, so it can be incomplete but not out of date.
- Which commits a search covers never comes from the index: refs, the walk and the path limits are read from the repository every time.
- Tables are checked against a checksum when they are opened, text blocks when they are unpacked. If anything is wrong the index is ignored, and the search starts again as if there were none.
- Two processes that save at the same time both write good segments, and the last `head` wins. The other's segment is deleted by a later run.
- All indexes together stay below 4 GB (`PICKAXE_CACHE_MB`). The ones used least recently go first.
- `PICKAXE_NO_INDEX=1` neither reads nor writes one.

### The filter

Each block of records (about 128 KB of text) sets one of 65,536 bits for every run of three bytes in it, in lower case, so that `-i` can use it as well. The bits are stored by run and not by block: a search reads one short row for each run in its text and combines them. For most texts that leaves a handful of blocks to unpack.

### Snapshots

Some tools save the working tree as a commit without parents, thousands of them in a private namespace. To git, each one adds every file there is, so `--all` reads the whole tree each time. Here a commit without parents is described by how it differs from the one before it. Whether it is a hit then follows from sums, without a look at each file.

## Why it is still correct

- **The count of a version is exact.** Kept lines are byte for byte the same on both sides, and a text without a line break lies within one line. The end of a file without a final line break is marked in the record and searched on its own.
- **The filter only rules out.** Any run of three bytes in a block has its bit set. Two runs may share a bit, which costs time and not correctness.
- **Renames are git's.** `src/rename.blood` follows `diffcore-rename.c`: exact matches, the same basename guesses, the same similarity estimate, the same limits, and the same warning when there are too many files.
- **The diff behind `-G` is git's.** `src/xdiff.blood` follows `xdiff/` line by line, heuristics included, because which lines count as changed depends on them.
- **Regular expressions are glibc's,** including where glibc departs from POSIX. Where the answer depends on something that cannot be known, such as the character table of a locale, the text counts as *unsure*, and git is asked about that commit.
- **The walk is git's.** `src/walk.blood` follows `revision.c`, both when it streams and when it has to sort first, because equal and backwards dates make the order depend on the method.

### What it does not support goes to git

Anything else runs `git log` with the same arguments, before a byte is printed. Refusing would have been simpler. But this program stands in for `git log` in scripts and in the hands of coding agents, where an error helps nobody and a slow right answer does. `PICKAXE_NO_GIT=1` shows the reason instead and exits with 125.

There are two shades of this:

- **All of it goes to git:** options that change the walk or draw it (`--graph`, `--follow`, `--topo-order`, `-L`), `--all-match` with several patterns, replace refs, grafts, shallow and partial clones, SHA-256 and reftable repositories, configuration that changes how files are compared or commits are shown in ways not handled here, and any git older than 2.46, whose answers were not compared.
- **Only the printing goes to git:** `-p`, `--stat`, `--name-only`, `--diff-filter`, `--author`, `--grep` and their like. The commits are found here, and git is given just those, which takes milliseconds.

## What was measured

All on the cloud machine that built this: 4 cores of an Intel Xeon at 2.1 GHz. The steps below were timed while other work was running, so they compare with each other only roughly. The benchmark was run with the machine idle.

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
- **Rename detection for snapshots.** Correct and pointless: every file is added, none is deleted.

### The benchmark

`bench/run.mjs`. Whole programs, output through a pipe, all cores for everyone. Six searches per repository, chosen from the pinned tree by a rule in `bench/repos.mjs` that was fixed before anything was timed: the word in the most files, a word that occurs once, one that never does, one added recently, the rare one as a `-G` pattern, and the common one within the largest folder.

git gets one pack, a commit-graph with changed-path filters, a warm cache and `core.deltaBaseCacheLimit=2g`: on git's repository that took a search from 15.8 to 12.8 seconds.

The times are medians. First: with no index, building and saving one included. Later: with it.

| Repository | git | First search | Later | No index at all | Index | Repository |
|---|---|---|---|---|---|---|
| express, 6,200 commits | 376 ms | 119 ms, 3.2x | 10 ms, 37x | 53 ms | 6.5 MB | 12 MB |
| git, 83,000 commits | 14.1 s | 2.6 s, 5.5x | 102 ms, 138x | 1.3 s | 135.4 MB | 341 MB |
| rust, 353,000 commits | 82.5 s | 10.9 s, 7.5x | 371 ms, 222x | 7.0 s | 571.8 MB | 1258 MB |
| git and 3,000 snapshots, `--all` | 5 min 49 s | 2.8 s, 123x | 118 ms, 2955x | 1.5 s | 145.9 MB | 406 MB |

Each search on its own:

| Repository | Contender | common | rare | absent | recent | `-G` | one folder |
|---|---|---|---|---|---|---|---|
| express | git | 445 ms | 343 ms | 331 ms | 278 ms | 773 ms | 90 ms |
|  | first | 141 ms | 133 ms | 131 ms | 130 ms | 136 ms | 46 ms |
|  | later | 19 ms | 7 ms | 6 ms | 6 ms | 9 ms | 15 ms |
| git | git | 13.7 s | 13.1 s | 12.5 s | 14.1 s | 26.2 s | 5.2 s |
|  | first | 3.0 s | 2.8 s | 2.9 s | 3.0 s | 2.9 s | 783 ms |
|  | later | 212 ms | 30 ms | 28 ms | 133 ms | 33 ms | 176 ms |
| rust | git | 93.1 s | 75.3 s | 78.1 s | 77.3 s | 2 min 44 s | 7.6 s |
|  | first | 12.1 s | 12.0 s | 12.0 s | 11.9 s | 11.8 s | 5.4 s |
|  | later | 738 ms | 216 ms | 207 ms | 240 ms | 254 ms | 590 ms |
| snapshots | git | 4 min 6 s | 4 min 46 s | 4 min 33 s | 5 min 3 s | 15 min 11 s | 75.8 s |
|  | first | 3.3 s | 3.2 s | 3.2 s | 3.2 s | 3.2 s | 984 ms |
|  | later | 236 ms | 43 ms | 37 ms | 146 ms | 49 ms | 202 ms |

Means over the six searches, five rounds each for pickaxe. git had five rounds on express, three on git, and one on the two large repositories, where a round takes it 8 and 35 minutes.

Jujutsu 0.46 has the closest thing to a rival, `jj log -r 'diff_lines(...)'`. It is not in the chart, because it answers another question: with its own diff, and merges compared with a merge of their parents, 20 of 84 commits on express were different from `git log -G`. It took 1.9 s where git took 0.8 s. The other tools we found are front ends that run git.

## How it was compared with git

Everything below ran on the finished code. "Answered here" leaves out what was handed to git, where the only question is whether the hand-over is clean.

| What | Comparisons | Answered here | Wrong answers |
|---|---|---|---|
| Generated repositories, git 2.98.0, each question with and without an index | 427,297 | 139,995 | 0 |
| Generated repositories, git 2.56.1 | 159,227 | 52,020 | 0 |
| Attacks on the index: damaged, cut, swapped, removed, not writable, eight processes at once, killed while saving, refs and objects changing underneath | 234,006 | 80,227 | 0 |
| The walk alone: tangled histories with odd dates, ranges and path limits | 30,793 | 27,805 | 0 |
| Real repositories (express, git, rust, 3,000 snapshots), random texts, options and ranges | 36,888 | 21,394 | 0 |
| Setups that no generator reaches: `core.worktree`, submodules, odd refs, full disks, ... | 189 | 66 | 0 |

The generated repositories have merges, octopuses, renames, copies, mode changes, binary and empty files, odd names and encodings, submodules, symbolic links, equal and backwards dates, loose and packed objects, every kind of commit-graph, and attributes, mailmaps and settings at random.

Two comparisons did differ and were not wrong answers: a warning on stderr that is listed below, and one where git printed memory it never set, after a commit message in UTF-16. That search had been handed to git whole.

The parts were compared on their own as well, each with git's code or with glibc: 6.8 million rendered commits, 1.9 million pairs of pattern and text, 387,000 line diffs, 150,000 sets of renames. Zero differences.

git's own test scripts pass with `git log` replaced by this program, 28 of them, unchanged. `t4209-log-pickaxe.sh` is the one that matters: 48 of 48, with 30 of its searches answered here. The others hardly use `-S`. They show that the hand-over is clean.

What the comparisons found is worth more than their number. Late ones among them: the order in which a tag's commits were read changes the answer in a history with odd dates. git can walk *further* with a path limit than without one. A `[ü]` in a locale that is not installed matches single bytes. None of these would have shown on a well-kept repository.

To run it again: `compare.py`, `index_attack.py`, `walks.py`, `setups.py` and `upstream.py` in `tools/fuzz`. Each says how at its top.

## Differences from the original

- **No pager and no colours of its own.** On a terminal the output is plain, as it is through a pipe.
- **A repository that lacks objects.** git stops with an error as soon as it wants a missing one. Here the search goes on if nothing needs it, or if the index has seen it before.
- **Complaints about `.gitattributes`.** git warns on stderr about a line it does not like in any such file next to a changed file. Here only the files that could change the answer are read, and if one of those has such a line, git takes over.
- **A git that crashes** while it runs in place of pickaxe is reported as exit code 128 plus the signal, as in a shell.

- **An index file that someone else cuts short during a search** ends that search with a crash, because it is mapped into memory. git has the same weakness with its packs. Pickaxe itself never changes a file in place, and a file that is damaged before the search is noticed.

Kept on purpose: git's `%h` lengthens with the number of objects, unreachable ones included. A rename is no hit for `-S` although the file is new at its path. Merges are skipped unless asked for. `-S` with an empty text is an error.

## Not tested

Only Linux on x86-64 could be run here. The compiler accepts the program for Windows (x86-64), macOS (both processors) and Linux on ARM, and no more than that is known. To look at first:

- Windows: replacing the index's `head` while another pickaxe has it open, paths with backslashes and drive letters, `git.exe` found through `PATH`, a closed pipe, the cache in `%LOCALAPPDATA%`, arguments that are not ASCII.
- macOS: its regular expressions differ from glibc's, so patterns with operators such as `\b` or `a+?` go to git. File names in decomposed Unicode.
- Both: lines with characters beyond ASCII are *unsure* wherever the locale could matter, which is safe and slower.
