#!/bin/bash
# Server: build hotcold2 once per hot threshold N, for run_assign.sh.
#
# HOT_THRES is a compile-time constant in ftl.c, so each N gets its own build
# folder $FEMU_DIR/build-femu-hotcold2-N<N>, configured from the hotcold2
# source with the constant set to N. The source is restored afterwards. Do not
# run make in those folders later: they would pick up whatever N the source
# has by then.
#
# usage:
#   ./build_nsweep.sh                 # N = 4 8 16
#   NS="4 8" ./build_nsweep.sh
#   then: VARIANTS="hotcold2-N4 hotcold2-N8 hotcold2-N16" ./run_assign.sh
#
# env: NS="4 8 16", SRC=$HOME/femu-hotcold2, FEMU_DIR=$HOME/FEMU
set -uo pipefail

NS=${NS:-"4 8 16"}
SRC=${SRC:-$HOME/femu-hotcold2}
FEMU_DIR=${FEMU_DIR:-$HOME/FEMU}
FTL=$SRC/hw/femu/bbssd/ftl.c

die() { echo "build_nsweep: $*" >&2; exit 1; }

# --- checks before anything is built ---------------------------------------
[[ -f $FTL ]] || die "no $FTL"
grep -q '^#define HOT_THRES ' "$FTL" || die "$FTL has no '#define HOT_THRES' line"
[[ -z $(git -C "$SRC" status --porcelain -- hw) ]] \
    || die "$SRC has local changes under hw/; commit or stash them first"
[[ -f $SRC/femu-scripts/run-blackbox-server.sh ]] \
    || die "no $SRC/femu-scripts/run-blackbox-server.sh"
for n in $NS; do
    # the per-LPN counter is a saturating uint8_t
    [[ $n =~ ^[0-9]+$ ]] && (( n >= 1 && n <= 255 )) || die "bad N: $n (1..255)"
    [[ -e $FEMU_DIR/build-femu-hotcold2-N$n ]] \
        && die "$FEMU_DIR/build-femu-hotcold2-N$n exists; remove it first"
done
echo "source: $SRC ($(git -C "$SRC" log --oneline -1))"

# put the constant back however the loop ends
trap 'git -C "$SRC" checkout -q -- hw/femu/bbssd/ftl.c' EXIT

# --- one build per N -------------------------------------------------------
for n in $NS; do
    dir=$FEMU_DIR/build-femu-hotcold2-N$n
    sed -i "s/^#define HOT_THRES .*/#define HOT_THRES $n/" "$FTL"
    grep -q "^#define HOT_THRES $n\$" "$FTL" || die "could not set HOT_THRES to $n"
    echo "[$(date +%T)] N=$n -> $dir"
    mkdir -p "$dir" && cd "$dir" || die "cannot enter $dir"
    "$SRC/configure" --enable-kvm --target-list=x86_64-softmmu --enable-slirp \
        > configure.log 2>&1 || die "configure failed for N=$n; see $dir/configure.log"
    make -j"$(nproc)" > make.log 2>&1 || die "make failed for N=$n; see $dir/make.log"
    cp "$SRC/femu-scripts/run-blackbox-server.sh" . || die "cannot copy the run script"
    # the binary does not say which N it has; this file does
    echo "$n" > hot_thres.txt
done

echo
echo "built: $(for n in $NS; do printf 'hotcold2-N%s ' "$n"; done)"
echo "next:  VARIANTS=\"$(for n in $NS; do printf 'hotcold2-N%s ' "$n"; done | sed 's/ $//')\" DRY=1 ./run_assign.sh"
