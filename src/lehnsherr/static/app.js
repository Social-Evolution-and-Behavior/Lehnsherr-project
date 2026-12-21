// Adapted from yoto v1.2.0-4-gbe2b686 src/yoto/live/static/app.js (simplified)
"use strict";

const el = (id) => document.getElementById(id);
let selectedSource = null;

async function jsonFetch(url, opts) {
  const res = await fetch(url, opts);
  const body = res.status === 204 ? null : await res.json().catch(() => null);
  if (!res.ok) {
    throw new Error((body && body.detail) || `${res.status} ${res.statusText}`);
  }
  return body;
}

// Whether the one error line currently shows a message that came from
// the status poll, and the last status error it rendered. Together they
// keep the poll from re-asserting one stale failure once a second for
// the rest of the process's life, and from overwriting a codec-refusal
// or busy message the operator has to read.
let errorFromStatus = false;
let lastStatusError = null;
// The recording that Stop would end, so Stop can say so before it does.
let recordingNow = null;
// Whether the running session is an experiment (Record) rather than a preview.
let experimentNow = false;

// Seconds as hh:mm:ss. Hours are not wrapped at 24: a multi-day run
// reads 52:10:04, not 04:10:04.
function hms(seconds) {
  const whole = Math.max(0, Math.floor(seconds));
  const h = Math.floor(whole / 3600);
  const m = Math.floor((whole % 3600) / 60);
  const s = whole % 60;
  return [h, m, s].map((v) => String(v).padStart(2, "0")).join(":");
}

function showError(message, fromStatus) {
  el("error").textContent = message || "";
  errorFromStatus = !!message && !!fromStatus;
}

async function loadSources(rescan) {
  const body = await jsonFetch(
    rescan ? "/api/sources/rescan" : "/api/sources",
    rescan ? { method: "POST" } : undefined
  );
  const list = el("source-list");
  list.innerHTML = "";
  for (const src of body.sources) {
    const li = document.createElement("li");
    li.textContent = src.label + (src.detail ? ` — ${src.detail}` : "");
    li.className = src.reachable ? "" : "unreachable";
    if (src.reachable) {
      li.addEventListener("click", () => {
        for (const other of list.children) other.classList.remove("selected");
        li.classList.add("selected");
        return preview(src.spec);
      });
    }
    list.appendChild(li);
  }
}

// Toggling video off must CLOSE the MJPEG response, not merely hide the
// image — the open response is what keeps the server copying and encoding.
let videoStarted = false;

function setVideo(on) {
  const img = el("video");
  videoStarted = on;
  if (on) {
    img.src = `/video.mjpg?t=${Date.now()}`;
  } else {
    img.removeAttribute("src");
  }
}


async function refreshStatus() {
  try {
    const st = await jsonFetch("/api/status");
    el("session-state").textContent = st.state;
    const rows = [
      ["fps", st.fps.toFixed(1)],
      ["ants this frame", st.ants],
      ["confirmed ants", st.confirmed],
      ["processed", st.processed],
      ["dropped", st.dropped],
      ["failed", st.failed],
      ["running for", hms(st.elapsed_s)],
    ];
    el("counters").innerHTML = rows
      .map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`)
      .join("");
    el("source-now").textContent =
      (st.source ? `Source: ${st.source}` : "") +
      (st.source ? (st.output ? ` — saving to ${st.output}` : " — not saving") : "") +
      (st.source_problem ? ` — NO FRAMES: ${st.source_problem}` : "") +
      (st.recording ? ` — Recording: ${st.recording}` : "");
    recordingNow = st.recording;
    experimentNow = st.state === "running" && !!st.experiment;
    if (!selectedSource && st.state === "running") selectedSource = st.source;
    el("rec-btn").textContent = experimentNow ? "■ Stop" : "● Record";
    if (st.error && st.error !== lastStatusError) showError(st.error, true);
    else if (!st.error && errorFromStatus) showError("");
    lastStatusError = st.error;
    if (st.state === "running" && !videoStarted && el("video-toggle").checked) setVideo(true);
  } catch (err) {
    el("session-state").textContent = "offline";
  }
}

el("rescan-btn").addEventListener("click", () =>
  loadSources(true).catch((e) => showError(e.message))
);

async function startSession(body) {
  showError("");
  try {
    await jsonFetch("/api/session/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ replace: true, ...body }),
    });
    if (el("video-toggle").checked) setVideo(true);
  } catch (err) {
    showError(err.message);
  }
  refreshStatus();
  refreshModel();
}

// Choosing a camera (or a video) shows it at once; nothing is saved.
function preview(source) {
  selectedSource = source;
  return startSession({ source, save_tracking: false });
}

el("preview-btn").addEventListener("click", () => {
  const typed = el("source-input").value.trim();
  if (!typed) return showError("Type the path of a video or folder.");
  return preview(typed);
});

el("rec-btn").addEventListener("click", async () => {
  if (experimentNow) {
    const what = recordingNow ? ` and the Motif recording ${recordingNow}` : "";
    if (!window.confirm(`Stop the experiment${what}?`)) return;
    try {
      await jsonFetch("/api/session/stop", { method: "POST" });
    } catch (err) {
      showError(err.message);
    }
    if (selectedSource) return preview(selectedSource);
    refreshStatus();
    return;
  }
  if (!selectedSource) return showError("Pick a camera first.");
  return startSession({
    source: selectedSource,
    record: true,
    name: el("rec-name").value.trim() || null,
    duration: el("rec-duration").value.trim() || null,
    codec: el("rec-codec").value.trim() || null,
    save_tracking: el("save-tracking").checked,
    output_dir: el("output-dir").value.trim() || null,
  });
});

el("video-toggle").addEventListener("change", (e) => setVideo(e.target.checked));

async function pushView() {
  await jsonFetch("/api/view", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      show_tracks: el("overlay-tracks").checked,
      show_unconfirmed: el("overlay-unconfirmed").checked,
      show_zone: el("overlay-zone").checked,
    }),
  });
}

for (const id of ["overlay-tracks", "overlay-unconfirmed", "overlay-zone"]) {
  el(id).addEventListener("change", () =>
    pushView().catch((e) => showError(e.message))
  );
}

// -- model ------------------------------------------------------------------

function applyModel(m) {
  const s = m.settings;
  const focused = document.activeElement;
  if (s) {
    if (el("model-path") !== focused) el("model-path").value = s.path;
    if (el("model-conf") !== focused) el("model-conf").value = s.conf;
    if (el("model-imgsz") !== focused) el("model-imgsz").value = s.imgsz;
    if (el("model-device") !== focused) el("model-device").value = s.device;
  }
  el("model-info").textContent = m.error
    ? `Not loaded: ${m.error}`
    : m.classes
    ? `Loaded on ${m.device}: ${m.classes.length} classes (${m.classes.join(", ")})`
    : "No model loaded.";
  for (const id of ["model-path", "model-conf", "model-imgsz", "model-device",
                    "model-browse-btn", "model-load-btn"]) {
    el(id).disabled = !!m.locked;
  }
}

async function refreshModel() {
  applyModel(await jsonFetch("/api/model"));
}

async function loadModel() {
  showError("");
  try {
    applyModel(await jsonFetch("/api/model", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        path: el("model-path").value.trim(),
        conf: Number(el("model-conf").value),
        imgsz: Number(el("model-imgsz").value),
        device: el("model-device").value,
      }),
    }));
  } catch (err) {
    showError(err.message);
    refreshModel().catch(() => {});
  }
}

el("model-load-btn").addEventListener("click", loadModel);
el("model-browse-btn").addEventListener("click", async () => {
  const path = await pickFile("model-path", "open", "Choose the OBB model (.pt)");
  if (path) loadModel();
});

el("snapshot-btn").addEventListener("click", () => {
  window.open(`/api/snapshot.png?t=${Date.now()}`, "_blank");
});

// Fullscreen the video and its overlay, not the whole page.
el("fullscreen-btn").addEventListener("click", () => {
  const wrap = el("video-wrap");
  // Prefixed names are still what Safari and older WebKit expose, and a
  // missing one must not throw and kill every handler after this.
  const exit =
    document.exitFullscreen ||
    document.webkitExitFullscreen ||
    document.msExitFullscreen;
  const already =
    document.fullscreenElement || document.webkitFullscreenElement;
  if (already) {
    if (exit) exit.call(document);
    return;
  }
  const request =
    wrap.requestFullscreen ||
    wrap.webkitRequestFullscreen ||
    wrap.msRequestFullscreen;
  if (!request) {
    showError("This browser will not let the page go fullscreen.");
    return;
  }
  // Returns a promise in every modern browser; a rejection means the
  // user dismissed the prompt, which is not an error worth shouting
  // about, but a silent rejection would log an unhandled promise.
  Promise.resolve(request.call(wrap)).catch(() => {});
});

async function pickFile(inputId, mode, title) {
  const typed = el(inputId).value.trim();
  let body;
  try {
    body = await jsonFetch("/api/files/dialog", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: typed || null, mode, title }),
    });
  } catch (err) {
    if (typed) return typed;
    showError(`${err.message} Type the file path in the box.`);
    return null;
  }
  if (body.cancelled) return null;
  el(inputId).value = body.path;
  return body.path;
}


const ALERT_FIELDS = {
  "alert-channel": ["channel", "text"],
  "alert-dwell": ["dwell_s", "number"],
  "alert-rearm": ["rearm", "text"],
  "alert-rearm-empty": ["rearm_empty_s", "number"],
  "alert-rearm-box-conf": ["rearm_box_conf", "number"],
};
let alertImageSize = null;
// null when not drawing, else {shape, points} in full-resolution pixels.
let alertDrawing = null;
// The alert zones the server holds (one combined ROI).
let alertZones = [];

function alertJson(url, method, body) {
  return jsonFetch(url, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

// One row per alert zone, with a × that deletes only that zone.  The
// mouse on a row draws that zone thicker on the view.
function renderZoneList() {
  const list = el("alert-zones");
  list.innerHTML = "";
  alertZones.forEach((z, i) => {
    const li = document.createElement("li");
    li.dataset.index = String(i);
    li.appendChild(document.createTextNode(`Zone ${i + 1} — ${z.shape} `));
    const del = document.createElement("button");
    del.type = "button";
    del.className = "zone-del";
    del.dataset.index = String(i);
    del.title = `Delete zone ${i + 1}`;
    del.textContent = "×";
    del.addEventListener("click", () =>
      alertAct(alertJson(`/api/alert/zones/${i}`, "DELETE"))
    );
    li.addEventListener("mouseenter", () => highlightZone(i));
    li.addEventListener("mouseleave", () => highlightZone(null));
    li.appendChild(del);
    list.appendChild(li);
  });
}

function highlightZone(index) {
  return alertJson("/api/view", "PUT", { highlight_zone: index }).catch(() => {});
}

function applyAlert(body) {
  alertImageSize = body.image_size || null;
  alertZones = body.zones || [];
  renderZoneList();
  const s = body.settings;
  const focused = document.activeElement;
  if (el("alert-enabled") !== focused) el("alert-enabled").checked = !!s.enabled;
  for (const [id, [key]] of Object.entries(ALERT_FIELDS)) {
    // The field under the cursor is left alone: a poll must not retype
    // an edit in progress.
    if (el(id) !== focused) el(id).value = s[key] === null ? "" : String(s[key]);
  }
  el("area-state").textContent = body.track_zone
    ? body.track_zone.shape
    : "whole frame";
  const badge = el("alert-state");
  badge.textContent =
    body.state +
    (alertZones.length > 1 ? ` (${alertZones.length} zones)` : "") +
    (body.replay ? " (replay)" : "");
  badge.className = body.state === "fired" ? "badge fired" : "badge";
  const sl = body.slack;
  el("alert-slack").textContent =
    `Slack: ${sl.state}` +
    (sl.problem ? ` — ${sl.problem}` : "") +
    ` — sent ${sl.sent}, failed ${sl.failed}, pending ${sl.pending}` +
    (sl.last_error ? ` — last error: ${sl.last_error}` : "");
  const list = el("alert-events");
  list.innerHTML = "";
  for (const t of body.timers) {
    const li = document.createElement("li");
    li.textContent = `ant ${t.track}: ${t.seconds.toFixed(1)} s in zone`;
    list.appendChild(li);
  }
  for (const ev of body.events.slice(-20).reverse()) {
    const li = document.createElement("li");
    if (ev.event === "fire") {
      li.textContent =
        `${ev.utc} — ant (track ${ev.track}) entered, ${ev.seconds} s in zone, ` +
        `frame ${ev.frame} — Slack: ${ev.slack}`;
    } else if (ev.event === "rearm") {
      li.textContent = `${ev.utc} — re-armed` +
        (ev.frame === null || ev.frame === undefined ? "" : `, frame ${ev.frame}`);
    } else {
      li.textContent = `${ev.utc} — ${ev.message || ev.event}`;
    }
    list.appendChild(li);
  }
}

async function refreshAlert() {
  applyAlert(await jsonFetch("/api/alert"));
}

function alertAct(promise) {
  return promise
    .then((body) => {
      showError("");
      applyAlert(body);
    })
    .catch((e) => showError(e.message));
}

el("alert-enabled").addEventListener("change", () =>
  alertAct(alertJson("/api/alert", "PUT", { enabled: el("alert-enabled").checked }))
);
for (const [id, [key, kind]] of Object.entries(ALERT_FIELDS)) {
  el(id).addEventListener("change", () => {
    const raw = el(id).value;
    if (kind === "number" && (raw.trim() === "" || Number.isNaN(Number(raw)))) {
      showError(`${key}: "${raw}" is not a number.`);
      refreshAlert().catch(() => {});
      return;
    }
    const value = kind === "number" ? Number(raw) : raw;
    alertAct(alertJson("/api/alert", "PUT", { [key]: value })).then(() =>
      refreshAlert().catch(() => {})
    );
  });
}

// Fewest points each shape needs; an ellipse is fitted through points
// clicked around its edge, so four fix an upright one exactly.
const SHAPE_MIN = { rect: 2, ellipse: 4, polygon: 3 };

function drawingHint(state) {
  if (!state) return "";
  const n = state.points.length;
  if (state.shape === "rect") return n ? "click the opposite corner" : "click a corner";
  const need = SHAPE_MIN[state.shape];
  const what = state.shape === "ellipse" ? "points around the edge" : "corners";
  return n >= need
    ? `${n} ${what} — click more or press Finish shape`
    : `click ${what} (${n} of at least ${need})`;
}

// The two zones drawn on the picture, each from its own panel.
const TARGETS = {
  alert: { url: "/api/alert/zones", word: "zone", add: true },
  area: { url: "/api/area/zone", word: "area" },
};

function setDrawing(state) {
  alertDrawing = state;
  el("video").classList.remove("drawing");
  if (state) el("video").classList.add("drawing");
  for (const [target, t] of Object.entries(TARGETS)) {
    const mine = state && state.target === target;
    el(`${target}-draw-btn`).textContent = mine
      ? "Cancel drawing"
      : `${t.add ? "Add" : "Draw"} ${t.word}`;
    el(`${target}-drawing`).textContent = mine ? drawingHint(state) : "";
  }
  renderOverlay();
}

function finishZone() {
  const zone = { shape: alertDrawing.shape, points: alertDrawing.points };
  const t = TARGETS[alertDrawing.target];
  setDrawing(null);
  // Alert zones are a list (one combined ROI): a new shape is added to it.
  const body = t.add ? { zones: alertZones.concat([zone]) } : { zone };
  return alertAct(alertJson(t.url, "PUT", body));
}

for (const [target, t] of Object.entries(TARGETS)) {
  el(`${target}-draw-btn`).addEventListener("click", () => {
    const mine = alertDrawing && alertDrawing.target === target;
    if (alertDrawing) setDrawing(null);
    if (mine) return;
    if (!alertImageSize) {
      showError(`Start a session first to draw the ${t.word}`);
      return;
    }
    showError("");
    setDrawing({ target, shape: el(`${target}-shape`).value, points: [], hover: null });
  });

  el(`${target}-close-btn`).addEventListener("click", () => {
    const d = alertDrawing;
    if (!d || d.target !== target || d.shape === "rect") {
      showError(`Choose an ellipse or a polygon and press Draw ${t.word} first.`);
      return;
    }
    const need = SHAPE_MIN[d.shape];
    if (d.points.length < need) {
      const article = d.shape === "ellipse" ? "An" : "A";
      showError(`${article} ${d.shape} needs at least ${need} points.`);
      return;
    }
    finishZone();
  });

  el(`${target}-clear-btn`).addEventListener("click", () => {
    setDrawing(null);
    return alertAct(alertJson(t.url, "PUT", t.add ? { zones: null } : { zone: null }));
  });
}

// The picture inside the <img> box. Normally they coincide, but in
// fullscreen the stream is shown with object-fit: contain, so a picture
// of another shape than the screen has bars on two sides.
function pictureRect(img) {
  const boxW = img.clientWidth;
  const boxH = img.clientHeight;
  const ratio = alertImageSize[0] / alertImageSize[1];
  if (boxW / boxH > ratio) {
    const w = boxH * ratio;
    return { x: (boxW - w) / 2, y: 0, w, h: boxH };
  }
  const h = boxW / ratio;
  return { x: 0, y: (boxH - h) / 2, w: boxW, h };
}

// A mouse event as full-resolution image pixels, or null off the picture.
function imagePoint(e) {
  const img = el("video");
  if (!img.clientWidth || !img.clientHeight) return null;
  const pic = pictureRect(img);
  const fx = (e.offsetX - pic.x) / pic.w;
  const fy = (e.offsetY - pic.y) / pic.h;
  if (fx < 0 || fx > 1 || fy < 0 || fy > 1) return null; // a click on a bar
  return [fx * alertImageSize[0], fy * alertImageSize[1]];
}

// Draws the clicks over the picture while a zone is being drawn: a dot
// per click, the outline so far, and a line to the cursor. The server
// draws the finished zone into the stream itself.
function renderOverlay() {
  const svg = el("zone-overlay");
  if (!alertDrawing || !alertImageSize) {
    svg.innerHTML = "";
    return;
  }
  const [w, h] = alertImageSize;
  svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
  const r = Math.max(w, h) / 160;
  const stroke = 'vector-effect="non-scaling-stroke" stroke-width="2"';
  const pts = alertDrawing.points.slice();
  const hover = alertDrawing.hover;
  let shapes = "";
  if (alertDrawing.shape === "rect" && pts.length === 1 && hover) {
    const [x0, y0] = pts[0];
    shapes =
      `<rect class="edge" ${stroke} x="${Math.min(x0, hover[0])}" ` +
      `y="${Math.min(y0, hover[1])}" width="${Math.abs(hover[0] - x0)}" ` +
      `height="${Math.abs(hover[1] - y0)}"/>`;
  } else if (pts.length) {
    // An ellipse is fitted through its points, so a line to the cursor
    // would only add a spike; the other shapes show where the next
    // corner would go.
    const line = hover && alertDrawing.shape !== "ellipse" ? pts.concat([hover]) : pts;
    // An ellipse's points are on its edge, not corners: join them in
    // angle order around their centre so the sketch reads as a loop.
    if (alertDrawing.shape === "ellipse" && line.length > 2) {
      const cx = line.reduce((a, p) => a + p[0], 0) / line.length;
      const cy = line.reduce((a, p) => a + p[1], 0) / line.length;
      line.sort(
        (a, b) => Math.atan2(a[1] - cy, a[0] - cx) - Math.atan2(b[1] - cy, b[0] - cx)
      );
    }
    const tag = alertDrawing.shape === "rect" ? "polyline" : "polygon";
    shapes =
      `<${tag} class="edge" ${stroke} points="` +
      line.map((p) => `${p[0]},${p[1]}`).join(" ") + '"/>';
  }
  const dots = pts
    .map((p) => `<circle class="pt" ${stroke} cx="${p[0]}" cy="${p[1]}" r="${r}"/>`)
    .join("");
  svg.innerHTML = shapes + dots;
}

el("video").addEventListener("click", (e) => {
  if (!alertDrawing || !alertImageSize) return;
  const point = imagePoint(e);
  if (!point) return;
  alertDrawing.points.push(point);
  if (alertDrawing.shape === "rect" && alertDrawing.points.length === 2) {
    finishZone();
    return;
  }
  el(`${alertDrawing.target}-drawing`).textContent = drawingHint(alertDrawing);
  renderOverlay();
});

el("video").addEventListener("mousemove", (e) => {
  if (!alertDrawing || !alertImageSize) return;
  alertDrawing.hover = imagePoint(e);
  renderOverlay();
});

el("video").addEventListener("mouseleave", () => {
  if (!alertDrawing) return;
  alertDrawing.hover = null;
  renderOverlay();
});

el("alert-rearm-btn").addEventListener("click", () =>
  alertAct(alertJson("/api/alert/rearm", "POST"))
);
for (const [target, what] of [["alert", "zone alert"], ["area", "tracking area"]]) {
  for (const verb of ["save", "load"]) {
    el(`${target}-${verb}-btn`).addEventListener("click", async () => {
      const path = await pickFile(
        `${target}-file`,
        verb === "save" ? "save" : "open",
        verb === "save" ? `Save the ${what}` : `Load a ${what}`
      );
      if (!path) return;
      return alertAct(alertJson(`/api/${target}/${verb}`, "POST", { path }));
    });
  }
}

refreshAlert().catch(() => {});

loadSources(false).catch((e) => showError(e.message));
refreshModel().catch(() => {});
refreshStatus();
setInterval(refreshStatus, 1000);
setInterval(() => refreshAlert().catch(() => {}), 1000);
