"""Everything together: the hub as its own program, the owner's page in one browser, Claude's client with a real login,
and a real page in the cloud browser. The owner answers and presses Stop while Claude's call is running."""
import asyncio
import os
import signal
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

pytest.importorskip("playwright")
sys.path.append(str(Path(__file__).parents[1] / "hub"))

from devices import IPHONE  # noqa: E402
from helpers import CHROMIUM, PASSWORD, free_port  # noqa: E402
from test_mcp import Claude  # noqa: E402
from test_with_the_real_hub import Shop  # noqa: E402

pytestmark = pytest.mark.skipif(not Path(CHROMIUM).exists(), reason="no Chromium here")


class Address:
    def __init__(self, port):
        self.public_url = f"http://127.0.0.1:{port}"
        self.mcp_url = self.public_url + "/mcp"


@pytest.fixture
def program(tmp_path):
    shop = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    threading.Thread(target=shop.serve_forever, daemon=True).start()
    port, log = free_port(), open(tmp_path / "log", "w+")
    # The guard refuses addresses inside the network, so this one test page is allowed by hand.
    start = ("import sys; from skydive.hub import config, __main__ as m; real = config.Config.from_env.__func__\n"
             f"def allowed(cls, **k): c = real(cls, **k); c.allow_addresses = frozenset({{'127.0.0.1:{shop.server_port}'}}); return c\n"
             "config.Config.from_env = classmethod(allowed); sys.exit(m.main())")
    env = {**os.environ, "SKYDIVE_PASSWORD": PASSWORD}
    process = subprocess.Popen([sys.executable, "-c", start, "--port", str(port), "--data", str(tmp_path / "data"), "--pilot", "fake",
                                "--chromium", CHROMIUM, "--allow-loopback-apps"], env=env, stdout=log, stderr=log, cwd=Path(__file__).parents[2])
    yield process, Address(port), f"http://127.0.0.1:{shop.server_port}/", tmp_path
    if process.poll() is None:
        process.kill()
    shop.shutdown()


async def test_claude_the_owner_and_the_hub(program):
    from playwright.async_api import async_playwright
    process, address, shop, folder = program
    async with async_playwright() as p:
        chromium = await p.chromium.launch(executable_path=CHROMIUM)
        page = await (await chromium.new_context(viewport=IPHONE, is_mobile=True, has_touch=True, locale="en-US")).new_page()
        for _ in range(100):
            try:
                await page.goto(address.public_url)
                break
            except Exception:
                await asyncio.sleep(0.1)
        await page.fill("#password", PASSWORD)
        await page.click("#login button")
        await page.click("text=Add a screen")
        await page.click(".group .row:has-text('Cloud browser')")
        await page.fill("#url", shop)
        await page.click("text=Add browser")
        await page.wait_for_selector(".stage-box:not(.empty)", timeout=30000)

        async with Claude(address) as claude:
            (screen,) = (await claude.call("list_screens"))[0]["screens"]
            seen, picture, _ = await claude.call("look", screen=screen["id"])
            assert picture and "Buy now" in str(seen)

            # Claude wants to buy. The owner says yes in the page while the call is still waiting.
            call = asyncio.create_task(claude.call("fly", screen=screen["id"], steps=["tap Buy now"]))
            await page.wait_for_selector(".approval .primary:enabled", timeout=20000)
            assert not call.done()
            await page.click(".approval button:has-text('Allow')")
            assert (await call)[0]["status"] == "done"
            seen, *_ = await claude.call("look", screen=screen["id"])
            assert "Bought" in str(seen)

            # Claude types something. The words are on the page, but in no list and no file of the hub.
            await claude.call("fly", screen=screen["id"], steps=['type "sesame street 7" into Note'])
            assert "sesame" not in await page.inner_text("body")

            # The owner presses Stop in the middle of a long job.
            call = asyncio.create_task(claude.call("fly", screen=screen["id"], steps=["wait"] * 8))
            await asyncio.sleep(0.7)
            running = not call.done()
            await page.click(".stop")
            stopped = (await asyncio.wait_for(call, 5))[0]
            assert not running or stopped["status"] == "stopped"
            again, *_ = await claude.call("fly", screen=screen["id"], steps=["tap Hello"])
            assert again["status"] == "stopped" and running
        await chromium.close()
    process.send_signal(signal.SIGTERM)
    assert process.wait(15) is not None
    written = "".join(f.read_text(errors="ignore") for f in [folder / "log", folder / "data" / "hub.json"])
    assert "sesame" not in written and PASSWORD not in written and "Traceback" not in written, written[-2000:]
