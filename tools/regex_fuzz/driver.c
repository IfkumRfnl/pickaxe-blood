/*
 * The reference for src/regex.blood: random patterns and texts, and the answers of a real
 * regcomp/regexec used the way diffcore-pickaxe.c does.
 *
 *   driver gen SEED PATTERNS [bytes] > cases    random cases, or only ones for the C locale
 *   driver file ICASE UTF8 TEXT < patterns > cases    each line of stdin on the whole of TEXT
 *   driver run < cases > expected        this C library's answers
 *   driver cmp cases expected actual     compares with run.blood's
 *
 * With -DGIT_COMPAT -Icompat/regex, and git's compat/regex/regex.c (-DGAWK -DNO_MBSUPPORT) linked in,
 * `run` answers for git on Windows. That one has no UTF-8, so give it `bytes`.
 *
 * A case is: flags (1 icase, 2 utf8), u16 length, pattern, u8 number of texts, and for each a u32
 * length and the text.
 */
#include <locale.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#ifdef GIT_COMPAT
#include "regex.h"
int git_regcomp(regex_t *, const char *, int);
int git_regexec(const regex_t *, const char *, size_t, regmatch_t *, int);
void git_regfree(regex_t *);
#define regcomp git_regcomp
#define regexec git_regexec
#define regfree git_regfree
#else
#include <regex.h>
#endif

static uint64_t state;
static unsigned rnd(unsigned n)
{
	state ^= state << 13; state ^= state >> 7; state ^= state << 17;
	return (unsigned)((state >> 11) % n);
}

/* The first ones are common on purpose. */
static const char *atoms[] = {
	"a", "b", "c", "A", "i", "s", "I", "S", "_", "1", " ", "\n", "a", "b", "\n", "é", "É", "ß",
	"ı", "ſ", "ж", "Ж", "中", "ー", "€", "\xc2\xa0", "\xe2\x80\x83", "😀", "\xe2\xb1\xa5", "ɐ",
	"\xcc\x81", "\xd9\xa0", "\xe1\xb2\x89", "ª", "\xff", "\xe9", "\xc3", "\xe2\x82", "\x80",
	"\xed\xa0\x80", "\xf5\x80\x80\x80", "\x85", "\t", ".", "-", "x", "9", "{", "ſ", "K", "\xc2\x85", "İ",
	"\xf8\x88\x80\x80\x80", "\xf0\x9f", "“", "\r",
};
#define NATOMS (sizeof(atoms) / sizeof(*atoms))

static char out[1 << 16];
static size_t len;
static const char *pick[4];

static void add(const char *s) { size_t n = strlen(s); memcpy(out + len, s, n); len += n; }

static void literal(void)
{
	const char *s = pick[rnd(4)];
	if (strchr(".*+?{}()[]|\\^$", *s))
		add("\\");
	add(s);
}

static void bracket(void)
{
	static const char *classes[] = { "[:alpha:]", "[:digit:]", "[:space:]", "[:upper:]", "[:lower:]",
		"[:alnum:]", "[:punct:]", "[:print:]", "[:graph:]", "[:cntrl:]", "[:blank:]", "[:xdigit:]", "[:word:]", "[=a=]", "[.a.]" };
	static const char *ranges[] = { "a-z", "A-Z", "0-9", "a-c", "a-b", " -~", "b-a", "A-z", "[-_", "\t-\r", "+--", "\x80-\xff", "é-ê" };
	int n = 1 + rnd(3);
	add(rnd(3) ? "[" : "[^");
	if (!rnd(12)) add("]");
	while (n--)
		switch (rnd(8)) {
		case 0: case 1: add(ranges[rnd(rnd(6) ? 6 : 13)]); break;
		case 2: case 3: add(classes[rnd(rnd(8) ? 12 : 15)]); break;
		case 4: add(rnd(4) ? "_" : "-"); break;
		default: add(pick[rnd(4)]);
		}
	if (!rnd(12)) add("-");
	add("]");
}

static void expression(int depth);

static void atom(int depth)
{
	static const char *operators[] = { "\\w", "\\W", "\\s", "\\S", "\\b", "\\B", "\\<", "\\>", "\\`", "\\'", "^", "$", "^", "$", "\\b" };
	switch (rnd(12)) {
	case 0: add("."); break;
	case 1: case 2: bracket(); break;
	case 3: case 4: add(operators[rnd(15)]); break;
	case 5: case 6:
		if (depth < 3) {
			add("("); expression(depth + 1); add(")");
			break;
		}
		/* fallthrough */
	default: literal();
	}
	if (!rnd(3)) {
		static const char *counts[] = { "*", "+", "?", "*", "{2}", "{0,1}", "{1,3}", "{,2}", "{2,}", "{0}", "{1}", "{0,}", "{3,1}", "{1,2}?" };
		add(counts[rnd(rnd(3) ? 4 : 14)]);
	}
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

static void put(const void *p, size_t n) { fwrite(p, 1, n, stdout); }

static void generate(uint64_t seed, long patterns, int only_bytes)
{
	state = seed * 0x9e3779b97f4a7c15u + 1;
	while (patterns--) {
		int i, texts = 8;
		uint8_t flags = (rnd(4) == 0) | (rnd(5) < 3 && !only_bytes) << 1, count = texts;
		uint16_t n;
		/* Mostly ASCII, or nothing would be matched often. */
		for (i = 0; i < 4; i++)
			pick[i] = atoms[rnd(rnd(3) ? 15 : (flags & 1) && rnd(3) ? 15 : NATOMS)];
		len = 0;
		if (rnd(8))
			expression(0);
		else {
			for (i = rnd(10); i >= 0; i--) {
				static const char soup[] = "ab()[]{}*+?|\\^$.-,1:=]a";
				char c[2] = { soup[rnd(sizeof(soup) - 1)], 0 };
				add(c);
			}
		}
		if (!len) add("a");
		n = len;
		put(&flags, 1); put(&n, 2); put(out, n); put(&count, 1);
		while (texts--) {
			uint32_t m;
			len = 0;
			for (i = rnd(rnd(8) ? 14 : 60); i > 0; i--)
				if (rnd(40) == 0) { out[len++] = 0; }
				else add(rnd(4) ? pick[rnd(4)] : atoms[rnd(rnd(3) ? 15 : NATOMS)]);
			if (rnd(2)) add("\n");
			m = len;
			put(&m, 4); put(out, m);
		}
	}
}

static void from_file(const char *icase, const char *utf8, const char *path)
{
	FILE *f = fopen(path, "rb");
	char *text, line[4096];
	uint32_t n;
	uint8_t flags = atoi(icase) | atoi(utf8) << 1, one = 1;
	fseek(f, 0, SEEK_END); n = ftell(f); rewind(f);
	text = malloc(n);
	if (fread(text, 1, n, f) != n) exit(1);
	while (fgets(line, sizeof(line), stdin)) {
		uint16_t m = strcspn(line, "\n");
		put(&flags, 1); put(&m, 2); put(line, m); put(&one, 1); put(&n, 4); put(text, n);
	}
}

static int get(void *p, size_t n) { return fread(p, 1, n, stdin) == n; }

static int search(regex_t *re, const char *s, size_t n, regmatch_t *m, int flags)
{
	m->rm_so = 0;
	m->rm_eo = n;
	return !regexec(re, s, 1, m, flags | REG_STARTEND);
}

static unsigned contains(regex_t *re, const char *data, size_t sz)
{
	unsigned cnt = 0;
	int flags = 0;
	regmatch_t m;
	while (sz && search(re, data, sz, &m, flags)) {
		flags |= REG_NOTBOL;
		data += m.rm_eo;
		sz -= m.rm_eo;
		if (sz && m.rm_so == m.rm_eo) {
			data++;
			sz--;
		}
		cnt++;
	}
	return cnt;
}

static void run(void)
{
	uint8_t flags, texts;
	while (get(&flags, 1)) {
		char pattern[65536];
		uint16_t n;
		regex_t re;
		int bad;
		get(&n, 2); get(pattern, n); pattern[n] = 0;
		setlocale(LC_CTYPE, flags & 2 ? "C.UTF-8" : "C");
		bad = regcomp(&re, pattern, REG_EXTENDED | REG_NEWLINE | (flags & 1 ? REG_ICASE : 0));
		get(&texts, 1);
		while (texts--) {
			uint32_t m;
			char *text, *p, *end;
			regmatch_t r;
			get(&m, 4);
			text = malloc(m + 1); /* exactly as long as it says, for valgrind's sake */
			get(text, m);
			if (bad) { puts("E"); free(text); continue; }
			if (search(&re, text, m, &r, 0)) printf("1 %d %d ", (int)r.rm_so, (int)r.rm_eo);
			else printf("0 - - ");
			if (search(&re, text + m / 3, m - m / 3, &r, REG_NOTBOL)) printf("%d %d ", (int)r.rm_so, (int)r.rm_eo);
			else printf("- - ");
			printf("%u :", contains(&re, text, m));
			for (p = text; p < text + m; p = end) {
				end = memchr(p, '\n', text + m - p);
				end = end ? end + 1 : text + m;
				putchar('0' + search(&re, p, end - p, &r, 0));
			}
			putchar('\n');
			free(text);
		}
		if (!bad) regfree(&re);
	}
}

static void show(const char *s, size_t n)
{
	while (n--) {
		unsigned char c = *s++;
		if (c == '\n') printf("\\n"); else if (c < 32 || c == 127) printf("\\x%02x", c); else putchar(c);
	}
}

/* Token by token; a `?` in the actual answer is "not sure". */
static int same(const char *e, const char *a, int *unsure)
{
	while (*e || *a) {
		if (*a == '?') {
			*unsure = 1;
			a++;
			if (strchr(e, ':')) while (*e && *e != ' ') e++; else e++;
			continue;
		}
		if (*e++ != *a++) return 0;
	}
	return 1;
}

static void compare(const char *cases, const char *expected, const char *actual)
{
	FILE *e = fopen(expected, "r"), *a = fopen(actual, "r");
	static char el[1 << 22], al[1 << 22];
	long pairs = 0, errors = 0, refused = 0, unsure = 0, wrong = 0, hits = 0;
	uint8_t flags, texts;
	if (!freopen(cases, "rb", stdin)) exit(1);
	while (get(&flags, 1)) {
		char pattern[65536];
		uint16_t n;
		get(&n, 2); get(pattern, n); get(&texts, 1);
		while (texts--) {
			uint32_t m;
			char *text;
			int q = 0;
			get(&m, 4);
			text = malloc(m + 1);
			get(text, m);
			if (!fgets(el, sizeof(el), e) || !fgets(al, sizeof(al), a)) { puts("the answers end early"); exit(1); }
			pairs++;
			if (*al == 'U') { if (*el == 'E') errors++; else refused++; }
			else if (*el == 'E' || !same(el, al, &q)) {
				if (wrong++ < 15) {
					printf("flags %d  /", flags); show(pattern, n); printf("/  \""); show(text, m < 200 ? m : 200);
					printf("\"\n  expected %.300s  actual   %.300s", el, al);
				}
			} else { unsure += q; hits += *el == '1'; }
			free(text);
		}
	}
	printf("%ld pairs: %ld differ; %ld matched, %ld rejected by both, %ld unsupported, %ld unsure\n", pairs, wrong, hits, errors, refused, unsure);
	exit(wrong != 0);
}

int main(int argc, char **argv)
{
	setvbuf(stdout, NULL, _IOFBF, 1 << 20);
	if ((argc == 4 || argc == 5) && !strcmp(argv[1], "gen")) generate(strtoull(argv[2], NULL, 10), atol(argv[3]), argc == 5);
	else if (argc == 5 && !strcmp(argv[1], "file")) from_file(argv[2], argv[3], argv[4]);
	else if (argc == 2 && !strcmp(argv[1], "run")) run();
	else if (argc == 5 && !strcmp(argv[1], "cmp")) compare(argv[2], argv[3], argv[4]);
	else return 2;
	return 0;
}
