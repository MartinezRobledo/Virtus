"""Diagnóstico a partir de los conectores y planificación de objetivos."""
import re
from calendar import monthrange
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from uuid import UUID

from . import adaptation, checkpoints, energy, goal_metrics, monitoring, routes, spaces, store

BASELINE_DAYS = 3
REVIEWS = {"done": "Lo hice", "partial": "Lo hice en parte", "missed": "No lo hice"}


def month_after(day):
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def observation(day):
    now = store.now()
    through = min(date.fromisoformat(store.day_key(day)), now.date())
    cutoff = min(energy.local_timestamp(through, 24), int(now.timestamp() * 1000))
    start = None
    coverage = {}
    qualified = set()
    with closing(store.connect()) as con:
        rows = con.execute("""
            SELECT start_ms, end_ms FROM monitor_samples
            WHERE start_ms < ?
              AND (feed IN ('desktop_apps', 'browser', 'android_apps', 'health_exercise')
                   OR (feed='desktop_idle' AND subject='not-afk'))
            ORDER BY start_ms
        """, (cutoff,))
        for row in rows:
            left, end = row["start_ms"], min(row["end_ms"], cutoff)
            while left < end and len(qualified) < BASELINE_DAYS:
                local_day = datetime.fromtimestamp(left / 1000, store.ZONE).date()
                if start is None:
                    start = local_day
                right = min(end, energy.local_timestamp(local_day, 24))
                previous_end, observed_ms = coverage.get(local_day, (left, 0))
                observed_ms += max(0, right - max(left, previous_end))
                coverage[local_day] = max(right, previous_end), observed_ms
                if observed_ms >= energy.MIN_ACTIVE_MS:
                    qualified.add(local_day)
                left = right
            if len(qualified) == BASELINE_DAYS:
                break

    minimum_date = month_after(start) if start else None
    ready = minimum_date is not None and through >= minimum_date and len(qualified) >= BASELINE_DAYS
    if start is None:
        message = "El mes de conocimiento empieza con el primer registro de actividad de los conectores."
    elif through < minimum_date:
        message = f"El mes de conocimiento se cumple el {minimum_date.isoformat()}."
    elif not ready:
        message = f"Se cumplió el mes. Hacen falta {BASELINE_DAYS} días con actividad registrada."
    else:
        message = f"El mes de conocimiento se cumplió el {minimum_date.isoformat()}."
    return {
        "observation_started": start.isoformat() if start else None,
        "observation_available_from": minimum_date.isoformat() if minimum_date else None,
        "observation_days": len(qualified), "required_days": BASELINE_DAYS,
        "observation_message": message, "ready_to_plan": ready,
    }


def require_observation(progress):
    if not progress["ready_to_plan"]:
        raise ValueError(progress["observation_message"])


def observed_day(day):
    day = store.day_key(day)
    if day > store.now().date().isoformat():
        raise ValueError("Elegí hoy o una fecha anterior para registrar lo que observaste.")
    return day


def save_goal(day, form):
    day = observed_day(day)
    goal_id = str(UUID(form["goal_id"]))
    title = store.clean(form["title"], 240)
    with closing(store.connect()) as con, con:
        con.execute("""
            INSERT INTO goal_intents (id, created_day, title) VALUES (?, ?, ?)
            ON CONFLICT(id) DO NOTHING
        """, (goal_id, day, title))
        saved = con.execute("SELECT title,created_day FROM goal_intents WHERE id=?", (goal_id,)).fetchone()
        if (saved["title"], saved["created_day"]) != (title, day):
            raise ValueError("Ese identificador ya corresponde a otro objetivo.")


def set_archived(goal_id, archived):
    with closing(store.connect()) as con, con:
        if not con.execute("UPDATE goal_intents SET archived=? WHERE id=?", (archived, goal_id)).rowcount:
            raise ValueError("Objetivo inexistente.")


def save_review(day, form):
    day = observed_day(day)
    outcome = form["outcome"]
    if outcome not in REVIEWS:
        raise ValueError("Elegí el resultado del hábito.")
    note = store.clean(form["review"], 400)
    with closing(store.connect()) as con, con:
        if not con.execute("SELECT 1 FROM goal_intents WHERE id=? AND created_day<=? AND archived=0",
                           (form["goal_id"], day)).fetchone():
            raise ValueError("Elegí un objetivo activo para esta fecha.")
        con.execute("""
            INSERT INTO goal_intent_reviews VALUES (?, ?, ?, ?) ON CONFLICT(goal_id, day)
            DO UPDATE SET outcome=excluded.outcome, note=excluded.note
        """, (form["goal_id"], day, outcome, note))


def recurrent_patterns(rows, since, day):
    occurrences = defaultdict(set)
    for row in rows:
        if row["feed"] not in {"desktop_apps", "android_apps", "browser", "health_exercise"}:
            continue
        local = datetime.fromtimestamp(row["start_ms"] / 1000, store.ZONE)
        observed = local.date().isoformat()
        if since <= observed <= day and row["end_ms"] - row["start_ms"] >= 2 * 60_000:
            period = energy.PERIODS[local.hour // energy.HOURS_PER_PERIOD]
            occurrences[(row["feed"], row["subject"], period)].add(observed)
    patterns = [
        {"label": subject, "feed": feed, "period": period, "days": len(dates)}
        for (feed, subject, period), dates in occurrences.items() if len(dates) >= 2
    ]
    patterns.sort(key=lambda item: (-item["days"], item["feed"], item["label"].casefold(), item["period"]))
    return patterns[:8]


def situation(day):
    day = store.day_key(day)
    as_of = date.fromisoformat(day)
    earliest_day = date(1900, 1, 1)
    since = max(earliest_day, as_of - timedelta(days=30)).isoformat()
    energy_since = max(earliest_day, as_of - timedelta(days=13)).isoformat()
    inferred = energy.estimate(energy_since, day)
    with closing(store.connect()) as con:
        goals = [dict(row) for row in con.execute("""
            SELECT id,created_day,title,archived FROM goal_intents WHERE created_day<=? ORDER BY created_day,id
        """, (day,))]
        first_day = date.fromisoformat(min([since, *(goal["created_day"] for goal in goals)]))
        first_day = max(earliest_day, first_day - timedelta(days=7)).isoformat()
        low, upper = monitoring.day_range(since, day)
        earliest = min(low, goal_metrics.last_timestamp(date.fromisoformat(first_day)))
        rows = con.execute("""
            SELECT feed,subject,start_ms,end_ms,amount,observed_ms FROM monitor_samples
            WHERE start_ms<? AND end_ms>?
              AND (feed IN ('android_apps','desktop_apps','health_steps','health_sleep','health_exercise')
                   OR (feed='browser' AND end_ms>?))
        """, (upper, earliest, low)).fetchall()
        apps = sorted({row["subject"] for row in rows if row["feed"] in {"android_apps", "desktop_apps"}})
        points = defaultdict(list)
        for point in checkpoints.checkpoints_for(con, day):
            points[point["goal_id"]].append(point)
        for goal in goals:
            goal.update(goal_metrics.assess(goal, day, first_day, rows, apps))
            recent = con.execute("""
                SELECT day,outcome,note FROM goal_intent_reviews WHERE goal_id=? AND day<=?
                ORDER BY day DESC LIMIT 1
            """, (goal["id"], day)).fetchone()
            goal["review"] = dict(recent) if recent else None
            checkpoints.apply_evidence(goal, points[goal["id"]])
    routines = recurrent_patterns(rows, since, day)
    pending = [goal for goal in goals if not goal["archived"] and not goal["reached"]]
    pending.sort(key=lambda goal: (goal["due"] is None, goal["due"] or "",
                                   not (goal["feed"] or goal.get("checkpoints")),
                                   goal["created_day"], goal["id"]))
    for index, goal in enumerate(pending, start=1):
        goal["priority"] = index
        if goal["due"]:
            reason = f"Fecha indicada: {goal['due']}. Entre fechas iguales, pesan la evidencia y la antigüedad."
        elif goal["feed"] or goal.get("checkpoints"):
            reason = "Hay un indicador disponible. Entre objetivos equivalentes, tiene prioridad el más antiguo."
        else:
            reason = "Falta una señal que permita verificar el resultado. El orden se basa en la antigüedad."
        goal["priority_reason"] = reason
    progress = observation(day)
    has_plan = bool(store.get_plan(day) or store.last_plan_day(day))
    if not progress["ready_to_plan"]:
        phase = "Conocimiento inicial"
    elif not pending and any(goal["reached"] and not goal["archived"] for goal in goals):
        phase = "Objetivos alcanzados"
    elif not pending:
        phase = "Definición de objetivos"
    elif not has_plan:
        phase = "Planificación inicial"
    else:
        phase = "Seguimiento y refinamiento"
    shape = spaces.latest()
    return {"day": day, "phase": phase, **progress, "energy": inferred, "routines": routines,
            "space": {"version": shape["version"], "rooms": len(shape["rooms"]), "objects": len(shape["objects"])},
            "coverage": monitoring.daily_coverage(day), "recurring_arrivals": routes.recurring_arrivals(day),
            "goals": pending + [goal for goal in goals if "priority" not in goal],
            "priority_id": pending[0]["id"] if pending else None}


def propose_plan(day, expected_version):
    data = situation(day)
    require_observation(data)
    if data["priority_id"] is None:
        raise ValueError("Registrá un objetivo pendiente antes de generar un plan.")
    goal = data["goals"][0]
    preferred = data["energy"]["preferred_period"]
    text = goal_metrics.plain(goal["title"])
    if goal["feed"] == "health_steps":
        action, object_types = "Empezar con una caminata corta", {"door"}
    elif goal["feed"] == "health_sleep":
        action, object_types = "Empezar la preparación para dormir", {"bed"}
        preferred = "Noche"
    elif goal["feed"] == "health_exercise":
        action, object_types = "Hacer el primer movimiento del entrenamiento", {"fitness"}
    elif goal["feed"] == "screen":
        action, object_types = "Preparar el bloque de uso de la aplicación", {"desk", "corner_desk", "corner_desk_right", "computer"}
    elif re.search(r"\b(lectura|leer|libros?)\b", text):
        action, object_types = "Abrir el libro y leer la primera línea", {"book", "shelf", "armchair"}
    else:
        action, object_types = "Dedicar dos minutos a un primer paso del objetivo", set()
    layout = spaces.spatial_context()
    rooms = {room["id"]: room["label"] for room in layout["rooms"]}
    places = []
    for obj in layout["objects"]:
        if obj["type"] in object_types and obj["room_ids"]:
            room = next(label for room_id, label in rooms.items() if room_id in obj["room_ids"])
            places.append({"place": room, "setup": f'Dejá {obj["label"]} preparado en {room}.'})
    room = places[0]["place"] if places else None
    cue = "Al comenzar una franja disponible"
    if preferred:
        cue = f"Al comenzar la franja de {preferred.lower()}"
    anchor = next((item for item in data["routines"]
                   if item["period"] == preferred and item["feed"] in {"android_apps", "desktop_apps"}), None)
    if anchor:
        cue = f'Al terminar de usar {anchor["label"][:60]}'
    setup = places[0]["setup"] if places else "Dejá a mano lo necesario para la primera acción."
    if not preferred and not room:
        cue = "Al comenzar el próximo bloque disponible"
    title = goal["title"] if len(goal["title"]) <= 160 else goal["title"][:159].rstrip() + "…"
    initial = {"title": action, "minutes": 2, "goal": title,
               "habit": {"goal_id": goal["id"], "cue": cue, "place": room or "Lugar por identificar en el plano",
                         "setup": setup, "reward": "Marcá el cierre con una pausa breve.", "energy_period": preferred}}
    alternatives = [
        item["period"] for item in data["energy"]["periods"]
        if item["level"] in {"Alta", "Media"} and item["period"] != preferred
    ] if goal["feed"] != "health_sleep" else []
    item, focus = adaptation.decide(day, goal, initial, alternatives, places)
    if data["energy"]["recovery_caution"] and item["habit"]["stage"] == "Ajuste inicial":
        focus = (focus + " Tené en cuenta el descanso de hoy al hacer la prueba.")[:280]
    return store.publish_plan(day, focus, [item], expected_version)
