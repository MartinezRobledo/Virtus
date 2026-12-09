"""Ficha RPG, descubrimiento de atributos y referencias verificables."""
from contextlib import closing
from datetime import date, datetime, timedelta
import json
import re

from . import checkpoints, monitoring, pixel_art, routes, store

XP_PER_CHECKPOINT = 25
XP_PER_LEVEL = 100
SHAPES = {"athlete": "Alas de impulso", "scholar": "Alas de constelación",
          "creator": "Alas de prisma", "explorer": "Alas de senda", "hybrid": "Alas de cruce"}
PALETTES = ("forest", "amber", "aqua", "violet")
STAT_KINDS = {"skill": "Habilidad", "state": "Estado actual", "interest": "Interés"}
HEALTH = set(checkpoints.METRICS) | {"health_heart"}
FEED_UNITS = {key: unit for key, (_, unit) in checkpoints.METRICS.items()} | {"health_heart": "lpm"}


def catalog(con, day, checkpoints_for_day):
    catalog = {}
    for row in con.execute("SELECT * FROM goal_intents WHERE created_day<=? ORDER BY created_day DESC", (day,)):
        item = dict(row)
        catalog[f'goal:{item["id"]}'] = {"kind": "goal", "day": item["created_day"], "title": item["title"]}
    for point in checkpoints_for_day:
        if point["status"] != "verified":
            continue
        grade = point["attempt"]["score"] if point["attempt"] else None
        catalog[f'checkpoint:{point["id"]}'] = {
            "kind": "checkpoint", "day": point["validated_day"], "title": point["title"],
            "goal_id": point["goal_id"], "detail": point["goal_title"],
            "value": grade, "unit": "/100" if grade is not None else None, "checkpoint_kind": point["kind"],
        }

    start = max(date(1900, 1, 1), date.fromisoformat(day) - timedelta(days=29)).isoformat()
    low, high = monitoring.day_range(start, day)
    high = min(high, monitoring.millis())
    readings = con.execute("""
        SELECT m.*, d.name FROM monitor_samples m JOIN monitor_devices d ON d.id=m.device
        WHERE m.start_ms<? AND m.end_ms>? AND m.feed LIKE 'health_%'
        ORDER BY m.end_ms DESC
    """, (high, low)).fetchall()
    for item in readings:
        feed = item["feed"]
        if feed not in HEALTH or item["end_ms"] > high:
            continue
        units = FEED_UNITS[feed]
        if feed == "health_steps":
            start_day = datetime.fromtimestamp(item["start_ms"] / 1000, store.ZONE).date()
            if (item["start_ms"], item["end_ms"]) != monitoring.day_range(start_day.isoformat(), start_day.isoformat()):
                continue
        measured_at = item["end_ms"] - (1 if feed == "health_steps" else 0)
        time = datetime.fromtimestamp(measured_at / 1000, store.ZONE)
        value = (round((item["end_ms"] - item["start_ms"]) / 60000, 1)
                 if units == "min" else item["amount"])
        title = monitoring.FEEDS[feed][0].split(" · ", 1)[1]
        catalog[f'sample:{item["device"]}:{feed}:{item["event_key"]}'] = {
            "kind": "measurement", "day": time.date().isoformat(), "title": title,
            "detail": f'{item["name"]} · {item["subject"]}',
            "value": value, "unit": units, "feed": feed,
        }

    for item in con.execute("""
        SELECT * FROM exercise_routes WHERE end_ms BETWEEN ? AND ? ORDER BY end_ms DESC
    """, (low, high)):
        points = json.loads(item["points"])
        duration = (item["end_ms"] - item["start_ms"]) / 3_600_000
        km = routes.distance(points)
        if duration > 0 and km > 0:
            time = datetime.fromtimestamp(item["end_ms"] / 1000, store.ZONE)
            catalog[f'route:{item["device"]}:{item["route_key"]}'] = {
                "kind": "measurement", "day": time.date().isoformat(), "title": "Velocidad media del recorrido",
                "detail": item["title"], "value": round(km / duration, 1), "unit": "km/h", "feed": "route",
            }

    for row in con.execute("""
        SELECT id, day, body, source FROM entries WHERE kind='context' AND day BETWEEN ? AND ?
        ORDER BY day DESC, created_at DESC LIMIT 30
    """, (start, day)):
        catalog[f'context:{row["id"]}'] = {"kind": "context", "day": row["day"], "title": "Nota de contexto",
                                         "detail": row["body"], "origin": row["source"]}
    for row in con.execute("""
        SELECT r.id, r.created_at, r.body, p.body AS question FROM agent_messages r
        JOIN agent_messages p ON p.id=r.reply_to WHERE r.author='user' AND substr(r.created_at,1,10)<=?
        ORDER BY r.created_at DESC LIMIT 30
    """, (day,)):
        catalog[f'reply:{row["id"]}'] = {"kind": "dialogue", "day": row["created_at"][:10],
                                        "title": "Tu respuesta en la bandeja", "question": row["question"],
                                        "detail": row["body"]}
    return catalog


def evidence(day, limit=80):
    day = min(store.day_key(day), store.now().date().isoformat())
    if not 1 <= limit <= 150:
        raise ValueError("Usá un límite entre 1 y 150.")
    with closing(store.connect()) as con:
        points = checkpoints.checkpoints_for(con, day)
        signals = catalog(con, day, points)
    groups = {}
    for key, value in sorted(signals.items(), key=lambda item: item[1]["day"], reverse=True):
        channel = value.get("feed", value["kind"])
        bucket = groups.setdefault(channel, [])
        if len(bucket) < limit:
            bucket.append({"id": key, **value})
    # Intercalá canales para que una colección densa de pulso no tape las otras señales.
    interleaved = [bucket[offset] for offset in range(limit) for bucket in groups.values() if offset < len(bucket)]
    return {"day": day, "evidence": interleaved[:limit]}


def clean_stat(stat, signals):
    key = stat["key"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", key) or stat["kind"] not in STAT_KINDS:
        raise ValueError("Cada estadística necesita una clave estable y un tipo válido.")
    refs = stat["evidence_ids"]
    if not 1 <= len(refs) <= 8 or len(set(refs)) != len(refs) or any(ref not in signals for ref in refs):
        raise ValueError("Cada estadística necesita referencias de evidencia válidas y distintas.")
    reading = stat.get("reading_id")
    if reading and (reading not in refs or signals[reading].get("value") is None or stat["kind"] == "interest"):
        raise ValueError("El valor de una estadística requiere una medición o una evaluación asociada.")
    assessment = stat.get("assessment")
    if assessment and (reading or all(signals[reference]["kind"] == "goal" for reference in refs)):
        raise ValueError("Una interpretación cualitativa necesita evidencia además del objetivo declarado.")
    return {"key": key, "name": store.clean(stat["name"], 65), "kind": stat["kind"],
            "summary": store.clean(stat["summary"], 500), "evidence_ids": refs, "reading_id": reading,
            "assessment": store.clean(assessment, 80) if assessment else None}


def stage(shape, chosen):
    grounded = [item for item in chosen if item["kind"] in {"checkpoint", "measurement", "dialogue"}]
    days = {item["day"] for item in grounded}
    if shape != "caterpillar" and not grounded:
        raise ValueError("La primera transformación requiere datos observados o una respuesta del usuario.")
    if shape not in {"caterpillar", "cocoon"} and len(days) < 2:
        raise ValueError("Una forma especializada necesita evidencia de al menos dos días distintos.")


def publish(event_id, title, summary, avatar, stats):
    event_id = store.clean(event_id, 100)
    shape, palette = avatar["shape"], avatar["palette"]
    if shape not in {"caterpillar", "custom"} or palette not in PALETTES:
        raise ValueError("Forma o paleta del personaje inválida.")
    if not 1 <= len(stats) <= 8 or len({stat["key"] for stat in stats}) != len(stats):
        raise ValueError("Publicá de una a ocho estadísticas con claves distintas.")
    portrait = {"title": store.clean(title, 80), "summary": store.clean(summary, 1200),
                "avatar": {"shape": shape, "palette": "forest" if shape == "caterpillar" else palette,
                           "reason": store.clean(avatar["reason"], 420)}}
    if shape == "custom":
        portrait["avatar"].update(name=store.clean(avatar.get("name") or "", 65),
                                  sprite=pixel_art.validate_sprite(avatar.get("sprite")))
    elif avatar.get("name") or avatar.get("sprite"):
        raise ValueError("La oruga inicial tiene su dibujo común.")
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        previous = con.execute("SELECT * FROM character_snapshots WHERE id=?", (event_id,)).fetchone()
        day = store.now().date().isoformat()
        if previous:
            saved = json.loads(previous["payload"])
            for item in saved["stats"]:
                item.setdefault("assessment", None)
            known = saved["evidence"]
        else:
            points = checkpoints.checkpoints_for(con, day)
            known = catalog(con, day, points)
            recent = con.execute("SELECT payload FROM character_snapshots ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
            if recent:
                for ref, signal in json.loads(recent["payload"])["evidence"].items():
                    if signal["kind"] in {"measurement", "context", "dialogue"}:
                        known.setdefault(ref, signal)
        normalized = [clean_stat(item, known) for item in stats]
        if len({item["name"].casefold() for item in normalized}) != len(normalized):
            raise ValueError("Usá nombres distintos para las estadísticas de la ficha.")
        refs = {ref for item in normalized for ref in item["evidence_ids"]}
        chosen = {ref: known[ref] for ref in sorted(refs)}
        stage(shape, chosen.values())
        portrait.update(stats=normalized, evidence=chosen)
        if previous:
            if portrait != saved:
                raise ValueError("Ese identificador ya corresponde a otra versión del personaje.")
        else:
            con.execute("INSERT INTO character_snapshots VALUES (?, ?, ?)",
                        (event_id, json.dumps(portrait, ensure_ascii=False), checkpoints.stamp()))
    return {"id": event_id, **portrait}


def overview():
    day = store.now().date().isoformat()
    with closing(store.connect()) as con:
        points = checkpoints.checkpoints_for(con, day)
        snapshots = con.execute("""
            SELECT * FROM character_snapshots ORDER BY created_at DESC, rowid DESC LIMIT 20
        """).fetchall()
        legacy = con.execute("SELECT * FROM character_profiles ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
    verified = [point for point in points if point["status"] == "verified"]
    eligibility = {f'checkpoint:{point["id"]}' for point in verified}
    total = len(verified) * XP_PER_CHECKPOINT
    history = [{"id": row["id"], "day": row["created_at"][:10], **json.loads(row["payload"])} for row in snapshots]
    legacy_profile = ({**dict(legacy), "checkpoint_ids": json.loads(legacy["checkpoint_ids"])} if legacy else None)
    if legacy_profile and any(f"checkpoint:{item}" not in eligibility for item in legacy_profile["checkpoint_ids"]):
        legacy_profile = None
    result = {
        "xp": total, "level": 1 + total // XP_PER_LEVEL, "xp_in_level": total % XP_PER_LEVEL,
        "xp_per_level": XP_PER_LEVEL, "xp_per_checkpoint": XP_PER_CHECKPOINT,
        "stats": [], "profile": legacy_profile, "avatar": {"shape": "caterpillar", "palette": "forest"},
        "portrait": None, "evolution": [],
        "verified": sorted(verified, key=lambda point: point["validated_day"], reverse=True)[:10],
    }
    result["evolution"] = evolution_history(history)
    if not history:
        return result

    latest = history[0]
    result["portrait"] = {key: latest[key] for key in ("title", "summary", "day")}
    valid = {key: item for key, item in latest["evidence"].items()
             if item["kind"] != "checkpoint" or key in eligibility}
    try:
        stage(latest["avatar"]["shape"], valid.values())
    except ValueError:
        pass
    else:
        result["avatar"] = {**latest["avatar"], "snapshot_id": latest["id"]}

    for item in latest["stats"]:
        stat = {**item, "evidence": [{"id": key, **valid[key]} for key in item["evidence_ids"] if key in valid],
                "reading": valid.get(item["reading_id"]), "comparison": None, "trajectory": []}
        if stat["reading"]:
            current = stat["reading"]
            trend = {current["day"]: current["value"]}
            for record in history[1:]:
                prior = next((value for value in record["stats"] if value["key"] == stat["key"]), None)
                comparison = record["evidence"].get(prior["reading_id"]) if prior else None
                supported = (comparison and comparison["kind"] == current["kind"]
                             and comparison.get("feed") == current.get("feed")
                             and comparison.get("goal_id") == current.get("goal_id")
                             and (comparison["kind"] != "checkpoint" or prior["reading_id"] in eligibility))
                if supported and comparison["unit"] == current["unit"] and comparison["day"] < current["day"]:
                    trend.setdefault(comparison["day"], comparison["value"])
            stat["trajectory"] = [{"day": key, "value": value} for key, value in sorted(trend.items())][-6:]
            if len(stat["trajectory"]) > 1:
                previous = stat["trajectory"][-2]
                stat["comparison"] = {**previous, "delta": round(current["value"] - previous["value"], 2)}
        if not stat["evidence"]:
            stat["state"] = "por revisar"
        elif not stat["reading"]:
            if stat.get("assessment") and any(item["kind"] != "goal" for item in stat["evidence"]):
                stat["state"] = "interpretada"
            else:
                stat["state"] = "por medir"
        elif stat["kind"] == "state" and (date.fromisoformat(day) - date.fromisoformat(stat["reading"]["day"])).days > 2:
            stat["state"] = "dato anterior"
        else:
            stat["state"] = "observada"
        result["stats"].append(stat)
    return result


def evolution_history(history):
    steps = []
    previous = ("caterpillar", "forest", None, None)
    for record in reversed(history):
        avatar = record["avatar"]
        flag = (avatar["shape"], avatar["palette"], avatar.get("name"), avatar.get("sprite"))
        if flag != previous:
            steps.append({"day": record["day"], "title": record["title"], **avatar, "snapshot_id": record["id"]})
        previous = flag
    return steps[::-1]


def sprite_for(snapshot_id):
    with closing(store.connect()) as con:
        row = con.execute("SELECT payload FROM character_snapshots WHERE id=?", (snapshot_id,)).fetchone()
    avatar = json.loads(row["payload"])["avatar"] if row else {}
    if avatar.get("shape") != "custom":
        raise ValueError("Sprite inexistente.")
    sprite = avatar["sprite"]
    return pixel_art.render_custom(tuple(sprite["colors"]), tuple(sprite["rows"]), avatar["palette"])
