"""Bandeja persistente y personaje derivado de hitos validados."""
from collections import Counter
from contextlib import closing
import json

from . import checkpoints, store

XP_PER_CHECKPOINT = 25
XP_PER_LEVEL = 100


def message(event_id, body, *, kind, author, goal_id=None, reply_to=None):
    event_id, body = store.clean(event_id, 100), store.clean(body, 5000)
    if (author == "agent" and kind not in {"question", "feedback"}
            or author == "user" and (kind != "reply" or not reply_to)
            or author not in {"agent", "user"}):
        raise ValueError("Tipo de mensaje inválido.")
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        parent = con.execute("SELECT * FROM agent_messages WHERE id=?", (reply_to,)).fetchone() if reply_to else None
        if reply_to and (not parent or parent["author"] == author):
            raise ValueError("El mensaje al que respondés no está disponible.")
        if parent:
            if goal_id and goal_id != parent["goal_id"]:
                raise ValueError("La respuesta debe mantener el objetivo de la conversación.")
            goal_id = parent["goal_id"]
        existing = con.execute("SELECT * FROM agent_messages WHERE id=?", (event_id,)).fetchone()
        columns = ("goal_id", "author", "kind", "body", "reply_to")
        values = (goal_id, author, kind, body, reply_to)
        if existing:
            if tuple(existing[key] for key in columns) != values:
                raise ValueError("Ese identificador ya corresponde a otro mensaje.")
            return dict(existing)
        if goal_id and not con.execute("SELECT 1 FROM goal_intents WHERE id=?", (goal_id,)).fetchone():
            raise ValueError("El objetivo de la conversación no existe.")
        if author == "user" and con.execute("""
            SELECT 1 FROM agent_messages WHERE reply_to=? AND author='user'
        """, (reply_to,)).fetchone():
            raise ValueError("Ya respondiste a este mensaje.")
        con.execute("""
            INSERT INTO agent_messages(id, goal_id, author, kind, body, reply_to, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (event_id, *values, checkpoints.stamp()))
        if parent and author == "agent":
            mark_handled(con, reply_to)
        return dict(con.execute("SELECT * FROM agent_messages WHERE id=?", (event_id,)).fetchone())


def threads():
    with closing(store.connect()) as con:
        rows = con.execute("""
            SELECT m.*, g.title AS goal_title FROM agent_messages m
            LEFT JOIN goal_intents g ON g.id=m.goal_id
            WHERE m.author='agent' ORDER BY m.created_at DESC, m.rowid DESC
        """).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            reply = con.execute("""
                SELECT * FROM agent_messages WHERE reply_to=? AND author='user'
            """, (row["id"],)).fetchone()
            item["reply"] = dict(reply) if reply else None
            if row["reply_to"]:
                parent = con.execute("SELECT body FROM agent_messages WHERE id=?", (row["reply_to"],)).fetchone()
                item["in_reply_to"] = parent["body"]
            result.append(item)
    return result


def mark_handled(con, message_id):
    if not con.execute("""
        UPDATE agent_messages SET handled_at=COALESCE(handled_at, ?) WHERE id=? AND author='user'
    """, (checkpoints.stamp(), message_id)).rowcount:
        raise ValueError("La respuesta del usuario no existe.")


def acknowledge(message_id):
    with closing(store.connect()) as con, con:
        mark_handled(con, message_id)
        return {"id": message_id, "handled": True}


def work_queue(limit=40):
    if not 1 <= limit <= 100:
        raise ValueError("Usá un límite entre 1 y 100.")
    with closing(store.connect()) as con:
        replies = con.execute("""
            SELECT m.*, p.body AS question, g.title AS goal_title FROM agent_messages m
            JOIN agent_messages p ON p.id=m.reply_to LEFT JOIN goal_intents g ON g.id=m.goal_id
            WHERE m.author='user' AND m.handled_at IS NULL ORDER BY m.created_at, m.rowid LIMIT ?
        """, (limit,)).fetchall()
        drafts = con.execute("""
            SELECT a.*, c.kind, c.title, c.prompt, c.spec, c.goal_id, g.title AS goal_title FROM checkpoint_attempts a
            JOIN checkpoints c ON c.id=a.checkpoint_id JOIN goal_intents g ON g.id=c.goal_id
            WHERE a.verdict IS NULL AND c.kind IN ('learning', 'subjective')
            ORDER BY a.created_at, a.rowid LIMIT ?
        """, (limit,)).fetchall()
    attempts = [{**dict(row), "spec": json.loads(row["spec"])} for row in drafts]
    return {"unread_replies": [dict(row) for row in replies], "pending_reviews": attempts}


def character():
    points = checkpoints.list_checkpoints(store.now().date().isoformat())
    verified = [point for point in points if point["status"] == "verified"]
    counts = Counter(point["kind"] for point in verified)
    stats = []
    for key, title in checkpoints.KINDS.items():
        xp = counts[key] * XP_PER_CHECKPOINT
        stats.append({"key": key, "name": title, "xp": xp, "level": 1 + xp // XP_PER_LEVEL,
                      "verified": counts[key]})
    total = sum(item["xp"] for item in stats)
    with closing(store.connect()) as con:
        row = con.execute("SELECT * FROM character_profiles ORDER BY created_at DESC, rowid DESC LIMIT 1").fetchone()
    profile = decode_profile(row) if row else None
    eligible = {point["id"] for point in verified}
    if profile and not set(profile["checkpoint_ids"]).issubset(eligible):
        profile = None
    verified.sort(key=lambda point: (point["validated_day"], point["due"]), reverse=True)
    return {"xp": total, "level": 1 + total // XP_PER_LEVEL, "xp_in_level": total % XP_PER_LEVEL,
            "xp_per_level": XP_PER_LEVEL, "xp_per_checkpoint": XP_PER_CHECKPOINT,
            "stats": stats, "profile": profile, "verified": verified[:10]}


def decode_profile(row):
    return {**dict(row), "checkpoint_ids": json.loads(row["checkpoint_ids"])}


def save_profile(event_id, title, summary, checkpoint_ids):
    event_id = store.clean(event_id, 100)
    title, summary = store.clean(title, 80), store.clean(summary, 1400)
    if not 1 <= len(checkpoint_ids) <= 8 or len(set(checkpoint_ids)) != len(checkpoint_ids):
        raise ValueError("Indicá de uno a ocho checkpoints distintos que respalden el perfil.")
    keys = json.dumps(sorted(checkpoint_ids))
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        existing = con.execute("SELECT * FROM character_profiles WHERE id=?", (event_id,)).fetchone()
        columns = ("title", "summary", "checkpoint_ids")
        if existing:
            if tuple(existing[key] for key in columns) != (title, summary, keys):
                raise ValueError("Ese identificador ya corresponde a otra versión del personaje.")
            return decode_profile(existing)
        points = checkpoints.checkpoints_for(con, store.now().date().isoformat())
        eligible = {point["id"] for point in points if point["status"] == "verified"}
        if not set(checkpoint_ids).issubset(eligible):
            raise ValueError("El personaje se construye con checkpoints que ya fueron validados.")
        con.execute("INSERT INTO character_profiles VALUES (?, ?, ?, ?, ?)",
                    (event_id, title, summary, keys, checkpoints.stamp()))
        return decode_profile(con.execute("SELECT * FROM character_profiles WHERE id=?", (event_id,)).fetchone())
