"""Conserva el inicio común y verifica la evolución de estadísticas personales."""
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from virtus import analysis_queue, character, monitoring, pixel_art, store

SPRITE = {
    "colors": ["#14253d", "#f4a870", "#ffe5ae", "#6e4b47"],
    "rows": ["............", "..111111....", "..122221....", "..122221....",
             "..123321....", "..122221....", "..111110....", "..100000....",
             "..000000....", "............", "............", "............"],
}


class CharacterFlow(unittest.TestCase):
    def test_common_start_and_distinct_forms(self):
        self.assertEqual(pixel_art.render("caterpillar", "forest"), pixel_art.render("caterpillar", "amber"))
        forms = ("caterpillar", "cocoon", *character.SHAPES)
        self.assertEqual(len({pixel_art.render(form, "forest") for form in forms}), len(forms))

    def test_measurement_comparison_preserves_source_and_day(self):
        now = datetime(2026, 10, 14, 18, tzinfo=store.ZONE)
        with (TemporaryDirectory() as directory, patch.object(store, "DB", Path(directory) / "virtus.sqlite3"),
              patch.object(store, "now", return_value=now)):
            store.initialize()
            device, token = monitoring.pair("Motorola")
            self.assertEqual(character.overview()["avatar"]["shape"], "caterpillar")
            previous = self.steps("2026-10-10", 6000)
            current = self.steps("2026-10-13", 7500)
            monitoring.ingest(token, {"samples": [previous, current], "reports": []})
            refs = [f'sample:{device}:health_steps:{item["key"]}' for item in (previous, current)]
            avatar = {"shape": "caterpillar", "palette": "aqua", "reason": "Ya aparecen mediciones de caminatas."}
            stat = {"key": "pasos-dia", "name": "Actividad diaria", "kind": "state",
                    "summary": "Pasos totales registrados.", "evidence_ids": refs, "reading_id": refs[0]}
            character.publish("first", "Caminante", "Comenzaste a reconocer tu ritmo.", avatar, [stat])
            stat["reading_id"] = refs[1]
            avatar.update(shape="custom", name="Libro viajero", sprite=SPRITE)
            character.publish("second", "Explorador", "Tus caminatas están ganando regularidad.", avatar, [stat])
            result = character.overview()
            self.assertEqual(result["stats"][0]["comparison"], {"day": "2026-10-10", "value": 6000, "delta": 1500})
            self.assertEqual([item["name"] for item in result["evolution"]], ["Libro viajero"])
            self.assertTrue(character.sprite_for("second").startswith(b"\x89PNG"))

    @staticmethod
    def steps(day, value):
        low, high = monitoring.day_range(day, day)
        return {"feed": "health_steps", "key": day, "start_ms": low, "end_ms": high,
                "observed_ms": high, "subject": "Health Connect", "amount": value}


class AnalysisQueueFlow(unittest.TestCase):
    def test_unfinished_assignment_can_be_reclaimed(self):
        now = datetime(2026, 10, 14, 18, tzinfo=store.ZONE)
        with (TemporaryDirectory() as directory, patch.object(store, "DB", Path(directory) / "virtus.sqlite3"),
              patch.object(store, "now", return_value=now)):
            store.initialize()
            event = analysis_queue.request()
            self.assertEqual(analysis_queue.request(), event)
            first = analysis_queue.claim()
            self.assertIsNone(analysis_queue.claim())
            with patch.object(store, "now", return_value=now + timedelta(minutes=31)):
                self.assertEqual(analysis_queue.latest()["state"], "pending")
                second = analysis_queue.claim()
                self.assertEqual(second["id"], event["id"])
                with self.assertRaises(ValueError):
                    analysis_queue.finish(first["id"], first["lease"], "completed", "Resultado demorado.")
                result = analysis_queue.finish(second["id"], second["lease"], "completed", "Resultado vigente.")
                self.assertEqual(analysis_queue.latest(), result)
