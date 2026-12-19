"""Sandbox protocol. Treat every byte from student code as untrusted."""

import json
from pathlib import Path

import modal

STARTER = """import robot

robot.start()
robot.wave()
print(robot.status()['pose'])
robot.pick("cube")
robot.place(x=0.5, y=0.2)
"""


async def output_lines(stream):
    """Limit raw output before buffering lines, even when a script never prints LF."""
    size = 0
    pending = bytearray()
    async for chunk in stream:
        size += len(chunk)
        if size > 64000:
            raise ValueError("Output limit reached")
        pending.extend(chunk)
        if b"\n" in chunk:
            *complete, pending = pending.split(b"\n")
            for line in complete:
                yield line.decode(errors="replace")
    if pending:
        yield pending.decode(errors="replace")


async def run_script(text, execute, log):
    library = Path(__file__).with_name("robot.py").read_text()
    bootstrap = (
        "import sys,types; m=sys.modules['robot']=types.ModuleType('robot'); exec("
        + repr(library)
        + ",m.__dict__); exec(compile("
        + repr(text)
        + ",'lab.py','exec'))"
    )
    sandbox = await modal.Sandbox.create.aio(
        block_network=True, timeout=180, cpu=(0.25, 1.0), memory=(256, 512)
    )
    try:
        proc = await sandbox.exec.aio(
            "python",
            "-u",
            "-c",
            bootstrap,
            stderr=modal.stream_type.StreamType.STDOUT,
            text=False,
        )
        async for line in output_lines(proc.stdout):
            if not line.startswith("@robot:"):
                log(line.rstrip())
                continue
            try:
                command, params = json.loads(line[7:])
                result = await execute(command, params)
                response = json.dumps({"value": result}, allow_nan=False)
            except (ValueError, TypeError, RuntimeError) as e:
                response = json.dumps({"error": str(e)})
            proc.stdin.write((response + "\n").encode())
            await proc.stdin.drain.aio()
        await proc.wait.aio()
        message = f"lab.py ended with exit code {proc.returncode}"
        if proc.returncode:
            raise RuntimeError(message)
        log(message)
    finally:
        await sandbox.terminate.aio()
