<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg">
  <img src="assets/banner-light.svg" alt="A pickaxe strikes the word pickaxe, a vein of blood running through layers of rock, and it bursts. The vein begins at the commit where a text appeared and ends at the one where it vanished" width="100%">
</picture>

[`git log -S`](https://git-scm.com/docs/git-log#Documentation/git-log.txt--Sstring) and `-G` tell you when a text appeared in a repository or vanished from it, and take their time. This is that search rebuilt in [Blood](https://blood-lang.org): the same options, the same bytes, and hardly any wait.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/bench-dark.svg">
  <img src="assets/bench-light.svg" alt="Benchmark: the first search is 2.9x as fast as git log on express, 5.3x on git, 5.9x on rust and 40x on git with 3,000 snapshot refs; every later one 38x, 163x, 208x and 1,541x. The newest five hits come 1.6x to 43x as fast, and searches of one file or a small folder are 1.6x to 5.4x as fast, with an index or without" width="100%">
</picture>

Six searches of the whole history per repository, two that stop after the newest five hits, then one of a single file and one of a small folder, all picked by a rule before anything was timed. git ran in its best shape: one pack, a commit-graph, a warm cache, a larger delta cache. Both may use every core; git's search uses one. The index takes 6 MB for express, 131 MB for git and 438 MB for rust, whose packs have 11 MB, 337 MB and 1226 MB.

Every output was compared with git's, and had one differed, nothing would have been recorded. [Method](DESIGN.md#the-benchmark) and [raw numbers](bench/results.json), or run it yourself: `node bench/run.mjs`. git still wins a few searches limited to a file or folder, the clearest in one file with all 3,000 snapshots, cut off with `| head -5`: 22 ms against 65 to 70. [The others](DESIGN.md#searches-that-end-after-a-few-hits).

## Use it

```sh
git clone https://github.com/IfkumRfnl/pickaxe-blood && cd pickaxe-blood
blood build pickaxe.main -o pickaxe
```

Put it on your `PATH`, and write `pickaxe` where you would write `git log`. This is git's own repository:

```console
$ pickaxe -Sxdl_trim_ends --format='%h %ad %an: %s' --date=short
43d5f52ac4 2025-09-26 Ezekiel Newren: xdiff: delete static forward declarations in xprepare
3443546f6e 2006-03-24 Linus Torvalds: Use a *real* built-in diff generator

$ pickaxe -G'rename_?limit' -E --oneline -- diffcore-rename.c | head -3
9dd29dbef0 diffcore-rename: treat a rename_limit of 0 as unlimited
ad8a1be529 diffcore-rename: simplify limit check
00b8cccdd8 diffcore-rename: avoid usage of global in too_many_rename_candidates()
```

Revisions, ranges, `--all`, paths, dates, formats and the rest of `git log` work as they do there. What this program does not do itself it hands to git, before anything is printed, so an answer is git's answer either way. It needs git 2.46 or later.

| | |
|---|---|
| `PICKAXE_NO_INDEX=1` | Neither read nor write an index |
| `PICKAXE_CACHE_DIR` | Where the indexes are, one per repository, which all of its worktrees share. By default `pickaxe` in your cache folder, never inside a repository. Delete it whenever you like |
| `PICKAXE_CACHE_MB` | How large all indexes together may get, 4000 by default |
| `PICKAXE_NO_GIT=1` | Say why instead of handing a search to git, and exit with 125 |

## Let `git log` use it

git does not let anyone replace `git log`, but your shell does. With this in `~/.bashrc` or `~/.zshrc`, `git log -S` and `git log -G` are answered by `pickaxe` and every other command by git, for you and for coding agents whose shell loads that file. In a terminal the hits come through your pager, in colour and with the names of branches as from git, and what goes to a pipe or a file stays plain:

```sh
# `git log -S` and `git log -G` are answered by pickaxe, everything else by git.
function git {
    local a dir= log= pager= dirs=(-C .)
    for a in "$@"; do
        if [ -n "$dir" ]; then dir=; dirs+=(-C "$a")
        elif [ -z "$log" ]; then
            case $a in -C) dir=1 ;; -P|--no-pager) pager=cat ;; log) log=1 ;; *) break ;; esac
        else
            case $a in
                --) break ;;
                -S*|-G*)
                    if [ ! -t 1 ]; then command pickaxe "$@"; return; fi
                    (
                        width=${COLUMNS:-$(stty size 2>/dev/null </dev/tty | cut -d' ' -f2)}
                        set -o pipefail
                        GIT_PAGER_IN_USE=1 COLUMNS=$width command pickaxe "$@" | {
                            pager=${pager:-$(command git "${dirs[@]}" config --type=bool-or-str --default true --get pager.log)}
                            case $pager in
                                cat|false) pager=cat ;;
                                true) pager=$(command git "${dirs[@]}" var GIT_PAGER) ;;
                                *) pager=${GIT_PAGER-$pager} ;;
                            esac
                            LESS=${LESS-FRX} LV=${LV--c} sh -c "${pager:-cat}"
                        }
                    )
                    return ;;
            esac
        fi
    done
    command git "$@"
}
```

## Where the speed comes from

- **It searches what changed, not what is there.** Each version of a file is kept as the lines that differ from the version before it. The number of times a text occurs follows by addition.
- **One pass answers for every commit.** git counts each version again for each commit that touches it. Here every line that ever changed is read once, on all cores.
- **An index rules out the rest.** For every three bytes in a row it knows which blocks of history have them, so a later search unpacks only a handful. Of pictures, models and other binary files it knows what is readable in them, and leaves the rest alone. It holds nothing that can go out of date, and a damaged one is ignored.
- **Five hits cost five hits.** A search with `-n`, or one that ends in `| head`, begins at the newest commits, on all cores, and stops at the last hit it needs. Often one small file is enough to know that a commit is one.
- **One file costs one file.** A search limited to a file or a small folder follows only the commits that matter to it and compares nothing but the way to that path. When the index would be quicker, it notices and takes that.
- **Snapshots cost what they change.** Thousands of saved working trees that all add the same folder are each kept as the difference to the most similar one.
- **The costly work comes last.** Rename detection and real diffs run only for commits that could still be hits, and then exactly as git does them.
- **Patches come from the same place.** With `-p`, `--stat` and their like the hits are printed here as well, on all cores, from what the search has unpacked already.

[DESIGN.md](DESIGN.md) has the details, how it was compared with git, and the few differences.

---

An independent port, built and tested on Blood 0.0.26 on Linux, macOS and Windows. [Git](https://github.com/git/git) is by Linus Torvalds, Junio C Hamano and [many others](https://github.com/git/git/graphs/contributors). Both are licensed under the [GPL, version 2 only](LICENSE).
