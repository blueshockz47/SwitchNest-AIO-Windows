"""Offline wildcard DNS responder on the Windows hotspot IP, UDP 5353."""
import argparse
import socketserver
import errno
import time
from dnslib import DNSRecord, RR, A, QTYPE, RCODE

class Server(socketserver.ThreadingUDPServer):
    allow_reuse_address = True
    daemon_threads = True

class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        data, sock = self.request
        try:
            query = DNSRecord.parse(data)
            answer = query.reply()
            answer.header.ra = 0
            for q in query.questions:
                if q.qtype == QTYPE.A:
                    answer.add_answer(RR(q.qname, QTYPE.A, rdata=A(self.server.gateway), ttl=30))
                elif q.qtype == QTYPE.AAAA:
                    pass  # NOERROR/NODATA; no IPv6 path on this hotspot
                else:
                    answer.header.rcode = RCODE.NOERROR
            sock.sendto(answer.pack(), self.client_address)
            print(f"DNS {self.client_address[0]} {query.q.qname} -> {self.server.gateway}", flush=True)
        except Exception as exc:
            print(f"DNS error: {exc}", flush=True)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--gateway", default="192.168.137.1")
    p.add_argument("--port", type=int, default=5353)
    a = p.parse_args()
    # Windows can briefly remove the ICS address while Mobile Hotspot starts.
    # Retry only the address-not-available condition; never bind to 0.0.0.0.
    deadline = time.monotonic() + 90
    while True:
        try:
            server = Server((a.gateway, a.port), Handler)
            break
        except OSError as exc:
            if getattr(exc, 'winerror', None) != 10049 and exc.errno != errno.EADDRNOTAVAIL:
                print(f"DNS bind failed on {a.gateway}:{a.port}: {exc}", flush=True)
                return 1
            if time.monotonic() >= deadline:
                print(f"DNS startup timed out: gateway {a.gateway} was not available for 90 seconds", flush=True)
                return 1
            print(f"DNS waiting for hotspot address {a.gateway}: {exc}", flush=True)
            time.sleep(1)
    with server:
        server.gateway = a.gateway
        server.timeout = 0.5
        print(f"SwitchNest wildcard DNS {a.gateway}:{a.port}", flush=True)
        try:
            server.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            pass
    return 0

if __name__ == "__main__":
    main()
