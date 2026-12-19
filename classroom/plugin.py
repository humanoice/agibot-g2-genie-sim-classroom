"""Trusted Genie Sim scene plugin. No student Python runs in this process."""

import json
import os
import time
from pathlib import Path

import newton
import numpy as np
import warp as wp
import yaml
from PIL import Image

ROOT = Path(os.environ["G2_SESSION"])


def write(name, data):
    tmp = ROOT / (name + ".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(ROOT / name)


class ScenePlugin:
    def __init__(self):
        self.values = yaml.safe_load((ROOT / "settings.yaml").read_text())
        self.cube = None
        self.last = 0
        self.streaming = False

    def on_build(self, builder, ctx):
        if not self.values["table"]:
            return

        def pose(x, y, z):
            return wp.transform(wp.vec3(x, y, z), wp.quat_identity())

        builder.add_shape_box(
            -1,
            xform=pose(0.57, 0.276, 0.80),
            hx=0.18,
            hy=0.21,
            hz=0.02,
            color=(0.45, 0.27, 0.15),
            label="desk",
        )
        for x in (0.43, 0.71):
            for y in (0.11, 0.44):
                builder.add_shape_box(
                    -1,
                    xform=pose(x, y, 0.39),
                    hx=0.015,
                    hy=0.015,
                    hz=0.39,
                    color=(0.18, 0.21, 0.27),
                )
        self.cube = builder.add_body(xform=pose(0.54, 0.32, 0.847), label="cube")
        cfg = newton.ModelBuilder.ShapeConfig(
            density=self.values["cube_mass"] / 0.05**3, gap=0.0
        )
        builder.add_shape_box(
            self.cube,
            hx=0.025,
            hy=0.025,
            hz=0.025,
            cfg=cfg,
            color=(1.0, 0.18, 0.035),
            label="block",
        )

    def on_model_ready(self, model, ctx):
        model.gravity.fill_(wp.vec3(0.0, 0.0, -float(self.values["gravity"])))
        self.root_dof = next(
            int(start)
            for start, kind in zip(
                model.joint_qd_start.numpy(), model.joint_type.numpy()
            )
            if int(kind) == int(newton.JointType.FREE)
        )

    def on_post_step(self, state, sim_time, dt, ctx):
        now = time.monotonic()
        if now - self.last < 0.045:
            return
        self.last = now
        if (ROOT / "push").exists():
            (ROOT / "push").unlink(missing_ok=True)
            qd = state.joint_qd.numpy().copy()
            qd[self.root_dof + 1] += 0.65
            state.joint_qd.assign(qd)
        cube = (
            state.body_q.numpy()[self.cube, :3].tolist()
            if self.cube is not None
            else None
        )
        write("scene.json", {"cube": cube, "sim_time": sim_time})

    def on_render(self, viewer, state, sim_time, ctx):
        if self.streaming:
            return
        self.streaming = True
        viewer.renderer.draw_shadows = False
        viewer.renderer.window.set_size(768, 432)
        print(
            "GL backend",
            viewer.renderer.window.context.get_info().get_renderer(),
            flush=True,
        )
        end_frame = viewer.end_frame

        def capture():
            if (ROOT / "camera.json").exists():
                eye, target = json.loads((ROOT / "camera.json").read_text())
                viewer.camera.pos = viewer.camera._as_vec3(eye)
                viewer.camera.look_at(tuple(target))
            end_frame()
            rgb = np.asarray(viewer.get_frame(render_ui=False).numpy())
            image = Image.fromarray(rgb)
            image.thumbnail((896, 504))
            image.save(ROOT / "tmp.jpg", quality=78)
            (ROOT / "tmp.jpg").replace(ROOT / "frame.jpg")

        viewer.end_frame = capture
