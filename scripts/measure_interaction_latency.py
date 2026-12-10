"""Read-only HTTP interaction latency on the named synthetic cutover account.
Login creates only a session for that mock user; no files/questions are created
or edited. Each sample preserves status/trace/numeric Server-Timing, not bodies.
"""

from __future__ import annotations
import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import statistics
import time
import httpx

ROOT = Path(__file__).resolve().parents[1]


def server_timings(header):
    result = {}
    for part in (header or "").split(","):
        name = part.strip().split(";", 1)[0]
        if name not in {"db", "dbpool", "dbcommit", "provider", "storage"}:
            continue
        duration = re.search(r"(?:^|;)dur=([0-9.]+)", part.replace(" ", ""))
        if duration:
            result[name + "_ms"] = float(duration[1])
        count = re.search(r"calls=(\d+)", part)
        if count:
            result["sql_calls"] = int(count[1])
    return result


def summary(rows):
    values = sorted(r["duration_ms"] for r in rows)
    return {
        "samples": len(values),
        "p50_ms": round(statistics.median(values), 2),
        "p95_sample_ms": values[max(0, math.ceil(len(values) * 0.95) - 1)],
        "mean_sql_calls": round(
            statistics.mean(r.get("server", {}).get("sql_calls", 0) for r in rows), 2
        ),
        "mean_sql_ms": round(
            statistics.mean(r.get("server", {}).get("db_ms", 0) for r in rows), 2
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True)
    parser.add_argument("--samples", type=int, default=7, choices=range(3, 31))
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--light", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,50}", args.label):
        raise RuntimeError("LATENCY_LABEL_INVALID")
    marker = json.loads(
        (ROOT / "runtime/cutover/live-smoke-latest.json").read_text(encoding="utf-8")
    )
    folder = ROOT / marker["folder"]
    if not folder.resolve().is_relative_to((ROOT / "runtime/cutover").resolve()):
        raise RuntimeError("LATENCY_ACCOUNT_SCOPE_INVALID")
    account = json.loads((folder / "qa-account.json").read_text(encoding="utf-8"))
    assert account["email"].startswith("qa-") and account["email"].endswith(
        "@example.invalid"
    )
    doc = json.loads((folder / "api-flow-report.json").read_text(encoding="utf-8"))[
        "documents"
    ][0]
    targets = {
        "account": "/api/v1/auth/me",
        "projects": "/api/v1/projects",
        "conversation": (
            f"/api/v1/sessions/{doc['session_id']}/messages?document_id={doc['id']}"
            if args.light
            else f"/api/v1/sessions/{doc['session_id']}"
        ),
    }
    report = {
        "at": datetime.now(timezone.utc).isoformat(),
        "label": args.label,
        "environment": "configured local API, existing synthetic live-cutover account",
        "measurement": "warm HTTP/DB connections; no browser paint or PDF raster time",
        "light": args.light,
        "samples": {},
    }
    with httpx.Client(
        base_url=f"http://127.0.0.1:{args.port}",
        timeout=45,
        headers={"Origin": "http://127.0.0.1:4173"},
    ) as client:
        auth = client.post(
            "/api/v1/auth/login",
            json={"email": account["email"], "password": account["password"]},
        )
        assert auth.status_code == 200
        for name, path in targets.items():
            rows = []
            for index in range(args.samples):
                started = time.perf_counter()
                response = client.get(path)
                rows.append(
                    {
                        "status": response.status_code,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                        "bytes": len(response.content),
                        "trace_id": response.headers.get("x-trace-id"),
                        "server": server_timings(response.headers.get("server-timing")),
                    }
                )
                if response.status_code != 200:
                    raise RuntimeError("LATENCY_HTTP_" + str(response.status_code))
            report["samples"][name] = rows
            print(
                "LATENCY " + json.dumps({"endpoint": name, **summary(rows)}), flush=True
            )
    report["summary"] = {
        name: summary(rows) for name, rows in report["samples"].items()
    }
    output = (
        ROOT
        / "runtime/latency"
        / (
            args.label
            + "-"
            + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            + ".json"
        )
    )
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("LATENCY_REPORT " + str(output.relative_to(ROOT)), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
