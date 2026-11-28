#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY=/home/hzh/Documents/Codex/2026-08-13/hao/central_six_recovery_env/bin/python
LOGDIR="$ROOT/training_v2_logs"
mkdir -p "$LOGDIR"
exec 9>"$LOGDIR/runner.lock"
flock -n 9 || { echo 'v2 training already active' >&2; exit 3; }
trap 'rm -f "$LOGDIR/current_stage.txt" "$LOGDIR/runner.pid"' EXIT
echo $$ > "$LOGDIR/runner.pid"
for scenario in central harbor; do
  echo "training $scenario" > "$LOGDIR/current_stage.txt"
  "$PY" "$ROOT/train_ppo_v2.py" --scenario "$scenario" --steps 3000000 --envs 4 \
    > "$LOGDIR/train_${scenario}.log" 2>&1
  echo "validating $scenario" > "$LOGDIR/current_stage.txt"
  "$PY" "$ROOT/select_ppo_v2.py" --scenario "$scenario" \
    > "$LOGDIR/select_${scenario}.log" 2>&1
done
touch "$LOGDIR/VALIDATION_PASSED"
