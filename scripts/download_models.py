"""Download the models SourceLens reads PDFs with into HF_HOME, so no user waits for a download.

Run once when building the server image (infra/docker/Dockerfile):

    python scripts/download_models.py            # Docling layout + table models
    python scripts/download_models.py --deplot   # also DePlot, for CHART_READER_BACKEND=deplot

Both Docling converters (text PDFs and scans) use the same layout and table
models; scanned pages are read by the Tesseract program, which has no download.
"""

from __future__ import annotations

import argparse
import time


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--deplot", action="store_true", help="also download DePlot (~1 GB)")
    args = parser.parse_args()

    from docling.datamodel.base_models import InputFormat

    from report_qa.application.docling_extraction import _converter

    start = time.perf_counter()
    _converter().initialize_pipeline(InputFormat.PDF)
    print(f"Docling models ready in {time.perf_counter() - start:.0f} s", flush=True)

    if args.deplot:
        from report_qa.application.deplot_reading import _model

        start = time.perf_counter()
        _model()
        print(f"DePlot ready in {time.perf_counter() - start:.0f} s", flush=True)


if __name__ == "__main__":
    main()
