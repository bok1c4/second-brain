"""Brisanje starog zvuka. Transkripti i odgovori ostaju dok ih korisnik ne obriše."""
from __future__ import annotations

from sb.store import Store


def purge_old_audio(store: Store, now: float, days: int) -> list[str]:
    """Briše zvuk poziva čiji je `ended_at` stariji od `days` dana.
    Vraća id-jeve poziva kojima je zvuk obrisan."""
    cutoff = now - days * 86400
    purged = []
    for meta in store.list_calls():
        if meta.ended_at is not None and meta.ended_at < cutoff and store.delete_audio(meta.id):
            purged.append(meta.id)
    return purged
