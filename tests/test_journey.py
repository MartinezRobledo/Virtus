"""Ejercita el trayecto entre la interfaz y dos sesiones MCP independientes."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from test_character import SPRITE
from test_monitoring import listening
from virtus import habits, monitoring, store, web


class JourneyFlow(unittest.TestCase):
    def test_persistent_checkpoints_inbox_and_character(self):
        with TemporaryDirectory() as directory, patch.object(store, "DB", Path(directory) / "virtus.sqlite3"):
            store.initialize()
            with listening(web.LocalServer, web.Handler) as url:
                asyncio.run(asyncio.wait_for(self.run_journey(url), timeout=25))

    @asynccontextmanager
    async def agent(self):
        parameters = StdioServerParameters(command=sys.executable, args=["-m", "virtus.mcp_server"],
                                            env={"VIRTUS_DB": str(store.DB), "VIRTUS_TZ": str(store.ZONE)})
        async with stdio_client(parameters) as (read, write), ClientSession(read, write) as session:
            initialization = await session.initialize()
            self.assertIn("get_agent_work_queue", initialization.instructions)
            yield session

    async def call(self, agent, name, **arguments):
        result = await agent.call_tool(name, arguments)
        self.assertFalse(result.isError, result.content)
        return result.structuredContent

    async def run_journey(self, url):
        today = store.now().date()
        day = today.isoformat()
        yesterday = (today - timedelta(days=1)).isoformat()
        ids = {kind: str(uuid4()) for kind in ("learning", "money", "subjective", "physical")}
        for kind, name in {
            "learning": "Aprender fundamentos de bases de datos",
            "money": "Ahorrar para una mudanza", "subjective": "Sentirme más cómodo al exponer",
            "physical": "Caminar todos los días",
        }.items():
            habits.save_goal(yesterday, {"goal_id": ids[kind], "title": name})
        _, token = monitoring.pair("Motorola")
        start = int(datetime.combine(today - timedelta(days=1), time.min, store.ZONE).timestamp() * 1000)
        end = int(datetime.combine(today, time.min, store.ZONE).timestamp() * 1000)
        monitoring.ingest(token, {"samples": [
            {"key": yesterday, "feed": "health_steps", "subject": "Huawei", "start_ms": start,
             "end_ms": end, "observed_ms": end, "amount": 8000},
        ], "reports": []})

        async with self.agent() as agent:
            guidance = await self.call(agent, "get_agent_instructions")
            self.assertEqual(set(guidance["checkpoint_kinds"]), set(ids))
            initial_character = await self.call(agent, "get_character")
            self.assertEqual(initial_character["avatar"]["shape"], "caterpillar")
            self.assertEqual(initial_character["stats"], [])
            base = {"opens": yesterday, "due": day, "prompt": "Hacé la actividad y registrá el resultado."}
            learned = {**base, "checkpoint_id": "concepts", "goal_id": ids["learning"], "kind": "learning",
                       "title": "Claves primarias", "criteria": ["Explica qué identifica una clave primaria."]}
            await self.call(agent, "publish_checkpoint", **learned)
            await self.call(agent, "publish_checkpoint", **{**learned, "checkpoint_id": "final-db", "final": True,
                            "title": "Modelar una biblioteca"})
            for kind in ("money", "subjective", "physical"):
                extra = {"metric": {"feed": "health_steps", "target": 7000}} if kind == "physical" else {}
                await self.call(agent, "publish_checkpoint", checkpoint_id=kind, goal_id=ids[kind],
                                kind=kind, title=kind, final=True, **base, **extra)
            question = {"event_id": "question", "kind": "question", "body": "¿Qué capítulos terminaste?",
                        "goal_id": ids["learning"]}
            self.assertEqual(await self.call(agent, "publish_agent_message", **question),
                             await self.call(agent, "publish_agent_message", **question))
            blocked = await agent.call_tool("publish_character_profile",
                                           {"event_id": "early", "title": "Título", "summary": "Perfil",
                                            "checkpoint_ids": ["concepts"]})
            self.assertTrue(blocked.isError)

        def read(path):
            with urlopen(f"{url}{path}", timeout=5) as response:
                return response.read().decode()

        csrf = re.search(r'name="csrf" value="([^"]+)"', read("/bandeja"))[1]

        def post(path, event_id, **form):
            data = urlencode({**form, "csrf": csrf, "event_id": event_id}).encode()
            with urlopen(Request(f"{url}{path}", data=data), timeout=5) as response:
                return response.read().decode()

        self.assertIn("Esperando al agente", post("/analisis", "request"))
        self.assertIn("Esperando al agente", post("/analisis", "duplicate"))
        self.assertIn("Respuesta guardada", post("/bandeja", "reply", reply_to="question", body="Capítulo 2"))
        self.assertIn("Esperando revisión", post("/trayecto", "try-one", checkpoint_id="concepts", body="Una columna"))
        post("/trayecto", "self-reported", checkpoint_id="money", report="met")
        post("/trayecto", "reflection", checkpoint_id="subjective", report="progress",
             body="Hoy pude hablar durante cinco minutos, aunque sigo poniéndome nervioso.")
        async with self.agent() as agent:
            queue = await self.call(agent, "get_agent_work_queue")
            self.assertEqual([row["id"] for row in queue["unread_replies"]], ["reply"])
            analysis_id = queue["requested_analysis"]["id"]
            assigned = (await self.call(agent, "claim_requested_analysis"))["analysis"]
            self.assertEqual(assigned["id"], analysis_id)
            self.assertIsNone((await self.call(agent, "claim_requested_analysis"))["analysis"])
            self.assertIn("Analizando", read("/personaje"))
            self.assertEqual({row["id"] for row in queue["pending_reviews"]}, {"try-one", "reflection"})
            await self.call(agent, "publish_agent_message", event_id="comment", kind="feedback",
                            body="El próximo ejercicio va a usar el capítulo 2.", reply_to="reply")
            self.assertEqual((await self.call(agent, "get_agent_work_queue"))["unread_replies"], [])
            await self.call(agent, "review_checkpoint", attempt_id="try-one", score=45,
                            feedback="Explicá qué ocurre si dos filas comparten la clave.")
            await self.call(agent, "review_checkpoint", attempt_id="reflection", coherence="coherent",
                            feedback="La duración que contás es coherente con la práctica que describiste.")
            premature = {goal["id"]: goal for goal in habits.situation(day)["goals"]}
            self.assertIsNone(premature[ids["learning"]]["reached"])
            self.assertIsNone(premature[ids["subjective"]]["reached"])
            self.assertIn("45/100", read("/trayecto"))
            post("/trayecto", "try-two", checkpoint_id="concepts", body="Distingue cada fila de la tabla.")
            post("/trayecto", "db-model", checkpoint_id="final-db", body="Libro 1—N préstamo.")
            assessment = {"attempt_id": "try-two", "score": 85, "feedback": "Identificaste bien cada fila."}
            self.assertEqual(await self.call(agent, "review_checkpoint", **assessment),
                             await self.call(agent, "review_checkpoint", **assessment))
            await self.call(agent, "review_checkpoint", attempt_id="db-model", score=90,
                            feedback="La relación y su cardinalidad están justificadas.")
            post("/trayecto", "reflection-final", checkpoint_id="subjective", report="met",
                 body="Ya me siento más cómodo. Presenté tres veces y pude responder las preguntas.")
            await self.call(agent, "review_checkpoint", attempt_id="reflection-final", coherence="coherent",
                            feedback="Tu experiencia es coherente con las presentaciones que contaste.")
            await self.call(agent, "publish_character_profile", event_id="profile",
                            title="Aprendiz de datos", summary="Modelaste préstamos de una biblioteca.",
                            checkpoint_ids=["final-db"])
            evidence = await self.call(agent, "get_character_evidence", day=day)
            self.assertIn("checkpoint:physical", {item["id"] for item in evidence["evidence"]})
            self.assertIn("reply:reply", {item["id"] for item in evidence["evidence"]})
            snapshot = {
                "event_id": "character-v1", "title": "Aprendiz de datos",
                "summary": "Modelaste préstamos de una biblioteca y sostuviste una caminata.",
                "avatar": {"shape": "custom", "name": "Libro de datos", "palette": "violet",
                           "reason": "El modelo de datos guía la forma.", "sprite": SPRITE},
                "stats": [
                    {"key": "sql", "name": "SQL", "kind": "skill",
                     "summary": "Evaluación de modelado relacional.", "evidence_ids": ["checkpoint:final-db"],
                     "reading_id": "checkpoint:final-db"},
                    {"key": "resistencia", "name": "Resistencia", "kind": "interest",
                     "summary": "La caminata es un punto de partida para medir la resistencia.",
                     "evidence_ids": ["checkpoint:physical"]},
                ],
            }
            unsupported = {**snapshot, "stats": snapshot["stats"][:1]}
            self.assertTrue((await agent.call_tool("publish_character_snapshot", unsupported)).isError)
            self.assertEqual(await self.call(agent, "publish_character_snapshot", **snapshot),
                             await self.call(agent, "publish_character_snapshot", **snapshot))
            character = await self.call(agent, "get_character")
            self.assertEqual(character["xp"], 125)
            self.assertEqual(character["level"], 2)
            self.assertEqual(character["profile"]["checkpoint_ids"], ["final-db"])
            self.assertEqual(character["avatar"]["name"], "Libro de datos")
            self.assertEqual([(item["name"], item["state"]) for item in character["stats"]],
                             [("SQL", "observada"), ("Resistencia", "por medir")])
            self.assertEqual(character["stats"][0]["reading"]["value"], 90)
            self.assertEqual(len((await self.call(agent, "get_checkpoint_attempts",
                                                  checkpoint_id="concepts"))["attempts"]), 2)
            self.assertEqual((await self.call(agent, "get_agent_work_queue"))["pending_reviews"], [])
            await self.call(agent, "finish_requested_analysis", analysis_id=analysis_id, lease=assigned["lease"],
                            state="completed", summary="Se actualizó tu ficha con las evaluaciones.")
            self.assertIn("Análisis completado", read("/personaje"))

        goals = {goal["id"]: goal for goal in habits.situation(day)["goals"]}
        self.assertEqual(goals[ids["learning"]]["reached"], day)
        self.assertEqual(goals[ids["physical"]]["reached"], yesterday)
        self.assertIn("Alcanzado según tu informe", read("/trayecto"))
        self.assertIn("Capítulo 2", read("/bandeja"))
        self.assertIn("Aprendiz de datos", read("/personaje"))
        self.assertIn("Libro de datos", read("/personaje"))
        self.assertIn("Tu momento actual", read("/personaje"))
        with urlopen(url + "/personaje/sprite.png?snapshot=character-v1", timeout=5) as image:
            self.assertEqual(image.headers.get_content_type(), "image/png")
            self.assertEqual(image.read(8), b"\x89PNG\r\n\x1a\n")
        post("/trayecto", "corrected-report", checkpoint_id="money", report="progress")
        self.assertIn("100 XP en total", read("/personaje"))
