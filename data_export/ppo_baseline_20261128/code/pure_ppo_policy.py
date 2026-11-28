"""Shared raw observation and deterministic PPO actor for training and VRX."""
from __future__ import annotations

import json
import math
import numpy as np

WALLS = ((-11.0, 13.0, 7.0, 3.0), (12.0, -13.0, 7.0, 3.0))


def wrap(angle):
    return (angle + np.pi) % (2 * np.pi) - np.pi


def observe(pos, heading, speed, goals, arrived, harbor):
    rows = []
    for i in range(6):
        delta = goals[i] - pos[i]
        rows.extend((pos[i, 0] / 60.0, pos[i, 1] / 60.0,
                     delta[0] / 110.0, delta[1] / 110.0,
                     math.cos(heading[i]), math.sin(heading[i]),
                     speed[i] / 2.5, float(arrived[i])))
    for cx, cy, hx, hy in WALLS:
        rows.extend((cx / 60.0, cy / 60.0, hx / 60.0, hy / 60.0)
                    if harbor else (0.0, 0.0, 0.0, 0.0))
    return np.clip(np.asarray(rows, dtype=np.float32), -5.0, 5.0)


def decode_actions(action, pos, goals, controlled):
    action = np.clip(np.asarray(action, dtype=float).reshape(controlled, 2), -1, 1)
    bearing = np.arctan2(goals[:controlled, 1] - pos[:controlled, 1],
                         goals[:controlled, 0] - pos[:controlled, 0])
    return wrap(bearing + np.pi * action[:, 0]), action[:, 1] + 1.0


class DeterministicPPOActor:
    def __init__(self, path, scenario):
        payload = json.loads(open(path, encoding='utf-8').read())
        if payload['algorithm'] != 'PPO' or payload['scenario'] != scenario:
            raise ValueError('PPO model/scenario mismatch')
        if payload['observation_dim'] != 56 or payload['action_dim'] != (8 if scenario == 'harbor' else 12):
            raise ValueError('PPO policy dimensions mismatch')
        self.layers = [(np.asarray(x['weight'],dtype=np.float32),
                        np.asarray(x['bias'],dtype=np.float32)) for x in payload['layers']]

    def predict(self, observation):
        vector = np.asarray(observation,dtype=np.float32)
        if vector.shape != (56,):
            raise ValueError(f'Expected 56 inputs, got {vector.shape}')
        for weight,bias in self.layers[:-1]:
            vector = np.tanh(weight @ vector + bias)
        weight,bias = self.layers[-1]
        return np.clip(weight @ vector + bias,-1.0,1.0)
