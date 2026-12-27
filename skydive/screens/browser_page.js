// Reads a web page for the hub: controls on screen, and what a tap or the Enter key would hit.
// It never reads the value of a field. It runs as one call and leaves nothing behind for the page to change.
([method, ...args]) => {
  const CONTROL = "a[href],button,input:not([type=hidden]),textarea,select,summary,label,option,[role=button],[role=link],[role=checkbox]," +
    "[role=radio],[role=switch],[role=tab],[role=menuitem],[role=menuitemcheckbox],[role=menuitemradio],[role=option],[role=textbox],[role=searchbox]," +
    "[role=combobox],[role=slider],[role=spinbutton],[role=treeitem],[onclick],[contenteditable=''],[contenteditable=true],[tabindex]:not([tabindex='-1'])";
  const SECRET = /pass(word|code|wd|phrase)|passwort|kennwort|one.?time|\botp\b|\b2fa\b|\bmfa\b|\bpin\b|cvv|cvc|csc|security.?code|card.?num|cardnumber|kartennummer|\biban\b|\bssn\b|recovery.?(code|key)|secret|api.?key|token/i;
  const SECRET_FILL = /password|one-time-code|cc-/;
  const clean = (text, max = 80) => (text || "").replace(/\s+/g, " ").trim().slice(0, max);

  const parent = (node) => node.assignedSlot || node.parentElement || (node.getRootNode && node.getRootNode().host) || null;
  const up = (node, test, steps = 30) => {
    for (let n = node; n && steps-- > 0; n = parent(n)) if (n.nodeType === 1 && test(n)) return n;
    return null;
  };
  const isField = (el) => /^(TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable ||
    (el.tagName === "INPUT" && !/^(button|submit|reset|image|checkbox|radio|range|color|file)$/.test(el.type)) ||
    /^(textbox|searchbox)$/.test(el.getAttribute("role") || "");

  const name = (el) => {
    const byId = (el.getAttribute("aria-labelledby") || "").split(/\s+/).map((id) => id && el.getRootNode().getElementById?.(id)?.innerText).filter(Boolean).join(" ");
    let text = clean(el.getAttribute("aria-label") || byId);
    if (!text && el.labels && el.labels.length) text = clean(el.labels[0].innerText);
    if (!text && el.tagName === "INPUT" && /^(submit|button|reset)$/.test(el.type)) text = clean(el.value || el.type);
    if (!text) text = clean(el.getAttribute("placeholder") || el.getAttribute("alt"));
    if (!text && !isField(el)) text = clean(el.innerText || el.textContent);
    if (!text) text = clean(el.getAttribute("title") || el.querySelector?.("img[alt],svg title,[aria-label]")?.getAttribute?.("alt") || el.querySelector?.("[aria-label]")?.getAttribute("aria-label"));
    if (!text) {
      // No name at all: the author's own id or class is better than nothing ("btn-send" -> "send").
      const raw = [el.getAttribute("name"), el.id, el.getAttribute("data-testid"), typeof el.className === "string" ? el.className : ""].filter(Boolean).join(" ");
      const words = clean(raw.replace(/([a-z])([A-Z])/g, "$1 $2").replace(/[-_:./]+/g, " "), 60);
      if (words) text = "(no name) " + words;
    }
    if (el.tagName === "SELECT") text += " [" + clean([...el.options].slice(0, 12).map((o) => clean(o.text, 24)).join(" | "), 160) + "]";
    return text;
  };
  // A control can say one thing to a screen reader and show another, so both count.
  const label = (el) => {
    const drawn = el.tagName === "INPUT" && /^(submit|button|reset)$/.test(el.type) ? el.value : el.innerText;
    const said = name(el), shown = isField(el) ? "" : clean(drawn);
    return shown && !said.toLowerCase().includes(shown.toLowerCase()) ? `${said} / ${shown}` : said;
  };
  const role = (el) => {
    const given = el.getAttribute("role");
    if (given) return given.split(" ")[0];
    if (el.isContentEditable) return "textbox";
    switch (el.tagName) {
      case "A": return "link";
      case "BUTTON": case "SUMMARY": return "button";
      case "TEXTAREA": return "textbox";
      case "SELECT": return "combobox";
      case "INPUT":
        if (/^(button|submit|reset|image)$/.test(el.type)) return "button";
        if (el.type === "search") return "searchbox";
        return { checkbox: "checkbox", radio: "radio", range: "slider", file: "file" }[el.type] || "textbox";
    }
    return "";
  };
  const secret = (el) => isField(el) && (el.type === "password" || SECRET_FILL.test(el.getAttribute("autocomplete") || "") ||
    SECRET.test([el.name, el.id, el.getAttribute("placeholder"), el.getAttribute("aria-label"), el.labels?.[0]?.innerText].filter(Boolean).join(" ")));

  const at = (x, y) => {
    let el = document.elementFromPoint(x, y);
    while (el && el.shadowRoot) {
      const inner = el.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === el) break;
      el = inner;
    }
    return el;
  };
  const collect = (root, out) => {
    for (const el of root.querySelectorAll("*")) {
      if (el.matches(CONTROL)) out.push(el);
      if (el.shadowRoot) collect(el.shadowRoot, out);
      if (out.length > 1500) return out;
    }
    return out;
  };
  const around = (el) => {
    const box = up(el, (n) => n.matches("dialog,[role=dialog],[role=alertdialog],[aria-modal=true],form,[role=menu],[role=listbox]"));
    if (box) return clean(box.innerText || box.textContent, 600);
    // No dialog or form: the nearest small group of text.
    let text = "";
    for (let n = el, i = 0; n && i < 4; n = parent(n), i++) {
      const more = clean(n.innerText, 400);
      if (more.length > 300) break;
      text = more;
    }
    return text;
  };
  const describe = (el) => {
    const control = up(el, (n) => n.matches(CONTROL), 12);
    if (!control) {
      const text = clean(el.innerText || el.getAttribute?.("alt"), 80), canvas = /^(CANVAS|EMBED|OBJECT|VIDEO)$/.test(el.tagName);
      // Pictures without a text, and empty elements: a sealed part of the page (closed shadow root) looks just like one.
      const mute = !text && (/^(IMG|SVG|PATH|USE)$/i.test(el.tagName) || !el.hasChildNodes());
      return { label: text, role: canvas ? "canvas" : "", secret: false, context: around(el), readable: !canvas && !mute };
    }
    const text = label(control), kind = role(control);
    // A button without any name could be anything. Fields and switches say enough by what they are.
    const mute = (!text || text.startsWith("(no name)")) && !isField(control) && !/^(checkbox|switch|radio|slider)$/.test(kind);
    return { label: text, role: kind, secret: secret(control), context: around(control), readable: !mute };
  };
  const active = () => {
    let el = document.activeElement;
    while (el?.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
    return el && el !== document.body && el !== document.documentElement ? el : null;
  };

  const reader = {
    // Controls that can really be hit right now, in CSS pixels.
    list() {
      const out = [];
      for (const el of collect(document, [])) {
        const box = el.getBoundingClientRect();
        const left = Math.max(0, box.left), top = Math.max(0, box.top), right = Math.min(innerWidth, box.right), bottom = Math.min(innerHeight, box.bottom);
        if (right - left < 4 || bottom - top < 4) continue;
        const hit = at((left + right) / 2, (top + bottom) / 2);
        if (!hit || !(hit === el || up(hit, (n) => n === el, 40) || (el.tagName === "LABEL" && el.contains(hit)))) continue;
        const kind = role(el), text = label(el);
        if (el.tagName === "LABEL" && el.control) continue;
        if (!text && !kind) continue;
        out.push({ role: kind || "control", label: text, secret: secret(el), box: [left, top, right, bottom] });
        if (out.length >= 150) break;
      }
      return out;
    },
    at(x, y) {
      const el = at(x, y);
      if (!el) return null;
      if (/^I?FRAME$/.test(el.tagName)) return { frame: true };
      return describe(el);
    },
    // The field with the focus, and with `enter` what the Enter key would press.
    focus(enter) {
      const el = active();
      if (!el) return null;
      if (/^I?FRAME$/.test(el.tagName)) return { frame: true };
      const found = describe(el);
      if (!enter || !isField(el)) return found;
      const press = el.form?.querySelector("button:not([type=button]):not([type=reset]),input[type=submit],input[type=image]");
      if (press) return { ...found, role: found.role === "searchbox" ? "searchbox" : "button", label: label(press) };
      // Chat boxes send on Enter without a form: look at the buttons next to the field.
      const near = up(el, (n) => n !== el && n.querySelector("button,[role=button]"), 6);
      const names = near ? [...near.querySelectorAll("button,[role=button]")].slice(0, 12).map(label).join(" . ") : "";
      return { ...found, context: clean(names, 400) };
    },
    // Fields that do not take plain typing.
    put(text) {
      const el = active();
      if (!el) return false;
      const done = () => { el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true })); return true; };
      if (el.tagName === "SELECT") {
        const want = text.trim().toLowerCase();
        const options = [...el.options];
        const pick = options.find((o) => o.text.trim().toLowerCase() === want) || options.find((o) => o.text.trim().toLowerCase().startsWith(want));
        if (!pick) return false;
        el.value = pick.value;
        return done();
      }
      if (el.tagName === "INPUT" && /^(date|time|month|week|datetime-local|color|range)$/.test(el.type)) {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, text.trim());
        return el.value ? done() : false;
      }
      return false;
    },
  };
  return reader[method](...args);
}
