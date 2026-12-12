"""Read-only PDFium fallback for broken Unicode maps in immutable artifacts.

Only question context is replaced. The original PDF, extraction run and old
answer snapshots remain unchanged. PDFium calls are serialized within a process.
"""

from __future__ import annotations

from contextlib import closing
from functools import lru_cache
from pathlib import Path
from threading import RLock
import unicodedata
import re

_PDFIUM_LOCK = RLock()


def broken_text_score(text: str) -> int:
    return sum(
        char == "\ufffd"
        or (unicodedata.category(char) in {"Cc", "Co"} and char not in "\n\r\t")
        for char in text
    )


@lru_cache(maxsize=64)
def _read_page(path: str, mtime: int, size: int, page_number: int) -> str:
    import pypdfium2

    with _PDFIUM_LOCK:
        with pypdfium2.PdfDocument(path) as pdf:
            if not 1 <= page_number <= len(pdf):
                raise ValueError("PDF_PAGE_OUT_OF_RANGE")
            with closing(pdf[page_number - 1]) as page:
                with closing(page.get_textpage()) as textpage:
                    return textpage.get_text_bounded()


def repair_pdf_pages(pdf_path, pages):
    """Use an independent decoder only when text has concrete invalid characters."""
    path = Path(pdf_path).resolve()
    stat = path.stat()
    repaired = []
    result = []
    for item in pages:
        old = str(item.get("text") or "")
        page = item["page"]
        if broken_text_score(old):
            try:
                text = _read_page(str(path), stat.st_mtime_ns, stat.st_size, page)
            except (ImportError, OSError, RuntimeError, ValueError):
                text = ""
            if text.strip() and broken_text_score(text) < broken_text_score(old):
                result.append({**item, "text": text})
                repaired.append(page)
                continue
        result.append(item)
    return result, {
        "stage": "source_text",
        "decoder": "pdfium",
        "status": "repaired" if repaired else "unchanged",
        "repaired_pages": repaired,
    }


def pdfium_quote_rects(pdf_path, page_number: int, quote: str):
    """First literal match only, in PDF coordinates; no head/tail approximation."""
    import pypdfium2

    with _PDFIUM_LOCK:
        with pypdfium2.PdfDocument(str(pdf_path)) as pdf:
            if not 1 <= page_number <= len(pdf):
                return []
            with closing(pdf[page_number - 1]) as page:
                with closing(page.get_textpage()) as textpage:
                    with closing(textpage.search(quote)) as searcher:
                        hit = searcher.get_next()
                    if hit is None:
                        # PDFium literal search does not bridge every CRLF. Fold
                        # whitespace only, then translate text offsets back to
                        # internal char indices using its documented raw API.
                        # UTF-16 offsets are necessary for non-BMP characters.
                        from pypdfium2 import raw

                        text = textpage.get_text_range()
                        pieces, positions = [], []
                        for match in re.finditer(r"\S+|\s+", text):
                            piece = " " if match[0].isspace() else match[0]
                            pieces.append(piece)
                            positions.extend(
                                [match.start()]
                                if piece == " "
                                else range(match.start(), match.end())
                            )
                        needle = " ".join(quote.split())
                        start = "".join(pieces).find(needle)
                        if not needle or start < 0:
                            return []
                        first, last = (
                            positions[start],
                            positions[start + len(needle) - 1],
                        )
                        begin = raw.FPDFText_GetCharIndexFromTextIndex(
                            textpage, len(text[:first].encode("utf-16-le")) // 2
                        )
                        end = raw.FPDFText_GetCharIndexFromTextIndex(
                            textpage, len(text[:last].encode("utf-16-le")) // 2
                        )
                        if begin < 0 or end < begin:
                            return []
                        hit = (begin, end - begin + 1)
                    count = textpage.count_rects(*hit)
                    return [textpage.get_rect(index) for index in range(count)]
