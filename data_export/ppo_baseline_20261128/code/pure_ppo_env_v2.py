"""Independent six-vessel / harbor PPO surrogate; no GNN or expert controller."""
from __future__ import annotations

import json
import math
from pathlib import Path

import gymnasium as gym
import numpy as np
from gymnasium import spaces
from pure_ppo_policy import WALLS, decode_actions, observe, wrap

CALIBRATION = Path('/home/hzh/Documents/Codex/2026-08-13/hao/central_crossing_gnn_gru_sac_v6_advantage_gate/vrx_dynamics_calibration.json')
CENTRAL_START = np.array([[45, 0], [22.5, 38.97114317], [-22.5, 38.97114317],
                          [-45, 0], [-22.5, -38.97114317], [22.5, -38.97114317]], dtype=float)
HARBOR_START = np.array([[-48, -22], [-48, 22], [48, -8], [48, 8],
                         [-25, -20], [25, 20]], dtype=float)
HARBOR_GOAL = np.array([[48, 22], [48, -22], [-48, 8], [-48, -8],
                        [-25, 20], [25, -20]], dtype=float)
SEA_MAP = {'calm': 'calm', 'medium_wind_wave': 'moderate',
           'strong_wind_wave': 'strong'}


def _sat_gap(first_pos, first_heading, second_pos, second_heading,
             second_half=(2.7, 1.35)):
    first_axes = np.array([[math.cos(first_heading), math.sin(first_heading)],
                           [-math.sin(first_heading), math.cos(first_heading)]])
    second_axes = np.array([[math.cos(second_heading), math.sin(second_heading)],
                            [-math.sin(second_heading), math.cos(second_heading)]])
    delta = second_pos - first_pos
    gaps = []
    for axis in np.vstack((first_axes, second_axes)):
        r1 = 2.7 * abs(axis @ first_axes[0]) + 1.35 * abs(axis @ first_axes[1])
        r2 = second_half[0] * abs(axis @ second_axes[0]) + second_half[1] * abs(axis @ second_axes[1])
        gaps.append(abs(axis @ delta) - r1 - r2)
    return max(gaps)


class PurePPOEnv(gym.Env):
    metadata = {'render_modes': []}

    def __init__(self, scenario='central', sea='curriculum', seed=None,
                 training_active_count=None):
        super().__init__()
        if scenario not in ('central', 'harbor'):
            raise ValueError(scenario)
        if sea != 'curriculum' and sea not in SEA_MAP:
            raise ValueError(sea)
        self.scenario = scenario
        self.harbor = scenario == 'harbor'
        self.controlled = 4 if self.harbor else 6
        self.training_active_count = (self.controlled if training_active_count is None
                                      else int(training_active_count))
        if not 1 <= self.training_active_count <= self.controlled:
            raise ValueError('invalid training_active_count')
        self.sea = sea
        self.dt = 0.1
        self.limit = 1800 if self.harbor else 3000
        self.calibration = json.loads(CALIBRATION.read_text())
        self.observation_space = spaces.Box(-5.0, 5.0, (56,), dtype=np.float32)
        self.action_space = spaces.Box(-1.0, 1.0, (2 * self.controlled,), dtype=np.float32)
        self.reset(seed=seed)

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        self.sea_now = (self.np_random.choice(list(SEA_MAP), p=[0.4, 0.35, 0.25])
                        if self.sea == 'curriculum' else self.sea)
        self.pos = (HARBOR_START if self.harbor else CENTRAL_START).copy()
        self.pos += self.np_random.normal(0, 0.3, self.pos.shape)
        self.goals = (HARBOR_GOAL if self.harbor else -CENTRAL_START).copy()
        delta = self.goals - self.pos
        self.heading = np.arctan2(delta[:, 1], delta[:, 0])
        if self.harbor:
            self.heading[4:] = [math.pi / 2, -math.pi / 2]
        self.speed = np.full(6, 1.1)
        self.yaw_rate = np.zeros(6)
        self.arrived = np.zeros(6, dtype=bool)
        self.active = np.zeros(6, dtype=bool)
        chosen = self.np_random.choice(self.controlled,
                                       size=self.training_active_count,replace=False)
        self.active[chosen] = True
        self.speed[:self.controlled][~self.active[:self.controlled]] = 0.0
        self.arrived[:self.controlled][~self.active[:self.controlled]] = True
        self.prev_distance = np.linalg.norm(delta[:self.controlled], axis=1)
        self.steps = 0
        self.min_clearance = math.inf
        self.patrol_direction = np.array([1, -1], dtype=int)
        return observe(self.pos, self.heading, self.speed, self.goals,
                       self.arrived, self.harbor), {}

    def step(self, action):
        self.steps += 1
        target_heading, target_speed = decode_actions(
            action, self.pos, self.goals, self.controlled)
        target_speed[self.arrived[:self.controlled]] = 0.0
        cal = self.calibration
        error = wrap(target_heading - self.heading[:self.controlled])
        self.speed[:self.controlled] = np.clip(
            self.speed[:self.controlled] + self.dt * (
                cal['command_speed_gain'] * (target_speed - self.speed[:self.controlled])
                + cal['speed_bias']), 0.0, 2.6)
        self.speed[:self.controlled][~self.active[:self.controlled]] = 0.0
        self.yaw_rate[:self.controlled] = np.clip(
            self.yaw_rate[:self.controlled] + self.dt * (
                cal['heading_error_gain'] * error
                - cal['yaw_damping'] * self.yaw_rate[:self.controlled]
                + cal['yaw_bias']), -0.61, 0.61)
        self.heading[:self.controlled] = wrap(
            self.heading[:self.controlled] + self.dt * self.yaw_rate[:self.controlled])
        self.heading[:self.controlled][~self.active[:self.controlled]] = target_heading[
            ~self.active[:self.controlled]]
        if self.harbor:
            for i in (4, 5):
                if self.pos[i, 1] >= 20.0:
                    self.patrol_direction[i - 4] = -1
                elif self.pos[i, 1] <= -20.0:
                    self.patrol_direction[i - 4] = 1
                self.heading[i] = self.patrol_direction[i - 4] * math.pi / 2
                self.speed[i] = 1.1
        disturbance = self.calibration['disturbance'][SEA_MAP[self.sea_now]]
        drift = np.asarray(disturbance['mean_xy'])
        noise = self.np_random.normal(0, np.asarray(disturbance['std_xy']) * 0.15, (6, 2))
        self.pos += self.dt * (self.speed[:, None] *
                               np.column_stack((np.cos(self.heading), np.sin(self.heading)))
                               + drift + noise)
        distance = np.linalg.norm(self.goals[:self.controlled] - self.pos[:self.controlled], axis=1)
        newly_arrived = (distance <= 6.0) & ~self.arrived[:self.controlled] & self.active[:self.controlled]
        self.arrived[:self.controlled] |= (distance <= 6.0) & self.active[:self.controlled]
        gaps = [_sat_gap(self.pos[i],self.heading[i],self.pos[j],self.heading[j])
                for i in range(6) for j in range(i + 1, 6)
                if (self.active[i] or (self.harbor and i >= self.controlled))
                and (self.active[j] or (self.harbor and j >= self.controlled))]
        if self.harbor:
            for i in range(self.controlled):
                if not self.active[i]:
                    continue
                for cx,cy,hx,hy in WALLS:
                    gaps.append(_sat_gap(self.pos[i],self.heading[i],np.array([cx,cy]),0.0,(hx,hy)))
        clearance = min(gaps) if gaps else math.inf
        self.min_clearance = min(self.min_clearance, clearance)
        collision = clearance < 0.0
        progress = (self.prev_distance - distance)[self.active[:self.controlled]]
        old_bottleneck = float(np.max(self.prev_distance[self.active[:self.controlled]]))
        new_bottleneck = float(np.max(distance[self.active[:self.controlled]]))
        self.prev_distance = distance
        success = bool(self.arrived[:self.controlled][self.active[:self.controlled]].all())
        reward = 7.0 * float(np.mean(progress)) + 7.0 * (old_bottleneck - new_bottleneck) - 0.05
        reward += 25.0 * float(newly_arrived.sum())
        if gaps:
            reward -= 2.0 * float(np.mean(np.square(np.clip(8.0 - np.asarray(gaps),0,8))))
        if collision:
            reward -= 600.0 + 2.0 * new_bottleneck
        if success:
            reward += 800.0
        truncated = self.steps >= self.limit
        if truncated and not success:
            reward -= 200.0 + 2.0 * new_bottleneck
        info = {'sea':self.sea_now,'arrival_count':int(self.arrived[:self.controlled][self.active[:self.controlled]].sum()),
                'success':success,'collision':collision,'minimum_clearance_m':self.min_clearance,
                'elapsed_s':self.steps*self.dt,'mean_remaining_distance_m':float(np.mean(
                    distance[self.active[:self.controlled]]))}
        return observe(self.pos,self.heading,self.speed,self.goals,self.arrived,self.harbor),\
            float(reward), bool(collision or success), bool(truncated), info
