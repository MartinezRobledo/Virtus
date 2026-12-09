"""Solicitudes de análisis compartidas por el panel y los clientes MCP."""
from contextlib import closing
from datetime import timedelta
from uuid import uuid4

from . import store


def public(row):
    return {key: row[key] for key in ("id", "state", "requested_at", "finished_at", "summary")}


def request():
    stamp = store.now().isoformat(timespec="seconds")
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        existing = con.execute("""
            SELECT * FROM agent_analyses WHERE state IN ('pending','running') ORDER BY rowid LIMIT 1
        """).fetchone()
        if existing:
            return public(existing)
        event_id = str(uuid4())
        con.execute("INSERT INTO agent_analyses(id, state, requested_at) VALUES (?, 'pending', ?)", (event_id, stamp))
        return public(con.execute("SELECT * FROM agent_analyses WHERE id=?", (event_id,)).fetchone())


def latest():
    with closing(store.connect()) as con:
        row = con.execute("SELECT * FROM agent_analyses ORDER BY rowid DESC LIMIT 1").fetchone()
    if not row:
        return None
    result = public(row)
    if row["state"] == "running" and row["lease_until"] <= store.now().isoformat(timespec="seconds"):
        result["state"] = "pending"
    return result


def pending(con):
    stamp = store.now().isoformat(timespec="seconds")
    return con.execute("""
        SELECT * FROM agent_analyses WHERE state='pending' OR (state='running' AND lease_until<=?)
        ORDER BY rowid LIMIT 1
    """, (stamp,)).fetchone()


def claim():
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        row = pending(con)
        if not row:
            return None
        lease = str(uuid4())
        expiry = (store.now() + timedelta(minutes=30)).isoformat(timespec="seconds")
        con.execute("UPDATE agent_analyses SET state='running', lease=?, lease_until=? WHERE id=?",
                    (lease, expiry, row["id"]))
        return {**public(row), "state": "running", "lease": lease, "lease_until": expiry}


def finish(event_id, lease, state, summary):
    summary = store.clean(summary, 1400)
    if state not in {"completed", "failed"}:
        raise ValueError("El análisis puede quedar completado o fallido.")
    with closing(store.connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT * FROM agent_analyses WHERE id=? AND lease=?", (event_id, lease)).fetchone()
        if not row:
            raise ValueError("El análisis no está asignado a esta ejecución.")
        if row["state"] == state and row["summary"] == summary:
            return public(row)
        if row["state"] != "running" or row["lease_until"] <= store.now().isoformat(timespec="seconds"):
            raise ValueError("La ejecución dejó de estar activa.")
        con.execute("UPDATE agent_analyses SET state=?, summary=?, finished_at=? WHERE id=?",
                    (state, summary, store.now().isoformat(timespec="seconds"), event_id))
        return public(con.execute("SELECT * FROM agent_analyses WHERE id=?", (event_id,)).fetchone())
