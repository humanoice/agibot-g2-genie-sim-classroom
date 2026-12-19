"""Instructor commands use the local Modal profile without rebuilding the GPU image."""

import argparse
import asyncio
from datetime import datetime
from time import time

import modal

from cloud.gateway import terminate


async def manage(command, prefix):
    db = modal.Dict.from_name("g2-classroom-sessions")
    jobs = {
        key[4:]: state
        async for key, state in db.items.aio()
        if key.startswith("job/") and state["end"] > time()
    }
    if command == "sessions":
        for job, state in jobs.items():
            print(job, state["state"], "until", datetime.fromtimestamp(state["end"]))
        if not jobs:
            print("No sessions")
        return
    ids = [job for job in jobs if prefix == "all" or job.startswith(prefix)]
    if not prefix or (prefix != "all" and len(ids) != 1):
        raise SystemExit("Provide one unique session prefix or all")
    for job in ids:
        await terminate(db, job)
        print("Stopped", job)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["sessions", "kick"])
    parser.add_argument("prefix", nargs="?", default="")
    args = parser.parse_args()
    asyncio.run(manage(args.command, args.prefix))
