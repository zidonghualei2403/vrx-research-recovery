#!/usr/bin/env python3
"""Train a direct-control PPO policy, separately for six crossing and harbor."""
from __future__ import annotations

import argparse
import json
from functools import partial
from pathlib import Path

import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import CheckpointCallback
from stable_baselines3.common.vec_env import DummyVecEnv, SubprocVecEnv

from pure_ppo_env import PurePPOEnv

ROOT = Path(__file__).resolve().parent


def export_actor(model: PPO, scenario: str, path: Path) -> None:
    """Export deterministic policy mean for dependency-free ROS inference."""
    policy = model.policy
    layers = []
    for module in list(policy.mlp_extractor.policy_net.children()) + [policy.action_net]:
        if isinstance(module, torch.nn.Linear):
            layers.append({'weight': module.weight.detach().cpu().numpy().tolist(),
                           'bias': module.bias.detach().cpu().numpy().tolist()})
        elif not isinstance(module, torch.nn.Tanh):
            raise TypeError(f"Unexpected actor layer: {type(module).__name__}")
    payload = {'algorithm': 'PPO', 'scenario': scenario, 'observation_dim': 56,
               'action_dim': 8 if scenario == 'harbor' else 12,
               'hidden_activation': 'tanh', 'output_clip': [-1.0, 1.0],
               'layers': layers, 'training_steps': int(model.num_timesteps)}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(',', ':')) + '\n')


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--scenario', required=True, choices=('central', 'harbor'))
    parser.add_argument('--steps', type=int, default=3_000_000)
    parser.add_argument('--envs', type=int, default=4)
    parser.add_argument('--seed', type=int, default=20262500)
    args = parser.parse_args()
    if args.steps <= 0 or args.envs <= 0:
        parser.error('steps and envs must be positive')
    out = ROOT / 'models' / args.scenario
    out.mkdir(parents=True, exist_ok=True)
    factories = [partial(PurePPOEnv, scenario=args.scenario, seed=args.seed + i)
                 for i in range(args.envs)]
    env = DummyVecEnv(factories) if args.envs == 1 else SubprocVecEnv(factories,start_method='fork')
    latest = out / 'latest.zip'
    if latest.exists():
        model = PPO.load(latest, env=env, device='cpu')
        print(f'Resuming at {model.num_timesteps} steps', flush=True)
    else:
        model = PPO('MlpPolicy',env,device='cpu',seed=args.seed,verbose=1,
                    n_steps=1024,batch_size=256,n_epochs=10,learning_rate=3e-4,
                    gamma=0.995,gae_lambda=0.95,clip_range=0.2,
                    policy_kwargs={'net_arch':{'pi':[128,128],'vf':[128,128]},
                                   'activation_fn':torch.nn.Tanh})
    callback = CheckpointCallback(save_freq=max(500_000 // args.envs,1),
                                  save_path=str(out / 'checkpoints'),name_prefix='ppo')
    remaining = max(0,args.steps-int(model.num_timesteps))
    try:
        if remaining:
            model.learn(total_timesteps=remaining,callback=callback,
                        reset_num_timesteps=not latest.exists(),progress_bar=False)
    except KeyboardInterrupt:
        print('Interrupted; saving resumable model',flush=True)
    finally:
        model.save(latest)
        export_actor(model,args.scenario,out/'actor.json')
        env.close()
    print(f'Saved {latest} and {out / "actor.json"}; steps={model.num_timesteps}')


if __name__ == '__main__':
    main()
