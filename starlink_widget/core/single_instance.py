"""Une seule instance du widget par session Windows (mutex nommé)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

_MUTEX_NAME = "Local\\StarlinkWidget.SingleInstance"
_ERROR_ALREADY_EXISTS = 183

# Gardé ouvert jusqu'à la fin du processus : Windows libère le mutex à la sortie.
_handle: int | None = None


def acquire() -> bool:
    """False si un autre widget tourne déjà."""
    global _handle
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    handle = kernel32.CreateMutexW(None, False, _MUTEX_NAME)
    if not handle:
        return True  # verrou indisponible : mieux vaut lancer le widget
    if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    _handle = handle
    return True
