"""Hitos de objetivos con evidencias de aprendizaje, medición y autoevaluación."""
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
import json
from math import isfinite
from statistics import median

from . import energy, goal_metrics, monitoring, store

KINDS = {
    "learning": "Aprendizaje",
    "physical": "Condición física",
    "money": "Finanzas",
    "subjective": "Desarrollo personal",
}
REPORTS = {
    "met": "Alcancé este hito",
    "progress": "Estoy avanzando",
    "not_met": "Todavía no lo alcanzé",
}
METRICS = {
    "health_steps": ("Pasos", "pasos"),
    "health_exercise": ("Entrenamiento", "min"),
    "health_sleep": ("Sueño", "min"),
    "health_resting_heart": ("Pulso en reposo", "lpm"),
    "health_hrv": ("Variabilidad cardíaca", "ms"),
}
LABELS = {
    "scheduled": "Programado", "pending": "Por hacer", "overdue": "Vencido",
    "in_review": "Esperando revisión", "revision": "Podés volver a intentarlo",
    "inconclusive": "Evidencia insuficiente", "needs_measurement": "Esperando mediciones",
    "progress": "En progreso", "not_met": "Pendiente de alcanzar", "verified": "Hito validado",
}


def stamp():
    return store.now().isoformat(timespec="seconds")


def create(checkpoint_id, goal_id, kind, title, prompt, opens, due, final=False,
           criteria=None, pass_score=None, metric=None):
    checkpoint_id = store.clean(checkpoint_id, 100)
    opens, due = store.day_key(opens), store.day_key(due)
    if kind not in KINDS or opens > due:
        raise ValueError("Revisá el tipo y el intervalo del checkpoint.")
    fields = {}
    if kind == "learning":
        if not isinstance(criteria, list) or not 1 <= len(criteria) <= 10 or metric is not None:
            raise ValueError("Una evaluación necesita entre uno y diez criterios de corrección.")
        fields["criteria"] = [store.clean(item, 360) for item in criteria]
        fields["pass_score"] = 70 if pass_score is None else pass_score
        if type(fields["pass_score"]) is not int or not 1 <= fields["pass_score"] <= 100:
            raise ValueError("La nota mínima debe estar entre 1 y 100.")
    elif kind == "physical":
        if not isinstance(metric, dict) or criteria or pass_score is not None:
            raise ValueError("El checkpoint físico necesita una medición.")
        feed, target = metric.get("feed"), metric.get("target")
        direction = metric.get("direction", "at_least")
        days = metric.get("days", 1)
        subject = metric.get("subject")
        if (feed not in METRICS or type(target) not in (int, float) or not 0 <= target <= 100_000_000
                or not isfinite(target) or direction not in {"at_least", "at_most"}
                or type(days) is not int or not 1 <= days <= 30 or subject and feed != "health_exercise"):
            raise ValueError("Medición física inválida.")
        if (date.fromisoformat(due) - date.fromisoformat(opens)).days + 1 < days:
            raise ValueError("El checkpoint necesita un intervalo que cubra los días consecutivos pedidos.")
        fields = {"feed": feed, "target": target, "direction": direction,
                  "days": days, "subject": store.clean(subject, 120) if subject else None}
    elif criteria or pass_score is not None or metric is not None:
        raise ValueError("Este checkpoint se evalúa con la respuesta del usuario.")
    record = {"goal_id": goal_id, "kind": kind, "title": store.clean(title, 160), "prompt": store.clean(prompt, 5000),
              "opens": opens, "due": due, "spec": json.dumps(fields, ensure_ascii=False), "final": int(final)}
    columns = ("goal_id", "kind", "title", "prompt", "opens", "due", "spec", "final")
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        existing = con.execute("SELECT * FROM checkpoints WHERE id=?", (checkpoint_id,)).fetchone()
        if existing:
            if any(existing[key] != record[key] for key in columns):
                raise ValueError("Ese identificador ya corresponde a otro checkpoint.")
            return decode(existing)
        goal = con.execute("SELECT created_day, archived FROM goal_intents WHERE id=?", (goal_id,)).fetchone()
        if not goal or goal["archived"] or opens < goal["created_day"]:
            raise ValueError("Elegí un objetivo activo y una apertura posterior o igual a su creación.")
        last = con.execute("""
            SELECT MAX(due) AS last_due, MAX(final) AS has_final FROM checkpoints WHERE goal_id=?
        """, (goal_id,)).fetchone()
        if last["has_final"] or (final and last["last_due"] and due < last["last_due"]):
            raise ValueError("Creá el checkpoint final después de los demás y con la última fecha del trayecto.")
        con.execute("INSERT INTO checkpoints VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (checkpoint_id, *(record[key] for key in columns), stamp()))
        return decode(con.execute("SELECT * FROM checkpoints WHERE id=?", (checkpoint_id,)).fetchone())


def decode(row):
    value = dict(row)
    value["spec"] = json.loads(value["spec"])
    value["final"] = bool(value["final"])
    return value


def submit(attempt_id, checkpoint_id, body="", report=None):
    attempt_id = store.clean(attempt_id, 100)
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        point = con.execute("""
            SELECT c.*, g.archived FROM checkpoints c JOIN goal_intents g ON g.id=c.goal_id WHERE c.id=?
        """, (checkpoint_id,)).fetchone()
        if not point or point["kind"] == "physical":
            raise ValueError("Este checkpoint se evalúa mediante mediciones o no existe.")
        money = point["kind"] == "money"
        subjective_final = point["kind"] == "subjective" and point["final"]
        needs_report = money or subjective_final
        if (needs_report and report not in REPORTS) or (not needs_report and report is not None):
            raise ValueError("El estado de avance debe corresponder al tipo de checkpoint.")
        body = body.strip()
        if not money or body:
            body = store.clean(body, 8000)
        existing = con.execute("SELECT * FROM checkpoint_attempts WHERE id=?", (attempt_id,)).fetchone()
        if existing:
            if (existing["checkpoint_id"], existing["body"], existing["report"]) != (checkpoint_id, body, report):
                raise ValueError("Ese identificador ya corresponde a otra respuesta.")
            return dict(existing)
        if point["archived"] or point["opens"] > store.now().date().isoformat():
            raise ValueError("El checkpoint todavía no está disponible.")
        latest = con.execute("""
            SELECT verdict, report FROM checkpoint_attempts WHERE checkpoint_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1
        """, (checkpoint_id,)).fetchone()
        if latest and (latest["verdict"] == "pass" or
                       (latest["verdict"] == "coherent" and (not subjective_final or latest["report"] == "met"))):
            raise ValueError("El checkpoint ya quedó validado.")
        if latest and not money and latest["verdict"] is None:
            raise ValueError("La respuesta anterior sigue pendiente de revisión.")
        con.execute("""
            INSERT INTO checkpoint_attempts(id, checkpoint_id, body, report, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (attempt_id, checkpoint_id, body, report, stamp()))
        return dict(con.execute("SELECT * FROM checkpoint_attempts WHERE id=?", (attempt_id,)).fetchone())


def review(attempt_id, feedback, score=None, coherence=None):
    feedback = store.clean(feedback, 5000)
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("""
            SELECT a.*, c.kind, c.spec FROM checkpoint_attempts a
            JOIN checkpoints c ON c.id=a.checkpoint_id WHERE a.id=?
        """, (attempt_id,)).fetchone()
        if not row or row["kind"] not in {"learning", "subjective"}:
            raise ValueError("Elegí una evaluación o reflexión pendiente de revisar.")
        if row["kind"] == "learning":
            if type(score) is not int or not 0 <= score <= 100 or coherence is not None:
                raise ValueError("La corrección necesita una nota de 0 a 100.")
            verdict = "pass" if score >= json.loads(row["spec"])["pass_score"] else "revision"
        else:
            if score is not None or coherence not in {"coherent", "inconclusive", "inconsistent"}:
                raise ValueError("Revisá la coherencia sin asignar una nota a una experiencia subjetiva.")
            verdict = coherence
        if row["reviewed_at"] and (row["verdict"], row["score"], row["feedback"]) != (verdict, score, feedback):
            raise ValueError("Este intento ya tiene una corrección guardada.")
        if not row["reviewed_at"]:
            con.execute("""
                UPDATE checkpoint_attempts SET verdict=?, score=?, feedback=?, reviewed_at=? WHERE id=?
            """, (verdict, score, feedback, stamp(), attempt_id))
        return dict(con.execute("SELECT * FROM checkpoint_attempts WHERE id=?", (attempt_id,)).fetchone())


def physical_evidence(con, point, day):
    spec = point["spec"]
    through = min(day, (store.now().date() - timedelta(days=1)).isoformat())
    if through < point["opens"]:
        return [], None
    low = goal_metrics.last_timestamp(date.fromisoformat(point["opens"]))
    high = goal_metrics.last_timestamp(date.fromisoformat(through) + timedelta(days=1))
    readings = con.execute("""
        SELECT start_ms, end_ms, subject, amount, observed_ms, device, feed FROM monitor_samples
        WHERE feed=? AND end_ms>? AND start_ms<? ORDER BY end_ms
    """, (spec["feed"], low, high)).fetchall()
    start, end = date.fromisoformat(point["opens"]), date.fromisoformat(through)
    if spec["feed"] in {"health_steps", "health_exercise"}:
        days = goal_metrics.daily_values(readings, spec["feed"], spec["subject"], start, end)
    else:
        groups = defaultdict(lambda: defaultdict(list))
        for sample in readings:
            local = datetime.fromtimestamp(sample["end_ms"] / 1000, store.ZONE).date()
            if start <= local <= end and sample["end_ms"] < high:
                groups[local][(sample["device"], sample["subject"])].append(sample)
        days = []
        for local, origins in sorted(groups.items()):
            samples = max(origins.values(), key=lambda group: group[-1]["end_ms"])
            value = (energy.covered_ms((r["start_ms"], r["end_ms"]) for r in samples) / 60000
                     if spec["feed"] == "health_sleep" else median(r["amount"] for r in samples))
            days.append((local, round(value, 1)))
    selected = []
    for local, value in days:
        passes = value >= spec["target"] if spec["direction"] == "at_least" else value <= spec["target"]
        if not passes:
            selected = []
            continue
        if selected and local - selected[-1][0] != timedelta(days=1):
            selected = []
        selected.append((local, value))
        if len(selected) >= spec["days"]:
            return [{"day": date_.isoformat(), "value": value_} for date_, value_ in selected], local.isoformat()
    return [{"day": local.isoformat(), "value": value} for local, value in days[-7:]], None


def checkpoints_for(con, day, goal_id=None):
    rows = con.execute("""
        SELECT c.*, g.title AS goal_title, g.archived FROM checkpoints c
        JOIN goal_intents g ON g.id=c.goal_id
        WHERE substr(c.created_at,1,10)<=? AND (? IS NULL OR c.goal_id=?)
        ORDER BY c.due, c.created_at, c.rowid
    """, (day, goal_id, goal_id)).fetchall()
    output = []
    for row in rows:
        point = decode(row)
        point.update(status="scheduled" if point["opens"] > day else "overdue" if point["due"] < day else "pending",
                     validated_day=None, attempt=None, evidence=[])
        if point["kind"] == "physical" and point["opens"] <= day:
            point["evidence"], point["validated_day"] = physical_evidence(con, point, day)
            point["status"] = ("verified" if point["validated_day"] else "needs_measurement"
                               if point["due"] >= day or not point["evidence"] else "not_met")
        elif point["kind"] != "physical":
            latest = con.execute("""
                SELECT * FROM checkpoint_attempts WHERE checkpoint_id=? AND substr(created_at,1,10)<=?
                ORDER BY created_at DESC, rowid DESC LIMIT 1
            """, (point["id"], day)).fetchone()
            if latest:
                attempt = dict(latest)
                if attempt["reviewed_at"] and attempt["reviewed_at"][:10] > day:
                    attempt.update(verdict=None, score=None, feedback=None, reviewed_at=None)
                point["attempt"] = attempt
                verdict = attempt["verdict"]
                if point["kind"] == "money":
                    point["status"] = "verified" if attempt["report"] == "met" else attempt["report"]
                    if point["status"] == "verified":
                        point["validated_day"] = attempt["created_at"][:10]
                elif verdict == "coherent" and point["final"] and attempt["report"] != "met":
                    point["status"] = attempt["report"]
                elif verdict in {"pass", "coherent"}:
                    point.update(status="verified", validated_day=attempt["reviewed_at"][:10])
                else:
                    point["status"] = ("inconclusive" if verdict == "inconclusive" else "revision"
                                       if verdict else "in_review")
        output.append(point)
    return output


def list_checkpoints(day, goal_id=None):
    day = min(store.day_key(day), store.now().date().isoformat())
    with closing(store.connect()) as con:
        return checkpoints_for(con, day, goal_id)


def attempts_for(checkpoint_id):
    with closing(store.connect()) as con:
        rows = con.execute("""
            SELECT * FROM checkpoint_attempts WHERE checkpoint_id=? ORDER BY created_at DESC, rowid DESC
        """, (checkpoint_id,)).fetchall()
    return [dict(row) for row in rows]


def apply_evidence(goal, points):
    if not points:
        return
    verified = sum(point["status"] == "verified" for point in points)
    final = next((point for point in points if point["final"]), None)
    next_point = next((p for p in points if p["status"] != "verified"), None)
    goal["checkpoints"] = {"total": len(points), "verified": verified, "has_final": final is not None,
                           "next": ({key: next_point[key] for key in ("id", "title", "kind", "status", "due")}
                                    if next_point else None)}
    if final:
        reached = max(point["validated_day"] for point in points) if verified == len(points) else None
        provenance = "autoinforme" if final["kind"] == "money" else "coherencia de la reflexión"
        if final["kind"] in {"learning", "physical"}:
            provenance = "evaluaciones corregidas" if final["kind"] == "learning" else "mediciones del conector"
        goal.update(reached=reached, estimate=None, estimate_basis=None,
                    status="Alcanzado" if reached else f"Checkpoints validados · {verified}/{len(points)}",
                    criterion=f"Validar el checkpoint final y los hitos del trayecto. Evidencia final por {provenance}.")
    elif not goal["feed"]:
        goal.update(status=f"Checkpoints validados · {verified}/{len(points)}",
                    criterion="Los checkpoints publicados verifican avances. El checkpoint final definirá cuándo alcanzaste el objetivo.")
