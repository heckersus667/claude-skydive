# Claude Skydive

Claude looks at a screen and controls it. You watch on your iPhone, answer when something matters, and can stop it at any time.

It is an open take on the idea behind OpenAI's Skydive, made for Claude and for people who only have an iPhone.

```
Claude app ──── connector ────┐
                              ▼
your iPhone ── web app ──►  the hub  ──►  cloud browser
(watch, allow, stop)          │      ──►  your PC or Mac
                              │      ──►  your real iPhone (needs a computer next to it)
                              ▼
                        the pilot: a small model that does the clicking
```

- **Claude** plans. It uses the hub as a custom connector, so you need no API key.
- **The pilot** carries out short steps like "tap Search". When it is not sure, it gives the step back to Claude.
- **The hub** connects everything and checks every step before it happens.
- **You** see the screen live. Buying, signing in, passwords and similar steps wait for your answer. Claude can not give that answer.

## What works and what does not

| | State |
|---|---|
| Hub, web app, cloud browser, login for Claude, approvals, Stop | works, tested together as real programs |
| PC or Mac | tested on Linux only. Windows and macOS are written but were never run |
| Real iPhone | written for [agent-iphone](https://github.com/minpeter/agent-iphone), tested only with a stand-in. Needs iOS 27, Developer Mode and a computer |
| The connector in the real Claude app | not tried yet. Tested with the official MCP client, which signs in the same way |
| Web app in Safari on a real iPhone | not tried yet. Tested in Safari in the iPhone simulator (iOS 26.5), and in Chromium at iPhone sizes |
| iPhone app for Scarlet and similar installers | starts in the iPhone simulator (iOS 26.5), with the demo and with a hub. Not tried with Scarlet or on a real iPhone yet |
| a-Shell mini | not tried on a phone yet |
| **The trained pilot model** | **does not exist yet.** The training is ready. It was run from start to end only with a tiny random model, and its match check also with the real one. Until you train it, the pilot is a set of simple rules that find a button by its name |

iOS lets no app tap inside other apps. So nothing here can control your iPhone from the iPhone alone.

## Start

- **Put the hub online from your iPhone:** [deploy/GUIDE.md](deploy/GUIDE.md)
- **Try the page in a-Shell mini first:** [phone/README.md](phone/README.md)
- **Install it as an app, with Scarlet for example:** [ios/README.md](ios/README.md)
- **Train the pilot on Kaggle for free:** [train/README.md](train/README.md)

On a computer:

```
pip install ".[hub]"
playwright install chromium
python -m skydive.hub --start-browser
```

It prints a password and listens on http://127.0.0.1:7860.

## How safe is it?

- The hub asks you before it buys, signs in, types into a password field, sends, deletes, installs or changes security
  settings. In "Automatic" it only asks for money, logins, secrets, programs that run commands, and screens it can not read.
- It decides by what a button shows, not by what Claude says about it. Hidden characters, lookalike letters and a second name
  for screen readers do not get past it. When a button has no readable name, it asks.
- **This has a limit.** A website that is built to deceive can put a harmless word on a button that does something else. Do not
  leave a browser alone on sites you do not trust, and do not save payment cards in it.
- Stop works at once, also in the middle of a step, and stays on after a restart.
- The cloud browser can not open addresses inside the network of the hub.
- Typed text is never written to the activity list, the logs or a file. Only its length is.

More about this in [docs/DESIGN.md](docs/DESIGN.md).

## Tests

```
pip install ".[hub,desktop,dev]"
pytest
```

The training tests also need `torch` and `numpy`. Two of them need `SKYDIVE_LLAMA_SERVER`, the path of a llama-server from
[PrismML's releases](https://github.com/PrismML-Eng/llama.cpp/releases). Tests whose parts are missing are skipped.

## License

All rights reserved, see [LICENSE](LICENSE). The code is public to read, not free to use. Parts from other projects keep their own
licenses, see [THIRD_PARTY.md](THIRD_PARTY.md).

Claude Skydive is not made by Anthropic or OpenAI.
