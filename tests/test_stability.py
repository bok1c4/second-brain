"""Stabilnost poziva uživo: šta sistem radi kad Vexa, disk ili veza zakažu usred poziva."""
import asyncio
import json
import time

import httpx
import pytest

from sb.config import Settings
from sb.models import Answer, Segment
from sb.poller import Hub, merge_live, poll_once, run_poller
from sb.secondpass import finalize_call
from sb.store import Store
from sb.vexa import VexaClient, VexaError
from tests.fakes import FakeVexa
from tests.test_vexa import _recording_handler, fixture

S = Settings(poll_seconds=2.0)


@pytest.fixture
def live(tmp_path):
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    store.update_meta(call.id, status="live")
    hub = Hub()
    return store, call, hub, hub.subscribe(call.id)


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


async def run(call, store, fake, hub, rounds=None, at=10.0, max_rounds=60):
    """Vrti petlju praćenja; `rounds(n)` se zove pre n-tog spavanja. Vraća (ended, broj krugova)."""
    ended, count = [], [0]

    async def on_ended(call_id):
        ended.append(call_id)

    async def sleep(seconds):
        count[0] += 1
        if rounds:
            rounds(count[0])
        if count[0] >= max_rounds:
            raise asyncio.CancelledError
        await asyncio.sleep(0)

    try:
        await run_poller(call.id, store, fake, hub, S, on_ended,
                         clock=lambda: call.started_at + at, sleep=sleep)
    except asyncio.CancelledError:
        pass
    return ended, count[0]


# --- praćenje Vexe -------------------------------------------------------------------


async def test_poller_keeps_going_after_an_unexpected_error(live):
    # Greška koja nije VexaError (pun disk, neočekivan oblik podataka) ne sme da zamrzne transkript.
    store, call, hub, q = live
    seg = Segment("1", "Ana", "a", 1, 2, True)

    class Flaky(FakeVexa):
        calls = 0

        async def transcript(self, meet_id):
            Flaky.calls += 1
            if Flaky.calls == 2:
                raise RuntimeError("neočekivano")
            return await super().transcript(meet_id)

    fake = Flaky(transcripts=[[], [seg]], states=["active"])

    def rounds(n):
        if n == 4:
            fake.states, fake._s = [None], 0

    ended, _ = await run(call, store, fake, hub, rounds)
    assert ended == [call.id]
    assert store.segments(call.id, "live") == [seg]  # krug posle greške je upisao transkript
    assert any(e.get("vexa_ok") is False for e in drain(q) if e["type"] == "status")


async def test_bot_missing_from_the_list_does_not_end_a_call_vexa_still_runs(live):
    # /bots/status na trenutak ne navede bota, a Vexa poziv i dalje vodi kao aktivan:
    # poziv ne sme da se zatvori dok je bot u njemu.
    store, call, hub, q = live
    fake = FakeVexa(states=["active", None, None, None, "active"])
    fake.end = ("active", None)

    def rounds(n):
        if n == 8:
            fake.end = ("completed", "stopped")
            fake.states, fake._s = [None], 0

    ended, count = await run(call, store, fake, hub, rounds)
    assert ended == [call.id]
    assert count >= 9  # tri prazna odgovora u krugovima 2-4 nisu zatvorila poziv


async def test_bot_gone_for_good_ends_the_call_even_if_vexa_never_says_so(live):
    store, call, hub, q = live
    fake = FakeVexa(states=[None])
    fake.end = ("active", None)
    ended, count = await run(call, store, fake, hub)
    assert ended == [call.id] and count == 9  # deseti prazan odgovor zatvara poziv


async def test_one_empty_answer_while_waiting_does_not_cancel_the_bot(tmp_path):
    # Bot stoji pred vratima; jedan prazan odgovor Vexe ne sme da ga povuče iz poziva.
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    hub = Hub()
    fake = FakeVexa(states=["awaiting_admission", None, "awaiting_admission"])
    fake.end = ("awaiting_admission", None)
    ended, _ = await run(call, store, fake, hub, at=120.0, max_rounds=6)
    assert ended == [] and fake.stopped == []
    assert store.get_meta(call.id).status == "waiting"


async def test_bot_refused_at_the_door_is_an_error_within_seconds(tmp_path):
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    hub = Hub()
    q = hub.subscribe(call.id)
    fake = FakeVexa(states=[None])
    fake.end = ("failed", "admission_rejected")
    ended, count = await run(call, store, fake, hub, at=120.0)
    meta = store.get_meta(call.id)
    assert ended == [] and count == 1 and meta.status == "error" and meta.ended_at is not None
    assert meta.error == "Beležnik nije pušten u poziv"
    assert drain(q)[-1]["status"] == "error"


async def test_bot_not_listed_yet_right_after_sending_is_not_an_error(tmp_path):
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    fake = FakeVexa(states=[None])
    fake.end = ("requested", None)
    ended, _ = await run(call, store, fake, Hub(), at=30.0, max_rounds=15)
    assert store.get_meta(call.id).status == "waiting" and fake.stopped == []


async def test_wrong_link_is_reported_as_such_within_seconds(tmp_path):
    # Vexa javi da poziv na tom linku ne postoji: ne čeka se minut, i poruka kaže šta je.
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    fake = FakeVexa(states=[None])
    fake.end = ("failed", "meeting_not_found")
    ended, count = await run(call, store, fake, Hub(), at=20.0)
    meta = store.get_meta(call.id)
    assert count == 1 and meta.status == "error"
    assert meta.error == "Poziv na tom linku nije pronađen. Proverite link i pošaljite beležnika ponovo."


async def test_short_answer_from_vexa_does_not_drop_finished_segments(live):
    store, call, hub, q = live
    a = Segment("1", "Ana", "prvo", 10, 12, True)
    b = Segment("2", "Ana", "drugo", 13, 15, True)
    fake = FakeVexa(transcripts=[[a, b], [b]], states=["active"])
    await poll_once(call.id, store, fake, hub, (), now=call.started_at + 5)
    drain(q)
    await poll_once(call.id, store, fake, hub, (), now=call.started_at + 7)
    assert store.segments(call.id, "live") == [a, b]
    assert [e for e in drain(q) if e["type"] == "segments"] == []


def test_merge_live_replaces_a_segment_that_came_back_under_a_new_id():
    old = [Segment("1", "Ana", "fakture kucamo", 10, 14, True)]
    new = [Segment("9", "Ana", "Fakture kucamo ručno.", 10, 14.5, True)]
    assert merge_live(old, new) == new
    draft = [Segment("d", "Ana", "nacrt", 20, 21, False)]
    assert merge_live(draft, []) == []  # nacrti se ne čuvaju


# --- klijent za Vexu ---------------------------------------------------------------------


async def test_start_bot_returns_vexas_meeting_id_and_asks_for_a_longer_silence_window():
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return httpx.Response(201, json={"id": 41, "status": "requested"})

    c = VexaClient("http://v", "k", transport=httpx.MockTransport(handler))
    assert await c.start_bot("abc-defg-hij", "Beležnik", "sr") == 41
    # Vexin bot sam izlazi posle 10 minuta tišine; tražimo 20, da ne ode dok se čeka klijent.
    assert seen["body"]["automatic_leave"] == {"no_one_joined_timeout": 1_200_000,
                                               "max_time_left_alone": 1_200_000}


async def test_download_audio_uses_the_calls_own_meeting_even_after_the_link_is_reused(tmp_path):
    # Isti Meet link, nov bot: /transcripts sada pokazuje na nov Vexin poziv. Snimak starog
    # poziva se i dalje nalazi po njegovom Vexinom id-ju.
    recordings = fixture("vexa_recordings.json")
    own = recordings["recordings"][0]["meeting_id"]
    transcript = dict(fixture("vexa_transcript.json"), id=own + 1)
    base = _recording_handler([], recordings)

    def handler(req):
        if req.url.path.startswith("/transcripts/"):
            return httpx.Response(200, json=transcript)
        return base(req)

    c = VexaClient("http://v", "k", transport=httpx.MockTransport(handler))
    dest = tmp_path / "audio.webm"
    assert await c.download_audio("abc-defg-hij", dest) is None
    assert await c.download_audio("abc-defg-hij", dest, meeting_id=own) is not None
    assert dest.read_bytes() == b"webm-bytes"


async def test_end_state_by_meeting_id_reads_that_meeting():
    meetings = {"meetings": [
        {"id": 4, "status": "active", "data": {}},
        {"id": 3, "status": "completed", "data": {"completion_reason": "stopped", "stop_requested": None}},
    ]}

    def handler(req):
        assert req.url.path == "/meetings"
        return httpx.Response(200, json=meetings)

    c = VexaClient("http://v", "k", transport=httpx.MockTransport(handler))
    assert await c.end_state("abc-defg-hij", meeting_id=3) == ("completed", "stopped_without_request")
    assert await c.end_state("abc-defg-hij", meeting_id=4) == ("active", None)


async def test_transcription_health_reads_the_whisper_unit():
    def handler(req):
        if req.url.host == "w":
            return httpx.Response(200, json={"status": "healthy", "gpu_available": True})
        return httpx.Response(503)

    up = VexaClient("http://v", "k", transport=httpx.MockTransport(handler), transcription_url="http://w/health")
    assert await up.transcription_healthy() is True
    down = VexaClient("http://v", "k", transport=httpx.MockTransport(lambda r: httpx.Response(503)),
                      transcription_url="http://w/health")
    assert await down.transcription_healthy() is False
    assert await VexaClient("http://v", "k").transcription_healthy() is None  # nije podešeno


# --- arhiva -------------------------------------------------------------------------------


def test_damaged_line_in_answers_file_does_not_hide_the_call(tmp_path):
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    store.append_answer(call.id, Answer("pitanja", "ceo", None, "prvi", 1.0))
    with (tmp_path / call.id / "answers.jsonl").open("a", encoding="utf-8") as f:
        f.write('{"button": "pitanja", "scope": "ce')  # servis je ugašen usred upisa
    assert [a.text for a in store.answers(call.id)] == ["prvi"]


def test_call_saved_before_meeting_ids_were_stored_still_opens(tmp_path):
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    path = tmp_path / call.id / "meta.json"
    old = json.loads(path.read_text())
    old.pop("vexa_meeting_id")
    path.write_text(json.dumps(old))
    assert store.get_meta(call.id).vexa_meeting_id is None
    assert store.create_call("X", "abc-defg-hij", "sr", now=1.0, vexa_meeting_id=7).vexa_meeting_id == 7


async def test_finalize_asks_vexa_for_the_calls_own_meeting(tmp_path):
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=100.0, vexa_meeting_id=7)
    fake = FakeVexa(audio_started=100.0)

    async def no_sleep(seconds):
        pass

    await finalize_call(call.id, store, fake, S, transcribe=lambda *a: [], sleep=no_sleep)
    assert fake.download_ids == [7] and fake.delete_ids == [7]


# --- HTTP sloj ---------------------------------------------------------------------------


def test_bot_that_vexa_started_despite_an_error_answer_is_adopted(client, env):
    # Vexa odgovori greškom ili ne stigne da odgovori, a bot ipak krene u poziv:
    # poziv se otvara, umesto da bot ostane u sastanku bez zapisa.
    env.vexa.start_fails = True
    env.vexa.states = ["joining"]
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "Petrović", "language": "sr"})
    assert r.status_code == 201
    assert env.store.get_meta(r.json()["call_id"]).status in ("waiting", "live")


def test_new_call_remembers_vexas_meeting_id(client, env, call_id):
    assert env.store.get_meta(call_id).vexa_meeting_id == 7


def test_bot_that_left_by_itself_says_so(client, env, call_with_segments):
    env.vexa.end = ("completed", "left_alone")
    env.vexa.states = [None]; env.vexa._s = 0
    assert env.wait_until(lambda: env.finalized == [call_with_segments])
    error = client.get(f"/api/calls/{call_with_segments}").json()["meta"]["error"]
    assert error == ("Beležnik je sam izašao iz poziva jer dugo nikoga nije čuo. "
                     "Ako poziv još traje, pošaljite ga ponovo.")


def test_finished_call_without_speech_says_there_is_no_transcript(client, env):
    meta = env.store.create_call("Petrović", "abc-defg-hij", "sr", now=time.time() - 60)
    env.store.set_final(meta.id, [])
    env.store.update_meta(meta.id, status="done", ended_at=time.time())
    r = client.post(f"/api/calls/{meta.id}/ask", json={"button": "rezime", "scope": "ceo"})
    assert "Poziv nema transkript" in r.text and "Još nema transkripta" not in r.text


def test_call_tells_the_panel_that_an_answer_is_still_being_written(client, env, call_with_segments, slow_brain):
    import threading
    thread = threading.Thread(target=lambda: client.post(
        f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "ceo"}))
    thread.start()
    assert slow_brain.started.wait(3)
    assert client.get(f"/api/calls/{call_with_segments}").json()["answering"] is True
    slow_brain.release.set()
    thread.join(5)
    assert client.get(f"/api/calls/{call_with_segments}").json()["answering"] is False


def test_health_reports_transcription_and_days_left_on_the_claude_login(client, env):
    env.auth = {"method": "claude.ai", "expires_at": time.time() + 3.5 * 86400}
    env.vexa.transcription_ok = False
    health = client.get("/api/health").json()
    assert health["claude"] == "claude.ai" and health["claude_days_left"] == 3
    assert health["transcription"] is False and health["vexa"] is True


def test_saved_answer_is_the_final_text_not_what_was_written_before_the_search(client, env, call_with_segments):
    from sb.brain import Final

    async def brain(settings, button, prompt):
        yield "Proveriću na vebu. "
        yield "Klijent je rekao: ERP"
        yield Final("Klijent je rekao: ERP")

    env.brain = brain
    with __import__("fastapi.testclient").testclient.TestClient(env.make_app(), base_url="http://127.0.0.1:8700") as c:
        r = c.post(f"/api/calls/{call_with_segments}/ask", json={"button": "cinjenice", "scope": "ceo"})
        assert "event: replace" in r.text
        answers = c.get(f"/api/calls/{call_with_segments}").json()["answers"]
    assert [a["text"] for a in answers] == ["Klijent je rekao: ERP"]
