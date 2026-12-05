"""Windows Mobile Hotspot controller using the Windows Runtime tethering API.

This module never touches SharedAccess/ICS, firewall rules, or adapter settings.
Calls may be made on a worker thread; each operation owns its asyncio loop.
"""
import asyncio
import ipaddress
import subprocess
import time

CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

class HotspotError(RuntimeError):
    pass


def _manager():
    try:
        from winrt.windows.networking.connectivity import NetworkInformation
        from winrt.windows.networking.networkoperators import NetworkOperatorTetheringManager
    except (ImportError, OSError) as exc:
        raise HotspotError(f'Windows Runtime bindings unavailable ({type(exc).__name__}: {exc}). Rebuild with Python 3.13 and the pywinrt dependencies, or enable Mobile Hotspot manually.') from exc
    try:
        profile = NetworkInformation.get_internet_connection_profile()
    except Exception as exc:
        raise HotspotError(f'Unable to query Windows internet connection profile: {exc}') from exc
    if profile is None:
        raise HotspotError('Windows did not provide an internet connection profile for Mobile Hotspot. Enable it manually in Settings.')
    try:
        manager = NetworkOperatorTetheringManager.create_from_connection_profile(profile)
        if manager is None:
            raise HotspotError('Windows did not return a tethering controller for this connection.')
        return manager
    except Exception as exc:
        raise HotspotError(f'Cannot create Mobile Hotspot controller: {exc}') from exc


def _is_on(manager):
    # WinRT enum names differ slightly between Python projection versions.
    state = manager.tethering_operational_state
    return str(getattr(state, 'name', state)).lower().split('.')[-1] == 'on'


def state():
    return _is_on(_manager())


async def _change(enable):
    manager = _manager()
    if _is_on(manager) == enable:
        return False  # No state change; do not claim ownership.
    try:
        result = await asyncio.wait_for(
            manager.start_tethering_async() if enable else manager.stop_tethering_async(),
            timeout=25)
    except asyncio.TimeoutError as exc:
        # Windows may activate tethering without completing the WinRT async result.
        # Confirm the *operational state*, not just the presence of its gateway.
        try:
            if _is_on(manager) == enable:
                return True
        except Exception:
            pass
        raise HotspotError('Windows Mobile Hotspot API timed out; operational state could not be confirmed.') from exc
    except Exception as exc:
        raise HotspotError(f'Windows rejected Mobile Hotspot {"start" if enable else "stop"}: {exc}') from exc
    status = str(getattr(result.status, 'name', result.status)).lower().split('.')[-1]
    if status != 'success':
        raise HotspotError(f'Windows Mobile Hotspot returned {result.status}: {getattr(result, "additional_error_message", "")}')
    # The WinRT result may precede the virtual adapter becoming ready.
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if _is_on(manager) == enable:
            return True
        await asyncio.sleep(0.5)
    raise HotspotError(f'Windows returned success but tethering state is {manager.tethering_operational_state}')


def start():
    return asyncio.run(_change(True))


def stop():
    return asyncio.run(_change(False))


def wait_gateway(gateway, timeout=35):
    gateway = str(ipaddress.IPv4Address(gateway))
    deadline = time.monotonic() + timeout
    consecutive = 0
    while time.monotonic() < deadline:
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                                 'Get-NetIPAddress -AddressFamily IPv4 | Select-Object -ExpandProperty IPAddress'],
                                capture_output=True, text=True, timeout=7, creationflags=CREATE_NO_WINDOW)
        if result.returncode == 0 and gateway in [line.strip() for line in result.stdout.splitlines()]:
            consecutive += 1
            if consecutive >= 3:
                return True
        else:
            consecutive = 0
        time.sleep(1)
    return False

def validate_access_point(ssid, password):
    """Validate Windows Mobile Hotspot WPA2 credentials before touching the API."""
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode('utf-8')) <= 32:
        raise ValueError('Wi-Fi name must contain 1–32 UTF-8 bytes.')
    if not isinstance(password, str) or not 8 <= len(password) <= 63 or not password.isascii():
        raise ValueError('Wi-Fi password must contain 8–63 ASCII characters.')
    if any(ord(c) < 32 or ord(c) == 127 for c in ssid + password):
        raise ValueError('Wi-Fi name and password cannot contain control characters.')
    return ssid, password


def access_point_info():
    """Read SSID only; never expose or persist the existing hotspot password."""
    config = _manager().get_current_access_point_configuration()
    return str(config.ssid)


async def _configure_access_point(ssid, password):
    ssid, password = validate_access_point(ssid, password)
    manager = _manager()
    if _is_on(manager):
        raise HotspotError('Stop Windows Mobile Hotspot before changing Wi-Fi credentials.')
    try:
        config = manager.get_current_access_point_configuration()
        config.ssid = ssid
        config.passphrase = password
        await asyncio.wait_for(manager.configure_access_point_async(config), timeout=30)
        actual = manager.get_current_access_point_configuration()
        if actual.ssid != ssid:
            raise HotspotError('Windows did not confirm the new Wi-Fi name.')
    except HotspotError:
        raise
    except Exception as exc:
        raise HotspotError(f'Windows could not update Mobile Hotspot Wi-Fi settings: {exc}') from exc


def configure_access_point(ssid, password):
    """Windows WinRT API; never modify ICS, firewall or adapter settings."""
    return asyncio.run(_configure_access_point(ssid, password))
