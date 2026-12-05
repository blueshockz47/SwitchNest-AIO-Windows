"""Read-only SwitchNest Windows hotspot health snapshot (v1.1.5.0).

No firewall, ICS, Wi-Fi, DNS, or process mutations. A healthy snapshot is
not proof of offline isolation.
"""
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket


@dataclass(frozen=True)
class HealthSnapshot:
    timestamp_utc: str
    gateway: str
    gateway_bindable: bool
    local_http_reachable: bool
    guard_status: str
    isolation_verified: bool = False


def gateway_present(gateway: str) -> bool:
    """Check whether the local gateway IP is assigned; no network changes."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((gateway, 0))
        return True
    except (OSError, ValueError):
        return False


def local_http_reachable(gateway: str, port: int = 80, timeout: float = 0.5) -> bool:
    """Probe only the local hotspot gateway, never the public internet."""
    try:
        with socket.create_connection((gateway, port), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def snapshot(gateway: str = "192.168.137.1") -> HealthSnapshot:
    assigned = gateway_present(gateway)
    return HealthSnapshot(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        gateway=gateway,
        gateway_bindable=assigned,
        local_http_reachable=assigned and local_http_reachable(gateway),
        guard_status="not_independently_verified",
        isolation_verified=False,
    )


def main() -> None:
    print(json.dumps(asdict(snapshot()), indent=2))


if __name__ == "__main__":
    main()
