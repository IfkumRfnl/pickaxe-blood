/*
 * The reference for `--since` and its like: git's own date.c, linked from a built tree of any version.
 *
 *   ages_ref CASES > expected
 *
 * A case is `NOW TEXT`, up to a zero byte: what git makes of TEXT when it is NOW. The zone comes from TZ, as always. fuzz/ages.py
 * builds and runs this.
 *
 * With -DLIBC="..." the local time of another system's C library is compiled in: the file given has `other_mktime` and
 * `other_localtime_r`.
 */
#include "git-compat-util.h"
#include "date.h"
#include "strbuf.h"

static time_t now;

/* These come before the ones in libc. git's `time` is a macro around the second. */
#undef time
time_t time(time_t *t)
{
	if (t)
		*t = now;
	return now;
}

int gettimeofday(struct timeval *restrict tv, void *restrict zone UNUSED)
{
	tv->tv_sec = now;
	tv->tv_usec = 0;
	return 0;
}

#ifdef LIBC
time_t other_mktime(struct tm *tm);
struct tm *other_localtime_r(const time_t *t, struct tm *tm);
time_t mktime(struct tm *tm) { return other_mktime(tm); }
struct tm *localtime_r(const time_t *t, struct tm *tm) { return other_localtime_r(t, tm); }
#endif

int cmd_main(int argc, const char **argv)
{
	struct strbuf cases = STRBUF_INIT;
	char *p;

	if (argc != 2 || strbuf_read_file(&cases, argv[1], 0) < 0)
		die("usage: ages_ref CASES");
	for (p = cases.buf; p < cases.buf + cases.len; p += strlen(p) + 1) {
		char *text;
		now = strtoll(p, &text, 10);
		printf("%"PRItime"\n", approxidate(text + 1));
	}
	return 0;
}
