#!/usr/bin/env bash
# One command, every number we need. Output is shown AND saved to
# eval/results/, so nothing gets lost when the terminal scrolls.
#
#   bash eval/report.sh          # tests + hand-written set + full CUAD (~40 min)
#   bash eval/report.sh quick    # tests + hand-written set only (~3 min)
set -o pipefail
cd "$(dirname "$0")/.."
PY="${PYTHON:-.venv/bin/python}"
[ -x "$PY" ] || PY=python
mkdir -p eval/results
OUT="eval/results/report-$(date +%Y%m%d-%H%M).txt"

{
  echo "== Chunktra report  $(date '+%Y-%m-%d %H:%M')  commit $(git rev-parse --short HEAD)"
  echo
  echo "== 1. tests"
  "$PY" -m pytest -q 2>&1 | tail -1
  echo
  echo "== leak check on the real index (must be 0)"
  "$PY" eval/leak_check.py
  echo
  echo "== 2. hand-written set: stage-1 comparison"
  "$PY" eval/run_eval.py --compare-scope
  echo "== 3. hand-written set: what stage 1 got wrong (norm vote)"
  SCOPE_VOTE=norm "$PY" eval/run_eval.py --quiet --auto-scope --show-misses 4 | sed -n '/Recall@/,$p'
  if [ "$1" != "quick" ]; then
    echo
    echo "== 4. CUAD, 392 questions: stage-1 comparison"
    "$PY" eval/run_eval.py --questions eval/questions_cuad.yaml --compare-scope
  fi
} 2>&1 | tee "$OUT"

echo
echo "Saved to $OUT  -- drag that file into the chat."
