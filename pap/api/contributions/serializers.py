"""Contribution payload. No name and no time of day: only what was done, to what, on which day."""

from __future__ import annotations

from rest_framework import serializers


class ContributionSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField()
    action = serializers.ReadOnlyField()
    record = serializers.ReadOnlyField()
    field = serializers.ReadOnlyField()
    claim_id = serializers.ReadOnlyField()
    on = serializers.ReadOnlyField()
