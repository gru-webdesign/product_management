"""Windows: prozor preko cele površine monitora, a naslovna traka ostaje.

`ITaskbarList2.MarkFullscreenWindow` kaže Windows traci zadataka da se skloni ispod prozora
(kao kod igara i videa preko celog ekrana). Na drugim sistemima ne radi ništa.
"""

from __future__ import annotations

import ctypes
import sys
import uuid


def _guid(text: str):
    class GUID(ctypes.Structure):
        _fields_ = [("data", ctypes.c_ubyte * 16)]

    g = GUID()
    ctypes.memmove(g.data, uuid.UUID(text).bytes_le, 16)
    return g


def mark_fullscreen(hwnd: int, on: bool) -> bool:
    """Traka zadataka ide ispod prozora `hwnd` (on=True) ili se vraća. Vraća True ako je uspelo."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        ole = ctypes.oledll.ole32
        ole.CoInitialize(None)
        clsid = _guid("56FDF344-FD6D-11D0-958A-006097C9A090")  # TaskbarList
        iid = _guid("602D4995-B13A-429B-A66E-1935E44F4317")  # ITaskbarList2
        ptr = ctypes.c_void_p()
        ole.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid), ctypes.byref(ptr))
        vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        proto = ctypes.WINFUNCTYPE
        hr_init = proto(ctypes.c_long, ctypes.c_void_p)(vtbl[3])
        mark = proto(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int)(vtbl[8])
        release = proto(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
        hr_init(ptr)
        mark(ptr, ctypes.c_void_p(int(hwnd)), 1 if on else 0)
        release(ptr)
        return True
    except (OSError, AttributeError, ValueError):
        return False
