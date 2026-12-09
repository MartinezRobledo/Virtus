"""Diagnóstico a partir de los conectores y planificación de objetivos."""
import re
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from uuid import UUID

from . import energy, goal_metrics, monitoring, spaces, store

BASELINE_DAYS = 3
REVIEWS = {"done": "Lo hice", "partial": "Lo hice en parte", "missed": "No lo hice"}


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
    since = max(date(1900, 1, 1), date.fromisoformat(day) - timedelta(days=13)).isoformat()
    inferred = energy.estimate(since, day)
    with closing(store.connect()) as con:
        goals = [dict(row) for row in con.execute("""
            SELECT id,created_day,title,archived FROM goal_intents WHERE created_day<=? ORDER BY created_day,id
        """, (day,))]
        first_day = date.fromisoformat(min([since, *(goal["created_day"] for goal in goals)]))
        first_day = max(date(1900, 1, 1), first_day - timedelta(days=7)).isoformat()
        low, upper = monitoring.day_range(since, day)
        earliest = min(low, goal_metrics.last_timestamp(date.fromisoformat(first_day)))
        rows = con.execute("""
            SELECT feed,subject,start_ms,end_ms,amount,observed_ms FROM monitor_samples
            WHERE start_ms<? AND end_ms>?
              AND (feed IN ('android_apps','desktop_apps','health_steps','health_sleep','health_exercise')
                   OR (feed='browser' AND end_ms>?))
        """, (upper, earliest, low)).fetchall()
        apps = sorted({row["subject"] for row in rows if row["feed"] in {"android_apps", "desktop_apps"}})
        for goal in goals:
            goal.update(goal_metrics.assess(goal, day, first_day, rows, apps))
            recent = con.execute("""
                SELECT day,outcome,note FROM goal_intent_reviews WHERE goal_id=? AND day<=?
                ORDER BY day DESC LIMIT 1
            """, (goal["id"], day)).fetchone()
            goal["review"] = dict(recent) if recent else None
    routines = recurrent_patterns(rows, since, day)
    pending = [goal for goal in goals if not goal["archived"] and not goal["reached"]]
    pending.sort(key=lambda goal: (goal["due"] is None, goal["due"] or "", goal["feed"] is None,
                                   goal["created_day"], goal["id"]))
    for index, goal in enumerate(pending, start=1):
        goal["priority"] = index
    baseline = len(inferred["observed_dates"])
    has_plan = bool(store.get_plan(day) or store.last_plan_day(day))
    ready = baseline >= BASELINE_DAYS or has_plan
    if not ready:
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
    return {"day": day, "phase": phase, "required_days": BASELINE_DAYS,
            "observation_days": baseline, "ready_to_plan": ready, "energy": inferred, "routines": routines,
            "space": {"version": shape["version"], "rooms": len(shape["rooms"]), "objects": len(shape["objects"])},
            "goals": pending + [goal for goal in goals if "priority" not in goal],
            "priority_id": pending[0]["id"] if pending else None}


def propose_plan(day, expected_version):
    data = situation(day)
    if not data["ready_to_plan"]:
        raise ValueError(f"Hacen falta {BASELINE_DAYS} días con actividad observada para generar el plan inicial.")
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
        action, object_types = "Abrir el libro y leer la primera línea", {"book", "shelf"}
    else:
        action, object_types = "Dedicar dos minutos a un primer paso del objetivo", set()
    layout = spaces.spatial_context()
    chosen = next((item for item in layout["objects"] if item["type"] in object_types and item["room_ids"]), None)
    room = next((room["label"] for room in layout["rooms"] if chosen and room["id"] in chosen["room_ids"]), None)
    cue = "Al comenzar una franja disponible"
    if preferred:
        cue = f"Al comenzar la franja de {preferred.lower()}"
    anchor = next((item for item in data["routines"]
                   if item["period"] == preferred and item["feed"] in {"android_apps", "desktop_apps"}), None)
    if anchor:
        cue = f'Al terminar de usar {anchor["label"][:60]}'
    setup = f"Dejá {chosen['label']} preparado en {room}." if chosen else "Dejá a mano lo necesario para la primera acción."
    if not preferred and not room:
        cue = "Al comenzar el próximo bloque disponible"
    review = goal["review"]
    minutes = 1 if review and review["outcome"] in {"partial", "missed"} else 2
    focus = "Probá una acción mínima vinculada con el objetivo actual."
    if review:
        detail = "Reducí el inicio a un minuto." if minutes == 1 else "Repetí lo que funcionó."
        focus = f"{detail} Última revisión: {review['note'][:175]}"
    title = goal["title"] if len(goal["title"]) <= 160 else goal["title"][:159].rstrip() + "…"
    item = {"title": action, "minutes": minutes, "goal": title,
            "habit": {"goal_id": goal["id"], "cue": cue, "place": room or "Lugar por identificar en el plano",
                      "setup": setup, "reward": "Marcá el cierre con una pausa breve.", "energy_period": preferred}}
    return store.publish_plan(day, focus, [item], expected_version)
