"""Nástroje (tools), které může LLM zavolat.

Každý nástroj má dvě části:
  1. JSON Schema definici, kterou posíláme do API (model z ní ví, co nástroj umí
     a jaké parametry čeká),
  2. obyčejnou Python funkci, která nástroj skutečně provede na naší straně.
"""

from __future__ import annotations

import ast
import json
import math
import operator
from datetime import datetime
from typing import Any, Callable, Dict
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ToolError(Exception):
    """Chyba při běhu nástroje - pošle se modelu jako tool_result s is_error=True."""


# ---------------------------------------------------------------------------
# Nástroj 1: kalkulačka
# ---------------------------------------------------------------------------
# Výraz NEvyhodnocujeme přes eval() (to by šlo zneužít ke spuštění libovolného
# kódu). Místo toho ho rozparsujeme na AST a povolíme jen čísla, aritmetické
# operátory a pár matematických funkcí.

_BIN_OPS: Dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS: Dict[type, Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_FUNCTIONS: Dict[str, Callable[..., Any]] = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,  # log(x) = přirozený, log(x, základ)
    "log10": math.log10,
    "exp": math.exp,
    "abs": abs,
    "round": round,
    "floor": math.floor,
    "ceil": math.ceil,
    "factorial": math.factorial,
}

_CONSTANTS: Dict[str, float] = {"pi": math.pi, "e": math.e}

_MAX_EXPONENT = 1000
_MAX_FACTORIAL = 1000
_MAX_EXPRESSION_LENGTH = 500


def _eval_node(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ToolError(f"Nepovolená hodnota: {node.value!r}")
        return node.value

    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_EXPONENT:
            raise ToolError(f"Exponent je příliš velký (max {_MAX_EXPONENT}).")
        return _BIN_OPS[type(node.op)](left, right)

    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_node(node.operand))

    if isinstance(node, ast.Name):
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        raise ToolError(f"Neznámá proměnná: {node.id}")

    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        name = node.func.id
        if name not in _FUNCTIONS:
            raise ToolError(f"Nepovolená funkce: {name}")
        if node.keywords:
            raise ToolError("Pojmenované argumenty nejsou podporované.")
        args = [_eval_node(arg) for arg in node.args]
        if name == "factorial" and args and args[0] > _MAX_FACTORIAL:
            raise ToolError(f"Faktoriál je povolený jen do {_MAX_FACTORIAL}.")
        return _FUNCTIONS[name](*args)

    raise ToolError(f"Nepodporovaná část výrazu: {type(node).__name__}")


def calculate(expression: str) -> dict:
    """Bezpečně vyhodnotí matematický výraz a vrátí výsledek."""
    if len(expression) > _MAX_EXPRESSION_LENGTH:
        raise ToolError(f"Výraz je delší než {_MAX_EXPRESSION_LENGTH} znaků.")
    # Model občas použije ^ pro mocninu; v Pythonu je to XOR, takže ho převedeme.
    normalized = expression.replace("^", "**")
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise ToolError(f"Neplatný výraz: {exc.msg}") from exc
    try:
        result = _eval_node(tree)
    except ZeroDivisionError as exc:
        raise ToolError("Dělení nulou.") from exc
    except (ValueError, OverflowError, TypeError) as exc:
        raise ToolError(f"Výraz nelze spočítat: {exc}") from exc
    if isinstance(result, float):
        if not math.isfinite(result):
            raise ToolError("Výsledek není konečné číslo.")
        # Odstraní šum plovoucí čárky, např. 2450 * 0.17 = 416.50000000000006 -> 416.5
        result = float(f"{result:.15g}")
    return {"expression": expression, "result": result}


# ---------------------------------------------------------------------------
# Nástroj 2: aktuální datum a čas
# ---------------------------------------------------------------------------
# LLM nezná aktuální čas, proto je to klasický příklad dat, která mu musí dodat
# nástroj.


def get_current_datetime(timezone: str = "Europe/Prague") -> dict:
    """Vrátí aktuální datum a čas v zadaném časovém pásmu (IANA název)."""
    try:
        now = datetime.now(ZoneInfo(timezone))
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ToolError(f"Neznámé časové pásmo: {timezone}") from exc
    return {
        "timezone": timezone,
        "iso": now.isoformat(timespec="seconds"),
        "weekday": now.strftime("%A"),
    }


# ---------------------------------------------------------------------------
# Definice pro API a dispatcher
# ---------------------------------------------------------------------------
# strict=True zaručí, že vstup od modelu přesně odpovídá schématu
# (schéma pak musí mít additionalProperties: false a vyjmenované required).

TOOL_DEFINITIONS = [
    {
        "name": "calculate",
        "description": (
            "Přesně spočítá matematický výraz. Použij pro každý výpočet, "
            "místo počítání z hlavy. Podporuje + - * / // % **, závorky, "
            "konstanty pi a e a funkce sqrt, sin, cos, tan, log, log10, exp, "
            "abs, round, floor, ceil, factorial. Úhly jsou v radiánech."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "expression": {
                    "type": "string",
                    "description": "Výraz v syntaxi Pythonu, např. '(1250 * 0.21) + sqrt(144)'.",
                }
            },
            "required": ["expression"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "get_current_datetime",
        "description": (
            "Vrátí aktuální datum, čas a den v týdnu. Použij, kdykoli otázka "
            "závisí na dnešním datu nebo aktuálním čase."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "timezone": {
                    "type": "string",
                    "description": "IANA časové pásmo, např. 'Europe/Prague' nebo 'America/New_York'.",
                }
            },
            "required": ["timezone"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]

_TOOL_FUNCTIONS: Dict[str, Callable[..., dict]] = {
    "calculate": calculate,
    "get_current_datetime": get_current_datetime,
}


def run_tool(name: str, tool_input: dict) -> str:
    """Spustí nástroj podle jména a vrátí výsledek jako JSON text.

    Při chybě vyhodí ToolError - volající ji pošle modelu jako is_error=True,
    aby se model mohl opravit (např. přepsat špatný výraz).
    """
    func = _TOOL_FUNCTIONS.get(name)
    if func is None:
        raise ToolError(f"Neznámý nástroj: {name}")
    try:
        result = func(**tool_input)
    except TypeError as exc:
        raise ToolError(f"Špatné parametry pro {name}: {exc}") from exc
    return json.dumps(result, ensure_ascii=False)
