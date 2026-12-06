"""Images and files the user attaches to a message (ADR-0049)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from spa_core.agent.attachments import MAX_IMAGE_BYTES, MAX_IMAGES, MAX_PATHS, parse

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def _image(data: bytes = PNG, mime: str = "image/png", name: str = "Screenshot") -> dict:
    return {"kind": "image", "mime": mime, "data": base64.b64encode(data).decode(), "name": name}


def test_nothing_attached() -> None:
    got = parse(None, sees_images=True)
    assert got.images == () and got.meta == [] and got.note() == ""


def test_an_image_reaches_the_model_and_its_bytes_stay_out_of_the_meta(tmp_path: Path) -> None:
    got = parse([_image(), _image(JPEG, "image/jpeg", "photo.jpg")], sees_images=True)
    assert [im.mime for im in got.images] == ["image/png", "image/jpeg"]
    assert got.images[0].data == PNG
    assert got.meta == [
        {"kind": "image", "name": "Screenshot"},
        {"kind": "image", "name": "photo.jpg"},
    ]
    assert "data" not in str(got.meta)
    assert got.note() == "\n\n[Attached: 2 images]"


def test_a_file_is_sent_as_its_path(tmp_path: Path) -> None:
    f = tmp_path / "report.txt"
    f.write_text("hello", encoding="utf-8")
    folder = tmp_path / "photos"
    folder.mkdir()
    got = parse(
        [{"kind": "file", "path": str(f)}, {"kind": "file", "path": str(folder)}],
        sees_images=False,
    )
    assert got.images == ()
    assert got.meta == [
        {"kind": "file", "name": "report.txt", "path": str(f)},
        {"kind": "folder", "name": "photos", "path": str(folder)},
    ]
    note = got.note()
    assert f"- file: {f}" in note and f"- folder: {folder}" in note
    assert note.startswith("\n\n[Attached by the user:")


def test_images_are_refused_when_the_model_cannot_see() -> None:
    with pytest.raises(ValueError, match="cannot see images"):
        parse([_image()], sees_images=False)


@pytest.mark.parametrize(
    ("item", "message"),
    [
        ({"kind": "image", "mime": "image/webp", "data": "AAAA"}, "PNG or JPEG"),
        ({"kind": "image", "mime": "image/png", "data": "not base64!"}, "not a valid image"),
        ({"kind": "image", "mime": "image/png", "data": base64.b64encode(b"abc").decode()},
         "not a valid image"),
        ({"kind": "file", "path": "relative.txt"}, "full path"),
        ({"kind": "other"}, "unknown attachment"),
    ],
)  # fmt: skip
def test_bad_attachments_are_refused(item: dict, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse([item], sees_images=True)


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not found"):
        parse([{"kind": "file", "path": str(tmp_path / "missing.txt")}], sees_images=True)


def test_limits() -> None:
    with pytest.raises(ValueError, match="at most"):
        parse([_image()] * (MAX_IMAGES + 1), sees_images=True)
    big = PNG + b"\x00" * MAX_IMAGE_BYTES
    with pytest.raises(ValueError, match="too big"):
        parse([_image(big)], sees_images=True)


def test_the_most_images_still_fit_in_one_websocket_message() -> None:
    from spa_core.api.server import MAX_MESSAGE_BYTES

    base64_size = MAX_IMAGES * MAX_IMAGE_BYTES * 4 // 3
    assert base64_size + 64_000 < MAX_MESSAGE_BYTES  # room for the text and the JSON around it


def test_path_limit(tmp_path: Path) -> None:
    items = [{"kind": "file", "path": str(tmp_path)}] * (MAX_PATHS + 1)
    with pytest.raises(ValueError, match="at most"):
        parse(items, sees_images=True)


def test_image_reprs_never_dump_bytes() -> None:
    got = parse([_image()], sees_images=True)
    assert "x00" not in repr(got)
