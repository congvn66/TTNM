"""Account-scoped recovery of archived metadata; original files remain immutable."""

from datetime import datetime
from typing import Literal
from uuid import UUID
import psycopg
from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, field_validator
from report_qa.config import settings
from report_qa.infrastructure.postgres.archive_store import (
    ArchiveError,
    PostgresArchiveStore,
)
from .auth import owner_id_for_request
from .user_messages import user_error

router = APIRouter(prefix="/api/v1/trash", tags=["trash"])
Kind = Literal["project", "session", "document", "folder"]


class BlockedBy(BaseModel):
    kind: Kind
    id: UUID


class TrashItem(BaseModel):
    operation_id: UUID
    resource_kind: Kind
    resource_id: UUID
    display_name: str
    archived_at: datetime
    counts: dict[str, int]
    context: dict[str, UUID | None]
    blocked_by: BlockedBy | None = None
    status: Literal["archived"] = "archived"


class TrashListResponse(BaseModel):
    items: list[TrashItem]
    next_cursor: str | None = None


class RestoreRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        if value is not None and not value.strip():
            raise ValueError("name must not be blank")
        return value.strip() if value is not None else None


class RestoreResponse(BaseModel):
    operation_id: UUID
    resource_kind: Kind
    resource_id: UUID
    display_name: str
    status: Literal["restored", "already_restored"]
    counts: dict[str, int]
    reading_jobs: list[UUID]
    context: dict[str, UUID | None] = Field(default_factory=dict)


def _store(request):
    if settings.persistence_backend != "postgres":
        raise user_error(503, "TRASH_UNAVAILABLE")
    return PostgresArchiveStore(settings.database_url, owner_id_for_request(request))


def _private(response):
    response.headers.update(
        {
            "Cache-Control": "private, no-store",
            "Pragma": "no-cache",
            "Vary": "Cookie, Authorization",
        }
    )


@router.get(
    "",
    response_model=TrashListResponse,
    summary="List recoverable items belonging to the signed-in owner",
)
def list_trash(
    request: Request,
    response: Response,
    kind: Literal["all", "project", "session", "document", "folder"] = "all",
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=30, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=500),
):
    _private(response)
    try:
        return _store(request).list(
            kind=kind, query=q.strip(), limit=limit, cursor=cursor
        )
    except ArchiveError as error:
        raise user_error(error.status, error.code) from error
    except psycopg.errors.UndefinedTable as error:
        raise user_error(503, "TRASH_UNAVAILABLE") from error


@router.post(
    "/{operation_id}/restore",
    response_model=RestoreResponse,
    summary="Atomically restore the exact members of one archive operation",
)
def restore_item(
    operation_id: UUID, payload: RestoreRequest, request: Request, response: Response
):
    _private(response)
    try:
        return _store(request).restore(operation_id, name=payload.name)
    except ArchiveError as error:
        raise user_error(error.status, error.code) from error
    except psycopg.errors.UniqueViolation as error:
        constraint = error.diag.constraint_name or ""
        raise user_error(
            409,
            (
                "FOLDER_NAME_CONFLICT"
                if constraint.startswith("folders_")
                else "PROJECT_NAME_CONFLICT"
            ),
        ) from error
    except psycopg.errors.UndefinedTable as error:
        raise user_error(503, "TRASH_UNAVAILABLE") from error
