"""Which source document files staff may upload, read from their bytes (no database)."""

from __future__ import annotations

import io
import zipfile

import pytest

from pap.staff import files
from pap.staff.edits import EditError
from pap.staff.files import Upload


def zipped(parts: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in parts.items():
            archive.writestr(name, data)
    return buffer.getvalue()


OOXML = {"[Content_Types].xml": b"<Types/>"}


@pytest.mark.parametrize(
    ("data", "name", "ext"),
    [
        (b"%PDF-1.7\n%%EOF", "a.bin", "pdf"),
        (b"\xff\xd8\xff\xe0" + b"\x00" * 8, "a.pdf", "jpg"),
        (zipped({**OOXML, "word/document.xml": b"<w/>"}), "a.pdf", "docx"),
        (zipped({**OOXML, "xl/workbook.xml": b"<x/>"}), "a.zip", "xlsx"),
        (zipped({**OOXML, "ppt/presentation.xml": b"<p/>"}), "a", "pptx"),
        (zipped({"mimetype": b"application/vnd.oasis.opendocument.text"}), "a", "odt"),
        (zipped({"mimetype": b"application/vnd.oasis.opendocument.spreadsheet"}), "a", "ods"),
        ("ward,name\n1,ഇടപ്പള്ളി\n".encode(), "wards.CSV", "csv"),
        (b"Minutes of the meeting", "notes.pdf", "txt"),
    ],
)
def test_the_type_comes_from_the_bytes(data: bytes, name: str, ext: str) -> None:
    assert files._detect(data, name) == ext


def test_unknown_bytes_and_plain_zips_are_not_documents() -> None:
    assert files._detect(b"\x00\x01\x02", "a.txt") is None
    assert files._detect(b"\xff\xfe\x00", "a.txt") is None
    assert files._detect(zipped({"photo.jpg": b"x"}), "a.docx") is None


@pytest.mark.parametrize(
    "data",
    [
        zipped({**OOXML, "word/document.xml": b"<w/>", "word/vbaProject.bin": b"m"}),
        zipped({"mimetype": b"application/vnd.oasis.opendocument.text", "Basic/x.xml": b"m"}),
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 32,
        b"PK\x03\x04 damaged",
    ],
)
def test_macros_old_office_files_and_damaged_zips_are_refused(data: bytes) -> None:
    with pytest.raises(EditError) as refused:
        files._detect(data, "a.docx")
    assert refused.value.status == 415


def test_a_zip_that_unpacks_to_too_much_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(files, "MAX_UNPACKED_BYTES", 10)
    with pytest.raises(EditError):
        files._detect(zipped({**OOXML, "word/document.xml": b"x" * 100}), "a.docx")


def test_size_limit_and_allowed_types() -> None:
    pdf = Upload("a.pdf", b"%PDF-" + b"0" * 20)
    assert files._sniff(pdf, files.DOCUMENT_TYPES, 100)[:2] == ("pdf", "application/pdf")
    with pytest.raises(EditError) as big:
        files._sniff(pdf, files.DOCUMENT_TYPES, 10)
    assert big.value.status == 413
    with pytest.raises(EditError) as wrong:
        files._sniff(Upload("a.txt", b"some text"), files.IMAGE_TYPES, 100)
    assert wrong.value.status == 415


def test_the_document_limit_is_ten_mb_by_default() -> None:
    assert files.MAX_DOCUMENT_BYTES <= 10 * 1024 * 1024
