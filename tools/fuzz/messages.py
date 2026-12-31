"""Messages of commits whose last lines look like trailers, nearly do, belong to the line before, are comments or end the message; the
settings that change what a trailer is; and formats with `%(trailers)`. trailers.py asks about little else, and gen_repo.py and
gen_query.py take some from here."""
from common import pick

TOKENS = [b"Signed-off-by", b"signed-off-by", b"SIGNED-OFF-BY", b"Signed-off-By ", b"Reviewed-by", b"Co-authored-by", b"Acked-By", b"Fixes", b"fix", b"Fix", b"Bug", b"See", b"s", b"S", b"-", b"--", b"a-b", b"a_b", b"x1", b"9", b"http", b"https", b"key one", b"Conflicts", b"\xc3\xbc", b"I", b"i", b"Link", b"kind"]
SEPARATORS = [b":", b":", b": ", b": ", b": ", b":  ", b" :", b"\t: ", b"=", b" = ", b"#", b" #", b"://", b" ://", b"::", b"", b" ", b":\t", b":\r"]
VALUES = [b"A <a@example.com>", b"A <a@example.com>", b"Bob <bob@example.com>", b"", b" ", b"//example.com/x", b"https://example.com/1", b"1", b"42", b"x ", b"\ttab\t", b"J\xc3\xbcrgen", b"a, b", b"two  blanks", b"x\r", b"# no comment", b"a:b", b"x" * 90]
OTHERS = [b"plain text", b"text with: a colon", b"some.thing: x", b"- item", b"* item: x", b"foo", b"(cherry picked from commit 0123456789)", b"(cherry picked from commit ", b"(cherry picked", b"Signed-off-by:x", b"Signed-off-by: ", b": nothing in front", b":", b"---", b"--- a", b"--", b"---\t", b"\xc3\xbcber: x", b"1.2: y", b"\r", b"x\r"]
COMMENTS = [b"# comment", b"#", b"#no blank", b"# Fixes: 1", b"; other", b";", b"// slashes", b"x: comment or not", b"#: y"]
SPACED = [b" more", b"\tmore: x", b"  two", b" \t ", b" ", b"\t", b" # c", b" a: b", b"\tConflicts:", b"\tfile.c", b" \r"]
ENDS = [b"# ------------------------ >8 ------------------------", b"; ------------------------ >8 ------------------------", b"------------------------ >8 ------------------------", b"# ------------------------ >8 ------------------------x", b"Conflicts:", b"Conflicts: a", b"\tpath/x", b"\tsrc/a: b", b"# Conflicts:"]
BLANK = [b"", b"", b"", b"", b" ", b"\t", b"  \t", b"\r"]


def trailer(rng):
    return rng.choice(TOKENS) + rng.choice(SEPARATORS) + rng.choice(VALUES)


def paragraph(rng, kind):
    out = []
    for _ in range(rng.choice([1, 1, 2, 3, 4, 5, 9])):
        r = rng.random()
        if kind == "trailers":
            out.append(trailer(rng) if r < 0.75 else rng.choice(SPACED) if r < 0.9 else rng.choice(COMMENTS))
        elif kind == "mixed":
            out.append(rng.choice([b"Signed-off-by: ", b"(cherry picked from commit "]) + rng.choice(VALUES) if r < 0.3 else trailer(rng) if r < 0.45 else rng.choice(SPACED) if r < 0.6 else rng.choice(COMMENTS) if r < 0.68 else rng.choice(OTHERS))
        elif kind == "end":
            out.append(rng.choice(ENDS) if r < 0.5 else rng.choice(COMMENTS) if r < 0.75 else rng.choice(SPACED + BLANK) if r < 0.9 else rng.choice(OTHERS))
        else:
            out.append(rng.choice(OTHERS) if r < 0.7 else trailer(rng) if r < 0.85 else rng.choice(SPACED + COMMENTS))
    return out


def message(rng):
    if rng.random() < 0.03:
        return rng.choice([b"", b"\n", b"x", b"\n\n\n", b"Fix: x", b"Fix: x\n", b" ", b"#\n", b"a\0b\n\nFix: 1\n", b"a\n\nFix: 1\nBug\0: 2\n"])
    lines = [rng.choice(BLANK) for _ in range(rng.choice([0, 0, 0, 0, 0, 1, 2]))]
    if rng.random() < 0.94:
        lines += paragraph(rng, "text") if rng.random() < 0.4 else [b"subject"]
    for _ in range(rng.choice([1, 1, 1, 2, 3])):
        lines += [rng.choice(BLANK) for _ in range(rng.choice([1, 1, 1, 1, 2, 0]))]
        lines += paragraph(rng, pick(rng, [(5, "trailers"), (5, "mixed"), (1.5, "text"), (1, "end")]))
    if rng.random() < 0.35:
        lines += [rng.choice(BLANK) for _ in range(rng.randint(0, 2))] + paragraph(rng, "end")
    if rng.random() < 0.08:   # with an empty value first, git may take away blanks that stand in front of all this
        lines += [b"", rng.choice([b"Signed-off-by:", b"Fix:", b"Fix:\t"]), rng.choice([b"# c", b"#"]), rng.choice([b" ", b"\t", b" x"])]
    return b"\n".join(lines) + rng.choice([b"\n", b"\n", b"\n", b"\n", b"", b"\n\n", b"\n \n"])


NAMES = ["sign", "Sign", "fix", "Fix", "see", "s", "ack", "bug", "review", "co", "http", "-", "i", "a.b", "key one", ""]
KEYS = ["Signed-off-by", "Signed-off-by: ", "Fix", "Fix #", "Fixes", "See: ", "Acked-by= ", "", " ", "#", "I-see", "Bug", "k", "Reviewed-by"]


def settings(rng):
    out = []
    if rng.random() < 0.35:
        out.append(("trailer.separators", rng.choice([":", "=", "=:#", "#", "", ":=", "-:", " ", "a:", "://", "\u00fc:", "/", "#:", ".:", ":\n"])))
    for _ in range(pick(rng, [(6, 0), (3, 1), (2, 2), (1, 5)])):
        out.append(("trailer.%s.%s" % (rng.choice(NAMES), pick(rng, [(8, "key"), (0.6, "where"), (0.6, "ifExists"), (0.6, "ifMissing"), (0.6, "command"), (0.6, "cmd"), (0.3, "other")])), ""))
        name = out[-1][0].rpartition(".")[2]
        out[-1] = (out[-1][0], rng.choice(KEYS) if name in ("key", "command", "cmd", "other") else rng.choice({"where": ["end", "after", "Before", "start", "middle"], "ifExists": ["add", "replace", "doNothing", "addIfDifferent", "never"], "ifMissing": ["add", "doNothing", "x"]}[name]))
    if rng.random() < 0.03:
        out.append(rng.choice([("trailer.where", "end"), ("trailer.where", "nowhere"), ("trailer.ifexists", "add"), ("trailer.other", "x")]))
    if rng.random() < 0.2:
        out.append((rng.choice(["core.commentChar", "core.commentString"]), rng.choice(["#", ";", "x", "//", "auto", "Fix", " ", "\t", "-", "\u00fc"])))
        if rng.random() < 0.2:
            out.append((rng.choice(["core.commentChar", "core.commentString"]), rng.choice([";", "#"])))
    return out


TEXTS = [b"", b",", b"|", b"%x2C", b"%x2C ", b"%n", b"%%", b"%", b"%x0", b"%x00", b"%q", b" ", b" - ", b"; ", b"\t", b"\xc3\xbc", b"%x20", b"%xzz", b"x=y", b"(", b"%C(red", b"  "]


def options(rng):
    """What stands behind the colon, mostly right."""
    out = []
    for _ in range(pick(rng, [(5, 1), (4, 2), (2, 3), (1, 5), (0.3, 0)])):
        out.append(pick(rng, [
            (7, lambda: b"key=" + rng.choice(TOKENS + [b"signed-off-by", b"Fix #", b"", b":", b"See:", b"Reviewed-by::", b"https"]) + rng.choice([b"", b"", b":"])),
            (4, lambda: rng.choice([b"only", b"unfold", b"keyonly", b"valueonly"])),
            (3, lambda: rng.choice([b"only", b"unfold", b"keyonly", b"valueonly"]) + b"=" + rng.choice([b"true", b"false", b"yes", b"no", b"on", b"off", b"1", b"0", b"", b"True", b"NO", b"5", b"010", b"08", b"1k", b"-1", b"x", b"x", b"maybe", b"2x"])),
            (4, lambda: b"separator=" + rng.choice(TEXTS)), (3, lambda: b"key_value_separator=" + rng.choice(TEXTS)),
            (0.5, lambda: rng.choice([b"separator", b"key_value_separator", b"key", b"", b" only", b"only ", b"nothing", b"nothing=1", b"keyonlyx", b"key_value", b"Only", b"ke=x"]))])())
    return b",".join(out) + rng.choice([b"", b"", b"", b"", b"", b"", b"", b","])


PIECES = [b"%h", b"[", b"]", b"%n", b" ", b"%s", b"%b", b"%+s", b"%N", b"%+N", b"%-N", b"% N", b"%%N", b"%<(4)%N", b"%<(9)", b"%x00", b"%w(20,1,2)", b"%w()", b"%C(auto)", b"%Cred", b"x  ", b"x  ", b"x  ", b"\t", b"%%", b"%+%N"]


def format(rng):
    out = []
    for _ in range(rng.choice([1, 1, 2, 3])):
        out += [rng.choice(PIECES) for _ in range(rng.choice([0, 0, 1, 1, 2]))]
        if rng.random() < 0.92:
            pad = rng.choice([b"%<(20)", b"%<(30,trunc)", b"%>(12,ltrunc)", b"%><(40,mtrunc)", b"%>>(9)", b"%<|(30)", b"%<(12)%C(auto)"]) if rng.random() < 0.12 else b""
            place = pick(rng, [(3, b"(trailers)"), (12, lambda: b"(trailers:" + options(rng) + b")"), (0.2, b"(trailersx)"), (0.2, b"(trailers"), (0.2, b"(trailers:only"), (0.2, b"(Trailers)"), (0.2, b"(trailers )")])
            out.append(pad + b"%" + rng.choice([b"", b"", b"", b"", b"", b"+", b"-", b" "]) + (place() if callable(place) else place))
        out += [rng.choice(PIECES) for _ in range(rng.choice([0, 0, 1]))]
    return rng.choice([b"--format=", b"--format=", b"--format=format:", b"--pretty=tformat:"]) + b"".join(out)
