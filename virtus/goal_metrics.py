"""Interpretaciones verificables del texto libre usando métricas de los conectores."""
import math
import re
import unicodedata
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from statistics import median

from . import energy, store

METRICS = {
    "health_steps": ("pasos", "pasos de Health Connect"),
    "health_sleep": ("min", "sesiones de sueño de Health Connect"),
    "health_exercise": ("min", "entrenamientos de Health Connect"),
    "screen": ("min", "actividad observada en una aplicación concreta"),
}
NUMBER = r"(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)"
DURATION = re.compile(NUMBER + r"\s*(h(?:oras?)?|min(?:utos?)?)\b")


def plain(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))


def numeric(text):
    if "," in text:
        return float(text.replace(".", "").replace(",", "."))
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", text):
        return float(text.replace(".", ""))
    return float(text)


def last_timestamp(day):
    return int(datetime.combine(day, time.min, store.ZONE).timestamp() * 1000)


def infer(title, apps):
    text = plain(title)
    if re.search(r"\b(?:(?:por|a la|cada) (?:semana|mes)|de peso|dormir mejor|calidad del sueno)\b", text):
        return None, None, None
    if re.search(r"\b(pasos?|caminar|caminata)\b", text):
        step_count = re.search(NUMBER + r"\s*pasos?\b", text)
        if step_count or not DURATION.search(text):
            return "health_steps", numeric(step_count[1]) if step_count else None, None
    subject = None
    if re.search(r"\b(dormir|sueno|horas de descanso)\b", text):
        feed = "health_sleep"
    elif re.search(r"\b(entrenar|entrenamientos?|ejercicio|ejercitarme|correr|caminar|ciclismo|bicicleta)\b", text):
        feed = "health_exercise"
        for pattern, kind in ((r"\bcorrer\b", "Carrera"), (r"\bcaminar\b", "Caminata"),
                              (r"\b(?:bicicleta|ciclismo)\b", "Ciclismo")):
            if re.search(pattern, text):
                subject = kind
                break
    elif re.search(r"\b(usar|uso|limitar|reducir|pantalla|menos|tiempo)\b", text):
        matches = [app for app in apps if any(
            len(token) >= 4 and re.search(r"\b" + re.escape(token) + r"\b", text)
            for token in re.split(r"[^a-z0-9]+", plain(app)) if token not in {"com", "android", "google"}
        )]
        if len(matches) != 1:
            return None, None, None
        feed = "screen"
        subject = matches[0]
    else:
        return None, None, None
    duration = DURATION.search(text)
    target = numeric(duration[1]) * (60 if duration[2].startswith("h") else 1) if duration else None
    return feed, target, subject


def daily_values(rows, feed, subject, start, end):
    steps, intervals = {}, defaultdict(list)
    for row in rows:
        if feed == "screen":
            if row["feed"] not in {"android_apps", "desktop_apps"} or row["subject"] != subject:
                continue
        elif row["feed"] != feed:
            continue
        if feed == "health_exercise" and subject and row["subject"].partition(" · ")[0] != subject:
            continue
        left, right = row["start_ms"], row["end_ms"]
        first = datetime.fromtimestamp(left / 1000, store.ZONE).date()
        last = datetime.fromtimestamp((right - 1) / 1000, store.ZONE).date()
        if feed == "health_steps":
            full_day = left == last_timestamp(first) and right == last_timestamp(first + timedelta(days=1))
            if (full_day and start <= first <= end
                    and (first not in steps or row["observed_ms"] > steps[first]["observed_ms"])):
                steps[first] = row
        elif feed == "health_sleep":
            if start <= last <= end:
                intervals[last].append((left, right))
        else:
            day = max(first, start)
            while day <= min(last, end):
                intervals[day].append((max(left, last_timestamp(day)),
                                       min(right, last_timestamp(day + timedelta(days=1)))))
                day += timedelta(days=1)
    if feed == "health_steps":
        return sorted((day, row["amount"]) for day, row in steps.items())
    return sorted((day, round(energy.covered_ms(values) / 60_000, 1)) for day, values in intervals.items())


def assess(goal, through, since, rows, apps):
    text = plain(goal["title"])
    created = date.fromisoformat(goal["created_day"])
    due = None
    explicit_date = re.search(r"\b\d{4}-\d{2}-\d{2}\b", text)
    if explicit_date:
        try:
            due = date.fromisoformat(explicit_date[0])
        except ValueError:
            pass
    elif window := re.search(r"\ben\s+(\d{1,3})\s+dias\b", text):
        due = created + timedelta(days=int(window[1]))
    feed, target, subject = infer(goal["title"], apps)
    default = {"feed": feed, "target": target, "due": due.isoformat() if due else None, "baseline": None,
               "current": None, "reached": None, "estimate": None, "unit": None,
               "criterion": "Hace falta identificar un resultado que los conectores puedan medir.",
               "status": "Sin indicador verificable", "automatic_target": False, "evidence": [],
               "subject": subject, "estimate_basis": None, "direction": None}
    if feed is None:
        return default
    unit, origin = METRICS[feed]
    cutoff = min(date.fromisoformat(through), store.now().date() - timedelta(days=1))
    data = daily_values(rows, feed, subject, date.fromisoformat(since), cutoff)
    recent = [item for item in data if item[0] >= created - timedelta(days=7)]
    prior = [item for item in recent if item[0] < created]
    baseline_data = prior if len(prior) >= 3 else recent[:3]
    baseline = median(value for _, value in baseline_data) if len(baseline_data) >= 3 else None
    direction = -1 if re.search(r"\b(menos|reducir|limitar|bajar|como maximo)\b", text) else 1
    automatic = target is None and baseline is not None
    if automatic:
        increment = max(1, round(baseline * .1))
        target = max(0, round(baseline + direction * increment, 1))
    description = f"{origin.capitalize()} ({subject})" if subject else origin.capitalize()
    interval = re.search(r"\b(?:durante|por)\s+(\d{1,2})\s+dias", text)
    consecutive = max(1, int(interval[1])) if interval else (
        3 if automatic or re.search(r"\b(diari[oa]s?|cada dia|todos los dias|al dia)\b", text) else 1
    )
    if target is not None:
        threshold = "al menos" if direction > 0 else "como máximo"
        criteria = f"{description}. Meta de {threshold} {target:g} {unit} por día durante {consecutive} días consecutivos."
    else:
        criteria = f"{description}. La meta inicial se estima tras tres días con registros."
    relevant = [(day, value) for day, value in recent if day >= created]
    evaluation = ([item for item in relevant if item[0] > baseline_data[-1][0]] if automatic else relevant)
    evidence = [{"day": day.isoformat(), "value": value, "source": feed} for day, value in relevant[-7:]]
    best = 0
    last_good = None
    reached = None
    for day, value in evaluation:
        if target is None or direction * (value - target) < 0:
            last_good = None
            best = 0
            continue
        best = best + 1 if last_good and (day - last_good).days == 1 else 1
        last_good = day
        if best >= consecutive:
            reached = day.isoformat()
            break
    projected = None
    forecast = [item for item in evaluation if item[0] >= cutoff - timedelta(days=13)]
    if target is not None and not reached and len(forecast) >= 2 and forecast[-1][0] >= cutoff - timedelta(days=2):
        first, last = forecast[0], forecast[-1]
        rate = direction * (last[1] - first[1]) / (last[0] - first[0]).days
        remaining = direction * (target - last[1])
        if remaining <= 0 and last_good == last[0]:
            projected = last[0] + timedelta(days=consecutive - best)
        elif rate > 0 and 0 < remaining / rate <= 3650:
            projected = last[0] + timedelta(days=math.ceil(remaining / rate) + consecutive - 1)
        if projected and projected < date.fromisoformat(through):
            projected = None
    status = ("Alcanzado" if reached else "En seguimiento" if relevant and target is not None
              else "Esperando registros suficientes")
    return {**default, "unit": unit, "target": target, "baseline": baseline,
            "current": relevant[-1][1] if relevant else None, "criterion": criteria, "status": status,
            "reached": reached, "estimate": projected.isoformat() if projected else None,
            "automatic_target": automatic, "evidence": evidence, "direction": direction,
            "estimate_basis": ({"days": len(forecast), "latest_day": forecast[-1][0].isoformat()}
                               if projected else None)}
