"""Read-only UI/latency check against an existing test session. No uploads or AI calls.

Install: python -m pip install playwright
Usage: python scripts/check_reader_ui.py --storage-state runtime/test-browser-state.json
Keep the state file private: it contains the test account's session cookie.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit


def main() -> None:
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--storage-state", required=True, type=Path)
    parser.add_argument("--web", default="http://127.0.0.1:4173")
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--output", type=Path, default=Path("runtime/reader-ui-check"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    result: dict = {"measurements": [], "errors": [], "failed_requests": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(storage_state=str(args.storage_state), viewport={"width": 1500, "height": 950})
        page = context.new_page()
        page.on("pageerror", lambda error: result["errors"].append(str(error)))
        page.on("response", lambda response: result["failed_requests"].append({
            "path": urlsplit(response.url).path, "status": response.status,
        }) if "/api/" in response.url and response.status >= 400 else None)
        response = context.request.get(f"{args.api}/api/v1/sessions")
        if not response.ok:
            raise RuntimeError(f"Cannot read test session: HTTP {response.status}")
        reports = [doc for session in response.json()["sessions"] for doc in session["documents"]
                   if doc.get("source_format", "pdf") == "pdf" or doc.get("extraction_status") == "ready"]
        if not reports:
            raise RuntimeError("No viewable test files. Add fixtures to the test account first.")
        page.goto(args.web, wait_until="networkidle")

        def wait_content(doc: dict) -> None:
            source_format = doc.get("source_format", "pdf")
            selector = {"pdf": ".rd-page canvas[data-rendered-page]", "xlsx": ".rd-xlsx-grid"}.get(source_format, ".rd-native-paper")
            # The PDF marker is set after renderTask.promise resolves, not just canvas allocation.
            if source_format == "pdf":
                selector = ".rd-stage canvas[data-rendered-page]"
            page.locator(selector).first.wait_for(timeout=30000)

        # The report restored by the route may already be cached before first_pass.
        for phase in ("first_pass", "warm", "warm"):
            for doc in reports:
                page.get_by_role("button", name="SourceLens", exact=True).click()
                started = monotonic()
                label = doc["file_name"][:-4] if doc["file_name"].lower().endswith(".pdf") else doc["file_name"]
                page.get_by_role("button", name=label, exact=True).click()
                wait_content(doc)
                elapsed = round((monotonic() - started) * 1000)
                item = {"format": doc.get("source_format", "pdf"), "phase": phase, "render_ms": elapsed}
                result["measurements"].append(item)
                print(json.dumps(item), flush=True)
                if phase == "first_pass":
                    page.screenshot(path=str(args.output / f"{doc['id']}.png"))
        page.set_viewport_size({"width": 390, "height": 844})
        close = page.get_by_role("button", name="Ẩn thanh bên", exact=True)
        if close.is_visible():
            close.click()
        page.screenshot(path=str(args.output / "mobile.png"))
        browser.close()
    (args.output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if result["errors"] or result["failed_requests"]:
        raise SystemExit("UI check failed; see result.json")


if __name__ == "__main__":
    main()
