"""Settings of one hub. They come from the command line or from SKYDIVE_* variables."""
from __future__ import annotations

import ipaddress
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

MIN_PASSWORD = 12


class ConfigError(Exception):
    pass


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 7860
    public_url: str = ""                 # what Claude and the owner open, like https://name.example.com
    password: str = ""
    data: Path = field(default_factory=lambda: Path.home() / ".claude-skydive")
    pilot: str = "fake"
    chromium: str | None = None
    trust_proxy: bool = False            # read the visitor's address from X-Forwarded-For
    allow_loopback_apps: bool = False    # let apps on this computer connect as an MCP client, for development
    start_browser: bool = False          # make a first cloud browser when there is no screen yet
    fly_seconds: float = 45              # a call from Claude must end well inside its limit of 240 seconds
    approval_wait: float = 20            # how long a call waits for the owner before it returns
    max_browsers: int = 3
    allow_addresses: frozenset[str] = frozenset()  # tests only: private host:port pairs the browser may open
    made_password: bool = False

    def __post_init__(self) -> None:
        self.fly_seconds = max(5.0, min(180.0, self.fly_seconds))  # Claude waits 240 seconds at most
        self.public_url = (self.public_url or f"http://{'127.0.0.1' if self.host in ('0.0.0.0', '::') else self.host}:{self.port}").rstrip("/")
        parts = urlsplit(self.public_url)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.path or parts.query:
            raise ConfigError("The public address must look like https://name.example.com, without a path.")
        self.public_host = parts.hostname
        self.public = not (is_loopback(self.host) and is_loopback(self.public_host))
        if self.public and parts.scheme == "http" and not is_loopback(self.public_host) and not _is_lan(self.public_host):
            raise ConfigError("The public address must start with https://.")
        if self.public and not self.password:
            raise ConfigError("This hub can be reached by others, so it needs an owner password. Set SKYDIVE_PASSWORD.")
        if self.public and len(self.password) < MIN_PASSWORD:
            raise ConfigError(f"The owner password must have at least {MIN_PASSWORD} characters.")
        if not self.password:
            self.password, self.made_password = secrets.token_urlsafe(12), True

    @property
    def mcp_url(self) -> str:
        return self.public_url + "/mcp"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None, **given) -> Config:
        env = dict(os.environ) if env is None else env
        # Hugging Face Spaces put their public name into SPACE_HOST. GitHub Codespaces build it from two parts.
        space = env.get("SPACE_HOST", "")
        port = str(given.get("port") or env.get("SKYDIVE_PORT") or cls.port)
        if not space and env.get("CODESPACE_NAME") and env.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"):
            space = f"{env['CODESPACE_NAME']}-{port}.{env['GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN']}"
        values = {
            "host": env.get("SKYDIVE_HOST"),
            "port": int(env["SKYDIVE_PORT"]) if env.get("SKYDIVE_PORT") else None,
            "public_url": env.get("SKYDIVE_PUBLIC_URL") or (f"https://{space}" if space else None),
            "password": env.get("SKYDIVE_PASSWORD"),
            "data": Path(env["SKYDIVE_DATA"]) if env.get("SKYDIVE_DATA") else None,
            "pilot": env.get("SKYDIVE_PILOT"),
            "chromium": env.get("SKYDIVE_CHROMIUM"),
            "fly_seconds": float(env["SKYDIVE_FLY_SECONDS"]) if env.get("SKYDIVE_FLY_SECONDS") else None,
            "trust_proxy": _yes(env.get("SKYDIVE_TRUST_PROXY")) or bool(space),
            "start_browser": _yes(env.get("SKYDIVE_START_BROWSER")),
        }
        values.update({key: value for key, value in given.items() if value is not None})
        return cls(**{key: value for key, value in values.items() if value is not None})


def _yes(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def _is_lan(host: str) -> bool:
    try:
        return ipaddress.ip_address(host.strip("[]")).is_private
    except ValueError:
        return host.endswith(".local")
