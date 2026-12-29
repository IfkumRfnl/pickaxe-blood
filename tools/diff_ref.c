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

#include "pairs.h"

/* Without context, `git log -G` drops the common tail first. */
static void put_options(void)
{
	uint32_t trim = !rnd(4);
	fwrite(&trim, 4, 1, stdout);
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
