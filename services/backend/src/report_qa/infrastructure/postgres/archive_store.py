"""Recoverable metadata archives with exact membership and owner-scoped restore."""

from __future__ import annotations
import base64
import json
from datetime import datetime
from uuid import UUID, uuid4
from psycopg.types.json import Jsonb
from .connections import connection as database_connection
from .owner_transaction import lock_owner
from .job_queue import PostgresJobQueue, cancel_resource_jobs
from report_qa.config import DEFAULT_PROJECT_NAMES

TABLES = {
    "project": ("projects", "name"),
    "session": ("chats", "title"),
    "document": ("documents", "title"),
    "folder": ("folders", "name"),
}
MEMBER_TABLES = ("projects", "chats", "folders", "documents")


class ArchiveError(RuntimeError):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.code = code
        self.status = status


def _ids(values):
    return [UUID(str(v)) for v in values]


def _scope_lock(connection, owner_id):
    if not lock_owner(connection, owner_id):
        raise ArchiveError("ARCHIVE_NOT_FOUND", 404)
    connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,711))", (str(owner_id),)
    )


def _result(row, *, status="archived"):
    return {
        "operation_id": str(row["id"]),
        "resource_kind": row["resource_kind"],
        "resource_id": str(row["resource_id"]),
        "display_name": row["display_name"],
        "status": status,
        "counts": {table: len(ids) for table, ids in row["members"].items()},
    }


def archive_resource(
    connection, *, owner_id, kind, resource_id, include_documents=False, chat_id=None
):
    owner_id, resource_id = UUID(str(owner_id)), UUID(str(resource_id))
    if kind not in TABLES:
        raise ValueError("Unknown resource kind")
    _scope_lock(connection, owner_id)
    table, label = TABLES[kind]
    if kind == "document" and chat_id is not None:
        linked = connection.execute(
            """SELECT c.id FROM chats c JOIN chat_documents cd ON cd.chat_id=c.id
            JOIN document_versions dv ON dv.id=cd.document_version_id
            WHERE c.id=%s AND c.owner_id=%s AND dv.document_id=%s FOR UPDATE OF c""",
            (chat_id, owner_id, resource_id),
        ).fetchone()
        if not linked:
            raise ArchiveError("DOCUMENT_NOT_FOUND", 404)
    root = connection.execute(
        f"SELECT * FROM {table} WHERE id=%s AND owner_id=%s FOR UPDATE",
        (resource_id, owner_id),
    ).fetchone()
    if not root:
        raise ArchiveError("ARCHIVE_NOT_FOUND", 404)
    if root["deleted_at"] is not None:
        old = connection.execute(
            "SELECT * FROM archive_operations WHERE owner_id=%s AND restored_at IS NULL AND members @> %s ORDER BY archived_at DESC LIMIT 1",
            (owner_id, Jsonb({table: [str(resource_id)]})),
        ).fetchone()
        if old:
            return _result(old)
        return {
            "operation_id": None,
            "resource_id": str(resource_id),
            "status": "archived",
            "counts": {},
        }
    if kind == "project" and root["name"] in DEFAULT_PROJECT_NAMES:
        raise ArchiveError("PROJECT_DEFAULT_ARCHIVE")
    members = {name: [] for name in MEMBER_TABLES}
    members[table] = [resource_id]
    context = {}
    if kind == "project":
        members["chats"] = [
            r["id"]
            for r in connection.execute(
                "SELECT id FROM chats WHERE project_id=%s AND owner_id=%s AND deleted_at IS NULL ORDER BY id FOR UPDATE",
                (resource_id, owner_id),
            ).fetchall()
        ]
        docs = connection.execute(
            """SELECT d.id FROM documents d WHERE d.owner_id=%s AND d.deleted_at IS NULL AND
            (EXISTS(SELECT 1 FROM project_documents pd WHERE pd.document_id=d.id AND pd.project_id=%s AND pd.owner_id=%s)
             OR EXISTS(SELECT 1 FROM chat_documents cd JOIN document_versions dv ON dv.id=cd.document_version_id
                        JOIN chats c ON c.id=cd.chat_id WHERE dv.document_id=d.id AND c.project_id=%s AND c.owner_id=%s AND c.deleted_at IS NULL))
            ORDER BY d.id FOR UPDATE""",
            (owner_id, resource_id, owner_id, resource_id, owner_id),
        ).fetchall()
        if docs and not include_documents:
            raise ArchiveError("PROJECT_NOT_EMPTY")
        members["documents"] = [r["id"] for r in docs]
        if (
            members["documents"]
            and connection.execute(
                """SELECT 1 FROM chat_documents cd JOIN document_versions dv ON dv.id=cd.document_version_id
              JOIN chats c ON c.id=cd.chat_id WHERE dv.document_id=ANY(%s::uuid[]) AND c.owner_id=%s AND c.deleted_at IS NULL
              AND c.project_id IS DISTINCT FROM %s LIMIT 1""",
                (members["documents"], owner_id, resource_id),
            ).fetchone()
        ):
            raise ArchiveError("PROJECT_SHARED_DOCUMENT")
        members["folders"] = [
            r["id"]
            for r in connection.execute(
                "SELECT id FROM folders WHERE project_id=%s AND owner_id=%s AND deleted_at IS NULL ORDER BY id FOR UPDATE",
                (resource_id, owner_id),
            ).fetchall()
        ]
    elif kind == "session":
        context = {
            "project_id": str(root["project_id"]) if root["project_id"] else None
        }
    elif kind == "folder":
        context = {
            "project_id": str(root["project_id"]),
            "parent_id": str(root["parent_id"]) if root["parent_id"] else None,
        }
        members["folders"] = [
            r["id"]
            for r in connection.execute(
                """WITH RECURSIVE subtree AS (
            SELECT id FROM folders WHERE id=%s AND owner_id=%s AND deleted_at IS NULL
            UNION SELECT f.id FROM folders f JOIN subtree p ON p.id=f.parent_id WHERE f.owner_id=%s AND f.deleted_at IS NULL)
            SELECT id FROM subtree""",
                (resource_id, owner_id, owner_id),
            ).fetchall()
        ]
    else:
        project = connection.execute(
            "SELECT project_id FROM project_documents WHERE document_id=%s AND owner_id=%s ORDER BY added_at LIMIT 1",
            (resource_id, owner_id),
        ).fetchone()
        if chat_id is None:
            chat = connection.execute(
                """SELECT c.id FROM chats c JOIN chat_documents cd ON cd.chat_id=c.id JOIN document_versions dv ON dv.id=cd.document_version_id
                WHERE dv.document_id=%s AND c.owner_id=%s ORDER BY c.deleted_at NULLS FIRST,c.created_at LIMIT 1""",
                (resource_id, owner_id),
            ).fetchone()
            chat_id = chat["id"] if chat else None
        context = {
            "project_id": str(project["project_id"]) if project else None,
            "chat_id": str(chat_id) if chat_id else None,
        }
    stamp = connection.execute("SELECT now() AS stamp").fetchone()["stamp"]
    operation = connection.execute(
        """INSERT INTO archive_operations(owner_id,resource_kind,resource_id,display_name,archived_at,members,context)
        VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (
            owner_id,
            kind,
            resource_id,
            root[label],
            stamp,
            Jsonb(
                {
                    name: [str(v) for v in values]
                    for name, values in members.items()
                    if values
                }
            ),
            Jsonb(context),
        ),
    ).fetchone()
    for name, values in members.items():
        if values:
            extra = ",version=version+1" if name == "folders" else ""
            changed = connection.execute(
                f"UPDATE {name} SET deleted_at=%s,updated_at=now(){extra} WHERE id=ANY(%s::uuid[]) AND owner_id=%s AND deleted_at IS NULL",
                (stamp, values, owner_id),
            ).rowcount
            if changed != len(values):
                raise ArchiveError("ARCHIVE_STATE_CHANGED")
    moved = 0
    if kind == "folder":
        moved = connection.execute(
            "UPDATE project_documents SET folder_id=NULL,version=version+1 WHERE owner_id=%s AND folder_id=ANY(%s::uuid[])",
            (owner_id, members["folders"]),
        ).rowcount
    uploads = connection.execute(
        """UPDATE upload_intents SET status='cancelled',updated_at=now(),
            cleanup_after=GREATEST(COALESCE(cleanup_after,now()),now()+interval '15 minutes')
        WHERE owner_id=%s AND status IN ('created','finalizing','validating') AND
          (project_id=ANY(%s::uuid[]) OR target_chat_id=ANY(%s::uuid[]) OR folder_id=ANY(%s::uuid[]) OR document_id=ANY(%s::uuid[])) RETURNING id""",
        (
            owner_id,
            members["projects"],
            members["chats"],
            members["folders"],
            members["documents"],
        ),
    ).fetchall()
    if members["chats"] or members["documents"] or uploads:
        cancel_resource_jobs(
            connection,
            owner_id=owner_id,
            chat_ids=members["chats"],
            document_ids=members["documents"],
            upload_ids=[r["id"] for r in uploads],
        )
    result = _result(operation)
    result.update(
        archived_folder_ids=[str(v) for v in members["folders"]], documents_moved=moved
    )
    return result


class PostgresArchiveStore:
    def __init__(self, database_url, owner_id):
        self.database_url = database_url
        self.owner_id = UUID(str(owner_id))

    def _connect(self):
        return database_connection(self.database_url)

    def archive(self, kind, resource_id, **options):
        with self._connect() as c:
            return archive_resource(
                c, owner_id=self.owner_id, kind=kind, resource_id=resource_id, **options
            )

    def _blocked(self, connection, rows):
        active = {}
        for table, key in (
            ("projects", "project_id"),
            ("chats", "chat_id"),
            ("folders", "parent_id"),
        ):
            ids = list(
                {UUID(str(r["context"][key])) for r in rows if r["context"].get(key)}
            )
            active[key] = (
                {
                    str(r["id"])
                    for r in connection.execute(
                        f"SELECT id FROM {table} WHERE owner_id=%s AND id=ANY(%s::uuid[]) AND deleted_at IS NULL",
                        (self.owner_id, ids),
                    ).fetchall()
                }
                if ids
                else set()
            )
        for row in rows:
            row["blocked_by"] = next(
                (
                    {"kind": kind, "id": str(row["context"][key])}
                    for key, kind in (
                        ("project_id", "project"),
                        ("chat_id", "session"),
                        ("parent_id", "folder"),
                    )
                    if row["context"].get(key)
                    and str(row["context"][key]) not in active[key]
                ),
                None,
            )

    def list(self, *, kind="all", query="", limit=30, cursor=None):
        if kind != "all" and kind not in TABLES:
            raise ArchiveError("INVALID_TRASH_FILTER", 422)
        args = [self.owner_id, kind, kind, query, query]
        where = ""
        if cursor:
            try:
                data = json.loads(
                    base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
                )
                at = datetime.fromisoformat(data["at"])
                identifier = UUID(data["id"])
                if at.tzinfo is None:
                    raise ValueError()
            except (ValueError, KeyError, TypeError, UnicodeDecodeError) as exc:
                raise ArchiveError("INVALID_TRASH_CURSOR", 422) from exc
            where = " AND (archived_at,id)<(%s,%s)"
            args.extend([at, identifier])
        limit = max(1, min(int(limit), 100))
        args.append(limit + 1)
        with self._connect() as c:
            rows = c.execute(
                """SELECT * FROM archive_operations WHERE owner_id=%s AND restored_at IS NULL
                AND (%s='all' OR resource_kind=%s) AND (%s='' OR strpos(lower(display_name),lower(%s))>0)"""
                + where
                + " ORDER BY archived_at DESC,id DESC LIMIT %s",
                tuple(args),
            ).fetchall()
            more = len(rows) > limit
            rows = rows[:limit]
            self._blocked(c, rows)
        items = [
            {
                **_result(r),
                "archived_at": r["archived_at"].isoformat(),
                "context": r["context"],
                "blocked_by": r["blocked_by"],
            }
            for r in rows
        ]
        next_cursor = None
        if more and rows:
            last = rows[-1]
            next_cursor = (
                base64.urlsafe_b64encode(
                    json.dumps(
                        {"at": last["archived_at"].isoformat(), "id": str(last["id"])}
                    ).encode()
                )
                .decode()
                .rstrip("=")
            )
        return {"items": items, "next_cursor": next_cursor}

    def restore(self, operation_id, *, name=None):
        with self._connect() as c:
            _scope_lock(c, self.owner_id)
            row = c.execute(
                "SELECT * FROM archive_operations WHERE id=%s AND owner_id=%s FOR UPDATE",
                (operation_id, self.owner_id),
            ).fetchone()
            if not row:
                raise ArchiveError("ARCHIVE_NOT_FOUND", 404)
            if row["restored_at"] is not None:
                return {**_result(row, status="already_restored"), "reading_jobs": []}
            self._blocked(c, [row])
            if row["blocked_by"]:
                raise ArchiveError("ARCHIVE_PARENT_REQUIRED")
            members = {table: _ids(values) for table, values in row["members"].items()}
            if any(t not in MEMBER_TABLES for t in members) or row[
                "resource_id"
            ] not in members.get(TABLES[row["resource_kind"]][0], []):
                raise ArchiveError("ARCHIVE_STATE_CHANGED")
            if name is not None and (
                row["resource_kind"] not in {"project", "folder"}
                or not name.strip()
                or len(name.strip()) > 120
            ):
                raise ArchiveError("INVALID_RESTORE_NAME", 422)
            if (
                name
                and row["resource_kind"] == "project"
                and name.strip() in DEFAULT_PROJECT_NAMES
            ):
                raise ArchiveError("PROJECT_NAME_CONFLICT")
            for table in MEMBER_TABLES:
                values = members.get(table, [])
                if not values:
                    continue
                locked = c.execute(
                    f"SELECT id,deleted_at FROM {table} WHERE owner_id=%s AND id=ANY(%s::uuid[]) ORDER BY id FOR UPDATE",
                    (self.owner_id, values),
                ).fetchall()
                if len(locked) != len(values) or any(
                    v["deleted_at"] != row["archived_at"] for v in locked
                ):
                    raise ArchiveError("ARCHIVE_STATE_CHANGED")
                assignments = "deleted_at=NULL,updated_at=now()" + (
                    ",version=version+1" if table == "folders" else ""
                )
                params = []
                if name and table == TABLES[row["resource_kind"]][0]:
                    assignments += ",name=CASE WHEN id=%s THEN %s ELSE name END"
                    params.extend([row["resource_id"], name.strip()])
                    if table == "folders":
                        assignments += ",normalized_name=CASE WHEN id=%s THEN %s ELSE normalized_name END"
                        params.extend(
                            [
                                row["resource_id"],
                                " ".join(name.strip().casefold().split()),
                            ]
                        )
                c.execute(
                    f"UPDATE {table} SET {assignments} WHERE owner_id=%s AND id=ANY(%s::uuid[]) AND deleted_at=%s",
                    (*params, self.owner_id, values, row["archived_at"]),
                )
            jobs = self._resume_readings(c, row, members)
            c.execute(
                "UPDATE archive_operations SET restored_at=now() WHERE id=%s AND owner_id=%s",
                (row["id"], self.owner_id),
            )
            return {
                **_result(row, status="restored"),
                "reading_jobs": jobs,
                "context": row["context"],
            }

    def _resume_readings(self, c, operation, members):
        rows = c.execute(
            """SELECT DISTINCT ON(d.id) d.id AS document_id,c.id AS chat_id,dv.id AS version_id
            FROM documents d JOIN document_versions dv ON dv.document_id=d.id JOIN chat_documents cd ON cd.document_version_id=dv.id
            JOIN chats c ON c.id=cd.chat_id WHERE d.owner_id=%s AND c.owner_id=%s AND d.deleted_at IS NULL AND c.deleted_at IS NULL
              AND (d.id=ANY(%s::uuid[]) OR c.id=ANY(%s::uuid[]))
              AND NOT EXISTS(SELECT 1 FROM extraction_runs er WHERE er.document_version_id=dv.id AND er.scope='base_document' AND er.status='completed')
              AND NOT EXISTS(SELECT 1 FROM jobs j WHERE j.owner_id=d.owner_id AND j.kind='extract_document' AND j.status IN ('queued','running') AND j.payload->>'document_id'=d.id::text)
            ORDER BY d.id,dv.version_no DESC,c.updated_at DESC""",
            (
                self.owner_id,
                self.owner_id,
                members.get("documents", []),
                members.get("chats", []),
            ),
        ).fetchall()
        result = []
        queue = PostgresJobQueue(self.database_url)
        for item in rows:
            c.execute(
                "UPDATE extraction_runs SET status='queued',completed_at=NULL,error_code=NULL WHERE document_version_id=%s AND scope='base_document' AND status<>'completed'",
                (item["version_id"],),
            )
            c.execute(
                "UPDATE document_versions SET status='uploaded' WHERE id=%s AND status<>'ready'",
                (item["version_id"],),
            )
            c.execute(
                "UPDATE chat_documents SET status='queued',error_code=NULL,updated_at=now() WHERE chat_id=%s AND document_version_id=%s",
                (item["chat_id"], item["version_id"]),
            )
            job = queue.enqueue(
                owner_id=self.owner_id,
                chat_id=item["chat_id"],
                kind="extract_document",
                dedup_key=f"restore-read:{operation['id']}:{item['document_id']}",
                payload={
                    "session_id": str(item["chat_id"]),
                    "document_id": str(item["document_id"]),
                    "owner_id": str(self.owner_id),
                    "trace_id": str(uuid4()),
                },
                connection=c,
            )
            result.append(job["id"])
        return result
