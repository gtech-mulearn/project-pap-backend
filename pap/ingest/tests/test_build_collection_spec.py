"""Rebuilding the stored template never drops a column by accident."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from django.core.management import CommandError, call_command

from pap.ingest.management.commands import build_collection_spec as command


def _spec(*keys: str) -> dict[str, Any]:
    columns = [{"key": k} for k in keys]
    return {"version": "2.1", "tabs": [{"name": "Parties", "columns": columns}], "lists": {}}


def test_an_older_template_cannot_remove_columns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, template = tmp_path / "spec.json", tmp_path / "old.xlsx"
    template.touch()
    before = json.dumps(_spec("name_en", "local_source_ref"))
    out.write_text(before, encoding="utf-8")
    monkeypatch.setattr(command, "build_spec", lambda _path: _spec("name_en"))

    with pytest.raises(CommandError, match="Parties: local_source_ref"):
        call_command("build_collection_spec", str(template), out=out)
    assert out.read_text(encoding="utf-8") == before

    call_command("build_collection_spec", str(template), out=out, drop_columns=True)
    assert json.loads(out.read_text(encoding="utf-8")) == _spec("name_en")
