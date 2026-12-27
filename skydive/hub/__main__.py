"""Start the hub: python -m skydive.hub"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import uvicorn

from .config import Config, ConfigError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skydive.hub", description="Start the Claude Skydive hub.")
    parser.add_argument("--host", help="address to listen on (default 127.0.0.1, only this computer)")
    parser.add_argument("--port", type=int, help="port (default 7860)")
    parser.add_argument("--public-url", help="the https address that Claude and you open")
    parser.add_argument("--data", type=Path, help="folder for settings and browser profiles")
    parser.add_argument("--pilot", help='"fake" or llama:http://127.0.0.1:8080')
    parser.add_argument("--chromium", help="path of the Chromium program")
    parser.add_argument("--start-browser", action="store_true", default=None, help="make a first cloud browser")
    parser.add_argument("--allow-loopback-apps", action="store_true", default=None, help="let MCP programs on this computer connect too")
    options = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        config = Config.from_env(**vars(options))
        from ..pilot import make_pilot
        from .app import make_app
        from .local_model import PORT, LocalModel, wanted

        model = LocalModel(config.data / "models") if wanted() else None
        if model and config.pilot == "fake":
            # The hub ends a slow call itself, so the pilot may take all the time there is.
            config.pilot = f"llama:http://127.0.0.1:{PORT}?timeout={config.fly_seconds:.0f}"
        app = make_app(config, make_pilot(config.pilot), model=model)
    except (ConfigError, ValueError) as error:
        print(f"The hub did not start. {error}", file=sys.stderr)
        return 2
    if config.made_password:
        print(f"Owner password for this run: {config.password}\nSet SKYDIVE_PASSWORD to keep one.", flush=True)
    # No access log: some addresses hold one-time ids.
    uvicorn.run(app, host=config.host, port=config.port, access_log=False, ws_max_size=12 * 1024 * 1024, timeout_graceful_shutdown=5, proxy_headers=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
