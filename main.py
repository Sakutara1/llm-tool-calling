"""Python skript, který zavolá LLM API, nechá model použít nástroj a výsledek
nástroje vrátí zpět modelu, aby z něj sestavil odpověď.

Průběh (tzv. tool-use smyčka):

    uživatel ──otázka──▶ LLM
    LLM ──"zavolej calculate('...')"──▶ skript       (stop_reason = "tool_use")
    skript spustí funkci v Pythonu
    skript ──tool_result s výsledkem──▶ LLM
    LLM ──finální odpověď──▶ uživatel                (stop_reason = "end_turn")

Spuštění:
    python main.py "Kolik je 17 % z 2 450 Kč a kolik zbyde po odečtení?"
    python main.py            # bez argumentu se zeptá interaktivně
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, List

import anthropic

from tools import TOOL_DEFINITIONS, ToolError, run_tool

MODEL = "claude-opus-5-5"
MAX_TOKENS = 16000
# Pojistka proti nekonečné smyčce, kdyby model volal nástroje pořád dokola.
MAX_TOOL_ROUNDS = 10

SYSTEM_PROMPT = (
    "Jsi užitečný asistent. Na každý výpočet použij nástroj `calculate` "
    "a nepočítej z hlavy. Na otázky, které závisí na dnešním datu nebo čase, "
    "použij `get_current_datetime`. Odpovídej česky a stručně."
)


def ask_llm(client: anthropic.Anthropic, question: str, verbose: bool = True) -> str:
    """Pošle otázku modelu, obslouží volání nástrojů a vrátí finální odpověď."""
    messages: List[Any] = [{"role": "user", "content": question}]

    for round_no in range(1, MAX_TOOL_ROUNDS + 1):
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=SYSTEM_PROMPT,
            tools=TOOL_DEFINITIONS,
            messages=messages,
            output_config={"effort": "medium"},
            # Když bezpečnostní filtr dotaz odmítne, API ho samo zkusí na
            # doporučeném záložním modelu (server-side fallback).
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

        if verbose:
            print(f"\n[kolo {round_no}] stop_reason = {response.stop_reason}")

        if response.stop_reason == "refusal":
            raise RuntimeError("Model odmítl na dotaz odpovědět.")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("Odpověď narazila na limit max_tokens.")

        # Odpověď modelu (včetně bloků tool_use) vždy přidáme do historie -
        # API je bezstavové, takže mu příště posíláme celou konverzaci.
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            return "".join(b.text for b in response.content if b.type == "text").strip()

        if response.stop_reason == "pause_turn":
            continue

        # stop_reason == "tool_use": model chce zavolat jeden nebo víc nástrojů.
        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue
            if verbose:
                print(f"  → model volá nástroj {block.name}({block.input})")
            try:
                output = run_tool(block.name, block.input)
                is_error = False
            except ToolError as exc:
                output = f"Chyba: {exc}"
                is_error = True
            if verbose:
                print(f"  ← výsledek nástroje: {output}")
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,  # musí sedět s id bloku tool_use
                    "content": output,
                    "is_error": is_error,
                }
            )

        # Všechny výsledky vracíme modelu najednou v jedné user zprávě.
        messages.append({"role": "user", "content": tool_results})

    raise RuntimeError(f"Model nedokončil odpověď ani po {MAX_TOOL_ROUNDS} kolech nástrojů.")


def main() -> int:
    parser = argparse.ArgumentParser(description="LLM + nástroj (tool use) demo")
    parser.add_argument("question", nargs="*", help="Otázka pro model")
    parser.add_argument("-q", "--quiet", action="store_true", help="Vypsat jen finální odpověď")
    args = parser.parse_args()

    question = " ".join(args.question).strip() or input("Tvoje otázka: ").strip()
    if not question:
        print("Nezadal jsi žádnou otázku.", file=sys.stderr)
        return 2

    # Klíč se čte z proměnné prostředí ANTHROPIC_API_KEY - nikdy ho nepiš do kódu.
    client = anthropic.Anthropic()

    try:
        answer = ask_llm(client, question, verbose=not args.quiet)
    except anthropic.AuthenticationError:
        print("Neplatný API klíč. Zkontroluj ANTHROPIC_API_KEY.", file=sys.stderr)
        return 1
    except anthropic.RateLimitError:
        print("Překročen limit požadavků, zkus to za chvíli.", file=sys.stderr)
        return 1
    except anthropic.APIStatusError as exc:
        print(f"Chyba API ({exc.status_code}): {exc.message}", file=sys.stderr)
        return 1
    except anthropic.APIConnectionError:
        print("Nepodařilo se spojit s API. Zkontroluj připojení.", file=sys.stderr)
        return 1
    except TypeError as exc:
        # SDK hlásí chybějící přihlašovací údaje jako TypeError.
        if "authentication" in str(exc).lower() or "api_key" in str(exc).lower():
            print("Chybí API klíč. Nastav proměnnou ANTHROPIC_API_KEY.", file=sys.stderr)
            return 1
        raise
    except RuntimeError as exc:
        print(f"Chyba: {exc}", file=sys.stderr)
        return 1

    if not args.quiet:
        print("\n=== Odpověď ===")
    print(answer)
    return 0


if __name__ == "__main__":
    sys.exit(main())
