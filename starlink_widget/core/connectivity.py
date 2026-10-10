"""Internet connectivity check via ICMP ping."""

from __future__ import annotations

from typing import Optional

from starlink_widget.core.win_net import ping_ipv4


def ping_host(host: str, timeout_ms: int = 800) -> bool:
    return ping_ipv4(host, timeout_ms)


def check_internet(target: Optional[str] = None, config_target: str = "1.1.1.1") -> bool:
    return ping_host(target or config_target)
