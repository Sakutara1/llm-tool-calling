"""Test tool-use smyčky s falešným klientem, aby šel spustit bez API klíče."""

import copy
import json
import unittest
from types import SimpleNamespace as NS

from main import ask_llm


def tool_use(block_id, name, tool_input):
    return NS(type="tool_use", id=block_id, name=name, input=tool_input)


def text(value):
    return NS(type="text", text=value)


class FakeClient:
    """Vrací předpřipravené odpovědi a ukládá si, co mu skript poslal."""

    def __init__(self, responses):
        self._responses = list(responses)
        self.requests = []
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        return self._responses.pop(0)


class AskLlmTests(unittest.TestCase):
    def test_tool_result_is_sent_back_to_model(self):
        client = FakeClient(
            [
                NS(stop_reason="tool_use", content=[text("Spočítám to."), tool_use("tu_1", "calculate", {"expression": "2450 * 0.17"})]),
                NS(stop_reason="end_turn", content=[text("17 % z 2 450 Kč je 416,50 Kč.")]),
            ]
        )

        answer = ask_llm(client, "Kolik je 17 % z 2450?", verbose=False)

        self.assertEqual(answer, "17 % z 2 450 Kč je 416,50 Kč.")
        self.assertEqual(len(client.requests), 2)

        # Druhý požadavek musí obsahovat výsledek nástroje se správným id.
        last_message = client.requests[1]["messages"][-1]
        self.assertEqual(last_message["role"], "user")
        result = last_message["content"][0]
        self.assertEqual(result["type"], "tool_result")
        self.assertEqual(result["tool_use_id"], "tu_1")
        self.assertFalse(result["is_error"])
        self.assertAlmostEqual(json.loads(result["content"])["result"], 416.5)

        # Nástroje i model se posílají v každém požadavku.
        self.assertEqual(client.requests[0]["model"], "claude-opus-5-5")
        self.assertEqual({t["name"] for t in client.requests[0]["tools"]}, {"calculate", "get_current_datetime"})

    def test_parallel_tool_calls_return_in_one_message(self):
        client = FakeClient(
            [
                NS(
                    stop_reason="tool_use",
                    content=[
                        tool_use("a", "calculate", {"expression": "1+1"}),
                        tool_use("b", "get_current_datetime", {"timezone": "Europe/Prague"}),
                    ],
                ),
                NS(stop_reason="end_turn", content=[text("Hotovo.")]),
            ]
        )
        ask_llm(client, "x", verbose=False)
        results = client.requests[1]["messages"][-1]["content"]
        self.assertEqual([r["tool_use_id"] for r in results], ["a", "b"])

    def test_tool_error_is_reported_to_model(self):
        client = FakeClient(
            [
                NS(stop_reason="tool_use", content=[tool_use("tu_1", "calculate", {"expression": "1/0"})]),
                NS(stop_reason="end_turn", content=[text("Nulou dělit nejde.")]),
            ]
        )
        ask_llm(client, "1/0", verbose=False)
        result = client.requests[1]["messages"][-1]["content"][0]
        self.assertTrue(result["is_error"])
        self.assertIn("Dělení nulou", result["content"])

    def test_refusal_raises(self):
        client = FakeClient([NS(stop_reason="refusal", content=[])])
        with self.assertRaises(RuntimeError):
            ask_llm(client, "x", verbose=False)

    def test_loop_has_upper_bound(self):
        endless = NS(stop_reason="tool_use", content=[tool_use("t", "calculate", {"expression": "1"})])
        client = FakeClient([endless] * 20)
        with self.assertRaises(RuntimeError):
            ask_llm(client, "x", verbose=False)


if __name__ == "__main__":
    unittest.main()
