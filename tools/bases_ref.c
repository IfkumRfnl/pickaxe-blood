/*
 * The reference for `A...B`: git's own merge bases, linked from a built tree of any version from 2.46 on, and
 * which commits it has read to find them.
 *
 *   cc -O2 -w -DNO_GETTEXT -I$GIT bases_ref.c $GIT/libgit.a ... -lz -lpthread   (see fuzz/bases.py)
 *
 *   cd REPOSITORY; bases_ref < pairs      a line for each pair of ids: the bases, a colon, and all commits that are read, sorted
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
#include "repository.h"
#include "setup.h"
#include "strbuf.h"
#if __has_include("common-init.h")
#include "common-init.h"
#endif

/* Older trees keep it beside git's own main. */
__attribute__((weak)) int common_exit(const char *file UNUSED, int line UNUSED, int code) { return code & 0xff; }

static int by_name(const void *a, const void *b) { return strcmp(*(const char **)a, *(const char **)b); }

static void answer(const char *a, const char *b)
{
	struct object_id x, y;
	struct commit_list *bases = NULL;
	struct parsed_object_pool *pool = the_repository->parsed_objects;
	char **names;
	int n = 0;

	if (get_oid_hex(a, &x) || get_oid_hex(b, &y))
		exit(3);
	parse_object(the_repository, &x);
	parse_object(the_repository, &y);
	if (repo_get_merge_bases(the_repository, lookup_commit_reference(the_repository, &x), lookup_commit_reference(the_repository, &y), &bases) < 0)
		exit(4);
	for (; bases; bases = bases->next)
		printf("%s ", oid_to_hex(&bases->item->object.oid));
	printf(":");
	names = xcalloc(pool->obj_hash_size, sizeof(*names));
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

int main(int argc, const char **argv)
{
	char line[200];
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
		line[40] = line[81] = 0;
		fflush(stdout);
		pid = fork();
		if (!pid) {
			answer(line, line + 41);
			_exit(0);
		}
		waitpid(pid, &status, 0);
		if (status)
			printf("failed %d\n", status);
	}
	return 0;
}
