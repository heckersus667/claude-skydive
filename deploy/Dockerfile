# Claude Skydive hub: the web app, the connector for Claude, the cloud browser and the pilot model.
#
# Works in two ways:
#   in this repo:           docker build -f deploy/Dockerfile -t skydive .
#   alone in a new Space:   it then gets the code from SKYDIVE_SOURCE
FROM python:3.13-slim-trixie

ARG SKYDIVE_SOURCE=https://github.com/heckersus667/claude-skydive/archive/refs/heads/main.zip
# The llama-server build that the pilot is trained and tested with (see train/server.py).
ARG LLAMA_RELEASE=prism-b12368-cefef7c
ARG LLAMA_SHA256=3b6238f2f1b439ee5e717b0849d53de5fc6dff55a0b03bbe353931e57857b212

ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_ROOT_USER_ACTION=ignore

COPY . /src
RUN if [ -f /src/pyproject.toml ]; then pip install "/src[hub]"; else pip install "claude-skydive[hub] @ $SKYDIVE_SOURCE"; fi \
 && rm -rf /src \
 && playwright install --with-deps --only-shell chromium \
 && apt-get install -y --no-install-recommends fonts-noto-color-emoji fonts-noto-cjk libgomp1 \
 && rm -rf /var/lib/apt/lists/*

# The pilot model only runs on this processor type; without it the hub works with the simple rule pilot.
RUN if [ "$(uname -m)" = x86_64 ]; then \
      python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], '/tmp/llama.tar.gz')" \
        "https://github.com/PrismML-Eng/llama.cpp/releases/download/$LLAMA_RELEASE/llama-$LLAMA_RELEASE-bin-ubuntu-x64.tar.gz" \
      && echo "$LLAMA_SHA256  /tmp/llama.tar.gz" | sha256sum -c - \
      && mkdir -p /opt/llama && tar -xzf /tmp/llama.tar.gz -C /opt/llama --transform='s,.*/,,' --no-same-owner \
      && rm /tmp/llama.tar.gz; \
    fi

RUN useradd --create-home --uid 1000 pilot && mkdir -p /data && chown pilot /data
USER pilot
ENV SKYDIVE_HOST=0.0.0.0 SKYDIVE_PORT=7860 SKYDIVE_DATA=/data/skydive SKYDIVE_START_BROWSER=1 \
    SKYDIVE_LLAMA_SERVER=/opt/llama/llama-server LD_LIBRARY_PATH=/opt/llama
EXPOSE 7860
CMD ["python", "-m", "skydive.hub"]
