# How it is built

## The parts

| Folder | What it is |
|---|---|
| `skydive/hub` | the server: tools for Claude (MCP), login (OAuth), API and live pictures for the web app |
| `skydive/screens` | one file per kind of screen: cloud browser, desktop, iPhone, and a screen on another computer |
| `skydive/safety.py` | the rules that decide when you are asked |
| `skydive/pilot` | the pilot: the prompt, the client for llama-server, simple rules as a fallback, and the patch format |
| `skydive/gui` | the web app. Plain HTML, CSS and JavaScript, nothing to build, English and German |
| `skydive/host.py` | the program for a PC or Mac. It dials out to the hub, so nothing has to be opened |
| `phone` | for a-Shell mini: the installer with its page, the `skydive` command, and a demo |
| `ios` | the iPhone app: a start screen, the page of the hub, and the demo without a hub. GitHub builds it |
| `train` | makes the training screens and trains the pilot |

## One flight

1. Claude calls `fly` with a few short steps.
2. The hub takes a picture and gives it to the pilot together with the step and the list of controls.
3. The pilot answers with one action and how sure it is. Below 50% the step goes back to Claude.
4. The hub checks that the action is a valid one, looks again, and refuses if the place has changed since the picture.
5. `safety.py` looks at what the action would hit. Risky steps wait for the owner.
6. The hub does it, takes a new picture, and the pilot goes on until it says that the step is done.

One call ends after 45 seconds and tells Claude which steps are left. Claude's side gives up on long calls, so the hub ends first.

Claude can also act by itself with `act`. It has to name the picture it decided on, and an old picture is refused.

Positions are whole numbers from 0 to 1000 in both directions, on every screen.

## Decisions

- **Only the owner can allow something, and only in the web app.** There is no tool for it, so text on a page that convinces
  Claude is not enough.
- **Everything on a screen is data.** The tools tell Claude so, and the rules do not depend on Claude believing it.
- **When the hub can not tell, it asks.** That includes buttons without a name, pictures, and sealed parts of a page.
- **An open question blocks Claude on every real device.** The web app with the Allow button could be on that very screen.
- **The hub looks up a web address itself and connects to exactly that address.** A page can not reach the hub's own network by
  a redirect or by changing its address in between.
- **Tokens are stored as hashes.** A new password ends all logins and cuts Claude off.

## Known limits

- A website that is built to deceive can label a dangerous button with a harmless word.
- 60 wrong passwords within 5 minutes, from anybody, block new logins for that time. You stay logged in where you already are.
- Logging out in one place does not close a page that is already open in another.
- The words for risky buttons are in English, German, French, Spanish, Italian, Portuguese and Dutch. In other languages the hub
  only notices password fields, card numbers and unreadable places.

## Why the pilot is a small ternary model

Every weight is -1, 0 or +1 times a shared scale, so the model file is small and runs on a processor without a graphics card. It
starts from PrismML's Ternary Bonsai 2 2B. Our training keeps the weights ternary the whole time and only changes which of the
three values a weight has. The result is a patch on top of the public file. See [train/README.md](../train/README.md).
