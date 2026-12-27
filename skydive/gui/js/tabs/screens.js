// Screens: one card for each screen, and the ways to add one.
import { api } from "../api.js";
import { kindIcon, kindName } from "../describe.js";
import { busy, button, copyBox, fail, fill, h, toast } from "../dom.js";
import { t } from "../i18n.js";
import { icon } from "../icons.js";
import * as live from "../live.js";
import { openMenu, openSheet } from "../sheet.js";
import { onChange, screens, store } from "../store.js";

export function mountScreens(section, { goTo }) {
  let key = "";
  const cards = h("div", { class: "cards" });
  const add = h("div", { class: "group" }, ["browser", "iphone", "desktop"].map((kind) =>
    h("button", { type: "button", class: "row", onclick: () => (kind === "browser" ? addBrowser(goTo) : pair(kind, goTo)) },
      h("span", { class: `tile ${kind}` }, icon(kindIcon(kind))),
      h("span", { class: "row-main" }, h("span", { class: "row-title" }, t(`add.${kind}`)), h("small", {}, t(`add.${kind}.text`))),
      icon("chevron"))));
  section.append(h("div", { class: "scroll" }, cards, h("h2", { class: "group-title" }, t("screens.add")), add));

  function paint() {
    const next = JSON.stringify([screens(), store.hub?.stopped, store.link]);
    if (next === key) return;
    key = next;
    fill(cards, screens().length ? screens().map((screen) => card(screen, goTo)) : h("p", { class: "none" }, t("screens.none")));
  }
  onChange(paint);
}

function card(screen, goTo) {
  const state = !screen.online ? "offline" : screen.stopped ? "stopped" : screen.busy ? "busy" : "online";
  const size = screen.online && screen.width ? `${screen.width} × ${screen.height}` : "";
  return h("article", { class: "card", "aria-label": screen.name },
    h("div", { class: "card-head" },
      h("span", { class: `tile ${screen.kind}` }, icon(kindIcon(screen.kind))),
      h("div", { class: "row-main" }, h("h3", {}, screen.name), h("small", {}, [kindName(screen.kind), size].filter(Boolean).join(" · "))),
      h("span", { class: `pill ${state}` }, t(`state.${state}`))),
    h("div", { class: "card-foot" },
      button(t("open"), { kind: screen.online ? "primary" : "", onclick: () => goTo("fly", screen.id) }),
      h("button", { type: "button", class: "btn square", "aria-label": t("more.for", { name: screen.name }), onclick: () => menu(screen) }, icon("more"))));
}

function menu(screen) {
  const run = (work, done) => async () => {
    try {
      await work();
      toast(done);
      await live.refresh();
    } catch (error) { fail(error); }
  };
  openMenu(screen.name, [
    { text: t("screen.stop"), glyph: "stop", danger: true, run: run(() => api.stop(screen.id), t("screen.stop.done")) },
    { text: t("screen.resume"), glyph: "play", run: run(() => api.resume(screen.id), t("screen.resume.done")) },
    { text: t("screen.remove"), glyph: "trash", danger: true, run: () => confirmRemove(screen, run(() => api.removeScreen(screen.id), t("screen.remove.done"))) },
  ]);
}

function confirmRemove(screen, run) {
  const sheet = openSheet({
    title: t("screen.remove.ask", { name: screen.name }), glyph: "trash",
    body: [h("p", {}, t(screen.kind === "browser" ? "screen.remove.browser" : "screen.remove.device")),
      h("div", { class: "answers" }, button(t("cancel"), { kind: "big", onclick: () => sheet.close() }),
        button(t("remove"), { kind: "danger big", glyph: "trash", onclick: () => { sheet.close(); run(); } }))],
  });
}

function labelled(id, text, props) {
  return [h("label", { for: id }, text), h("input", { id, name: id, autocomplete: "off", ...props })];
}

function addBrowser(goTo) {
  const go = button(t("add.browser.go"), { kind: "primary big", glyph: "plus", type: "submit" });
  const form = h("form", {
    class: "stack",
    onsubmit: (event) => {
      event.preventDefault();
      const data = new FormData(form);
      busy(go, async () => {
        const made = await api.addBrowser(data.get("name").trim() || t("kind.browser"), webAddress(data.get("url")));
        await live.refresh();
        sheet.close();
        const id = made.id ?? made.screen?.id;
        if (id) goTo("fly", id);
      });
    },
  },
    labelled("name", t("name"), { type: "text", placeholder: t("kind.browser"), maxlength: "40" }),
    labelled("url", t("add.browser.url"), { type: "text", inputmode: "url", autocapitalize: "off", autocorrect: "off", spellcheck: "false", placeholder: "example.com" }),
    go);
  const sheet = openSheet({ title: t("add.browser"), glyph: "browser", body: form });
}

// "example.com" becomes a full web address.
function webAddress(text) {
  const value = text.trim();
  if (!value) return "";
  return /^https?:\/\//i.test(value) ? value : `https://${value}`;
}

function pair(kind, goTo) {
  const go = button(t("pair.go"), { kind: "primary big", type: "submit" });
  const form = h("form", {
    class: "stack",
    onsubmit: (event) => {
      event.preventDefault();
      const name = new FormData(form).get("name").trim() || kindName(kind);
      busy(go, async () => showCode(sheet, kind, name, await api.pair(kind, name), goTo));
    },
  },
    h("p", {}, t(`pair.${kind}.text`)),
    labelled("name", t("name"), { type: "text", placeholder: kindName(kind), maxlength: "40" }), go);
  let stopWatching = () => {};
  const sheet = openSheet({ title: t(`add.${kind}`), glyph: kindIcon(kind), body: form, onclose: () => stopWatching() });
  sheet.onleave = (work) => { stopWatching = work; };
}

function showCode(sheet, kind, name, pairing, goTo) {
  const known = new Set(screens().map((s) => s.id));
  const left = h("p", { class: "note", role: "timer" });
  const ends = Date.now() + pairing.expires_in * 1000;
  const tick = () => {
    const seconds = Math.max(0, Math.round((ends - Date.now()) / 1000));
    left.textContent = seconds ? t("pair.left", { time: `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}` }) : t("pair.over");
    if (!seconds) clearInterval(timer);
  };
  const timer = setInterval(tick, 1000);
  const unhook = onChange(() => {
    const fresh = screens().find((s) => !known.has(s.id) && s.kind === kind && s.online);
    if (!fresh) return;
    sheet.close();
    toast(t("pair.done", { name: fresh.name }));
    goTo("fly", fresh.id);
  });
  sheet.onleave(() => { clearInterval(timer); unhook(); });
  tick();
  sheet.setBody(
    h("ol", { class: "steps" },
      h("li", {}, t(`pair.${kind}.step1`)),
      h("li", {}, t("pair.step2"), copyBox(pairing.command, t("pair.command"))),
      h("li", {}, t("pair.step3"))),
    h("p", { class: "code-label" }, t("pair.code")),
    h("p", { class: "code", "aria-label": [...pairing.code].join(" ") }, pairing.code),
    left,
    h("p", { class: "waiting-line" }, h("i", { class: "spin" }), t("pair.waiting", { name })));
}
