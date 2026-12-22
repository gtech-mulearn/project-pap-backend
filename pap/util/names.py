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


# Malayalam chillu letters have two spellings: one modern letter (what phones type), or the
# older consonant + virama + joiner. Search compares the modern form.
_JOINER, _NON_JOINER = "\u200d", "\u200c"
MALAYALAM_FOLDS = (
    *(
        (f"{base}\u0d4d{_JOINER}", chillu)
        for base, chillu in (
            ("\u0d23", "\u0d7a"),  # nn
            ("\u0d28", "\u0d7b"),  # n
            ("\u0d30", "\u0d7c"),  # rr
            ("\u0d32", "\u0d7d"),  # l
            ("\u0d33", "\u0d7e"),  # ll
            ("\u0d15", "\u0d7f"),  # k
        )
    ),
    (_JOINER, ""),
    (_NON_JOINER, ""),
    ("\u0d7b\u0d31", "\u0d28\u0d4d\u0d31"),  # chillu n + rra is the "nta" sound of n + rra
)


def fold_malayalam(value: str) -> str:
    """The text with every Malayalam letter in one spelling, for comparing (never for display)."""
    value = unicodedata.normalize("NFC", value)
    for old, new in MALAYALAM_FOLDS:
        value = value.replace(old, new)
    return value


_NAME_GAPS = re.compile(r"[\s.,()'\"-]+")


def local_name_key(value: str | None) -> str:
    """A Malayalam name for comparing: one spelling per letter, no spaces, dots or brackets."""
    return _NAME_GAPS.sub("", fold_malayalam(value or ""))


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
