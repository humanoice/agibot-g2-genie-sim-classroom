"""Paid end-to-end pilot check. Only shuts down the two sessions it opens."""

import asyncio
import json
import sys
import time
from pathlib import Path

import httpx
from websockets.asyncio.client import connect


async def open_lab(browser, password):
    start = await browser.post("/start", json={"password": password})
    start.raise_for_status()
    async with asyncio.timeout(650):
        while True:
            response = await browser.get("/session")
            state = response.raise_for_status().json()
            if state["state"] == "ready":
                return state
            if state["state"] != "starting":
                raise RuntimeError(state["state"])
            await asyncio.sleep(3)


async def control(lab, other):
    token = lab["token"]
    headers = {"Authorization": "Bearer " + token}
    async with httpx.AsyncClient(
        base_url=lab["url"], headers=headers, timeout=20
    ) as worker:
        wrong = await worker.get(
            "/api/status", headers={"Authorization": "Bearer " + other["token"]}
        )
        assert wrong.status_code == 401
        async with connect(lab["url"].replace("https:", "wss:") + "/ws") as ws:
            await ws.send(token)
            async with asyncio.timeout(20):
                frames = set()
                while len(frames) < 2:
                    data = await ws.recv()
                    if isinstance(data, bytes):
                        assert data.startswith(b"\xff\xd8")
                        if not frames:
                            await ws.send(
                                json.dumps({"yaw": 35, "pitch": 15, "radius": 2.4})
                            )
                        frames.add(data)
                    else:
                        assert json.loads(data)["ready"]
        print("Received live frames and rejected the other session's token")

        async def post(path, body):
            result = await worker.post("/api/" + path, json=body)
            assert result.raise_for_status().json()["ok"]

        async def finish():
            async with asyncio.timeout(180):
                while True:
                    report = (await worker.get("/api/status")).raise_for_status().json()
                    if not report["busy"]:
                        assert not report["error"], report["error"]
                        return report
                    await asyncio.sleep(0.5)

        await post(
            "run", {"text": "import robot\nrobot.wave()\nprint('finished wave')"}
        )
        status = await finish()
        assert "finished wave" in status["lines"], status["lines"]
        await post("run", {"text": "import robot\nrobot.wait(90)"})
        await asyncio.sleep(4)
        await post("stop", {})
        assert not (await finish())["running"]
        print("Python execution and cancellation passed")
        files = (await worker.get("/api/files")).raise_for_status().json()
        changed = (
            (
                await worker.post(
                    "/api/experiment", json={"key": "floor", "text": files["yaml"]}
                )
            )
            .raise_for_status()
            .json()
        )
        await post("apply", {"text": changed["text"]})
        status = await finish()
        assert status["robot"]["cube"] is None
        await post("action", {"name": "reset"})
        status = await finish()
        assert status["ready"] and status["robot"]["cube"] is None
        print("World change and reset passed")


async def verify(url):
    password = Path(".env.classroom").read_text().strip().split("=", 1)[1]
    start = time.monotonic()
    async with (
        httpx.AsyncClient(base_url=url, timeout=30) as a,
        httpx.AsyncClient(base_url=url, timeout=30) as b,
    ):
        try:
            labs = await asyncio.gather(open_lab(a, password), open_lab(b, password))
            assert labs[0]["url"] != labs[1]["url"]
            print(f"Two isolated sessions ready after {time.monotonic() - start:.1f}s")
            await control(*labs)
            async with asyncio.timeout(200):
                while (await b.get("/session")).json()["state"] != "asleep":
                    await asyncio.sleep(5)
            print("Idle shutdown passed")
        finally:
            for client in [a, b]:
                response = await client.post("/stop", json={})
                print("Cleanup", response.status_code)


if __name__ == "__main__":
    asyncio.run(verify(sys.argv[1]))
