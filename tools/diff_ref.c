/*
 * The reference for the line diff: git's own xdiff, linked from a built git v2.98.0 tree.
 *
 *   cc -O2 -I$GIT -I$GIT/xdiff diff_ref.c $GIT/libgit.a ... -lz -lpthread   (see fuzz.sh)
 *
 *   diff_ref gen SEED COUNT SHAPE > cases     SHAPE: 0 small, 1 medium, 2 large, 3 made to
 *                                             reach the search's cost limits, 4 the same with enough lines (65536) for the search
 *                                             to jump to a good snake, 5 the same past a million lines
 *   diff_ref run CASES > expected             the lines xdl_do_diff marks as changed
 *   diff_ref time CASES ROUNDS                xdi_diff_outf as `git log -G` calls it, without a regex
 *
 * `run` also checks that xdl_change_compact and the emitter leave the multiset of changed texts alone.
 */
#include "git-compat-util.h"
#include "strbuf.h"
#include "xdiff-interface.h"
#include "xinclude.h"
#include <time.h>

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
	case 3: /* same length and same end, so that only the start tells them apart */
		n = snprintf(t, sizeof t, "%08u-------------------- common ending\n", v); break;
	case 4: /* binary and very short lines */
		for (n = 0; n < (int)(v % 11); n++) t[n] = (char)((v * 7 + n) % 3);
		t[n++] = '\n';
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

static void gen(long count, int shape)
{
	static const uint32_t alphabets[] = { 1, 2, 3, 5, 12, 40, 1000, 1000000 };
	while (count--) {
		struct buf f[2] = { { 0 } };
		uint32_t head[3];
		uint32_t top = shape == 0 ? 12 : shape == 1 ? 400 : 12000;
		uint32_t lines = shape == 2 ? top / 2 + rnd(top) : rnd(top);
		uint32_t alphabet = alphabets[rnd(8)];
		int style = rnd(6);
		uint32_t i, change = 1 + rnd(rnd(2) ? 4 : 60);
		int mode = rnd(8);

		if (shape >= 3) {
			gen_costly(f, shape);
			lines = 0;
			mode = 8;
		}
		for (i = 0; i < lines; i++)
			put_line(&f[0], alphabet, rnd(20) ? style : (int)rnd(6));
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
					uint32_t what = rnd(4);
					uint32_t run = 1 + rnd(rnd(4) ? 3 : 30);
					if (what != 0)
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
		if (!rnd(200)) f[rnd(2)].n = 0;
		head[0] = !rnd(4);
		head[1] = f[0].n;
		head[2] = f[1].n;
		fwrite(head, 4, 3, stdout);
		fwrite(f[0].p, 1, f[0].n, stdout);
		fwrite(f[1].p, 1, f[1].n, stdout);
		free(f[0].p);
		free(f[1].p);
	}
}

/* static in xdiff-interface.c */
static void trim_common_tail(mmfile_t *a, mmfile_t *b)
{
	const int blk = 1024;
	long trimmed = 0, recovered = 0;
	char *ap = a->size ? a->ptr + a->size : a->ptr;
	char *bp = b->size ? b->ptr + b->size : b->ptr;
	long smaller = (a->size < b->size) ? a->size : b->size;

	while (blk + trimmed <= smaller && !memcmp(ap - blk, bp - blk, blk)) {
		trimmed += blk;
		ap -= blk;
		bp -= blk;
	}
	while (recovered < trimmed)
		if (ap[recovered++] == '\n')
			break;
	a->size -= trimmed - recovered;
	b->size -= trimmed - recovered;
}

static uint64_t text_hash(int sign, const char *p, size_t n)
{
	uint64_t h = 1469598103934665603ULL ^ sign;
	while (n--) h = (h ^ (unsigned char)*p++) * 1099511628211ULL;
	h ^= h >> 31;
	return h * 0x9E3779B97F4A7C15ULL;
}

static uint64_t emitted, emitted_nr;
static int on_line(void *priv UNUSED, char *line, unsigned long len)
{
	if (line[0] == '+' || line[0] == '-') {
		emitted += text_hash(line[0], line + 1, len - 1);
		emitted_nr++;
	}
	return 0;
}

static uint64_t marked(xdfile_t *x, int sign, uint32_t *nr)
{
	uint64_t sum = 0;
	*nr = 0;
	for (size_t i = 0; i < x->nrec; i++)
		if (x->changed[i]) {
			const char *p = (const char *)x->recs[i].ptr;
			size_t n = x->recs[i].size;
			(*nr)++;
			if (n && p[n - 1] == '\n')
				sum += text_hash(sign, p, n);
			else { /* the emitter completes the line */
				char *q = xmallocz(n);
				memcpy(q, p, n);
				q[n] = '\n';
				sum += text_hash(sign, q, n + 1);
				free(q);
			}
		}
	return sum;
}

static void put_marked(xdfile_t *x, const char *base)
{
	for (size_t i = 0; i < x->nrec; i++)
		if (x->changed[i]) {
			uint32_t at = (const char *)x->recs[i].ptr - base;
			fwrite(&at, 4, 1, stdout);
		}
}

int main(int argc, char **argv)
{
	struct strbuf in = STRBUF_INIT;
	char *p, *end;
	int timing = argc > 1 && !strcmp(argv[1], "time");
	long rounds = 1, r;
	struct timespec t0, t1;

	if (argc == 5 && !strcmp(argv[1], "gen")) {
		seed = strtoull(argv[2], NULL, 10) * 0x9E3779B97F4A7C15ULL + 1;
		gen(atol(argv[3]), atoi(argv[4]));
		return 0;
	}
	if (argc < 3 || strbuf_read_file(&in, argv[2], 0) < 0)
		die("usage: diff_ref gen SEED COUNT SHAPE | run CASES | time CASES ROUNDS");
	if (timing) rounds = atol(argv[3]);
	end = in.buf + in.len;
	clock_gettime(CLOCK_MONOTONIC, &t0);
	for (r = 0; r < rounds; r++)
		for (p = in.buf; p < end; ) {
			uint32_t head[3], nr[2];
			mmfile_t a, b;
			xpparam_t xpp = { 0 };
			xdemitconf_t xecfg = { 0 };
			xdfenv_t xe;
			uint64_t sum;

			memcpy(head, p, 12);
			a.ptr = p + 12;
			a.size = head[1];
			b.ptr = a.ptr + a.size;
			b.size = head[2];
			p = b.ptr + b.size;
			xecfg.flags = XDL_EMIT_NO_HUNK_HDR;
			xecfg.ctxlen = head[0] ? 0 : 3;
			emitted = emitted_nr = 0;
			if (xdi_diff_outf(&a, &b, NULL, on_line, NULL, &xpp, &xecfg))
				die("xdiff failed");
			if (timing) continue;
			if (head[0]) trim_common_tail(&a, &b);
			if (xdl_do_diff(&a, &b, &xpp, &xe) < 0)
				die("xdl_do_diff failed");
			sum = marked(&xe.xdf1, '-', &nr[0]) + marked(&xe.xdf2, '+', &nr[1]);
			if (sum != emitted || nr[0] + nr[1] != emitted_nr)
				die("compaction changed the texts at %ld", (long)(a.ptr - in.buf));
			fwrite(nr, 4, 2, stdout);
			put_marked(&xe.xdf1, a.ptr);
			put_marked(&xe.xdf2, b.ptr);
			xdl_free_env(&xe);
		}
	clock_gettime(CLOCK_MONOTONIC, &t1);
	if (timing)
		fprintf(stderr, "%ld us per round\n",
			(long)(((t1.tv_sec - t0.tv_sec) * 1000000000L + t1.tv_nsec - t0.tv_nsec) / rounds / 1000));
	return 0;
}
