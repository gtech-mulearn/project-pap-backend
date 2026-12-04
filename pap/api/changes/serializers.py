"""Change log payload."""

from __future__ import annotations

from rest_framework import serializers


class ChangeSerializer(serializers.Serializer):  # type: ignore[type-arg]
    id = serializers.ReadOnlyField()
    type = serializers.ReadOnlyField()
    field = serializers.ReadOnlyField()
    old_value = serializers.ReadOnlyField()
    new_value = serializers.ReadOnlyField()
    claim_id = serializers.ReadOnlyField()
    reason = serializers.ReadOnlyField()
    valid_from = serializers.ReadOnlyField()
    changed_at = serializers.ReadOnlyField()
    source = serializers.ReadOnlyField()
    source_url = serializers.ReadOnlyField()  # the real link of the source
