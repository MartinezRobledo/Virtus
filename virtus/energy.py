"""Estimación relativa basada en intervalos de actividad observada."""
from collections import defaultdict
from contextlib import closing
from datetime import datetime, time, timedelta
from statistics import median

from . import monitoring, store

PERIODS = ("Madrugada", "Mañana", "Tarde", "Noche")
HOURS_PER_PERIOD = 6
MIN_ACTIVE_MS = 10 * 60_000
MIN_DAYS_PER_PERIOD = 2
SOURCE_LABELS = {
    "android_apps": "Uso de apps de Android",
    "desktop_idle": "Actividad de computadora",
    "health_exercise": "Entrenamientos de Health Connect",
}


def local_timestamp(day, hour):
    date_offset, clock_hour = divmod(hour, 24)
    return int(datetime.combine(day + timedelta(days=date_offset), time(clock_hour), store.ZONE).timestamp() * 1000)


def covered_ms(intervals):
    total = 0
    previous_end = 0
    for start, end in sorted(intervals):
        total += max(0, end - max(start, previous_end))
        previous_end = max(previous_end, end)
    return total


def estimate(since, through):
    lower, upper = monitoring.day_range(since, through)
    cutoff = min(upper, int(store.now().timestamp() * 1000))
    with closing(store.connect()) as con:
        samples = con.execute("""
            SELECT feed, start_ms, end_ms FROM monitor_samples
            WHERE start_ms < ? AND end_ms > ?
              AND (feed IN ('android_apps', 'health_exercise')
                   OR (feed='desktop_idle' AND subject='not-afk'))
        """, (cutoff, lower)).fetchall()
    active = defaultdict(dict)
    sources = set()
    for row in samples:
        start, end = max(lower, row["start_ms"]), min(cutoff, row["end_ms"])
        day = datetime.fromtimestamp(start / 1000, store.ZONE).date()
        last_day = datetime.fromtimestamp((end - 1) / 1000, store.ZONE).date()
        while day <= last_day:
            for index, period in enumerate(PERIODS):
                left = max(start, local_timestamp(day, index * HOURS_PER_PERIOD))
                finish = local_timestamp(day, (index + 1) * HOURS_PER_PERIOD)
                right = min(end, finish)
                # A partially elapsed period can make a normal day look artificially quiet.
                if left < right and finish <= cutoff:
                    active[period].setdefault(day.isoformat(), []).append((left, right))
                    sources.add(row["feed"])
            day += timedelta(days=1)

    durations = {}
    observed_dates = set()
    for period in PERIODS:
        daily = {day: covered_ms(intervals) for day, intervals in active[period].items()}
        usable = {day: length for day, length in daily.items() if length >= MIN_ACTIVE_MS}
        durations[period] = list(usable.values())
        observed_dates.update(usable)
    typical = {period: median(values) for period, values in durations.items()
               if len(values) >= MIN_DAYS_PER_PERIOD}
    peak = max(typical.values(), default=0)
    periods = []
    for period, values in durations.items():
        level = None
        if len(typical) >= 2 and period in typical:
            relative = typical[period] / peak
            level = "Alta" if relative >= .8 else "Media" if relative >= .5 else "Baja"
        periods.append({"period": period, "level": level, "observed_days": len(values)})
    preferred = None
    if len(typical) >= 2:
        best = max(typical, key=typical.get)
        if sum(value == typical[best] for value in typical.values()) == 1:
            preferred = best
    return {
        "periods": periods,
        "confidence": "baja" if len(typical) >= 2 else "datos insuficientes",
        "preferred_period": preferred,
        "observed_dates": sorted(observed_dates),
        "sources": [label for feed, label in SOURCE_LABELS.items() if feed in sources],
    }
