"""Claude preko `claude -p`: podproces pod prijavom pretplatom, čitanje toka odgovora.

Nikad `--bare` (traži API ključ), a podproces ne nasleđuje ANTHROPIC_API_KEY ni
ANTHROPIC_AUTH_TOKEN, da se troši pretplata, a ne API.
"""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import AsyncIterator, Mapping

from sb.config import Settings
from sb.prompts import SYSTEM_RULES, Button

# ANTHROPIC_BASE_URL nije ključ, ali je postavlja Claude aplikacija u svojim
# sesijama; bez nje podproces ide istim putem kao iz systemd servisa.
_STRIP_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
              "AWS_BEARER_TOKEN_BEDROCK")
# Sve što bi naplatu prebacilo sa pretplate na API ključ ili drugog dobavljača.
_STRIP_PREFIXES = ("ANTHROPIC_", "CLAUDE_CODE_USE_")
_REAP_WAIT_S = 2.0
_LINE_LIMIT = 32 * 1024 * 1024  # stream-json red može da nosi ceo odgovor
TIMEOUT_LIVE_S = 90.0
TIMEOUT_OTHER_S = 180.0


class BrainError(Exception):
    """Claude nije dao odgovor; poruka je za prikaz u panelu."""


class Final(str):
    """Ceo konačan odgovor, kad se razlikuje od zbira delova koji su već stigli (npr.
    Claude je pre pretrage weba napisao rečenicu koja nije deo odgovora). Zamenjuje ih."""


def claude_argv(settings: Settings, button: Button, system_file: Path) -> list[str]:
    argv = [
        settings.claude_bin, "-p", "--model", settings.claude_model,
        "--output-format", "stream-json", "--verbose", "--include-partial-messages",
        "--disable-slash-commands", "--strict-mcp-config", "--no-session-persistence",
        "--system-prompt-file", str(system_file),
    ]
    if button.web:
        return argv + ["--tools", "WebSearch", "--allowedTools", "WebSearch", "--max-turns", "6"]
    return argv + ["--tools", "", "--max-turns", "1"]


def clean_env(env: Mapping[str, str]) -> dict[str, str]:
    return {k: v for k, v in env.items()
            if k not in _STRIP_ENV and not k.startswith(_STRIP_PREFIXES)}


def parse_line(line: str) -> tuple[str, str] | None:
    """('delta', tekst) | ('done', ceo tekst) | ('error', poruka) | None za ostale redove."""
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    if not isinstance(obj, dict):
        return None
    kind = obj.get("type")
    if kind == "stream_event":
        event = obj.get("event")
        delta = event.get("delta") if isinstance(event, dict) else None
        if isinstance(delta, dict) and delta.get("type") == "text_delta":
            return "delta", str(delta.get("text") or "")
        return None
    if kind == "result":
        text = obj.get("result")
        text = text if isinstance(text, str) else ""
        subtype = str(obj.get("subtype") or "")
        if obj.get("is_error") or (not text and subtype != "success"):
            return "error", text or (f"Claude je vratio grešku ({subtype})" if subtype
                                     else "Claude je vratio grešku")
        return "done", text
    return None


def _timeout_for(button: Button) -> float:
    return TIMEOUT_LIVE_S if button.live and not button.web else TIMEOUT_OTHER_S


async def stream_answer(settings: Settings, button: Button, prompt: str,
                        timeout: float | None = None) -> AsyncIterator[str]:
    """Daje delove teksta kako stižu. BrainError: rezultat sa `is_error`, izlazak
    procesa bez rezultata, ili isteklo vreme."""
    limit_s = _timeout_for(button) if timeout is None else timeout
    data_dir = Path(settings.data_dir).resolve()
    cwd = data_dir / "claude-cwd"
    cwd.mkdir(parents=True, exist_ok=True)
    rules = data_dir / "rules.txt"
    rules.write_text(SYSTEM_RULES, encoding="utf-8")

    argv = claude_argv(settings, button, rules)
    if os.sep in argv[0]:
        argv[0] = str(Path(argv[0]).resolve())  # radni folder podprocesa je drugi
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, cwd=cwd, env=clean_env(os.environ), limit=_LINE_LIMIT,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except OSError as exc:
        raise BrainError(f"Claude Code nije pokrenut: {exc.strerror or exc}") from exc

    async def feed() -> None:
        try:
            proc.stdin.write(prompt.encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            pass  # proces je već izašao; razlog će dati stderr

    # Upit se piše uporedo sa čitanjem, pa rok važi i za proces koji ga ne pročita.
    feed_task = asyncio.create_task(feed())
    stderr_task = asyncio.create_task(proc.stderr.read())
    loop = asyncio.get_running_loop()
    deadline = loop.time() + limit_s
    late = BrainError(f"Claude nije odgovorio za {limit_s:g} s")

    async def within(awaitable):
        try:
            return await asyncio.wait_for(awaitable, max(0.0, deadline - loop.time()))
        except asyncio.TimeoutError:
            raise late from None

    sent = ""
    try:
        while True:
            raw = await within(proc.stdout.readline())
            if not raw:
                break
            parsed = parse_line(raw.decode("utf-8", errors="replace"))
            if parsed is None:
                continue
            kind, text = parsed
            if kind == "delta":
                if text:
                    sent += text
                    yield text
            elif kind == "done":
                if not sent and text:
                    yield text
                elif text and text.strip() != sent.strip():
                    yield Final(text)
                return
            else:
                raise BrainError(text)
        await within(proc.wait())
        detail = (await within(asyncio.shield(stderr_task))).decode("utf-8", errors="replace").strip()
        raise BrainError(detail[-500:] if detail
                         else f"Claude je izašao bez odgovora (kod {proc.returncode})")
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        for task in (feed_task, stderr_task):
            task.cancel()
        try:
            # Dete koje nadživi proces može da drži cevi otvorene; na to se ne čeka.
            await asyncio.wait_for(proc.wait(), _REAP_WAIT_S)
        except asyncio.TimeoutError:
            pass
