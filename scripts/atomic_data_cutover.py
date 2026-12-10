"""Verified atomic 0018 -> head cutover, rehearsed with full rollback first.

Default/--rehearse: only the exact labelled private original clone is changed,
then intentionally rolled back and fingerprint-verified. --apply-live requires
that proof, a matching R2 publication receipt and unchanged live backup data.
All external storage I/O happens before the live SQL maintenance transaction.
"""

from __future__ import annotations
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import UUID, uuid5
import psycopg
from psycopg import sql
from psycopg.rows import dict_row, tuple_row
from dotenv import dotenv_values, load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.audit_cutover_fingerprints import (
    fingerprint,
    read_snapshot,
    differences,
    original_clone_url,
)

sys.path.insert(0, str(ROOT / "services/backend/src"))
from scripts.rehearse_legacy_source_backfill import (
    read_snapshot as read_source_snapshot,
    source_projection,
    VERSION,
)
from scripts.publish_backfill_artifacts import validate_staged
from scripts.preflight_evidence_text_migration import (
    _load_reference_rows,
    validate_references,
)


class RehearsalRollback(Exception):
    pass


def digest_file(path):
    return sha256(path.read_bytes()).hexdigest()


def identities():
    paths = [
        ROOT / "services/backend/migrations/env.py",
        *(ROOT / "services/backend/migrations/versions").glob("*.py"),
    ]
    migration_hash = sha256(
        b"".join(p.name.encode() + p.read_bytes() for p in sorted(paths))
    ).hexdigest()
    operators = [
        "atomic_data_cutover.py",
        "audit_cutover_fingerprints.py",
        "preflight_evidence_text_migration.py",
        "rehearse_legacy_source_backfill.py",
        "publish_backfill_artifacts.py",
    ]
    operator_hash = sha256(
        b"".join(
            name.encode() + (ROOT / "scripts" / name).read_bytes() for name in operators
        )
    ).hexdigest()
    return {
        "operator_code_sha256": operator_hash,
        "manifest_sha256": digest_file(
            ROOT / "runtime/cutover/backfill-rehearsal.json"
        ),
        "publication_sha256": digest_file(
            ROOT / "runtime/cutover/backfill-publication.json"
        ),
        "original_sha256": digest_file(
            ROOT / "runtime/cutover/cutover-original-fingerprint.json"
        ),
        "migration_code_sha256": migration_hash,
    }


def install_history_normalizer(connection):
    """Compare complete answers, excluding only documented citation payload copies."""
    connection.execute(
        """CREATE OR REPLACE FUNCTION pg_temp.cutover_source_projection(node jsonb, inside_citation boolean DEFAULT false)
      RETURNS jsonb LANGUAGE plpgsql IMMUTABLE AS $function$
      DECLARE sanitized jsonb; item record; citation_context boolean;
      BEGIN
        IF jsonb_typeof(node)='object' THEN
          citation_context := inside_citation OR node ? 'source_region_id';
          IF citation_context THEN
            node := node-ARRAY['quote','text','raw_text','source_text','excerpt','value','display_value','raw_value','formula','cached_value']::text[];
          END IF;
          sanitized := '{}'::jsonb;
          FOR item IN SELECT key,value FROM jsonb_each(node) LOOP
            sanitized := sanitized || jsonb_build_object(item.key,
              pg_temp.cutover_source_projection(item.value,citation_context OR lower(item.key)='citations'));
          END LOOP;
          RETURN sanitized;
        ELSIF jsonb_typeof(node)='array' THEN
          SELECT coalesce(jsonb_agg(pg_temp.cutover_source_projection(value,inside_citation) ORDER BY ordinal),'[]'::jsonb)
          INTO sanitized FROM jsonb_array_elements(node) WITH ORDINALITY AS entries(value,ordinal);
          RETURN sanitized;
        END IF;
        RETURN node;
      END $function$"""
    )


def history(connection):
    expressions = {
        "evidence_revisions": "CASE WHEN t.action='initialize' THEN to_jsonb(t)-'text_value' ELSE to_jsonb(t) END",
        "answer_revisions": "to_jsonb(t) || jsonb_build_object('result',pg_temp.cutover_source_projection(t.result),'assessment',pg_temp.cutover_source_projection(t.assessment))",
        "request_keys": "to_jsonb(t) || jsonb_build_object('response',pg_temp.cutover_source_projection(t.response))",
        "answer_inputs": "to_jsonb(t)",
        "extracted_evidences": "to_jsonb(t)-'raw_text'",
        "source_regions": "to_jsonb(t)-'extracted_text'-'meta' || jsonb_build_object('meta',CASE WHEN dv.source_format='xlsx' THEN t.meta-'value'-'display_value'-'raw_value'-'formula'-'cached_value' ELSE t.meta END)",
    }
    result = {}
    for table, expression in expressions.items():
        join = (
            " JOIN public.extraction_runs er ON er.id=t.extraction_run_id JOIN public.document_versions dv ON dv.id=er.document_version_id"
            if table == "source_regions"
            else ""
        )
        query = sql.SQL(
            "SELECT count(*) AS rows,encode(sha256(convert_to(coalesce(string_agg(h,'|' ORDER BY h),''),'UTF8')),'hex') AS sha256 FROM(SELECT encode(sha256(convert_to(("
            + expression
            + ")::text,'UTF8')),'hex') AS h FROM {} t"
            + join
            + ") hashes"
        ).format(sql.Identifier("public", table))
        result[table] = dict(connection.execute(query).fetchone())
    return result


def prepare(expected):
    folder = ROOT / "runtime/cutover"
    plan = json.loads((folder / "backfill-rehearsal.json").read_text(encoding="utf-8"))
    receipt = json.loads(
        (folder / "backfill-publication.json").read_text(encoding="utf-8")
    )
    if (
        plan.get("after", {}).get("schema") != "0023_archive_operations"
        or plan.get("preflight", {}).get("issue_count") != 0
    ):
        raise RuntimeError("CUTOVER_REHEARSAL_REQUIRED")
    if (
        receipt.get("status") != "verified"
        or receipt.get("failures")
        or receipt["rehearsal_sha256"]
        != digest_file(folder / "backfill-rehearsal.json")
    ):
        raise RuntimeError("CUTOVER_VERIFIED_PUBLICATION_REQUIRED")
    verified = {
        (row["key"], row["sha256"])
        for row in receipt["artifacts"]
        if row["status"] == "verified"
    }
    descriptors = plan["artifacts"]
    run_ids = [UUID(x["run_id"]) for x in descriptors]
    with psycopg.connect(original_clone_url(), row_factory=dict_row) as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        if fingerprint(c) != expected:
            raise RuntimeError("CUTOVER_ORIGINAL_CLONE_CHANGED")
        runs, regions = read_source_snapshot(c, run_ids)
        by_id = {str(row["id"]): row for row in runs}
        ready_proof = json.loads(
            (folder / "ready-hash-recovery-audit.json").read_text(encoding="utf-8")
        )
        ready_rows = c.execute(
            "SELECT id,artifact_storage_key,artifact_sha256 FROM public.document_representations WHERE id=ANY(%s)",
            ([UUID(x["id"]) for x in ready_proof],),
        ).fetchall()
    existing, new, bindings, active = [], [], {}, []
    for row in descriptors:
        if (row["key"], row["sha256"]) not in verified:
            raise RuntimeError("CUTOVER_ARTIFACT_NOT_VERIFIED")
        path = validate_staged(row, folder / "staged")
        artifact = json.loads(path.read_bytes())
        run = by_id[row["run_id"]]
        representation = run["representation_id"] or uuid5(run["id"], VERSION)
        if (
            str(representation) != row["representation_id"]
            or run["status"] != "completed"
        ):
            raise RuntimeError("CUTOVER_SOURCE_IDENTITY_CHANGED")
        source_rows = regions[row["run_id"]]
        for source in {str(x["id"]): x for x in source_rows}.values():
            projection = source_projection(source, representation)
            if artifact["legacy_regions"].get(str(source["id"])) != projection:
                raise RuntimeError("CUTOVER_PROJECTED_SOURCE_CHANGED")
            if not source.get("item_ref"):
                bindings[str(source["id"])] = {
                    "source_region_id": str(source["id"]),
                    "extraction_run_id": str(run["id"]),
                    "document_version_id": str(run["document_version_id"]),
                    "representation_id": str(representation),
                    "item_ref": projection["item_ref"],
                    "selector": projection["selector"],
                    "origins": projection["origins"],
                }
        manifest = artifact["manifest"]["legacy_source_backfill"]
        item = {
            "id": str(representation),
            "document_version_id": str(run["document_version_id"]),
            "extraction_run_id": str(run["id"]),
            "key": row["key"],
            "sha256": row["sha256"],
            "run_no": run["run_no"],
            "input_sha256": run["file_hash"],
            "options_sha256": sha256(VERSION.encode()).hexdigest(),
            "manifest": {
                "legacy_source_backfill": manifest,
                "artifact_not_backfilled": False,
            },
        }
        if run["representation_id"]:
            if run["representation_status"] != "retired" or not run[
                "representation_manifest"
            ].get("legacy_backfill"):
                raise RuntimeError("CUTOVER_PLACEHOLDER_CHANGED")
            existing.append(item)
        else:
            new.append(item)
        if (
            run["scope"] == "base_document"
            and row["coverage"] == "verified_existing_reading"
        ):
            active.append(item)
    recoveries = []
    for row in ready_rows:
        evidence = next(x for x in ready_proof if x["id"] == str(row["id"]))
        choices = [
            x
            for x in evidence["candidates"]
            if x["key"] in evidence["exact_originals"]
            and x["sha256"] == row["artifact_sha256"]
        ]
        if not choices:
            raise RuntimeError("CUTOVER_READY_HASH_NOT_PROVEN")
        chosen = sorted(choices, key=lambda x: x["key"])[0]
        cache = (
            folder
            / "ready-hash-candidates"
            / (sha256(chosen["key"].encode()).hexdigest() + ".json")
        )
        if digest_file(cache) != row["artifact_sha256"]:
            raise RuntimeError("CUTOVER_READY_ARTIFACT_CHANGED")
        recoveries.append(
            {
                "id": str(row["id"]),
                "old_key": row["artifact_storage_key"],
                "new_key": chosen["key"],
                "sha256": row["artifact_sha256"],
            }
        )
    return {
        "existing": existing,
        "new": new,
        "bindings": list(bindings.values()),
        "active": active,
        "recoveries": recoveries,
    }


def apply_metadata(c, prepared):
    def encoded(name):
        return (json.dumps(prepared[name], separators=(",", ":")),)

    result = c.execute(
        """UPDATE public.document_representations dr SET status='ready',artifact_storage_key=x.key,artifact_sha256=x.sha256,
        completed_at=coalesce(dr.completed_at,now()),updated_at=now(),manifest=dr.manifest || x.manifest
        FROM jsonb_to_recordset(%s::jsonb) AS x(id uuid,document_version_id uuid,extraction_run_id uuid,key text,sha256 text,manifest jsonb)
        WHERE dr.id=x.id AND dr.document_version_id=x.document_version_id AND dr.extraction_run_id=x.extraction_run_id
          AND dr.status='retired' AND dr.manifest->>'legacy_backfill'='true'""",
        encoded("existing"),
    )
    if result.rowcount != len(prepared["existing"]):
        raise RuntimeError("CUTOVER_PLACEHOLDER_CAS_FAILED")
    c.execute(
        """INSERT INTO public.document_representations(id,document_version_id,extraction_run_id,representation_kind,parser_name,parser_version,
        options_sha256,input_sha256,generation,status,manifest,artifact_storage_key,artifact_sha256,completed_at)
        SELECT x.id,x.document_version_id,x.extraction_run_id,'legacy_pdf','legacy_source_snapshot','v1',x.options_sha256,x.input_sha256,x.run_no,'ready',x.manifest,x.key,x.sha256,now()
        FROM jsonb_to_recordset(%s::jsonb) AS x(id uuid,document_version_id uuid,extraction_run_id uuid,options_sha256 text,input_sha256 text,run_no integer,manifest jsonb,key text,sha256 text)""",
        encoded("new"),
    )
    c.execute(
        """INSERT INTO public.source_region_bindings(source_region_id,extraction_run_id,document_version_id,representation_id,item_ref,selector,origins)
        SELECT x.source_region_id,x.extraction_run_id,x.document_version_id,x.representation_id,x.item_ref,x.selector,x.origins
        FROM jsonb_to_recordset(%s::jsonb) AS x(source_region_id uuid,extraction_run_id uuid,document_version_id uuid,representation_id uuid,item_ref text,selector jsonb,origins jsonb)""",
        encoded("bindings"),
    )
    c.execute(
        """UPDATE public.document_versions dv SET active_representation_id=x.id
        FROM jsonb_to_recordset(%s::jsonb) AS x(id uuid,document_version_id uuid,run_no integer)
        WHERE dv.id=x.document_version_id AND dv.active_representation_id IS NULL AND NOT EXISTS(
          SELECT 1 FROM public.extraction_runs newer WHERE newer.document_version_id=dv.id AND newer.scope='base_document' AND newer.status='completed' AND newer.run_no>x.run_no)""",
        encoded("active"),
    )
    result = c.execute(
        """UPDATE public.document_representations dr SET artifact_storage_key=x.new_key,updated_at=now(),
        manifest=dr.manifest || jsonb_build_object('artifact_key_recovery',jsonb_build_object('version','legacy-source-backfill-v1','previous_key',x.old_key,'proof','exact_expected_sha256'))
        FROM jsonb_to_recordset(%s::jsonb) AS x(id uuid,old_key text,new_key text,sha256 text)
        WHERE dr.id=x.id AND dr.status='ready' AND dr.artifact_storage_key=x.old_key AND dr.artifact_sha256=x.sha256""",
        encoded("recoveries"),
    )
    if result.rowcount != len(prepared["recoveries"]):
        raise RuntimeError("CUTOVER_READY_POINTER_CAS_FAILED")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rehearse", action="store_true")
    mode.add_argument("--apply-live", action="store_true")
    args = parser.parse_args()
    folder = ROOT / "runtime/cutover"
    expected = json.loads(
        (folder / "cutover-original-fingerprint.json").read_text(encoding="utf-8")
    )
    if expected["schema_revisions"] != ["0018_multiformat"] or expected["active_jobs"]:
        raise RuntimeError("CUTOVER_INVALID_ORIGINAL_SNAPSHOT")
    source = dotenv_values(ROOT / ".env")
    live_url = source["DATABASE_URL"].replace(
        "postgresql+psycopg://", "postgresql://", 1
    )
    live_uri = urlsplit(live_url)
    if (
        not (live_uri.hostname or "").endswith((".supabase.co", ".pooler.supabase.com"))
        or live_uri.path != "/postgres"
    ):
        raise RuntimeError("CUTOVER_CONFIGURED_SUPABASE_REQUIRED")
    target_identity = sha256(
        str(
            (live_uri.hostname, live_uri.port, live_uri.path, live_uri.username)
        ).encode()
    ).hexdigest()
    inputs = identities()
    inputs["live_target_sha256"] = target_identity
    proof_path = folder / "atomic-cutover-rehearsal.json"
    if args.apply_live:
        proof = json.loads(proof_path.read_text(encoding="utf-8"))
        if proof.get("status") != "rollback_verified" or proof.get("inputs") != inputs:
            raise RuntimeError("CUTOVER_ATOMIC_REHEARSAL_REQUIRED")
    print(
        "ATOMIC_CUTOVER_PROGRESS "
        + json.dumps(
            {"stage": "prepare", "target": "live" if args.apply_live else "clone"}
        ),
        flush=True,
    )
    prepared = prepare(expected)
    print(
        "ATOMIC_CUTOVER_PROGRESS "
        + json.dumps(
            {
                "stage": "metadata_prepared",
                "representations": len(prepared["existing"]) + len(prepared["new"]),
                "bindings": len(prepared["bindings"]),
            }
        ),
        flush=True,
    )
    load_dotenv(ROOT / ".env", override=False)
    from report_qa.config import Settings
    from report_qa.infrastructure.object_storage import build_object_storage

    storage = build_object_storage(Settings.from_env())
    if storage.backend != "r2":
        raise RuntimeError("CUTOVER_R2_REQUIRED")
    url = live_url if args.apply_live else original_clone_url()
    engine = create_engine(
        "postgresql+psycopg://" + url.split("://", 1)[1],
        poolclass=NullPool,
        connect_args={"connect_timeout": 10, "prepare_threshold": None},
    )
    report = {
        "started_at": datetime.now(timezone.utc).isoformat(),
        "target": (
            "live Supabase" if args.apply_live else "private clone, rollback only"
        ),
        "inputs": inputs,
    }
    try:
        with engine.begin() as connection:
            raw = connection.connection.driver_connection
            factory = raw.row_factory
            raw.row_factory = dict_row
            raw.execute("SET LOCAL lock_timeout='15s'")
            raw.execute("SELECT pg_advisory_xact_lock(727,23)")
            table_list = sql.SQL(",").join(
                sql.Identifier("public", name) for name in expected["tables"]
            )
            raw.execute(
                sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(table_list)
            )
            actual = fingerprint(raw)
            if differences(expected, actual):
                raise RuntimeError("CUTOVER_LIVE_DATA_OR_SCHEMA_CHANGED")
            install_history_normalizer(raw)
            before = history(raw)
            report["before_history"] = before
            apply_metadata(raw, prepared)
            if not args.apply_live:
                # Storage verification holds only clone locks. Its successful
                # receipt proves all source bytes before the live freeze.
                evidence_rows, region_rows = _load_reference_rows(connection=raw)

                def progress(stage, **counts):
                    print(
                        "ATOMIC_CUTOVER_PROGRESS "
                        + json.dumps({"stage": stage, **counts}),
                        flush=True,
                    )

                diagnostics = {}
                checked, failures = validate_references(
                    evidence_rows,
                    storage,
                    region_rows,
                    diagnostics=diagnostics,
                    progress=progress,
                )
                report["preflight"] = diagnostics
                (folder / "atomic-cutover-last-preflight.json").write_text(
                    json.dumps(diagnostics, indent=2), encoding="utf-8"
                )
                if failures:
                    raise RuntimeError("CUTOVER_PREFLIGHT_FAILED")
            raw.row_factory = factory
            config = Config(str(ROOT / "services/backend/alembic.ini"))
            config.set_main_option(
                "script_location", str(ROOT / "services/backend/migrations")
            )
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            raw.row_factory = dict_row
            after = history(raw)
            report["after_history"] = after
            if after != before:
                raise RuntimeError("CUTOVER_HISTORY_CHANGED")
            row = raw.execute(
                "SELECT version_num FROM public.alembic_version"
            ).fetchone()
            if row["version_num"] != "0023_archive_operations":
                raise RuntimeError("CUTOVER_WRONG_FINAL_REVISION")
            # Tables outside the planned source compaction must remain byte-equivalent.
            after_state = fingerprint(raw)
            mutable = {
                "alembic_version",
                "answer_revisions",
                "chart_read_cache",
                "document_representations",
                "document_versions",
                "evidence_revisions",
                "extracted_evidences",
                "extraction_runs",
                "request_keys",
                "source_region_bindings",
                "source_regions",
            }
            for name, prior in expected["tables"].items():
                if name not in mutable and after_state["tables"].get(name) != prior:
                    raise RuntimeError(
                        "CUTOVER_UNEXPECTED_TABLE_CHANGE_" + name.upper()
                    )
            report["after_schema"] = after_state["schema_revisions"]
            report["source_counts"] = {
                name: after_state["tables"][name]["rows"]
                for name in (
                    "source_regions",
                    "extracted_evidences",
                    "evidence_revisions",
                    "answer_revisions",
                    "answer_inputs",
                    "source_region_bindings",
                    "document_representations",
                )
            }
            raw.row_factory = factory
            if not args.apply_live:
                raise RehearsalRollback()
    except RehearsalRollback:
        if differences(expected, read_snapshot(original_clone_url())):
            raise RuntimeError("CUTOVER_REHEARSAL_ROLLBACK_FAILED")
        report["status"] = "rollback_verified"
    else:
        report["status"] = "committed"
    finally:
        engine.dispose()
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    output = folder / (
        "atomic-cutover-live.json"
        if args.apply_live
        else "atomic-cutover-rehearsal.json"
    )
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "status": report["status"],
                "target": report["target"],
                "after_schema": report["after_schema"],
                "source_counts": report["source_counts"],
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

        (ROOT / "runtime/cutover/atomic-cutover.error.log").write_text(
            traceback.format_exc(), encoding="utf-8"
        )
        print(
            "ATOMIC_CUTOVER_FAILED "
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
