/*
 * Makes hostile pairs of files for diff_ref.c and hunks_ref.c. Each pair is what `put_options` writes, the two
 * lengths, and the two files.
 */
static void put_options(void);

/* 6, or PRINTED for pairs that are to be printed: code with blocks that slide, and heads that are hard to cut. */
#define PRINTED 10
static int styles = 6;
static uint32_t huge_lines; /* how many more this pair may have */

static uint64_t seed;
static uint32_t rnd(uint32_t n)
{
	seed ^= seed << 13;
	seed ^= seed >> 7;
	seed ^= seed << 17;
	return (uint32_t)((seed * 0x2545F4914F6CDD1DULL) >> 32) % n;
}

struct buf { char *p; size_t n, cap; };
static void put(struct buf *b, const void *p, size_t n)
{
	if (!n) return;
	if (b->n + n > b->cap) {
		b->cap = (b->n + n) * 2;
		b->p = xrealloc(b->p, b->cap);
	}
	memcpy(b->p + b->n, p, n);
	b->n += n;
}

static void put_line(struct buf *b, uint32_t alphabet, int style)
{
	char t[400];
	int n = 0;
	uint32_t v = rnd(alphabet);
	switch (style) {
	case 0: n = snprintf(t, sizeof t, "%c\n", 'a' + v % 26); break;
	case 1: n = snprintf(t, sizeof t, "    line number %u of this\n", v); break;
	case 2: n = snprintf(t, sizeof t, "%u\r\n", v); break;
	case 3: /* same length and same end, so that only the start tells them apart, or only a part in between */
		if (v % 3) n = snprintf(t, sizeof t, "%08u-------------------- common ending\n", v);
		else n = snprintf(t, sizeof t, "the same start of the line %08u and %60s the same end\n", v, "");
		break;
	case 4: /* binary and very short lines */
		for (n = 0; n < (int)(v % 11); n++) t[n] = (char)((v * 7 + n) % 3);
		t[n++] = '\n';
		break;
	case 6: { /* code: blocks, blank lines and indents that make a group of lines slide */
		static const char *const words[] = { "{", "}", "", "", "", "if (x) {", "return;", "end", "int f(void)", "/*", " */", "\\", "$x" };
		uint32_t i, indent = v % 7;
		for (i = 0; i < indent; i++) {
			if (v / 7 % 3) t[n++] = '\t';
			else { memset(t + n, ' ', 4); n += 4; }
		}
		n += snprintf(t + n, sizeof t - n, "%s%s", words[v / 21 % 13], v / 273 % 9 ? "\n" : "\r\n");
		break;
	}
	case 7: { /* lines that may stand behind the second @@, about 80 bytes long, in UTF-8 and not */
		static const char *const parts[] = { "a", "\xc3\xa9", "\xe2\x82\xac", "\xf0\x9f\x98\x80", " ", "word", "\t", "x", "@@", "\r" };
		static const char *const wrong[] = { "\xe9", "\xc0\x80", "\xed\xa0\x80", "\xef\xbf\xbf", "\xf4\x90\x80\x80", "\xe2\x82", "\x80", "\xff" };
		uint32_t length = v % 3 ? 70 + v % 23 : v % 95;
		n = snprintf(t, sizeof t, "%s", v % 5 ? "_$aZ" + v % 4 : "");
		while ((uint32_t)n < length) {
			const char *p = rnd(200) ? parts[rnd(10)] : wrong[rnd(8)];
			memcpy(t + n, p, strlen(p));
			n += strlen(p);
		}
		if (!(v % 4)) while (n > 0 && n < 90) t[n++] = " \t\f\v"[rnd(4)];
		t[n++] = '\n';
		break;
	}
	case 8: /* blank or nearly so, of every width up to beyond 200, with a NUL now and then */
		for (n = 0; n < (int)(v % 60); n++) t[n] = "\t   \t \r\f"[(v + n * 3) % (v % 9 ? 7 : 8)];
		if (v % 4 == 3) t[n++] = v % 8 == 3 ? 'x' : 0;
		t[n++] = '\n';
		break;
	case 9: /* mostly short, a few very long */
		if (huge_lines && !rnd(10)) {
			char *big = xmalloc(70000);
			uint32_t size = 100 + rnd(69000);
			huge_lines--;
			memset(big, 'a' + v % 3, size);
			big[size - 1] = '\n';
			put(b, big, size);
			free(big);
			return;
		}
		n = snprintf(t, sizeof t, "%*s%c\n", (int)(v % 5) * 2, "", 'a' + v % 4);
		break;
	default:
		for (n = 0; n < (int)(v % 300); n++) t[n] = 'a' + (v + n) % 26;
		t[n++] = '\n';
	}
	put(b, t, n);
}

/* A run of lines out of `from`, cut on line borders, or anywhere if `rough`. */
static void put_piece(struct buf *b, struct buf *from, int rough)
{
	size_t s, e;
	if (!from->n) return;
	s = rnd(from->n);
	e = s + rnd(from->n - s + 1);
	if (!rough) {
		while (s && from->p[s - 1] != '\n') s--;
		while (e > s && e < from->n && from->p[e - 1] != '\n') e++;
	}
	put(b, from->p + s, e - s);
}

/* One line for shapes 3 to 5: a few texts are very common, most are rare. */
static void put_mixed(struct buf *b, uint32_t rare)
{
	char t[32];
	uint32_t kind = rnd(16);
	uint32_t v = !kind ? rnd(3) : kind < 3 ? 10 + rnd(80) : 1000 + rnd(rare);
	put(b, t, snprintf(t, sizeof t, "%u\n", v));
}

/*
 * Files whose edits cost far more than the limits: stretches with an edit every few lines, runs of equal lines about
 * as long as the shortest that counts as a snake, and long runs with no match at all, common lines among them.
 */
static void gen_costly(struct buf *f, int shape)
{
	uint32_t blocks = shape == 3 ? 2 + rnd(9) : 12, rare = rnd(2) ? 1000000 : 200 + rnd(5000);
	uint32_t i, j, scale = shape == 3 ? 1 : shape == 4 ? 30 : 600;
	while (blocks--) {
		uint32_t kind = rnd(4), n = scale * (1 + rnd(kind != 1 ? 400 : shape == 3 ? 9000 : 900));
		uint32_t gap = 3 + rnd(30);
		if (kind < 2) {
			for (i = 0; i < n; ) {
				struct buf common = { 0 };
				uint32_t run = rnd(2) ? 17 + rnd(8) : rnd(gap * 2);
				for (j = 0; j < run; j++) put_mixed(&common, rare);
				put(&f[0], common.p, common.n);
				put(&f[1], common.p, common.n);
				free(common.p);
				for (j = rnd(4); j; j--) put_mixed(&f[0], rare);
				for (j = rnd(4); j; j--) put_mixed(&f[1], rare);
				i += run + 1;
			}
		} else if (kind == 2) {
			for (i = 0; i < n; i++) put_mixed(&f[0], rare);
			for (i = scale * rnd(400); i; i--) put_mixed(&f[1], rare);
		} else { /* no match but for a few common lines */
			for (i = 0; i < n; i++)
				if (rnd(gap * 3)) put_line(&f[rnd(2)], 1000000, 1);
				else put_mixed(&f[rnd(2)], 1);
		}
	}
}

/*
 * A long text over and over, once more in one file than in the other. The group can slide further than git looks for
 * the best indent, and most lines of the text are alike, so that it matters where git stops looking.
 */
static void gen_period(struct buf *f)
{
	struct buf text = { 0 };
	uint32_t i, k, lines = 80 + rnd(60), more = rnd(2), times = 1 + rnd(3), deep = rnd(4) ? 0 : 24, plain = rnd(3);
	/* the one line that is better than all others, often just where git stops */
	uint32_t special = lines > 101 && rnd(3) ? lines - 101 + rnd(3) : rnd(lines);
	for (i = 0; i < lines; i++) {
		static const char tabs[] = "\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t";
		char t[80];
		int indent = deep + (i == special ? !!rnd(3) * !!deep : 2 + (!plain && !rnd(40)));
		int n = plain || rnd(100) ? snprintf(t, sizeof t, "%.*sline %u\n", indent, tabs, i) : snprintf(t, sizeof t, "\n");
		put(&text, t, n);
	}
	for (k = 0; k < 2; k++) {
		if (!rnd(4)) put_line(&f[k], 3, 6);
		for (i = 0; i < times + (k == more); i++) put(&f[k], text.p, text.n);
		if (deep) put(&f[k], "\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\t\tx\n", 28);
		else if (!rnd(4)) put_line(&f[k], 3, 6);
	}
	free(text.p);
}

/*
 * Changes whose lines the other file does not have near them, but does have, once or very often, in what both files
 * start or end with. That decides which lines git leaves out of its search, and how long the search is.
 */
static void gen_outside(struct buf *f, int shape)
{
	uint32_t i, k, parts = 1 + rnd(5), size = shape ? 600 : 60, names[2] = { 1 + rnd(rnd(2) ? 3 : 60), 1 + rnd(rnd(2) ? 3 : 60) };
	uint32_t kinds = rnd(3) ? 1 + rnd(rnd(2) ? 4 : 30) : 1000000, known = rnd(9), sparse = shape == 2 && rnd(2);
	struct buf ends[2] = { { 0 } };
	char t[40];
	if (sparse) parts = 300 + rnd(500); /* enough for the search to reach its limits though no two are close */
	for (k = 0; k < 2; k++)
		for (i = rnd(3) ? rnd(size * 3) : 0; i; i--) {
			uint32_t kind = rnd(5);
			if (kind < 4) put(&ends[k], t, snprintf(t, sizeof t, "%s %u\n", kind & 1 ? "old" : "new", rnd(names[kind & 1])));
			else put(&ends[k], t, snprintf(t, sizeof t, "both %u\n", rnd(kinds)));
		}
	for (k = 0; k < 2; k++) put(&f[k], ends[0].p, ends[0].n);
	while (parts--) {
		for (k = 0; k < 2; k++)
			for (i = sparse ? rnd(3) : rnd(4) ? rnd(12) : rnd(size); i; i--)
				put(&f[k], t, rnd(8) < known ? snprintf(t, sizeof t, "%s %u\n", k ? "new" : "old", rnd(names[!k]))
							 : snprintf(t, sizeof t, "only %u %u\n", k, rnd(1000000)));
		for (i = !parts ? 0 : sparse ? 40 + rnd(40) : rnd(2) ? 1 + rnd(9) : rnd(300); i; i--) {
			int n = snprintf(t, sizeof t, "both %u\n", rnd(kinds));
			put(&f[0], t, n);
			put(&f[1], t, n);
		}
	}
	for (k = 0; k < 2; k++) put(&f[k], ends[1].p, ends[1].n);
	free(ends[0].p);
	free(ends[1].p);
}

/*
 * A line that both files start with many times, once among just as many new lines as it takes for git to leave it out
 * of the search, between lines that can be matched in several ways. Leaving it out can change which way is taken.
 */
static void gen_crowd(struct buf *f)
{
	static const uint32_t sizes[] = { 0, 1, 8, 9, 10 };
	uint32_t i, k, kinds = 1 + rnd(3), part, parts = 1 + rnd(2);
	char t[40];
	for (i = 40 + rnd(50); i; i--) {
		uint32_t v = rnd(3);
		int n = v < 2 ? snprintf(t, sizeof t, "often %u\n", v) : snprintf(t, sizeof t, "line %u\n", rnd(9));
		for (k = 0; k < 2; k++) put(&f[k], t, n);
	}
	for (part = 0; part <= parts; part++)
		for (k = 0; k < 2; k++) {
			uint32_t size = part && rnd(5) ? sizes[rnd(5)] : 0, at = size && rnd(5) < 3 ? 1 + rnd(size) : 1000;
			for (i = 0; i < size; i++) {
				if (i == at) put(&f[k], t, snprintf(t, sizeof t, "often %u\n", k));
				put(&f[k], t, snprintf(t, sizeof t, "only %u %u\n", k, rnd(1000000)));
			}
			for (i = rnd(4); i; i--) put(&f[k], t, snprintf(t, sizeof t, "%c\n", 'x' + rnd(kinds)));
		}
}

/* Other blanks here and there: more of them, fewer, some where there were none, and carriage returns that come and go. */
static void change_blanks(struct buf *f)
{
	static const char blanks[] = " \t \r \f ";
	struct buf out = { 0 };
	uint32_t often = 1 + rnd(rnd(2) ? 3 : 40);
	size_t at = 0;
	while (at < f->n) {
		char *nl = memchr(f->p + at, '\n', f->n - at);
		size_t end = nl ? (size_t)(nl - f->p) : f->n, i;
		uint32_t what = rnd(often) ? 9 : rnd(9), place = end > at ? rnd(end - at + 1) : 0;
		for (i = at; i < end; i++) {
			char c = f->p[i];
			if (what == 0 && (c == ' ' || c == '\t')) put(&out, " \t", 1 + rnd(2));
			else if (what == 1 && (c == ' ' || c == '\t') && !rnd(2)) continue;
			else if (what == 2 && (c == ' ' || c == '\t')) put(&out, &blanks[rnd(8)], 1);
			else if (what == 3 && i - at == place) { put(&out, &blanks[rnd(8)], 1); put(&out, &c, 1); }
			else if (what == 4 && c == '\r') continue;
			else put(&out, &c, 1);
		}
		if (what == 5) put(&out, "\r", 1);
		if (what == 6) put(&out, &blanks[rnd(6)], 1 + rnd(3));
		if (what == 7) put(&out, "\r\r", 2);
		if (what == 8 && out.n && (out.p[out.n - 1] == ' ' || out.p[out.n - 1] == '\t')) out.n--;
		if (nl) put(&out, "\n", 1);
		at = end + 1;
	}
	free(f->p);
	*f = out;
}

static void gen(long count, int shape)
{
	static const uint32_t alphabets[] = { 1, 2, 3, 5, 12, 40, 1000, 1000000 };
	while (count--) {
		struct buf f[2] = { { 0 } };
		uint32_t head[2];
		uint32_t top = shape == 0 ? 12 : shape == 1 ? 400 : 12000;
		uint32_t lines = shape == 2 ? top / 2 + rnd(top) : rnd(top);
		uint32_t alphabet = alphabets[rnd(8)];
		int style = rnd(styles);
		uint32_t i, change = 1 + rnd(rnd(2) ? 4 : 60);
		int mode = rnd(8);

		huge_lines = rnd(4);
		if (shape >= 3) {
			gen_costly(f, shape);
			lines = 0;
			mode = 8;
		} else if (styles > 6 && !rnd(shape ? 10 : 200)) {
			gen_period(f);
			lines = 0;
			mode = 8;
		} else if (!rnd(6)) {
			if (rnd(2)) gen_crowd(f);
			else gen_outside(f, shape);
			lines = 0;
			mode = 8;
		}
		for (i = 0; i < lines; i++)
			put_line(&f[0], alphabet, rnd(20) ? style : (int)rnd(styles));
		if (mode == 0) { /* unrelated */
			uint32_t other = rnd(top);
			for (i = 0; i < other; i++) put_line(&f[1], alphabet, style);
		} else if (mode == 1) { /* pieces of the first, moved about */
			for (i = rnd(8); i; i--)
				if (rnd(3)) put_piece(&f[1], &f[0], !rnd(6));
				else put_line(&f[1], alphabet, style);
		} else if (mode < 8) { /* an edit: runs of lines dropped, added or replaced here and there */
			size_t at = 0;
			while (at < f[0].n) {
				char *nl = memchr(f[0].p + at, '\n', f[0].n - at);
				size_t end = nl ? (size_t)(nl - f[0].p) + 1 : f[0].n;
				if (!rnd(change + 1)) {
					uint32_t what = rnd(styles > 6 ? 6 : 4);
					uint32_t run = 1 + rnd(rnd(4) ? 3 : 30);
					if (what > 3) { /* the lines just before once more: the usual group that can slide */
						size_t s = f[1].n;
						struct buf again = { 0 };
						for (i = 0; i <= run && s; i++)
							do s--; while (s && f[1].p[s - 1] != '\n');
						put(&again, f[1].p + s, f[1].n - s);
						put(&f[1], again.p, again.n);
						free(again.p);
						if (what == 4) put(&f[1], f[0].p + at, end - at);
					} else if (what != 0)
						for (i = 0; i < run; i++)
							put_line(&f[1], rnd(3) ? alphabet : 1000000, style);
					if (what == 1) put(&f[1], f[0].p + at, end - at);
				} else
					put(&f[1], f[0].p + at, end - at);
				at = end;
			}
		}
		if (shape < 3 && !rnd(5)) { /* the same lines on both sides, for a real common head and tail */
			struct buf h = { 0 }, both[2] = { { 0 } };
			for (i = rnd(top / 2 + 1); i; i--) put_line(&h, alphabet, style);
			for (i = 0; i < 2; i++) {
				if (rnd(9)) put(&both[i], h.p, h.n);
				put(&both[i], f[i].p, f[i].n);
				if (rnd(9)) put(&both[i], h.p, h.n);
				free(f[i].p);
				f[i] = both[i];
			}
			free(h.p);
		}
		for (i = 0; i < 2; i++)
			if (f[i].n && !rnd(6)) f[i].n -= rnd(3) ? 1 : rnd(f[i].n > 9 ? 9 : f[i].n);
		if (styles > 6 && !rnd(12)) /* no newline at the end of either */
			for (i = 0; i < 2; i++)
				if (f[i].n && f[i].p[f[i].n - 1] == '\n') f[i].n--;
		if (styles > 6 && shape < 3 && rnd(2)) change_blanks(&f[rnd(2)]);
		if (!rnd(200)) f[rnd(2)].n = 0;
		put_options();
		head[0] = f[0].n;
		head[1] = f[1].n;
		fwrite(head, 4, 2, stdout);
		fwrite(f[0].p, 1, f[0].n, stdout);
		fwrite(f[1].p, 1, f[1].n, stdout);
		free(f[0].p);
		free(f[1].p);
	}
}
