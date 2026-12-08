"""Entrada local del complemento oficial ActivityWatch Web Watcher para Chrome."""
import argparse
import json
import math
import os
import re
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from . import monitoring
from .desktop import NoRedirect

ORIGIN = "chrome-extension://nglaklhklhcoonedhgnpgddginnjdadi"
BUCKET = re.compile(r"/api/0/buckets/aw-watcher-web-[a-zA-Z0-9_.-]{1,180}(/heartbeat)?")
INFO = "/api/0/info"
MAX_SIZE = 128 * 1024


def redact(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
        raise ValueError("Se esperaba un evento con datos.")
    data = payload["data"]
    if data.get("incognito") or data.get("private"):
        return None
    raw = data.get("url")
    url = urlsplit(raw) if isinstance(raw, str) else None
    if not url or url.scheme not in {"http", "https"} or not url.hostname:
        return None
    host = monitoring.hostname(url.hostname.encode("idna").decode("ascii"))
    if ":" in host:
        host = "[" + host + "]"
    timestamp = payload.get("timestamp")
    duration = payload.get("duration", 0)
    if (not isinstance(timestamp, str) or datetime.fromisoformat(timestamp).tzinfo is None
            or type(duration) not in {int, float} or not 0 <= duration <= 120):
        raise ValueError("Marca temporal o duración inválida.")
    return {"timestamp": timestamp, "duration": duration, "data": {"url": f"{url.scheme}://{host}"}}


class Receiver(ThreadingHTTPServer):
    def __init__(self, address, upstream_port, token):
        self.upstream = f"http://127.0.0.1:{upstream_port}"
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        super().__init__(address, Handler)

    def verify_request(self, request, client_address):
        request.settimeout(6)
        return True


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if self.headers.get("Origin") == ORIGIN:
            self.send_header("Access-Control-Allow-Origin", ORIGIN)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Vary", "Origin")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def handle_request(self, method):
        port = self.server.server_port
        if self.headers.get("Host") not in {f"localhost:{port}", f"127.0.0.1:{port}"}:
            self.reply(400)
            return
        # Chrome may omit Origin on a GET made with extension host permissions.
        origin = self.headers.get("Origin")
        if origin != ORIGIN and not (origin is None and method == "GET" and self.path == INFO):
            self.reply(403)
            return
        path = urlsplit(self.path)
        match = BUCKET.fullmatch(path.path)
        if path.netloc or path.scheme or (not match and path.path != INFO):
            self.reply(404)
            return
        if method == "OPTIONS":
            self.reply(204)
            return
        is_heartbeat = bool(match and match[1])
        if (method == "POST" and path.path == INFO) or (method == "GET" and is_heartbeat):
            self.reply(405)
            return
        body = None
        forward = path.path
        try:
            if method == "POST":
                size = int(self.headers.get("Content-Length", "0"))
                if not 1 <= size <= MAX_SIZE:
                    self.reply(413)
                    return
                if is_heartbeat:
                    pulse = float(parse_qs(path.query).get("pulsetime", [""])[0])
                    if not math.isfinite(pulse) or not 0 < pulse <= 120:
                        raise ValueError
                    payload = redact(json.loads(self.rfile.read(size)))
                    if payload is None:
                        self.reply(200, b"null")
                        return
                    forward += f"?pulsetime={pulse}"
                else:
                    # Ignore metadata supplied by the browser.
                    self.rfile.read(size)
                    payload = {"client": "aw-watcher-web", "type": "web.tab.current", "hostname": "localhost"}
                body = json.dumps(payload).encode()
            request = Request(self.server.upstream + forward, data=body, headers=self.server.headers, method=method)
            with self.server.opener.open(request, timeout=5) as response:
                self.reply(response.status, response.read(MAX_SIZE))
        except HTTPError as error:
            with error:
                self.reply(error.code)
        except (ValueError, RecursionError):
            self.reply(400)
        except OSError:
            self.reply(502)

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def do_OPTIONS(self):
        self.handle_request("OPTIONS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=5600)
    parser.add_argument("--activitywatch-port", type=int, default=5612)
    args = parser.parse_args()
    token = os.environ.get("VIRTUS_ACTIVITYWATCH_KEY")
    if not token or args.port == args.activitywatch_port:
        parser.error("Configurá la clave de ActivityWatch y dos puertos distintos.")
    with Receiver(("127.0.0.1", args.port), args.activitywatch_port, token) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
