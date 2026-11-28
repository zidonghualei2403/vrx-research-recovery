#!/usr/bin/env python3
"""Read-only terminal progress display for the independent v2 PPO training."""
from pathlib import Path
import re

root = Path(__file__).resolve().parent
logs = root / 'training_v2_logs'
target = 3_000_000

for scenario, label in (('central', '六船'), ('harbor', '港池')):
    path = logs / f'train_{scenario}.log'
    content = path.read_text(errors='replace') if path.exists() else ''
    matches = re.findall(r'total_timesteps\s*\|\s*(\d+)', content)
    steps = int(matches[-1]) if matches else 0
    saved = 'Saved ' in content
    fraction = min(1.0, steps / target)
    filled = round(30 * fraction)
    bar = '█' * filled + '░' * (30 - filled)
    print(f'{label}  [{bar}] {fraction:6.1%}  {steps:,}/{target:,} 步'
          + ('  已保存' if saved else ''))
    selection = logs / f'select_{scenario}.log'
    if selection.exists():
        result = selection.read_text(errors='replace')
        if 'SELECTED ' in result:
            print('      独立验证：通过')
        elif 'No PPO checkpoint safely completed' in result:
            print('      独立验证：未通过')
        else:
            print('      独立验证：进行中')

stage = logs / 'harbor_stage.txt'
if stage.exists():
    print('当前阶段：', stage.read_text().strip())
followup = logs / 'followup_state.txt'
if followup.exists():
    print('六船门槛后的 VRX 流程：', followup.read_text().strip())
