// The live picture. Fingers on it become taps, holds, swipes and drags on the real screen.
import { frames, onFrame } from "./frames.js";
import { h } from "./dom.js";

const HOLD_MS = 480;
const DOUBLE_MS = 250;
const MOVE_PX = 10;
const SCROLL_EVERY_MS = 160;
const MAX_ZOOM = 6;

// The hub takes at most 3000 (three screens) in one scroll.
const far = (distance) => Math.max(-3000, Math.min(3000, Math.round(distance)));

export function createStage({ onact, onzoom }) {
  const canvas = h("canvas", { class: "picture", width: "16", height: "10" });
  const marks = h("div", { class: "marks" });
  const view = h("div", { class: "stage-view" }, canvas, marks);
  const box = h("div", { class: "stage-box" }, view);
  const pen = canvas.getContext("2d");
  let screen = null;
  let kind = "browser";
  let zoom = { scale: 1, x: 0, y: 0 };

  // ---- drawing ----
  function draw() {
    const frame = frames.get(screen);
    box.classList.toggle("empty", !frame);
    if (!frame) return;
    if (canvas.width !== frame.w || canvas.height !== frame.h) {
      canvas.width = frame.w;
      canvas.height = frame.h;
      fit();
    }
    pen.drawImage(frame.image, 0, 0, frame.w, frame.h);
  }

  function fit() {
    const { clientWidth, clientHeight } = box;
    if (!clientWidth || !clientHeight) return;
    const scale = Math.min(clientWidth / canvas.width, clientHeight / canvas.height);
    view.style.width = `${canvas.width * scale}px`;
    view.style.height = `${canvas.height * scale}px`;
    applyZoom();
  }

  function applyZoom() {
    const w = view.offsetWidth, tall = view.offsetHeight;
    zoom.scale = Math.min(MAX_ZOOM, Math.max(1, zoom.scale));
    // The picture may not be pushed out of the box.
    const spareX = Math.max(0, (w * zoom.scale - box.clientWidth) / 2);
    const spareY = Math.max(0, (tall * zoom.scale - box.clientHeight) / 2);
    zoom.x = Math.min(spareX, Math.max(-spareX, zoom.x));
    zoom.y = Math.min(spareY, Math.max(-spareY, zoom.y));
    view.style.transform = `translate(${zoom.x}px, ${zoom.y}px) scale(${zoom.scale})`;
    onzoom?.(zoom.scale > 1.02);
  }

  const resetZoom = () => { zoom = { scale: 1, x: 0, y: 0 }; applyZoom(); };

  // ---- positions ----
  function spot(event) {
    const r = canvas.getBoundingClientRect();
    const x = Math.round((event.clientX - r.left) / r.width * 1000);
    const y = Math.round((event.clientY - r.top) / r.height * 1000);
    return x < 0 || y < 0 || x > 1000 || y > 1000 ? null : { x, y };
  }
  const clamp = (n) => Math.min(1000, Math.max(0, n));

  function mark(at, name) {
    const ring = h("i", { class: name });
    ring.style.left = `${at.x / 10}%`;
    ring.style.top = `${at.y / 10}%`;
    marks.append(ring);
    setTimeout(() => ring.remove(), 700);
  }

  // ---- fingers ----
  const fingers = new Map();
  let touch = null;        // the one-finger gesture that is going on
  let pinch = null;
  let firstTap = null;     // waits a moment for a second tap
  let sending = false;

  const act = (action) => onact(action);

  function startPinch() {
    const [a, b] = [...fingers.values()];
    clearTimeout(touch?.timer);
    touch = null;
    pinch = {
      gap: Math.hypot(a.x - b.x, a.y - b.y), mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2,
      from: { ...zoom },
    };
  }

  function movePinch() {
    const [a, b] = [...fingers.values()];
    const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2;
    const r = box.getBoundingClientRect();
    const cx = pinch.mx - (r.left + r.width / 2), cy = pinch.my - (r.top + r.height / 2);
    const scale = Math.min(MAX_ZOOM, Math.max(1, pinch.from.scale * Math.hypot(a.x - b.x, a.y - b.y) / pinch.gap));
    const grow = scale / pinch.from.scale;
    zoom = { scale, x: cx - (cx - pinch.from.x) * grow + (mx - pinch.mx), y: cy - (cy - pinch.from.y) * grow + (my - pinch.my) };
    applyZoom();
  }

  function sendScroll(final) {
    const s = touch?.scroll;
    if (!s || (sending && !final) || (!s.dx && !s.dy)) return;
    const { dx, dy } = s;
    s.dx = s.dy = 0;
    sending = true;
    Promise.resolve(act({ action: "scroll", x: touch.at.x, y: touch.at.y, dx: far(dx), dy: far(dy) }))
      .finally(() => setTimeout(() => { sending = false; sendScroll(false); }, SCROLL_EVERY_MS));
  }

  box.addEventListener("pointerdown", (event) => {
    if (event.pointerType === "mouse" && event.button === 2) return;
    fingers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    try { box.setPointerCapture(event.pointerId); } catch { /* the finger is gone already */ }
    if (fingers.size === 2) return startPinch();
    if (fingers.size > 2 || !frames.has(screen)) return;
    const at = spot(event);
    if (!at) return;
    touch = { at, x: event.clientX, y: event.clientY, lastX: event.clientX, lastY: event.clientY, mode: "tap" };
    const mine = touch;
    touch.timer = setTimeout(() => {
      if (touch !== mine || touch.mode !== "tap") return;
      touch.mode = "hold";
      mark(at, "held");
    }, HOLD_MS);
  });

  box.addEventListener("pointermove", (event) => {
    if (!fingers.has(event.pointerId)) return;
    fingers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pinch && fingers.size === 2) return movePinch();
    if (!touch) return;
    const far = Math.hypot(event.clientX - touch.x, event.clientY - touch.y) > MOVE_PX;
    if (touch.mode === "tap" && far) {
      clearTimeout(touch.timer);
      touch.mode = zoom.scale > 1.02 ? "pan" : "scroll";
      touch.scroll = { dx: 0, dy: 0 };
    } else if (touch.mode === "hold" && far) {
      touch.mode = "drag";
    }
    const moveX = event.clientX - touch.lastX, moveY = event.clientY - touch.lastY;
    touch.lastX = event.clientX;
    touch.lastY = event.clientY;
    if (touch.mode === "pan") {
      zoom.x += moveX;
      zoom.y += moveY;
      applyZoom();
    } else if (touch.mode === "scroll") {
      const r = canvas.getBoundingClientRect();
      touch.scroll.dx -= moveX / r.width * 1000;    // finger up = page moves up = scroll down
      touch.scroll.dy -= moveY / r.height * 1000;
      sendScroll(false);
    }
  });

  function lift(event) {
    if (!fingers.delete(event.pointerId)) return;
    if (pinch) {
      if (!fingers.size) pinch = null;
      return;
    }
    const done = touch;
    if (!done) return;
    clearTimeout(done.timer);
    if (event.type === "pointercancel") { touch = null; return; }
    if (done.mode === "scroll") sendScroll(true);
    touch = null;
    if (done.mode === "tap") return tap(done.at);
    if (done.mode === "hold") return void act({ action: kind === "iphone" ? "long_press" : "right_click", ...done.at });
    if (done.mode === "drag") {
      const r = canvas.getBoundingClientRect();
      const x2 = clamp(Math.round((event.clientX - r.left) / r.width * 1000));
      const y2 = clamp(Math.round((event.clientY - r.top) / r.height * 1000));
      mark({ x: x2, y: y2 }, "tapped");
      act({ action: "drag", ...done.at, x2, y2 });
    }
  }
  box.addEventListener("pointerup", lift);
  box.addEventListener("pointercancel", lift);

  function tap(at) {
    mark(at, "tapped");
    if (firstTap && Math.hypot(firstTap.at.x - at.x, firstTap.at.y - at.y) < 45) {
      clearTimeout(firstTap.timer);
      firstTap = null;
      act({ action: "double_tap", ...at });
      return;
    }
    const mine = { at };
    mine.timer = setTimeout(() => {
      if (firstTap === mine) firstTap = null;
      act({ action: "tap", ...at });
    }, DOUBLE_MS);
    firstTap = mine;
  }

  // Mouse and trackpad, for people who open the page on a computer.
  box.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    const at = spot(event);
    if (at && event.pointerType === "mouse") act({ action: "right_click", ...at });
  });
  box.addEventListener("wheel", (event) => {
    event.preventDefault();
    const at = spot(event);
    if (!at || sending) return;
    sending = true;
    const r = canvas.getBoundingClientRect();
    Promise.resolve(act({ action: "scroll", ...at, dx: far(event.deltaX / r.width * 1000), dy: far(event.deltaY / r.height * 1000) }))
      .finally(() => setTimeout(() => { sending = false; }, SCROLL_EVERY_MS));
  }, { passive: false });

  onFrame((id) => { if (id === screen) draw(); });
  new ResizeObserver(fit).observe(box);

  return {
    node: box,
    resetZoom,
    show(next) {
      const label = next?.name ?? "";
      canvas.setAttribute("role", "img");
      canvas.setAttribute("aria-label", label);
      kind = next?.kind ?? "browser";
      if ((next?.id ?? null) === screen) return;
      screen = next?.id ?? null;
      firstTap = null;
      resetZoom();
      canvas.width = 16;
      canvas.height = 10;
      draw();
    },
    ratio: () => { const f = frames.get(screen); return f ? f.w / f.h : null; },
  };
}
