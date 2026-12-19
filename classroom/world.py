"""Student-editable, bounded subset of scene and solver parameters."""

import math
from pathlib import Path

import yaml

DEFAULTS = {
    "gravity": 9.81,
    "friction": 1.2,
    "motor_strength": 1.0,
    "physics_hz": 100,
    "cube_mass": 0.045,
    "table": True,
}
ORIGINAL = yaml.safe_dump(DEFAULTS, sort_keys=False)
PRESETS = {
    "ice": {"friction": 0.04},
    "moon": {"gravity": 1.62},
    "weak": {"motor_strength": 0.25},
    "heavy": {"cube_mass": 0.3},
    "slow": {"physics_hz": 60},
    "floor": {"table": False},
    "original": DEFAULTS,
}
RANGES = {
    "gravity": (1, 15),
    "friction": (0.01, 3),
    "motor_strength": (0.1, 1.5),
    "physics_hz": (60, 150),
    "cube_mass": (0.02, 0.5),
}


class Invalid(ValueError):
    def __init__(self, msg, line=1):
        super().__init__(msg)
        self.line = line


def parse(text):
    if not isinstance(text, str) or len(text) > 2048:
        raise Invalid("Expected up to 2048 characters of YAML")
    result = {}
    for line, s in enumerate(text.splitlines(), 1):
        s = s.split("#", 1)[0].strip()
        if not s:
            continue
        key, _, v = s.partition(":")
        if key not in DEFAULTS or key in result:
            raise Invalid(f"Unknown or repeated field {key}", line)
        try:
            if key == "table":
                if v.strip().lower() not in ("true", "false"):
                    raise Invalid("Use true or false", line)
                value = v.strip().lower() == "true"
            else:
                lo, hi = RANGES[key]
                value = int(v) if key == "physics_hz" else float(v)
                if not math.isfinite(value) or not lo <= value <= hi:
                    raise Invalid(f"{key} must be between {lo} and {hi}", line)
        except Invalid:
            raise
        except ValueError as exc:
            raise Invalid("Expected a number", line) from exc
        result[key] = value
    if DEFAULTS.keys() - result.keys():
        raise Invalid("Missing " + ", ".join(sorted(DEFAULTS.keys() - result.keys())))
    return result


def experiment(key, text):
    if key not in PRESETS:
        raise Invalid("Unknown experiment")
    if key == "original":
        return {"text": ORIGINAL, "lines": []}
    parse(text)
    lines = text.splitlines()
    changed = []
    for i, s in enumerate(lines):
        field = s.strip().partition(":")[0]
        if field in PRESETS[key]:
            lines[i] = yaml.safe_dump({field: PRESETS[key][field]}).strip()
            if lines[i] != s:
                changed.append(i + 1)
    return {"text": "\n".join(lines) + "\n", "lines": changed}


def prepare(folder, values, share=Path("/workspace/install/share")):
    config = share / "genie_sim_bringup/config"
    scene = yaml.safe_load((config / "scene_flat_g2_sp.yaml").read_text())
    launch = yaml.safe_load((config / "launcher_newton_mjwarp.yaml").read_text())
    profile = yaml.safe_load(
        (share / "genie_sim_engine_core/config/physics_params.yaml").read_text()
    )
    # The stock pyramidal friction cone lets the block slide under sustained load.
    profile["solver"]["impratio"] = 30.0
    scene["viewer_camera"] = {"pos": [2.35, -1.85, 1.62], "lookat": [0.2, 0.09, 0.86]}
    for group, params in profile["articulation_view_runtime"].items():
        if group.startswith("arm_"):
            params["kp"] = float(params["kp"]) * values["motor_strength"]
        if group == "chassis_drive":
            params["kd"] = float(params["kd"]) * values["motor_strength"]
    scene["newton"] = {
        "solver": {"prefer": "xpbd"},
        "scene_plugin": str(Path(__file__).with_name("plugin.py").resolve()),
        "mjc_contact": {
            k: {"friction": [values["friction"], 0.005, 0.0001]}
            for k in ("floor", "robot")
        },
    }
    scene["newton"]["mjc_contact"]["gripper_pad"] = {
        "friction": [2.0, 0.01, 0.001],
        "condim": 4,
    }
    launch["genie_sim_engine"]["ros__parameters"].update(
        physics_params_file=str(folder / "physics.yaml"),
        physics_hz=float(values["physics_hz"]),
        render_hz=8.0,
    )
    for name, obj in [
        ("physics", profile),
        ("g2", scene),
        ("launcher", launch),
        ("settings", values),
    ]:
        (folder / f"{name}.yaml").write_text(yaml.safe_dump(obj, sort_keys=False))
