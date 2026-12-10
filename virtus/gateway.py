"""Recepción independiente de registros del teléfono."""
import argparse
import json
import re
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import ip_address

from . import monitoring, store

PATH = "/v1/monitoring/batches"
DESKTOP_PATH = "/v1/monitoring/desktop-batches"
TOKEN = re.compile(r"Bearer ([A-Za-z0-9_-]{43})\Z")
MAX_BODY = 512 * 1024


class Gateway(ThreadingHTTPServer):
    def verify_request(self, request, client_address):
        request.settimeout(10)
        return True


class Handler(BaseHTTPRequestHandler):
    server_version = "VirtusCollector"

    def reply(self, status, result):
        body = json.dumps(result, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path not in {PATH, DESKTOP_PATH}:
            self.reply(404, {"error": "Ruta desconocida."})
            return
        auth = TOKEN.fullmatch(self.headers.get("Authorization", ""))
        if not auth:
            self.reply(401, {"error": "Se requiere un token."})
            return
        if self.headers.get_content_type() != "application/json":
            self.reply(415, {"error": "Se requiere JSON."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 1 <= size <= MAX_BODY:
            self.reply(413, {"error": "Tamaño de lote inválido."})
            return
        try:
            payload = json.loads(self.rfile.read(size))
            feeds = monitoring.DESKTOP_FEEDS if self.path == DESKTOP_PATH else monitoring.PHONE_FEEDS
            result = monitoring.ingest(auth[1], payload, feeds=feeds)
        except PermissionError:
            self.reply(401, {"error": "Token inválido o revocado."})
        except (ValueError, RecursionError) as error:
            self.reply(400, {"error": str(error)})
        else:
            self.reply(200, result)


def main():
    parser = argparse.ArgumentParser(description="Administrar conexiones de Virtus.")
    commands = parser.add_subparsers(dest="command", required=True)
    pair = commands.add_parser("pair")
    pair.add_argument("name")
    revoke = commands.add_parser("revoke")
    revoke.add_argument("device")
    commands.add_parser("devices")
    serve = commands.add_parser("serve")
    serve.add_argument("--bind", default="127.0.0.1", type=ip_address)
    serve.add_argument("--port", default=8767, type=int)
    serve.add_argument("--cert")
    serve.add_argument("--key")
    args = parser.parse_args()
    store.initialize()
    if args.command == "pair":
        device, token = monitoring.pair(args.name)
        print(f"Dispositivo: {device}\nToken: {token}")
    elif args.command == "revoke":
        if not monitoring.revoke(args.device):
            parser.exit(1, "Dispositivo sin token activo.\n")
    elif args.command == "devices":
        for device in monitoring.devices():
            print(device["id"], device["name"], "(token activo)" if device["active"] else "")
    else:
        if args.bind.version != 4:
            parser.error("Usá una dirección IPv4.")
        if bool(args.cert) != bool(args.key) or (not args.bind.is_loopback and not args.cert):
            parser.error("Usá --cert y --key juntos. Son obligatorios fuera de localhost.")
        with Gateway((str(args.bind), args.port), Handler) as http:
            scheme = "http"
            if args.cert:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                context.load_cert_chain(args.cert, args.key)
                http.socket = context.wrap_socket(http.socket, server_side=True, do_handshake_on_connect=False)
                scheme = "https"
            print(f"Recepción en {scheme}://{args.bind}:{http.server_port}{PATH}", flush=True)
            try:
                http.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
