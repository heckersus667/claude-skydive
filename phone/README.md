# Skydive on the iPhone

1. Get **a-Shell mini** from the App Store and open it.
2. Type these two lines, one after the other:

   ```
   curl -L https://raw.githubusercontent.com/heckersus667/claude-skydive/main/phone/install.py -o ~/Documents/install.py
   python3 ~/Documents/install.py
   ```

3. Type `skydive demo` to try the page, or `skydive` to open your hub.

## What it does

| Command | |
| --- | --- |
| `skydive` | asks for the hub address once, checks the hub, opens the page in Safari |
| `skydive demo` | runs a small pretend hub and opens the page inside a-Shell |
| `skydive hub` | changes the address |
| `skydive check` | says if the hub answers |
| `skydive home` | how to get it on the Home Screen |
| `skydive update`, `skydive remove` | newest version, or delete it |

All files are in `Documents/claude-skydive` and `Documents/bin/skydive` of a-Shell mini.

## Limits

- a-Shell mini can not tap inside other apps. iOS does not allow that to any app.
- Claude can not reach a-Shell mini from outside. Claude talks to the hub, and the hub needs its own computer or server.
- iOS pauses a-Shell when you switch to another app. That is why the demo opens inside a-Shell and not in Safari. The real hub runs somewhere else, so it goes on.
