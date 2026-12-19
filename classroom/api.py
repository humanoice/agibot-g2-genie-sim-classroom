"""Authenticated lab API. Exactly one motion producer at a time."""

import asyncio
import hmac
import math
import time
from collections import deque
from typing import Literal

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import world
from .engine import SESSION, Engine, write
from .motion import JAW
from .runner import STARTER, run_script


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Action(Input):
    name: Literal["start", "stop", "wave", "dance", "reset", "push"]


class Drive(Input):
    forward: float = Field(0.0, ge=-0.6, le=0.6)
    side: float = Field(0.0, ge=-0.4, le=0.4)
    turn: float = Field(0.0, ge=-1, le=1)


class Timed(Drive):
    seconds: float = Field(1.0, gt=0, le=30)


class Joints(Input):
    positions: dict[str, float] = Field(min_length=1, max_length=24)


class Gripper(Input):
    arm: Literal["left", "right"]
    opening: float = Field(ge=0, le=1)


class Place(Input):
    x: float = Field(0.5, ge=0.46, le=0.61)
    y: float = Field(0.2, ge=0.14, le=0.39)


class File(Input):
    text: str = Field(max_length=16384)


class Experiment(File):
    key: str


class Camera(Input):
    yaw: float = Field(ge=-360, le=360)
    pitch: float = Field(ge=-5, le=85)
    radius: float = Field(ge=0.5, le=8)


def camera(c, pose):
    a, b = map(math.radians, [c.yaw, c.pitch])
    center = [pose[0] + 0.15, pose[1], 0.86] if pose else [0.15, 0, 0.86]
    return [
        [
            p + c.radius * v
            for p, v in zip(
                center,
                [math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), math.sin(b)],
            )
        ],
        center,
    ]


class Lab:
    def __init__(self, idle=180):
        self.lines = deque(maxlen=500)
        self.index = 0
        self.idle = idle
        self.active = time.monotonic()
        self.engine = Engine(self.log)
        self.job = None
        self.kind = None
        self.script = STARTER
        self.error = None

    def log(self, line):
        self.index += 1
        self.lines.append((self.index, str(line)[:1500]))

    @property
    def busy(self):
        return self.job is not None and not self.job.done()

    def status(self, since=0):
        engine = self.engine
        return {
            "lines": [s for i, s in self.lines if i > since],
            "next": self.index,
            "ready": engine.ready,
            "busy": self.busy,
            "running": self.busy and self.kind == "run",
            "idle_left": round(max(0, self.idle - (time.monotonic() - self.active)))
            if not self.busy
            else self.idle,
            "robot": engine.state() if engine.ready else None,
            "error": self.error,
        }

    async def load(self, text):
        old = self.engine.yaml
        try:
            await self.engine.load(text)
        except Exception:
            if text != old:
                self.log("Reload failed, restoring previous world")
                await self.engine.load(old)
            raise

    async def execute(self, name, p):
        engine = self.engine
        if not isinstance(name, str) or not isinstance(p, dict):
            raise TypeError("Invalid command")
        if name == "status":
            return engine.state()
        if name == "stop":
            engine.stop()
            return
        if name == "reset":
            return await self.load(engine.yaml)
        if not engine.ready:
            raise RuntimeError("Robot is starting")
        if name == "drive":
            d = Timed(**p)
            self.log("drive → /cmd_4ws")
            end = time.monotonic() + d.seconds
            while time.monotonic() < end:
                engine.command((d.forward, d.side, d.turn), 0.5)
                await asyncio.sleep(min(0.1, max(0, end - time.monotonic())))
            engine.command()
        elif name == "joints":
            self.log("joints → /joint_command")
            await engine.move(Joints(**p).positions)
        elif name == "gripper":
            g = Gripper(**p)
            self.log("gripper → /joint_command")
            await engine.move({JAW[g.arm[0]]: -0.91 * (1 - g.opening)})
        elif name in ("pick", "place"):
            self.log(name + " → IK → /joint_command")
            return await engine.manipulate(name, **Place(**p).model_dump())
        else:
            action = Action(name=name)
            self.log(
                name + (" → chassis impulse" if name == "push" else " → /joint_command")
            )
            await engine.gesture(action.name)

    def schedule(self, name, p):
        if self.busy:
            raise HTTPException(409, "Robot busy")
        if not self.engine.ready and name not in ("reset", "apply"):
            raise HTTPException(409, "Robot unavailable")
        self.error = None
        self.kind = name

        async def work():
            try:
                if name == "run":
                    self.script = p["text"]
                    self.log("Running lab.py in a network-disabled sandbox")
                    await run_script(self.script, self.execute, self.log)
                elif name == "apply":
                    await self.load(p["text"])
                else:
                    await self.execute(name, p)
            except Exception as e:  # noqa: BLE001 - report background job failures to the student
                self.error = str(e)[:450]
                self.log(self.error)
            finally:
                self.active = time.monotonic()
                if self.engine.ready:
                    self.engine.command()

        self.job = asyncio.create_task(work())
        return {"ok": True}

    async def stop(self):
        self.engine.stop()
        if self.busy and self.engine.ready:
            self.job.cancel()
            await asyncio.gather(self.job, return_exceptions=True)
        return {"ok": True}


def create_api(lab, token):
    bearer = Depends(HTTPBearer())

    def auth(credentials=bearer):
        if not hmac.compare_digest(credentials.credentials.encode(), token.encode()):
            raise HTTPException(401)

    app = FastAPI(title="G2 classroom")
    routes = APIRouter(dependencies=[Depends(auth)])
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST"],
        allow_headers=["authorization", "content-type"],
    )

    @routes.get("/api/status")
    async def status(since: int = 0):
        return lab.status(since)

    @routes.get("/api/files")
    async def files():
        return {
            "yaml": lab.engine.yaml,
            "py": lab.script,
            "experiments": list(world.PRESETS),
            "limits": lab.engine.model.limits if lab.engine.ready else {},
        }

    @routes.get("/api/original")
    async def original():
        return {"text": world.ORIGINAL}

    @routes.post("/api/experiment")
    async def experiment(data: Experiment):
        try:
            return world.experiment(data.key, data.text)
        except world.Invalid as exc:
            return {"error": str(exc), "line": exc.line}

    @routes.post("/api/apply")
    async def apply(data: File):
        try:
            world.parse(data.text)
        except world.Invalid as exc:
            return {"ok": False, "error": str(exc), "line": exc.line}
        return lab.schedule("apply", data.model_dump())

    @routes.post("/api/action")
    async def action(data: Action):
        if data.name == "stop":
            return await lab.stop()
        return lab.schedule(data.name, {})

    @routes.post("/api/stop")
    async def stop():
        return await lab.stop()

    @routes.post("/api/ping")
    async def ping():
        lab.active = time.monotonic()
        return {"ok": True}

    @routes.post("/api/drive")
    async def drive(data: Drive):
        if lab.busy or not lab.engine.ready:
            raise HTTPException(409, "Robot busy")
        lab.engine.command((data.forward, data.side, data.turn), 0.5)
        await ping()
        return {"ok": True}

    @routes.post("/api/joints")
    async def joints(data: Joints):
        if lab.engine.ready:
            for k, v in data.positions.items():
                limits = lab.engine.model.limits.get(k)
                if not limits or not limits[0] <= v <= limits[1]:
                    raise HTTPException(422, f"Invalid joint or angle {k}")
        return lab.schedule("joints", data.model_dump())

    @routes.post("/api/gripper")
    async def gripper(data: Gripper):
        return lab.schedule("gripper", data.model_dump())

    @routes.post("/api/pick")
    async def pick():
        return lab.schedule("pick", {})

    @routes.post("/api/place")
    async def place(data: Place):
        return lab.schedule("place", data.model_dump())

    @routes.post("/api/run")
    async def run(data: File):
        return lab.schedule("run", data.model_dump())

    app.include_router(routes)

    @app.websocket("/ws", dependencies=[])
    async def stream(ws: WebSocket):
        await ws.accept()
        try:
            key = await asyncio.wait_for(ws.receive_text(), 5)
            if not hmac.compare_digest(key.encode(), token.encode()):
                await ws.close(1008)
                return

            async def receive():
                while True:
                    view = Camera.model_validate(await ws.receive_json())
                    if lab.engine.ready:
                        write(
                            "camera.json", camera(view, lab.engine.state().get("pose"))
                        )
                        await ping()

            receiver = asyncio.create_task(receive())
            try:
                last = since = 0
                deadline = 0
                while not receiver.done():
                    path = SESSION / "frame.jpg"
                    if (
                        lab.engine.ready
                        and path.exists()
                        and (stamp := path.stat().st_mtime_ns) != last
                    ):
                        await ws.send_bytes(path.read_bytes())
                        last = stamp
                    if time.monotonic() > deadline:
                        state = lab.status(since)
                        await ws.send_json(state)
                        since = state["next"]
                        deadline = time.monotonic() + 0.2
                    await asyncio.sleep(0.04)
                await receiver
            finally:
                receiver.cancel()
                await asyncio.gather(receiver, return_exceptions=True)
        except (
            WebSocketDisconnect,
            TimeoutError,
            ValidationError,
            ValueError,
            FileNotFoundError,
        ):
            return

    return app
