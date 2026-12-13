# LLM + nástroj (tool use) v Pythonu

Domácí úkol č. 1 z kurzu **Vibe Coding** (Labaverse).

> Napiš Python skript, který zavolá LLM API, použije nástroj (např. výpočetní funkci) a vrátí odpověď zpět LLM.

Skript pošle otázku modelu **Claude** (Anthropic API). Model si sám řekne, že chce zavolat nástroj. Skript nástroj spustí v Pythonu, výsledek vrátí modelu a model z něj sestaví finální odpověď.

## Jak to funguje

```
uživatel ──otázka──────────────────────────▶ LLM
LLM ──"zavolej calculate('2450 * 0.17')"───▶ skript     stop_reason = "tool_use"
skript spustí funkci calculate() v Pythonu
skript ──tool_result {"result": 416.5}─────▶ LLM
LLM ──"17 % z 2 450 Kč je 416,50 Kč."──────▶ uživatel   stop_reason = "end_turn"
```

Smyčka v [`main.py`](main.py) běží, dokud model chce volat nástroje (`stop_reason == "tool_use"`). Pokud model v jednom kroku zavolá víc nástrojů, všechny výsledky se mu vrátí najednou v jedné zprávě. Když nástroj selže (např. dělení nulou), dostane model chybu s `is_error: true` a může se opravit.

### Nástroje ([`tools.py`](tools.py))

| Nástroj | Co dělá |
|---|---|
| `calculate` | Bezpečně spočítá matematický výraz: `+ - * / // % **`, závorky, `pi`, `e`, `sqrt`, `sin`, `cos`, `log`, `factorial`… Nepoužívá `eval()`. Výraz se rozparsuje na AST a povolí se jen čísla, operátory a vyjmenované funkce. |
| `get_current_datetime` | Vrátí aktuální datum a čas v zadaném časovém pásmu. Model sám aktuální čas nezná. |

Každý nástroj má JSON Schema definici se `strict: true`. API tím zaručí, že parametry od modelu přesně odpovídají schématu.

## Instalace

Potřebuješ Python 3.9 nebo novější.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

API klíč si vytvoř na [platform.claude.com](https://platform.claude.com/) a nastav ho do proměnné prostředí (do kódu ho nepiš):

```bash
export ANTHROPIC_API_KEY="sk-ant-..."
```

## Spuštění

```bash
python main.py "Kolik je 17 % z 2 450 Kč a kolik zbyde po odečtení?"
```

Skutečné výstupy (spuštěno 13. 12. 2026 proti Anthropic API, model `claude-opus-5-5`):

**1. Výpočet:** model zavolá kalkulačku dvakrát v jednom kroku, dostane oba výsledky a odpoví.

```
$ python main.py "Kolik je 17 % z 2 450 Kč a kolik zbyde po odečtení?"

[kolo 1] stop_reason = tool_use
  → model volá nástroj calculate({'expression': '2450 * 0.17'})
  ← výsledek nástroje: {"expression": "2450 * 0.17", "result": 416.5}
  → model volá nástroj calculate({'expression': '2450 - 2450 * 0.17'})
  ← výsledek nástroje: {"expression": "2450 - 2450 * 0.17", "result": 2033.5}

[kolo 2] stop_reason = end_turn

=== Odpověď ===
- **17 % z 2 450 Kč je 416,50 Kč.**
- **Po odečtení zbyde 2 033,50 Kč.**
```

**2. Dva různé nástroje za sebou:** model si nejdřív zjistí dnešní datum a pak s ním počítá.

```
$ python main.py "Kolik dní zbývá do konce roku?"

[kolo 1] stop_reason = tool_use
  → model volá nástroj get_current_datetime({'timezone': 'Europe/Prague'})
  ← výsledek nástroje: {"timezone": "Europe/Prague", "iso": "2026-12-13T20:37:07+01:00", "weekday": "Sunday"}

[kolo 2] stop_reason = tool_use
  → model volá nástroj calculate({'expression': '31 - 13'})
  ← výsledek nástroje: {"expression": "31 - 13", "result": 18}

[kolo 3] stop_reason = end_turn

=== Odpověď ===
Dnes je neděle 13. prosince 2026 a **do 31. prosince zbývá 18 dní**. Dnešek se nepočítá.
Pokud chcete počítat až do Nového roku (1. 1. 2027), je to 19 dní.
```

**3. Chyba nástroje:** kalkulačka vrátí chybu (`is_error: true`) a model s ní dál pracuje.

```
$ python main.py "Spočítej 10 děleno (5 - 5) a vysvětli výsledek."

[kolo 1] stop_reason = tool_use
  → model volá nástroj calculate({'expression': '10 / (5 - 5)'})
  ← výsledek nástroje: Chyba: Dělení nulou.

[kolo 2] stop_reason = end_turn

=== Odpověď ===
Tenhle výraz **nemá výsledek**. Kalkulačka ho odmítla spočítat a vrátila chybu „Dělení nulou“. …
```

Další možnosti:

```bash
python main.py -q "Kolik je odmocnina z 2 na 10 desetinných míst?"   # vypíše jen odpověď
python main.py                                                      # zeptá se interaktivně
```

## Testy

Testy používají falešného klienta, takže běží bez API klíče a nic nestojí:

```bash
python -m unittest discover -s tests -t . -v
```

Ověřují, že:
- výsledek nástroje se vrací modelu se správným `tool_use_id`,
- paralelní volání nástrojů se vrací v jedné zprávě,
- chyba nástroje se modelu posílá jako `is_error: true`,
- kalkulačka nespustí cizí kód (`__import__('os')…`) a odmítne obří výpočty,
- smyčka má horní limit a nezacyklí se.

## Technické poznámky

- Model: `claude-opus-5-5`, nastavení `effort: "medium"`.
- Smyčka je napsaná ručně, ne přes pomocníka SDK. Je tak vidět každý krok: volání nástroje, jeho výsledek a návrat výsledku modelu.
- Zapnutý je server-side fallback (`fallbacks: "default"`). Když bezpečnostní filtr dotaz odmítne, API ho samo zkusí na záložním modelu. Pokud odmítne i ten, skript vypíše chybu.
