"""Konačan transkript posle poziva: ceo snimak se još jednom transkribuje (faster-whisper)."""
from __future__ import annotations

import asyncio
import ctypes
import gc
from dataclasses import replace
from pathlib import Path
from typing import Awaitable, Callable

from sb.config import Settings
from sb.models import Segment
from sb.store import Store
from sb.translit import to_latin


def assign_speakers(final: list[Segment], live: list[Segment]) -> list[Segment]:
    """Svakom konačnom segmentu daje govornika živog segmenta sa najvećim vremenskim
    preklapanjem; 'Nepoznat' ako preklapanja nema."""
    out = []
    for seg in final:
        best, best_overlap = "Nepoznat", 0.0
        for other in live:
            overlap = min(seg.end, other.end) - max(seg.start, other.start)
            if overlap > best_overlap:
                best, best_overlap = other.speaker, overlap
        out.append(replace(seg, speaker=best))
    return out


def cuda_lib_files(roots: list[Path]) -> list[Path]:
    """Deljene biblioteke iz pip paketa nvidia-*-cu12 (<root>/<paket>/lib/*.so*),
    cuBLAS pre cuDNN-a, jer cuDNN zavisi od njega."""
    files: list[Path] = []
    for root in roots:
        for package in sorted(Path(root).glob("*/lib"), key=lambda p: (p.parent.name != "cublas", p.parent.name)):
            libs = [p for p in package.iterdir() if ".so" in p.name]
            # libcublasLt pre libcublas, libcudnn pre svojih delova
            files += sorted(libs, key=lambda p: (not p.name.startswith("libcublasLt"), p.name))
    return files


_cuda_loaded = False


def _preload_cuda_libs() -> None:
    """ctranslate2 traži libcublas/libcudnn po imenu. Kad dolaze kao pip paketi,
    linker ih nalazi samo preko LD_LIBRARY_PATH; učitavanje unapred radi isto i
    bez te promenljive (npr. u systemd servisu)."""
    global _cuda_loaded
    if _cuda_loaded:
        return
    try:
        import nvidia
    except ImportError:
        _cuda_loaded = True
        return
    for path in cuda_lib_files([Path(p) for p in nvidia.__path__]):
        try:
            ctypes.CDLL(str(path), mode=ctypes.RTLD_GLOBAL)
        except OSError:
            continue  # biblioteka koja ovde ne treba (npr. za drugu verziju CUDA-e)
    _cuda_loaded = True


def transcribe_file(wav: Path, model: str, compute: str, language: str | None,
                    base_epoch: float) -> list[Segment]:
    """Transkribuje ceo snimak. `start`/`end` su `base_epoch` + pomak u snimku.
    Model se učitava ovde i oslobađa po završetku, da kartica ostane slobodna."""
    _preload_cuda_libs()
    from faster_whisper import WhisperModel

    whisper = WhisperModel(model, device="cuda", compute_type=compute)
    try:
        parts, _info = whisper.transcribe(str(wav), language=language, beam_size=5, vad_filter=True)
        return [
            Segment(id=f"f{n}", speaker="", text=part.text.strip(),
                    start=base_epoch + part.start, end=base_epoch + part.end, completed=True)
            for n, part in enumerate(parts, start=1)
        ]
    finally:
        del whisper
        gc.collect()


async def finalize_call(call_id: str, store: Store, vexa, settings: Settings,
                        transcribe: Callable[..., list[Segment]] = transcribe_file,
                        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                        audio_attempts: int = 6, audio_wait_s: float = 5.0) -> None:
    """Pravi konačan transkript i završava poziv (status `done`).

    Skine zvuk; ako zvuka nema, konačan transkript su završeni živi segmenti.
    Greška u bilo kom koraku: isto to, a `error` nosi poruku."""
    try:
        meta = store.update_meta(call_id, status="finalizing")
        live = [s for s in store.segments(call_id, "live") if s.completed]
        error = meta.error
        base_epoch = None
        try:
            audio = store.audio_path(call_id)
            for attempt in range(audio_attempts):
                base_epoch = await vexa.download_audio(meta.meet_id, audio, meeting_id=meta.vexa_meeting_id)
                if base_epoch is not None or attempt == audio_attempts - 1:
                    break
                await sleep(audio_wait_s)  # Vexa završava snimak tek pošto bot izađe
            if base_epoch is None:
                final = live
            else:
                language = None if meta.language == "auto" else meta.language
                raw = await asyncio.to_thread(
                    transcribe, audio, settings.final_model, settings.final_compute, language, base_epoch)
                final = assign_speakers([replace(s, text=to_latin(s.text)) for s in raw], live)
                if not final and live:  # prazan drugi prolaz ne sme da sakrije ono što je uhvaćeno uživo
                    final = live
                    error = error or ("Konačan transkript je ispao prazan. "
                                      "Sačuvan je transkript nastao uživo.")
        except Exception as exc:  # kvar drugog prolaza ne sme da ostavi poziv bez transkripta
            final = live
            error = (f"Konačan transkript nije napravljen ({exc}). "
                     "Sačuvan je transkript nastao uživo.")
        store.set_final(call_id, final)
        store.update_meta(call_id, status="done", error=error)
        if base_epoch is not None:
            # Zvuk je kod nas (briše se posle 30 dana); Vexina kopija više ne treba.
            try:
                await vexa.delete_audio(meta.meet_id, meeting_id=meta.vexa_meeting_id)
            except Exception:
                pass
    except KeyError:
        return  # poziv je u međuvremenu obrisan
