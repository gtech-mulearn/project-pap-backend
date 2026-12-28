"""Topic words people search promises and works for, in the ways they are typed.

"water", "കുടിവെള്ളം" and "kudivellam" are one word to a reader, so they find the same
promises and works. A `Topic` lists how the word is typed and which words in a title count.
Typed text is folded like a person's name (pap/util/names.py), so "aasupathri" and
"ashupatri" need no entry of their own.

How to write a stem in `found`:

    water     a word that starts with it: water, waterway
    house$    the whole word only: house, not household
    *കൃഷി     anywhere in a word: also മത്സ്യകൃഷി. Only where no other word holds the letters:
              സ്ത്രീ (woman) is inside ശാസ്ത്രീയ (scientific), and റേഷൻ (ration) is inside
              കോർപ്പറേഷൻ (corporation).

Only words that mean the same belong together. "flood" is left out on purpose: nearly every
work that says it is about flood lights. This list only helps to find records: it is not the
official topic of a promise (`topic_code`), and it is never shown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from pap.util import names


@dataclass(frozen=True)
class Topic:
    en: str
    ml: str
    typed: tuple[str, ...]  # more ways to type it, besides `en` and `ml`
    found: tuple[str, ...]  # stems that count as this word

    @property
    def pattern(self) -> str:
        """One PostgreSQL regular expression, for text folded with fold_malayalam()."""
        return "|".join(_stem(names.fold_malayalam(stem)) for stem in self.found)


# Spelled out: whether [[:alnum:]] knows Malayalam depends on the database's locale.
_LETTER = "a-z0-9\u0d00-\u0d7f"


def _stem(stem: str) -> str:
    word = re.escape(stem.strip("*$"))
    before = "" if stem.startswith("*") else f"(^|[^{_LETTER}])"
    after = f"([^{_LETTER}]|$)" if stem.endswith("$") else ""
    return f"{before}{word}{after}"


TOPICS = (
    Topic(
        "water",
        "കുടിവെള്ളം",
        ("drinking water", "kudivellam", "vellam", "വെള്ളം", "ശുദ്ധജലം", "shudhajalam", "jalam"),
        (
            "water",
            "*കുടിവെള്ള",
            "വെള്ളം",
            "വെള്ളത്തി",
            "ശുദ്ധജല",
            "ജലം",
            "ജലവിതരണ",
            "ജലസേചന",
            "ജലസ്രോത",
        ),
    ),
    Topic(
        "hospital",
        "ആശുപത്രി",
        ("hospitals", "aashupathri", "ആശുപത്രികൾ", "ഹോസ്പിറ്റൽ"),
        ("hospital$", "hospitals$", "hospitalis", "hospitaliz", "*ആശുപത്രി", "ഹോസ്പിറ്റൽ"),
    ),
    Topic(
        "school",
        "സ്കൂൾ",
        ("schools", "skool", "vidyalayam", "വിദ്യാലയം", "സ്കൂളുകൾ"),
        ("school", "സ്കൂൾ", "സ്കൂള", "*വിദ്യാലയ"),
    ),
    Topic("road", "റോഡ്", ("roads", "റോഡുകൾ"), ("road", "റോഡ")),
    Topic(
        "house",
        "വീട്",
        ("houses", "housing", "veedu", "bhavanam", "ഭവനം", "ഭവന", "പാർപ്പിടം", "parppidam"),
        ("house$", "houses$", "housing", "വീട", "*ഭവന", "പാർപ്പിട"),
    ),
    Topic(
        "pension",
        "പെൻഷൻ",
        ("pensions", "penshan"),
        ("pension", "പെൻഷ", "ക്ഷേമപെൻഷ", "പങ്കാളിത്തപെൻഷ"),
    ),
    Topic(
        "waste",
        "മാലിന്യം",
        ("garbage", "maalinyam", "മാലിന്യ"),
        ("waste$", "garbage", "*മാലിന്യ"),
    ),
    Topic(
        "jobs",
        "തൊഴിൽ",
        ("job", "employment", "thozhil", "joli", "ജോലി"),
        ("job$", "jobs$", "employment", "unemploy", "തൊഴിൽ", "*ജോലി"),
    ),
    Topic(
        "farming",
        "കൃഷി",
        ("farm", "farmer", "farmers", "agriculture", "krishi", "karshakar", "കർഷകർ", "കാർഷിക"),
        ("farm", "agricultur", "*കൃഷി", "*കർഷക", "*കാർഷിക"),
    ),
    Topic(
        "fishing",
        "മത്സ്യം",
        ("fish", "fisheries", "fishermen", "matsyam", "malsyam", "മത്സ്യ"),
        ("fish", "*മത്സ്യ"),
    ),
    Topic("health", "ആരോഗ്യം", ("aarogyam", "ആരോഗ്യ"), ("health", "*ആരോഗ്യ", "ഹെൽത്ത്")),
    Topic(
        "women",
        "സ്ത്രീ",
        ("woman", "sthree", "sthreekal", "vanitha", "സ്ത്രീകൾ", "വനിത", "വനിതാ"),
        ("women", "woman", "സ്ത്രീ", "*വനിത"),
    ),
    Topic(
        "education",
        "വിദ്യാഭ്യാസം",
        ("vidyabhyasam", "വിദ്യാഭ്യാസ"),
        ("education", "*വിദ്യാഭ്യാസ"),
    ),
    Topic(
        "library",
        "ലൈബ്രറി",
        ("libraries", "vayanashala", "വായനശാല", "ഗ്രന്ഥശാല", "granthashala"),
        ("librar", "ലൈബ്രറി", "വായനശാല", "ഗ്രന്ഥശാല"),
    ),
    Topic("electricity", "വൈദ്യുതി", ("electric", "vaidyuthi"), ("electric", "*വൈദ്യുത")),
    Topic("ration", "റേഷൻ", ("reshan",), ("ration$", "rations$", "റേഷൻ")),
    Topic(
        "bridge",
        "പാലം",
        ("bridges", "paalam", "പാലങ്ങൾ"),
        ("bridge$", "bridges$", "പാലം", "പാലങ്ങ", "മേൽപ്പാല", "മേൽപാല"),
    ),
    Topic(
        "tourism",
        "ടൂറിസം",
        ("tourist", "vinodasancharam", "വിനോദസഞ്ചാരം"),
        ("touris", "*ടൂറിസ", "*വിനോദസഞ്ചാര"),
    ),
    Topic(
        "children",
        "കുട്ടികൾ",
        ("child", "kuttikal", "kutti", "കുട്ടി"),
        ("child", "കുട്ടി", "കൊച്ചുകുട്ടി", "ശിശു"),
    ),
    Topic(
        "students",
        "വിദ്യാർത്ഥികൾ",
        ("student", "vidyarthi", "vidyarthikal", "വിദ്യാർത്ഥി", "വിദ്യാർഥി"),
        ("student", "*വിദ്യാർത്ഥി", "*വിദ്യാർഥി"),
    ),
    Topic(
        "sports",
        "കായികം",
        ("sport", "kayikam", "കായിക", "സ്പോർട്സ്"),
        ("sport", "കായിക", "കലാകായിക", "സ്പോർട്സ്"),
    ),
    Topic(
        "disability",
        "ഭിന്നശേഷി",
        ("disabled", "bhinnasheshi", "ഭിന്നശേഷിക്കാർ"),
        ("disab", "ഭിന്നശേഷി"),
    ),
)


def _key(text: str) -> str:
    """One key for every way of typing the same word: English letters folded and joined, or
    the Malayalam letters."""
    return "".join(names.name_words(text)) or names.local_name_key(text)


def _by_key() -> dict[str, Topic]:
    out: dict[str, Topic] = {}
    for topic in TOPICS:
        for word in (topic.en, topic.ml, *topic.typed):
            if out.setdefault(_key(word), topic) is not topic:
                raise ValueError(f"{word!r} is in two topics")
    return out


_TOPIC_OF = _by_key()


def topic_of(text: str) -> Topic | None:
    """The topic word the reader typed, or None when the text is something else."""
    return _TOPIC_OF.get(_key(text))
