// The installer page. It talks only to the small server in a-Shell that opened it.
const KEY = decodeURIComponent(location.pathname.split("/").pop());
const $ = (id) => document.getElementById(id);

const WORDS = {
  en: {
    files: "Files", download: "Download", apps: "Apps", settings: "Settings",
    ready: "Not installed", installed: "Installed", version: "Version", day: "Date", count: "Files", size: "Size", folder: "Folder", from: "From",
    install: "Install", installing: "Installing", done: "Installed", "done.text": "Skydive is ready. The demo needs no hub.", ok: "OK",
    "none.ready": "Nothing is waiting to be installed.", "none.installed": "Skydive is not installed yet.", get: "Get the newest version",
    loading: "Loading, {size}", loaded: "Loaded and checked", failed: "That did not work: {why}", idle: "Nothing is loading.",
    same: "You already have this version.", newer: "Ready to install", waits: "Open Apps to install it.", "go.apps": "Go to Apps",
    "act.hub": "Open my hub", "act.demo": "Try the demo", "act.new": "Look for a new version", "act.details": "Details", "act.remove": "Delete", cancel: "Cancel",
    "remove.title": "Delete Skydive?", "remove.text": "The files and the saved hub address are deleted from this phone. Your hub is not touched.", removed: "Deleted",
    "removed.text": "Skydive is no longer on this phone.",
    hub: "Your hub", "hub.label": "Address", "hub.hint": "https://my-hub.example", save: "Save and check", checking: "Checking",
    "hub.ok": "The hub answers.", "hub.other": "Something answers there, but it is not a Skydive hub.", "hub.down": "The hub does not answer.", "hub.bad": "That is not a web address.",
    "hub.plain": "This address is not https. Outside your own network your password is not safe there.", "hub.missing": "Enter the address of your hub in Settings first.",
    "hub.opens": "Safari opens your hub.", homescreen: "On the Home Screen", "home.text": "Open your hub in Safari, tap Share, then Add to Home Screen.",
    command: "In a-Shell", "command.text": "Type skydive to open your hub, skydive setup for this page.",
    limits: "This app can not tap inside other apps, iOS allows that to no app. Your hub does that work.",
    close: "Close the installer", closed: "Closed", "closed.text": "Swipe from the left edge to go back to a-Shell.",
    gone: "a-Shell has stopped the installer. Go back and type: skydive setup", back: "Back", "no.files": "No files yet.", items: "{n} files", error: "That did not work.",
    busy: "Something is still loading. Try again in a moment.",
  },
  de: {
    files: "Dateien", download: "Laden", apps: "Apps", settings: "Einstellungen",
    ready: "Nicht installiert", installed: "Installiert", version: "Version", day: "Datum", count: "Dateien", size: "Größe", folder: "Ordner", from: "Quelle",
    install: "Installieren", installing: "Wird installiert", done: "Installiert", "done.text": "Skydive ist bereit. Die Demo braucht keinen Hub.", ok: "OK",
    "none.ready": "Es wartet nichts auf die Installation.", "none.installed": "Skydive ist noch nicht installiert.", get: "Neueste Version laden",
    loading: "Lädt, {size}", loaded: "Geladen und geprüft", failed: "Das hat nicht geklappt: {why}", idle: "Es lädt gerade nichts.",
    same: "Diese Version hast du schon.", newer: "Bereit zum Installieren", waits: "Öffne Apps, um sie zu installieren.", "go.apps": "Zu Apps",
    "act.hub": "Meinen Hub öffnen", "act.demo": "Demo ausprobieren", "act.new": "Nach neuer Version suchen", "act.details": "Details", "act.remove": "Löschen", cancel: "Abbrechen",
    "remove.title": "Skydive löschen?", "remove.text": "Die Dateien und die gespeicherte Hub-Adresse werden von diesem iPhone gelöscht. Dein Hub bleibt, wie er ist.", removed: "Gelöscht",
    "removed.text": "Skydive ist nicht mehr auf diesem iPhone.",
    hub: "Dein Hub", "hub.label": "Adresse", "hub.hint": "https://mein-hub.example", save: "Speichern und prüfen", checking: "Wird geprüft",
    "hub.ok": "Der Hub antwortet.", "hub.other": "Dort antwortet etwas, aber es ist kein Skydive-Hub.", "hub.down": "Der Hub antwortet nicht.", "hub.bad": "Das ist keine Web-Adresse.",
    "hub.plain": "Diese Adresse ist nicht https. Außerhalb deines eigenen Netzes ist dein Passwort dort nicht sicher.", "hub.missing": "Trage zuerst in den Einstellungen die Adresse deines Hubs ein.",
    "hub.opens": "Safari öffnet deinen Hub.", homescreen: "Auf den Home-Bildschirm", "home.text": "Öffne deinen Hub in Safari, tippe auf Teilen und dann auf Zum Home-Bildschirm.",
    command: "In a-Shell", "command.text": "Tippe skydive für deinen Hub und skydive setup für diese Seite.",
    limits: "Diese App kann nicht in anderen Apps tippen, das erlaubt iOS keiner App. Das macht dein Hub.",
    close: "Installer schließen", closed: "Geschlossen", "closed.text": "Wische vom linken Rand, um zu a-Shell zurückzukommen.",
    gone: "a-Shell hat den Installer beendet. Geh zurück und tippe: skydive setup", back: "Zurück", "no.files": "Noch keine Dateien.", items: "{n} Dateien", error: "Das hat nicht geklappt.",
    busy: "Es lädt noch etwas. Versuch es gleich noch einmal.",
  },
};
const lang = (navigator.language || "en").slice(0, 2) === "de" ? "de" : "en";
document.documentElement.lang = lang;
const t = (key, values = {}) => (WORDS[lang][key] ?? key).replace(/\{(\w+)\}/g, (_, name) => values[name] ?? "");
function size(bytes) {
  const [by, unit] = bytes < 1e3 ? [1, "B"] : bytes < 1e6 ? [1e3, "KB"] : [1e6, "MB"];
  return `${new Intl.NumberFormat(lang, { maximumFractionDigits: unit === "MB" ? 1 : 0 }).format(bytes / by)} ${unit}`;
}
const day = (text) => (text ? new Date(`${text}T12:00`).toLocaleDateString(lang, { day: "numeric", month: "short", year: "numeric" }) : "?");
const short = (version) => version.commit?.slice(0, 7) || day(version.day);

const ICONS = {
  files: "M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  download: "M12 3v12m0 0-4.5-4.5M12 15l4.5-4.5M4 17v1.5A2.5 2.5 0 0 0 6.5 21h11a2.5 2.5 0 0 0 2.5-2.5V17",
  apps: "M4 6a2 2 0 0 1 2-2h2.5a2 2 0 0 1 2 2v2.5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zM13.5 6a2 2 0 0 1 2-2H18a2 2 0 0 1 2 2v2.5a2 2 0 0 1-2 2h-2.5a2 2 0 0 1-2-2zM4 15.5a2 2 0 0 1 2-2h2.5a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zM13.5 15.5a2 2 0 0 1 2-2H18a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2h-2.5a2 2 0 0 1-2-2z",
  settings: "M4 7h9m5 0h2M4 17h2m5 0h9M15.5 4.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM8.5 14.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
  file: "M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM14 3v5h5",
  next: "M9 5l7 7-7 7", back: "M15 5l-7 7 7 7",
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name]);
  svg.append(path);
  return svg;
}
function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((c) => c !== undefined && c !== null && c !== false));
  return node;
}

// ---- talking to a-Shell ----
let state = { ready: null, installed: null, job: { state: "idle" }, hub: null };
class Failed extends Error {}
async function call(what, body) {
  let answer;
  try {
    answer = await fetch(`/api/${what}`, { method: body ? "POST" : "GET", headers: { "X-Setup-Key": KEY }, body: body && JSON.stringify(body) });
  } catch {
    $("gone").hidden = false;
    $("gone").textContent = t("gone");
    throw new Failed("gone");
  }
  $("gone").hidden = true;
  const data = await answer.json().catch(() => ({}));
  if (!answer.ok) throw new Failed(data.error ?? "failed");
  return data;
}
async function refresh() {
  state = await call("state");
  paint();
  if (state.job.state === "loading") setTimeout(() => refresh().catch(() => {}), 400);
}
// Runs what a button does and says in words what went wrong.
async function run(work) {
  try { await work(); } catch (error) {
    if (!(error instanceof Failed)) throw error;
    if (error.message !== "gone") tell(t("error"), WORDS[lang][{ busy: "busy", address: "hub.missing", nothing: "none.installed" }[error.message]] ?? "");
  }
}

// ---- windows ----
function tell(title, text, choices = [[t("ok"), null, "strong"]]) {
  const box = $("alert");
  const heading = h("h2", { id: "alert-title" }, title);
  box.setAttribute("aria-labelledby", "alert-title");
  box.replaceChildren(heading, h("p", {}, text), h("div", { class: "choices" }, choices.map(([label, act, kind]) =>
    h("button", { type: "button", class: kind, onclick: () => { box.close(); act?.(); } }, label))));
  if (!box.open) box.showModal();
}
function menu(title, items) {
  const box = $("sheet");
  box.setAttribute("aria-label", title);
  const pick = (act) => () => { box.close(); act?.(); };
  box.replaceChildren(
    h("div", { class: "list" }, h("p", { class: "title" }, title), items.map(([label, act, kind = ""]) => h("button", { type: "button", class: `row ${kind}`, onclick: pick(act) }, label))),
    h("div", { class: "list" }, h("button", { type: "button", class: "row cancel", onclick: pick() }, t("cancel"))));
  box.onclick = (event) => { if (event.target === box) box.close(); };
  box.showModal();
}

// ---- pages ----
const TABS = ["files", "download", "apps", "settings"];
let tab = "apps", segment = null, detail = null, folder = "", files = [];

const row = (label, value) => h("li", { class: "row" }, h("span", { class: "main" }, label), h("span", { class: "value" }, value));
const app = (version, act) => h("button", { type: "button", class: "row app", onclick: act },
  h("img", { class: "logo", src: "/icon.svg", alt: "" }),
  h("span", { class: "main" }, h("b", {}, "Claude Skydive"), h("small", {}, [short(version), version.commit && day(version.day), version.bytes && size(version.bytes)].filter(Boolean).join(" · "))),
  icon("next"));

const PAGES = {
  apps() {
    const now = segment ?? (state.ready || !state.installed ? "ready" : "installed");
    const segments = h("div", { class: "segments", role: "group", "aria-label": t("apps") }, ["ready", "installed"].map((id) =>
      h("button", { type: "button", "aria-pressed": String(id === now), onclick: () => { segment = id; paint(); } }, t(id))));
    const version = state[now];
    if (version) return [segments, h("div", { class: "list" }, app(version, now === "ready" ? () => open("ready") : actions))];
    return [segments, h("div", { class: "none" }, h("p", {}, t(`none.${now}`)),
      h("button", { type: "button", class: "big", onclick: () => run(load) }, t("get")))];
  },
  detail() {
    const version = state[detail];
    if (!version) { detail = null; return PAGES.apps(); }
    return [
      h("div", { class: "list" }, h("button", { type: "button", class: "row blue", onclick: () => { detail = null; paint(); } }, icon("back"), h("span", { class: "main" }, t("back")))),
      h("p", { class: "head" }, t(detail)),
      h("ul", { class: "list" }, row(t("version"), short(version)), row(t("day"), day(version.day)), version.files && row(t("count"), String(version.files)),
        version.bytes && row(t("size"), size(version.bytes)), row(t("folder"), state.folder), row(t("from"), state.source)),
      detail === "ready" && h("button", { type: "button", class: "big", onclick: (event) => run(() => put(event.target)) }, t("install")),
      detail === "ready" && state.installed && version.commit && version.commit === state.installed.commit && h("p", { class: "foot" }, t("same")),
    ];
  },
  download() {
    const { job } = state;
    const loading = job.state === "loading";
    const text = { loading: t("loading", { size: size(job.bytes || 0) }), done: t("loaded"), failed: t("failed", { why: job.error }) }[job.state];
    const waiting = state.ready && !loading;
    return [
      h("div", { class: "list" }, text || waiting
        ? h("div", { class: "row" }, icon("file"), h("span", { class: "main" }, "claude-skydive.zip",
          h("small", { class: job.state === "failed" ? "bad" : loading ? "" : "good", role: "status" }, text ?? t("loaded")),
          job.state !== "failed" && h("span", { class: `bar ${loading ? "run" : ""}`, "aria-hidden": "true" }, h("i"))))
        : h("p", { class: "none" }, t("idle"))),
      h("p", { class: "foot" }, `${state.source ?? ""} · ${state.branch ?? ""}`),
      waiting && h("p", { class: "foot" }, state.installed?.commit && state.installed.commit === state.ready.commit ? t("same") : t("waits")),
      waiting && h("button", { type: "button", class: "big", onclick: () => { segment = "ready"; go("apps"); } }, t("go.apps")),
      h("div", { class: "list apart" }, h("button", { type: "button", class: "row blue", disabled: loading, onclick: () => run(load) }, h("span", { class: "main" }, t("get")))),
    ];
  },
  files() {
    const inside = files.filter((f) => f.path.startsWith(folder));
    const folders = new Map(), plain = [];
    for (const file of inside) {
      const [first, ...rest] = file.path.slice(folder.length).split("/");
      if (rest.length) folders.set(first, [...(folders.get(first) ?? []), file]);
      else plain.push([first, file]);
    }
    const up = () => { folder = folder.split("/").slice(0, -2).map((part) => `${part}/`).join(""); paint(); };
    if (!files.length) return [h("p", { class: "none" }, t("no.files"))];
    return [
      h("p", { class: "head" }, `${state.folder}/${folder}`),
      h("div", { class: "list" },
        folder && h("button", { type: "button", class: "row blue with-icon", onclick: up }, icon("back"), h("span", { class: "main" }, t("back"))),
        [...folders].map(([name, list]) => h("button", { type: "button", class: "row with-icon", onclick: () => { folder += `${name}/`; paint(); scrollTo(0, 0); } },
          icon("files"), h("span", { class: "main" }, name, h("small", {}, `${t("items", { n: list.length })} · ${size(list.reduce((sum, f) => sum + f.bytes, 0))}`)), icon("next"))),
        plain.map(([name, file]) => h("div", { class: "row with-icon" }, icon("file"), h("span", { class: "main" }, name, h("small", {}, size(file.bytes)))))),
    ];
  },
  settings() {
    const said = h("p", { class: "foot", role: "status" });
    const field = h("input", { id: "hub", type: "url", inputmode: "url", autocomplete: "off", autocapitalize: "off", autocorrect: "off", spellcheck: "false", placeholder: t("hub.hint") });
    field.value = state.hub ?? "";
    const save = h("button", { type: "button", class: "row blue", onclick: () => run(() => saveHub(field, said, save)) }, h("span", { class: "main" }, t("save")));
    return [
      h("p", { class: "head" }, t("hub")),
      h("div", { class: "list" }, h("label", { class: "field" }, h("span", {}, t("hub.label")), field), save), said,
      h("p", { class: "head" }, t("homescreen")), h("div", { class: "list" }, h("p", { class: "row" }, t("home.text"))),
      h("p", { class: "head" }, t("command")), h("div", { class: "list" }, h("p", { class: "row" }, t("command.text"))),
      h("p", { class: "foot" }, t("limits")),
      h("p", { class: "head" }), h("div", { class: "list" }, h("button", { type: "button", class: "row red", onclick: () => run(shut) }, h("span", { class: "main" }, t("close")))),
    ];
  },
};

function paint() {
  const page = $("page");
  if (tab === "settings" && page.contains(document.activeElement) && document.activeElement.id === "hub") return;   // do not take the field away while typing
  $("title").textContent = tab === "apps" && detail ? "Claude Skydive" : t(tab);
  page.replaceChildren(...PAGES[tab === "apps" && detail ? "detail" : tab]().filter(Boolean));
  for (const button of $("tabs").children) {
    if (button.dataset.tab === tab) button.setAttribute("aria-current", "page"); else button.removeAttribute("aria-current");
  }
}
function go(next) {
  if (next === "apps") detail = null;
  tab = next;
  folder = "";
  paint();
  scrollTo(0, 0);
  if (next === "files") run(async () => { files = (await call("files")).files; if (tab === "files") paint(); });
}
function open(which) { detail = which; paint(); scrollTo(0, 0); }

// ---- what the buttons do ----
async function load() { await call("download", {}); go("download"); await refresh(); }
async function put(button) {
  button.disabled = true;
  button.textContent = t("installing");
  try { await call("install", {}); } finally { button.disabled = false; button.textContent = t("install"); }
  detail = null;
  segment = "installed";
  await refresh();
  tell(t("done"), t("done.text"), [[t("ok")], [t("act.demo"), () => run(demo), "strong"]]);
}
async function demo() { location.href = (await call("demo", {})).url; }
async function openHub() {
  if (!state.hub) { go("settings"); return tell(t("hub"), t("hub.missing")); }
  await call("open-hub", {});
  return tell(t("hub"), t("hub.opens"));
}
function actions() {
  menu("Claude Skydive", [[t("act.hub"), () => run(openHub)], [t("act.demo"), () => run(demo)], [t("act.new"), () => run(load)],
    [t("act.details"), () => open("installed")], [t("act.remove"), askRemove, "red"]]);
}
function askRemove() {
  tell(t("remove.title"), t("remove.text"), [[t("cancel"), null, "strong"], [t("act.remove"), () => run(async () => {
    await call("remove", {});
    segment = null;
    files = [];
    await refresh();
    tell(t("removed"), t("removed.text"));
  }), "red"]]);
}
async function saveHub(field, said, button) {
  const show = (key, good) => { said.textContent = t(key); said.className = `foot ${good ? "good" : "bad"}`; };
  let saved;
  try { saved = await call("hub", { url: field.value }); } catch (error) {
    if (error.message !== "address") throw error;
    return show("hub.bad");
  }
  state.hub = field.value = saved.hub;
  said.className = "foot";
  said.textContent = t("checking");
  button.disabled = true;
  try {
    const { result } = await call("check", {});
    show(`hub.${result}`, result === "ok");
    if (saved.plain) said.textContent += ` ${t("hub.plain")}`;
  } finally { button.disabled = false; }
}
async function shut() { await call("close", {}); tell(t("closed"), t("closed.text")); }

$("tabs").setAttribute("aria-label", "Installer");
$("tabs").append(...TABS.map((id) => {
  const button = h("button", { type: "button", onclick: () => go(id) }, icon(id), h("span", {}, t(id)));
  button.dataset.tab = id;
  return button;
}));
// Coming back from the demo, Safari may show an old copy of the page.
addEventListener("pageshow", (event) => { if (event.persisted) refresh().catch(() => {}); });
refresh().then(() => { if (state.job.state === "loading") go("download"); }).catch(() => paint());
