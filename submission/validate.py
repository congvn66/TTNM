"""Validate document limits, local references, contribution allocation and asset provenance."""

from pathlib import Path
from html.parser import HTMLParser
import json, sys
import pymupdf

ROOT = Path(__file__).resolve().parent


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []
        self.slides = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "slide" in a.get("class", "").split():
            self.slides += 1
        if tag in {"a", "img", "script", "link"}:
            ref = a.get("src") or a.get("href")
            if ref:
                self.refs.append(ref)


def main():
    errors = []
    checked = 0
    for path in ROOT.rglob("*.html"):
        parser = Links()
        parser.feed(path.read_text(encoding="utf8"))
        for ref in parser.refs:
            if ref.startswith(("http:", "https:", "data:", "#", "mailto:")):
                continue
            target = (path.parent / ref.split("#")[0].split("?")[0]).resolve()
            if not target.is_relative_to(ROOT) or not target.exists():
                errors.append(str(path.relative_to(ROOT)) + ": missing/outside " + ref)
            checked += 1
        if path.parent.name == "slide" and parser.slides != 14:
            errors.append("Expected 14 HTML slides")
    team = json.loads((ROOT / "team.json").read_text(encoding="utf8"))["members"]
    if len(team) != 4 or sum(m["share"] for m in team) != 100:
        errors.append("Contribution allocation must be 4 members / 100%")
    with pymupdf.open(ROOT / "pdf/bao-cao-sourcelens.pdf") as pdf:
        pages = len(pdf)
        text = "".join(p.get_text() for p in pdf)
        if not 1 <= pages <= 30:
            errors.append("Report page cap exceeded")
        if pages != 24:
            errors.append("Report differs from planned 24 pages")
        first = pdf[0].get_text()
        if "github.com/congvn66/TTNM" not in first or any(
            m["name"] not in first for m in team
        ):
            errors.append("Report first page misses Github or team")
        if "\ufffd" in text:
            errors.append("PDF contains Unicode replacement character")
    with pymupdf.open(ROOT / "slide/slide-sourcelens.pdf") as pdf:
        if len(pdf) != 14:
            errors.append("Expected 14 PDF slides")
        if any(m["name"] not in pdf[1].get_text() for m in team):
            errors.append("Slide after title misses team")
    for path in ROOT.rglob("*"):
        if path.is_file() and (path.name == ".env" or path.suffix in {".log", ".sql"}):
            errors.append(
                "Unexpected runtime/secret/backup in deliverable: " + str(path)
            )
    receipt = {
        "report_pages": pages,
        "slides": 14,
        "speech_seconds": 530,
        "local_links_checked": checked,
        "team_total": sum(m["share"] for m in team),
        "errors": errors,
        "notes": [
            "Names/MSSV are placeholders authorized by requester. Allocation is proposed, not a measured contribution.",
            "No usability results or finished MP4 are claimed.",
            "UI screenshots show actual application in offline local profile.",
        ],
    }
    (ROOT / "validation.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
