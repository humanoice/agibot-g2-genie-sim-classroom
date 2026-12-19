import asyncio
import time

import modal
import uvicorn

from classroom.api import Lab, create_api


async def serve(job, token, db):
    lab = Lab()
    key = "job/" + job
    info = await db.get.aio(key)
    if not info:
        return
    server = uvicorn.Server(
        uvicorn.Config(
            create_api(lab, token),
            host="0.0.0.0",
            port=8080,
            access_log=False,
            ws_max_size=4096,
        )
    )
    listener = None
    try:
        async with modal.forward.aio(8080) as tunnel:
            listener = asyncio.create_task(server.serve())
            while not server.started:
                if listener.done():
                    raise RuntimeError("Worker failed to listen")
                await asyncio.sleep(0.1)
            await lab.engine.load(lab.engine.yaml)
            lab.active = time.monotonic()
            await db.put.aio(
                key,
                {
                    "state": "ready",
                    "end": info["end"],
                    "token": token,
                    "url": tunnel.url,
                },
            )
            while time.time() < info["end"] - 5 and not listener.done():
                if not lab.busy and time.monotonic() - lab.active > lab.idle:
                    break
                if (
                    lab.engine.ready
                    and time.monotonic() - lab.engine.state().get("received", 0) > 8
                ):
                    raise RuntimeError("ROS feedback stopped")
                await asyncio.sleep(2)
                if await db.get.aio(key) is None:
                    break
            await db.pop.aio(key, None)
    except Exception:
        await db.put.aio(
            key,
            {
                "state": "failed",
                "error": "Simulator unavailable. Check the Modal logs.",
                "end": info["end"],
            },
        )
        raise
    finally:
        server.should_exit = True
        if lab.busy:
            lab.job.cancel()
            await asyncio.gather(lab.job, return_exceptions=True)
        await lab.engine.close()
        if listener:
            await listener
        await db.pop.aio("call/" + job, None)
