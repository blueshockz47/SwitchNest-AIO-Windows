"""Intercept all hotspot UDP/53 requests and answer using local wildcard DNS.

Does not depend on a single Nintendo hostname. Malformed or failed DNS
requests are dropped, never forwarded to Windows ICS.
"""
import argparse
import ipaddress
import signal
import struct
import pydivert
from dnslib import DNSRecord

running = True

def stop(_signum, _frame):
    global running
    running = False

def ip_bytes(address):
    return ipaddress.IPv4Address(address).packed

def make_reply(original, dns_data):
    # Reply as the original requested DNS endpoint (gateway or external IP).
    src, dst = ip_bytes(original.dst_addr), ip_bytes(original.src_addr)
    udp_length = 8 + len(dns_data)
    udp = struct.pack('!HHHH', 53, original.src_port, udp_length, 0)
    ip = struct.pack('!BBHHHBBH4s4s', 0x45, 0, 20 + udp_length, 0, 0,
                     64, 17, 0, src, dst)
    return pydivert.Packet(raw=ip + udp + dns_data,
                           interface=original.interface,
                           direction=pydivert.Direction.OUTBOUND)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--switch-ip', required=True)  # kept for CLI compatibility
    parser.add_argument('--gateway', default='192.168.137.1')
    parser.add_argument('--dns-port', type=int, default=5353)
    parser.add_argument('--interface-index', type=int, required=True)
    args = parser.parse_args()
    signal.signal(signal.SIGINT, stop)
    filt = f'inbound and ifIdx == {args.interface_index} and ip and udp and udp.DstPort == 53'
    print(f'[bridge] Capturing ALL hotspot DNS on interface {args.interface_index}', flush=True)
    with pydivert.WinDivert(filt) as handle:
        print('[bridge] READY: wildcard DNS interception enabled', flush=True)
        while running:
            try:
                packet = handle.recv()
            except KeyboardInterrupt:
                break
            try:
                query = DNSRecord.parse(bytes(packet.payload))
                answer = DNSRecord.parse(query.send(args.gateway, port=args.dns_port, timeout=2))
                handle.send(make_reply(packet, answer.pack()), recalculate_checksum=True)
                print(f'[bridge] {packet.src_addr} {query.q.qname} -> local', flush=True)
            except Exception as exc:
                # Fail closed for this DNS packet. Do NOT re-inject original.
                print(f'[bridge] Dropped DNS request after error: {exc}', flush=True)

if __name__ == '__main__':
    main()
