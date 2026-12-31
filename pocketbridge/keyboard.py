"""Validated keyboard and media actions for a paired Windows session."""

import ctypes
import json
from ctypes import wintypes
from unicodedata import category

from .touchpad import MouseInput

KEYUP = 0x0002
UNICODE = 0x0004
EXTENDED = 0x0001

KEYS = {
    "enter": (0x0D, False), "escape": (0x1B, False), "tab": (0x09, False),
    "backspace": (0x08, False), "delete": (0x2E, True),
    "up": (0x26, True), "down": (0x28, True), "left": (0x25, True), "right": (0x27, True),
    "home": (0x24, True), "end": (0x23, True),
    "page_up": (0x21, True), "page_down": (0x22, True),
}
MEDIA = {
    "play_pause": 0xB3, "previous": 0xB1, "next": 0xB0,
    "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF,
}


class KeyboardInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class HardwareInput(ctypes.Structure):
    _fields_ = [("message", wintypes.DWORD), ("parameter_low", wintypes.WORD),
                ("parameter_high", wintypes.WORD)]


class InputUnion(ctypes.Union):
    # SendInput requires the size of the complete Win32 INPUT union.
    _fields_ = [("mouse", MouseInput), ("keyboard", KeyboardInput), ("hardware", HardwareInput)]


class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("value", InputUnion)]


def _stroke(vk: int, scan: int, flags: int) -> tuple[Input, Input]:
    return (Input(1, InputUnion(keyboard=KeyboardInput(vk, scan, flags))),
            Input(1, InputUnion(keyboard=KeyboardInput(vk, scan, flags | KEYUP))))


def parse(raw: str):
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(message, dict):
        return None
    return parse_message(message)


def parse_message(message: dict):
    kind, value = message.get("type"), message.get("value")
    if kind == "text" and isinstance(value, str) and 0 < len(value) <= 1000:
        if all(character in "\r\n\t" or category(character) not in ("Cc", "Cs") for character in value):
            return kind, value.replace("\r\n", "\n")
    if kind == "key" and isinstance(value, str) and value in KEYS:
        return kind, value
    if kind == "media" and isinstance(value, str) and value in MEDIA:
        return kind, value
    return None


def send_windows(kind: str, value: str) -> None:
    """Send a bounded action to the focused desktop application."""
    if kind == "text":
        strokes = []
        for character in value:
            if character in "\n\r":
                strokes.extend(_stroke(KEYS["enter"][0], 0, 0))
            elif character == "\t":
                strokes.extend(_stroke(KEYS["tab"][0], 0, 0))
            else:
                # SendInput accepts UTF-16 code units, including surrogate pairs.
                data = character.encode("utf-16-le")
                for offset in range(0, len(data), 2):
                    strokes.extend(_stroke(0, int.from_bytes(data[offset:offset + 2], "little"), UNICODE))
    else:
        vk, extended = KEYS[value] if kind == "key" else (MEDIA[value], True)
        strokes = list(_stroke(vk, 0, EXTENDED if extended else 0))
    events = (Input * len(strokes))(*strokes)
    if ctypes.windll.user32.SendInput(len(events), events, ctypes.sizeof(Input)) != len(events):
        raise OSError("Windows did not accept all input events.")
