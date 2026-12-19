"""Student library. Imported inside a disposable Python sandbox."""

import json
import sys
import time


def _call(command, **params):
    print("@robot:" + json.dumps([command, params], allow_nan=False), flush=True)
    answer = json.loads(sys.stdin.readline())
    if "error" in answer:
        raise RuntimeError(answer["error"])
    return answer["value"]


def start():
    return _call("start")


def reset():
    return _call("reset")


def status():
    return _call("status")


def stop():
    return _call("stop")


def wave():
    return _call("wave")


def dance():
    return _call("dance")


def push():
    return _call("push")


def wait(seconds):
    time.sleep(seconds)


def drive(forward=0.0, seconds=1.0, side=0.0, turn=0.0):
    return _call("drive", forward=forward, side=side, turn=turn, seconds=seconds)


def back(speed=0.3, seconds=1.0):
    return drive(-speed, seconds)


def turn(direction, seconds=1.0):
    return drive(turn={"left": 0.5, "right": -0.5}[direction], seconds=seconds)


def side(direction, seconds=1.0):
    return drive(side={"left": 0.25, "right": -0.25}[direction], seconds=seconds)


def joints(positions):
    return _call("joints", positions=positions)


def gripper(arm, opening):
    return _call("gripper", arm=arm, opening=opening)


def pick(obj="cube"):
    if obj != "cube":
        raise ValueError("Expected cube")
    return _call("pick")


def place(x=0.5, y=0.2):
    return _call("place", x=x, y=y)
