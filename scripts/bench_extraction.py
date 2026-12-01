"""Time each stage of a Docling reading, cold (fresh process) then warm (second run).

Usage: .venv/bin/python scripts/bench_extraction.py <pdf> accurate|fast
Prints one JSON line.
"""
import json
import sys
import time
from pathlib import Path

repo = Path(__file__).resolve().parents[1]
pdf, mode = Path(sys.argv[1]), sys.argv[2]
sys.path.insert(0, str(repo / "services/backend/src"))

t0 = time.perf_counter()
from report_qa.application import docling_extraction as dx  # noqa: E402

timings = {"import_s": round(time.perf_counter() - t0, 2)}

if mode == "fast":
    def _fast():
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
        from docling.document_converter import DocumentConverter, PdfFormatOption

        options = PdfPipelineOptions(do_ocr=False, do_table_structure=True)
        options.table_structure_options.mode = TableFormerMode.FAST
        return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})
    import functools
    dx._build_converter.cache_clear()
    dx._build_converter = functools.lru_cache(maxsize=1)(_fast)  # used when no converter is passed, so OCR still runs for scans

stage = {}
real_data, real_charts = dx._docling_data, dx.chart_candidates


def timed(name, fn):
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            stage[name] = stage.get(name, 0) + time.perf_counter() - start
    return wrapper


dx._docling_data = timed("docling_convert", real_data)
dx.chart_candidates = timed("chart_candidates", real_charts)

for run in ("cold", "warm"):
    stage.clear()
    start = time.perf_counter()
    artifact = dx.extract_docling_artifact(pdf, "bench")
    total = time.perf_counter() - start
    rest = total - sum(stage.values())
    timings[run] = {
        "total_s": round(total, 2),
        **{f"{k}_s": round(v, 2) for k, v in stage.items()},
        "rest_s": round(rest, 2),
    }

batch = artifact["evidence_batch"]
timings.update({
    "pdf": pdf.name,
    "mode": mode,
    "pages": artifact.get("page_count") or len(artifact.get("pages") or []),
    "evidences": len(batch["evidences"]),
    "chart_regions": len(artifact.get("chart_regions") or []),
})
print(json.dumps(timings, ensure_ascii=False))
