// Settings: how careful the hub is, connecting Claude, the pilot, this phone.
import { api } from "../api.js";
import { busy, button, clock, copyBox, fail, fill, h, segmented, toast } from "../dom.js";
import { applyLanguage, languageChoice, t } from "../i18n.js";
import { icon } from "../icons.js";
import * as live from "../live.js";
import { openSheet } from "../sheet.js";
import { isDemo, onChange, store } from "../store.js";

// Only the iPhone app offers this. It takes the owner back to its start screen.
const app = window.webkit?.messageHandlers?.skydive;

const installed = () => navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;

export function mountSettings(section) {
  const modeText = h("p", { class: "note" });
  const modes = segmented([["ask", t("safety.ask")], ["auto", t("safety.auto")]], "ask", async (mode) => {
    try { await api.setMode(mode); await live.refresh(); } catch (error) { fail(error); paint(); }
  }, t("safety"));
  const claude = h("small", {});
  const claudePill = h("span", { class: "pill" });
  const pilot = h("small", {});
  const pilotPill = h("span", { class: "pill" });
  const about = h("small", {});

  const language = h("select", { id: "language", onchange: () => { applyLanguage(language.value); location.reload(); } },
    [["auto", t("language.auto")], ["en", "English"], ["de", "Deutsch"]].map(([value, text]) => h("option", { value }, text)));
  language.value = languageChoice();

  const logout = h("button", { type: "button", class: "row danger", onclick: () => busy(logout, async () => {
    await api.logout();
    location.reload();
  }) }, icon("logout"), h("span", { class: "row-main" }, t("logout")));

  section.append(h("div", { class: "scroll" },
    h("h2", { class: "group-title" }, t("safety")),
    h("div", { class: "group pad" }, modes, modeText),

    h("h2", { class: "group-title" }, t("brain")),
    h("div", { class: "group" },
      row("claude", "Claude", claude, claudePill, connectClaude),
      row("pilot", t("who.pilot"), pilot, pilotPill)),

    h("h2", { class: "group-title" }, t("phone")),
    h("div", { class: "group" },
      app ? row("iphone", t(isDemo() ? "app.demo" : "app.hub"), h("small", {}, t(isDemo() ? "app.demo.text" : "app.hub.text")), null, () => app.postMessage("leave"))
        : [row("install", t("install"), h("small", {}, t(installed() ? "install.done" : "install.text")), null, showInstall),
          row("iphone", "a-Shell mini", h("small", {}, t("ashell.text")), null, showAshell)],
      h("div", { class: "row" }, h("span", { class: "tile" }, icon("globe")),
        h("label", { class: "row-main row-title", for: "language" }, t("language")), language)),

    h("div", { class: "group last" }, logout),
    h("p", { class: "about" }, about)));

  function paint() {
    const hub = store.hub;
    if (!hub) return;
    modes.pick(hub.mode);
    modeText.textContent = t(`safety.${hub.mode}.text`);
    const seen = hub.claude?.last_seen;
    claude.textContent = hub.claude?.connected ? t("claude.on") : seen ? t("claude.seen", { time: clock(seconds(seen)) }) : t("claude.off");
    pill(claudePill, hub.claude?.connected, "state.connected", "state.connect");
    pilot.textContent = hub.pilot?.name ?? t("pilot.none");
    pill(pilotPill, hub.pilot?.ready, "state.ready", "state.notready");
    about.textContent = `Claude Skydive ${hub.version} · ${location.host}`;
  }
  onChange(paint);
}

// The hub may send seconds or an ISO date.
const seconds = (value) => (typeof value === "number" ? value : Date.parse(value) / 1000);

function pill(node, on, yes, no) {
  node.className = `pill ${on ? "online" : ""}`;
  node.textContent = t(on ? yes : no);
}

function row(glyph, title, small, extra, run) {
  const inner = [h("span", { class: `tile ${glyph}` }, icon(glyph)), h("span", { class: "row-main" }, h("span", { class: "row-title" }, title), small), extra];
  return run ? h("button", { type: "button", class: "row", onclick: run }, inner, icon("chevron")) : h("div", { class: "row" }, inner);
}

const steps = (keys) => h("ol", { class: "steps" }, keys.map((key) => h("li", {}, t(key))));

async function connectClaude() {
  const cutOff = button(t("claude.cut"), { kind: "danger big" });
  cutOff.addEventListener("click", () => busy(cutOff, async () => {
    await api.cutOffClaude();
    await live.refresh();
    sheet.close();
    toast(t("claude.cut.done"));
  }));
  const place = h("div", {}, h("p", { class: "waiting-line" }, h("i", { class: "spin" })));
  const sheet = openSheet({
    title: t("connect"), glyph: "claude",
    body: [h("p", {}, t("connect.text")), place, steps(["connect.1", "connect.2", "connect.3", "connect.4"]),
      h("a", { class: "btn big", href: "https://claude.ai", target: "_blank", rel: "noopener noreferrer" }, h("span", {}, t("connect.open"))),
      h("p", { class: "note" }, t("connect.note")),
      store.hub?.claude?.connected && cutOff],
  });
  try {
    const { url } = await api.connector();
    fill(place, copyBox(url, t("connect.url")), !url.startsWith("https://") && h("p", { class: "problem" }, t("connect.http")));
  } catch (error) {
    fail(error);
    fill(place, h("p", { class: "problem" }, t("error.general")));
  }
}

function showInstall() {
  openSheet({
    title: t("install"), glyph: "install",
    body: [h("p", {}, t("install.why")), steps(["install.1", "install.2", "install.3"]), h("p", { class: "note" }, t("install.note"))],
  });
}

function showAshell() {
  openSheet({
    title: "a-Shell mini", glyph: "iphone",
    body: [h("p", {}, t("ashell.what")), steps(["ashell.1", "ashell.2", "ashell.3"]), h("p", { class: "note" }, t("ashell.note"))],
  });
}
