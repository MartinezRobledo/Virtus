"""Verifica ActivityWatch, la recepción de Android y su resumen en Virtus."""
import json
import ssl
import subprocess
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from virtus import browser, desktop, gateway, monitoring, routes, store, web


@contextmanager
def listening(server, handler, tls=None):
    with server(("127.0.0.1", 0), handler) as http:
        if tls:
            http.socket = tls.wrap_socket(http.socket, server_side=True, do_handshake_on_connect=False)
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            yield f'{"https" if tls else "http"}://127.0.0.1:{http.server_port}'
        finally:
            http.shutdown()
            thread.join()


class FakeActivityWatch(BaseHTTPRequestHandler):
    start = 0
    duration = 60
    unavailable = False
    sources = {
        "window": {"type": "currentwindow"},
        "idle": {"type": "afkstatus"},
        "navigation": {"type": "web.tab.current"},
    }

    def do_GET(self):
        url = urlsplit(self.path)
        if self.unavailable:
            self.send_error(503)
            return
        if url.path == "/api/0/buckets/":
            output = self.sources
        elif url.path.startswith("/api/0/buckets/") and url.path.endswith("/events"):
            bucket = url.path.split("/")[4]
            data = {
                "window": {"app": "Editor", "title": "Secreto"},
                "idle": {"status": "afk"},
                "navigation": {"url": "https://example.com/private?q=Secreto", "title": "Secreto"},
            }[bucket]
            query = parse_qs(url.query)
            lower, upper = (datetime.fromisoformat(query[key][0]).timestamp() * 1000 for key in ("start", "end"))
            output = []
            if self.start < upper and lower < self.start + self.duration * 1000:
                output = [{"id": 1, "timestamp": desktop.iso(self.start), "duration": self.duration, "data": data}]
        else:
            self.send_error(501)
            return
        content = json.dumps(output).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *args):
        pass


class MonitoringFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        patcher = patch.object(store, "DB", self.directory / "virtus.sqlite3")
        patcher.start()
        self.addCleanup(patcher.stop)
        store.initialize()
        self.day = store.now().date().isoformat()
        self.now = monitoring.millis()
        self.start, _ = monitoring.day_range(self.day, self.day)

    def test_desktop_import_merges_heartbeat_and_recovers(self):
        if self.now - self.start < 180_000:
            self.day = (store.now().date() - timedelta(days=1)).isoformat()
        with patch.multiple(FakeActivityWatch, start=self.now - 180_000, duration=60, unavailable=False):
            with listening(ThreadingHTTPServer, FakeActivityWatch) as url:
                client = desktop.ActivityWatch(url)
                self.assertEqual(client.poll(), [])
                self.assertEqual(monitoring.read_samples(self.day, self.day, "browser"), [])
                client = desktop.ActivityWatch(url, browser=True)
                with patch.object(FakeActivityWatch, "unavailable", True):
                    self.assertTrue(client.poll())
                    self.assertEqual({row["state"] for row in monitoring.source_status()}, {"unavailable"})
                FakeActivityWatch.duration = 90
                self.assertEqual(client.poll(), [])
                samples = monitoring.read_samples(self.day, self.day)
                self.assertEqual({row["subject"] for row in samples}, {"Editor", "afk", "example.com"})
                self.assertEqual(len(samples), 3)
                self.assertNotIn("Secreto", str(samples))
                rows = monitoring.day_summary(self.day)
                self.assertEqual({row["amount"] for row in rows}, {90})
                self.assertEqual({row["state"] for row in monitoring.source_status()}, {"ready"})

    def test_browser_receiver_sends_only_the_domain(self):
        forwarded = []

        class Upstream(BaseHTTPRequestHandler):
            def do_POST(self):
                forwarded.append((self.path, self.headers.get("Authorization"),
                                  json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.end_headers()

        with listening(ThreadingHTTPServer, Upstream) as upstream:
            def receiver(address, handler):
                return browser.Receiver(address, urlsplit(upstream).port, "test-key")

            with listening(receiver, browser.Handler) as url:
                path = "/api/0/buckets/aw-watcher-web-chrome-local/heartbeat?pulsetime=15"
                body = {"timestamp": desktop.iso(self.now), "duration": 0,
                        "data": {"url": "https://example.com/document?q=personal#notes",
                                 "title": "Private", "tab_group": "Private"}}

                def pulse(payload, origin):
                    return urlopen(Request(url + path, data=json.dumps(payload).encode(),
                                           headers={"Origin": origin, "Content-Type": "application/json"}), timeout=5)

                with self.assertRaises(HTTPError) as error:
                    pulse(body, "https://example.com")
                self.assertEqual(error.exception.code, 403)
                private = {**body, "data": {**body["data"], "incognito": True}}
                with pulse(private, browser.ORIGIN) as response:
                    self.assertIsNone(json.load(response))
                with pulse(body, browser.ORIGIN) as response:
                    self.assertEqual(response.status, 200)
                self.assertEqual(len(forwarded), 1)
                self.assertEqual(forwarded[0][1:], (
                    "Bearer test-key",
                    {**body, "data": {"url": "https://example.com"}},
                ))

    def test_phone_ingest_batch_retry_revision_and_revoke(self):
        device, token = monitoring.pair("Motorola Edge")
        cert, key = (self.directory / name for name in ("server.crt", "server.key"))
        subprocess.run(["openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "1",
                        "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
        server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_context.load_cert_chain(cert, key)
        client_context = ssl.create_default_context(cafile=str(cert))
        with listening(gateway.Gateway, gateway.Handler, server_context) as url:
            def send(samples, reports=(), credential=None, notes=None, tracks=None):
                body = {"samples": samples, "reports": list(reports)}
                if notes is not None:
                    body["notes"] = notes
                if tracks is not None:
                    body["routes"] = tracks
                request = Request(url + gateway.PATH, data=json.dumps(body).encode(),
                                  headers={"Authorization": "Bearer " + (credential or token),
                                      "Content-Type": "application/json"})
                with urlopen(request, context=client_context, timeout=5) as response:
                    return json.load(response)

            sample = {"key": self.day, "feed": "health_steps", "subject": "Health Connect",
                      "start_ms": self.start, "end_ms": max(self.now, self.start + 1),
                      "observed_ms": self.now, "amount": 40}
            state = {"feed": "health_steps", "state": "ready", "observed_ms": self.now}
            with self.assertRaises(HTTPError) as error:
                send([sample], credential="A" * 43)
            self.assertEqual(error.exception.code, 401)
            with self.assertRaises(HTTPError) as error:
                send([sample, {**sample, "feed": "desktop_apps"}])
            self.assertEqual(error.exception.code, 400)
            self.assertEqual(monitoring.read_samples(self.day, self.day), [])
            self.assertEqual(send([sample], [state]), {"samples": 1, "reports": 1})
            self.assertEqual(send([sample], [state]), {"samples": 1, "reports": 1})
            send([{**sample, "amount": 60, "observed_ms": self.now + 1}])
            send([sample])
            samples = monitoring.read_samples(self.day, self.day)
            self.assertEqual([(row["amount"], row["device"]) for row in samples], [(60, device)])
            send([], [{**state, "state": "empty", "observed_ms": self.now + 2}])
            self.assertEqual(monitoring.source_status()[0]["last_data_ms"], self.now)
            note = {"id": "185d297e-33c8-4767-89dc-7f9478375830", "day": self.day, "body": "Por voz"}
            for _ in range(2):
                self.assertEqual(send([], notes=[note]), {"samples": 0, "reports": 0, "notes": 1})
            notes = store.entries(self.day, self.day, pending=True)
            self.assertEqual([(entry["source"], entry["body"]) for entry in notes], [("voice", "Por voz")])
            with self.assertRaises(HTTPError) as error:
                send([{**sample, "key": "rollback"}], notes=[{**note, "body": "Texto en conflicto"}])
            self.assertEqual(error.exception.code, 400)
            self.assertEqual(len(monitoring.read_samples(self.day, self.day)), 1)
            route = {"key": "viaje", "title": "Caminata",
                     "start_ms": self.start, "end_ms": self.now, "observed_ms": self.now,
                     "points": [[-34.54, -58.48], [-34.55, -58.48]]}
            hrv = {**sample, "key": "hrv", "feed": "health_hrv", "amount": 35.5,
                   "start_ms": self.now - 1, "end_ms": self.now}
            with self.assertRaises(HTTPError) as error:
                send([hrv], tracks=[{**route, "points": [[-34, -58], [-100, -58]]}])
            self.assertEqual(error.exception.code, 400)
            self.assertEqual(monitoring.read_samples(self.day, self.day, "health_hrv"), [])
            for _ in range(2):
                self.assertEqual(send([hrv], tracks=[route]), {"samples": 1, "reports": 0, "routes": 1})
            self.assertEqual(len(routes.for_day(self.day)), 1)
            self.assertEqual(routes.for_day(self.day)[0]["distance_km"], 1.11)
            self.assertTrue(monitoring.revoke(device))
            with self.assertRaises(HTTPError) as error:
                send([sample])
            self.assertEqual(error.exception.code, 401)
        with listening(web.LocalServer, web.Handler) as url:
            with urlopen(f"{url}/?day={self.day}", timeout=5) as response:
                page = response.read().decode()
        self.assertIn("60 pasos", page)
        self.assertIn("Motorola Edge", page)
        self.assertIn("Sin datos en la consulta", page)
        self.assertIn("Última sincronización", page)
        self.assertIn("Última medición registrada", page)
        self.assertIn("Caminata", page)


if __name__ == "__main__":
    unittest.main()
