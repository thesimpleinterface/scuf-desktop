# scuf-desktop

Use a **Corsair SCUF Envision Pro Controller V2** (`1b1c:3a05`) as a Linux
desktop: mouse, clicks, hold-to-talk, and a Shortcat-style type-to-click
overlay. Built so you can vibe-code without touching a mouse or keyboard.

This is the Linux analog of Mac Shortcat / Homerow, not the Chrome-only
Vimium extension.

## What you get

| Control | Action |
|---|---|
| Right stick | Pointer |
| Left stick | Scroll |
| **A** / RT | Left click |
| **B** / LT | Right click |
| **LB** (hold) | [Wispr Flow](https://wisprflow.ai) push-to-talk (reads Flow’s live shortcut; usually Ctrl+Space) |
| **Y** | Hints overlay (launches directly; type letters to click) |
| **X** | Tab |
| **RB** | Enter |
| **Back** | Escape |
| **Start** | GNOME overview |
| **Guide** | Next window |
| **L3** / **R3** | Undo / redo |
| D-pad | Arrow keys |

Full layout: [CHEATSHEET.md](CHEATSHEET.md).

Mouse-optional click: **Y** → D-pad or **X** → **RB**. Stick + **A** still works when an app is not hintable.

## Requirements

- Linux, GNOME on Wayland (tested on Ubuntu + GNOME Shell 50)
- The Envision Pro V2 over USB
- Write access to `/dev/uinput` and evdev (user ACL or `input` group)
- [AntiMicroX](https://github.com/AntiMicroX/antimicrox) (AppImage extract is enough; no root)
- Optional: Wispr Flow already installed, for hold-to-talk
- Optional: [hints](https://github.com/AlfredoSequeida/hints) for the overlay

## Install

```bash
git clone https://github.com/thesimpleinterface/scuf-desktop.git
cd scuf-desktop
# AntiMicroX AppImage, extracted (no FUSE required):
#   mkdir -p ~/.local/opt && cd ~/.local/opt
#   ./AntiMicroX-x86_64.AppImage --appimage-extract
chmod +x bin/scuf-desktop-apply bin/install
./bin/install
scuf-desktop-apply
scuf-desktop-status
```

`./bin/install` writes `~/.local/bin` wrappers, a GNOME autostart entry, and
user systemd units that do not hard-code the clone path.

Then (optional overlay):

```bash
./bin/install-hints
./bin/install-gnome-shortcut
```

Do **not** enable always-on `hintsd`. Its “Hints absolute mouse” device sits
at `0,0` and parks the cursor in the top-left corner.

On GNOME 50 the upstream hints Shell extension may not hot-load; a user
D-Bus bridge (`scuf-hints-bridge.service`) implements the same API. The
official extension is enabled for the next login.

## Tests

```bash
python3 tests/test_scuf_desktop.py
```

Tests read the **running** AntiMicroX profile (not a copied blob), the live
Wispr Flow PTT shortcut, and inject pad events to prove stick → mouse and
LB hold/release → Ctrl+Space.

## Why this remapper

Official iCUE is Windows-only. `input-remapper` needs extra system packages.
AntiMicroX `--eventgen uinput` runs as the logged-in user when uinput ACLs
are already in place.

This pad’s SDL layout is not stock Xbox: right-stick Y is axis `a5`
(`ABS_RZ`), and extra evdev buttons sit between the face/shoulder set.
`profiles/scuf-envision.sdlcontroller` is the mapping that makes **Y** =
hints and **LB** = talk.

## Limits

- Paddles hardware-mirror existing buttons (no unique Linux HID reports).
- Extra G-keys / `KEY_MICMUTE` live on other HID nodes and are not in the
  GameController profile.
- Electron / some TUIs still need the stick; GTK/GNOME windows are hintable.
- Not medical advice. Rest your hands.

## License

MIT. See [LICENSE](LICENSE).
