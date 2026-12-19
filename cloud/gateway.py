"""The small gateway owns authentication and admission. No GPU on login failure."""

import asyncio
import hmac
import os
import secrets
import time
from collections import deque
from pathlib import Path

import modal
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field


class Login(BaseModel):
    password: str = Field("", max_length=256)


def gateway_api(db, worker, limit):
    app = FastAPI(title="G2 classroom gateway")
    lock = asyncio.Lock()
    failures = {}
    password = os.environ["CLASSROOM_PASSWORD"]
    if not password:
        raise RuntimeError("Missing classroom password")

    root = Path(__file__).resolve().parents[1]
    app.mount("/assets", StaticFiles(directory=root / "web"))
    app.mount("/logo", StaticFiles(directory=root / "public/logo"))

    @app.get("/", response_class=FileResponse)
    async def home():
        return FileResponse(root / "web/index.html")

    def login_key(sid):
        # A password rotation also invalidates remembered browser logins.
        return "login/" + hmac.digest(password.encode(), sid.encode(), "sha256").hex()

    async def session(request):
        sid = request.cookies.get("g2", "")
        record = await db.get.aio(login_key(sid)) if sid else None
        if record and record["expires"] > time.time():
            return sid, record
        return None, None

    async def describe(record):
        job = record["job"]
        current = await db.get.aio("job/" + job)
        if current is None or current["end"] <= time.time():
            return {"state": "asleep"}
        return {
            k: current[k]
            for k in ("state", "url", "token", "end", "error")
            if k in current
        }

    @app.get("/session")
    async def info(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        _, record = await session(request)
        return await describe(record) if record else {"state": "login"}

    @app.post("/start")
    async def start(data: Login, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        async with lock:
            sid, record = await session(request)
            now = time.time()
            if not record:
                ip = request.client.host
                history = failures.setdefault(ip, deque())
                while history and history[0] < now - 600:
                    history.popleft()
                if len(history) >= 20:
                    raise HTTPException(429, "Try again in ten minutes")
                if not hmac.compare_digest(data.password.encode(), password.encode()):
                    history.append(now)
                    raise HTTPException(401, "Incorrect classroom password")
                sid = secrets.token_urlsafe(32)
                record = {"expires": now + 43200}
            else:
                current = await describe(record)
                if current["state"] in ("starting", "ready"):
                    return current
            active = [
                s
                async for k, s in db.items.aio()
                if k.startswith("job/")
                and s["state"] in ("starting", "ready")
                and s["end"] > now
            ]
            if len(active) >= limit:
                raise HTTPException(503, "All classroom robots are in use")
            job = secrets.token_hex(12)
            token = secrets.token_urlsafe(32)
            await db.put.aio("job/" + job, {"state": "starting", "end": now + 5400})
            try:
                call = await worker.spawn.aio(job, token)
            except Exception:
                await db.pop.aio("job/" + job, None)
                raise
            record.update(job=job, call=call.object_id)
            await db.put.aio(login_key(sid), record)
            await db.put.aio("call/" + job, call.object_id)
            response.set_cookie(
                "g2",
                sid,
                max_age=int(record["expires"] - now),
                secure=True,
                httponly=True,
                samesite="strict",
            )
            return {"state": "starting"}

    @app.post("/stop")
    async def stop(request: Request, data: Login):
        async with lock:
            _, record = await session(request)
            if record:
                await terminate(db, record["job"])
            return {"state": "asleep"}

    return app


async def terminate(db, job):
    # A ready worker watches its record and closes ROS and Uvicorn on removal.
    # Only a booting worker needs forced cancellation during a long model build.
    record = await db.pop.aio("job/" + job, None)
    call = await db.pop.aio("call/" + job, None)
    if record and record["state"] == "starting" and call:
        await modal.FunctionCall.from_id(call).cancel.aio(terminate_containers=True)
        await db.pop.aio("job/" + job, None)
