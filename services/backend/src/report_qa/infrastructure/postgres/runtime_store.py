"""Runtime catalog adapter for the PostgreSQL persistence cutover.

The HTTP API still exposes the small dictionary-shaped MVP contract.  This
adapter keeps that contract at the edge while making PostgreSQL the source of
truth for sessions/chats, document metadata, extraction/evidence revisions,
messages, answer snapshots and idempotency responses.

Original bytes and extraction artifacts live behind the configured object-storage
adapter. PostgreSQL records immutable keys/locators and small revision snapshots;
local processing copies are disposable caches, not another source of truth.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any, Callable
from uuid import UUID, uuid4, uuid5

from .revision_store import PostgresRevisionStore, citation_references, strip_source_citation_payload
from .message_projection import project_messages
from .archive_store import ArchiveError, archive_resource
from .owner_transaction import lock_owner
from .guest_quota import enforce_new_document_quota
from report_qa.config import DEFAULT_PROJECT_NAMES


RUNTIME_NAMESPACE = UUID("00000000-0000-0000-0000-000000000001")


class PostgresRuntimeStore(PostgresRevisionStore):
    """Bridge the legacy dictionary API to the normalized revision graph."""

    # How long a save may wait, e.g. for another worker saving the same chat.
    # Workers set it longer than the database default (2 min on Supabase): a
    # finished reading must wait its turn, not fail and be read again.
    save_statement_timeout: str | None = None

    def __init__(self, database_url: str, owner_id: str | UUID, *, extraction_root: Path | None = None) -> None:
        super().__init__(database_url)
        self.owner_id = UUID(str(owner_id))
        self.extraction_root = extraction_root

    @staticmethod
    def _uuid(value: str | UUID) -> UUID:
        return value if isinstance(value, UUID) else UUID(str(value))

    @staticmethod
    def _owner_matches(session_owner: str | UUID | None, owner_id: str | UUID) -> bool:
        """Compare catalog values safely across JSON-string and UUID forms."""
        return str(session_owner) == str(owner_id)

    @staticmethod
    def _iso(value: Any) -> str:
        if isinstance(value, datetime):
            return value.astimezone(timezone.utc).isoformat()
        return str(value) if value is not None else datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _json_obj(value: Any) -> dict[str, Any]:
        return dict(value) if isinstance(value, dict) else {}

    @staticmethod
    def _number(value: Any) -> str | None:
        return None if value is None else str(value)

    @staticmethod
    def _document_version_id(document_id: UUID, record: dict[str, Any]) -> UUID:
        value = record.get("version_id")
        return UUID(str(value)) if value else uuid5(document_id, "version-1")

    @staticmethod
    def _run_id(version_id: UUID) -> UUID:
        return uuid5(version_id, "extraction-run-1")

    @staticmethod
    def _extraction_state(item: dict[str, Any]) -> tuple[str, str | None]:
        """The document's reading status and error code as the API shows them.

        A reading still queued or running with no live job will never finish:
        its job failed, its lease ran out with no tries left, or it was lost
        in a crash. It is shown as failed, so the reader can offer "Thử lại".
        A failed attempt whose job is queued for another try is shown queued.
        """
        run_status = item.get("extraction_status")
        status = "ready" if run_status == "completed" else "processing" if run_status == "running" else run_status or ("ready" if item.get("version_status") == "ready" else "queued")
        live = item.get("extraction_job_live", True)
        if status in {"queued", "processing"} and not live:
            return "failed", item.get("extraction_error") or "EXTRACTION_STOPPED"
        if status == "failed" and item.get("extraction_job_live") is True:
            return "queued", None
        return status, item.get("extraction_error")

    def load_catalog(self) -> dict[str, Any]:
        # One connection for both queries: each new one costs ~0.4 s to Supabase, and the list is polled.
        with self.transaction():
            return self._load_catalog()

    @staticmethod
    def _reading_metadata(item: dict[str, Any]) -> dict[str, Any]:
        key = item.get("artifact_storage_key")
        return {
            "extraction_name": Path(key).name if key else f"{item['version_id']}.json",
            "representation_id": str(item["representation_id"]) if item.get("representation_id") else None,
            "extraction_sha256": item.get("artifact_sha256"),
        }

    def _load_catalog(self) -> dict[str, Any]:
        rows = self._execute(
            """SELECT id,project_id,title,created_at,updated_at,data_revision
                 FROM chats
                WHERE owner_id=%s AND deleted_at IS NULL
                ORDER BY updated_at DESC""",
            (self.owner_id,),
        )
        sessions: dict[str, Any] = {}
        for row in rows:
            sessions[str(row["id"])] = {
                "id": str(row["id"]),
                "project_id": str(row["project_id"]) if row.get("project_id") else None,
                "owner_id": str(self.owner_id),
                "title": row["title"],
                "created_at": self._iso(row["created_at"]),
                "updated_at": self._iso(row["updated_at"]),
                "data_revision": int(row["data_revision"] or 0),
                "documents": [],
                "messages": [],
                "request_keys": {},
            }
        if not sessions:
            return {"sessions": sessions}
        session_ids = [UUID(identifier) for identifier in sessions]
        document_rows = self._execute(
            """SELECT cd.chat_id, d.id AS document_id, d.created_at AS document_created_at,
                      library.project_id AS library_project_id,library.folder_id AS library_folder_id,library.version AS library_version,
                      dv.id AS version_id,
                      dv.file_name, dv.storage_key, dv.file_hash, dv.byte_size,dv.content_type,dv.source_format,
                      dv.page_count, dv.status AS version_status,
                      dr.id AS representation_id,dr.artifact_storage_key,dr.artifact_sha256,
                      er.status AS extraction_status, er.error_code AS extraction_error,
                      (SELECT count(*) FROM extracted_evidences ee
                        WHERE ee.extraction_run_id=er.id) AS evidence_count,
                      EXISTS (SELECT 1 FROM jobs j WHERE j.kind='extract_document' AND j.status IN ('queued','running') AND j.payload->>'document_id' = d.id::text) AS extraction_job_live
                 FROM chat_documents cd
                 JOIN chats c ON c.id=cd.chat_id
                 JOIN document_versions dv ON dv.id=cd.document_version_id
                 JOIN documents d ON d.id=dv.document_id
                 LEFT JOIN document_representations dr ON dr.id=dv.active_representation_id
                 LEFT JOIN LATERAL (
                     SELECT project_id,folder_id,version FROM project_documents
                      WHERE document_id=d.id AND owner_id=d.owner_id
                      ORDER BY (project_id=c.project_id) DESC, added_at DESC LIMIT 1
                 ) library ON TRUE
                 LEFT JOIN LATERAL (
                     SELECT status,error_code,id FROM extraction_runs
                      WHERE document_version_id=dv.id AND scope='base_document'
                      ORDER BY run_no DESC LIMIT 1
                 ) er ON TRUE
                WHERE cd.chat_id = ANY(%s) AND d.deleted_at IS NULL
                ORDER BY cd.updated_at DESC""",
            (session_ids,),
        )
        for item in document_rows:
            session = sessions.get(str(item["chat_id"]))
            if session is None:
                continue
            session["documents"].append(
                {
                    "id": str(item["document_id"]),
                    "project_id": str(item["library_project_id"]) if item.get("library_project_id") else None,
                    "folder_id": str(item["library_folder_id"]) if item.get("library_folder_id") else None,
                    "library_version": int(item.get("library_version") or 1),
                    "version_id": str(item["version_id"]),
                    "file_name": item["file_name"],
                    "byte_size": int(item["byte_size"]),
                    "sha256": item["file_hash"],
                    "status": "stored",
                    "created_at": self._iso(item["document_created_at"]),
                    "storage_name": item["storage_key"],
                    "content_type": item["content_type"],
                    "source_format": item["source_format"],
                    **self._reading_metadata(item),
                    "page_count": item["page_count"],
                    "numeric_evidence_count": int(item["evidence_count"] or 0),
                }
            )
            session["documents"][-1]["extraction_status"], session["documents"][-1]["extraction_error"] = self._extraction_state(item)
        return {"sessions": sessions}

    def load_session(self, chat_id: UUID | str, *, row: dict[str, Any] | None = None) -> dict[str, Any] | None:
        # One connection for all of its queries: a new one per query costs ~0.4 s each to Supabase.
        with self.transaction():
            return self._load_session(chat_id, row=row)

    def load_document_metadata(self, chat_id: UUID | str, document_id: UUID | str) -> dict[str, Any] | None:
        """Load one owner-authorized document without hydrating chat history/evidence."""
        with self.transaction():
            rows = self._execute(
                """SELECT d.id AS document_id, d.created_at,
                          library.project_id AS library_project_id,library.folder_id AS library_folder_id,library.version AS library_version,
                          dv.id AS version_id, dv.file_name, dv.storage_key,
                          dv.content_type, dv.source_format, dv.file_hash,
                          dv.byte_size, dv.status AS version_status, dv.page_count,
                          dr.id AS representation_id,dr.artifact_storage_key,dr.artifact_sha256,
                          er.id AS extraction_run_id, er.status AS extraction_status,
                          er.error_code AS extraction_error,
                          (SELECT count(*) FROM extracted_evidences ee WHERE ee.extraction_run_id=er.id) AS evidence_count,
                          EXISTS (SELECT 1 FROM jobs j WHERE j.kind='extract_document'
                                   AND j.status IN ('queued','running')
                                   AND j.payload->>'document_id'=d.id::text) AS extraction_job_live
                     FROM chats c
                     JOIN chat_documents cd ON cd.chat_id=c.id
                     JOIN document_versions dv ON dv.id=cd.document_version_id
                     JOIN documents d ON d.id=dv.document_id AND d.owner_id=c.owner_id
                     LEFT JOIN document_representations dr ON dr.id=dv.active_representation_id
                     LEFT JOIN LATERAL (
                         SELECT project_id,folder_id,version FROM project_documents
                          WHERE document_id=d.id AND owner_id=d.owner_id
                          ORDER BY (project_id=c.project_id) DESC, added_at DESC LIMIT 1
                     ) library ON TRUE
                     LEFT JOIN LATERAL (
                         SELECT id,status,error_code FROM extraction_runs
                          WHERE document_version_id=dv.id AND scope='base_document'
                          ORDER BY run_no DESC LIMIT 1
                     ) er ON TRUE
                    WHERE c.id=%s AND c.owner_id=%s AND c.deleted_at IS NULL
                      AND d.id=%s AND d.deleted_at IS NULL
                    ORDER BY dv.version_no DESC LIMIT 1""",
                (self._uuid(chat_id), self.owner_id, self._uuid(document_id)),
            )
            if not rows:
                return None
            item = rows[0]
            status, error = self._extraction_state(item)
            version_id = item["version_id"]
            return {
                "id": str(item["document_id"]),
                "project_id": str(item["library_project_id"]) if item.get("library_project_id") else None,
                "folder_id": str(item["library_folder_id"]) if item.get("library_folder_id") else None,
                "library_version": int(item.get("library_version") or 1),
                "version_id": str(version_id),
                "file_name": item["file_name"],
                "byte_size": int(item["byte_size"]),
                "sha256": item["file_hash"],
                "status": "stored",
                "created_at": self._iso(item.get("created_at")),
                "storage_name": item["storage_key"],
                "content_type": item["content_type"],
                "source_format": item["source_format"],
                **self._reading_metadata(item),
                "extraction_status": status,
                "page_count": item["page_count"],
                "numeric_evidence_count": int(item["evidence_count"] or 0),
                "extraction_error": error,
            }

    def _load_session(self, chat_id: UUID | str, *, row: dict[str, Any] | None = None) -> dict[str, Any] | None:
        chat_uuid = self._uuid(chat_id)
        if row is None:
            rows = self._execute(
                """SELECT id,project_id,title,created_at,updated_at,data_revision
                     FROM chats WHERE id=%s AND owner_id=%s AND deleted_at IS NULL""",
                (chat_uuid, self.owner_id),
            )
            if not rows:
                return None
            row = rows[0]
        session: dict[str, Any] = {
            "id": str(row["id"]),
            "project_id": str(row["project_id"]) if row.get("project_id") else None,
            "owner_id": str(self.owner_id),
            "title": row["title"],
            "created_at": self._iso(row["created_at"]),
            "updated_at": self._iso(row["updated_at"]),
            "data_revision": int(row["data_revision"] or 0),
            "documents": [],
            "messages": [],
            "request_keys": {},
        }
        document_rows = self._execute(
            """SELECT DISTINCT ON (d.id)
                        d.id AS document_id, d.title, d.created_at,
                        library.project_id AS library_project_id,library.folder_id AS library_folder_id,library.version AS library_version,
                        dv.id AS version_id, dv.file_name, dv.storage_key,dv.content_type,dv.source_format,
                        dv.file_hash, dv.byte_size, dv.status AS version_status,
                        dv.page_count, er.id AS extraction_run_id,
                        dr.id AS representation_id,dr.artifact_storage_key,dr.artifact_sha256,
                        er.status AS extraction_status, er.error_code AS extraction_error,
                        (SELECT count(*) FROM extracted_evidences ee WHERE ee.extraction_run_id=er.id) AS evidence_count,
                        EXISTS (SELECT 1 FROM jobs j WHERE j.kind='extract_document' AND j.status IN ('queued','running') AND j.payload->>'document_id' = d.id::text) AS extraction_job_live
                   FROM chat_documents cd
                   JOIN chats c ON c.id=cd.chat_id
                   JOIN document_versions dv ON dv.id=cd.document_version_id
                   JOIN documents d ON d.id=dv.document_id
                   LEFT JOIN document_representations dr ON dr.id=dv.active_representation_id
                   LEFT JOIN LATERAL (
                       SELECT project_id,folder_id,version FROM project_documents
                        WHERE document_id=d.id AND owner_id=d.owner_id
                        ORDER BY (project_id=c.project_id) DESC, added_at DESC LIMIT 1
                   ) library ON TRUE
                   LEFT JOIN LATERAL (
                       SELECT id,status,error_code FROM extraction_runs
                        WHERE document_version_id=dv.id AND scope='base_document'
                        ORDER BY run_no DESC LIMIT 1
                   ) er ON TRUE
                  WHERE cd.chat_id=%s AND d.deleted_at IS NULL
                  ORDER BY d.id, dv.version_no DESC""",
            (chat_uuid,),
        )
        evidence_states = self._load_evidence_states(chat_uuid)
        version_ids = [self._uuid(item["version_id"]) for item in document_rows]
        chart_extractions = self._load_chart_extractions_for_versions(chat_uuid, version_ids)
        for item in document_rows:
            version_id = item["version_id"]
            document_id = item["document_id"]
            extraction_status, extraction_error = self._extraction_state(item)
            extraction_name = self._reading_metadata(item)["extraction_name"]
            document = {
                "id": str(document_id),
                "project_id": str(item["library_project_id"]) if item.get("library_project_id") else None,
                "folder_id": str(item["library_folder_id"]) if item.get("library_folder_id") else None,
                "library_version": int(item.get("library_version") or 1),
                "version_id": str(version_id),
                "file_name": item["file_name"],
                "byte_size": int(item["byte_size"]),
                "sha256": item["file_hash"],
                "status": "stored",
                "created_at": self._iso(item.get("created_at")),
                "storage_name": item["storage_key"],
                "content_type": item["content_type"],
                "source_format": item["source_format"],
                **self._reading_metadata(item),
                "extraction_status": extraction_status,
                "page_count": item["page_count"],
                "numeric_evidence_count": int(item["evidence_count"] or 0),
                "extraction_error": extraction_error,
            }
            document["evidence_state"] = evidence_states.get(str(document_id), {"data_revision": 0, "items": {}, "event_count": 0})
            document["chart_extractions"] = chart_extractions.get(str(version_id), [])
            session["documents"].append(document)

        message_rows = self._execute(
            """SELECT id,role,content,reply_to_message_id,sequence_no,status,
                        needs_update,created_at,updated_at,current_answer_revision_id
                   FROM messages WHERE chat_id=%s ORDER BY sequence_no""",
            (chat_uuid,),
        )
        answer_revision_ids = [
            self._uuid(item["current_answer_revision_id"])
            for item in message_rows
            if item["role"] == "assistant" and item.get("current_answer_revision_id")
        ]
        revision_rows = self._execute(
            """SELECT id,revision_no,answer_status,question_context,operation,
                        result,answer_text,assessment,input_data_revision,created_at
                   FROM answer_revisions
                  WHERE id = ANY(%s::uuid[]) AND chat_id=%s""",
            (answer_revision_ids, chat_uuid),
        ) if answer_revision_ids else []
        session["messages"] = project_messages(message_rows,revision_rows)
        request_rows = self._execute(
            """SELECT route,key,request_hash,response FROM request_keys
                WHERE owner_id=%s AND expires_at > now()""",
            (self.owner_id,),
        )
        for item in request_rows:
            session["request_keys"][item["key"]] = {
                "request_hash": item["request_hash"],
                "response": item["response"],
                "created_at": self._iso(item.get("created_at")),
                "route": item["route"],
            }
        return session

    def _load_chart_extractions(self, chat_id: UUID, version_id: UUID) -> list[dict[str, Any]]:
        """Compatibility wrapper for callers that load one document version."""
        return self._load_chart_extractions_for_versions(chat_id, [version_id]).get(str(version_id), [])

    def _load_chart_extractions_for_versions(self, chat_id: UUID, version_ids: list[UUID]) -> dict[str, list[dict[str, Any]]]:
        """Load chart reads for all documents in a chat in two bounded queries."""
        if not version_ids:
            return {}
        rows = self._execute(
            """SELECT er.document_version_id, er.config->'chart_record' AS chart_record
                 FROM extraction_runs er
                 JOIN chat_sources cs ON cs.extraction_run_id=er.id
                WHERE cs.chat_id=%s AND er.document_version_id = ANY(%s::uuid[])
                  AND er.scope='on_demand_chart' AND er.status='completed'
                  AND er.config ? 'chart_record'
                ORDER BY er.document_version_id, er.run_no""",
            (chat_id, version_ids),
        )
        cached = self._execute(
            """SELECT document_version_id, chart_record
                 FROM chart_read_cache
                WHERE owner_id=%s AND chat_id=%s AND document_version_id = ANY(%s::uuid[])
                ORDER BY document_version_id, updated_at""",
            (self.owner_id, chat_id, version_ids),
        )
        # Cache rows are newer and also include terminal reads with no usable
        # evidence, which extraction_runs deliberately cannot represent.
        by_version: dict[str, dict[tuple[Any, Any], dict[str, Any]]] = defaultdict(dict)
        for row in rows:
            record = dict(row["chart_record"])
            by_version[str(row["document_version_id"])][(record.get("chart_region_key"), record.get("reader_version"))] = record
        for row in cached:
            record = dict(row["chart_record"])
            by_version[str(row["document_version_id"])][(record.get("chart_region_key"), record.get("reader_version"))] = record
        return {version_id: list(records.values()) for version_id, records in by_version.items()}

    def persist_chart_cache(
        self,
        *,
        chat_id: UUID,
        document_version_id: UUID,
        chart_region_key: str,
        reader_version: int,
        chart_record: dict[str, Any],
    ) -> None:
        """Store the canonical chart-reader record, including failed verification."""
        status = str(chart_record.get("status") or "failed")
        if status not in {"processing", "completed", "not_readable", "failed"}:
            status = "failed"
        visual_error = chart_record.get("visual_check_error")
        visual_status = (
            "not_needed"
            if status in {"processing", "not_readable"}
            else "failed"
            if status == "failed" or visual_error
            else "completed"
        )
        with self.transaction():
            owned = self._execute(
                """SELECT 1
                     FROM document_versions dv
                     JOIN documents d ON d.id=dv.document_id
                     JOIN chat_documents cd ON cd.document_version_id=dv.id
                    WHERE dv.id=%s AND cd.chat_id=%s AND d.owner_id=%s AND d.deleted_at IS NULL""",
                (document_version_id, chat_id, self.owner_id),
            )
            if not owned:
                raise PermissionError("DOCUMENT_NOT_FOUND")
            self._execute(
                """INSERT INTO chart_read_cache
                       (owner_id,chat_id,document_version_id,chart_region_key,reader_version,status,
                        visual_check_status,chart_record,error_code)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)
                   ON CONFLICT (chat_id,document_version_id,chart_region_key,reader_version)
                   DO UPDATE SET status=EXCLUDED.status,visual_check_status=EXCLUDED.visual_check_status,
                                 chart_record=EXCLUDED.chart_record,error_code=EXCLUDED.error_code,
                                 updated_at=now()""",
                (
                    self.owner_id,
                    chat_id,
                    document_version_id,
                    chart_region_key,
                    reader_version,
                    status,
                    visual_status,
                    self._json(chart_record),
                    str(visual_error or chart_record.get("error_code") or "")[:120] or None,
                ),
            )

    def load_evidence_state(self, chat_id: UUID | str, document_id: UUID | str) -> dict[str, Any]:
        return self._load_evidence_state(self._uuid(chat_id), self._uuid(document_id))

    def _load_evidence_state(self, chat_id: UUID, document_id: UUID) -> dict[str, Any]:
        rows = self._execute(
            """SELECT ce.id AS chat_evidence_id,
                        sr.meta->>'evidence_key' AS evidence_key,
                        ce.current_revision_id,
                        ee.raw_value::text AS original_value,
                        rev.id AS revision_id, rev.revision_no, rev.action,
                        rev.numeric_value::text AS numeric_value, rev.text_value,
                        rev.reason, rev.created_at
                   FROM chat_evidences ce
                   JOIN chat_sources cs ON cs.id=ce.chat_source_id
                   JOIN extracted_evidences ee ON ee.id=ce.extracted_evidence_id
                   JOIN source_regions sr ON sr.id=ee.source_region_id
                   JOIN evidence_revisions rev ON rev.chat_evidence_id=ce.id
                  WHERE ce.chat_id=%s AND cs.document_version_id IN
                        (SELECT id FROM document_versions WHERE document_id=%s)
                  ORDER BY sr.meta->>'evidence_key', rev.revision_no""",
            (chat_id, document_id),
        )
        return self._build_evidence_state(rows)

    def _load_evidence_states(self, chat_id: UUID) -> dict[str, dict[str, Any]]:
        rows = self._execute(
            """SELECT dv.document_id, ce.id AS chat_evidence_id,
                        sr.meta->>'evidence_key' AS evidence_key,
                        ce.current_revision_id,
                        ee.raw_value::text AS original_value,
                        rev.id AS revision_id, rev.revision_no, rev.action,
                        rev.numeric_value::text AS numeric_value, rev.text_value,
                        rev.reason, rev.created_at
                   FROM chat_evidences ce
                   JOIN chat_sources cs ON cs.id=ce.chat_source_id
                   JOIN document_versions dv ON dv.id=cs.document_version_id
                   JOIN extracted_evidences ee ON ee.id=ce.extracted_evidence_id
                   JOIN source_regions sr ON sr.id=ee.source_region_id
                   JOIN evidence_revisions rev ON rev.chat_evidence_id=ce.id
                  WHERE ce.chat_id=%s
                  ORDER BY dv.document_id, sr.meta->>'evidence_key', rev.revision_no""",
            (chat_id,),
        )
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in rows:
            grouped[str(row["document_id"])].append(row)
        return {document_id: self._build_evidence_state(items) for document_id, items in grouped.items()}

    def _build_evidence_state(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        state = {"data_revision": 0, "items": {}, "event_count": 0}
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        metadata: dict[str, dict[str, Any]] = {}
        for row in rows:
            key = str(row["evidence_key"])
            grouped[key].append(row)
            metadata[key] = row
        for key, history_rows in grouped.items():
            revisions: list[dict[str, Any]] = []
            previous: str | None = None
            for revision in history_rows:
                value = revision["numeric_value"] if revision["numeric_value"] is not None else revision["text_value"]
                revisions.append(
                    {
                        "id": str(revision["revision_id"]),
                        "revision_no": int(revision["revision_no"]),
                        "action": revision["action"],
                        "created_at": self._iso(revision["created_at"]),
                        "numeric_value": value,
                        "old_numeric_value": None,
                        "previous_revision_id": previous,
                        "reason": revision["reason"],
                    }
                )
                previous = str(revision["revision_id"])
            for index in range(1, len(revisions)):
                revisions[index]["old_numeric_value"] = revisions[index - 1]["numeric_value"]
            row = metadata[key]
            state["items"][key] = {
                "evidence_key": key,
                "original_numeric_value": self._number(row["original_value"]),
                "current_revision_id": str(row["current_revision_id"]),
                "revisions": revisions,
            }
            state["data_revision"] = max(state["data_revision"], len(revisions) - 1)
        return state

    def sync_catalog(
        self,
        catalog: dict[str, Any],
        *,
        extraction_loader: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None,
    ) -> None:
        """Persist the current API projection in one DB transaction."""
        with self.transaction():
            if self.save_statement_timeout:
                self._execute(f"SET LOCAL statement_timeout = '{self.save_statement_timeout}'")
            self.ensure_owner(self.owner_id, email="local-runtime@sourcelens.invalid", display_name="Local runtime")
            # The API process cache can contain sessions for more than one
            # authenticated owner.  Never replay another owner's snapshot
            # through this owner-scoped store during a save.
            # Copy first: other requests add sessions to the shared catalog while this save runs, and
            # iterating the live dict raised "dictionary changed size during iteration" (500s under load).
            for session in list((catalog.get("sessions") or {}).values()):
                # Runtime snapshots store owner_id as a string while the
                # store is initialized with a UUID.  Comparing the two
                # directly made every session get skipped during catalog
                # synchronization, so freshly-created sessions appeared in
                # the response and disappeared on the next refresh.
                if not self._owner_matches(session.get("owner_id"), self.owner_id):
                    continue
                self._sync_session(session, extraction_loader=extraction_loader)

    def rename_chat(self, chat_id: UUID | str, title: str) -> bool:
        """Rename an owner-scoped chat without replaying the API cache."""
        with self.transaction():
            if not lock_owner(self.connection,self.owner_id): return False
            self._execute(
                """UPDATE chats SET title=%s,updated_at=now()
                   WHERE id=%s AND owner_id=%s AND deleted_at IS NULL""",
                (title, self._uuid(chat_id), self.owner_id),
            )
            rows = self._execute(
                "SELECT 1 FROM chats WHERE id=%s AND owner_id=%s AND deleted_at IS NULL",
                (self._uuid(chat_id), self.owner_id),
            )
        return bool(rows)

    def archive_chat(self, chat_id: UUID | str) -> bool:
        with self.transaction():
            try:
                archive_resource(self.connection,owner_id=self.owner_id,kind="session",resource_id=self._uuid(chat_id))
            except ArchiveError as error:
                if error.status == 404: return False
                raise
        return True

    def rename_document(self, chat_id: UUID | str, document_id: UUID | str, file_name: str) -> bool:
        """Rename only a document that belongs to this chat and owner."""
        chat_uuid, document_uuid = self._uuid(chat_id), self._uuid(document_id)
        with self.transaction():
            if not lock_owner(self.connection,self.owner_id): return False
            if not self._execute("""SELECT d.id FROM documents d JOIN document_versions dv ON dv.document_id=d.id
                    JOIN chat_documents cd ON cd.document_version_id=dv.id JOIN chats c ON c.id=cd.chat_id
                    JOIN projects p ON p.id=c.project_id
                    WHERE d.id=%s AND d.owner_id=%s AND c.id=%s AND c.owner_id=%s
                      AND d.deleted_at IS NULL AND c.deleted_at IS NULL AND p.deleted_at IS NULL
                    FOR UPDATE OF c,d""", (document_uuid,self.owner_id,chat_uuid,self.owner_id)):
                return False
            self._execute(
                """UPDATE documents d SET title=%s,updated_at=now()
                     WHERE d.id=%s AND d.owner_id=%s AND d.deleted_at IS NULL
                       AND EXISTS (
                         SELECT 1 FROM chat_documents cd
                         JOIN document_versions dv ON dv.id=cd.document_version_id
                         WHERE cd.chat_id=%s AND dv.document_id=d.id
                       )""",
                (file_name, document_uuid, self.owner_id, chat_uuid),
            )
            self._execute(
                """UPDATE document_versions SET file_name=%s
                     WHERE document_id=%s AND EXISTS (
                       SELECT 1 FROM chat_documents cd
                       JOIN document_versions linked ON linked.id=cd.document_version_id
                       WHERE cd.chat_id=%s AND linked.document_id=%s
                     )""",
                (file_name, document_uuid, chat_uuid, document_uuid),
            )
            # The Library shows and searches this name; a sync never overwrites it (see _sync_session).
            self._execute(
                """UPDATE project_documents SET display_name=%s,version=version+1
                     WHERE document_id=%s AND owner_id=%s AND display_name IS DISTINCT FROM %s AND EXISTS (
                       SELECT 1 FROM chat_documents cd JOIN document_versions dv ON dv.id=cd.document_version_id
                        WHERE cd.chat_id=%s AND dv.document_id=project_documents.document_id
                     )""",
                (file_name, document_uuid, self.owner_id, file_name, chat_uuid),
            )
            rows = self._execute(
                """SELECT 1 FROM documents d WHERE d.id=%s AND d.owner_id=%s
                   AND d.deleted_at IS NULL""",
                (document_uuid, self.owner_id),
            )
        return bool(rows)

    def requeue_failed_extraction(self, chat_id: UUID | str, document_id: UUID | str) -> str:
        """Put a document's failed (or stopped) reading back in the queue state. Call inside transaction().

        The reading keeps its run: a failed run has no stored values. The caller
        queues the job in the same transaction, so the document never waits
        without one. Returns "requeued", "missing" (not in this chat) or "busy"
        (a reading job is already live: a second "Thử lại" in parallel).
        """
        chat_uuid, document_uuid = self._uuid(chat_id), self._uuid(document_id)
        rows = self._execute(
            """SELECT dv.id AS version_id FROM chat_documents cd
                 JOIN document_versions dv ON dv.id=cd.document_version_id
                 JOIN documents d ON d.id=dv.document_id
                WHERE cd.chat_id=%s AND d.id=%s AND d.owner_id=%s AND d.deleted_at IS NULL
                ORDER BY dv.version_no DESC LIMIT 1 FOR UPDATE OF dv""",
            (chat_uuid, document_uuid, self.owner_id),
        )
        if not rows:
            return "missing"
        # The row lock above makes a parallel retry wait here, then see the first one's job.
        if self._execute(
            "SELECT 1 FROM jobs WHERE kind='extract_document' AND status IN ('queued','running') AND payload->>'document_id'=%s LIMIT 1",
            (str(document_uuid),),
        ):
            return "busy"
        version_id = rows[0]["version_id"]
        self._execute(
            """UPDATE extraction_runs SET status='queued',completed_at=NULL,error_code=NULL
                WHERE document_version_id=%s AND scope='base_document' AND status IN ('queued','running','failed')""",
            (version_id,),
        )
        self._execute("UPDATE document_versions SET status='uploaded' WHERE id=%s AND status<>'ready'", (version_id,))
        self._execute("UPDATE chat_documents SET status='queued',error_code=NULL,updated_at=now() WHERE chat_id=%s AND document_version_id=%s", (chat_uuid, version_id))
        return "requeued"

    def project_chat(self, project_id: UUID | str) -> dict[str, Any] | None:
        """The newest live chat of this owner's project, as {"id": ...}; {} for a project with no chat; None for no such project."""
        project_uuid = self._uuid(project_id)
        if not self._execute("SELECT 1 FROM projects WHERE id=%s AND owner_id=%s AND deleted_at IS NULL", (project_uuid, self.owner_id)):
            return None
        rows = self._execute(
            "SELECT id FROM chats WHERE project_id=%s AND owner_id=%s AND deleted_at IS NULL ORDER BY updated_at DESC LIMIT 1",
            (project_uuid, self.owner_id),
        )
        return {"id": str(rows[0]["id"])} if rows else {}

    def archive_document(self, chat_id: UUID | str, document_id: UUID | str) -> bool:
        with self.transaction():
            try:
                archive_resource(self.connection,owner_id=self.owner_id,kind="document",resource_id=self._uuid(document_id),chat_id=self._uuid(chat_id))
            except ArchiveError as error:
                if error.status == 404: return False
                raise
        return True

    # A save can replay a snapshot loaded minutes ago (a slow answer job), so it
    # must not write what has its own endpoint: title, project and deletion of a
    # chat, name and deletion of a document.
    def _sync_session(self, session: dict[str, Any], *, extraction_loader: Callable[[dict[str, Any]], dict[str, Any] | None] | None) -> None:
        if not lock_owner(self.connection,self.owner_id):
            raise ArchiveError("SESSION_NOT_FOUND",404)
        chat_id = self._uuid(session["id"])
        existing = self._execute("SELECT owner_id,project_id,deleted_at FROM chats WHERE id=%s FOR UPDATE",(chat_id,))
        if existing and (existing[0]["owner_id"] != self.owner_id or existing[0]["deleted_at"] is not None):
            raise ArchiveError("SESSION_NOT_FOUND",404)
        current_project = existing[0]["project_id"] if existing else None
        project_id = current_project or (self._uuid(session["project_id"]) if session.get("project_id") else None)
        if project_id is not None and not self._execute("SELECT id FROM projects WHERE id=%s AND owner_id=%s AND deleted_at IS NULL",(project_id,self.owner_id)):
            raise ArchiveError("PROJECT_NOT_FOUND",404)
        if project_id is None:
            # The owner's default project under any name it has had; a new one gets the current name.
            default = self._execute(
                "SELECT id FROM projects WHERE owner_id=%s AND name = ANY(%s) AND deleted_at IS NULL ORDER BY created_at LIMIT 1",
                (self.owner_id, list(DEFAULT_PROJECT_NAMES)),
            )
            project_id = default[0]["id"] if default else self._execute(
                """INSERT INTO projects (owner_id,name) VALUES (%s,%s)
                   ON CONFLICT (owner_id,name) WHERE deleted_at IS NULL
                   DO UPDATE SET updated_at=projects.updated_at
                   RETURNING id""",
                (self.owner_id, DEFAULT_PROJECT_NAMES[0]),
            )[0]["id"]
            session["project_id"] = str(project_id)
        self._execute(
            """INSERT INTO chats (id,owner_id,project_id,title,data_revision,created_at,updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (id) DO UPDATE SET
                 project_id=COALESCE(chats.project_id, EXCLUDED.project_id),
                 data_revision=GREATEST(chats.data_revision, EXCLUDED.data_revision),
                 updated_at=EXCLUDED.updated_at""",
            (chat_id, self.owner_id, project_id, str(session.get("title") or "Phiên phân tích mới"), int(session.get("data_revision") or 0), session.get("created_at") or datetime.now(timezone.utc), session.get("updated_at") or datetime.now(timezone.utc)),
        )
        session["project_id"] = str(project_id)
        incoming_ids = [self._uuid(d["id"]) for d in session.get("documents",[])]
        existing_documents = self._execute("SELECT id,(owner_id=%s AND deleted_at IS NULL) AS allowed FROM documents WHERE id=ANY(%s::uuid[])",(self.owner_id,incoming_ids)) if incoming_ids else []
        known_docs = {str(row["id"]) for row in existing_documents}
        blocked_docs = {str(row["id"]) for row in existing_documents if not row["allowed"]}
        for document in session.get("documents", []):
            if str(document["id"]) in blocked_docs: continue
            if str(document["id"]) not in known_docs:
                enforce_new_document_quota(self.connection,self.owner_id,self._uuid(document["id"]))
            version_id, run_id = self._sync_document(chat_id, document)
            artifact = extraction_loader(document) if extraction_loader and document.get("extraction_status") == "ready" else None
            if artifact is not None:
                run_rows = self._execute("SELECT status FROM extraction_runs WHERE id=%s", (run_id,))
                if not run_rows or run_rows[0]["status"] != "completed":
                    self._complete_extraction(chat_id, version_id, run_id, document, artifact)
            self._sync_evidence_state(chat_id, document)
            display_name = str(document.get("file_name") or document.get("title") or "Tài liệu chưa đặt tên")
            self._execute("""INSERT INTO project_documents (owner_id,project_id,document_id,display_name)
                VALUES (%s,%s,%s,%s)
                ON CONFLICT (project_id,document_id) DO UPDATE
                    SET display_name=COALESCE(project_documents.display_name, EXCLUDED.display_name)""",
                (self.owner_id, project_id, UUID(str(document["id"])), display_name))
        self._sync_messages(chat_id, [m for m in session.get("messages", []) if str(m.get("document_id")) not in blocked_docs])
        for key, item in (session.get("request_keys") or {}).items():
            route = str(item.get("route") or "POST /api/v1/sessions/messages")
            self._execute(
                """INSERT INTO request_keys (owner_id,route,key,request_hash,response,expires_at)
                   VALUES (%s,%s,%s,%s,%s::jsonb,now()+interval '24 hours')
                   ON CONFLICT (owner_id,route,key) DO UPDATE SET request_hash=EXCLUDED.request_hash,response=EXCLUDED.response,expires_at=EXCLUDED.expires_at""",
                (self.owner_id, route, key, item.get("request_hash", ""), self._json(strip_source_citation_payload(item.get("response", {})))),
            )

    def _sync_document(
        self, chat_id: UUID, document: dict[str, Any]
    ) -> tuple[UUID, UUID]:
        document_id = self._uuid(document["id"])
        version_id = self._document_version_id(document_id, document)
        run_id = self._run_id(version_id)
        document["version_id"] = str(version_id)
        # Honor the exact immutable artifact published by the worker. Renaming
        # it to <version>.json changes the key but not the R2 bytes/hash and can
        # later resolve another retry's reading under the same alias.
        if not document.get("extraction_name"):
            document["extraction_name"] = f"{version_id}.json"
        version_status = {
            "queued": "uploaded",
            "processing": "processing",
            "ready": "ready",
            "failed": "failed",
        }.get(str(document.get("extraction_status") or "queued"), "uploaded")
        source_format = str(document.get("source_format") or "pdf")
        content_type = str(
            document.get("content_type")
            or (
                {
                    "pdf": "application/pdf",
                    "markdown": "text/markdown",
                    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                }.get(source_format, "application/pdf")
            )
        )
        persisted_page_count = document.get("page_count")
        if (
            source_format == "pdf"
            and version_status == "failed"
            and not persisted_page_count
        ):
            # Baseline schema requires a diagnostic page_count for failed
            # versions too; one is a conservative sentinel, not a claim that
            # extraction succeeded.
            persisted_page_count = 1
        self._execute(
            """INSERT INTO documents (id,owner_id,title,created_at,updated_at,deleted_at)
               VALUES (%s,%s,%s,%s,%s,NULL)
               ON CONFLICT (id) DO UPDATE SET updated_at=EXCLUDED.updated_at""",
            (document_id, self.owner_id, str(document.get("file_name") or "document"), document.get("created_at") or datetime.now(timezone.utc), datetime.now(timezone.utc)),
        )
        self._execute(
            """INSERT INTO document_versions (id,document_id,version_no,file_name,storage_key,file_hash,byte_size,content_type,source_format,page_count,status)
               VALUES (%s,%s,1,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (id) DO UPDATE SET storage_key=EXCLUDED.storage_key,
                 file_hash=EXCLUDED.file_hash,byte_size=EXCLUDED.byte_size,content_type=EXCLUDED.content_type,
                 source_format=EXCLUDED.source_format,page_count=EXCLUDED.page_count,status=EXCLUDED.status""",
            (version_id, document_id, str(document.get("file_name") or "document"), str(document.get("storage_name") or f"{document_id}{'.pdf' if source_format == 'pdf' else ''}"), str(document.get("sha256") or "unknown"), int(document.get("byte_size") or 1), content_type, source_format, persisted_page_count, version_status),
        )
        self._execute(
            """INSERT INTO extraction_runs
                      (id,document_version_id,run_no,status,extractor_name,contract_name,contract_version,scope,started_at)
               VALUES (%s,%s,1,%s,%s,'document-evidence',1,'base_document',now())
               ON CONFLICT (id) DO NOTHING""",
            (run_id, version_id, "queued", f"{source_format}_artifact"),
        )
        # Only a running reading can fail: a snapshot loaded before "Thử lại" (a long answer or brief) must
        # not fail the reading queued again since. A run left "running" by an old snapshot is harmless: with no
        # live job it shows as failed (_extraction_state).
        if version_status == "failed":
            self._execute("UPDATE extraction_runs SET status='failed',completed_at=now(),error_code=%s WHERE id=%s AND status='running'", (document.get("extraction_error") or "EXTRACTION_FAILED", run_id))
        elif version_status == "processing":
            self._execute("UPDATE extraction_runs SET status='running',started_at=now(),completed_at=NULL,error_code=NULL WHERE id=%s AND status <> 'completed'", (run_id,))
        chat_status = "queued" if version_status == "uploaded" else version_status
        self._execute(
            """INSERT INTO chat_documents (chat_id,document_version_id,status,error_code)
               VALUES (%s,%s,%s,%s)
               ON CONFLICT (chat_id,document_version_id) DO UPDATE SET status=EXCLUDED.status,error_code=EXCLUDED.error_code,updated_at=now()""",
            (chat_id, version_id, chat_status, document.get("extraction_error")),
        )
        # The schema trigger intentionally allows chat_sources only after an
        # extraction run is completed.  A freshly uploaded document is visible
        # immediately; `_complete_extraction` attaches the source only after
        # it has marked the run completed.  Doing it here would violate the
        # trigger because the run is still queued during this sync pass.
        return version_id, run_id

    def _ensure_chat_source(self, chat_id: UUID, version_id: UUID, run_id: UUID) -> None:
        self._execute(
            """INSERT INTO chat_sources (id,chat_id,document_version_id,extraction_run_id,source_status)
               VALUES (%s,%s,%s,%s,'active')
               ON CONFLICT (chat_id,extraction_run_id) DO UPDATE SET source_status='active',deactivated_at=NULL""",
            (uuid5(chat_id, f"source:{run_id}"), chat_id, version_id, run_id),
        )

    def persist_workbook_source_regions(
        self,
        *,
        chat_id: UUID,
        document_id: UUID,
        document_version_id: UUID,
        source_regions: list[dict[str, Any]],
    ) -> int:
        """Persist only XLSX cells cited by one completed answer.

        The workbook manifest is prepared at upload. Cell values are materialized
        only for a question/range; PostgreSQL stores the immutable locator and
        source run, while the values remain in the workbook on R2. Stable cell
        IDs let later answers reuse the same source row.
        """
        regions = [item for item in source_regions if item.get("source_format") == "xlsx"]
        if not regions:
            return 0
        version_id = self._uuid(document_version_id)
        chat_uuid = self._uuid(chat_id)
        document_uuid = self._uuid(document_id)
        representation_ids = {self._uuid(item.get("representation_id")) for item in regions if item.get("representation_id")}
        if len(representation_ids) != 1 or len(regions) != len([item for item in regions if item.get("representation_id")]):
            raise ValueError("WORKBOOK_REPRESENTATION_MISMATCH")
        representation_id = next(iter(representation_ids))

        with self.transaction():
            owned = self._execute(
                """SELECT dv.id FROM document_versions dv
                     JOIN documents d ON d.id=dv.document_id
                     JOIN chat_documents cd ON cd.document_version_id=dv.id
                    WHERE dv.id=%s AND d.id=%s AND cd.chat_id=%s
                      AND d.owner_id=%s AND d.deleted_at IS NULL
                    FOR UPDATE OF dv""",
                (version_id, document_uuid, chat_uuid, self.owner_id),
            )
            if not owned:
                raise PermissionError("DOCUMENT_NOT_FOUND")
            representation = self._execute(
                """SELECT id FROM document_representations
                    WHERE id=%s AND document_version_id=%s AND status='ready'""",
                (representation_id, version_id),
            )
            if not representation:
                raise ValueError("WORKBOOK_REPRESENTATION_NOT_FOUND")

            run_ids: set[UUID] = set()
            new_regions: list[dict[str, Any]] = []
            for region in regions:
                if str(region.get("document_version_id")) != str(version_id):
                    raise ValueError("WORKBOOK_SOURCE_VERSION_MISMATCH")
                region_id = self._uuid(region.get("id"))
                item_ref = str(region.get("item_ref") or "")
                selector = region.get("selector") or {}
                origins = region.get("origins") or []
                if not item_ref or not isinstance(selector, dict) or not origins:
                    raise ValueError("INVALID_WORKBOOK_SOURCE_REGION")
                existing = self._execute(
                    """SELECT sr.extraction_run_id, er.document_version_id,
                              b.representation_id, b.item_ref
                         FROM source_regions sr
                         JOIN extraction_runs er ON er.id=sr.extraction_run_id
                         LEFT JOIN source_region_bindings b ON b.source_region_id=sr.id
                        WHERE sr.id=%s""",
                    (region_id,),
                )
                if existing:
                    row = existing[0]
                    if (str(row["document_version_id"]) != str(version_id)
                            or (row.get("representation_id") and str(row["representation_id"]) != str(representation_id))
                            or (row.get("item_ref") and row["item_ref"] != item_ref)):
                        raise ValueError("WORKBOOK_SOURCE_REGION_CONFLICT")
                    run_id = self._uuid(row["extraction_run_id"])
                    run_ids.add(run_id)
                    if not row.get("representation_id"):
                        self._execute(
                            """INSERT INTO source_region_bindings
                                 (source_region_id,extraction_run_id,document_version_id,representation_id,item_ref,selector,origins)
                               VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb) ON CONFLICT DO NOTHING""",
                            (region_id, run_id, version_id, representation_id, item_ref,
                             self._json(selector), self._json(origins)),
                        )
                    continue
                new_regions.append(region)

            if new_regions:
                run_id = uuid4()
                region_ids = sorted(str(self._uuid(item["id"])) for item in new_regions)
                input_hash = sha256(self._json(region_ids).encode("utf-8")).hexdigest()
                trigger = {"source_format": "xlsx", "source_region_ids": region_ids, "reason": "answer_context"}
                run_no = int(self._execute(
                    "SELECT COALESCE(MAX(run_no),0)+1 AS value FROM extraction_runs WHERE document_version_id=%s",
                    (version_id,),
                )[0]["value"])
                self._execute(
                    """INSERT INTO extraction_runs
                         (id,document_version_id,run_no,status,extractor_name,extractor_version,
                          contract_name,contract_version,scope,trigger,input_sha256,tool_meta,
                          config,started_at,completed_at)
                       VALUES (%s,%s,%s,'running','xlsx_native_range_reader','xlsx-native-v1',
                               'source-region',1,'on_demand_source',%s::jsonb,%s,%s::jsonb,
                               %s::jsonb,now(),NULL)""",
                    (run_id, version_id, run_no, self._json(trigger), input_hash,
                     self._json({"source_format": "xlsx", "cell_count": len(new_regions)}),
                     self._json({"representation_id": str(representation_id)})),
                )
                for region in new_regions:
                    region_id = self._uuid(region["id"])
                    item_ref = str(region["item_ref"])
                    selector = region.get("selector") or {}
                    origins = region.get("origins") or []
                    meta = {
                        "source_format": "xlsx", "representation_id": str(representation_id),
                        "item_ref": item_ref, "selector": selector, "origins": origins,
                        "label": region.get("label"),
                    }
                    # Values and formulas remain in the immutable workbook on R2.
                    # PostgreSQL stores cell locators and presentation metadata only.
                    for field in ("number_format", "date_system", "merge_range", "merge_anchor",
                                  "value_kind", "value_status"):
                        if field in region:
                            meta[field] = region[field]
                    self._execute(
                    """INSERT INTO source_regions
                             (id,extraction_run_id,region_key,page_number,bbox,region_type,meta)
                           VALUES (%s,%s,%s,NULL,NULL,'table_cell',%s::jsonb)""",
                        (region_id, run_id, item_ref[:500], self._json(meta)),
                    )
                    self._execute(
                        """INSERT INTO source_region_bindings
                             (source_region_id,extraction_run_id,document_version_id,representation_id,item_ref,selector,origins)
                           VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb)""",
                        (region_id, run_id, version_id, representation_id, item_ref,
                         self._json(selector), self._json(origins)),
                    )
                self._execute(
                    "UPDATE extraction_runs SET status='completed',completed_at=now() WHERE id=%s",
                    (run_id,),
                )
                run_ids.add(run_id)

            for run_id in run_ids:
                self._ensure_chat_source(chat_uuid, version_id, run_id)
        return len(regions)

    def source_region_reference(
        self, *, chat_id: UUID, document_version_id: UUID, source_region_id: UUID
    ) -> dict[str, Any] | None:
        """Resolve a persisted region only through a document linked to this chat and owner."""
        rows = self._execute(
            """SELECT sr.id,sr.region_type,sr.meta,sr.extraction_run_id,
                      b.representation_id,b.item_ref,b.selector,b.origins,er.document_version_id,
                      dr.status AS representation_status,dr.artifact_storage_key,dr.artifact_sha256,dv.source_format
                 FROM source_regions sr
                 JOIN extraction_runs er ON er.id=sr.extraction_run_id
                 JOIN source_region_bindings b ON b.source_region_id=sr.id
                 JOIN document_versions dv ON dv.id=b.document_version_id
                 JOIN documents d ON d.id=dv.document_id
                 JOIN document_representations dr ON dr.id=b.representation_id AND dr.document_version_id=dv.id
                 JOIN chat_documents cd ON cd.document_version_id=dv.id
                 JOIN chats c ON c.id=cd.chat_id AND c.owner_id=d.owner_id AND c.deleted_at IS NULL
                WHERE sr.id=%s AND b.document_version_id=%s AND cd.chat_id=%s
                  AND d.owner_id=%s AND d.deleted_at IS NULL
                  AND er.document_version_id=b.document_version_id AND er.status='completed'""",
            (
                self._uuid(source_region_id),
                self._uuid(document_version_id),
                self._uuid(chat_id),
                self.owner_id,
            ),
        )
        if not rows:
            return None
        row = rows[0]
        meta = row.get("meta") if isinstance(row.get("meta"), dict) else {}
        region = {
            "schema_version": 1,
            "id": str(row["id"]),
            "document_version_id": str(row["document_version_id"]),
            "representation_id": str(row["representation_id"]),
            "item_ref": row["item_ref"],
            "kind": row["region_type"],
            "selector": row["selector"],
            "origins": row["origins"],
            # Cell content is resolved from the workbook in R2 by this locator.
            "text": "",
            "label": meta.get("label"),
            **{
                field: meta[field]
                for field in (
                    "source_format",
                    "number_format",
                    "date_system",
                    "merge_range",
                    "merge_anchor",
                    "value_kind",
                    "value_status",
                )
                if field in meta
            },
        }
        if (region.get("selector") or {}).get("type") == "pdf_region":
            region["selector"] = {"type": "whole_item"}
        region["source_format"] = (
            row.get("source_format") or meta.get("source_format") or "pdf"
        )
        return {
            "region": region,
            "extraction_run_id": (
                str(row["extraction_run_id"]) if row.get("extraction_run_id") else None
            ),
            "status": row.get("representation_status"),
            "artifact_storage_key": row.get("artifact_storage_key"),
            "artifact_sha256": row.get("artifact_sha256"),
        }

    def resolve_source_region(
        self, *, chat_id: UUID, document_version_id: UUID, source_region_id: UUID
    ) -> dict[str, Any] | None:
        reference = self.source_region_reference(
            chat_id=chat_id,
            document_version_id=document_version_id,
            source_region_id=source_region_id,
        )
        return reference["region"] if reference is not None else None

    def _persist_representation(
        self,
        version_id: UUID,
        run_id: UUID,
        document: dict[str, Any],
        artifact: dict[str, Any],
    ) -> UUID:
        info = artifact.get("representation") or {}
        representation_id = UUID(
            str(
                info.get("id")
                or uuid5(
                    version_id,
                    f"representation:{document.get('source_format') or 'pdf'}:legacy",
                )
            )
        )
        parser_name = str(info.get("parser_name") or "legacy-pdf")
        parser_version = str(info.get("parser_version") or "legacy")
        artifact_bytes = self._json(artifact).encode("utf-8")
        artifact_sha = str(
            document.get("extraction_sha256") or sha256(artifact_bytes).hexdigest()
        ).lower()
        if len(artifact_sha) != 64:
            artifact_sha = sha256(artifact_bytes).hexdigest()
        artifact_name = str(document.get("extraction_name") or f"{version_id}.json")
        storage_key = (
            artifact_name
            if artifact_name.startswith("extractions/")
            else f"extractions/{Path(artifact_name).name}"
        )
        source_hash = str(document.get("sha256") or "")
        if len(source_hash) != 64:
            source_hash = "0" * 64
        self._execute(
            """INSERT INTO document_representations
                  (id,document_version_id,extraction_run_id,representation_kind,parser_name,parser_version,
                   options_sha256,input_sha256,generation,status,manifest,artifact_storage_key,artifact_sha256,completed_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,1,'ready',%s::jsonb,%s,%s,now())
               ON CONFLICT (id) DO NOTHING""",
            (
                representation_id,
                version_id,
                run_id,
                str(info.get("kind") or "legacy_pdf"),
                parser_name,
                parser_version,
                "0" * 64,
                source_hash,
                self._json(artifact.get("manifest") or {}),
                storage_key,
                artifact_sha,
            ),
        )
        return representation_id

    def _persist_source_region_bindings(
        self,
        version_id: UUID,
        run_id: UUID,
        representation_id: UUID,
        document: dict[str, Any],
        artifact: dict[str, Any],
    ) -> None:
        source_regions = list(artifact.get("source_regions") or [])
        represented = {str(item["id"]) for item in source_regions}
        if (
            artifact.get("pages")
            or artifact.get("paragraphs")
            or (artifact.get("evidence_batch") or {}).get("evidences")
        ):
            for paragraph in artifact.get("paragraphs") or []:
                key = str(paragraph["paragraph_key"])
                region_id = uuid5(run_id, f"region:{key}")
                if str(region_id) in represented:
                    continue
                source_regions.append(
                    {
                        "id": str(region_id),
                        "item_ref": f"#/legacy_regions/{region_id}",
                        "region_key": key,
                        "kind": "paragraph",
                        "selector": {"type": "whole_item"},
                        "text": paragraph.get("text") or "",
                        "label": paragraph.get("label"),
                        "origins": [
                            {
                                "type": "pdf_region",
                                "page": paragraph.get("page_number"),
                                "bbox": paragraph.get("bbox"),
                            }
                        ],
                    }
                )
            for item in (artifact.get("evidence_batch") or {}).get("evidences", []):
                key = str(item["evidence_key"])
                region_id = uuid5(run_id, f"region:{key}")
                if str(region_id) in represented:
                    continue
                source_regions.append(
                    {
                        "id": str(region_id),
                        "item_ref": f"#/legacy_regions/{region_id}",
                        "region_key": key,
                        "kind": (
                            "table_cell"
                            if item.get("source_type") == "table"
                            else "paragraph"
                        ),
                        "selector": {"type": "whole_item"},
                        "text": item.get("raw_text") or "",
                        "evidence_key": key,
                        "source_region_key": item.get("source_region_key"),
                        "method_label": item.get("method_label"),
                        "table_locator": item.get("table_locator"),
                        "paragraph_locator": item.get("paragraph_locator"),
                        "chart_read": item.get("chart_read"),
                        "origins": [
                            {
                                "type": "pdf_region",
                                "page": item.get("page_number"),
                                "bbox": item.get("bbox"),
                            }
                        ],
                    }
                )
        payload = []
        for item in source_regions:
            region_id = UUID(str(item["id"]))
            item_ref = str(item.get("item_ref") or f"#/regions/{region_id}")
            origins = item.get("origins") or []
            pdf_origin = next(
                (origin for origin in origins if origin.get("type") == "pdf_region"),
                None,
            )
            kind = str(item.get("kind") or "other")
            region_type = (
                kind
                if kind
                in {
                    "paragraph",
                    "table",
                    "table_cell",
                    "chart",
                    "chart_element",
                    "image",
                    "other",
                }
                else "paragraph"
            )
            meta = {
                "representation_id": str(representation_id),
                "item_ref": item_ref,
                "selector": item.get("selector") or {"type": "whole_item"},
                "origins": origins,
                "source_format": document.get("source_format") or "pdf",
                "label": item.get("label"),
            }
            for field in (
                "evidence_key",
                "source_region_key",
                "method_label",
                "table_locator",
                "paragraph_locator",
                "chart_read",
            ):
                if item.get(field) is not None:
                    meta[field] = item[field]
            payload.append(
                {
                    "id": str(region_id),
                    "extraction_run_id": str(run_id),
                    "region_key": str(item.get("region_key") or item_ref)[:500],
                    "page_number": pdf_origin.get("page") if pdf_origin else None,
                    "bbox": pdf_origin.get("bbox") if pdf_origin else None,
                    "region_type": region_type,
                    "meta": meta,
                    "document_version_id": str(version_id),
                    "representation_id": str(representation_id),
                    "item_ref": item_ref,
                    "selector": meta["selector"],
                    "origins": origins,
                }
            )
        for offset in range(0, len(payload), 1000):
            batch = payload[offset : offset + 1000]
            encoded = self._json(batch)
            self._execute(
                """INSERT INTO source_regions(id,extraction_run_id,region_key,page_number,bbox,region_type,meta)
                SELECT x.id,x.extraction_run_id,x.region_key,x.page_number,x.bbox,x.region_type,x.meta
                FROM jsonb_to_recordset(%s::jsonb) AS x(id uuid,extraction_run_id uuid,region_key text,page_number integer,bbox jsonb,region_type text,meta jsonb)
                ON CONFLICT DO NOTHING""",
                (encoded,),
            )
            persisted = self._execute(
                """SELECT sr.id,sr.extraction_run_id,er.document_version_id FROM source_regions sr
                JOIN extraction_runs er ON er.id=sr.extraction_run_id WHERE sr.id=ANY(%s::uuid[])""",
                ([UUID(item["id"]) for item in batch],),
            )
            by_id = {str(row["id"]): row for row in persisted}
            for item in batch:
                row = by_id.get(item["id"])
                if row is None or row["document_version_id"] != version_id:
                    raise ValueError("SOURCE_REGION_PERSIST_FAILED")
                item["extraction_run_id"] = str(row["extraction_run_id"])
            self._execute(
                """INSERT INTO source_region_bindings(source_region_id,extraction_run_id,document_version_id,representation_id,item_ref,selector,origins)
                SELECT x.id,x.extraction_run_id,x.document_version_id,x.representation_id,x.item_ref,x.selector,x.origins
                FROM jsonb_to_recordset(%s::jsonb) AS x(id uuid,extraction_run_id uuid,document_version_id uuid,representation_id uuid,item_ref text,selector jsonb,origins jsonb)
                ON CONFLICT DO NOTHING""",
                (self._json(batch),),
            )
            bindings = self._execute(
                "SELECT source_region_id,representation_id,item_ref FROM source_region_bindings WHERE source_region_id=ANY(%s::uuid[])",
                ([UUID(item["id"]) for item in batch],),
            )
            bindings_by_id = {str(row["source_region_id"]): row for row in bindings}
            for item in batch:
                binding = bindings_by_id.get(item["id"])
                if (
                    binding is None
                    or binding["representation_id"] != representation_id
                    or binding["item_ref"] != item["item_ref"]
                ):
                    raise ValueError("SOURCE_REGION_BINDING_CONFLICT")

    def _complete_extraction(
        self,
        chat_id: UUID,
        version_id: UUID,
        run_id: UUID,
        document: dict[str, Any],
        artifact: dict[str, Any],
    ) -> None:
        representation_id = self._persist_representation(
            version_id, run_id, document, artifact
        )
        self._persist_source_region_bindings(
            version_id, run_id, representation_id, document, artifact
        )
        existing = self._execute(
            "SELECT 1 FROM extracted_evidences WHERE extraction_run_id=%s LIMIT 1",
            (run_id,),
        )
        if not existing:
            # Region/binding publication above also materializes legacy numeric
            # locators. Insert facts in bounded sets, with decimal strings.
            facts = {}
            for item in (artifact.get("evidence_batch") or {}).get("evidences", []):
                key = str(item["evidence_key"])
                numeric = item.get("numeric_value")
                source_type = str(item.get("source_type") or "text")
                value_kind = str(
                    item.get("value_kind")
                    or (
                        "number"
                        if numeric is not None or source_type in {"table", "chart"}
                        else "text"
                    )
                )
                if value_kind not in {"number", "text"}:
                    raise ValueError("INVALID_EVIDENCE_VALUE_KIND")
                fact = {
                    "id": str(uuid5(run_id, f"evidence:{key}")),
                    "extraction_run_id": str(run_id),
                    "source_region_id": str(uuid5(run_id, f"region:{key}")),
                    "value_kind": value_kind,
                    "raw_value": numeric if value_kind == "number" else None,
                    "semantic": item.get("semantic") or {},
                    "data_status": str(item.get("data_status") or "valid"),
                    "extraction_method": self._db_method(
                        item.get("extraction_method", "text")
                    ),
                    "confidence": item.get("confidence"),
                }
                if key in facts and facts[key] != fact:
                    raise ValueError("EVIDENCE_KEY_CONFLICT")
                facts[key] = fact
            rows = list(facts.values())
            for offset in range(0, len(rows), 1000):
                self._execute(
                    """INSERT INTO extracted_evidences(id,extraction_run_id,source_region_id,value_kind,raw_value,semantic,data_status,extraction_method,confidence)
                    SELECT x.id,x.extraction_run_id,x.source_region_id,x.value_kind,x.raw_value,x.semantic,x.data_status,x.extraction_method,x.confidence
                    FROM jsonb_to_recordset(%s::jsonb) AS x(id uuid,extraction_run_id uuid,source_region_id uuid,value_kind text,raw_value numeric,semantic jsonb,data_status text,extraction_method text,confidence numeric)
                    ON CONFLICT(id) DO NOTHING""",
                    (self._json(rows[offset : offset + 1000]),),
                )
        # Extraction payload rows are immutable after completion, so mark the
        # run completed only after all regions/evidences have been inserted.
        self._execute(
            """UPDATE extraction_runs SET status='completed',completed_at=COALESCE(completed_at,now()),error_code=NULL
               WHERE id=%s""",
            (run_id,),
        )
        page_count = document.get("page_count")
        if str(document.get("source_format") or "pdf") == "pdf" and not page_count:
            page_count = len(artifact.get("pages", [])) or 1
        self._execute(
            "UPDATE document_versions SET status='ready',page_count=%s,active_representation_id=%s WHERE id=%s",
            (page_count, representation_id, version_id),
        )
        self._ensure_chat_source(chat_id, version_id, run_id)
        source_rows = self._execute(
            "SELECT id FROM chat_sources WHERE chat_id=%s AND extraction_run_id=%s",
            (chat_id, run_id),
        )
        if source_rows:
            self.initialize_chat_evidence(self.owner_id, chat_id, source_rows[0]["id"])

    def persist_on_demand_chart(
        self,
        *,
        chat_id: UUID,
        document_version_id: UUID,
        evidence_batch: dict[str, Any],
        question_plan_id: str,
    ) -> dict[str, UUID]:
        """Persist chart evidence as an immutable, chat-visible extraction run.

        Chart reading is deliberately lazy, but its result is not ephemeral: the
        answer and its citations must reference real ``evidence_revisions``.  A
        retry with the same extraction-run id is idempotent and returns the
        existing revision ids.
        """
        if not evidence_batch or evidence_batch.get("schema_version") != 2:
            raise ValueError("INVALID_CHART_EVIDENCE_BATCH")
        if str(evidence_batch.get("document_version_id")) != str(document_version_id):
            raise ValueError("CHART_DOCUMENT_VERSION_MISMATCH")
        evidences = evidence_batch.get("evidences") or []
        if not evidences:
            return {}
        try:
            run_id = UUID(str(evidence_batch["extraction_run_id"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("INVALID_CHART_EXTRACTION_RUN_ID") from exc
        scope = str(evidence_batch.get("scope") or "on_demand_chart")
        trigger = dict(evidence_batch.get("trigger") or {})
        trigger.setdefault("question_plan_id", question_plan_id)
        trigger.setdefault("chart_region_keys", [])
        if scope != "on_demand_chart" or not isinstance(trigger.get("chart_region_keys"), list):
            raise ValueError("INVALID_CHART_TRIGGER")
        dedup_payload = {
            "document_version_id": str(document_version_id),
            "question_plan_id": str(trigger.get("question_plan_id")),
            "fact_keys": sorted(str(item) for item in trigger.get("fact_keys", [])),
            "chart_region_keys": sorted(str(item) for item in trigger.get("chart_region_keys", [])),
        }
        input_sha256 = __import__("hashlib").sha256(self._json(dedup_payload).encode("utf-8")).hexdigest()

        with self.transaction():
            owner_rows = self._execute(
                """SELECT dv.id
                     FROM document_versions dv
                     JOIN documents d ON d.id=dv.document_id
                     JOIN chat_documents cd ON cd.document_version_id=dv.id
                    WHERE dv.id=%s AND cd.chat_id=%s AND d.owner_id=%s AND d.deleted_at IS NULL
                    FOR UPDATE""",
                (document_version_id, chat_id, self.owner_id),
            )
            if not owner_rows:
                raise PermissionError("DOCUMENT_NOT_FOUND")
            existing_dedup = self._execute(
                """SELECT id FROM extraction_runs
                    WHERE document_version_id=%s AND scope='on_demand_chart'
                      AND input_sha256=%s AND status='completed'
                    ORDER BY created_at DESC LIMIT 1""",
                (document_version_id, input_sha256),
            )
            if existing_dedup:
                dedup_run_id = existing_dedup[0]["id"]
                self._ensure_chat_source(chat_id, document_version_id, dedup_run_id)
                source_rows = self._execute(
                    "SELECT id FROM chat_sources WHERE chat_id=%s AND extraction_run_id=%s",
                    (chat_id, dedup_run_id),
                )
                if not source_rows:
                    raise RuntimeError("CHART_SOURCE_NOT_ATTACHED")
                return self.initialize_chat_evidence(self.owner_id, chat_id, source_rows[0]["id"])
            # A point read by an earlier question already has a working copy in
            # this chat, perhaps corrected. Reuse it: a second copy under the
            # same key would mix two histories.
            known_revisions = {
                str(row["evidence_key"]): row["current_revision_id"]
                for row in self._execute(
                    """SELECT sr.meta->>'evidence_key' AS evidence_key, ce.current_revision_id
                         FROM chat_evidences ce
                         JOIN chat_sources cs ON cs.id=ce.chat_source_id
                         JOIN extracted_evidences ee ON ee.id=ce.extracted_evidence_id
                         JOIN source_regions sr ON sr.id=ee.source_region_id
                        WHERE ce.chat_id=%s AND cs.document_version_id=%s AND sr.meta->>'evidence_key' = ANY(%s)""",
                    (chat_id, document_version_id, [str(item.get("evidence_key")) for item in evidences]),
                )
            }
            existing = self._execute(
                "SELECT id FROM extraction_runs WHERE id=%s AND document_version_id=%s",
                (run_id, document_version_id),
            )
            if not existing:
                run_no = int(
                    self._execute(
                        "SELECT COALESCE(MAX(run_no),0)+1 AS value FROM extraction_runs WHERE document_version_id=%s",
                        (document_version_id,),
                    )[0]["value"]
                )
                self._execute(
                    """INSERT INTO extraction_runs
                           (id,document_version_id,run_no,status,extractor_name,extractor_version,
                            contract_name,contract_version,scope,trigger,input_sha256,tool_meta,
                            config,started_at,completed_at)
                       VALUES (%s,%s,%s,'running','chart_reader','v1',
                               'document-evidence','2',%s,%s::jsonb,%s,%s::jsonb,
                               %s::jsonb,now(),NULL)""",
                    (
                        run_id,
                        document_version_id,
                        run_no,
                        scope,
                        self._json(trigger),
                        input_sha256,
                        self._json({"reader": "vector_or_deplot", "question_plan_id": question_plan_id}),
                        self._json({"scope": scope, "question_plan_id": question_plan_id}),
                    ),
                )
                for item in evidences:
                    if str(item.get("evidence_key")) in known_revisions:
                        continue
                    evidence_key = str(item.get("evidence_key") or "")
                    if not evidence_key:
                        raise ValueError("CHART_EVIDENCE_KEY_REQUIRED")
                    region_id = uuid5(run_id, f"region:{evidence_key}")
                    evidence_id = uuid5(run_id, f"evidence:{evidence_key}")
                    self._execute(
                        """INSERT INTO source_regions
                               (id,extraction_run_id,region_key,page_number,bbox,region_type,meta)
                           VALUES (%s,%s,%s,%s,%s::jsonb,'chart_element',%s::jsonb)
                           ON CONFLICT (id) DO NOTHING""",
                        (
                            region_id,
                            run_id,
                            # One chart yields several points that share a
                            # source_region_key; (run, region_key) is unique.
                            evidence_key,
                            int(item["page_number"]),
                            self._json(item.get("bbox")),
                            self._json(
                                {
                                    "evidence_key": evidence_key,
                                    "source_region_key": item.get("source_region_key"),
                                    "method_label": item.get("method_label"),
                                    "chart_read": item.get("chart_read"),
                                    "question_plan_id": question_plan_id,
                                }
                            ),
                        ),
                    )
                    numeric = item.get("numeric_value")
                    value_kind = str(item.get("value_kind") or "number")
                    if value_kind != "number":
                        raise ValueError("CHART_EVIDENCE_MUST_BE_NUMERIC")
                    data_status = str(item.get("data_status") or "valid")
                    if data_status not in {"valid", "missing", "unreadable", "ambiguous", "error"}:
                        raise ValueError("INVALID_CHART_DATA_STATUS")
                    self._execute(
                        """INSERT INTO extracted_evidences
                               (id,extraction_run_id,source_region_id,value_kind,raw_value,
                                semantic,data_status,extraction_method,confidence)
                           VALUES (%s,%s,%s,'number',%s::numeric,%s::jsonb,%s,%s,%s)
                           ON CONFLICT (id) DO NOTHING""",
                        (
                            evidence_id,
                            run_id,
                            region_id,
                            numeric if data_status == "valid" else None,
                            self._json(item.get("semantic") or {}),
                            data_status,
                            self._db_method(str(item.get("extraction_method") or "axis_estimation")),
                            item.get("confidence"),
                        ),
                    )
                # Payload rows are immutable once the run is completed, so
                # complete it only after every region and value is inserted.
                self._execute(
                    "UPDATE extraction_runs SET status='completed',completed_at=now() WHERE id=%s",
                    (run_id,),
                )
                self._ensure_chat_source(chat_id, document_version_id, run_id)
            else:
                # A retry may arrive after a client timeout.  It must not create
                # a second run or a second working copy in the chat.
                self._ensure_chat_source(chat_id, document_version_id, run_id)
            source_rows = self._execute(
                "SELECT id FROM chat_sources WHERE chat_id=%s AND extraction_run_id=%s",
                (chat_id, run_id),
            )
            if not source_rows:
                raise RuntimeError("CHART_SOURCE_NOT_ATTACHED")
            return {**known_revisions, **self.initialize_chat_evidence(self.owner_id, chat_id, source_rows[0]["id"])}

    def _sync_evidence_state(self, chat_id: UUID, document: dict[str, Any]) -> None:
        state = document.get("evidence_state") or {}
        for evidence_key, item in (state.get("items") or {}).items():
            # Initial working copies are created by `_complete_extraction`.
            # There is nothing to sync until this item carries an edit or a
            # later revision, which avoids one round-trip per untouched value
            # on every message/save request.
            revisions = item.get("revisions") or []
            if not any(revision.get("action") != "initialize" for revision in revisions):
                continue
            rows = self._execute(
                """SELECT ce.id,ce.current_revision_id
                     FROM chat_evidences ce JOIN chat_sources cs ON cs.id=ce.chat_source_id
                     JOIN source_regions sr ON sr.id=(SELECT source_region_id FROM extracted_evidences WHERE id=ce.extracted_evidence_id)
                    WHERE ce.chat_id=%s AND sr.meta->>'evidence_key'=%s""",
                (chat_id, evidence_key),
            )
            if not rows:
                continue
            current_id = str(rows[0]["current_revision_id"])
            for revision in revisions:
                if str(revision.get("id")) == current_id or revision.get("action") == "initialize":
                    continue
                try:
                    revision_id = self._uuid(revision["id"])
                except (ValueError, TypeError):
                    continue
                exists = self._execute("SELECT 1 FROM evidence_revisions WHERE id=%s", (revision_id,))
                if exists:
                    current_id = str(revision_id)
                    continue
                revision_no = int(revision.get("revision_no") or 1)
                numeric = revision.get("numeric_value")
                self._execute(
                    """INSERT INTO evidence_revisions (id,chat_id,chat_evidence_id,revision_no,value_kind,numeric_value,semantic,data_status,verification_status,action,reason,created_by)
                       VALUES (%s,%s,%s,%s,'number',%s::numeric,'{}'::jsonb,'valid','edited','edit',%s,%s)""",
                    (revision_id, chat_id, rows[0]["id"], revision_no, numeric, revision.get("reason") or "", self.owner_id),
                )
                self._execute("UPDATE chat_evidences SET current_revision_id=%s WHERE id=%s", (revision_id, rows[0]["id"]))
                current_id = str(revision_id)

    def _sync_messages(self, chat_id: UUID, messages: list[dict[str, Any]]) -> None:
        for index, assistant in enumerate(messages):
            if assistant.get("role") != "assistant":
                continue
            try:
                assistant_id = self._uuid(assistant["id"])
            except (ValueError, TypeError):
                continue
            user = messages[index - 1] if index and messages[index - 1].get("role") == "user" else None
            if not user:
                continue
            try:
                user_id = self._uuid(user["id"])
            except (ValueError, TypeError):
                continue
            exists = self._execute("SELECT id,status,current_answer_revision_id,needs_update,content FROM messages WHERE id=%s AND chat_id=%s", (assistant_id, chat_id))
            is_processing = assistant.get("status") == "processing" or (not assistant.get("status") and assistant.get("mode") == "answer_question_job")
            revision = (assistant.get("answer_revisions") or [{}])[0]
            try:
                revision_id = self._uuid(revision.get("id"))
            except (ValueError, TypeError):
                revision_id = uuid5(assistant_id, "answer-revision-1")
            question_plan = assistant.get("question_plan") or {}
            status = "processing" if is_processing else "needs_clarification" if assistant.get("mode") == "question_clarification" else "insufficient_data" if assistant.get("mode") == "question_unsupported" else "processing_error" if assistant.get("status") == "failed" else "answered"
            metadata = {
                "mode": assistant.get("mode"),
                "trace_id": assistant.get("trace_id"),
                "trace": assistant.get("trace", []),
                "citations": citation_references(assistant.get("citations", [])),
            }
            result = {
                "structured_answer": strip_source_citation_payload(assistant.get("structured_answer")),
                "calculation_result": strip_source_citation_payload(assistant.get("calculation_result")),
                "answer_inputs": assistant.get("answer_inputs", []),
            }
            if exists:
                if is_processing:
                    if exists[0].get("status") in {"completed", "failed"}:
                        continue
                    self._execute("UPDATE messages SET content=%s,status='processing',needs_update=%s,updated_at=now() WHERE id=%s AND status='processing'", (assistant.get("body", ""), bool(assistant.get("needs_update")), assistant_id))
                    continue
                current_revision = exists[0].get("current_answer_revision_id")
                stored = exists[0]
                if (revision_id == current_revision and stored.get("status") == ("failed" if status == "processing_error" else "completed")
                        and bool(stored.get("needs_update")) == bool(assistant.get("needs_update")) and stored.get("content") == assistant.get("body", "")):
                    # Unchanged: every save of a session used to rewrite every finished answer of its chat.
                    continue
                incoming_id = revision_id
                incoming_exists = self._execute("SELECT 1 FROM answer_revisions WHERE id=%s", (incoming_id,))
                if not incoming_exists:
                    max_revision = self._execute("SELECT COALESCE(MAX(revision_no),0) AS value FROM answer_revisions WHERE message_id=%s", (assistant_id,))[0]["value"]
                    self._execute(
                        """INSERT INTO answer_revisions (id,chat_id,message_id,revision_no,answer_status,question_context,operation,result,answer_text,assessment,input_data_revision)
                           VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s::jsonb,%s)""",
                        (incoming_id, chat_id, assistant_id, int(max_revision) + 1, status, self._json({"document_id": assistant.get("document_id"), "question_plan": question_plan}), self._json(question_plan.get("operation") or {}), self._json(result), assistant.get("body", ""), self._json(metadata), 0),
                    )
                    for operand_index, operand in enumerate(assistant.get("answer_inputs") or []):
                        try:
                            evidence_revision_id = self._uuid(operand.get("evidence_revision_id"))
                        except (ValueError, TypeError):
                            continue
                        self._execute("INSERT INTO answer_inputs (answer_revision_id,evidence_revision_id,chat_id,role,param_key) VALUES (%s,%s,%s,'operand',%s) ON CONFLICT DO NOTHING", (incoming_id, evidence_revision_id, chat_id, f"operand_{operand_index + 1}"))
                elif status == "processing_error":
                    # Revisions are immutable: record the failure as a new one,
                    # once, and keep it when this snapshot is saved again.
                    current = self._execute("SELECT answer_status FROM answer_revisions WHERE id=%s", (current_revision,)) if current_revision else []
                    if current and current[0]["answer_status"] == "processing_error":
                        incoming_id = current_revision
                    else:
                        incoming_id = uuid4()
                        max_revision = self._execute("SELECT COALESCE(MAX(revision_no),0) AS value FROM answer_revisions WHERE message_id=%s", (assistant_id,))[0]["value"]
                        self._execute(
                            """INSERT INTO answer_revisions (id,chat_id,message_id,revision_no,answer_status,question_context,operation,result,answer_text,assessment,input_data_revision)
                               VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s::jsonb,%s)""",
                            (incoming_id, chat_id, assistant_id, int(max_revision) + 1, status, self._json({"document_id": assistant.get("document_id"), "question_plan": question_plan}), self._json(question_plan.get("operation") or {}), self._json(result), assistant.get("body", ""), self._json(metadata), 0),
                        )
                self._execute("UPDATE messages SET content=%s,status=%s,needs_update=%s,current_answer_revision_id=%s,updated_at=now() WHERE id=%s", (assistant.get("body", ""), "failed" if status == "processing_error" else "completed", bool(assistant.get("needs_update")), incoming_id, assistant_id))
                continue
            max_sequence_rows = self._execute("SELECT COALESCE(MAX(sequence_no),0) AS value FROM messages WHERE chat_id=%s", (chat_id,))
            sequence = int(max_sequence_rows[0]["value"]) + 1
            self._execute("INSERT INTO messages (id,chat_id,role,content,sequence_no,status) VALUES (%s,%s,'user',%s,%s,'accepted')", (user_id, chat_id, user.get("body", ""), sequence))
            self._execute("INSERT INTO messages (id,chat_id,role,content,reply_to_message_id,sequence_no,status,needs_update,current_answer_revision_id) VALUES (%s,%s,'assistant',%s,%s,%s,%s,%s,%s)", (assistant_id, chat_id, assistant.get("body", ""), user_id, sequence + 1, "processing" if is_processing else "failed" if status == "processing_error" else "completed", bool(assistant.get("needs_update")), revision_id))
            self._execute(
                """INSERT INTO answer_revisions (id,chat_id,message_id,revision_no,answer_status,question_context,operation,result,answer_text,assessment,input_data_revision)
                   VALUES (%s,%s,%s,1,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s::jsonb,%s)""",
                (revision_id, chat_id, assistant_id, status, self._json({"document_id": assistant.get("document_id"), "question_plan": question_plan}), self._json(question_plan.get("operation") or {}), self._json(result), assistant.get("body", ""), self._json(metadata), 0),
            )
            for operand_index, operand in enumerate(assistant.get("answer_inputs") or []):
                try:
                    evidence_revision_id = self._uuid(operand.get("evidence_revision_id"))
                except (ValueError, TypeError):
                    continue
                self._execute("INSERT INTO answer_inputs (answer_revision_id,evidence_revision_id,chat_id,role,param_key) VALUES (%s,%s,%s,'operand',%s) ON CONFLICT DO NOTHING", (revision_id, evidence_revision_id, chat_id, f"operand_{operand_index + 1}"))
            self._execute("UPDATE chats SET next_sequence_no=GREATEST(next_sequence_no,%s),updated_at=now() WHERE id=%s", (sequence + 2, chat_id))

    def put_idempotency_response(self, owner_id: UUID, route: str, key: str, request_hash: str, response: dict[str, Any]) -> None:
        self._execute(
            """INSERT INTO request_keys (owner_id,route,key,request_hash,response,expires_at)
               VALUES (%s,%s,%s,%s,%s::jsonb,now()+interval '24 hours')
               ON CONFLICT (owner_id,route,key) DO UPDATE SET request_hash=EXCLUDED.request_hash,response=EXCLUDED.response,expires_at=EXCLUDED.expires_at""",
            (owner_id, route, key, request_hash, self._json(response)),
        )

    def append_evidence_revision(
        self,
        *,
        chat_id: UUID,
        document_id: UUID,
        evidence_key: str,
        revision: dict[str, Any],
        expected_revision_id: UUID,
    ) -> None:
        """Append one correction without re-syncing the whole session graph."""
        with self.transaction():
            if not lock_owner(self.connection, self.owner_id):
                raise PermissionError("CHAT_NOT_FOUND")
            chat = self._execute(
                """SELECT c.id FROM chats c JOIN projects p ON p.id=c.project_id
                    WHERE c.id=%s AND c.owner_id=%s AND c.deleted_at IS NULL
                      AND p.owner_id=%s AND p.deleted_at IS NULL FOR UPDATE OF c""",
                (chat_id, self.owner_id, self.owner_id),
            )
            if not chat:
                raise PermissionError("CHAT_NOT_FOUND")
            rows = self._execute(
                """SELECT ce.id, ce.current_revision_id,
                          COALESCE(NULLIF(parent.semantic,'{}'::jsonb),ee.semantic) AS semantic
                     FROM chat_evidences ce
                     JOIN chat_sources cs ON cs.id=ce.chat_source_id
                     JOIN extracted_evidences ee ON ee.id=ce.extracted_evidence_id
                     JOIN source_regions sr ON sr.id=ee.source_region_id
                     JOIN evidence_revisions parent ON parent.id=ce.current_revision_id
                     JOIN document_versions dv ON dv.id=cs.document_version_id
                     JOIN documents d ON d.id=dv.document_id
                    WHERE ce.chat_id=%s AND d.id=%s
                      AND d.owner_id=%s AND d.deleted_at IS NULL
                      AND sr.meta->>'evidence_key'=%s
                    FOR UPDATE OF ce""",
                (chat_id, document_id, self.owner_id, evidence_key),
            )
            if not rows:
                raise ValueError("EVIDENCE_NOT_FOUND")
            current = rows[0]["current_revision_id"]
            if current != expected_revision_id:
                raise ValueError("EVIDENCE_REVISION_CONFLICT")
            self._execute(
                """INSERT INTO evidence_revisions
                    (id,chat_id,chat_evidence_id,revision_no,value_kind,numeric_value,
                     semantic,data_status,verification_status,action,reason,created_by)
                   VALUES (%s,%s,%s,
                           (SELECT COALESCE(MAX(revision_no),0)+1 FROM evidence_revisions WHERE chat_evidence_id=%s),
                           'number',%s::numeric,%s::jsonb,'valid','edited','edit',%s,%s)""",
                (
                    revision["id"],
                    chat_id,
                    rows[0]["id"],
                    rows[0]["id"],
                    revision["numeric_value"],
                    self._json(rows[0]["semantic"]),
                    revision["reason"],
                    self.owner_id,
                ),
            )
            self._execute(
                "UPDATE chat_evidences SET current_revision_id=%s WHERE id=%s",
                (revision["id"], rows[0]["id"]),
            )
            self._execute(
                """UPDATE messages SET needs_update=TRUE, updated_at=now()
                    WHERE chat_id=%s AND id IN (
                        SELECT ar.message_id FROM answer_revisions ar
                        JOIN answer_inputs ai ON ai.answer_revision_id=ar.id
                       WHERE ai.evidence_revision_id=%s
                    )""",
                (chat_id, expected_revision_id),
            )
            self._execute(
                "UPDATE chats SET data_revision=data_revision+1,updated_at=now() WHERE id=%s AND owner_id=%s",
                (chat_id, self.owner_id),
            )


__all__ = ["PostgresRuntimeStore"]
