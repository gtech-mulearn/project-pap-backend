"""Source record payloads."""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.records.helpers import Usage


class UsageSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """A page that cites the record."""

    id = serializers.ReadOnlyField()
    type = serializers.ReadOnlyField()
    field_count = serializers.ReadOnlyField()
    name = serializers.ReadOnlyField()
    kind = serializers.ReadOnlyField()


class RecordSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """The source record page. `used_by` is one page of the pages that cite the record."""

    id = serializers.ReadOnlyField(source="public_id")
    hash12 = serializers.ReadOnlyField()
    type = serializers.ReadOnlyField(source="record_type_code")
    title = serializers.ReadOnlyField()
    issued_by = serializers.ReadOnlyField(source="issuer_name")
    official_reference = serializers.ReadOnlyField()
    document_on = serializers.ReadOnlyField()
    original_url = serializers.ReadOnlyField()
    source_url = serializers.ReadOnlyField(source="original_url")  # the real link, up front
    page_count = serializers.ReadOnlyField()
    languages = serializers.ReadOnlyField(source="language_tags")
    licence = serializers.ReadOnlyField(source="licence_code")
    sha256 = serializers.ReadOnlyField(source="sha256_hex")
    is_archived = serializers.SerializerMethodField()
    download_url = serializers.SerializerMethodField()
    collected_at = serializers.ReadOnlyField()
    used_by = serializers.SerializerMethodField()

    def get_is_archived(self, obj: Any) -> bool:
        return bool(obj.is_archived)

    def get_download_url(self, obj: Any) -> None:
        return None  # set once the file is archived (public_copy_key)

    def get_used_by(self, obj: Any) -> list[Any]:
        page: list[Usage] = self.context["used_by_page"]
        return list(UsageSerializer(page, many=True).data)
