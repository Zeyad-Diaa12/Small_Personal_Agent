"""Reading documents."""

from __future__ import annotations

from pathlib import Path

import pytest


def _zip(path: Path, members: dict[str, str]) -> Path:
    import zipfile

    with zipfile.ZipFile(path, "w") as z:
        for name, text in members.items():
            z.writestr(name, text)
    return path


def test_read_file_extracts_office_text_and_refuses_binary(tools, tmp_path: Path) -> None:
    from spa_core.tools import ToolFailed

    read = tools["read_file"].run
    slide = (
        "<p:sld><a:p><a:r><a:t>Recommender systems</a:t></a:r></a:p>"
        "<a:p><a:r><a:t>Q&amp;A</a:t></a:r></a:p></p:sld>"
    )
    pptx = _zip(tmp_path / "deck.pptx", {
        "ppt/slides/slide2.xml": slide.replace("Recommender systems", "Second"),
        "ppt/slides/slide1.xml": slide,
    })  # fmt: skip
    text = read({"path": str(pptx)})
    assert text.index("Slide 1") < text.index("Recommender systems") < text.index("Slide 2")
    assert "Q&A" in text and "<a:t>" not in text
    docx = _zip(tmp_path / "note.docx", {
        "word/document.xml": '<w:body><w:p><w:r><w:t xml:space="preserve">Hello </w:t></w:r>'
        '<w:r><w:t>world</w:t></w:r></w:p></w:body>',
    })  # fmt: skip
    assert read({"path": str(docx)}) == "Hello world"
    blob = tmp_path / "image.bin"
    blob.write_bytes(b"\x89PNG\x00\x01\x02" * 100)
    with pytest.raises(ToolFailed, match="binary"):
        read({"path": str(blob)})
    with pytest.raises(ToolFailed, match="PDF"):
        (tmp_path / "a.pdf").write_bytes(b"%PDF-1.7")
        read({"path": str(tmp_path / "a.pdf")})
    long = tmp_path / "long.txt"
    long.write_text("x" * 30_000)
    first = read({"path": str(long)})
    assert "start=12000" in first and len(first) < 12_200
    assert "start=" not in read({"path": str(long), "start": 24_000}).split("[")[-1]
