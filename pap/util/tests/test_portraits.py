"""Small copies of portraits: small enough, upright, and without the original's metadata."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from pap.util import portraits


def picture(kind: str = "JPEG", size: tuple[int, int] = (900, 1200), turn: int = 0) -> bytes:
    """A noisy picture, which compresses badly, so the file is large."""
    noise = Image.effect_noise(size, 90).convert("RGB")
    noted = Image.Exif()
    if turn:
        noted[0x0112] = turn  # the camera was held sideways
    noted[0x010E] = "private note"
    out = io.BytesIO()
    noise.save(out, kind, exif=noted)
    return out.getvalue()


@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_a_large_portrait_gets_a_small_copy(kind: str) -> None:
    data = picture(kind)
    assert len(data) > portraits.SMALL_BYTES
    small = portraits.small_copy(data)
    assert small is not None and len(small) <= portraits.SMALL_BYTES
    with Image.open(io.BytesIO(small)) as shown:
        assert shown.format == "WEBP" and shown.width <= portraits.SMALL_WIDTH
        assert abs(shown.width / shown.height - 900 / 1200) < 0.01
        assert not shown.getexif() and b"private note" not in small


def test_a_sideways_photo_is_turned_upright() -> None:
    small = portraits.small_copy(picture(size=(1200, 900), turn=6))
    assert small is not None
    with Image.open(io.BytesIO(small)) as shown:
        assert shown.width < shown.height


def test_a_small_portrait_is_left_as_it_is() -> None:
    assert portraits.small_copy(b"\xff\xd8\xff" + b"x" * 100) is None


def test_what_cannot_be_opened_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    for broken in (b"\xff\xd8\xff" + b"x" * 60_000, picture()[:60_000]):
        with pytest.raises(portraits.UnreadableImage):
            portraits.small_copy(broken)
    monkeypatch.setattr(portraits, "MAX_PIXELS", 1000)
    with pytest.raises(portraits.UnreadableImage, match="too many pixels"):
        portraits.small_copy(picture())


def test_the_page_shows_the_small_copy_only_when_there_is_one(tmp_path: Path) -> None:
    file = "a" * 64 + ".jpg"
    assert portraits.shown_file(file, "") == file
    assert portraits.shown_file(file, str(tmp_path)) == file
    portraits.write_small(tmp_path, file, b"copy")
    assert portraits.shown_file(file, str(tmp_path)) == "a" * 64 + ".small.webp"
    assert [p.name for p in tmp_path.iterdir()] == ["a" * 64 + ".small.webp"]
