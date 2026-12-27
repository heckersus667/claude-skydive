// Fly: the live picture, touch control, and a text box for the pilot or the keyboard.
import { api } from "../api.js";
import { whoIcon, whoName } from "../describe.js";
import { button, clock, fail, fill, h, segmented, toast } from "../dom.js";
import { frames, onFrame } from "../frames.js";
import { fromHub, t } from "../i18n.js";
import { icon } from "../icons.js";
import { createStage } from "../stage.js";
import { splitSteps } from "../steps.js";
import { currentScreen, onChange, recall, remember, store } from "../store.js";
import { canListen, listen, listening, stopListening } from "../voice.js";

const KEYS = [["Enter", "⏎"], ["Backspace", "⌫"], ["Tab", "⇥"], ["Escape", "esc"], ["ArrowUp", "↑"], ["ArrowDown", "↓"], ["ArrowLeft", "←"], ["ArrowRight", "→"]];

export function mountFly(section, { goTo }) {
  let mode = "pilot";     // pilot | type | open
  let flying = false;

  // ---- live picture ----
  const badge = h("span", { class: "badge" });
  const unzoom = h("button", { type: "button", class: "round unzoom", hidden: true, "aria-label": t("fly.unzoom"), onclick: () => stage.resetZoom() }, icon("fit"));
  const stage = createStage({ onact: touch, onzoom: (on) => { unzoom.hidden = !on; } });
  const hint = h("span", { class: "touch-hint", hidden: recall("touched", false) }, t("fly.hint"));
  const cover = h("div", { class: "cover" });
  const viewer = h("div", { class: "viewer" }, stage.node, cover, unzoom);
  const strip = h("div", { class: "strip" }, badge, hint);

  // ---- what happened last ----
  const recent = h("ol", { class: "recent", "aria-label": t("fly.recent") });

  // ---- text box ----
  const field = h("textarea", { id: "say", rows: "1", autocomplete: "off", enterkeyhint: "send" });
  const mic = h("button", { type: "button", class: "round", "aria-label": t("mic"), onclick: speak }, icon("mic"));
  const send = h("button", { type: "submit", class: "round go", "aria-label": t("send") }, icon("send"));
  const keys = h("div", { class: "keys", hidden: true, role: "group", "aria-label": t("keys") }, KEYS.map(([name, sign]) =>
    h("button", { type: "button", "aria-label": t(`key.${name}`), onclick: () => touch({ action: "key", text: name }) }, sign)));
  const modes = segmented(["pilot", "type", "open"].map((m) => [m, t(`mode.${m}`)]), mode, setMode, t("mode.label"));
  const form = h("form", { class: "composer", onsubmit: (event) => { event.preventDefault(); submit(); } },
    modes, keys, h("div", { class: "say" }, field, mic, send));
  field.addEventListener("input", grow);
  field.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); submit(); }
  });

  const flyer = h("div", { class: "flyer" }, viewer, strip, recent, form);
  const none = h("div", { class: "empty-state" },
    h("span", { class: "tile big" }, icon("screens")), h("h2", {}, t("fly.none")), h("p", {}, t("fly.none.text")),
    button(t("screens.add"), { kind: "primary big", glyph: "plus", onclick: () => goTo("screens") }));
  section.append(flyer, none);

  function setMode(next) {
    mode = next;
    keys.hidden = mode !== "type";
    field.placeholder = t(mode === "open" && currentScreen()?.kind !== "browser" ? "say.open.app" : `say.${mode}`);
    field.setAttribute("aria-label", field.placeholder);
    // Exact text must reach the screen unchanged.
    const plain = mode !== "pilot";
    field.setAttribute("autocorrect", plain ? "off" : "on");
    field.setAttribute("autocapitalize", plain ? "off" : "sentences");
    field.setAttribute("spellcheck", String(!plain));
    field.setAttribute("inputmode", mode === "open" && currentScreen()?.kind === "browser" ? "url" : "text");
  }

  function grow() {
    field.style.height = "";
    if (field.value) field.style.height = `${Math.min(field.scrollHeight, 120)}px`;
  }

  // ---- sending ----
  function blocked() {
    const screen = currentScreen();
    if (store.link !== "up") return t("error.offline");
    if (store.hub?.stopped || screen?.stopped) return t("blocked.stopped");
    if (!screen?.online) return t("blocked.offline");
    return "";
  }

  async function touch(action) {
    const why = blocked();
    if (why) return toast(why, "bad");
    if (!hint.hidden) { hint.hidden = true; remember("touched", true); }
    try { return await api.act(store.screen, action); } catch (error) { return fail(error); }
  }

  async function submit() {
    const text = field.value;
    if (!text.trim()) return field.focus();
    const why = blocked();
    if (why) return toast(why, "bad");
    stopListening();
    field.value = "";
    grow();
    if (mode === "type") return touch({ action: "type", text });
    if (mode === "open") return touch({ action: "open", text: text.trim() });
    return fly(text);
  }

  async function fly(text) {
    const began = Date.now();
    flying = true;
    paint();
    try {
      const result = await api.fly(store.screen, splitSteps(text));
      if (result.status === "need_claude" && store.saidNo >= began) return toast(t("pilot.no"));
      if (result.status === "need_claude") toast(t("pilot.unsure", { text: fromHub(result.question ?? "") }));
      if (result.status === "need_approval") toast(t("pilot.waits"));
      if (result.status !== "done") putBack((result.steps_left ?? []).join("; "));
    } catch (error) {
      putBack(text);
      fail(error);
    } finally {
      flying = false;
      paint();
    }
  }

  // What was not done goes back into the text box, so nothing is lost.
  function putBack(text) {
    if (field.value || mode !== "pilot") return;
    field.value = text;
    grow();
  }

  function speak() {
    if (listening()) return stopListening();
    if (!canListen()) return keyboardMic();
    const before = field.value ? `${field.value.trim()} ` : "";
    mic.classList.add("hearing");
    mic.setAttribute("aria-label", t("mic.stop"));
    listen(document.documentElement.lang, (text) => { field.value = before + text; grow(); }, (problem) => {
      mic.classList.remove("hearing");
      mic.setAttribute("aria-label", t("mic"));
      if (problem === "refused") keyboardMic();
      else if (problem) toast(t(`mic.${problem}`), "bad");
    });
  }

  function keyboardMic() {
    field.focus();
    toast(t("mic.keyboard"));
  }

  // ---- painting ----
  function layout() {
    // Wide pictures only take the height they need, the rest shows what happened.
    const ratio = stage.ratio();
    viewer.style.aspectRatio = ratio ? String(ratio) : "16 / 10";
    flyer.classList.toggle("tall", Boolean(ratio && ratio < 1));
  }

  function paint() {
    const screen = currentScreen();
    none.hidden = Boolean(screen) || !store.hub;
    flyer.hidden = !none.hidden;
    if (!screen) return;
    stage.show(screen);
    const state = store.link !== "up" ? "away" : store.hub?.stopped || screen.stopped ? "stopped" : !screen.online ? "offline"
      : screen.busy || flying ? "busy" : "live";
    const frame = frames.get(screen.id);
    badge.className = `badge ${state}`;
    badge.textContent = t(`live.${state}`);
    viewer.classList.toggle("dim", state === "away" || state === "offline");
    cover.hidden = Boolean(frame);
    cover.textContent = screen.online ? t("fly.waiting") : t("fly.offline");
    mic.classList.toggle("fallback", !canListen());
    paintRecent(screen.id);
    layout();
  }

  let recentKey = null;
  function paintRecent(screen) {
    const list = store.events.filter((e) => !e.screen || e.screen === screen).slice(0, 12);
    const key = list.map((e) => e.id).join();
    if (key === recentKey) return;
    recentKey = key;
    fill(recent, list.length ? list.map((e) => h("li", {},
      h("span", { class: `who ${whoIcon(e.who)}`, role: "img", "aria-label": whoName(e.who) }, icon(whoIcon(e.who))),
      h("span", { class: "what" }, fromHub(e.text)),
      h("time", {}, clock(e.ts)))) : h("li", { class: "quiet" }, t("activity.none")));
  }

  onChange(paint);
  onFrame(() => { cover.hidden = frames.has(store.screen); layout(); });
  setMode(mode);
  paint();
}
