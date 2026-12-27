"""Povlačenje transkripta iz Vexe dok poziv traje i razglas događaja panelu."""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import asdict, replace
from typing import Awaitable, Callable

from sb.config import Settings
from sb.models import Segment
from sb.store import Store
from sb.translit import to_latin
from sb.vexa import VexaError

LIMIT_WARNING_S = 3000  # 50. minut; besplatan Meet prekida poziv u 60.
ADMISSION_TIMEOUT_S = 960  # 16 minuta čekanja pred vratima
START_GRACE_S = 60  # koliko se čeka da se bot uopšte pojavi u Vexi
# Bot koga Vexa ne navodi među pokrenutima: poziv se zatvara posle dva takva odgovora ako
# i Vexa vodi sastanak kao završen, a inače tek posle deset (oko 20 s). Jedan prazan
# odgovor Vexe tako ne zatvara poziv u kome je bot i dalje prisutan.
GONE_ROUNDS_CONFIRMED = 2
GONE_ROUNDS = 10
VEXA_ENDED = ("completed", "failed")

log = logging.getLogger("sb")

TEXT_WAITING = "Beležnik čeka da ga pustite u poziv"
TEXT_LIVE = "Beležnik u pozivu"
TEXT_VEXA_DOWN = "Transkripcija trenutno ne radi. Poziv se nastavlja normalno."
TEXT_NOT_ADMITTED = "Beležnik nije pušten u poziv"
TEXT_NO_MEETING = "Poziv na tom linku nije pronađen. Proverite link i pošaljite beležnika ponovo."
TEXT_ENDED = "Beležnik više nije u pozivu. Sprema se konačan transkript."


class Hub:
    """Razglas događaja po pozivu: svaki pretplatnik (SSE veza) ima svoj red."""

    def __init__(self) -> None:
        self._queues: dict[str, set[asyncio.Queue]] = {}

    def subscribe(self, call_id: str) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        self._queues.setdefault(call_id, set()).add(queue)
        return queue

    def unsubscribe(self, call_id: str, queue: asyncio.Queue) -> None:
        queues = self._queues.get(call_id)
        if queues is None:
            return
        queues.discard(queue)
        if not queues:
            del self._queues[call_id]

    def publish(self, call_id: str, event: dict) -> None:
        for queue in list(self._queues.get(call_id, ())):
            queue.put_nowait(event)


def label_speaker(name: str, my_names: tuple[str, ...]) -> str:
    name = (name or "").strip()
    if not name:
        return "Nepoznat"
    if name.casefold() in {n.strip().casefold() for n in my_names}:
        return "Ja"
    return name


def diff_segments(old: list[Segment], new: list[Segment]) -> tuple[list[Segment], list[str]]:
    """(dodati ili izmenjeni segmenti, id-jevi uklonjenih)."""
    before = {s.id: s for s in old}
    after = {s.id for s in new}
    changed = [s for s in new if before.get(s.id) != s]
    removed = [s.id for s in old if s.id not in after]
    return changed, removed


def merge_live(old: list[Segment], new: list[Segment]) -> list[Segment]:
    """Novi odgovor Vexe, plus završeni segmenti koje više ne navodi. Završen segment se
    ne gubi zbog kraćeg odgovora; ako se vratio pod drugim id-jem (isto vreme), važi novi."""
    ids = {s.id for s in new}
    kept = [s for s in old if s.completed and s.id not in ids
            and not any(n.start < s.end and s.start < n.end for n in new)]
    if not kept:
        return new
    return sorted(kept + new, key=lambda s: (s.start, s.id))


def limit_warning(elapsed_s: float) -> bool:
    return elapsed_s >= LIMIT_WARNING_S


def _status_event(status: str, text: str, elapsed_s: float, vexa_ok: bool = True) -> dict:
    return {"type": "status", "status": status, "text": text, "elapsed_s": elapsed_s,
            "limit_warning": limit_warning(elapsed_s), "vexa_ok": vexa_ok}


async def _poll(call_id: str, store: Store, vexa, hub: Hub, my_names: tuple[str, ...],
                now: float) -> tuple[str, bool | None]:
    """Jedan krug. Vraća (status poziva, da li bot radi); None znači da Vexa nije odgovorila."""
    meta = store.get_meta(call_id)
    elapsed = max(0.0, now - meta.started_at)
    if meta.status not in ("waiting", "live"):
        return meta.status, None
    try:
        raw = await vexa.transcript(meta.meet_id)
        state = await vexa.bot_state(meta.meet_id)
    except VexaError:
        hub.publish(call_id, _status_event(meta.status, TEXT_VEXA_DOWN, elapsed, vexa_ok=False))
        return meta.status, None

    segments = [
        replace(s, speaker=label_speaker(to_latin(s.speaker), my_names), text=to_latin(s.text))
        for s in raw
    ]
    before = store.segments(call_id, "live")
    segments = merge_live(before, segments)
    changed, removed = diff_segments(before, segments)
    if changed or removed:
        store.replace_live(call_id, segments)
        hub.publish(call_id, {"type": "segments", "changed": [asdict(s) for s in changed],
                              "removed": removed})

    status, error = meta.status, meta.error
    if status == "waiting":
        if state == "active" or segments:
            status = "live"
        elif elapsed >= ADMISSION_TIMEOUT_S:
            status, error = "error", TEXT_NOT_ADMITTED
    if status != meta.status:
        store.update_meta(call_id, status=status, error=error)

    text = {"waiting": TEXT_WAITING, "live": TEXT_LIVE, "error": TEXT_NOT_ADMITTED}[status]
    hub.publish(call_id, _status_event(status, text, elapsed))
    return status, state is not None


async def poll_once(call_id: str, store: Store, vexa, hub: Hub, my_names: tuple[str, ...],
                    now: float) -> str:
    """Povuče transkript, upiše ga latinicom sa obeleženim govornicima, objavi događaje.
    Vraća novi status poziva."""
    status, _ = await _poll(call_id, store, vexa, hub, my_names, now)
    return status


async def _vexa_end(vexa, meta) -> tuple[bool, str | None]:
    """(da li Vexa vodi sastanak kao završen, razlog)."""
    try:
        status, reason = await vexa.end_state(meta.meet_id, meeting_id=meta.vexa_meeting_id)
    except VexaError:
        return False, None
    return status in VEXA_ENDED, reason


async def run_poller(call_id: str, store: Store, vexa, hub: Hub, settings: Settings,
                     on_ended: Callable[[str], Awaitable[None]],
                     clock: Callable[[], float] = time.time,
                     sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
    """Povlači dok poziv traje. Bot koji više ne radi (vidi GONE_ROUNDS) završava poziv:
    ako je bio `live`, upisuje se `ended_at` i zove `on_ended(call_id)`; ako nije ni ušao,
    poziv postaje `error`. Neočekivana greška u jednom krugu ne prekida praćenje."""
    misses = 0
    while True:
        try:
            now = clock()
            status, running = await _poll(call_id, store, vexa, hub, settings.my_names, now)
            if status == "error":
                await _give_up(call_id, store, vexa, hub, now)
                return
            if status != "waiting" and status != "live":
                return
            meta = store.get_meta(call_id)
            if running:
                misses = 0
            elif running is False:
                misses += 1
                confirmed, reason = (await _vexa_end(vexa, meta) if misses >= GONE_ROUNDS_CONFIRMED
                                     else (False, None))
                # Bez potvrde Vexe: tek posle više praznih odgovora, a odmah po slanju bota
                # (dok se kontejner diže) nikako.
                waited = status == "live" or now - meta.started_at >= START_GRACE_S
                gone = confirmed or (waited and misses >= GONE_ROUNDS)
                if gone and status == "waiting":
                    text = TEXT_NO_MEETING if reason == "meeting_not_found" else TEXT_NOT_ADMITTED
                    store.update_meta(call_id, status="error", error=text)
                    await _give_up(call_id, store, vexa, hub, now)
                    return
                if gone:
                    meta = store.update_meta(call_id, ended_at=meta.ended_at or now)
                    hub.publish(call_id, _status_event(
                        "live", TEXT_ENDED, max(0.0, meta.ended_at - meta.started_at)))
                    await on_ended(call_id)
                    return
        except KeyError:
            return  # poziv je obrisan
        except Exception:
            log.exception("krug praćenja nije uspeo za %s; nastavljam", call_id)
            try:
                meta = store.get_meta(call_id)
                hub.publish(call_id, _status_event(
                    meta.status, TEXT_VEXA_DOWN, max(0.0, clock() - meta.started_at), vexa_ok=False))
            except Exception:
                pass
        await sleep(settings.poll_seconds)


async def _give_up(call_id: str, store: Store, vexa, hub: Hub, now: float) -> None:
    """Bot nije ušao u poziv: poziv se zatvara kao greška, a bot povlači da ne ostane pred vratima."""
    meta = store.update_meta(call_id, ended_at=now)
    hub.publish(call_id, dict(_status_event("error", meta.error or TEXT_NOT_ADMITTED,
                                            max(0.0, now - meta.started_at)), error=meta.error))
    try:
        await vexa.stop_bot(meta.meet_id)
    except VexaError:
        pass
