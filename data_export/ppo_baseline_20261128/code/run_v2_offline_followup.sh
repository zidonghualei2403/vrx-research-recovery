#!/usr/bin/env bash
# Wait for the already detached v2 training, then use GUI VRX pilot as a safety gate.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOGDIR="$ROOT/training_v2_logs"
mkdir -p "$LOGDIR"
exec 8>"$LOGDIR/followup.lock"
flock -n 8 || { echo 'v2 followup already active' >&2; exit 3; }
echo $$ > "$LOGDIR/followup.pid"
trap 'rm -f "$LOGDIR/followup.pid"' EXIT
while [[ ! -f "$LOGDIR/VALIDATION_PASSED" ]]; do
  if [[ ! -s "$LOGDIR/runner.pid" ]] || ! kill -0 "$(cat "$LOGDIR/runner.pid")" 2>/dev/null; then
    echo 'Training ended without passing surrogate validation; VRX tests were not started.'
    echo TRAINING_OR_VALIDATION_FAILED > "$LOGDIR/followup_state.txt"
    exit 4
  fi
  sleep 15
done
echo 'GUI pilot' > "$LOGDIR/followup_state.txt"
export PPO_MODEL_ROOT="$ROOT/models_v2" PPO_BATCH_TAG=v2 DISPLAY="${DISPLAY:-:1}"
bash "$ROOT/run_ppo_vrx.sh" pilot > "$LOGDIR/vrx_pilot.log" 2>&1
python3 - "$ROOT/results/ppo_vrx_pilot_v2/status.tsv" <<'PY'
import csv,json,sys
from pathlib import Path
rows=list(csv.DictReader(open(sys.argv[1]),delimiter='\t'))
if len(rows)!=2 or any(r['status']!='VALID' for r in rows):
    raise SystemExit('Pilot cases missing or invalid')
for r in rows:
    run=Path(r['run_dir'])
    if r['scenario']=='central':
        audit=next(csv.DictReader(open(run/'v7_audit'/'run_summary.csv')))
        good=(int(audit['arrival_success_count_6m'])==6 and
              int(audit['standardized_overlap_pair_samples_under_5p4m'])==0)
    else:
        audit=json.load(open(run/'body_audit'/'metrics.json'))
        good=(audit['arrival_count']==4 and audit['vessel_overlap_frames']==0)
    print(r['scenario'],'pilot passed' if good else 'pilot did not meet arrival/safety gate',flush=True)
    if not good:
        raise SystemExit('Stopping before formal batch; inspect pilot results')
PY
echo 'GUI formal batch' > "$LOGDIR/followup_state.txt"
bash "$ROOT/run_ppo_vrx.sh" full > "$LOGDIR/vrx_full.log" 2>&1
[[ -f "$ROOT/results/ppo_vrx_full_v2/FINISHED" ]]
echo COMPLETE > "$LOGDIR/followup_state.txt"
