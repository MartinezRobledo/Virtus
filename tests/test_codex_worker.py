import json
import unittest

from virtus.codex_worker import WorkerError, parse_analysis


def completed_item(item):
    return json.dumps({"type": "item.completed", "item": item})


def tool_call(name, server="virtus", status="completed", is_error=False):
    return completed_item({
        "type": "mcp_tool_call", "server": server, "tool": name, "status": status,
        "result": {"is_error": is_error},
    })


class CodexWorkerOutput(unittest.TestCase):
    def test_publishes_last_message_after_both_data_queries(self):
        output = "\n".join((
            completed_item({"type": "agent_message", "text": "Voy a revisar."}),
            tool_call("get_planning_context"),
            tool_call("get_monitoring_summary"),
            completed_item({"type": "agent_message", "text": "Hay registros de actividad."}),
        ))
        self.assertEqual(parse_analysis(output), "Hay registros de actividad.")

    def test_rejects_missing_or_unsuccessful_data_queries(self):
        plan = tool_call("get_planning_context")
        message = completed_item({"type": "agent_message", "text": "Análisis listo."})
        for summary in (
            tool_call("get_monitoring_summary", server="other"),
            tool_call("get_monitoring_summary", status="failed"),
            tool_call("get_monitoring_summary", is_error=True),
        ):
            with self.subTest(summary=summary), self.assertRaises(WorkerError):
                parse_analysis("\n".join((plan, summary, message)))
