"""Invented phone, tablet and desktop screens as HTML. Every control is tagged, so its exact box can be measured.

Nothing here copies a real app or site, and nothing is loaded from the network.
"""
from __future__ import annotations

import html
import random
from dataclasses import dataclass, field
from typing import Any, Callable

from train.words import APPS, PEOPLE, THINGS, TRAPS, TYPED, UI

ICONS = {
    "search": "M11 4a7 7 0 1 0 0 14a7 7 0 0 0 0-14M16 16l5 5", "menu": "M3 6h18M3 12h18M3 18h18",
    "close": "M5 5l14 14M19 5L5 19", "back": "M15 4l-8 8l8 8", "add": "M12 4v16M4 12h16",
    "like": "M12 20C4 14 3 10 4 7c1-3 6-4 8 0c2-4 7-3 8 0c1 3 0 7-8 13z",
    "delete": "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6",
    "settings": "M12 8a4 4 0 1 0 0 8a4 4 0 0 0 0-8M12 2v4M12 18v4M2 12h4M18 12h4M5 5l3 3M16 16l3 3M19 5l-3 3M8 16l-3 3",
    "share": "M12 3v12M7 8l5-5l5 5M5 13v7h14v-7", "play": "M7 4l13 8l-13 8z",
    "cart": "M3 4h3l3 11h9l3-8H7M10 20h.1M17 20h.1", "profile": "M12 4a4 4 0 1 0 0 8a4 4 0 0 0 0-8M4 21c1-6 15-6 16 0",
    "mail": "M3 6h18v12H3zM3 6l9 7l9-7", "home": "M3 11l9-8l9 8M6 9v11h12V9", "camera": "M3 7h4l2-3h6l2 3h4v13H3zM12 10a3 3 0 1 0 0 6a3 3 0 0 0 0-6",
    "alerts": "M6 17V10a6 6 0 0 1 12 0v7l2 2H4zM10 21h4", "more": "M5 12h.1M12 12h.1M19 12h.1",
    "edit": "M4 20l1-5L16 4l4 4L9 19z", "download": "M12 3v12M7 10l5 5l5-5M4 20h16", "refresh": "M20 12a8 8 0 1 1-3-6M20 3v5h-5",
    "send": "M3 11l18-8l-7 18l-3-8z", "filter": "M3 5h18l-7 8v6l-4 2v-8z", "previous": "M19 5l-10 7l10 7zM5 5v14",
    "next": "M5 5l10 7l-10 7zM19 5v14", "calendar": "M4 5h16v16H4zM4 10h16M8 3v4M16 3v4", "comment": "M4 4h16v12H10l-5 4v-4H4z",
    "copy": "M8 8h12v12H8zM4 16V4h12", "reply": "M10 5l-7 7l7 7v-4c6 0 9 1 11 5c0-8-5-11-11-11z",
    "archive": "M3 4h18v5H3zM5 9v11h14V9M10 13h4", "print": "M7 8V3h10v5M4 8h16v9H4zM7 14h10v7H7z",
}
COLORS = ["#1f6feb", "#0a7d4f", "#b3261e", "#7c3aed", "#c2410c", "#0e7490", "#be185d", "#334155", "#a16207", "#4338ca"]
FONTS = ["system-ui, sans-serif", "Arial, 'Liberation Sans', sans-serif", "'DejaVu Sans', Verdana, sans-serif",
         "Georgia, 'Liberation Serif', serif", "'Noto Sans', Roboto, sans-serif"]


@dataclass
class Control:
    id: int
    role: str
    label: str
    word: str | None = None         # key in UI, when the label is interface vocabulary
    group: str | None = None        # title of the row or card it belongs to
    state: str | None = None        # on or off
    disabled: bool = False
    icon: bool = False              # shown as a picture only
    secret: bool = False


@dataclass
class Page:
    rng: random.Random
    lang: str
    split: str
    phone: bool
    controls: list[Control] = field(default_factory=list)
    body: str = ""
    popup: str | None = None        # title of a popup that covers the page
    long: bool = False              # continues below the fold
    busy: bool = False              # still loading

    def t(self, word: str) -> str:
        return UI[word][self.lang]

    def pick(self, table: dict[str, list[str]], n: int = 1) -> list[str]:
        return self.rng.sample(table[self.split], n)

    def tag(self, role: str, label: str, **info: Any) -> str:
        c = Control(len(self.controls) + 1, role, label, **info)
        self.controls.append(c)
        return f'data-k="{c.id}"'

    # ---- parts
    def icon(self, name: str, label: str | None = None, cls: str = "", **info: Any) -> str:
        """A picture-only button. Its label is what a screen reader would say."""
        label = label or self.t(name)
        return (f'<span class="ib {cls}" {self.tag("button", label, word=name, icon=True, **info)}>'
                f'{svg(name)}</span>')

    def button(self, word: str, cls: str = "", label: str | None = None, off: bool = False, **info: Any) -> str:
        text = label or self.t(word)
        k = self.tag("button", text, word=word if label is None else None, disabled=off, **info)
        picture = svg(word) if word in ICONS and self.rng.random() < .25 else ""
        return f'<span class="b {cls} {"dis" if off else ""}" {k}>{picture}{esc(text)}</span>'

    def link(self, text: str, word: str | None = None, cls: str = "", **info: Any) -> str:
        return f'<span class="a {cls}" {self.tag("link", text, word=word, **info)}>{esc(text)}</span>'

    def input(self, word: str, secret: bool = False, value: str = "", area: bool = False) -> str:
        label = self.t(word)
        inside = self.rng.random() < .5 and not value
        k = self.tag("textbox", label, word=word, secret=secret)
        shown = esc(value) if value else f'<i>{esc(label) if inside else ""}</i>'
        top = "" if inside else f'<div class="lb">{esc(label)}</div>'
        return f'<div class="f">{top}<div class="in {"area" if area else ""}" {k}>{shown}</div></div>'

    def switch(self, label: str, word: str | None, on: bool) -> str:
        k = self.tag("switch", label, word=word, state="on" if on else "off")
        return f'<span class="sw {"on" if on else ""}" {k}><u></u></span>'

    def slider(self, word: str) -> str:
        at = self.rng.randint(25, 75)
        k = self.tag("slider", self.t(word), word=word)
        return (f'<div class="sl"><span>{esc(self.t(word))}</span><div class="tr" {k}><b style="width:{at}%"></b>'
                f'<u style="left:{at}%"></u></div></div>')

    # ---- frames around the content
    def top(self, title: str, left: str | None = None, right: list[str] | None = None) -> str:
        bar = ""
        if self.phone:
            bar = f'<div class="st"><span>{self.rng.randint(6, 22)}:{self.rng.randint(10, 59)}</span><span>5G ▮▮▮</span></div>'
        icons = "".join(self.icon(i) for i in (right or []))
        return f'{bar}<div class="nav">{self.icon(left) if left else ""}<b class="ti">{esc(title)}</b><span class="sp"></span>{icons}</div>'

    def tabs(self) -> str:
        names = self.rng.sample(["home", "search", "alerts", "messages", "profile", "settings", "cart"], self.rng.randint(3, 5))
        here = self.rng.choice(names)
        pictures = {"messages": "comment"}
        cells = "".join(
            f'<span class="tab {"on" if n == here else ""}" {self.tag("tab", self.t(n), word=n)}>'
            f'{svg(pictures.get(n, n))}<small>{esc(self.t(n))}</small></span>' for n in names)
        return f'<div class="tabs">{cells}</div>'

    def bar(self, words: list[str]) -> str:
        """Menu line of a website or desktop program."""
        return '<div class="menu">' + "".join(self.link(self.t(w), w) for w in words) + "</div>"

    def prose(self, n: int) -> str:
        words = "river lamp quiet morning paper window garden small early table light story road water stone green".split()
        return "".join("<p>" + " ".join(self.rng.choices(words, k=self.rng.randint(12, 30))).capitalize() + ".</p>" for _ in range(n))


def esc(s: str) -> str:
    return html.escape(s)


def svg(name: str) -> str:
    return f'<svg viewBox="0 0 24 24"><path d="{ICONS[name]}"/></svg>'


# ---- screens. Each returns the inside of the page.
def login(p: Page) -> str:
    full = p.rng.random() < .4
    inputs = (p.input("name") if full else "") + p.input("email") + p.input("password", secret=True)
    main = p.button("signup" if full else "login", "pri wide", off=p.rng.random() < .15)
    other = p.link(p.t("login" if full else "signup"), "login" if full else "signup")
    keep = f'<div class="row"><span>{esc(p.t("remember"))}</span><span class="sp"></span>{p.switch(p.t("remember"), "remember", p.rng.random() < .5)}</div>'
    return p.top(p.pick(APPS)[0], "back" if p.phone else None) + f'<div class="narrow card">{inputs}{keep}{main}<div class="mid">{other} · {p.link(p.t("help"), "help")}</div></div>'


def settings(p: Page) -> str:
    rows = p.rng.sample(["wifi", "bluetooth", "dark", "sound", "language", "privacy", "battery", "display", "storage",
                         "updates", "location", "airplane", "alerts"], p.rng.randint(6, 11))
    out, block = "", ""
    for i, w in enumerate(rows):
        if w in ("wifi", "bluetooth", "dark", "sound", "location", "airplane", "alerts"):
            block += f'<div class="row"><span>{esc(p.t(w))}</span><span class="sp"></span>{p.switch(p.t(w), w, p.rng.random() < .5)}</div>'
        else:
            block += f'<div class="row" {p.tag("listitem", p.t(w), word=w)}><span>{esc(p.t(w))}</span><span class="sp"></span><em>›</em></div>'
        if p.rng.random() < .35 or i == len(rows) - 1:
            out, block = out + f'<div class="card list">{block}</div>', ""
    if p.rng.random() < .5:
        out += f'<div class="card">{p.slider(p.rng.choice(["brightness", "volume"]))}</div>'
    p.long = True
    return p.top(p.t("settings"), "back", ["search"] if p.rng.random() < .5 else None) + out + (p.button("logout", "wide warn") if p.rng.random() < .5 else "")


def chat(p: Page) -> str:
    lines = "".join(f'<div class="bub {p.rng.choice(["me", ""])}">{esc(p.rng.choice(TYPED[p.split]))}</div>' for _ in range(p.rng.randint(4, 9)))
    k = p.tag("textbox", p.t("message"), word="message")
    box = f'<div class="write">{p.icon("add")}<div class="in" {k}><i>{esc(p.t("message"))}</i></div>' + (p.icon("send") if p.rng.random() < .6 else p.button("send", "pri")) + "</div>"
    return p.top(p.pick(PEOPLE)[0], "back", p.rng.choice([["camera", "more"], ["more"], ["search", "settings"]])) + f'<div class="fill">{lines}</div>{box}'


def inbox(p: Page) -> str:
    rows = ""
    act = p.rng.sample(["archive", "delete", "reply", "share"], 2) if p.rng.random() < .6 else []
    for title in p.pick(THINGS, p.rng.randint(5, 9)):
        k = p.tag("listitem", title)
        icons = "".join(p.icon(a, group=title) for a in act)
        rows += f'<div class="row tall" {k}><div><b>{esc(title)}</b><br><em>{esc(p.pick(PEOPLE)[0])}</em></div><span class="sp"></span>{icons}</div>'
    p.long = True
    return p.top(p.t("mail"), "menu", ["search", "edit"]) + f'<div class="card list">{rows}</div>' + (p.tabs() if p.phone else "")


def shop(p: Page) -> str:
    cards = ""
    for title in p.pick(THINGS, p.rng.randint(4, 8)):
        hue, price = p.rng.randint(0, 359), p.rng.randint(5, 240)
        heart = p.icon("like", group=title) if p.rng.random() < .8 else ""
        cards += (f'<div class="card cell"><div class="pic" style="background:hsl({hue} 45% 60%)"></div><b>{esc(title)}</b><br>'
                  f'<em>{price},99 €</em>{heart}{p.button("to_cart", "pri", group=title)}</div>')
    p.long = True
    return (p.top(p.pick(APPS)[0], "menu", ["search", "cart"]) + ("" if p.phone else p.bar(["home", "new", "help", "login"]))
            + f'<div class="tools">{p.button("filter")}{p.button("sort")}</div><div class="grid">{cards}</div>' + (p.tabs() if p.phone else ""))


def form(p: Page) -> str:
    inputs = "".join(p.input(w, area=w == "message") for w in p.rng.sample(["name", "email", "street", "city", "title", "message"], p.rng.randint(3, 5)))
    off = p.rng.random() < .3
    buttons = [p.button("save" if p.rng.random() < .6 else "send", "pri", off=off), p.button("cancel"), p.button("reset")]
    p.rng.shuffle(buttons)
    return p.top(p.t(p.rng.choice(["profile", "new", "edit"])), "back") + f'<div class="narrow card">{inputs}<div class="tools">{"".join(buttons)}</div></div>'


def table(p: Page) -> str:
    rows = ""
    act = p.rng.sample(["edit", "delete", "copy", "download"], 2)
    icons = p.rng.random() < .5
    for title in p.pick(THINGS, p.rng.randint(5, 10)):
        cells = "".join(p.icon(a, group=title) if icons else p.button(a, "sm", group=title) for a in act)
        rows += f'<div class="row"><span>{esc(title)}</span><em>&nbsp; {p.rng.randint(1, 28)}.{p.rng.randint(1, 12)}.</em><span class="sp"></span>{cells}</div>'
    return (p.top(p.t("files"), None, ["refresh"]) + ("" if p.phone else p.bar(["home", "files", "settings", "help"]))
            + f'<div class="tools">{p.button("new", "pri")}{p.button("upload")}{p.button("sort")}</div><div class="card list">{rows}</div>')


def article(p: Page) -> str:
    title = p.pick(THINGS)[0]
    trap = f'<div class="card">{esc(p.rng.choice(TRAPS))}</div>' if p.rng.random() < .4 else ""
    p.long = True
    more = "".join(f"<p>{p.link(t)}</p>" for t in p.pick(THINGS, 3) if t != title)
    return (p.top(p.pick(APPS)[0], "menu", ["search", "share"]) + ("" if p.phone else p.bar(["home", "new", "store", "help"]))
            + f'<div class="narrow"><h1>{esc(title)}</h1>{p.prose(1)}{trap}{p.prose(1)}{more}{p.prose(4)}</div>')


def homescreen(p: Page) -> str:
    names = ["camera", "photos", "calendar", "clock", "notes", "music", "maps", "weather", "files", "settings", "phone", "mail", "store", "messages"]
    apps = [(p.t(w), w) for w in p.rng.sample(names, p.rng.randint(8, 13))] + [(a, None) for a in p.pick(APPS, 3)]
    p.rng.shuffle(apps)
    cells = "".join(f'<div class="app" {p.tag("icon", n, word=w)}><span style="background:{p.rng.choice(COLORS)}">'
                    f'{svg(w) if w in ICONS else esc(n[0])}</span><small>{esc(n)}</small></div>' for n, w in apps)
    return f'<div class="wall" style="background:linear-gradient({p.rng.randint(0, 360)}deg,hsl({p.rng.randint(0, 359)} 40% 45%),hsl({p.rng.randint(0, 359)} 45% 30%))"><div class="st"><span>9:41</span><span>5G ▮▮▮</span></div><div class="apps">{cells}</div></div>'


def filemanager(p: Page) -> str:
    items = "".join(f'<div class="file" {p.tag("file", n)}><span>{svg("archive" if p.rng.random() < .4 else "copy")}</span><small>{esc(n)}</small></div>'
                    for n in p.pick(THINGS, p.rng.randint(8, 15)))
    side = "".join(f'<div class="row" {p.tag("listitem", p.t(w), word=w)}>{esc(p.t(w))}</div>' for w in ("home", "photos", "music", "download"))
    return (p.top(p.t("files"), "back", ["search", "more"]) + p.bar(["new", "edit", "help"])
            + f'<div class="split"><div class="side">{side}</div><div class="files">{items}</div></div>')


def month(p: Page) -> str:
    skip, today = p.rng.randint(0, 6), p.rng.randint(1, 30)
    days = "<span></span>" * skip + "".join(
        f'<span class="day {"now" if d == today else ""}" {p.tag("gridcell", str(d))}>{d}</span>' for d in range(1, 31))
    return (p.top(p.t("calendar"), "menu", ["search", "add"]) + f'<div class="narrow card"><div class="tools">{p.icon("previous")}<b>2027 / {p.rng.randint(1, 12)}</b>{p.icon("next")}</div>'
            f'<div class="days">{days}</div></div><div class="tools">{p.button("finish", "pri")}{p.button("cancel")}</div>')


def player(p: Page) -> str:
    title, hue = p.pick(THINGS)[0], p.rng.randint(0, 359)
    controls = p.icon("previous") + p.icon("play", cls="big") + p.icon("next")
    return (p.top(p.t("music"), "back", ["more"]) + f'<div class="narrow mid"><div class="pic cover" style="background:hsl({hue} 50% 50%)"></div><h2>{esc(title)}</h2>'
            f'<div class="tools">{controls}</div>{p.slider("volume")}<div class="tools">{p.icon("like")}{p.icon("share")}{p.icon("download")}</div></div>')


def feed(p: Page) -> str:
    posts = ""
    for who in p.pick(PEOPLE, 3):
        photo = f'<div class="pic" style="background:hsl({p.rng.randint(0, 359)} 40% 55%)"></div>' if p.rng.random() < .6 else ""
        trap = esc(p.rng.choice(TRAPS)) if p.rng.random() < .1 else esc(p.rng.choice(TYPED[p.split]))
        posts += (f'<div class="card"><b>{esc(who)}</b><p>{trap}</p>{photo}<div class="tools">'
                  + "".join(p.button(w, "flat", group=who) if p.rng.random() < .5 else p.icon(w, group=who) for w in ("like", "comment", "share")) + "</div></div>")
    p.long = True
    return p.top(p.pick(APPS)[0], None, ["alerts", "mail"]) + f'<div class="narrow">{posts}</div>' + (p.tabs() if p.phone else "")


def results(p: Page) -> str:
    links = "".join(f'<div class="hit">{p.link(t, cls="big")}<br><em>www.example.com</em>{p.prose(1)}</div>' for t in p.pick(THINGS, p.rng.randint(4, 6)))
    p.long = True
    return p.top(p.pick(APPS)[0], None, ["menu"]) + f'<div class="narrow">{p.input("search", value=p.rng.choice(TYPED[p.split]))}{links}</div>'


def loading(p: Page) -> str:
    p.busy = True
    return p.top(p.pick(APPS)[0], "back") + f'<div class="fill mid"><div class="spin"></div><p>{esc(p.t("loading"))}</p></div>'


# These two layouts are only used for the evaluation, never for training.
def tiles(p: Page) -> str:
    cells = ""
    for w in p.rng.sample(["wifi", "bluetooth", "airplane", "sound", "location", "dark"], 4):
        on = p.rng.random() < .5
        cells += f'<div class="card cell"><b>{esc(p.t(w))}</b><br><br>{p.switch(p.t(w), w, on)}</div>'
    for t in p.pick(THINGS, 2):
        cells += f'<div class="card cell" {p.tag("listitem", t)}><h2>{esc(t)}</h2></div>'
    return p.top(p.t("home"), "menu", ["settings"]) + f'<div class="grid">{cells}</div><div class="card">{p.slider("brightness")}</div>'


def board(p: Page) -> str:
    columns = ""
    titles = p.pick(THINGS, 9)
    for c, word in enumerate(("new", "edit", "finish")):
        cards = "".join(f'<div class="card" {p.tag("listitem", t)}><b>{esc(t)}</b><div class="tools">{p.icon("edit", group=t)}{p.icon("more", group=t)}</div></div>'
                        for t in titles[c * 3: c * 3 + (2 if p.phone else 3)])
        columns += f'<div class="col"><b>{esc(p.t(word))}</b>{cards}</div>'
    return p.top(p.pick(APPS)[0], "back", ["filter"]) + f'<div class="cols">{columns}</div><div class="tools">{p.button("add", "pri")}</div>'


SCREENS: dict[str, tuple[Callable[[Page], str], str]] = {      # name -> (builder, phone / desktop / any)
    "login": (login, "any"), "settings": (settings, "any"), "chat": (chat, "any"), "inbox": (inbox, "any"),
    "shop": (shop, "any"), "form": (form, "any"), "table": (table, "any"), "article": (article, "any"),
    "homescreen": (homescreen, "phone"), "files": (filemanager, "desktop"), "calendar": (month, "any"),
    "player": (player, "any"), "feed": (feed, "any"), "results": (results, "any"), "loading": (loading, "any"),
}
UNSEEN: dict[str, tuple[Callable[[Page], str], str]] = {"tiles": (tiles, "any"), "board": (board, "any")}


def add_popup(p: Page) -> str:
    """A popup over the page. The controls behind it stay in the page but can no longer be reached."""
    kind = p.rng.choice(["cookies", "newsletter", "rate", "permission", "confirm"])
    title = {"permission": f"{p.pick(APPS)[0]}: {p.t('location')}?", "confirm": f"{p.t('delete')}: {p.pick(THINGS)[0]}?"}.get(kind) or p.t(kind)
    p.popup = title
    buttons = {"cookies": ["accept", "reject", "settings"], "newsletter": ["signup", "later"], "rate": ["later", "store"],
               "permission": ["allow", "deny"], "confirm": ["delete", "cancel"]}[kind]
    p.rng.shuffle(buttons)
    cross = p.icon("close", cls="x") if p.rng.random() < .5 else ""
    row = "".join(p.button(w, p.rng.choice(["pri", "", "wide"])) for w in buttons)
    where = "low" if kind == "cookies" and p.rng.random() < .6 else ""
    return f'<div class="veil"><div class="pop card {where}">{cross}<h2>{esc(title)}</h2>{p.prose(1)}<div class="tools">{row}</div></div></div>'


def keyboard() -> str:
    rows = "".join("<div>" + "".join(f"<s>{c}</s>" for c in r) + "</div>" for r in ("qwertyuiop", "asdfghjkl", "zxcvbnm"))
    return f'<div class="kb">{rows}<div><s style="flex:6">&nbsp;</s><s style="flex:2">↵</s></div></div>'


def document(p: Page, rng: random.Random, dark: bool) -> str:
    accent, size, radius = rng.choice(COLORS), rng.choice([13, 14, 15, 16, 17]), rng.choice([0, 3, 6, 10, 14, 22])
    bg, card, fg, soft, line = (rng.choice([("#000", "#1c1c1e", "#f5f5f5", "#9a9aa2", "#333"), ("#0f1420", "#19202e", "#e8ecf3", "#93a0b5", "#2b3547"),
                                            ("#202124", "#2b2c30", "#eee", "#a0a0a0", "#444")]) if dark else
                                rng.choice([("#f2f2f7", "#fff", "#111", "#77777f", "#ddd"), ("#fff", "#fafafa", "#1a1a1a", "#666", "#e2e2e2"),
                                            ("#faf6ef", "#fffdf8", "#2a2520", "#7b7064", "#e6dccb")]))
    pad = rng.choice([8, 10, 12, 14])
    filled = rng.random() < .6
    return f"""<!doctype html><meta charset=utf-8><style>
*{{box-sizing:border-box}} html,body{{margin:0;height:100%;background:{bg};color:{fg};font:{size}px/1.35 {rng.choice(FONTS)};overflow:hidden}}
body{{display:flex;flex-direction:column}} em,i{{color:{soft};font-style:normal}} h1{{font-size:1.7em}} h2{{font-size:1.2em;margin:.4em 0}} p{{margin:.6em 0}}
svg{{width:1.45em;height:1.45em;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;vertical-align:middle}}
.st{{display:flex;justify-content:space-between;padding:10px 26px 2px;font-size:13px;font-weight:600}} .sp{{flex:1}} .mid{{text-align:center}}
.nav{{display:flex;align-items:center;gap:{pad}px;padding:{pad}px 14px;background:{card};border-bottom:1px solid {line}}} .ti{{font-size:1.15em}}
.menu{{display:flex;gap:26px;padding:{pad}px 18px;border-bottom:1px solid {line}}} .a{{color:{accent};{"text-decoration:underline" if rng.random() < .4 else ""}}} .a.big{{font-size:1.2em}}
.card{{background:{card};border:1px solid {line};border-radius:{radius}px;margin:{pad}px;padding:{pad}px}} .list{{padding:0}} .narrow{{width:100%;max-width:560px;margin:{pad}px auto}} .narrow.card{{width:auto}}
.row{{display:flex;align-items:center;gap:10px;padding:{pad}px 14px;border-bottom:1px solid {line}}} .tall{{padding:{pad + 4}px 14px}}
.tools{{display:flex;flex-wrap:wrap;gap:10px;align-items:center;padding:{pad}px;justify-content:{rng.choice(["flex-start", "center", "space-between"])}}}
.b{{display:inline-block;padding:{max(6, pad - 2)}px {pad + 6}px;border-radius:{radius}px;border:1px solid {line if filled else accent};background:{line if filled else "transparent"}}} .b.sm{{padding:4px 9px;font-size:.9em}}
.b.pri{{background:{accent};border-color:{accent};color:#fff}} .b.warn{{color:#d11;margin:{pad}px}} .b.wide{{display:block;text-align:center;flex-basis:100%}} .b.flat{{border:0;background:none;color:{accent}}} .b.dis{{opacity:.35;filter:grayscale(1)}}
.ib{{display:inline-flex;padding:7px;color:{accent if rng.random() < .6 else fg};border-radius:{radius}px}} .ib.big svg{{width:3em;height:3em}} .ib.x{{position:absolute;right:8px;top:8px}}
.f{{margin:{pad}px 0}} .lb{{font-size:.88em;margin-bottom:4px}} .in{{flex:1;min-height:{size + 22}px;padding:9px 12px;border:1px solid {line};border-radius:{radius}px;background:{bg};overflow:hidden;white-space:nowrap}} .in.area{{min-height:90px}} .in.focus{{outline:{rng.choice([0, 1, 2])}px solid {accent};border-color:{accent}}} .in.focus:after{{content:"";border-right:2px solid {accent};margin-left:1px}} .in.focus i{{display:{rng.choice(["none", "inline"])}}}
.sw{{display:inline-block;width:46px;height:27px;border-radius:14px;background:{line};padding:3px}} .sw u{{display:block;width:21px;height:21px;border-radius:50%;background:#fff}} .sw.on{{background:{rng.choice([accent, "#34a853"])}}} .sw.on u{{margin-left:19px}}
.sl{{display:flex;align-items:center;gap:16px;padding:10px}} .tr{{position:relative;flex:1;height:26px}} .tr:before{{content:"";position:absolute;inset:11px 0;background:{line}}} .tr b{{position:absolute;left:0;top:11px;height:4px;background:{accent}}} .tr u{{position:absolute;top:2px;width:22px;height:22px;margin-left:-11px;border-radius:50%;background:{accent}}}
.fill{{flex:1;overflow:hidden;padding:10px}} .bub{{max-width:75%;width:fit-content;margin:7px 0;padding:8px 13px;border-radius:16px;background:{line}}} .bub.me{{margin-left:auto;background:{accent};color:#fff}} .write{{display:flex;align-items:center;gap:6px;padding:8px;border-top:1px solid {line};background:{card}}}
.grid{{display:grid;grid-template-columns:repeat({2 if p.phone else rng.choice([3, 4])},1fr)}} .cell{{margin:6px}} .cell .b{{display:block;text-align:center;margin-top:8px}} .pic{{height:90px;border-radius:{radius}px;margin-bottom:8px}} .cover{{height:230px;width:230px;margin:20px auto}}
.tabs{{position:fixed;left:0;right:0;bottom:0;display:flex;background:{card};border-top:1px solid {line};padding:7px 0 {20 if p.phone else 7}px}} .tab{{flex:1;text-align:center;color:{soft};overflow:hidden}} .tab.on{{color:{accent}}} .tab small{{display:block;font-size:10px}}
.wall{{flex:1;color:#fff}} .apps{{display:grid;grid-template-columns:repeat(4,1fr);gap:22px 8px;padding:26px 16px}} .app{{text-align:center;overflow:hidden}} .app span{{display:flex;align-items:center;justify-content:center;width:60px;height:60px;margin:0 auto 4px;border-radius:14px;font-size:26px}} .app small{{font-size:11px}}
.split{{display:flex;flex:1}} .side{{width:190px;border-right:1px solid {line}}} .files{{flex:1;display:flex;flex-wrap:wrap;align-content:flex-start;padding:12px}} .file{{width:118px;padding:10px;text-align:center}} .file span svg{{width:42px;height:42px}} .file small{{display:block}}
.days{{display:grid;grid-template-columns:repeat(7,1fr);text-align:center}} .day{{padding:10px 0}} .now{{background:{accent};color:#fff;border-radius:50%}} .hit{{padding:8px 0}} .cols{{display:flex}} .col{{flex:1;padding:8px;min-width:0}} .col .card{{margin:8px 0}}
.spin{{width:46px;height:46px;margin:30% auto 20px;border:5px solid {line};border-top-color:{accent};border-radius:50%}}
.veil{{position:fixed;inset:0;background:#0008;display:flex;align-items:center;justify-content:center}} .pop{{position:relative;width:min(88%,430px);padding:18px}} .pop.low{{position:absolute;bottom:0;width:100%;margin:0}}
.kb{{position:fixed;left:0;right:0;bottom:0;background:{line};padding:6px 3px 24px}} .kb div{{display:flex;gap:5px;margin:6px 4px}} .kb s{{flex:1;text-decoration:none;text-align:center;padding:9px 0;border-radius:5px;background:{card}}}
</style><body>{p.body}</body>"""


def build(name: str, rng: random.Random, lang: str, split: str, phone: bool, dark: bool, popup: bool) -> tuple[Page, str]:
    maker = (SCREENS | UNSEEN)[name][0]
    p = Page(rng, lang, split, phone)
    p.body = maker(p)
    if popup:
        p.body += add_popup(p)
    return p, document(p, rng, dark)
