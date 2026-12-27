"""Zajednički pribor za testove HTTP sloja: aplikacija sa lažnom Vexom, lažnim
Claudeom i lažnim drugim prolazom."""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sb.app import create_app
from sb.brain import BrainError
from sb.config import Settings
from sb.models import Segment
from sb.poller import Hub
from sb.store import Store
from tests.fakes import FakeVexa


class FakeBrain:
    """Zamena za stream_answer. mode: 'ok' | 'slow' | 'fail' | 'empty'."""

    def __init__(self) -> None:
        self.mode = "ok"
        self.calls: list[tuple[str, str]] = []  # (id dugmeta, upit)
        self.started = threading.Event()
        self.release = threading.Event()

    async def __call__(self, settings, button, prompt):
        self.calls.append((button.id, prompt))
        self.started.set()
        if self.mode == "fail":
            yield "Klijent je"
            raise BrainError("Usage limit reached")
        if self.mode == "empty":
            return
        yield "Klijent je rekao: "
        if self.mode == "slow":
            while not self.release.is_set():
                await asyncio.sleep(0.01)
        yield "fakture kucamo ručno"


def wait_until(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


@pytest.fixture
def env(tmp_path):
    settings = Settings(data_dir=tmp_path, knowledge_dir=tmp_path / "znanje", poll_seconds=0.01)
    env = SimpleNamespace(
        settings=settings, store=Store(tmp_path / "calls"), vexa=FakeVexa(states=["awaiting_admission"]),
        hub=Hub(), brain=FakeBrain(), finalized=[], auth="claude.ai", wait_until=wait_until,
    )

    async def finalize(call_id, store, vexa, settings):
        env.finalized.append(call_id)
        store.set_final(call_id, [s for s in store.segments(call_id, "live") if s.completed])
        store.update_meta(call_id, status="done")

    env.finalize = finalize
    env.make_app = lambda: create_app(
        settings, env.store, env.vexa, env.hub, brain=env.brain, finalize=env.finalize,
        auth_status=lambda s: env.auth)
    return env


@pytest.fixture
def client(env):
    with TestClient(env.make_app(), base_url="http://127.0.0.1:8700") as c:
        yield c


@pytest.fixture
def fake_vexa(env):
    return env.vexa


@pytest.fixture
def failing_vexa(env):
    env.vexa.start_fails = True
    env.vexa.fail = True  # Vexa ne radi: ni status bota se ne dobija
    return env.vexa


@pytest.fixture
def fake_brain(env):
    return env.brain


@pytest.fixture
def slow_brain(env):
    env.brain.mode = "slow"
    yield env.brain
    env.brain.release.set()


@pytest.fixture
def failing_brain(env):
    env.brain.mode = "fail"
    return env.brain


@pytest.fixture
def call_id(client):
    """Poziv u kome bot još čeka da bude pušten: transkripta nema."""
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "Petrović", "language": "sr"})
    assert r.status_code == 201
    return r.json()["call_id"]


@pytest.fixture
def call_with_segments(env, client):
    """Poziv uživo sa dva završena segmenta i jednim nacrtom."""
    now = time.time()
    env.vexa.transcripts = [[
        Segment("1", "Klijent", "fakture kucamo ručno", now - 20, now - 15, True),
        Segment("2", "Marko", "koliko faktura mesečno?", now - 12, now - 10, True),
        Segment("3", "Klijent", "oko če", now - 5, now - 4, False),
    ]]
    env.vexa.states = ["active"]
    r = client.post("/api/calls", json={"meet_link": "abc-defg-hij", "client": "Petrović", "language": "sr"})
    assert r.status_code == 201
    cid = r.json()["call_id"]
    assert wait_until(lambda: len(env.store.segments(cid, "live")) == 3 and env.store.get_meta(cid).status == "live")
    return cid


@pytest.fixture
def done_call(env):
    """Završen poziv u arhivi, sa konačnim transkriptom."""
    meta = env.store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    env.store.replace_live(meta.id, [Segment("1", "Klijent", "fakture kucamo rucno", 1766845930.0, 1766845935.0, True)])
    env.store.set_final(meta.id, [Segment("f1", "Klijent", "Fakture kucamo ručno.", 1766845930.0, 1766845935.0, True)])
    env.store.update_meta(meta.id, status="done", ended_at=1766849000.0)
    return meta.id
