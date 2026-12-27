"""Dugmad, pravila za Claude i sastavljanje upita."""
from __future__ import annotations

import time
from dataclasses import dataclass

from sb.models import CallMeta, Segment


@dataclass(frozen=True)
class Button:
    id: str
    label: str
    task: str
    live: bool  # dostupno tokom poziva; False = samo posle poziva
    web: bool  # sme da pretražuje internet
    max_words: int


BUTTONS: dict[str, Button] = {
    b.id: b
    for b in (
        Button("pitanja", "Pitanja",
               "Daj tačno 3 sledeća pitanja koja treba postaviti klijentu, najvažnije prvo, svako u jednoj rečenici.",
               True, False, 180),
        Button("paziti", "Na šta paziti",
               "Navedi do 4 stvari na koje treba paziti: rizike, nejasnoće i protivrečnosti u onome što je klijent rekao.",
               True, False, 180),
        Button("skica", "Skica",
               'Daj grubu skicu rešenja u najviše 6 koraka pod naslovom "Skica (pretpostavka)". Ispod nabroj pretpostavke na kojima počiva.',
               True, False, 180),
        Button("cinjenice", "Činjenice",
               "Pronađi na internetu do 3 korisne, proverljive činjenice o temi o kojoj se trenutno govori. Uz svaku navedi izvor (URL).",
               True, True, 180),
        Button("svoje", "Svoje pitanje",
               "Odgovori na pitanje korisnika: {question}",
               True, False, 180),
        Button("rezime", "Rezime",
               "Napiši rezime poziva: ko je klijent, šta mu treba, brojke koje je pomenuo, šta je dogovoreno i koja su pitanja ostala otvorena.",
               False, False, 500),
        Button("predlog", "Predlog arhitekture",
               "Napiši predlog arhitekture rešenja po koracima, sa pretpostavkama i spiskom stavki koje treba proveriti pre ponude.",
               False, False, 500),
        Button("mejl", "Follow-up mejl",
               "Napiši nacrt follow-up mejla klijentu: zahvalnost, šta smo razumeli, sledeći koraci, pitanja na koja čekamo odgovor.",
               False, False, 500),
    )
}

SYSTEM_RULES = """Ti si pomoćnik u prodajnom razgovoru. Odgovaraš na srpskom, latinicom.
1. Počni odeljkom "Klijent je rekao:" sa najviše 3 doslovna citata iz transkripta, svaki sa vremenom u zagradi.
2. Sve što ne potiče iz transkripta ili iz priloženog znanja označi rečju PROVERITI.
3. Ne izmišljaj činjenice o konkretnim proizvodima, API-jima, cenama ili rokovima.
4. Skicu rešenja uvek označi kao pretpostavku i nabroj pretpostavke.
5. Drži se ograničenja dužine navedenog u zadatku.
"""


def select_scope(segments: list[Segment], scope: str, now: float) -> list[Segment]:
    """Samo završeni segmenti; '5min' = završeni u poslednjih 300 s, 'ceo' = svi."""
    done = [s for s in segments if s.completed]
    if scope == "ceo":
        return done
    if scope == "5min":
        return [s for s in done if s.end >= now - 300]
    raise ValueError(f"nepoznat opseg: {scope}")


def format_transcript(segments: list[Segment]) -> str:
    """Red po segmentu: '[HH:MM] Govornik: tekst', lokalno vreme."""
    return "\n".join(
        f"[{time.strftime('%H:%M', time.localtime(s.start))}] {s.speaker}: {s.text}" for s in segments
    )


def build_prompt(button_id: str, segments: list[Segment], knowledge: str, brief: str | None,
                 question: str | None,
                 earlier: list[tuple[CallMeta, list[Segment]]]) -> str:
    button = BUTTONS[button_id]
    task = button.task
    if "{question}" in task:
        if not (question or "").strip():
            raise ValueError("Upišite pitanje")
        task = task.replace("{question}", question.strip())

    parts = ["# Znanje\n" + (knowledge.strip() or "(Folder sa znanjem je prazan.)")]
    if brief and brief.strip():
        parts.append("# Brief o klijentu\n" + brief.strip())
    if earlier:
        calls = [
            f"## Poziv {time.strftime('%d.%m.%Y.', time.localtime(meta.started_at))}\n"
            + (format_transcript(segs) or "(bez transkripta)")
            for meta, segs in earlier
        ]
        parts.append("# Raniji pozivi\n" + "\n\n".join(calls))
    parts.append("# Transkript\n" + format_transcript(segments))
    parts.append(f"# Zadatak\n{task} Najviše {button.max_words} reči.")
    return "\n\n".join(parts) + "\n"
