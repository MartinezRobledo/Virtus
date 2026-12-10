"""Eventos de dispositivos y estado de cada fuente."""
import hashlib
import math
import secrets
from contextlib import closing
from datetime import date, datetime, time, timedelta
from urllib.parse import urlsplit
from uuid import UUID

from . import store

FEEDS = {
    "desktop_apps": ("Computadora · Aplicaciones", "interval"),
    "desktop_idle": ("Computadora · Inactividad", "interval"),
    "browser": ("Navegador · Dominios", "interval"),
    "android_apps": ("Android · Aplicaciones", "interval"),
    "health_steps": ("Health Connect · Pasos", "steps"),
    "health_sleep": ("Health Connect · Sueño", "interval"),
    "health_exercise": ("Health Connect · Entrenamientos", "interval"),
    "health_resting_heart": ("Health Connect · Pulso en reposo", "bpm"),
    "health_hrv": ("Health Connect · Variabilidad cardíaca", "ms"),
    "health_heart": ("Health Connect · Frecuencia cardíaca", "bpm"),
}
PHONE_FEEDS = frozenset(key for key in FEEDS if key.startswith(("android_", "health_")))
DESKTOP_FEEDS = FEEDS.keys() - PHONE_FEEDS
STATES = {
    "ready": "Datos recibidos",
    "empty": "Sin datos en la consulta",
    "permission": "Permiso pendiente",
    "unavailable": "Fuente no disponible",
    "paused": "En pausa",
}
DAY_MS = 86_400_000
CUTOFF = 253_370_764_800_000
COLLECTOR_ID = "activitywatch-local"


def millis():
    return int(store.now().timestamp() * 1000)


def pair(name):
    name = text(name, 60)
    device = secrets.token_hex(8)
    token = secrets.token_urlsafe(32)
    with closing(store.connect()) as con, con:
        con.execute("INSERT INTO monitor_devices VALUES (?, ?, ?, ?)",
                    (device, name, digest(token), millis()))
    return device, token


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def revoke(device):
    with closing(store.connect()) as con, con:
        return con.execute("UPDATE monitor_devices SET token_hash = NULL WHERE id = ? AND token_hash IS NOT NULL",
                           (device,)).rowcount > 0


def devices():
    with closing(store.connect()) as con:
        return [dict(row) for row in con.execute("""
            SELECT d.id, d.name, d.token_hash IS NOT NULL AS active,
                   MAX(r.received_ms, COALESCE(MAX(s.end_ms), 0)) AS last_seen_ms
            FROM monitor_devices d
            LEFT JOIN monitor_reports r ON r.device=d.id
            LEFT JOIN monitor_samples s ON s.device=d.id
            GROUP BY d.id ORDER BY d.created_ms
        """)]


def text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("Campo de texto inválido.")
    return value.strip()


def timestamp(value):
    if type(value) is not int or not 0 < value < CUTOFF:
        raise ValueError("Marca temporal inválida.")
    return value


def hostname(value):
    host = urlsplit(value if "://" in value else "https://" + value).hostname
    if not host or len(host) > 253 or any(not (char.isascii() and (char.isalnum() or char in ".-:")) for char in host):
        raise ValueError("Dominio inválido.")
    return host.lower().rstrip(".")


def validate_batch(payload, feeds):
    if not isinstance(payload, dict):
        raise ValueError("Se esperaba un objeto JSON.")
    samples, reports = payload.get("samples"), payload.get("reports")
    if not isinstance(samples, list) or not isinstance(reports, list) or len(samples) > 500 or len(reports) > len(feeds):
        raise ValueError("Se esperaban muestras y estados dentro del límite del lote.")
    latest = millis() + 10 * 60_000
    normalized = []
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError("Muestra inválida.")
        feed = text(sample.get("feed"), 32)
        if feed not in feeds:
            raise ValueError("Fuente inválida para el recolector.")
        event_key = text(sample.get("key"), 180)
        start, end, observed = (timestamp(sample.get(key)) for key in ("start_ms", "end_ms", "observed_ms"))
        if not start < end <= latest or end - start > 7 * DAY_MS or not start <= observed <= latest:
            raise ValueError("Intervalo o fecha de observación inválidos.")
        subject = text(sample.get("subject"), 253)
        units = FEEDS[feed][1]
        amount = sample.get("amount")
        if units == "interval":
            if amount is not None:
                raise ValueError("Las duraciones se calculan con el intervalo.")
            if feed == "browser":
                subject = hostname(subject)
            elif feed == "desktop_idle" and subject not in {"afk", "not-afk"}:
                raise ValueError("Estado de inactividad inválido.")
        elif (type(amount) not in {int, float} or not 0 <= amount <= {"steps": 100_000_000, "bpm": 400, "ms": 200}[units]
              or not math.isfinite(amount) or (units == "steps" and amount != int(amount))):
            raise ValueError("Medición inválida.")
        normalized.append((feed, event_key, start, end, subject, amount, observed))
    statuses = []
    report_feeds = set()
    for report in reports:
        if not isinstance(report, dict):
            raise ValueError("Estado inválido.")
        feed = text(report.get("feed"), 32)
        state = text(report.get("state"), 20)
        observed = timestamp(report.get("observed_ms"))
        if feed not in feeds or feed in report_feeds or state not in STATES or observed > latest:
            raise ValueError("Estado de fuente inválido.")
        report_feeds.add(feed)
        statuses.append((feed, state, observed))
    return normalized, statuses


def write(con, device, samples, reports):
    con.executemany("""
        INSERT INTO monitor_samples VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(device, feed, event_key) DO UPDATE SET
            start_ms=excluded.start_ms, end_ms=excluded.end_ms, subject=excluded.subject,
            amount=excluded.amount, observed_ms=excluded.observed_ms
        WHERE excluded.observed_ms > monitor_samples.observed_ms
    """, ((device, *sample) for sample in samples))
    received = millis()
    con.executemany("""
        INSERT INTO monitor_reports VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(device, feed) DO UPDATE SET
            state=excluded.state, observed_ms=excluded.observed_ms, received_ms=excluded.received_ms,
            last_data_ms=COALESCE(excluded.last_data_ms, monitor_reports.last_data_ms)
        WHERE excluded.observed_ms > monitor_reports.observed_ms
    """, ((device, feed, state, observed, received, observed if state == "ready" else None)
          for feed, state, observed in reports))


def ingest(token, payload, *, feeds=PHONE_FEEDS):
    from . import routes

    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT id FROM monitor_devices WHERE token_hash = ?", (digest(token),)).fetchone()
        if row is None:
            raise PermissionError("Token inválido.")
        samples, reports = validate_batch(payload, feeds)
        route_records = routes.validate(payload.get("routes", []))
        notes = payload.get("notes", [])
        if not isinstance(notes, list) or len(notes) > 25:
            raise ValueError("El lote admite hasta 25 notas de voz.")
        seen = set()
        for note in notes:
            if not isinstance(note, dict) or any(not isinstance(note.get(key), str) for key in ("id", "day", "body")):
                raise ValueError("Nota de voz inválida.")
            note_id = note["id"]
            if str(UUID(note_id)) != note_id or note_id in seen:
                raise ValueError("Identificador de nota inválido o repetido.")
            seen.add(note_id)
            store.write_entry(con, f'voice:{row["id"]}:{note_id}', "context", note["body"], note["day"], "voice")
        write(con, row["id"], samples, reports)
        routes.write(con, row["id"], route_records)
    result = {"samples": len(samples), "reports": len(reports)}
    if "routes" in payload:
        result["routes"] = len(route_records)
    if "notes" in payload:
        result["notes"] = len(notes)
    return result


def cursor(bucket):
    with closing(store.connect()) as con:
        row = con.execute("SELECT end_ms FROM monitor_cursors WHERE bucket = ?", (bucket,)).fetchone()
        return row["end_ms"] if row else None


def write_desktop(samples, reports, checkpoint=None):
    with closing(store.connect()) as con, con:
        con.execute("INSERT OR IGNORE INTO monitor_devices VALUES (?, 'ActivityWatch local', NULL, ?)",
                    (COLLECTOR_ID, millis()))
        for offset in range(0, len(samples), 500):
            data, _ = validate_batch({"samples": samples[offset:offset + 500], "reports": []}, DESKTOP_FEEDS)
            write(con, COLLECTOR_ID, data, [])
        _, states = validate_batch({"samples": [], "reports": reports}, DESKTOP_FEEDS)
        write(con, COLLECTOR_ID, [], states)
        if checkpoint:
            con.execute("""
                INSERT INTO monitor_cursors VALUES (?, ?) ON CONFLICT(bucket) DO UPDATE
                SET end_ms=MAX(excluded.end_ms, monitor_cursors.end_ms)
            """, checkpoint)


def day_range(start, end):
    first, last = (date.fromisoformat(store.day_key(value)) for value in (start, end))
    if not 0 <= (last - first).days <= 30:
        raise ValueError("Elegí un rango de hasta 31 días.")
    return tuple(int(datetime.combine(day, time.min, store.ZONE).timestamp() * 1000)
                 for day in (first, last + timedelta(days=1)))


def read_samples(start, end, feed=None, limit=100, offset=0):
    low, high = day_range(start, end)
    if not 1 <= limit <= 200 or offset < 0 or (feed is not None and feed not in FEEDS):
        raise ValueError("Fuente, límite o desplazamiento inválido.")
    with closing(store.connect()) as con:
        rows = con.execute("""
            SELECT device, feed, event_key, start_ms, end_ms, subject, amount, observed_ms
            FROM monitor_samples WHERE start_ms < ? AND end_ms > ? AND (? IS NULL OR feed = ?)
            ORDER BY start_ms DESC, device, feed, event_key LIMIT ? OFFSET ?
        """, (high, low, feed, feed, limit, offset)).fetchall()
        return [dict(row) for row in rows]


def source_status():
    with closing(store.connect()) as con:
        rows = con.execute("""
            WITH latest AS (
                SELECT device, feed, MAX(end_ms) AS last_data_ms
                FROM monitor_samples GROUP BY device, feed
            ), sources AS (
                SELECT device, feed FROM monitor_reports
                UNION SELECT device, feed FROM latest
            )
            SELECT s.device, d.name, s.feed, r.state, r.observed_ms, r.received_ms, latest.last_data_ms
            FROM sources s JOIN monitor_devices d ON d.id = s.device
            LEFT JOIN monitor_reports r USING (device, feed)
            LEFT JOIN latest USING (device, feed)
            ORDER BY s.feed, s.device
        """).fetchall()
        return [dict(row) for row in rows]


def daily_coverage(through, days=31):
    """Record days with evidence. Historical report gaps cannot be reconstructed."""
    today = store.now().date()
    last = min(date.fromisoformat(store.day_key(through)), today)
    first = max(date(1900, 1, 1), last - timedelta(days=days - 1))
    low, high = day_range(first.isoformat(), last.isoformat())
    high = min(high, millis())
    dates = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
    bounds = [(day, *day_range(day.isoformat(), day.isoformat())) for day in dates]
    observed = {day: set() for day in dates}
    with closing(store.connect()) as con:
        for row in con.execute("""
            SELECT feed, start_ms, end_ms FROM monitor_samples
            WHERE start_ms < ? AND end_ms > ?
        """, (high, low)):
            for day, start, end in bounds:
                if FEEDS[row["feed"]][1] == "interval":
                    belongs = row["start_ms"] < end and row["end_ms"] > start
                else:
                    belongs = start <= row["start_ms"] < end
                if belongs:
                    observed[day].add(row["feed"])
    return [{"day": day.isoformat(), "feeds": sorted(observed[day])} for day in dates]


def day_summary(day):
    low, high = day_range(day, day)
    with closing(store.connect()) as con:
        rows = con.execute("""
            SELECT device, feed, subject, start_ms, end_ms, amount FROM monitor_samples
            WHERE start_ms < ? AND end_ms > ? ORDER BY start_ms
        """, (high, low)).fetchall()
    groups = {}
    for row in rows:
        key = (row["device"], row["feed"], row["subject"])
        start, end = max(low, row["start_ms"]), min(high, row["end_ms"])
        groups.setdefault(key, []).append((start, end, row["amount"], row["start_ms"]))
    output = []
    for (device, feed, subject), values in groups.items():
        unit = FEEDS[feed][1]
        if unit == "interval":
            milliseconds, previous = 0, low
            for start, end, _, _ in values:
                milliseconds += max(0, end - max(start, previous))
                previous = max(end, previous)
            total = milliseconds / 1000
        else:
            # Las mediciones diarias pertenecen al día local en que comienza la ventana.
            attempts = [item for item in values if low <= item[3] < high]
            if not attempts:
                continue
            total = max(attempts, key=lambda item: item[3])[2]
        output.append({"device": device, "feed": feed, "subject": subject, "amount": total,
                       "unit": "seconds" if unit == "interval" else unit})
    return sorted(output, key=lambda row: (row["feed"], -row["amount"], row["subject"]))
