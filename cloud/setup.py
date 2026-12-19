"""Fetch pinned public upstream dependencies, never upload the repository root."""

import os
import subprocess

from cloud.image import MODEL, ROOT, ROS, SOURCE


def setup():
    ROOT.mkdir(parents=True, exist_ok=True)

    def git(*args, cwd=ROOT):
        return subprocess.check_output(
            ["git", *args],
            cwd=cwd,
            env={**os.environ, "GIT_LFS_SKIP_SMUDGE": "1"},
            text=True,
        ).strip()

    if not (ROOT / ".git").exists():
        git("init", "-q")
        git("remote", "add", "origin", "https://github.com/AgibotTech/genie_sim.git")
    if not (ROS / "genie_sim_bringup").exists():
        git("config", "remote.origin.promisor", "true")
        git("config", "remote.origin.partialclonefilter", "blob:none")
        git("fetch", "--depth=1", "--filter=blob:none", "origin", SOURCE)
        git("sparse-checkout", "set", "source/geniesim_ros")
        git("checkout", "--detach", SOURCE)
    model = ROS / "genie_sim_robot_model"
    if not (model / "package.xml").exists():
        git(
            "-c",
            "url.https://github.com/.insteadOf=git@github.com:",
            "submodule",
            "update",
            "--init",
            "--depth",
            "1",
            str(model.relative_to(ROOT)),
        )
    for path, pin in [(ROOT, SOURCE), (model, MODEL)]:
        if git("rev-parse", "HEAD", cwd=path) != pin or git(
            "status", "--porcelain", cwd=path
        ):
            raise RuntimeError(
                f"Unexpected local checkout in {path}. Move it aside and repeat setup."
            )
    print("Ready", SOURCE, MODEL)


if __name__ == "__main__":
    setup()
