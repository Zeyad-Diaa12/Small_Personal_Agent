"""Plain text from files for ``read_file``: text files as they are, Office documents through
the Python standard library only (they are zip files of XML), binary files refused.

A model reads text; raw bytes decoded as text cost about one token per character and fill its
context with noise, so they are never passed through.
"""

from __future__ import annotations

import html
import re
import zipfile
from pathlib import Path

# A document's XML members are read up to this size each, so a crafted zip cannot exhaust
# memory (zip bomb); the text is cut long before that anyway.
MAX_MEMBER_BYTES = 8_000_000
MAX_DOCUMENT_BYTES = 32_000_000
MAX_MEMBERS = 400

OFFICE = {".docx", ".pptx", ".xlsx", ".odt", ".odp", ".ods"}
NOT_SUPPORTED = {
    ".pdf": "PDF",
    ".doc": "old Word (.doc)",
    ".ppt": "old PowerPoint (.ppt)",
    ".xls": "old Excel (.xls)",
}


class NotText(ValueError):
    """The file has no text SPA can read."""


def read_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in OFFICE:
        return _office(path, suffix)
    if suffix in NOT_SUPPORTED:
        raise NotText(
            f"{path.name} is a {NOT_SUPPORTED[suffix]} file. SPA cannot read its text yet; "
            "ask the user to save it as .docx, .pptx, .xlsx or plain text."
        )
    with path.open("rb") as f:
        raw = f.read(MAX_DOCUMENT_BYTES + 1)
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise NotText("The text file is too large to read at once. Use a smaller file.")
    if b"\x00" in raw[:8192]:
        raise NotText(f"{path.name} is a binary file, not text, so it cannot be read.")
    text = raw.decode("utf-8", errors="replace")
    if text and text.count("�") > len(text) // 20:
        raise NotText(f"{path.name} is not a text file (it does not decode as text).")
    return text


def _office(path: Path, suffix: str) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()[:MAX_MEMBERS]
            remaining = MAX_DOCUMENT_BYTES

            def xml(name: str) -> str:
                nonlocal remaining
                limit = min(MAX_MEMBER_BYTES, remaining)
                with z.open(name) as f:
                    data = f.read(limit + 1)
                if len(data) > limit:
                    raise NotText("The document exceeds the text extraction limit.")
                remaining -= len(data)
                return data.decode("utf-8", errors="replace")

            if suffix == ".docx":
                return _docx(xml("word/document.xml")) if "word/document.xml" in names else ""
            if suffix == ".pptx":
                return _pptx(names, xml)
            if suffix == ".xlsx":
                return _xlsx(names, xml)
            return _odf(xml("content.xml")) if "content.xml" in names else ""
    except (zipfile.BadZipFile, KeyError, OSError) as exc:
        raise NotText(f"{path.name} could not be opened as a {suffix} document: {exc}") from exc


def _runs(fragment: str, tag: str) -> str:
    """The text of every <tag>…</tag> run in an XML fragment, unescaped and joined."""
    found = re.findall(rf"<{tag}(?:\s[^>]*)?>([^<]*)</{tag}>", fragment)
    return "".join(html.unescape(m) for m in found)


def _paragraphs(xml: str, para: str, run: str) -> list[str]:
    out = []
    for p in re.findall(rf"<{para}[\s>].*?</{para}>", xml, flags=re.S):
        p = re.sub(r"<w:tab/>|<w:br/>|<a:br/>", "\t", p)
        line = _runs(p, run).strip()
        if line:
            out.append(line)
    return out


def _docx(xml: str) -> str:
    return "\n".join(_paragraphs(xml, "w:p", "w:t"))


def _number(name: str) -> int:
    m = re.search(r"(\d+)\.xml$", name)
    return int(m.group(1)) if m else 0


def _pptx(names: list[str], xml) -> str:  # type: ignore[no-untyped-def]
    slides = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=_number)
    parts = []
    for name in slides:
        lines = _paragraphs(xml(name), "a:p", "a:t")
        notes = f"ppt/notesSlides/notesSlide{_number(name)}.xml"
        note_lines = _paragraphs(xml(notes), "a:p", "a:t") if notes in names else []
        block = [f"--- Slide {_number(name)} ---", *lines]
        if note_lines:
            block += ["(speaker notes)", *note_lines]
        parts.append("\n".join(block))
    return "\n\n".join(parts)


def _xlsx(names: list[str], xml) -> str:  # type: ignore[no-untyped-def]
    shared: list[str] = []
    if "xl/sharedStrings.xml" in names:
        for si in re.findall(r"<si>.*?</si>", xml("xl/sharedStrings.xml"), flags=re.S):
            shared.append(_runs(si, "t"))
    sheets = sorted(
        (n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)), key=_number
    )
    parts = []
    for name in sheets:
        rows = []
        for row in re.findall(r"<row[\s>].*?</row>", xml(name), flags=re.S):
            cells = []
            for attrs, body in re.findall(r"<c(\s[^>]*)?>(.*?)</c>", row, flags=re.S):
                value = re.search(r"<v>([^<]*)</v>", body)
                if 't="s"' in (attrs or "") and value:
                    i = int(value.group(1))
                    cells.append(shared[i] if i < len(shared) else "")
                elif 't="inlineStr"' in (attrs or ""):
                    cells.append(_runs(body, "t"))
                elif value:
                    cells.append(html.unescape(value.group(1)))
            if any(cells):
                rows.append("\t".join(cells))
        parts.append("\n".join([f"--- Sheet {_number(name)} ---", *rows]))
    return "\n\n".join(parts)


def _odf(xml: str) -> str:
    out = []
    for p in re.findall(r"<text:(?:p|h)[\s>].*?</text:(?:p|h)>", xml, flags=re.S):
        line = html.unescape(re.sub(r"<[^>]+>", "", p)).strip()
        if line:
            out.append(line)
    return "\n".join(out)
