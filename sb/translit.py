"""Preslovljavanje srpske ćirilice u latinicu."""

_PAIRS = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ђ": "đ", "е": "e",
    "ж": "ž", "з": "z", "и": "i", "ј": "j", "к": "k", "л": "l", "љ": "lj",
    "м": "m", "н": "n", "њ": "nj", "о": "o", "п": "p", "р": "r", "с": "s",
    "т": "t", "ћ": "ć", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "č",
    "џ": "dž", "ш": "š",
}

# Veliko slovo daje samo prvo veliko slovo digrafa: Љ -> Lj, Њ -> Nj, Џ -> Dž.
_TABLE = str.maketrans(
    {**_PAIRS, **{k.upper(): v.capitalize() for k, v in _PAIRS.items()}}
)


def to_latin(text: str) -> str:
    """Vraća tekst latinicom; znaci koji nisu srpska ćirilica prolaze nepromenjeni."""
    return text.translate(_TABLE)
