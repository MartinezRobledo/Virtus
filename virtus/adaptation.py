"""Ajusta una rutina con evidencia de ejecución y progreso del objetivo."""
from contextlib import closing
from datetime import date, timedelta
import json

from . import store

STABILIZATION_DAYS = 7
STABLE_SUCCESSES = 4


def previous_trial(con, goal_id, day):
    candidates = con.execute("""
        SELECT day, focus, item.value FROM plans, json_each(plans.items) AS item
        WHERE day <= ? AND json_extract(item.value, '$.habit.goal_id') = ?
        ORDER BY day DESC, version DESC LIMIT 1
    """, (day, goal_id)).fetchone()
    return (candidates["day"], candidates["focus"], json.loads(candidates["value"])) if candidates else (None, None, None)


def outcomes(con, goal, start, day, minutes):
    records = {row["day"]: row["outcome"] for row in con.execute("""
        SELECT day, outcome FROM goal_intent_reviews
        WHERE goal_id = ? AND day BETWEEN ? AND ?
    """, (goal["id"], start, day))}
    if goal["feed"] == "health_exercise":
        for row in goal["evidence"]:
            if start < row["day"] <= day and row["value"] >= minutes:
                records.setdefault(row["day"], "done")
    return records


def stalled(goal, after):
    if goal["target"] is None or not goal["direction"]:
        return False
    evidence = [row for row in goal["evidence"] if row["day"] > after][-3:]
    if len(evidence) < 3:
        return False
    target, direction = goal["target"], goal["direction"]
    return (all(direction * (row["value"] - target) < 0 for row in evidence)
            and direction * (evidence[-1]["value"] - evidence[0]["value"]) <= 0)


def decide(day, goal, initial, alternatives, places=()):
    with closing(store.connect()) as con:
        prior_day, prior_focus, prior = previous_trial(con, goal["id"], day)
        if prior is None:
            initial["habit"].update(stage="Ajuste inicial", experiment_started=day)
            return initial, "Probá una acción mínima vinculada con el objetivo actual."
        prior_habit = prior["habit"]
        started = prior_habit.get("experiment_started", prior_day)
        window = (date.fromisoformat(day) - timedelta(days=STABILIZATION_DAYS - 1)).isoformat()
        dose = prior["minutes"] or 2
        observed = outcomes(con, goal, max(started, window), day, dose)

    reviewed = prior_habit.get("reviewed_through", "")
    latest = max(observed, default="")
    fresh = {when: outcome for when, outcome in observed.items() if when > reviewed}
    resistance = sum(value != "done" for value in fresh.values())
    regression = sum(value == "done" for value in observed.values()) >= 2 and stalled(goal, started)
    stable = (date.fromisoformat(day) - date.fromisoformat(started)).days >= STABILIZATION_DAYS
    stable = stable and sum(value == "done" for value in observed.values()) >= STABLE_SUCCESSES
    stable = stable and sum(value != "done" for value in observed.values()) <= 1
    item = {**prior, "status": "unknown", "habit": dict(prior_habit)}
    habit = item["habit"]
    previous_stage = habit.get("stage", "Ajuste inicial")

    if (resistance and (previous_stage == "Ajuste inicial" or resistance >= 2)) or regression:
        next_period = next((period for period in alternatives if period != habit.get("energy_period")), None)
        if next_period:
            habit.update(energy_period=next_period, cue=f"Al comenzar la franja de {next_period.lower()}")
        elif resistance:
            habit.pop("energy_period", None)
            habit["cue"] = "En el primer momento en que ya tengas todo preparado"
        new_place = next((place for place in places if place["place"] != habit["place"]), None)
        if new_place:
            habit.update(new_place)
        habit.update(stage="Ajuste inicial", experiment_started=day)
        if resistance:
            item["minutes"] = max(1, dose // 2)
            detail = ("Reducí el inicio a un minuto" if item["minutes"] == 1
                      else f"Reducí el inicio a {item['minutes']} minutos")
            focus = f"{detail} y probá una señal distinta. Hubo dificultades en las últimas pruebas."
        else:
            item["minutes"] = min(120, max(5, dose * 2)) if dose < 120 else dose
            focus = ("La rutina se sostuvo, pero el indicador quedó por debajo del objetivo y dejó de mejorar. "
                     "Volvé a probar el plan con otro horario o duración.")
    elif stable:
        ceiling = max(2, min(120, round(goal["target"]))) if goal["feed"] == "health_exercise" and goal["target"] else 120
        increased = min(ceiling, dose + max(1, round(dose * .10)))
        habit["stage"] = "Mejora gradual"
        if increased > dose:
            item["minutes"] = increased
            habit["experiment_started"] = day
            focus = f"La rutina se repitió con regularidad. Conservá la señal y probá pasar de {dose} a {increased} minutos."
        else:
            focus = "Conservá la duración. La rutina ya alcanzó el esfuerzo previsto para este plan."
    elif prior_day == day and not fresh:
        return item, prior_focus
    else:
        habit["stage"] = previous_stage
        focus = ("Sostené la última duración y observá cómo responde la rutina durante la semana."
                 if previous_stage == "Mejora gradual"
                 else "Repetí la prueba. Todavía estamos aprendiendo qué horario, señal y esfuerzo podés sostener.")
    habit["experiment_started"] = habit.get("experiment_started", started)
    if latest:
        habit["reviewed_through"] = max(latest, reviewed)
    review = goal["review"]
    if review and resistance and review["note"]:
        focus = f"{focus} Última revisión: {review['note'][:100]}"
    return item, focus[:280]
