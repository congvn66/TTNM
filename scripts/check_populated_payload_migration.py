"""Rehearse 0018 -> head on a populated, disposable localhost database.
No R2/live writes. Seeds completed sources, exact inputs and edited history.
--expect-blocked reproduces the pre-fix immutability failure; it is not a migration pass.
"""

from __future__ import annotations
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4
import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]


def seed(url):
    ids = {
        key: uuid4()
        for key in (
            "owner",
            "chat",
            "document",
            "version",
            "run",
            "region",
            "evidence",
            "source",
            "chat_evidence",
            "initial",
            "edited",
            "message",
            "answer",
            "representation",
            "xlsx_document",
            "xlsx_version",
            "xlsx_run",
            "xlsx_region",
        )
    }
    with psycopg.connect(url, row_factory=dict_row) as c:

        def q(statement, *params):
            return c.execute(statement, params)

        owner = ids["owner"]
        email = f"migration-{owner}@example.invalid"
        q(
            "INSERT INTO users(id,email,normalized_email,password_hash,display_name) VALUES(%s,%s,%s,'test-only','Payload migration QA')",
            owner,
            email,
            email,
        )
        q(
            "INSERT INTO chats(id,owner_id,title,data_revision) VALUES(%s,%s,'Migration history',1)",
            ids["chat"],
            owner,
        )
        q(
            "INSERT INTO documents(id,owner_id,title) VALUES(%s,%s,'source.pdf')",
            ids["document"],
            owner,
        )
        q(
            "INSERT INTO document_versions(id,document_id,version_no,file_name,storage_key,file_hash,byte_size,page_count,status) VALUES(%s,%s,1,'source.pdf','test-only/source.pdf',%s,1,1,'ready')",
            ids["version"],
            ids["document"],
            "a" * 64,
        )
        q(
            "INSERT INTO extraction_runs(id,document_version_id,run_no,status,extractor_name,scope,started_at) VALUES(%s,%s,1,'running','fixture','base_document',now())",
            ids["run"],
            ids["version"],
        )
        q(
            "INSERT INTO source_regions(id,extraction_run_id,region_key,page_number,bbox,region_type,extracted_text,meta) VALUES(%s,%s,'text-key',1,'[0.1,0.1,0.5,0.2]','paragraph','Original source',%s)",
            ids["region"],
            ids["run"],
            Jsonb({"evidence_key": "text-key"}),
        )
        q(
            "INSERT INTO extracted_evidences(id,extraction_run_id,source_region_id,value_kind,raw_text,semantic,data_status,extraction_method) VALUES(%s,%s,%s,'text','Original source','{}','valid','text')",
            ids["evidence"],
            ids["run"],
            ids["region"],
        )
        q(
            "INSERT INTO document_representations(id,document_version_id,extraction_run_id,representation_kind,parser_name,parser_version,options_sha256,input_sha256,status,artifact_storage_key,artifact_sha256,completed_at) VALUES(%s,%s,%s,'legacy_pdf','fixture','1',%s,%s,'ready','extractions/fixture.json',%s,now())",
            ids["representation"],
            ids["version"],
            ids["run"],
            "b" * 64,
            "a" * 64,
            "c" * 64,
        )
        q(
            "INSERT INTO source_region_bindings(source_region_id,extraction_run_id,document_version_id,representation_id,item_ref,selector,origins) VALUES(%s,%s,%s,%s,'#/texts/1','{}',%s)",
            ids["region"],
            ids["run"],
            ids["version"],
            ids["representation"],
            Jsonb(
                [{"type": "pdf_region", "page_number": 1, "bbox": [0.1, 0.1, 0.5, 0.2]}]
            ),
        )
        q(
            "UPDATE extraction_runs SET status='completed',completed_at=now() WHERE id=%s",
            ids["run"],
        )
        q(
            "INSERT INTO chat_sources(id,chat_id,document_version_id,extraction_run_id) VALUES(%s,%s,%s,%s)",
            ids["source"],
            ids["chat"],
            ids["version"],
            ids["run"],
        )
        q(
            "INSERT INTO chat_evidences(id,chat_id,chat_source_id,extracted_evidence_id,extraction_run_id) VALUES(%s,%s,%s,%s,%s)",
            ids["chat_evidence"],
            ids["chat"],
            ids["source"],
            ids["evidence"],
            ids["run"],
        )
        for identifier, number, action, value in [
            (ids["initial"], 1, "initialize", "Original source"),
            (ids["edited"], 2, "edit", "User override"),
        ]:
            q(
                "INSERT INTO evidence_revisions(id,chat_id,chat_evidence_id,revision_no,value_kind,text_value,semantic,data_status,verification_status,action,reason,created_by) VALUES(%s,%s,%s,%s,'text',%s,'{}','valid','edited',%s,'Fixture reason',%s)",
                identifier,
                ids["chat"],
                ids["chat_evidence"],
                number,
                value,
                action,
                owner,
            )
        q(
            "UPDATE chat_evidences SET current_revision_id=%s WHERE id=%s",
            ids["edited"],
            ids["chat_evidence"],
        )
        q(
            "INSERT INTO messages(id,chat_id,role,content,sequence_no,status) VALUES(%s,%s,'assistant','Answer stays unchanged',1,'completed')",
            ids["message"],
            ids["chat"],
        )
        citation = {
            "source_region_id": str(ids["region"]),
            "page": 1,
            "quote": "Original source",
            "value": "copied source",
        }
        q(
            "INSERT INTO answer_revisions(id,chat_id,message_id,revision_no,answer_status,question_context,result,answer_text,assessment,input_data_revision) VALUES(%s,%s,%s,1,'answered','{}',%s,'Answer stays unchanged',%s,1)",
            ids["answer"],
            ids["chat"],
            ids["message"],
            Jsonb(
                {
                    "answer": "Answer stays unchanged",
                    "citations": [citation],
                    "amount": "110",
                }
            ),
            Jsonb({"citations": [citation]}),
        )
        q(
            "UPDATE messages SET current_answer_revision_id=%s WHERE id=%s",
            ids["answer"],
            ids["message"],
        )
        q(
            "INSERT INTO answer_inputs(answer_revision_id,evidence_revision_id,chat_id,role,param_key) VALUES(%s,%s,%s,'context_text','source')",
            ids["answer"],
            ids["edited"],
            ids["chat"],
        )
        # Legacy XLSX metadata without source_format in meta must also be compacted.
        q(
            "INSERT INTO documents(id,owner_id,title) VALUES(%s,%s,'source.xlsx')",
            ids["xlsx_document"],
            owner,
        )
        q(
            "INSERT INTO document_versions(id,document_id,version_no,file_name,storage_key,file_hash,byte_size,status,source_format,content_type) VALUES(%s,%s,1,'source.xlsx','test-only/source.xlsx',%s,1,'ready','xlsx','application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')",
            ids["xlsx_version"],
            ids["xlsx_document"],
            "d" * 64,
        )
        q(
            "INSERT INTO extraction_runs(id,document_version_id,run_no,status,extractor_name,scope,started_at) VALUES(%s,%s,1,'running','fixture','base_document',now())",
            ids["xlsx_run"],
            ids["xlsx_version"],
        )
        q(
            "INSERT INTO source_regions(id,extraction_run_id,region_key,region_type,extracted_text,meta) VALUES(%s,%s,'cell-A1','table_cell','Legacy cell',%s)",
            ids["xlsx_region"],
            ids["xlsx_run"],
            Jsonb(
                {
                    "value": "Legacy cell",
                    "raw_value": "Legacy cell",
                    "formula": "=1",
                    "origins": [
                        {"type": "xlsx_cell", "sheet_name": "Q1", "cell": "A1"}
                    ],
                }
            ),
        )
        q(
            "UPDATE extraction_runs SET status='completed',completed_at=now() WHERE id=%s",
            ids["xlsx_run"],
        )
    return ids


def rehearse_failed_compaction(url, ids):
    """A Python/process failure after the history rewrite must roll back guards and payloads."""
    import importlib.util
    from sqlalchemy import create_engine
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    source = (
        ROOT / "services/backend/migrations/versions/0020_evidence_text_references.py"
    )
    spec = importlib.util.spec_from_file_location("isolated_payload_migration", source)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with psycopg.connect(url) as c:
        before = c.execute(
            "SELECT pg_get_functiondef('public.app_deny_revision_mutation()'::regprocedure),pg_get_functiondef('public.app_guard_extraction_payload()'::regprocedure)"
        ).fetchone()
    engine = create_engine(url.replace("postgresql://", "postgresql+psycopg://", 1))

    class InjectedCrash(RuntimeError):
        pass

    injected = False
    try:
        with engine.begin() as connection:
            operations = Operations(MigrationContext.configure(connection))

            class CrashAfterAnswerWrite:
                def get_bind(self):
                    return operations.get_bind()

                def execute(self, statement):
                    result = operations.execute(statement)
                    if str(statement).lstrip().startswith("UPDATE answer_revisions"):
                        raise InjectedCrash("after immutable answer copy compaction")
                    return result

            migration.op = CrashAfterAnswerWrite()
            connection.exec_driver_sql(
                "ALTER TABLE source_regions DROP COLUMN extracted_text"
            )
            migration.upgrade()
    except InjectedCrash:
        injected = True
    finally:
        engine.dispose()
    assert injected, "Crash checkpoint was not reached"
    with psycopg.connect(url) as c:
        after = c.execute(
            "SELECT pg_get_functiondef('public.app_deny_revision_mutation()'::regprocedure),pg_get_functiondef('public.app_guard_extraction_payload()'::regprocedure)"
        ).fetchone()
        assert before == after
        assert (
            c.execute(
                "SELECT text_value FROM evidence_revisions WHERE id=%s",
                (ids["initial"],),
            ).fetchone()[0]
            == "Original source"
        )
        assert (
            c.execute(
                "SELECT extracted_text FROM source_regions WHERE id=%s",
                (ids["region"],),
            ).fetchone()[0]
            == "Original source"
        )
    print(
        "PASS injected compaction crash rolls back source payload, history and exact immutable guards",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect-blocked", action="store_true")
    args = parser.parse_args()
    values = dict(
        l.split("=", 1)
        for l in (ROOT / "runtime/test-db.env").read_text(encoding="utf-8").splitlines()
        if "=" in l
    )
    admin_url = values["SOURCELENS_TEST_DATABASE_URL"]
    u = urlsplit(admin_url)
    assert u.hostname == "127.0.0.1" and u.path == "/sourcelens_test"
    name = "payload_migration_" + uuid4().hex
    url = admin_url.rsplit("/", 1)[0] + "/" + name

    def migrate(revision):
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                "services/backend/alembic.ini",
                "upgrade",
                revision,
            ],
            cwd=ROOT,
            env={**os.environ, "DATABASE_URL": url, "PYTHONUTF8": "1"},
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    created = False
    try:
        with psycopg.connect(admin_url, autocommit=True) as c:
            c.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        created = True
        first = migrate("0018_multiformat")
        assert first.returncode == 0, "Baseline migration failed"
        ids = seed(url)
        if not args.expect_blocked:
            rehearse_failed_compaction(url, ids)
        result = migrate("head")
        if args.expect_blocked:
            assert (
                result.returncode and "revision_rows_are_immutable" in result.stderr
            ), result.stderr[-1200:]
            with psycopg.connect(url) as c:
                assert (
                    c.execute("SELECT version_num FROM alembic_version").fetchone()[0]
                    == "0018_multiformat"
                )
            print(
                "REPRODUCED: populated 0018 -> head is blocked by immutable history; whole upgrade rolled back",
                flush=True,
            )
            return 0
        if result.returncode:
            print("FAIL populated upgrade", flush=True)
            print(result.stderr[-1600:], flush=True)
            return 1
        with psycopg.connect(url, row_factory=dict_row) as c:
            rows = c.execute(
                "SELECT id,text_value,action FROM evidence_revisions ORDER BY revision_no"
            ).fetchall()
            assert (
                len(rows) == 2
                and rows[0]["id"] == ids["initial"]
                and rows[0]["text_value"] is None
            )
            assert (
                rows[1]["id"] == ids["edited"]
                and rows[1]["text_value"] == "User override"
            )
            a = c.execute(
                "SELECT answer_text,result,assessment FROM answer_revisions WHERE id=%s",
                (ids["answer"],),
            ).fetchone()
            assert (
                a["answer_text"] == "Answer stays unchanged"
                and a["result"]["amount"] == "110"
            )
            assert "quote" not in a["assessment"]["citations"][0]
            assert (
                c.execute(
                    "SELECT evidence_revision_id FROM answer_inputs WHERE answer_revision_id=%s",
                    (ids["answer"],),
                ).fetchone()["evidence_revision_id"]
                == ids["edited"]
            )
            meta = c.execute(
                "SELECT meta FROM source_regions WHERE id=%s", (ids["xlsx_region"],)
            ).fetchone()["meta"]
            assert (
                not {"value", "raw_value", "formula"} & meta.keys() and meta["origins"]
            )
        for statement, params in [
            (
                "UPDATE evidence_revisions SET text_value='forbidden' WHERE id=%s",
                (ids["edited"],),
            ),
            (
                "UPDATE answer_revisions SET answer_text='forbidden' WHERE id=%s",
                (ids["answer"],),
            ),
            ("UPDATE source_regions SET meta='{}' WHERE id=%s", (ids["xlsx_region"],)),
        ]:
            try:
                with psycopg.connect(url) as c:
                    c.execute(statement, params)
            except psycopg.errors.RaiseException:
                pass
            else:
                raise AssertionError("Immutable guard was not restored")
        print(
            "PASS populated migration preserves edited history/exact inputs, compacts only source copies, restores immutable guards",
            flush=True,
        )
        return 0
    finally:
        if created:
            assert (
                name.startswith("payload_migration_")
                and urlsplit(url).hostname == "127.0.0.1"
            )
            with psycopg.connect(admin_url, autocommit=True) as c:
                c.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


if __name__ == "__main__":
    raise SystemExit(main())
