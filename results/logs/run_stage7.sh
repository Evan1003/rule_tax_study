#!/usr/bin/env bash
# Stage 7 runs (docs/followup_design.md, stage 7). FROZEN: never edit while chains run (bash reads scripts lazily).
cd "$(dirname "$0")/../.."
export PYTHONIOENCODING=utf-8
QWEN=${QWEN:-http://HOST:1234/v1}   # LM Studio server on the local network (address removed for publication)
chainW() {  # R1: word priming + dose points
  L=results/logs/stage7_R1.log; echo "start $(date -Iseconds)" > $L
  python src/run_trials.py --regime R1 --blocks LW,LD2 --workers 6 >> $L 2>&1
  echo "[score] $(date -Iseconds)" >> $L; python src/score.py --regimes R1 --workers 2 >> $L 2>&1
  echo "W DONE $(date -Iseconds)" >> $L
}
chainQ() {  # R3: second round on Qwen's own outputs
  L=results/logs/stage7_R3.log; echo "start $(date -Iseconds)" > $L
  python src/run_trials.py --regime R3 --blocks RQ --base-url $QWEN >> $L 2>&1
  echo "[score] $(date -Iseconds)" >> $L; python src/score.py --regimes R3 --workers 2 >> $L 2>&1
  echo "Q DONE $(date -Iseconds)" >> $L
}
case "$1" in
  W) chainW ;; Q) chainQ ;;
esac
