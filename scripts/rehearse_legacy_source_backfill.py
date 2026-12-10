"""Rehearse legacy-source backfill on the private restored PostgreSQL clone only.

No Supabase/R2 writes. Existing artifacts are read from the hash-verified audit
cache; newly projected artifacts stay under ignored runtime/cutover/staged/.
The CLI verifies the exact clone container/localhost binding before SQL writes.
"""

from __future__ import annotations
import argparse
from collections import defaultdict
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit
from uuid import UUID, uuid5

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
VERSION = "legacy-source-backfill-v1"


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")


def source_projection(row, representation_id):
    origins = row.get("origins") or [
        {"type": "pdf_region", "page": row["page_number"], "bbox": row["bbox"]}
    ]
    selector = row.get("selector") or {"type": "whole_item"}
    if selector.get("type") == "pdf_region":
        # 0018 put an origin-shaped value in selector. Preserve the binding;
        # its semantic DTO is a whole region with the original page/bbox origin.
        selector = {"type": "whole_item"}
    return {
        "schema_version": 1,
        "id": str(row["id"]),
        "document_version_id": str(row["document_version_id"]),
        "representation_id": str(representation_id),
        "item_ref": row.get("item_ref") or f"#/legacy_regions/{row['id']}",
        "kind": row["region_type"],
        "selector": selector,
        "origins": origins,
        "text": row.get("extracted_text") or "",
        "label": (row.get("meta") or {}).get("label"),
        "source_format": row["source_format"],
    }


def project_artifact(run, rows, *, base=None, selected=None, backup_sha256):
    from report_qa.application.source_contract import validate_source_region

    representation_id = run.get("representation_id") or uuid5(
        UUID(str(run["id"])), VERSION
    )
    regions = {
        str(row["id"]): source_projection(row, representation_id) for row in rows
    }
    for item in regions.values():
        validate_source_region(item)
    result = deepcopy(base) if base is not None else {}
    # Preserve uncited native/parser regions too; do not narrow the old reading
    # merely because only some regions had already been materialized in SQL.
    extras = [
        item
        for item in result.get("source_regions", [])
        if str(item.get("id")) not in regions
    ]
    result["source_regions"] = extras + list(regions.values())
    result["legacy_regions"] = regions
    result.setdefault("source_format", run["source_format"])
    result["manifest"] = {
        **(result.get("manifest") or {}),
        "legacy_source_backfill": {
            "version": VERSION,
            "backup_sha256": backup_sha256,
            "run_id": str(run["id"]),
            "document_version_id": str(run["document_version_id"]),
            "source_count": len(regions),
            "coverage": (
                "verified_existing_reading"
                if base is not None
                else "stored_regions_only"
            ),
            "original_artifact": selected,
            "original_input_hash_verification": "not_performed_by_backfill",
            "legacy_selector_adapter": "pdf_region_selector_to_whole_item_and_origin",
        },
    }
    if base is None:
        # A preservation snapshot is not a replacement for full-document OCR.
        # Keep native positions/facts available to historical citations without
        # advertising this as the active base reading.
        result["evidence_batch"] = {
            "schema_version": 2,
            "document_version_id": str(run["document_version_id"]),
            "extraction_run_id": str(run["id"]),
            "scope": run["scope"],
            "trigger": run.get("trigger"),
            "evidences": [
                {
                    "evidence_key": (row.get("meta") or {}).get("evidence_key")
                    or row["region_key"],
                    "source_region_key": row["region_key"],
                    "source_type": (
                        "chart" if run["scope"] == "on_demand_chart" else "text"
                    ),
                    "page_number": row["page_number"],
                    "bbox": row["bbox"],
                    "raw_text": row.get("raw_text"),
                    "numeric_value": row.get("raw_value"),
                    "value_kind": row.get("value_kind"),
                    "semantic": row.get("semantic") or {},
                    "data_status": row.get("data_status"),
                    "extraction_method": row.get("extraction_method"),
                    "confidence": (
                        float(row["confidence"])
                        if row.get("confidence") is not None
                        else None
                    ),
                }
                for row in rows
                if row.get("evidence_id")
            ],
            "warnings": [{"code": "LEGACY_STORED_SOURCE_SNAPSHOT"}],
        }
        (
            result["pages"],
            result["paragraphs"],
            result["evidence_contexts"],
            result["chart_regions"],
        ) = ([], [], {}, [])
    return representation_id, result


def read_snapshot(connection, run_ids):
    run_rows = connection.execute(
        """SELECT er.*,dv.source_format,dv.file_hash,dv.document_id,
         dr.id AS representation_id,dr.status AS representation_status,dr.manifest AS representation_manifest
         FROM extraction_runs er JOIN document_versions dv ON dv.id=er.document_version_id
         LEFT JOIN document_representations dr ON dr.extraction_run_id=er.id WHERE er.id=ANY(%s)""",
        (run_ids,),
    ).fetchall()
    rows = connection.execute(
        """SELECT sr.*,er.document_version_id,dv.source_format,b.item_ref,b.selector,b.origins,
         encode(sha256(convert_to(sr.extracted_text,'UTF8')),'hex') AS text_sha256,
         ee.id AS evidence_id,ee.value_kind,ee.raw_value::text,ee.raw_text,ee.semantic,ee.data_status,ee.extraction_method,ee.confidence
         FROM source_regions sr JOIN extraction_runs er ON er.id=sr.extraction_run_id
         JOIN document_versions dv ON dv.id=er.document_version_id
         LEFT JOIN source_region_bindings b ON b.source_region_id=sr.id
         LEFT JOIN extracted_evidences ee ON ee.source_region_id=sr.id
         WHERE sr.extraction_run_id=ANY(%s) ORDER BY sr.id,ee.id""",
        (run_ids,),
    ).fetchall()
    grouped = defaultdict(list)
    for row in rows:
        grouped[str(row["extraction_run_id"])].append(row)
    return run_rows, grouped


def apply_staged(connection, run, rows, representation_id, key, digest, manifest):
    # Only a known legacy placeholder, or a previously missing sidecar, may be
    # completed here. Published originals, extraction payload and revisions
    # are never rewritten. The caller has already validated the private clone.
    from psycopg.types.json import Jsonb

    existing = connection.execute(
        "SELECT * FROM document_representations WHERE extraction_run_id=%s FOR UPDATE",
        (run["id"],),
    ).fetchone()
    if existing:
        if existing["status"] == "ready":
            if (
                existing["artifact_storage_key"] != key
                or existing["artifact_sha256"] != digest
            ):
                raise RuntimeError("BACKFILL_REPRESENTATION_CONFLICT")
        else:
            if existing["status"] != "retired" or not existing["manifest"].get(
                "legacy_backfill"
            ):
                raise RuntimeError("BACKFILL_NOT_A_LEGACY_PLACEHOLDER")
            connection.execute(
                """UPDATE document_representations SET status='ready',artifact_storage_key=%s,artifact_sha256=%s,
                completed_at=coalesce(completed_at,now()),updated_at=now(),manifest=manifest || %s WHERE id=%s""",
                (
                    key,
                    digest,
                    Jsonb(
                        {
                            "legacy_source_backfill": manifest[
                                "legacy_source_backfill"
                            ],
                            "artifact_not_backfilled": False,
                        }
                    ),
                    existing["id"],
                ),
            )
    else:
        connection.execute(
            """INSERT INTO document_representations(id,document_version_id,extraction_run_id,representation_kind,
             parser_name,parser_version,options_sha256,input_sha256,generation,status,manifest,artifact_storage_key,artifact_sha256,completed_at)
             VALUES(%s,%s,%s,'legacy_pdf','legacy_source_snapshot','v1',%s,%s,%s,'ready',%s,%s,%s,now())""",
            (
                representation_id,
                run["document_version_id"],
                run["id"],
                sha256(VERSION.encode()).hexdigest(),
                run["file_hash"] if len(run["file_hash"] or "") == 64 else "0" * 64,
                run["run_no"],
                Jsonb(manifest),
                key,
                digest,
            ),
        )
    for row in {str(x["id"]): x for x in rows}.values():
        if row.get("item_ref"):
            continue  # Existing bindings are immutable, including legacy selectors.
        projection = source_projection(row, representation_id)
        connection.execute(
            """INSERT INTO source_region_bindings(source_region_id,extraction_run_id,document_version_id,
             representation_id,item_ref,selector,origins) VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (
                row["id"],
                run["id"],
                run["document_version_id"],
                representation_id,
                projection["item_ref"],
                Jsonb(projection["selector"]),
                Jsonb(projection["origins"]),
            ),
        )
    if (
        run["scope"] == "base_document"
        and manifest["legacy_source_backfill"]["coverage"]
        == "verified_existing_reading"
    ):
        connection.execute(
            """UPDATE document_versions dv SET active_representation_id=%s
            WHERE dv.id=%s AND dv.active_representation_id IS NULL AND NOT EXISTS(
             SELECT 1 FROM extraction_runs newer WHERE newer.document_version_id=dv.id AND newer.scope='base_document'
                AND newer.status='completed' AND newer.run_no>%s)""",
            (representation_id, run["document_version_id"], run["run_no"]),
        )


def recover_ready_keys(connection):
    from psycopg.types.json import Jsonb

    recovery = ROOT / "runtime/cutover/ready-hash-recovery-audit.json"
    if not recovery.exists():
        return []
    recovered = []
    for item in json.loads(recovery.read_text(encoding="utf-8")):
        row = connection.execute(
            "SELECT id,status,artifact_storage_key,artifact_sha256 FROM document_representations WHERE id=%s FOR UPDATE",
            (UUID(item["id"]),),
        ).fetchone()
        if not row or row["status"] != "ready":
            raise RuntimeError("READY_KEY_RECOVERY_RESOURCE_CHANGED")
        candidates = [
            x
            for x in item["candidates"]
            if x["key"] in item["exact_originals"]
            and x["sha256"] == row["artifact_sha256"]
        ]
        if not candidates:
            raise RuntimeError("READY_KEY_RECOVERY_HASH_NOT_PROVEN")
        chosen = sorted(candidates, key=lambda x: x["key"])[0]
        path = (
            ROOT
            / "runtime/cutover/ready-hash-candidates"
            / (sha256(chosen["key"].encode()).hexdigest() + ".json")
        )
        if sha256(path.read_bytes()).hexdigest() != row["artifact_sha256"]:
            raise RuntimeError("READY_KEY_RECOVERY_CACHED_BYTES_CHANGED")
        if row["artifact_storage_key"] == chosen["key"]:
            recovered.append(
                {"id": item["id"], "key": chosen["key"], "already_recovered": True}
            )
            continue
        if row["artifact_storage_key"] not in {x["key"] for x in item["candidates"]}:
            raise RuntimeError("READY_KEY_RECOVERY_POINTER_CHANGED")
        connection.execute(
            """UPDATE document_representations SET artifact_storage_key=%s,updated_at=now(),
             manifest=manifest || %s WHERE id=%s AND artifact_sha256=%s""",
            (
                chosen["key"],
                Jsonb(
                    {
                        "artifact_key_recovery": {
                            "version": VERSION,
                            "previous_key": row["artifact_storage_key"],
                            "proof": "exact_expected_sha256",
                        }
                    }
                ),
                row["id"],
                row["artifact_sha256"],
            ),
        )
        recovered.append(
            {"id": item["id"], "key": chosen["key"], "already_recovered": False}
        )
    return recovered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--migrate",
        action="store_true",
        help="Upgrade only the verified private clone after a clean preflight",
    )
    args = parser.parse_args()
    from dotenv import dotenv_values, load_dotenv
    import psycopg
    from psycopg.rows import dict_row
    from restore_public_backup_qa import verify_owned_container, database_summary

    values = dotenv_values(ROOT / "runtime/cutover/restore-db.env")
    url, identifier = (
        values["SOURCELENS_RESTORE_DATABASE_URL"],
        values["SOURCELENS_RESTORE_CONTAINER"],
    )
    uri, container = urlsplit(url), verify_owned_container(identifier)
    binding = container["NetworkSettings"]["Ports"]["5432/tcp"]
    if (
        uri.hostname != "127.0.0.1"
        or uri.path != "/source_restore"
        or len(binding) != 1
        or binding[0]["HostIp"] != "127.0.0.1"
        or str(uri.port) != binding[0]["HostPort"]
    ):
        raise RuntimeError("BACKFILL_PRIVATE_CLONE_REQUIRED")
    before = database_summary(identifier)
    if before["schema"] != "0018_multiformat":
        raise RuntimeError("BACKFILL_REQUIRES_SCHEMA_0018")
    load_dotenv(ROOT / ".env", override=False)
    sys.path.insert(0, str(ROOT / "services/backend/src"))
    from scripts.audit_legacy_source_backfill import compare_candidate
    from scripts import preflight_evidence_text_migration as preflight
    from report_qa.config import settings
    from report_qa.infrastructure.object_storage import build_object_storage

    report = json.loads(
        (ROOT / "runtime/cutover/legacy-source-audit.json").read_text(encoding="utf-8")
    )
    backup_reports = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in (ROOT / "runtime/cutover").glob("*.dump.restored.json")
    ]
    backup = next(x for x in backup_reports if x.get("container") == identifier)
    cached = {}
    for path in (ROOT / "runtime/cutover/source-audit-cache").glob("*.json"):
        cached[sha256(path.read_bytes()).hexdigest()] = path
    audit = {x["run_id"]: x for x in report["runs"]}
    with psycopg.connect(url, row_factory=dict_row) as connection:
        connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        runs, grouped = read_snapshot(connection, [UUID(x) for x in audit])
    staged, manifest_rows = {}, []
    folder = ROOT / "runtime/cutover/staged"
    folder.mkdir(parents=True, exist_ok=True)
    prepared = []
    for run in runs:
        rows = grouped[str(run["id"])]
        if run["status"] != "completed":
            raise RuntimeError("BACKFILL_INCOMPLETE_RUN")
        exact = sorted(
            [x for x in audit[str(run["id"])]["candidates"] if x.get("exact")],
            key=lambda x: (
                x["key"] != f"extractions/{run['document_version_id']}.json",
                x["key"],
            ),
        )
        base, selected = None, None
        if exact:
            selected = {k: exact[0][k] for k in ("key", "sha256")}
            raw = cached[selected["sha256"]].read_bytes()
            if sha256(raw).hexdigest() != selected["sha256"]:
                raise RuntimeError("BACKFILL_CANDIDATE_HASH_CHANGED")
            base = json.loads(raw)
            if compare_candidate(rows, base).get("verified") != len(rows):
                raise RuntimeError("BACKFILL_CLONE_SOURCE_DIFFERS_FROM_AUDIT")
        representation_id, artifact = project_artifact(
            run,
            rows,
            base=base,
            selected=selected,
            backup_sha256=backup["backup_sha256"],
        )
        body = encode(artifact)
        digest = sha256(body).hexdigest()
        key = f"extractions/legacy-{run['id']}-{digest}.json"
        path = folder / Path(key).name
        if path.exists() and path.read_bytes() != body:
            raise RuntimeError("BACKFILL_STAGED_FILE_CONFLICT")
        path.write_bytes(body)
        staged[key] = path
        prepared.append(
            (run, rows, representation_id, key, digest, artifact["manifest"])
        )
        manifest_rows.append(
            {
                "run_id": str(run["id"]),
                "representation_id": str(representation_id),
                "key": key,
                "sha256": digest,
                "source_count": len(artifact["source_regions"]),
                "coverage": artifact["manifest"]["legacy_source_backfill"]["coverage"],
            }
        )
    with psycopg.connect(url, row_factory=dict_row) as connection:
        connection.execute("SELECT pg_advisory_xact_lock(727,18)")
        for item in prepared:
            apply_staged(connection, *item)
        recovered = recover_ready_keys(connection)
    print(
        "BACKFILL_REHEARSAL staged sources and updated clone metadata only", flush=True
    )
    remote = build_object_storage(settings)

    class CompositeStorage:
        def head_object(self, key):
            return (
                {"size": staged[key].stat().st_size}
                if key in staged
                else remote.head_object(key)
            )

        def download_file(self, key, destination):
            if key in staged:
                destination.write_bytes(staged[key].read_bytes())
            else:
                remote.download_file(key, destination)

    preflight.settings = replace(settings, database_url=url)
    evidence_rows, region_rows = preflight._load_reference_rows()
    diagnostics = {}
    checked, failures = preflight.validate_references(
        evidence_rows, CompositeStorage(), region_rows, diagnostics=diagnostics
    )
    output = {
        "environment": "private restored clone; staged local new artifacts; existing R2 read-only",
        "before": before,
        "artifacts": manifest_rows,
        "ready_key_recoveries": recovered,
        "preflight": diagnostics,
    }
    target = ROOT / "runtime/cutover/backfill-rehearsal.json"
    target.write_text(json.dumps(output, indent=2), encoding="utf-8")
    if failures:
        return 1
    if args.migrate:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                "services/backend/alembic.ini",
                "upgrade",
                "head",
            ],
            cwd=ROOT,
            env={**os.environ, "DATABASE_URL": url, "PYTHONUTF8": "1"},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        (ROOT / "runtime/cutover/clone-migration.log").write_text(
            result.stdout + result.stderr, encoding="utf-8"
        )
        if result.returncode:
            raise RuntimeError("BACKFILL_CLONE_MIGRATION_FAILED")
        after = database_summary(identifier)
        for field in (
            "users",
            "projects",
            "chats",
            "documents",
            "document_versions",
            "extraction_runs",
            "source_regions",
            "extracted_evidences",
            "evidence_revisions",
            "answer_revisions",
            "answer_inputs",
            "evidence_revision_ids",
            "answer_revision_ids",
            "answer_inputs_hash",
            "evidence_history_hash",
        ):
            if before[field] != after[field]:
                raise RuntimeError("BACKFILL_HISTORY_OR_COUNT_CHANGED_" + field.upper())
        output["after"] = after
        target.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": "rehearsal_passed",
                "artifact_count": len(staged),
                "references_checked": checked,
                "migrated": args.migrate,
                "live_writes": False,
            }
        ),
        flush=True,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        import traceback

        (ROOT / "runtime/cutover/backfill-rehearsal.error.log").write_text(
            traceback.format_exc(), encoding="utf-8"
        )
        print(
            "BACKFILL_REHEARSAL_FAILED "
            + json.dumps(
                {
                    "type": type(exc).__name__,
                    "code": (
                        str(exc)
                        if isinstance(exc, RuntimeError)
                        else "CHECK_LOCAL_DIAGNOSTICS"
                    ),
                }
            ),
            flush=True,
        )
        raise SystemExit(1)
