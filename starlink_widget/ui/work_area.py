"""Zone utile d'un écran : barre des tâches Windows, barre de menus et Dock WacOS."""

from __future__ import annotations

import ctypes
import math
from ctypes import wintypes

from PyQt6.QtCore import QRect
from PyQt6.QtGui import QScreen

_MONITOR_DEFAULTTONULL = 0


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


_user32 = ctypes.WinDLL("user32")
_user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
_user32.MonitorFromPoint.restype = wintypes.HMONITOR
_user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]


def available_geometry(screen: QScreen) -> QRect:
    """Comme screen.availableGeometry(), mais relu à chaque appel.

    WacOS change la zone de travail sans diffuser l'avertissement Windows :
    Qt garde alors l'ancienne valeur.
    """
    full = screen.geometry()
    # Qt garde l'origine de chaque écran en pixels physiques.
    point = wintypes.POINT(full.x() + 1, full.y() + 1)
    monitor = _user32.MonitorFromPoint(point, _MONITOR_DEFAULTTONULL)
    info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
    if not monitor or not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        return screen.availableGeometry()
    mon, work = info.rcMonitor, info.rcWork
    ratio = screen.devicePixelRatio()
    left, top, right, bottom = (
        math.ceil(inset / ratio)
        for inset in (
            work.left - mon.left,
            work.top - mon.top,
            mon.right - work.right,
            mon.bottom - work.bottom,
        )
    )
    return full.adjusted(left, top, -right, -bottom)
