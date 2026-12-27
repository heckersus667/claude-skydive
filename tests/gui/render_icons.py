"""Draws the PNG icons from the SVG files. Only needed after changing an icon.

CHROMIUM=/path/to/chromium python3 tests/gui/render_icons.py
"""
from __future__ import annotations

import os
from pathlib import Path

from playwright.sync_api import sync_playwright

ICONS = Path(__file__).resolve().parents[2] / "skydive/gui/icons"
SIZES = {"icon-32.png": ("icon.svg", 32), "icon-180.png": ("icon.svg", 180), "icon-192.png": ("icon.svg", 192),
         "icon-512.png": ("icon.svg", 512), "icon-maskable-512.png": ("icon-maskable.svg", 512)}

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
    for name, (source, size) in SIZES.items():
        page = browser.new_page(viewport={"width": size, "height": size})
        page.set_content(f"<style>body{{margin:0}}svg{{display:block;width:{size}px;height:{size}px}}</style>{(ICONS / source).read_text()}")
        page.screenshot(path=ICONS / name)
    browser.close()
