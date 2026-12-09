"""Recorridos compartidos por el recolector y lugares de llegada recurrentes."""
from contextlib import closing
from datetime import date, datetime, timedelta
import json
from math import asin, cos, hypot, isfinite, radians, sin, sqrt

from . import monitoring, store

MAX_ROUTES = 3
MAX_POINTS = 800


def validate(values):
    if not isinstance(values, list) or len(values) > MAX_ROUTES:
        raise ValueError("El lote admite hasta tres recorridos.")
    routes = []
    keys = set()
    limit = monitoring.millis() + 10 * 60_000
    for value in values:
        if not isinstance(value, dict):
            raise ValueError("Recorrido inválido.")
        key = monitoring.text(value.get("key"), 180)
        title = monitoring.text(value.get("title"), 120)
        start, end, observed = (monitoring.timestamp(value.get(field))
                                for field in ("start_ms", "end_ms", "observed_ms"))
        if key in keys or not start < end <= observed <= limit or end - start > monitoring.DAY_MS:
            raise ValueError("Clave o intervalo de recorrido inválido.")
        points = value.get("points")
        if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS:
            raise ValueError("Cada recorrido debe tener entre 2 y 800 puntos.")
        for point in points:
            if (not isinstance(point, list) or len(point) != 2 or
                    any(type(v) not in {int, float} or not -bound <= v <= bound or not isfinite(v)
                        for v, bound in zip(point, (90, 180)))):
                raise ValueError("Coordenadas de recorrido inválidas.")
        keys.add(key)
        routes.append((key, start, end, observed, title, json.dumps(points, separators=(",", ":"))))
    return routes


def write(con, device, values):
    con.executemany("""
        INSERT INTO exercise_routes(device, route_key, start_ms, end_ms, observed_ms, title, points)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(device, route_key) DO UPDATE SET
          start_ms=excluded.start_ms, end_ms=excluded.end_ms, observed_ms=excluded.observed_ms,
          title=excluded.title, points=excluded.points
        WHERE excluded.observed_ms > exercise_routes.observed_ms
    """, ((device, *value) for value in values))


def distance(points):
    total = 0
    for (lat1, lon1), (lat2, lon2) in zip(points, points[1:]):
        spread = sin(radians(lat2 - lat1) / 2) ** 2
        spread += cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2
        total += 12_742 * asin(min(1, sqrt(spread)))
    return round(total, 2)


def for_day(day):
    low, high = monitoring.day_range(day, day)
    with closing(store.connect()) as con:
        rows = con.execute("""
            SELECT title, start_ms, end_ms, points FROM exercise_routes
            WHERE start_ms < ? AND end_ms > ? ORDER BY start_ms DESC LIMIT 20
        """, (high, low)).fetchall()
    results = []
    for row in rows:
        route = dict(row)
        route["points"] = json.loads(row["points"])
        route["distance_km"] = distance(route["points"])
        results.append(route)
    return results


def recurring_arrivals(through):
    last = date.fromisoformat(through)
    first = max(date(1900, 1, 1), last - timedelta(days=29))
    low, high = monitoring.day_range(first.isoformat(), through)
    with closing(store.connect()) as con:
        rows = con.execute("""
            SELECT end_ms, points FROM exercise_routes WHERE end_ms >= ? AND end_ms < ? ORDER BY end_ms
        """, (low, high)).fetchall()
    groups = []
    for row in rows:
        latitude, longitude = json.loads(row["points"])[-1]
        local = datetime.fromtimestamp(row["end_ms"] / 1000, store.ZONE)
        day = local.date().isoformat()
        period = ("Madrugada", "Mañana", "Tarde", "Noche")[local.hour // 6]
        for point, visits in groups:
            lat, lon = point
            if hypot(latitude - lat, (longitude - lon) * cos(radians(lat))) <= .002:
                visits.add((day, period))
                break
        else:
            groups.append(((latitude, longitude), {(day, period)}))
    contexts = []
    for (lat, lon), visits in groups:
        days = {day for day, _ in visits}
        if len(days) >= 2:
            periods = sorted({period for _, period in visits})
            contexts.append({"latitude": round(lat, 3), "longitude": round(lon, 3),
                             "days": len(days), "periods": periods})
    return sorted(contexts, key=lambda item: -item["days"])[:8]
