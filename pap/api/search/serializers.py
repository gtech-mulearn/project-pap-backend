"""Search result payload."""

from __future__ import annotations

from rest_framework import serializers


class SearchResultSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField()
    type = serializers.ReadOnlyField()
    subtype = serializers.ReadOnlyField()
    name = serializers.ReadOnlyField()
    slug = serializers.ReadOnlyField()
    url = serializers.ReadOnlyField()  # a source's real link (null for other kinds)
    score = serializers.ReadOnlyField()
