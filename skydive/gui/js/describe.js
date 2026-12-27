// Says an action in plain words, for the approval card.
import { t } from "./i18n.js";

const SHOW_TEXT = 400;

export function describe(action = {}) {
  const text = typeof action.text === "string" ? action.text : null;
  const spot = Number.isFinite(action.x) && Number.isFinite(action.y);
  switch (action.action) {
    case "tap": return t(spot ? "act.tap.here" : "act.tap");
    case "double_tap": return t("act.double_tap");
    case "long_press": return t("act.long_press");
    case "right_click": return t("act.right_click");
    case "type": return describeTyping(text);
    case "key": return t("act.key", { text: text ?? "" });
    case "scroll": return t("act.scroll");
    case "drag": return t("act.drag");
    case "open": return t("act.open", { text: text ?? "" });
    case "wait": return t("act.wait");
    default: return action.action ?? "";
  }
}

// The hub sends only the length of typed text, like "(12 characters)".
function describeTyping(text) {
  if (!text) return t("act.type.hidden");
  const count = text.match(/^\((\d+) characters\)$/);
  return count ? t("act.type.count", { n: count[1] }) : t("act.type", { text: text.slice(0, SHOW_TEXT) });
}

export const kindName = (kind) => t(`kind.${["browser", "iphone", "desktop"].includes(kind) ? kind : "other"}`);
export const kindIcon = (kind) => (["browser", "iphone", "desktop"].includes(kind) ? kind : "screens");
export const whoIcon = (who) => (["claude", "pilot", "you", "hub"].includes(who) ? who : "hub");
export const whoName = (who) => t(`who.${whoIcon(who)}`);
