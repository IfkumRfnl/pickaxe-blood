#!/usr/bin/env python3
"""How sharp is patches.py? Builds gits that each have one wrong number or one wrong comparison in the code that prints, the mistakes
that somebody writing it again would make, and counts the seconds until each is found.

    mutants.py --source GIT_SOURCE [--git G] [--time SECONDS] [--only TEXT | --number N] [--make "NAME=VALUE ..."] [--jobs N]

GIT_SOURCE is a copy of git's source that has been built; it is changed and put back. --git is the same version, unchanged. A mistake
that is not found within the time is either one that patches.py should learn to find, or one that no input can show.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import time

from common import find_git, new_scratch

HERE = os.path.dirname(os.path.abspath(__file__))


def number(file, name, now, then):
    return ("%s %s for %s" % (name, then, now), file, "#define %s %s\n" % (name, now), "#define %s %s\n" % (name, then))


D, E, P, H = "xdiff/xdiffi.c", "xdiff/xemit.c", "xdiff/xprepare.c", "xdiff/xhistogram.c"
MUTANTS = [
    # Which lines are taken for changed
    number(D, "XDL_MAX_COST_MIN", "256", "255"), number(D, "XDL_HEUR_MIN_COST", "256", "257"), number(D, "XDL_SNAKE_CNT", "20", "21"), number(D, "XDL_K_HEUR", "4", "5"),
    number(P, "XDL_KPDIS_RUN", "4", "5"), number(P, "XDL_MAX_EQLIMIT", "1024", "30"), number(P, "XDL_SIMSCAN_WINDOW", "100", "99"),
    # Where a group of them lies
    number(D, "MAX_INDENT", "200", "40"), number(D, "MAX_BLANKS", "20", "19"), number(D, "START_OF_FILE_PENALTY", "1", "2"), number(D, "END_OF_FILE_PENALTY", "21", "22"), number(D, "TOTAL_BLANK_WEIGHT", "(-30)", "(-29)"),
    number(D, "POST_BLANK_WEIGHT", "6", "7"), number(D, "RELATIVE_INDENT_PENALTY", "(-4)", "(-3)"), number(D, "RELATIVE_INDENT_WITH_BLANK_PENALTY", "10", "11"), number(D, "RELATIVE_OUTDENT_PENALTY", "24", "25"),
    number(D, "RELATIVE_OUTDENT_WITH_BLANK_PENALTY", "17", "18"), number(D, "RELATIVE_DEDENT_PENALTY", "23", "24"), number(D, "RELATIVE_DEDENT_WITH_BLANK_PENALTY", "17", "18"), number(D, "INDENT_WEIGHT", "60", "59"),
    number(D, "INDENT_HEURISTIC_MAX_SLIDING", "100", "99"),
    ("the first of equal scores, not the last", D, "score_cmp(&score, &best_score) <= 0", "score_cmp(&score, &best_score) < 0"),
    ("a tab goes to a multiple of four", D, "ret += 8 - ret % 8;", "ret += 4 - ret % 4;"),
    ("a CR is no blank for the indentation", D, "if (!XDL_ISSPACE(c))\n\t\t\treturn ret;", "if (!XDL_ISSPACE(c) || c == '\\r')\n\t\t\treturn ret;"),
    ("a group is not moved beside the other side's", D, "} else if (end_matching_other != -1) {", "} else if (0) {"),
    ("joined groups are not moved again", D, "} while (groupsize != g.end - g.start);", "} while (0);"),
    ("histogram: joined groups are not compared again", D, "if (go.end != go.start &&\n\t\t\t\tXDF_DIFF_ALG", "if (0 && go.end != go.start &&\n\t\t\t\tXDF_DIFF_ALG"),
    ("histogram: 63 lines of a kind", H, "index.max_chain_length = 64;", "index.max_chain_length = 63;"),
    # Hunks and what is written behind @@
    ("hunks are joined one line later", E, "if (distance > max_common)", "if (distance > max_common + 1)"),
    ("hunks are joined one line earlier", E, "if (distance > max_common)", "if (distance >= max_common)"),
    ("79 bytes behind @@", E, "char buf[80];", "char buf[79];"),
    ("$ begins no name", E, "*rec == '_' || /* also identifier? */\n\t\t\t *rec == '$')", "*rec == '_')"),
    ("blanks at the end of the text behind @@", E, "while (0 < len && isspace((unsigned char)rec[len - 1]))", "while (0)"),
    ("the text behind @@ from the first line of the hunk", E, "s1 - 1, funclineprev);", "s1, funclineprev);"),
    ("the whole match, not its first group", "xdiff-interface.c", "i = pmatch[1].rm_so >= 0 ? 1 : 0;", "i = 0;"),
    ("a CR belongs to the line that a rule sees", "xdiff-interface.c", "if (len > 1 && line[len-2] == '\\r')", "if (0)"),
    ("a rule with ! only skips itself", "xdiff-interface.c", "if (reg->negate)\n\t\t\t\treturn -1;\n\t\t\tbreak;", "if (reg->negate)\n\t\t\t\tcontinue;\n\t\t\tbreak;"),
    ("css: letters are not alike", "userdiff.c", 'IPATTERN("css",', 'PATTERNS("css",'),
    ("python: no async", "userdiff.c", r"(class|(async[ \t]+)?def)[ \t]", r"(class|def)[ \t]"),
    ("cpp: a label may be a head", "userdiff.c", r'"!^[ \t]*[A-Za-z_][A-Za-z_0-9]*:[[:space:]]*($|/[/*])\n"', '""'),
    ("scheme: only one blank before (def", "userdiff.c", r'"^  ?(\\([Dd][Ee][Ff].*)$",', r'"^ (\\([Dd][Ee][Ff].*)$",'),
    ("markdown: four blanks before #", "userdiff.c", r'"^ {0,3}#{1,6}[ \t].*",', r'"^ {0,4}#{1,6}[ \t].*",'),
    ("a program's own rule is taken for a basic one", "userdiff.c", "return parse_funcname(&drv->funcname, k, v, REG_EXTENDED);", "return parse_funcname(&drv->funcname, k, v, 0);"),
    # Texts
    ("a NUL at byte 8001 counts", "xdiff-interface.c", "#define FIRST_FEW_BYTES 8000", "#define FIRST_FEW_BYTES 8001"),
    ("a NUL at byte 8000 does not", "xdiff-interface.c", "#define FIRST_FEW_BYTES 8000", "#define FIRST_FEW_BYTES 7999"),
    # --stat
    ("the graph is scaled only when it does not fit", "diff.c", "if (graph_width <= max_change) {", "if (graph_width < max_change) {"),
    ("a graph is rounded another way", "diff.c", "return 1 + (it * (width - 1) / max_change);", "return (it * width + max_change - 1) / max_change;"),
    ("the smaller part of a graph is what is left", "diff.c", "if (add < del) {\n\t\t\t\tadd = scale", "if (add >= del) {\n\t\t\t\tadd = scale"),
    ("a graph has at least five columns", "diff.c", "if (graph_width < 6)\n\t\t\t\tgraph_width = 6;", "if (graph_width < 5)\n\t\t\t\tgraph_width = 5;"),
    ("a cut name does not begin with a folder", "diff.c", "if (slash)\n\t\t\t\tname = slash;", "if (0)\n\t\t\t\tname = slash;"),
    ("letters of --stat counted by bytes", "diff.c", "len = utf8_strwidth(file->print_name);", "len = strlen(file->print_name);"),
    ("Bin is one column narrower", "diff.c", "int w = 14 + decimal_width(file->added)", "int w = 13 + decimal_width(file->added)"),
    # Names and moved files
    ("{a => b} may take the slash twice", "diff.c", "pfx_adjust_for_slash = (pfx_length ? 1 : 0);", "pfx_adjust_for_slash = 0;"),
    ("a likeness is rounded", "diff.c", "return p->score * 100 / MAX_SCORE;", "return (p->score * 100 + MAX_SCORE / 2) / MAX_SCORE;"),
    ("a DEL is not quoted", "quote.c", "return cq_lookup[(unsigned char)c] + quote_path_fully > 0;", "return c != 0x7f && cq_lookup[(unsigned char)c] + quote_path_fully > 0;"),
    ("empty files are no copies of each other", "diffcore-rename.c", "score = (int)(src_copied * MAX_SCORE / max_size);", "score = (int)(src_copied * (MAX_SCORE - 1) / max_size);"),
]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source", required=True)
    p.add_argument("--git", default="git")
    p.add_argument("--time", type=int, default=60)
    p.add_argument("--only", default="")
    p.add_argument("--number", type=int, help="only this one of them, counted from 0")
    p.add_argument("--make", default="NO_TCLTK=1 NO_GETTEXT=1 NO_PERL=1 NO_PYTHON=1 NO_EXPAT=1")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--seeds", default="0:1000000")
    o = p.parse_args()
    git, source, scratch, missed = find_git(o.git), os.path.abspath(o.source), new_scratch("mutants-"), 0
    build = lambda: subprocess.run(["make", "-j%d" % o.jobs, *o.make.split(), "git"], cwd=source, capture_output=True)
    try:
        for n, (what, file, old, new) in enumerate(MUTANTS):
            if o.only not in what or o.number not in (None, n):
                continue
            path = os.path.join(source, file)
            with open(path) as f:
                text = f.read()
            # The number of blanks and tabs is not what this is about.
            found = list(re.finditer(re.sub(r"(\\?\s)+", lambda m: r"\s+", re.escape(old.strip())), text))
            if len(found) != 1:
                print("%-52s its place is there %d times" % (what, len(found)), flush=True)
                missed += 1
                continue
            m = found[0]
            try:
                with open(path, "w") as f:
                    f.write(text[:m.start()] + new.strip() + text[m.end():])
                r = build()
                if r.returncode:
                    print("%-52s does not build: %s" % (what, r.stderr.decode()[-300:]), flush=True)
                    missed += 1
                    continue
                began = time.time()
                out = subprocess.run([sys.executable, os.path.join(HERE, "patches.py"), "--program", os.path.join(source, "git"), "--git", git, "--time", str(o.time), "--jobs", str(o.jobs), "--seeds", o.seeds,
                                      "--keep-going", "1", "--shrink", "10", "--save", os.path.join(scratch, "failures")], capture_output=True).stdout.decode("latin-1").splitlines()
                first = next((i for i, x in enumerate(out) if x.startswith("DIFFERENCE ")), None)
                missed += first is None
                shown = [x.strip()[:110] for x in out[first + 1:first + 5]] if first is not None else [x for x in out if x.startswith("patches:")]
                print("%-52s %s\n    %s" % (what, "not found" if first is None else "found after %.0f s, with the time to narrow it down" % (time.time() - began), "\n    ".join(shown)), flush=True)
            finally:
                with open(path, "w") as f:
                    f.write(text)
        build()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    if o.number is None:
        print("mutants: %d not found" % missed)
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
