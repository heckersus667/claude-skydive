import en from "./lang/en.js";
import de from "./lang/de.js";
import hubDe from "./lang/hub.de.js";
import { recall, remember } from "./store.js";

const LANGS = { en, de };
const HUB = { de: hubDe };   // what the hub says, English to that language
let current = en;

// "auto" follows the phone. Anything we do not speak becomes English.
export const languageChoice = () => recall("language", "auto");

export function applyLanguage(choice = languageChoice()) {
  remember("language", choice === "auto" ? null : choice);
  const wanted = choice === "auto" ? navigator.languages ?? [navigator.language] : [choice];
  const code = wanted.map((l) => l.slice(0, 2).toLowerCase()).find((l) => l in LANGS) ?? "en";
  current = LANGS[code];
  document.documentElement.lang = code;
  return code;
}

export function t(key, values = {}) {
  const text = current[key] ?? en[key] ?? key;
  return text.replace(/\{(\w+)\}/g, (_, name) => values[name] ?? "");
}

// ---- sentences that come from the hub ----
const AGAIN = /^(text2?|why|error)$/;    // these parts are hub sentences themselves
const ready = new Map();

function patterns(lang) {
  if (!ready.has(lang)) {
    ready.set(lang, Object.entries(HUB[lang]).filter(([from]) => from.includes("{")).map(([from, to]) => {
      const names = [];
      const source = from.split(/\{(\w+)\}/).map((part, i) => {
        if (i % 2) { names.push(part); return "(.+?)"; }
        return part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      }).join("");
      return { test: new RegExp(`^${source}$`, "s"), names, to, fixed: from.replace(/\{\w+\}/g, "").length };
    }).sort((a, b) => b.fixed - a.fixed));   // the most exact one first
  }
  return ready.get(lang);
}

// The hub's English in the language of the app. What is not known stays as it is.
export function fromHub(text) {
  const lang = document.documentElement.lang;
  if (typeof text !== "string" || !HUB[lang]) return text;
  return say(text, lang, 0) ?? text;
}

function say(text, lang, depth) {
  if (Object.hasOwn(HUB[lang], text)) return HUB[lang][text];
  if (depth > 4 || text.length > 900) return null;
  // Two sentences: only when both are known, so a name with a full stop in it is not torn apart.
  for (let at = text.lastIndexOf(". "); at > 0; at = text.lastIndexOf(". ", at - 1)) {
    const second = HUB[lang][text.slice(at + 2)];
    if (!second) continue;
    const first = HUB[lang][text.slice(0, at + 1)] ?? say(text.slice(0, at), lang, depth + 1) ?? say(text.slice(0, at + 1), lang, depth + 1);
    if (first) return `${first.replace(/\.$/, "")}. ${second}`;
  }
  for (const { test, names, to } of patterns(lang)) {
    const found = text.match(test);
    if (!found) continue;
    return to.replace(/\{(\w+)\}/g, (_, name) => {
      const part = found[names.indexOf(name) + 1] ?? "";
      return AGAIN.test(name) ? say(part, lang, depth + 1) ?? part : part;
    });
  }
  return null;
}
