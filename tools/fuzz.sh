#!/bin/sh
# Compares the line diff and the rename detection with git itself.
#   sh tools/fuzz.sh GIT_TREE WORKDIR [FIRST_SEED]      GIT_TREE: a built checkout of git v2.98.0
set -e
git=$1 work=$2 seed=${3:-1}
here=$(cd "$(dirname "$0")" && pwd)
ulimit -v 4000000
cc -O2 -I"$git" -I"$git/xdiff" "$here/diff_ref.c" "$git/libgit.a" -lz -lpthread -lrt -o "$work/diff_ref"
cd "$here/.."
blood build pickaxe_fuzz.xdiff.main -o "$work/xdiff_fuzz"
blood build pickaxe_fuzz.rename.main -o "$work/rename_fuzz"
# Shape and number of cases per seed: see diff_ref.c.
for run in "0 20000" "0 20000" "1 1000" "2 30" "3 100" "4 20" "5 1"; do
    set -- $run
    "$work/diff_ref" gen "$seed" "$2" "$1" > "$work/cases"
    "$work/diff_ref" run "$work/cases" > "$work/want"
    "$work/xdiff_fuzz" "$work/cases" > "$work/got"
    cmp "$work/want" "$work/got"
    echo "shape $1, seed $seed: $2 pairs, same lines"
    seed=$((seed + 1))
done
rm "$work/cases" "$work/want" "$work/got"
python3 -I "$here/rename_fuzz.py" "$git/git" "$work/rename_fuzz" "$work" "$seed" $((seed + 9))
