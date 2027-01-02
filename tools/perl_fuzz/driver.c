/*
 * The reference for src/perl.blood: random patterns of Perl and random lines, and what the library says of them that git uses for
 * `git log -P`, used the way grep.c does. Needs PCRE2 10.30 or newer: cc -O2 driver.c -lpcre2-8. Each version of it is another reference.
 *
 *   driver gen SEED PATTERNS > cases     random cases
 *   driver everyday SEED PATTERNS > cases   patterns as people write them, and lines made out of them
 *   driver around SEED PATTERNS > cases     the same, and each of them looks around; of the others a fourth does
 *   driver spelt SEED PATTERNS > cases      random cases and others by turns, with names, comments, quoted text, `(?x)` and numbers of characters
 *   driver risky SEED PATTERNS > cases      patterns in which machine code may lose a match, and lines with one behind others that nearly are
 *   driver pairs PART > cases            each kind of character behind a repetition of each other one, on all lines of two; in parts 0 to 3
 *   driver faults probes                 the mistakes that this version makes in machine code, by the output of `perl_fuzz probes`:
 *                                        for bytes and for UTF-8, as `perl_fuzz` wants them
 *   driver check cases answers           compares those of run.blood with the library's
 *   driver kinds answers                 the same for every character: `run.blood kinds` says what it takes them for
 *
 * The library is asked in every way in which a git could ask it: for bytes, for UTF-8 with and without the letters of Unicode, with any
 * of five ends of a line, and with and without machine code. Each of our answers says yes or no only if all of those do that are possible.
 *
 * A case is: a byte that is 1 when the case does not matter, u16 length, pattern, u8 number of lines, and for each a u32 length, a u32
 * place to go on from, and the line.
 */
#define PCRE2_CODE_UNIT_WIDTH 8
#include <pcre2.h>
#ifndef PCRE2_MATCH_INVALID_UTF
#define PCRE2_MATCH_INVALID_UTF 0
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

static uint64_t state;
static unsigned rnd(unsigned n)
{
	state ^= state << 13; state ^= state >> 7; state ^= state << 17;
	return (unsigned)((state >> 11) % n);
}

/* The first ones are common on purpose. */
static const char *atoms[] = {
	"a", "b", "c", "A", "k", "s", "K", "S", "_", "1", " ", "x", "a", "b", " ", "é", "É", "ß", "ж", "中", "ー", "€", "—", "“",
	"\xc2\xa0", "\xe2\x80\x83", "😀", "✅", "⚠️", "\xcc\x81", "\xd9\xa0", "²", "ª", "K", "ſ", "\xff", "\xe9", "\xc3", "\xe2\x82",
	"\x80", "\xed\xa0\x80", "\x85", "\xc2\x85", "\xe2\x80\xa8", "\t", ".", "-", "9", "{", "}", "\r", "\r", "\v", "\f", ":", "(", ")", "#", "/", "ǅ", "ⅷ", "\xe1\xa0\x8e",
};
#define NATOMS (sizeof(atoms) / sizeof(*atoms))

static char out[1 << 17];
static size_t len;
static int around;   /* this pattern is to look around */
static int risky;    /* this one is to have choices and repetitions */
static int spelt;    /* this one is to be written in some other way */
static int spaced;   /* there is a `(?x)` */
static int named;    /* so many groups have a name */
static const char *pick[4];
#define ONE(list) (list)[rnd(sizeof(list) / sizeof(*(list)))]

static void add(const char *s) { size_t n = strlen(s); memcpy(out + len, s, n); len += n; }

static int is_text(const char *s)
{
	pcre2_match_data *m = NULL;
	(void)m;
	for (; *s; s++) {
		unsigned char c = *s;
		int more = c < 0x80 ? 0 : c < 0xc2 ? -1 : c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
		if (more < 0 || (c == 0xed && (unsigned char)s[1] >= 0xa0)) return 0;
		while (more--) if (((unsigned char)*++s & 0xc0) != 0x80) return 0;
	}
	return 1;
}

static const char *spellings[] = { "(?#x)", "(?# a|b)", "\\Qa.b\\E", "\\Q|)\\E", "\\Qab\\E+", "\\E", "\\Q\\E", "\\Qa", "a(?#x)*", "(?x) a b ", "(?x)", "(?x: a b)", "(?-x)", "(?-x: a)", "(?x) a # b", "(?x)(a # b", "\\ ", "\\#", "#", " ", "(?xx)", "(?x) a +", "(?x)a {2}", "(?i)", "(?m)", "(?m)^a", "(?-m)^a", "(?m:^b)", "(?im-sx:a)",
	"\\x61", "\\x{61}", "\\x{0062}", "\\x6", "\\x", "\\x{}", "\\x{100}", "\\x{e9}", "\\xe9", "\\xE9", "\\x85", "\\x{a0}", "\\x0d", "\\x00", "\\141", "\\142+", "\\0141", "\\012", "\\015", "\\14", "\\351", "\\400", "\\777", "\\o{141}", "\\o{}", "\\o{9}", "\\o{351}", "\\o{400}", "\\cA", "\\ca", "\\cM", "\\cI", "\\cK", "\\c@", "\\c",
	"\\h", "\\h+", "\\H", "\\H+", "\\v", "\\V", "\\V*", "\\N", "\\N+", "\\N*?", "(?s)\\N", "(?s).", "\\N{U+61}", "\\N{2}", "\\Z", "\\Z", "a\\Z", "\\Z\\r", "\\Z$", "(?=\\Z)", "(?!\\Z)", "\\Z+", "\\G", "\\Ga", "(?=\\G)", "(?<=\\G)",
	"[\\x61b]", "[\\x{e9}]", "[^\\xe9]", "[\\x61-\\x63]", "[\\141-c]", "[\\61]", "[\\o{141}]", "[\\h]", "[^\\h]+", "[\\v]", "[^\\v]", "[\\hb]", "[\\h\\w]", "[\\H]", "[\\V]", "[\\h-a]", "[\\cI]", "[\\N]", "[\\Qa]\\E]", "[\\h\\W]", "[\\h[:alpha:]]", "[[:^digit:]\\v]", "[ #]",
	"(?<n>a)", "(?<n>b)", "(?P<m>b)", "(?P<m>a|b)+", "(?'o'a)", "(?'o'ab)?", "(?<A_1>a|b)", "(?<1>a)", "(?<n a>b)", "(?<>a)", "(?<abcdefghijklmnopqrstuvwxyz_012345>a)", "(?<abcdefghijklmnopqrstuvwxyz_0123456>a)", "(?P'p'a)", "(?<é>a)", "(?|a|b)", "(?|(a)|(b))", "(?|(a)|b)+", "(?|(?<u>a)|(?<w>b))", "(?|(?<u>a)|(b))", "(?|a",
	"(?x: a b) a", "(?x:a) b", "((?x) a b) a", "((?x)a|b ) a", "(?<n>a)|(?<n>b)", "(?<n>a|(?<n>b))", "(?'n'a)(?P<n>b)", "(?<n>a)(?<m>b)(?<n>c)?" };

static void literal(void)
{
	const char *s = pick[rnd(4)];
	if (!is_text(s)) s = "a";
	if (strchr(".*+?{}()[]|\\^$", *s) && rnd(9)) add("\\");
	else if (!rnd(40) && strchr("_ :-#/", *s)) add("\\");
	add(s);
}

static void bracket(void)
{
	static const char *classes[] = { "[:alpha:]", "[:digit:]", "[:space:]", "[:upper:]", "[:lower:]", "[:alnum:]", "[:punct:]", "[:word:]", "[:^alpha:]", "[:^space:]",
		"[:print:]", "[:graph:]", "[:cntrl:]", "[:blank:]", "[:xdigit:]", "[:ascii:]", "[=a=]", "[.a.]" };
	static const char *ranges[] = { "a-z", "A-Z", "0-9", "a-c", "a-b", " -~", "b-a", "A-z", "[-_", "\\t-\\r", "+--", "é-ê", "a-\\d", "--9" };
	static const char *escapes[] = { "\\w", "\\d", "\\s", "\\W", "\\D", "\\S", "\\]", "\\-", "\\\\", "\\b", "\\x41", "\\n", "\\h", "\\." };
	int n = 1 + rnd(3);
	add(rnd(3) ? "[" : "[^");
	if (!rnd(12)) add("]");
	while (n--)
		switch (rnd(10)) {
		case 0: case 1: add(ranges[rnd(rnd(6) ? 6 : 14)]); break;
		case 2: add(classes[rnd(rnd(8) ? 10 : 18)]); break;
		case 3: case 4: add(escapes[rnd(rnd(6) ? 6 : 14)]); break;
		case 5: add(rnd(4) ? "_" : "-"); break;
		default: { const char *s = pick[rnd(4)]; add(is_text(s) && *s != '\\' && *s != ']' ? s : "b"); }
		}
	if (!rnd(12)) add("-");
	add("]");
}

static void expression(int depth);

static void times(void)
{
	static const char *counts[] = { "*", "+", "?", "*", "{2}", "{0,1}", "{1,3}", "{2,}", "{0}", "{1}", "{0,}", "{0,3}", "{3,1}", "{,2}", "{x", "{1,2", "{ 1}", "{12,30}" };
	add(counts[rnd(rnd(3) ? 4 : 18)]);
	if (!rnd(4)) add(rnd(3) ? "?" : "+");
}

static void atom(int depth)
{
	static const char *operators[] = { "\\w", "\\W", "\\s", "\\S", "\\d", "\\D", "\\b", "\\B", "^", "$", "^", "$", "\\b", "\\A", "\\z", "\\Z" };
	static const char *rare[] = { "(?i)", "(?s)", "(?-i)", "(?i)", "(?m)", "(?x)", "(?=a)", "(?!b)", "(?<=a)", "(?<!b)", "\\1", "\\K", "\\R", "\\X", "\\p{L}", "\\h", "\\N", "\\v", "(?>a+)", "(?#x)", "(*FAIL)", "(*SKIP)",
		"\\Qa.b\\E", "\\x{e9}", "\\x61", "\\xe9", "\\0", "\\e", "\\t", "\\r", "\\n", "\\cA", "\\G", "(?R)", "(?<n>a)", "(?P<m>b)", "\\_", "\\i", "{", "{2", "}", "]", "(?i-s:", "(?|a|b)", "\\E" };
	if (spelt && !rnd(4)) { add(ONE(spellings)); if (!rnd(6)) add(rnd(2) ? "*" : "{1,2}"); return; }
	if (around && !rnd(5) && depth < 3) {
		static const char *looks[] = { "(?=", "(?!", "(?<=", "(?<!" };
		add(ONE(looks)); if (rnd(2)) literal(); else expression(depth + 1); add(")");
		return;
	}
	switch (rnd(14)) {
	case 0: case 1: add("."); break;
	case 2: case 3: bracket(); break;
	case 4: case 5: case 6: add(ONE(operators)); break;
	case 7: case 8:
		if (depth < 3) {
			static const char *opens[] = { "(", "(?:", "(", "(?:", "(?i:", "(?s:", "(?-i:", "(?si:" };
			add(opens[rnd(rnd(3) ? 4 : 8)]); expression(depth + 1); add(")");
			break;
		}
		/* fallthrough */
	case 9: if (!rnd(12)) { add(ONE(rare)); break; }
		/* fallthrough */
	default: literal();
	}
	if (!rnd(3)) times();
}

static void expression(int depth)
{
	int branches = rnd(4) ? 1 : 2 + rnd(2);
	while (branches--) {
		int n = rnd(12) ? 1 + rnd(4) : 0;
		while (n--) atom(depth);
		if (branches) add("|");
	}
}

/* Patterns that people give to --grep, and some that are hard for the library. */
static const char *usual[] = {
	"\\bfix(es|ed)?\\b", "fix.*crash", "^(feat|fix)(\\(.+\\))?!?:", "#\\d+", "(?i)wip", "\\[(ui|core)\\]", "(close|fix|resolve)[sd]? #\\d+", "^Merge (branch|pull request)", "a.*b.*c", "\\w+@\\w+\\.\\w{2,}", "^\\s*$",
	"^[a-z]+(\\([a-z ]+\\))?: [A-Z]", "(a|b)*c", "(?:a|b)*[xk]", "((a|b)(a|b))*x", "(\\w+\\s?)*$", "(a+)+b", "(?:\\w+ )*k", "(?:a+|b+)*?x", "(((a)|(b))c?)*x", "(a|ab|b)*[xk]", "\\w*\\w*\\w*\\w*x", ".*.*.*[xk]", "(.)+k", "(?:[ab] ?)+$",
	"(a|b)*", "(a|b)+$", "(?:(?:(?:a|b)|x)|k)*s", "(a(b(c(k)?)?)?)*x", "\\d++", "a*+b", "[^b]++b", "\\w++ ", "(?:\\w++ )+k", "a|b|c|ab|abc", "(a|ab)(c|bcd)", "a??b", "a+?", ".*?b", "^.*?$", "(a|b|)x", "(?:ab?|b)+?k",
	"^Signed-off-by: .* <.*@example\\.com>$", "a{1,3}?b", "(ab){2,}", "(?:a|b){3,20}k", "[[:alpha:]]+ [[:digit:]]", "\\S+\\s+\\S+\\s+x", "(?:x|y|z|a|b|c|k)*s", "(?:(a)|(b)|(c))*(x|k)", "([ab]{1,3})*[xk]", "(a?b){0,40}x",
	"^(?!Merge).*a", "a(?=\\w)", "a(?!\\w)", "(?<!\\w)a(?!\\w)", "(?<=a)b", "(?<![ab])k", "^(?!.*a).*b", "^((?!ab).)*$", "^((?!a).*)$", "^(?=.*a)(?=.*b)", "a(?!b|c)", "^(?!a|b)", "^(?!.*(a|b)).*$", "(?:(?!a)\\w)+x", "(a|b)+(?=c)", "(?=\\w*b)[ab]+k", "^(?!a+b)(a|b)*x",
};

static void put(const void *p, size_t n) { fwrite(p, 1, n, stdout); }

static void generate(uint64_t seed, long patterns)
{
	if (seed) state = seed * 0x9e3779b97f4a7c15u + 1;
	while (patterns--) {
		int i, lines = 8, known;
		uint8_t flag = rnd(4) == 0, count = lines;
		uint16_t n;
		/* Mostly ASCII, or nothing would be matched often. */
		for (i = 0; i < 4; i++) pick[i] = atoms[rnd(rnd(3) ? 15 : flag && rnd(3) ? 15 : NATOMS)];
		len = 0;
		around = !rnd(4);
		known = !rnd(4);
		if (known) { add(ONE(usual)); for (i = 0; i < 4; i++) if (rnd(3)) pick[i] = atoms[rnd(12)]; }
		else if (rnd(8)) expression(0);
		else for (i = rnd(10); i >= 0; i--) {
			static const char soup[] = "ab()[]{}*+?|\\^$.-,1:=]a";
			char c[2] = { soup[rnd(sizeof(soup) - 1)], 0 };
			add(c);
		}
		if (!len) add("a");
		if (len > 900) len = 1, out[0] = 'a';
		n = len;
		put(&flag, 1); put(&n, 2); put(out, n); put(&count, 1);
		while (lines--) {
			uint32_t m, from;
			int few = rnd(4);
			len = 0;
			/* Long ones are what the library may give up at. */
			i = rnd(known ? 6 : 30) ? rnd(rnd(8) ? 14 : 60) : known ? rnd(rnd(3) ? 400 : 3000) : rnd(3) ? 300 : rnd(3000);
			while (i-- > 0) {
				const char *s = rnd(4) ? pick[rnd(4)] : atoms[rnd(rnd(3) ? 15 : NATOMS)];
				if (few && (unsigned char)*s >= 0x80) s = "b";
				if (few > 1 && (*s == '\r' || *s == '\v' || *s == '\f')) s = " ";
				add(s);
			}
			if (!rnd(20)) add("\r");
			m = len;
			from = m ? rnd(m) : 0;
			while (from < m && ((unsigned char)out[from] & 0xc0) == 0x80) from++;
			put(&m, 4); put(&from, 4); put(out, m);
		}
	}
}

/*
 * What people write: words and their forms, something optional in front, a few characters of a kind, and then the rest of the line. The
 * lines are made out of the pattern, so that they match it or nearly do. Machine code has lost matches just there, see src/perl_faults.blood.
 */
typedef struct Part Part;
struct Part { int kind, kids, low, high; const char *text, *chars, *times; Part *kid[8]; };
enum { TEXT, KIND, GROUP, ROW, MARK, LOOK };
static Part parts[400];
static int used;

static const char *forms[][4] = {
	{ "added", "add", "adds", "adding" }, { "fixes", "fix", "fixed", "fi" }, { "closes", "close", "closed", "clos" }, { "tests", "test", "testing", "te" }, { "config", "conf", "configs", "con" },
	{ "imports", "import", "imp", "imported" }, { "docs", "doc", "do", "documents" }, { "Reverts", "Revert", "Rev", "Reverted" }, { "GH-", "#", "PR #", "PR" }, { "release", "rel", "releases", "r" },
	{ "ab", "a", "abc", "b" }, { "ba", "b", "bc", "c" }, { "a", "b", "c", "ab" }, { "en", "de", "dis", "e" }, { "core", "ui", "u", "core/ui" }, { "the", "a", "an", "th" },
};
static const char *words[] = { "helper", "user", "module", "crash", "support", "api", "v", "feat", "s", "e", "a", "b", "c", "ab", "1.20", "2.00", "12", "0", "x", "he", "us", "fix", "bug" };
static const char *between[] = { " ", " ", "-", ": ", ".", "#", "/", "(", ")", ", ", "_" };
static const char *optional[] = { "s", "v", "-", "#", "(", "s", "e", "a", "b", "re", "un", "x", "1", "[", "é" };
static const char *kinds_of[][2] = {
	{ ".", "ab1 -ex" }, { "\\w", "abced1_x" }, { "\\d", "0123" }, { "\\S", "ab1.-d" }, { "\\s", " " }, { "[a-z]", "abcdexs" }, { "[A-Z]", "ABRX" }, { "[0-9]", "012" }, { "[^ ]", "ab1." }, { "[a-c]", "abc" },
	{ "[bc]", "bc" }, { "[^a]", "bc1 " }, { "[a-z0-9]", "ab12x" }, { "[\\w.]", "ab1." }, { "[ab]", "ab" }, { ".", "abcd" }, { "\\w", "abc" }, { "\\d", "00" }, { "a", "a" }, { "[a-zA-Z]", "abXs" }, { "[^ab]", "cd" }, { "\\D", "ab-" },
};
static const struct { const char *text; int low, high; } counted[] = {
	{ "", 1, 1 }, { "*", 0, 4 }, { "+", 1, 4 }, { "*", 0, 3 }, { "+", 1, 3 }, { "?", 0, 1 }, { "{2}", 2, 2 }, { "{3}", 3, 3 }, { "{2,}", 2, 4 }, { "{1,2}", 1, 2 }, { "{2,4}", 2, 4 }, { "{0,2}", 0, 2 }, { "{1,}", 1, 3 }, { "*?", 0, 3 }, { "+?", 1, 3 },
	{ "??", 0, 1 }, { "{2}?", 2, 2 }, { "{0,3}", 0, 3 }, { "{0,}", 0, 3 }, { "{4}", 4, 4 }, { "{2,}?", 2, 4 }, { "{5,}", 5, 7 }, { "++", 1, 4 },
};

static Part *part(int kind, const char *text)
{
	Part *p = &parts[used++];
	memset(p, 0, sizeof(*p));
	p->kind = kind; p->text = text; p->low = p->high = 1; p->times = "";
	return p;
}

static void repeat(Part *p, int from, int to) { int i = from + rnd(to - from); p->times = counted[i].text; p->low = counted[i].low; p->high = counted[i].high; }

static Part *row(int depth, int most);

static Part *kind(int from, int to)
{
	int k = rnd(sizeof(kinds_of) / sizeof(*kinds_of));
	Part *p = part(KIND, kinds_of[k][0]);
	p->chars = kinds_of[k][1];
	repeat(p, from, to);
	return p;
}

static Part *either(void)
{
	Part *p = part(GROUP, rnd(3) ? "(" : "(?:");
	int k = rnd(sizeof(forms) / sizeof(*forms)), i;
	p->kids = 2 + !rnd(3);
	for (i = 0; i < p->kids; i++) p->kid[i] = part(TEXT, forms[k][rnd(4)]);
	return p;
}

/* `(?=\w)`, `(?!es|ed)`, `(?<!-)`. Behind it mostly something of one length, as not every version takes another. */
static Part *look(int behind)
{
	static const char *looks[] = { "(?=", "(?!", "(?<=", "(?<!" };
	Part *p = part(LOOK, looks[2 * behind + rnd(2)]), *q;
	int k = rnd(sizeof(forms) / sizeof(*forms)), i;
	p->kids = rnd(3) ? 1 : 2 + rnd(2);
	for (i = 0; i < p->kids; i++)
		switch (rnd(8)) {
		case 0: case 1: case 2: p->kid[i] = part(TEXT, forms[k][rnd(4)]); break;
		case 3: p->kid[i] = part(TEXT, rnd(2) ? ONE(between) : ONE(words)); break;
		case 4: case 5: p->kid[i] = behind && rnd(12) ? rnd(3) ? kind(0, 1) : kind(6, 8) : rnd(2) ? kind(0, 1) : kind(1, 23); break;
		case 6:
			q = p->kid[i] = part(ROW, "");
			q->kid[q->kids++] = behind ? kind(0, 1) : kind(0, 5);
			q->kid[q->kids++] = rnd(4) ? part(TEXT, ONE(words)) : either();
			if (!rnd(4)) q->kid[q->kids++] = part(MARK, rnd(2) ? "\\b" : "$");
			break;
		default: p->kid[i] = rnd(2) ? part(TEXT, ONE(words)) : part(MARK, rnd(3) ? "\\b" : rnd(2) ? "$" : "^");
		}
	return p;
}

/* A text out of this part, or the beginning or the end of one: what is looked for is often there as well, and then it is easily mixed up. */
static const char *echo(const Part *p)
{
	static const char letters[][2] = { "a", "b", "c", "d", "e", "f", "h", "i", "l", "m", "n", "o", "p", "r", "s", "t", "u", "v", "x", "#", "1", "2" };
	const char *s = NULL, *from;
	size_t i;
	while (p->kids) p = p->kid[rnd(p->kids)];
	if (p->kind == TEXT) s = p->text; else if (p->kind == KIND) s = p->chars;
	if (!s || !*s) return NULL;
	if (p->kind == TEXT && !rnd(3)) return s;
	if (p->kind == TEXT && rnd(2)) return s + rnd(strlen(s));
	from = s + rnd(strlen(s));
	for (i = 0; i < sizeof(letters) / sizeof(*letters); i++) if (letters[i][0] == *from) return letters[i];
	return NULL;
}

static void insert(Part *p, int at, Part *one) { if (p->kids < 8) { memmove(p->kid + at + 1, p->kid + at, (p->kids - at) * sizeof(one)); p->kid[at] = one; p->kids++; } }

static Part *look_around(Part *p)
{
	int sort = rnd(8), i;
	if (sort < 4) insert(p, p->kids, look(0));
	if (sort > 2 && sort < 6) insert(p, 0, look(rnd(4) != 0));
	if (sort > 5) insert(p, rnd(p->kids + 1), look(!rnd(4)));
	if (!rnd(6)) {   /* `((?!fix).)*` */
		Part *g = part(GROUP, rnd(2) ? "(" : "(?:"), *q = part(ROW, "");
		g->kid[g->kids++] = q; q->kid[q->kids++] = look(0); q->kid[q->kids++] = kind(0, 1);
		repeat(g, 1, 6);
		insert(p, rnd(p->kids + 1), g);
	}
	for (i = 0; i < p->kids; i++) if (p->kid[i]->kind == LOOK && rnd(2)) {
		const char *s = echo(p->kid[rnd(p->kids)]);
		if (s && !((unsigned char)*s & 0x80)) { p->kid[i]->kids = 1; p->kid[i]->kid[0] = part(TEXT, s); }
	}
	return p;
}

/* `(fixes|fix).*\d`, `-?\d+0`, `s?he\w{2}`, `\w+: [a-z]+e` and their like. */
static Part *skeleton(void)
{
	Part *p = part(ROW, "");
	int sort = rnd(4);
	if (!rnd(4)) p->kid[p->kids++] = part(TEXT, rnd(2) ? ONE(between) : ONE(words));
	if (sort < 2) p->kid[p->kids++] = either();
	else if (sort == 2) { Part *o = part(TEXT, ONE(optional)); if (strlen(o->text) == 1) repeat(o, 5, 6); p->kid[p->kids++] = o; }
	else p->kid[p->kids++] = kind(1, 15);
	if (p->kids < 2 && !rnd(3)) p->kid[p->kids++] = part(TEXT, rnd(2) ? ONE(between) : ONE(words));
	p->kid[p->kids++] = rnd(3) ? kind(1, 5) : kind(5, 23);
	if (p->kids < 4) p->kid[p->kids++] = rnd(3) == 0 ? part(TEXT, ONE(words)) : rnd(3) ? kind(0, 15) : either();
	return p;
}

static Part *piece(int depth)
{
	Part *p;
	int i, k;
	switch (rnd(depth ? 9 : 12)) {
	case 0: case 1: return part(TEXT, ONE(words));
	case 2: p = part(TEXT, ONE(optional)); if (strlen(p->text) == 1) { repeat(p, 5, 6); if (!rnd(5)) repeat(p, 1, 23); } return p;
	case 3: return part(TEXT, ONE(between));
	case 4: p = part(MARK, rnd(6) ? "\\b" : rnd(2) ? "$" : "\\B"); return p;
	case 5: case 6: case 7: case 8: return kind(0, rnd(3) ? 9 : 23);
	default:
		if (used > 300) return part(TEXT, "a");
		p = part(GROUP, rnd(3) ? "(" : "(?:");
		k = rnd(sizeof(forms) / sizeof(*forms));
		p->kids = 1 + rnd(3);
		for (i = 0; i < p->kids; i++) p->kid[i] = rnd(6) ? part(TEXT, forms[k][rnd(4)]) : row(depth + 1, 3);
		if (!rnd(3)) repeat(p, rnd(2) ? 5 : 1, rnd(2) ? 6 : 15);
		return p;
	}
}

static Part *row(int depth, int most)
{
	Part *p;
	int n = 1 + rnd(most), i;
	if (depth == 0 && rnd(risky ? 4 : 2)) return around ? look_around(skeleton()) : skeleton();
	p = part(ROW, "");
	if (n > 4) n = 4;
	for (i = 0; i < n; i++) p->kid[p->kids++] = piece(depth);
	if (around && (depth == 0 || !rnd(9))) look_around(p);
	return p;
}

static void spell(const Part *p)
{
	int i;
	if (p->kind == TEXT && spelt && !rnd(5)) { add("\\Q"); add(p->text); add("\\E"); }
	else if (p->kind == TEXT) for (i = 0; p->text[i]; i++) {
		char c[9] = { p->text[i], 0 };
		if (spelt && *c > 0 && !rnd(7)) snprintf(c, sizeof(c), rnd(2) ? "\\x%02x" : rnd(2) ? "\\x{%x}" : "\\%03o", p->text[i]);
		else if (strchr("().+*?[", *c) || (spaced && strchr(" #", *c))) add("\\");
		add(c);
	}
	else if (p->kind == GROUP && spelt && rnd(2)) {
		static const char *names[] = { "(?<n%d>", "(?P<n%d>", "(?'n%d'", "(?|" };
		char c[12];
		snprintf(c, sizeof(c), ONE(names), ++named);
		add(c);
	}
	else if (spelt && p->kind == KIND && rnd(2) && strchr(".\\", *p->text) && p->text[1] != 'w' && p->text[1] != 'd') add(*p->text == '.' ? "\\N" : p->text[1] == 's' ? "\\h" : "\\H");
	else if (spelt && p->kind == MARK && *p->text != '\\' && rnd(2)) add(*p->text == '^' ? "\\G" : "\\Z");
	else if (p->kind != ROW) add(p->text);
	for (i = 0; i < p->kids; i++) { if (i && p->kind != ROW) add("|"); spell(p->kid[i]); if (spelt && !rnd(6)) add(spaced && rnd(3) ? " " : "(?#a|b)"); }
	if (p->kind == GROUP || p->kind == LOOK) add(")");
	add(p->times);
}

/* A text that it matches, most of the time. */
static void sample(const Part *p)
{
	int n = p->low + (p->high > p->low ? rnd(p->high - p->low + 1) : 0), i;
	while (n-- > 0) {
		if (p->kind == TEXT) add(p->text);
		else if (p->kind == KIND) { char c[2] = { p->chars[rnd(strlen(p->chars))], 0 }; add(c); }
		else if (p->kind == GROUP || (p->kind == LOOK && rnd(2))) sample(p->kid[rnd(p->kids)]);
		else if (p->kind == ROW) for (i = 0; i < p->kids; i++) sample(p->kid[i]);
	}
}

/* `(\d+;7*)|9`: a group that begins with a repetition. */
static Part *head_group(Part *p)
{
	Part *g = part(GROUP, rnd(2) ? "(" : "(?:"), *q = part(ROW, "");
	g->kid[g->kids++] = q;
	q->kid[q->kids++] = kind(1, 5);
	if (rnd(4)) q->kid[q->kids++] = part(TEXT, rnd(2) ? ONE(between) : ONE(words));
	if (rnd(2)) q->kid[q->kids++] = kind(1, 15);
	insert(p, rnd(2) ? 0 : rnd(p->kids + 1), g);
	return p;
}

/* Something off it, or twice. */
static void spoil(int from)
{
	size_t at, many = 1 + rnd(2);
	if ((int)len <= from) return;
	at = from + rnd(len - from);
	if (at + many > len) many = len - at;
	if (rnd(2)) { memmove(out + at, out + at + many, len - at - many); len -= many; }
	else { memmove(out + at + many, out + at, len - at); len += many; }
}

static int all_around;

static void everyday(uint64_t seed, long patterns)
{
	if (seed) state = seed * 0x9e3779b97f4a7c15u + 1;
	while (patterns--) {
		uint8_t flag = !rnd(6), count = 16;
		uint16_t n;
		int lines = count, k;
		Part *all[3];
		int rows = rnd(risky ? 2 : 8) ? 1 : 2 + rnd(2);
		used = 0;
		len = 0;
		if (!all_around) around = !risky && !rnd(4);
		named = 0;
		spaced = spelt && !rnd(3);
		if (spaced) add("(?x)");
		for (k = 0; k < rows; k++) { if (k) add("|"); if (!rnd(6)) add(spelt && rnd(2) ? rnd(2) ? "\\G" : "(?m)^" : "^"); all[k] = row(0, 5); if (risky && !rnd(3)) head_group(all[k]); spell(all[k]); if (!rnd(8)) add(spelt && rnd(2) ? "\\Z" : "$"); }
		if (spaced && !rnd(4)) add(" # a (b");
		if (memchr(out, 0xc3, len)) flag = 0;
		n = len;
		put(&flag, 1); put(&n, 2); put(out, n); put(&count, 1);
		while (lines--) {
			uint32_t m, from;
			len = 0;
			if (!rnd(3)) { add(rnd(2) ? ONE(words) : forms[rnd(sizeof(forms) / sizeof(*forms))][rnd(4)]); if (rnd(2)) add(ONE(between)); }
			while (risky && rnd(2)) { k = len; sample(all[rnd(rows)]); spoil(k); if (rnd(2)) add(ONE(between)); }
			k = len;
			sample(all[rnd(rows)]);
			if (risky ? !rnd(4) : rnd(2)) spoil(k);
			if (!rnd(4)) { if (rnd(2)) add(ONE(between)); add(ONE(words)); }
			/* Many times over, that may be too much for the library. */
			if (around && !rnd(200)) { size_t one = len, most = rnd(rnd(3) ? 400 : 3000); while (one && len + one < most) { memcpy(out + len, out, one); len += one; } }
			/* A half of a letter says nothing about these. */
			for (from = 0; from < len; from++) if ((unsigned char)out[from] >= 0x80 && rnd(8)) out[from] = 'e';
			if (!rnd(40)) add("é");
			if (spelt && !rnd(4)) { static const char *more[] = { "\r", "\r", "\t", "\v", " \r", "\xc2\xa0", "\xe1\xa0\x8e", "\xe2\x80\x83", "\x85", "\f", "é", "\xa0" "b" }; add(ONE(more)); if (!rnd(3)) add(ONE(words)); }
			m = len;
			from = m ? rnd(m) : 0;
			while (from < m && ((unsigned char)out[from] & 0xc0) == 0x80) from++;
			put(&m, 4); put(&from, 4); put(out, m);
		}
	}
}

/* Where the library takes two kinds for disjoint, it gives nothing back in between. Chance hardly brings the one character that is both. */
static void pairs(unsigned part)
{
	static const char *kinds[] = { "\\h", "\\H", "\\v", "\\V", "\\N", "\\s", "\\S", "\\d", "\\D", "\\w", "\\W", "[\\h]", "[^\\h]", "[\\v]", "[^\\v]", "[^\\s]", "[\\S]", "[\\hx]", "[\\h\\d]", "[\\h\\W]", "[\\w\\h]", ".", "[^ ]", "x",
		"\\x{a0}", "\\xa0", "\\x85", "[[:blank:]]", "[[:space:]]", "[[:^space:]]", "[[:cntrl:]]", "[[:alpha:]]", "(?s:.)", "(?s:\\N)", "$", "\\Z", "\\b", "" };
	static const char *ofs[] = { "+", "*", "?", "{1,3}", "+?", "" };
	static const char *chars[2][12] = { { "x", "1", " ", "\t", "\r", "\v", "\xa0", "\x85", "\xc2", "\xe9", "-", "x" }, { "x", "1", " ", "\r", "\xc2\xa0", "\xe2\x80\x83", "\xe1\xa0\x8e", "\xc2\x85", "\xe2\x80\xa8", "é", "\xcc\x81", "-" } };
	unsigned a, t, b, set, i, nth = 0;
	for (a = 0; a < 34; a++) for (t = 0; t < 6; t++) for (b = 0; b < 38; b++) {
		if (nth++ % 4 != part) continue;
		for (set = 0; set < 2; set++) {
			uint8_t flag = 0, count = 144 + 72;
			uint16_t n;
			len = 0; add(kinds[a]); add(ofs[t]); add(kinds[b]); n = len;
			put(&flag, 1); put(&n, 2); put(out, n); put(&count, 1);
			for (i = 0; i < count; i++) {
				unsigned k = i < 144 ? i : 2 * (i - 144);
				uint32_t m, from = 0;
				len = 0; add(chars[set][k / 12]); add(chars[set][k % 12]); if (i >= 144) add(chars[set][k / 12]); m = len;
				put(&m, 4); put(&from, 4); put(out, m);
			}
		}
	}
}

/* git asks for the letters of Unicode only since 10.35, and up to there and in 10.35 it works around some mistakes. */
#define READINGS (PCRE2_MAJOR == 10 && PCRE2_MINOR < 35 ? 2 : 3)
#define WORKAROUND (PCRE2_MAJOR == 10 && PCRE2_MINOR < 36 ? PCRE2_NO_START_OPTIMIZE : 0)
#define ENDS 5
static pcre2_code *codes[3][ENDS];
static pcre2_match_data *data;

typedef struct { int yes; long from, to; } Answer;   /* yes: 0, 1, or 2 when the library gives up, or machine code says something else */

static int same(Answer a, Answer b) { return a.yes == b.yes && (a.yes != 1 || (a.from == b.from && a.to == b.to)); }

/* Before 10.34 nobody may ask about a line that is no UTF-8 as if it were. */
static int may_ask(const char *s, size_t n)
{
	size_t i = 0;
	if (PCRE2_MATCH_INVALID_UTF) return 1;
	while (i < n) {
		unsigned char c = s[i], d = i + 1 < n ? s[i + 1] : 0;
		size_t more = c < 0x80 ? 0 : c < 0xc2 ? 9 : c < 0xe0 ? 1 : c < 0xf0 ? 2 : c < 0xf5 ? 3 : 9, k;
		if (more > 3 || i + more >= n + !more || (c == 0xe0 && d < 0xa0) || (c == 0xed && d >= 0xa0) || (c == 0xf0 && d < 0x90) || (c == 0xf4 && d >= 0x90)) return 0;
		for (k = 1; k <= more; k++) if (((unsigned char)s[i + k] & 0xc0) != 0x80) return 0;
		i += more + 1;
	}
	return 1;
}

/* `any`: where the match is does not matter. */
static Answer ask(pcre2_code *re, const char *s, size_t n, size_t from, int flags, int text, Answer *any)
{
	Answer a[2];
	int k;
	if (text && !may_ask(s + from, n - from)) { a[0].yes = 2; a[0].from = a[0].to = 0; *any = a[0]; return a[0]; }
	for (k = 0; k < 2; k++) {
		int r = k ? pcre2_match(re, (PCRE2_SPTR)s + from, n - from, 0, flags | PCRE2_NO_JIT, data, NULL) : pcre2_jit_match(re, (PCRE2_SPTR)s + from, n - from, 0, flags, data, NULL);
		PCRE2_SIZE *at = pcre2_get_ovector_pointer(data);
		a[k].yes = r == PCRE2_ERROR_NOMATCH ? 0 : r < 0 ? 2 : 1;
		a[k].from = a[k].yes == 1 ? (long)(at[0] + from) : 0;
		a[k].to = a[k].yes == 1 ? (long)(at[1] + from) : 0;
	}
	any->yes = a[0].yes == a[1].yes ? a[0].yes : 2;
	any->from = any->to = 0;
	if (!same(a[0], a[1])) a[0].yes = 2;
	return a[0];
}

static int get(FILE *f, void *p, size_t n) { return fread(p, 1, n, f) == n; }

static void show(const char *s, size_t n)
{
	while (n--) {
		unsigned char c = *s++;
		if (c < 32 || c == 127) printf("\\x%02x", c); else putchar(c);
	}
}

static const int ends[ENDS] = { PCRE2_NEWLINE_LF, PCRE2_NEWLINE_ANY, PCRE2_NEWLINE_ANYCRLF, PCRE2_NEWLINE_CR, PCRE2_NEWLINE_CRLF };

/* 1 if it is a pattern for the library in every way. */
static int compile(const char *pattern, size_t n, int fold)
{
	int r, e, good = 1;
	for (r = 0; r < READINGS; r++)
		for (e = 0; e < ENDS; e++) {
			int error;
			PCRE2_SIZE place;
			pcre2_compile_context *c = pcre2_compile_context_create(NULL);
			pcre2_set_newline(c, ends[e]);
			if (codes[r][e]) pcre2_code_free(codes[r][e]);
			codes[r][e] = pcre2_compile((PCRE2_SPTR)pattern, n, PCRE2_MULTILINE | (fold ? PCRE2_CASELESS : 0) | (r ? PCRE2_UTF | PCRE2_MATCH_INVALID_UTF : 0) | (r || fold ? WORKAROUND : 0) | (r == 2 ? PCRE2_UCP : 0), &error, &place, c);
			if (!codes[r][e]) good = 0;
			else if (pcre2_jit_compile(codes[r][e], PCRE2_JIT_COMPLETE)) { fprintf(stderr, "no machine code\n"); exit(1); }
			pcre2_compile_context_free(c);
		}
	return good;
}

static int check(const char *cases, const char *answers)
{
	FILE *f = fopen(cases, "rb"), *g = fopen(answers, "rb");
	uint8_t flag, count;
	long patterns = 0, refused = 0, lines = 0, sure = 0, needless = 0, wrong = 0, yes = 0, gave_up = 0, looking = 0, looked = 0, found = 0;
	data = pcre2_match_data_create(200, NULL);
	while (get(f, &flag, 1)) {
		char pattern[65536], word[64];
		uint16_t n;
		int good, ours, looks;
		get(f, &n, 2); get(f, pattern, n); get(f, &count, 1);
		pattern[n] = 0;
		looks = strstr(pattern, "(?=") || strstr(pattern, "(?!") || strstr(pattern, "(?<=") || strstr(pattern, "(?<!");
		good = compile(pattern, n, flag);
		patterns++;
		if (fscanf(g, "%63s", word) != 1) { printf("the answers end too soon\n"); return 1; }
		ours = *word == 'P';
		if (!ours) refused++;
		else looking += looks;
		if (ours && !good) { wrong++; printf("no pattern: "); show(pattern, n); printf(" %d\n", flag); }
		while (count--) {
			uint32_t m, from;
			char *text;
			int k, part, asks;
			Answer theirs[3][3][ENDS], mine[3][3];
			get(f, &m, 4); get(f, &from, 4);
			text = malloc(m + 1);
			get(f, text, m);
			asks = m < 16;
			if (!ours) { free(text); continue; }
			for (k = 0; k < 9; k++) {
				Answer *a = &mine[k / 3][k % 3];
				if (fscanf(g, "%63s", word) != 1) { printf("the answers end too soon\n"); return 1; }
				a->yes = *word == '?' ? 2 : *word == '1'; a->from = a->to = 0;
				if (a->yes == 1 && k % 3 && fscanf(g, "%ld %ld", &a->from, &a->to) != 2) return 1;
				if (a->yes != 2) asks = 1;
			}
			/* What is too much for us may be far too much for the library, and takes it seconds. */
			if (!asks) { lines += 9; free(text); continue; }
			if (good) for (k = 0; k < READINGS * ENDS; k++) {
				Answer unused;
				theirs[1][k / ENDS][k % ENDS] = ask(codes[k / ENDS][k % ENDS], text, m, 0, 0, k >= ENDS, &theirs[0][k / ENDS][k % ENDS]);
				theirs[2][k / ENDS][k % ENDS] = ask(codes[k / ENDS][k % ENDS], text, m, from, PCRE2_NOTBOL, k >= ENDS, &unused);
			}
			/* For bytes alone, UTF-8 alone, and for both: whether there is a match, where it is, and where the next one is. */
			for (k = 0; k < 3; k++) for (part = 0; part < 3; part++) {
				Answer a = mine[k][part];
				int r, e, all = 1, first = k == 1, last = k == 0 ? 1 : READINGS, unsure = a.yes == 2;
				if (!good) continue;
				for (r = first; r < last; r++) for (e = 0; e < ENDS; e++) {
					Answer b = theirs[part][r][e];
					if (b.yes == 2) gave_up++;
					if (unsure) { if (!same(b, theirs[part][first][0]) || b.yes == 2) all = 0; }
					else if (b.yes != a.yes || (part && !same(a, b))) {
						wrong++;
						if (wrong < 40) { printf("WRONG %s, %s, end %d: ", k == 0 ? "bytes" : k == 1 ? "utf-8" : "both", r == 0 ? "bytes" : r == 1 ? "characters" : "letters", e); show(pattern, n); printf(" %s on '", flag ? "-i" : ""); show(text, m > 300 ? 300 : m);
							printf("' (%u), from %u: ours %d %ld %ld, theirs %d %ld %ld\n", m, part == 2 ? from : 0, a.yes, a.from, a.to, b.yes, b.from, b.to); }
						r = last; break;
					}
				}
				lines++;
				if (!unsure && looks) { looked++; found += a.yes; }
				if (!unsure) { sure++; yes += a.yes; } else if (all) needless++;
				if (unsure && all && part < 2 && getenv("SHOW") && !rnd(100)) { printf("needless %d %d: ", k, part); show(pattern, n); printf(" %s on '", flag ? "-i" : ""); show(text, m > 300 ? 300 : m); printf("' (%u)\n", m); }
			}
			free(text);
		}
	}
	printf("%ld patterns, %ld refused, %ld answers, %ld sure, %ld of them yes, %ld unsure for nothing, the library gave up %ld times; %ld that look around, %ld sure, %ld of them yes; %ld wrong\n",
		patterns, refused, lines, sure, yes, needless, gave_up, looking, looked, found, wrong);
	return wrong != 0;
}

/* Which of these lines are not found. */
static int faults(const char *probes)
{
	FILE *f = fopen(probes, "rb");
	char text[1000];
	unsigned missed[2] = { 0, 0 };
	data = pcre2_match_data_create(200, NULL);
	while (fgets(text, sizeof(text), f)) {
		char *pattern = strchr(text, '\t') + 1, *line = strchr(pattern, '\t');
		int k;
		*line++ = 0;
		line[strcspn(line, "\n")] = 0;
		if (!compile(pattern, strlen(pattern), 0)) { printf("no pattern: %s\n", pattern); return 1; }
		for (k = 0; k < 2; k++)
			if (pcre2_jit_match(codes[k ? READINGS - 1 : 0][0], (PCRE2_SPTR)line, strlen(line), 0, 0, data, NULL) < 0) missed[k] |= atoi(text);
	}
	printf("%u %u\n", missed[0], missed[1]);
	return 0;
}

/* `\w` and its like of every character, against a line "NUMBER KIND" for each that is known. All marks are a part of a word, or none is. */
static int kinds(const char *answers)
{
	static const char *classes[] = { "\\w", "\\d", "\\s", "[[:alpha:]]", "[[:alnum:]]", "\\p{L}" };
	FILE *g = fopen(answers, "rb");
	pcre2_code *re[6];
	unsigned cp;
	int kind, k, error, wrong = 0, known = 0, joins = -1;
	PCRE2_SIZE place;
	data = pcre2_match_data_create(4, NULL);
	for (k = 0; k < 6; k++) re[k] = pcre2_compile((PCRE2_SPTR)classes[k], PCRE2_ZERO_TERMINATED, PCRE2_UTF | PCRE2_UCP, &error, &place, NULL);
	while (fscanf(g, "%u %d", &cp, &kind) == 2) {
		static const int want[4][6] = { { 1, 0, 0, 1, 1, 1 }, { 0, 0, 0, 0, 0, 0 }, { 0, 0, 1, 0, 0, 0 }, { 1, 1, 0, 0, 1, 0 } };
		unsigned char s[4];
		int n = cp < 0x800 ? 2 : cp < 0x10000 ? 3 : 4, i;
		for (i = n - 1; i > 0; i--) s[i] = 0x80 | ((cp >> 6 * (n - 1 - i)) & 0x3f);
		s[0] = (n == 2 ? 0xc0 : n == 3 ? 0xe0 : 0xf0) | cp >> 6 * (n - 1);
		if (kind >= 135) continue;
		known++;
		for (k = 0; k < 6; k++) {
			int yes = pcre2_match(re[k], s, n, 0, 0, data, NULL) > 0;
			if (kind == 134 && !k && joins < 0) joins = yes;
			if (kind == 134 ? yes != (k ? 0 : joins) : yes != want[kind - 130][k]) { printf("U+%04X is %s %s, and not of kind %d\n", cp, yes ? "a" : "no", classes[k], kind); wrong++; }
		}
	}
	printf("%d characters, %d wrong\n", known, wrong);
	return wrong != 0;
}

int main(int argc, char **argv)
{
	if (argc == 4 && !strcmp(argv[1], "gen")) { generate(strtoull(argv[2], NULL, 10), atol(argv[3])); return 0; }
	if (argc == 4 && !strcmp(argv[1], "everyday")) { everyday(strtoull(argv[2], NULL, 10), atol(argv[3])); return 0; }
	if (argc == 4 && !strcmp(argv[1], "around")) { around = all_around = 1; everyday(strtoull(argv[2], NULL, 10), atol(argv[3])); return 0; }
	if (argc == 4 && !strcmp(argv[1], "spelt")) {
		long n = atol(argv[3]) / 2;
		spelt = 1;
		generate(strtoull(argv[2], NULL, 10), n); everyday(0, n);
		return 0;
	}
	if (argc == 4 && !strcmp(argv[1], "risky")) { risky = 1; everyday(strtoull(argv[2], NULL, 10), atol(argv[3])); return 0; }
	state = 1;
	if (argc == 4 && !strcmp(argv[1], "check")) return check(argv[2], argv[3]);
	if (argc == 3 && !strcmp(argv[1], "pairs")) { pairs(atoi(argv[2])); return 0; }
	if (argc == 3 && !strcmp(argv[1], "faults")) return faults(argv[2]);
	if (argc == 3 && !strcmp(argv[1], "kinds")) return kinds(argv[2]);
	fprintf(stderr, "driver gen SEED PATTERNS | everyday SEED PATTERNS | around SEED PATTERNS | spelt SEED PATTERNS | risky SEED PATTERNS | pairs PART | check CASES ANSWERS | faults PROBES | kinds ANSWERS\n");
	return 2;
}
