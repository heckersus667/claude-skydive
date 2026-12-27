# Put your hub online, with only an iPhone

> The links to `main` below, way A and the installer for a-Shell mini only work when this repo is **public** and the code is on
> the branch **main**. Way B, a Codespace, also works while the repo is private.

The hub is the part that Claude talks to. It has to run on a computer that is on and has an https address.
Your iPhone can not be that computer. Pick one way, then connect Claude.

| | Cost | Good for |
|---|---|---|
| A. Hugging Face Space | needs their PRO plan (9 dollars a month when this was written) | normal use, all done in Safari |
| B. GitHub Codespace | free hours every month | trying it out; it stops by itself after a while |
| C. Your own server with Docker | what the server costs | always on, keeps everything |

Prices and rules of these services change. Look at their pages before you pay.

## A. Hugging Face Space

1. In Safari open `huggingface.co/new-space`. Choose a name, **Docker**, **Blank**, the free CPU hardware, and **Public**.
   Public means that everybody can open the address. Your password keeps them out. Claude can not reach a private Space.
2. In the Space open **Settings**, **Variables and secrets**, **New secret**. Name `SKYDIVE_PASSWORD`, value a long password
   that you use nowhere else (12 characters or more).
3. Open **Files**, **Add file**, **Create a new file**. Name it `Dockerfile`, paste the text of [Dockerfile](Dockerfile), and commit.
4. Wait until the Space says **Running**. Then open its own address, `https://YOURNAME-SPACENAME.hf.space`.
   Use this address and not the page around it, or the login does not work.

A Space forgets its files when it restarts, unless you add storage at `/data`. Then you add your screens and connect Claude again.

## B. GitHub Codespace

1. Open this repo in Safari, tap **Code**, **Codespaces**, **Create codespace**.
2. In the terminal type `bash deploy/codespace.sh` and choose a password.
3. In the tab **Ports** make port 7860 **Public**, then open the address that the script shows.

A codespace stops when you do not use it for a while, and after 12 hours at the latest. The hub is then away until you start it again.

## C. Your own server

```
docker build -f deploy/Dockerfile -t skydive .
docker run -d --name skydive --restart unless-stopped --shm-size 1g \
  -p 127.0.0.1:7860:7860 -v skydive:/data \
  -e SKYDIVE_PASSWORD='a long password' -e SKYDIVE_PUBLIC_URL=https://hub.example.com skydive
```

Put https in front of port 7860, for example with Caddy or a Cloudflare Tunnel. If that proxy sets `X-Forwarded-For`, add
`-e SKYDIVE_TRUST_PROXY=1`, so that wrong passwords are counted per visitor.

## Connect Claude

1. Open your hub and log in. In **Settings** tap **Claude** and copy the address. It ends with `/mcp`.
2. In Safari open `claude.ai/customize/connectors`. Tap **Add**, **Add custom connector**, paste the address, then **Connect**.
3. A page of your hub opens. It shows who gets access (`claude.ai`). Type your owner password.
4. Now it also works in the Claude app. Turn the connector on in a chat and write, for example:
   "Use Skydive. Look at my cloud browser and find the weather for tomorrow."

If you change the address of the hub, remove the connector in Claude and add it again.

## Add a PC or Mac

In the app tap **Screens**, **PC or Mac**, **Get a code**. On that computer install Python 3.11 or later, then:

```
pip install "claude-skydive[desktop] @ https://github.com/heckersus667/claude-skydive/archive/refs/heads/main.zip"
python -m skydive.host --hub https://your-hub --pair CODE --screen desktop
```

macOS asks for two permissions for the terminal app: Accessibility and Screen Recording. Linux needs X11, not Wayland.
Ctrl+C ends it. While it runs, everything on that screen can be seen through your hub.

## Add your real iPhone

This does not work with the iPhone alone. It needs iOS 27 or later, and a computer with
[agent-iphone](https://github.com/minpeter/agent-iphone), a separate program with its own license. The iPhone is paired once
over USB, with Developer Mode on; after that Wi-Fi is enough while that computer runs. Follow its own instructions until
`agent-iphone observe` shows your screen. Then get a code in the app under **Screens**, **iPhone**, and run on that computer:

```
python -m skydive.host --hub https://your-hub --pair CODE --screen iphone
```

## The pilot model

Without a model the hub uses simple rules: they find a button by its name and nothing more. For the trained pilot set these
variables where you set the password (as **variables**, they are not secret):

| Name | Value |
|---|---|
| `SKYDIVE_MODEL_URL` | https address of the base model (.gguf) |
| `SKYDIVE_IMAGES_URL` | https address of its picture part (mmproj .gguf) |
| `SKYDIVE_PATCH_URL` | https address of your training result (.skypatch), if you have one |
| `SKYDIVE_IMAGE_TOKENS` | how finely the model sees, the same number as in training. 256 if you changed nothing |
| `SKYDIVE_FLY_SECONDS` | how long one call may take, 45 to 180. Use 180 on a slow machine. |

Take the file with `PQ2_0` in its name. Without a graphics card one step takes about 8 seconds on 4 processor cores with 256 picture
tokens, and about 34 seconds with 1024. Free machines are often slower than that, and then 1024 runs into the time limit.

Do not let the untouched model work alone. On made-up screens it pressed the wrong thing in 9 of 40 cases and was sure of it.

## If something is wrong

- **The hub does not start:** the log says why. Most often the password is missing or shorter than 12 characters.
- **Claude can not connect:** open `https://your-hub/health`. It must say `ok` without a login.
- **You think somebody has your password:** change `SKYDIVE_PASSWORD` and restart. This ends all logins and also cuts Claude
  off, so connect it again.
