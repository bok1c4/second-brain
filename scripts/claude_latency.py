#!/usr/bin/env python
"""Meri koliko prođe do prvog teksta i do celog odgovora kroz `claude -p`.

    python scripts/claude_latency.py

Za svaki model (sonnet, opus, haiku) tri puta šalje isti upit: oko 1500 reči
transkripta iz data/proba.large-v3.txt i zadatak za dugme Pitanja. Ispisuje
tabelu sa medijanama. Radi pod prijavom pretplatom: podproces ne nasleđuje
ANTHROPIC_API_KEY ni ANTHROPIC_AUTH_TOKEN, i nikad ne koristi --bare.
"""
from __future__ import annotations

import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ["sonnet", "opus", "haiku"]
RUNS = 3
WORDS = 1500
TIMEOUT_S = 180
STRIP_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")

RULES = """Ti si pomoćnik u prodajnom razgovoru. Odgovaraš na srpskom, latinicom.
1. Počni odeljkom "Klijent je rekao:" sa najviše 3 doslovna citata iz transkripta, svaki sa vremenom u zagradi.
2. Sve što ne potiče iz transkripta ili iz priloženog znanja označi rečju PROVERITI.
3. Ne izmišljaj činjenice o konkretnim proizvodima, API-jima, cenama ili rokovima.
4. Skicu rešenja uvek označi kao pretpostavku i nabroj pretpostavke.
5. Drži se ograničenja dužine navedenog u zadatku.
"""
TASK = "Daj tačno 3 sledeća pitanja koja treba postaviti klijentu, najvažnije prvo, svako u jednoj rečenici. Najviše 180 reči."


def build_prompt() -> str:
    lines = (ROOT / "data" / "proba.large-v3.txt").read_text(encoding="utf-8").splitlines()
    lines = [f"{line.split(']')[0]}] Klijent:{line.split(']', 1)[1]}" for line in lines if "]" in line]
    out: list[str] = []
    count = 0
    while count < WORDS:
        for line in lines:
            out.append(line)
            count += len(line.split())
            if count >= WORDS:
                break
    return "# Transkript\n" + "\n".join(out) + "\n\n# Zadatak\n" + TASK + "\n"


def run_once(model: str, prompt: str, cwd: Path, rules: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in STRIP_ENV}
    argv = [
        "claude", "-p", "--model", model, "--output-format", "stream-json", "--verbose",
        "--include-partial-messages", "--tools", "", "--max-turns", "1",
        "--disable-slash-commands", "--strict-mcp-config", "--no-session-persistence",
        "--system-prompt-file", str(rules),
    ]
    started = time.monotonic()
    proc = subprocess.Popen(
        argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
    )
    assert proc.stdin and proc.stdout
    proc.stdin.write(prompt)
    proc.stdin.close()
    out: dict = {"model": model, "first_text_s": None, "total_s": None, "error": None,
                 "resolved": None, "api_key_source": None, "words": 0, "starts_ok": False}
    for line in proc.stdout:
        now = time.monotonic() - started
        if now > TIMEOUT_S:
            proc.kill()
            out["error"] = f"isteklo vreme ({TIMEOUT_S} s)"
            break
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = obj.get("type")
        if kind == "system" and obj.get("subtype") == "init":
            out["resolved"], out["api_key_source"] = obj.get("model"), obj.get("apiKeySource")
        elif kind == "stream_event":
            delta = (obj.get("event") or {}).get("delta") or {}
            if delta.get("type") == "text_delta" and out["first_text_s"] is None:
                out["first_text_s"] = now
        elif kind == "result":
            out["total_s"] = now
            text = obj.get("result") or ""
            if obj.get("is_error"):
                out["error"] = text or obj.get("subtype") or "greška"
            out["words"] = len(text.split())
            out["starts_ok"] = text.lstrip().startswith("Klijent je rekao:")
            break
    proc.wait(timeout=30)
    if out["total_s"] is None and out["error"] is None:
        out["error"] = f"proces izašao bez rezultata (kod {proc.returncode})"
    return out


def main() -> int:
    cwd = ROOT / "data" / "claude-cwd"
    cwd.mkdir(parents=True, exist_ok=True)
    rules = ROOT / "data" / "rules.txt"
    rules.write_text(RULES, encoding="utf-8")
    prompt = build_prompt()
    print(f"Upit: {len(prompt.split())} reči, {len(prompt)} znakova. {RUNS} ponavljanja po modelu.\n")
    rows = []
    for model in MODELS:
        runs = []
        for n in range(RUNS):
            r = run_once(model, prompt, cwd, rules)
            runs.append(r)
            first = f"{r['first_text_s']:.1f}" if r["first_text_s"] is not None else "—"
            total = f"{r['total_s']:.1f}" if r["total_s"] is not None else "—"
            print(f"  {model} #{n + 1}: prvi tekst {first} s, ceo odgovor {total} s, "
                  f"{r['words']} reči, format {'da' if r['starts_ok'] else 'NE'}, "
                  f"apiKeySource={r['api_key_source']}"
                  + (f", GREŠKA: {r['error']}" if r["error"] else ""), flush=True)
        ok = [r for r in runs if not r["error"] and r["first_text_s"] is not None]
        rows.append((model, runs, ok))
    print("\n| Model | Stvarni model | Prvi tekst, medijana (s) | Prvi tekst, raspon (s) | Ceo odgovor, medijana (s) | Reči, medijana | Počinje sa \"Klijent je rekao:\" | Uspelo |")
    print("|---|---|---|---|---|---|---|---|")
    for model, runs, ok in rows:
        if not ok:
            print(f"| `{model}` | {runs[0]['resolved']} | — | — | — | — | — | 0/{RUNS} |")
            continue
        firsts = [r["first_text_s"] for r in ok]
        totals = [r["total_s"] for r in ok]
        print(f"| `{model}` | {ok[0]['resolved']} | {statistics.median(firsts):.1f} | "
              f"{min(firsts):.1f}–{max(firsts):.1f} | {statistics.median(totals):.1f} | "
              f"{int(statistics.median([r['words'] for r in ok]))} | "
              f"{sum(r['starts_ok'] for r in ok)}/{len(ok)} | {len(ok)}/{RUNS} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
