"""Topic names: the built-in list, and the `topic` table that overrides it (#105)."""

from __future__ import annotations

import pytest
from django.db import connection
from django.test import Client

from pap.api.common.topics import TOPIC_LABELS, topic_labels
from pap.api.tests.pages import get
from pap.api.works.tests.seed import Seed
from pap.ingest.collection.spec import load_spec


def test_every_template_topic_has_both_languages() -> None:
    assert set(load_spec().lists["topic"].values()) == set(TOPIC_LABELS)
    assert all(label["en"] and label["ml"] for label in TOPIC_LABELS.values())


@pytest.mark.db
@pytest.mark.django_db
def test_the_table_wins_and_the_list_fills_in(client: Client) -> None:
    seed = Seed()
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM topic WHERE code IN ('roads', 'health')")
    seed.topic("roads", "Roads and bridges")
    assert topic_labels(["roads", "health", "nothing-known", None]) == {
        "roads": {"en": "Roads and bridges", "ml": TOPIC_LABELS["roads"]["ml"]},
        "health": TOPIC_LABELS["health"],
    }
    manifesto = seed.manifesto()
    seed.promise(manifesto, 1, topic="health")
    seed.promise(manifesto, 2)  # no topic
    topics = get(client, f"manifestos/{manifesto.public_id}")["data"]["topics"]
    assert {t["code"]: t["label"] for t in topics if t["code"]} == {
        "health": TOPIC_LABELS["health"]
    }
    rows = get(client, "promises", manifesto=manifesto.public_id)["data"]
    assert {"code": "health", "label": TOPIC_LABELS["health"]} in [r["topic"] for r in rows]
