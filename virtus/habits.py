"""Diagnóstico personal, objetivos medibles y revisiones del hábito."""
import math
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta
from uuid import UUID

from . import monitoring, store

BASELINE_DAYS = 3
PERIODS = {"morning": "Mañana", "afternoon": "Tarde", "evening": "Noche"}
REVIEWS = {"done": "Lo hice", "partial": "Lo hice en parte", "missed": "No lo hice"}


def bounded_integer(value, low, high):
    number = int(value)
    if not low <= number <= high:
        raise ValueError(f"Ingresá un entero entre {low} y {high}.")
    return number


def observed_day(day):
    day = store.day_key(day)
    if day > store.now().date().isoformat():
        raise ValueError("Elegí hoy o una fecha anterior para registrar lo que observaste.")
    return day


def save_checkin(day, form):
    day = observed_day(day)
    energy = [bounded_integer(form[period], 1, 5) if form.get(period) else None for period in PERIODS]
    if all(value is None for value in energy):
        raise ValueError("Registrá tu energía en al menos un momento del día.")
    routine = store.clean(form["routine"], 240)
    environment = store.clean(form["environment"], 360)
    with closing(store.connect()) as con, con:
        con.execute("""
            INSERT INTO checkins VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(day) DO UPDATE SET morning=excluded.morning, afternoon=excluded.afternoon,
                evening=excluded.evening, routine=excluded.routine, environment=excluded.environment
        """, (day, *energy, routine, environment))


def parse_measure(value):
    number = float(value)
    if not math.isfinite(number) or abs(number) > 1_000_000_000:
        raise ValueError("Ingresá una medición finita de hasta mil millones.")
    return number


def save_goal(day, form):
    day = observed_day(day)
    goal_id = str(UUID(form["goal_id"]))
    due = store.day_key(form["due"]) if form.get("due") else None
    if due and due < day:
        raise ValueError("La fecha deseada debe ser igual o posterior a la de inicio.")
    baseline, target = (parse_measure(form[field]) for field in ("baseline", "target"))
    if baseline == target:
        raise ValueError("Elegí una meta distinta de tu medición inicial.")
    lengths = {"title": 100, "reason": 240, "unit": 32, "criterion": 240,
               "cue": 90, "place": 90, "habit_action": 100, "setup": 220, "reward": 120}
    values = {field: store.clean(form[field], limit) for field, limit in lengths.items()}
    priority = bounded_integer(form["importance"], 1, 5)
    with closing(store.connect()) as con, con:
        con.execute("""
            INSERT INTO goals (id, created_day, title, reason, importance, due, unit, baseline, target,
                criterion, cue, place, action, setup, reward)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO NOTHING
        """, (goal_id, day, values["title"], values["reason"], priority, due, values["unit"], baseline,
              target, *(values[field] for field in ("criterion", "cue", "place", "habit_action", "setup", "reward"))))


def set_archived(goal_id, archived):
    with closing(store.connect()) as con, con:
        if not con.execute("UPDATE goals SET archived=? WHERE id=?", (archived, goal_id)).rowcount:
            raise ValueError("Objetivo inexistente.")


def set_priority(day, form):
    priority = bounded_integer(form["importance"], 1, 5)
    due = store.day_key(form["due"]) if form.get("due") else None
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        require_goal(con, form["goal_id"], day)
        goal = con.execute("SELECT created_day FROM goals WHERE id=?", (form["goal_id"],)).fetchone()
        if due and due < goal["created_day"]:
            raise ValueError("La fecha deseada debe ser igual o posterior a la de inicio.")
        con.execute("UPDATE goals SET importance=?, due=? WHERE id=?", (priority, due, form["goal_id"]))


def save_evidence(day, form):
    day = observed_day(day)
    value = parse_measure(form["value"])
    note = store.clean(form["evidence"], 500)
    with closing(store.connect()) as con, con:
        require_goal(con, form["goal_id"], day)
        con.execute("""
            INSERT INTO goal_evidence VALUES (?, ?, ?, ?) ON CONFLICT(goal_id, day)
            DO UPDATE SET value=excluded.value, note=excluded.note
        """, (form["goal_id"], day, value, note))


def save_review(day, form):
    day = observed_day(day)
    outcome = form["outcome"]
    if outcome not in REVIEWS:
        raise ValueError("Elegí el resultado del hábito.")
    note = store.clean(form["review"], 400)
    with closing(store.connect()) as con, con:
        require_goal(con, form["goal_id"], day)
        con.execute("""
            INSERT INTO habit_reviews VALUES (?, ?, ?, ?) ON CONFLICT(goal_id, day)
            DO UPDATE SET outcome=excluded.outcome, note=excluded.note
        """, (form["goal_id"], day, outcome, note))


def require_goal(con, goal_id, day):
    if not con.execute("SELECT 1 FROM goals WHERE id=? AND created_day<=? AND archived=0",
                       (goal_id, day)).fetchone():
        raise ValueError("Elegí un objetivo activo para esta fecha.")


def progress(goal, rows, day):
    direction = 1 if goal["target"] > goal["baseline"] else -1
    current = rows[-1]["value"] if rows else goal["baseline"]
    reached = next((dict(row) for row in rows if direction * (row["value"] - goal["target"]) >= 0), None)
    estimate = None
    estimate_reason = "Hace falta evidencia medida en dos fechas distintas."
    if reached:
        estimate_reason = "El valor registrado alcanzó la meta."
    elif len(rows) >= 2:
        first, latest = rows[0], rows[-1]
        elapsed = (date.fromisoformat(latest["day"]) - date.fromisoformat(first["day"])).days
        rate = direction * (latest["value"] - first["value"]) / elapsed
        estimate_reason = "El ritmo observado todavía no se acerca a la meta."
        if rate > 0:
            remaining_days = direction * (goal["target"] - current) / rate
            last_day = date.fromisoformat(latest["day"])
            estimate_reason = "El ritmo medido proyecta una fecha demasiado lejana para calcularla."
            if 0 < remaining_days <= (date.max - last_day).days:
                days = math.ceil(remaining_days)
                estimate = (last_day + timedelta(days=days)).isoformat()
                estimate_reason = f"Proyección desde {latest['day']} con un ritmo observado de {rate:.3g} {goal['unit']} por día."
                if estimate < day:
                    estimate = None
                    estimate_reason = "La proyección quedó atrás. Registrá una medición más reciente."
    return {"current": current, "reached": reached, "estimate": estimate, "estimate_reason": estimate_reason,
            "latest_evidence": dict(rows[-1]) if rows else None}


def situation(day):
    day = store.day_key(day)
    since = max(date(1900, 1, 1), date.fromisoformat(day) - timedelta(days=13)).isoformat()
    with closing(store.connect()) as con:
        checkins = [dict(row) for row in con.execute("SELECT * FROM checkins WHERE day<=? ORDER BY day DESC", (day,))]
        goals = [dict(row) for row in con.execute("""
            SELECT * FROM goals WHERE created_day<=? ORDER BY importance DESC, due IS NULL, due, created_day, id
        """, (day,))]
        for goal in goals:
            observed = con.execute("SELECT day,value,note FROM goal_evidence WHERE goal_id=? AND day<=? ORDER BY day",
                                   (goal["id"], day)).fetchall()
            goal.update(progress(goal, observed, day))
            review = con.execute("SELECT day,outcome,note FROM habit_reviews WHERE goal_id=? AND day<=? ORDER BY day DESC LIMIT 1",
                                 (goal["id"], day)).fetchone()
            goal["review"] = dict(review) if review else None
    recent = [item for item in checkins if item["day"] >= since]
    energy = {}
    for period in PERIODS:
        ratings = [item[period] for item in recent if item[period] is not None]
        if ratings:
            energy[period] = round(sum(ratings) / len(ratings), 1)
    routines = Counter(item["routine"].strip().casefold() for item in recent)
    repeated = [{"routine": routine, "days": days} for routine, days in routines.most_common() if days >= 2][:5]
    low, end = monitoring.day_range(since, day)
    with closing(store.connect()) as con:
        apps = con.execute("""
            SELECT subject, start_ms FROM monitor_samples
            WHERE feed IN ('desktop_apps', 'android_apps') AND start_ms>=? AND start_ms<?
        """, (low, end)).fetchall()
    active_days = {}
    for app in apps:
        from_day = datetime.fromtimestamp(app["start_ms"] / 1000, store.ZONE).date().isoformat()
        active_days.setdefault(app["subject"], set()).add(from_day)
    signals = [{"app": app, "days": len(days)} for app, days in active_days.items() if len(days) >= 2]
    signals.sort(key=lambda item: (-item["days"], item["app"].casefold()))
    priorities = [goal for goal in goals if not goal["archived"] and not goal["reached"]]
    if len(checkins) < BASELINE_DAYS:
        phase = "Conocimiento inicial"
    elif not priorities and any(goal["reached"] and not goal["archived"] for goal in goals):
        phase = "Objetivos alcanzados"
    elif not priorities:
        phase = "Definición de objetivos"
    elif not (store.get_plan(day) or store.last_plan_day(day)):
        phase = "Planificación inicial"
    else:
        phase = "Seguimiento y refinamiento"
    return {"day": day, "phase": phase, "checkins": len(checkins), "required_days": BASELINE_DAYS,
            "today": checkins[0] if checkins and checkins[0]["day"] == day else None,
            "recent_checkins": recent, "energy": energy, "routines": repeated, "signals": signals[:5],
            "goals": goals, "priority_id": priorities[0]["id"] if priorities else None}


def propose_plan(day, expected_version):
    data = situation(day)
    if data["checkins"] < BASELINE_DAYS:
        raise ValueError(f"Completá {BASELINE_DAYS} días de observación para generar el plan inicial.")
    selected = next((goal for goal in data["goals"] if goal["id"] == data["priority_id"]), None)
    if selected is None:
        raise ValueError("Registrá un objetivo medible activo antes de generar un plan.")
    review = selected["review"]
    minutes = 1 if review and review["outcome"] in {"partial", "missed"} else 2
    preferred = max(data["energy"], key=data["energy"].get) if data["energy"] else None
    environment = data["recent_checkins"][0]["environment"][:140] if data["recent_checkins"] else ""
    focus = "Probá un inicio de dos minutos al terminar tu rutina."
    if environment:
        focus += f" Entorno observado: {environment}"
    if review:
        detail = "Reducí el inicio a un minuto y revisá el obstáculo." if minutes == 1 else "Repetí lo que funcionó."
        focus = f"{detail} Última revisión: {review['note'][:175]}"
    item = {"title": selected["action"], "minutes": minutes, "goal": selected["title"],
            "habit": {"goal_id": selected["id"], "cue": selected["cue"], "place": selected["place"], "setup": selected["setup"],
                      "reward": selected["reward"], "energy_period": PERIODS.get(preferred)}}
    return store.publish_plan(day, focus, [item], expected_version)
