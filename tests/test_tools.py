import json
import math
import unittest

from tools import ToolError, calculate, get_current_datetime, run_tool


class CalculateTests(unittest.TestCase):
    def test_basic_arithmetic(self):
        self.assertEqual(calculate("2 + 3 * 4")["result"], 14)
        self.assertEqual(calculate("(2 + 3) * 4")["result"], 20)
        self.assertEqual(calculate("2450 * 0.17")["result"], 416.5)  # bez šumu plovoucí čárky

    def test_functions_and_constants(self):
        self.assertEqual(calculate("sqrt(144)")["result"], 12)
        self.assertAlmostEqual(calculate("sin(pi / 2)")["result"], 1.0)
        self.assertEqual(calculate("factorial(5)")["result"], 120)

    def test_caret_means_power(self):
        self.assertEqual(calculate("2^10")["result"], 1024)

    def test_division_by_zero(self):
        with self.assertRaises(ToolError):
            calculate("1 / 0")

    def test_rejects_code_injection(self):
        for expr in ("__import__('os').system('ls')", "open('x')", "().__class__", "'a' * 3"):
            with self.subTest(expr=expr), self.assertRaises(ToolError):
                calculate(expr)

    def test_rejects_huge_numbers(self):
        with self.assertRaises(ToolError):
            calculate("9 ** 999999")
        with self.assertRaises(ToolError):
            calculate("factorial(100000)")

    def test_invalid_syntax(self):
        with self.assertRaises(ToolError):
            calculate("2 +")


class DatetimeTests(unittest.TestCase):
    def test_valid_timezone(self):
        result = get_current_datetime("Europe/Prague")
        self.assertEqual(result["timezone"], "Europe/Prague")
        self.assertIn("T", result["iso"])

    def test_invalid_timezone(self):
        with self.assertRaises(ToolError):
            get_current_datetime("Mars/Olympus")


class RunToolTests(unittest.TestCase):
    def test_returns_json(self):
        data = json.loads(run_tool("calculate", {"expression": "sqrt(2)"}))
        self.assertAlmostEqual(data["result"], math.sqrt(2))

    def test_unknown_tool(self):
        with self.assertRaises(ToolError):
            run_tool("delete_everything", {})

    def test_bad_arguments(self):
        with self.assertRaises(ToolError):
            run_tool("calculate", {"wrong": "1+1"})


if __name__ == "__main__":
    unittest.main()
