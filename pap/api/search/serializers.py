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
    photo = serializers.ReadOnlyField()  # a person's portrait link (null for other kinds)
    roles = serializers.ReadOnlyField()  # a person's current offices (null for other kinds)
    score = serializers.ReadOnlyField()
