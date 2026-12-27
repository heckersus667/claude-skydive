// The live line to the hub: state, events, approvals and pictures.
import { api } from "./api.js";
import { newFrame } from "./frames.js";
import { recall, remember, store, update } from "./store.js";

const KEEP_EVENTS = 300;
let socket = null;
let wanted = false;
let watching = null;
let tries = 0;
let retryTimer;
let lastHeard = 0;
let hiddenAt = 0;

export function start() {
  wanted = true;
  update({ events: recall("events", []) });
  connect();
}

export function stopLive() {
  wanted = false;
  clearTimeout(retryTimer);
  drop();
}

export function watch(screen) {
  watching = screen;
  if (socket?.readyState === WebSocket.OPEN && screen) socket.send(JSON.stringify({ type: "watch", screen }));
}

export async function refresh() {
  const state = await api.state();
  takeState(state);
  return state;
}

function connect() {
  clearTimeout(retryTimer);
  drop();
  if (!wanted) return;
  if (store.link !== "down") update({ link: "connecting" });
  const line = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/gui`);
  line.binaryType = "arraybuffer";
  socket = line;
  line.onopen = () => {
    tries = 0;
    lastHeard = Date.now();
    update({ link: "up" });
    watch(watching);
    refresh().catch(() => {});
  };
  line.onmessage = ({ data }) => {
    lastHeard = Date.now();
    if (typeof data === "string") takeText(data);
    else takeFrame(data);
  };
  line.onclose = () => {
    if (socket !== line) return;
    socket = null;
    lost();
  };
}

function drop() {
  const old = socket;
  socket = null;
  if (!old) return;
  old.onopen = old.onmessage = old.onclose = null;
  old.close();
}

function lost() {
  if (!wanted) return;
  update({ link: "down" });
  tries += 1;
  const wait = Math.min(8000, 400 * 2 ** Math.min(tries, 5)) * (0.7 + Math.random() * 0.6);
  clearTimeout(retryTimer);
  retryTimer = setTimeout(async () => {
    // This also finds out whether the login is still valid.
    try { await refresh(); } catch (error) { if (error.status === 401) return; }
    connect();
  }, wait);
}

function takeText(raw) {
  let message;
  try { message = JSON.parse(raw); } catch { return; }
  if (message.type === "state") takeState(message.state);
  else if (message.type === "event") takeEvent(message.event);
  else if (message.type === "approval") takeApproval(message.approval);
}

function takeState(state) {
  update({ hub: state, approvals: state.approvals ?? [] });
}

function takeEvent(event) {
  if (!event || store.events.some((e) => e.id === event.id && e.ts === event.ts)) return;
  const events = [event, ...store.events].sort((a, b) => b.ts - a.ts).slice(0, KEEP_EVENTS);
  update({ events, newEvent: event });
  remember("events", events.slice(0, 100));
}

function takeApproval(approval) {
  if (store.approvals.some((a) => a.id === approval.id)) return;
  update({ approvals: [...store.approvals, approval] });
}

// Binary message: 4 bytes header length, JSON header, then the picture.
function takeFrame(buffer) {
  const size = new DataView(buffer).getUint32(0);
  const header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, size)));
  newFrame(header, new Blob([new Uint8Array(buffer, 4 + size)], { type: header.mime || "image/jpeg" }));
}

// iPhones freeze web apps in the background and the old line is often dead afterwards.
export function reconnectWhenBack() {
  const back = () => {
    if (!wanted || document.hidden) return;
    const away = hiddenAt ? Date.now() - hiddenAt : 0;
    hiddenAt = 0;
    if (away > 2500 || socket?.readyState !== WebSocket.OPEN) {
      tries = 0;
      connect();
    }
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) hiddenAt = Date.now();
    else back();
  });
  addEventListener("pageshow", (event) => { if (event.persisted) { hiddenAt = 1; back(); } });
  addEventListener("online", () => { hiddenAt = 1; back(); });
  addEventListener("offline", () => { if (wanted) update({ link: "down" }); });
  // A quiet line is checked with a normal request, so a dead one is noticed.
  setInterval(() => {
    if (!wanted || document.hidden || store.link !== "up" || Date.now() - lastHeard < 15000) return;
    refresh().then(() => { lastHeard = Date.now(); }).catch((error) => { if (error.status === 0) { drop(); lost(); } });
  }, 5000);
}
