#!/usr/bin/env python3
"""VRX direct PPO controller; reuses only sensor, actuator, and audit plumbing."""
import math
import os
import numpy as np
import rclpy

from pure_ppo_policy import DeterministicPPOActor, decode_actions, observe, wrap
from six_vessel_crossing_driver import SixVesselCrossingDriver


class PurePPODriver(SixVesselCrossingDriver):
    def __init__(self):
        super().__init__()
        if self.graph_mode != 'pure_ppo' or self.control_mode != 'csd_safe':
            raise ValueError('Pure PPO launch requires graph_mode=pure_ppo and control_mode=csd_safe')
        scenario = 'harbor' if self.encounter_mode == 'harbor' else 'central'
        path = os.environ.get('VRX_PPO_ACTOR', '')
        if not path or not os.path.isfile(path):
            raise FileNotFoundError(f'VRX_PPO_ACTOR is missing: {path}')
        self.ppo_actor = DeterministicPPOActor(path, scenario)
        self.ppo_commands = None
        self.get_logger().info('Independent PPO controller loaded; graph advice and learned shield disabled.')

    def step(self):
        # The inherited logger and termination audit expect a fresh graph stamp.
        # Its edges are always empty and no graph node is launched for PPO.
        self.graph_stamp = self.now_seconds()
        self.graph_edges = [[] for _ in self.vessels]
        self.ppo_commands = None
        super().step()

    def _commands(self):
        if self.ppo_commands is None:
            pos = np.stack([v.position for v in self.vessels])
            heading = np.asarray([v.heading for v in self.vessels])
            speed = np.asarray([np.linalg.norm(v.velocity) for v in self.vessels])
            goals = np.stack([v.goal for v in self.vessels])
            arrived = np.asarray([v.reached for v in self.vessels], dtype=bool)
            obs = observe(pos, heading, speed, goals, arrived,
                          self.encounter_mode == 'harbor')
            action = self.ppo_actor.predict(obs)
            self.ppo_commands = np.column_stack(decode_actions(
                action, pos, goals, self.cooperative_count))
            self.ppo_commands[arrived[:self.cooperative_count], 1] = 0.0
        return self.ppo_commands

    def central_gnn_gru_base_plan(self, index, threats):
        return tuple(self._commands()[index])

    def central_base_shield(self, plans):
        # Keep PPO independent of the proposed method's safety shield.
        return dict(plans)

    def harbor_graph_shield_command(self, index, threats):
        vessel = self.vessels[index]
        heading, speed = self._commands()[index]
        left, right, distance = self.command_heading_speed(vessel, heading, speed)
        bearing = math.atan2(vessel.goal[1] - vessel.position[1],
                             vessel.goal[0] - vessel.position[0])
        return (left, right, distance, float(wrap(heading - bearing)),
                float(speed / 2.0), float(heading), float(speed))


def main(args=None):
    rclpy.init(args=args)
    node = PurePPODriver()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
