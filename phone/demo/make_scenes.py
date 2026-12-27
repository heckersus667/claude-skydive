"""Draws the pretend screens of the demo and writes scenes.json. Only needed to change the demo.

Needs Playwright and a Chromium: CHROMIUM=/path/to/chromium python3 phone/demo/make_scenes.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent

STYLE = """
* { box-sizing: border-box; margin: 0; } body { font: 22px/1.4 system-ui, sans-serif; color: #1b2a3a; background: #fff; overflow: hidden; }
button, a, input { font: inherit; } button { border: 0; border-radius: 12px; background: #1f6f5c; color: #fff; padding: 16px 26px; font-weight: 600; }
.bar { height: 66px; display: flex; align-items: center; gap: 16px; padding: 0 20px; background: #dfe6ec; }
.bar i { font-style: normal; font-size: 28px; padding: 0 8px; } .url { flex: 1; background: #fff; border-radius: 20px; padding: 7px 20px; color: #4a5b6c; }
.wrap { padding: 40px 60px; } h1 { font-size: 46px; letter-spacing: -.02em; margin-bottom: 20px; }
.tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 24px; margin-top: 34px; }
.tile { border-radius: 20px; padding: 28px; min-height: 230px; display: flex; flex-direction: column; justify-content: flex-end; font-weight: 700; font-size: 32px; }
.tile small { font-weight: 500; font-size: 19px; }
.phone { height: 100%; padding: 90px 40px; background: linear-gradient(#24476e, #7ba6c9); } .phone .app { width: 118px; text-align: center; color: #fff; font-size: 19px; }
.phone .app b { display: grid; place-items: center; height: 118px; border-radius: 28px; font-size: 52px; margin-bottom: 8px; } .apps { display: flex; gap: 34px; flex-wrap: wrap; margin-top: 60px; }
"""
BAR = '<div class="bar"><i data-label="Back" data-words="back" data-go="browser-start">&#8592;</i><div class="url">{url}</div></div>'

SCENES = {
    "browser-start": (1280, 800, BAR.format(url="start.example") + """
      <div class="wrap"><h1>Good morning</h1>
      <input style="width:100%;padding:18px 24px;border-radius:16px;border:2px solid #c3ced9" placeholder="Search" data-label="Search" data-words="search">
      <div class="tiles">
        <div class="tile" style="background:#cfe6f7" data-label="Weather" data-words="weather" data-go="browser-weather">Weather<small>Lisbon, 19 degrees</small></div>
        <div class="tile" style="background:#d8ecd9" data-label="Trail Shop" data-words="shop,store" data-go="browser-shop">Trail Shop<small>Jackets and tents</small></div>
        <div class="tile" style="background:#f6e2cb" data-label="Recipes" data-words="recipe">Recipes<small>Dinner in 20 minutes</small></div>
      </div></div>"""),
    "browser-weather": (1280, 800, BAR.format(url="weather.example/lisbon") + """
      <div class="wrap" style="background:#cfe6f7;height:734px"><h1>Lisbon</h1><p style="font-size:150px;line-height:1.1;font-weight:200">19&deg;</p>
      <p style="font-size:30px">Sunny with a light wind from the west</p>
      <div class="tiles" style="margin-top:60px"><div class="tile" style="background:#fff;min-height:150px">Mon<small>18 degrees</small></div>
      <div class="tile" style="background:#fff;min-height:150px">Tue<small>20 degrees</small></div><div class="tile" style="background:#fff;min-height:150px">Wed<small>17 degrees, rain</small></div></div></div>"""),
    "browser-shop": (1280, 800, BAR.format(url="trailshop.example/jacket") + """
      <div class="wrap" style="display:grid;grid-template-columns:1fr 1fr;gap:60px;align-items:center">
      <div style="height:600px;border-radius:26px;background:#d8ecd9;display:grid;place-items:center">
        <svg width="380" height="420" viewBox="0 0 190 210"><path d="M65 15 95 32l30-17 48 32-16 62-22-7v96H55v-96l-22 7-16-62z" fill="#1f6f5c"/><path d="M95 32v166" stroke="#d8ecd9" stroke-width="4"/></svg></div>
      <div><h1>Rain jacket</h1><p>Light, folds into its own pocket.</p><p style="font-size:42px;font-weight:700;margin:26px 0">49.00</p>
      <p><button data-label="Buy now" data-words="buy,order" data-ask='Tap "Buy now". This looks like buying or paying.' data-go="browser-thanks">Buy now</button></p>
      <p style="margin-top:20px"><button style="background:#e3ebe6;color:#1f6f5c" data-label="Add to list" data-words="list">Add to list</button></p></div></div>"""),
    "browser-thanks": (1280, 800, BAR.format(url="trailshop.example/thanks") + """
      <div class="wrap" style="text-align:center;padding-top:190px"><h1>Thank you</h1><p style="font-size:28px">This is a demo. Nothing was bought.</p>
      <p style="margin-top:40px"><button data-label="Back to start" data-words="start,back,home" data-go="browser-start">Back to start</button></p></div>"""),
    "desktop-home": (1440, 900, """
      <div style="height:100%;background:linear-gradient(160deg,#2f4858,#86a58c);position:relative">
      <div style="padding:40px;display:grid;gap:34px;width:170px;color:#fff;text-align:center">
        <div data-label="Notes" data-words="note" data-go="desktop-notes"><div style="height:100px;border-radius:16px;background:#ffe9a8;margin-bottom:6px"></div>Notes</div>
        <div data-label="Files" data-words="file,folder"><div style="height:100px;border-radius:16px;background:#bcd7f2;margin-bottom:6px"></div>Files</div></div>
      <div style="position:absolute;bottom:0;left:0;right:0;height:60px;background:#1d2c36;color:#fff;display:flex;align-items:center;justify-content:flex-end;padding:0 26px">09:41</div></div>"""),
    "desktop-notes": (1440, 900, """
      <div style="height:100%;background:linear-gradient(160deg,#2f4858,#86a58c);padding:70px 160px">
      <div style="background:#fff;border-radius:16px;overflow:hidden;height:680px"><div class="bar" style="justify-content:space-between">Notes
        <i data-label="Close" data-words="close" data-go="desktop-home">&#10005;</i></div>
      <div class="wrap"><h1>Packing list</h1><p>Rain jacket<br>Water bottle<br>Map<br>Torch</p></div></div></div>"""),
    "iphone-home": (590, 1278, """
      <div class="phone"><p style="color:#fff;font-size:92px;font-weight:300;text-align:center">09:41</p><div class="apps">
      <div class="app" data-label="Calendar" data-words="calendar" data-go="iphone-calendar"><b style="background:#fff;color:#c0392b">27</b>Calendar</div>
      <div class="app" data-label="Maps" data-words="map"><b style="background:#bfe3c1;color:#24553a">M</b>Maps</div>
      <div class="app" data-label="Music" data-words="music"><b style="background:#f7c9b8;color:#8c3418">&#9834;</b>Music</div></div></div>"""),
    "iphone-calendar": (590, 1278, """
      <div style="padding:90px 40px"><h1>Sunday</h1><p style="padding:22px;border-radius:16px;background:#fde6df">10:00 Walk with Kim</p>
      <p style="padding:22px;border-radius:16px;background:#e1ecf8;margin-top:16px">18:30 Dinner</p>
      <p style="position:absolute;bottom:60px;left:40px"><button data-label="Home" data-words="home,back" data-go="iphone-home">Home</button></p></div>"""),
}

FIND = """([w, h]) => [...document.querySelectorAll('[data-label]')].map((node) => {
  const r = node.getBoundingClientRect(), d = node.dataset;
  const spot = { label: d.label, words: d.words.split(','), box: [r.left / w, r.top / h, r.right / w, r.bottom / h].map((v) => Math.round(v * 1000)) };
  if (d.go) spot.go = d.go;
  if (d.ask) spot.ask = d.ask;
  return spot;
})"""


def main() -> None:
    scenes = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
        page = browser.new_page()
        for name, (width, height, body) in SCENES.items():
            page.set_viewport_size({"width": width, "height": height})
            page.set_content(f"<!doctype html><style>html,body{{height:100%}}{STYLE}</style>{body}")
            file = f"{name}.jpg"
            page.screenshot(path=HERE / file, type="jpeg", quality=70)
            scenes[name] = {"file": file, "w": width, "h": height, "spots": page.evaluate(FIND, [width, height])}
        browser.close()
    (HERE / "scenes.json").write_text(json.dumps(scenes, indent=1) + "\n", "utf-8")


if __name__ == "__main__":
    main()
