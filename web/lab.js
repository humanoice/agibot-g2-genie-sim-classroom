const $ = (id) => document.getElementById(id);
let session,
  ws,
  limits,
  held = "",
  lastPing = 0,
  pose,
  refresh,
  prevUrl;
const password = $("password");
const enter = $("enter");
function gateText(
  message,
  label = "Enter Simulation",
  busy = false,
  error = false,
) {
  enter.disabled = busy;
  enter.textContent = label;
  $("message").textContent = message;
  $("message").classList.toggle("error", error);
}

function loginPrompt() {
  password.removeAttribute("aria-invalid");
  gateText(password.value ? "Ready to sign in" : "Waiting for class password");
}

let feedbackTimer;
function reportError(message) {
  clearTimeout(feedbackTimer);
  $("feedback").textContent = message;
  feedbackTimer = setTimeout(() => ($("feedback").textContent = ""), 5000);
}
async function request(url, body, token) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = "Bearer " + token;
  const res = await fetch(url, {
    method: body ? "POST" : "GET",
    body: body && JSON.stringify(body),
    headers,
    cache: "no-store",
  });
  const data = await res.json();
  if (!res.ok)
    throw Error(
      typeof data.detail === "string"
        ? data.detail
        : JSON.stringify(data.detail),
    );
  return data;
}
async function api(path, body) {
  try {
    const data = await request(
      session.url + "/api/" + path,
      body,
      session.token,
    );
    if (data.error) throw Error(data.error);
    return data;
  } catch (e) {
    reportError(e.message);
  }
}
async function connect() {
  const files = await api("files");
  if (!files) throw Error("Could not reach the robot. Refresh to reconnect.");
  limits = files.limits;
  $("joint").replaceChildren(
    ...Object.keys(limits).map((k) => new Option(k, k)),
  );
  $("joint").value = "idx21_arm_l_joint1";
  $("joint").onchange();
  let lastError;
  $("status").textContent = "Connecting…";
  ws = new WebSocket(session.url.replace("https:", "wss:") + "/ws");
  ws.onopen = () => ws.send(session.token);
  ws.onmessage = ({ data }) => {
    if (typeof data !== "string") {
      if (prevUrl) URL.revokeObjectURL(prevUrl);
      $("view").src = prevUrl = URL.createObjectURL(data);
      return;
    }
    const s = JSON.parse(data);
    if (s.error && s.error !== lastError) reportError(s.error);
    lastError = s.error;
    pose = s.robot;
    $("status").textContent = s.busy
      ? "Working…"
      : s.ready
        ? "Live"
        : "Offline";
    $("pose").textContent = pose?.pose
      ? "XYZ  " +
        pose.pose
          .slice(0, 3)
          .map((v) => v.toFixed(2))
          .join("  ") +
        " m"
      : "";
  };
  ws.onclose = () => {
    release();
    $("status").textContent = "Disconnected";
    refresh = setTimeout(check, 2000);
  };

  $("lab").hidden = false;
  $("gate").hidden = true;
}
async function check(data) {
  clearTimeout(refresh);
  try {
    session = await request(data ? "/start" : "/session", data);
    const s = session.state;
    $("toolbar").hidden = !["ready", "starting"].includes(s);
    password.hidden = s !== "login";
    password.required = !password.hidden;
    if (s === "ready") {
      gateText("G2 is ready. Opening live view…", "Connecting…", true);
      await connect();
      return;
    }
    $("gate").hidden = false;
    $("lab").hidden = true;
    if (s === "starting") {
      gateText(
        "Loading the simulation. This can take a few minutes.",
        "Starting G2…",
        true,
      );
      refresh = setTimeout(check, 3000);
    } else if (s === "asleep") {
      gateText("Signed in · Simulation stopped");
    } else if (s === "failed") {
      gateText("G2 couldn't start. Please try again.", "Retry", false, true);
    } else {
      loginPrompt();
    }
  } catch (e) {
    $("gate").hidden = false;
    $("lab").hidden = true;
    if (e.message === "Incorrect classroom password") {
      password.hidden = false;
      password.required = true;
      password.setAttribute("aria-invalid", "true");
      password.focus();
    }
    gateText(
      e.message === "Failed to fetch"
        ? "Connection lost. Please try again."
        : e.message,
      "Try again",
      false,
      true,
    );
  }
}
password.oninput = () => {
  if (!enter.disabled) loginPrompt();
};
$("login").onsubmit = (e) => {
  e.preventDefault();
  if (enter.disabled) return;
  gateText(
    password.hidden ? "Requesting a robot…" : "Checking password…",
    "Please wait…",
    true,
  );
  check({ password: password.value });
  password.value = "";
};
$("end").onclick = async () => {
  clearTimeout(refresh);
  if (ws) {
    ws.onclose = null;
    ws.close();
  }
  await request("/stop", {});
  location.reload();
};
for (const name of ["start", "reset", "wave", "dance", "push"])
  $(name).onclick = () => api("action", { name });
$("pick").onclick = () => api("pick", {});
$("place").onclick = () => api("place", { x: 0.5, y: 0.2 });
$("joint").onchange = () => {
  const k = $("joint").value;
  const [lo, hi] = limits[k];
  $("angle").min = lo;
  $("angle").max = hi;
  $("angle").value = pose?.joints?.[k] ?? 0;
  $("angle").oninput();
};
$("angle").oninput = () =>
  ($("rad").textContent = Number($("angle").value).toFixed(2) + " rad");
$("move").onclick = () =>
  api("joints", {
    positions: { [$("joint").value]: Number($("angle").value) },
  });
for (const button of document.querySelectorAll("#grips button")) {
  const arm = button.parentElement.dataset.arm;
  const opening = Number(button.dataset.opening);
  button.onclick = () => api("gripper", { arm, opening });
}
const drive = {
  q: { side: 0.22 },
  w: { forward: 0.3 },
  e: { side: -0.22 },
  a: { turn: 0.5 },
  s: { forward: -0.3 },
  d: { turn: -0.5 },
};
function hold(k) {
  if (!held) {
    held = k;
    $(k).classList.add("held");
    api("drive", drive[k]);
  }
}
function release() {
  if (held) {
    $(held).classList.remove("held");
    held = "";
    api("drive", {});
  }
}
for (const k of Object.keys(drive)) {
  const b = document.createElement("button");
  b.textContent = k.toUpperCase();
  $("drive").append(b);
  b.id = k;
  b.onpointerdown = (e) => {
    b.setPointerCapture(e.pointerId);
    hold(k);
  };
  b.onlostpointercapture = release;
}
setInterval(() => {
  if (held) api("drive", drive[held]);
}, 150);
$("halt").onclick = () => {
  release();
  api("stop", {});
};
window.onkeydown = (e) => {
  if (
    $("lab").hidden ||
    ["TEXTAREA", "SELECT", "INPUT"].includes(e.target.tagName)
  )
    return;
  if (e.key === " ") {
    e.preventDefault();
    $("halt").click();
  }
  if (drive[e.key]) hold(e.key);
};
window.onkeyup = (e) => {
  if (held === e.key) release();
};
window.onblur = release;
let yaw = -45,
  pitch = 12,
  radius = 2.4;
const sendView = () => {
  if (ws?.readyState === 1) ws.send(JSON.stringify({ yaw, pitch, radius }));
};
$("view").onpointerdown = (e) => $("view").setPointerCapture(e.pointerId);
$("view").onpointermove = (e) => {
  if ($("view").hasPointerCapture(e.pointerId)) {
    yaw = (yaw - e.movementX * 0.4) % 360;
    pitch = Math.max(-5, Math.min(85, pitch + e.movementY * 0.4));
    sendView();
  }
};
$("view").onwheel = (e) => {
  e.preventDefault();
  radius = Math.min(8, Math.max(0.5, radius + e.deltaY * 0.003));
  sendView();
};
for (const name of ["keydown", "pointerdown", "input"])
  document.addEventListener(name, () => {
    if (!$("lab").hidden && Date.now() - lastPing > 5000) {
      lastPing = Date.now();
      api("ping", {});
    }
  });
check();
