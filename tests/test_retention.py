from sb.models import Segment
from sb.retention import purge_old_audio
from sb.store import Store


def test_purge(tmp_path):
    st = Store(tmp_path); day = 86400
    old = st.create_call("A", "abc-defg-hij", "sr", now=0); st.update_meta(old.id, ended_at=100.0)
    new = st.create_call("B", "abc-defg-hik", "sr", now=29 * day); st.update_meta(new.id, ended_at=29.5 * day)
    live = st.create_call("C", "abc-defg-hil", "sr", now=31 * day)
    for c in (old, new, live): st.audio_path(c.id).write_bytes(b"x")
    st.replace_live(old.id, [Segment("1","K","t",1,2,True)])
    assert purge_old_audio(st, now=31 * day, days=30) == [old.id]
    assert not st.audio_path(old.id).exists() and st.audio_path(new.id).exists() and st.audio_path(live.id).exists()
    assert st.segments(old.id, "live") != []


def test_purge_skips_calls_without_audio_and_is_repeatable(tmp_path):
    st = Store(tmp_path); day = 86400
    old = st.create_call("A", "abc-defg-hij", "sr", now=0); st.update_meta(old.id, ended_at=100.0)
    assert purge_old_audio(st, now=31 * day, days=30) == []
    st.audio_path(old.id).write_bytes(b"x")
    assert purge_old_audio(st, now=31 * day, days=30) == [old.id]
    assert purge_old_audio(st, now=31 * day, days=30) == []
    assert st.get_meta(old.id).id == old.id
