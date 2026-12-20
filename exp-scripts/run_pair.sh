#!/bin/bash
# Server: run the assignment's fio job on two variants at the same time, once
# per distribution. Two FEMU devices = 2 x 64GB NAND, about 130GB of host RAM:
# only with the agreement of the other users of the server.
#
# usage (inside tmux; one distribution takes about 1h15m):
#   ./run_pair.sh 2>&1 | tee run_pair.log
#   DRY=1 ./run_pair.sh            # check the builds and print the plan only
#
# sudo allows only ~/FEMU/build-femu/qemu-system-x86_64. So the first variant
# is started from build-femu, the folder is renamed once its guest is up (the
# running QEMU keeps its files), and the second variant takes its place.
# The second guest boots from its own copy of the disk image.
#
# It first waits for a running run_assign.sh to finish.
#
# env: PAIR="baseline hotcold5", DISTS="pareto:0.2 zipf:0.8 zipf:1.2", REP=1,
#      PORTS="23080 23081", IMG=$HOME/images/u20s.qcow2, IMG2=<IMG>-2.qcow2,
#      FEMU_DIR=$HOME/FEMU, RESULTS_PREFIX=$HOME/femu-results-, MIN_FREE_GB=150,
#      DRY=1; RUNTIME, NJOBS, ... go to run_one.sh.
set -uo pipefail
cd "$(dirname "$0")"

read -r V1 V2 <<< "${PAIR:-baseline hotcold5}"
read -r P1 P2 <<< "${PORTS:-23080 23081}"
DISTS=${DISTS:-"pareto:0.2 zipf:0.8 zipf:1.2"}
REP=${REP:-1}
FEMU_DIR=${FEMU_DIR:-$HOME/FEMU}
RESULTS_PREFIX=${RESULTS_PREFIX:-$HOME/femu-results-}
IMG=${IMG:-$HOME/images/u20s.qcow2}
IMG2=${IMG2:-${IMG%.qcow2}-2.qcow2}
MIN_FREE_GB=${MIN_FREE_GB:-150}
DRY=${DRY:-0}
ACTIVE=$FEMU_DIR/build-femu
SCRIPT=run-blackbox-server.sh

die() { echo "run_pair: $*" >&2; exit 1; }
say() { echo "[$(date +%T)] $*"; }
folder() { [[ $(cat "$ACTIVE/.variant" 2>/dev/null) == "$1" ]] && echo "$ACTIVE" || echo "$ACTIVE-$1"; }
results() { echo "$RESULTS_PREFIX${1/:/-}"; }
assign_running() { pgrep -u "$(id -u)" -f '^([^ ]*/)?bash [^ ]*run_assign\.sh' >/dev/null; }
own_guest() { pgrep -f "[f]ile=$HOME/" >/dev/null; }

check() {
    [[ $V1 != "$V2" && -n $V2 ]] || die "PAIR needs two different variants"
    [[ -f $ACTIVE/.variant ]] || die "no $ACTIVE/.variant; run run_assign.sh once first"
    [[ -f $IMG ]] || die "no disk image: $IMG"
    local v d
    for v in "$V1" "$V2"; do
        d=$(folder "$v")
        [[ -x $d/qemu-system-x86_64 && -f $d/$SCRIPT ]] || die "no build for $v: $d"
        for dist in $DISTS; do
            [[ -e $(results "$dist")/$v/assign/rep$REP ]] && die "$(results "$dist")/$v/assign/rep$REP exists"
        done
    done
    return 0
}

# put variant $1 into build-femu
use_build() {
    local cur; cur=$(cat "$ACTIVE/.variant")
    if [[ $cur != "$1" ]]; then
        [[ -e $ACTIVE-$cur ]] && die "cannot park $cur: $ACTIVE-$cur exists"
        mv "$ACTIVE" "$ACTIVE-$cur" && mv "$ACTIVE-$1" "$ACTIVE" || die "cannot switch to $1"
        echo "$1" > "$ACTIVE/.variant"
    fi
    # older copies of the run script ignore SSH_PORT
    grep -q '^SSH_PORT=' "$ACTIVE/$SCRIPT" || cp "$FEMU_DIR/femu-scripts/$SCRIPT" "$ACTIVE/$SCRIPT"
}

# start variant $1 on port $2 with image $3 and distribution $4; return once
# its guest is up (run_one.sh writes params.txt then). Sets PID.
start() {
    local out; out=$(results "$4")/$1/assign/rep$REP
    use_build "$1"
    SSH_PORT=$2 OSIMGF=$3 DIST=$4 LABEL=$1 RESULTS=$(results "$4") \
        WT_PREFIX="${FEMU_DIR%/*}/" ./run_one.sh "${FEMU_DIR##*/}" assign "$REP" </dev/null &
    PID=$!
    while [[ ! -s $out/params.txt ]]; do
        kill -0 "$PID" 2>/dev/null || return 1
        sleep 2
    done
}

check
for dist in $DISTS; do echo "plan: $V1 + $V2 together, $dist -> $(results "$dist")"; done
[[ $DRY == 1 ]] && { echo "DRY=1: nothing run"; exit 0; }

# ask for the sudo password once and keep it fresh for the whole session
sudo -v || exit 1
while true; do sudo -n -v; sleep 60; done >/dev/null 2>&1 &
KEEPALIVE=$!
trap 'kill $KEEPALIVE 2>/dev/null' EXIT

if assign_running; then
    say "waiting for run_assign.sh to finish"
    while assign_running; do sleep 10; done
fi
own_guest && die "one of your own guests is still running; stop it first"
check   # run_assign.sh may have moved the build folders

if [[ ! -f $IMG2 ]]; then
    say "copy the disk image to $IMG2"
    cp --sparse=always "$IMG" "$IMG2.tmp" && mv "$IMG2.tmp" "$IMG2" || die "cannot copy $IMG"
fi

for dist in $DISTS; do
    free=$(awk '/^MemAvailable/ {print int($2 / 1048576)}' /proc/meminfo)
    (( free >= MIN_FREE_GB )) || die "only ${free}GB of RAM available, need $MIN_FREE_GB"
    say "=== $dist: $V1 + $V2 (${free}GB of RAM available) ==="
    pids=()
    start "$V1" "$P1" "$IMG" "$dist" || echo "FAILED to start: $V1 $dist"
    pids+=("$PID")
    start "$V2" "$P2" "$IMG2" "$dist" || echo "FAILED to start: $V2 $dist"
    pids+=("$PID")
    for p in "${pids[@]}"; do wait "$p" || echo "FAILED: a run of $dist"; done
    own_guest && die "a guest is still running after $dist"
    python3 parse.py "$(results "$dist")"
done
say "all done"
