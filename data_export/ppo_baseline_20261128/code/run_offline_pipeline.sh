#!/usr/bin/env bash
# Unattended local-only training, selection, VRX pilot, replication, and PPO comparison.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY=/home/hzh/Documents/Codex/2026-08-13/hao/central_six_recovery_env/bin/python
mkdir -p "$ROOT/pipeline_logs"
exec 9>"$ROOT/pipeline_logs/pipeline.lock"
flock -n 9 || { echo 'Offline pipeline already running' >&2; exit 3; }
cd "$ROOT"
echo $$ > pipeline_logs/runner.pid
status=FAILED
finish() {
  printf '%s\t%s\t%s\n' "$(date --iso-8601=seconds)" "$status" \
    "$(cat pipeline_logs/current_stage.txt 2>/dev/null || true)" >> pipeline_logs/status.tsv
  rm -f pipeline_logs/runner.pid
}
trap finish EXIT
check_stop() {
  [[ ! -f pipeline_logs/STOP_REQUESTED ]] || { status=STOPPED; exit 0; }
}
stage() {
  check_stop
  local name="$1"; shift
  echo "$name" > pipeline_logs/current_stage.txt
  printf '%s\tSTART\t%s\n' "$(date --iso-8601=seconds)" "$name" >> pipeline_logs/status.tsv
  "$@" > "pipeline_logs/${name}.log" 2>&1
  printf '%s\tDONE\t%s\n' "$(date --iso-8601=seconds)" "$name" >> pipeline_logs/status.tsv
}

# No package installation, Git operation, download, or write to the external SSD.
stage train_central "$PY" train_ppo.py --scenario central --steps 3000000 --envs 4
stage train_harbor "$PY" train_ppo.py --scenario harbor --steps 3000000 --envs 4
stage select_central "$PY" select_ppo.py --scenario central
stage select_harbor "$PY" select_ppo.py --scenario harbor
stage ppo_vrx_pilot bash run_ppo_vrx.sh pilot
stage risk_csd_recheck bash rerun_six_risk_csd.sh
stage ppo_vrx_full bash run_ppo_vrx.sh full
if [[ ! -f results/ppo_vrx_full/FINISHED ]]; then
  status=STOPPED
  exit 0
fi
status=COMPLETE
echo COMPLETE > pipeline_logs/FINISHED
