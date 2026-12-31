/*
 * The reference for the printed hunks: git's own diff.c, built into this program, and the xdiff of a built tree of
 * any version from 2.46 on.
 *
 *   cc -O2 -I$GIT -I$GIT/xdiff hunks_ref.c $GIT/libgit.a ... -lz -lpthread   (see fuzz.sh)
 *
 *   hunks_ref gen SEED COUNT SHAPE > cases    shapes as in diff_ref.c
 *   hunks_ref run CASES > expected            for each pair the counts of --numstat and the length of the hunks, then
 *                                             the hunks
 *   hunks_ref time CASES ROUNDS               xdi_diff_outf with git's fn_out_consume, printing to /dev/null
 *
 * A case: algorithm (0 Myers, 1 minimal, 2 patience, 3 histogram), context, context between hunks, flags, the two lengths,
 * and the two files. Flags: 1 indent heuristic, 2 suppress blank empty, 4 --ignore-cr-at-eol, 8 --ignore-space-at-eol, 16 -b,
 * 32 -w, 64 --ignore-blank-lines, 128 -W, and from 256 on which of the `patterns` stand behind -I, one more than its number.
 */
#include "diff.c"
#include <time.h>

#include "pairs.h"

/* The same as in hunks_fuzz.blood. */
static const char *const patterns[] = { "^[[:space:]]*$", "a", "}", "^    line", "[02468]$", "^$", "x|\\r" };

static int slow; /* files so large that --minimal would take git minutes */

static void put_options(void)
{
	static const uint32_t contexts[] = { 0, 1, 2, 3, 3, 3, 10, 1000000 };
	uint32_t o[4];
	o[0] = rnd(3) ? rnd(4) : 0;
	if (slow && o[0] == 1) o[0] = 0;
	o[1] = contexts[rnd(8)];
	o[2] = rnd(3) ? 0 : rnd(21);
	o[3] = !!rnd(4) | (!rnd(5) << 1);
	if (!rnd(3)) o[3] |= 4 << rnd(4);
	if (!rnd(12)) o[3] |= 4 << rnd(4);
	if (!rnd(5)) o[3] |= 64;
	if (!rnd(4)) o[3] |= 128;
	if (!rnd(6)) o[3] |= 256 * (1 + rnd(ARRAY_SIZE(patterns)));
	fwrite(o, 4, 4, stdout);
}

/* Older trees keep it beside git's own main. */
__attribute__((weak)) int common_exit(const char *file UNUSED, int line UNUSED, int code)
{
	return code & 0xff;
}

static struct userdiff_driver plain = { .name = "plain", .binary = 0 };

static struct diff_filespec *spec(const char *name, char *p, size_t n)
{
	static struct object_id none;
	struct diff_filespec *s = alloc_filespec(name);
	fill_filespec(s, &none, 0, 0100644);
	s->data = p;
	s->size = n;
	s->should_munmap = 0;
	s->should_free = 0;
	s->is_stdin = 1;
	s->driver = &plain;
	return s;
}

static long algorithms[] = { 0, XDF_NEED_MINIMAL, XDF_PATIENCE_DIFF, XDF_HISTOGRAM_DIFF };

/* What diff_flush prints for the pair in this format. */
static void flush(uint32_t *o, char *a, char *b, int format, char **text, size_t *size)
{
	struct diff_options opt;
	repo_diff_setup(the_repository, &opt);
	opt.xdl_opts = algorithms[o[0]] | (o[3] & 1 ? XDF_INDENT_HEURISTIC : 0);
	opt.context = o[1];
	opt.interhunkcontext = o[2];
	if (o[3] & 4) opt.xdl_opts |= XDF_IGNORE_CR_AT_EOL;
	if (o[3] & 8) opt.xdl_opts |= XDF_IGNORE_WHITESPACE_AT_EOL;
	if (o[3] & 16) opt.xdl_opts |= XDF_IGNORE_WHITESPACE_CHANGE;
	if (o[3] & 32) opt.xdl_opts |= XDF_IGNORE_WHITESPACE;
	if (o[3] & 64) opt.xdl_opts |= XDF_IGNORE_BLANK_LINES;
	opt.flags.funccontext = !!(o[3] & 128);
	if (o[3] >> 8) {
		static regex_t made[ARRAY_SIZE(patterns)];
		static int is_made[ARRAY_SIZE(patterns)];
		int k = (o[3] >> 8) - 1;
		if (!is_made[k]++ && regcomp(&made[k], patterns[k], REG_EXTENDED | REG_NEWLINE))
			die("a pattern is wrong");
		ALLOC_ARRAY(opt.ignore_regex, 1);
		opt.ignore_regex[0] = xmalloc(sizeof(regex_t));
		*opt.ignore_regex[0] = made[k];
		opt.ignore_regex_nr = opt.ignore_regex_alloc = 1;
		opt.no_free = 1;
	}
	opt.output_format = format;
	opt.use_color = 0;
	opt.flags.text = 1;
	diff_setup_done(&opt);
	diff_suppress_blank_empty = !!(o[3] & 2);
	opt.file = open_memstream(text, size);
	diff_queue(&diff_queued_diff, spec("a", a, o[4]), spec("b", b, o[5]));
	diffcore_std(&opt);
	diff_flush(&opt);
	fclose(opt.file);
}

static void run(uint32_t *o, char *a, char *b)
{
	char *text, *hunks;
	size_t size;
	uint32_t head[3] = { 0 };

	flush(o, a, b, DIFF_FORMAT_NUMSTAT, &text, &size);
	if (size && sscanf(text, "%u\t%u", &head[1], &head[0]) != 2)
		die("no counts: %s", text);
	free(text);
	flush(o, a, b, DIFF_FORMAT_PATCH, &text, &size);
	hunks = memmem(text, size, "\n@@ -", 5);
	if (hunks) head[2] = size - (++hunks - text);
	fwrite(head, 4, 3, stdout);
	if (hunks) fwrite(hunks, 1, head[2], stdout);
	free(text);
}

int main(int argc, char **argv)
{
	struct strbuf in = STRBUF_INIT;
	char *p, *end;
	long rounds, r, bytes = 0;
	struct timespec t0, t1;
	int timing = argc == 4 && !strcmp(argv[1], "time");

	if (argc == 5 && !strcmp(argv[1], "gen")) {
		seed = strtoull(argv[2], NULL, 10) * 0x9E3779B97F4A7C15ULL + 1;
		styles = PRINTED;
		slow = atoi(argv[4]) == 5;
		gen(atol(argv[3]), atoi(argv[4]));
		return 0;
	}
	if ((argc != 3 && !timing) || strbuf_read_file(&in, argv[2], 0) < 0)
		die("usage: hunks_ref gen SEED COUNT SHAPE | run CASES | time CASES ROUNDS");
	initialize_repository(the_repository);
	repo_set_hash_algo(the_repository, GIT_HASH_SHA1);
	rounds = timing ? atol(argv[3]) : 1;
	end = in.buf + in.len;
	clock_gettime(CLOCK_MONOTONIC, &t0);
	for (r = 0; r < rounds; r++)
		for (p = in.buf; p < end; ) {
			uint32_t o[6];
			char *a, *b;

			memcpy(o, p, sizeof o);
			a = p + sizeof o;
			b = a + o[4];
			p = b + o[5];
			if (!timing)
				run(o, a, b);
			else {
				mmfile_t one = { .ptr = a, .size = o[4] }, two = { .ptr = b, .size = o[5] };
				static struct diff_options opt;
				struct emit_callback data = { 0 };
				xpparam_t xpp = { 0 };
				xdemitconf_t conf = { 0 };

				if (!opt.file) {
					repo_diff_setup(the_repository, &opt);
					opt.use_color = 0;
					opt.file = fopen("/dev/null", "w");
				}
				data.opt = &opt;
				data.color_diff = 0;
				xpp.flags = algorithms[o[0]] | (o[3] & 1 ? XDF_INDENT_HEURISTIC : 0);
				conf.ctxlen = o[1];
				conf.interhunkctxlen = o[2];
				conf.flags = XDL_EMIT_FUNCNAMES;
				diff_suppress_blank_empty = !!(o[3] & 2);
				{
					const char *label[2] = { NULL, NULL };
					data.label_path = label;
					if (xdi_diff_outf(&one, &two, NULL, fn_out_consume, &data, &xpp, &conf))
						die("xdiff failed");
				}
				bytes += o[4] + o[5];
			}
		}
	clock_gettime(CLOCK_MONOTONIC, &t1);
	if (timing) {
		double s = t1.tv_sec - t0.tv_sec + (t1.tv_nsec - t0.tv_nsec) / 1e9;
		fprintf(stderr, "%.0f us per round, %.0f MB/s\n", s / rounds * 1e6, bytes / s / 1e6);
	}
	return 0;
}
