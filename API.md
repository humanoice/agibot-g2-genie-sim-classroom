# Frontend contract

Serve the browser frontend on the gateway origin or proxy its three session routes through your web server. Gateway cookies are secure, HTTP-only and same-site. Do not put the class password in a frontend bundle. Each robot has a separate temporary HTTPS origin. Keep its bearer token in memory.

## Session

| Gateway request | Response |
|---|---|
| `GET /session` | Current state for this browser |
| `POST /start` with `{"password":"…"}` | Start a worker or resume the existing session. Send `{}` to wake a remembered browser. |
| `POST /stop` with `{}` | Shut down the worker and release the slot. |

Poll `/session` every three seconds while `state` is `starting`. Other states are `login`, `ready`, `failed` and `asleep`. A ready response contains `url`, `token` and Unix expiry `end` in seconds. Reopen the gateway after a disconnect. Authentication lasts 12 hours. A full classroom returns HTTP 503. Wrong passwords return 401, with 429 after 20 attempts in ten minutes.

## Robot

The worker exposes OpenAPI at `{url}/docs`. Send `Authorization: Bearer <token>` to every lab endpoint. POST requests use JSON. Angles are radians, distances metres and times seconds. All operations are scoped to this worker.

| Request | Example body or result |
|---|---|
| GET /api/status?since=0 | `robot`, `busy`, `ready`, `running`, `idle_left`, `error`, new console `lines` and cursor `next` |
| GET /api/files | Current `yaml`, starter or last `py`, `experiments`, joint `limits` |
| GET /api/original | Original world in `text` |
| POST /api/action | `{"name":"wave"}` or start, dance, push, reset, stop |
| POST /api/drive | `{"forward":0.3,"side":0,"turn":0}` in m/s and rad/s. Send every 150 ms and send zeros on release. |
| POST /api/joints | `{"positions":{"idx21_arm_l_joint1":0.2}}` |
| POST /api/gripper | `{"arm":"right","opening":0.75}` where 1 opens fully |
| POST /api/pick | `{}` for the cube with the left arm |
| POST /api/place | `{"x":0.5,"y":0.2}` in the world frame |
| POST /api/experiment | `{"key":"ice","text":"…"}` returns edited text and one-based changed lines |
| POST /api/apply | `{"text":"…"}` validates YAML and restarts the simulator |
| POST /api/run | `{"text":"import robot\nrobot.wave()"}` |
| POST /api/stop | `{}` cancels current motion or script, keeping the worker |
| POST /api/ping | `{}` on user activity only. Passive viewers time out. |

A scheduled action returns `{"ok":true}` on acceptance. Observe `busy` until false and check `error` and console lines. A conflicting operation returns 409. Invalid command parameters return 422. YAML errors include `error` and a one-based `line`. The world accepts one scalar per line. Preserve all fields returned by `/api/original`.

## Live view

Connect directly to the worker over WSS. The **first client text message** must be the bare token within five seconds. Binary messages are JPEG frames. Text messages are incremental JSON status, including measured `robot.joints`, `robot.pose` (odometry XYZ and quaternion XYZW), `robot.cube` (world XYZ or null) and `robot.sim_time`. Send a JSON camera message with yaw and pitch in degrees and radius in metres.

```js
const {url, token} = await fetch('/session').then(r => r.json())
const socket = new WebSocket(url.replace('https:', 'wss:') + '/ws')
socket.onopen = () => socket.send(token)
socket.onmessage = ({data}) => {
  if (typeof data === 'string') console.log(JSON.parse(data))
  else showJpeg(data)
}
function orbit() {
  socket.send(JSON.stringify({yaw: -45, pitch: 12, radius: 2.4}))
}
```
