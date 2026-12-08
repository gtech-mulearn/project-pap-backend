"""Overview payload."""

from __future__ import annotations

from rest_framework import serializers


class OverviewSerializer(serializers.Serializer):  # type: ignore[type-arg]
    place = serializers.ReadOnlyField()
    people_in_office = serializers.ReadOnlyField()
    representation = serializers.ReadOnlyField()
    works_by_status = serializers.ReadOnlyField()
    promises_by_topic = serializers.ReadOnlyField()
    coverage = serializers.ReadOnlyField()
