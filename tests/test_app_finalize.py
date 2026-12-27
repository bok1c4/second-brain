"""Kraj poziva kroz pravu aplikaciju i pravi `finalize_call` (lažni su samo Vexa i Whisper)."""
import json
import threading
import time

from fastapi.testclient import TestClient

from sb.app import create_app
from sb.models import Segment
from sb.secondpass import finalize_call


def _statuses(sse_text: str) -> list[tuple[str, str]]:
    out = []
    for block in sse_text.split("\n\n"):
        if block.startswith("event: status"):
            data = json.loads(block.split("data: ", 1)[1])
            out.append((data["status"], data["text"]))
    return out


def _app_with_real_finalize(env, transcribe):
    release = threading.Event()

    async def finalize(call_id, store, vexa, settings):
        async def sleep(seconds):
            pass
        def slow_transcribe(*args):
            release.wait(3)  # drugi prolaz traje; panel za to vreme mora da zna šta se dešava
            return transcribe(*args)
        await finalize_call(call_id, store, vexa, settings, transcribe=slow_transcribe, sleep=sleep)

    app = create_app(env.settings, env.store, env.vexa, env.hub, brain=env.brain, finalize=finalize,
                     auth_status=lambda s: "claude.ai")
    return app, release


def _live_call(env, client):
    now = time.time()
    env.vexa.transcripts = [[Segment("1", "Klijent", "fakture kucamo ručno", now - 20, now - 15, True)]]
    env.vexa.states = ["active"]
    env.vexa.audio_started = now - 30
    cid = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "Petrović", "language": "sr"}).json()["call_id"]
    assert env.wait_until(lambda: env.store.get_meta(cid).status == "live")
    return cid, now


def test_panel_is_told_the_truth_while_the_final_transcript_is_made(env):
    def transcribe(wav, model, compute, language, base_epoch):
        return [Segment("f1", "", "Fakture kucamo ručno.", base_epoch + 10, base_epoch + 15, True)]
    app, release = _app_with_real_finalize(env, transcribe)
    with TestClient(app, base_url="http://127.0.0.1:8700") as client:
        cid, _ = _live_call(env, client)
        got = {}
        thread = threading.Thread(target=lambda: got.update(r=client.get(f"/api/calls/{cid}/events")))
        thread.start()
        time.sleep(0.1)
        env.vexa.states = [None]; env.vexa._s = 0  # bot je izašao
        assert env.wait_until(lambda: env.store.get_meta(cid).status == "finalizing")
        # dok drugi prolaz traje: poziv više nije "u toku", pa nov poziv može da krene
        assert client.get("/api/health").json()["call_in_progress"] is False
        release.set()
        thread.join(5)
        statuses = _statuses(got["r"].text)
    left = next(i for i, (s, _) in enumerate(statuses) if s == "finalizing")
    assert statuses[left] == ("finalizing", "Beležnik više nije u pozivu. Sprema se konačan transkript.")
    assert all(s != "live" for s, _ in statuses[left:]), statuses[left:]
    assert statuses[-1][0] == "done"
    assert [s.text for s in env.store.segments(cid, "final")] == ["Fakture kucamo ručno."]
    assert env.store.segments(cid, "final")[0].speaker == "Klijent"


def test_empty_second_pass_does_not_hide_the_live_transcript(env):
    app, release = _app_with_real_finalize(env, lambda *args: [])
    release.set()
    with TestClient(app, base_url="http://127.0.0.1:8700") as client:
        cid, _ = _live_call(env, client)
        env.vexa.states = [None]; env.vexa._s = 0
        assert env.wait_until(lambda: env.store.get_meta(cid).status == "done")
        body = client.get(f"/api/calls/{cid}").json()
    assert [s["text"] for s in body["segments"]] == ["fakture kucamo ručno"]
    assert "Sačuvan je transkript nastao uživo" in body["meta"]["error"]
