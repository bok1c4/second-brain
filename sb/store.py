"""Arhiva poziva u fajlovima: jedan folder po pozivu.

    <root>/<call_id>/meta.json       zapis o pozivu
    <root>/<call_id>/live.jsonl      transkript nastao uživo
    <root>/<call_id>/final.jsonl     konačan transkript (posle drugog prolaza)
    <root>/<call_id>/answers.jsonl   Claudeovi odgovori
    <root>/<call_id>/audio.webm      zvuk (Vexa ga čuva kao WebM/Opus)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
import unicodedata
from dataclasses import asdict, replace
from pathlib import Path

from sb.models import Answer, CallMeta, Segment
from sb.translit import to_latin

_CALL_ID = re.compile(r"^\d{8}-\d{4}-[a-z0-9]+(?:-[a-z0-9]+)*$")


def slugify(text: str) -> str:
    """'Petrović d.o.o.' -> 'petrovic-d-o-o'. Prazan rezultat postaje 'klijent'."""
    text = to_latin(text).lower().replace("đ", "dj")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "klijent"


class Store:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    # --- putanje -----------------------------------------------------------

    def _dir(self, call_id: str) -> Path:
        """Folder postojećeg poziva; KeyError za nepoznat ili nebezbedan id."""
        if not isinstance(call_id, str) or not _CALL_ID.match(call_id):
            raise KeyError(call_id)
        path = self.root / call_id
        if not (path / "meta.json").is_file():
            raise KeyError(call_id)
        return path

    def audio_path(self, call_id: str) -> Path:
        return self._dir(call_id) / "audio.webm"

    # --- zapis o pozivu ----------------------------------------------------

    def create_call(self, client: str, meet_id: str, language: str, now: float,
                    vexa_meeting_id: int | None = None) -> CallMeta:
        base = f"{time.strftime('%Y%m%d-%H%M', time.localtime(now))}-{slugify(client)}"
        call_id, n = base, 1
        while True:
            try:
                (self.root / call_id).mkdir(parents=True, exist_ok=False)
                break
            except FileExistsError:
                n += 1
                call_id = f"{base}-{n}"
        meta = CallMeta(
            id=call_id, client=client, meet_id=meet_id, language=language,
            started_at=now, ended_at=None, status="waiting", error=None,
            vexa_meeting_id=vexa_meeting_id,
        )
        self._write_meta(meta)
        return meta

    def _write_meta(self, meta: CallMeta) -> None:
        self._atomic_write(self.root / meta.id / "meta.json",
                           json.dumps(asdict(meta), ensure_ascii=False, indent=2) + "\n")

    def get_meta(self, call_id: str) -> CallMeta:
        return CallMeta(**json.loads((self._dir(call_id) / "meta.json").read_text(encoding="utf-8")))

    def update_meta(self, call_id: str, **changes) -> CallMeta:
        meta = replace(self.get_meta(call_id), **changes)
        self._write_meta(meta)
        return meta

    def list_calls(self) -> list[CallMeta]:
        """Svi pozivi, najnoviji prvi."""
        if not self.root.is_dir():
            return []
        calls = []
        for path in self.root.iterdir():
            try:
                calls.append(self.get_meta(path.name))
            except (KeyError, ValueError, TypeError):
                continue  # folder koji nije poziv ili oštećen meta.json
        return sorted(calls, key=lambda m: (m.started_at, m.id), reverse=True)

    def calls_for_client(self, client: str, exclude: str) -> list[CallMeta]:
        slug = slugify(client)
        return [m for m in self.list_calls() if m.id != exclude and slugify(m.client) == slug]

    def delete_call(self, call_id: str) -> None:
        shutil.rmtree(self._dir(call_id))

    # --- transkript --------------------------------------------------------

    def replace_live(self, call_id: str, segments: list[Segment]) -> None:
        self._write_jsonl(self._dir(call_id) / "live.jsonl", segments)

    def set_final(self, call_id: str, segments: list[Segment]) -> None:
        self._write_jsonl(self._dir(call_id) / "final.jsonl", segments)

    def segments(self, call_id: str, kind: str = "best") -> list[Segment]:
        folder = self._dir(call_id)
        if kind == "best":
            kind = "final" if (folder / "final.jsonl").is_file() else "live"
        if kind not in ("live", "final"):
            raise ValueError(f"nepoznata vrsta transkripta: {kind}")
        return [Segment(**row) for row in self._read_jsonl(folder / f"{kind}.jsonl")]

    # --- odgovori ----------------------------------------------------------

    def append_answer(self, call_id: str, answer: Answer) -> None:
        with (self._dir(call_id) / "answers.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(answer), ensure_ascii=False) + "\n")

    def answers(self, call_id: str) -> list[Answer]:
        return [Answer(**row) for row in self._read_jsonl(self._dir(call_id) / "answers.jsonl")]

    # --- zvuk --------------------------------------------------------------

    def delete_audio(self, call_id: str) -> bool:
        try:
            self.audio_path(call_id).unlink()
            return True
        except FileNotFoundError:
            return False

    # --- pomoćno -----------------------------------------------------------

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)

    def _write_jsonl(self, path: Path, rows: list) -> None:
        self._atomic_write(
            path, "".join(json.dumps(asdict(r), ensure_ascii=False) + "\n" for r in rows)
        )

    @staticmethod
    def _read_jsonl(path: Path) -> list[dict]:
        if not path.is_file():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line) if line.strip() else None
            except ValueError:
                continue  # red prekinut usred upisa (servis ugašen); ostali redovi važe
            if isinstance(row, dict):
                rows.append(row)
        return rows
