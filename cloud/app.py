"""Deploy with MODAL_PROFILE=sitthaveet uv run modal deploy -m cloud.app."""

import modal

from cloud.image import FASTAPI, cache, worker_image

app = modal.App("agibot-g2-genie-sim-classroom")
db = modal.Dict.from_name("g2-classroom-sessions", create_if_missing=True)
LIMIT = 15


@app.function(
    image=worker_image(),
    volumes={"/cache": cache.read_only()},
    gpu="L40S",
    cpu=4,
    memory=24576,
    timeout=5400,
    max_containers=LIMIT,
    single_use_containers=True,
    retries=0,
)
async def robot(job: str, token: str):
    from cloud.worker import serve

    await serve(job, token, db)


web = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(FASTAPI)
    .add_local_dir("web", "/root/web", copy=True)
    .add_local_file(
        "public/logo/logo_white_bg.jpg",
        "/root/public/logo/logo_white_bg.jpg",
        copy=True,
    )
    .add_local_python_source("cloud", copy=True)
)


@app.function(
    image=web,
    cpu=0.25,
    memory=512,
    max_containers=1,
    scaledown_window=300,
    secrets=[modal.Secret.from_name("g2-classroom")],
)
@modal.concurrent(max_inputs=40)
@modal.asgi_app()
def gateway():
    from cloud.gateway import gateway_api

    return gateway_api(db, robot, LIMIT)
