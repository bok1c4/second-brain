import re
from pathlib import Path

from sb.prompts import BUTTONS

STATIC = Path(__file__).parent.parent / "sb" / "static"


def test_index_served_with_labels(client):
    html = client.get("/").text
    for label in ["Pošalji beležnika", "Transkript uživo", "Second brain", "poslednjih 5 min",
                  "ceo poziv", "Kopiraj za Claude", "Raniji pozivi"]:
        assert label in html
    assert client.get("/static/app.js").status_code == 200


def test_no_inner_html_for_content():
    assert "innerHTML" not in Path("sb/static/app.js").read_text()


def test_no_other_html_injection_in_script():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    for needle in ("outerHTML", "insertAdjacentHTML", "document.write", "eval(", "confirm(", "alert("):
        assert needle not in js


def test_exact_panel_texts():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    for text in ["Link poziva", "Klijent", "Jezik", "Srpski", "Engleski", "Automatski", "Završi",
                 "Recite klijentu da se razgovor transkribuje.", "Svoje pitanje",
                 "Uključi ranije pozive sa ovim klijentom",
                 "Poziv traje 50 minuta. Na besplatnom Google nalogu prekida se u 60.",
                 "Claude nije prijavljen pretplatom. Dugmad neće raditi; koristite \"Kopiraj za Claude\"."]:
        assert text in html.replace("&quot;", '"'), text
    for text in ["Kopirano", "Obriši", "Obrisati ceo poziv? Ovo se ne može vratiti."]:
        assert text in js, text
    assert 'value="sr" selected' in html  # Srpski je podrazumevan
    assert re.search(r'name="scope"\s+value="5min"\s+checked', html)


def test_every_button_is_in_the_page_with_its_label():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for button in BUTTONS.values():
        if button.id == "svoje":
            continue
        assert re.search(rf'data-button="{button.id}"[^>]*>\s*{re.escape(button.label)}\s*<', html), button.id


def test_page_loads_nothing_from_other_hosts(client):
    # Transkripti su privatni: stranica ne sme da povlači fontove ni skripte sa strane.
    for name in ("index.html", "app.js", "rich.js", "style.css"):
        text = (STATIC / name).read_text(encoding="utf-8")
        assert not re.search(r"(https?:)?//[a-z0-9.-]+\.[a-z]{2,}", text.replace("meet.google.com", "")), name
    assert client.get("/static/style.css").status_code == 200


def test_transcript_stream_reconnects_after_a_refused_reconnect():
    # Posle odgovora koji nije 200 (npr. 502 od tailscale serve dok se servis diže) EventSource
    # se sam više ne javlja; panel mora da ga otvori ponovo.
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'stream.addEventListener("error"' in js and "EventSource.CLOSED" in js
