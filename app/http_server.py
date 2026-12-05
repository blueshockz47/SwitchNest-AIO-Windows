#!/usr/bin/env python3
"""SwitchNest Windows Pico-free Nintendo connectivity-check HTTP server.

Adapted behavior from favas0/CivSwitch-Pico2W-SerialBridge
pico2w-bridge/pico2w-bridge.ino. Third-party provenance is documented in
README.md; connectivity-check behavior upstream credits 90DNS (GPL-2.0-or-later).
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import argparse
import errno
import socket
import time

LEGACY_HOST = "conntest.nintendowifi.net"
MODERN_HOSTS = frozenset({
    "ctest.cdn.nintendo.net",
    "ctest.p01.ctest.srv.nintendo.net",
    "ctest-dl-lp1.cdn.nintendo.net",
    "ctest-ul-lp1.cdn.nintendo.net",
    "api.p01.lp1.ctest.srv.nintendo.net",
    "api-ipv6.p01.lp1.ctest.srv.nintendo.net",
})
LEGACY_BODY = (b"<html><head><title>HTML Page</title></head>"
               b"<body>This is test.html page</body></html>")


def response_for_host(host):
    host = host.strip().lower().split(":", 1)[0].rstrip(".")
    if host == LEGACY_HOST:
        return 200, "text/html", LEGACY_BODY
    if host in MODERN_HOSTS:
        return 200, "text/plain", b"ok"
    return 404, "text/plain", b""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.respond()

    def do_HEAD(self):
        self.respond(head_only=True)

    def respond(self, head_only=False):
        host = self.headers.get("Host", "").split(":", 1)[0]
        status, content_type, body = response_for_host(host)
        self.send_response(status)
        if status == 200:
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Organization", "Nintendo")
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head_only:
            self.wfile.write(body)
        print(f"{self.client_address[0]} {self.command} {host or '(missing host)'}{self.path} -> {status}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bind", default="192.168.137.1", help="Hotspot IP")
    parser.add_argument("--port", default=80, type=int)
    args = parser.parse_args()
    # Windows assigns the Mobile Hotspot address asynchronously.  Do not
    # crash a service subprocess if the adapter is still coming up.
    deadline = time.monotonic() + 90
    while True:
        try:
            server = ThreadingHTTPServer((args.bind, args.port), Handler)
            break
        except OSError as exc:
            if getattr(exc, 'winerror', None) != 10049 and exc.errno not in (errno.EADDRNOTAVAIL,):
                print(f'HTTP bind failed on {args.bind}:{args.port}: {exc}', flush=True)
                return 1
            if time.monotonic() >= deadline:
                print(f'HTTP startup cancelled: {args.bind} is not assigned to a local '
                      'interface after 90 seconds. Enable Mobile Hotspot and retry.', flush=True)
                return 1
            print(f'HTTP waiting for hotspot address {args.bind}: {exc}', flush=True)
            time.sleep(1)
    with server:
        server.daemon_threads = True
        server.timeout = 0.5
        print(f"SwitchNest HTTP connectivity-check service on {args.bind}:{args.port}", flush=True)
        try:
            server.serve_forever(poll_interval=0.25)
        except KeyboardInterrupt:
            print("Stopping HTTP server", flush=True)


if __name__ == "__main__":
    main()
