#!/usr/bin/env python3
"""Stop only Gazebo processes belonging to the specified GZ_PARTITION."""
import os
import signal
import sys
import time
from pathlib import Path

target = ('GZ_PARTITION=' + sys.argv[1]).encode()


def matching():
    found = []
    for item in Path('/proc').iterdir():
        if not item.name.isdigit():
            continue
        try:
            env = (item / 'environ').read_bytes().split(b'\0')
            cmd = (item / 'cmdline').read_bytes().replace(b'\0', b' ')
        except (OSError, ProcessLookupError):
            continue
        if target in env and (b'gz sim' in cmd or b'gz-sim' in cmd):
            found.append(int(item.name))
    return found


for pid in matching():
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
for _ in range(50):
    if not matching():
        break
    time.sleep(.1)
for pid in matching():
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
if matching():
    raise SystemExit('Gazebo partition still active: ' + sys.argv[1])
