import time

import pytest

from sb.knowledge import load_brief, load_knowledge
from sb.models import CallMeta, Segment
from sb.prompts import BUTTONS, SYSTEM_RULES, build_prompt, format_transcript, select_scope


def test_buttons_table():
    assert set(BUTTONS) == {"pitanja","paziti","skica","cinjenice","svoje","rezime","predlog","mejl"}
    assert [b.id for b in BUTTONS.values() if b.web] == ["cinjenice"]
    assert BUTTONS["rezime"].live is False and BUTTONS["rezime"].max_words == 500


def test_buttons_exact_text():
    rows = {b.id: (b.label, b.live, b.web, b.max_words, b.task) for b in BUTTONS.values()}
    assert rows == {
        "pitanja": ("Pitanja", True, False, 180, "Daj tačno 3 sledeća pitanja koja treba postaviti klijentu, najvažnije prvo, svako u jednoj rečenici."),
        "paziti": ("Na šta paziti", True, False, 180, "Navedi do 4 stvari na koje treba paziti: rizike, nejasnoće i protivrečnosti u onome što je klijent rekao."),
        "skica": ("Skica", True, False, 180, 'Daj grubu skicu rešenja u najviše 6 koraka pod naslovom "Skica (pretpostavka)". Ispod nabroj pretpostavke na kojima počiva.'),
        "cinjenice": ("Činjenice", True, True, 180, "Pronađi na internetu do 3 korisne, proverljive činjenice o temi o kojoj se trenutno govori. Uz svaku navedi izvor (URL)."),
        "svoje": ("Svoje pitanje", True, False, 180, "Odgovori na pitanje korisnika: {question}"),
        "rezime": ("Rezime", False, False, 500, "Napiši rezime poziva: ko je klijent, šta mu treba, brojke koje je pomenuo, šta je dogovoreno i koja su pitanja ostala otvorena."),
        "predlog": ("Predlog arhitekture", False, False, 500, "Napiši predlog arhitekture rešenja po koracima, sa pretpostavkama i spiskom stavki koje treba proveriti pre ponude."),
        "mejl": ("Follow-up mejl", False, False, 500, "Napiši nacrt follow-up mejla klijentu: zahvalnost, šta smo razumeli, sledeći koraci, pitanja na koja čekamo odgovor."),
    }


def test_system_rules_exact_text():
    assert SYSTEM_RULES == (
        "Ti si pomoćnik u prodajnom razgovoru. Odgovaraš na srpskom, latinicom.\n"
        '1. Počni odeljkom "Klijent je rekao:" sa najviše 3 doslovna citata iz transkripta, svaki sa vremenom u zagradi.\n'
        "2. Sve što ne potiče iz transkripta ili iz priloženog znanja označi rečju PROVERITI.\n"
        "3. Ne izmišljaj činjenice o konkretnim proizvodima, API-jima, cenama ili rokovima.\n"
        "4. Skicu rešenja uvek označi kao pretpostavku i nabroj pretpostavke.\n"
        "5. Drži se ograničenja dužine navedenog u zadatku.\n"
    )


def test_select_scope():
    old = Segment("1","Klijent","staro",1000,1010,True)
    new = Segment("2","Klijent","novo",1500,1510,True)
    draft = Segment("3","Klijent","nacrt",1590,1595,False)
    assert select_scope([old,new,draft], "5min", now=1600) == [new]
    assert select_scope([old,new,draft], "ceo", now=1600) == [old,new]


def test_select_scope_rejects_unknown_scope():
    with pytest.raises(ValueError):
        select_scope([], "10min", now=0)


def test_format_transcript_local_time():
    seg = Segment("1", "Klijent", "oko 400", 1766845800.0, 1766845805.0, True)
    stamp = time.strftime("%H:%M", time.localtime(1766845800.0))
    assert format_transcript([seg]) == f"[{stamp}] Klijent: oko 400"
    assert format_transcript([]) == ""


def test_build_prompt_parts():
    seg = Segment("1","Klijent","fakture kucamo ručno",1766845800.0,1766845805.0,True)
    p = build_prompt("pitanja", [seg], "## usluge.md\nIntegracije", "Firma Petrović, 20 zaposlenih", None, [])
    assert p.index("# Znanje") < p.index("# Brief o klijentu") < p.index("# Transkript") < p.index("# Zadatak")
    assert "] Klijent: fakture kucamo ručno" in p and "Najviše 180 reči." in p
    assert "# Raniji pozivi" not in p
    q = build_prompt("svoje", [seg], "", None, "Koji ERP koriste?", [])
    assert "Koji ERP koriste?" in q and "# Brief o klijentu" not in q


def test_build_prompt_task_is_last_and_complete():
    seg = Segment("1","Klijent","fakture kucamo ručno",1766845800.0,1766845805.0,True)
    p = build_prompt("pitanja", [seg], "## usluge.md\nIntegracije", None, None, [])
    assert p.rstrip().endswith(
        "# Zadatak\nDaj tačno 3 sledeća pitanja koja treba postaviti klijentu, najvažnije prvo, "
        "svako u jednoj rečenici. Najviše 180 reči.")
    assert "## usluge.md\nIntegracije" in p


def test_build_prompt_earlier_calls_with_dates():
    seg = Segment("1","Klijent","fakture kucamo ručno",1766845800.0,1766845805.0,True)
    old_seg = Segment("9","Klijent","koristimo Pantheon",1766240000.0,1766240005.0,True)
    old = CallMeta("20261220-1413-petrovic", "Petrović", "abc-defg-hij", "sr", 1766240000.0, 1766243000.0, "done", None)
    p = build_prompt("rezime", [seg], "", None, None, [(old, [old_seg])])
    date = time.strftime("%d.%m.%Y.", time.localtime(1766240000.0))
    assert p.index("# Raniji pozivi") < p.index(date) < p.index("koristimo Pantheon") < p.index("# Transkript")
    assert "Najviše 500 reči." in p


def test_build_prompt_own_question_required_and_unknown_button():
    with pytest.raises(ValueError):
        build_prompt("svoje", [], "", None, "   ", [])
    with pytest.raises(KeyError):
        build_prompt("nema", [], "", None, None, [])


def test_knowledge(tmp_path):
    (tmp_path/"usluge.md").write_text("A"); (tmp_path/"klijenti").mkdir()
    (tmp_path/"klijenti"/"petrovic-d-o-o.md").write_text("B")
    assert load_knowledge(tmp_path) == "## usluge.md\nA"
    assert load_brief(tmp_path, "Petrović d.o.o.") == "B" and load_brief(tmp_path, "Niko") is None
    assert load_knowledge(tmp_path/"nema") == ""


def test_knowledge_sorted_root_only(tmp_path):
    (tmp_path/"playbook-erp.md").write_text("ERP pitanja\n", encoding="utf-8")
    (tmp_path/"usluge.md").write_text("Šta nudimo", encoding="utf-8")
    (tmp_path/"beleske.txt").write_text("ne ulazi")
    (tmp_path/"klijenti").mkdir(); (tmp_path/"klijenti"/"x.md").write_text("ne ulazi")
    assert load_knowledge(tmp_path) == "## playbook-erp.md\nERP pitanja\n\n## usluge.md\nŠta nudimo"
