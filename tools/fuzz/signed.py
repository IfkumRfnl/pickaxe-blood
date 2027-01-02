#!/usr/bin/env python3
"""Signatures: `--show-signature`, `%G?` and its like, and `log.showSignature`, on histories in which some commits have one.

    signed.py --program P [--git G] [--seeds A:B | --seed A] [--time SECONDS] [--jobs N] [--queries N]

With gpg there are good signatures, some by a key that nobody knows, by one that has run out or that the user trusts, and some of another
text. With ssh-keygen there are such of ssh, too. All others are made up: of ssh, of X.509, in no known form, two in one commit, in lines that
begin like one, and tags that a merge has
brought along. The settings name another gpg, one that is not there or does not work, or an odd value. For a third of the questions stdout and
stderr are the same pipe, file or terminal, for git says at a certain place what it has to say of a signature. Saved differences: compare.py
replay, as long as the folder with the keys is there. In some gpg has something to do with its table of whom to
trust whenever the program comes.
"""
import os
import random
import shutil
import signal
import subprocess
import sys

import gen_repo
import prints
import settling
import walks
from common import STREAMS, new_scratch, pick
from compare import options, run_seeds, summary
from gen_query import Query

START = 1700000000
GPG, SSH = shutil.which("gpg"), shutil.which("ssh-keygen")
KEYS = ["Ann Bee <ann@example.com>", "Bob <bob@example.com>", "J\u00fcrgen <j@example.org>", "Late <late@example.com>", "Gone <gone@example.com>"]
PLACES, PROGRAMS = {}, []


def gpg(home, *args, data=None):
    return subprocess.run([GPG, "--homedir", home, "--batch", "--quiet", "--pinentry-mode", "loopback", "--passphrase", "", *args], input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def make_ssh_keys(root):
    """Three keys: one of somebody with two names, one that counted for a year, and one that no file names."""
    lines = []
    for i, who in enumerate(["ann@example.com", "bob with a name@example.com", "gone@example.com"]):
        path = os.path.join(root, "ssh%d" % i)
        subprocess.run([SSH, "-q", "-t", "ed25519", "-N", "", "-C", who, "-f", path], check=True)
        with open(path + ".pub") as f:
            key = " ".join(f.read().split()[:2])
        if i < 2:
            lines += ["%s %s%s\n" % (who.replace(" ", ""), ['namespaces="git" ', 'valid-after="20220101",valid-before="20231115120000" '][i], key)]
        if i == 0:
            lines.append("ann@example.org,*@example.net %s\n" % key)
    PLACES["signers"] = os.path.join(root, "signers")
    with open(PLACES["signers"], "w") as f:
        f.write("# who may sign\n" + "".join(lines))
    PLACES["ssh"] = root


def make_keys(root):
    """A folder with all keys to sign with, and one for whoever reads the history, who does not have the last of them."""
    ours, theirs = os.path.join(root, "s"), os.path.join(root, "k")
    for d in (ours, theirs):
        os.makedirs(d, 0o700)
    for i, who in enumerate(KEYS):
        early = ["--faked-system-time", "20230101T000000!"]
        gpg(ours, *early, "--quick-gen-key", who, "ed25519", "sign", "20231201T000000" if i == 3 else "never")
        if i < 4:
            gpg(theirs, "--import", data=gpg(ours, "--export", "=" + who).stdout)
    print_of = [l.split(":")[9] for l in gpg(theirs, "--with-colons", "--list-keys").stdout.decode().split("\n") if l.startswith("fpr")]
    gpg(theirs, "--import-ownertrust", data=(print_of[0] + ":6:\n" + print_of[1] + ":4:\n").encode())
    gpg(theirs, "--check-trustdb")
    PLACES.update(ours=ours, theirs=theirs)


def make_programs(root):
    """Those that are no gpg: nobody may run it, a folder, nothing at all in it, one that dies, one that is no program, and two that say something."""
    for name, mode, text in (("no-entry", 0o644, "#!/bin/sh\n"), ("empty", 0o755, ""), ("killed", 0o755, "#!/bin/sh\nkill -9 $$\n"), ("nothing", 0o755, "#!/no/such/shell\n"), ("fails", 0o755, "#!/bin/sh\necho no >&2; exit 2\n"),
                             ("good", 0o755, "#!/bin/sh\ncat >/dev/null; echo fine >&2; printf '\\n[GNUPG:] GOODSIG 1234 Ann\\n'\n")):
        path = os.path.join(root, name)
        with open(path, "w") as f:
            f.write(text)
        os.chmod(path, mode)
        PROGRAMS.append(path)
    os.mkdir(os.path.join(root, "folder"))
    PROGRAMS.append(os.path.join(root, "folder"))


def sign(rng, payload):
    """A signature in the form in which a commit has it, without its name in front."""
    kind = pick(rng, [(8 if GPG else 0, "good"), (1 if GPG else 0, "other text"), (5 if SSH else 0, "ssh-keygen"), (3, "ssh"), (1, "x509"), (1, "broken"), (0.3, "odd")])
    if kind in ("good", "other text"):
        data = payload if kind == "good" else payload + b"x"
        who = rng.choice(KEYS)
        when = ["--faked-system-time", "20230601T000000!"] if who.startswith("Late") else []
        made = gpg(PLACES["ours"], *when, "-bsau", "=" + who, data=data).stdout
        if made:
            return made
        kind = "broken"
    if kind == "ssh-keygen":
        return subprocess.run([SSH, "-q", "-Y", "sign", "-n", rng.choice(["git"] * 9 + ["file"]), "-f", os.path.join(PLACES["ssh"], "ssh%d" % rng.randrange(3))], input=payload + rng.choice([b""] * 9 + [b"x"]), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout
    body = b"\n" + b"U1NIU0lHAAAAAQ" * 4 + b"\n"
    name = {"ssh": b"SSH SIGNATURE", "x509": b"SIGNED MESSAGE", "broken": b"PGP SIGNATURE", "odd": rng.choice([b"NOTHING", b"PGP MESSAGE"])}[kind]
    return b"-----BEGIN " + name + b"-----\n" + body + b"-----END " + name + b"-----\n"


def header(name, text):
    """A header of several lines, as git writes it."""
    return name + b" " + text.rstrip(b"\n").replace(b"\n", b"\n ") + b"\n"


def commit(rng, parents, tree, i, often):
    who = rng.choice([b"Ann <ann@example.com>", b"Bob <bob@example.com>"]) + b" %d +0000\n" % (START + i)
    lines = [b"tree " + tree.encode() + b"\n"] + [b"parent " + p.encode() + b"\n" for p in parents] + [b"author " + who, b"committer " + (who if rng.random() < 0.94 else rng.choice([b"Nobody\n", b"C <c@example.com>\n"]))]
    message = b"\n" + rng.choice([b"m%d\n", b"m%d\n\ngpgsig is no header here\n", b"m%d\n\nmore\n", b"m%d"]) % i
    tags = []
    if rng.random() < (0.3 if len(parents) > 1 else 0.02):
        tag = b"object " + rng.choice(parents or [tree]).encode() + b"\ntype commit\ntag v%d\ntagger T <t@example.com> 1 +0000\n\nv%d\n" % (i, i)
        tags = [header(b"mergetag", tag + (sign(rng, tag) if rng.random() < 0.6 else b"") if rng.random() < 0.95 else b"no tag")]
    if rng.random() < 0.03:
        tags.append(rng.choice([b"encoding UTF-8\n", b"gpgsigned yes\n", b"gpgsig-sha256 x\n y\n", b"other x\n gpgsig y\n", b"HG:extra x\n"]))
    signature = b""
    if rng.random() < often:
        signature = header(b"gpgsig", sign(rng, b"".join(lines + tags) + message)) * rng.choice([1] * 30 + [2])
    if tags and rng.random() < 0.2:
        return b"".join(lines) + signature + b"".join(tags) + message
    return b"".join(lines + tags) + signature + message


def build(rng, root, git):
    s = gen_repo.Store("sha1")
    maker, count, often = settling.Maker(rng, s), rng.randrange(3, 24), rng.choice([0, 0.1, 0.3, 0.3, 1])
    states, commits = [], []
    for i in range(count):
        parents = [] if i == 0 else [i - 1] + ([rng.randrange(i - 1)] if i > 2 and rng.random() < 0.2 else [])
        files = maker.step(states[parents[0]] if parents else {})
        states.append(files)
        tree = s.tree({p: (m, s.put(b"blob", settling.content(m, x))) for p, (m, x) in files.items()})
        commits.append(s.put(b"commit", commit(rng, [commits[q] for q in parents], tree, i, often)))
    top = os.path.join(root, "r", ".git")
    for d in ("objects/info", "objects/pack", "refs/heads"):
        os.makedirs(os.path.join(top, d))
    config = "[core]\n\trepositoryformatversion = 0\n\tbare = false\n" + rng.choice([""] * 4 + ["[log]\n\tshowSignature = true\n", "[log]\n\tshowSignature\n", "[log]\n\tshowSignature = false\n"])
    # With a setting of no meaning only git knows what to do, as everywhere on Windows.
    config += rng.choice([""] * 7 + ["[gpg]\n\tminTrustLevel = undefined\n"] * 4 + ["[gpg]\n\tprogram = %s\n" % rng.choice([GPG or "gpg", "gpg", "no-such-gpg", "/no/such/gpg", "false", "echo", "~/gpg"] + PROGRAMS * 2), "[gpg \"openpgp\"]\n\tprogram = no-such-gpg\n", "[gpg]\n\tformat = %s\n" % rng.choice(["ssh", "openpgp", "x509", "pgp"]),
                                     "[gpg]\n\tminTrustLevel = %s\n" % rng.choice(["fully", "never", "Marginal", "some"]), "[gpg \"ssh\"]\n\tallowedSignersFile = %s\n" % rng.choice(["/dev/null", "/no/such/file"]), "[user]\n\tsigningKey = x\n"])
    if SSH and rng.random() < 0.4:
        config += "[gpg \"ssh\"]\n\tallowedSignersFile = %s\n" % PLACES["signers"]
    config += rng.choice([""] * 9 + ["[color \"diff\"]\n\tfrag = blue\n\twhitespace = red bold\n", "[color \"diff\"]\n\tfrag = normal\n", "[core]\n\tfsyncObjectFiles = true\n"])
    for name, text in (("HEAD", "ref: refs/heads/t%d\n" % (count - 1)), ("config", config),
                       ("packed-refs", "# pack-refs with: peeled fully-peeled sorted \n" + "".join(sorted(("%s refs/heads/t%d\n" % (c, i) for i, c in enumerate(commits)), key=lambda x: x[41:-1])))):
        with open(os.path.join(top, name), "w") as f:
            f.write(text)
    if rng.random() < 0.8:
        s.write_pack(os.path.join(top, "objects"), list(s.objects), rng, rng.choice(["none", "ofs"]))
    else:
        s.write_loose(os.path.join(top, "objects"), list(s.objects))
    repo = gen_repo.Repo()
    repo.root, repo.cwd, repo.commits = root, "r", [c.encode() for c in commits]
    repo.env = {"LC_ALL": rng.choice(["C", "C", "C.UTF-8", "en_US.UTF-8"]), "GNUPGHOME": "/nonexistent"}
    if "theirs" in PLACES:    # a folder of its own, for two gpg at once get in each other's way
        home = os.path.join(root, "home")
        shutil.copytree(PLACES["theirs"], home, ignore=lambda _, names: [n for n in names if n.startswith(("S.", ".#")) or n.endswith(".lock")])
        os.chmod(home, 0o700)
        repo.env["GNUPGHOME"] = home
        if rng.random() < 0.2:
            repo.env["FUZZ_TABLE"] = os.path.join(home, "trustdb.gpg")
    repo.features = ["signed %s" % often]
    return repo


FORMATS = ["%h %G?", "%G?%n%GG", "%h [%GS] %GK %GF %GP %GT", "%h%n%w(40,2,2)%GG%w()", "%<(3)%G?|%s", "%+GG%-GS% GT", "%h %GX", "%G", "%Cgreen%G?%Creset", "%s%n%b%GT"]


def question(rng, n, *_):
    a = [rng.choice([b"-Sfoo", b"-G.", b"-G.", b"-G.", b"-Sbar", b"-G}"])]
    if rng.random() < 0.75:
        a.append(rng.choice([b"--show-signature", b"--show-signature", b"--show-signature", b"--no-show-signature"]))
    if rng.random() < 0.45:
        a.append(b"--format=" + rng.choice(FORMATS).encode())
    else:
        a += rng.choice([[], [], [b"--oneline"], [b"--pretty=full"], [b"--pretty=fuller"], [b"--pretty=raw"], [b"--format=%h"], [b"--format="], [b"--pretty=short"]])
    for chance, more in ((0.3, [b"-n%d" % rng.choice([1, 1, 2, 3, 5])]), (0.1, [b"--skip=%d" % rng.randrange(4)]), (0.1, [b"--reverse"]), (0.25, [b"--color=always"]), (0.2, [b"-p"]), (0.15, [b"--stat"]), (0.1, [b"--name-only"]), (0.08, [b"-m"]), (0.06, [b"--cc"]),
                         (0.1, [b"--graph"]), (0.05, [b"--abbrev-commit"]), (0.05, [b"--parents"]), (0.05, [b"--source"]), (0.05, [b"-z"]), (0.06, [b"--grep=m1"]), (0.05, [b"--author=Ann"]), (0.06, [b"--diff-filter=" + rng.choice([b"A", b"M", b"A*"])]),
                         (0.04, [b"--color-moved"]), (0.04, [b"--no-show-signature"]), (0.04, [b"--word-diff"]), (0.03, [b"--merges", b"-m"]), (0.03, [b"--minimal", b"--no-renames"]), (0.03, [b"--notes"])):
        if rng.random() < chance:
            a += more
    # A root is no hit then, unless --root says so, and a git that prints one has to hear of that.
    hides = rng.random() < 0.15
    if hides and rng.random() < 0.7:
        a.append(b"--root")
    rng.shuffle(a)
    one = {"FUZZ_STREAMS": rng.choice(STREAMS)} if rng.random() < 0.35 else {}
    if hides:
        one.update(prints.config_variables([("log.showRoot", "no")]))
    return Query(a + rng.choice([[], [], [], [], [b"t%d" % rng.randrange(n)], [b"--all"], [b"t%d..HEAD" % rng.randrange(n)]]), env=one)


def main():
    sys.argv.insert(1, "walks")
    if "--seed" in sys.argv:
        at = sys.argv.index("--seed")
        sys.argv[at:at + 2] = ["--seeds", "%s:1000000000000" % sys.argv[at + 1]]
    o = options(__doc__, ("walks",))
    if "--queries" not in sys.argv:
        o.queries = 12
    o.time = o.time or 60
    walks.build, walks.question = build, question
    o.job = walks.walk_seed
    # gpg starts an agent that stays. It shall not keep a lock that whoever started this holds, and it has to go however this ends.
    for fd in os.listdir("/dev/fd"):
        if int(fd) > 2 and os.path.exists("/dev/fd/" + fd):
            os.set_inheritable(int(fd), False)
    for name in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(name, lambda *_: sys.exit(1))
    o.scratch = new_scratch("signed-")
    try:
        os.makedirs(os.path.join(o.scratch, "keys"))
        make_programs(os.path.join(o.scratch, "keys"))
        if GPG:
            make_keys(os.path.join(o.scratch, "keys"))
        if SSH:
            make_ssh_keys(os.path.join(o.scratch, "keys"))
        return summary(o, run_seeds(o))
    finally:
        for name in ("s", "k"):
            home = os.path.join(o.scratch, "keys", name)
            if GPG and os.path.isdir(home):
                subprocess.run(["gpgconf", "--homedir", home, "--kill", "all"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(o.scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
