"""Runs the pilot model next to the hub: gets the files once, then keeps llama-server going on 127.0.0.1.

Only used when SKYDIVE_MODEL_URL is set. The hub starts at once; until the model is loaded the app shows
the pilot as not ready, and Claude can still use act.

    SKYDIVE_MODEL_URL    the model, a .gguf file
    SKYDIVE_IMAGES_URL   its picture part, a mmproj .gguf file
    SKYDIVE_PATCH_URL    our training as a small patch for that model (optional)
    SKYDIVE_IMAGE_TOKENS how finely the model sees, the same number as in training (default: 1024)
    SKYDIVE_LLAMA_SERVER the llama-server program (default: llama-server)
"""
from __future__ import annotations

import logging
import os
import subprocess
import threading
import urllib.request
from hashlib import sha256
from pathlib import Path

log = logging.getLogger("skydive")
PORT = 8080


def wanted(env=os.environ) -> bool:
    return bool(env.get("SKYDIVE_MODEL_URL"))


class LocalModel:
    def __init__(self, folder: Path, env=os.environ):
        self._folder, self._env = folder, env
        self._stop = threading.Event()
        self._process: subprocess.Popen | None = None
        self._thread = threading.Thread(target=self._run, name="model", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._process and self._process.poll() is None:
            self._process.terminate()

    def _fetch(self, name: str) -> Path | None:
        url = self._env.get(name, "")
        if not url:
            return None
        if not url.startswith("https://"):
            raise ValueError(f"{name} must start with https://")
        # The address is part of the name, so another address means another file.
        path = self._folder / f"{sha256(url.encode()).hexdigest()[:12]}-{url.split('?')[0].rsplit('/', 1)[-1][-60:]}"
        if not path.exists():
            self._folder.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            log.info("Getting %s", path.name)
            with urllib.request.urlopen(url, timeout=60) as answer, open(part, "wb") as out:
                size = int(answer.headers.get("Content-Length") or 0)
                while data := answer.read(1 << 20):
                    if self._stop.is_set():
                        raise OSError("stopped")
                    out.write(data)
            if size and part.stat().st_size != size:
                part.unlink()
                raise OSError("the download was cut off")
            part.rename(path)
        return path

    def _files(self) -> tuple[Path, Path | None]:
        model, images, patch = (self._fetch(name) for name in ("SKYDIVE_MODEL_URL", "SKYDIVE_IMAGES_URL", "SKYDIVE_PATCH_URL"))
        if patch:
            from ..pilot.patch import apply_patch

            trained = self._folder / f"{model.stem[:12]}-{patch.stem[:12]}-pilot.gguf"
            if not trained.exists():
                part = trained.with_suffix(".part")
                apply_patch(model, patch, part)  # checks both files by hash
                part.rename(trained)
            model = trained
        return model, images

    def command(self, model: Path, images: Path | None) -> list[str]:
        from ..pilot.prompt import IMAGE_TOKENS

        command = [
            self._env.get("SKYDIVE_LLAMA_SERVER", "llama-server"), "-m", str(model), "--host", "127.0.0.1", "--port", str(PORT),
            "-c", "4096", "-np", "1", "-ngl", self._env.get("SKYDIVE_GPU_LAYERS", "0"), "--jinja",
        ]
        if images:
            tokens = str(int(self._env.get("SKYDIVE_IMAGE_TOKENS") or IMAGE_TOKENS))
            command += ["--mmproj", str(images), "--image-min-tokens", tokens, "--image-max-tokens", tokens]
            if command[command.index("-ngl") + 1] == "0":
                command.append("--no-mmproj-offload")
        return command

    def _run(self) -> None:
        wait = 5
        while not self._stop.is_set():
            try:
                command = self.command(*self._files())
                log.info("Starting the pilot model")
                # Its output is thrown away, because it could repeat what is typed.
                self._process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if self._stop.is_set():  # the hub ended in between
                    self._process.terminate()
                    return
                log.warning("The pilot model ended with code %s", self._process.wait())
            except (OSError, ValueError) as error:
                log.warning("The pilot model did not start: %s", error)
            self._stop.wait(wait)
            wait = min(300, wait * 2)
