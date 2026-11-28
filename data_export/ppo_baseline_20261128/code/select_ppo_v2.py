#!/usr/bin/env python3
"""Choose PPO checkpoint on surrogate validation seeds outside the VRX test set."""
import argparse
import csv
import shutil
from pathlib import Path

import numpy as np
from stable_baselines3 import PPO

from pure_ppo_env_v2 import PurePPOEnv
from train_ppo_v2 import ROOT, export_actor


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scenario', required=True, choices=('central','harbor'))
    args = parser.parse_args()
    out = ROOT / 'models_v2' / args.scenario
    paths = sorted((out / 'checkpoints').glob('ppo_*_steps.zip'))
    paths += [out / 'latest.zip']
    paths = [p for p in paths if p.is_file()]
    if not paths:
        raise SystemExit('No trained PPO checkpoints found')
    summary = []
    details = []
    for path in paths:
        model = PPO.load(path, device='cpu')
        if model.num_timesteps < 1_000_000:
            continue
        group = []
        for sea in ('calm','medium_wind_wave','strong_wind_wave'):
            for episode in range(5):
                seed = 20265001 + 100 * ('calm','medium_wind_wave','strong_wind_wave').index(sea) + episode
                env = PurePPOEnv(scenario=args.scenario,sea=sea,seed=seed)
                obs,_ = env.reset(seed=seed)
                while True:
                    action = model.predict(obs,deterministic=True)[0]
                    obs,_,done,truncated,info = env.step(action)
                    if done or truncated:
                        break
                row = {'checkpoint':path.name,'sea_state':sea,'seed':seed,
                       'success':int(info['success']),'collision':int(info['collision']),
                       'arrival_count':info['arrival_count'],
                       'minimum_clearance_m':info['minimum_clearance_m'],
                       'elapsed_s':info['elapsed_s']}
                group.append(row)
                details.append(row)
        safe_rate = float(np.mean([x['collision']==0 for x in group]))
        success_rate = float(np.mean([x['success'] for x in group]))
        safe_success_rate = float(np.mean([x['success'] and not x['collision'] for x in group]))
        successful = [x['elapsed_s'] for x in group if x['success']]
        mean_time = float(np.mean(successful)) if successful else float('inf')
        summary.append({'checkpoint':path.name,'training_steps':model.num_timesteps,
                        'safe_rate':safe_rate,'success_rate':success_rate,
                        'safe_success_rate':safe_success_rate,
                        'mean_success_time_s':mean_time})
        print(summary[-1],flush=True)
    if not summary:
        raise SystemExit('Train at least 1,000,000 steps before checkpoint selection')
    summary.sort(key=lambda x:(-x['safe_success_rate'],-x['success_rate'],
                               -x['safe_rate'],x['mean_success_time_s']))
    with (out/'selection.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(summary[0]));writer.writeheader();writer.writerows(summary)
    with (out/'selection_episodes.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(details[0]));writer.writeheader();writer.writerows(details)
    if max(x['safe_success_rate'] for x in summary) <= 0.0:
        raise SystemExit('No PPO checkpoint safely completed any validation episode; improve training before VRX testing')
    chosen=next(p for p in paths if p.name==summary[0]['checkpoint'])
    shutil.copyfile(chosen,out/'selected_model.zip')
    export_actor(PPO.load(chosen,device='cpu'),args.scenario,out/'selected_actor.json')
    print('SELECTED',chosen.name,flush=True)


if __name__=='__main__':
    main()
