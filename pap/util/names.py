"""Search keys for people's names (English / Manglish), so typing styles meet in the middle.

Readers type the same name many ways: "V. D. Satheesan", "v d satheesan", "vd satheesan",
"vdsatheesan", "V D Sadishan". The key folds all of them to the same letters:

* a run of single letters (initials) is joined: "v d" -> "vd";
* common South Indian spelling variants are folded (th/t, sh/s, ee/i, double letters,
  voiced/unvoiced pairs d/t, g/k, b/p, w/v);
* the key also carries the fully joined form ("vdsatisan"), for names typed without spaces.

The key is derived, never typed (rule 5), and is the same function for the stored name and
for the reader's text. It is not for display.
"""

from __future__ import annotations

import re
import unicodedata

_HONORIFIC = re.compile(r"^(?:shri|smt|sri|kum|dr|adv)\b\s*", re.IGNORECASE)
# Order matters: digraphs first.
_DIGRAPHS = (
    ("sh", "s"),
    ("th", "t"),
    ("dh", "d"),
    ("kh", "k"),
    ("gh", "g"),
    ("bh", "b"),
    ("ph", "p"),
    ("ee", "i"),
    ("oo", "u"),
    ("aa", "a"),
    ("ou", "u"),
)
_LETTERS = str.maketrans({"w": "v", "z": "s", "d": "t", "g": "k", "b": "p"})


def _ascii_words(value: str) -> list[str]:
    folded = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    folded = _HONORIFIC.sub("", folded.strip())
    return re.sub(r"[^a-z0-9]+", " ", folded).split()


def _fold_word(word: str) -> str:
    for old, new in _DIGRAPHS:
        word = word.replace(old, new)
    word = word.translate(_LETTERS)
    return re.sub(r"(.)\1+", r"\1", word)


def name_words(value: str) -> list[str]:
    """Folded words of a name, with runs of single letters (initials) joined."""
    words: list[str] = []
    initials = ""
    for raw in _ascii_words(value):
        if len(raw) == 1 and raw.isalpha():
            initials += raw
            continue
        if initials:
            words.append(_fold_word(initials))
            initials = ""
        words.append(_fold_word(raw))
    if initials:
        words.append(_fold_word(initials))
    return words


def search_key(value: str | None) -> str | None:
    """'vd satisan vdsatisan' for 'V. D. Satheesan' (spaced words, then the joined form)."""
    words = name_words(value or "")
    if not words:
        return None
    spaced = " ".join(words)
    joined = "".join(words)
    return spaced if spaced == joined else f"{spaced} {joined}"


def query_keys(value: str) -> list[str]:
    """What to look for: the spaced form and the joined form of the reader's text."""
    words = name_words(value)
    if not words:
        return []
    spaced = " ".join(words)
    joined = "".join(words)
    return [spaced] if spaced == joined else [spaced, joined]
