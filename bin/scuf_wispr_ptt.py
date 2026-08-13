#!/usr/bin/env python3
"""Read Wispr Flow's live push-to-talk shortcut. No guessed keys.

Flow stores Electron/Windows-style key codes in
``~/.config/Wispr Flow/config.json`` under ``prefs.shortcuts`` and
``prefs.cache.splitKeybinds``. Values equal to ``ptt`` are hold-to-talk.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

DEFAULT_FLOW_CONFIG = Path.home() / ".config" / "Wispr Flow" / "config.json"

# Flow uses Chromium `KeyboardEvent.keyCode` plus the left/right variants
# (160–165). Qt codes are what AntiMicroX writes in the AMGP <code> tags.
ELECTRON_TO_QT: dict[int, int] = {
    16: 0x01000020,  # Shift
    17: 0x01000021,  # Control
    18: 0x01000023,  # Alt
    27: 0x01000000,  # Escape
    32: 0x20,  # Space
    90: 0x5A,  # Z
    91: 0x01000022,  # Meta / Super
    160: 0x01000020,  # Left Shift
    161: 0x01000020,  # Right Shift
    162: 0x01000021,  # Left Control
    163: 0x01000021,  # Right Control
    164: 0x01000023,  # Left Alt
    165: 0x01000023,  # Right Alt
}

ELECTRON_NAMES: dict[int, str] = {
    16: "Shift",
    17: "Control",
    18: "Alt",
    27: "Escape",
    32: "Space",
    90: "Z",
    91: "Super",
    160: "Shift",
    161: "Shift",
    162: "Control",
    163: "Control",
    164: "Alt",
    165: "Alt",
}


def load_flow_config(path: Path | None = None) -> dict:
    cfg = Path(path) if path else DEFAULT_FLOW_CONFIG
    if not cfg.is_file():
        raise FileNotFoundError(f"Wispr Flow config missing: {cfg}")
    return json.loads(cfg.read_text())


def ptt_combos(cfg: dict) -> list[list[int]]:
    """Every PTT binding as a list of Electron key codes."""
    found: list[list[int]] = []
    seen: set[tuple[int, ...]] = set()

    def add(codes: list[int]) -> None:
        key = tuple(codes)
        if not key or key in seen:
            return
        seen.add(key)
        found.append(list(codes))

    prefs = cfg.get("prefs") or {}
    shortcuts = prefs.get("shortcuts") or {}
    if isinstance(shortcuts, dict):
        for raw, action in shortcuts.items():
            if action != "ptt":
                continue
            add([int(p) for p in str(raw).split("+") if p.strip().isdigit()])

    cache = prefs.get("cache") or {}
    for bind in cache.get("splitKeybinds") or []:
        if not isinstance(bind, dict) or bind.get("value") != "ptt":
            continue
        shortcut = bind.get("shortcut") or []
        add([int(c) for c in shortcut])

    return found


def combo_to_qt(codes: list[int]) -> list[int] | None:
    qt: list[int] = []
    for code in codes:
        if code not in ELECTRON_TO_QT:
            return None
        qt.append(ELECTRON_TO_QT[code])
    return qt or None


def combo_name(codes: list[int]) -> str:
    return "+".join(ELECTRON_NAMES.get(c, str(c)) for c in codes)


def live_ptt(path: Path | None = None) -> dict:
    """Pick the first PTT combo we can emit as keyboard keys.

    Unknown single codes (Flow also lists ``4100``) are reported but not used.
    """
    cfg = load_flow_config(path)
    combos = ptt_combos(cfg)
    chosen = None
    for combo in combos:
        qt = combo_to_qt(combo)
        if qt:
            chosen = {
                "electron": combo,
                "qt": qt,
                "name": combo_name(combo),
                "raw": "+".join(str(c) for c in combo),
            }
            break
    return {
        "config": str(path or DEFAULT_FLOW_CONFIG),
        "all": [
            {
                "electron": c,
                "raw": "+".join(str(x) for x in c),
                "name": combo_name(c),
                "mappable": combo_to_qt(c) is not None,
            }
            for c in combos
        ],
        "chosen": chosen,
    }


def main() -> int:
    info = live_ptt()
    json.dump(info, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0 if info.get("chosen") else 1


if __name__ == "__main__":
    raise SystemExit(main())
