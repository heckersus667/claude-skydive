"""Shared pieces for the pilot tests: a tiny random ternary model, and the real llama-server if there is one."""
from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2]))      # so that `train` can be imported


@pytest.fixture(scope="session", params=["q2", "pq2"])
def tiny(request, tmp_path_factory) -> Path:
    """A folder with a tiny random ternary model and its image part, in both 2-bit packings."""
    pytest.importorskip("torch")
    from train.gguf_file import PQ2_0, Q2_0
    from train.make_tiny import make
    folder = tmp_path_factory.mktemp(request.param)
    make(folder, pack={"q2": Q2_0, "pq2": PQ2_0}[request.param])
    return folder


@pytest.fixture(scope="session")
def real_server() -> Path:
    """These tests need the real program: SKYDIVE_LLAMA_SERVER=/path/to/llama-server (PrismML's build)."""
    path = os.environ.get("SKYDIVE_LLAMA_SERVER")
    if not path:
        pytest.skip("SKYDIVE_LLAMA_SERVER is not set")
    return Path(path)


@pytest.fixture
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
