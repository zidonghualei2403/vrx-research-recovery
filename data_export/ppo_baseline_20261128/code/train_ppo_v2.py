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

from pure_ppo_env_v2 import PurePPOEnv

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
    out = ROOT / 'models_v2' / args.scenario
    out.mkdir(parents=True, exist_ok=True)
    def make_env(active_count):
        factories = [partial(PurePPOEnv, scenario=args.scenario, seed=args.seed + i,
                             training_active_count=active_count) for i in range(args.envs)]
        return (DummyVecEnv(factories) if args.envs == 1 else
                SubprocVecEnv(factories,start_method='fork'))
    stages = ([1, 3, 6] if args.scenario == 'central' else [1, 2, 4])
    milestones = [max(100_000, args.steps // 6), max(200_000, args.steps // 3), args.steps]
    latest = out / 'latest.zip'
    model = None
    for active_count, milestone in zip(stages, milestones):
      if latest.exists() and model is None:
        model = PPO.load(latest, device='cpu')
        print(f'Resuming at {model.num_timesteps} steps', flush=True)
      if model is not None and model.num_timesteps >= milestone:
        continue
      env = make_env(active_count)
      if model is None:
        model = PPO('MlpPolicy',env,device='cpu',seed=args.seed,verbose=1,
                    n_steps=1024,batch_size=256,n_epochs=10,learning_rate=3e-4,
                    gamma=0.995,gae_lambda=0.95,clip_range=0.2,
                    policy_kwargs={'net_arch':{'pi':[128,128],'vf':[128,128]},
                                   'activation_fn':torch.nn.Tanh})
      else:
        model.set_env(env)
      callback = CheckpointCallback(save_freq=max(500_000 // args.envs,1),
                                    save_path=str(out / 'checkpoints'),name_prefix='ppo')
      remaining = max(0,milestone-int(model.num_timesteps))
      print(f'Stage active={active_count}/{stages[-1]}, target={milestone}',flush=True)
      try:
        model.learn(total_timesteps=remaining,callback=callback,
                    reset_num_timesteps=False,progress_bar=False)
      except KeyboardInterrupt:
        print('Interrupted; saving resumable model',flush=True)
        model.save(latest)
        export_actor(model,args.scenario,out/'actor.json')
        env.close()
        return
      model.save(latest)
      export_actor(model,args.scenario,out/'actor.json')
      env.close()
    if model is None:
      raise RuntimeError('No model trained')
    print(f'Saved {latest} and {out / "actor.json"}; steps={model.num_timesteps}')


if __name__ == '__main__':
    main()
