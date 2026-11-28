#!/usr/bin/env bash
# Pilot or full, resumable pure-PPO VRX evaluation. Never edits the source workspaces.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE="${1:-pilot}"
[[ "$MODE" == pilot || "$MODE" == full ]] || { echo 'Usage: run_ppo_vrx.sh pilot|full' >&2; exit 2; }
TAG="${PPO_BATCH_TAG:-}"
[[ -z "$TAG" || "$TAG" =~ ^[A-Za-z0-9_]+$ ]] || { echo 'Invalid PPO_BATCH_TAG' >&2; exit 2; }
SUFFIX="${TAG:+_$TAG}"
MODEL_ROOT="${PPO_MODEL_ROOT:-$ROOT/models}"
BATCH="$ROOT/results/ppo_vrx_${MODE}${SUFFIX}"
mkdir -p "$BATCH/logs"
exec 9>"$BATCH/runner.lock"
flock -n 9 || { echo 'PPO VRX runner already active' >&2; exit 3; }
STATUS="$BATCH/status.tsv"
[[ -f "$STATUS" ]] || printf 'scenario\tsea_state\tseed\trepeat\tstatus\trun_dir\tstarted_at\tfinished_at\n' > "$STATUS"
for scenario in central harbor; do
  actor="$MODEL_ROOT/$scenario/selected_actor.json"
  [[ -s "$actor" ]] || { echo "Missing trained actor: $actor" >&2; exit 4; }
  python3 - "$actor" "$scenario" <<'PY' || exit 4
import json,sys
actor,scenario=sys.argv[1:]
x=json.load(open(actor))
if x['algorithm']!='PPO' or x['scenario']!=scenario or x['training_steps']<1000000:
    raise SystemExit(f'{scenario} actor requires at least 1,000,000 training steps')
PY
done
for scenario in central harbor; do
  python3 - "$MODEL_ROOT/$scenario/selection.csv" <<'PY' || exit 4
import csv,sys
with open(sys.argv[1],newline='') as f: row=next(csv.DictReader(f))
if float(row['safe_success_rate']) <= 0:
    raise SystemExit('No safely successful surrogate validation episode; PPO model not ready for formal VRX testing')
PY
done
if [[ "$MODE" == full && ! -f "$ROOT/results/ppo_vrx_pilot${SUFFIX}/FINISHED" ]]; then
  echo 'Run and audit the two pilot cases before full 315-run evaluation.' >&2
  exit 4
fi
HASHES="$BATCH/policy.sha256"
if [[ ! -f "$HASHES" && $(wc -l < "$STATUS") -gt 1 ]]; then
  echo 'Existing batch lacks a policy hash; start a new PPO_BATCH_TAG to avoid mixing models.' >&2
  exit 4
fi
if [[ ! -f "$HASHES" ]]; then
  sha256sum "$MODEL_ROOT/central/selected_actor.json" \
            "$MODEL_ROOT/harbor/selected_actor.json" > "$HASHES"
fi
sha256sum --check --status "$HASHES" || { echo 'Selected PPO policy changed; use a new PPO_BATCH_TAG.' >&2; exit 4; }
already_done() {
  awk -F '\t' -v scenario="$1" -v sea="$2" -v seed="$3" -v repeat="$4" \
    'NR>1 && $1==scenario && $2==sea && $3==seed && $4==repeat && $5=="VALID" {found=1} END{exit !found}' "$STATUS"
}
active_partition=''
finish() {
  [[ -z "$active_partition" ]] || python3 "$ROOT/cleanup_partition.py" "$active_partition"
  rm -f "$BATCH/current.tsv" "$BATCH/runner.pid"
}
trap finish EXIT
trap 'exit 130' INT TERM
echo $$ > "$BATCH/runner.pid"
HARBOR=/home/hzh/Documents/Codex/2026-08-13/hao/vrx_harbor_sac_v6_aligned_ws_v1
CENTRAL=/home/hzh/Documents/Codex/2026-08-13/hao/vrx_central_sac_v7_unified_ws_v1
MEDIUM_TEMPLATE="$HARBOR/results/harbor_distance_star_medium_wind_wave_seed20261101_20261104_160348/csd_harbor.sdf"
STRONG_TEMPLATE="$HARBOR/runtime_recovery_20261115/matched_h53_results/harbor_distance_star_strong_wind_wave_seed20261101_20261115_224149/csd_harbor.sdf"
if [[ "$MODE" == pilot ]]; then
  SEAS=(calm); SEEDS=(20262501); REPEATS=1
else
  SEAS=(calm medium_wind_wave strong_wind_wave)
  SEEDS=(20261101 20261102 20261110 20261117 20261123)
  REPEATS=20
fi
for scenario in central harbor; do
  for sea in "${SEAS[@]}"; do
    for seed in "${SEEDS[@]}"; do
      count=1
      [[ "$scenario" == harbor ]] && count="$REPEATS"
      for repeat in $(seq 1 "$count"); do
        [[ ! -f "$BATCH/STOP_REQUESTED" ]] || { echo 'Stopped by request'; exit 0; }
        already_done "$scenario" "$sea" "$seed" "$repeat" && continue
        active_partition="ppo_${scenario}_${sea}_${seed}_${repeat}_$$"
        domain="$((160 + seed % 40))"
        log="$BATCH/logs/${scenario}_${sea}_${seed}_repeat$(printf '%02d' "$repeat")_$(date +%Y%m%d_%H%M%S).log"
        started="$(date --iso-8601=seconds)"
        printf '%s\t%s\t%s\t%s\n' "$scenario" "$sea" "$seed" "$repeat" > "$BATCH/current.tsv"
        echo "START scenario=$scenario sea=$sea seed=$seed repeat=$repeat"
        if [[ "$scenario" == central ]]; then
          GZ_PARTITION="$active_partition" ROS_DOMAIN_ID="$domain" HEADLESS=false \
            MAX_EXPERIMENT_DURATION=300 VRX_PPO_ACTOR="$MODEL_ROOT/central/selected_actor.json" \
            timeout --signal=INT --kill-after=30s 30m \
            bash "$ROOT/run_one_six_ppo.sh" "$sea" csd_safe central pure_ppo "$seed" > "$log" 2>&1
          rc=$?
          duration=300
        else
          duration=180
          [[ "$sea" == strong_wind_wave ]] && duration=300
          template=''
          [[ "$sea" == medium_wind_wave ]] && template="$MEDIUM_TEMPLATE"
          [[ "$sea" == strong_wind_wave ]] && template="$STRONG_TEMPLATE"
          VRX_GZ_PARTITION="$active_partition" VRX_ROS_DOMAIN_ID="$domain" \
            VRX_PPO_WORLD_TEMPLATE="$template" VRX_PPO_ACTOR="$MODEL_ROOT/harbor/selected_actor.json" \
            STABILIZE_SHUTTLES=true HEADLESS=false MAX_EXPERIMENT_DURATION="$duration" \
            timeout --signal=INT --kill-after=30s 30m \
            bash "$ROOT/run_one_harbor_ppo.sh" "$sea" "$seed" pure_ppo > "$log" 2>&1
          rc=$?
        fi
        run_dir="$(sed -n 's/^Results: //p' "$log" | tail -1)"
        python3 "$ROOT/cleanup_partition.py" "$active_partition"
        active_partition=''
        finished="$(date --iso-8601=seconds)"
        if [[ "$rc" -ne 0 || -z "$run_dir" || ! -s "$run_dir/six_vessel_driver.csv" ]]; then
          printf '%s\t%s\t%s\t%s\tLAUNCH_FAILED\t%s\t%s\t%s\n' \
            "$scenario" "$sea" "$seed" "$repeat" "$run_dir" "$started" "$finished" >> "$STATUS"
          echo "Launch failed; inspect $log" >&2
          exit 1
        fi
        if [[ "$scenario" == central ]]; then
          python3 "$CENTRAL/validate_six_vessel_run.py" "$run_dir" \
            --encounter central --json-out "$run_dir/start_validation.json" >> "$log" 2>&1 &&
          python3 "$CENTRAL/analyze_six_vessel_comparison.py" "$run_dir" \
            --output-dir "$run_dir/v7_audit" >> "$log" 2>&1
        else
          python3 "$HARBOR/validate_paper_vrx_run.py" "$run_dir" \
            --max-duration "$duration" >> "$log" 2>&1 &&
          python3 "$HARBOR/audit_autonomous_run.py" \
            "$run_dir/six_vessel_driver.csv" --output-dir "$run_dir/body_audit" \
            --fleet-time-limit "$duration" >> "$log" 2>&1
        fi
        if [[ "$?" -ne 0 ]]; then
          printf '%s\t%s\t%s\t%s\tINVALID\t%s\t%s\t%s\n' \
            "$scenario" "$sea" "$seed" "$repeat" "$run_dir" "$started" "$finished" >> "$STATUS"
          echo "Validation failed; inspect $log" >&2
          exit 1
        fi
        printf '%s\t%s\t%s\t%s\tVALID\t%s\t%s\t%s\n' \
          "$scenario" "$sea" "$seed" "$repeat" "$run_dir" "$started" "$finished" >> "$STATUS"
        sleep 5
      done
    done
  done
done
touch "$BATCH/FINISHED"
echo "FINISHED $BATCH"
