from sb.translit import to_latin


def test_cyrillic_to_latin():
    assert to_latin("Њујорк, Љубљана и Џез") == "Njujork, Ljubljana i Džez"
    assert to_latin("ERP систем, 400 фактура") == "ERP sistem, 400 faktura"
    assert to_latin("već latinica: čćžšđ") == "već latinica: čćžšđ"
    assert to_latin("") == ""
