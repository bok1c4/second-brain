"""Lažna Vexa za testove: isti metodi kao VexaClient, odgovori zadati unapred."""
from __future__ import annotations

from sb.models import Segment
from sb.vexa import VexaError


class FakeVexa:
    def __init__(self, transcripts=None, states=None, fail=False, audio_started=None, start_fails=False):
        # Svaka lista je niz odgovora po pozivu metoda; poslednji se ponavlja.
        self.transcripts: list[list[Segment]] = transcripts if transcripts is not None else [[]]
        self.states: list[str | None] = states if states is not None else ["active"]
        self.fail = fail
        self.start_fails = start_fails
        self.audio_started = audio_started
        self.end = ("completed", "stopped")
        self.started: list[tuple[str, str, str]] = []
        self.stopped: list[str] = []
        self.downloads: list[str] = []
        self.deleted: list[str] = []
        self.download_ids: list[int | None] = []
        self.delete_ids: list[int | None] = []
        self.transcription_ok: bool | None = True
        self._t = 0
        self._s = 0

    async def start_bot(self, meet_id, bot_name, language):
        if self.start_fails:
            raise VexaError("Vexa nije dostupna (ConnectError)")
        self.started.append((meet_id, bot_name, language))
        return 7

    async def meeting_id(self, meet_id):
        if self.fail:
            raise VexaError("Vexa je vratila 503")
        return 7

    async def transcription_healthy(self):
        return self.transcription_ok

    async def stop_bot(self, meet_id):
        if self.fail:
            raise VexaError("Vexa nije dostupna (ConnectError)")
        self.stopped.append(meet_id)

    async def transcript(self, meet_id):
        if self.fail:
            raise VexaError("Vexa je vratila 503")
        value = self.transcripts[min(self._t, len(self.transcripts) - 1)]
        self._t += 1
        return list(value)

    async def bot_state(self, meet_id):
        if self.fail:
            raise VexaError("Vexa je vratila 503")
        value = self.states[min(self._s, len(self.states) - 1)]
        self._s += 1
        return value

    async def is_running(self, meet_id):
        return await self.bot_state(meet_id) is not None

    async def end_state(self, meet_id, meeting_id=None):
        if self.fail:
            raise VexaError("Vexa je vratila 503")
        return self.end

    async def healthy(self):
        return not self.fail

    async def delete_audio(self, meet_id, meeting_id=None):
        self.deleted.append(meet_id)
        self.delete_ids.append(meeting_id)
        return True

    async def download_audio(self, meet_id, dest, meeting_id=None):
        self.downloads.append(meet_id)
        self.download_ids.append(meeting_id)
        if self.audio_started is not None:
            dest.write_bytes(b"webm")
        return self.audio_started
