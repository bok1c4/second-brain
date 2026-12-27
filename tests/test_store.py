import pytest

from sb.models import Answer, Segment
from sb.store import Store, slugify


def test_slugify():
    assert slugify("Petrović d.o.o.") == "petrovic-d-o-o"


def test_slugify_cyrillic_and_empty():
    assert slugify("Ђорђе Јовановић") == "djordje-jovanovic"
    assert slugify("  ...  ") == "klijent"


def test_roundtrip(tmp_path):
    st = Store(tmp_path)
    m = st.create_call("Petrović d.o.o.", "abc-defg-hij", "sr", now=1766845920.0)
    assert m.id.endswith("-petrovic-d-o-o") and m.status == "waiting"
    a = Segment("1", "Klijent", "fakture kucamo ručno", 10.0, 12.0, True)
    b = Segment("2", "Ja", "koliko", 13.0, 14.0, False)
    st.replace_live(m.id, [a, b]); st.replace_live(m.id, [a])
    assert st.segments(m.id, "live") == [a]
    assert st.segments(m.id, "best") == [a]
    f = Segment("f1", "Klijent", "Fakture kucamo ručno.", 10.0, 12.0, True)
    st.set_final(m.id, [f])
    assert st.segments(m.id, "best") == [f] and st.segments(m.id, "live") == [a]


def test_answers_clients_delete(tmp_path):
    st = Store(tmp_path)
    one = st.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    two = st.create_call("petrovic", "abc-defg-hik", "sr", now=1766932320.0)
    st.create_call("Jovanović", "abc-defg-hil", "sr", now=1766932380.0)
    st.append_answer(one.id, Answer("pitanja", "5min", None, "1. ...", 1766846000.0))
    assert st.answers(one.id)[0].button == "pitanja"
    assert [c.id for c in st.calls_for_client("Petrović", exclude=two.id)] == [one.id]
    assert st.list_calls()[0].client == "Jovanović"
    st.audio_path(one.id).write_bytes(b"x")
    assert st.delete_audio(one.id) is True and st.delete_audio(one.id) is False
    st.delete_call(one.id)
    assert one.id not in [c.id for c in st.list_calls()]


def test_meta_survives_reopen_and_update(tmp_path):
    m = Store(tmp_path).create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    st = Store(tmp_path)
    assert st.get_meta(m.id) == m
    changed = st.update_meta(m.id, status="live", ended_at=5.0)
    assert changed.status == "live" and st.get_meta(m.id).ended_at == 5.0


def test_two_calls_same_client_same_minute_get_distinct_ids(tmp_path):
    st = Store(tmp_path)
    one = st.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    two = st.create_call("Petrović", "abc-defg-hik", "sr", now=1766845930.0)
    assert one.id != two.id and len(st.list_calls()) == 2


@pytest.mark.parametrize("bad", ["../../etc", "nema-takvog", "", "20261227-1432-x/../.."])
def test_unknown_or_unsafe_call_id_is_rejected(tmp_path, bad):
    st = Store(tmp_path / "calls-root")
    with pytest.raises(KeyError):
        st.get_meta(bad)
    with pytest.raises(KeyError):
        st.delete_call(bad)
    assert tmp_path.exists()
