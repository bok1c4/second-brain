import asyncio
from dataclasses import replace

import pytest

from sb.config import Settings
from sb.models import Segment
from sb.poller import Hub, diff_segments, label_speaker, limit_warning, poll_once, run_poller
from sb.store import Store
from tests.fakes import FakeVexa

S = Settings(poll_seconds=2.0)


@pytest.fixture
def env(tmp_path):
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    hub = Hub()
    return store, call, hub, hub.subscribe(call.id)


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


def test_label_speaker():
    assert label_speaker("marko marković", ("Marko Marković",)) == "Ja"
    assert label_speaker("", ()) == "Nepoznat" and label_speaker("Ana", ()) == "Ana"


def test_diff():
    a, b = Segment("1","K","a",1,2,True), Segment("2","K","b",3,4,False)
    b2 = Segment("2","K","b duže",3,5,True)
    assert diff_segments([a, b], [a, b2]) == ([b2], [])
    assert diff_segments([a, b], [a]) == ([], ["2"])


def test_limit_warning():
    assert limit_warning(2999) is False and limit_warning(3000) is True


async def test_poll_once_stores_latin_labelled(env):
    store, call, hub, q = env
    fake = FakeVexa(transcripts=[[Segment("1","marko","Ћао, ERP",10,11,True)]], states=["active"])
    status = await poll_once(call.id, store, fake, hub, ("Marko",), now=call.started_at + 5)
    assert status == "live"
    assert store.segments(call.id, "live") == [Segment("1","Ja","Ćao, ERP",10,11,True)]
    assert q.get_nowait()["type"] == "segments"
    assert store.get_meta(call.id).status == "live"


async def test_vexa_error_keeps_call_alive(env):
    store, call, hub, q = env
    failing = FakeVexa(fail=True)
    status = await poll_once(call.id, store, failing, hub, (), now=call.started_at + 5)
    assert status == "waiting"
    event = q.get_nowait()
    assert "Poziv se nastavlja normalno" in event["text"]
    assert event["text"] == "Transkripcija trenutno ne radi. Poziv se nastavlja normalno."
    assert store.get_meta(call.id).status == "waiting"


async def test_never_admitted_becomes_error(env):
    store, call, hub, q = env
    idle = FakeVexa(transcripts=[[]], states=[None])
    assert await poll_once(call.id, store, idle, hub, (), now=call.started_at + 960) == "error"
    meta = store.get_meta(call.id)
    assert meta.status == "error" and meta.error == "Beležnik nije pušten u poziv"
    assert drain(q)[-1]["text"] == "Beležnik nije pušten u poziv"


async def test_still_at_the_door_after_16_minutes_is_error_too(env):
    store, call, hub, q = env
    at_door = FakeVexa(transcripts=[[]], states=["awaiting_admission"])
    assert await poll_once(call.id, store, at_door, hub, (), now=call.started_at + 959) == "waiting"
    assert await poll_once(call.id, store, at_door, hub, (), now=call.started_at + 960) == "error"


async def test_waiting_status_event(env):
    store, call, hub, q = env
    at_door = FakeVexa(transcripts=[[]], states=["awaiting_admission"])
    assert await poll_once(call.id, store, at_door, hub, (), now=call.started_at + 5) == "waiting"
    assert drain(q) == [{"type": "status", "status": "waiting", "elapsed_s": 5.0, "limit_warning": False,
                         "text": "Beležnik čeka da ga pustite u poziv", "vexa_ok": True}]


async def test_admitted_but_silent_call_is_live(env):
    # U probi (zadatak 1) bot je bio u pozivu 5 minuta bez ijednog segmenta.
    store, call, hub, q = env
    silent = FakeVexa(transcripts=[[]], states=["active"])
    assert await poll_once(call.id, store, silent, hub, (), now=call.started_at + 3000) == "live"
    event = drain(q)[-1]
    assert event["text"] == "Beležnik u pozivu" and event["limit_warning"] is True


async def test_completed_segment_replaces_its_draft(env):
    # Vexa završenom segmentu daje nov id; nacrt mora da nestane iz prikaza.
    store, call, hub, q = env
    draft = Segment("ch-0:1:100", "Ana", "fakture ku", 100, 101, False)
    done = Segment("ch-0:1:099", "Ana", "Fakture kucamo ručno.", 99, 102, True)
    fake = FakeVexa(transcripts=[[draft], [done]], states=["active"])
    await poll_once(call.id, store, fake, hub, (), now=call.started_at + 5)
    drain(q)
    await poll_once(call.id, store, fake, hub, (), now=call.started_at + 7)
    seg_event = [e for e in drain(q) if e["type"] == "segments"][0]
    assert seg_event["removed"] == ["ch-0:1:100"]
    assert seg_event["changed"] == [{"id": "ch-0:1:099", "speaker": "Ana", "text": "Fakture kucamo ručno.",
                                     "start": 99, "end": 102, "completed": True}]
    assert store.segments(call.id, "live") == [done]


async def test_unchanged_transcript_publishes_no_segments_event(env):
    store, call, hub, q = env
    fake = FakeVexa(transcripts=[[Segment("1", "Ana", "a", 1, 2, True)]], states=["active"])
    await poll_once(call.id, store, fake, hub, (), now=call.started_at + 5)
    drain(q)
    await poll_once(call.id, store, fake, hub, (), now=call.started_at + 7)
    assert [e["type"] for e in drain(q)] == ["status"]


def test_hub_delivers_only_to_subscribers_of_that_call():
    hub = Hub()
    a, b = hub.subscribe("one"), hub.subscribe("two")
    hub.publish("one", {"n": 1})
    hub.publish("nobody", {"n": 0})
    assert a.get_nowait() == {"n": 1} and b.empty()
    hub.unsubscribe("one", a)
    hub.publish("one", {"n": 2})
    assert a.empty()
    hub.unsubscribe("one", a)  # dvaput nije greška


async def fake_sleep_factory(log):
    async def sleep(seconds):
        log.append(seconds)
        await asyncio.sleep(0)
    return sleep


async def test_run_poller_calls_on_ended_once(env):
    store, call, hub, q = env
    seg = Segment("1", "Ana", "a", 1, 2, True)
    fake = FakeVexa(transcripts=[[seg]], states=["active", "active", None, None, None])
    ended, sleeps = [], []
    async def on_ended(call_id):
        ended.append(call_id)
    ticks = iter(range(1766845925, 1766846925))
    await run_poller(call.id, store, fake, hub, S, on_ended, clock=lambda: float(next(ticks)),
                     sleep=await fake_sleep_factory(sleeps))
    assert ended == [call.id] and store.get_meta(call.id).ended_at is not None
    assert sleeps == [2.0, 2.0, 2.0]  # četiri kruga, posle dva uzastopna "ne radi" staje


async def test_run_poller_survives_vexa_outage(env):
    store, call, hub, q = env
    store.update_meta(call.id, status="live")
    fake = FakeVexa(states=["active"])
    rounds = []
    async def sleep(seconds):
        rounds.append(seconds)
        fake.fail = len(rounds) in (1, 2)       # dva kruga Vexa ne radi
        if len(rounds) == 4:
            fake.states = [None]                # zatim bot izlazi
            fake._s = 0
        await asyncio.sleep(0)
    ended = []
    async def on_ended(call_id):
        ended.append(call_id)
    await run_poller(call.id, store, fake, hub, S, on_ended, clock=lambda: call.started_at + 10, sleep=sleep)
    assert ended == [call.id]
    texts = [e["text"] for e in drain(q) if e["type"] == "status"]
    assert "Transkripcija trenutno ne radi. Poziv se nastavlja normalno." in texts


async def test_run_poller_stops_without_on_ended_when_never_admitted(env):
    store, call, hub, q = env
    fake = FakeVexa(transcripts=[[]], states=[None])
    ended = []
    async def on_ended(call_id):
        ended.append(call_id)
    async def sleep(seconds):
        await asyncio.sleep(0)
    await run_poller(call.id, store, fake, hub, S, on_ended, clock=lambda: call.started_at + 1000, sleep=sleep)
    meta = store.get_meta(call.id)
    assert ended == [] and meta.status == "error" and meta.ended_at is not None
    assert fake.stopped == ["abc-defg-hij"]  # bot se zaustavlja da ne ostane pred vratima


async def test_run_poller_stops_when_call_is_deleted(env):
    store, call, hub, q = env
    fake = FakeVexa(states=["active"])
    async def sleep(seconds):
        store.delete_call(call.id)
        await asyncio.sleep(0)
    async def on_ended(call_id):
        raise AssertionError("ne sme da se pozove")
    await run_poller(call.id, store, fake, hub, S, on_ended, clock=lambda: call.started_at + 10, sleep=sleep)


async def test_speaker_name_in_cyrillic_is_stored_in_latin(tmp_path):
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1000.0)
    vexa = FakeVexa(transcripts=[[Segment("1", "Петар Петровић", "Добар дан", 1001, 1002, True)]])
    await poll_once(call.id, store, vexa, Hub(), ("Marko",), now=1003.0)
    assert store.segments(call.id, "live") == [Segment("1", "Petar Petrović", "Dobar dan", 1001, 1002, True)]
