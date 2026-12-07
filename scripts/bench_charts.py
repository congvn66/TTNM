"""Time reading chart regions with DePlot (local model) or Gemini Vision (PR #14).

Usage: .venv/bin/python scripts/bench_charts.py <pdf> deplot|gemini [max_regions]
Prints one JSON line. Gemini needs GEMINI_API_KEY in the environment.
"""
import json
import sys
import time
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
pdf, backend = Path(sys.argv[1]), sys.argv[2]
limit = int(sys.argv[3]) if len(sys.argv) > 3 else 99
sys.path.insert(0, str(repo / "services/backend/src"))

import pymupdf  # noqa: E402

from report_qa.application import docling_extraction as dx  # noqa: E402
from report_qa.application.chart_tool import chart_crop  # noqa: E402

artifact = dx.extract_docling_artifact(pdf, "bench")
regions = (artifact.get("chart_regions") or [])[:limit]
crops = []
with pymupdf.open(pdf) as doc:
    for region in regions:
        page = doc[region["page_number"] - 1]
        rect = chart_crop(page, region["bbox"])
        crops.append(page.get_pixmap(matrix=pymupdf.Matrix(2, 2), clip=rect, alpha=False).tobytes("png"))

if backend == "deplot":
    from io import BytesIO

    from PIL import Image

    from report_qa.application.deplot_reading import predict_chart

    def read(png):
        return predict_chart(Image.open(BytesIO(png)).convert("RGB"))
else:
    from report_qa.api.ai_provider import predict_chart_with_gemini as read

times, ok = [], 0
for png in crops:
    start = time.perf_counter()
    try:
        raw = read(png)
        ok += bool(str(raw).strip())
    except Exception as exc:  # noqa: BLE001
        raw = f"ERROR {type(exc).__name__}: {str(exc)[:80]}"
    times.append(round(time.perf_counter() - start, 2))

print(json.dumps({
    "pdf": pdf.name, "backend": backend, "regions_total": len(artifact.get("chart_regions") or []),
    "regions_timed": len(crops), "ok": ok, "first_s": times[0] if times else None,
    "rest_avg_s": round(sum(times[1:]) / max(1, len(times) - 1), 2) if len(times) > 1 else None, "times_s": times,
}, ensure_ascii=False))
