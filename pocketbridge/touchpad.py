"""Translate validated touchpad messages into Windows mouse events."""

import ctypes
import json
from ctypes import wintypes


class MouseInput(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("data", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("mouse", MouseInput)]


def command(raw: str):
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    return command_message(data)


def command_message(data: dict):
    action = data.get("type")
    if action in ("click", "right_click"):
        return action, 0, 0, None
    if action == "move" or action == "scroll":
        x, y = data.get("x"), data.get("y")
        limit = 512 if action == "move" else 480
        if type(x) is int and type(y) is int and abs(x) <= limit and abs(y) <= limit:
            sample = data.get("sample")
            return action, x, y, sample if action == "move" and type(sample) is int and 0 <= sample <= 2**31 - 1 else None
    return None


def windows_mouse(action: str, x: int, y: int) -> None:
    user = ctypes.windll.user32
    if action == "move":
        # Let Windows coalesce movement notifications when the target app is busy.
        event = Input(0, MouseInput(dx=x, dy=y, flags=0x0001))
        user.SendInput(1, ctypes.byref(event), ctypes.sizeof(Input))
    elif action in ("click", "right_click"):
        down, up = (0x0008, 0x0010) if action == "right_click" else (0x0002, 0x0004)
        events = (Input * 2)(Input(0, MouseInput(flags=down)), Input(0, MouseInput(flags=up)))
        user.SendInput(len(events), events, ctypes.sizeof(Input))
    elif action == "scroll":
        if y:
            user.mouse_event(0x0800, 0, 0, y, 0)
        if x:
            user.mouse_event(0x1000, 0, 0, x, 0)
