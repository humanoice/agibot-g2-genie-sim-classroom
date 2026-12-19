import asyncio
import math

import numpy as np
import pytest
from fastapi.testclient import TestClient

from classroom import world
from classroom.api import Lab, create_api
from classroom.motion import ARMS, HOME, Robot, steer


def test_world(tmp_path):
    assert world.parse(world.ORIGINAL) == world.DEFAULTS
    for key in world.PRESETS:
        change = world.experiment(key, world.ORIGINAL)
        assert world.parse(change["text"]) == world.DEFAULTS | world.PRESETS[key]
    for bad in [".nan", "true", "-1", "!!python/object", "[1]", "1e900"]:
        with pytest.raises(world.Invalid) as error:
            world.parse(world.ORIGINAL.replace("1.2", bad))
        assert error.value.line == 2
    with pytest.raises(world.Invalid):
        world.parse(world.ORIGINAL + "gravity: 2")
    with pytest.raises(world.Invalid):
        world.parse(world.ORIGINAL + "scene_plugin: /bad.py")


def test_steering():
    forward = steer(0.35, 0, 0, {})
    assert len(forward) == 8
    assert sum(abs(v) for a, v in forward.values()) == pytest.approx(20)
    assert all(v <= 0 for a, v in steer(-0.3, 0, 0, {}).values())
    for side, turn in [(0.25, 0), (0, 0.5)]:
        waiting = steer(0, side, turn, {})
        assert all(v == 0 for a, v in waiting.values())
        active = steer(0, side, turn, {k: a for k, (a, v) in waiting.items()})
        assert sum(v != 0 for a, v in active.values()) == 4
        assert all(abs(a) <= math.pi / 2 for a, v in active.values())


def test_actual_g2(tmp_path, monkeypatch):
    import xacro.substitution_args

    from cloud.image import ROS

    if not ROS.exists():
        pytest.skip("Run make setup for upstream model tests")
    world.prepare(tmp_path, world.DEFAULTS, ROS)
    assert "mujoco-warp" in (tmp_path / "launcher.yaml").read_text()
    pkg = (ROS / "genie_sim_robot_model").resolve()
    monkeypatch.setattr(xacro.substitution_args, "_eval_find", lambda _: str(pkg))
    urdf = xacro.process_file(
        str(pkg / "xacro/robot.xacro"),
        mappings={
            "robot_model": "genie",
            "arm": "crsB",
            "gripper": "swiftpicker",
            "inertia_source": "sysid",
        },
    )
    robot = Robot(urdf.toxml())
    assert HOME.keys() <= robot.limits.keys()
    q = np.array([HOME[k] for k in ARMS["l"]])
    for x, y in [(0.54, 0.32), (0.5, 0.2)]:
        for z in [0.9, 0.86, 0.83, 0.807, 0.84, 0.88, 0.9]:
            q = robot.grasp([x, y, z], q)
            tcp = robot.forward(q)
            assert np.linalg.norm(tcp[:3, 3] - [x, y, z]) < 0.001
            assert tcp[2, 2] < -0.999


def test_api():
    lab = Lab()
    with TestClient(create_api(lab, "secret")) as c:
        assert c.get("/api/status").status_code == 401
        with c.websocket_connect("/ws") as ws:
            ws.send_text("bad")
            assert ws.receive()["code"] == 1008
        with c.websocket_connect("/ws") as ws:
            ws.send_text("secret")
            assert not ws.receive_json()["ready"]
        c.headers["Authorization"] = "Bearer secret"
        assert c.get("/api/files").json()["yaml"] == world.ORIGINAL
        assert c.post("/api/apply", json={"text": "unsafe: true"}).json()["line"] == 1
        assert c.post("/api/drive", json={"turn": 1e6}).status_code == 422
        assert c.post("/api/run", json={"text": "import os"}).status_code == 409
        assert (
            c.post("/api/gripper", json={"arm": "left", "opening": 5}).status_code
            == 422
        )
        assert c.post("/api/stop").json()["ok"]


def test_stop_cancels_job(monkeypatch):
    lab = Lab()
    lab.engine.ready = True
    sent = []
    monkeypatch.setattr(lab.engine, "command", lambda *args: sent.append(args))

    async def test():
        lab.schedule("drive", {"seconds": 5, "forward": 0.3})
        await asyncio.sleep(0.01)
        assert lab.busy
        await lab.stop()
        assert not lab.busy
        assert sent[-1] == ()

    asyncio.run(test())


def test_joints_and_actions():
    lab = Lab()
    lab.engine.model = type("MockRobot", (), {"limits": {"elbow": [-1.0, 1.0]}})()
    lab.engine.ready = True
    with TestClient(create_api(lab, "key")) as c:
        c.headers["Authorization"] = "Bearer key"
        assert (
            c.post("/api/joints", json={"positions": {"elbow": 1.5}}).status_code == 422
        )
        assert c.post("/api/joints", json={"positions": {"root": 0}}).status_code == 422
        assert c.post("/api/action", json={"name": "exec"}).status_code == 422
        assert c.post("/api/place", json={"x": 0.8, "y": 0.2}).status_code == 422
        assert c.get("/api/status").json()["busy"] is False
        spec = c.get("/openapi.json").json()["paths"]
        assert len(spec) == 14


def test_sandbox_output():
    from classroom.runner import output_lines

    async def chunks(*parts):
        for part in parts:
            yield part

    async def read(*parts):
        return [line async for line in output_lines(chunks(*parts))]

    data = "test 🤖\n@robot:[]\nlast".encode()
    assert asyncio.run(read(data[:6], data[6:11], data[11:])) == [
        "test 🤖",
        "@robot:[]",
        "last",
    ]
    with pytest.raises(ValueError, match="Output limit"):
        asyncio.run(read(b"a" * 64000, b"b"))
