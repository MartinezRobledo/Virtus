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
RECOVERY_SIGNALS = {
    "health_sleep": ("Duración del sueño", "min", 45, -1),
    "health_resting_heart": ("Pulso en reposo", "lpm", 5, 1),
    "health_hrv": ("Variabilidad cardíaca", "ms", 5, -1),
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


def recovery_context(since, through, cutoff):
    lower, _ = monitoring.day_range(since, through)
    with closing(store.connect()) as con:
        rows = con.execute("""
            SELECT feed, device, subject, start_ms, end_ms, amount FROM monitor_samples
            WHERE feed IN ('health_sleep', 'health_resting_heart', 'health_hrv')
                AND end_ms > ? AND end_ms <= ? ORDER BY end_ms
        """, (lower, cutoff)).fetchall()
    groups = defaultdict(lambda: defaultdict(list))
    for row in rows:
        day = datetime.fromtimestamp(row["end_ms"] / 1000, store.ZONE).date().isoformat()
        groups[(row["feed"], row["device"], row["subject"])][day].append(row)
    results = {}
    for (feed, _, source), days in groups.items():
        if through not in days:
            continue
        label, unit, threshold, direction = RECOVERY_SIGNALS[feed]
        values = {
            day: (covered_ms((row["start_ms"], row["end_ms"]) for row in records) / 60_000
                  if feed == "health_sleep" else median(row["amount"] for row in records))
            for day, records in days.items()
        }
        prior = [value for day, value in values.items() if day < through]
        baseline = median(prior) if len(prior) >= 3 else None
        today = values[through]
        if baseline is not None and feed == "health_hrv":
            threshold = max(threshold, baseline * .15)
        candidate = {
            "label": label, "unit": unit, "source": source, "value": round(today, 1),
            "usual": round(baseline, 1) if baseline is not None else None, "days": len(prior),
            "adverse": baseline is not None and direction * (today - baseline) >= threshold,
        }
        if feed not in results or len(prior) > results[feed]["days"]:
            results[feed] = candidate
    return list(results.values())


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
    recovery = recovery_context(since, through, cutoff)
    caution = sum(item["adverse"] for item in recovery) >= 2
    periods = []
    for period, values in durations.items():
        level = None
        if len(typical) >= 2 and period in typical:
            relative = typical[period] / peak
            level = "Alta" if relative >= .8 else "Media" if relative >= .5 else "Baja"
            if caution:
                level = {"Alta": "Media", "Media": "Baja", "Baja": "Baja"}[level]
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
        "recovery": recovery, "recovery_caution": caution,
    }
