import pytest

from sb.config import Settings
from sb.models import Segment
from sb.secondpass import assign_speakers, cuda_lib_files, finalize_call
from sb.store import Store
from sb.vexa import VexaError
from tests.fakes import FakeVexa

S = Settings(final_model="large-v3", final_compute="int8_float16")
completed_seg = Segment("1", "Klijent", "fakture kucamo ručno", 100.0, 110.0, True)
draft_seg = Segment("2", "Klijent", "koli", 111.0, 112.0, False)


async def no_sleep(seconds):
    pass


def boom(*args):
    raise RuntimeError("CUDA failed with error out of memory")


@pytest.fixture
def env(tmp_path):
    store = Store(tmp_path)
    call = store.create_call("Petrović", "abc-defg-hij", "sr", now=1766845920.0)
    store.update_meta(call.id, status="live")
    store.replace_live(call.id, [completed_seg, draft_seg])
    return store, call


def test_assign_speakers_by_overlap():
    live = [Segment("1","Klijent","a",100,110,True), Segment("2","Ja","b",110,120,True)]
    final = [Segment("f1","","A",101,109,True), Segment("f2","","B",108,119,True), Segment("f3","","C",300,305,True)]
    assert [s.speaker for s in assign_speakers(final, live)] == ["Klijent", "Ja", "Nepoznat"]


def test_assign_speakers_keeps_text_and_times():
    live = [Segment("1","Klijent","a",100,110,True)]
    final = [Segment("f1","","Tekst",101,109,True)]
    assert assign_speakers(final, live) == [Segment("f1","Klijent","Tekst",101,109,True)]
    assert assign_speakers(final, []) == [Segment("f1","Nepoznat","Tekst",101,109,True)]


async def test_finalize_without_audio_uses_live(env):
    store, call = env
    fake = FakeVexa(audio_started=None)
    await finalize_call(call.id, store, fake, S, transcribe=boom, sleep=no_sleep)
    assert store.segments(call.id, "final") == [completed_seg]
    assert store.get_meta(call.id).status == "done"
    assert store.get_meta(call.id).error is None


async def test_finalize_waits_for_the_recording_to_be_ready(env):
    # Vexa završava snimak nekoliko sekundi pošto bot izađe.
    store, call = env
    fake = FakeVexa(audio_started=None)
    waits = []
    async def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            fake.audio_started = 100.0
    def transcribe(wav, model, compute, language, base_epoch):
        return [Segment("f1", "", "Fakture kucamo ručno.", 101, 109, True)]
    await finalize_call(call.id, store, fake, S, transcribe=transcribe, sleep=sleep)
    assert len(fake.downloads) == 3 and len(waits) == 2
    assert store.segments(call.id, "final") == [Segment("f1", "Klijent", "Fakture kucamo ručno.", 101, 109, True)]


async def test_finalize_with_audio(env):
    store, call = env
    fake = FakeVexa(audio_started=100.0)
    seen = {}
    def fake_transcribe(wav, model, compute, language, base_epoch):
        seen.update(wav=wav, model=model, compute=compute, language=language, base_epoch=base_epoch)
        return [Segment("f1","","Ћао",101,109,True)]
    await finalize_call(call.id, store, fake, S, transcribe=fake_transcribe, sleep=no_sleep)
    assert store.segments(call.id, "final") == [Segment("f1","Klijent","Ćao",101,109,True)]
    assert seen == {"wav": store.audio_path(call.id), "model": "large-v3", "compute": "int8_float16",
                    "language": "sr", "base_epoch": 100.0}
    meta = store.get_meta(call.id)
    assert meta.status == "done" and meta.error is None


async def test_finalize_auto_language_passes_none(env):
    store, call = env
    store.update_meta(call.id, language="auto")
    seen = {}
    def fake_transcribe(wav, model, compute, language, base_epoch):
        seen["language"] = language
        return []
    await finalize_call(call.id, store, FakeVexa(audio_started=100.0), S, transcribe=fake_transcribe, sleep=no_sleep)
    assert seen == {"language": None}


async def test_finalize_survives_transcribe_error(env):
    store, call = env
    fake = FakeVexa(audio_started=100.0)
    await finalize_call(call.id, store, fake, S, transcribe=boom, sleep=no_sleep)
    m = store.get_meta(call.id)
    assert m.status == "done" and m.error and store.segments(call.id, "final") == [completed_seg]
    assert "out of memory" in m.error


async def test_finalize_survives_vexa_error(env):
    store, call = env
    class Down(FakeVexa):
        async def download_audio(self, meet_id, dest, meeting_id=None):
            raise VexaError("Vexa nije dostupna (ConnectError)")
    await finalize_call(call.id, store, Down(), S, transcribe=boom, sleep=no_sleep)
    m = store.get_meta(call.id)
    assert m.status == "done" and "Vexa nije dostupna" in m.error
    assert store.segments(call.id, "final") == [completed_seg]


async def test_finalize_keeps_an_earlier_error_note(env):
    store, call = env
    store.update_meta(call.id, error="Beležnik je izašao iz poziva")
    await finalize_call(call.id, store, FakeVexa(audio_started=None), S, transcribe=boom, sleep=no_sleep)
    assert store.get_meta(call.id).error == "Beležnik je izašao iz poziva"


async def test_finalize_of_deleted_call_is_quiet(env):
    store, call = env
    store.delete_call(call.id)
    await finalize_call(call.id, store, FakeVexa(), S, transcribe=boom, sleep=no_sleep)


def test_cuda_lib_files_finds_pip_libraries_cublas_first(tmp_path):
    for name in ("cudnn/lib/libcudnn.so.9", "cudnn/lib/libcudnn_ops.so.9", "cublas/lib/libcublas.so.12",
                 "cublas/lib/libcublasLt.so.12", "cublas/lib/readme.txt", "cudnn/include/cudnn.h"):
        path = tmp_path / "nvidia" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
    names = [p.name for p in cuda_lib_files([tmp_path / "nvidia"])]
    assert names == ["libcublasLt.so.12", "libcublas.so.12", "libcudnn.so.9", "libcudnn_ops.so.9"]
    assert cuda_lib_files([tmp_path / "nema"]) == []


async def test_vexa_copy_of_the_audio_is_deleted_once_we_have_ours(env):
    # Zvuk se čuva na jednom mestu (naš fajl, briše se posle 30 dana), ne i u Vexi zauvek.
    store, call = env
    fake = FakeVexa(audio_started=100.0)
    await finalize_call(call.id, store, fake, S, transcribe=lambda *a: [Segment("f1", "", "A", 101, 109, True)], sleep=no_sleep)
    assert fake.deleted == ["abc-defg-hij"] and store.audio_path(call.id).exists()


async def test_vexa_copy_is_also_deleted_when_the_second_pass_fails(env):
    store, call = env
    fake = FakeVexa(audio_started=100.0)
    await finalize_call(call.id, store, fake, S, transcribe=boom, sleep=no_sleep)
    assert fake.deleted == ["abc-defg-hij"] and store.audio_path(call.id).exists()


async def test_nothing_is_deleted_in_vexa_when_no_audio_was_downloaded(env):
    store, call = env
    fake = FakeVexa(audio_started=None)
    await finalize_call(call.id, store, fake, S, transcribe=boom, sleep=no_sleep)
    assert fake.deleted == []


async def test_failed_delete_in_vexa_does_not_spoil_the_final_transcript(env):
    store, call = env
    class NoDelete(FakeVexa):
        async def delete_audio(self, meet_id):
            raise VexaError("Vexa je vratila 409")
    await finalize_call(call.id, store, NoDelete(audio_started=100.0), S,
                        transcribe=lambda *a: [Segment("f1", "", "A", 101, 109, True)], sleep=no_sleep)
    meta = store.get_meta(call.id)
    assert meta.status == "done" and meta.error is None
    assert [s.text for s in store.segments(call.id, "final")] == ["A"]
