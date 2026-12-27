# Skydive on the iPhone

1. Get **a-Shell mini** from the App Store and open it.
2. Type these two lines, one after the other:

   ```
   curl -L https://raw.githubusercontent.com/heckersus667/claude-skydive/main/phone/install.py -o ~/Documents/install.py
   python3 ~/Documents/install.py
   ```

3. A page opens. Tap **Claude Skydive**, then **Install**. After that you can start the demo right there, or enter the address of your hub
   in the settings.

If no page opens, type `python3 ~/Documents/install.py --text`. Then everything happens in the terminal.

## What it does

| Command | |
| --- | --- |
| `skydive` | asks for the hub address once, checks the hub, opens the page in Safari |
| `skydive demo` | runs a small pretend hub and opens the page inside a-Shell |
| `skydive hub` | changes the address |
| `skydive check` | says if the hub answers |
| `skydive home` | how to get it on the Home Screen |
| `skydive setup` | opens the installer page again: files, download, version, hub address, delete |
| `skydive update`, `skydive remove` | newest version, or delete it |

All files are in `Documents/claude-skydive` and `Documents/bin/skydive` of a-Shell mini.

## Limits

- a-Shell mini can not tap inside other apps. iOS does not allow that to any app.
- Claude can not reach a-Shell mini from outside. Claude talks to the hub, and the hub needs its own computer or server.
- The installer page runs only on the phone itself, only while it is open, and only the page that a-Shell opened can use it.
- It has not been tried on a real iPhone yet, only in Chromium at iPhone size.
- iOS pauses a-Shell when you switch to another app. That is why the demo opens inside a-Shell and not in Safari. The real hub runs somewhere else, so it goes on.
