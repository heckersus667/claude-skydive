"""Get and run llama-server, so training, checks and evaluation all go through the program that is used later."""
from __future__ import annotations

import hashlib
import os
import platform
import subprocess
import tarfile
import time
from pathlib import Path

import httpx

from skydive.pilot.prompt import IMAGE_TOKENS

# PrismML's llama.cpp fork. The hashes were taken from the files on GitHub when this was written.
RELEASE = "prism-b12368-cefef7c"
FILES = {
    "cpu": ("bin-ubuntu-x64", "3b6238f2f1b439ee5e717b0849d53de5fc6dff55a0b03bbe353931e57857b212"),
    "cuda12": ("bin-linux-cuda-12.4-x64", "587a391b24955766bf5f505ca3d43cad64440fe791f4efa21c663275f4d14298"),
    "cuda13": ("bin-linux-cuda-13.3-x64", "4886ada3e11955ad12a1e2904ea558091ec6bcb556fd199d00c64882bd038c89"),
}


class Stop(SystemExit):
    """Ends the run at once with a message a person can act on."""

    def __init__(self, text: str):
        super().__init__(f"\nSTOPPED: {text}\n")


def fetch(url: str, to: Path, sha256: str | None = None) -> None:
    digest, part = hashlib.sha256(), to.with_suffix(".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as r, open(part, "wb") as f:
        if r.status_code != 200:
            raise Stop(f"download failed with code {r.status_code}: {url}")
        for chunk in r.iter_bytes(1 << 20):
            digest.update(chunk)
            f.write(chunk)
    if sha256 and digest.hexdigest() != sha256:
        part.unlink()
        raise Stop(f"the downloaded file is not the expected one: {url}")
    part.rename(to)


def _library_path(folder: Path) -> str:
    """The GPU builds need CUDA libraries. PyTorch brings them along, so look there too."""
    places = [str(folder)]
    try:
        import torch
        packages = Path(torch.__file__).parent.parent / "nvidia"
        places += [str(p) for p in packages.glob("*/lib")] + [str(Path(torch.__file__).parent / "lib")]
    except ImportError:
        pass
    places += ["/usr/local/cuda/lib64", os.environ.get("LD_LIBRARY_PATH", "")]
    return ":".join(p for p in places if p)


def works(binary: Path, gpu: bool = False) -> bool:
    """Does it start here, and does it see the graphics card if it should?"""
    try:
        r = subprocess.run([binary, "--list-devices"], capture_output=True, timeout=60,
                           env=os.environ | {"LD_LIBRARY_PATH": _library_path(binary.parent)})
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and (not gpu or b"CUDA0" in r.stdout + r.stderr)


def get_server(folder: Path, gpu: bool) -> tuple[Path, bool]:
    """Path of a working llama-server and whether it uses the GPU. SKYDIVE_LLAMA_SERVER can point to your own."""
    own = os.environ.get("SKYDIVE_LLAMA_SERVER")
    if own:
        if not works(Path(own)):
            raise Stop(f"SKYDIVE_LLAMA_SERVER does not run: {own}")
        return Path(own), gpu and works(Path(own), gpu=True)
    if platform.machine() != "x86_64" or platform.system() != "Linux":
        raise Stop("set SKYDIVE_LLAMA_SERVER to a llama-server for this machine")
    for kind in (["cuda12", "cuda13"] if gpu else []) + ["cpu"]:
        asset, sha256 = FILES[kind]
        home = folder / kind
        binary = home / "llama-server"
        if not binary.exists():
            home.mkdir(parents=True, exist_ok=True)
            pack = folder / f"{kind}.tar.gz"
            fetch(f"https://github.com/PrismML-Eng/llama.cpp/releases/download/{RELEASE}/llama-{RELEASE}-{asset}.tar.gz",
                  pack, sha256)
            with tarfile.open(pack) as t:
                for member in t.getmembers():
                    member.name = os.path.basename(member.name)         # flat folder, no paths from the archive
                    if member.name and (member.isfile() or member.issym()):
                        t.extract(member, home, filter="data")
            pack.unlink()
        if works(binary, gpu=kind != "cpu"):
            return binary, kind != "cpu"
        print(f"The {kind} build of llama-server does not run on this machine.")
    raise Stop("no llama-server build runs here")


class Server:
    """llama-server as a context manager, on 127.0.0.1 only."""

    def __init__(self, binary: Path, model: Path, images: Path, log: Path, *, gpu: bool = False, slots: int = 1,
                 port: int = 8197, tokens: int = IMAGE_TOKENS, dump: Path | None = None):
        """dump: the server writes what it makes of each picture into this file, so check.py can compare it."""
        self.url = f"http://127.0.0.1:{port}"
        self.log, self.binary, self.dump = log, binary, dump
        self.command = [
            str(binary), "-m", str(model), "--mmproj", str(images), "--host", "127.0.0.1", "--port", str(port),
            "-c", str(4096 * slots), "-np", str(slots), "-ngl", "99" if gpu else "0", "--jinja",
            "--image-min-tokens", str(tokens), "--image-max-tokens", str(tokens)]
        if not gpu:
            self.command.append("--no-mmproj-offload")

    def __enter__(self) -> "Server":
        self._out = open(self.log, "wb")
        self.process = subprocess.Popen(self.command, stdout=self._out, stderr=subprocess.STDOUT,
                                        env=os.environ | {"LD_LIBRARY_PATH": _library_path(self.binary.parent)}
                                        | ({"MTMD_DEBUG_EMBEDDINGS": str(self.dump)} if self.dump else {}))
        for _ in range(600):
            if self.process.poll() is not None:
                break
            try:
                if httpx.get(self.url + "/health", timeout=2, trust_env=False).status_code == 200:
                    return self
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        self.__exit__()
        tail = self.log.read_text(errors="replace")[-1500:]
        raise Stop(f"llama-server did not start. The end of its log:\n{tail}")

    def __exit__(self, *_: object) -> None:
        self.process.terminate()
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self._out.close()
