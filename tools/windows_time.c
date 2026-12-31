/*
 * Local time as the C library of Windows has it, to be compiled into ages_ref.c: one offset for winter and one for summer, and the days
 * of the change that Windows gives for the current year, applied to every year. Written from memory of what that library does, so it
 * shows that we agree with the model, not that the model is right. It takes
 * this year's days from the C library here.
 *
 *   cc -O2 -c windows_time.c -o windows_time.o       then ages.py --libc windows_time.o --how clock --zone Europe/Berlin
 */
#define _GNU_SOURCE
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>
#include <dlfcn.h>

static struct change { int month, week, weekday, ms; } start, end;
static long usual, bias;	/* seconds west; what summer adds to that */
static int summers, known_year = -1;

static struct tm *real_localtime_r(const time_t *t, struct tm *tm)
{
	static struct tm *(*f)(const time_t *, struct tm *);
	if (!f)
		f = dlsym(RTLD_NEXT, "localtime_r");
	return f(t, tm);
}

static void note(struct change *c, time_t t, long before)
{
	struct tm tm;
	time_t shown = t + before;
	int length = 31;
	gmtime_r(&shown, &tm);
	if (tm.tm_mon == 3 || tm.tm_mon == 5 || tm.tm_mon == 8 || tm.tm_mon == 10) length = 30;
	if (tm.tm_mon == 1) length = 28;
	c->month = tm.tm_mon;
	c->weekday = tm.tm_wday;
	c->week = tm.tm_mday + 7 > length ? 5 : (tm.tm_mday + 6) / 7;
	c->ms = (tm.tm_hour * 3600 + tm.tm_min * 60 + tm.tm_sec) * 1000;
}

/* GetTimeZoneInformation */
static void learn(void)
{
	struct timeval tv;
	struct tm a, b;
	time_t t;
	gettimeofday(&tv, NULL);
	real_localtime_r(&tv.tv_sec, &a);
	if (a.tm_year == known_year)
		return;
	known_year = a.tm_year;
	summers = 0;
	memset(&b, 0, sizeof(b));
	b.tm_year = known_year;
	b.tm_mday = 1;
	t = timegm(&b);
	real_localtime_r(&t, &a);
	usual = -a.tm_gmtoff;
	bias = 0;
	for (int day = 0; day < 366; day++, t += 86400, a = b) {
		time_t low = t, next = t + 86400;
		real_localtime_r(&next, &b);
		if (a.tm_gmtoff == b.tm_gmtoff)
			continue;
		while (next - low > 1) {
			time_t mid = (low + next) / 2;
			struct tm c;
			real_localtime_r(&mid, &c);
			if (c.tm_gmtoff == a.tm_gmtoff) low = mid; else next = mid;
		}
		if (b.tm_gmtoff > a.tm_gmtoff) {
			note(&start, next, a.tm_gmtoff);
			usual = -a.tm_gmtoff;
			bias = a.tm_gmtoff - b.tm_gmtoff;
		} else {
			note(&end, next, a.tm_gmtoff);
		}
		summers = 1;
	}
}

/* The day of the year on which it comes, from 0. */
static int day_of(const struct change *c, int year)
{
	struct tm tm = { .tm_year = year, .tm_mon = c->month, .tm_mday = 1 }, next = { .tm_year = year, .tm_mon = c->month + 1, .tm_mday = 1 };
	time_t first = timegm(&tm), after = timegm(&next);
	int length = (after - first) / 86400, day;
	gmtime_r(&first, &tm);
	day = (c->weekday - tm.tm_wday + 7) % 7 + (c->week - 1) * 7;
	while (day >= length)
		day -= 7;
	return tm.tm_yday + day;
}

static int is_summer(const struct tm *tm)
{
	int from, to;
	long ms, last;
	if (!summers)
		return 0;
	from = day_of(&start, tm->tm_year);
	to = day_of(&end, tm->tm_year);
	last = end.ms + bias * 1000;
	if (last < 0) {
		last += 86400000;
		to--;
	}
	if (from < to) {
		if (tm->tm_yday < from || tm->tm_yday > to) return 0;
		if (tm->tm_yday > from && tm->tm_yday < to) return 1;
	} else {
		if (tm->tm_yday < to || tm->tm_yday > from) return 1;
		if (tm->tm_yday > to && tm->tm_yday < from) return 0;
	}
	ms = 1000L * (tm->tm_sec + 60 * tm->tm_min + 3600 * tm->tm_hour);
	return tm->tm_yday == from ? ms >= start.ms : ms < last;
}

struct tm *other_localtime_r(const time_t *t, struct tm *tm)
{
	time_t shown;
	learn();
	shown = *t - usual;
	gmtime_r(&shown, tm);
	if (is_summer(tm)) {
		shown -= bias;
		gmtime_r(&shown, tm);
		tm->tm_isdst = 1;
	}
	return tm;
}

time_t other_mktime(struct tm *tm)
{
	struct tm wall = *tm, found;
	time_t t;
	learn();
	t = timegm(&wall) + usual;
	other_localtime_r(&t, &found);
	if (tm->tm_isdst > 0 || (tm->tm_isdst < 0 && found.tm_isdst > 0)) {
		t += bias;
		other_localtime_r(&t, &found);
	}
	*tm = found;
	return t;
}
