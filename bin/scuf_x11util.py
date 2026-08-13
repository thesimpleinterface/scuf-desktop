#!/usr/bin/env python3
"""X11/Xwayland helpers: window geometry by pid, and move-by-pid.

Used by scuf-hints-bridge so FocusedWindowInfo can return a compositor
rect (not AT-SPI's 0,0) and PositionWindow can actually place the hints
overlay, which GTK cannot do on GNOME Wayland without the Shell extension.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
from dataclasses import dataclass

lib = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")

lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
lib.XOpenDisplay.restype = ctypes.c_void_p
lib.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
lib.XDefaultRootWindow.restype = ctypes.c_ulong
lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
lib.XInternAtom.restype = ctypes.c_ulong
lib.XGetWindowProperty.argtypes = [
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_ulong,
    ctypes.c_long,
    ctypes.c_long,
    ctypes.c_int,
    ctypes.c_ulong,
    ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
]
lib.XGetWindowProperty.restype = ctypes.c_int
lib.XFree.argtypes = [ctypes.c_void_p]
lib.XQueryTree.argtypes = [
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.c_ulong),
    ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
    ctypes.POINTER(ctypes.c_uint),
]
lib.XQueryTree.restype = ctypes.c_int
lib.XGetWindowAttributes.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
lib.XGetWindowAttributes.restype = ctypes.c_int
lib.XTranslateCoordinates.argtypes = [
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_ulong,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(ctypes.c_int),
    ctypes.POINTER(ctypes.c_ulong),
]
lib.XTranslateCoordinates.restype = ctypes.c_int
lib.XMoveWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int]
lib.XMoveWindow.restype = ctypes.c_int
lib.XFlush.argtypes = [ctypes.c_void_p]
lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
lib.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
lib.XDisplayWidth.restype = ctypes.c_int
lib.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
lib.XDisplayHeight.restype = ctypes.c_int
lib.XDefaultScreen.argtypes = [ctypes.c_void_p]
lib.XDefaultScreen.restype = ctypes.c_int

AnyPropertyType = ctypes.c_ulong(0)


class XWindowAttributes(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("width", ctypes.c_int),
        ("height", ctypes.c_int),
        ("border_width", ctypes.c_int),
        ("depth", ctypes.c_int),
        ("visual", ctypes.c_void_p),
        ("root", ctypes.c_ulong),
        ("class", ctypes.c_int),
        ("bit_gravity", ctypes.c_int),
        ("win_gravity", ctypes.c_int),
        ("backing_store", ctypes.c_int),
        ("backing_planes", ctypes.c_ulong),
        ("backing_pixel", ctypes.c_ulong),
        ("save_under", ctypes.c_int),
        ("colormap", ctypes.c_ulong),
        ("map_installed", ctypes.c_int),
        ("map_state", ctypes.c_int),
        ("all_event_masks", ctypes.c_long),
        ("your_event_mask", ctypes.c_long),
        ("do_not_propagate_mask", ctypes.c_long),
        ("override_redirect", ctypes.c_int),
        ("screen", ctypes.c_void_p),
    ]


IsUnmapped = 0
IsUnviewable = 1
IsViewable = 2


@dataclass
class WinGeom:
    wid: int
    x: int
    y: int
    width: int
    height: int
    pid: int


def _display():
    dpy_name = os.environ.get("DISPLAY", ":0").encode()
    dpy = lib.XOpenDisplay(dpy_name)
    if not dpy:
        raise RuntimeError(f"cannot open X display {dpy_name!r}")
    return dpy


def _get_prop(dpy, win, atom_name: bytes, expected_fmt=32) -> list[int]:
    atom = lib.XInternAtom(dpy, atom_name, 0)
    actual_type = ctypes.c_ulong()
    actual_fmt = ctypes.c_int()
    nitems = ctypes.c_ulong()
    bytes_after = ctypes.c_ulong()
    prop = ctypes.POINTER(ctypes.c_ubyte)()
    status = lib.XGetWindowProperty(
        dpy,
        win,
        atom,
        0,
        4096,
        0,
        AnyPropertyType,
        ctypes.byref(actual_type),
        ctypes.byref(actual_fmt),
        ctypes.byref(nitems),
        ctypes.byref(bytes_after),
        ctypes.byref(prop),
    )
    if status != 0 or not prop:
        return []
    try:
        fmt = actual_fmt.value
        count = nitems.value
        if fmt == 32:
            arr = ctypes.cast(prop, ctypes.POINTER(ctypes.c_ulong))
            return [int(arr[i]) for i in range(count)]
        if fmt == 8:
            return [int(prop[i]) for i in range(count)]
        return []
    finally:
        lib.XFree(prop)


def _abs_geom(dpy, root, wid) -> tuple[int, int, int, int] | None:
    attrs = XWindowAttributes()
    if not lib.XGetWindowAttributes(dpy, wid, ctypes.byref(attrs)):
        return None
    if attrs.map_state != IsViewable:
        return None
    rx = ctypes.c_int()
    ry = ctypes.c_int()
    child = ctypes.c_ulong()
    lib.XTranslateCoordinates(
        dpy, wid, root, 0, 0, ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(child)
    )
    return rx.value, ry.value, int(attrs.width), int(attrs.height)


def _walk(dpy, root, win, out: list[int]) -> None:
    root_r = ctypes.c_ulong()
    parent = ctypes.c_ulong()
    children = ctypes.POINTER(ctypes.c_ulong)()
    n = ctypes.c_uint()
    if not lib.XQueryTree(
        dpy, win, ctypes.byref(root_r), ctypes.byref(parent), ctypes.byref(children), ctypes.byref(n)
    ):
        return
    try:
        for i in range(n.value):
            child = int(children[i])
            out.append(child)
            _walk(dpy, root, child, out)
    finally:
        if children:
            lib.XFree(children)


def windows_for_pid(pid: int) -> list[WinGeom]:
    dpy = _display()
    try:
        root = lib.XDefaultRootWindow(dpy)
        clients = _get_prop(dpy, root, b"_NET_CLIENT_LIST")
        if not clients:
            clients = []
            _walk(dpy, root, root, clients)
        found: list[WinGeom] = []
        for wid in clients:
            pids = _get_prop(dpy, wid, b"_NET_WM_PID")
            if not pids or int(pids[0]) != pid:
                continue
            geom = _abs_geom(dpy, root, wid)
            if not geom:
                continue
            x, y, w, h = geom
            if w < 2 or h < 2:
                continue
            found.append(WinGeom(wid, x, y, w, h, pid))
        return found
    finally:
        lib.XCloseDisplay(dpy)


def active_window() -> WinGeom | None:
    dpy = _display()
    try:
        root = lib.XDefaultRootWindow(dpy)
        ids = _get_prop(dpy, root, b"_NET_ACTIVE_WINDOW")
        if not ids or ids[0] == 0:
            return None
        wid = int(ids[0])
        geom = _abs_geom(dpy, root, wid)
        if not geom:
            return None
        pids = _get_prop(dpy, wid, b"_NET_WM_PID")
        pid = int(pids[0]) if pids else -1
        x, y, w, h = geom
        return WinGeom(wid, x, y, w, h, pid)
    finally:
        lib.XCloseDisplay(dpy)


def move_window(wid: int, x: int, y: int) -> None:
    dpy = _display()
    try:
        lib.XMoveWindow(dpy, wid, int(x), int(y))
        lib.XFlush(dpy)
    finally:
        lib.XCloseDisplay(dpy)


def root_size() -> tuple[int, int]:
    dpy = _display()
    try:
        screen = lib.XDefaultScreen(dpy)
        return int(lib.XDisplayWidth(dpy, screen)), int(lib.XDisplayHeight(dpy, screen))
    finally:
        lib.XCloseDisplay(dpy)


def logical_screen_size() -> tuple[int, int]:
    """GNOME logical screen (matches hintsd uinput / Gdk), via Shell.Introspect."""
    try:
        from gi.repository import Gio

        proxy = Gio.DBusProxy.new_for_bus_sync(
            Gio.BusType.SESSION,
            Gio.DBusProxyFlags.NONE,
            None,
            "org.gnome.Shell",
            "/org/gnome/Shell/Introspect",
            "org.gnome.Shell.Introspect",
            None,
        )
        variant = proxy.get_cached_property("ScreenSize")
        if variant is None:
            variant = proxy.call_sync(
                "org.freedesktop.DBus.Properties.Get",
                None,
                0,
                1000,
                None,
            )
        if variant is not None:
            val = variant.unpack()
            if isinstance(val, (tuple, list)) and len(val) == 2:
                return int(val[0]), int(val[1])
    except Exception:
        pass
    return root_size()


def scale_to_logical(x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
    x11w, x11h = root_size()
    lw, lh = logical_screen_size()
    if x11w <= 0 or x11h <= 0:
        return x, y, w, h
    sx, sy = lw / x11w, lh / x11h
    return int(round(x * sx)), int(round(y * sy)), int(round(w * sx)), int(round(h * sy))


def scale_to_x11(x: int, y: int) -> tuple[int, int]:
    x11w, x11h = root_size()
    lw, lh = logical_screen_size()
    if lw <= 0 or lh <= 0:
        return x, y
    return int(round(x * x11w / lw)), int(round(y * x11h / lh))


def move_windows_for_pid(pid: int, x: int, y: int) -> int:
    wins = windows_for_pid(pid)
    for w in wins:
        move_window(w.wid, x, y)
    return len(wins)
