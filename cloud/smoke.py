"""Build, warm the trusted cache and verify live G2 manipulation before deployment."""

import asyncio
import math
import tarfile
from pathlib import Path

import modal

from cloud.image import cache, worker_image

app = modal.App("g2-classroom-check")


@app.function(
    image=worker_image(),
    volumes={"/cache": cache},
    gpu="L40S",
    timeout=900,
    cpu=4,
    memory=24576,
    retries=0,
)
async def probe():
    from classroom.engine import CACHE, RUNTIME_DIRS, SESSION, Engine
    from classroom.motion import ARMS, JAW

    eng = Engine(print)
    frames = {}

    async def inspect():
        while True:
            await asyncio.sleep(1)
            data = eng.state()
            if data.get("joints"):
                j = data["joints"]
                tcp = eng.model.forward([j[k] for k in ARMS["l"]])[:3, 3]
                print(
                    "Measured",
                    data["sim_time"],
                    data.get("pose"),
                    data.get("cube"),
                    "TCP",
                    tcp.tolist(),
                    "jaw",
                    j[JAW["l"]],
                    flush=True,
                )

    def snapshot(name):
        frames[name] = (SESSION / "frame.jpg").read_bytes()

    monitor = None
    try:
        await eng.load(eng.yaml)
        monitor = asyncio.create_task(inspect())
        snapshot("ready")
        before = eng.state()
        await asyncio.sleep(1.5)
        print("Real time factor", (eng.state()["sim_time"] - before["sim_time"]) / 1.5)
        lifted = await eng.manipulate("pick")
        snapshot("lift")
        print("LIFTED", lifted)
        placed = await eng.manipulate("place")
        snapshot("place")
        print("PLACED", placed)
        origin = eng.state()["pose"]
        eng.command((-0.22, 0.0, 0.0), 0.5)
        await asyncio.sleep(1.5)
        after = eng.state()["pose"]
        if not origin or not after or after[0] > origin[0] - 0.025:
            raise RuntimeError("Base failed to move backward")
        await asyncio.sleep(0.5)
        if math.dist(eng.state()["pose"][:2], after[:2]) > 0.02:
            raise RuntimeError("Drive watchdog failed")
        print("Drive and watchdog passed")
        return frames, None
    except (RuntimeError, ValueError) as exc:
        if (SESSION / "frame.jpg").exists():
            snapshot("failed")
        return frames, str(exc)
    finally:
        if monitor:
            monitor.cancel()
            await asyncio.gather(monitor, return_exceptions=True)
        await eng.close()
        if all(path.exists() for path in RUNTIME_DIRS):
            tmp = CACHE.with_suffix(".tmp")
            with tarfile.open(tmp, "w") as archive:
                for path in RUNTIME_DIRS:
                    archive.add(
                        path,
                        arcname=path.name,
                        filter=lambda m: (
                            None
                            if m.issym()
                            or m.name.endswith(("/genie_sim_robot_model", "/pkg"))
                            else m
                        ),
                    )
            tmp.replace(CACHE)
            await cache.commit.aio()


@app.local_entrypoint()
def check():
    frames, error = probe.remote()
    for name, frame in frames.items():
        Path(f".cache/{name}.jpg").write_bytes(frame)
    if error:
        raise RuntimeError(error)
    print("G2 smoke passed")
