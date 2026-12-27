import threading
import time

from fastapi.testclient import TestClient

import sb.app
from sb.models import Answer, Segment
from sb.prompts import SYSTEM_RULES


# --- testovi iz plana ------------------------------------------------------

def test_create_call_and_bad_link(client, fake_vexa):
    r = client.post("/api/calls", json={"meet_link": "https://zoom.us/j/1", "client": "P", "language": "sr"})
    assert r.status_code == 422 and "Ovo nije Google Meet link" in r.text and fake_vexa.started == []
    r = client.post("/api/calls", json={"meet_link": "https://meet.google.com/abc-defg-hij?authuser=0", "client": "Petrović", "language": "sr"})
    assert r.status_code == 201 and fake_vexa.started == [("abc-defg-hij", "Beležnik", "sr")]
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hik", "client": "X", "language": "sr"})
    assert r.status_code == 409


def test_vexa_down_creates_nothing(client, failing_vexa):
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "P", "language": "sr"})
    assert r.status_code == 502 and client.get("/api/calls").json() == []


def test_ask_without_transcript_skips_claude(client, call_id, fake_brain):
    r = client.post(f"/api/calls/{call_id}/ask", json={"button": "pitanja", "scope": "5min"})
    assert "Još nema transkripta" in r.text and fake_brain.calls == []


def test_ask_streams_and_saves(client, call_with_segments, fake_brain):
    r = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "ceo"})
    assert "event: delta" in r.text and "event: done" in r.text
    assert client.get(f"/api/calls/{call_with_segments}").json()["answers"][0]["button"] == "pitanja"


def test_second_ask_while_first_runs_gets_409(client, call_with_segments, slow_brain):
    # prvi zahtev drži tok otvorenim u drugoj niti
    first = {}
    def run_first():
        first["r"] = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "ceo"})
    thread = threading.Thread(target=run_first)
    thread.start()
    assert slow_brain.started.wait(3)
    second = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "paziti", "scope": "ceo"})
    assert second.status_code == 409 and "Odgovor je u toku" in second.text
    slow_brain.release.set()
    thread.join(5)
    assert "event: done" in first["r"].text and "fakture kucamo ručno" in first["r"].text  # prvi nije prekinut
    assert [c[0] for c in slow_brain.calls] == ["pitanja"]
    answers = client.get(f"/api/calls/{call_with_segments}").json()["answers"]
    assert [a["button"] for a in answers] == ["pitanja"]


def test_brain_error_not_saved(client, call_with_segments, failing_brain):
    r = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "ceo"})
    assert "event: error" in r.text and "Usage limit reached" in r.text
    assert client.get(f"/api/calls/{call_with_segments}").json()["answers"] == []


def test_post_call_button_only_when_done(client, call_with_segments):
    r = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "rezime", "scope": "ceo"})
    assert r.status_code == 409 and "Dostupno posle poziva" in r.text


def test_prompt_endpoint_for_copy(client, call_with_segments):
    t = client.get(f"/api/calls/{call_with_segments}/prompt", params={"button": "pitanja", "scope": "ceo"}).text
    assert t.startswith("Ti si pomoćnik u prodajnom razgovoru.") and "# Transkript" in t


def test_startup_resumes_live_calls(env, monkeypatch):
    # u arhivi postoji poziv sa statusom "live"; posle create_app i startup-a povlačenje je pokrenuto za njega
    live_call = env.store.create_call("Petrović", "abc-defg-hij", "sr", now=time.time())
    env.store.update_meta(live_call.id, status="live")
    done = env.store.create_call("Jovanović", "abc-defg-hik", "sr", now=time.time() - 9000)
    env.store.update_meta(done.id, status="done", ended_at=time.time() - 8000)
    started_pollers = []
    async def fake_run_poller(call_id, *args, **kwargs):
        started_pollers.append(call_id)
    monkeypatch.setattr(sb.app, "run_poller", fake_run_poller)
    with TestClient(env.make_app()):
        assert env.wait_until(lambda: started_pollers == [live_call.id])
    assert started_pollers == [live_call.id]


def test_delete_and_health(client, done_call):
    assert client.delete(f"/api/calls/{done_call}").status_code == 204
    assert client.get("/api/health").json() == {"vexa": True, "transcription": True, "claude": "claude.ai",
                                                 "claude_days_left": None, "call_in_progress": False}


# --- dodatni testovi -------------------------------------------------------

def test_create_call_validation_messages(client, fake_vexa):
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "   ", "language": "sr"})
    assert r.status_code == 422 and r.json()["detail"] == "Upišite ime klijenta"
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "P", "language": "de"})
    assert r.status_code == 422
    r = client.post("/api/calls", json={"meet_link": "meet.google.com/lookup/xyz", "client": "P", "language": "sr"})
    assert r.status_code == 422 and r.json()["detail"] == "Ovo nije Google Meet link"
    assert fake_vexa.started == [] and client.get("/api/calls").json() == []


def test_second_call_message_and_vexa_error_message(client, env):
    assert client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "P", "language": "en"}).status_code == 201
    assert env.vexa.started == [("abc-defg-hij", "Beležnik", "en")]
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hik", "client": "X", "language": "sr"})
    assert r.json()["detail"] == "Već postoji poziv u toku"


def test_vexa_down_message(client, failing_vexa):
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "P", "language": "sr"})
    assert r.json()["detail"].startswith("Beležnik nije poslat: ")


def test_get_call_returns_best_segments_answers_and_earlier(client, env, done_call):
    older = env.store.create_call("petrovic", "abc-defg-hik", "sr", now=1766000000.0)
    env.store.update_meta(older.id, status="done", ended_at=1766003000.0)
    env.store.append_answer(done_call, Answer("pitanja", "5min", None, "1. ...", 1766846000.0))
    body = client.get(f"/api/calls/{done_call}").json()
    assert body["meta"]["id"] == done_call and body["meta"]["status"] == "done"
    assert [s["id"] for s in body["segments"]] == ["f1"]  # konačni, ne živi
    assert body["answers"][0]["text"] == "1. ..."
    assert body["earlier"] == [{"id": older.id, "started_at": 1766000000.0}]
    assert [c["id"] for c in client.get("/api/calls").json()] == [done_call, older.id]


def test_unknown_call_is_404_everywhere(client):
    bad = "20261227-1432-nema"
    assert client.get(f"/api/calls/{bad}").status_code == 404
    assert client.delete(f"/api/calls/{bad}").status_code == 404
    assert client.post(f"/api/calls/{bad}/stop").status_code == 404
    assert client.post(f"/api/calls/{bad}/ask", json={"button": "pitanja", "scope": "ceo"}).status_code == 404
    assert client.get(f"/api/calls/{bad}/prompt", params={"button": "pitanja", "scope": "ceo"}).status_code == 404
    assert client.get(f"/api/calls/{bad}/events").status_code == 404
    assert client.get("/api/calls/..%2F..%2Fetc").status_code == 404


def test_delete_call_in_progress_is_409(client, call_id):
    r = client.delete(f"/api/calls/{call_id}")
    assert r.status_code == 409 and client.get(f"/api/calls/{call_id}").status_code == 200


def test_stop_live_call_stops_bot_then_poller_finalizes(client, env, call_with_segments):
    assert client.post(f"/api/calls/{call_with_segments}/stop").status_code == 200
    assert env.vexa.stopped == ["abc-defg-hij"]
    env.vexa.states = [None]; env.vexa._s = 0          # bot je izašao
    assert env.wait_until(lambda: env.finalized == [call_with_segments])
    meta = client.get(f"/api/calls/{call_with_segments}").json()["meta"]
    assert meta["status"] == "done" and meta["ended_at"] is not None and meta["error"] is None
    assert client.get("/api/health").json()["call_in_progress"] is False


def test_stop_call_that_was_never_admitted_closes_it(client, env, call_id):
    assert client.post(f"/api/calls/{call_id}/stop").status_code == 200
    assert env.vexa.stopped == ["abc-defg-hij"]
    assert env.wait_until(lambda: env.store.get_meta(call_id).status == "done")
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hik", "client": "X", "language": "sr"})
    assert r.status_code == 201  # novi poziv može odmah


def test_bot_killed_mid_call_leaves_a_note_and_keeps_transcript(client, env, call_with_segments):
    # Kvar bota: Vexa javi neuspeh, a korisnik nije pritisnuo Završi.
    env.vexa.end = ("failed", "evicted")
    env.vexa.states = [None]; env.vexa._s = 0
    assert env.wait_until(lambda: env.finalized == [call_with_segments])
    body = client.get(f"/api/calls/{call_with_segments}").json()
    assert body["meta"]["status"] == "done"
    assert body["meta"]["error"].startswith("Beležnik je prekinut pre kraja poziva")
    assert [s["text"] for s in body["segments"]] == ["fakture kucamo ručno", "koliko faktura mesečno?"]


def test_startup_finalizes_interrupted_finalize_and_purges_old_audio(env):
    stuck = env.store.create_call("Petrović", "abc-defg-hij", "sr", now=time.time() - 600)
    env.store.update_meta(stuck.id, status="finalizing", ended_at=time.time() - 300)
    old = env.store.create_call("Jovanović", "abc-defg-hik", "sr", now=time.time() - 40 * 86400)
    env.store.update_meta(old.id, status="done", ended_at=time.time() - 40 * 86400 + 600)
    env.store.audio_path(old.id).write_bytes(b"x")
    with TestClient(env.make_app()):
        assert env.wait_until(lambda: env.finalized == [stuck.id])
        assert env.wait_until(lambda: not env.store.audio_path(old.id).exists())
    assert env.store.get_meta(old.id).status == "done"  # transkript i zapis ostaju


def test_ask_uses_only_completed_segments_in_scope(client, env, call_with_segments, fake_brain):
    r = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "5min"})
    assert "event: done" in r.text
    button, prompt = fake_brain.calls[0]
    assert button == "pitanja" and "fakture kucamo ručno" in prompt and "oko če" not in prompt  # nacrt ne ulazi
    assert "Najviše 180 reči." in prompt
    answer = env.store.answers(call_with_segments)[0]
    assert answer.text == "Klijent je rekao: fakture kucamo ručno" and answer.scope == "5min"


def test_ask_5min_drops_old_segments(client, env, fake_brain):
    now = time.time()
    env.vexa.transcripts = [[Segment("1", "Klijent", "staro", now - 900, now - 890, True)]]
    env.vexa.states = ["active"]
    cid = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "P", "language": "sr"}).json()["call_id"]
    assert env.wait_until(lambda: len(env.store.segments(cid, "live")) == 1)
    r = client.post(f"/api/calls/{cid}/ask", json={"button": "pitanja", "scope": "5min"})
    assert r.status_code == 200 and "event: error" in r.text and "Još nema transkripta" in r.text
    assert fake_brain.calls == []


def test_ask_validation(client, call_with_segments, fake_brain):
    url = f"/api/calls/{call_with_segments}/ask"
    assert client.post(url, json={"button": "nema", "scope": "ceo"}).status_code == 422
    assert client.post(url, json={"button": "pitanja", "scope": "10min"}).status_code == 422
    r = client.post(url, json={"button": "svoje", "scope": "ceo", "question": "  "})
    assert r.status_code == 422 and r.json()["detail"] == "Upišite pitanje"
    assert fake_brain.calls == []
    r = client.post(url, json={"button": "svoje", "scope": "ceo", "question": "Koji ERP koriste?"})
    assert "event: done" in r.text and "Odgovori na pitanje korisnika: Koji ERP koriste?" in fake_brain.calls[0][1]
    assert client.get(f"/api/calls/{call_with_segments}").json()["answers"][0]["question"] == "Koji ERP koriste?"


def test_empty_answer_is_an_error_and_not_saved(client, env, call_with_segments):
    env.brain.mode = "empty"
    r = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "ceo"})
    assert "event: error" in r.text and env.store.answers(call_with_segments) == []


def test_after_an_error_the_next_ask_works(client, env, call_with_segments):
    env.brain.mode = "fail"
    client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "ceo"})
    env.brain.mode = "ok"
    r = client.post(f"/api/calls/{call_with_segments}/ask", json={"button": "pitanja", "scope": "ceo"})
    assert r.status_code == 200 and "event: done" in r.text


def test_post_call_buttons_use_whole_call_and_earlier_calls(client, env, done_call, fake_brain):
    older = env.store.create_call("Petrović", "abc-defg-hik", "sr", now=1766000000.0)
    env.store.set_final(older.id, [Segment("f1", "Klijent", "koristimo Pantheon", 1766000010.0, 1766000015.0, True)])
    env.store.update_meta(older.id, status="done", ended_at=1766003000.0)
    (env.settings.knowledge_dir / "klijenti").mkdir(parents=True)
    (env.settings.knowledge_dir / "usluge.md").write_text("Integracije ERP sistema", encoding="utf-8")
    (env.settings.knowledge_dir / "klijenti" / "petrovic.md").write_text("Firma Petrović, 20 zaposlenih", encoding="utf-8")
    url = f"/api/calls/{done_call}/ask"
    r = client.post(url, json={"button": "rezime", "scope": "5min", "include_earlier": True})
    assert "event: done" in r.text
    prompt = fake_brain.calls[0][1]
    assert "Fakture kucamo ručno." in prompt          # ceo poziv, konačan transkript
    assert "# Raniji pozivi" in prompt and "koristimo Pantheon" in prompt
    assert "Integracije ERP sistema" in prompt and "Firma Petrović, 20 zaposlenih" in prompt
    assert env.store.answers(done_call)[0].scope == "ceo"
    client.post(url, json={"button": "rezime", "scope": "ceo"})
    assert "# Raniji pozivi" not in fake_brain.calls[1][1]
    # dugme koje radi tokom poziva ne uključuje ranije pozive, a posle poziva i dalje radi
    r = client.post(url, json={"button": "pitanja", "scope": "5min", "include_earlier": True})
    assert "event: done" in r.text and "# Raniji pozivi" not in fake_brain.calls[2][1]


def test_prompt_endpoint_matches_what_claude_gets(client, call_with_segments, fake_brain):
    params = {"button": "svoje", "scope": "ceo", "question": "Koji ERP koriste?"}
    r = client.get(f"/api/calls/{call_with_segments}/prompt", params=params)
    assert r.headers["content-type"].startswith("text/plain")
    client.post(f"/api/calls/{call_with_segments}/ask", json=params)
    assert r.text == SYSTEM_RULES + "\n" + fake_brain.calls[0][1]
    assert client.get(f"/api/calls/{call_with_segments}/prompt", params={"button": "rezime", "scope": "ceo"}).status_code == 409


def test_events_stream_of_finished_call_sends_snapshot_and_ends(client, done_call):
    r = client.get(f"/api/calls/{done_call}/events")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert "event: segments" in r.text and "Fakture kucamo ručno." in r.text
    assert r.text.index("event: segments") < r.text.index("event: status") and '"status": "done"' in r.text


def test_events_stream_of_live_call_ends_when_call_is_done(client, env, call_with_segments):
    got = {}
    def read():
        got["r"] = client.get(f"/api/calls/{call_with_segments}/events")
    thread = threading.Thread(target=read)
    thread.start()
    time.sleep(0.1)
    env.vexa.states = [None]; env.vexa._s = 0
    thread.join(5)
    assert not thread.is_alive()
    text = got["r"].text
    assert "Beležnik u pozivu" in text and '"status": "done"' in text and '"reset": true' in text


def test_health_reports_call_in_progress_and_claude_login(client, env, call_id):
    env.auth = "none"
    assert client.get("/api/health").json() == {"vexa": True, "transcription": True, "claude": "none",
                                                 "claude_days_left": None, "call_in_progress": True}


def test_cross_site_post_is_refused(client, fake_vexa):
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "P", "language": "sr"},
                    headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and fake_vexa.started == []
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "P", "language": "sr"},
                    headers={"Origin": "http://127.0.0.1:8700"})
    assert r.status_code == 201


def test_browser_cross_site_request_is_refused_by_fetch_metadata(client, fake_vexa):
    body = {"meet_link": "abc-defg-hij", "client": "P", "language": "sr"}
    assert client.post("/api/calls", json=body, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/calls", json=body, headers={"Sec-Fetch-Site": "same-origin"}).status_code == 201


def test_unknown_host_name_is_refused(env):
    # DNS rebinding: strana sa interneta koja se predstavi kao 127.0.0.1 nosi svoje ime hosta.
    with TestClient(env.make_app(), base_url="http://evil.example:8700") as c:
        assert c.get("/api/calls").status_code == 400
    with TestClient(env.make_app(), base_url="https://desk.tail1234.ts.net") as c:
        assert c.get("/api/calls").status_code == 200


def test_claude_auth_status_reads_auth_method(tmp_path, monkeypatch):
    from dataclasses import replace
    from pathlib import Path
    from sb.app import claude_auth_status
    from sb.config import Settings
    fake = Path(__file__).parent / "fake_claude.sh"
    monkeypatch.setenv("FAKE_MODE", "")
    assert claude_auth_status(replace(Settings(), claude_bin=str(fake))) == "claude.ai"
    monkeypatch.setenv("FAKE_MODE", "crash")
    assert claude_auth_status(replace(Settings(), claude_bin=str(fake))) == "none"
    assert claude_auth_status(replace(Settings(), claude_bin=str(tmp_path / "nema"))) == "none"


def test_bot_that_vanishes_while_vexa_still_says_active_leaves_a_note(client, env, call_with_segments):
    # `docker stop` kontejnera bota: bot nestane, a Vexa poziv još ne vodi kao završen.
    env.vexa.end = ("active", None)
    env.vexa.states = [None]; env.vexa._s = 0
    assert env.wait_until(lambda: env.finalized == [call_with_segments])
    meta = client.get(f"/api/calls/{call_with_segments}").json()["meta"]
    assert meta["status"] == "done" and meta["error"].startswith("Beležnik je prekinut pre kraja poziva")


def test_stop_pressed_by_user_never_leaves_a_note(client, env, call_with_segments):
    env.vexa.end = ("active", None)  # Vexa još nije stigla da upiše kraj
    assert client.post(f"/api/calls/{call_with_segments}/stop").status_code == 200
    env.vexa.states = [None]; env.vexa._s = 0
    assert env.wait_until(lambda: env.finalized == [call_with_segments])
    assert client.get(f"/api/calls/{call_with_segments}").json()["meta"]["error"] is None


def test_note_about_cut_bot_reaches_the_open_panel(client, env, call_with_segments):
    env.vexa.end = ("failed", "workload_left")
    got = {}
    def read():
        got["r"] = client.get(f"/api/calls/{call_with_segments}/events")
    thread = threading.Thread(target=read)
    thread.start()
    time.sleep(0.1)
    env.vexa.states = [None]; env.vexa._s = 0
    thread.join(5)
    assert "Beležnik je prekinut pre kraja poziva (workload_left)" in got["r"].text


def test_bot_container_stopped_from_outside_leaves_a_readable_note(client, env, call_with_segments):
    env.vexa.end = ("completed", "stopped_without_request")
    env.vexa.states = [None]; env.vexa._s = 0
    assert env.wait_until(lambda: env.finalized == [call_with_segments])
    error = client.get(f"/api/calls/{call_with_segments}").json()["meta"]["error"]
    assert error == "Beležnik je prekinut pre kraja poziva (bot je ugašen). Transkript do tog trenutka je sačuvan."


def test_second_press_on_stop_closes_a_call_whose_bot_will_not_leave(client, env, call_with_segments):
    # Vexa potvrdi stop, ali bota i dalje vodi kao aktivnog: poziv ne sme da ostane "u toku" zauvek.
    assert client.post(f"/api/calls/{call_with_segments}/stop").json()["status"] == "live"
    r = client.post(f"/api/calls/{call_with_segments}/stop")
    assert r.status_code == 200
    assert env.wait_until(lambda: env.finalized == [call_with_segments])
    assert env.wait_until(lambda: env.store.get_meta(call_with_segments).status == "done")
    assert env.store.get_meta(call_with_segments).ended_at is not None
    assert client.get("/api/health").json()["call_in_progress"] is False


def test_stop_when_vexa_is_down_closes_the_call_from_our_side(client, env, call_with_segments):
    env.vexa.fail = True
    assert client.post(f"/api/calls/{call_with_segments}/stop").status_code == 200
    assert env.wait_until(lambda: env.finalized == [call_with_segments])
    assert env.store.get_meta(call_with_segments).status == "done"
