from pathlib import Path

import pytest

from pap.ingest.photos import find_photo, match_key, read_photos, store
from pap.util.tests.test_portraits import picture


def test_match_key_drops_titles_and_punctuation() -> None:
    assert match_key("Shri T .J. Vinod") == match_key("T .J. Vinod") == "tjvinod"
    assert match_key("Adv. Dean Kuriakose") == "deankuriakose"
    assert match_key("Adv K Francis George") == "kfrancisgeorge"


def test_photos_are_matched_by_name_and_stored_by_hash(tmp_path: Path) -> None:
    folder = tmp_path / "in"
    folder.mkdir()
    (folder / "Hibi Eden.webp").write_bytes(b"RIFFxxxxWEBPa")
    (folder / "Shibu TheckumpuramShibu Theckumpuram.jpg").write_bytes(b"jpegbytes")
    (folder / "notes.txt").write_text("not an image")
    photos, problems = read_photos(folder)
    assert problems == ["notes.txt: not a jpg, png or webp image"]
    assert find_photo(photos, "Hibi Eden") is not None
    assert find_photo(photos, "Shibu Theckumpuram") is not None  # garbled file name
    assert find_photo(photos, "Someone Else") is None
    photo = find_photo(photos, "Hibi Eden")
    assert photo is not None
    store(photo, tmp_path / "media")
    store(photo, tmp_path / "media")  # second run does not fail or duplicate
    assert [p.name for p in (tmp_path / "media").iterdir()] == [photo.archive_key]


def test_two_files_for_one_person_are_rejected(tmp_path: Path) -> None:
    (tmp_path / "Hibi Eden.webp").write_bytes(b"a")
    (tmp_path / "Shri Hibi Eden.jpg").write_bytes(b"b")
    _, problems = read_photos(tmp_path)
    assert len(problems) == 1


@pytest.mark.parametrize("name", ["", "ab"])
def test_short_names_never_match_by_containment(name: str, tmp_path: Path) -> None:
    (tmp_path / "Hibi Eden.webp").write_bytes(b"a")
    photos, _ = read_photos(tmp_path)
    assert find_photo(photos, name) is None


def test_a_loaded_portrait_gets_a_small_copy(tmp_path: Path) -> None:
    folder, media = tmp_path / "in", tmp_path / "media"
    folder.mkdir()
    (folder / "Large Photo.jpg").write_bytes(picture())
    (folder / "Broken Photo.jpg").write_bytes(b"\xff\xd8\xff" + b"x" * 60_000)
    found, problems = read_photos(folder)
    assert not problems
    for photo in found.values():
        store(photo, media)
        store(photo, media)  # again: nothing new
    large = found["largephoto"].sha256
    broken = found["brokenphoto"].sha256  # loads as before, without a small copy
    assert sorted(p.name for p in media.iterdir()) == sorted(
        [f"{large}.jpg", f"{large}.small.webp", f"{broken}.jpg"]
    )
