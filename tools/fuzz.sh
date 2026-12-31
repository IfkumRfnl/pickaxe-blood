#!/bin/sh
# Compares the line diff, the printed hunks, the rename detection and the reading of dates with git itself.
#   sh tools/fuzz.sh GIT_TREE WORKDIR [FIRST_SEED]      GIT_TREE: a built checkout of git v2.98.0
# OLDER="TREE..." are built trees of older versions, for what they print differently.
# REPOS="REPO..." are repositories whose file versions are printed too, besides those made up here.
# TIMES=N makes N rounds of the made up pairs, each with other seeds.
set -e
git=$1 work=$2 seed=${3:-1}
here=$(cd "$(dirname "$0")" && pwd)
ulimit -v 4000000

# reference TREE SOURCE PROGRAM: git's own code, whatever archives that version has it in.
reference() {
    set -- "$1" "$2" "$3" $(ls "$1/libgit.a" "$1/xdiff/lib.a" "$1/reftable/libreftable.a" "$1/target/release/libgitcore.a" 2>/dev/null)
    tree=$1 source=$2 program=$3
    shift 3
    cc -O2 -w -DNO_GETTEXT -I"$tree" -I"$tree/xdiff" "$here/$source" "$@" -lz -lpthread -lrt -ldl -lm -o "$work/$program"
}

# printed WHAT: the hunks of the pairs in `cases`, by every version there is.
printed() {
    for tree in "$git" $OLDER; do
        version=$(sed -n 's/^GIT_VERSION *= *\([0-9]*\)\.\([0-9]*\).*/\1 \2/p' "$tree/GIT-VERSION-FILE" | awk '{ print $1 * 1000 + $2 }')
        "$work/hunks_ref_$version" run "$work/cases" > "$work/want"
        "$work/hunks_fuzz" "$version" "$work/cases" > "$work/got"
        cmp "$work/want" "$work/got"
    done
    echo "$1: same hunks"
}

reference "$git" diff_ref.c diff_ref
for tree in "$git" $OLDER; do
    version=$(sed -n 's/^GIT_VERSION *= *\([0-9]*\)\.\([0-9]*\).*/\1 \2/p' "$tree/GIT-VERSION-FILE" | awk '{ print $1 * 1000 + $2 }')
    reference "$tree" hunks_ref.c "hunks_ref_$version"
    newest=${newest:-$work/hunks_ref_$version}
done
cd "$here/.."
blood build pickaxe_fuzz.xdiff.main -o "$work/xdiff_fuzz"
blood build pickaxe_fuzz.hunks.main -o "$work/hunks_fuzz"
blood build pickaxe_fuzz.rename.main -o "$work/rename_fuzz"
blood build pickaxe_fuzz.ages.main -o "$work/ages_fuzz"
round=0
while [ $round -lt "${TIMES:-1}" ]; do
    # Shape and number of cases per seed: see diff_ref.c.
    for run in "0 20000" "0 20000" "1 1000" "2 30" "3 100" "4 20" "5 1"; do
        set -- $run
        "$work/diff_ref" gen "$seed" "$2" "$1" > "$work/cases"
        "$work/diff_ref" run "$work/cases" > "$work/want"
        "$work/xdiff_fuzz" "$work/cases" > "$work/got"
        cmp "$work/want" "$work/got"
        echo "shape $1, seed $seed: $2 pairs, same lines"
        "$newest" gen "$seed" "$2" "$1" > "$work/cases"
        printed "shape $1, seed $seed: $2 pairs"
        seed=$((seed + 1))
    done
    round=$((round + 1))
done
for repo in $REPOS; do
    python3 -I "$here/fuzz/real_pairs.py" "$git/git" "$repo" 4000 "$seed" > "$work/cases"
    printed "$(basename "$repo"), seed $seed: 4000 pairs"
done
rm "$work/cases" "$work/want" "$work/got"
python3 -I "$here/rename_fuzz.py" "$git/git" "$work/rename_fuzz" "$work" "$seed" $((seed + 9))
python3 -I "$here/fuzz/ages.py" --work "$work" --trees "$git" $OLDER --seed "$seed" --rounds $((10 * ${TIMES:-1}))
