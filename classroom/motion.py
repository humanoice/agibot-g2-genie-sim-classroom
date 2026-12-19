"""G2 joint geometry, steering and vertical Swiftpicker grasps. SI units."""

import math
import xml.etree.ElementTree as ET

import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

ARMS = {
    s: [f"idx{b + i}_arm_{s}_joint{i}" for i in range(1, 8)]
    for s, b in [("l", 20), ("r", 60)]
}
JAW = {"l": "idx31_gripper_l_inner_joint1", "r": "idx71_gripper_r_inner_joint1"}
HOME = {
    name: math.radians(deg)
    for names in ARMS.values()
    for name, deg in zip(names, [0, -45, 0, -75, 0, -55, 0])
}
HOME.update(dict.fromkeys(JAW.values(), 0.0))
WHEELS = [
    (11, "lwheel_front", 0.23, 0.218),
    (12, "lwheel_rear", -0.23, 0.218),
    (13, "rwheel_front", 0.23, -0.218),
    (14, "rwheel_rear", -0.23, -0.218),
]


def steer(forward, side, turn, feedback):
    """Rotate each wheel toward its local velocity before applying power."""
    commands = {}
    for prefix, label, x, y in WHEELS:
        a, b = forward - turn * y, side + turn * x
        joint = f"idx{prefix}1_chassis_{label}_joint1"
        drive = f"idx{prefix}2_chassis_{label}_joint2"
        angle = math.atan2(b, a) if a or b else feedback.get(joint, 0.0)
        speed = math.hypot(a, b) / 0.07
        if abs(angle) > math.pi / 2:
            angle -= math.copysign(math.pi, angle)
            speed = -speed
        commands[joint] = (angle, 0.0)
        commands[drive] = (
            0.0,
            speed if abs(feedback.get(joint, 0.0) - angle) < 0.12 else 0.0,
        )
    return commands


def vec(s):
    return np.fromstring(s, sep=" ")


class Robot:
    def __init__(self, urdf):
        self.parent = {}
        self.limits = {}
        for j in ET.fromstring(urdf).findall("joint"):
            name = j.get("name")
            orig = j.find("origin")
            mat = np.eye(4)
            if orig is not None:
                mat[:3, 3] = vec(orig.get("xyz", "0 0 0"))
                mat[:3, :3] = Rotation.from_euler(
                    "xyz", vec(orig.get("rpy", "0 0 0"))
                ).as_matrix()
            axis = np.zeros(3)
            if j.get("type") == "revolute":
                axis = vec(j.find("axis").get("xyz"))
                if j.find("mimic") is None and "_chassis_" not in name:
                    limit = j.find("limit")
                    self.limits[name] = [
                        float(limit.get(k)) for k in ("lower", "upper")
                    ]
            self.parent[j.find("child").get("link")] = (
                j.find("parent").get("link"),
                name,
                mat,
                axis,
            )
        self.chain = []
        link = "gripper_l_base_link"
        while link != "base_link":
            link, *part = self.parent[link]
            self.chain.insert(0, part)

    def forward(self, angles):
        q = dict(zip(ARMS["l"], angles))
        t = np.eye(4)
        for name, origin, axis in self.chain:
            t = t @ origin
            if name in q:
                t[:3, :3] = t[:3, :3] @ Rotation.from_rotvec(axis * q[name]).as_matrix()
        t[:3, 3] += t[:3, 2] * 0.205
        return t

    def grasp(self, xyz, seed):
        def error(q):
            t = self.forward(q)
            return np.r_[
                t[:3, 3] - xyz,
                0.25 * (t[:3, 2] - [0, 0, -1]),
                0.16 * t[1, 0],
                0.002 * (q - seed),
            ]

        bounds = np.array([self.limits[k] for k in ARMS["l"]]).T
        sol = least_squares(error, seed, bounds=bounds, max_nfev=120)
        if np.linalg.norm(sol.fun[:7]) > 0.002:
            raise ValueError("Target outside the downward grasp workspace")
        return sol.x
