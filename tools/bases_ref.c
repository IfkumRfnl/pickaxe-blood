/*
 * The reference for the commits that a command line names: git's own code, linked from a built tree of any version from
 * 2.46 on. It says from which commits `git log` starts and which ones it has read by then, as that shows where dates run backwards.
 *
 *   cc -O2 -w -DNO_GETTEXT -I$GIT bases_ref.c $GIT/libgit.a ... -lz -lpthread   (see fuzz/bases.py)
 *
 *   cd REPOSITORY; bases_ref < pairs      a line for each pair of ids: the bases, a colon, and all commits that are read, sorted
 *   cd REPOSITORY; bases_ref log < lines  a line for each line of arguments with tabs between them: `name id` for each commit to start
 *                                         from, `id flags` for each of these once, sorted, and all commits that are read, sorted
 */
#define USE_THE_REPOSITORY_VARIABLE
#include "git-compat-util.h"
#include "config.h"
#include "commit.h"
#include "commit-reach.h"
#include "environment.h"
#include "gettext.h"
#include "hex.h"
#include "object.h"
#include "revision.h"
#include "tag.h"
#include "repository.h"
#include "setup.h"
#include "strbuf.h"
#if __has_include("common-init.h")
#include "common-init.h"
#endif

/* Older trees keep it beside git's own main. */
__attribute__((weak)) int common_exit(const char *file UNUSED, int line UNUSED, int code) { return code & 0xff; }

static int by_name(const void *a, const void *b) { return strcmp(*(const char **)a, *(const char **)b); }

/* All commits that have been read. */
static void print_read(void)
{
	struct parsed_object_pool *pool = the_repository->parsed_objects;
	char **names = xcalloc(pool->obj_hash_size, sizeof(*names));
	int n = 0;
	for (int i = 0; i < pool->obj_hash_size; i++) {
		struct object *o = pool->obj_hash[i];
		if (o && o->parsed && o->type == OBJ_COMMIT)
			names[n++] = xstrdup(oid_to_hex(&o->oid));
	}
	qsort(names, n, sizeof(*names), by_name);
	for (int i = 0; i < n; i++)
		printf(" %s", names[i]);
	printf("\n");
	fflush(stdout);
}

/* `git log` up to where its walk begins. */
static void begin(char *line)
{
	const char *argv[100] = { "log" };
	int argc = 1;
	struct rev_info revs;
	struct setup_revision_opt opt = { .def = "HEAD", .revarg_opt = REVARG_COMMITTISH };
	struct object **at;
	char **names;

	line[strcspn(line, "\n")] = 0;
	for (char *p = line, *end; *p && argc < 99; p = end) {
		argv[argc++] = p;
		end = p + strcspn(p, "\t");
		if (*end)
			*end++ = 0;
	}
	repo_init_revisions(the_repository, &revs, NULL);
	argc = setup_revisions(argc, argv, &revs, &opt);
	if (argc > 1)
		exit(5);
	at = xcalloc(revs.pending.nr + 1, sizeof(*at));
	names = xcalloc(revs.pending.nr + 1, sizeof(*names));
	/* What handle_commit() does first. */
	for (int i = 0; i < revs.pending.nr; i++) {
		unsigned flags = revs.pending.objects[i].item->flags;
		at[i] = deref_tag(the_repository, parse_object(the_repository, &revs.pending.objects[i].item->oid), NULL, 0);
		at[i]->flags |= flags;
		if (at[i]->type == OBJ_COMMIT && repo_parse_commit(the_repository, (struct commit *)at[i]))
			exit(6);
	}
	for (int i = 0; i < revs.pending.nr; i++) {
		if (at[i]->type == OBJ_COMMIT)
			printf("%s %s ", revs.pending.objects[i].name, oid_to_hex(&at[i]->oid));
		names[i] = at[i]->type != OBJ_COMMIT ? xstrdup("") : xstrfmt("%s %s%s%s ", oid_to_hex(&at[i]->oid), at[i]->flags & UNINTERESTING ? "u" : "",
			at[i]->flags & BOTTOM ? "b" : "", at[i]->flags & SYMMETRIC_LEFT ? "l" : "");
	}
	printf(":");
	qsort(names, revs.pending.nr, sizeof(*names), by_name);
	for (int i = 0; i < revs.pending.nr; i++)
		if (*names[i] && (!i || strcmp(names[i], names[i - 1])))
			printf(" %s", names[i]);
	printf(":");
	print_read();
}

static void answer(const char *a, const char *b)
{
	struct object_id x, y;
	struct commit_list *bases = NULL;

	if (get_oid_hex(a, &x) || get_oid_hex(b, &y))
		exit(3);
	parse_object(the_repository, &x);
	parse_object(the_repository, &y);
	if (repo_get_merge_bases(the_repository, lookup_commit_reference(the_repository, &x), lookup_commit_reference(the_repository, &y), &bases) < 0)
		exit(4);
	for (; bases; bases = bases->next)
		printf("%s ", oid_to_hex(&bases->item->object.oid));
	printf(":");
	print_read();
}

int main(int argc, const char **argv)
{
	static char line[100000];
#if __has_include("common-init.h")
	init_git(argv);
	setup_git_directory(the_repository);
#else
	git_setup_gettext();
	initialize_repository(the_repository);
	setup_git_directory();
#endif
	repo_config(the_repository, git_default_config, NULL);
	/* What is read stays read, so each pair has a process of its own. */
	while (fgets(line, sizeof(line), stdin)) {
		int status;
		pid_t pid;
		fflush(stdout);
		pid = fork();
		if (!pid) {
			if (argc > 1)
				begin(line);
			else {
				line[40] = line[81] = 0;
				answer(line, line + 41);
			}
			_exit(0);
		}
		waitpid(pid, &status, 0);
		if (status)
			printf("failed\n");
	}
	return 0;
}
