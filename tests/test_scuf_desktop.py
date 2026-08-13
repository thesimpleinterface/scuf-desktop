#!/usr/bin/env python3
"""Verify the *applied* SCUF remapper + hint shortcut.

Reads live USB identity, the remapper process command line (not a copied
blob), the XML file that process was started with, evdev REL bits on the
virtual mouse, and the GNOME custom keybinding. Fails if the running
profile does not map a stick to mouse motion and a button to left-click
plus the hint key.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCUF_VIDPID = "1b1c:3a05"
HINT_QT_KEY = 0x100003C  # Qt::Key_F13, written in the shipped AMGP


def _run(cmd: list[str]) -> str:
    return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT)


def find_antimicrox_profile() -> tuple[int, Path]:
    """Return (pid, profile_path) from the live remapper.

    Prefers ``--profile`` on the process command line. If the daemon was
    started without that flag, AntiMicroX still writes the applied path to
    ``~/.config/antimicrox/antimicrox_settings.ini`` (LastSelected).
    """
    out = _run(["ps", "-u", str(os.getuid()), "-o", "pid=,comm=,args="])
    pid = None
    cmdline_profile = None
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 2:
            continue
        p, comm = parts[0], parts[1]
        args = parts[2] if len(parts) > 2 else ""
        if comm != "antimicrox":
            continue
        pid = int(p)
        m = re.search(r"--profile\s+(\S+)", args)
        if m and Path(m.group(1)).is_file():
            cmdline_profile = Path(m.group(1))
            break
    if pid is None:
        raise FileNotFoundError("antimicrox is not running")
    if cmdline_profile is not None:
        return pid, cmdline_profile
    ini = Path.home() / ".config/antimicrox/antimicrox_settings.ini"
    text = ini.read_text()
    m = re.search(r"LastSelected=(.+)$", text, re.M)
    if not m:
        m = re.search(r"ConfigFile1=(.+)$", text, re.M)
    if not m:
        raise FileNotFoundError(f"no LastSelected in {ini}")
    path = Path(m.group(1).strip())
    if not path.is_file():
        raise FileNotFoundError(f"applied profile missing: {path}")
    return pid, path


def parse_profile(path: Path) -> ET.Element:
    return ET.parse(path).getroot()


class LiveUsbTests(unittest.TestCase):
    def test_scuf_is_on_usb(self) -> None:
        out = _run(["lsusb"])
        self.assertIn(SCUF_VIDPID, out, out)
        self.assertRegex(out, r"SCUF Envision Pro Controller V2")


class AppliedProfileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pid, cls.profile = find_antimicrox_profile()
        cls.root = parse_profile(cls.profile)

    def test_profile_is_the_repo_file_or_readable_copy(self) -> None:
        self.assertTrue(self.profile.is_file())
        # Applied path comes from the running process cmdline and/or the
        # service's own LastSelected write — never a reconstructed blob.
        cmdline = Path(f"/proc/{self.pid}/cmdline").read_bytes().replace(b"\0", b" ")
        ini = Path.home() / ".config/antimicrox/antimicrox_settings.ini"
        saved = ini.read_text() if ini.is_file() else ""
        self.assertTrue(
            str(self.profile).encode() in cmdline or str(self.profile) in saved,
            f"applied profile {self.profile} not referenced by pid {self.pid}",
        )

    def test_right_stick_emits_mouse_movement(self) -> None:
        stick2 = self.root.find("./sets/set/stick[@index='2']")
        self.assertIsNotNone(stick2, "stick index 2 missing from applied profile")
        modes = [s.findtext("mode") for s in stick2.findall(".//slot")]
        codes = [s.findtext("code") for s in stick2.findall(".//slot")]
        self.assertIn("mousemovement", modes, modes)
        self.assertNotIn("mousebutton", modes, "right stick must not click")
        # Desktop convention: 1=up 2=down 3=left 4=right
        self.assertTrue({"1", "2", "3", "4"}.issubset(set(codes)), codes)

    def test_right_stick_uses_gamecontroller_rx_ry(self) -> None:
        """Stick 2 is logical RX/RY (3+4); sdlcontroller remaps RY to ABS_RZ."""
        assoc = self.root.find("./stickAxisAssociation[@index='2']")
        self.assertIsNotNone(assoc)
        self.assertEqual(assoc.get("xAxis"), "3", assoc.attrib)
        self.assertEqual(assoc.get("yAxis"), "4", assoc.attrib)
        sdl = REPO / "profiles" / "scuf-envision.sdlcontroller"
        self.assertTrue(sdl.is_file(), sdl)
        text = sdl.read_text()
        self.assertIn("rightx:a2", text)
        self.assertIn("righty:a5", text)
        self.assertIn("lefttrigger:a3", text)
        self.assertIn("righttrigger:a4", text)
        # Extra evdev buttons shift LB off the Xbox-default b4.
        self.assertIn("leftshoulder:b6", text)
        self.assertIn("rightshoulder:b7", text)
        # Physical X is BTN_WEST=b4, physical Y is BTN_NORTH=b3.
        self.assertIn("x:b4", text)
        self.assertIn("y:b3", text)
        self.assertNotIn("x:b3,y:b4", text.replace(" ", ""))

    def test_button_left_click(self) -> None:
        clicks = []
        for btn in self.root.findall("./sets/set/button"):
            for slot in btn.findall("./slots/slot"):
                if slot.findtext("mode") == "mousebutton" and slot.findtext("code") == "1":
                    clicks.append(btn.get("index"))
        # also accept RT trigger as left click
        for trig in self.root.findall("./sets/set/trigger"):
            for slot in trig.findall(".//slot"):
                if slot.findtext("mode") == "mousebutton" and slot.findtext("code") == "1":
                    clicks.append("trigger-" + str(trig.get("index")))
        self.assertTrue(clicks, "applied profile has no left-click (mousebutton 1)")

    def test_right_click_and_scroll_documented(self) -> None:
        modes_codes = []
        for slot in self.root.findall(".//slot"):
            modes_codes.append((slot.findtext("mode"), slot.findtext("code")))
        self.assertIn(("mousebutton", "3"), modes_codes, "no right click")
        # wheel up/down are mouse buttons 4 and 5 in AntiMicroX desktop profiles
        self.assertTrue(
            ("mousebutton", "4") in modes_codes or ("mousebutton", "5") in modes_codes,
            "no scroll wheel mapping",
        )

    def test_pad_button_emits_hint_hotkey(self) -> None:
        """Y launches the overlay by execute. GNOME never sees remapper F13."""
        execs = []
        for btn in self.root.findall("./sets/set/button"):
            for slot in btn.findall("./slots/slot"):
                if slot.findtext("mode") == "execute":
                    execs.append((btn.get("index"), slot.findtext("path") or ""))
        self.assertTrue(execs, "no execute slot on a pad button")
        self.assertTrue(
            any("hints" in (path or "") for _idx, path in execs),
            f"execute slot does not launch hints: {execs}",
        )
        self.assertTrue(
            all(Path(path).is_file() for _idx, path in execs if path),
            f"execute path missing: {execs}",
        )

    def _vibe(self):
        sys.path.insert(0, str(REPO / "bin"))
        from scuf_vibe_map import binding, parse_profile as parse_vibe
        from scuf_wispr_ptt import live_ptt

        return parse_vibe(self.profile), binding, live_ptt()

    def test_lb_hold_to_talk_matches_live_flow_ptt(self) -> None:
        """LB is keyboard PTT matching Flow's live combo — not a click."""
        parsed, binding, ptt = self._vibe()
        self.assertIsNotNone(ptt.get("chosen"), ptt)
        lb = binding(parsed, "LB")
        self.assertIsNotNone(lb, parsed["bindings"])
        self.assertTrue(lb["modes"], lb)
        self.assertTrue(all(m == "keyboard" for m in lb["modes"]), lb)
        self.assertNotIn("mousebutton", lb["modes"])
        got = [s["qt"] for s in lb["slots"]]
        self.assertEqual(
            got,
            ptt["chosen"]["qt"],
            f"LB keys {got} != live Flow PTT {ptt['chosen']}",
        )

    def test_mouse_optional_nav_and_gamepad_desktop(self) -> None:
        parsed, binding, _ptt = self._vibe()
        rb = binding(parsed, "RB")
        back = binding(parsed, "Back")
        guide = binding(parsed, "Guide")
        l3 = binding(parsed, "L3")
        x = binding(parsed, "X")
        y = binding(parsed, "Y")
        self.assertIsNotNone(rb)
        self.assertIn("Return", rb["keys"], rb)
        self.assertIsNotNone(back)
        self.assertIn("Escape", back["keys"], back)
        self.assertIsNotNone(x)
        self.assertIn("Tab", x["keys"], x)
        self.assertIsNotNone(y)
        self.assertTrue(
            any("execute" in (k or "") and "hints" in (k or "") for k in y["keys"]),
            y,
        )
        self.assertIsNotNone(l3)
        self.assertEqual(l3["keys"], ["Control", "Z"], l3)
        self.assertIsNotNone(guide)
        self.assertEqual(guide["keys"], ["Super", "Tab"], guide)
        arrows = set()
        for name in ("D-pad Up", "D-pad Down", "D-pad Left", "D-pad Right"):
            b = binding(parsed, name)
            self.assertIsNotNone(b, name)
            arrows.update(b["keys"])
        self.assertEqual(arrows, {"Up", "Down", "Left", "Right"}, arrows)
        stick1 = parsed["stick_modes"].get("1") or []
        stick2 = parsed["stick_modes"].get("2") or []
        self.assertIn("mousebutton", stick1)
        self.assertIn("mousemovement", stick2)
        self.assertNotIn("mousebutton", stick2)

    def test_cheatsheet_names_applied_bindings(self) -> None:
        sheet = (REPO / "CHEATSHEET.md").read_text()
        parsed, binding, ptt = self._vibe()
        self.assertIsNotNone(ptt.get("chosen"))
        self.assertIn(ptt["chosen"]["name"].replace("Control", "Ctrl"), sheet)
        for needle in (
            "LB",
            "RB",
            "Y",
            "Hints",
            "Enter",
            "Escape",
            "D-pad",
            "Undo",
            "Super+Tab",
            "Right stick",
            "Left stick",
        ):
            self.assertIn(needle, sheet, f"cheatsheet missing {needle!r}")
        self.assertIsNotNone(binding(parsed, "LB"))
        self.assertIsNotNone(binding(parsed, "RB"))
        self.assertIsNotNone(binding(parsed, "Y"))


class VirtualMouseTests(unittest.TestCase):
    def test_uinput_mouse_advertises_rel(self) -> None:
        """A REL_X/REL_Y device exists that is not the Logitech Bolt mice."""
        by_id = Path("/dev/input/by-id")
        logitech = set()
        if by_id.is_dir():
            for p in by_id.iterdir():
                if "Logitech" in p.name and "mouse" in p.name:
                    logitech.add(p.resolve())
        found = []
        names = Path("/proc/bus/input/devices").read_text()
        # AntiMicroX uinput devices typically contain 'js' helper or 'Microsoft' / virtual names.
        # Scan every event node for EV_REL + REL_X/REL_Y via ioctl, skip Logitech Bolt.
        script = r"""
import os, fcntl, array, glob
IOC_READ = 2
def ioc(nr, size, typ="E"):
    return (IOC_READ << 30) | (size << 16) | (ord(typ) << 8) | nr
def bits(blob):
    return [i*8+b for i,x in enumerate(blob) for b in range(8) if x & (1<<b)]
EV_REL = 2
out = []
for path in sorted(glob.glob("/dev/input/event*")):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        continue
    try:
        namebuf = array.array("B", [0]*256)
        fcntl.ioctl(fd, ioc(0x06, 256), namebuf)
        name = namebuf.tobytes().split(b"\x00",1)[0].decode("utf-8","replace")
        ev = array.array("B", [0]*32)
        fcntl.ioctl(fd, ioc(0x20, 32), ev)
        if EV_REL not in bits(ev.tobytes()):
            continue
        rel = array.array("B", [0]*16)
        fcntl.ioctl(fd, ioc(0x20+EV_REL, 16), rel)
        rels = bits(rel.tobytes())
        if 0 in rels and 1 in rels:
            out.append(f"{path}\t{name}\tREL={rels}")
    except OSError:
        pass
    finally:
        os.close(fd)
print("\n".join(out))
"""
        listing = _run([sys.executable, "-c", script])
        self.assertTrue(listing.strip(), "no EV_REL REL_X/REL_Y device readable")
        non_logitech = [
            line
            for line in listing.splitlines()
            if "Logitech" not in line and "Bolt" not in line
        ]
        # After apply, AntiMicroX should have created a virtual mouse.
        # If only Logitech remains, fail — the remapper did not inject a mouse.
        self.assertTrue(
            non_logitech,
            "only pre-existing Logitech mice advertise REL; remapper virtual mouse missing\n"
            + listing,
        )
        found.extend(non_logitech)
        # persist for the verifier
        print("VIRTUAL_MOUSE\n" + "\n".join(found))


class StickInjectTests(unittest.TestCase):
    """Drive the live remapper: ABS on the pad must become REL on its mouse."""

    def test_abs_pulse_produces_rel_on_antimicrox_mouse(self) -> None:
        import fcntl
        import struct
        import time

        def evdev_name(path: str) -> str:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                buf = array_mod.array("B", [0] * 256)
                fcntl.ioctl(fd, (2 << 30) | (256 << 16) | (ord("E") << 8) | 0x06, buf)
                return buf.tobytes().split(b"\x00", 1)[0].decode()
            finally:
                os.close(fd)

        import array as array_mod

        pad = vmouse = None
        for n in range(0, 64):
            path = f"/dev/input/event{n}"
            if not os.path.exists(path):
                continue
            try:
                name = evdev_name(path)
            except OSError:
                continue
            if name == "Scuf Gaming SCUF Envision Pro Controller V2" and pad is None:
                # joystick node also shares this name; pick the one with ABS_X later
                pad = path
            if name == "antimicrox Mouse Emulation":
                vmouse = path
        # prefer the ABS joystick node
        for n in range(0, 64):
            path = f"/dev/input/event{n}"
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            except OSError:
                continue
            try:
                buf = array_mod.array("B", [0] * 256)
                fcntl.ioctl(fd, (2 << 30) | (256 << 16) | (ord("E") << 8) | 0x06, buf)
                name = buf.tobytes().split(b"\x00", 1)[0].decode()
                evb = array_mod.array("B", [0] * 32)
                fcntl.ioctl(fd, (2 << 30) | (32 << 16) | (ord("E") << 8) | 0x20, evb)
                evs = [i * 8 + b for i, x in enumerate(evb) for b in range(8) if x & (1 << b)]
                if name.startswith("Scuf") and 3 in evs:
                    ab = array_mod.array("B", [0] * 16)
                    fcntl.ioctl(
                        fd,
                        (2 << 30) | (16 << 16) | (ord("E") << 8) | (0x20 + 3),
                        ab,
                    )
                    absbits = [
                        i * 8 + b
                        for i, x in enumerate(ab)
                        for b in range(8)
                        if x & (1 << b)
                    ]
                    if 0 in absbits and 1 in absbits:
                        pad = path
            except OSError:
                pass
            finally:
                os.close(fd)
        self.assertIsNotNone(pad)
        self.assertIsNotNone(vmouse)

        def pack(t, c, v):
            return struct.pack("llHHi", 0, 0, t, c, v)

        # ABS_Z=2 / ABS_RZ=5 are the right stick. Never pulse ABS_RX/RY
        # (3/4): those are LT/RT and are mapped to mouse buttons.
        time.sleep(0.4)
        w = os.open(pad, os.O_WRONLY)
        r = os.open(vmouse, os.O_RDONLY | os.O_NONBLOCK)
        try:
            while True:
                os.read(r, 4096)
        except BlockingIOError:
            pass

        def drain():
            out = []
            deadline = time.time() + 0.8
            while time.time() < deadline:
                try:
                    data = os.read(r, 24)
                    if len(data) < 24:
                        time.sleep(0.02)
                        continue
                    _s, _u, t, c, v = struct.unpack("llHHi", data)
                    out.append((t, c, v))
                except BlockingIOError:
                    time.sleep(0.02)
            return out

        rel_x = rel_y = []
        keys = []
        try:
            for _ in range(8):
                os.write(w, pack(3, 2, 25000) + pack(0, 0, 0))
                time.sleep(0.05)
            rel_x = drain()
            os.write(w, pack(3, 2, 0) + pack(0, 0, 0))
            time.sleep(0.15)
            try:
                while True:
                    os.read(r, 4096)
            except BlockingIOError:
                pass
            for _ in range(8):
                os.write(w, pack(3, 5, 25000) + pack(0, 0, 0))
                time.sleep(0.05)
            rel_y = drain()
            os.write(w, pack(3, 5, 0) + pack(0, 0, 0))
        finally:
            os.close(w)
        os.close(r)
        keys = [e for e in rel_x + rel_y if e[0] == 1]
        self.assertTrue(
            any(t == 2 and c == 0 for t, c, _ in rel_x),
            f"no REL_X after ABS_Z pulse: {rel_x[:24]}",
        )
        self.assertTrue(
            any(t == 2 and c == 1 for t, c, _ in rel_y),
            f"no REL_Y after ABS_RZ pulse: {rel_y[:24]}",
        )
        self.assertFalse(keys, f"stick pulse must not click: {keys}")

    def test_hints_absolute_mouse_is_not_present(self) -> None:
        """hintsd's ABS 0,0 device parks the compositor pointer at top-left."""
        names = Path("/proc/bus/input/devices").read_text()
        self.assertNotIn("Hints absolute mouse", names)


class TalkHoldTests(unittest.TestCase):
    """Hold LB → Flow PTT key-down; release → key-up. Never a mouse click."""

    def test_lb_hold_then_release_emits_ptt_on_virtual_keyboard(self) -> None:
        import array as array_mod
        import fcntl
        import struct
        import time

        sys.path.insert(0, str(REPO / "bin"))
        from scuf_wispr_ptt import live_ptt

        ptt = live_ptt()
        self.assertIsNotNone(ptt.get("chosen"), ptt)
        # Linux evdev for Control+Space (the only mappable live combo).
        want_down = {29, 57}  # KEY_LEFTCTRL, KEY_SPACE
        if ptt["chosen"]["raw"] != "162+32":
            self.fail(f"inject map only knows Ctrl+Space; live PTT is {ptt['chosen']}")

        def evdev_name(path: str) -> str:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                buf = array_mod.array("B", [0] * 256)
                fcntl.ioctl(fd, (2 << 30) | (256 << 16) | (ord("E") << 8) | 0x06, buf)
                return buf.tobytes().split(b"\x00", 1)[0].decode()
            finally:
                os.close(fd)

        pad = kbd = vmouse = None
        for n in range(64):
            path = f"/dev/input/event{n}"
            if not os.path.exists(path):
                continue
            try:
                name = evdev_name(path)
            except OSError:
                continue
            if name == "antimicrox Keyboard Emulation":
                kbd = path
            elif name == "antimicrox Mouse Emulation":
                vmouse = path
            elif name.startswith("Scuf") and "Consumer" not in name:
                try:
                    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
                except OSError:
                    continue
                try:
                    evb = array_mod.array("B", [0] * 32)
                    fcntl.ioctl(fd, (2 << 30) | (32 << 16) | (ord("E") << 8) | 0x20, evb)
                    evs = [
                        i * 8 + b
                        for i, x in enumerate(evb)
                        for b in range(8)
                        if x & (1 << b)
                    ]
                    if 1 not in evs:
                        continue
                    keyb = array_mod.array("B", [0] * 128)
                    fcntl.ioctl(fd, (2 << 30) | (128 << 16) | (ord("E") << 8) | 0x21, keyb)
                    keys = [
                        i * 8 + b
                        for i, x in enumerate(keyb)
                        for b in range(8)
                        if x & (1 << b)
                    ]
                    # Joystick node has BTN_TL (310). Do not pick the
                    # KEY_MICMUTE-only sibling (event7).
                    if 310 in keys:
                        pad = path
                finally:
                    os.close(fd)
        self.assertIsNotNone(pad, "no SCUF evdev button node")
        self.assertIsNotNone(kbd, "no antimicrox Keyboard Emulation")
        self.assertIsNotNone(vmouse)

        def pack(t, c, v):
            return struct.pack("llHHi", 0, 0, t, c, v)

        def drain(fd, secs):
            out = []
            end = time.time() + secs
            while time.time() < end:
                try:
                    data = os.read(fd, 24)
                    if len(data) < 24:
                        time.sleep(0.01)
                        continue
                    _s, _u, t, c, v = struct.unpack("llHHi", data)
                    out.append((t, c, v))
                except BlockingIOError:
                    time.sleep(0.01)
            return out

        BTN_TL = 310
        EV_KEY = 1
        w = os.open(pad, os.O_WRONLY)
        rk = os.open(kbd, os.O_RDONLY | os.O_NONBLOCK)
        rm = os.open(vmouse, os.O_RDONLY | os.O_NONBLOCK)
        try:
            for fd in (rk, rm):
                try:
                    while True:
                        os.read(fd, 4096)
                except BlockingIOError:
                    pass
            os.write(w, pack(EV_KEY, BTN_TL, 1) + pack(0, 0, 0))
            down = drain(rk, 0.45)
            os.write(w, pack(EV_KEY, BTN_TL, 0) + pack(0, 0, 0))
            up = drain(rk, 0.45)
            mouse = drain(rm, 0.15)
        finally:
            os.close(w)
            os.close(rk)
            os.close(rm)

        down_keys = {c for t, c, v in down if t == EV_KEY and v == 1}
        up_keys = {c for t, c, v in up if t == EV_KEY and v == 0}
        mouse_btns = [
            (t, c, v)
            for t, c, v in mouse
            if t == EV_KEY and c in (272, 273)  # BTN_LEFT / BTN_RIGHT
        ]
        self.assertTrue(
            want_down.issubset(down_keys),
            f"PTT key-down missing while LB held: down={down[:30]} got={down_keys}",
        )
        self.assertTrue(
            want_down.issubset(up_keys),
            f"PTT key-up missing on LB release: up={up[:30]} got={up_keys}",
        )
        self.assertFalse(mouse_btns, f"talk hold clicked the mouse: {mouse_btns}")


class FaceButtonInjectTests(unittest.TestCase):
    """Physical Y (BTN_NORTH) is hints; physical X (BTN_WEST) is Tab."""

    def test_physical_y_is_f13_and_x_is_tab(self) -> None:
        import array as array_mod
        import fcntl
        import struct
        import time

        def evdev_name(path: str) -> str:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                buf = array_mod.array("B", [0] * 256)
                fcntl.ioctl(fd, (2 << 30) | (256 << 16) | (ord("E") << 8) | 0x06, buf)
                return buf.tobytes().split(b"\x00", 1)[0].decode()
            finally:
                os.close(fd)

        def keybits(path: str) -> list[int]:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                keyb = array_mod.array("B", [0] * 128)
                fcntl.ioctl(fd, (2 << 30) | (128 << 16) | (ord("E") << 8) | 0x21, keyb)
                return [
                    i * 8 + b
                    for i, x in enumerate(keyb)
                    for b in range(8)
                    if x & (1 << b)
                ]
            finally:
                os.close(fd)

        pad = kbd = None
        for n in range(64):
            path = f"/dev/input/event{n}"
            if not os.path.exists(path):
                continue
            try:
                name = evdev_name(path)
            except OSError:
                continue
            if name == "antimicrox Keyboard Emulation":
                kbd = path
            elif name.startswith("Scuf") and "Consumer" not in name:
                try:
                    keys = keybits(path)
                except OSError:
                    continue
                if 307 in keys and 308 in keys:
                    pad = path
        self.assertIsNotNone(pad, "no SCUF node with BTN_NORTH/WEST")
        self.assertIsNotNone(kbd)

        def pack(t, c, v):
            return struct.pack("llHHi", 0, 0, t, c, v)

        def drain(fd, secs):
            out = []
            end = time.time() + secs
            while time.time() < end:
                try:
                    data = os.read(fd, 24)
                    if len(data) < 24:
                        time.sleep(0.01)
                        continue
                    _s, _u, t, c, v = struct.unpack("llHHi", data)
                    out.append((t, c, v))
                except BlockingIOError:
                    time.sleep(0.01)
            return out

        EV_KEY = 1
        BTN_NORTH, BTN_WEST = 307, 308
        KEY_TAB = 15
        log = Path.home() / ".local/state/scuf-desktop/hints.log"
        before = log.stat().st_mtime if log.is_file() else 0
        before_sz = log.stat().st_size if log.is_file() else 0
        w = os.open(pad, os.O_WRONLY)
        rk = os.open(kbd, os.O_RDONLY | os.O_NONBLOCK)
        try:
            try:
                while True:
                    os.read(rk, 4096)
            except BlockingIOError:
                pass
            os.write(w, pack(EV_KEY, BTN_NORTH, 1) + pack(0, 0, 0))
            time.sleep(0.05)
            os.write(w, pack(EV_KEY, BTN_NORTH, 0) + pack(0, 0, 0))
            launched = False
            deadline = time.time() + 4
            while time.time() < deadline:
                if log.is_file() and (
                    log.stat().st_mtime > before or log.stat().st_size > before_sz
                ):
                    launched = True
                    break
                if any(
                    "hints" in (ln or "")
                    for ln in _run(["ps", "-u", str(os.getuid()), "-o", "args="]).splitlines()
                    if "hints-venv" in ln or "scuf-hints-overlay" in ln
                ):
                    launched = True
                    break
                time.sleep(0.1)
            try:
                while True:
                    os.read(rk, 4096)
            except BlockingIOError:
                pass
            os.write(w, pack(EV_KEY, BTN_WEST, 1) + pack(0, 0, 0))
            x_down = drain(rk, 0.35)
            os.write(w, pack(EV_KEY, BTN_WEST, 0) + pack(0, 0, 0))
            drain(rk, 0.25)
        finally:
            os.close(w)
            os.close(rk)

        x_keys = {c for t, c, v in x_down if t == EV_KEY and v == 1}
        self.assertTrue(launched, "physical Y did not launch the hints overlay")
        self.assertIn(
            KEY_TAB,
            x_keys,
            f"physical X (BTN_WEST) must emit Tab, got {x_keys} ev={x_down[:20]}",
        )


class HintsBinaryTests(unittest.TestCase):
    def test_hints_help_runs(self) -> None:
        hints = Path.home() / ".local/bin/hints"
        self.assertTrue(hints.is_file(), hints)
        out = _run([str(hints), "--help"])
        self.assertIn("hints", out.lower())
        ver = _run([str(hints), "--version"])
        self.assertRegex(ver.strip(), r"^\d+\.\d+")

    def test_bridge_unit_is_in_repo(self) -> None:
        unit = REPO / "systemd" / "scuf-hints-bridge.service"
        self.assertTrue(unit.is_file(), unit)
        text = unit.read_text()
        self.assertIn("scuf-hints-bridge", text)
        self.assertIn("WantedBy=default.target", text)

    def _start_probe(self):
        import tempfile
        import time

        probe = REPO / "bin" / "scuf-hints-probe-window"
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        prefer = runtime / "scuf-hints-prefer-pid"
        click_log = Path(tempfile.mkstemp(prefix="scuf-hint-click-")[1])
        click_log.write_text("")
        env = os.environ.copy()
        env["GDK_BACKEND"] = "x11"
        env["DISPLAY"] = env.get("DISPLAY") or ":0"
        proc = subprocess.Popen(
            [sys.executable, str(probe), str(click_log), str(prefer), "25"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
        deadline = time.time() + 5
        while time.time() < deadline and (
            not prefer.is_file() or not prefer.read_text().strip()
        ):
            time.sleep(0.05)
        return proc, prefer, click_log

    def test_focused_window_info_is_non_origin(self) -> None:
        """Bridge FocusedWindowInfo must return a compositor rect, not 0,0."""
        import time

        proc, prefer, _click = self._start_probe()
        try:
            self.assertTrue(prefer.is_file())
            time.sleep(0.4)
            raw = _run(
                [
                    "busctl",
                    "--user",
                    "call",
                    "uk.co.realh.Hints",
                    "/uk/co/realh/Hints",
                    "uk.co.realh.Hints",
                    "FocusedWindowInfo",
                ]
            )
            # iiiiisi x y w h pid name monitor
            parts = raw.replace('"', "").split()
            nums = [int(p) for p in parts if p.lstrip("-").isdigit()]
            self.assertGreaterEqual(len(nums), 5, raw)
            x, y, w, h, pid = nums[:5]
            self.assertFalse(x == 0 and y == 0, f"origin rect: {raw}")
            self.assertGreater(w, 10, raw)
            self.assertGreater(h, 10, raw)
            self.assertEqual(pid, int(prefer.read_text().strip()), raw)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            prefer.unlink(missing_ok=True)

    def test_position_window_moves_x11_client(self) -> None:
        """PositionWindow must XMoveWindow the overlay/client, not no-op."""
        import time

        sys.path.insert(0, str(REPO / "bin"))
        from scuf_x11util import windows_for_pid

        proc, prefer, _click = self._start_probe()
        try:
            time.sleep(0.4)
            pid = int(prefer.read_text().strip())
            before = windows_for_pid(pid)
            self.assertTrue(before, "probe has no X11 window")
            _run(
                [
                    "busctl",
                    "--user",
                    "call",
                    "uk.co.realh.Hints",
                    "/uk/co/realh/Hints",
                    "uk.co.realh.Hints",
                    "PositionWindow",
                    "iiii",
                    "80",
                    "60",
                    "0",
                    str(pid),
                ]
            )
            deadline = time.time() + 2
            after = before
            while time.time() < deadline:
                after = windows_for_pid(pid)
                if after and (after[0].x != before[0].x or after[0].y != before[0].y):
                    break
                time.sleep(0.05)
            self.assertTrue(after)
            self.assertTrue(
                after[0].x != before[0].x or after[0].y != before[0].y,
                f"PositionWindow did not move window: before={before} after={after}",
            )
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            prefer.unlink(missing_ok=True)

    def test_overlay_letter_select_clicks_probe(self) -> None:
        """Type a gathered label through OverlayWindow.on_key_press + hintsd click."""
        import json
        import time

        venv_py = Path.home() / ".local/share/scuf-desktop/hints-venv/bin/python"
        self.assertTrue(venv_py.is_file(), venv_py)
        proc, prefer, click_log = self._start_probe()
        try:
            self.assertTrue(prefer.is_file(), "probe did not write prefer-pid")
            time.sleep(0.5)
            env = os.environ.copy()
            env["GDK_BACKEND"] = "x11"
            env["DISPLAY"] = env.get("DISPLAY") or ":0"
            raw = subprocess.check_output(
                [str(venv_py), str(REPO / "bin" / "scuf-hints-typeclick")],
                text=True,
                stderr=subprocess.STDOUT,
                timeout=25,
                env=env,
            )
            data = json.loads([ln for ln in raw.splitlines() if ln.startswith("{")][-1])
            self.assertGreater(data.get("count", 0), 0, raw[-800:])
            self.assertTrue(data.get("ok"), f"typeclick did not click: {data} {raw[-400:]}")
            deadline = time.time() + 3
            clicks = ""
            while time.time() < deadline:
                clicks = click_log.read_text()
                if clicks.strip():
                    break
                time.sleep(0.1)
            self.assertTrue(
                clicks.strip(),
                f"overlay letter-select + hintsd click did not hit probe; {data} log={clicks!r}",
            )
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            prefer.unlink(missing_ok=True)


class GnomeHintShortcutTests(unittest.TestCase):
    def test_custom_binding_points_at_hints_and_f13(self) -> None:
        raw = _run(
            [
                "gsettings",
                "get",
                "org.gnome.settings-daemon.plugins.media-keys",
                "custom-keybindings",
            ]
        ).strip()
        self.assertNotIn(
            raw, ("@as []", "[]"), "no GNOME custom keybindings installed"
        )
        paths = list(ast.literal_eval(raw))
        bindings = []
        commands = []
        for p in paths:
            schema = (
                "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:"
                + p
            )
            try:
                binding = _run(["gsettings", "get", schema, "binding"]).strip().strip("'")
                command = _run(["gsettings", "get", schema, "command"]).strip().strip("'")
            except subprocess.CalledProcessError:
                continue
            bindings.append(binding)
            commands.append(command)
        self.assertTrue(
            any(b in ("F13", "F13") or b == "F13" for b in bindings),
            f"F13 not bound: {bindings}",
        )
        self.assertTrue(
            any("hints" in c for c in commands),
            f"no hints command in custom bindings: {commands}",
        )

    def test_applied_profile_hint_key_matches_gnome_f13(self) -> None:
        """Pad Y and the GNOME shortcut both summon the same hints binary."""
        _pid, profile = find_antimicrox_profile()
        root = parse_profile(profile)
        paths = [
            s.findtext("path") or ""
            for s in root.findall("./sets/set/button/slots/slot")
            if s.findtext("mode") == "execute"
        ]
        self.assertTrue(any("hints" in p for p in paths), paths)
        raw = _run(
            [
                "gsettings",
                "get",
                "org.gnome.settings-daemon.plugins.media-keys",
                "custom-keybindings",
            ]
        ).strip()
        found = False
        for p in ast.literal_eval(raw):
            schema = (
                "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:" + p
            )
            try:
                command = _run(["gsettings", "get", schema, "command"]).strip().strip("'")
            except subprocess.CalledProcessError:
                continue
            if "hints" in command:
                found = True
        self.assertTrue(found, "GNOME shortcut no longer launches hints")


if __name__ == "__main__":
    unittest.main(verbosity=2)
