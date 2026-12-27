// Questions that only the owner can answer. They slide up over every tab.
import { api } from "./api.js";
import { describe } from "./describe.js";
import { busy, button, clock, fill, h, toast } from "./dom.js";
import { frames, onFrame } from "./frames.js";
import { fromHub, t } from "./i18n.js";
import { icon } from "./icons.js";
import * as live from "./live.js";
import { openSheet } from "./sheet.js";
import { onChange, screenById, store, update } from "./store.js";

// The card can appear while the owner is tapping something else.
// Allow stays off for a moment so that tap cannot hit it.
const SETTLE_MS = 900;

let shown = null;     // {id, sheet}
let later = false;    // the owner wants to look first
let bar;

export function mountApprovals(app, goTo) {
  bar = h("button", { type: "button", class: "waiting", hidden: true, onclick: () => { later = false; sync(goTo); } });
  app.append(bar);
  onChange((_, patch) => { if ("approvals" in patch || "hub" in patch) sync(goTo); });
  onFrame((screen) => { if (shown?.approval.screen === screen) drawTarget(shown); });
}

function sync(goTo) {
  const list = store.approvals;
  if (shown && !list.some((a) => a.id === shown.id)) hide();
  if (!list.length) later = false;
  bar.hidden = !(later && list.length);
  if (later) fill(bar, icon("shield"), h("span", {}, t("approval.waiting", { n: list.length })), icon("chevron"));
  if (!later && !shown && list.length) show(list[0], goTo);
  if (shown) shown.count.textContent = list.length > 1 ? t("approval.count", { n: list.length }) : "";
}

function hide() {
  const old = shown;
  shown = null;
  old.sheet.close();
  live.watch(store.screen);
}

function show(approval, goTo) {
  const screen = screenById(approval.screen);
  const count = h("span", { class: "count" });
  const canvas = h("canvas", { class: "target", hidden: true, role: "img", "aria-label": t("approval.picture") });
  const allow = button(t("allow"), { kind: "primary big", glyph: "check", disabled: true });
  const deny = button(t("deny"), { kind: "big", glyph: "close" });
  const answer = (yes, pressed) => busy(pressed, async () => {
    let result;
    if (!yes) store.saidNo = Date.now();   // before the hub knows, so the pilot's answer can not be faster
    try {
      result = await api.answer(approval.id, yes);
    } catch (error) {
      // Stopped, answered already, or the hub wants a moment. The new state tells which.
      if (!yes) store.saidNo = 0;
      await live.refresh().catch(() => {});
      throw error;
    }
    update({ approvals: store.approvals.filter((a) => a.id !== approval.id) });
    if (yes && result.done === false && result.note) toast(fromHub(result.note), "bad");
  });
  allow.addEventListener("click", () => answer(true, allow));
  deny.addEventListener("click", () => answer(false, deny));

  const sheet = openSheet({
    title: t("approval.title"), glyph: "shield", dismissible: false, className: "approval",
    body: [
      h("p", { class: "approval-text" }, fromHub(approval.text)),
      h("div", { class: "exact" },
        canvas,
        h("dl", {},
          h("dt", {}, t("approval.action")), h("dd", {}, describe(approval.action)),
          h("dt", {}, t("approval.screen")), h("dd", {}, screen?.name ?? approval.screen),
          h("dt", {}, t("approval.asked")), h("dd", {}, clock(approval.ts), " ", count))),
      h("p", { class: "note" }, t("approval.note")),
    ],
    foot: h("div", { class: "answers" }, deny, allow),
    extra: h("button", {
      type: "button", class: "btn small", "aria-label": t("approval.look"),
      onclick: () => { later = true; hide(); goTo("fly", approval.screen); sync(goTo); },
    }, h("span", {}, t("approval.look.short"))),
  });
  shown = { id: approval.id, approval, sheet, canvas, count };
  setTimeout(() => { allow.disabled = false; }, SETTLE_MS);
  live.watch(approval.screen);
  drawTarget(shown);
}

// Cuts out the part of the picture around the spot, with a ring on it.
function drawTarget({ approval, canvas }) {
  const frame = frames.get(approval.screen);
  const { x, y } = approval.action ?? {};
  if (!frame || !Number.isFinite(x) || !Number.isFinite(y)) return;
  const width = 640, height = 300;
  const cutW = Math.min(frame.w, Math.max(frame.w * 0.55, 420));
  const cutH = Math.min(frame.h, cutW * height / width);
  const px = x / 1000 * frame.w, py = y / 1000 * frame.h;
  const left = Math.min(Math.max(0, px - cutW / 2), frame.w - cutW);
  const top = Math.min(Math.max(0, py - cutH / 2), frame.h - cutH);
  const scale = width / cutW;
  canvas.width = width;
  canvas.height = Math.round(cutH * scale);
  canvas.hidden = false;
  const pen = canvas.getContext("2d");
  pen.drawImage(frame.image, left, top, cutW, cutH, 0, 0, canvas.width, canvas.height);
  for (const [color, line] of [["#fff", 11], ["#c8201a", 6]]) {
    pen.beginPath();
    pen.arc((px - left) * scale, (py - top) * scale, 30, 0, 7);
    pen.lineWidth = line;
    pen.strokeStyle = color;
    pen.stroke();
  }
}
