// A panel that slides up from the bottom. The header with Stop stays free above it.
import { fill, h } from "./dom.js";
import { t } from "./i18n.js";
import { icon } from "./icons.js";

const open = [];   // the last one is on top

// Everything except the header and the top sheet is out of reach while a sheet is open.
function guardBackground() {
  const top = open.at(-1);
  for (const node of document.querySelectorAll("#app > main, #app > nav, #app > .waiting")) node.inert = Boolean(top);
  for (const sheet of open) sheet.wrap.inert = sheet !== top;
}

// foot: buttons that stay in view while the body scrolls. extra: a button at the top right.
export function openSheet({ title, glyph, body, foot, extra, onclose, dismissible = true, className = "" }) {
  const before = document.activeElement;
  const heading = h("h2", { id: `sheet-${Date.now()}`, tabindex: "-1" }, title);
  const close = () => {
    const at = open.indexOf(sheet);
    if (at < 0) return;
    open.splice(at, 1);
    guardBackground();
    sheet.wrap.classList.add("leaving");
    setTimeout(() => sheet.wrap.remove(), 260);
    before?.focus?.({ preventScroll: true });
    onclose?.();
  };
  const content = h("div", { class: "sheet-body" }, body);
  const panel = h("div", { class: `sheet ${className}`, role: "dialog", "aria-labelledby": heading.id },
    h("div", { class: "sheet-head" },
      glyph && h("span", { class: "tile" }, icon(glyph)),
      heading,
      extra,
      dismissible && h("button", { type: "button", class: "round", "aria-label": t("close"), onclick: close }, icon("close"))),
    content,
    foot && h("div", { class: "sheet-foot" }, foot));
  const wrap = h("div", { class: "sheet-wrap" },
    h("div", { class: "sheet-shade", onclick: dismissible ? close : undefined }), panel);
  wrap.addEventListener("keydown", (event) => { if (event.key === "Escape" && dismissible) close(); });
  const sheet = {
    wrap, close,
    setBody: (...nodes) => fill(content, ...nodes),
    setTitle: (text) => { heading.textContent = text; },
  };
  open.push(sheet);
  document.getElementById("app").append(wrap);
  guardBackground();
  heading.focus({ preventScroll: true });
  return sheet;
}

export function closeAllSheets() {
  for (const sheet of [...open]) sheet.close();
}

// A short list of choices, like a menu.
export function openMenu(title, items) {
  const sheet = openSheet({
    title,
    body: h("div", { class: "group" }, items.map(({ text, glyph, danger, run }) =>
      h("button", { type: "button", class: `row ${danger ? "danger" : ""}`, onclick: () => { sheet.close(); run(); } },
        icon(glyph), h("span", { class: "row-main" }, text)))),
  });
  return sheet;
}
