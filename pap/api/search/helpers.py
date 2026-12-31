"""Search over the names of every published record (full text is not built yet).

A record matches when its name, in any of the site's languages, contains the text
(case-insensitive) or is trigram-similar to it (pg_trgm, similarity above 0.3). The long text
of a promise matches from the start of a word only, so "hibi" does not find "prohibit".
Malayalam is compared in one spelling (pap/util/names.py, fold_malayalam).

A common topic word (pap/api/search/words.py) finds the same promises and works whether it is
typed in English, in Malayalam or in Malayalam with English letters.

Every kind is counted in full. When the matches do not fit on the page, each kind gets an
equal part of it first, so a hundred roads never hide the one promise.

The score is the best similarity. Results come grouped by kind in a fixed order, then best
score first. Among places, a seat, local body or district whose name begins with the text
comes before the wards ("eloor" gives Eloor Municipality, then Eloor North).

Equal scores: names holding the text as a whole word first, then (people) by the office held
now, in the site's level order from Chief Minister to ward member, then English name. That is
never a ranking of people or parties (rule 9 is about presentation): it only orders equal
matches of the reader's own words, by office and never by party.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.contrib.postgres.search import TrigramSimilarity, TrigramWordSimilarity
from django.db.models import Case, F, FloatField, Q, TextField, Value, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce, Greatest, Replace

from pap.api.common.constants import LEVEL_ORDER, SEARCH_KINDS
from pap.api.common.refs import (
    BODY_OF_PLACE,
    local_body_ref,
    mark_shared_slugs,
    named_place,
    slug_is_shared,
)
from pap.api.people.holdings import Holding, current_holding_rows
from pap.api.people.serializers import party_value, photo_url, place_number
from pap.api.records.helpers import LABELLED
from pap.api.search.constants import (
    BIGGER_PLACES,
    MIN_KEY_SIMILARITY,
    MIN_LENGTH,
    MIN_SIMILARITY,
    WORD_END,
)
from pap.api.search.words import topic_of
from pap.db.models import SourceRecord
from pap.shared.constants import LANGUAGES
from pap.util import names
from pap.util.response import bad_request


def check_query(q: str, kind: str | None) -> str:
    """The trimmed search text, or a 400 for text that is too short or an unknown type."""
    if len(q.strip()) < MIN_LENGTH:
        raise bad_request(f"q needs at least {MIN_LENGTH} characters")
    if kind and kind not in SEARCH_KINDS:
        raise bad_request(f"type must be one of {', '.join(SEARCH_KINDS)}")
    return q.strip()


def matches_of_kind(
    text: str, kind: str, limit: int, of_subtype: str | None = None
) -> tuple[list[dict[str, Any]], int]:
    """The first matches of one kind (and one subtype, such as `ward`), and how many there are."""
    _, model, subtype, name_column = next(item for item in LABELLED if item[0] == kind)
    rows = model.objects.all()
    if of_subtype and subtype:
        rows = rows.filter(**{subtype: of_subtype})
    if kind == "source":
        # A source that is not publishable (restricted, link only) is never listed.
        rows = rows.filter(entity_id__in=SourceRecord.objects.filter(publishable=True).values("id"))
    if kind == "place":
        rows = rows.select_related(BODY_OF_PLACE)
    label = Coalesce("short_name", "name") if kind == "party" else F(name_column)
    rows = rows.annotate(label=label)
    scores = []
    match, whole = Q(), Q()
    typed = re.escape(text)
    topic = topic_of(text) if kind in ("promise", "work") else None
    # Not \m or \y: whether they see Malayalam letters depends on the database's locale.
    start, end = "(^|[^[:alnum:]])", WORD_END
    for tag in LANGUAGES:
        value = _folded(KeyTextTransform(tag, "label"), tag)
        # Scored by the topic's own word, so every spelling gives the same order.
        similarity: Any = TrigramSimilarity(value, getattr(topic, tag) if topic else text)
        shared = None if topic else _letters_of_another_script(text, tag)
        if shared:
            # Comparing long Malayalam texts is slow, and a text with none of the typed
            # letters always scores 0: only the others are compared.
            similarity = Case(
                When(**{f"label__{tag}__iregex": shared}, then=similarity),
                default=Value(0.0),
                output_field=FloatField(),
            )
        rows = rows.annotate(**{f"sim_{tag}": similarity})
        scores.append(f"sim_{tag}")
        rows = rows.annotate(**{f"text_{tag}": value})
        if topic:
            match |= Q(**{f"text_{tag}__iregex": topic.pattern})
            continue
        match |= Q(**{f"sim_{tag}__gt": MIN_SIMILARITY})
        if kind == "promise":
            match |= Q(**{f"text_{tag}__iregex": start + typed})
        else:
            match |= Q(**{f"text_{tag}__icontains": text})
        whole |= Q(**{f"text_{tag}__iregex": start + typed + end})
    if kind == "person":
        # Name typed any way: "vd sadishan", "v.d. satheesan", "vdsatheesan" all fold to the
        # stored key (pap/util/names.py) and match by trigram word similarity.
        for number, key in enumerate(names.query_keys(text)):
            rows = rows.annotate(**{f"key_{number}": TrigramWordSimilarity(key, "search_key")})
            scores.append(f"key_{number}")
            match |= Q(**{f"key_{number}__gte": MIN_KEY_SIMILARITY})
    found = (
        rows.filter(match)
        .annotate(
            town=_town_first(text) if kind == "place" else Value(0),
            score=Greatest(*scores),
            whole=Case(When(whole, then=Value(1)), default=Value(0)) if whole else Value(0),
        )
        .order_by("-town", "-score", "-whole", "text_en", "public_id")
    )
    roles: dict[Any, list[dict[str, Any]]] = {}
    if kind == "person":
        rows_found, roles, total = _people(found, limit)
        mark_shared_slugs(rows_found)
    else:
        rows_found = list(found[:limit])
        total = len(rows_found) if len(rows_found) < limit else found.count()
    results = [
        {
            "id": row.public_id,
            "type": kind,
            "subtype": getattr(row, subtype) if subtype else None,
            "name": row.label,
            "slug": _slug(kind, row),
            "slug_is_shared": slug_is_shared(row) if kind == "person" else None,
            "local_body": local_body_ref(row) if kind == "place" else None,
            "url": row.original_url if kind == "source" else None,  # the real link
            "photo": photo_url(row) if kind == "person" else None,
            "roles": roles.get(row.entity_id, []) if kind == "person" else None,
            "score": row.score,
        }
        for row in rows_found
    ]
    return results, total


def _letters_of_another_script(text: str, tag: str) -> str | None:
    """A pattern for any letter or digit of the typed text, when it is not in the script of
    this language (English typed, Malayalam names, or the other way round); None otherwise."""
    if text.isascii() == (tag == "en"):
        return None
    letters = sorted({letter for letter in text if letter.isalnum()})
    return f"[{''.join(letters)}]" if letters else None


def _town_first(text: str) -> Case:
    """Which places come first, whatever their score: a reader who types the name of their
    town wants the town, not one of its wards. A name typed in full comes before a longer one."""
    first, exact, begins = Q(), Q(), Q()
    for tag in LANGUAGES:
        first |= Q(**{f"text_{tag}__iregex": "^" + re.escape(text) + WORD_END})
        exact |= Q(**{f"text_{tag}__iexact": text})
        begins |= Q(**{f"text_{tag}__istartswith": text})
    bigger = Q(place_type_code__in=BIGGER_PLACES)
    return Case(
        When(bigger & first, then=Value(3)),
        When(exact, then=Value(2)),
        When(bigger & begins, then=Value(1)),
        default=Value(0),
    )


def _folded(value: Any, tag: str) -> Any:
    """The name as SQL text; Malayalam in the one spelling the typed text is folded to."""
    if tag == "ml":
        for old, new in names.MALAYALAM_FOLDS:
            value = Replace(value, Value(old), Value(new), output_field=TextField())
    return value


def _people(found: Any, limit: int) -> tuple[list[Any], dict[Any, list[dict[str, Any]]], int]:
    """The first people, their current offices and how many match; equal matches come by
    office level."""
    keys = list(found.values_list("entity_id", "score", "whole"))
    total = len(keys)
    if len(keys) > limit:  # keep everyone tied with the last place, then order the ties
        last = keys[limit - 1][1:]
        keys = [k for k in keys if k[1:] >= last]
    roles = _roles_of([k[0] for k in keys])
    level = {name: number for number, name in enumerate(LEVEL_ORDER)}

    def office(person_id: Any) -> int:
        return min(
            (level.get(r["level"], len(level)) for r in roles.get(person_id, [])), default=99
        )

    keys.sort(key=lambda k: (-k[1], -k[2], office(k[0])))  # stable: then by English name
    top = [k[0] for k in keys[:limit]]
    rows = {row.entity_id: row for row in found.filter(entity_id__in=top)}
    return [rows[i] for i in top if i in rows], roles, total


def _role_of(holding: Holding) -> dict[str, Any]:
    return {
        "role": holding.role_code,
        "level": holding.level_code,
        "place": named_place(
            holding.place, type=holding.place.place_type_code, number=place_number(holding.place)
        ),
        "party": party_value(holding),
        "portfolio": holding.portfolio,
        "start_on": holding.start_on,
    }


def _roles_of(person_ids: list[UUID]) -> dict[Any, list[dict[str, Any]]]:
    """Every office a person holds now (MLA and Chief Minister, say), one query for all."""
    held: dict[Any, list[Holding]] = {}
    for row in current_holding_rows().filter(person_id__in=person_ids):
        held.setdefault(row.person_id, []).append(Holding(row))
    order = {level: number for number, level in enumerate(LEVEL_ORDER)}
    return {
        person: [
            _role_of(h)
            for h in sorted(
                holdings,
                key=lambda h: (order.get(h.level_code, len(order)), h.role_code, h.place.public_id),
            )
        ]
        for person, holdings in held.items()
    }


def _slug(kind: str, row: Any) -> str | None:
    if kind == "source":
        return str(row.hash12) if row.hash12 else None
    return str(row.slug) if getattr(row, "slug", None) else None


def _shares(counts: dict[str, int], limit: int) -> dict[str, int]:
    """How many rows of the page each kind gets: an equal part each, and what a kind does not
    need goes to the others in the fixed order."""
    waiting = [kind for kind, count in counts.items() if count]
    equal = max(1, limit // len(waiting)) if waiting else 0
    shares = dict.fromkeys(counts, 0)
    for most in (equal, limit):
        for kind in waiting:
            extra = min(counts[kind], most) - shares[kind]
            shares[kind] += max(0, min(extra, limit - sum(shares.values())))
    return shares


@dataclass
class Found:
    results: list[dict[str, Any]]
    counts: dict[str, int]  # matches of each kind searched, on the page or not


def search(q: str, kind: str | None, limit: int) -> Found:
    text = names.fold_malayalam(check_query(q, kind))
    kinds = [k for k in SEARCH_KINDS if not kind or k == kind]
    matches = {each: matches_of_kind(text, each, limit) for each in kinds}
    counts = {each: total for each, (_, total) in matches.items()}
    shares = _shares(counts, limit)
    return Found([row for each in kinds for row in matches[each][0][: shares[each]]], counts)
