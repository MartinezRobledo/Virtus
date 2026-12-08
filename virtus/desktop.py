"""Importación periódica e incremental desde ActivityWatch."""
import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import monitoring, store

BUCKET_TYPES = {
    "currentwindow": "desktop_apps",
    "afkstatus": "desktop_idle",
    "web.tab.current": "browser",
}
OVERLAP = 2 * monitoring.DAY_MS


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ActivityWatch:
    def __init__(self, url, browser=False):
        parsed = urlsplit(url)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}
                or parsed.username or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            raise ValueError("ActivityWatch debe estar en localhost.")
        self.url = url.rstrip("/") + "/api/0"
        self.headers = {"Accept": "application/json"}
        token = os.environ.get("VIRTUS_ACTIVITYWATCH_KEY")
        if token:
            self.headers["Authorization"] = f"Bearer {token}"
        self.opener = build_opener(ProxyHandler({}), NoRedirect())
        self.last_observed = 0
        self.feeds = set(monitoring.DESKTOP_FEEDS)
        if not browser:
            self.feeds.remove("browser")

    def get(self, path):
        with self.opener.open(Request(self.url + path, headers=self.headers), timeout=10) as response:
            payload = response.read(16 * 1024 * 1024 + 1)
            if len(payload) > 16 * 1024 * 1024:
                raise ValueError("La respuesta de ActivityWatch excedió el límite.")
            return json.loads(payload)

    def poll(self):
        observed = max(monitoring.millis(), self.last_observed + 1)
        self.last_observed = observed
        statuses = dict.fromkeys(self.feeds, "unavailable")
        failures = []
        try:
            buckets = self.get("/buckets/")
            if not isinstance(buckets, dict):
                raise ValueError("Lista de buckets inválida.")
            for bucket, metadata in buckets.items():
                if not isinstance(metadata, dict):
                    continue
                feed = BUCKET_TYPES.get(metadata.get("type"))
                if feed not in statuses:
                    continue
                try:
                    has_data = self.sync_bucket(bucket, feed, observed)
                except (OSError, ValueError) as error:
                    failures.append(type(error).__name__)
                    continue
                if has_data or statuses[feed] == "unavailable":
                    statuses[feed] = "ready" if has_data else "empty"
        except (OSError, ValueError) as error:
            failures.append(type(error).__name__)
        if "browser" not in statuses:
            statuses["browser"] = "paused"
        monitoring.write_desktop([], [
            {"feed": feed, "state": state, "observed_ms": observed}
            for feed, state in statuses.items()
        ])
        return failures

    def sync_bucket(self, bucket, feed, observed):
        checkpoint = monitoring.cursor(bucket)
        start = max(1, checkpoint - OVERLAP) if checkpoint else observed - 7 * monitoring.DAY_MS
        found = False
        while start < observed:
            end = min(start + monitoring.DAY_MS, observed)
            query = urlencode({"start": iso(start), "end": iso(end), "limit": -1})
            events = self.get(f"/buckets/{quote(bucket, safe='')}/events?{query}")
            if not isinstance(events, list):
                raise ValueError("Lista de eventos inválida.")
            samples = [sample for event in events if (sample := normalize(bucket, feed, event, observed))]
            found |= bool(samples)
            monitoring.write_desktop(samples, [], (bucket, end))
            start = end
        return found


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat(timespec="milliseconds")


def normalize(bucket, feed, event, observed):
    try:
        timestamp = datetime.fromisoformat(event["timestamp"])
        if timestamp.tzinfo is None:
            return None
        start = int(timestamp.timestamp() * 1000)
        end = min(start + round(event["duration"] * 1000), observed)
        data = event["data"]
        if feed == "desktop_apps":
            subject = data["app"].strip()
        elif feed == "desktop_idle":
            subject = data["status"]
            if subject not in {"afk", "not-afk"}:
                return None
        else:
            if data.get("incognito") is True or data.get("private") is True:
                return None
            url = urlsplit(data["url"])
            if url.scheme not in {"http", "https"} or not url.hostname:
                return None
            subject = monitoring.hostname(url.hostname)
        if not subject or not 0 < end - start <= 7 * monitoring.DAY_MS:
            return None
        stable_id = hashlib.sha256(f"{bucket}\n{event.get('id')}\n{start}".encode()).hexdigest()
        return {"key": stable_id, "feed": feed, "subject": subject[:253],
                "start_ms": start, "end_ms": end, "observed_ms": observed}
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
        return None


def main():
    parser = argparse.ArgumentParser(description="Recolectar actividad de esta computadora.")
    parser.add_argument("--url", default="http://127.0.0.1:5600")
    parser.add_argument("--browser", action="store_true", help="Importar también dominios del navegador.")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", default=120, type=int)
    args = parser.parse_args()
    if args.interval < 30:
        parser.error("El intervalo debe ser de al menos 30 segundos.")
    store.initialize()
    client = ActivityWatch(args.url, args.browser)
    while True:
        failures = client.poll()
        if failures:
            print(f"ActivityWatch: la consulta se reintentará ({', '.join(set(failures))}).", flush=True)
        if args.once:
            return int(bool(failures))
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass
