"""Prueba de integración de la interfaz, SQLite y un cliente MCP real."""
import asyncio
import html
import re
import sys
import unittest
from datetime import date, datetime, time, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from virtus import habits, monitoring, store
from virtus.web import Handler, LocalServer


class VirtusFlow(unittest.TestCase):
    def test_habit_diagnosis_plan_review_projection_and_achievement(self):
        with TemporaryDirectory() as directory, patch.object(store, "DB", Path(directory) / "virtus.sqlite3"):
            store.initialize()
            with LocalServer(("127.0.0.1", 0), Handler) as http:
                worker = Thread(target=http.serve_forever, daemon=True)
                worker.start()
                try:
                    self.run_habit_flow(f"http://127.0.0.1:{http.server_port}", http.csrf)
                finally:
                    http.shutdown()
                    worker.join()

    def run_habit_flow(self, url, token):
        today = store.now().date()
        current = today.isoformat()
        initial = (today - timedelta(days=2)).isoformat()
        yesterday = (today - timedelta(days=1)).isoformat()
        goal_id = str(uuid4())

        def submit(action, day=current, **fields):
            form = urlencode(dict(csrf=token, action=action, day=day, **fields)).encode()
            with urlopen(Request(f"{url}/planning", data=form), timeout=5) as response:
                return response.read().decode()

        with self.assertRaises(HTTPError) as blocked:
            submit("plan", version=0)
        self.assertEqual(blocked.exception.code, 422)
        for day in (initial, yesterday, current):
            page = submit("checkin", day, routine="Preparar café", environment="Libro en la mesa")
        self.assertIn("Definición de objetivos", page)
        self.assertIn("Sin estimación", page)
        self.assertNotIn('name="morning"', page)
        _, phone_token = monitoring.pair("Android de prueba")
        for day in (initial, yesterday):
            actual_day = date.fromisoformat(day)

            def reading(hour, minutes, feed, subject):
                start = int(datetime.combine(actual_day, time(hour), store.ZONE).timestamp() * 1000)
                end = start + minutes * 60_000
                return {"key": f"{day}-{hour}", "feed": feed, "subject": subject,
                        "start_ms": start, "end_ms": end, "observed_ms": end}

            monitoring.write_desktop([
                reading(8, 20, "desktop_idle", "not-afk"),
                reading(14, 60, "desktop_idle", "not-afk"),
                reading(20, 90, "desktop_idle", "afk"),
            ], [])
            monitoring.ingest(phone_token, {"samples": [reading(8, 20, "android_apps", "com.example.app")], "reports": []})
        inferred = habits.situation(current)["energy"]
        self.assertEqual(inferred["confidence"], "baja")
        self.assertEqual(inferred["preferred_period"], "Tarde")
        levels = {item["period"]: item["level"] for item in inferred["periods"]}
        self.assertEqual(levels, {"Madrugada": None, "Mañana": "Baja", "Tarde": "Alta", "Noche": None})
        goal = dict(title="Leer el libro", reason="Terminar un libro que elegí", importance=5,
                    unit="páginas", baseline=0, target=100, criterion="Anotar la última página leída",
                    cue="Después del café", place="Mesa del comedor", habit_action="Leer la primera línea",
                    setup="Dejar el libro abierto", reward="Marcar el avance en el calendario")
        page = submit("goal", initial, goal_id=goal_id, **goal)
        self.assertIn("Prioridad actual", page)
        page = submit("plan", version=0)
        self.assertIn("Seguimiento y refinamiento", page)
        self.assertIn("Dejar el libro abierto", page)
        self.assertIn("Leer la primera línea", page)
        self.assertEqual(store.get_plan(current)["items"][0]["habit"]["energy_period"], "Tarde")
        submit("review", goal_id=goal_id, outcome="missed", review="Llegué tarde")
        page = submit("plan", version=1)
        self.assertIn("Reducí el inicio a un minuto", page)
        self.assertIn("Llegué tarde", page)
        self.assertEqual(store.get_plan(current, 1)["items"][0]["minutes"], 2)
        self.assertEqual(store.get_plan(current, 2)["items"][0]["minutes"], 1)
        submit("evidence", initial, goal_id=goal_id, value=10, evidence="Marcador en página 10")
        page = submit("evidence", yesterday, goal_id=goal_id, value=40, evidence="Marcador en página 40")
        forecast = (today + timedelta(days=1)).isoformat()
        self.assertIn(f"Fecha estimada {forecast}", page)
        self.assertIsNone(habits.situation(current)["goals"][0]["reached"])
        page = submit("evidence", goal_id=goal_id, value=100, evidence="Terminé la última página")
        self.assertIn(f"Alcanzado el {current}", page)
        self.assertIn("Objetivos alcanzados", page)

    def test_web_entry_and_versioned_mcp_plan(self):
        with TemporaryDirectory() as directory, patch.object(store, "DB", Path(directory) / "virtus.sqlite3"):
            store.initialize()
            with LocalServer(("127.0.0.1", 0), Handler) as http:
                thread = Thread(target=http.serve_forever, daemon=True)
                thread.start()
                try:
                    self.run_flow(f"http://127.0.0.1:{http.server_port}")
                finally:
                    http.shutdown()
                    thread.join()

    def run_flow(self, url):
        day = store.now().date().isoformat()
        with urlopen(url, timeout=5) as response:
            page = response.read().decode()
        self.assertIn("Aún no hay un plan", page)
        token = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        entry_id = re.search(r'name="entry_id" value="([^"]+)"', page).group(1)
        note = "Tengo <30 minutos> antes de salir."
        values = dict(csrf=token, entry_id=entry_id, kind="context", day=day, body=note)
        with self.assertRaises(HTTPError) as error:
            bad_form = urlencode({**values, "csrf": "incorrecto"}).encode()
            urlopen(Request(f"{url}/entries", data=bad_form), timeout=5)
        self.assertEqual(error.exception.code, 403)
        for _ in range(2):
            with urlopen(Request(f"{url}/entries", data=urlencode(values).encode()), timeout=5) as response:
                self.assertIn(html.escape(note), response.read().decode())
        asyncio.run(asyncio.wait_for(self.mcp_flow(day, entry_id, note), timeout=15))
        with urlopen(url, timeout=5) as response:
            page = response.read().decode()
        self.assertIn("Versión 2", page)
        self.assertIn("Leer cinco páginas", page)
        self.assertIn("Contexto procesado", page)
        self.assertNotIn(note, page)

    async def mcp_flow(self, day, entry_id, note):
        server = StdioServerParameters(command=sys.executable, args=["-m", "virtus.mcp_server"],
                                       env={"VIRTUS_DB": str(store.DB), "VIRTUS_TZ": str(store.ZONE)})
        async with stdio_client(server) as (read, write), ClientSession(read, write) as session:
            self.assertEqual((await session.initialize()).serverInfo.name, "Virtus")
            tools = {tool.name for tool in (await session.list_tools()).tools}
            self.assertIn("publish_daily_plan", tools)
            self.assertIn("get_planning_context", tools)

            async def call(name, args):
                result = await session.call_tool(name, args)
                self.assertFalse(result.isError, result.content)
                return result.structuredContent

            bounds = {"start": day, "end": day}
            notes = await call("get_pending_context", bounds)
            self.assertEqual([(row["id"], row["body"]) for row in notes["entries"]], [(entry_id, note)])
            self.assertEqual((await call("get_monitoring_summary", {"day": day}))["measurements"], [])
            activity = {"event_id": "event-1", "day": day, "body": "Lectura registrada"}
            self.assertEqual(await call("save_activity", activity), await call("save_activity", activity))
            self.assertEqual(len((await call("get_activity_history", bounds))["entries"]), 2)
            await call("mark_context_processed", {"entry_id": entry_id})
            self.assertEqual((await call("get_pending_context", bounds))["entries"], [])

            plan = {"day": day, "focus": "Leer", "expected_version": 0,
                    "items": [{"title": "Leer dos páginas", "status": "unknown"}]}
            self.assertEqual((await call("publish_daily_plan", plan))["version"], 1)
            self.assertEqual((await call("publish_daily_plan", plan))["version"], 1)
            revision = {**plan, "items": [{"title": "Leer cinco páginas", "status": "observed"}]}
            self.assertTrue((await session.call_tool("publish_daily_plan", revision)).isError)
            self.assertEqual((await call("publish_daily_plan", {**revision, "expected_version": 1}))["version"], 2)
            initial = (await call("get_daily_plan", {"day": day, "version": 1}))["plan"]
            self.assertEqual(initial["items"][0]["title"], "Leer dos páginas")


if __name__ == "__main__":
    unittest.main()
