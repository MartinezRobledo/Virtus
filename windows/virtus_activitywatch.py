"""Envía a Virtus los intervalos mínimos leídos de ActivityWatch local."""
import hashlib
import json
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener

ACTIVITYWATCH = "http://127.0.0.1:5600/api/0"
FEEDS = {"currentwindow": "desktop_apps", "afkstatus": "desktop_idle", "web.tab.current": "browser"}
VIRTUS_ENDPOINT = os.environ.get("VIRTUS_ENDPOINT", "").rstrip("/") + "/v1/monitoring/desktop-batches"
VIRTUS_TOKEN = os.environ.get("VIRTUS_TOKEN", "")
if not VIRTUS_ENDPOINT.startswith("https://") or len(VIRTUS_TOKEN) != 43:
    raise SystemExit("Configurá VIRTUS_ENDPOINT HTTPS y VIRTUS_TOKEN antes de iniciar el recolector.")

opener = build_opener(ProxyHandler({}))


def get(path):
    with opener.open(ACTIVITYWATCH + path, timeout=10) as response:
        return json.loads(response.read(16 * 1024 * 1024 + 1))


def post(payload):
    data = json.dumps(payload).encode()
    request = Request(VIRTUS_ENDPOINT, data=data, method="POST", headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {VIRTUS_TOKEN}",
    })
    with opener.open(request, timeout=20) as response:
        return json.loads(response.read())


def sample(bucket, feed, event, observed):
    try:
        start = int(datetime.fromisoformat(event["timestamp"]).timestamp() * 1000)
        end = min(start + round(float(event["duration"]) * 1000), observed)
        details = event["data"]
        if feed == "desktop_apps":
            subject = details["app"].strip()
        elif feed == "desktop_idle":
            subject = details["status"]
            if subject not in {"afk", "not-afk"}:
                return None
        else:
            if details.get("incognito") or details.get("private"):
                return None
            url = urlsplit(details["url"])
            if url.scheme not in {"http", "https"} or not url.hostname:
                return None
            subject = url.hostname.lower().rstrip(".")
        if not subject or not 0 < end - start <= 7 * 86_400_000:
            return None
        key = hashlib.sha256(f"{bucket}\n{event.get('id')}\n{start}".encode()).hexdigest()
        return {"key": key, "feed": feed, "subject": subject[:253], "start_ms": start,
                "end_ms": end, "observed_ms": observed}
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError):
        return None


def sync_once():
    now = datetime.now(timezone.utc)
    observed = int(now.timestamp() * 1000)
    start = (now - timedelta(days=1)).isoformat(timespec="milliseconds")
    end = now.isoformat(timespec="milliseconds")
    statuses = {feed: "unavailable" for feed in FEEDS.values()}
    batches = []
    buckets = get("/buckets/")
    for bucket, metadata in buckets.items():
        feed = FEEDS.get(metadata.get("type"))
        if not feed:
            continue
        query = urlencode({"start": start, "end": end, "limit": -1})
        events = get(f"/buckets/{quote(bucket, safe='')}/events?{query}")
        records = [item for event in events if (item := sample(bucket, feed, event, observed))]
        statuses[feed] = "ready" if records else "empty"
        batches.extend(records)
    reports = [{"feed": feed, "state": status, "observed_ms": observed}
               for feed, status in statuses.items()]
    for offset in range(0, max(1, len(batches)), 500):
        part = batches[offset:offset + 500]
        post({"samples": part, "reports": reports if offset == 0 else []})
    print(f"ActivityWatch sincronizado. Intervalos enviados: {len(batches)}", flush=True)


while True:
    try:
        sync_once()
    except Exception as error:
        print(f"No se pudo sincronizar ({type(error).__name__}). Se reintentará.", flush=True)
    time.sleep(300)
