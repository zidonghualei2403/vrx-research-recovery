#!/usr/bin/env bash
# Finish the independent harbor PPO training after the central validation gate stopped the main pipeline.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY=/home/hzh/Documents/Codex/2026-08-13/hao/central_six_recovery_env/bin/python
LOGDIR="$ROOT/training_v2_logs"
exec 9>"$LOGDIR/harbor_runner.lock"
flock -n 9 || { echo 'Harbor training already active' >&2; exit 3; }
echo $$ > "$LOGDIR/harbor_runner.pid"
trap 'rm -f "$LOGDIR/harbor_runner.pid"' EXIT
echo 'training harbor' > "$LOGDIR/harbor_stage.txt"
"$PY" "$ROOT/train_ppo_v2.py" --scenario harbor --steps 3000000 --envs 4 \
  > "$LOGDIR/train_harbor.log" 2>&1
echo 'validating harbor' > "$LOGDIR/harbor_stage.txt"
if "$PY" "$ROOT/select_ppo_v2.py" --scenario harbor \
  > "$LOGDIR/select_harbor.log" 2>&1; then
  echo 'harbor validation passed' > "$LOGDIR/harbor_stage.txt"
else
  echo 'harbor validation failed' > "$LOGDIR/harbor_stage.txt"
  exit 4
fi
