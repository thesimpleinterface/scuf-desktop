#!/usr/bin/env python3
"""Parse the applied AntiMicroX GameController profile into named bindings."""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# 1-based SDL_GameControllerButton as AntiMicroX writes them.
BUTTON_NAMES = {
    "1": "A",
    "2": "B",
    "3": "X",
    "4": "Y",
    "5": "Back",
    "6": "Guide",
    "7": "Start",
    "8": "L3",
    "9": "R3",
    "10": "LB",
    "11": "RB",
}

DPAD_NAMES = {
    "1": "D-pad Up",
    "2": "D-pad Right",
    "4": "D-pad Down",
    "8": "D-pad Left",
}

TRIGGER_NAMES = {
    "5": "LT",
    "6": "RT",
}

QT_NAMES = {
    0x20: "Space",
    0x5A: "Z",
    0x01000000: "Escape",
    0x01000001: "Tab",
    0x01000004: "Return",
    0x01000005: "Enter",
    0x01000012: "Left",
    0x01000013: "Up",
    0x01000014: "Right",
    0x01000015: "Down",
    0x01000020: "Shift",
    0x01000021: "Control",
    0x01000022: "Super",
    0x01000023: "Alt",
    0x0100003C: "F13",
}

MOUSEBUTTON_NAMES = {
    "1": "Left click",
    "2": "Middle click",
    "3": "Right click",
    "4": "Wheel up",
    "5": "Wheel down",
}

MOUSEMOVE_NAMES = {
    "1": "Mouse up",
    "2": "Mouse down",
    "3": "Mouse left",
    "4": "Mouse right",
}


def _slot_desc(slot: ET.Element) -> dict:
    mode = slot.findtext("mode") or ""
    raw = slot.findtext("code") or ""
    item: dict = {"mode": mode, "code": raw}
    if mode == "keyboard":
        qt = int(raw, 0)
        item["qt"] = qt
        item["key"] = QT_NAMES.get(qt, hex(qt))
    elif mode == "execute":
        path = slot.findtext("path") or ""
        item["path"] = path
        item["key"] = "execute " + path
    elif mode == "mousebutton":
        item["key"] = MOUSEBUTTON_NAMES.get(raw, f"mousebutton {raw}")
    elif mode == "mousemovement":
        item["key"] = MOUSEMOVE_NAMES.get(raw, f"mousemovement {raw}")
    return item


def _slots_of(el: ET.Element) -> list[dict]:
    return [_slot_desc(s) for s in el.findall("./slots/slot")]


def parse_profile(path: Path | str) -> dict:
    root = ET.parse(path).getroot()
    bindings: list[dict] = []

    for btn in root.findall("./sets/set/button"):
        idx = btn.get("index") or ""
        slots = _slots_of(btn)
        bindings.append(
            {
                "control": BUTTON_NAMES.get(idx, f"button {idx}"),
                "index": idx,
                "kind": "button",
                "slots": slots,
                "keys": [s.get("key") for s in slots if s.get("key")],
                "modes": [s["mode"] for s in slots],
            }
        )

    for dpad in root.findall("./sets/set/dpad"):
        for db in dpad.findall("./dpadbutton"):
            idx = db.get("index") or ""
            slots = _slots_of(db)
            bindings.append(
                {
                    "control": DPAD_NAMES.get(idx, f"D-pad {idx}"),
                    "index": idx,
                    "kind": "dpad",
                    "slots": slots,
                    "keys": [s.get("key") for s in slots if s.get("key")],
                    "modes": [s["mode"] for s in slots],
                }
            )

    for trig in root.findall("./sets/set/trigger"):
        idx = trig.get("index") or ""
        slots = []
        for tb in trig.findall("./triggerbutton"):
            slots.extend(_slots_of(tb))
        bindings.append(
            {
                "control": TRIGGER_NAMES.get(idx, f"trigger {idx}"),
                "index": idx,
                "kind": "trigger",
                "slots": slots,
                "keys": [s.get("key") for s in slots if s.get("key")],
                "modes": [s["mode"] for s in slots],
            }
        )

    stick_summary = {}
    for stick in root.findall("./sets/set/stick"):
        idx = stick.get("index") or ""
        modes = [s.findtext("mode") for s in stick.findall(".//slot")]
        stick_summary[idx] = modes

    assoc2 = root.find("./stickAxisAssociation[@index='2']")
    return {
        "profile": str(path),
        "name": root.findtext("profilename"),
        "stick2_axes": {
            "xAxis": assoc2.get("xAxis") if assoc2 is not None else None,
            "yAxis": assoc2.get("yAxis") if assoc2 is not None else None,
        },
        "stick_modes": stick_summary,
        "bindings": bindings,
    }


def binding(parsed: dict, control: str) -> dict | None:
    for b in parsed["bindings"]:
        if b["control"] == control:
            return b
    return None


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    if path is None:
        sys.stderr.write("usage: scuf_vibe_map.py PROFILE.amgp\n")
        return 2
    json.dump(parse_profile(path), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
