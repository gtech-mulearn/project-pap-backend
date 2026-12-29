"""Serializer fields for source-backed values (the 'fact' object, see facts.py)."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers


def _get(obj: Any, name: str) -> Any:
    return obj.get(name) if isinstance(obj, dict) else getattr(obj, name, None)


class FactField(serializers.Field):
    """A value that comes with its citation.

        name = FactField("gender_code")          # citation under fact_refs["gender_code"]
        votes = FactField("votes", key="votes_total")

    Reads the value from `attr` of the row (a model or a dict) and its citation from the
    row's `fact_refs`; the request's `Facts` collector marks the "?" at the end.
    """

    def __init__(self, attr: str, key: str | None = None, refs: str = "fact_refs", **kwargs: Any):
        kwargs["source"] = "*"
        kwargs["read_only"] = True
        super().__init__(**kwargs)
        self.attr = attr
        self.key = key or attr
        self.refs = refs

    def to_representation(self, obj: Any) -> Any:
        refs = _get(obj, self.refs) or {}
        return self.context["facts"](_get(obj, self.attr), refs.get(self.key))


class FactTextField(FactField):
    """A language map ({"en": ..., "ml": ...}) with the citation of each language."""

    def to_representation(self, obj: Any) -> Any:
        refs = _get(obj, self.refs) or {}
        return self.context["facts"].text(_get(obj, self.attr), refs, self.key)
