"""One isolated Genie Sim process group per lab, driven through ROS 2."""

import asyncio
import json
import math
import os
import shutil
import signal
import tarfile
import tempfile
import time
from pathlib import Path

import numpy as np

from . import world
from .motion import ARMS, HOME, JAW, Robot

SESSION = Path("/dev/shm/g2")
HERE = Path(__file__).resolve().parent


def read(name):
    try:
        return json.loads((SESSION / name).read_bytes())
    except FileNotFoundError:
        return {}


def write(name, data):
    tmp = SESSION / (name + ".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False))
    tmp.replace(SESSION / name)


CACHE = Path("/cache/g2.tar")
RUNTIME_DIRS = (Path("/root/.cache/warp"), Path("/workspace/assets"))


def restore_cache():
    """One sequential volume read avoids hundreds of remote file opens."""
    if not CACHE.is_file():
        return
    with tempfile.TemporaryDirectory() as scratch:
        with tarfile.open(CACHE, "r|", bufsize=4 * 1024**2) as archive:
            archive.extractall(scratch, filter="data")
        for path in RUNTIME_DIRS:
            src = Path(scratch) / path.name
            if src.is_dir():
                shutil.copytree(src, path, dirs_exist_ok=True)


class Engine:
    def __init__(self, log):
        self.log = log
        self.process = None
        self.targets = HOME.copy()
        self.model = None
        self.yaml = world.ORIGINAL
        self.ready = False

    def command(self, drive=(0.0, 0.0, 0.0), seconds=0.0):
        write(
            "command.json",
            {
                "targets": self.targets,
                "drive": drive,
                "until": time.monotonic() + seconds,
            },
        )

    def state(self):
        return {**read("feedback.json"), **read("scene.json")}

    def stop(self):
        if self.ready:
            actual = self.state().get("joints", {})
            self.targets = {k: actual.get(k, v) for k, v in self.targets.items()}
            self.command()

    async def close(self):
        self.ready = False
        if self.process:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            await asyncio.sleep(0.6)
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await self.process.wait()
            self.process = None

    async def load(self, text):
        values = world.parse(text)
        await self.close()

        if not getattr(self, "cached", False):
            await asyncio.to_thread(restore_cache)
            self.cached = True
        stage = Path("/workspace/assets/scenes/g2")
        if (stage / "robot.usda").exists():
            for folder in (stage, stage / "pkg"):
                folder.mkdir(exist_ok=True)
                link = folder / "genie_sim_robot_model"
                if not link.exists():
                    link.symlink_to(
                        "/workspace/install/share/genie_sim_robot_model",
                        target_is_directory=True,
                    )
        SESSION.mkdir(exist_ok=True)
        for p in SESSION.iterdir():
            if p.is_file():
                p.unlink()
        world.prepare(SESSION, values)
        env = {
            **os.environ,
            "G2_SESSION": str(SESSION),
            "G2_CODE": str(HERE),
            "ROS_AUTOMATIC_DISCOVERY_RANGE": "LOCALHOST",
            "PYTHONUNBUFFERED": "1",
        }
        env.pop("PYTHONPATH", None)
        self.log("Starting Genie Sim · Newton / MuJoCo Warp")
        self.process = await asyncio.create_subprocess_exec(
            "bash",
            "-ec",
            f"""
export PATH=/usr/bin:/usr/local/bin:$PATH OMNI_KIT_ALLOW_ROOT=1

source /opt/ros/jazzy/setup.bash
source /workspace/install/setup.bash
cd /workspace
mkdir -p assets
/usr/bin/python3 "$G2_CODE/bridge.py" &
exec xvfb-run -a -s '-screen 0 1280x720x24' ros2 launch genie_sim_bringup app.launch.py \
scene:=$G2_SESSION/g2.yaml launcher_config:=$G2_SESSION/launcher.yaml \
headless:=false rviz:=false teleop:=false navigation:=false physics_hz:={values["physics_hz"]}.0 render_hz:=8.0
""",
            env=env,
            start_new_session=True,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            limit=1024 * 1024,
        )
        failed = asyncio.Event()

        async def monitor(proc):
            async for line in proc.stdout:
                message = line.decode(errors="replace").rstrip()
                print(message, flush=True)
                if (
                    ("[ERROR]" in message and "process has died" in message)
                    or "Traceback (most recent call last)" in message
                    and "genie_sim_engine_newton_node.py-" in message
                ):
                    failed.set()

        self.monitor = asyncio.create_task(monitor(self.process))
        start = time.monotonic()
        while time.monotonic() - start < 550:
            if self.process.returncode is not None or failed.is_set():
                raise RuntimeError("Genie Sim exited during startup")
            data = self.state()
            if (
                data.get("joints")
                and data.get("sim_time", 0) > 0.35
                and (SESSION / "robot.urdf").exists()
                and (SESSION / "frame.jpg").exists()
            ):
                self.model = Robot((SESSION / "robot.urdf").read_text())
                if not HOME.keys() <= data["joints"].keys():
                    raise RuntimeError(f"G2 joint mismatch {list(data['joints'])}")
                self.targets = HOME.copy()
                self.yaml = text
                self.command()
                self.ready = True
                self.log(
                    f"Ready in {time.monotonic() - start:.1f}s · /joint_states /odom"
                )
                return
            await asyncio.sleep(0.25)
        raise RuntimeError(
            "Timed out waiting for physics, ROS feedback and a rendered frame"
        )

    async def move(self, targets, duration=0.6):
        if not targets:
            raise ValueError("Empty joint targets")
        initial = {}
        for k, v in targets.items():
            if k not in self.model.limits:
                raise ValueError(f"Unknown or passive joint {k}")
            lo, hi = self.model.limits[k]
            if not lo <= v <= hi:
                raise ValueError(f"{k} must be in [{lo}, {hi}] rad")
            initial[k] = self.targets.get(k, 0.0)
            duration = max(duration, abs(v - initial[k]) / 1.1)
        start = self.state()["sim_time"]
        deadline = time.monotonic() + duration * 6 + 4
        while True:
            if time.monotonic() > deadline:
                raise RuntimeError("Physics stalled")
            u = min(1.0, max(0.0, (self.state()["sim_time"] - start) / duration))
            for k, v in targets.items():
                self.targets[k] = initial[k] + (v - initial[k]) * u * u * (3 - 2 * u)
            self.command()
            if u == 1:
                break
            await asyncio.sleep(0.02)
        await asyncio.sleep(0.15)

    async def gesture(self, name):
        if name == "start":
            await self.move(dict.fromkeys(self.model.limits, 0.0) | HOME)
            return
        if name == "push":
            (SESSION / "push").touch()
            return
        if name not in ("wave", "dance"):
            raise ValueError("Unknown action")
        saved = self.targets.copy()
        if name == "wave":
            await self.move(
                dict(zip(ARMS["l"], [-0.7, -0.64, 0.0, -1.95, 0.0, -0.25, 0.0]))
            )
            for a in (0.65, -0.65, 0.65, -0.65):
                await self.move({ARMS["l"][4]: a}, 0.4)
        else:
            for a in [0.35, -0.35] * 2:
                await self.move(
                    {
                        "idx11_head_joint1": a,
                        "idx05_body_joint5": -a,
                        ARMS["l"][0]: a,
                        ARMS["r"][0]: -a,
                    }
                )
        await self.move(dict.fromkeys(self.targets, 0.0) | saved)

    async def manipulate(self, action, x=0.5, y=0.2):
        data = self.state()
        cube = data.get("cube")
        if not cube:
            raise ValueError("Apply the table world first")
        if data["pose"] and math.hypot(*data["pose"][:2]) > 0.02:
            raise ValueError("Reset G2 before picking")
        pick = action == "pick"
        if pick:
            x, y = cube[:2]
            if abs(cube[2] - 0.845) > 0.02:
                raise ValueError("Cube must be on the table")
        elif cube[2] < 0.89:
            raise ValueError("Pick the cube first")
        if not (0.46 <= x <= 0.61 and 0.14 <= y <= 0.39):
            raise ValueError("Target outside the table workspace")
        arm = ARMS["l"]
        seed = np.array([self.targets[k] for k in arm])
        if pick:
            await self.move({JAW["l"]: 0.0})
        for z in [0.90, 0.86, 0.83, 0.803]:
            seed = self.model.grasp([x, y, z], seed)
            await self.move(dict(zip(arm, seed)), 0.8 if z == 0.90 else 0.4)
            if not pick and z == 0.9 and self.state()["cube"][2] < 0.89:
                raise RuntimeError("Cube slipped during transfer")
        await self.move({JAW["l"]: -0.54 if pick else 0.0}, 0.9)
        for z in [0.84, 0.88, 0.90]:
            seed = self.model.grasp([x, y, z], seed)
            await self.move(dict(zip(arm, seed)), 0.45)
        await asyncio.sleep(0.4)
        actual = self.state()["cube"]
        if pick and actual[2] < 0.89:
            raise RuntimeError("Grasp missed. Reset and try again.")
        if not pick and math.dist(actual, [x, y, 0.845]) > 0.035:
            raise RuntimeError("Cube missed the target")
        return actual
