// Starts the app: login, header with Stop, tabs and the live line to the hub.
import { api, setLoggedOutHandler } from "./api.js";
import { mountApprovals } from "./approvals.js";
import { busy, button, fail, fill, h, toast } from "./dom.js";
import { forgetFrames } from "./frames.js";
import { applyLanguage, t } from "./i18n.js";
import { icon } from "./icons.js";
import * as live from "./live.js";
import { showLogin } from "./login.js";
import { closeAllSheets } from "./sheet.js";
import { currentScreen, isDemo, onChange, recall, remember, screens, store, update } from "./store.js";
import { mountActivity } from "./tabs/activity.js";
import { mountFly } from "./tabs/fly.js";
import { mountScreens } from "./tabs/screens.js";
import { mountSettings } from "./tabs/settings.js";
import { followViewport, measureBars } from "./viewport.js";

const TABS = [["fly", mountFly], ["screens", mountScreens], ["activity", mountActivity], ["settings", mountSettings]];
const app = document.getElementById("app");
let built = false;
let lens;

function build() {
  built = true;
  const title = h("h1", { class: "title" });
  const picker = h("button", { type: "button", class: "picker", "aria-label": t("fly.pick"), onclick: () => goTo("screens") });
  const stop = h("button", { type: "button", class: "stop", onclick: stopEverything });
  const banner = h("div", { class: "banner", role: "status" });
  const main = h("main", {});
  lens = h("i", { class: "lens", "aria-hidden": "true" });
  const nav = h("nav", { class: "tabs", "aria-label": t("tabs") }, lens);

  for (const [id, mount] of TABS) {
    const section = h("section", { id: `tab-${id}`, class: `tab tab-${id}`, "aria-label": t(`tab.${id}`), hidden: true });
    mount(section, { goTo });
    main.append(section);
    const tab = h("button", { type: "button", onclick: () => goTo(id) }, icon(id), h("span", {}, t(`tab.${id}`)));
    tab.dataset.tab = id;
    nav.append(tab);
  }

  fill(app, h("header", { class: "top" }, title, picker, stop), banner, main, nav);
  mountApprovals(app, goTo);
  measureBars(app);

  const paint = () => {
    const stopped = Boolean(store.hub?.stopped);
    title.textContent = t(`tab.${store.tab}`);
    const screen = currentScreen();
    title.hidden = store.tab === "fly" && Boolean(screen);
    picker.hidden = !title.hidden;
    if (screen) fill(picker, h("i", { class: `dot ${screen.online ? "on" : ""}` }), h("span", {}, screen.name), icon("down"));
    stop.disabled = stopped;
    fill(stop, icon("stop"), h("span", {}, stopped ? t("stopped") : stopping ? t("stopping") : t("stop")));
    stop.setAttribute("aria-label", stopped ? t("stopped.all") : t("stop.all"));
    paintBanner(banner, stopped);
  };
  onChange(paint);
  onChange((_, patch) => { if ("hub" in patch) keepScreen(); });
  addEventListener("hashchange", readHash);
  paint();
}

let bannerState = null;
function paintBanner(banner, stopped) {
  const one = !stopped && store.tab === "fly" && currentScreen()?.stopped ? store.screen : null;
  const next = store.link === "down" ? "down" : stopped || one ? "stopped" : isDemo() ? "demo" : "";
  if (`${next}${one}` === bannerState) return;
  bannerState = `${next}${one}`;
  banner.className = `banner ${next}`;
  if (next === "down") fill(banner, h("i", { class: "spin" }), h("span", {}, t("link.down")));
  else if (next === "stopped") {
    const resume = button(t("resume"), { kind: "small", glyph: "play" });
    resume.addEventListener("click", () => busy(resume, async () => { await api.resume(one); await live.refresh(); toast(t("resumed")); }));
    fill(banner, h("span", {}, t(one ? "stopped.one" : "stopped.all")), resume);
  } else if (next === "demo") fill(banner, h("span", {}, t("demo")));
  else fill(banner);
}

// Stop must get through. If the hub does not answer, it is tried again until it does.
let stopping = false;
async function stopEverything() {
  if (stopping) return;
  stopping = true;
  update({});
  let warned = false;
  for (;;) {
    try {
      await api.stop();
      break;
    } catch (error) {
      if (error.status === 401) break;
      if (!warned) toast(t("stop.retry"), "bad");
      warned = true;
      await new Promise((resolve) => setTimeout(resolve, 700));
    }
  }
  stopping = false;
  await live.refresh().catch(fail);
}

function goTo(tab, screen) {
  if (!TABS.some(([id]) => id === tab)) tab = "fly";
  if (screen) choose(screen);
  for (const [id] of TABS) document.getElementById(`tab-${id}`).hidden = id !== tab;
  for (const item of app.querySelectorAll(".tabs button")) {
    if (item.dataset.tab === tab) item.setAttribute("aria-current", "page");
    else item.removeAttribute("aria-current");
  }
  glide(TABS.findIndex(([id]) => id === tab));
  update({ tab });
  if (location.hash !== `#${tab}`) history.replaceState(null, "", `#${tab}`);
}

// The lens under the chosen tab glides over and stretches a little on the way, like a drop.
function glide(to) {
  const from = Number(lens.style.getPropertyValue("--at") || to);
  lens.style.setProperty("--at", to);
  if (from === to || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  lens.animate({ scale: ["1 1", "1.16 .9", ".97 1.04", "1 1"] }, { duration: 420, easing: "ease-out" });
}

const readHash = () => goTo(location.hash.slice(1));

function choose(screen) {
  if (store.screen === screen) return;
  update({ screen });
  remember("screen", screen);
  live.watch(screen);
}

// Keeps the chosen screen, or takes the first one that is there.
function keepScreen() {
  const list = screens();
  if (list.some((s) => s.id === store.screen)) return;
  const saved = recall("screen");
  const next = list.find((s) => s.id === saved) ?? list.find((s) => s.online) ?? list[0];
  if (next) choose(next.id);
  else if (store.screen) update({ screen: null });
}

function enter() {
  if (!built) build();
  app.hidden = false;
  readHash();
  live.start();
}

function leave() {
  live.stopLive();
  forgetFrames();
  if (built) closeAllSheets();
  remember("events", null);
  update({ hub: null, events: [], approvals: [], screen: null });
  showLogin(enter);
}

async function start() {
  applyLanguage();
  followViewport();
  live.reconnectWhenBack();
  setLoggedOutHandler(leave);
  if ("serviceWorker" in navigator && isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});
  try {
    update({ hub: await api.state() });
  } catch (error) {
    if (error.status === 401) return;    // the handler shows the login
    update({ link: "down" });            // the saved app opens and keeps trying
  }
  enter();
}

start();
