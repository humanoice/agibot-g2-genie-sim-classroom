import os
from pathlib import Path

import modal

SOURCE = "ae14ebbae2ddaef81ad304ae8ec702c56c105a95"
MODEL = "fb6de335f6a293605204a17608cf0b22b1fef6de"
BASE = "yonhdee/genie_sim@sha256:586f509cb924b02dc2fbdeacad0c0c8ce547e09c1e4625b4f14e3f429aac4ad5"
ROOT = Path(".cache/upstream")
FASTAPI = "fastapi==0.168.3"
ROS = ROOT / "source/geniesim_ros/src/ros_ws/src"
BUILD = """env -u PYTHONPATH bash -ec 'source /opt/ros/jazzy/setup.bash
cd /workspace
export MAKEFLAGS=-j3
colcon build --merge-install --base-paths src --cmake-args -DBUILD_TESTING=OFF -DGENIE_SIM_RENDER_BUILD_OVRTX=OFF -DCMAKE_BUILD_TYPE=Release -DPython3_EXECUTABLE=/usr/bin/python3 --packages-select """


def simulation_image():
    image = (
        modal.Image.from_registry(
            BASE,
            add_python="3.12",
            setup_dockerfile_commands=["USER root", "ENTRYPOINT []"],
        )
        .env(
            {
                "ACCEPT_EULA": "Y",
                "OMNI_KIT_ACCEPT_EULA": "Y",
                "NVIDIA_DRIVER_CAPABILITIES": "all",
            }
        )
        .run_commands(
            "apt-get update && apt-get install -y --no-install-recommends xvfb xauth mesa-utils libgl1-mesa-dri && rm -rf /var/lib/apt/lists/*",
            "env -u PYTHONPATH /usr/bin/python3 -c 'import newton,mujoco,warp; print(newton.__version__,mujoco.__version__)'",
        )
    )
    packages = "genie_sim_common genie_sim_engine_core genie_sim_engine_newton genie_sim_bringup genie_sim_engine_isaacsim genie_sim_robot_model genie_sim_render"
    image = image.add_local_dir(
        ROS, "/workspace/src", copy=True, ignore=["**/.git", "**/__pycache__/**"]
    )
    return image.run_commands(BUILD.replace("\n", "; ") + packages + "'")


def worker_image():
    if not modal.is_local():
        return None
    base = (
        modal.Image.from_id(os.environ["G2_IMAGE"])
        if os.getenv("G2_IMAGE")
        else simulation_image()
    )
    return (
        base.pip_install(
            "numpy==2.3.5",
            "scipy==1.18.1",
            "PyYAML==6.0.5",
            FASTAPI,
            "uvicorn[standard]==0.58.0",
            "pillow==13.0.0",
        )
        .env({"NVIDIA_DRIVER_CAPABILITIES": "all"})
        .add_local_python_source("classroom", "cloud", copy=True)
    )


cache = modal.Volume.from_name("g2-classroom-ae14ebba", create_if_missing=True)
