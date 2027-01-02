#!/usr/bin/env python3
"""Compares our reading of git's configuration with git's own.

    blood build pickaxe_fuzz.config.main -o config_fuzz
    python3 tools/fuzz/config_fuzz.py --driver ./config_fuzz --program ./pickaxe --git /path/to/git [--seed N] [--count N] [--whole N]

First `count` random configurations through the driver, each against `git config --list -z --show-scope`:
all scopes, includes, conditions, broken files, odd bytes. Then `whole` of them through the program,
against `git log`. Last the trust tests: who owns the repository, `safe.directory`, and that an ordinary
search starts no process at all.
"""
import argparse, collections, os, random, shutil, subprocess, sys

import common

BRANCHES = ["main", "feature/one", "feature/two/three", "Fix", "wip-9"]
KEYS = [b"name", b"email", b"a", b"x-y", b"Mixed", b"path", b"z9", b"url", b"bare", b"directory"]
SECTIONS = [b"user", b"core", b"alias", b"Color", b"a.b", b"a.B.c", b"remote \"origin\"", b"branch \"we\\\"ird\"", b"x \"\"", b"x \"a.b\"", b"x \"sp ace\\\\\"",
            b"remote   \"Or]igin\"", b"9x", b"-", b".a", b"a.", b"x\t\"#;\"", b"url \"https://e.com/\"", b"safe", b"filter \"\xc3\xbc\""]
VALUES = [b"true", b"", b"1", b"plain text", b"  spaced   inside  ", b"\"quoted\"", b"\"  kept  \"", b"a\"b c\"d  ", b"tab\\there", b"new\\nline", b"back\\bspace", b"slash\\\\", b"q\\\"q",
          b"x # comment", b"x ; comment", b"\"x # no comment\" # yes", b"go \\\n on", b"go\\\n\\\n on", b"a \\\n", b"\"over \\\nlines\"", b"\xff\xfe", b"\xc3\xbc", b"a\rb", b"=", b"a = b",
          b"[x]", b"\\\n# no comment", b"\"\" ", b"\"a\"  \"b\"", b"\x0b x \x0c", b"\"\t\"\t", b"~/x", b"x\\\r\ny"]
TAME = [v for v in VALUES if b"\xff" not in v]
BROKEN = [b"\"open", b"bad\\escape", b"\\", b"[", b"[]", b"[a", b"[a b]", b"[a \"b\"", b"[a \"b\" ]", b"[a \"b\nc\"]", b"[a_b]", b"= 1", b"1key = 2", b"key ! x", b"\0", b"\xef\xbb", b"k\xc3\xbc = 1", b"_"]
SPACE = [b"", b"", b" ", b"\t", b"  "]


def quoted(v):
    return b'"' + v.replace(b"\\", b"\\\\").replace(b'"', b'\\"') + b'"'


class World:
    """Some repositories, laid out once. Only the configuration changes from case to case."""

    def __init__(self, git, top):
        self.git, self.top = git, top
        self.env = common.base_env(git)
        self.repos = []
        for d in ("home", "xdg/git", "home/.config/git", "etc", "work/Deep", "links"):
            os.makedirs(os.path.join(top, d))
        self.env["HOME"] = self.at("home")
        g = self.run
        plain = self.at("work/Deep/plain")
        g("init", "-q", "-b", "main", plain, cwd=top)
        with open(plain + "/f", "w") as f:
            f.write("foo\n")
        os.mkdir(plain + "/sub")
        g("add", ".", cwd=plain)
        g("commit", "-qm", "one", cwd=plain)
        for b in BRANCHES[1:]:
            g("branch", b, cwd=plain)
        g("worktree", "add", "-q", "--detach", self.at("work/linked"), cwd=plain)
        os.mkdir(self.at("work/linked/sub"))
        g("clone", "-q", "--bare", plain, self.at("work/bare.git"), cwd=top)
        g("init", "-q", "-b", "main", "--separate-git-dir", self.at("work/apart.git"), self.at("work/apart"), cwd=top)
        g("clone", "-q", plain, self.at("home/mine"), cwd=top)
        g("clone", "-q", plain, self.at("work/dotlink"), cwd=top)
        os.rename(self.at("work/dotlink/.git"), self.at("work/kept.git"))
        os.symlink("../kept.git", self.at("work/dotlink/.git"))
        os.symlink("../work", self.at("links/w"))
        os.symlink(self.at("home"), self.at("links/h"))
        P = "work/Deep/plain"
        # Where to stand, the path as the shell shows it, the git directory, the common one.
        self.places = [
            (P, P, P + "/.git", P + "/.git"), (P, "links/w/Deep/plain", P + "/.git", P + "/.git"), (P + "/sub", P + "/sub", P + "/.git", P + "/.git"),
            (P + "/sub", "links/w/Deep/plain/sub", P + "/.git", P + "/.git"),
            ("work/linked", "work/linked", P + "/.git/worktrees/linked", P + "/.git"), ("work/linked/sub", "links/w/linked/sub", P + "/.git/worktrees/linked", P + "/.git"),
            ("work/bare.git", "work/bare.git", "work/bare.git", "work/bare.git"), ("work/bare.git", "links/w/bare.git", "work/bare.git", "work/bare.git"),
            ("work/apart", "links/w/apart", "work/apart.git", "work/apart.git"),
            ("home/mine", "home/mine", "home/mine/.git", "home/mine/.git"), ("home/mine", "links/h/mine", "home/mine/.git", "home/mine/.git"),
            ("work/dotlink", "work/dotlink", "work/kept.git", "work/kept.git"), ("work/dotlink", "links/w/dotlink", "work/kept.git", "work/kept.git"),
        ]
        self.own = {}
        for name in {p[3] + "/config" for p in self.places} | {p[2] + "/HEAD" for p in self.places}:
            with open(self.at(name), "rb") as f:
                self.own[name] = f.read()
        # Without the oddities that send every search to git.
        self.tame = False
        self.written = []

    def at(self, p):
        return os.path.join(self.top, p)

    def run(self, *args, cwd):
        env = dict(self.env, GIT_AUTHOR_NAME="A", GIT_AUTHOR_EMAIL="a@x", GIT_COMMITTER_NAME="A", GIT_COMMITTER_EMAIL="a@x")
        subprocess.run([self.git, *args], cwd=cwd, env=env, check=True)

    def write(self, path, data):
        path = self.at(path)
        with open(path, "wb") as f:
            f.write(data)
        self.written.append(path)

    def clear(self):
        for p in self.written:
            if os.path.lexists(p):
                os.unlink(p)
        self.written = []
        for name, data in self.own.items():
            with open(self.at(name), "wb") as f:
                f.write(data)


def pattern(rng, world, place):
    """For gitdir: mostly made of the real path, so that it often fits."""
    path = world.at(rng.choice([place[2], place[2], place[1], place[1] + "/.git", place[0]]))
    if rng.random() < 0.2:
        path = rng.choice(["~", "~/", ".", "./", "/", "", "~/mine", "~/mine/", "mine/", "work/", "Deep/", "plain/.git", "**/plain/", "*", "**", "../", "~nobody/", "~root/", "%(prefix)/x", "~/../work/", ".git", ".git/"])
    if rng.random() < 0.15:
        home = world.at("home")
        path = path.replace(home, "~")
    parts = path.split("/")
    for _ in range(rng.choice([0, 0, 1, 1, 2])):
        i = rng.randrange(len(parts))
        p = parts[i]
        parts[i] = rng.choice(["*", "**", "?" * len(p), p[:1] + "*", "[a-z]*", p.upper(), p.capitalize(), p.lower(), "", ".", "[!a]" + p[1:], "\\" + p, p + "[", "[[:alpha:]]*", p])
    if rng.random() < 0.3:
        parts = parts[:rng.randrange(len(parts)) + 1] + [""]
    if rng.random() < 0.15:
        parts = parts[rng.randrange(len(parts)):]
    if rng.random() < 0.1:
        parts = ["."] + parts[rng.randrange(len(parts)):]
    return "/".join(parts)


def condition(rng, world, place):
    r = rng.random()
    if r < 0.55:
        return rng.choice(["gitdir:", "gitdir:", "gitdir/i:"]) + pattern(rng, world, place)
    if r < 0.93:
        b = rng.choice(BRANCHES)
        return "onbranch:" + rng.choice([b, b, b.split("/")[0] + "/", "*", "**", "f*/**", "feature/*", b.upper(), "[mF]*", "m?in", "", "/", "feature/two/"])
    return rng.choice(["hasconfig:remote.*.url:**", "hostname:*", "worktree:/**", "nonsense", "gitdir", "GITDIR:/**", ""])


def include(rng, world, place, files):
    """An [include] or [includeIf] section."""
    name = rng.choice(files)
    path = rng.choice([world.at(name), world.at(name), os.path.basename(name), "./" + os.path.basename(name), "../etc/" + os.path.basename(name), "~/" + os.path.basename(name),
                       "no such file", "f/none", "/no/such/dir/x", "~/none"])
    if rng.random() < 0.02:
        path = rng.choice(["", ".", "/", "~", "~root/x", "%(prefix)/etc/x", ":(optional)x"])
    value = path.encode()
    value = value if rng.random() < 0.6 else quoted(value)
    if rng.random() < 0.4:
        head = b"[include]"
    else:
        cond = condition(rng, world, place)
        head = b"[" + rng.choice([b"includeIf", b"includeif", b"INCLUDEIF"]) + b" " + quoted(cond.encode()) + b"]"
    end = rng.choice([b"\n\t", b"\n", b" "])
    return head + end + rng.choice([b"path", b"path", b"path", b"Path", b"other"]) + (b" = " + value if rng.random() < 0.99 else b"") + b"\n"


def text(rng, world, place, files, hostile):
    out = []
    if rng.random() < 0.05:
        out.append(b"\xef\xbb\xbf")
    if rng.random() < 0.004:
        out.append(b"early = 1\n")
    for _ in range(rng.choice([0, 1, 1, 2, 3, 5])):
        if files and rng.random() < 0.4:
            out.append(include(rng, world, place, files))
            continue
        section = rng.choice(SECTIONS)
        if rng.random() < 0.01:
            section = bytes(rng.choice(b"abC.-9\"\\ ]#\xff\t") for _ in range(rng.randrange(1, 8)))
        out.append(rng.choice(SPACE) + b"[" + section + b"]" + rng.choice([b"\n", b"\n", b" ", b"", b" # c\n", b"\r\n"]))
        for _ in range(rng.randrange(4)):
            key = rng.choice(KEYS)
            line = rng.choice(SPACE) + key
            if world.tame and key == b"bare":
                continue
            if world.tame or rng.random() < 0.9:
                v = rng.choice(TAME if world.tame else VALUES)
                if rng.random() < 0.03:
                    v = bytes(rng.choice(b"ab \t\"\\\\nt#;=\r\xe9'") for _ in range(rng.randrange(10)))
                line += rng.choice(SPACE) + b"=" + rng.choice(SPACE) + v
            out.append(line + rng.choice([b"\n", b"\n", b"\n", b"\r\n", b" \n", b"\n\n", b"\n;c\n"]))
    if hostile:
        out.insert(rng.randrange(len(out) + 1), rng.choice(BROKEN))
    data = b"".join(out)
    if rng.random() < 0.1:
        data = data.replace(b"\n", b"\r\n")
    if hostile and data and rng.random() < 0.5:
        i = rng.randrange(len(data))
        data = data[:i] + bytes([rng.choice(b"\n\"\\[]=# \r\t\0a\xff")]) + data[i + rng.randrange(2):]
    if rng.random() < 0.2:
        data = data.rstrip(b"\r\n")
    return data


def repository_words(rng):
    """What a repository says about itself, here and there something odd."""
    out = []
    if rng.random() < 0.05:
        out.append(b"[core]\nrepositoryformatversion = " + rng.choice([b"0", b"1", b"1", b"2", b"x", b"", b"01", b"1k"]) + b"\n")
    if rng.random() < 0.15:
        out.append(b"[extensions]\n" + rng.choice([b"worktreeConfig", b"worktreeConfig = true", b"worktreeconfig = on", b"worktreeConfig = 0", b"worktreeConfig = 2", b"noop", b"relativeWorktrees = true",
                                                  b"objectFormat = sha1", b"refStorage = files", b"partialClone = x", b"new = 1", b"noop-v1", b"preciousObjects = false", b"worktreeConfig = maybe"]) + b"\n")
    if rng.random() < 0.03:
        out.append(b"[core]\n" + rng.choice([b"bare = maybe", b"bare", b"worktree", b"worktree = ..", b"bare = true"]) + b"\n")
    return b"".join(out)


def arrange(rng, world):
    """Writes the files of one case: (place, environment, the system's file)."""
    world.clear()
    place = rng.choice(world.places)
    env = dict(world.env)
    env.pop("GIT_CONFIG_NOSYSTEM", None)
    env.pop("GIT_CONFIG_GLOBAL", None)
    env["PWD"] = world.at(place[1] if rng.random() < 0.9 else place[0])
    files = ["etc/inc%d" % i for i in range(3)] + ["home/inc3", "work/inc4", place[3] + "/inc5"]
    files = rng.sample(files, rng.randrange(1, 4))
    bad = not world.tame and rng.random() < 0.08

    def put(name, chance, before=b""):
        if rng.random() < chance:
            world.write(name, before + text(rng, world, place, files, bad and rng.random() < 0.4))
    for f in files:
        put(f, 0.85)
    put("etc/gitconfig", 0.4)
    put("home/.gitconfig", 0.7)
    put("home/.config/git/config", 0.3)
    put("xdg/git/config", 0.3)
    if rng.random() < 0.7:
        with open(world.at(place[3] + "/config"), "ab") as f:
            f.write((b"" if world.tame else repository_words(rng)) + text(rng, world, place, files, bad and rng.random() < 0.4))
    put(place[2] + "/config.worktree", 0.3, rng.choice([b""] * 9 + [b"[core]\nbare = true\n", b"[core]\nworktree = ..\n", b"[core]\nworktree\n", b"[core]\nbare = 7\n"]))
    if rng.random() < (0.1 if world.tame else 0.5):
        head = rng.choice(["ref: refs/heads/" + rng.choice(BRANCHES)] * 6 * 5 + ["ref: refs/heads/main  ", "ref: refs/heads/not/born", "ref: refs/other/x"])
        with open(world.at(place[2] + "/HEAD"), "w") as f:
            f.write(head + "\n")
    system = world.at("etc/gitconfig")
    env["GIT_CONFIG_SYSTEM"] = system
    r = rng.random()
    if r < 0.15:
        env["GIT_CONFIG_NOSYSTEM"] = rng.choice(["1", "true", "0", "", "yes", "no"])
    elif r < 0.2:
        env["GIT_CONFIG_SYSTEM"] = rng.choice(["", "/dev/null", world.at("etc/../etc/gitconfig"), world.at("etc/inc0"), world.at("none")])
    if rng.random() < 0.1:
        env["GIT_CONFIG_GLOBAL"] = rng.choice(["", "/dev/null", world.at("home/.gitconfig"), world.at("etc/inc1"), world.at("none"), world.at("links/h/.gitconfig")])
    if rng.random() < 0.3:
        env["XDG_CONFIG_HOME"] = rng.choice([world.at("xdg"), world.at("xdg"), "", world.at("none"), world.at("links/../xdg")])
    if rng.random() < 0.08:
        env["HOME"] = rng.choice([world.at("links/h"), world.at("home") + "/", world.at("none"), "", world.at("work")])
        if rng.random() < 0.2:
            del env["HOME"]
    if rng.random() < 0.15:
        n = rng.randrange(4)
        env["GIT_CONFIG_COUNT"] = str(n)
        for i in range(n):
            env["GIT_CONFIG_KEY_%d" % i] = rng.choice(["user.name", "A.b", "a.B.C", "url.https://X/.insteadOf", "x.y z.W", "include.path", "safe.directory"] + (["bad", ".x", "a.", "a.9", "a_b.c"] if bad else []))
            env["GIT_CONFIG_VALUE_%d" % i] = rng.choice(["", "v", "two words", world.at(files[0]), "*"])
    return place, env, system


def fail(args, seed, i, what, env, want, got):
    print("DIFFERENCE seed %d case %d: %s" % (seed, i, what))
    print("  git  %r\n  ours %r" % (want, got))
    keep = os.path.join(args.keep, "%d-%d" % (seed, i))
    os.makedirs(args.keep, exist_ok=True)
    shutil.copytree(args.top, keep, symlinks=True, dirs_exist_ok=True)
    with open(keep + "/environment", "w") as f:
        f.write("".join("%s=%r\n" % e for e in sorted(env.items())))


def readings(args, world):
    """The driver against `git config --list`."""
    rng = random.Random(args.seed)
    driver = subprocess.Popen([args.driver], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    asked, bad = collections.Counter(), 0
    for i in range(args.count):
        place, env, system = arrange(rng, world)
        with open(world.at("environment"), "wb") as f:
            f.write(b"".join(b"%s=%s\0" % (os.fsencode(k), os.fsencode(v)) for k, v in env.items()))
        driver.stdin.write(("%s\t%s\t%s\n" % (world.at(place[0]), world.at("environment"), system)).encode())
        driver.stdin.flush()
        head = driver.stdout.readline()
        if head.startswith(b"-"):
            # Git has the last word then, and nothing is left to compare.
            asked[head[2:-1].decode()] += 1
            continue
        if not head:
            sys.exit("the driver died at seed %d case %d" % (args.seed, i))
        got = driver.stdout.read(int(head))
        r = common.run([args.git, "config", "--list", "-z", "--show-scope"], env, world.at(place[0]))
        if b"extensions.relativeworktrees" in got and b"unknown repository extension" in r.err:
            # An old git. The program knows which one it is and asks it, and the driver does not.
            asked["an extension that this git does not know"] += 1
            continue
        if r.code != 0 or r.err or r.out != got:
            bad += 1
            fail(args, args.seed, i, place, env, (r.code, r.err, r.out), got)
            if bad > 5:
                break
    driver.stdin.close()
    driver.wait()
    n = sum(asked.values())
    print("readings, seed %d: %d comparisons, %d differences; besides, git was asked %d times" % (args.seed, i + 1 - n, bad, n))
    for why, k in asked.most_common():
        print("  %6d %s" % (k, why))
    return bad


SETTINGS = [b"[log]\nabbrevCommit = true\n", b"[log]\ndate = iso\n", b"[format]\npretty = %h %an %s\n", b"[log]\ndecorate = short\n", b"[core]\nabbrev = 9\n", b"[diff]\nrenames = false\n",
            b"[log]\ndate = nonsense\n", b"[core]\ncommentChar = auto\n", b"[diff]\ncontext = x\n", b"[core]\nabbrev = 2\n", b"[pretty]\nmine = %H\n[format]\npretty = mine\n", b"[i18n]\nlogOutputEncoding = latin1\n",
            b"[safe]\ndirectory = *\n", b"[safe]\ndirectory\n", b"[pager]\nlog = false\n", b"[user]\nuseConfigOnly = true\n", b"[core]\nattributesFile = ~/attributes\n", b"[core]\nattributesFile = etc/x\n",
            b"[core]\nattributesFile =\n", b"[core]\nattributesFile = :(optional)/none\n", b"[diff \"astextplain\"]\ntextconv = astextplain\n", b"[diff \"up\"]\ntextconv = tr a-z A-Z <\n"]


def whole(args, world):
    """The program against `git log`, with settings that matter among the others."""
    rng = random.Random(args.seed + 1000000)
    bad = handed = 0
    world.env["PICKAXE_CACHE_DIR"] = world.at("cache")
    for i in range(args.whole):
        world.tame = rng.random() < 0.8
        place, env, system = arrange(rng, world)
        for _ in range(rng.randrange(3)):
            name = rng.choice(["home/.gitconfig", "etc/gitconfig", "etc/inc0", place[3] + "/config"])
            if os.path.exists(world.at(name)):
                with open(world.at(name), "ab") as f:
                    f.write(b"\n" + rng.choice(SETTINGS))
        for name in ("home/attributes", "home/.config/git/attributes", "xdg/git/attributes"):
            if rng.random() < 0.5:
                world.write(name, rng.choice([b"f binary\n", b"f diff\n", b"f diff=up\n", b"* -diff\n", b"g binary\n", b""]))
        if rng.random() < 0.2:
            env["GIT_ATTR_NOSYSTEM"] = rng.choice(["1", "0", "", "no", "maybe"])
        query = rng.choice([["-Sfoo"], ["-Gfoo"], ["-Sfoo", "--oneline"], ["-Gfoo", "-1", "--all"]])
        front = []
        for _ in range(rng.randrange(1, 4) if rng.random() < 0.3 else 0):
            front += ["-c", rng.choice(["core.abbrev=9", "log.date=iso", "log.date=", "LOG.Decorate=short", "log.abbrevCommit=yes", "format.pretty=%h it's %s!", "pretty.x=%h=%an", "format.pretty=x", "diff.up.textconv=tr a-z A-Z <",
                "diff.Up.textconv=cat", "core.attributesFile=" + world.at("etc/attributes"), "core.attributesFile=etc/x", "core.attributesFile=~/attributes", "safe.directory=*", "safe.directory=", "include.path=" + world.at("etc/inc0"), "include.path=etc/inc0",
                "log.date", "nonsense=1", "=x", "", "a.b.=c", "a..b=c", "core.bare=true", "core.bare=x", "core.worktree=.", "user.useConfigOnly=yes", "alias.log=status", "diff.context=0x2", "core.pager=cat", "safe.bareRepository=explicit"])]
        want = common.run([args.git] + front + ["log"] + query, env, world.at(place[0]))
        for more in ({}, {}, {"PICKAXE_NO_INDEX": "1"}):
            got = common.run([args.program] + (front + ["log"] if front else []) + query, dict(env, **more), world.at(place[0]))
            if not got.same(want):
                bad += 1
                fail(args, args.seed, i, (place, front, query, more), env, (want.code, want.err, want.out), (got.code, got.err, got.out))
                break
        handed += common.run([args.program] + (front + ["log"] if front else []) + query, dict(env, PICKAXE_NO_GIT="1"), world.at(place[0])).code == common.HANDED_CODE
        if bad > 5:
            break
    print("whole program, seed %d: %d comparisons, %d differences; %d of the %d searches go to git" % (args.seed, 3 * (i + 1) if args.whole else 0, bad, handed, args.whole))
    return bad


def trust(args, world):
    """Owners, `safe.directory` and processes. The git here is a script that says when it runs."""
    world.clear()
    world.tame = False
    failed = compared = 0
    calls = world.at("calls")
    # Its size makes it a git like any other to the program.
    os.mkdir(world.at("bin"))
    with open(world.at("bin/git"), "w") as f:
        f.write("#!/bin/sh\necho \"$1\" >> '%s'\nexec '%s' \"$@\"\n%s\n" % (calls, args.git, "#" * 250000))
    os.chmod(world.at("bin/git"), 0o755)
    env = dict(world.env, PATH=world.at("bin") + ":" + os.environ["PATH"], PICKAXE_CACHE_DIR=world.at("notes"))
    env.pop("GIT_CONFIG_GLOBAL")
    repo = world.at("work/Deep/plain")

    def search(want_calls, name, query=("-Sfoo",), cwd=repo, **more):
        nonlocal failed, compared
        e = dict(env, **more)
        want = common.run([args.git, "log", *query], e, cwd)
        if os.path.exists(calls):
            os.unlink(calls)
        got = common.run([args.program, *query], e, cwd)
        ran = open(calls).read().split() if os.path.exists(calls) else []
        compared += 1
        same = got.same(want) if "GIT_TRACE" not in more else got.out == want.out   # with times on stderr
        if not same or (want_calls is not None and sorted(ran) != sorted(want_calls)):
            failed += 1
            print("DIFFERENCE trust, %s: git ran for %r, not %r\n  git     %r\n  program %r" % (name, ran, want_calls, (want.code, want.out, want.err), (got.code, got.out, got.err)))

    def chown(uid, *paths):
        for p in paths:
            os.chown(p, uid, 0, follow_symlinks=False)

    # What is noted about git and the repository is no index, so it is kept without one as well.
    search(["config", "var"], "no index, nothing known", PICKAXE_NO_INDEX="1")
    if any(os.path.isdir(os.path.join(world.at("notes"), n)) for n in os.listdir(world.at("notes"))):
        failed += 1
        print("DIFFERENCE trust: a search without an index made one")
    search([], "the first search with one")
    search([], "the second")
    search([], "no index, but a note", PICKAXE_NO_INDEX="1")
    search([], "-G", ("-Gfoo",))
    search([], "below", cwd=repo + "/sub")
    search(["config"], "another repository", cwd=world.at("work/linked"))
    search([], "again", cwd=world.at("work/linked"))
    search(["config"], "a bare one", cwd=world.at("work/bare.git"))
    search([], "a bare one again", cwd=world.at("work/bare.git"))
    world.run("commit", "-q", "--allow-empty", "-m", "two", cwd=repo)
    search([], "after a commit")
    world.run("config", "user.name", "B", cwd=repo)
    search(["config"], "after a new setting")
    search([], "after a new setting, again")
    world.write("home/.gitconfig", b"[log]\nabbrevCommit = true\n")
    search([], "after a setting of the user")
    # Git for Windows brings such a driver, and no file here uses it.
    driver = b"[diff \"astextplain\"]\ntextconv = astextplain\n"
    for more in (b"", b"[core]\nattributesFile = ~/attributes\n", b"[core]\nattributesFile = " + world.at("etc/attributes").encode() + b"\n"):
        world.write("home/.gitconfig", driver + more)
        for rules in (b"", b"g binary\n", b"f -diff\n"):
            for name in ("home/attributes", "etc/attributes", "home/.config/git/attributes", "xdg/git/attributes"):
                world.write(name, rules)
            for e in ({}, {"GIT_ATTR_NOSYSTEM": "1"}, {"XDG_CONFIG_HOME": world.at("xdg")}, {"PICKAXE_NO_INDEX": "1"}):
                search([], "a textconv driver, -S", **e)
                search([], "a textconv driver, -G", ("-Gfoo",), **e)
    world.write("home/.gitconfig", driver + b"[core]\nattributesFile = attributes\n")
    search(None, "a relative path to the attributes", ("-Gfoo",))
    world.write("home/.gitconfig", b"[safe]\nbareRepository = explicit\n")
    search(None, "bare repositories are not welcome", cwd=world.at("work/bare.git"))
    search([], "but others are")
    world.write("home/.gitconfig", b"")
    world.write("notes/git-version", b"/usr/bin/git 1 2\ngit version 2.98.0\n")
    search(["config", "var"], "a note of an older form")
    world.write("notes/git-version", open(world.at("notes/git-version"), "rb").read().replace(b"etc", b"etd"))
    search(["config", "var"], "a damaged note")
    search([], "after a damaged note")
    os.utime(world.at("bin/git"), (1, 1))
    search(["config", "var"], "another git")
    search([], "another git, again")
    search(None, "git reports on itself", GIT_TRACE="1")
    if os.geteuid() == 0:
        git_dir = repo + "/.git"
        everything = [repo, git_dir] + [os.path.join(d, n) for d, ds, fs in os.walk(repo) for n in ds + fs]
        for name, paths in (("all of it", everything), ("the git directory", [git_dir]), ("the top", [repo])):
            chown(1234, *paths)
            search(None, "someone else has " + name)
            search(None, "someone else has %s, again" % name)
            search(None, "someone else has %s, SUDO_UID" % name, SUDO_UID="1234")
            search(None, "someone else has %s, SUDO_UID, again" % name, SUDO_UID="1234")
            search(None, "someone else has %s, another SUDO_UID" % name, SUDO_UID="1235")
            for value, sure in ((b"directory = *", True), (b"directory = " + repo.encode(), True), (b"directory = " + world.at("work/*").encode(), True), (b"directory = " + world.at("wor/*").encode(), False),
                                (b"directory = " + world.at("links/w/Deep/plain").encode(), False), (b"directory = *\ndirectory =", False), (b"directory = *\ndirectory", False), (b"directory =\ndirectory = *", True),
                                (b"directory = .", False), (b"directory = " + git_dir.encode(), False), (b"directory = " + repo.encode() + b"/", False), (b"directory = relative", False)):
                world.write("home/.gitconfig", b"[safe]\n" + value + b"\n")
                search([] if sure else None, "someone else has %s, %s" % (name, value.decode()))
                search([] if sure else None, "someone else has %s, %s, again" % (name, value.decode()))
            # Its settings name a program that turns files into text. That must not run before git trusts the repository, and here it never does.
            mark = world.at("converted")
            settings, rules = open(git_dir + "/config", "rb").read(), git_dir + "/info/attributes"
            own_rules = open(rules, "rb").read() if os.path.exists(rules) else None
            os.makedirs(git_dir + "/info", exist_ok=True)
            open(git_dir + "/config", "ab").write(b"[diff \"loud\"]\ntextconv = echo >> %s; cat\n" % mark.encode())
            open(rules, "wb").write(b"* diff=loud\n")
            for query in (("-Sfoo",), ("-Gfoo", "-p"), ("-Sfoo", "-n1")):
                search(None, "someone else has %s, with a converter" % name, query)
                failed += os.path.exists(mark)
                if os.path.exists(mark):
                    print("DIFFERENCE trust: a converter has run for someone else's repository")
                    os.unlink(mark)
            world.write("home/.gitconfig", b"[safe]\ndirectory = *\n")
            shutil.rmtree(world.at("notes"), ignore_errors=True)
            search(None, "a converter in a repository that is trusted", ("-Gfoo",))
            if not os.path.exists(mark):
                failed += 1
                print("DIFFERENCE trust: no converter has run where one should")
            else:
                os.unlink(mark)
            world.write("home/.gitconfig", b"")
            open(git_dir + "/config", "wb").write(settings)
            open(rules, "wb").write(own_rules) if own_rules is not None else os.unlink(rules)
            # A repository cannot vouch for itself, not even by way of the user's file.
            world.write("etc/vouch", b"[safe]\ndirectory = *\n")
            world.write("home/.gitconfig", b"[includeIf \"gitdir:**\"]\npath = " + world.at("etc/vouch").encode() + b"\n")
            search(None, "someone else has %s, a condition" % name)
            world.write("home/.gitconfig", b"")
            chown(0, *paths)
            search(None, name + " is ours again")
            search([], name + " is ours again, second")
    # A small script chooses the git each time, so it has to be asked, for the settings and for where its attributes are, but only once.
    with open(world.at("bin/git"), "w") as f:
        f.write("#!/bin/sh\necho \"$1\" >> '%s'\nexec '%s' \"$@\"\n" % (calls, args.git))
    search(["config", "var"], "a script")
    search(["config", "var"], "a script, again")
    print("trust: %d comparisons, %d differences" % (compared, failed))
    return failed


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--driver")
    p.add_argument("--program")
    p.add_argument("--git", required=True)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--count", type=int, default=20000)
    p.add_argument("--whole", type=int, default=1000)
    p.add_argument("--keep", default="fuzz-failures/config")
    args = p.parse_args()
    args.git, args.keep = common.find_git(args.git), os.path.abspath(args.keep)
    args.top = os.path.realpath(common.new_scratch("pickaxe-config-"))
    bad = 0
    try:
        world = World(args.git, args.top)
        if args.driver:
            args.driver = os.path.abspath(args.driver)
            bad += readings(args, world)
        if args.program:
            args.program = os.path.abspath(args.program)
            bad += whole(args, world)
            bad += trust(args, world)
    finally:
        os.chdir("/")
        shutil.rmtree(args.top, ignore_errors=True)
    sys.exit(1 if bad else 0)


main()
