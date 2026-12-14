#!/usr/bin/env bash
# Stage 4 runs (docs/followup_design.md section 4). Four independent chains; logs in results/logs/stage4_*.log
cd "$(dirname "$0")/../.."
export PYTHONIOENCODING=utf-8
QWEN=${QWEN:-http://HOST:1234/v1}   # LM Studio server on the local network (address removed for publication)

chainA() {  # GPT-5-mini minimal: intervention, dose, generalization
  L=results/logs/stage4_R1.log; echo "start $(date -Iseconds)" > $L
  python src/run_trials.py --regime R1 --blocks LH,LD,LG --workers 6 >> $L 2>&1
  echo "[score] $(date -Iseconds)" >> $L; python src/score.py --regimes R1 --workers 2 >> $L 2>&1
  echo "A DONE $(date -Iseconds)" >> $L
}
chainB() {  # Claude Sonnet: stage-3 replication
  L=results/logs/stage4_R5.log; echo "start $(date -Iseconds)" > $L
  python src/run_trials.py --regime R5 --blocks L --workers 2 >> $L 2>&1
  echo "[score] $(date -Iseconds)" >> $L; python src/score.py --regimes R5 --workers 2 >> $L 2>&1
  echo "B DONE $(date -Iseconds)" >> $L
}
chainC() {  # Qwen non-thinking: stage-3 replication, after the R4 chain releases the server
  L=results/logs/stage4_R3.log; echo "waiting for R4 chain $(date -Iseconds)" > $L
  until grep -q "CHAIN DONE" results/logs/chain.log; do sleep 300; done
  echo "start $(date -Iseconds)" >> $L
  python src/run_trials.py --regime R3 --blocks L --base-url $QWEN >> $L 2>&1
  echo "[score] $(date -Iseconds)" >> $L; python src/score.py --regimes R3 --workers 2 >> $L 2>&1
  echo "C DONE $(date -Iseconds)" >> $L
}
chainD() {  # replication over time: not before 2026-12-08 09:00 (+08:00)
  L=results/logs/stage4_LR.log; echo "waiting until 2026-12-08T09:00 $(date -Iseconds)" > $L
  until [ "$(date +%Y%m%d%H)" -ge 2026120809 ]; do sleep 600; done
  until grep -q "A DONE" results/logs/stage4_R1.log; do sleep 300; done
  until grep -q "F DONE" results/logs/stage5_R1.log 2>/dev/null; do sleep 300; done  # one R1 scorer at a time
  until grep -q "G DONE" results/logs/stage6_R1.log 2>/dev/null; do sleep 300; done
  echo "start $(date -Iseconds)" >> $L
  python src/run_trials.py --regime R1 --blocks LR --workers 6 >> $L 2>&1
  echo "[score] $(date -Iseconds)" >> $L; python src/score.py --regimes R1 --workers 2 >> $L 2>&1
  echo "D DONE $(date -Iseconds)" >> $L
}
chainF() {  # stage 5 (mechanisms and remedies), R1, after chain A has finished scoring
  L=results/logs/stage5_R1.log; echo "waiting for chain A $(date -Iseconds)" > $L
  until grep -q "A DONE" results/logs/stage4_R1.log; do sleep 120; done
  echo "start $(date -Iseconds)" >> $L
  python src/run_trials.py --regime R1 --blocks LF,LS,LX,RV --workers 6 >> $L 2>&1
  echo "[score] $(date -Iseconds)" >> $L; python src/score.py --regimes R1 --workers 2 >> $L 2>&1
  echo "F DONE $(date -Iseconds)" >> $L
}
chainG() {  # stage 6.1 + 6.2, R1, after chain F
  L=results/logs/stage6_R1.log; echo "waiting for chain F $(date -Iseconds)" > $L
  until grep -q "F DONE" results/logs/stage5_R1.log 2>/dev/null; do sleep 120; done
  echo "start $(date -Iseconds)" >> $L
  python src/run_trials.py --regime R1 --blocks LF2,LE --workers 6 >> $L 2>&1
  echo "[score] $(date -Iseconds)" >> $L; python src/score.py --regimes R1 --workers 2 >> $L 2>&1
  echo "G DONE $(date -Iseconds)" >> $L
}
chainN() {  # stage 6.3, GPT-5-nano minimal (R6): blocks A, D, L
  L=results/logs/stage6_R6.log; echo "start $(date -Iseconds)" > $L
  python src/run_trials.py --regime R6 --blocks A,D,L --workers 4 >> $L 2>&1
  echo "[score] $(date -Iseconds)" >> $L; python src/score.py --regimes R6 --workers 2 >> $L 2>&1
  echo "N DONE $(date -Iseconds)" >> $L
}
case "${1:-all}" in
  A) chainA ;; B) chainB ;; C) chainC ;; D) chainD ;; F) chainF ;; G) chainG ;; N) chainN ;;
  all) chainA & chainB & chainC & chainD & wait ;;
esac
