#!/usr/bin/env python3
"""What we make of `--since=TEXT` against git's own code, for texts as people type them, texts made of git's own words in any order, and
damaged ones, in many time zones, at moments drawn at random and often close to a change of the clocks.

  ages.py --work DIR --trees TREE... [--seed N] [--rounds N]      TREE: a built checkout of git, of any version
  ages.py --work DIR --git GIT... [--seed N] [--rounds N]         with git itself, where there is no such tree, as on macOS and Windows;
                                                                   from within any repository

`blood build pickaxe_fuzz.ages.main -o DIR/ages_fuzz` comes first. --how apple, clock or hidden: see ages_fuzz.blood; they need a
reference with the C library of that system: --libc FILE.o, see tools/ages_ref.c and tools/windows_time.c.

A round is 20,000 texts in one zone. A `?` is where we ask git; how many those are is said at the end, by reason, and for the usual forms alone."""
import argparse, collections, datetime, glob, os, random, re, subprocess, sys
try:
    import zoneinfo
except ImportError:
    zoneinfo = None

HERE = os.path.dirname(os.path.abspath(__file__))
ZONES = ["UTC", "Europe/Berlin", "America/New_York", "Asia/Kolkata", "Australia/Lord_Howe", "America/Sao_Paulo", "Africa/Casablanca", "Europe/Dublin", "Europe/Moscow",
         "Pacific/Apia", "America/St_Johns", "Asia/Tehran", "Africa/Cairo", "Europe/Istanbul", "Asia/Pyongyang", "Antarctica/Troll", "America/Caracas", "America/Nuuk",
         "Australia/Sydney", "Pacific/Auckland", "America/Los_Angeles", "Asia/Tokyo", "Europe/London", "Asia/Gaza", "Pacific/Chatham", "Africa/Monrovia", "America/Santiago"]
# Those that are no names of files, and one that means nothing.
ODD_ZONES = ["", ":Europe/Paris", "UTC-8", "CET-1CEST,M3.5.0,M10.5.0/3", "<-03>3", "EST5EDT", "EST5EDT4,J60/1,300/-3:30", "AAA3BBB,M10.1.0/0,M2.3.6/24", "XYZ4XYD", "Mars/Phobos", "GMT0"]

MONTHS = "January February March April May June July August September October November December".split()
DAYS = "Sunday Monday Tuesday Wednesday Thursday Friday Saturday".split()
NAMES = ("IDLW NT CAT HST HDT YST YDT PST PDT MST MDT CST CDT EST EDT AST ADT WAT GMT UTC Z WET BST CET MET MEWT MEST CEST MESZ FWT FST EET EEST WAST WADT CCT JST EAST EADT GST "
         "NZT NZST NZDT IDLE").split()
SPECIAL = "yesterday noon midnight tea PM AM never now today".split()
NUMBERS = "zero one two three four five six seven eight nine ten last".split()
UNITS = "second minute hour day week month year".split()
OTHER = "ago at on the of T of this next in a an few date since hence before tomorrow fortnight quarter weekend s d w".split()
SEPS = [" "] * 8 + ["."] * 5 + ["", "-", ",", ", ", "/", ":", "_", "T", "  ", "+", "\t", "\n", "@"]


class Maker:
    """Texts for a moment; `about`: with days around that one, and spans that lead there."""

    def __init__(self, rng, now, about=None):
        self.rng, self.now, self.about = rng, now, about

    def date(self, spread=None):
        """A day, mostly near now."""
        r = self.rng
        t = (self.about or self.now) + r.randrange(-(spread or r.choice([5, 40, 400, 4000])) * 86400, r.choice([1, 15, 400]) * 86400)
        return datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=min(max(t, 0), 4102444799))

    def clock(self):
        r, h, m, s = self.rng, self.rng.randrange(25 if self.rng.random() < 0.05 else 24), self.rng.randrange(60), self.rng.randrange(61 if self.rng.random() < 0.1 else 60)
        return r.choice(["%02d:%02d" % (h, m), "%02d:%02d:%02d" % (h, m, s), "%d:%02d" % (h, m), "%d%s" % (h % 12 + 1, r.choice(["am", "pm", " PM", " am"])), "%d:%02d%s" % (h % 12 + 1, m, r.choice(["am", "pm"])),
                         "%02d:%02d:%02d.%03d" % (h, m, s, r.randrange(1000)), "%02d%02d%02d" % (h, m, s), "%02d%02d" % (h, m), "%02d" % h, "noon", "midnight", "tea"])

    def zone(self):
        r = self.rng
        h, m = r.choice([0, 1, 2, 3, 5, 8, 9, 11, 14, r.randrange(30)]), r.choice([0, 0, 0, 30, 45, r.randrange(70)])
        s = r.choice("+-")
        return r.choice(["Z", " UTC", " GMT", "%s%02d%02d" % (s, h, m), " %s%02d%02d" % (s, h, m), "%s%02d:%02d" % (s, h, m), "%s%02d" % (s, h), " " + r.choice(NAMES)])

    def day(self):
        r, d = self.rng, self.date()
        mon, m3 = MONTHS[d.month - 1], MONTHS[d.month - 1][:3]
        return r.choice(["%04d-%02d-%02d" % (d.year, d.month, d.day)] * 4 + ["%04d/%02d/%02d" % (d.year, d.month, d.day), "%04d.%02d.%02d" % (d.year, d.month, d.day),
                        "%02d/%02d/%04d" % (d.month, d.day, d.year), "%d/%d/%d" % (d.month, d.day, d.year), "%02d.%02d.%04d" % (d.day, d.month, d.year), "%d.%d.%02d" % (d.day, d.month, d.year % 100),
                        "%d/%d" % (d.month, d.day), "%04d-%d-%d" % (d.year, d.month, d.day), "%04d%02d%02d" % (d.year, d.month, d.day), "%04d-%02d" % (d.year, d.month), "%d" % d.year,
                        "%s %d %d" % (m3, d.day, d.year), "%s %d, %d" % (mon, d.day, d.year), "%d %s %d" % (d.day, m3, d.year), "%s %d" % (m3, d.day), "%s %d" % (mon, d.year), "%d %s" % (d.day, mon), mon, m3,
                        "%s, %d %s %d" % (DAYS[d.weekday()][:3], d.day, m3, d.year), "%d-%s-%d" % (d.day, m3, d.year), "%s.%d.%d" % (m3, d.day, d.year), "%dth of %s" % (d.day, mon)])

    def ago(self):
        r, unit = self.rng, self.rng.choice(UNITS)
        n = r.choice([1, 1, 2, 3, 5, 7, 10, 12, 14, 24, 30, 36, 48, 90, r.randrange(100), r.randrange(400)])
        if self.about and self.about < self.now and r.random() < 0.8:
            unit, long = r.choice(list(zip(UNITS, (1, 60, 3600, 86400, 604800, 2629746, 31556952))))
            n = (self.now - self.about) // long + r.choice([0, 0, 1])
        elif r.random() < 0.15:
            n = r.choice(NUMBERS + ["a"])
        sep = r.choice(". ")
        return "%s%s%s%s" % (n, sep if r.random() < 0.95 else "", unit + r.choice(["s", "s", ""]), r.choice([sep + "ago", ""]))

    def usual(self):
        """What people type."""
        r, k = self.rng, self.rng.random()
        if k < 0.35:
            return self.ago()
        if k < 0.45:
            return r.choice(["yesterday", "today", "now", "noon", "midnight", "never", "last week", "last month", "last year", "last.week", "one week ago", "a week ago", "this morning", "tea", ""])
        if k < 0.55:
            return "%s%s%s" % (r.choice(["last ", "last ", "last.", "", "two ", "next "]), self.case(r.choice(DAYS)[:r.choice([3, 9])]), r.choice(["", "", " at noon", " " + self.clock()]))
        if k < 0.6:
            return r.choice(["yesterday ", "yesterday at ", "today ", "today at ", "noon ", "midnight "]) + r.choice([self.clock(), "yesterday", "today"])
        if k < 0.75:
            return self.day()
        if k < 0.9:
            d = self.date()
            return "%04d-%02d-%02d%s%s%s" % (d.year, d.month, d.day, r.choice("T  "), "%02d:%02d%s" % (d.hour, d.minute, r.choice(["", ":%02d" % d.second])), r.choice(["", "", "Z", self.zone()]))
        if k < 0.95:
            return "@%d" % r.choice([(self.about or self.now) - r.randrange(10 ** 8), self.about or r.randrange(4 * 10 ** 9)]) + r.choice(["", "", " +0000", " -0730"])
        return "%d" % ((self.about or self.now) - (0 if self.about else r.randrange(10 ** 8)))

    def case(self, w):
        return self.rng.choice([w, w, w.lower(), w.lower(), w.upper()])

    def piece(self):
        r, k = self.rng, self.rng.random()
        if k < 0.12: return self.case(r.choice(MONTHS)[:r.choice([3, 3, 3, 4, 5, 9])])
        if k < 0.22: return self.case(r.choice(DAYS)[:r.choice([3, 3, 3, 4, 9])]) + r.choice(["", "", "s"])
        if k < 0.27: return self.case(r.choice(NAMES))
        if k < 0.40: return self.case(r.choice(SPECIAL))
        if k < 0.48: return self.case(r.choice(NUMBERS))
        if k < 0.64: return self.case(r.choice(UNITS)[:r.choice([9, 9, 9, 3, 4])]) + r.choice(["", "s", "s"])
        if k < 0.68: return r.choice(OTHER)
        if k < 0.82: return str(r.choice([r.randrange(13), r.randrange(32), r.randrange(100), r.randrange(1400), r.randrange(1960, 2110), r.randrange(10 ** 6), r.randrange(10 ** 8), r.randrange(10 ** r.randrange(1, 14))]))
        if k < 0.84: return "%0*d" % (r.randrange(1, 9), r.randrange(100))
        if k < 0.87: return self.clock()
        if k < 0.91: return self.day()
        if k < 0.94: return self.zone()
        if k < 0.97: return self.ago()
        return self.usual()

    def scattered(self):
        """The parts of one date, in any order."""
        r, d = self.rng, self.date()
        year = r.choice(["%d" % d.year, "%02d" % (d.year % 100), "%02d" % (d.year % 100), "0%d" % r.randrange(10)])
        parts = [r.choice(["%d" % d.day, "%02d" % d.day]), r.choice([MONTHS[d.month - 1][:3], MONTHS[d.month - 1], "%02d" % d.month, "%d" % d.month]), year, r.choice([self.clock(), "%02d:%02d:%02d" % (d.hour, d.minute, d.second)])]
        if r.random() < 0.5: parts.append(self.zone().strip())
        if r.random() < 0.3: parts.append(DAYS[d.weekday()][:3])
        r.shuffle(parts)
        return r.choice([" ", " ", " ", ", ", ",", "T", "."]).join(parts)

    def text(self):
        r, k = self.rng, self.rng.random()
        if k < 0.06:
            return self.scattered()
        if k < 0.35:
            return self.usual()
        if k < 0.45:
            return r.choice([" ", ".", ", "]).join(r.choice([self.day, self.clock, self.ago, self.usual])() for _ in range(2))
        s = "".join(x for _ in range(r.choice([1, 2, 2, 3, 3, 4, 5, 6])) for x in (self.piece(), r.choice(SEPS)))
        s = s[:-1] if r.random() < 0.7 else s
        if k > 0.75 and s:
            for _ in range(r.randrange(1, 4)):
                i, c = r.randrange(len(s)), r.choice("0123456789 .:-+/,TZ@\t\nadehmnopsy'%")
                s = r.choice([s[:i] + s[i + 1:], s[:i] + c + s[i:], s[:i] + c + s[i + 1:]]) or "x"
        return s


def changes(name):
    """Moments at which the clocks of a zone change."""
    if not zoneinfo:
        return []
    try:
        z = zoneinfo.ZoneInfo(name.lstrip(":"))
    except Exception:
        return []
    found, offset = [], lambda t: datetime.datetime.fromtimestamp(t, z).utcoffset()
    for a in range(0, 2 ** 31 + 10 ** 8, 40 * 86400):
        lo, hi = a, a + 40 * 86400
        if offset(lo) == offset(hi): continue
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if offset(mid) == offset(lo): lo = mid
            else: hi = mid
        found.append(hi)
    return found


def moment(rng, edges, live, first=0):
    k = rng.random()
    if first:   # only years with the rules of today
        return max(first, (rng.choice(edges) if edges and k < 0.5 else rng.randrange(first, 2100000000)) + rng.choice([0, 1, rng.randrange(-4000, 4000), rng.randrange(-15 * 86400, 15 * 86400), rng.randrange(8) * 86400]))
    if live:   # git's own clock has a say in dates like 12/01/2026
        return live + (rng.randrange(-300, 300) if k < 0.2 else rng.randrange(-700 * 86400, 0))
    if edges and k < 0.5:
        return rng.choice(edges) + rng.choice([0, rng.randrange(-4000, 4000), rng.randrange(-15 * 86400, 15 * 86400), rng.randrange(8) * 86400, rng.randrange(8) * 604800, rng.randrange(-4000, 4000) + rng.randrange(8) * 604800])
    if k < 0.6:
        return int(datetime.datetime(rng.randrange(1999, 2060), 1, 1, tzinfo=datetime.timezone.utc).timestamp()) + rng.randrange(-90000, 90000)
    return rng.randrange(900000000, 2500000000)


def version_of(text):
    a, b = re.search(r"(\d+)\.(\d+)", text).groups()
    return int(a) * 1000 + int(b)


def build(tree, o):
    version = version_of(open(tree + "/GIT-VERSION-FILE").read())
    out = "%s/ages_ref_%d%s" % (o.work, version, "_other" if o.libc else "")
    parts = [tree + "/" + p for p in ("common-main.o", "libgit.a", "xdiff/lib.a", "reftable/libreftable.a", "target/release/libgitcore.a") if os.path.exists(tree + "/" + p)]
    subprocess.run(["cc", "-O2", "-w", "-DNO_GETTEXT", "-I" + tree] + (["-DLIBC"] if o.libc else []) + [HERE + "/../ages_ref.c"] + ([o.libc] if o.libc else []) + parts + ["-lz", "-lpthread", "-lrt", "-ldl", "-lm", "-o", out], check=True)
    return version, out


def asked(git, texts, env):
    """The same from git itself, many at a time."""
    out = []
    groups = collections.defaultdict(list)
    for i, (now, text) in enumerate(texts): groups[now].append((i, text))
    answers = [None] * len(texts)
    for now, some in groups.items():
        for k in range(0, len(some), 200):
            part = some[k:k + 200]
            lines = subprocess.run([git, "rev-parse"] + ["--since=" + t for _, t in part], env=dict(env, GIT_TEST_DATE_NOW=str(now)), stdout=subprocess.PIPE, check=True).stdout.decode().splitlines()
            assert len(lines) == len(part)
            for (i, _), l in zip(part, lines): answers[i] = l[len("--max-age="):]
    return answers


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--work", required=True); p.add_argument("--trees", nargs="*", default=[]); p.add_argument("--git", nargs="*", default=[])
    p.add_argument("--seed", type=int, default=1); p.add_argument("--rounds", type=int, default=30); p.add_argument("--count", type=int, default=20000)
    p.add_argument("--how", default=""); p.add_argument("--libc"); p.add_argument("--zone"); p.add_argument("--all-zones", action="store_true")
    p.add_argument("--program", help="ages_fuzz, if it is not in DIR")
    o = p.parse_args()
    refs = [build(t, o) for t in o.trees]
    gits = [(version_of(subprocess.run([g, "version"], stdout=subprocess.PIPE).stdout.decode()), g) for g in o.git]
    program = o.program or o.work + "/ages_fuzz" + (".exe" if os.name == "nt" else "")
    count, whys, wrong, plain = 0, collections.Counter(), 0, collections.Counter()
    every = sorted(f[len("/usr/share/zoneinfo/"):] for f in glob.glob("/usr/share/zoneinfo/[A-Z]*/**", recursive=True) if os.path.isfile(f)) if o.all_zones else []
    for seed in range(o.seed, o.seed + o.rounds):
        rng = random.Random(seed)
        name = o.zone if o.zone is not None else rng.choice(every) if every else ZONES[seed % len(ZONES)] if rng.random() < 0.8 else rng.choice(ODD_ZONES)
        if os.name == "nt": name = None
        first = 1230000000 if o.how in ("clock", "hidden") else 0
        edges = [t for t in changes(name) if t > first] if name else []
        cases, usual = [], []
        few = [moment(rng, edges, 1) for _ in range(12)]
        if gits:
            import time
            few = [moment(rng, edges, int(time.time())) for _ in range(12)]
        while len(cases) < (o.count if not gits else 4000):
            now = rng.choice(few) if gits else moment(rng, edges, None, first)
            m = Maker(rng, now)
            usually = rng.random() < 0.3
            text = m.usual() if usually else m.text()
            if gits and re.search(r"\d[./-]\d", text) and not re.match(r"[a-zA-Z@ ]*\d{4}[./-]\d+[./-]\d+[^./-]*$", text): continue
            cases.append((now, text)); usual.append(usually)
        path = "%s/ages_cases%d" % (o.work, seed)
        with open(path, "wb") as f:
            for now, text in cases: f.write(b"%d %s\0" % (now, text.encode()))
        env = dict(os.environ)
        env.pop("TZ", None)
        if name is not None: env["TZ"] = name
        for version, ref in refs + gits:
            want = asked(ref, cases, env) if gits else subprocess.run([ref, path], env=env, stdout=subprocess.PIPE, check=True).stdout.decode().splitlines()
            got = subprocess.run([program, str(version), path] + ([o.how] if o.how else []), env=env, stdout=subprocess.PIPE, check=True).stdout.decode().splitlines()
            assert len(want) == len(got) == len(cases), (len(want), len(got), len(cases))
            for (now, text), w, g, u in zip(cases, want, got, usual):
                count += 1
                if u: plain["asked" if g[0] == "?" else "known"] += 1
                if g == "? the clock says something else than the file":
                    wrong += 1
                    if wrong <= 40: print("OUR ZONE FILE seed %d, TZ=%r, now %d, %r: %s" % (seed, name, now, text, g))
                if g[0] == "?":
                    whys[g[2:]] += 1
                    # Of what git says there, this is only passed on when it is a date that a commit can have.
                    if int(w) < 2 ** 62: whys["  of those, with a date that git can use"] += 1
                elif g != w:
                    wrong += 1
                    if wrong <= 40: print("DIFFERENT seed %d, git %d, TZ=%r, now %d, %r: git %s, we %s" % (seed, version, name, now, text, w, g))
        os.remove(path)
    print("%d comparisons, %d different; usual forms: %d known here, %d asked" % (count, wrong, plain["known"], plain["asked"]))
    for why, n in whys.most_common(): print("%9d %s" % (n, why))
    if count and sum(whys.values()) > count * 0.9 and o.how != "hidden": print("nearly everything was asked from git"); wrong += 1
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
