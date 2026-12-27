"""Folder sa znanjem (usluge, playbook-ovi) i brief o klijentu."""
from __future__ import annotations

from pathlib import Path

from sb.store import slugify


def load_knowledge(dir: Path) -> str:
    """Svi *.md iz korena foldera, po abecedi, svaki pod naslovom '## <ime fajla>'."""
    dir = Path(dir)
    if not dir.is_dir():
        return ""
    parts = [
        f"## {path.name}\n{path.read_text(encoding='utf-8').strip()}"
        for path in sorted(dir.glob("*.md")) if path.is_file()
    ]
    return "\n\n".join(parts)


def load_brief(dir: Path, client: str) -> str | None:
    """Sadržaj klijenti/<slug klijenta>.md, ili None ako fajla nema."""
    path = Path(dir) / "klijenti" / f"{slugify(client)}.md"
    if not path.is_file():
        return None
    return path.read_text(encoding="utf-8").strip() or None
