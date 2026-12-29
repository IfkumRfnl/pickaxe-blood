/*
 * The reference for src/heads.blood: git's own search for the head of a hunk, made of its
 * userdiff.c, xdiff-interface.c and xdiff/xemit.c. See run.sh for how to build it with a git tree, and
 * with -DGIT_COMPAT for git's own regular expressions, as on Windows.
 *
 *   driver gen SEED CASES [ascii] > cases      lines made for the built-in rules, and random patterns
 *   driver lines [NAME...] < text > cases      every line of a text once, for each of these drivers
 *   driver run LOCALE < cases > expected       git's answers
 *   driver cmp cases expected actual [must]    compares with run.blood's; with `must` nothing may be left to git
 *   driver time NAME LOCALE < text             how fast it is
 *
 * A case is: u8 kind (0 the name of a driver, 1 xfuncname, 2 funcname), u16 length, the name or the
 * pattern, u32 number of lines or 0xffffffff for those of the case before, and for each line a u32
 * length and the line. An answer is an i32, the length of the text or -1 for no head, -2 for leaving
 * it to git, -3 for a pattern that git refuses, -4 where the C library never comes back (glibc walks
 * in a circle in some groups that repeat groups), and a u32 made from the text.
 */
#include "git-compat-util.h"
#include "userdiff.c"
#include "xdiff-interface.c"
#include "xdiff/xemit.c"
#include <locale.h>
#include <setjmp.h>
#include <time.h>
#include <sys/mman.h>
#include <sys/wait.h>

static uint64_t state;
static unsigned rnd(unsigned n)
{
	state ^= state << 13; state ^= state >> 7; state ^= state << 17;
	return (unsigned)((state >> 11) % n);
}

static const char *names[] = {
	"ada", "bash", "bibtex", "cpp", "csharp", "css", "dts", "elixir", "fortran", "fountain", "golang", "html", "ini", "java",
	"kotlin", "markdown", "matlab", "objc", "pascal", "perl", "php", "python", "r", "ruby", "rust", "scheme", "swift", "tex",
	"default", "unheard-of",
};
#define NNAMES (sizeof(names) / sizeof(*names))

static void put(const void *p, size_t n) { if (fwrite(p, 1, n, stdout) != n) exit(1); }

/* Git's side. */

static jmp_buf stopped;
static void stop(const char *err UNUSED, va_list params UNUSED) { longjmp(stopped, 1); }
static int never(void) { return 0; }
/* Beside git's main() in the older trees. */
int common_exit(const char *file UNUSED, int line UNUSED, int code) { return code; }

/* As diff_funcname_pattern and builtin_diff in diff.c find it. 0 when git stops. */
static int find_rule(xdemitconf_t *c, int kind, const char *text)
{
	struct userdiff_driver *d;
	const char *key = kind == 1 ? "diff.custom.xfuncname" : "diff.custom.funcname";
	xdiff_clear_find_func(c);
	if (setjmp(stopped)) { c->find_func = NULL; return 0; }
	if (kind && userdiff_config(key, text) < 0) return 0;
	d = userdiff_find_by_name(kind ? "custom" : text);
	if (!d) d = userdiff_find_by_name("default");
	if (d->funcname.pattern) xdiff_set_find_func(c, d->funcname.pattern, d->funcname.cflags);
	return 1;
}

static long ask(xdemitconf_t *c, const char *line, long len, char *buf)
{
	return c->find_func ? c->find_func(line, len, buf, 80, c->find_func_priv) : def_ff(line, len, buf, 80);
}

struct answer { int32_t len; uint32_t sum; };

/* What a child has come to, and its answers. */
struct shared { volatile uint32_t at, compiled; struct answer answers[]; };
static struct shared *shared;

/* A line that takes more than 0.2 seconds of the processor takes for ever. */
static void tick(int signal UNUSED)
{
	static uint32_t before;
	static int ticks;
	if (shared->at != before) { before = shared->at; ticks = 0; }
	else if (++ticks > 20) _exit(3);
}

struct lines { char *data; uint32_t *at, *len; uint32_t n; size_t size; };

static int get(void *p, size_t n, FILE *f) { return fread(p, 1, n, f) == n; }

/* Reads the next case; the lines stay when it says so. */
static int next_case(FILE *f, uint8_t *kind, char *text, struct lines *l)
{
	uint16_t n;
	uint32_t count, i;
	if (!get(kind, 1, f)) return 0;
	if (!get(&n, 2, f) || !get(text, n, f) || !get(&count, 4, f)) exit(1);
	text[n] = 0;
	if (count == 0xffffffff) return 1;
	l->n = count;
	l->at = xrealloc(l->at, (count + 1) * 4);
	l->len = xrealloc(l->len, (count + 1) * 4);
	for (i = 0, n = 0; i < count; i++) {
		if (!get(&l->len[i], 4, f)) exit(1);
		l->at[i] = i ? l->at[i - 1] + l->len[i - 1] : 0;
		if (l->at[i] + (size_t)l->len[i] > l->size) {
			l->size = (l->at[i] + (size_t)l->len[i]) * 2 + 1000;
			l->data = xrealloc(l->data, l->size);
		}
		if (!get(l->data + l->at[i], l->len[i], f)) exit(1);
	}
	return 1;
}

static uint32_t sum(const char *p, long n)
{
	uint32_t h = 2166136261u;
	while (n-- > 0) h = (h ^ (unsigned char)*p++) * 16777619u;
	return h;
}

/* Answers from line `from` on, in a process of its own. */
static void answer(int kind, const char *text, struct lines *l, uint32_t from)
{
	struct itimerval every = { { 0, 10000 }, { 0, 10000 } };
	xdemitconf_t c = { 0 };
	int fine;
	uint32_t i;
	set_die_routine(stop);
	set_die_is_recursing_routine(never);
	shared->at = from;
	shared->compiled = 0;
	signal(SIGVTALRM, tick);
	setitimer(ITIMER_VIRTUAL, &every, NULL);
	fine = find_rule(&c, kind, text);
	shared->compiled = 1;
	for (i = from; i < l->n; i++) {
		struct answer *a = &shared->answers[i];
		char buf[80], *copy;
		a->len = -3;
		a->sum = 0;
		shared->at = i;
		if (!fine) continue;
		/* Exactly as long as it says, for valgrind's sake. */
		copy = xmalloc(l->len[i]);
		memcpy(copy, l->data + l->at[i], l->len[i]);
		a->len = ask(&c, copy, l->len[i], buf);
		if (a->len >= 0) a->sum = sum(buf, a->len);
		free(copy);
	}
	_exit(0);
}

static void run(const char *locale)
{
	static char text[70000];
	struct lines l = { 0 };
	size_t room = 0;
	uint8_t kind;
	if (!setlocale(LC_CTYPE, locale)) { fprintf(stderr, "no locale %s\n", locale); exit(1); }
	while (next_case(stdin, &kind, text, &l)) {
		uint32_t from = 0;
		size_t need = sizeof(struct shared) + ((size_t)l.n + 1) * sizeof(struct answer);
		if (need > room) {
			if (room) munmap(shared, room);
			room = need * 2;
			shared = mmap(NULL, room, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
			if (shared == MAP_FAILED) exit(1);
		}
		while (from < l.n) {
			int status;
			pid_t child = fork();
			if (!child) answer(kind, text, &l, from);
			waitpid(child, &status, 0);
			if (!WIFEXITED(status) || (WEXITSTATUS(status) && WEXITSTATUS(status) != 3)) { fprintf(stderr, "git's side failed at /%s/\n", text); exit(1); }
			if (!WEXITSTATUS(status)) break;
			from = shared->at;
			do shared->answers[from++].len = -4; while (!shared->compiled && from < l.n);
		}
		put(shared->answers, l.n * sizeof(struct answer));
	}
}

static void show(const char *s, size_t n)
{
	while (n--) {
		unsigned char c = *s++;
		if (c == '\n') printf("\\n"); else if (c < 32 || c == 127) printf("\\x%02x", c); else putchar(c);
	}
}

static void compare(const char *cases, const char *expected, const char *actual, int must)
{
	static char text[70000];
	FILE *f = fopen(cases, "rb"), *e = fopen(expected, "rb"), *a = fopen(actual, "rb");
	struct lines l = { 0 };
	long all = 0, heads = 0, wrong = 0, left = 0, plain = 0, refused = 0, both = 0, circles = 0;
	uint8_t kind;
	while (next_case(f, &kind, text, &l)) {
		uint32_t i, k;
		for (i = 0; i < l.n; i++) {
			struct answer want, got;
			if (!get(&want, 8, e) || !get(&got, 8, a)) { puts("the answers end early"); exit(1); }
			all++;
			heads += want.len >= 0;
			if (got.len == -2) {
				if (want.len == -4) circles++;
				else if (want.len == -3) both++;
				else if (got.sum) { if (refused++ < 5 && must) { printf("refused: "); show(text, strlen(text)); puts(""); } }
				else {
					left++;
					for (k = 0; k < l.len[i] && (unsigned char)l.data[l.at[i] + k] < 128; k++);
					if (k == l.len[i] && plain++ < 5 && must) { printf("left to git: %s  \"", text); show(l.data + l.at[i], l.len[i]); puts("\""); }
				}
			} else if (want.len == -4) circles++;
			else if (want.len != got.len || want.sum != got.sum) {
				if (wrong++ < 15) {
					printf("kind %d  /", kind); show(text, strlen(text)); printf("/  \""); show(l.data + l.at[i], l.len[i] < 300 ? l.len[i] : 300);
					printf("\"\n  expected length %d (%08x), actual %d (%08x)\n", want.len, want.sum, got.len, got.sum);
				}
			}
		}
	}
	printf("%ld lines, %ld heads: %ld differ; left to git %ld (%ld of them ASCII), with refused patterns %ld, with those git refuses too %ld; git never comes back from %ld\n",
	       all, heads, wrong, left, plain, refused, both, circles);
	exit(wrong || (must && (plain || refused)));
}

/* Lines. */

static char out[1 << 20];
static size_t len;
static void add(const char *s) { size_t n = strlen(s); if (len + n < sizeof(out)) { memcpy(out + len, s, n); len += n; } }
static void add_byte(int c) { if (len < sizeof(out)) out[len++] = c; }

static const char *spice[] = {
	" ", " ", "\t", "  ", "\r", "", "(", ")", "{", "}", "[", "]", ";", ":", ",", "=", "\"", "'", "#", "@", "<", ">", "-", "_", "$", "/", "*",
	"\\", "é", "ß", "中", "\xc2\xa0", "\xe2\x80\x83", "\xe3\x80\x80", "ı", "ſ", "İ", "K", "\xff", "\xe9", "\xc3", "\x80", "\xa0", "\x85", "\xed\xa0\x80",
	"\xf5\x80\x80\x80", "\v", "\f", "a", "Z", "0", "x1", "\xe1\xb2\x89",
};
#define NSPICE (sizeof(spice) / sizeof(*spice))
static int ascii;
static void season(void)
{
	const char *s = spice[rnd(NSPICE)];
	if (!rnd(40)) add_byte(0);
	else if (!ascii || (unsigned char)*s < 128) add(s);
}

/* Adds a text that the expression at p matches; stops at the end of the group. */
static const char *sample(const char *p, int basic, int fold, int silent);

/* The end of an atom, and what it says in between if it is one that can be said. */
static const char *sample_atom(const char *p, int basic, int fold, int silent)
{
	if (basic ? p[0] == '\\' && p[1] == '(' : *p == '(') {
		p = sample(p + 1 + basic, basic, fold, silent);
		return *p ? p + 1 + basic : p;
	}
	if (*p == '[') {
		unsigned char set[256] = { 0 }, not = 0;
		const char *from;
		int c, last = -1, tries = 0;
		p++;
		if (*p == '^') { not = 1; p++; }
		for (from = p; *p && (*p != ']' || p == from); p++) {
			if (p[0] == '[' && p[1] == ':') {
				for (c = 1; c < 128; c++)
					if (!strncmp(p, "[:alnum:]", 9) ? isalnum(c) : !strncmp(p, "[:space:]", 9) ? isspace(c) : isalpha(c)) set[c] = 1;
				while (*p && !(p[0] == ':' && p[1] == ']')) p++;
				if (*p) p++;
				last = -1;
			} else if (*p == '-' && last >= 0 && p[1] && p[1] != ']') {
				for (c = last; c <= (unsigned char)p[1]; c++) set[c] = 1;
				p++;
				last = -1;
			} else { last = (unsigned char)*p; set[last] = 1; }
		}
		if (!silent) {
			do c = rnd(not && !ascii && !rnd(8) ? 256 : 128); while (tries++ < 500 && (set[c] == not || (c < 32 && c != '\t' && rnd(20)) || c == '\n'));
			if (tries < 500) add_byte(c);
		}
		return *p ? p + 1 : p;
	}
	if (*p == '\\' && p[1]) {
		if (!silent) switch (p[1]) {
			case 'w': add("w"); break;
			case 'W': case 's': add(" "); break;
			case 'S': add("="); break;
			case 'b': case 'B': case '<': case '>': case '`': case '\'': break;
			default: add_byte(p[1]);
		}
		return p + 2;
	}
	if (!silent && *p != '^' && *p != '$') {
		if (*p == '.') { if (rnd(3)) add_byte("ab (c)1;"[rnd(8)]); else season(); }
		else add_byte(fold && rnd(3) == 0 && isalpha(*p) ? *p ^ 32 : *p);
	}
	return *p ? p + 1 : p;
}

static const char *sample_branch(const char *p, int basic, int fold, int silent)
{
	while (*p && !(basic ? p[0] == '\\' && (p[1] == '|' || p[1] == ')') : *p == '|' || *p == ')')) {
		const char *atom = p, *op;
		int low = 1, high = 1, times;
		p = sample_atom(atom, basic, fold, 1);
		op = basic && *p == '\\' ? p + 1 : p;
		if (*p == '*') { low = 0; high = 5; p++; }
		else if ((basic ? *p == '\\' : 1) && (*op == '+' || *op == '?')) { low = *op == '+'; high = *op == '+' ? 4 : 1; p = op + 1; }
		else if ((basic ? *p == '\\' : 1) && *op == '{') {
			low = high = strtol(op + 1, (char **)&op, 10);
			if (*op == ',') { high = strtol(op + 1, (char **)&op, 10); if (!high) high = low + 3; }
			if (low > 20) low = 20;
			if (high > 20) high = 20;
			while (*op && *op != '}') op++;
			p = *op ? op + 1 : op;
		}
		if (silent) continue;
		times = low + (high > low ? rnd(high - low + 1) : 0);
		if (high > 3 && !rnd(30)) times = low + rnd(60);
		while (times-- > 0) sample_atom(atom, basic, fold, 0);
	}
	return p;
}

static const char *sample(const char *p, int basic, int fold, int silent)
{
	const char *from = p, *end;
	int branches = 1, pick;
	for (end = sample_branch(p, basic, fold, 1); *end && (basic ? end[1] == '|' : *end == '|'); end = sample_branch(end + 1 + basic, basic, fold, 1)) branches++;
	if (silent) return end;
	pick = rnd(branches);
	while (pick--) from = sample_branch(from, basic, fold, 1) + 1 + basic;
	sample_branch(from, basic, fold, 0);
	return end;
}

static void put_line(void)
{
	uint32_t n = len;
	put(&n, 4); put(out, n);
}

/* A line that this pattern is likely to have something to say about. */
static void make_line(const char *pattern, int basic, int fold)
{
	const char *from = pattern, *p;
	char one[8000];
	int n = 1, i;
	len = 0;
	for (p = pattern; *p; p++) n += *p == '\n';
	for (i = rnd(n); i > 0; i--) from = strchr(from, '\n') + 1;
	snprintf(one, sizeof(one), "%.*s", (int)strcspn(from, "\n"), from);
	if (rnd(12) == 0) for (i = rnd(3); i >= 0; i--) add(rnd(3) ? " " : "\t");
	sample(*one == '!' ? one + 1 : one, basic, fold, 0);
	/* Change it here and there. */
	if (rnd(2)) for (i = rnd(3); i >= 0; i--) {
		static char rest[sizeof(out)];
		size_t at = rnd(len + 1), more = len - at;
		memcpy(rest, out + at, more);
		if (more && rnd(3) == 0) { memmove(rest, rest + 1, more - 1); more--; }
		len = at;
		if (rnd(5)) season();
		if (rnd(10) == 0) continue;
		if (len + more < sizeof(out)) { memcpy(out + len, rest, more); len += more; }
	}
	/* The places where git cuts. */
	if (rnd(8) == 0) {
		size_t to = 77 + rnd(8);
		while (len < to) if (rnd(4)) add_byte("abc d"[rnd(5)]); else season();
	} else if (rnd(200) == 0) {
		int c = "ab .("[rnd(5)];
		for (i = rnd(3000); i > 0; i--) add_byte(rnd(20) ? c : ' ');
	}
	if (rnd(10) == 0) for (i = rnd(4); i >= 0; i--) add(rnd(2) ? " " : rnd(2) ? "\t" : "\r");
	/* A line is a line. */
	for (p = memchr(out, '\n', len); p; p = memchr(out, '\n', len)) out[p - out] = ' ';
	if (rnd(20) || !len) { if (rnd(12) == 0) add("\r"); add("\n"); }
}

/* Patterns. */

static int basic;
static const char *pick[4];
static void op(const char *s) { if (basic) add("\\"); add(s); }

static void literal(void)
{
	const char *s = pick[rnd(4)];
	if (strchr(basic ? ".*[]\\^$" : ".*+?{}()[]|\\^$", *s)) add("\\");
	add(s);
}

static void bracket(void)
{
	static const char *parts[] = { "a-z", "A-Z", "0-9", "[:alnum:]", "[:space:]", "[:alpha:]", " \t", "_", "[:upper:]", "[:punct:]", "a-c", "(", ";" };
	int n = 1 + rnd(3);
	add(rnd(3) ? "[" : "[^");
	while (n--) if (rnd(3)) add(parts[rnd(sizeof(parts) / sizeof(*parts))]); else { const char *s = pick[rnd(4)]; if (!strchr("]^-\\[", *s)) add(s); else add("x"); }
	add("]");
}

static void expression(int depth);

static void atom(int depth)
{
	static const char *operators[] = { "\\w", "\\W", "\\s", "\\S", "\\b", "\\B", "\\<", "\\>", "^", "$", "\\`", "\\'" };
	switch (rnd(11)) {
	case 0: add("."); break;
	case 1: case 2: bracket(); break;
	case 3:
		if (rnd(5)) { literal(); break; }
		add(operators[rnd(12)]);
		if (rnd(2)) return;
		break;
	case 4: case 5: case 6: case 7:
		if (depth < 4) { op("("); expression(depth + 1); op(")"); break; }
		/* fallthrough */
	default: literal();
	}
	if (rnd(5) < 2) switch (rnd(9)) {
	case 0: case 1: case 2: add("*"); break;
	case 3: case 4: op("+"); break;
	case 5: case 6: op("?"); break;
	case 7: op("{"); add(rnd(2) ? "2" : "1,2"); op("}"); break;
	default: op("{"); add(rnd(2) ? "0,2" : "1,"); op("}"); if (rnd(4) == 0) op("+");
	}
}

static void expression(int depth)
{
	int branches = rnd(3) ? 1 : 2 + rnd(2);
	while (branches--) {
		int n = rnd(12) ? 1 + rnd(4) : 0;
		while (n--) atom(depth);
		if (branches) op("|");
	}
}

static void make_pattern(char *to, size_t size)
{
	static const char *atoms[] = { "a", "b", "c", " ", "a", "b", "def", "class", "x", "1", "(", "_", "A", ";", "{", "é", "ß", "中" };
	int i, lines = rnd(4) ? 1 : 2 + rnd(2);
	for (i = 0; i < 4; i++) pick[i] = atoms[rnd(ascii || rnd(8) ? 15 : 18)];
	len = 0;
	while (lines--) {
		if (rnd(lines ? 3 : 40) == 0) add("!");
		if (rnd(3)) add("^");
		if (rnd(3) == 0) add("[ \t]*");
		if (rnd(3) == 0) { op("("); expression(1); if (rnd(2)) add(".*"); op(")"); if (rnd(2)) add("$"); }
		else expression(0);
		if (lines) add("\n");
	}
	if (rnd(30) == 0) for (i = rnd(6); i >= 0; i--) add_byte("ab()[]{}*+?|\\^$.!1:="[rnd(20)]);
	if (len >= size) len = size - 1;
	memcpy(to, out, len);
	to[len] = 0;
}

static void generate(uint64_t seed, long cases)
{
	state = seed * 0x9e3779b97f4a7c15u + 1;
	while (cases--) {
		static char pattern[8000];
		uint8_t kind = rnd(3) ? 1 + (rnd(3) == 0) : 0;
		const char *text = pattern;
		uint16_t n;
		uint32_t lines = kind ? 40 : 200, i;
		int fold = 0;
		basic = kind == 2;
		if (kind) make_pattern(pattern, sizeof(pattern));
		else text = names[rnd(NNAMES)];
		n = strlen(text);
		put(&kind, 1); put(&n, 2); put(text, n); put(&lines, 4);
		if (!kind) {
			struct userdiff_driver *d = userdiff_find_by_name(text);
			fold = d && d->funcname.pattern && d->funcname.cflags & REG_ICASE;
			snprintf(pattern, sizeof(pattern), "%s", d && d->funcname.pattern ? d->funcname.pattern : "^[ a-zA-Z_$0-9].*");
		}
		for (i = 0; i < lines; i++) { make_line(pattern, basic, fold); put_line(); }
	}
}

static char *read_all(size_t *size)
{
	size_t n = 0, room = 1 << 20, got;
	char *d = xmalloc(room);
	while ((got = fread(d + n, 1, room - n, stdin)) > 0) if ((n += got) == room) d = xrealloc(d, room *= 2);
	*size = n;
	return d;
}

static void every_line(int argc, char **argv)
{
	size_t size, at, end, slots = 1 << 24;
	char *d = read_all(&size);
	uint64_t *seen = xcalloc(slots, 8);
	uint32_t *from = xmalloc(slots * 4), *length = xmalloc(slots * 4), n = 0, i, again = 0xffffffff;
	int k;
	for (at = 0; at < size && n < slots / 2; at = end) {
		char *e = memchr(d + at, '\n', size - at);
		uint64_t h = 1469598103934665603u, slot;
		end = e ? e - d + 1 : size;
		for (i = 0; i < end - at; i++) h = (h ^ (unsigned char)d[at + i]) * 1099511628211u;
		h |= 1;
		for (slot = (h >> 20) % slots; seen[slot] && seen[slot] != h; slot = (slot + 1) % slots);
		if (seen[slot]) continue;
		seen[slot] = h;
		from[n] = at; length[n++] = end - at;
	}
	for (k = 0; k < (argc ? argc : (int)NNAMES); k++) {
		const char *name = argc ? argv[k] : names[k];
		uint8_t kind = 0;
		uint16_t m = strlen(name);
		put(&kind, 1); put(&m, 2); put(name, m);
		if (k) { put(&again, 4); continue; }
		put(&n, 4);
		for (i = 0; i < n; i++) { put(&length[i], 4); put(d + from[i], length[i]); }
	}
}

static void timed(const char *name, const char *locale)
{
	size_t size, at, end, *ends, n = 0;
	char *d = read_all(&size), buf[80];
	xdemitconf_t c = { 0 };
	int round;
	struct timespec x, y;
	if (!setlocale(LC_CTYPE, locale)) exit(1);
	clock_gettime(CLOCK_MONOTONIC, &x);
	find_rule(&c, 0, name);
	clock_gettime(CLOCK_MONOTONIC, &y);
	ends = xmalloc((size + 1) * sizeof(size_t));
	for (at = 0; at < size; at = end) {
		char *e = memchr(d + at, '\n', size - at);
		ends[n++] = end = e ? e - d + 1 : size;
	}
	for (round = 0; round < 3; round++) {
		struct timespec a, b;
		long lines, heads = 0;
		clock_gettime(CLOCK_MONOTONIC, &a);
		for (at = 0, lines = 0; lines < (long)n; at = ends[lines++]) heads += ask(&c, d + at, ends[lines] - at, buf) >= 0;
		clock_gettime(CLOCK_MONOTONIC, &b);
		if (round == 2) printf("%-10s %8ld lines %7ld heads %8.1f ns per line, compiled in %ld us\n", name, lines, heads,
			       ((b.tv_sec - a.tv_sec) * 1e9 + b.tv_nsec - a.tv_nsec) / lines, (y.tv_nsec - x.tv_nsec) / 1000);
	}
}

int main(int argc, char **argv)
{
	static char room[1 << 20];
	setvbuf(stdout, room, _IOFBF, sizeof(room));
	if (argc >= 4 && !strcmp(argv[1], "gen")) { ascii = argc > 4; generate(strtoull(argv[2], NULL, 10), atol(argv[3])); }
	else if (argc >= 2 && !strcmp(argv[1], "lines")) every_line(argc - 2, argv + 2);
	else if (argc == 3 && !strcmp(argv[1], "run")) run(argv[2]);
	else if (argc >= 5 && !strcmp(argv[1], "cmp")) compare(argv[2], argv[3], argv[4], argc > 5);
	else if (argc == 4 && !strcmp(argv[1], "time")) timed(argv[2], argv[3]);
	else return 2;
	return 0;
}
