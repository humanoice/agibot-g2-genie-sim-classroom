"""ROS 2 is confined to the worker. Exchange bounded snapshots on tmpfs."""

import json
import os
import time
from pathlib import Path

import rclpy
from motion import steer
from nav_msgs.msg import Odometry
from rclpy.executors import ExternalShutdownException
from rclpy.qos import DurabilityPolicy, QoSProfile, qos_profile_sensor_data
from sensor_msgs.msg import JointState
from std_msgs.msg import String

ROOT = Path(os.environ["G2_SESSION"])


def main():
    rclpy.init()
    node = rclpy.create_node("g2_classroom")
    joints = node.create_publisher(JointState, "/joint_command", 10)
    wheels = node.create_publisher(JointState, "/cmd_4ws", 10)
    state = {"joints": {}, "pose": None}

    def feedback(msg):
        state["joints"] = dict(zip(msg.name, msg.position))
        state["received"] = time.monotonic()

    def odom(msg):
        p = msg.pose.pose
        state["pose"] = [
            p.position.x,
            p.position.y,
            p.position.z,
            p.orientation.x,
            p.orientation.y,
            p.orientation.z,
            p.orientation.w,
        ]

    node.create_subscription(
        JointState, "/joint_states", feedback, qos_profile_sensor_data
    )
    node.create_subscription(Odometry, "/odom", odom, qos_profile_sensor_data)
    node.create_subscription(
        String,
        "/robot_description",
        lambda m: (ROOT / "robot.urdf").write_text(m.data),
        QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL),
    )

    def tick():
        if not state["joints"]:
            return
        (ROOT / "feedback.tmp").write_text(json.dumps(state))
        (ROOT / "feedback.tmp").replace(ROOT / "feedback.json")
        if not (ROOT / "command.json").exists():
            return
        cmd = json.loads((ROOT / "command.json").read_text())
        stamp = node.get_clock().now().to_msg()
        targets = cmd["targets"]
        msg = JointState(name=list(targets), position=list(targets.values()))
        msg.header.stamp = stamp
        joints.publish(msg)
        drive = cmd["drive"] if time.monotonic() < cmd["until"] else [0.0, 0.0, 0.0]
        ws = steer(*drive, state["joints"])
        msg = JointState(
            name=list(ws),
            position=[a for a, b in ws.values()],
            velocity=[b for a, b in ws.values()],
        )
        msg.header.stamp = stamp
        wheels.publish(msg)

    node.create_timer(0.02, tick)
    try:
        rclpy.spin(node)
    except ExternalShutdownException:
        pass
    finally:
        node.destroy_node()


if __name__ == "__main__":
    main()
