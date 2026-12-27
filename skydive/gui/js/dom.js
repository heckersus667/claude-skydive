// Small helpers to build the page. Text always goes in as text, never as HTML.
import { fromHub, t } from "./i18n.js";
import { icon } from "./icons.js";

export function h(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (key in node && typeof value === "boolean") node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export function fill(node, ...children) {
  node.replaceChildren(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

let toastTimer;
export function toast(text, kind = "") {
  const box = document.getElementById("toast");
  box.textContent = text;
  box.className = `toast show ${kind}`;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { box.className = "toast"; }, Math.max(2600, text.length * 70));
}

export function fail(error) {
  if (error?.status === 401) return;
  if (error?.status === 0) toast(t("error.offline"), "bad");
  else toast(fromHub(error?.message) || t("error.general"), "bad");
}

// Runs an action from a button and blocks the button until it is finished.
export async function busy(button, work) {
  if (button.getAttribute("aria-busy") === "true") return undefined;
  button.setAttribute("aria-busy", "true");
  try {
    return await work();
  } catch (error) {
    fail(error);
    return undefined;
  } finally {
    button.removeAttribute("aria-busy");
  }
}

export function button(label, { kind = "", glyph, onclick, ...rest } = {}) {
  return h("button", { type: "button", class: `btn ${kind}`, onclick, ...rest }, glyph && icon(glyph), h("span", {}, label));
}

// A value the owner needs elsewhere, with a big copy button.
export function copyBox(value, label) {
  const field = h("code", { class: "copy-value" }, value);
  const text = h("span", {}, t("copy"));
  const action = h("button", {
    type: "button", class: "btn small", "aria-label": `${t("copy")}: ${label}`,
    onclick: async () => {
      const ok = await copyText(value, field);
      text.textContent = ok ? t("copied") : t("copy.manual");
      setTimeout(() => { text.textContent = t("copy"); }, 2200);
    },
  }, icon("copy"), text);
  return h("div", { class: "copy" }, field, action);
}

async function copyText(value, field) {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    // No clipboard on plain http: select the text so it can be copied by hand.
    const range = document.createRange();
    range.selectNodeContents(field);
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    try { return document.execCommand("copy"); } catch { return false; }
  }
}

export function segmented(options, value, onpick, label) {
  const group = h("div", { class: "segmented", role: "radiogroup", "aria-label": label });
  const pick = (next, focus) => {
    for (const item of group.children) {
      const on = item.dataset.value === next;
      item.setAttribute("aria-checked", String(on));
      item.tabIndex = on ? 0 : -1;
      if (on && focus) item.focus();
    }
  };
  for (const [id, text] of options) {
    const item = h("button", { type: "button", role: "radio", onclick: () => { pick(id); onpick(id); } }, text);
    item.dataset.value = id;
    group.append(item);
  }
  group.addEventListener("keydown", (event) => {
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const ids = options.map(([id]) => id);
    const now = ids.indexOf(event.target.dataset.value);
    const next = ids[(now + step + ids.length) % ids.length];
    pick(next, true);
    onpick(next);
  });
  pick(value);
  group.pick = pick;
  return group;
}

export const clock = (ts) => new Date(ts * 1000).toLocaleTimeString(document.documentElement.lang, { hour: "numeric", minute: "2-digit" });
