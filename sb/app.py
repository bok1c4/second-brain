"""HTTP sloj: rute, SSE tokovi, poslovi u pozadini i oporavak posle restarta."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import time
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator, Callable
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from sb.brain import BrainError, Final, clean_env, stream_answer
from sb.config import Settings, load_settings
from sb.knowledge import load_brief, load_knowledge
from sb.models import Answer, CallMeta
from sb.poller import (TEXT_ENDED, TEXT_LIVE, TEXT_NOT_ADMITTED, TEXT_WAITING, Hub, limit_warning,
                       run_poller)
from sb.prompts import BUTTONS, SYSTEM_RULES, build_prompt, select_scope
from sb.retention import purge_old_audio
from sb.secondpass import finalize_call
from sb.store import Store
from sb.vexa import VexaClient, VexaError, parse_meet_id

log = logging.getLogger("sb")

STATIC_DIR = Path(__file__).parent / "static"
IN_PROGRESS = ("waiting", "live")
LANGUAGES = ("sr", "en", "auto")
SCOPES = ("5min", "ceo")
# Panel se otvara lokalno ili preko `tailscale serve`; ostala imena hosta se
# odbijaju, da strana sa interneta ne može da čita transkripte (DNS rebinding).
ALLOWED_HOSTS = ["127.0.0.1", "localhost", "*.ts.net"]
# Razlozi sa kojima Vexa završava poziv koji je normalno priveden kraju.
NORMAL_END_REASONS = ("stopped", "left_alone", "left")
END_REASON_TEXT = {"stopped_without_request": "bot je ugašen", "evicted": "bot je izbačen iz poziva",
                   "max_bot_time_exceeded": "isteklo je najduže vreme bota"}
PURGE_EVERY_S = 24 * 3600
HEALTH_CACHE_S = 60.0
SSE_PING_S = 15.0

TEXT_FINALIZING = TEXT_ENDED
TEXT_DONE = "Poziv je završen."
TEXT_NO_TRANSCRIPT = "Još nema transkripta"
TEXT_EMPTY_CALL = "Poziv nema transkript"
TEXT_LEFT_ALONE = ("Beležnik je sam izašao iz poziva jer dugo nikoga nije čuo. "
                   "Ako poziv još traje, pošaljite ga ponovo.")
TEXT_BUSY = "Odgovor je u toku"
TEXT_AFTER_CALL = "Dostupno posle poziva"
TEXT_NO_CALL = "Poziv ne postoji"


class NewCall(BaseModel):
    meet_link: str = ""
    client: str = ""
    language: str = "sr"


class Ask(BaseModel):
    button: str = ""
    scope: str = "5min"
    question: str | None = None
    include_earlier: bool = False


def claude_auth_info(settings: Settings) -> dict:
    """Iz `claude auth status`: {'method': authMethod ili 'none', 'expires_at': epoch ili None}."""
    none = {"method": "none", "expires_at": None}
    try:
        out = subprocess.run([settings.claude_bin, "auth", "status"], env=clean_env(os.environ),
                             capture_output=True, text=True, timeout=20)
        info = json.loads(out.stdout)
        if out.returncode != 0 or not isinstance(info, dict) or not info.get("loggedIn"):
            return none
    except (OSError, ValueError, subprocess.SubprocessError):
        return none
    expires_at = None
    try:
        expires_at = datetime.fromisoformat(str(info["loginExpiresAt"]).replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError):
        pass
    return {"method": str(info.get("authMethod") or "none"), "expires_at": expires_at}


def claude_auth_status(settings: Settings) -> str:
    """`authMethod` iz `claude auth status` (npr. 'claude.ai'), ili 'none' pri grešci."""
    return claude_auth_info(settings)["method"]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream(generator: AsyncIterator[str]) -> StreamingResponse:
    return StreamingResponse(generator, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _status_event(meta: CallMeta, now: float) -> dict:
    text = {"waiting": TEXT_WAITING, "live": TEXT_LIVE, "finalizing": TEXT_FINALIZING,
            "done": TEXT_DONE}.get(meta.status) or meta.error or TEXT_NOT_ADMITTED
    elapsed = max(0.0, (meta.ended_at or now) - meta.started_at)
    return {"type": "status", "status": meta.status, "text": text, "elapsed_s": elapsed,
            "limit_warning": meta.status in IN_PROGRESS and limit_warning(elapsed),
            "vexa_ok": True, "error": meta.error}


def create_app(settings: Settings, store: Store, vexa, hub: Hub, brain: Callable = stream_answer,
               finalize: Callable = finalize_call,
               auth_status: Callable[[Settings], str | dict] = claude_auth_info) -> FastAPI:
    tasks: set[asyncio.Task] = set()
    pollers: dict[str, asyncio.Task] = {}
    finalizing: set[str] = set()
    answering: set[str] = set()
    stop_requested: set[str] = set()  # pozivi koje je korisnik sam završio
    create_lock = asyncio.Lock()
    health_cache: dict = {"at": 0.0, "claude": "none", "expires_at": None}

    def spawn(coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return task

    # --- poslovi u pozadini ------------------------------------------------

    def publish_state(call_id: str, with_segments: bool = False) -> None:
        try:
            meta = store.get_meta(call_id)
            if with_segments:
                hub.publish(call_id, {"type": "segments", "reset": True, "removed": [],
                                      "changed": [asdict(s) for s in store.segments(call_id, "best")]})
            hub.publish(call_id, _status_event(meta, time.time()))
        except KeyError:
            pass

    async def run_finalize(call_id: str) -> None:
        try:
            publish_state(call_id)
            try:
                await finalize(call_id, store, vexa, settings)
            except Exception as exc:  # poziv ne sme da ostane zaglavljen u `finalizing`
                log.exception("konačan transkript nije uspeo za %s", call_id)
                store.update_meta(call_id, status="done",
                                  error=f"Konačan transkript nije napravljen ({exc}).")
            publish_state(call_id, with_segments=True)
        except KeyError:
            pass  # poziv je obrisan
        finally:
            finalizing.discard(call_id)

    def start_finalize(call_id: str) -> None:
        if call_id not in finalizing:
            finalizing.add(call_id)
            spawn(run_finalize(call_id))

    async def on_ended(call_id: str) -> None:
        """Bot više nije u pozivu. Ako ga niko nije zaustavio, ostaje beleška."""
        meta = store.get_meta(call_id)
        try:
            status, reason = await vexa.end_state(meta.meet_id, meeting_id=meta.vexa_meeting_id)
        except VexaError:
            status, reason = None, None  # ne zna se; bez beleške
        asked = call_id in stop_requested
        normal = asked or (status == "completed" and reason in NORMAL_END_REASONS)
        stop_requested.discard(call_id)
        if not asked and status == "completed" and reason == "left_alone" and not meta.error:
            # Uredan kraj, ali ga korisnik nije tražio: mora da zna ako poziv još traje.
            store.update_meta(call_id, error=TEXT_LEFT_ALONE)
        elif not normal and status is not None and not meta.error:
            why = END_REASON_TEXT.get(reason) or reason or (
                status if status == "failed" else "bot je nestao")
            store.update_meta(call_id, error=(
                f"Beležnik je prekinut pre kraja poziva ({why}). "
                "Transkript do tog trenutka je sačuvan."))
        # Odmah `finalizing`: panel prestaje da tvrdi da je bot u pozivu, a nov poziv može da krene.
        store.update_meta(call_id, status="finalizing")
        start_finalize(call_id)

    async def poll(call_id: str) -> None:
        try:
            await run_poller(call_id, store, vexa, hub, settings, on_ended)
        except Exception:
            log.exception("povlačenje transkripta je stalo za %s", call_id)
        finally:
            if pollers.get(call_id) is asyncio.current_task():
                del pollers[call_id]

    def start_poller(call_id: str) -> None:
        pollers[call_id] = spawn(poll(call_id))

    async def purge_loop() -> None:
        while True:
            try:
                purged = purge_old_audio(store, time.time(), settings.audio_days)
                if purged:
                    log.info("obrisan zvuk starijih poziva: %s", ", ".join(purged))
            except Exception:
                log.exception("brisanje starog zvuka nije uspelo")
            await asyncio.sleep(PURGE_EVERY_S)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for meta in store.list_calls():
            if meta.status in IN_PROGRESS:
                start_poller(meta.id)
            elif meta.status == "finalizing":
                start_finalize(meta.id)
        spawn(purge_loop())
        yield
        for task in list(tasks):
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(title="Second brain", lifespan=lifespan, docs_url=None, redoc_url=None,
                  openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

    @app.middleware("http")
    async def same_origin_only(request: Request, call_next):
        """Zahtev koji nešto menja prima se samo sa stranice samog panela."""
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            site = request.headers.get("sec-fetch-site")
            origin = request.headers.get("origin")
            if site is not None:
                allowed = site in ("same-origin", "none")
            elif origin is not None:
                allowed = urlsplit(origin).netloc in (
                    request.headers.get("host"), request.headers.get("x-forwarded-host"))
            else:
                allowed = True  # nije browser (curl, test)
            if not allowed:
                return JSONResponse({"detail": "Zahtev sa druge adrese nije dozvoljen"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": "Neispravan zahtev"}, status_code=422)

    # --- pomoćne --------------------------------------------------------------

    def meta_or_404(call_id: str) -> CallMeta:
        try:
            return store.get_meta(call_id)
        except KeyError:
            raise HTTPException(404, TEXT_NO_CALL) from None

    def no_transcript_text(meta: CallMeta) -> str:
        """Tokom poziva transkript tek stiže; završen poziv u kome niko nije govorio ga neće ni imati."""
        return TEXT_EMPTY_CALL if meta.status == "done" else TEXT_NO_TRANSCRIPT

    def earlier_calls(meta: CallMeta) -> list[CallMeta]:
        """Raniji pozivi sa istim klijentom, najstariji prvi."""
        calls = [m for m in store.calls_for_client(meta.client, exclude=meta.id)
                 if m.started_at < meta.started_at]
        return sorted(calls, key=lambda m: m.started_at)

    def prepare(call_id: str, ask: Ask) -> tuple[CallMeta, str, str, str | None, str | None]:
        """Provere zajedničke za `ask` i `prompt`. Vraća (meta, id dugmeta, opseg,
        pitanje, upit); upit je None kad u opsegu nema završenih segmenata."""
        meta = meta_or_404(call_id)
        button = BUTTONS.get(ask.button)
        if button is None:
            raise HTTPException(422, "Nepoznato dugme")
        if ask.scope not in SCOPES:
            raise HTTPException(422, "Nepoznat opseg")
        question = None
        if "{question}" in button.task:
            question = (ask.question or "").strip()
            if not question:
                raise HTTPException(422, "Upišite pitanje")
        if not button.live and meta.status != "done":
            raise HTTPException(409, TEXT_AFTER_CALL)

        scope = ask.scope if button.live else "ceo"
        segments = store.segments(call_id, "best")
        if meta.status in IN_PROGRESS:
            now = time.time()
        else:  # arhiva: "poslednjih 5 min" znači poslednjih 5 minuta razgovora
            now = max((s.end for s in segments if s.completed), default=0.0)
        segments = select_scope(segments, scope, now)
        if not segments:
            return meta, button.id, scope, question, None
        earlier = []
        if ask.include_earlier and not button.live:
            earlier = [(m, store.segments(m.id, "best")) for m in earlier_calls(meta)]
        prompt = build_prompt(button.id, segments, load_knowledge(settings.knowledge_dir),
                              load_brief(settings.knowledge_dir, meta.client), question, earlier)
        return meta, button.id, scope, question, prompt

    # --- pozivi ---------------------------------------------------------------

    @app.post("/api/calls", status_code=201)
    async def create_call(body: NewCall):
        client = body.client.strip()
        if not client:
            raise HTTPException(422, "Upišite ime klijenta")
        if body.language not in LANGUAGES:
            raise HTTPException(422, "Jezik mora biti sr, en ili auto")
        try:
            meet_id = parse_meet_id(body.meet_link)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        async with create_lock:
            if any(m.status in IN_PROGRESS for m in store.list_calls()):
                raise HTTPException(409, "Već postoji poziv u toku")
            try:
                meeting_id = await vexa.start_bot(meet_id, settings.bot_name, body.language)
            except VexaError as exc:
                # Vexa je možda ipak pokrenula bota (spor odgovor), ili bot od ranije stoji u
                # tom pozivu. Tada se poziv otvara nad njim, umesto da ostane bez zapisa.
                try:
                    adopted = await vexa.bot_state(meet_id) is not None
                    meeting_id = await vexa.meeting_id(meet_id) if adopted else None
                except VexaError:
                    adopted = False
                if not adopted:
                    raise HTTPException(502, f"Beležnik nije poslat: {exc}") from None
                log.warning("Vexa je javila grešku (%s), ali bot radi; poziv se otvara nad njim", exc)
            try:
                meta = store.create_call(client, meet_id, body.language, now=time.time(),
                                         vexa_meeting_id=meeting_id)
            except Exception:
                try:
                    await vexa.stop_bot(meet_id)  # bot bez zapisa ne sme da ostane u pozivu
                except VexaError:
                    pass
                raise
        start_poller(meta.id)
        return {"call_id": meta.id}

    @app.post("/api/calls/{call_id}/stop")
    async def stop_call(call_id: str):
        meta = meta_or_404(call_id)
        if meta.status not in IN_PROGRESS:
            return {"status": meta.status}
        stopped = True
        again = call_id in stop_requested  # drugi pritisak: bot nije izašao ni posle prvog
        stop_requested.add(call_id)
        try:
            await vexa.stop_bot(meta.meet_id)
        except VexaError:
            stopped = False
        meta = meta_or_404(call_id)
        if meta.status == "waiting":
            # Bot nije ni ušao: nema šta da se transkribuje.
            store.update_meta(call_id, status="done", ended_at=time.time())
            publish_state(call_id)
        elif meta.status == "live":
            poller = pollers.get(call_id)
            if not stopped or again or poller is None or poller.done():
                # Vexa ne odgovara, bot neće da izađe ili povlačenje ne radi: poziv se zatvara
                # sa naše strane.
                store.update_meta(call_id, status="finalizing", ended_at=meta.ended_at or time.time())
                start_finalize(call_id)
        return {"status": meta_or_404(call_id).status}

    @app.get("/api/calls")
    async def list_calls():
        return [asdict(m) for m in store.list_calls()]

    @app.get("/api/calls/{call_id}")
    async def get_call(call_id: str):
        meta = meta_or_404(call_id)
        return {
            "meta": asdict(meta),
            "segments": [asdict(s) for s in store.segments(call_id, "best")],
            "answers": [asdict(a) for a in store.answers(call_id)],
            "earlier": [{"id": m.id, "started_at": m.started_at} for m in reversed(earlier_calls(meta))],
            "answering": call_id in answering,  # odgovor se još piše (i kad je panel izgubio vezu)
        }

    @app.delete("/api/calls/{call_id}", status_code=204)
    async def delete_call(call_id: str):
        meta = meta_or_404(call_id)
        if meta.status in IN_PROGRESS or meta.status == "finalizing" or call_id in finalizing:
            raise HTTPException(409, "Poziv je u toku")
        store.delete_call(call_id)
        return Response(status_code=204)

    @app.get("/api/calls/{call_id}/events")
    async def events(call_id: str):
        meta_or_404(call_id)

        async def stream() -> AsyncIterator[str]:
            queue = hub.subscribe(call_id)
            try:
                try:
                    meta = store.get_meta(call_id)
                    snapshot = [asdict(s) for s in store.segments(call_id, "best")]
                except KeyError:
                    return
                yield _sse("segments", {"type": "segments", "reset": True, "changed": snapshot,
                                        "removed": []})
                yield _sse("status", _status_event(meta, time.time()))
                if meta.status in ("done", "error"):
                    return
                while True:
                    try:
                        event = await asyncio.wait_for(queue.get(), SSE_PING_S)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        continue
                    yield _sse(str(event.get("type", "message")), event)
                    if event.get("type") == "status" and event.get("status") in ("done", "error"):
                        return
            finally:
                hub.unsubscribe(call_id, queue)

        return _stream(stream())

    # --- pitanja --------------------------------------------------------------

    async def answer(call_id: str, button_id: str, scope: str, question: str | None, prompt: str,
                     out: asyncio.Queue) -> None:
        """Pušta upit kroz Claude i upisuje odgovor. Radi do kraja i kad panel
        prekine vezu, pa odgovor ostaje u arhivi."""
        parts: list[str] = []
        try:
            async for chunk in brain(settings, BUTTONS[button_id], prompt):
                if isinstance(chunk, Final):  # ceo odgovor; zamenjuje ono što je do sada stiglo
                    parts = [str(chunk)]
                    out.put_nowait(("replace", {"text": str(chunk)}))
                    continue
                parts.append(chunk)
                out.put_nowait(("delta", {"text": chunk}))
            text = "".join(parts).strip()
            if not text:
                raise BrainError("Claude nije vratio odgovor")
            saved = Answer(button_id, scope, question, text, time.time())
            store.append_answer(call_id, saved)
            out.put_nowait(("done", asdict(saved)))
        except BrainError as exc:
            out.put_nowait(("error", {"text": str(exc)}))
        except KeyError:
            out.put_nowait(("error", {"text": TEXT_NO_CALL}))
        except Exception as exc:
            log.exception("odgovor nije uspeo za %s", call_id)
            out.put_nowait(("error", {"text": f"Greška: {exc}"}))
        finally:
            answering.discard(call_id)
            out.put_nowait(None)

    @app.post("/api/calls/{call_id}/ask")
    async def ask(call_id: str, body: Ask):
        meta, button_id, scope, question, prompt = prepare(call_id, body)
        if call_id in answering:
            raise HTTPException(409, TEXT_BUSY)
        out: asyncio.Queue = asyncio.Queue()
        if prompt is None:
            out.put_nowait(("error", {"text": no_transcript_text(meta)}))
            out.put_nowait(None)
        else:
            answering.add(call_id)
            spawn(answer(call_id, button_id, scope, question, prompt, out))

        async def stream() -> AsyncIterator[str]:
            while (item := await out.get()) is not None:
                yield _sse(*item)

        return _stream(stream())

    @app.get("/api/calls/{call_id}/prompt")
    async def prompt_for_copy(call_id: str, button: str = "", scope: str = "5min",
                              question: str | None = None, include_earlier: bool = False):
        meta, _button, _scope, _question, prompt = prepare(
            call_id, Ask(button=button, scope=scope, question=question, include_earlier=include_earlier))
        if prompt is None:
            raise HTTPException(409, no_transcript_text(meta))
        return PlainTextResponse(SYSTEM_RULES + "\n" + prompt)

    # --- stanje i panel -------------------------------------------------------

    @app.get("/api/health")
    async def health():
        now = time.monotonic()
        if health_cache["at"] == 0.0 or now - health_cache["at"] > HEALTH_CACHE_S:
            auth = await asyncio.to_thread(auth_status, settings)
            if not isinstance(auth, dict):
                auth = {"method": auth, "expires_at": None}
            health_cache.update(claude=auth.get("method") or "none", expires_at=auth.get("expires_at"), at=now)
        try:
            vexa_ok = bool(await vexa.healthy())
        except Exception:
            vexa_ok = False
        try:
            transcription = await vexa.transcription_healthy()  # None: provera nije podešena
        except Exception:
            transcription = False
        expires_at = health_cache["expires_at"]
        days_left = None if expires_at is None else max(0, int((expires_at - time.time()) // 86400))
        return {"vexa": vexa_ok, "transcription": transcription, "claude": health_cache["claude"],
                "claude_days_left": days_left,
                "call_in_progress": any(m.status in IN_PROGRESS for m in store.list_calls())}

    @app.get("/")
    async def index():
        page = STATIC_DIR / "index.html"
        if not page.is_file():
            raise HTTPException(404, "Panel nije instaliran")
        return FileResponse(page, headers={"Cache-Control": "no-cache"})

    app.mount("/static", StaticFiles(directory=STATIC_DIR, check_dir=False), name="static")
    return app


def create_app_from_env() -> FastAPI:
    settings = load_settings(os.environ)
    return create_app(settings, Store(Path(settings.data_dir) / "calls"),
                      VexaClient(settings.vexa_url, settings.vexa_key,
                                 transcription_url=settings.whisper_url), Hub())


app = create_app_from_env()
