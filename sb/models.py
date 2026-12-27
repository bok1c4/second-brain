"""Osnovni tipovi: segment transkripta, zapis o pozivu, Claudeov odgovor."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Segment:
    id: str
    speaker: str
    text: str
    start: float  # epoch sekunde
    end: float  # epoch sekunde
    completed: bool


@dataclass
class CallMeta:
    id: str
    client: str
    meet_id: str
    language: str  # "sr" | "en" | "auto"
    started_at: float
    ended_at: float | None
    status: str  # "waiting" | "live" | "finalizing" | "done" | "error"
    error: str | None
    vexa_meeting_id: int | None = None  # Vexin id sastanka; isti Meet link može imati više njih


@dataclass(frozen=True)
class Answer:
    button: str
    scope: str  # "5min" | "ceo"
    question: str | None
    text: str
    asked_at: float
