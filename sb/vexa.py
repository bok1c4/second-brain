"""Klijent za Vexa API (self-hosted, v1.0.2) i prepoznavanje Google Meet linka.

Imena polja potiču iz stvarnih odgovora snimljenih u tests/fixtures/ (vidi
docs/spikes.md, odeljak "Vexa").
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from sb.models import Segment

_CODE = re.compile(r"[a-z]{3}-[a-z]{4}-[a-z]{3}")
_NOT_MEET = "Ovo nije Google Meet link"
# Vexin bot sam izlazi kad 10 minuta nikoga ne čuje. Dok se čeka klijent to je prekratko,
# pa tražimo 20 minuta (i za "niko nije ušao" i za "svi su izašli").
ALONE_TIMEOUT_MS = 20 * 60 * 1000
START_TIMEOUT_S = 30.0  # Vexa pri slanju bota diže kontejner; 10 s ume da bude malo


def parse_meet_id(text: str) -> str:
    """Vraća kod poziva oblika 'abc-defg-hij' iz golog koda ili meet.google.com linka."""
    text = (text or "").strip().lower()
    if _CODE.fullmatch(text):
        return text
    if not text or any(ch.isspace() for ch in text):
        raise ValueError(_NOT_MEET)
    try:
        parts = urlsplit(text if "://" in text else f"https://{text}")
    except ValueError:
        raise ValueError(_NOT_MEET) from None
    code = parts.path.strip("/")
    if parts.scheme in ("http", "https") and parts.hostname == "meet.google.com" and _CODE.fullmatch(code):
        return code
    raise ValueError(_NOT_MEET)


class VexaError(Exception):
    """Vexa je vratila 4xx/5xx ili nije dostupna."""


def _recording_start(recording: dict, media_file: dict) -> float:
    """Epoch početka snimka: `capture_started_at_ms` zvučnog fajla, inače `created_at` snimka."""
    started_ms = media_file.get("capture_started_at_ms")
    if started_ms:
        return float(started_ms) / 1000
    try:
        return datetime.fromisoformat(str(recording["created_at"]).replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError) as exc:
        raise VexaError("Snimak nema vreme početka") from exc


class VexaClient:
    def __init__(self, base_url: str, api_key: str,
                 transport: httpx.AsyncBaseTransport | None = None, timeout: float = 10.0,
                 transcription_url: str = "") -> None:
        self.transcription_url = transcription_url
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._transport = transport
        self._timeout = timeout

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.base_url, headers={"X-API-Key": self.api_key},
            transport=self._transport, timeout=timeout or self._timeout,
        )

    async def _request(self, method: str, path: str, timeout: float | None = None,
                       **kwargs) -> httpx.Response:
        try:
            async with self._client(timeout) as client:
                response = await client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise VexaError(f"Vexa nije dostupna ({type(exc).__name__})") from exc
        if response.status_code >= 400:
            raise VexaError(f"Vexa je vratila {response.status_code}: {response.text[:200]}")
        return response

    async def _json(self, method: str, path: str, **kwargs) -> dict:
        response = await self._request(method, path, **kwargs)
        try:
            body = response.json()
        except ValueError as exc:
            raise VexaError("Vexa je vratila odgovor koji nije JSON") from exc
        if not isinstance(body, dict):
            raise VexaError("Vexa je vratila neočekivan oblik odgovora")
        return body

    # --- bot ---------------------------------------------------------------

    async def start_bot(self, meet_id: str, bot_name: str, language: str) -> int | None:
        """Šalje bota. Vraća Vexin id sastanka (None ako ga odgovor nema)."""
        body = {"platform": "google_meet", "native_meeting_id": meet_id, "bot_name": bot_name,
                "language": language, "recording_enabled": True,
                "automatic_leave": {"no_one_joined_timeout": ALONE_TIMEOUT_MS,
                                    "max_time_left_alone": ALONE_TIMEOUT_MS}}
        response = await self._request("POST", "/bots", timeout=START_TIMEOUT_S, json=body)
        try:
            meeting_id = response.json().get("id")
        except (ValueError, AttributeError):
            return None
        return meeting_id if isinstance(meeting_id, int) and not isinstance(meeting_id, bool) else None

    async def meeting_id(self, meet_id: str) -> int | None:
        """Vexin id poslednjeg sastanka na tom Meet linku."""
        value = (await self._json("GET", f"/transcripts/google_meet/{meet_id}")).get("id")
        return value if isinstance(value, int) and not isinstance(value, bool) else None

    async def stop_bot(self, meet_id: str) -> None:
        await self._request("DELETE", f"/bots/google_meet/{meet_id}")

    async def bot_state(self, meet_id: str) -> str | None:
        """Vexin status bota ('joining', 'awaiting_admission', 'active'), ili None ako bot ne radi."""
        body = await self._json("GET", "/bots/status")
        for bot in body.get("running") or []:
            if bot.get("native_meeting_id") == meet_id:
                return str(bot.get("status") or "")
        return None

    async def is_running(self, meet_id: str) -> bool:
        return await self.bot_state(meet_id) is not None

    async def healthy(self) -> bool:
        try:
            await self._json("GET", "/bots/status")
            return True
        except VexaError:
            return False

    async def transcription_healthy(self) -> bool | None:
        """Da li Whisper jedinica radi; None ako adresa provere nije podešena."""
        if not self.transcription_url:
            return None
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=5.0) as client:
                response = await client.get(self.transcription_url)
            return response.status_code == 200 and response.json().get("status") == "healthy"
        except (httpx.HTTPError, ValueError, AttributeError):
            return False

    # --- transkript --------------------------------------------------------

    async def transcript(self, meet_id: str) -> list[Segment]:
        body = await self._json("GET", f"/transcripts/google_meet/{meet_id}")
        try:
            return [
                Segment(
                    id=str(s["segment_id"]), speaker=str(s.get("speaker") or ""),
                    text=str(s.get("text") or ""), start=float(s["start"]), end=float(s["end"]),
                    completed=bool(s.get("completed")),
                )
                for s in body.get("segments") or []
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise VexaError("Vexa je vratila segment u neočekivanom obliku") from exc

    async def end_state(self, meet_id: str, meeting_id: int | None = None) -> tuple[str, str | None]:
        """(Vexin status poziva, razlog završetka): npr. ('completed', 'stopped'),
        ('completed', 'left_alone'), ('failed', 'join_failure'), ('active', None).
        Sa `meeting_id` čita baš taj sastanak, i kad je na istom linku u međuvremenu počeo nov."""
        body = None
        if meeting_id is not None:
            meetings = (await self._json("GET", "/meetings")).get("meetings") or []
            body = next((m for m in meetings if isinstance(m, dict) and m.get("id") == meeting_id), None)
        if body is None:
            body = await self._json("GET", f"/transcripts/google_meet/{meet_id}")
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        reason = data.get("completion_reason")
        if reason == "stopped" and not data.get("stop_requested"):
            reason = "stopped_without_request"  # bot je ugašen, a niko nije tražio stop
        return str(body.get("status") or ""), str(reason) if reason else None

    # --- snimak ------------------------------------------------------------

    async def _audio_recordings(self, meet_id: str,
                                meeting_id: int | None = None) -> list[tuple[dict, dict]]:
        """Završeni snimci tog poziva koji imaju zvuk, najnoviji prvi: (snimak, zvučni fajl)."""
        recordings = (await self._json("GET", "/recordings")).get("recordings") or []
        if not recordings:
            return []
        # /recordings vraća snimke svih poziva, vezane za Vexin interni id poziva.
        if meeting_id is None:
            meeting_id = (await self._json("GET", f"/transcripts/google_meet/{meet_id}")).get("id")
        mine = [r for r in recordings if meeting_id is not None and r.get("meeting_id") == meeting_id]
        found = []
        for recording in sorted(mine, key=lambda r: str(r.get("created_at") or ""), reverse=True):
            audio = [m for m in recording.get("media_files") or [] if m.get("type") == "audio"]
            if recording.get("status") == "completed" and audio:
                found.append((recording, audio[0]))
        return found

    async def download_audio(self, meet_id: str, dest: Path,
                             meeting_id: int | None = None) -> float | None:
        """Skida zvuk poziva u `dest`; vraća epoch početka snimka, ili None ako snimka nema."""
        for recording, audio in await self._audio_recordings(meet_id, meeting_id):
            master = await self._json("GET", f"/recordings/{recording['id']}/master",
                                      params={"type": "audio"})
            raw_url = master.get("raw_url")
            if not raw_url:
                continue
            started = _recording_start(recording, audio)
            await self._download(str(raw_url), Path(dest))
            return started
        return None

    async def delete_audio(self, meet_id: str, meeting_id: int | None = None) -> bool:
        """Briše Vexinu kopiju zvuka tog poziva (pošto je skinuta). True ako je nešto obrisano."""
        deleted = False
        for recording, _audio in await self._audio_recordings(meet_id, meeting_id):
            await self._request("DELETE", f"/recordings/{recording['id']}")
            deleted = True
        return deleted

    async def _download(self, url: str, dest: Path) -> None:
        tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
        try:
            # Ključ ide samo Vexi: relativan raw_url ide kroz klijenta sa zaglavljem,
            # a potpuna adresa na drugom serveru dobija zahtev bez ključa.
            own = url.startswith("/") or url.startswith(self.base_url + "/")
            client = self._client(timeout=300.0) if own else httpx.AsyncClient(
                transport=self._transport, timeout=300.0)
            async with client, client.stream("GET", url) as response:
                if response.status_code >= 400:
                    raise VexaError(f"Vexa je vratila {response.status_code} za zvuk")
                with tmp.open("wb") as f:
                    async for chunk in response.aiter_bytes():
                        f.write(chunk)
            os.replace(tmp, dest)
        except httpx.HTTPError as exc:
            raise VexaError(f"Zvuk nije skinut ({type(exc).__name__})") from exc
        finally:
            tmp.unlink(missing_ok=True)
