# AGIBOT G2 · Genie Sim Classroom

[Open the G2 classroom](https://sitthaveet--agibot-g2-genie-sim-classroom-gateway.us-east.modal.run/)

Give each student a simulated G2 in a browser. The gateway authenticates the class and assigns each browser its own GPU worker. Students can drive the base, move the arms, run Python, and experiment with the physics of a grasp. No student-side install is required.

![A live simulator frame of G2 lifting the cube](docs/g2-lift.jpg)

The browser lab at `/` follows [Humanoice's design system](DESIGN.md). Type the classroom password and click **Enter Simulation** or press Enter. The status line shows when G2 is starting and the live view opens automatically. The interface is in English. The gateway serves the [logo](public/logo/logo_white_bg.jpg) and [fonts and licenses](web/fonts) locally. See [the frontend contract](API.md) to connect another client.

## Instructor setup

Install [uv](https://docs.astral.sh/uv/) and Git. Run commands from this directory. Use a configured Modal profile. The Makefile defaults to `sitthaveet`. An existing shell override takes precedence. Do not commit credentials.

```sh
export MODAL_PROFILE=sitthaveet
make setup       # Python 3.12, locked dependencies and pinned Genie Sim checkout
make test        # local tests including G2 kinematics
make password    # once per workspace, creates the g2-classroom Modal Secret
make smoke       # one paid L40S, real Genie Sim, writes images under .cache
make deploy      # prints the gateway URL
```

The password is generated in the ignored local file `.env.classroom`. The provisioning command refuses to overwrite an existing Modal Secret. Give students the gateway URL and the class password. Keep the Modal credentials private.

To rotate the password, edit `CLASSROOM_PASSWORD` in `.env.classroom`, then run the following commands. Remembered browsers must sign in again. For an immediate cutoff, end any active GPU sessions with `make kick` first.

```sh
uv run modal secret create g2-classroom --from-dotenv .env.classroom --force
make deploy
```

```sh
make sessions
make kick SESSION=abc123    # unique prefix from make sessions
make kick SESSION=all       # end every active classroom session
```

On this pilot, two workers started together in about a minute with a warm model cache. A cold build can take several minutes. The viewer targets 8 frames per second. The physics clock may run slower than wall time.

The classroom admits **up to 15 sessions**, including those still starting. Each simulation requests one L40S GPU, 4 CPU cores and 24 GiB of RAM. With a workspace quota of 10 GPUs, at most 10 simulations can run at once. The rest wait for a free GPU.

Adjust `LIMIT` in `cloud/app.py` before deploying to a larger class. Check [Modal pricing](https://modal.com/pricing) and workspace GPU limits first. The classroom stops a worker after three minutes without interaction, or 90 minutes total. Active operations keep it awake. End session stops billing for that worker once it exits. The gateway scales to zero. The model and compiled CUDA kernels are cached on the `g2-classroom-ae14ebba` Volume by the smoke test. Student workers mount it read-only and copy into private storage. Use a fresh cache name after changing the upstream pins.

## First lesson

1. Sign in and wait for **Live**. Drag the view to orbit and scroll to zoom. The controls sit beside the video on desktop. On phones, scroll the controls below the video.
2. In **Drive**, try **Wave**. In **Joint control**, choose a joint, set the angle in radians and press **Move**. In **Grippers**, open and close each hand separately.
3. Choose **Reset** and wait for **Live**. Try **Pick cube**, then **Place**. The cube is 50 mm wide. The controller uses its known position, inverse kinematics and gripper contacts. It checks the measured lift and placement.
4. Hold W/S for forward/back, A/D to turn or Q/E to move sideways. Space or **Stop** brakes the base. Drive commands also expire automatically. Reset before picking again.

## Python and world experiments via the API

The browser focuses on manual controls. A custom frontend can use the [API](API.md) to submit Python with `POST /api/run` or preview and apply world settings with `POST /api/experiment` and `POST /api/apply`. Try **floor** for space to drive, **ice** for friction, **moon** for gravity, **weak** for motor response, **heavy** for cube mass or **slow** for physics frequency.

```python
import robot

robot.start()
robot.wave()
robot.pick("cube")
print(robot.status()["cube"])
robot.place(x=0.50, y=0.20)
```

Use `robot.drive(0.3, seconds=2)`, `back`, `turn("left")`, `side("right")`, `wait`, `stop`, `push`, `dance` and `reset` to explore. Use `robot.joints({"idx21_arm_l_joint1": 0.2})` or `robot.gripper("left", 1)` for individual control. See [robot.py](classroom/robot.py) for all signatures. Each run gets a fresh CPU sandbox with networking disabled, no application secrets, a three-minute lifetime, and bounded output. Its requests go through the same command validation as the controls.

## How it works

```text
Browser  ── HTTPS ──► Modal gateway ──► isolated worker per browser
   └───── HTTPS + WebSocket ──────────► FastAPI lab
                                           ├── sandboxed Python
                                           └── ROS 2 Jazzy
                                                ├── /joint_command, /cmd_4ws
                                                ├── /joint_states, /odom
                                                └── Genie Sim → Newton → MuJoCo Warp
```

[Genie Sim](https://github.com/AgibotTech/genie_sim/tree/ae14ebbae2ddaef81ad304ae8ec702c56c105a95/source/geniesim_ros) supplies the ROS engine, model assembly and simulation. Its [4.0 runtime line](https://github.com/AgibotTech/genie_sim/blob/ae14ebbae2ddaef81ad304ae8ec702c56c105a95/docker/README.md) uses package version 3.6.0. Isaac Sim 6.2 converts the G2 URDF to USD. The running physics engine is standalone Newton with the MuJoCo Warp rigid solver. The scene plugin registers the required particle preference but creates only rigid bodies.

The classroom starts from `scene_flat_g2_sp` and `launcher_newton_mjwarp`. It adds the table and cube, steering math, joint trajectories, experiment settings and browser transport. Follow a request from [api.py](classroom/api.py) through [engine.py](classroom/engine.py) and [bridge.py](classroom/bridge.py). [plugin.py](classroom/plugin.py) runs inside Genie Sim. Only the server selects executable plugins.

The [RoboParty classroom](https://github.com/humanoice/roboparty-mujoco-classroom) inspired the lesson workflow. G2 uses four steerable wheels and two Swiftpickers. Gestures are classroom trajectories. The world editor accepts six validated YAML fields. The API uses SI units.

Upstream dependencies remain outside Git. Review [AGIBOT's robot model and third-party notices](https://github.com/AgibotTech/genie_sim_robot_model/tree/fb6de335f6a293605204a17608cf0b22b1fef6de), [Genie Sim's license](https://github.com/AgibotTech/genie_sim/blob/ae14ebbae2ddaef81ad304ae8ec702c56c105a95/LICENSE), and [NVIDIA's Isaac Sim terms](https://docs.isaacsim.omniverse.nvidia.com/6.2.0/installation/install_faq.html) before use. The instructor image enables Isaac Sim's EULA flags.

To run the paid two-student check on the deployed pilot, run `uv run python -m cloud.verify "$GATEWAY_URL"` from the instructor machine with the gateway URL set. It opens two workers, verifies separate access tokens and live video, runs and stops student Python, applies the floor experiment, resets and checks idle shutdown. It ends only its own sessions.

For a one-student browser check with Google Chrome installed, run `uv run --with playwright python tests/browser.py "$GATEWAY_URL"`. This also uses a paid GPU. It signs in, checks video, exercises wave, pick-and-place and joint control, tests both grippers at phone width, and ends the session. Inspect `.cache/lab.png` for the browser view.
