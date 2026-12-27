import json
import json
from pathlib import Path

import httpx
import pytest

from sb.vexa import VexaClient, VexaError, parse_meet_id

FIX = Path(__file__).parent / "fixtures"
EMPTY = {"recordings": [], "total": 0, "limit": 50, "offset": 0, "has_more": False}


def fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("text", [
    "abc-defg-hij", "https://meet.google.com/abc-defg-hij",
    "  https://meet.google.com/abc-defg-hij?authuser=0&hs=179  ", "meet.google.com/abc-defg-hij",
])
def test_parse_ok(text):
    assert parse_meet_id(text) == "abc-defg-hij"


@pytest.mark.parametrize("text", ["", "https://meet.google.com/lookup/xyz", "https://zoom.us/j/123", "abc-defg"])
def test_parse_bad(text):
    with pytest.raises(ValueError, match="Ovo nije Google Meet link"):
        parse_meet_id(text)


@pytest.mark.parametrize("text", [
    "https://evil.example/abc-defg-hij", "https://meet.google.com.evil.example/abc-defg-hij",
    "abc-defg-hij extra", "https://meet.google.com/abc-defg-hij/../x", "abc defg hij",
])
def test_parse_rejects_lookalikes(text):
    with pytest.raises(ValueError, match="Ovo nije Google Meet link"):
        parse_meet_id(text)


async def test_start_bot_request():
    seen = {}
    def handler(req):
        seen["key"] = req.headers["X-API-Key"]; seen["body"] = json.loads(req.content)
        seen["method"], seen["path"] = req.method, req.url.path
        return httpx.Response(201, json={"id": 1})
    c = VexaClient("http://v", "vxa_k", transport=httpx.MockTransport(handler))
    await c.start_bot("abc-defg-hij", "Beležnik", "sr")
    assert seen["key"] == "vxa_k" and (seen["method"], seen["path"]) == ("POST", "/bots")
    assert seen["body"] == {"platform": "google_meet", "native_meeting_id": "abc-defg-hij",
                            "bot_name": "Beležnik", "language": "sr", "recording_enabled": True,
                            "automatic_leave": {"no_one_joined_timeout": 1_200_000,
                                                "max_time_left_alone": 1_200_000}}


async def test_start_bot_auto_language_is_sent_explicitly():
    # Vexa: izričito "auto" pobeđuje podrazumevani jezik naloga; izostavljen ključ ne.
    seen = []
    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(201, json={"id": 1})
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(handler))
    await c.start_bot("abc-defg-hij", "Beležnik", "auto")
    assert seen[0]["language"] == "auto"


async def test_stop_bot_request():
    seen = {}
    def handler(req):
        seen["call"] = (req.method, req.url.path, req.headers["X-API-Key"])
        return httpx.Response(200, json={"status": "stopping"})
    await VexaClient("http://v", "k", transport=httpx.MockTransport(handler)).stop_bot("abc-defg-hij")
    assert seen["call"] == ("DELETE", "/bots/google_meet/abc-defg-hij", "k")


async def test_transcript_parses_fixture():
    body = fixture("vexa_transcript.json")
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    segs = await c.transcript("abc-defg-hij")
    assert len(segs) == len(body["segments"])
    assert segs[0].text == body["segments"][0]["text"] and segs[0].end >= segs[0].start
    assert segs[0].id == body["segments"][0]["segment_id"] and segs[0].speaker == "Marko"
    assert [s.completed for s in segs] == [s["completed"] for s in body["segments"]]
    assert any(not s.completed for s in segs)  # fixture je snimljen usred poziva, sa nacrtima


async def test_errors_become_vexa_error():
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(VexaError):
        await c.transcript("abc-defg-hij")


async def test_network_error_becomes_vexa_error():
    def handler(req):
        raise httpx.ConnectError("connection refused")
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(handler))
    with pytest.raises(VexaError):
        await c.is_running("abc-defg-hij")
    assert await c.healthy() is False


async def test_is_running_reads_fixture():
    body = fixture("vexa_bots_status.json")
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    assert body["running"][0]["native_meeting_id"] == "abc-defg-hij"
    assert await c.is_running("abc-defg-hij") is True
    assert await c.is_running("xyz-abcd-efg") is False
    assert await c.bot_state("abc-defg-hij") == body["running"][0]["status"] == "active"
    assert await c.bot_state("xyz-abcd-efg") is None
    assert await c.healthy() is True


async def test_no_recording_returns_none(tmp_path):
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=EMPTY)))
    assert await c.download_audio("abc-defg-hij", tmp_path / "a.webm") is None
    assert not (tmp_path / "a.webm").exists()


def _recording_handler(seen: list, recordings: dict):
    master = fixture("vexa_recording_master.json")
    transcript = fixture("vexa_transcript.json")
    def handler(req):
        seen.append((req.method, req.url.path, req.url.query.decode(), req.headers.get("X-API-Key")))
        path = req.url.path
        if path == "/recordings":
            return httpx.Response(200, json=recordings)
        if path == "/transcripts/google_meet/abc-defg-hij":
            return httpx.Response(200, json=transcript)
        if path == f"/recordings/{master['id']}/master":
            return httpx.Response(200, json=master)
        if path == master["raw_url"].split("?")[0]:
            return httpx.Response(200, content=b"webm-bytes", headers={"content-type": "audio/webm"})
        return httpx.Response(404)
    return handler


async def test_download_audio_from_fixtures(tmp_path):
    seen: list = []
    recordings = fixture("vexa_recordings.json")
    c = VexaClient("http://v", "vxa_k", transport=httpx.MockTransport(_recording_handler(seen, recordings)))
    dest = tmp_path / "audio.webm"
    started = await c.download_audio("abc-defg-hij", dest)
    ms = recordings["recordings"][0]["media_files"][0]["capture_started_at_ms"]
    assert started == ms / 1000 == 1798406271.17
    assert dest.read_bytes() == b"webm-bytes"
    assert ("GET", "/recordings/480398021319/master", "type=audio", "vxa_k") in seen
    assert ("GET", "/recordings/480398021319/media/730852567164/raw", "type=audio", "vxa_k") in seen


async def test_download_audio_ignores_other_meetings_recordings(tmp_path):
    recordings = fixture("vexa_recordings.json")
    recordings["recordings"][0]["meeting_id"] = 999  # snimak nekog drugog poziva
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(_recording_handler([], recordings)))
    assert await c.download_audio("abc-defg-hij", tmp_path / "audio.webm") is None


async def test_download_audio_without_capture_time_uses_created_at(tmp_path):
    # None znači "snimka nema"; skinut snimak uvek mora da vrati vreme početka.
    recordings = fixture("vexa_recordings.json")
    del recordings["recordings"][0]["media_files"][0]["capture_started_at_ms"]
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(_recording_handler([], recordings)))
    dest = tmp_path / "audio.webm"
    started = await c.download_audio("abc-defg-hij", dest)
    assert dest.exists() and started == pytest.approx(1798406286.25306)  # created_at snimka


async def test_end_state_reads_completed_fixture():
    body = fixture("vexa_transcript_completed.json")
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    assert await c.end_state("abc-defg-hij") == ("completed", "stopped")


async def test_end_state_of_a_running_call_has_no_reason():
    body = fixture("vexa_transcript.json")
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    assert await c.end_state("abc-defg-hij") == ("active", None)


async def test_end_state_marks_a_stop_nobody_asked_for():
    # `docker stop` kontejnera bota: Vexa upiše razlog "stopped", ali bez stop_requested.
    body = fixture("vexa_transcript_completed.json")
    body["status"] = "failed"
    body["data"]["stop_requested"] = None
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))
    assert await c.end_state("abc-defg-hij") == ("failed", "stopped_without_request")
    body["status"] = "completed"
    assert await c.end_state("abc-defg-hij") == ("completed", "stopped_without_request")


async def test_delete_audio_removes_the_recording_of_that_call_in_vexa():
    seen = []
    recordings = fixture("vexa_recordings.json")
    base = _recording_handler(seen, recordings)
    def handler(req):
        if req.method == "DELETE":
            seen.append((req.method, req.url.path, "", req.headers.get("X-API-Key")))
            return httpx.Response(200, json={"deleted": True})
        return base(req)
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(handler))
    assert await c.delete_audio("abc-defg-hij") is True
    assert [(m, p) for m, p, _, _ in seen if m == "DELETE"] == [("DELETE", "/recordings/480398021319")]


async def test_delete_audio_without_a_recording_deletes_nothing():
    seen = []
    c = VexaClient("http://v", "k", transport=httpx.MockTransport(_recording_handler(seen, {"recordings": []})))
    assert await c.delete_audio("abc-defg-hij") is False
    assert all(method == "GET" for method, _, _, _ in seen)


def test_malformed_url_is_just_not_a_meet_link():
    for bad in ["https://[abc", "http://[::1", "meet.google.com/[abc"]:
        with pytest.raises(ValueError, match="Ovo nije Google Meet link"):
            parse_meet_id(bad)
