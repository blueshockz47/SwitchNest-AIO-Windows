"""Best-effort two-layer WinDivert guard for Windows Mobile Hotspot.

NETWORK_FORWARD catches routed packets before/after NAT where exposed by Windows;
NETWORK catches hotspot ingress. Neither layer alone is a verified security
boundary against all Windows ICS implementations. Keep Switch 2 disconnected
until independent phone testing confirms no Internet connectivity.
"""
import argparse
import ctypes
import os
import ipaddress
import threading
import time


def build_filters(interface_index, gateway):
    """Block external traffic, not DHCP broadcasts or local subnet traffic.

    v1.1.4.7 erroneously dropped *every* IPv4 destination except the gateway,
    including 255.255.255.255 DHCP broadcasts and peer-to-peer hotspot packets.
    Preserve those while dropping public unicast destinations. The forward
    filter also avoids dropping broadcasts and multicast traffic.
    """
    idx = int(interface_index)
    ip = ipaddress.IPv4Address(gateway)
    if idx < 1 or not ip.is_private:
        raise ValueError('Invalid hotspot interface or gateway')
    net = ipaddress.IPv4Network(f'{gateway}/24', strict=False)
    lo, hi = net.network_address, net.broadcast_address
    # WinDivert supports address range comparisons. 224/4 multicast and
    # 255.255.255.255 limited broadcast must remain local. DHCP uses broadcast
    # before a client has an IP address.
    external = (f'ip and ip.DstAddr < 224.0.0.0 and '
                f'(ip.DstAddr < {lo} or ip.DstAddr > {hi})')
    ingress = (f'inbound and ifIdx == {idx} and '
               f'(ipv6 or ({external}))')
    forwarded = (f'ip and ip.SrcAddr >= {lo} and ip.SrcAddr <= {hi} '
                 f'and ip.DstAddr < 224.0.0.0 '
                 f'and (ip.DstAddr < {lo} or ip.DstAddr > {hi})')
    return ingress, forwarded


def drain(handle, name, failed):
    try:
        while not failed.is_set():
            handle.recv()  # Deliberately drop captured packets.
    except Exception as exc:
        print(f'[guard] CRITICAL: {name} capture stopped: {exc}', flush=True)
        failed.set()


def require_admin():
    """Reject an unelevated guard before attempting to open WinDivert handles."""
    if os.name == 'nt' and not ctypes.windll.shell32.IsUserAnAdmin():
        raise PermissionError('Offline Guard requires an elevated service helper. Approve the UAC prompt when starting services.')


def open_guard(filter_expression, layer, label):
    """Provide actionable diagnostics while retaining the fail-closed startup behavior."""
    import pydivert
    try:
        return pydivert.WinDivert(filter_expression, layer=layer)
    except OSError as exc:
        raise RuntimeError(f'{label} WinDivert initialization failed: {exc}') from exc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--interface-index', type=int, required=True)
    parser.add_argument('--gateway', required=True)
    args = parser.parse_args()
    require_admin()
    import pydivert
    ingress, forwarded = build_filters(args.interface_index, args.gateway)
    print(f'[guard] Installing WinDivert filter: {ingress}', flush=True)
    print(f'[guard] Forward filter: {forwarded}', flush=True)
    failed = threading.Event()
    # Open BOTH filters before declaring READY. WinDivert's forward layer may
    # be unsupported or unavailable; fail closed at startup if so.
    try:
        network_handle = open_guard(ingress, pydivert.Layer.NETWORK, 'NETWORK')
        forward_handle = open_guard(forwarded, pydivert.Layer.NETWORK_FORWARD, 'NETWORK_FORWARD')
        with network_handle as network:
            with forward_handle as forward:
                workers = [threading.Thread(target=drain, args=(network, 'NETWORK', failed), daemon=True),
                           threading.Thread(target=drain, args=(forward, 'NETWORK_FORWARD', failed), daemon=True)]
                for worker in workers: worker.start()
                print('[guard] READY: NETWORK and NETWORK_FORWARD filters opened; phone verification REQUIRED', flush=True)
                while not failed.wait(0.25):
                    if not all(worker.is_alive() for worker in workers):
                        raise RuntimeError('Guard capture thread exited')
                raise RuntimeError('Guard capture failed; stopping guard')

    except OSError as exc:
        print(f'[guard] CRITICAL: WinDivert driver could not open ({exc}). Check elevation, driver availability and driver compatibility.', flush=True)
        raise RuntimeError('Offline Guard unavailable; refusing to report READY') from exc

if __name__ == '__main__':
    main()
