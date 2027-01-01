"""Reflogs as people and programs leave them, and questions with `-g` about them. gen_repo.py writes such logs into some of its
repositories, and into all of them for `compare.py fuzz --reflogs`, which asks for little else."""
import os

from common import pick

MESSAGES = [(6, b"commit: %s"), (1, b"commit (initial): %s"), (3, b"commit (amend): %s"), (1, b"commit (merge): Merge branch 'topic'"), (4, b"checkout: moving from main to topic"), (3, b"checkout: moving from topic to main"),
            (1, b"checkout: moving from main to %s~2"), (2, b"reset: moving to HEAD~1"), (1, b"reset: moving to HEAD"), (2, b"rebase (start): checkout main"), (3, b"rebase (pick): %s"), (1, b"rebase (finish): returning to refs/heads/topic"),
            (1, b"merge topic: Fast-forward"), (1, b"merge topic: Merge made by the 'ort' strategy."), (1, b"pull --rebase: Fast-forward"), (1, b"cherry-pick: %s"), (1, b"branch: Created from HEAD"), (0.5, b"clone: from https://example.com/x.git"),
            (0.5, b""), (0.3, b"%%h %%n"), (0.3, b" %s  "), (0.3, b"%s\twith a tab"), (0.3, b"%s\r"), (0.2, b"x" * 700)]
ODD_MESSAGES = [b"lat\xe9in %s", b"\xff\xfe", b"\x1b[31mred", b"\xc3", b"M\xc3\xbcller: %s", b"a\x01b", b"\xe6\x97\xa5\xe6\x9c\xac"]
ODD_PEOPLE = [b"<>", b"Nobody <", b"Two < angle <two@example.com>", b"X <x@example.com> <y@example.com>", b"J\xfcrgen <jm@example.org>", b" <nobody@example.com>", b"", b"no mail", b"  Padded   <pad@example.com>", b"<only@example.com>"]
ZONES = [b"+0000", b"+0100", b"+0100", b"-0800", b"+0545", b"-0330", b"+1400"]
PLACES = [b"%gd", b"%gD", b"%gs", b"%gn", b"%gN", b"%ge", b"%gE", b"%h", b"%s", b"%cd", b"%an", b" ", b"%n", b"%<(12)%gd", b"%<(9,trunc)%gs", b"%>(30)%gD", b"%+gs", b"%-gs", b"% gn", b"%gx", b"%g", b"%C(auto)%gd", b"%m", b"%w(20,1,2)%gs", b"%D", b"|"]


def message(rng, words, odd):
    m = rng.choice(ODD_MESSAGES) if rng.random() < odd else pick(rng, MESSAGES)
    return m.replace(b"%s", b" ".join(rng.choice(words) for _ in range(rng.randint(1, 4)))).replace(b"%%", b"%").replace(b"\n", b" ")


def spoil(rng, line):
    """What a crash, an editor or another program makes of a line. Most of these git passes over."""
    a = rng.randrange(len(line))
    return rng.choice([line[:a] + line[a + 1:], line[:a] + b"\n", b"\n", line.replace(b">", b"", 1), line.replace(b"> ", b">", 1), line.replace(b"> ", b">  ", 1), line.replace(b"> ", b"> 0", 1), line[:82] + b"x\n",
                       line.replace(b" +", b" ", 1), line[:40].upper() + line[40:], line[:a] + bytes([rng.randrange(1, 256)]) + line[a + 1:], b"garbage\n", line[:41] + b"z" + line[42:], line[1:], line + b"\n"])


def one(rng, commits, others, end, words, people, odd, start, fetches):
    """A log that ends with the commit `end`, and the times in it."""
    zero = b"0" * len(end)
    out, times = [], []
    prev, when = zero if rng.random() < 0.8 else rng.choice(commits), start
    n = pick(rng, [(1, 1), (3, rng.randint(2, 6)), (4, rng.randint(6, 30)), (1, rng.randint(30, 120))])
    near = rng.sample(commits, min(len(commits), rng.choice([2, 5, 12, 40])))   # the same ones again and again, as when somebody goes back and forth
    for i in range(n):
        new = rng.choice(near)
        r = rng.random()
        if r < odd / 4:
            new = pick(rng, [(2, zero), (3, rng.choice(others or [zero])), (0 if fetches else 2, b"%0*x" % (len(end), rng.getrandbits(150)))])
        elif r < 0.1:
            new = prev
        if i == n - 1 and rng.random() < 0.95:
            new = end
        when = max(0, when + rng.choice([0, 0, 1, 1, 7, 60, 3600, 86400, -30 if rng.random() < 0.3 else 5]))
        old = prev if rng.random() > odd / 5 else rng.choice(commits)
        who = rng.choice(ODD_PEOPLE) if rng.random() < odd / 2 else rng.choice(people)
        line = b"%s %s %s %d %s%s%s\n" % (old, new, who, when, rng.choice(ZONES), b"" if rng.random() < odd / 5 else b"\t", message(rng, words, odd / 2))
        if rng.random() < odd / 6:
            line = spoil(rng, line)
        out.append(line)
        times.append(when)
        prev = new if len(new) == len(end) else prev
    data = b"".join(out)
    if rng.random() < odd / 10:
        data = data[:-1]
    return data, times


def write(rng, b, root, gitdir, refs, head):
    """Writes logs for a repository that a Builder has made: for HEAD, most branches, and some others. Notes in its facts what there is."""
    commits, others = [n[0].encode() for n in b.nodes], [o.encode() for o, v in b.store.objects.items() if v[0] != b"commit"]
    if b.store.raw != 20:
        return
    odd, facts = rng.choice([0, 0.1, 0.1, 0.5]), b.facts
    people, words = [p for p in b.people if b"\n" not in p] or [b"A <a@b>"], b.words or [b"foo"]
    dates = [n[2] for n in b.nodes if 10 ** 8 < n[2] < 4 * 10 ** 9] or [1112911993]
    starts = [max(1, rng.choice(dates) + rng.choice([-86400, 0, 60])) for _ in range(rng.choice([1, 1, 3]))]
    tip = lambda name: refs.get(name, commits[-1].decode()).encode()
    at_head = tip(head[5:].strip()) if head.startswith(b"ref:") else head.strip()
    logs = {b"HEAD": at_head}
    for name, oid in refs.items():
        if rng.random() < (0.8 if name.startswith(b"refs/heads/") else 0.5 if name.startswith((b"refs/remotes/", b"refs/stash")) else 0.05):
            logs[name] = oid.encode()
    if rng.random() < 0.1:
        logs[b"refs/heads/gone"] = rng.choice(commits)   # of a branch that is no more
    if rng.random() < 0.06:
        del logs[b"HEAD"]
    times = []

    def put(path, end):
        data, seen = one(rng, commits, others, end, words, people, odd, rng.choice(starts), "partial" in facts.features)   # git would ask the other side for what is not there
        if rng.random() < 0.04:
            data = b""
        times.extend(seen)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    base = os.fsencode(gitdir)
    for name, end in logs.items():
        try:
            put(os.path.join(base, b"logs", name), end)
        except OSError:
            pass   # a file where a folder should be
    linked = os.path.join(base, b"worktrees")
    for i in range(pick(rng, [(6, 0), (2, 1), (1, 3)])):
        d = os.path.join(linked, b"more%d" % i)
        os.makedirs(d)
        for name, text in (("commondir", b"../..\n"), ("gitdir", b"/nowhere/more%d/.git\n" % i), ("HEAD", rng.choice(commits + [b"ref: refs/heads/main"]) + b"\n")):
            with open(os.path.join(d, os.fsencode(name)), "wb") as f:
                f.write(text)
    for d in os.listdir(linked) if os.path.isdir(linked) else []:
        if rng.random() < 0.85:
            with open(os.path.join(linked, d, b"HEAD"), "rb") as f:
                own = f.read().strip()
            put(os.path.join(linked, d, b"logs/HEAD"), own if not own.startswith(b"ref:") else commits[-1])
    facts.logs, facts.log_times = list(logs), sorted(times) or [1]
    facts.features.append("reflogs")


def revisions(rng, repo):
    """Names of reflogs, as they are typed."""
    branches = repo.branches or [b"main"]
    n = lambda: pick(rng, [(3, 0), (3, 1), (2, 2), (1, 5), (0.5, 20)])
    t = lambda: rng.choice(repo.log_times or [1]) + rng.choice([0, 0, 1, 100, -1])
    date = lambda: rng.choice([b"now", b"yesterday", b"%d" % t() if t() >= 100000000 else b"now", b"1.day.ago", b"2026-01-01", b"2005-04-10 12:00:00", b"today", b"foo", b"noon"])

    def name():
        return pick(rng, [(4, b"HEAD"), (2, b"main"), (5, rng.choice(branches)), (1, b"@"), (1, rng.choice(repo.remotes or [b"main"])), (0.5, b"stash"), (0.3, b"origin"), (0.5, b"refs/heads/" + rng.choice(branches)), (0.3, b"heads/" + rng.choice(branches)),
                          (0.4, rng.choice(repo.tags or [b"main"])), (0.3, rng.choice(repo.logs or [b"HEAD"])), (0.1, rng.choice(repo.commits)), (0.1, b"main-worktree/HEAD"), (0.1, b"worktrees/more0/HEAD"), (0.1, b"gone"), (0.1, b"nope")])

    def item():
        k = rng.random()
        return name() if k < 0.6 else name().replace(b"@", b"HEAD") + b"@{%d}" % n() if k < 0.78 else b"@{%d}" % n() if k < 0.84 else name() + b"@{%s}" % date() if k < 0.95 else rng.choice([b"@{-1}", b"@{u}", b"main@{u}", b"HEAD~1", b"main..topic", b"^main", b"@{-1}@{1}"])
    kind = pick(rng, [(40, "none"), (25, "one"), (12, "several"), (12, "all"), (8, "kind"), (3, "exclude")])
    if kind == "none":
        return []
    if kind == "one":
        return [item()]
    if kind == "several":
        return [item() for _ in range(rng.randint(2, 4))]
    if kind == "all":
        return [b"--all"] + ([item()] if rng.random() < 0.1 else [])
    if kind == "kind":
        return rng.sample([b"--branches", b"--tags", b"--remotes", b"--glob=refs/heads/*", b"--branches=t*"], rng.choice([1, 1, 2]))
    return [rng.choice([b"--exclude=refs/heads/t*", b"--exclude=*HEAD", b"--exclude=main"]), rng.choice([b"--all", b"--branches"])]


def more(rng, repo):
    """What goes with `-g`: groups of arguments."""
    out = [[rng.choice([b"-g", b"-g", b"-g", b"--walk-reflogs"])]]
    word = lambda: rng.choice([b"commit", b"checkout", b"^rebase", b"moving.*main", b"amend", b"Fast", b"^$", b"topic$", b"nothing", b"COMMIT", b"[(]pick[)]"] + (repo.words or [b"foo"]))
    if rng.random() < 0.3:
        out.append([rng.choice([b"--format=", b"--pretty=", b"--format=format:"]) + b"".join(rng.choice(PLACES) for _ in range(rng.randint(1, 6)))])
    if rng.random() < 0.15:
        out.append([b"--date=" + rng.choice([b"iso", b"short", b"relative", b"raw", b"unix", b"local", b"human", b"format:%Y-%m-%d %H", b"rfc", b"default"])])
    if rng.random() < 0.15:
        out.append([b"--grep-reflog=" + word()] if rng.random() < 0.7 else [b"--grep-reflog", word(), b"--grep-reflog=" + word()])
        if rng.random() < 0.4:
            out.append(rng.choice([[b"-i"], [b"-F"], [b"-E"], [b"--invert-grep"], [b"--all-match"], [b"--author=A"], [b"--grep=" + rng.choice(repo.words or [b"foo"])], [b"--grep=Fix", b"--author=o"]]))
    if rng.random() < 0.15:
        out.append([rng.choice([b"--since=", b"--until=", b"--after=", b"--before="]) + b"@%d" % (rng.choice(repo.log_times or [1]) + rng.choice([0, 0, 1, -1]))])
    return out


WITHOUT = (b"--reverse", b"--graph", b"--topo-order", b"--date-order", b"--author-date-order", b"--no-walk", b"--reflog", b"--boundary", b"--cherry", b"--left", b"--right", b"--source", b"--follow", b"--full-history", b"--sparse", b"--show-pulls", b"--simplify", b"--parents", b"--children", b"--ancestry")


def question(maker):
    """One of the usual questions, about reflogs."""
    rng, repo = maker.rng, maker.repo
    usual, ordered, needle = maker.revisions, maker.ordered, maker.needle
    maker.revisions, maker.ordered = (lambda: revisions(rng, repo)), 0.02
    if rng.random() < 0.45:   # nearly every entry is a hit then, and it shows which ones are looked at
        maker.needle = lambda: rng.choice([[b"-G."], [b"-G^"], [b"-Se"], [b"-S[^a]", b"--pickaxe-regex"]])
    try:
        q = maker.query()
    finally:
        maker.revisions, maker.ordered, maker.needle = usual, ordered, needle
    args = list(q.args)
    at = args.index(b"--") if b"--" in args else len(args)
    if rng.random() < 0.4:
        del args[at:]
    if rng.random() < 0.9:   # git refuses these
        keep = [a for a in args[:at] if not a.startswith(WITHOUT)]
        args, at = keep + args[at:], len(keep)
    if rng.random() < 0.05:   # what stands before the last -g counts for nothing
        args[:0] = revisions(rng, repo) + [b"-g"] * (rng.random() < 0.5)
        at = args.index(b"--") if b"--" in args else len(args)
    for g in more(rng, repo):
        k = 0 if rng.random() < 0.7 else rng.choice([0] + [i for i in range(1, at) if args[i].startswith(b"-") and args[i - 1].startswith(b"--") and b"=" in args[i - 1]])
        args[k:k] = g
        at += len(g)
    q.args = args
    return q
