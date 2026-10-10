"""Requêtes réseau Windows sans processus externe.

route.exe, netsh.exe, powershell.exe et ping.exe laissent une boîte d'erreur
quand Windows les tue pendant l'extinction. Ces appels restent dans le processus.
"""

from __future__ import annotations

import ctypes
import socket
import threading
import uuid
from ctypes import wintypes
from typing import Optional

_NO_ERROR = 0
_IP_SUCCESS = 0
_COINIT_MULTITHREADED = 0
_RPC_E_CHANGED_MODE = -2147417850
_CLSCTX_ALL = 23
_NLM_ENUM_NETWORK_CONNECTED = 1
_IPV4_USEFUL = 0x10 | 0x20 | 0x40
_CLSID_NETWORK_LIST_MANAGER = "DCB00C01-570F-4A9B-8D69-199FDBA5723B"
_IID_INETWORK_LIST_MANAGER = "DCB00000-570F-4A9B-8D69-199FDBA5723B"

_tls = threading.local()
_iphlpapi = ctypes.windll.iphlpapi
_ole32 = ctypes.windll.ole32
_oleaut32 = ctypes.windll.oleaut32


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _MIB_IPFORWARDROW(ctypes.Structure):
    _fields_ = [
        ("dwForwardDest", wintypes.DWORD),
        ("dwForwardMask", wintypes.DWORD),
        ("dwForwardPolicy", wintypes.DWORD),
        ("dwForwardNextHop", wintypes.DWORD),
        ("dwForwardIfIndex", wintypes.DWORD),
        ("dwForwardType", wintypes.DWORD),
        ("dwForwardProto", wintypes.DWORD),
        ("dwForwardAge", wintypes.DWORD),
        ("dwForwardNextHopAS", wintypes.DWORD),
        ("dwForwardMetric1", wintypes.DWORD),
        ("dwForwardMetric2", wintypes.DWORD),
        ("dwForwardMetric3", wintypes.DWORD),
        ("dwForwardMetric4", wintypes.DWORD),
        ("dwForwardMetric5", wintypes.DWORD),
    ]


class _IP_OPTION_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("Ttl", ctypes.c_ubyte),
        ("Tos", ctypes.c_ubyte),
        ("Flags", ctypes.c_ubyte),
        ("OptionsSize", ctypes.c_ubyte),
        ("OptionsData", ctypes.c_void_p),
    ]


class _ICMP_ECHO_REPLY(ctypes.Structure):
    _fields_ = [
        ("Address", wintypes.DWORD),
        ("Status", wintypes.DWORD),
        ("RoundTripTime", wintypes.DWORD),
        ("DataSize", wintypes.WORD),
        ("Reserved", wintypes.WORD),
        ("Data", ctypes.c_void_p),
        ("Options", _IP_OPTION_INFORMATION),
    ]


def _bind() -> None:
    _iphlpapi.GetIpForwardTable.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
    ]
    _iphlpapi.GetIpForwardTable.restype = wintypes.DWORD
    _iphlpapi.IcmpCreateFile.argtypes = []
    _iphlpapi.IcmpCreateFile.restype = wintypes.HANDLE
    _iphlpapi.IcmpSendEcho.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.WORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    _iphlpapi.IcmpSendEcho.restype = wintypes.DWORD
    _iphlpapi.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
    _iphlpapi.IcmpCloseHandle.restype = wintypes.BOOL

    _ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    _ole32.CoInitializeEx.restype = ctypes.HRESULT
    _ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _ole32.CoCreateInstance.restype = ctypes.HRESULT
    _oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
    _oleaut32.SysFreeString.restype = None


_bind()


def _ipv4(value: int) -> str:
    return ".".join(str((value >> (8 * i)) & 0xFF) for i in range(4))


def _guid(text: str) -> _GUID:
    return _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


def _failed(hr: int) -> bool:
    return hr < 0


def _call(obj: int, index: int, restype, argtypes, args):
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return prototype(table[index])(obj, *args)


def _release(obj: int) -> None:
    if obj:
        _call(obj, 2, wintypes.ULONG, [], [])


def _ensure_com() -> bool:
    if getattr(_tls, "com_ready", False):
        return True
    hr = _ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
    if hr in (0, 1) or hr == _RPC_E_CHANGED_MODE:
        _tls.com_ready = True
        return True
    return False


def default_gateway() -> Optional[str]:
    """Passerelle IPv4 par défaut, celle de métrique la plus basse."""
    try:
        size = wintypes.DWORD(0)
        _iphlpapi.GetIpForwardTable(None, ctypes.byref(size), False)
        if size.value <= 0:
            return None
        buf = ctypes.create_string_buffer(size.value)
        status = _iphlpapi.GetIpForwardTable(buf, ctypes.byref(size), True)
        if status not in (_NO_ERROR,):
            return None
        count = ctypes.cast(buf, ctypes.POINTER(wintypes.DWORD)).contents.value
        row_size = ctypes.sizeof(_MIB_IPFORWARDROW)
        capacity = max(0, (size.value - ctypes.sizeof(wintypes.DWORD)) // row_size)
        count = min(count, capacity)
        base = ctypes.addressof(buf) + ctypes.sizeof(wintypes.DWORD)
        best_metric: int | None = None
        best_hop = 0
        for index in range(count):
            row = ctypes.cast(
                base + index * row_size, ctypes.POINTER(_MIB_IPFORWARDROW)
            ).contents
            if row.dwForwardDest != 0 or row.dwForwardMask != 0:
                continue
            if row.dwForwardNextHop == 0:
                continue
            if best_metric is None or row.dwForwardMetric1 < best_metric:
                best_metric = row.dwForwardMetric1
                best_hop = row.dwForwardNextHop
        if best_metric is None:
            return None
        return _ipv4(best_hop)
    except (OSError, ValueError):
        return None


def _network_name(network: int) -> Optional[str]:
    bstr = ctypes.c_void_p()
    hr = _call(
        network,
        7,
        ctypes.HRESULT,
        [ctypes.POINTER(ctypes.c_void_p)],
        [ctypes.byref(bstr)],
    )
    if _failed(hr) or not bstr.value:
        return None
    try:
        name = ctypes.wstring_at(bstr.value).strip()
    finally:
        _oleaut32.SysFreeString(bstr)
    return name or None


def _ipv4_connected(network: int) -> bool:
    connectivity = wintypes.DWORD()
    hr = _call(
        network,
        17,
        ctypes.HRESULT,
        [ctypes.POINTER(wintypes.DWORD)],
        [ctypes.byref(connectivity)],
    )
    if _failed(hr):
        return False
    return bool(connectivity.value & _IPV4_USEFUL)


def connection_profile_name() -> Optional[str]:
    """Nom du premier réseau Windows connecté en IPv4."""
    if not _ensure_com():
        return None
    manager = ctypes.c_void_p()
    listing = ctypes.c_void_p()
    try:
        hr = _ole32.CoCreateInstance(
            ctypes.byref(_guid(_CLSID_NETWORK_LIST_MANAGER)),
            None,
            _CLSCTX_ALL,
            ctypes.byref(_guid(_IID_INETWORK_LIST_MANAGER)),
            ctypes.byref(manager),
        )
        if _failed(hr) or not manager.value:
            return None
        hr = _call(
            manager.value,
            7,
            ctypes.HRESULT,
            [wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)],
            [_NLM_ENUM_NETWORK_CONNECTED, ctypes.byref(listing)],
        )
        if _failed(hr) or not listing.value:
            return None
        while True:
            network = ctypes.c_void_p()
            fetched = wintypes.ULONG()
            hr = _call(
                listing.value,
                8,
                ctypes.HRESULT,
                [
                    wintypes.ULONG,
                    ctypes.POINTER(ctypes.c_void_p),
                    ctypes.POINTER(wintypes.ULONG),
                ],
                [1, ctypes.byref(network), ctypes.byref(fetched)],
            )
            if _failed(hr) or hr == 1 or not network.value:
                return None
            try:
                if _ipv4_connected(network.value):
                    return _network_name(network.value)
            finally:
                _release(network.value)
    except (OSError, ValueError):
        return None
    finally:
        _release(listing.value or 0)
        _release(manager.value or 0)


def _ipv4_dword(host: str) -> Optional[int]:
    try:
        infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_DGRAM)
    except OSError:
        return None
    if not infos:
        return None
    address = infos[0][4][0]
    return int.from_bytes(socket.inet_aton(address), "little")


def ping_ipv4(host: str, timeout_ms: int = 800) -> bool:
    """Un écho ICMP. Faux si l'hôte ne répond pas."""
    address = _ipv4_dword(host.strip()) if host else None
    if address is None:
        return False
    handle = _iphlpapi.IcmpCreateFile()
    invalid = ctypes.c_void_p(-1).value
    if not handle or handle == invalid:
        return False
    payload = b"starlink-widget-ping"
    reply = ctypes.create_string_buffer(
        ctypes.sizeof(_ICMP_ECHO_REPLY) + len(payload) + 16
    )
    try:
        sent = _iphlpapi.IcmpSendEcho(
            handle,
            address,
            payload,
            len(payload),
            None,
            reply,
            len(reply),
            max(1, int(timeout_ms)),
        )
        if sent == 0:
            return False
        parsed = ctypes.cast(reply, ctypes.POINTER(_ICMP_ECHO_REPLY)).contents
        return parsed.Status == _IP_SUCCESS
    except (OSError, ValueError):
        return False
    finally:
        _iphlpapi.IcmpCloseHandle(handle)
