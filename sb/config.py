"""Podešavanja aplikacije, pročitana iz okruženja (SB_ promenljive)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True)
class Settings:
    data_dir: Path = Path("data")
    knowledge_dir: Path = Path("znanje")
    vexa_url: str = "http://127.0.0.1:18056"
    vexa_key: str = ""
    whisper_url: str = "http://127.0.0.1:8083/health"  # provera Whisper jedinice
    bot_name: str = "Beležnik"
    my_names: tuple[str, ...] = ()
    claude_bin: str = "claude"
    claude_model: str = "sonnet"
    final_model: str = "large-v3"
    final_compute: str = "int8_float16"
    poll_seconds: float = 2.0
    audio_days: int = 30
    port: int = 8700


def load_settings(env: Mapping[str, str]) -> Settings:
    """Vraća Settings; promenljiva koje nema ili je prazna ostaje na podrazumevanoj vrednosti."""
    d = Settings()

    def get(name: str) -> str | None:
        value = env.get(name, "").strip()
        return value or None

    names = get("SB_MY_NAMES")
    return Settings(
        data_dir=Path(get("SB_DATA_DIR") or d.data_dir),
        knowledge_dir=Path(get("SB_KNOWLEDGE_DIR") or d.knowledge_dir),
        vexa_url=(get("SB_VEXA_URL") or d.vexa_url).rstrip("/"),
        vexa_key=get("SB_VEXA_KEY") or d.vexa_key,
        whisper_url=get("SB_WHISPER_URL") or d.whisper_url,
        bot_name=get("SB_BOT_NAME") or d.bot_name,
        my_names=tuple(n.strip() for n in names.split(",") if n.strip()) if names else d.my_names,
        claude_bin=get("SB_CLAUDE_BIN") or d.claude_bin,
        claude_model=get("SB_CLAUDE_MODEL") or d.claude_model,
        final_model=get("SB_FINAL_MODEL") or d.final_model,
        final_compute=get("SB_FINAL_COMPUTE") or d.final_compute,
        poll_seconds=float(get("SB_POLL_SECONDS") or d.poll_seconds),
        audio_days=int(get("SB_AUDIO_DAYS") or d.audio_days),
        port=int(get("SB_PORT") or d.port),
    )
