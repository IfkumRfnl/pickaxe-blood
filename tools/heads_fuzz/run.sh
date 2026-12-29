#!/bin/sh
# Compares src/heads.blood with git's own code (driver.c), in the C locale and in C.UTF-8, and with the
# regular expressions that come with git for Windows.
#   sh tools/heads_fuzz/run.sh GIT_TREE VERSION WORKDIR [FIRST_SEED] [ROUNDS] [TEXT...]
# GIT_TREE is a built checkout of git 2.46 or later, VERSION its number (2098 for 2.98). Every line of
# each TEXT is asked under every driver; each round is 2,000 rules with lines made for them.
set -e
from=$(pwd) git=$(cd "$1" && pwd) version=$2 work=$(cd "$3" && pwd) seed=${4:-1} rounds=${5:-10}
shift; shift; shift
[ $# -gt 0 ] && shift
[ $# -gt 0 ] && shift
here=$(cd "$(dirname "$0")" && pwd)
ulimit -v 16000000
libraries=
for l in xdiff/lib.a reftable/libreftable.a libgit.a target/release/libgitcore.a; do [ -f "$git/$l" ] && libraries="$libraries $git/$l"; done
build() {
    out=$1; shift
    cc -O2 -w -DNO_GETTEXT -DUSE_THE_REPOSITORY_VARIABLE "$@" -I"$git" -I"$git/xdiff" "$here/driver.c" $objects "$git/libgit.a" $libraries -lz -lpthread -lrt -ldl -lm -o "$out"
}
objects=
build "$work/driver"
cc -O2 -w -DGAWK -DNO_MBSUPPORT -I"$git/compat/regex" -c "$git/compat/regex/regex.c" -o "$work/regex.o"
objects="$work/regex.o"
build "$work/driver-own" -I"$git/compat/regex"
cd "$here/../.."
blood build heads_fuzz.main -o "$work/heads_fuzz"
cd "$work"

# one MODE EXPECTED [must]: our answers for a locale, and git's
one() {
    ./heads_fuzz "$1" "$version" < cases > actual
    ./driver cmp cases "$2" actual $3 > said || { echo "$name, $1 against $2:"; cat said; exit 1; }
    echo "$name, $1: $(tail -n 1 said)"
}
compare() {
    ./driver run C < cases > in-c
    ./driver run C.UTF-8 < cases > in-utf8
    ./driver-own run C < cases > own
    one bytes in-c $1
    one utf8 in-utf8
    one either in-c
    one either in-utf8
    one windows own
    one mac in-c
    one unknown in-c
    one unknown in-utf8
}
for text in "$@"; do
    name=$(basename "$text")
    case $text in /*) ;; *) text=$from/$text ;; esac
    ./driver lines < "$text" > cases
    compare must
done
while [ "$rounds" -gt 0 ]; do
    name="seed $seed"
    ./driver gen "$seed" 2000 > cases
    compare
    seed=$((seed + 1)) rounds=$((rounds - 1))
done
rm -f cases in-c in-utf8 own actual said
