"""Prueba de integración de la interfaz, SQLite y un cliente MCP real."""
import asyncio
import html
import json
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

from virtus import adaptation, energy, habits, monitoring, spaces, store
from virtus.web import Handler, LocalServer


class VirtusFlow(unittest.TestCase):
    def test_recovery_uses_own_sleep_and_resting_pulse_baselines(self):
        now = datetime(2026, 10, 8, 18, tzinfo=store.ZONE)
        with (TemporaryDirectory() as directory, patch.object(store, "DB", Path(directory) / "virtus.sqlite3"),
              patch.object(store, "now", return_value=now)):
            store.initialize()
            _, token = monitoring.pair("Motorola")
            samples = []
            for offset in range(4):
                day = now.date() - timedelta(days=offset)
                wake = energy.local_timestamp(day, 7)
                samples += [
                    {"feed": "health_sleep", "key": f"sleep-{day}", "subject": "reloj",
                     "start_ms": wake - (360 if offset == 0 else 480) * 60_000, "end_ms": wake,
                     "observed_ms": wake + 1000},
                    {"feed": "health_resting_heart", "key": f"resting-{day}", "subject": "reloj",
                     "start_ms": wake, "end_ms": wake + 1, "observed_ms": wake + 1000,
                     "amount": 66 if offset == 0 else 58},
                ]
            monitoring.ingest(token, {"samples": samples, "reports": []})
            inferred = energy.estimate("2026-10-01", "2026-10-08")
            self.assertTrue(inferred["recovery_caution"])
            values = {item["label"]: (item["value"], item["usual"]) for item in inferred["recovery"]}
            self.assertEqual(values["Duración del sueño"], (360, 480))
            self.assertEqual(values["Pulso en reposo"], (66, 58))

    def test_trial_changes_before_stabilizing_and_can_reopen_after_plateau(self):
        now = datetime(2026, 10, 13, 18, tzinfo=store.ZONE)
        with (TemporaryDirectory() as directory, patch.object(store, "DB", Path(directory) / "virtus.sqlite3"),
              patch.object(store, "now", return_value=now)):
            store.initialize()
            goal_id = str(uuid4())
            habits.save_goal("2026-10-01", {"goal_id": goal_id, "title": "Caminar 8000 pasos"})
            goal = {"id": goal_id, "feed": "health_steps", "target": 8000, "direction": 1,
                    "evidence": [], "review": None}
            item = {"title": "Caminar", "minutes": 2, "habit": {"goal_id": goal_id, "cue": "Después del café",
                    "place": "Casa", "setup": "Prepará los zapatos", "reward": "Descansá",
                    "energy_period": "Mañana"}}
            start, focus = adaptation.decide("2026-10-01", goal, item, ["Tarde"])
            store.publish_plan("2026-10-01", focus, [start], 0)
            habits.save_review("2026-10-02", {"goal_id": goal_id, "outcome": "missed", "review": "Mañana ocupada"})
            revised, focus = adaptation.decide("2026-10-02", goal, item, ["Tarde"])
            self.assertEqual((revised["minutes"], revised["habit"]["energy_period"]), (1, "Tarde"))
            store.publish_plan("2026-10-02", focus, [revised], 0)
            for day in ("2026-10-03", "2026-10-04", "2026-10-05", "2026-10-06", "2026-10-07"):
                habits.save_review(day, {"goal_id": goal_id, "outcome": "done", "review": "Sostenido"})
            stable, focus = adaptation.decide("2026-10-09", goal, item, ["Tarde"])
            self.assertEqual((stable["minutes"], stable["habit"]["stage"]), (2, "Mejora gradual"))
            store.publish_plan("2026-10-09", focus, [stable], 0)
            for day in ("2026-10-10", "2026-10-11", "2026-10-12"):
                habits.save_review(day, {"goal_id": goal_id, "outcome": "done", "review": "Sostenido"})
                goal["evidence"].append({"day": day, "value": 4900})
            adjusted, focus = adaptation.decide("2026-10-13", goal, item, ["Mañana"])
            self.assertEqual(adjusted["habit"]["stage"], "Ajuste inicial")
            self.assertGreater(adjusted["minutes"], stable["minutes"])
            self.assertIn("dejó de mejorar", focus)

    def test_observation_waits_until_the_calendar_month_ends(self):
        now = datetime(2024, 2, 29, 18, tzinfo=store.ZONE)
        with (TemporaryDirectory() as directory, patch.object(store, "DB", Path(directory) / "virtus.sqlite3"),
              patch.object(store, "now", return_value=now)):
            store.initialize()

            def record(day):
                start = int(datetime.combine(day, time(8), store.ZONE).timestamp() * 1000)
                end = start + 10 * 60_000
                monitoring.write_desktop([{"key": str(start), "feed": "desktop_idle", "subject": "not-afk",
                                           "start_ms": start, "end_ms": end, "observed_ms": end}], [])

            record(date(2024, 1, 31))
            record(date(2024, 2, 1))
            old_plan = store.publish_plan("2024-02-02", "Plan anterior", [{"title": "Leer"}], 0)
            self.assertFalse(habits.observation("2024-02-29")["ready_to_plan"])
            record(date(2024, 2, 3))
            day_before = habits.situation("2024-02-28")
            self.assertEqual(day_before["phase"], "Conocimiento inicial")
            self.assertEqual(day_before["observation_started"], "2024-01-31")
            self.assertEqual(day_before["observation_available_from"], "2024-02-29")
            self.assertTrue(habits.observation("2024-02-29")["ready_to_plan"])
            self.assertEqual(store.get_plan("2024-02-02"), old_plan)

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
        days = [today - timedelta(days=offset) for offset in (4, 3, 2, 1)]
        initial = days[0].isoformat()
        goal_id = str(uuid4())

        def submit(action, day=current, **fields):
            form = urlencode(dict(csrf=token, action=action, day=day, **fields)).encode()
            with urlopen(Request(f"{url}/planning", data=form), timeout=5) as response:
                return response.read().decode()

        with urlopen(url, timeout=5) as response:
            page = response.read().decode()
        self.assertIn("Conocimiento inicial", page)
        self.assertIn("Sin estimación", page)
        for field in ("routine", "environment", "morning", "importance", "baseline", "target", "criterion"):
            self.assertNotIn(f'name="{field}"', page)
        with self.assertRaises(HTTPError) as blocked:
            submit("plan", version=0)
        self.assertEqual(blocked.exception.code, 422)

        _, phone_token = monitoring.pair("Android de prueba")

        def reading(day, hour, minutes, feed, subject):
            start = int(datetime.combine(day, time(hour), store.ZONE).timestamp() * 1000)
            end = start + minutes * 60_000
            return {"key": f"{day}-{start}", "feed": feed, "subject": subject,
                    "start_ms": start, "end_ms": end, "observed_ms": end}

        def steps(day, count):
            return {**reading(day, 0, 1440, "health_steps", "Health Connect combinado"),
                    "amount": count}

        for day in days:
            monitoring.write_desktop([
                reading(day, 8, 20, "desktop_idle", "not-afk"),
                reading(day, 14, 60, "desktop_idle", "not-afk"),
                reading(day, 20, 90, "desktop_idle", "afk"),
            ], [])
            monitoring.ingest(phone_token, {"samples": [
                reading(day, 8, 20, "android_apps", "com.example.morning"),
                reading(day, 14, 60, "android_apps", "com.example.afternoon"),
            ], "reports": []})

        data = habits.situation(current)
        self.assertEqual(data["phase"], "Conocimiento inicial")
        self.assertEqual(data["observation_days"], 3)
        self.assertEqual(data["observation_available_from"], habits.month_after(days[0]).isoformat())
        self.assertFalse(habits.observation((today + timedelta(days=40)).isoformat())["ready_to_plan"])
        with self.assertRaises(HTTPError) as before_month:
            submit("plan", version=0)
        self.assertEqual(before_month.exception.code, 422)
        self.assertIn(data["observation_available_from"], before_month.exception.read().decode())
        inferred = data["energy"]
        self.assertEqual(inferred["confidence"], "baja")
        self.assertEqual(inferred["preferred_period"], "Tarde")
        levels = {item["period"]: item["level"] for item in inferred["periods"]}
        self.assertEqual(levels, {"Madrugada": None, "Mañana": "Baja", "Tarde": "Alta", "Noche": None})
        self.assertIn({"label": "com.example.afternoon", "feed": "android_apps",
                       "period": "Tarde", "days": 4}, data["routines"])

        self.check_spatial_flow(url, token)
        title = "Caminar 8000 pasos diarios durante 2 días"
        page = submit("goal", initial, goal_id=goal_id, title=title)
        self.assertIn("Orden 1", page)
        monitoring.write_desktop([reading(today - timedelta(days=40), 8, 20, "desktop_idle", "not-afk")], [])
        self.assertEqual(habits.situation(current)["phase"], "Planificación inicial")
        page = submit("plan", version=0)
        self.assertIn("Seguimiento y refinamiento", page)
        self.assertIn("Empezar con una caminata corta", page)
        habit = store.get_plan(current)["items"][0]["habit"]
        self.assertEqual(habit["energy_period"], "Tarde")
        self.assertEqual(habit["place"], "Sala")
        self.assertIn("com.example.afternoon", habit["cue"])
        submit("review", goal_id=goal_id, outcome="missed", review="Llegué tarde")
        page = submit("plan", version=1)
        self.assertIn("Reducí el inicio a un minuto", page)
        self.assertIn("Llegué tarde", page)
        self.assertEqual(store.get_plan(current, 1)["items"][0]["minutes"], 2)
        self.assertEqual(store.get_plan(current, 2)["items"][0]["minutes"], 1)

        def ingest(samples):
            monitoring.ingest(phone_token, {"samples": samples, "reports": []})

        ingest([steps(days[0], 2000), steps(days[1], 4500)])
        goal = habits.situation(current)["goals"][0]
        self.assertEqual(goal["estimate"], today.isoformat())
        self.assertIsNone(goal["reached"])
        ingest([steps(days[2], 8100), steps(days[3], 8500)])
        with urlopen(url, timeout=5) as response:
            page = response.read().decode()
        self.assertIn(f"Alcanzado el {days[-1]}", page)
        self.assertIn("Objetivos alcanzados", page)

        submit("goal", initial, goal_id=str(uuid4()), title="Correr 30 minutos diarios")
        submit("goal", initial, goal_id=str(uuid4()), title="Leer una novela")
        submit("goal", initial, goal_id=str(uuid4()), title="Caminar más")
        ingest([reading(day, 15, 35, "health_exercise", "Ciclismo · source") for day in days])
        goals = {row["title"]: row for row in habits.situation(current)["goals"]}
        self.assertEqual(goals["Correr 30 minutos diarios"]["evidence"], [])
        self.assertEqual(goals["Leer una novela"]["status"], "Sin indicador verificable")
        self.assertEqual(goals["Caminar más"]["target"], 4950)
        self.assertIsNone(goals["Caminar más"]["reached"])

    def check_spatial_flow(self, url, token):
        rooms = [
            {"id": "sala", "type": "living", "label": "Sala", "height": 250,
             "outline": [[0, 0], [400, 0], [400, 300], [0, 300]]},
            {"id": "cocina", "type": "kitchen", "label": "Cocina", "height": 250,
             "outline": [[400, 0], [700, 0], [700, 300], [400, 300]]},
        ]
        objects = [
            {"id": "puerta", "type": "door", "label": "Puerta", "position": [400, 100, 0],
             "size": [80, 10, 200], "rotation": 90},
            {"id": "mesa", "type": "table", "label": "Mesa", "position": [270, 100, 0],
             "size": [100, 50, 75], "rotation": 0},
            {"id": "rinconero", "type": "corner_desk", "label": "Escritorio en L",
             "position": [1050, 100, 0], "size": [160, 140, 75], "rotation": 90},
            {"id": "rinconero_derecho", "type": "corner_desk_right", "label": "Escritorio en L derecho",
             "position": [1300, 100, 0], "size": [160, 140, 75], "rotation": 0},
            {"id": "poltrona", "type": "armchair", "label": "Poltrona",
             "position": [1500, 100, 0], "size": [85, 90, 90], "rotation": 0},
            {"id": "estufa", "type": "balanced_flue_heater", "label": "Estufa de tiro balanceado",
             "position": [1700, 100, 20], "size": [56, 17, 65], "rotation": 0},
            {"id": "ventanal", "type": "picture_window", "label": "Ventanal",
             "position": [1900, 100, 25], "size": [240, 12, 200], "rotation": 0},
        ]
        layout = {"format_version": 1, "unit": "cm", "rooms": rooms, "objects": objects}

        def save(model, version, csrf=token):
            body = urlencode({"csrf": csrf, "layout": json.dumps(model), "version": version}).encode()
            with urlopen(Request(f"{url}/entorno", data=body), timeout=5) as response:
                return response.read().decode()

        with self.assertRaises(HTTPError) as denied:
            save(layout, 0, csrf="invalido")
        self.assertEqual(denied.exception.code, 403)
        self.assertIn("Plano guardado", save(layout, 0))
        self.assertIn("Plano guardado", save(layout, 1))
        with self.assertRaises(HTTPError) as conflict:
            save(layout, 0)
        self.assertEqual(conflict.exception.code, 409)
        invalid = {**layout, "rooms": [{**rooms[0], "outline": [[0, 0], [400, 300], [400, 0], [-200, 200]]}]}
        with self.assertRaises(HTTPError) as bad_shape:
            save(invalid, 1)
        self.assertEqual(bad_shape.exception.code, 422)
        self.assertIn("data-restore-draft", bad_shape.exception.read().decode())
        with urlopen(f"{url}/entorno.json", timeout=5) as response:
            context = json.load(response)
        self.assertEqual(spaces.spatial_context(), context)
        self.assertEqual(context["version"], 1)
        self.assertEqual(context["unit"], "cm")
        self.assertEqual(context["rooms"][0]["floor_area_m2"], 12)
        self.assertEqual(context["objects"][0]["role"], "access")
        variants = {item["id"]: item for item in context["objects"][2:]}
        self.assertEqual(variants["rinconero"]["footprint"],
                         [[1120, 20], [1120, 180], [1064, 180], [1064, 84], [980, 84], [980, 20]])
        self.assertEqual(variants["rinconero_derecho"]["footprint"],
                         [[1380, 170], [1316, 170], [1316, 86], [1220, 86], [1220, 30], [1380, 30]])
        self.assertEqual(variants["poltrona"]["role"], "seating")
        self.assertEqual((variants["estufa"]["mount"], variants["estufa"]["role"]), ("wall", "heating"))
        self.assertEqual((variants["ventanal"]["mount"], variants["ventanal"]["role"]), ("wall", "daylight"))
        self.assertEqual(context["room_connections"], [{"door_id": "puerta", "room_ids": ["cocina", "sala"]}])
        self.assertEqual(context["nearby"], [{"objects": ["puerta", "mesa"], "center_distance_cm": 144}])

        computer = {"id": "pc", "type": "computer", "label": "Computadora", "position": [270, 100, 75],
                    "size": [45, 28, 38], "rotation": 0, "support_id": "mesa"}
        for wrong in ({"support_id": "faltante"}, {"position": [270, 100, 0]},
                      {"position": [315, 150, 75]}):
            with self.assertRaises(HTTPError) as invalid_support:
                save({**layout, "objects": [*objects, {**computer, **wrong}]}, 1)
            self.assertEqual(invalid_support.exception.code, 422)
        self.assertIn("Plano guardado", save({**layout, "objects": [*objects, computer]}, 1))
        with urlopen(f"{url}/entorno.json", timeout=5) as response:
            computer_export = json.load(response)["objects"][-1]
        self.assertEqual(computer_export["support_id"], "mesa")
        self.assertEqual(computer_export["position"][2], 75)

        new_types = {"classical_guitar": "music", "electric_guitar": "music", "music_keyboard": "music",
                     "pedestal_fan": "ventilation", "wall_shelf": "storage", "server": "computing",
                     "router": "networking", "power_outlet": "power_outlet"}
        catalog = spaces.catalog()["objects"]
        equipment = [{"id": kind, "type": kind, "label": catalog[kind]["label"],
                      "size": catalog[kind]["size"], "rotation": 0,
                      "position": [180, 30, catalog[kind]["base_height"]]} for kind in new_types]
        router = next(item for item in equipment if item["id"] == "router")
        router.update(position=[170, 30, 128], support_id="wall_shelf")
        self.assertIn("Plano guardado", save({**layout, "objects": [*objects, computer, *equipment]}, 2))
        with urlopen(f"{url}/entorno.json", timeout=5) as response:
            exported = {item["id"]: item for item in json.load(response)["objects"]}
        self.assertEqual({kind: exported[kind]["role"] for kind in new_types}, new_types)
        self.assertEqual(exported["router"]["support_id"], "wall_shelf")
        self.assertEqual(exported["power_outlet"]["mount"], "wall")
        self.assertEqual(exported["wall_shelf"]["mount"], "wall")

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
            self.assertIn("get_spatial_context", tools)

            async def call(name, args):
                result = await session.call_tool(name, args)
                self.assertFalse(result.isError, result.content)
                return result.structuredContent

            self.assertEqual(await call("get_spatial_context", {}), spaces.spatial_context())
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
            self.assertTrue((await session.call_tool("publish_daily_plan", plan)).isError)
            now = date.fromisoformat(day)
            for offset in (40, 39, 38):
                start = int(datetime.combine(now - timedelta(days=offset), time(8), store.ZONE).timestamp() * 1000)
                end = start + 20 * 60_000
                monitoring.write_desktop([{"key": str(start), "feed": "desktop_idle", "subject": "not-afk",
                                           "start_ms": start, "end_ms": end, "observed_ms": end}], [])
            self.assertEqual((await call("publish_daily_plan", plan))["version"], 1)
            self.assertEqual((await call("publish_daily_plan", plan))["version"], 1)
            revision = {**plan, "items": [{"title": "Leer cinco páginas", "status": "observed"}]}
            self.assertTrue((await session.call_tool("publish_daily_plan", revision)).isError)
            self.assertEqual((await call("publish_daily_plan", {**revision, "expected_version": 1}))["version"], 2)
            initial = (await call("get_daily_plan", {"day": day, "version": 1}))["plan"]
            self.assertEqual(initial["items"][0]["title"], "Leer dos páginas")


if __name__ == "__main__":
    unittest.main()
