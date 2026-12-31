"use strict";

const byId = (id) => document.getElementById(id);
const form = byId("pair-form");
const code = byId("code");
const pairButton = byId("pair-button");
const disconnect = byId("disconnect");
let socket = null;
let reconnectTimer;
let reconnectDelay = 900;
let cooldown;
let cooldownUntil = 0;
let pairing = false;
let paired = false;
let control = false;

async function request(path, options = {}) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 5000);
  try {
    return await fetch(path, { ...options, signal: controller.signal });
  } finally {
    clearTimeout(timeout);
  }
}

function status(state, label) {
  byId("badge").dataset.state = state;
  byId("badge-text").textContent = label;
}

function stopSocket() {
  setControl(false, "Phone controls are offline.");
  failControlRequests();
  clearTimeout(reconnectTimer);
  if (socket) {
    const current = socket;
    socket = null;
    current.close();
  }
}

function pairingView(message = "") {
  paired = false;
  stopSocket();
  byId("dashboard").hidden = true;
  byId("pairing").hidden = false;
  byId("pair-feedback").textContent = message;
  status("local", "Local Wi-Fi");
}

function dashboardView(laptop) {
  paired = true;
  byId("pairing").hidden = true;
  byId("dashboard").hidden = false;
  byId("laptop-name").textContent = laptop;
  byId("dashboard-feedback").textContent = "";
  code.value = "";
  reconnectDelay = 900;
  byId("connection-text").textContent = "Connecting…";
  status("pending", "Connecting");
  openSocket();
}

function scheduleReconnect() {
  if (!paired) return;
  status("pending", "Reconnecting");
  byId("connection-text").textContent = "Reconnecting to your laptop…";
  reconnectTimer = setTimeout(async () => {
    try {
      const response = await request("/api/session");
      if (!paired) return;
      if (response.status === 401) {
        pairingView("This phone was disconnected. Enter the code to pair again.");
      } else if (response.ok) {
        openSocket();
      } else {
        scheduleReconnect();
      }
    } catch {
      scheduleReconnect();
    }
  }, reconnectDelay);
  reconnectDelay = Math.min(reconnectDelay * 2, 9000);
}

function openSocket() {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const connection = new WebSocket(`${protocol}//${location.host}/ws`);
  socket = connection;
  connection.addEventListener("message", ({ data }) => {
    const message = JSON.parse(data);
    if (socket !== connection) return;
    if (message.type === "touch-sample") {
      receiveTouchSample(message);
      return;
    }
    if (message.type === "control") {
      setControl(message.enabled);
      return;
    }
    if (message.type === "input-result") {
      controlRequests.get(message.id)?.(message.result, message.content);
      return;
    }
    if (message.type !== "connected") return;
    setControl(message.enabled);
    reconnectDelay = 900;
    status("online", "Connected");
    byId("connection-text").textContent = "Connected over local Wi-Fi";
  });
  connection.addEventListener("close", ({ code: closeCode }) => {
    if (socket !== connection) return;
    socket = null;
    setControl(false, "Phone controls are offline.");
    failControlRequests();
    if (closeCode === 4001) pairingView("This phone was disconnected. Enter the code to pair again.");
    else scheduleReconnect();
  });
}

function updatePairButton() {
  clearTimeout(cooldown);
  const remaining = Math.max(0, Math.ceil((cooldownUntil - Date.now()) / 1000));
  pairButton.disabled = pairing || remaining > 0 || code.value.length !== 6;
  byId("pair-action").textContent = remaining ? `Try again in ${remaining}s` : pairing ? "Pairing…" : "Pair device";
  if (remaining) {
    cooldown = setTimeout(updatePairButton, 1000);
  }
}

code.addEventListener("input", () => {
  code.value = code.value.replace(/[^0-9]/g, "").slice(0, 6);
  if (Date.now() >= cooldownUntil) byId("pair-feedback").textContent = "";
  updatePairButton();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (pairButton.disabled) return;
  pairing = true;
  updatePairButton();
  byId("pair-feedback").textContent = "";
  try {
    const response = await request("/api/pair", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: code.value }),
    });
    const data = await response.json();
    if (response.ok) {
      dashboardView(data.laptop);
      return;
    }
    if (response.status === 429) cooldownUntil = Date.now() + Number(response.headers.get("Retry-After") || 60) * 1000;
    byId("pair-feedback").textContent = data.detail;
  } catch {
    byId("pair-feedback").textContent = "Couldn’t reach your laptop. Check that the server is online.";
  } finally {
    pairing = false;
    updatePairButton();
  }
});

disconnect.addEventListener("click", async () => {
  disconnect.disabled = true;
  try {
    const response = await request("/api/logout", { method: "POST" });
    if (!response.ok) throw new Error("Could not disconnect");
    pairingView("This phone is disconnected.");
  } catch {
    byId("dashboard-feedback").textContent = "Couldn’t reach your laptop. Try again when it reconnects.";
  } finally {
    disconnect.disabled = false;
  }
});

async function restore() {
  try {
    const response = await request("/api/session");
    if (response.ok) dashboardView((await response.json()).laptop);
    else if (paired) pairingView("This phone was disconnected. Enter the code to pair again.");
  } catch {
    if (paired) scheduleReconnect();
    else byId("pair-feedback").textContent = "Couldn’t reach your laptop. Check that the server is online.";
  }
}

const touchpad = byId("touchpad");
const scrollStrip = byId("scroll-strip");
const scrollTrack = byId("scroll-track");
const expandPad = byId("expand-pad");
const root = document.documentElement;
function setExpanded(expanded) {
  resetGesture();
  resetScroll();
  root.classList.toggle("pad-expanded", expanded);
  expandPad.setAttribute("aria-pressed", String(expanded));
  expandPad.textContent = expanded ? "× Exit expanded view" : "⛶ Expand";
}
expandPad.addEventListener("click", () => setExpanded(!root.classList.contains("pad-expanded")));
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && root.classList.contains("pad-expanded")) setExpanded(false);
});
function syncGestureLock() {
  root.classList.toggle("pad-gesture", fingers.size > 0 || scrollPointer !== null);
}
document.addEventListener("touchmove", (event) => {
  if (root.classList.contains("pad-gesture") || root.classList.contains("pad-expanded")) {
    if (event.cancelable) event.preventDefault();
  }
}, { passive: false, capture: true });
let scrollPointer = null;
let scrollY = 0;
let scrollDelta = 0;
let scrollFrame = null;

function resetScroll() {
  const pointer = scrollPointer;
  scrollPointer = null;
  syncGestureLock();
  scrollDelta = 0;
  if (scrollFrame !== null) cancelAnimationFrame(scrollFrame);
  scrollFrame = null;
  delete scrollTrack.dataset.active;
  if (pointer !== null && scrollTrack.hasPointerCapture(pointer)) scrollTrack.releasePointerCapture(pointer);
}

function flushScroll() {
  scrollFrame = null;
  const amount = Math.max(-480, Math.min(480, Math.trunc(scrollDelta)));
  if (amount && sendInput("scroll", 0, amount)) scrollDelta -= amount;
  if (scrollPointer !== null && Math.abs(scrollDelta) >= 1) scrollFrame = requestAnimationFrame(flushScroll);
}

scrollTrack.addEventListener("pointerdown", (event) => {
  if (!control || event.button !== 0 || scrollPointer !== null) return;
  event.preventDefault();
  scrollPointer = event.pointerId;
  syncGestureLock();
  scrollY = event.clientY;
  scrollTrack.setPointerCapture(event.pointerId);
  scrollTrack.dataset.active = "true";
});
scrollTrack.addEventListener("pointermove", (event) => {
  if (!control || event.pointerId !== scrollPointer) return;
  // Natural scrolling: finger down = positive Windows wheel (page up).
  const fingerTravel = event.clientY - scrollY;
  scrollDelta = Math.max(-960, Math.min(960, scrollDelta + fingerTravel * 9));
  scrollY = event.clientY;
  if (scrollFrame === null) scrollFrame = requestAnimationFrame(flushScroll);
});
for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
  scrollTrack.addEventListener(type, (event) => {
    if (event.pointerId !== scrollPointer) return;
    if (type === "pointerup") {
      if (scrollFrame !== null) cancelAnimationFrame(scrollFrame);
      scrollPointer = null;
      flushScroll();
      if (scrollTrack.hasPointerCapture(event.pointerId)) scrollTrack.releasePointerCapture(event.pointerId);
    }
    resetScroll();
  });
}
for (const button of scrollStrip.querySelectorAll("[data-scroll]")) {
  button.addEventListener("click", () => sendInput("scroll", 0, Number(button.dataset.scroll)));
}

const speed = byId("pointer-speed");
try { speed.value = localStorage.getItem("pointer-speed") ?? "1"; } catch { /* Browser storage is optional. */ }
speed.addEventListener("input", () => {
  try { localStorage.setItem("pointer-speed", speed.value); } catch { /* The setting still applies for this page. */ }
});
const fingers = new Map();
let previous;
let tapStart;
let rightTap;
const tapDistance = 7;
const tapDuration = 280;
let scrolling = false;
let deltaX = 0;
let deltaY = 0;
let movementTimer;
let lastMovement = -Infinity;
let sampleTime = 0;
let velocity = 0;
const movementInterval = 9;
const testButton = byId("touch-test");
const testResult = byId("touch-result");
const copyTest = byId("copy-touch-test");
let touchTest;
let sampleId = 0;
let latestTouch;

function describeTiming(label, values) {
  if (!values.length) return `${label}: no samples`;
  const sorted = [...values].sort((a, b) => a - b);
  const percentile = (fraction) => sorted[Math.max(0, Math.ceil(sorted.length * fraction) - 1)].toFixed(1);
  return `${label}: ${percentile(0.5)} ms median / ${percentile(0.95)} ms p95`;
}

function finishTouchTest(interrupted = false) {
  if (!touchTest) return;
  const { timer, raw, standard, dispatch, queue, roundTrip, handler, pending, offered } = touchTest;
  clearTimeout(timer);
  touchTest = undefined;
  latestTouch = undefined;
  testButton.disabled = !control;
  testButton.textContent = "Start touch test";
  testResult.textContent = [
    interrupted ? "Touch test interrupted" : "Touch test complete",
    `Touch events used: ${raw} raw / ${standard} standard`,
    describeTiming("Browser event delivery", dispatch),
    describeTiming("PocketBridge before sending", queue),
    describeTiming("Phone ↔ laptop round trip", roundTrip),
    describeTiming("Windows mouse API call", handler),
    `Replies: ${roundTrip.length} of ${roundTrip.length + pending.size} sampled sends`,
    `Moves skipped while the socket was buffered: ${offered}`,
  ].join("\n");
  copyTest.hidden = false;
}

function receiveTouchSample(message) {
  const sent = touchTest?.pending.get(message.id);
  if (sent === undefined || !Number.isFinite(message.handlerMs)) return;
  touchTest.pending.delete(message.id);
  touchTest.roundTrip.push(performance.now() - sent);
  touchTest.handler.push(message.handlerMs);
}

testButton.addEventListener("click", () => {
  if (!control || touchTest) return;
  touchTest = { raw: 0, standard: 0, dispatch: [], queue: [], roundTrip: [], handler: [],
    pending: new Map(), nextSample: 0, offered: 0, timer: setTimeout(finishTouchTest, 8000) };
  latestTouch = undefined;
  testButton.disabled = true;
  testButton.textContent = "Testing…";
  copyTest.hidden = true;
  copyTest.textContent = "Copy results";
  testResult.hidden = false;
  testResult.textContent = "Testing for eight seconds. Move one finger on the touchpad now.";
});

copyTest.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(testResult.textContent);
    copyTest.textContent = "Copied";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(testResult);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    copyTest.textContent = "Copy the selected text";
  }
});

function setControl(enabled, pausedMessage = "Phone control is paused on your laptop.") {
  control = enabled === true;
  if (!control) {
    finishTouchTest(true);
    if (root.classList.contains("pad-expanded")) setExpanded(false);
  }
  testButton.disabled = !control || Boolean(touchTest);
  touchpad.setAttribute("aria-disabled", String(!control));
  scrollStrip.setAttribute("aria-disabled", String(!control));
  scrollTrack.setAttribute("aria-disabled", String(!control));
  for (const button of scrollStrip.querySelectorAll("button")) button.disabled = !control;
  resetScroll();
  byId("control-state").textContent = control ? "Phone control is on." : pausedMessage;
  updateTextControls();
  updateLauncher();
  for (const el of document.querySelectorAll("[data-power], [data-clipboard], #shared-clipboard")) el.disabled = !control;
  byId("power-toggle").disabled = !control;
  if (!control) {
    byId("shared-clipboard").value = "";
    setPowerPanel(false);
  }
  for (const element of document.querySelectorAll("[data-key], [data-media]")) {
    element.disabled = !control;
  }
  resetGesture();
}

function sendInput(type, x = 0, y = 0) {
  if (!control || socket?.readyState !== WebSocket.OPEN) return false;
  if ((type === "move" || type === "scroll") && socket.bufferedAmount >= 256) {
    if (touchTest && type === "move") touchTest.offered += 1;
    return false;
  }
  const message = { type, x, y };
  if (touchTest && type === "move" && latestTouch !== undefined) {
    const now = performance.now();
    if (now >= touchTest.nextSample) {
      message.sample = sampleId++;
      touchTest.nextSample = now + 150;
      touchTest.pending.set(message.sample, now);
      touchTest.queue.push(now - latestTouch);
    }
  }
  socket.send(JSON.stringify(message));
  return true;
}

function resetGesture() {
  clearTimeout(movementTimer);
  movementTimer = undefined;
  velocity = 0;
  const captured = [...fingers.keys()];
  fingers.clear();
  syncGestureLock();
  for (const id of captured) {
    if (touchpad.hasPointerCapture(id)) touchpad.releasePointerCapture(id);
  }
  tapStart = previous = null;
  rightTap = null;
  scrolling = false;
  deltaX = deltaY = 0;
}

function center() {
  const [a, b = a] = fingers.values();
  return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
}

function flushMovement() {
  clearTimeout(movementTimer);
  movementTimer = undefined;
  const limit = scrolling ? 480 : 512;
  const steps = (value) => Math.max(-limit, Math.min(limit, Math.trunc(value)));
  const x = steps(deltaX), y = steps(deltaY);
  if (x || y) {
    if (sendInput(scrolling ? "scroll" : "move", x, y)) {
      deltaX = scrolling ? deltaX - x : deltaX % 1;
      deltaY = scrolling ? deltaY - y : deltaY % 1;
      lastMovement = performance.now();
    }
    if (Math.abs(deltaX) >= 1 || Math.abs(deltaY) >= 1) {
      movementTimer = setTimeout(flushMovement, movementInterval);
    }
  }
}

touchpad.addEventListener("pointerdown", (event) => {
  if (!control || event.button !== 0) return;
  if (fingers.size >= 2) {
    rightTap = null;
    return;
  }
  const point = { x: event.clientX, y: event.clientY };
  if (!fingers.size) tapStart = { ...point, time: performance.now(), touch: event.pointerType === "touch" };
  else {
    flushMovement();
    deltaX = deltaY = 0;
    scrolling = true;
    rightTap = tapStart?.touch && event.pointerType === "touch" && performance.now() - tapStart.time < tapDuration
      ? { time: tapStart.time, points: new Map([...fingers, [event.pointerId, point]]) }
      : null;
    tapStart = null;
  }
  event.preventDefault();
  fingers.set(event.pointerId, point);
  syncGestureLock();
  previous = center();
  sampleTime = event.timeStamp;
  touchpad.setPointerCapture(event.pointerId);
});

function stillRightTap(event) {
  const origin = rightTap.points.get(event.pointerId);
  return performance.now() - rightTap.time < tapDuration &&
    Math.hypot(event.clientX - origin.x, event.clientY - origin.y) <= tapDistance;
}

function movePointer(event) {
  const finger = fingers.get(event.pointerId);
  if (!finger) return;
  const raw = event.type === "pointerrawupdate";
  if (!raw && event.timeStamp <= (finger.rawTime ?? -Infinity)) return;
  const point = { x: event.clientX, y: event.clientY, rawTime: raw ? event.timeStamp : finger.rawTime };
  fingers.set(event.pointerId, point);
  if (rightTap) {
    if (stillRightTap(event)) return;
    rightTap = null;
  }
  if (scrolling && fingers.size !== 2) return;
  const current = center();
  if (tapStart && Math.hypot(current.x - tapStart.x, current.y - tapStart.y) > tapDistance) tapStart = null;
  const dx = current.x - previous.x, dy = current.y - previous.y;
  if (touchTest && !scrolling && (dx || dy)) {
    latestTouch = performance.now();
    const delivered = latestTouch - event.timeStamp;
    if (Number.isFinite(delivered) && delivered >= 0 && delivered < 5000) touchTest.dispatch.push(delivered);
    touchTest[raw ? "raw" : "standard"] += 1;
  }
  if (scrolling) {
    deltaX -= dx * 9;
    deltaY -= dy * 9;
  } else {
    const elapsed = Math.max(4, event.timeStamp - sampleTime);
    const sample = Math.min(2.5, Math.hypot(dx, dy) / elapsed);
    velocity = elapsed > 48 ? sample : velocity * 0.35 + sample * 0.65;
    const gain = Number(speed.value) * (1.7 + velocity * 0.9);
    deltaX += dx * gain;
    deltaY += dy * gain;
  }
  previous = current;
  sampleTime = event.timeStamp;
  const wait = movementInterval - (performance.now() - lastMovement);
  if (wait <= 0) flushMovement();
  else if (movementTimer === undefined) movementTimer = setTimeout(flushMovement, wait);
}

touchpad.addEventListener("pointerrawupdate", movePointer);
touchpad.addEventListener("pointermove", movePointer);

function endPointer(event) {
  if (!fingers.has(event.pointerId)) return;
  flushMovement();
  if (rightTap && (event.type !== "pointerup" || !stillRightTap(event))) rightTap = null;
  if (event.type === "pointerup" && tapStart && performance.now() - tapStart.time < tapDuration) sendInput("click");
  tapStart = null;
  fingers.delete(event.pointerId);
  if (!fingers.size) {
    if (rightTap) sendInput("right_click");
    resetGesture();
  }
}

for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
  touchpad.addEventListener(type, endPointer);
}

window.addEventListener("blur", () => { resetGesture(); resetScroll(); });
window.addEventListener("pagehide", () => { setExpanded(false); stopSocket(); });
window.addEventListener("pageshow", ({ persisted }) => { if (persisted) restore(); });

const textForm = byId("text-form");
const textInput = byId("text-input");
const pasteButton = byId("paste-phone");
const sendButton = byId("send-text");
const keyboardFeedback = byId("keyboard-feedback");
const keyFeedback = byId("key-feedback");
const mediaFeedback = byId("media-feedback");
const maxTextLength = 1000;
const controlRequests = new Map();
let nextControlId = 0;
let sendingText = false;

function updateTextControls() {
  textInput.disabled = !control;
  textInput.readOnly = sendingText;
  pasteButton.disabled = sendButton.disabled = !control || sendingText;
}

function failControlRequests() {
  for (const finish of controlRequests.values()) finish("unconfirmed");
}

const inputFeedback = {
  offline: "Connect to your laptop before sending input.",
  disabled: "Phone control is paused on your laptop.",
  invalid: "This input contains unsupported characters or exceeds the length limit.",
  failed: "Windows could not send all of the input. Check your laptop before retrying.",
  unconfirmed: "No confirmation from your laptop. Check it before retrying.",
};

function sendControl(type, value, includeContent = false) {
  if (!control || socket?.readyState !== WebSocket.OPEN) return Promise.resolve(includeContent ? {result:"offline"} : "offline");
  const id = nextControlId++;
  return new Promise((resolve) => {
    const finish = (result, content) => {
      clearTimeout(timer);
      controlRequests.delete(id);
      resolve(includeContent ? {result, content} : result);
    };
    const timer = setTimeout(() => finish("unconfirmed"), 5000);
    controlRequests.set(id, finish);
    try {
      socket.send(JSON.stringify({ type, value, id }));
    } catch {
      finish("offline");
    }
  });
}

textForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const content = textInput.value;
  if (!content || sendingText) return;
  if (Array.from(content).length > maxTextLength) {
    keyboardFeedback.textContent = "Send up to 1,000 characters at a time.";
    return;
  }
  sendingText = true;
  updateTextControls();
  keyboardFeedback.textContent = "Sending text…";
  const result = await sendControl("text", content);
  sendingText = false;
  updateTextControls();
  if (result === "sent") {
    textInput.value = "";
    keyboardFeedback.textContent = "Windows accepted the text input.";
  } else {
    keyboardFeedback.textContent = inputFeedback[result];
  }
});

pasteButton.addEventListener("click", async () => {
  const previous = textInput.value;
  try {
    const text = await navigator.clipboard.readText();
    if (!control || sendingText || textInput.value !== previous) return;
    if (!text) {
      keyboardFeedback.textContent = "Your phone’s clipboard has no text.";
    } else if (Array.from(text).length > maxTextLength) {
      keyboardFeedback.textContent = "Clipboard text is too long. Paste up to 1,000 characters at a time.";
    } else {
      textInput.value = text;
      keyboardFeedback.textContent = "Text ready. Tap Send text to insert it on your laptop.";
    }
  } catch {
    if (!control || sendingText) return;
    keyboardFeedback.textContent = "Use your phone’s Paste command in the text field, then tap Send text.";
    textInput.focus();
  }
});

for (const key of document.querySelectorAll("[data-key], [data-media]")) {
  key.addEventListener("click", async () => {
    const feedback = key.dataset.key ? keyFeedback : mediaFeedback;
    const result = await sendControl(key.dataset.key ? "key" : "media", key.dataset.key ?? key.dataset.media);
    feedback.textContent = result === "sent" ? "" : inputFeedback[result];
  });
}

const launchFeedback = byId("launch-feedback");
const websiteGrid = byId("website-grid");
let shortcuts = [], editing = -1;
try { const saved = JSON.parse(localStorage.getItem("pb-shortcuts") || "[]"); if (Array.isArray(saved)) shortcuts = saved.filter(s => s && typeof s.name === "string" && typeof s.url === "string").slice(0,30); } catch {}
function normalizeURL(value) {
  const raw = value.trim();
  if (!raw) throw new Error();
  const url = new URL(/^[a-z][a-z0-9+.-]*:/i.test(raw) ? raw : "https://" + raw);
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || url.href.length > 2048) throw new Error();
  return url.href;
}
function updateLauncher() {
  for (const el of document.querySelectorAll("[data-app], [data-url], #launch-url, #open-url")) el.disabled = !control;
}
async function launch(kind, value) {
  launchFeedback.textContent = "Opening on laptop…";
  const result = await sendControl(kind, value);
  launchFeedback.textContent = result === "sent" ? "Launch request accepted by Windows." : result === "not_installed" ? "Application not found on your laptop." : inputFeedback[result] || "Could not launch.";
}
function renderShortcuts() {
  websiteGrid.querySelectorAll("[data-custom]").forEach(el => el.remove());
  const list = byId("shortcut-list"); list.replaceChildren();
  shortcuts.forEach((s,i) => {
    const tile = document.createElement("button"); tile.type = "button"; tile.dataset.url = s.url; tile.dataset.custom = "true"; tile.textContent = s.name; websiteGrid.append(tile);
    const row = document.createElement("div"); row.className = "shortcut-entry";
    const name = document.createElement("span"); name.textContent = s.name;
    const edit = document.createElement("button"); edit.type = "button"; edit.className = "secondary"; edit.textContent = "Edit";
    edit.onclick = () => { editing = i; byId("shortcut-name").value = s.name; byId("shortcut-url").value = s.url; };
    const remove = document.createElement("button"); remove.type = "button"; remove.className = "secondary"; remove.textContent = "Remove";
    remove.onclick = () => { shortcuts.splice(i,1); editing = -1; byId("shortcut-form").reset(); saveShortcuts(); };
    row.append(name,edit,remove); list.append(row);
  }); updateLauncher();
}
function saveShortcuts() {
  try { localStorage.setItem("pb-shortcuts",JSON.stringify(shortcuts)); } catch { launchFeedback.textContent = "Browser storage unavailable; shortcuts are temporary."; }
  renderShortcuts();
}
byId("quick-launcher").addEventListener("click", event => {
  const button = event.target.closest("[data-app], [data-url]");
  if (!button || button.disabled) return;
  launch(button.dataset.app ? "launch_app" : "launch_url", button.dataset.app || button.dataset.url);
});
byId("url-form").addEventListener("submit", event => {
  event.preventDefault();
  try { launch("launch_url",normalizeURL(byId("launch-url").value)); } catch { launchFeedback.textContent = "Enter a valid HTTP or HTTPS website."; }
});
byId("shortcut-form").addEventListener("submit", event => {
  event.preventDefault();
  try {
    const name = byId("shortcut-name").value.trim();
    if (!name || (editing < 0 && shortcuts.length >= 30)) throw new Error();
    const entry = {name,url:normalizeURL(byId("shortcut-url").value)};
    if (editing < 0) shortcuts.push(entry); else shortcuts[editing] = entry;
    editing = -1; event.target.reset(); saveShortcuts();
  } catch { launchFeedback.textContent = "Enter a name and valid website (maximum 30 shortcuts)."; }
});
renderShortcuts();
const sharedClipboard = byId("shared-clipboard");
const clipboardFeedback = byId("clipboard-feedback");
for (const button of document.querySelectorAll("[data-clipboard]")) {
  button.addEventListener("click", async () => {
    if (!control) return;
    const action = button.dataset.clipboard;
    try {
      if (action === "paste") {
        const value = await navigator.clipboard.readText();
        if (!control) return;
        if (value.length > 16000) throw new Error("Text exceeds 16,000 characters.");
        sharedClipboard.value = value;
        clipboardFeedback.textContent = "Ready to send.";
      } else if (action === "copy") {
        await navigator.clipboard.writeText(sharedClipboard.value);
        clipboardFeedback.textContent = "Copied on phone.";
      } else if (action === "send") {
        if (!sharedClipboard.value) throw new Error("Enter text first.");
        const result = await sendControl("clipboard_write", sharedClipboard.value);
        clipboardFeedback.textContent = result === "sent" ? "Copied to laptop clipboard." : inputFeedback[result] || "Transfer failed.";
      } else {
        const reply = await sendControl("clipboard_read", "", true);
        if (!control) return;
        if (reply.result === "sent") {
          sharedClipboard.value = reply.content || "";
          clipboardFeedback.textContent = reply.content ? "Received. Tap Copy on phone." : "Laptop clipboard has no text.";
        } else clipboardFeedback.textContent = inputFeedback[reply.result] || "Transfer failed.";
      }
    } catch (error) {
      clipboardFeedback.textContent = action === "paste" ? "Use your phone’s Paste command in the text box (maximum 16,000 characters)." : action === "copy" ? "Select and copy the text manually." : error.message;
    }
  });
}
function setPowerPanel(open) {
  byId("power-panel").hidden = !open;
  byId("power-toggle").setAttribute("aria-expanded", String(open));
  byId("power-toggle").textContent = open ? "× Hide power controls" : "⚙ Power controls";
}
byId("power-toggle").addEventListener("click", () => {
  if (control) setPowerPanel(byId("power-panel").hidden);
});
let powerBusy = false;
for (const button of document.querySelectorAll("[data-power]")) {
  button.addEventListener("click", async () => {
    if (!control || powerBusy) return;
    const action = button.dataset.power;
    if (byId("power-panel").hidden || !window.confirm(action === "lock" ? "Lock your laptop?" : action === "sleep" ? "Put your laptop to sleep?" : "Save your work first. Continue with " + action + "?")) return;
    if (!control) return;
    powerBusy = true;
    setPowerPanel(false);
    byId("power-feedback").textContent = "Sending request…";
    const result = await sendControl("power", action);
    powerBusy = false;
    byId("power-feedback").textContent = result === "sent" ? "Windows accepted the request." : inputFeedback[result] || "Power request failed.";
  });
}
restore();
