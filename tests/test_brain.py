import json
import time
from dataclasses import replace
from pathlib import Path

import pytest

from sb.brain import BrainError, claude_argv, clean_env, parse_line, stream_answer
from sb.config import Settings
from sb.prompts import BUTTONS, SYSTEM_RULES

S = Settings()
FAKE = Path(__file__).parent / "fake_claude.sh"


@pytest.fixture
def fake(tmp_path, monkeypatch):
    def make(mode: str = "") -> Settings:
        monkeypatch.setenv("FAKE_MODE", mode)
        return replace(S, claude_bin=str(FAKE), data_dir=tmp_path)
    return make


def test_argv_no_tools():
    argv = claude_argv(S, BUTTONS["pitanja"], Path("/x/rules.txt"))
    assert argv[:2] == ["claude", "-p"] and "--bare" not in argv
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--max-turns") + 1] == "1"


def test_argv_web_only_for_cinjenice():
    argv = claude_argv(S, BUTTONS["cinjenice"], Path("/x/rules.txt"))
    assert argv[argv.index("--tools") + 1] == "WebSearch"
    assert argv[argv.index("--allowedTools") + 1] == "WebSearch"


def test_argv_exact_and_no_other_button_gets_tools():
    argv = claude_argv(replace(S, claude_model="opus"), BUTTONS["rezime"], Path("/x/rules.txt"))
    assert argv == ["claude", "-p", "--model", "opus", "--output-format", "stream-json", "--verbose",
                    "--include-partial-messages", "--disable-slash-commands", "--strict-mcp-config",
                    "--no-session-persistence", "--system-prompt-file", "/x/rules.txt",
                    "--tools", "", "--max-turns", "1"]
    for button in BUTTONS.values():
        a = claude_argv(S, button, Path("/x/rules.txt"))
        assert "--bare" not in a and (a[a.index("--tools") + 1] == "WebSearch") is button.web
        assert ("--allowedTools" in a) is button.web
    web = claude_argv(S, BUTTONS["cinjenice"], Path("/x/rules.txt"))
    assert web[web.index("--max-turns") + 1] == "6"


def test_clean_env():
    assert clean_env({"ANTHROPIC_API_KEY": "k", "ANTHROPIC_AUTH_TOKEN": "t", "PATH": "/bin"}) == {"PATH": "/bin"}


def test_clean_env_drops_base_url_too():
    assert clean_env({"ANTHROPIC_BASE_URL": "http://x", "HOME": "/h"}) == {"HOME": "/h"}


def test_parse_line():
    d = '{"type":"stream_event","event":{"delta":{"type":"text_delta","text":"Zdravo"}}}'
    assert parse_line(d) == ("delta", "Zdravo")
    assert parse_line('{"type":"result","is_error":false,"result":"Zdravo svima"}') == ("done", "Zdravo svima")
    assert parse_line('{"type":"result","is_error":true,"result":"Usage limit reached"}') == ("error", "Usage limit reached")
    assert parse_line('{"type":"system","subtype":"init"}') is None and parse_line("nije json") is None


def test_parse_line_edge_cases():
    assert parse_line('{"type":"stream_event","event":{"delta":{"type":"thinking_delta","thinking":"x"}}}') is None
    assert parse_line('{"type":"stream_event","event":{"type":"message_stop"}}') is None
    assert parse_line('{"type":"result","subtype":"error_max_turns","is_error":false}')[0] == "error"
    assert parse_line('{"type":"result","is_error":true}')[0] == "error"
    assert parse_line('[1, 2]') is None and parse_line('"tekst"') is None and parse_line("") is None


async def test_stream_answer_with_fake_binary(fake):
    s = fake()
    assert [c async for c in stream_answer(s, BUTTONS["pitanja"], "upit")] == ["Zdra", "vo"]


async def test_error_result_raises(fake):
    s_err = fake("error")
    with pytest.raises(BrainError, match="Usage limit reached"):
        [c async for c in stream_answer(s_err, BUTTONS["pitanja"], "upit")]


async def test_crash_without_result_raises(fake):
    s_crash = fake("crash")
    with pytest.raises(BrainError, match="not logged in"):
        [c async for c in stream_answer(s_crash, BUTTONS["pitanja"], "upit")]


async def test_max_turns_without_text_raises(fake):
    with pytest.raises(BrainError):
        [c async for c in stream_answer(fake("maxturns"), BUTTONS["cinjenice"], "upit")]


async def test_missing_binary_raises_brain_error(tmp_path):
    s = replace(S, claude_bin=str(tmp_path / "nema-claude"), data_dir=tmp_path)
    with pytest.raises(BrainError):
        [c async for c in stream_answer(s, BUTTONS["pitanja"], "upit")]


async def test_subprocess_gets_prompt_rules_empty_cwd_and_clean_env(fake, monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ne-sme")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tok-ne-sme")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://ne-sme")
    s = fake("echo")
    chunks = [c async for c in stream_answer(s, BUTTONS["pitanja"], "# Transkript\nčćžšđ upit")]
    seen = json.loads("".join(chunks))
    assert seen["stdin"] == "# Transkript\nčćžšđ upit"
    assert seen["rules"] == SYSTEM_RULES
    assert seen["leaked"] == []
    assert Path(seen["cwd"]) == (tmp_path / "claude-cwd").resolve()
    assert list((tmp_path / "claude-cwd").iterdir()) == []
    assert "--bare" not in seen["args"] and seen["args"][0] == "-p"


async def test_result_without_deltas_still_yields_text(fake):
    assert [c async for c in stream_answer(fake("nodelta"), BUTTONS["pitanja"], "upit")] == ["Zdravo svima"]


async def test_very_long_stream_line(fake):
    chunks = [c async for c in stream_answer(fake("big"), BUTTONS["pitanja"], "upit")]
    assert len("".join(chunks)) == 300000


async def test_timeout_kills_process_and_raises(fake):
    s = fake("hang")
    started = time.monotonic()
    got = []
    with pytest.raises(BrainError, match="nije odgovorio"):
        async for chunk in stream_answer(s, BUTTONS["pitanja"], "upit", timeout=0.5):
            got.append(chunk)
    assert got == ["poc"] and time.monotonic() - started < 5


async def test_timeout_covers_a_process_that_never_reads_a_long_prompt(fake):
    # "ceo poziv" na dugom pozivu je preko 64 KiB, više nego što staje u cev.
    s = fake("nostdin")
    started = time.monotonic()
    with pytest.raises(BrainError, match="nije odgovorio"):
        [c async for c in stream_answer(s, BUTTONS["pitanja"], "x" * 300_000, timeout=0.5)]
    assert time.monotonic() - started < 4


async def test_timeout_is_not_held_up_by_a_child_that_keeps_the_pipe_open(fake):
    s = fake("orphan")
    started = time.monotonic()
    with pytest.raises(BrainError, match="nije odgovorio"):
        [c async for c in stream_answer(s, BUTTONS["pitanja"], "upit", timeout=0.5)]
    assert time.monotonic() - started < 4


def test_clean_env_drops_other_billing_switches():
    env = {"CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_USE_VERTEX": "1", "CLAUDE_CODE_USE_FOUNDRY": "1",
           "ANTHROPIC_FOUNDRY_API_KEY": "k", "AWS_BEARER_TOKEN_BEDROCK": "t", "PATH": "/bin"}
    assert clean_env(env) == {"PATH": "/bin"}


async def test_text_written_before_a_web_search_is_not_part_of_the_answer(fake):
    # Kod dugmeta sa pretragom Claude ume da napiše rečenicu pre pretrage. Konačan odgovor
    # je ono što stoji u `result`; poslednji deo toka ga nosi celog, obeležen kao Final.
    from sb.brain import Final
    chunks = [c async for c in stream_answer(fake("preamble"), BUTTONS["cinjenice"], "upit")]
    assert isinstance(chunks[-1], Final) and chunks[-1] == "Klijent je rekao: ERP"
    assert not any(isinstance(c, Final) for c in chunks[:-1])


async def test_plain_answer_has_no_final_marker(fake):
    from sb.brain import Final
    chunks = [c async for c in stream_answer(fake(), BUTTONS["pitanja"], "upit")]
    assert "".join(chunks) == "Zdravo" and not any(isinstance(c, Final) for c in chunks)
