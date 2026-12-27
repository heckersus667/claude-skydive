// Activity: who did what.
import { whoIcon, whoName } from "../describe.js";
import { clock, fill, h, segmented } from "../dom.js";
import { fromHub, t } from "../i18n.js";
import { icon } from "../icons.js";
import { onChange, screenById, store } from "../store.js";

export function mountActivity(section) {
  let only = "all";
  let key = "";
  const pick = segmented([["all", t("all")], ["claude", t("who.claude")], ["pilot", t("who.pilot")], ["you", t("who.you")]],
    only, (next) => { only = next; paint(); }, t("activity.filter"));
  const list = h("div", { class: "log" });
  section.append(h("div", { class: "scroll" }, pick, list));

  function paint() {
    if (section.hidden) return;
    const events = store.events.filter((e) => only === "all" || e.who === only);
    const next = `${only}|${events.length}|${events[0]?.id}|${document.documentElement.lang}`;
    if (next === key) return;
    key = next;
    if (!events.length) return void fill(list, h("p", { class: "none" }, t("activity.none")));
    const days = new Map();
    for (const event of events) {
      const day = dayName(event.ts);
      if (!days.has(day)) days.set(day, []);
      days.get(day).push(event);
    }
    fill(list, [...days].map(([day, entries]) => [
      h("h2", { class: "group-title" }, day),
      h("ol", { class: "group" }, entries.map((e) => h("li", { class: "row event" },
        h("span", { class: `who ${whoIcon(e.who)}` }, icon(whoIcon(e.who))),
        h("span", { class: "row-main" }, h("span", { class: "row-title" }, fromHub(e.text)),
          h("small", {}, [whoName(e.who), screenById(e.screen)?.name].filter(Boolean).join(" · "))),
        h("time", {}, clock(e.ts))))),
    ]).flat());
  }

  onChange(paint);
}

function dayName(ts) {
  const date = new Date(ts * 1000);
  const today = new Date();
  if (date.toDateString() === today.toDateString()) return t("today");
  today.setDate(today.getDate() - 1);
  if (date.toDateString() === today.toDateString()) return t("yesterday");
  return date.toLocaleDateString(document.documentElement.lang, { weekday: "long", day: "numeric", month: "long" });
}
