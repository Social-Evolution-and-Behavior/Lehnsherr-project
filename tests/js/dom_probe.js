// Adapted from yoto v1.2.0-4-gbe2b686 tests/js/dom_probe.js
// Minimal DOM shim: enough to execute app.js and click a control.
const fs = require("fs");
const path = require("path");
const STATIC = process.argv[2];
const CLICK = process.argv[3];
// "fail" makes the native folder dialog unavailable, the way a
// headless server or a remote browser does, so the page's fallback
// to its own folder listing is exercised.
const DIALOG = process.argv[4] || "ok";
// "recording" reports a rolling recording with a known elapsed time,
// so the page's clock can be checked rather than assumed.
const STATUS = process.argv[5] || "idle";
// "zone" makes the probe click the video twice after the control, at
// offsets that must map to full-resolution pixels (client 400x200 shown,
// 1600x800 real).  "zonefs" is the same picture letterboxed in a 400x400
// fullscreen box (object-fit: contain): 100 px bars above and below.
// "family" picks tag25h9 in the tag-family menu instead of clicking.
// "ellipse" clicks the video four times after the control (Draw zone),
// records the overlay, then presses Finish shape.
const SCRIPT = process.argv[6] || "";

const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf8");
const htmlIds = new Set([...html.matchAll(/id="([^"]+)"/g)].map((m) => m[1]));

const missing = [];
const created = [];
// Every created element with its tag, so a menu can be found and used.
const createdEls = [];
const fetches = [];
// Which element the page put fullscreen, so the button can be checked
// rather than assumed.
let fullscreenEl = null;

function makeEl(id) {
  const listeners = {};
  const el = {
    id,
    _listeners: listeners,
    style: {},
    dataset: {},
    classList: { add() {}, remove() {}, contains: () => false },
    children: [],
    value: (id === "alert-file" || id === "model-path") && SCRIPT !== "nopath"
      ? "/tmp/zone.json"
      : id === "source-input" && SCRIPT === "typed" ? "/tmp/v.avi"
      : id === "output-dir" && SCRIPT === "pickrec" ? "/tmp/out"
      : id === "rec-name" && SCRIPT === "pickrec" ? "exp1"
      : id === "rec-duration" && SCRIPT === "pickrec" ? "01:00:00"
      : id === "rec-codec" && SCRIPT === "pickrec" ? "lq"
      : id.endsWith("-shape") ? (SCRIPT === "ellipse" ? "ellipse" : "rect") : "",
    clientWidth: id === "video" ? 400 : 0,
    clientHeight: id === "video" ? (SCRIPT === "zonefs" ? 400 : 200) : 0,
    checked: true,
    hidden: true,
    disabled: false,
    textContent: "",
    innerHTML: "",
    title: "",
    validity: { valid: true, badInput: false, rangeOverflow: false, rangeUnderflow: false },
    addEventListener(type, fn) { (listeners[type] ||= []).push(fn); },
    requestFullscreen() { fullscreenEl = el.id; return Promise.resolve(); },
    removeAttribute() {},
    setAttribute() {},
    append() {}, appendChild(c) { el.children.push(c); },
    dispatch(type, ev = {}) {
      const fns = listeners[type] || [];
      if (!fns.length) throw new Error(`no ${type} listener on #${id}`);
      return Promise.all(fns.map((fn) => fn({ target: el, ...ev })));
    },
  };
  return el;
}

const cache = new Map();
global.document = {
  activeElement: null,
  getElementById(id) {
    if (!htmlIds.has(id)) { missing.push(id); return null; }
    if (!cache.has(id)) cache.set(id, makeEl(id));
    return cache.get(id);
  },
  createElement: (tag) => {
    created.push(tag);
    const el = makeEl("created");
    // A <select>'s children is an HTMLCollection in a browser: indexable,
    // iterable, but with no .some/.map. Mirror that so array calls on it
    // fail here and not only in the browser.
    if (tag === "select") {
      const kids = [];
      el.appendChild = (c) => { kids.push(c); };
      Object.defineProperty(el, "children", {
        get: () => {
          const coll = { length: kids.length, [Symbol.iterator]: () => kids[Symbol.iterator]() };
          kids.forEach((k, i) => { coll[i] = k; });
          return coll;
        },
      });
    }
    createdEls.push({ tag, el });
    return el;
  },
  // Without this the row builder threw on its first row and every
  // "the script is clean" result below it was worthless.
  createTextNode: (text) => ({ nodeType: 3, textContent: text }),
};
global.window = { open() {}, confirm: () => true };
document.exitFullscreen = () => { fullscreenEl = null; return Promise.resolve(); };
Object.defineProperty(document, "fullscreenElement", {
  get: () => (fullscreenEl ? cache.get(fullscreenEl) : null),
});
global.fetch = async (url, opts) => {
  fetches.push({
    url,
    method: (opts && opts.method) || "GET",
    body: opts && opts.body ? JSON.parse(opts.body) : null,
  });
  const ok = (body) => ({ ok: true, status: 200, statusText: "OK", json: async () => body });
  if (url.startsWith("/api/alert")) {
    return ok({
      settings: { enabled: false, dwell_s: 1, rearm: "manual", rearm_empty_s: 30,
                  rearm_box_conf: 0.3, channel: "#x" },
      zone: null, image_size: [1600, 800], state: "off",
      zones: SCRIPT.startsWith("zone") && SCRIPT !== "zone" && SCRIPT !== "zonefs"
        ? [{ shape: "rect", points: [[10, 10], [20, 20]] },
           { shape: "ellipse", points: [[40, 40], [60, 60]] }]
        : [],
      timers: [{ track: "7", seconds: 0.4 }],
      slack: { state: "ok", problem: null, sent: 0, failed: 0, last_error: null, pending: 0 },
      events: [{ utc: "2026-12-15T10:00:00Z", frame: 5, event: "fire", track: "7",
                 seconds: 1.0, source: "track", slack: "queued" }],
      replay: false,
    });
  }
  if (url.startsWith("/api/files/dialog")) {
    if (DIALOG === "fail") {
      return { ok: false, status: 409, statusText: "Conflict",
               json: async () => ({ detail: "No desktop here." }) };
    }
    return ok({ path: "/chosen/file.json", cancelled: false });
  }
  if (url.startsWith("/api/model")) {
    return ok({ settings: { path: "/w/best.pt", conf: 0.25, imgsz: 1024, device: "auto" },
                classes: ["upper", "right"], device: "cuda:0", error: null,
                locked: STATUS === "running" });
  }
  if (url.startsWith("/api/status")) {
    return ok({ state: ["running", "nosource", "recording"].includes(STATUS) ? "running" : "idle",
                source: ["nosource", "recording"].includes(STATUS) ? "motif://h/1" : null, error: null,
                source_problem: STATUS === "nosource" ? "No frame from motif://h/1 in 10 s" : null,
                recording: STATUS === "recording" ? "/mnt/DATA/1/exp1_20261221/000000.mp4" : null,
                experiment: STATUS === "recording",
                processed: 10, dropped: 0, failed: 0, fps: 8.6, lag_s: null, ants: 5,
                confirmed: 4, elapsed_s: 3661 });
  }
  if (url.startsWith("/api/view")) {
    return ok({ show_tracks: true, show_unconfirmed: false, show_zone: true });
  }
  return ok({ sources: [{ label: "cam 1", detail: "", reachable: true, spec: "motif://h/1" }] });
};
global.setInterval = () => 0;

let loadError = null;
try {
  new Function(fs.readFileSync(path.join(STATIC, "app.js"), "utf8"))();
} catch (err) {
  loadError = err;
}

(async () => {
  const result = {
    loadError: loadError ? `${loadError.name}: ${loadError.message}` : null,
    missingIds: missing,
    control: CLICK,
    found: false,
    listeners: 0,
    clickError: null,
    requests: [],
    created: created.length,
    createdTags: created,
    errorLine: null,
    fullscreenId: null,
  };
  await new Promise((r) => setTimeout(r, 50));
  result.created = created.length;
  result.createdTags = created;
  const line = document.getElementById("error");
  result.errorLine = line ? line.textContent : null;
  const counters = document.getElementById("counters");
  result.counters = counters ? counters.innerHTML : null;
  const sourceNow = document.getElementById("source-now");
  result.sourceNow = sourceNow ? sourceNow.textContent : null;
  const rec = document.getElementById("rec-btn");
  result.recLabel = rec ? rec.textContent : null;
  const info = document.getElementById("model-info");
  result.modelInfo = info ? info.textContent : null;
  result.modelLocked = document.getElementById("model-load-btn").disabled;
  const events = document.getElementById("alert-events");
  result.events = events ? events.children.map((c) => c.textContent) : [];
  if (SCRIPT === "pick" || SCRIPT === "pickrec") {
    // Click the first camera in the list, then (pickrec) press Record.
    const cam = createdEls.find(({ tag, el }) => tag === "li" && el._listeners.click);
    result.camFound = !!cam;
    fetches.length = 0;
    if (cam) await cam.el.dispatch("click");
    await new Promise((r) => setTimeout(r, 50));
    if (SCRIPT === "pickrec") {
      fetches.length = 0;
      await document.getElementById("rec-btn").dispatch("click");
      await new Promise((r) => setTimeout(r, 50));
    }
    result.requests = fetches;
    result.errorLine = document.getElementById("error").textContent;
    process.stdout.write(JSON.stringify(result));
    return;
  }
  if (SCRIPT === "zonedel" || SCRIPT === "zonehover") {
    const del = createdEls.find(({ tag, el }) => tag === "button" && el.dataset.index === "1");
    const row = createdEls.find(({ tag, el }) => tag === "li" && el.dataset.index === "1");
    result.delFound = !!del;
    fetches.length = 0;
    if (SCRIPT === "zonedel" && del) await del.el.dispatch("click");
    if (SCRIPT === "zonehover" && row) {
      await row.el.dispatch("mouseenter");
      await row.el.dispatch("mouseleave");
    }
    await new Promise((r) => setTimeout(r, 50));
    result.requests = fetches;
    process.stdout.write(JSON.stringify(result));
    return;
  }
  const btn = document.getElementById(CLICK);
  result.found = !!btn;
  if (btn) {
    result.listeners = (btn._listeners.click || []).length;
    fetches.length = 0;
    try {
      await btn.dispatch("click");
      await new Promise((r) => setTimeout(r, 50));
    } catch (err) {
      result.clickError = err.message;
    }
    if (SCRIPT === "ellipse") {
      const video = document.getElementById("video");
      for (const [x, y] of [[100, 20], [180, 100], [100, 180], [20, 100]]) {
        await video.dispatch("click", { offsetX: x, offsetY: y / 2 });
      }
      result.overlay = document.getElementById("zone-overlay").innerHTML;
      const panel = CLICK.split("-")[0];  // alert or area
      result.hint = document.getElementById(`${panel}-drawing`).textContent;
      await document.getElementById(`${panel}-close-btn`).dispatch("click");
      await new Promise((r) => setTimeout(r, 50));
    }
    if (SCRIPT === "zone" || SCRIPT === "zonefs") {
      const video = document.getElementById("video");
      const dy = SCRIPT === "zonefs" ? 100 : 0;
      await video.dispatch("click", { offsetX: 50, offsetY: 25 + dy });
      await video.dispatch("click", { offsetX: 150, offsetY: 75 + dy });
      await new Promise((r) => setTimeout(r, 50));
    }
    result.requests = fetches;
    result.errorLine = document.getElementById("error").textContent;
    result.fullscreenId = fullscreenEl;
  }
  process.stdout.write(JSON.stringify(result));
})();
