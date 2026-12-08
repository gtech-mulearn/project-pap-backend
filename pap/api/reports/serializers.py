"""Report intake input (the shape and the checks of POST /reports).

There is no email field on purpose (decision E10 is open): an unknown field, an email
address or a phone number in the text is refused. The messages are plain English and the
first problem found is the one reported, in the order the form asks for things.
"""

from __future__ import annotations

from typing import Any

from rest_framework import serializers

from pap.api.reports import helpers


class ReportSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """Untyped inputs: each one is checked in `validate` so the message names the field."""

    issue_kind = serializers.JSONField(required=False)
    description = serializers.JSONField(required=False)
    lang = serializers.JSONField(required=False)
    page_path = serializers.JSONField(required=False)
    suggested_url = serializers.JSONField(required=False)
    submission_key = serializers.JSONField(required=False)
    target_id = serializers.JSONField(required=False)

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        helpers.check_unknown_fields(data)
        return dict(super().to_internal_value(data))

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        return {
            "issue_kind": helpers.clean_issue_kind(attrs.get("issue_kind")),
            "description": helpers.clean_description(attrs.get("description")),
            "lang": helpers.clean_lang(attrs.get("lang", "en")),
            "page_path": helpers.clean_page_path(attrs.get("page_path")),
            "suggested_url": helpers.clean_url(attrs.get("suggested_url")),
            "submission_key": helpers.clean_submission_key(attrs.get("submission_key")),
            "target_id": attrs.get("target_id"),
        }


class ReportReceiptSerializer(serializers.Serializer):  # type: ignore[type-arg]
    """What the reader gets back: the reference to quote, nothing else."""

    reference = serializers.CharField()
    status = serializers.CharField()
