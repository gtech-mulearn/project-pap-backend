"""The names of the promise topics (`promise.topic_code`), in English and Malayalam.

The codes are the topic list of the collection template. A label written in the `topic` table
(staff add those) wins, language by language; the names below fill in what the table lacks, so
no topic is ever shown as a bare code. They name our own list, not a fact from a source.
The Malayalam names still need a native speaker's check.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pap.db.models import Topic

TOPIC_LABELS: dict[str, dict[str, str]] = {
    "agriculture": {"en": "Agriculture", "ml": "കൃഷി"},
    "drinking_water": {"en": "Drinking water", "ml": "കുടിവെള്ളം"},
    "education": {"en": "Education", "ml": "വിദ്യാഭ്യാസം"},
    "electricity": {"en": "Electricity", "ml": "വൈദ്യുതി"},
    "employment": {"en": "Employment", "ml": "തൊഴിൽ"},
    "environment": {"en": "Environment", "ml": "പരിസ്ഥിതി"},
    "fisheries": {"en": "Fisheries", "ml": "മത്സ്യബന്ധനം"},
    "governance": {"en": "Governance", "ml": "ഭരണം"},
    "health": {"en": "Health", "ml": "ആരോഗ്യം"},
    "housing": {"en": "Housing", "ml": "പാർപ്പിടം"},
    "industry": {"en": "Industry", "ml": "വ്യവസായം"},
    "law_and_order": {"en": "Law and order", "ml": "ക്രമസമാധാനം"},
    "other": {"en": "Other", "ml": "മറ്റുള്ളവ"},
    "roads": {"en": "Roads", "ml": "റോഡുകൾ"},
    "sanitation": {"en": "Sanitation", "ml": "ശുചിത്വം"},
    "social_welfare": {"en": "Social welfare", "ml": "സാമൂഹ്യക്ഷേമം"},
    "sports_and_culture": {"en": "Sports and culture", "ml": "കായികവും സംസ്കാരവും"},
    "tourism": {"en": "Tourism", "ml": "വിനോദസഞ്ചാരം"},
    "transport": {"en": "Transport", "ml": "ഗതാഗതം"},
    "women_and_children": {"en": "Women and children", "ml": "സ്ത്രീകളും കുട്ടികളും"},
}


def topic_labels(codes: Iterable[str | None]) -> dict[str, Any]:
    """{code: {"en": ..., "ml": ...}} for the given codes; an unknown code is left out."""
    asked = {code for code in codes if code}
    stored = dict(Topic.objects.filter(code__in=asked).values_list("code", "label"))
    out: dict[str, Any] = {}
    for code in asked:
        own = stored.get(code)
        written = {tag: text for tag, text in own.items() if text} if isinstance(own, dict) else {}
        label = {**TOPIC_LABELS.get(code, {}), **written}
        if label:
            out[code] = label
    return out
