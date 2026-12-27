#!/usr/bin/env python
"""Jedan upit kroz pravi Claude, za ručnu proveru.

    printf '# Transkript\n...\n# Zadatak\n...\n' | python scripts/ask_once.py pitanja

Čita upit sa stdin-a, učitava Settings iz okruženja (SB_ promenljive) i ispisuje
delove odgovora kako stižu.
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sb.brain import BrainError, stream_answer  # noqa: E402
from sb.config import load_settings  # noqa: E402
from sb.prompts import BUTTONS  # noqa: E402


async def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in BUTTONS:
        print(f"Upotreba: ask_once.py <{'|'.join(BUTTONS)}>", file=sys.stderr)
        return 2
    prompt = sys.stdin.read()
    try:
        async for chunk in stream_answer(load_settings(os.environ), BUTTONS[sys.argv[1]], prompt):
            print(chunk, end="", flush=True)
    except BrainError as exc:
        print(f"\nGREŠKA: {exc}", file=sys.stderr)
        return 1
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
