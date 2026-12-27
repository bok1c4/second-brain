"""Čiste funkcije panela, pokrenute u node-u (bez browsera)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).parent.parent / "sb" / "static"
node = shutil.which("node")
pytestmark = pytest.mark.skipif(node is None, reason="node nije instaliran")


def call(function: str, *args):
    script = (f"const m = require({json.dumps(str(STATIC / 'rich.js'))});"
              f"process.stdout.write(JSON.stringify(m.{function}(...{json.dumps(list(args))})));")
    out = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=20, check=True)
    return json.loads(out.stdout)


def test_markdown_heading_is_shown_without_hashes():
    lines = call("richLines", "## Klijent je rekao:\n- „fakture“ (23:51)")
    assert lines[0] == {"heading": True, "parts": [{"bold": False, "text": "Klijent je rekao:"}]}
    assert lines[1] == {"heading": False, "parts": [{"bold": False, "text": "- „fakture“ (23:51)"}]}


def test_bold_parts_and_plain_lines():
    lines = call("richLines", "**Klijent je rekao:**\nima **dva** ERP-a\n\nkraj")
    assert lines[0]["parts"] == [{"bold": True, "text": "Klijent je rekao:"}]
    assert lines[1]["parts"] == [{"bold": False, "text": "ima "}, {"bold": True, "text": "dva"},
                                 {"bold": False, "text": " ERP-a"}]
    assert lines[2] == {"heading": False, "parts": []} and len(lines) == 4


def test_heading_with_bold_inside_and_hash_in_the_middle_of_a_line():
    assert call("richLines", "### **Sledeći koraci**")[0] == {
        "heading": True, "parts": [{"bold": False, "text": "Sledeći koraci"}]}
    assert call("richLines", "tiket #42 je otvoren")[0]["heading"] is False


def test_health_problems_listed_for_the_panel():
    ok = {"vexa": True, "transcription": True, "claude": "claude.ai", "claude_days_left": 15}
    assert call("healthProblems", ok) == []
    assert call("healthProblems", dict(ok, vexa=False)) == ["Vexa ne radi: beležnik ne može da se pošalje."]
    assert call("healthProblems", dict(ok, transcription=False)) == [
        "Transkripcija ne radi: beležnik bi ušao u poziv, ali tekst ne bi stizao."]
    assert call("healthProblems", dict(ok, transcription=None)) == []
    assert call("healthProblems", dict(ok, claude_days_left=3)) == [
        "Prijava na Claude ističe za 3 dana. Na računaru pokrenite: claude auth login"]
    assert call("healthProblems", dict(ok, claude_days_left=0)) == [
        "Prijava na Claude ističe danas. Na računaru pokrenite: claude auth login"]
    assert call("healthProblems", dict(ok, claude_days_left=None)) == []


def test_page_loads_the_helpers_before_the_panel_script():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert html.index("/static/rich.js") < html.index("/static/app.js")
    assert 'id="system-warning"' in html


def test_panel_recovers_an_answer_after_a_dropped_stream():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert "recoverAnswer" in js and "data.answering" in js and '"replace"' in js
    assert "innerHTML" not in (STATIC / "rich.js").read_text(encoding="utf-8")
