#!/usr/bin/env python
"""Transkribuje jedan snimak sa dva Whisper modela, da korisnik uporedi tekst.

    python scripts/compare_models.py data/proba.wav --language sr

Upisuje data/proba.large-v3.txt i data/proba.sagicc-sr.txt (segment po redu, sa
vremenom, latinicom) i ispisuje trajanje obrade i vršno zauzeće memorije kartice
za svaki model. Modeli se učitavaju jedan po jedan.
"""
from __future__ import annotations

import argparse
import gc
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _ensure_cuda_libs() -> None:
    """cuBLAS i cuDNN dolaze kao pip paketi (nvidia-*-cu12); dinamički linker ih
    nalazi samo preko LD_LIBRARY_PATH, koji mora biti postavljen pre pokretanja
    procesa (README faster-whisper). Ako nije, skripta se pokreće ponovo sa njim."""
    try:
        import nvidia
    except ImportError:
        return
    dirs = [str(d) for root in nvidia.__path__ for d in sorted(Path(root).glob("*/lib"))]
    current = os.environ.get("LD_LIBRARY_PATH", "")
    if dirs and not all(d in current.split(":") for d in dirs):
        env = dict(os.environ, LD_LIBRARY_PATH=":".join(dirs + ([current] if current else [])))
        os.execve(sys.executable, [sys.executable, *sys.argv], env)


_ensure_cuda_libs()

from sb.translit import to_latin  # noqa: E402

MODELS = {
    "large-v3": "large-v3",
    "sagicc-sr": "Sagicc/faster-whisper-large-v3-sr",
}


def _gpu_mib() -> tuple[int, int]:
    """(memorija ovog procesa, ukupno zauzeta memorija kartice) u MiB."""
    total = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
        capture_output=True, text=True,
    ).stdout.strip().splitlines()
    apps = subprocess.run(
        ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
        capture_output=True, text=True,
    ).stdout
    mine = 0
    for line in apps.splitlines():
        pid, _, used = line.partition(",")
        if pid.strip() == str(os.getpid()):
            mine = int(used.strip() or 0)
    return mine, int(total[0]) if total else 0


class PeakMeter:
    def __init__(self) -> None:
        self.mine = 0
        self.total = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.is_set():
            mine, total = _gpu_mib()
            self.mine, self.total = max(self.mine, mine), max(self.total, total)
            self._stop.wait(0.5)

    def __enter__(self) -> "PeakMeter":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join()


def _stamp(seconds: float) -> str:
    return f"{int(seconds // 60):02d}:{seconds % 60:04.1f}"


def run_model(label: str, name: str, wav: Path, language: str | None, compute: str) -> dict:
    from faster_whisper import WhisperModel

    out = wav.with_name(f"{wav.stem}.{label}.txt")
    started = time.monotonic()
    with PeakMeter() as meter:
        model = WhisperModel(name, device="cuda", compute_type=compute)
        loaded = time.monotonic()
        segments, info = model.transcribe(str(wav), language=language, beam_size=5, vad_filter=True)
        lines = [
            f"[{_stamp(s.start)}–{_stamp(s.end)}] {to_latin(s.text.strip())}" for s in segments
        ]
        done = time.monotonic()
        del model
        gc.collect()
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "label": label, "file": str(out), "segments": len(lines),
        "audio_s": info.duration, "load_s": loaded - started, "transcribe_s": done - loaded,
        "peak_process_mib": meter.mine, "peak_total_mib": meter.total,
        "language": info.language,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("wav", type=Path)
    ap.add_argument("--language", default="sr", help="sr, en ili auto")
    ap.add_argument("--compute", default="float16", help="float16, int8_float16 ili int8")
    ap.add_argument("--only", choices=sorted(MODELS), help="samo jedan model")
    args = ap.parse_args()
    language = None if args.language == "auto" else args.language

    _, before = _gpu_mib()
    print(f"Kartica pre početka: {before} MiB zauzeto. Preciznost: {args.compute}.")
    results = []
    for label, name in MODELS.items():
        if args.only and label != args.only:
            continue
        print(f"\n== {label} ({name}) ==", flush=True)
        r = run_model(label, name, args.wav, language, args.compute)
        results.append(r)
        print(
            f"{r['segments']} segmenata, snimak {r['audio_s']:.0f} s, "
            f"učitavanje {r['load_s']:.1f} s, obrada {r['transcribe_s']:.1f} s "
            f"({r['audio_s'] / r['transcribe_s']:.1f}x brže od stvarnog vremena), "
            f"vršno: proces {r['peak_process_mib']} MiB, kartica ukupno {r['peak_total_mib']} MiB "
            f"-> {r['file']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
