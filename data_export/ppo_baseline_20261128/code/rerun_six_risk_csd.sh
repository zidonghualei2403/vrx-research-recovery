#!/usr/bin/env bash
# Independent replication of the V7 Risk-Star and Conditional CSD six-vessel cells.
set -uo pipefail
ROOT=/home/hzh/Documents/Codex/2026-08-13/hao/vrx_central_sac_v7_unified_ws_v1
BATCH="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/results/six_risk_csd_recheck"
SEAS=(calm medium_wind_wave strong_wind_wave)
SEEDS=(20261101 20261102 20261110 20261117 20261123)
METHODS=(risk_star conditional_csd)
mkdir -p "$BATCH/logs"
exec 9>"$BATCH/runner.lock"
flock -n 9 || { echo 'Another rerun is active.' >&2; exit 3; }
STATUS="$BATCH/status.tsv"
if [[ ! -f "$STATUS" ]]; then
  printf 'sea_state\tseed\tmethod\tstatus\trun_dir\tstarted_at\tfinished_at\n' > "$STATUS"
fi
already_done() {
  awk -F '\t' -v sea="$1" -v seed="$2" -v method="$3" \
    'NR>1 && $1==sea && $2==seed && $3==method && $4=="VALID" {found=1} END{exit !found}' "$STATUS"
}
cleanup_partition() {
  local partition="$1"
  [[ -n "$partition" ]] || return 0
  python3 - "$partition" <<'PY'
import os,signal,sys,time
from pathlib import Path
target=('GZ_PARTITION='+sys.argv[1]).encode()
def matching():
    found=[]
    for item in Path('/proc').iterdir():
        if not item.name.isdigit(): continue
        try:
            env=(item/'environ').read_bytes().split(b'\0')
            cmd=(item/'cmdline').read_bytes().replace(b'\0',b' ')
        except (OSError,ProcessLookupError): continue
        if target in env and (b'gz sim' in cmd or b'gz-sim' in cmd):
            found.append(int(item.name))
    return found
for pid in matching():
    try: os.kill(pid,signal.SIGTERM)
    except ProcessLookupError: pass
for _ in range(50):
    if not matching(): break
    time.sleep(.1)
for pid in matching():
    try: os.kill(pid,signal.SIGKILL)
    except ProcessLookupError: pass
PY
}
active_partition=''
finish() {
  cleanup_partition "$active_partition"
  rm -f "$BATCH/current.tsv" "$BATCH/runner.pid"
}
trap finish EXIT
trap 'exit 130' INT TERM
echo $$ > "$BATCH/runner.pid"
for sea in "${SEAS[@]}"; do
  for seed in "${SEEDS[@]}"; do
    for method in "${METHODS[@]}"; do
      [[ ! -e "$BATCH/STOP_REQUESTED" ]] || { echo 'Stopped by request'; exit 0; }
      already_done "$sea" "$seed" "$method" && continue
      active_partition="six_recheck_${sea}_${seed}_${method}_$$"
      domain="$((120 + seed % 50))"
      stamp="$(date +%Y%m%d_%H%M%S)"
      log="$BATCH/logs/${sea}_seed${seed}_${method}_${stamp}.log"
      started="$(date --iso-8601=seconds)"
      printf '%s\t%s\t%s\n' "$sea" "$seed" "$method" > "$BATCH/current.tsv"
      echo "START sea=$sea seed=$seed method=$method"
      GZ_PARTITION="$active_partition" ROS_DOMAIN_ID="$domain" HEADLESS=false \
        MAX_EXPERIMENT_DURATION=300 timeout --signal=INT --kill-after=30s 30m \
        bash "$ROOT/run_six_wamv_crossing_shadow.sh" "$sea" csd_safe central "$method" "$seed" \
        > "$log" 2>&1
      rc=$?
      run_dir="$(sed -n 's/^Results: //p' "$log" | tail -1)"
      cleanup_partition "$active_partition"
      active_partition=''
      finished="$(date --iso-8601=seconds)"
      if [[ "$rc" -ne 0 || -z "$run_dir" || ! -s "$run_dir/six_vessel_driver.csv" ]]; then
        printf '%s\t%s\t%s\tLAUNCH_FAILED\t%s\t%s\t%s\n' \
          "$sea" "$seed" "$method" "$run_dir" "$started" "$finished" >> "$STATUS"
        echo "Launch failed (exit=$rc); inspect $log" >&2
        exit 1
      fi
      if ! python3 "$ROOT/validate_six_vessel_run.py" "$run_dir" \
          --encounter central --json-out "$run_dir/start_validation.json" >> "$log" 2>&1; then
        printf '%s\t%s\t%s\tINVALID\t%s\t%s\t%s\n' \
          "$sea" "$seed" "$method" "$run_dir" "$started" "$finished" >> "$STATUS"
        echo "Invalid run; inspect $log" >&2
        exit 1
      fi
      if ! python3 "$ROOT/analyze_six_vessel_comparison.py" "$run_dir" \
          --output-dir "$run_dir/v7_audit" >> "$log" 2>&1; then
        echo "Audit failed; inspect $log" >&2
        exit 1
      fi
      printf '%s\t%s\t%s\tVALID\t%s\t%s\t%s\n' \
        "$sea" "$seed" "$method" "$run_dir" "$started" "$finished" >> "$STATUS"
      sleep 5
    done
  done
done
touch "$BATCH/FINISHED"
echo "FINISHED: $BATCH"
