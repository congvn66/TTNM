"""FastAPI entrypoint for the single document-QA production flow."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
import unicodedata
from contextlib import asynccontextmanager
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4, uuid5

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, model_validator
from pypdf import PdfReader
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.formparsers import MultiPartException
from pypdf.errors import FileNotDecryptedError

from report_qa.application.chart_tool import CHART_READER_VERSION, current_chart_reads, read_chart_region
from report_qa.api.ai_provider import chart_reader_backend
from report_qa.api.file_stream import stream_original
from report_qa.application.evidence_extraction import extract_pdf_artifact
from report_qa.application.chart_reading import ChartReadRequest, PdfVectorChartReader
from report_qa.application.docling_extraction import warm_up_in_background as warm_up_docling
from report_qa.application.deplot_reading import DeplotChartReader
from report_qa.application.file_formats import FileFormatError, MAX_DOCUMENT_BYTES, MAX_PDF_PAGES, inspect_document, verify_declared_format
from report_qa.application.native_document import build_native_representation, read_xlsx_range
from report_qa.application.native_answer import answer_native_document
from report_qa.application.conversation_context import history_for_document
from report_qa.application.source_contract import validate_document_representation, validate_source_region
from report_qa.application.p0_pipeline import calculation_answer, execute_calculation, resolve_evidence
from report_qa.application.question_planner import build_catalog, plan_question
from report_qa.application.text_safety import storable
from report_qa.api.document_assistant_flow import answer_document, extraction_marker, flag_if_inputs_changed, recalculate, with_chart_batches
from report_qa.application.document_assistant import AssistantError
from report_qa.domain.contracts import validate_calculation_result_v1, validate_question_plan_v2
from .ai_provider import ProviderError, _load_local_env, assistant_mode, live_provider, planner_client, provider_mode
from .conversation import ConversationPageResponse, local_conversation_page
from report_qa.infrastructure.postgres.conversation_store import PostgresConversationStore
from .jobs import router as jobs_router
from .library import router as library_router
from .trash import router as trash_router
from report_qa.infrastructure.postgres.archive_store import ArchiveError
from report_qa.infrastructure.postgres.guest_quota import GuestQuotaExceeded
from report_qa.infrastructure.postgres.schema_contract import DatabaseSchemaMismatch
from .auth import DEMO_OWNER_ID, guest_upload_slot, owner_id_for_request, router as auth_router, settings_router as auth_settings_router, web_origins
from .devices import router as auth_sessions_router
from .uploads import router as uploads_router
from .extraction_slots import ExtractionSlots
from .user_messages import MESSAGES, error_detail, user_error
from .number_input import AmbiguousNumberError, TypedNumberError, decimal_separator, display_number, document_number_locale, exact_number, read_typed_number
from report_qa.infrastructure.observability import begin_timings, reset_timings, timed
from report_qa.config import DEFAULT_PROJECT_NAMES, settings
from report_qa.infrastructure.postgres import postgres_health
from report_qa.infrastructure.integrations import readiness as integration_readiness
from report_qa.infrastructure.integrations import reextraction_status, runtime_capabilities
from report_qa.infrastructure.postgres.runtime_store import PostgresRuntimeStore
from report_qa.infrastructure.postgres.job_queue import PostgresJobQueue
from .session_storage import (
    EXTRACTION_ROOT,
    MEMORY_ONLY_FIELDS,
    UPLOAD_ROOT,
    catalog_lock,
    document_path,
    extraction_path,
    load_catalog,
    number_log_name,
    number_state_path,
    record_chart_reads,
    record_number_events,
    save_catalog as disk_save_catalog,
    utc_now,
)
from .number_state import ReadingNotCurrent, apply_event, edit_event, replay, run_id_of
from .object_storage_runtime import (
    ObjectStorageError,
    cache_pdf,
    cache_document,
    document_storage_key,
    object_storage,
    pdf_storage_key,
    read_extraction,
    persist_extraction_cache,
    persist_pdf_cache,
    persist_document_cache,
    storage_health,
    uses_remote_object_storage,
)


logger = logging.getLogger("report_qa.flow")
logger.setLevel(logging.INFO)
if not logger.handlers:
    _flow_handler = logging.StreamHandler()
    _flow_handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_flow_handler)
logger.propagate = False


def flow_log(event: str, **fields: Any) -> None:
    """Emit a compact, grep-friendly audit record without document contents."""
    payload = json.dumps(fields, ensure_ascii=False, separators=(",", ":"), default=str)
    logger.info("FLOW %s %s", event, payload)


def ai_failure(code: str, internal: str, trace_id: str, http_status: int | None = None) -> HTTPException:
    """A 502 with a user message; the internal reason goes only to the server log."""
    flow_log("AI_FAILURE", trace_id=trace_id, code=code, http_status=http_status, reason=internal)
    detail: dict[str, Any] = {**error_detail(code if code in MESSAGES else "AI_FAILED"), "code": code, "trace_id": trace_id}
    if http_status is not None:
        detail["provider_http_status"] = http_status
    return HTTPException(status_code=502, detail=detail)


def trace_event(stage: str, status: str, **fields: Any) -> dict[str, Any]:
    return {"stage": stage, "status": status, "at": utc_now(), **fields}


OPENAPI_TAGS = [
    {"name": "trash", "description": "Owner-scoped archive history and atomic recovery; originals and revisions remain immutable."},
    {
        "name": "runtime",
        "description": "Runtime probe va lien ket den UI/Swagger. Health khong nam duoi /api/v1 de giu probe don gian.",
    },
    {
        "name": "sessions",
        "description": "Luồng PDF -> extraction -> retrieval -> AI (tuy chon) -> persistence. Moi message tra trace_id va co the doc trace da luu.",
    },
    {
        "name": "documents",
        "description": "Compatibility upload vao session local legacy; dung sessions API cho luong moi.",
    },
    {
        "name": "auth",
        "description": "Email/password account lifecycle. Session token chi nam trong HttpOnly cookie; khong tra bearer token.",
    },
    {
        "name": "settings",
        "description": "Profile va user preferences, owner-scoped theo auth session.",
    },
    {
        "name": "jobs",
        "description": "Durable PostgreSQL job state, append-only events, retry va cancel.",
    },
    {
        "name": "library",
        "description": "Folder/library primitives; tat ca thao tac phai filter theo owner.",
    },
]

OPENAPI_COMMON_ERRORS = {
    404: {"description": "Resource khong ton tai hoac khong thuoc owner local."},
    409: {"description": "State chua san sang, vi du extraction chua xong."},
    422: {"description": "Payload/du lieu khong hop le hoac khong co evidence du manh."},
}


class RuntimeResponse(BaseModel):
    service: str
    status: str
    ui_url: str
    swagger_url: str
    openapi_url: str
    health_url: str
    readiness_url: str


class HealthResponse(BaseModel):
    status: str
    adapter: str
    durability: str
    ai_mode: str
    ai_model: str
    persistence_backend: str
    database: dict[str, Any]
    storage: dict[str, Any]
    capabilities: dict[str, Any]
    readiness: dict[str, Any]
    assistant_mode: str | None = None
    assistant_provider: str | None = None
    assistant_model: str | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Without the durable queue, extraction runs as an in-process background
    # task; documents left "queued" by a restart would stay queued forever.
    # With the queue, the worker owns unfinished jobs.
    if durable_job_queue is None:
        resume_interrupted_extractions()
        # This process reads the PDFs itself: load Docling's models before the first upload needs them.
        warm_up_docling()
    yield


app = FastAPI(
    title="Report QA API",
    version="0.1.0",
    summary="Traceable PDF QA API",
    description=(
        "API vertical slice de theo doi data flow cua SourceLens. "
        "Moi request co X-Trace-Id; chat trace duoc luu cung assistant message. "
        "Swagger mo ta mot luong chinh: session -> document -> question -> grounded answer."
    ),
    openapi_tags=OPENAPI_TAGS,
    lifespan=lifespan,
)
app.include_router(jobs_router)
app.include_router(library_router)
app.include_router(trash_router)
app.include_router(auth_router)
app.include_router(auth_settings_router)
app.include_router(auth_sessions_router)
app.include_router(uploads_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=web_origins(),
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    allow_credentials=True,
    expose_headers=["X-Trace-Id","X-Persistence-Backend","Server-Timing"],
)

@app.exception_handler(DatabaseSchemaMismatch)
def database_schema_error_handler(request: Request,error: DatabaseSchemaMismatch) -> JSONResponse:
    flow_log("SCHEMA_WRITE_REJECTED",current_revisions=error.revisions)
    return JSONResponse(status_code=503,content={"detail":error_detail(error.code)})


@app.exception_handler(GuestQuotaExceeded)
def guest_quota_error_handler(request: Request,error: GuestQuotaExceeded) -> JSONResponse:
    return JSONResponse(status_code=429,content={"detail":error_detail(error.code)})


@app.exception_handler(ArchiveError)
def archive_error_handler(request: Request,error: ArchiveError) -> JSONResponse:
    return JSONResponse(status_code=error.status,content={"detail":error_detail(error.code)})


@app.exception_handler(ObjectStorageError)
def object_storage_error_handler(request: Request, error: ObjectStorageError) -> JSONResponse:
    cause = error.__cause__ or error
    flow_log("OBJECT_STORAGE_FAILURE",trace_id=trace_id_for(request) if request is not None else None,cause_type=type(cause).__name__,
             errno=getattr(cause,"errno",None),winerror=getattr(cause,"winerror",None))
    return JSONResponse(status_code=503, content={"detail": error_detail("OBJECT_STORAGE_UNAVAILABLE")})


_HTTP_CODES = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


@app.exception_handler(StarletteHTTPException)
async def http_error_handler(request: Request, exc: StarletteHTTPException) -> Response:
    # Starlette refuses a multipart body it cannot parse (e.g. a part header
    # longer than python-multipart's 4 KB limit, which a long file name makes)
    # before any endpoint runs. Give it the same JSON shape as other upload errors.
    if isinstance(exc.__context__, MultiPartException):
        return JSONResponse(status_code=exc.status_code, content={"detail": error_detail("UPLOAD_FORM_INVALID")})
    if not isinstance(exc.detail, dict):
        # Raised by the framework (unknown path, wrong method): no code of ours yet.
        exc = StarletteHTTPException(exc.status_code, error_detail(_HTTP_CODES.get(exc.status_code, "HTTP_ERROR")), exc.headers)
    return await http_exception_handler(request, exc)


@app.exception_handler(ReadingNotCurrent)
def reading_not_current_handler(_: Request, exc: ReadingNotCurrent) -> JSONResponse:
    flow_log("READING_NOT_CURRENT", document_id=exc.document_id, extraction_run_id=exc.run_id)
    return JSONResponse(status_code=409, content={"detail": error_detail("EXTRACTION_NOT_READY")})


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": {**error_detail("REQUEST_INVALID"), "errors": jsonable_encoder(exc.errors())}})


@app.exception_handler(Exception)
async def internal_error_handler(request: Request, exc: Exception) -> JSONResponse:
    trace_id = getattr(request.state, "trace_id", None)
    logger.error("Unhandled %s on %s %s (trace %s)", type(exc).__name__, request.method, request.url.path, trace_id, exc_info=exc)
    response = JSONResponse(status_code=500, content={"detail": {**error_detail("INTERNAL_ERROR"), "trace_id": trace_id}})
    # Starlette answers an unhandled error outside CORSMiddleware, so this response would have no CORS
    # headers and the browser would report a network error ("Không kết nối được") instead of this one.
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") in web_origins():
        response.headers.update({"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Credentials": "true", "Vary": "Origin"})
    if trace_id:
        response.headers["X-Trace-Id"] = trace_id
    return response


@app.get(
    "/",
    tags=["runtime"],
    summary="Runtime entrypoint",
    description="Tra ve trang thai service va cac URL UI, Swagger, OpenAPI, health de kiem tra nhanh server nao dang chay.",
    response_model=RuntimeResponse,
    response_description="Runtime links va service status.",
)
def root() -> dict[str, Any]:
    """Human-friendly local entrypoint; the React UI is served separately."""
    return {
        "service": "Report QA API",
        "status": "ok",
        "ui_url": "http://127.0.0.1:4173",
        "swagger_url": "/docs",
        "openapi_url": "/openapi.json",
        "health_url": "/health",
        "readiness_url": "/health/ready",
    }


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)


# Read extractor/chart-reader settings from .env too, before they are used.
_load_local_env()
MAX_PDF_BYTES = 100 * 1024 * 1024
MAX_FILE_NAME_CHARS = 255
# Control and text-direction characters: U+202E alone can show "fdp.exe" as
# "exe.pdf" in the document list.
_HIDDEN_NAME_CHARACTERS = re.compile("[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
# A stable owner keeps the current single-user demo compatible with the
# normalized users/chats foreign keys until auth is enabled.
LOCAL_OWNER_ID = str(DEMO_OWNER_ID)
_chart_backend = chart_reader_backend()
if _chart_backend == "deplot":
    chart_reader = DeplotChartReader()
elif _chart_backend == "gemini":
    chart_reader = DeplotChartReader()  # legacy chart-read endpoint; gemini uses chart_tool flow
else:
    chart_reader = PdfVectorChartReader()


def _load_extraction_for_persistence(document: dict[str, Any]) -> dict[str, Any] | None:
    try:
        return read_extraction(document["extraction_name"])
    except (KeyError, OSError, json.JSONDecodeError):
        return None


postgres_runtime = (
    PostgresRuntimeStore(settings.database_url, LOCAL_OWNER_ID, extraction_root=EXTRACTION_ROOT)
    if settings.persistence_backend == "postgres"
    else None
)
durable_job_queue = PostgresJobQueue(settings.database_url) if postgres_runtime else None
# PostgreSQL is the source of truth in cutover mode. Do not hydrate every
# session/revision graph while importing the ASGI module: Supabase network
# latency would make uvicorn appear frozen as the workspace grows. Individual
# requests load only the session they address; the in-process catalog remains
# a short-lived background-task cache.
catalog = {"sessions": {}} if postgres_runtime else load_catalog()


def _runtime_for_owner(owner_id: str | UUID) -> PostgresRuntimeStore:
    return PostgresRuntimeStore(settings.database_url, str(owner_id), extraction_root=EXTRACTION_ROOT)


def save_catalog(value: dict[str, Any], owner_id: str | UUID | None = None) -> None:
    if postgres_runtime:
        selected_owner = owner_id
        if selected_owner is None:
            sessions = list(value.get("sessions", {}).values())
            if sessions:
                selected = max(sessions, key=lambda item: item.get("updated_at", ""))
                selected_owner = selected.get("owner_id", LOCAL_OWNER_ID)
        owner = str(selected_owner or LOCAL_OWNER_ID)
        try:
            _runtime_for_owner(owner).sync_catalog(value, extraction_loader=_load_extraction_for_persistence)
        except Exception:
            # The database refused this snapshot. Drop the owner's cached
            # sessions, so the next request reloads good rows instead of
            # failing on the same data again.
            with catalog_lock:
                for session_id in [key for key, item in value.get("sessions", {}).items() if str(item.get("owner_id")) == owner]:
                    value["sessions"].pop(session_id, None)
            raise
    else:
        disk_save_catalog(value)


class ScratchSession(dict):
    """A copy of a session that a request may change but must not save (the worker's answer run)."""


def save_session(session: dict[str, Any], owner_id: str | UUID | None = None) -> None:
    """Persist this request's own session object.

    With PostgreSQL, get_session gives every request a fresh copy and puts it
    in the shared cache, replacing the copy of a request still running.
    Saving the shared cache then wrote the newer copy and lost the older
    request's change (parallel uploads kept one document row of eight).
    Saving the object the request changed has no such race: a save only adds
    or updates rows, it does not remove what another copy lacks.
    """
    if isinstance(session, ScratchSession):
        return
    owner = owner_id if owner_id is not None else session.get("owner_id", LOCAL_OWNER_ID)
    if not postgres_runtime:
        save_catalog(catalog, owner)
        return
    try:
        save_catalog({"sessions": {session["id"]: session}}, owner)
    except Exception:
        # The next request reloads this session from the database instead of reusing a refused copy.
        with catalog_lock:
            if catalog["sessions"].get(session["id"]) is session:
                catalog["sessions"].pop(session["id"], None)
        raise


def _save_with_job(session: dict[str, Any], *, kind: str, dedup_key: str, payload: dict[str, Any], input_data_revision: int | None = None,
                   prepare=None) -> dict[str, Any]:
    """Save the session and queue one job for it in one transaction; returns the job. Needs the durable queue.

    So a stored document or question never waits without its job, and a job
    never runs for rows that were not saved (an error response used to leave
    a queued answer for a question that was never stored). ``prepare(store,
    job)`` runs after the job is queued, in the same transaction.
    """
    owner = str(session.get("owner_id", LOCAL_OWNER_ID))
    store = _runtime_for_owner(owner)
    try:
        with store.transaction():
            # The chat row first: the job refers to it.
            store.sync_catalog({"sessions": {session["id"]: session}}, extraction_loader=_load_extraction_for_persistence)
            job = durable_job_queue.enqueue(
                owner_id=UUID(owner), chat_id=UUID(session["id"]), kind=kind, dedup_key=dedup_key, payload={**payload, "owner_id": owner},
                input_data_revision=input_data_revision, connection=store.connection,
            )
            if prepare is not None:
                prepare(store, job)
            return job
    except Exception:
        with catalog_lock:
            if catalog["sessions"].get(session["id"]) is session:
                catalog["sessions"].pop(session["id"], None)
        raise


def _store_upload(session: dict[str, Any], record: dict[str, Any], trace_id: str | None) -> dict[str, Any] | None:
    """Save the session with its new document and queue the document's extraction; None without a durable queue."""
    if not durable_job_queue:
        save_session(session, str(session.get("owner_id", LOCAL_OWNER_ID)))
        return None
    return _save_with_job(session, kind="extract_document", dedup_key=f"extract:{record['id']}",
                          payload={"session_id": session["id"], "document_id": record["id"], "trace_id": trace_id})


class StorableRequest(BaseModel):
    """A request whose text is saved as it is, so it must hold no unstorable character."""

    @model_validator(mode="before")
    @classmethod
    def _remove_unstorable_characters(cls, data: Any) -> Any:
        return storable(data)


class SessionCreateRequest(StorableRequest):
    title: str = Field(default="Phiên phân tích mới", min_length=1, max_length=120)


class SessionUpdateRequest(StorableRequest):
    """User-editable metadata only; server-owned fields stay immutable."""

    title: str = Field(min_length=1, max_length=120)


class DocumentUpdateRequest(StorableRequest):
    """Rename a document's display name without replacing its original bytes."""

    file_name: str = Field(min_length=1, max_length=255)


class SessionQuestionRequest(StorableRequest):
    document_id: str = Field(min_length=1)
    question: str = Field(min_length=1, max_length=2000)


class FormulaRecalculateRequest(BaseModel):
    """Run an answer's calculation again with some cells swapped: {cell it read: cell to read instead}."""

    message_id: str = Field(min_length=1, max_length=80)
    formula_index: int = Field(default=0, ge=0, le=50)
    swap: dict[str, str] = Field(default_factory=dict, max_length=10)


class EvidenceRevisionCreateRequest(StorableRequest):
    """A new value as typed by the user (input_text) or as an exact decimal string (numeric_value)."""

    input_text: str | None = Field(default=None, min_length=1, max_length=80)
    numeric_value: str | None = Field(default=None, min_length=1, max_length=80)
    reason: str = Field(default="", max_length=1000)
    expected_revision_id: str = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def _one_value(self) -> "EvidenceRevisionCreateRequest":
        if (self.input_text is None) == (self.numeric_value is None):
            raise ValueError("send exactly one of input_text or numeric_value")
        return self


# Response envelopes keep the OpenAPI surface useful without freezing the
# nested local-prototype payloads. Nested dictionaries remain open until the
# production PostgreSQL/auth contract replaces them with versioned resources.
class SessionListResponse(BaseModel):
    sessions: list[dict[str, Any]]
    persistence: dict[str, Any]


class SessionResponse(BaseModel):
    session: dict[str, Any]


class DocumentUploadResponse(BaseModel):
    session_id: str
    document: dict[str, Any]
    persistence: dict[str, Any]


class MessageResponse(BaseModel):
    user_message: dict[str, Any]
    assistant_message: dict[str, Any]
    limitations: list[str]
    trace_id: str
    status: str = "completed"
    job: dict[str, Any] | None = None


class MessageTraceResponse(BaseModel):
    session_id: str
    message_id: str
    trace_id: str | None = None
    trace: list[dict[str, Any]]


class LegacyUploadResponse(BaseModel):
    upload: dict[str, Any]
    next_action: str


def trace_id_for(request: Request) -> str:
    return request.headers.get("X-Trace-Id") or getattr(request.state, "trace_id", None) or str(uuid4())


@app.middleware("http")
async def trace_headers(request: Request, call_next):
    trace_id = trace_id_for(request)
    request.state.trace_id = trace_id
    metrics,metrics_token=begin_timings()
    started = time.perf_counter()
    flow_log("HTTP_IN", trace_id=trace_id, method=request.method, path=request.url.path)
    try:
        origin = request.headers.get("origin")
        unsafe = request.method not in {"GET", "HEAD", "OPTIONS"}
        foreign = origin and origin.rstrip("/") not in web_origins()
        unlabelled_cross_site = not origin and request.headers.get("sec-fetch-site") == "cross-site"
        if unsafe and (foreign or unlabelled_cross_site):
            response = JSONResponse(status_code=403, content={"detail": error_detail("CSRF_ORIGIN_REJECTED")})
        else:
            response = await call_next(request)
    except Exception as exc:
        flow_log("HTTP_ERROR", trace_id=trace_id, method=request.method, path=request.url.path, error=type(exc).__name__)
        raise
    finally:
        elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
        flow_log("HTTP_OUT", trace_id=trace_id, method=request.method, path=request.url.path, status=getattr(locals().get("response"), "status_code", 500), duration_ms=elapsed_ms, **metrics.summary())
        reset_timings(metrics_token)
    response.headers["Server-Timing"]=metrics.server_timing()
    response.headers["X-Trace-Id"] = trace_id
    response.headers["X-Persistence-Backend"] = settings.persistence_backend
    return response


@app.get(
    "/health",
    tags=["runtime"],
    summary="Health va AI adapter status",
    response_model_exclude_none=True,
    description="Read-only probe. Cho biet adapter persistence hien tai, AI mode/model dang chay; khong tao hoac sua du lieu.",
    response_model=HealthResponse,
    response_description="Trang thai runtime hien tai.",
)
def health() -> dict[str, Any]:
    database = postgres_health()
    storage = storage_health()
    capabilities = runtime_capabilities(database=database, storage=storage)
    readiness_status, blockers = integration_readiness(capabilities)
    mode = assistant_mode()
    client = planner_client() if mode == "tools" else None
    return {
        "status": "ok",
        "adapter": "postgres_catalog_cloudflare_r2" if postgres_runtime and uses_remote_object_storage() else "postgres_catalog_local_filesystem" if postgres_runtime else "local_json_filesystem",
        "durability": "postgres_metadata_cloudflare_r2" if postgres_runtime and uses_remote_object_storage() else "postgres_metadata_local_pdf_bytes" if postgres_runtime else "local_disk_logical_state",
        "ai_mode": client.mode if client else provider_mode(),
        "ai_model": client.model if client else (os.getenv("GEMINI_MODEL", "gemini-2.5-flash") if provider_mode() == "gemini" else os.getenv("OPENROUTER_MODEL", "openai/gpt-6-luna") if provider_mode() == "openrouter" else "deterministic"),
        "persistence_backend": settings.persistence_backend,
        "database": database,
        "storage": storage,
        "capabilities": capabilities,
        "readiness": {"status": readiness_status, "blockers": blockers},
        **({"assistant_mode": "tools", "assistant_provider": client.mode if client else None,
            "assistant_model": client.model if client else None} if mode == "tools" else {}),
    }


@app.get(
    "/health/ready",
    tags=["runtime"],
    summary="Readiness cua cac adapter da chon",
    description=(
        "Khac voi /health (liveness), endpoint nay cho biet PDF extractor, "
        "chart reader, database va object storage da san sang chua. "
        "Khong tai trong model DePlot va khong goi AI provider."
    ),
)
def readiness_probe() -> JSONResponse:
    database = postgres_health()
    storage = storage_health()
    capabilities = runtime_capabilities(database=database, storage=storage)
    state, blockers = integration_readiness(capabilities)
    body = {
        "status": state,
        "ready": state == "ready",
        "blockers": blockers,
        "capabilities": capabilities,
    }
    return JSONResponse(status_code=200 if state == "ready" else 503, content=body)


# Storage names are server-side; number state is large and has its own
# endpoints (/evidences), so the session payload stays metadata only.
PRIVATE_DOCUMENT_FIELDS = {"storage_name", "extraction_name", "number_event_count", *MEMORY_ONLY_FIELDS}


def public_document(document: dict[str, Any]) -> dict[str, Any]:
    result = {key: value for key, value in document.items() if key not in PRIVATE_DOCUMENT_FIELDS}
    # "Thử lại" on a failed reading: POST .../documents/{id}/extraction queues it again (see rerun_document_extraction).
    result["can_retry"] = document.get("extraction_status") == "failed" and (durable_job_queue is not None or reextraction_status()["status"] == "available")
    return result


def public_session(session: dict[str, Any]) -> dict[str, Any]:
    result = {key: value for key, value in session.items() if key not in {"owner_id", "documents", "request_keys"}}
    # Keep the public contract self-healing for documents created by an older
    # local prototype.  Those records may have the binary metadata but no
    # file_url; the reader can still address the immutable stored PDF by id.
    public_documents = []
    for document in session.get("documents", []):
        item = public_document(document)
        item.setdefault(
            "file_url",
            f"/api/v1/sessions/{session['id']}/documents/{document['id']}/file",
        )
        public_documents.append(item)
    result["documents"] = public_documents
    return result


def get_session(session_id: str, owner_id: str | UUID | None = None) -> dict[str, Any]:
    if postgres_runtime:
        try:
            session_uuid = UUID(session_id)
        except (ValueError, TypeError, AttributeError):
            raise user_error(404, "SESSION_NOT_FOUND") from None
        try:
            loaded = _runtime_for_owner(owner_id or LOCAL_OWNER_ID).load_session(session_uuid)
        except Exception as exc:
            if _is_postgres_connection_error(exc):
                flow_log("POSTGRES_READ_FAILED", operation="session", error=type(exc).__name__)
                raise user_error(503, "DATABASE_UNAVAILABLE") from exc
            raise
        if loaded is not None:
            catalog["sessions"][str(session_uuid)] = loaded
            return loaded
        # PostgreSQL is authoritative in this mode. A stale process-local
        # snapshot must never resurrect an archived/deleted or inaccessible chat.
        cache_key = str(session_uuid)
        cached = catalog["sessions"].get(cache_key)
        if cached is not None and cached.get("owner_id") == str(owner_id or LOCAL_OWNER_ID):
            catalog["sessions"].pop(cache_key, None)
        raise user_error(404, "SESSION_NOT_FOUND")
    session = catalog["sessions"].get(session_id)
    if session is None or session.get("owner_id") != str(owner_id or LOCAL_OWNER_ID):
        raise user_error(404, "SESSION_NOT_FOUND")
    session.setdefault("documents", [])
    session.setdefault("messages", [])
    return session


def _is_postgres_connection_error(error: Exception) -> bool:
    try:
        import psycopg
    except ImportError:
        return False
    return isinstance(error, (psycopg.OperationalError, psycopg.InterfaceError))


def get_document(session_id: str, document_id: str, owner_id: str | UUID | None = None) -> dict[str, Any]:
    """Resolve one document inside an owner-scoped chat without hydrating chat state."""
    owner = owner_id or LOCAL_OWNER_ID
    if postgres_runtime:
        try:
            session_uuid, document_uuid = UUID(session_id), UUID(document_id)
        except (ValueError, TypeError, AttributeError):
            raise user_error(404, "DOCUMENT_NOT_FOUND") from None
        try:
            document = _runtime_for_owner(owner).load_document_metadata(session_uuid, document_uuid)
        except Exception as exc:
            if _is_postgres_connection_error(exc):
                flow_log("POSTGRES_READ_FAILED", operation="document_metadata", error=type(exc).__name__)
                raise user_error(503, "DATABASE_UNAVAILABLE") from exc
            raise
        if document is None:
            raise user_error(404, "DOCUMENT_NOT_FOUND")
        return document
    session = get_session(session_id, owner)
    document = next((item for item in session.get("documents", []) if item["id"] == document_id), None)
    if document is None:
        raise user_error(404, "DOCUMENT_NOT_FOUND")
    return document


def clean_file_name(name: str) -> str:
    """A display name without hidden characters, capped while keeping its extension."""
    name = _HIDDEN_NAME_CHARACTERS.sub("", storable(name)).strip()
    if len(name) <= MAX_FILE_NAME_CHARS:
        return name
    stem, dot, extension = name.rpartition(".")
    if not dot or len(extension) > 10:
        return name[:MAX_FILE_NAME_CHARS].rstrip()
    return stem[: MAX_FILE_NAME_CHARS - len(extension) - 1].rstrip() + "." + extension


@timed("document_parse")
def extract_pdf_pages(path: Any, document_id: str, document_version_id: str, source_format: str = "pdf", *, artifact_name: str | None = None) -> dict[str, Any]:
    """Build the immutable reading representation for one supported source format.

    Each reading has its own artifact file; it is never moved or overwritten,
    so a request still reading an earlier one keeps a whole file.
    """
    extraction_name = None
    try:
        if source_format == "pdf":
            artifact = storable(extract_pdf_artifact(path, document_version_id))
            parser_name = "docling-pdf"
            parser_version = str(artifact.get("extractor_version") or "docling-unknown")
        else:
            artifact = build_native_representation(Path(path), source_format, document_version_id)
            parser_name = str(artifact["representation"]["parser_name"])
            parser_version = str(artifact["representation"]["parser_version"])
        # The persistence layer identifies every immutable read by an extraction run.
        # Native formats do not produce numeric evidence batches, but still need a
        # stable run id so the representation and its source-region bindings can be
        # committed under the same revision graph as PDF readings.
        extraction_run_id = str((artifact.get("evidence_batch") or {}).get("extraction_run_id") or uuid4())
        artifact.setdefault("evidence_batch", {"extraction_run_id": extraction_run_id, "evidences": [], "warnings": []})
        artifact["evidence_batch"].setdefault("extraction_run_id", extraction_run_id)
        artifact.setdefault("source_format", source_format)
        artifact.setdefault("representation", {
            "id": str(uuid5(UUID(str(document_version_id)), f"representation:{source_format}:{parser_version}")),
            "kind": "docling_json" if source_format == "pdf" else "indexed_native",
            "parser_name": parser_name,
            "parser_version": parser_version,
        })
        validate_document_representation(artifact["representation"])
        EXTRACTION_ROOT.mkdir(parents=True, exist_ok=True)
        # With PostgreSQL, the immutable artifact key is known before publication.
        # Upload it once under its final key before the DB transaction can mark
        # the reading ready; do not publish a temporary key then copy after commit.
        extraction_name = artifact_name or f"{document_id}.{run_id_of(artifact)}.json"
        target = extraction_path(extraction_name)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".tmp")
        artifact_bytes = json.dumps(artifact, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        temporary.write_bytes(artifact_bytes)
        os.replace(temporary, target)
        persist_extraction_cache(extraction_name, target)
        return {
            "status": "ready",
            "extraction_name": extraction_name,
            "page_count": len(artifact["pages"]) if source_format == "pdf" else None,
            "numeric_evidence_count": len((artifact.get("evidence_batch") or {}).get("evidences") or []),
            "artifact_sha256": sha256(artifact_bytes).hexdigest(),
            "representation_id": artifact["representation"]["id"],
            "error": None,
        }
    except ModuleNotFoundError as exc:
        # e.g. the default Docling extractor is not installed; name the
        # package instead of a bare "ModuleNotFoundError".
        return {"status": "failed", "page_count": None, "numeric_evidence_count": 0, "error": f"MISSING_DEPENDENCY:{exc.name}"}
    except Exception as exc:
        logger.exception("document preparation failed for document %s format=%s (%s)", document_id, source_format, extraction_name)
        return {"status": "failed", "page_count": None, "numeric_evidence_count": 0, "error": type(exc).__name__}


def persist_document(file: UploadFile, session: dict[str, Any], trace_id: str | None = None, *, store=None) -> dict[str, Any]:
    """Validate and store a PDF, Markdown, DOCX or XLSX upload before queueing its preparation."""
    name = clean_file_name(re.split(r"[\\/]", file.filename or "unnamed")[-1])
    try:
        file_format = verify_declared_format(name, file.content_type)
    except FileFormatError as exc:
        raise user_error(422, exc.code) from exc
    document_id = str(uuid4())
    suffix = Path(name).suffix.casefold()
    storage_name = document_storage_key(document_id, name) if uses_remote_object_storage() else f"{document_id}{suffix}"
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    final_path = document_path(storage_name)
    temporary_path = final_path.with_suffix(final_path.suffix + ".uploading")
    final_path.parent.mkdir(parents=True, exist_ok=True)
    digest = sha256()
    byte_size = 0
    try:
        with temporary_path.open("wb") as output:
            while chunk := file.file.read(1024 * 1024):
                byte_size += len(chunk)
                if byte_size > MAX_DOCUMENT_BYTES:
                    raise user_error(413, "DOCUMENT_TOO_LARGE", max_mib=MAX_DOCUMENT_BYTES // (1024 * 1024))
                digest.update(chunk)
                output.write(chunk)
        if byte_size <= 0:
            raise user_error(422, "EMPTY_DOCUMENT")
        os.replace(temporary_path, final_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
    try:
        metadata = inspect_document(final_path, name, file_format.canonical_content_type)
    except FileFormatError as exc:
        final_path.unlink(missing_ok=True)
        status_code = 413 if "LIMIT" in exc.code or "TOO_LARGE" in exc.code or exc.code == "PDF_TOO_MANY_PAGES" else 422
        fields = {"max_pages": MAX_PDF_PAGES} if exc.code == "PDF_TOO_MANY_PAGES" else {}
        raise user_error(status_code, exc.code, **fields) from exc
    now = utc_now()
    try:
        persist_document_cache(storage_name, final_path, file_format.canonical_content_type)
    except ObjectStorageError as exc:
        final_path.unlink(missing_ok=True)
        raise user_error(503, "OBJECT_STORAGE_UNAVAILABLE") from exc

    record = {
        "id": document_id,
        "file_name": name,
        "byte_size": byte_size,
        "sha256": digest.hexdigest(),
        "status": "stored",
        "created_at": now,
        "file_url": f"/api/v1/sessions/{session['id']}/documents/{document_id}/file",
        "storage_name": storage_name,
        "source_format": file_format.key,
        "content_type": file_format.canonical_content_type,
        "extraction_status": "queued",
        "page_count": metadata.get("page_count"),
        "numeric_evidence_count": 0,
        "extraction_error": None,
    }
    with catalog_lock:
        session["documents"].append(record)
        session["updated_at"] = now
    try:
        (store or (lambda _record: save_session(session)))(record)
    except Exception:
        with catalog_lock:
            session["documents"] = [item for item in session["documents"] if item is not record]
        final_path.unlink(missing_ok=True)
        if uses_remote_object_storage():
            try:
                object_storage.delete_file(storage_name)
            except Exception:
                logger.exception("could not delete the object whose database save failed: %s", storage_name)
        raise
    flow_log("DOCUMENT_STORED", trace_id=trace_id, session_id=session["id"], document_id=document_id,
             source_format=file_format.key, byte_size=byte_size, sha256=record["sha256"], extraction_status="queued")
    return public_document(record)


persist_pdf = persist_document


def complete_document_extraction(
    session_id: str,
    document_id: str,
    trace_id: str | None = None,
    owner_id: str | UUID | None = None,
    *,
    publish_guard=None,
    start_processing=None,
    publish_result=None,
) -> dict[str, Any] | None:
    # A durable worker runs in a different process from uvicorn. Hydrate the
    # requested chat from PostgreSQL before touching the extraction artifact;
    # relying only on the API process cache would silently acknowledge a job
    # without updating the database.
    # Each upload can add a document to an existing session. Never reuse the
    # worker's stale session snapshot from an earlier job in that session.
    if postgres_runtime:
        loaded = _runtime_for_owner(owner_id or LOCAL_OWNER_ID).load_session(
            UUID(session_id)
        )
        if loaded is None:
            catalog["sessions"].pop(session_id, None)
            raise RuntimeError("EXTRACTION_SESSION_NOT_FOUND")
        catalog["sessions"][session_id] = loaded
    session = catalog["sessions"].get(session_id)
    if session is None:
        raise RuntimeError("EXTRACTION_SESSION_NOT_FOUND")
    document = next(
        (item for item in session.get("documents", []) if item["id"] == document_id),
        None,
    )
    if document is None:
        flow_log(
            "EXTRACTION_SKIPPED",
            trace_id=trace_id,
            session_id=session_id,
            document_id=document_id,
            reason="document_not_found",
        )
        raise RuntimeError("EXTRACTION_DOCUMENT_NOT_FOUND")
    if publish_guard is not None and not publish_guard():
        raise RuntimeError("STALE_OR_CANCELLED_JOB")
    if (
        postgres_runtime
        and document.get("extraction_status") == "ready"
        and document.get("representation_id")
        and document.get("extraction_sha256")
    ):
        # A worker can die after publication but before queue ACK. Replaying
        # that job must acknowledge the existing immutable reading, not reparse
        # into the same version-level object key.
        flow_log(
            "EXTRACTION_ALREADY_PUBLISHED",
            trace_id=trace_id,
            session_id=session_id,
            document_id=document_id,
        )
        return publish_result(None, None) if publish_result is not None else None
    flow_log(
        "EXTRACTION_STARTED",
        trace_id=trace_id,
        session_id=session_id,
        document_id=document_id,
    )
    owner = session.get("owner_id", LOCAL_OWNER_ID)
    with catalog_lock:
        document.update(extraction_status="processing", extraction_error=None)
    if start_processing is not None:
        started = start_processing()
        if started.get("already_published"):
            return publish_result(None, None)
    else:
        save_session(session, owner)
    source_format = str(document.get("source_format") or "pdf")
    version_id = str(document.get("version_id") or document_id)
    # Let the extractor use document+run identity. A version may have retries;
    # its plain <version>.json alias can point at a different attempt later.
    extraction = extract_pdf_pages(
        cache_document(document["storage_name"]), document_id, version_id, source_format
    )
    artifact = (
        _load_extraction_artifact(extraction["extraction_name"])
        if extraction["status"] == "ready"
        else None
    )
    if publish_guard is not None and not publish_guard():
        raise RuntimeError("STALE_OR_CANCELLED_JOB")
    if publish_result is not None:
        try:
            published = publish_result(extraction, artifact)
        finally:
            # A worker-side snapshot is no longer authoritative after parsing.
            with catalog_lock:
                catalog["sessions"].pop(session_id, None)
        flow_log(
            "EXTRACTION_FINISHED",
            trace_id=trace_id,
            session_id=session_id,
            document_id=document_id,
            status=extraction["status"],
            page_count=extraction["page_count"],
            numeric_evidence_count=extraction["numeric_evidence_count"],
            error=extraction["error"],
        )
        return published
    with catalog_lock:
        document.update(
            {
                "extraction_status": extraction["status"],
                "page_count": extraction["page_count"],
                "numeric_evidence_count": extraction["numeric_evidence_count"],
                "extraction_error": extraction["error"],
                "extraction_sha256": extraction.get("artifact_sha256"),
                "representation_id": extraction.get("representation_id"),
            }
        )
        if artifact is not None:
            _publish_reading(document, extraction["extraction_name"], artifact)
        _carry_over_edits(document, artifact)
        if artifact is not None and document.get("extraction_history"):
            document["extraction_history"][-1]["affected_message_ids"] = (
                _flag_answers_whose_inputs_changed(session, document)
            )
        session["updated_at"] = utc_now()
    try:
        save_session(session, owner)
    except Exception:
        with catalog_lock:
            document.update(
                extraction_status="failed", extraction_error="EXTRACTION_PUBLISH_FAILED"
            )
        # Persist a terminal document state when the artifact cannot be saved
        # (e.g. schema validation); never leave the UI polling indefinitely.
        save_session(session, owner)
        raise
    flow_log(
        "EXTRACTION_FINISHED",
        trace_id=trace_id,
        session_id=session_id,
        document_id=document_id,
        status=extraction["status"],
        page_count=extraction["page_count"],
        numeric_evidence_count=extraction["numeric_evidence_count"],
        error=extraction["error"],
    )
    if extraction["status"] != "ready":
        # The worker must retry/fail the job instead of acknowledging success.
        raise RuntimeError(f"EXTRACTION_FAILED:{extraction['error']}")
    # Chart regions are read on demand when a question needs them; do not enqueue work for every chart.


def prefetch_document_chart(
    session_id: str,
    document_id: str,
    chart_region_key: str,
    trace_id: str | None,
    owner_id: str | UUID,
    *,
    publish_guard=None,
) -> dict[str, Any]:
    """Read and persist one chart after base extraction, without blocking readiness."""
    store = _runtime_for_owner(owner_id)
    session = store.load_session(UUID(session_id))
    if session is None:
        raise RuntimeError("CHART_PREFETCH_SESSION_NOT_FOUND")
    document = next((item for item in session.get("documents", []) if item["id"] == document_id), None)
    if document is None or document.get("extraction_status") != "ready":
        raise RuntimeError("CHART_PREFETCH_DOCUMENT_NOT_READY")
    cached = next(
        (
            item
            for item in reversed(current_chart_reads(document))
            if item.get("chart_region_key") == chart_region_key
            and item.get("reader_version") == CHART_READER_VERSION
        ),
        None,
    )
    if cached is not None and (
        cached.get("status") in {"completed", "not_readable"}
        or (cached.get("status") == "failed" and cached.get("raw_output"))
    ):
        return {"chart_region_key": chart_region_key, "status": cached.get("status"), "cached": True}
    artifact = _load_extraction_artifact(document["extraction_name"])
    region = next((item for item in artifact.get("chart_regions") or [] if item.get("chart_region_key") == chart_region_key), None)
    if region is None:
        raise RuntimeError("CHART_PREFETCH_REGION_NOT_FOUND")
    backend = chart_reader_backend()
    client = planner_client()
    if client is None and backend == "deplot":
        # DePlot visual check needs an AI client in this flow; Gemini chart read
        # can still run with GEMINI_API_KEY even when planner mode is not active.
        raise RuntimeError("CHART_PREFETCH_AI_NOT_CONFIGURED")
    complete = client.complete if client is not None else (lambda *_args, **_kwargs: '{"rows":[]}')
    flow_log("CHART_PREFETCH_STARTED", trace_id=trace_id, session_id=session_id, document_id=document_id, chart_region_key=chart_region_key, chart_reader_backend=backend)
    result = storable(
        read_chart_region(
            cache_pdf(document["storage_name"]),
            region,
            str(document.get("version_id") or document["id"]),
            f"prefetch:{chart_region_key}",
            complete=complete,
        )
    )
    if publish_guard is not None and not publish_guard():
        raise RuntimeError("STALE_OR_CANCELLED_JOB")
    _persist_chart_read(session, document, result, chart_region_key)
    flow_log(
        "CHART_PREFETCH_FINISHED",
        trace_id=trace_id,
        session_id=session_id,
        document_id=document_id,
        chart_region_key=chart_region_key,
        chart_reader_backend=result.get("reader_backend") or backend,
        status=result.get("status"),
        visual_check_error=bool(result.get("visual_check_error")),
        evidence_count=len((result.get("evidence_batch") or {}).get("evidences") or []),
    )
    return {"chart_region_key": chart_region_key, "status": result.get("status"), "cached": False}


def mark_chart_prefetch_failed(
    session_id: str,
    document_id: str,
    chart_region_key: str,
    owner_id: str | UUID,
    error_code: str = "CHART_PREFETCH_FAILED",
) -> None:
    """Replace a terminal processing marker so questions do not wait forever."""
    store = _runtime_for_owner(owner_id)
    session = store.load_session(UUID(session_id))
    if session is None:
        return
    document = next((item for item in session.get("documents", []) if item["id"] == document_id), None)
    if document is None:
        return
    store.persist_chart_cache(
        chat_id=UUID(session_id),
        document_version_id=UUID(str(document.get("version_id") or document["id"])),
        chart_region_key=chart_region_key,
        reader_version=CHART_READER_VERSION,
        chart_record={
            "status": "failed",
            "reader_version": CHART_READER_VERSION,
            "chart_region_key": chart_region_key,
            "created_at": utc_now(),
            "error_code": error_code,
            "evidence_batch": {
                "evidences": [],
                "warnings": [{"message": "Chưa thể đọc biểu đồ này. Hãy thử lại sau."}],
            },
        },
    )


def _publish_reading(document: dict[str, Any], extraction_name: str, artifact: dict[str, Any]) -> None:
    """Make a written artifact the document's current reading, with no number events yet. Call under catalog_lock."""
    document.update({"extraction_name": extraction_name, "extraction_run_id": run_id_of(artifact), "extracted_at": utc_now(),
                     "number_event_count": 0, "number_log": [], "chart_extractions": []})
    document.pop("evidence_state", None)
    ensure_document_evidence_state(document, artifact)


def _extract_now(session_id: str, document_id: str, trace_id: str | None = None, owner_id: str | UUID | None = None) -> None:
    """Run extraction without the durable queue.

    The failure is already stored on the document for the UI; only the worker
    needs the exception, to retry the job.
    """
    try:
        complete_document_extraction(session_id, document_id, trace_id, owner_id)
    except RuntimeError as exc:
        flow_log("EXTRACTION_BACKGROUND_FAILED", trace_id=trace_id, session_id=session_id, document_id=document_id, error=str(exc))


# Every in-process extraction (upload, re-extraction, restart recovery) goes
# through these slots, so at most REPORT_QA_MAX_PARALLEL_EXTRACTIONS run at once.
extraction_slots = ExtractionSlots(settings.max_parallel_extractions)


async def _extract_in_background(session_id: str, document_id: str, trace_id: str | None = None, owner_id: str | UUID | None = None) -> None:
    # Waiting on the future holds no thread: a long queue cannot starve the
    # thread pool that serves the sync endpoints.
    await asyncio.wrap_future(extraction_slots.submit(_extract_now, session_id, document_id, trace_id, owner_id))


def resume_interrupted_extractions(*, background: bool = True) -> list[str]:
    """Re-run extraction for documents a previous process left "queued" or "processing"."""
    with catalog_lock:
        pending = [
            (session_id, document["id"])
            for session_id, session in catalog["sessions"].items()
            for document in session.get("documents", [])
            if document.get("extraction_status") in {"queued", "processing"}
        ]
    if not pending:
        return []
    flow_log("EXTRACTION_RESUMED", document_count=len(pending))
    futures = [extraction_slots.submit(_extract_now, session_id, document_id) for session_id, document_id in pending]
    if not background:
        for future in futures:
            future.result()
    return [document_id for _, document_id in pending]


@app.get(
    "/api/v1/sessions",
    tags=["sessions"],
    summary="List local analysis sessions",
    description="Doc catalog session cua owner local. Response gom document metadata va thong tin persistence; khong tra binary PDF.",
    response_model=SessionListResponse,
    response_description="Danh sach session theo updated_at giam dan.",
)
def list_sessions(request: Request) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    if postgres_runtime:
        sessions = [public_session(item) for item in _runtime_for_owner(owner_id).load_catalog()["sessions"].values() if item.get("owner_id") == str(owner_id)]
    else:
        with catalog_lock:
            # Deep copy under the lock: the response is serialized after this
            # returns, while other threads may still be appending to the catalog.
            sessions = json.loads(json.dumps([public_session(item) for item in catalog["sessions"].values() if item.get("owner_id") == str(owner_id)]))
    sessions.sort(key=lambda item: item["updated_at"], reverse=True)
    return {"sessions": sessions, "persistence": {"metadata": "postgresql" if postgres_runtime else "runtime/sessions.json", "pdf_bytes": "cloudflare_r2" if uses_remote_object_storage() else "runtime/uploads"}}


@app.post(
    "/api/v1/sessions",
    tags=["sessions"],
    summary="Create an analysis session",
    description="Tao session rong va persist vao runtime/sessions.json. owner_id do server gan, client khong duoc gui.",
    response_model=SessionResponse,
    response_description="Session moi da duoc persist.",
)
def create_session(payload: SessionCreateRequest, request: Request) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    session_id = str(uuid4())
    now = utc_now()
    session = {"id": session_id, "owner_id": str(owner_id), "title": payload.title.strip(), "created_at": now, "updated_at": now, "documents": [], "messages": []}
    with catalog_lock:
        catalog["sessions"][session_id] = session
    save_session(session, owner_id)
    return {"session": public_session(session)}


@app.get(
    "/api/v1/sessions/{session_id}",
    tags=["sessions"],
    summary="Read session state",
    description="Doc snapshot session, documents va chat history da persist. Dung endpoint nay de xac nhan state sau upload/ask.",
    response_model=SessionResponse,
    response_description="Snapshot session hien tai.",
    responses=OPENAPI_COMMON_ERRORS,
)
def read_session(session_id: str, request: Request) -> dict[str, Any]:
    # Load first: in PostgreSQL mode this is a network round trip, which must
    # not happen while the catalog lock is held.
    session = get_session(session_id, owner_id_for_request(request))
    with catalog_lock:
        return {"session": json.loads(json.dumps(public_session(session)))}


@app.get(
    "/api/v1/sessions/{session_id}/messages",
    tags=["sessions"],
    summary="Read bounded question/answer turns for one document",
    description="Owner-authorized keyset pagination of complete turns. Poll the recent window with watch_ids to receive completion of known pending replies; no evidence/chart/file hydration.",
    response_model=ConversationPageResponse,
    responses=OPENAPI_COMMON_ERRORS,
)
def read_conversation(
    session_id:UUID,request:Request,response:Response,
    document_id:UUID,
    limit:int=Query(default=30,ge=1,le=100),
    before_sequence:int|None=Query(default=None,ge=1,le=9223372036854775807),
    after_sequence:int|None=Query(default=None,ge=0,le=9223372036854775807),
    watch_ids:list[UUID]|None=Query(default=None,max_length=20),
):
    response.headers.update({"Cache-Control":"private, no-store","Pragma":"no-cache","Vary":"Cookie, Authorization"})
    if before_sequence is not None and after_sequence is not None:
        raise user_error(422,"REQUEST_INVALID")
    owner=owner_id_for_request(request)
    if postgres_runtime:
        try:
            page=PostgresConversationStore(settings.database_url,owner).page(chat_id=session_id,document_id=document_id,
                limit=limit,before_sequence=before_sequence,after_sequence=after_sequence,watch_ids=watch_ids or ())
        except Exception as exc:
            if _is_postgres_connection_error(exc):
                raise user_error(503,"DATABASE_UNAVAILABLE") from exc
            raise
        if page is None:
            raise user_error(404,"DOCUMENT_NOT_FOUND")
        return page
    session=get_session(str(session_id),owner)
    if not any(str(d["id"])==str(document_id) for d in session.get("documents",[])):
        raise user_error(404,"DOCUMENT_NOT_FOUND")
    return local_conversation_page(session.get("messages",[]),str(document_id),limit=limit,
        before_sequence=before_sequence,after_sequence=after_sequence,watch_ids=watch_ids or ())


@app.patch(
    "/api/v1/sessions/{session_id}",
    tags=["sessions"],
    summary="Rename an analysis session",
    response_model=SessionResponse,
    responses=OPENAPI_COMMON_ERRORS,
)
def update_session(session_id: str, payload: SessionUpdateRequest, request: Request) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    session = get_session(session_id, owner_id)
    title = payload.title.strip()
    if not title:
        raise user_error(422, "SESSION_TITLE_REQUIRED")
    if postgres_runtime:
        if not _runtime_for_owner(owner_id).rename_chat(session_id, title):
            raise user_error(404, "SESSION_NOT_FOUND")
    else:
        with catalog_lock:
            session["title"] = title
            session["updated_at"] = utc_now()
        save_session(session, owner_id)
    session["title"] = title
    session["updated_at"] = utc_now()
    flow_log("SESSION_RENAMED", trace_id=trace_id_for(request), session_id=session_id)
    return {"session": public_session(session)}


@app.delete(
    "/api/v1/sessions/{session_id}",
    tags=["sessions"],
    summary="Archive an analysis session",
    responses=OPENAPI_COMMON_ERRORS,
)
def delete_session(session_id: str, request: Request) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    get_session(session_id, owner_id)
    if postgres_runtime:
        if not _runtime_for_owner(owner_id).archive_chat(session_id):
            raise user_error(404, "SESSION_NOT_FOUND")
    else:
        with catalog_lock:
            catalog["sessions"].pop(session_id, None)
        save_catalog(catalog, owner_id)
    with catalog_lock:
        catalog["sessions"].pop(session_id, None)
    flow_log("SESSION_ARCHIVED", trace_id=trace_id_for(request), session_id=session_id)
    return {"deleted": True, "session_id": session_id, "storage": "soft_deleted"}


@app.post(
    "/api/v1/sessions/{session_id}/documents",
    tags=["sessions"],
    summary="Upload and extract a PDF",
    description=(
        "Data flow: validate extension/header/100 MiB -> stream vao temporary file -> SHA-256 -> atomic rename "
        "-> persist document metadata -> background extraction text pages. Tra document status=queued; "
        "goi GET session de thay extraction_status=ready/failed."
    ),
    response_model=DocumentUploadResponse,
    response_description="Document metadata sau khi binary da duoc giu ben vung tren local disk.",
    responses={**OPENAPI_COMMON_ERRORS, 413: {"description": "PDF vuot qua 100 MiB."}},
)
# A sync endpoint: FastAPI runs it in its thread pool. As "async def" its blocking database, pypdf and
# R2 calls ran on the event loop and stopped every other request for the length of an upload.
def upload_session_document(session_id: str, request: Request, background_tasks: BackgroundTasks, file: UploadFile = File(...)) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    return _upload_into(get_session(session_id, owner_id), owner_id, request, background_tasks, file)


@app.post(
    "/api/v1/projects/{project_id}/documents",
    tags=["library"],
    summary="Upload a PDF into a project",
    description=(
        "Nhu POST /sessions/{id}/documents, nhung bao cao vao du an nay: vao phien moi nhat cua du an, "
        "hoac mot phien moi khi du an chua co phien nao. Tra cung dang voi upload vao phien (session_id cho biet phien nao)."
    ),
    response_model=DocumentUploadResponse,
    responses={**OPENAPI_COMMON_ERRORS, 413: {"description": "PDF vuot qua 100 MiB."}},
)
def upload_project_document(project_id: str, request: Request, background_tasks: BackgroundTasks, file: UploadFile = File(...)) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    if not postgres_runtime:
        raise user_error(503, "LIBRARY_REQUIRES_POSTGRES")
    try:
        found = _runtime_for_owner(owner_id).project_chat(UUID(project_id))
    except ValueError:
        found = None
    if found is None:
        raise user_error(404, "PROJECT_NOT_FOUND")
    if found:
        session = get_session(found["id"], owner_id)
    else:
        # Saved with its first document, in the upload's transaction.
        now = utc_now()
        session = {"id": str(uuid4()), "owner_id": str(owner_id), "project_id": project_id, "title": DEFAULT_PROJECT_NAMES[0],
                   "created_at": now, "updated_at": now, "documents": [], "messages": []}
    return _upload_into(session, owner_id, request, background_tasks, file)


def _upload_into(session: dict[str, Any], owner_id: UUID, request: Request, background_tasks: BackgroundTasks, file: UploadFile) -> dict[str, Any]:
    session_id = session["id"]
    trace_id = trace_id_for(request)
    # Quota preflight releases its lock before storage I/O; metadata publication rechecks under its owner fence.
    jobs: list[dict[str, Any] | None] = []
    with guest_upload_slot(owner_id):
        flow_log("UPLOAD_ACCEPTED", trace_id=trace_id, session_id=session_id, file_name_present=bool(file.filename))
        document = persist_pdf(file, session, trace_id=trace_id, store=lambda record: jobs.append(_store_upload(session, record, trace_id)))
    job = jobs[0] if jobs else None
    if not durable_job_queue:
        background_tasks.add_task(_extract_in_background, session_id, document["id"], trace_id)
    persistence = {"binary_retained": True, "max_bytes": MAX_DOCUMENT_BYTES, "max_pages": MAX_PDF_PAGES, "source_format": document.get("source_format", "pdf")}
    if durable_job_queue:
        persistence["execution"] = "postgres_queue"
    return {"session_id": session_id, "document": document, "job": job, "persistence": persistence}


@app.patch(
    "/api/v1/sessions/{session_id}/documents/{document_id}",
    tags=["sessions"],
    summary="Rename a document in its analysis session",
    responses=OPENAPI_COMMON_ERRORS,
)
def update_session_document(session_id: str, document_id: str, payload: DocumentUpdateRequest, request: Request) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    session = get_session(session_id, owner_id)
    document = next((item for item in session["documents"] if item["id"] == document_id), None)
    if document is None:
        raise user_error(404, "DOCUMENT_NOT_FOUND")
    file_name = clean_file_name(payload.file_name)
    if not file_name:
        raise user_error(422, "DOCUMENT_NAME_INVALID")
    if any(part in file_name for part in ("/", "\\")):
        raise user_error(422, "DOCUMENT_NAME_SLASH")
    original_extension = Path(str(document.get("file_name") or "")).suffix.casefold()
    requested_extension = Path(file_name).suffix.casefold()
    if requested_extension and requested_extension != original_extension:
        raise user_error(422, "DOCUMENT_EXTENSION_IMMUTABLE")
    if not requested_extension and original_extension:
        file_name = clean_file_name(f"{file_name}{original_extension}")
    if postgres_runtime:
        if not _runtime_for_owner(owner_id).rename_document(session_id, document_id, file_name):
            raise user_error(404, "DOCUMENT_NOT_FOUND")
    document["file_name"] = file_name
    session["updated_at"] = utc_now()
    if not postgres_runtime:
        save_catalog(catalog, owner_id)
    flow_log("DOCUMENT_RENAMED", trace_id=trace_id_for(request), session_id=session_id, document_id=document_id)
    return {"session_id": session_id, "document": public_document(document)}


@app.delete(
    "/api/v1/sessions/{session_id}/documents/{document_id}",
    tags=["sessions"],
    summary="Archive a PDF from its analysis session",
    responses=OPENAPI_COMMON_ERRORS,
)
def delete_session_document(session_id: str, document_id: str, request: Request) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    session = get_session(session_id, owner_id)
    document = next((item for item in session["documents"] if item["id"] == document_id), None)
    if document is None:
        raise user_error(404, "DOCUMENT_NOT_FOUND")
    if postgres_runtime:
        if not _runtime_for_owner(owner_id).archive_document(session_id, document_id):
            raise user_error(404, "DOCUMENT_NOT_FOUND")
    session["documents"] = [item for item in session["documents"] if item["id"] != document_id]
    session["updated_at"] = utc_now()
    if not postgres_runtime:
        save_catalog(catalog, owner_id)
    flow_log("DOCUMENT_ARCHIVED", trace_id=trace_id_for(request), session_id=session_id, document_id=document_id)
    return {"deleted": True, "document_id": document_id, "storage": "soft_deleted"}


def _archive_extraction(document: dict[str, Any], artifact: dict[str, Any] | None) -> dict[str, Any]:
    """Record the current reading in the history and keep the user's edits pending. Call under catalog_lock.

    ``artifact`` is the current reading's artifact (None when it is not ready).
    The edits of a ready reading become the document's pending edits; a
    reading that never became ready leaves the pending edits as they are.
    Either way they wait for the next ready reading (see _carry_over_edits).
    The document then has no number state until that reading is ready.
    """
    entry = {
        "status": document.get("extraction_status"), "error": document.get("extraction_error"),
        "page_count": document.get("page_count"), "numeric_evidence_count": document.get("numeric_evidence_count"),
        "archived_at": utc_now(), "extraction_run_id": None, "artifact": None, "number_state": None,
        "user_edits": [], "edits_carried_over": None, "edits_not_carried_over": None,
    }
    run_id = document.get("extraction_run_id")
    if run_id and artifact is not None:
        # The artifact stays where it is: it is this reading's own file.
        entry.update(extraction_run_id=run_id, artifact=document["extraction_name"])
        ensure_document_evidence_state(document, artifact)
        document["pending_edits"] = _user_edits(document, artifact)
        if number_state_path(number_log_name(document["id"], run_id)).exists():
            entry["number_state"] = number_log_name(document["id"], run_id)
    entry["user_edits"] = json.loads(json.dumps(document.get("pending_edits") or []))
    document.pop("evidence_state", None)
    document.update({"extraction_run_id": None, "number_event_count": 0, "number_log": [], "chart_extractions": []})
    document.setdefault("extraction_history", []).append(entry)
    return entry


def _evidence_location(evidence: dict[str, Any]) -> dict[str, Any]:
    """Where a number sits in the PDF and how it is printed there."""
    chart = evidence.get("chart_read") or {}
    return {
        "page_number": evidence.get("page_number"),
        "source_region_key": evidence.get("source_region_key"),
        "table_locator": evidence.get("table_locator"),
        "chart_locator": {key: chart.get(key) for key in ("chart_region_key", "series_label", "category_label")} if chart else None,
        "raw_text": evidence.get("raw_text"),
    }


def _user_edits(document: dict[str, Any], artifact: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Numbers whose current value is a user edit that differs from the reading, with where each one sat in it.

    A number edited back to its value in the reading is not an edit.
    """
    reading = with_chart_batches(document, artifact or {"evidence_batch": {"evidences": []}})
    evidences = {item["evidence_key"]: item for item in reading["evidence_batch"]["evidences"]}
    edits = []
    for key, item in ((document.get("evidence_state") or {}).get("items") or {}).items():
        current = item["revisions"][-1]
        if current.get("action") != "edit" or _same_number(current["numeric_value"], item["original_numeric_value"]):
            continue
        edits.append({
            "evidence_key": key, "numeric_value": current["numeric_value"], "reason": current.get("reason"),
            "revision_id": current["id"], "location": _evidence_location(evidences[key]) if key in evidences else None,
        })
    return edits


def _carry_over_edits(document: dict[str, Any], artifact: dict[str, Any] | None) -> None:
    """Re-apply the pending user edits to the reading that just finished. Call under catalog_lock.

    An edit is carried over only when the new reading has the same key at the
    same location with the same printed text; every other edit is listed as
    not carried over, in the last history entry. A ready reading uses up the
    pending edits; a failed reading reports them all as NEW_READING_FAILED and
    keeps them pending for the next reading.
    """
    history = document.get("extraction_history") or []
    if not history or history[-1].get("edits_carried_over") is not None:
        return
    entry = history[-1]
    edits = document.get("pending_edits") or []
    evidences = {item["evidence_key"]: item for item in (artifact or {}).get("evidence_batch", {}).get("evidences", [])}
    items = (document.get("evidence_state") or {}).get("items") or {}
    carried, not_carried = [], []
    for edit in edits:
        key = edit["evidence_key"]
        if artifact is None:
            code = "NEW_READING_FAILED"
        elif key not in evidences or key not in items:
            code = "NOT_IN_NEW_READING"
        elif edit["location"] != _evidence_location(evidences[key]):
            code = "LOCATION_CHANGED"
        elif _same_number(items[key]["revisions"][-1]["numeric_value"], edit["numeric_value"]):
            continue  # the new reading has the edited value: nothing to carry over
        else:
            _append_carried_edit(document, items[key], edit)
            carried.append(key)
            continue
        not_carried.append({"evidence_key": key, "numeric_value": edit["numeric_value"], "code": code})
    entry["edits_carried_over"] = carried
    entry["edits_not_carried_over"] = not_carried
    if artifact is not None:
        document["pending_edits"] = []


def _append_carried_edit(document: dict[str, Any], item: dict[str, Any], edit: dict[str, Any]) -> None:
    current = item["revisions"][-1]
    revision = {
        "id": str(uuid4()), "revision_no": len(item["revisions"]) + 1, "action": "edit", "created_at": utc_now(),
        "numeric_value": edit["numeric_value"], "old_numeric_value": current["numeric_value"], "previous_revision_id": current["id"],
        "reason": edit["reason"], "carried_over_from_revision_id": edit["revision_id"],
    }
    _append_edit(document, item["evidence_key"], revision)


def _same_number(left: str | None, right: str | None) -> bool:
    """Equal as numbers: "1300" and "1300.0" are the same value."""
    return left == right if left is None or right is None else Decimal(left) == Decimal(right)


def _flag_answers_whose_inputs_changed(session: dict[str, Any], document: dict[str, Any]) -> list[str]:
    """Mark the document's answers that used a value the current reading changed or no longer has. Call under catalog_lock.

    Returns the answers this reading newly marks: one already waiting for an update was reported before.
    """
    items = document["evidence_state"]["items"]
    affected = []
    for message in session.get("messages", []):
        if message.get("role") != "assistant" or message.get("document_id") != document["id"] or message.get("needs_update"):
            continue
        changed = any(
            item.get("evidence_key") not in items or not _same_number(item.get("value"), items[item["evidence_key"]]["revisions"][-1]["numeric_value"])
            for item in message.get("answer_inputs") or []
        )
        if changed:
            message["needs_update"] = True
            affected.append(message["id"])
    return affected


def _append_edit(document: dict[str, Any], evidence_key: str, revision: dict[str, Any]) -> None:
    """Add a user's edit to the current reading. Call under catalog_lock."""
    event = edit_event(evidence_key, revision)
    if postgres_runtime:
        # The database stores the revision (see create_evidence_revision).
        apply_event(document["evidence_state"], event)
    else:
        record_number_events(document, [event])


@app.post(
    "/api/v1/sessions/{session_id}/documents/{document_id}/extraction",
    tags=["sessions"],
    summary="Re-run extraction for an uploaded PDF",
    description=(
        "Chay lai extraction bang extractor hien tai. Lan doc cu (artifact, so lieu, bieu do da doc) duoc luu tru; "
        "so lieu duoc dung lai tu lan doc moi. So da sua chi duoc giu khi lan doc moi co cung key, cung vi tri va cung "
        "chu in; ket qua nam o extraction_history[-1].edits_carried_over / edits_not_carried_over. Khi lan doc moi san sang, "
        "chi cau tra loi dung mot so da doi (hoac khong con) moi duoc danh dau needs_update; danh sach nam o "
        "extraction_history[-1].affected_message_ids (chi cac cau moi bi danh dau o lan doc nay). Tra 409 neu tai lieu dang duoc trich xuat."
    ),
    responses=OPENAPI_COMMON_ERRORS,
)
def rerun_document_extraction(session_id: str, document_id: str, request: Request, background_tasks: BackgroundTasks) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    if durable_job_queue is not None:
        return _retry_failed_reading(session_id, document_id, owner_id, trace_id_for(request))
    # /health capabilities.reextraction reports the same decision to the UI.
    if reextraction_status()["status"] != "available":
        raise user_error(409, "REEXTRACTION_NOT_SUPPORTED")
    session = get_session(session_id, owner_id)
    trace_id = trace_id_for(request)
    document = next((item for item in session["documents"] if item["id"] == document_id), None)
    if document is None:
        raise user_error(404, "DOCUMENT_NOT_FOUND")
    # Read outside the lock; _archive_extraction checks it is still the current reading.
    artifact = _base_extraction_or_none(document) if document.get("extraction_status") == "ready" else None
    with catalog_lock:
        if document.get("extraction_status") in {"queued", "processing"}:
            raise user_error(409, "EXTRACTION_IN_PROGRESS")
        previous = _archive_extraction(document, artifact)
        # Answers are compared with the new reading once it is ready (see
        # complete_document_extraction); nothing has changed yet.
        affected: list[str] = []
        document.update({"extraction_status": "queued", "page_count": None, "numeric_evidence_count": 0, "extraction_error": None})
        session["updated_at"] = utc_now()
        save_session(session)
        document_payload = json.loads(json.dumps(public_document(document)))
    flow_log("EXTRACTION_RERUN_QUEUED", trace_id=trace_id, session_id=session_id, document_id=document_id, previous_status=previous["status"], affected_answer_count=len(affected))
    background_tasks.add_task(_extract_in_background, session_id, document_id, trace_id)
    return {"session_id": session_id, "document": document_payload, "previous_extraction": previous, "affected_message_ids": affected, "trace_id": trace_id}


def _retry_failed_reading(session_id: str, document_id: str, owner_id: UUID, trace_id: str) -> dict[str, Any]:
    """"Thử lại" with the durable queue: read a failed (or stopped) document again, keeping its id.

    PostgreSQL keeps one base reading per document version, so a ready
    document cannot be read again (REEXTRACTION_NOT_SUPPORTED); a failed one
    stored no values and can. The reading is put back in the queue state and
    its new job queued in one transaction.
    """
    session = get_session(session_id, owner_id)
    document = next((item for item in session["documents"] if item["id"] == document_id), None)
    if document is None:
        raise user_error(404, "DOCUMENT_NOT_FOUND")
    if document.get("extraction_status") in {"queued", "processing"}:
        raise user_error(409, "EXTRACTION_IN_PROGRESS")
    if document.get("extraction_status") != "failed":
        raise user_error(409, "REEXTRACTION_NOT_SUPPORTED")
    previous = {"status": "failed", "error": document.get("extraction_error")}
    store = _runtime_for_owner(owner_id)
    with store.transaction():
        state = store.requeue_failed_extraction(session_id, document_id)
        if state != "requeued":
            raise user_error(404, "DOCUMENT_NOT_FOUND") if state == "missing" else user_error(409, "EXTRACTION_IN_PROGRESS")
        job = durable_job_queue.enqueue(
            owner_id=UUID(str(owner_id)), chat_id=UUID(session_id), kind="extract_document", dedup_key=f"extract:{document_id}:{uuid4()}",
            payload={"session_id": session_id, "document_id": document_id, "trace_id": trace_id, "owner_id": str(owner_id)},
            connection=store.connection,
        )
    with catalog_lock:
        document.update({"extraction_status": "queued", "extraction_error": None})
        document_payload = json.loads(json.dumps(public_document(document)))
    flow_log("EXTRACTION_RETRY_QUEUED", trace_id=trace_id, session_id=session_id, document_id=document_id, job_id=job.get("id"), previous_error=previous["error"])
    return {"session_id": session_id, "document": document_payload, "previous_extraction": previous, "affected_message_ids": [], "trace_id": trace_id, "job": job}


@app.get(
    "/api/v1/sessions/{session_id}/documents/{document_id}/file",
    tags=["sessions"],
    summary="Stream the immutable original document",
    description="Ownership check -> server-owned object key -> stream the original with its verified content type. Read-only.",
    responses=OPENAPI_COMMON_ERRORS,
)
def read_session_document_file(session_id: str, document_id: str, request: Request) -> Response:
    document = get_document(session_id, document_id, owner_id_for_request(request))
    if uses_remote_object_storage():
        return stream_original(document,request,object_storage)
    path = cache_document(document["storage_name"])
    if not path.exists():
        raise user_error(404, "DOCUMENT_FILE_MISSING")
    return FileResponse(
        path,
        media_type=document.get("content_type") or "application/pdf",
        filename=document["file_name"],
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store", "Pragma": "no-cache", "Vary": "Cookie, Authorization"},
    )


SOURCE_PAGE_MAX_ITEMS = 64
SOURCE_PAGE_MAX_BYTES = 768 * 1024


def _bounded_source_page(source_regions: list[dict[str, Any]], offset: int, requested_limit: int) -> tuple[list[dict[str, Any]], int | None]:
    """Return a bounded page without cutting a source region or citation quote."""
    end = min(len(source_regions), offset + min(requested_limit, SOURCE_PAGE_MAX_ITEMS))
    page: list[dict[str, Any]] = []
    byte_count = 0
    for region in source_regions[offset:end]:
        encoded_size = len(json.dumps(region, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        if page and byte_count + encoded_size > SOURCE_PAGE_MAX_BYTES:
            break
        page.append(region)
        byte_count += encoded_size
    next_offset = offset + len(page)
    return page, next_offset if next_offset < len(source_regions) else None


@app.get("/api/v1/sessions/{session_id}/documents/{document_id}/source", tags=["documents"], summary="Read a bounded page of the active source representation")
def read_document_source(session_id: str, document_id: str, request: Request,
                         response: Response,
                         offset: int = Query(default=0, ge=0), limit: int = Query(default=40, ge=1, le=SOURCE_PAGE_MAX_ITEMS)) -> dict[str, Any]:
    response.headers.update({"Cache-Control": "private, no-store", "Pragma": "no-cache", "Vary": "Cookie, Authorization"})
    document = get_document(session_id, document_id, owner_id_for_request(request))
    if document.get("extraction_status") != "ready":
        raise user_error(409, "EXTRACTION_NOT_READY")
    artifact = _load_extraction_artifact(document["extraction_name"])
    source_regions = artifact.get("source_regions") or []
    page, next_offset = _bounded_source_page(source_regions, offset, limit)
    if str(document.get("source_format") or "pdf") != "pdf":
        for region in page:
            validate_source_region(region)
    outline = artifact.get("outline") or []
    outline_limit = 200
    return {
        "schema_version": 1,
        "document_id": document_id,
        "document_version_id": str(document.get("version_id") or document_id),
        "source_format": str(document.get("source_format") or "pdf"),
        "representation": artifact.get("representation"),
        "outline": outline[:outline_limit],
        "outline_count": len(outline),
        "outline_truncated": len(outline) > outline_limit,
        "offset": offset,
        "source_regions": page,
        "source_region_count": len(source_regions),
        "next_offset": next_offset,
        "manifest": artifact.get("manifest") or {},
        "page_count": document.get("page_count"),
    }


@app.get(
    "/api/v1/sessions/{session_id}/documents/{document_id}/source-regions/{source_region_id}",
    tags=["documents"],
    summary="Resolve a source-region citation",
)
def read_document_source_region(
    session_id: str,
    document_id: str,
    source_region_id: UUID,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    response.headers.update(
        {
            "Cache-Control": "private, no-store",
            "Pragma": "no-cache",
            "Vary": "Cookie, Authorization",
        }
    )
    owner_id = owner_id_for_request(request)
    document = get_document(session_id, document_id, owner_id)
    if postgres_runtime and uses_remote_object_storage():
        reference = _runtime_for_owner(owner_id).source_region_reference(
            chat_id=UUID(str(session_id)),
            document_version_id=UUID(str(document.get("version_id") or document_id)),
            source_region_id=source_region_id,
        )
        if (
            reference is not None
            and str(document.get("source_format") or "pdf") != "xlsx"
        ):
            from .source_reference import (
                read_source_reference,
                SourceContentUnavailable,
            )

            try:
                return read_source_reference(
                    reference,
                    object_storage,
                    active_artifact_sha256=(
                        document.get("extraction_sha256")
                        if document.get("extraction_status") == "ready"
                        else None
                    ),
                )
            except (
                ObjectStorageError,
                SourceContentUnavailable,
                ValueError,
                TypeError,
                KeyError,
            ) as exc:
                raise user_error(503, "SOURCE_CONTENT_UNAVAILABLE") from exc
    if document.get("extraction_status") != "ready":
        raise user_error(409, "EXTRACTION_NOT_READY")
    artifact = _load_extraction_artifact(document["extraction_name"])
    source_regions = artifact.get("source_regions", [])
    region_index = next(
        (
            index
            for index, item in enumerate(source_regions)
            if str(item.get("id")) == str(source_region_id)
        ),
        None,
    )
    if region_index is not None:
        return {**source_regions[region_index], "source_offset": region_index}

    if str(document.get("source_format") or "pdf") == "xlsx" and postgres_runtime:
        persisted = _runtime_for_owner(owner_id).resolve_source_region(
            chat_id=UUID(str(session_id)),
            document_version_id=UUID(str(document.get("version_id") or document_id)),
            source_region_id=source_region_id,
        )
        if persisted is not None:
            cell_origin = next(
                (
                    item
                    for item in persisted.get("origins", [])
                    if item.get("type") == "xlsx_cell"
                ),
                None,
            )
            if (
                cell_origin
                and cell_origin.get("sheet_name")
                and cell_origin.get("cell")
            ):
                # Cell values live in the workbook on R2; PostgreSQL stores only
                # the citation locator and metadata needed to authorize the read.
                try:
                    window = read_xlsx_range(
                        cache_document(document["storage_name"]),
                        str(document.get("version_id") or document_id),
                        str(cell_origin["sheet_name"]),
                        str(cell_origin["cell"]),
                    )
                except FileFormatError as exc:
                    raise user_error(404, "SOURCE_REGION_NOT_FOUND") from exc
                if window.get("cells"):
                    return {**persisted, **window["cells"][0], "id": str(source_region_id), "source_offset": None}
            return persisted

    # Workbook cells are read only for the question or range being viewed, so
    # they are not copied into the whole-document artifact. A cited cell's
    # immutable locator is retained with its persisted answer revision.
    # Dynamic workbook citations are stored with answer revisions rather than
    # the base artifact. Load the full chat only for this rare fallback path.
    session = get_session(session_id, owner_id)
    for message in reversed(session.get("messages", [])):
        if message.get("role") != "assistant" or str(message.get("document_id")) != str(document_id):
            continue
        citation = next((item for item in message.get("citations", [])
                         if str(item.get("source_region_id")) == str(source_region_id)
                         and item.get("source_format") == "xlsx"), None)
        if citation is not None:
            return {
                "schema_version": 1, "id": str(source_region_id),
                "document_version_id": str(document.get("version_id") or document_id),
                "representation_id": citation.get("representation_id"), "item_ref": citation.get("item_ref"),
                "kind": "table_cell", "selector": citation.get("selector"),
                "origins": citation.get("origins") or [], "text": citation.get("text") or citation.get("quote") or "",
                "label": citation.get("label"), "source_format": "xlsx", "source_offset": None,
            }
    raise user_error(404, "SOURCE_REGION_NOT_FOUND")


@app.get("/api/v1/sessions/{session_id}/documents/{document_id}/sheets/{sheet_name}/range", tags=["documents"], summary="Read a bounded spreadsheet window on demand")
def read_workbook_range(session_id: str, document_id: str, sheet_name: str, cell_range: str, request: Request, response: Response) -> dict[str, Any]:
    response.headers.update({"Cache-Control": "private, no-store", "Pragma": "no-cache", "Vary": "Cookie, Authorization"})
    document = get_document(session_id, document_id, owner_id_for_request(request))
    if document.get("source_format") != "xlsx":
        raise user_error(415, "SOURCE_FORMAT_NOT_SUPPORTED")
    if document.get("extraction_status") != "ready":
        raise user_error(409, "EXTRACTION_NOT_READY")
    try:
        result = read_xlsx_range(cache_document(document["storage_name"]), str(document.get("version_id") or document_id), sheet_name, cell_range)
    except FileFormatError as exc:
        raise user_error(422 if exc.code != "XLSX_SHEET_NOT_FOUND" else 404, exc.code) from exc
    flow_log("SOURCE_WINDOW_READ", trace_id=trace_id_for(request), session_id=session_id, document_id=document_id,
             source_format="xlsx", sheet=sheet_name, cell_range=cell_range, cell_count=len(result["cells"]))
    return result


def _ready_document(session: dict[str, Any], document_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Document and its extraction artifact; 404/409 instead of a 500."""
    document = next((item for item in session["documents"] if item["id"] == document_id), None)
    if document is None:
        raise user_error(404, "DOCUMENT_NOT_FOUND")
    if document.get("extraction_status") != "ready":
        raise user_error(409, "EXTRACTION_NOT_READY")
    return document, _load_extraction_artifact(document["extraction_name"])


@app.get(
    "/api/v1/sessions/{session_id}/documents/{document_id}/evidences",
    tags=["sessions"],
    summary="Inspect original/current numeric evidence and revision history",
    responses=OPENAPI_COMMON_ERRORS,
)
def list_document_evidences(session_id: str, document_id: str, request: Request) -> JSONResponse:
    session = get_session(session_id, owner_id_for_request(request))
    document, artifact = _ready_document(session, document_id)
    with catalog_lock:
        records = _evidence_records(document, document_id, artifact, with_chart_batches(document, artifact))
    # The records are plain JSON (strings, numbers, lists, dicts): serialize them once, outside the lock.
    return JSONResponse(records)


# Each run is a Python process of up to a few seconds: a reader moving over a table must not hold every worker.
RECALCULATIONS_PER_OWNER = 2
_recalculation_slots: dict[str, threading.BoundedSemaphore] = {}


@app.post(
    "/api/v1/sessions/{session_id}/documents/{document_id}/recalculate",
    tags=["sessions"],
    summary="Run an answer's calculation again on other cells, without saving",
    responses=OPENAPI_COMMON_ERRORS,
)
def recalculate_formula(session_id: str, document_id: str, body: FormulaRecalculateRequest, request: Request) -> dict[str, Any]:
    session = get_session(session_id, owner_id_for_request(request))
    document, artifact = _ready_document(session, document_id)
    with catalog_lock:
        message = next((item for item in session["messages"] if item["id"] == body.message_id), None)
        formulas = ((message or {}).get("structured_answer") or {}).get("formulas") or []
        if message is None or message.get("role") != "assistant" or message.get("document_id") != document_id or body.formula_index >= len(formulas):
            raise user_error(404, "FORMULA_NOT_FOUND")
        # Today's numbers, as the assistant itself reads them: corrections applied, chart reads included.
        current = extraction_with_evidence_revisions(document, with_chart_batches(document, artifact), artifact)
        by_key = {e["evidence_key"]: e for e in current["evidence_batch"]["evidences"]}
        slot = _recalculation_slots.setdefault(owner_id_for_request(request), threading.BoundedSemaphore(RECALCULATIONS_PER_OWNER))
    if not slot.acquire(blocking=False):
        raise user_error(429, "RECALCULATE_BUSY")
    # The script runs in its own process, outside the lock.
    try:
        return recalculate(formulas[body.formula_index], by_key, body.swap)
    except ValueError as exc:
        raise user_error(409 if str(exc) == "FORMULA_NOT_RECALCULABLE" else 422, str(exc)) from exc
    finally:
        slot.release()


def _tool_errors(exc: AssistantError) -> list[dict[str, Any]]:
    """Each rejected step with what it named (untraced numbers, bad quotes), so a failed answer can be traced."""
    return [{k: v for k, v in item.items() if k != "tool"} for item in getattr(exc, "tool_results", []) if item.get("error")]


# The document overview: one AI answer per reading of a document that says
# what the report is, its key points with their numbers, and what it flags.
# It is stored on the document, not in the chat, and made again after a re-read.
BRIEF_QUESTION = (
    "Tóm tắt báo cáo này cho người đọc lần đầu. Viết đúng các phần sau, bằng tiếng Việt:\n"
    "1. Một câu: đây là báo cáo gì, của đơn vị nào, cho kỳ nào.\n"
    "2. Từ 3 đến 5 gạch đầu dòng là các điểm nổi bật nhất. Mỗi dòng nêu một ý và con số quan trọng nhất của ý đó, "
    "ghi đúng như trong báo cáo, kèm đơn vị.\n"
    "3. Nếu báo cáo tự nêu rủi ro, điểm bất thường hay lưu ý, thêm một dòng bắt đầu bằng \"Cần chú ý:\". Không có thì bỏ phần này.\n"
    "Chỉ dùng thông tin có trong báo cáo. Không suy đoán, không tự tính thêm.\n"
    "Dẫn nguồn con số bằng evidence_keys của các dòng data. Chỉ thêm 1-2 quote thật ngắn, chép nguyên văn. "
    "Không cần read_chart: chỉ dùng văn bản và bảng đã có."
)
_brief_in_flight: dict[str, threading.Event] = {}


def _brief_response(document: dict[str, Any]) -> dict[str, Any]:
    brief = document.get("brief")
    if brief and brief.get("marker") == extraction_marker(document):
        return {"status": "ready", "brief": brief}
    return {"status": "missing"}


@app.get(
    "/api/v1/sessions/{session_id}/documents/{document_id}/brief",
    tags=["sessions"], summary="Read the AI overview of a document, if made", responses=OPENAPI_COMMON_ERRORS,
)
def get_document_brief(session_id: str, document_id: str, request: Request) -> dict[str, Any]:
    session = get_session(session_id, owner_id_for_request(request))
    document, _ = _ready_document(session, document_id)
    return _brief_response(document)


@app.post(
    "/api/v1/sessions/{session_id}/documents/{document_id}/brief",
    tags=["sessions"], summary="Make the AI overview of a document (once per reading)", responses=OPENAPI_COMMON_ERRORS,
)
def create_document_brief(session_id: str, document_id: str, request: Request) -> dict[str, Any]:
    session = get_session(session_id, owner_id_for_request(request))
    document, artifact = _ready_document(session, document_id)
    if assistant_mode() != "tools":
        raise user_error(409, "BRIEF_UNAVAILABLE")
    # A second request for the same document waits for the first instead of paying for another AI run.
    while True:
        with catalog_lock:
            existing = _brief_response(document)
            if existing["status"] == "ready":
                return existing
            running = _brief_in_flight.get(document_id)
            if running is None:
                _brief_in_flight[document_id] = threading.Event()
                break
        running.wait()
    trace_id = trace_id_for(request)
    trace = [trace_event("brief_requested", "ok", trace_id=trace_id)]
    owner = session.get("owner_id", LOCAL_OWNER_ID)
    marker = extraction_marker(document)
    try:
        result = answer_document(
            session, document, BRIEF_QUESTION, trace_id, trace, catalog,
            overlay=lambda document, extraction: extraction_with_evidence_revisions(document, extraction, artifact),
            snapshot=lambda message: None,
            load_extraction=lambda name: artifact,
            resolve_pdf=cache_pdf,
            save=lambda value: save_session(session, owner),
            persist_chart=(lambda result, region_key: _persist_chart_read(session, document, result, region_key)) if postgres_runtime else None,
            record=False,
            # A five-point overview of a dense report needs a few more turns than one question.
            max_steps=10,
            # A point whose number cannot be traced (often an unsure scan value) is left out, not the whole overview.
            drop_untraced_on_last_step=True,
        )
        message = result["assistant_message"]
        brief = {"structured_answer": message["structured_answer"], "citations": message["citations"], "created_at": message["created_at"], "marker": marker}
        with catalog_lock:
            document["brief"] = brief
        save_session(session, owner)
        return {"status": "ready", "brief": brief}
    except ProviderError as exc:
        # The question messages ("Câu hỏi quá dài…") do not fit an overview the user did not write.
        code = "BRIEF_TIMEOUT" if exc.code == "AI_ANSWER_TIMEOUT" else exc.code
        raise ai_failure(code, str(exc), trace_id, exc.http_status) from exc
    except AssistantError as exc:
        flow_log("ASSISTANT_INCOMPLETE", trace_id=trace_id, session_id=session_id, document_id=document["id"], purpose="brief",
                 tool_errors=_tool_errors(exc))
        raise ai_failure("BRIEF_INCOMPLETE", str(exc), trace_id) from exc
    finally:
        with catalog_lock:
            _brief_in_flight.pop(document_id).set()


def _evidence_records(document: dict[str, Any], document_id: str, artifact: dict[str, Any], extraction: dict[str, Any]) -> dict[str, Any]:
    """The Data rows with their current values. Call under catalog_lock.

    Values from the number state are copied; the rest is the reading's rows,
    which never change.
    """
    state = ensure_document_evidence_state(document, artifact)
    records = []
    for evidence in (extraction.get("evidence_batch") or {}).get("evidences", []):
        item = state["items"][evidence["evidence_key"]]
        current = item["revisions"][-1]
        records.append({
            "evidence_key": evidence["evidence_key"], "page_number": evidence["page_number"], "bbox": evidence["bbox"],
            "raw_text": evidence.get("raw_text"), "method_label": evidence["method_label"], "semantic": evidence.get("semantic"),
            "source_type": evidence["source_type"], "source_region_key": evidence["source_region_key"],
            "data_status": "valid" if current.get("action") == "edit" else evidence["data_status"], "extraction_method": evidence["extraction_method"],
            "table_locator": evidence.get("table_locator"), "paragraph_locator": evidence.get("paragraph_locator"),
            "chart_read": evidence.get("chart_read"), "confidence": evidence["confidence"],
            "original_numeric_value": item["original_numeric_value"], "current_numeric_value": current["numeric_value"],
            "current_revision_id": current["id"], "revision_count": len(item["revisions"]),
        })
    # The paragraphs that hold a number, so a number can be shown in its sentence. Older readings have none.
    used = {r["paragraph_locator"]["paragraph_key"] for r in records if r["paragraph_locator"]}
    paragraphs = [
        {key: paragraph[key] for key in ("paragraph_key", "page_number", "bbox", "text")}
        for paragraph in extraction.get("paragraphs") or [] if paragraph["paragraph_key"] in used
    ]
    return {"document_id": document_id, "data_revision": state["data_revision"], "evidences": records, "paragraphs": paragraphs}


@app.get(
    "/api/v1/sessions/{session_id}/documents/{document_id}/evidences/{evidence_key}/revisions",
    tags=["sessions"], summary="Read append-only revision history for one number", responses=OPENAPI_COMMON_ERRORS,
)
def list_evidence_revisions(session_id: str, document_id: str, evidence_key: str, request: Request) -> dict[str, Any]:
    session = get_session(session_id, owner_id_for_request(request))
    document, artifact = _ready_document(session, document_id)
    with catalog_lock:
        state = ensure_document_evidence_state(document, artifact)
        item = state["items"].get(evidence_key)
        if item is None:
            raise user_error(404, "EVIDENCE_NOT_FOUND")
        return json.loads(json.dumps({"document_id": document_id, "evidence_key": evidence_key, "original_numeric_value": item["original_numeric_value"], "current_revision_id": item["current_revision_id"], "revisions": item["revisions"]}))


@app.post(
    "/api/v1/sessions/{session_id}/documents/{document_id}/evidences/{evidence_key}/revisions",
    tags=["sessions"], summary="Append a corrected value and preserve old value/history", responses={**OPENAPI_COMMON_ERRORS, 409: {"description": "Revision đã bị thay đổi bởi thao tác khác."}},
)
def create_evidence_revision(session_id: str, document_id: str, evidence_key: str, payload: EvidenceRevisionCreateRequest, request: Request, dry_run: bool = False) -> dict[str, Any]:
    owner_id = owner_id_for_request(request)
    session = get_session(session_id, owner_id)
    document, artifact = _ready_document(session, document_id)
    locale = document_number_locale(artifact)
    # The conflict check and the append are one critical section so two
    # concurrent edits cannot both pass expected_revision_id.
    with catalog_lock:
        state = ensure_document_evidence_state(document, artifact)
        item = state["items"].get(evidence_key)
        if item is None:
            raise user_error(404, "EVIDENCE_NOT_FOUND")
        current = item["revisions"][-1]
        if current["id"] != payload.expected_revision_id:
            raise user_error(409, "EVIDENCE_REVISION_CONFLICT")
        evidence = _reading_evidence(document, artifact, evidence_key)
        numeric_value = _requested_value(payload, locale, evidence)
        # Compare numbers, not spellings: "1300" -> "1300.0" is not a change.
        if current["numeric_value"] is not None and Decimal(numeric_value) == Decimal(current["numeric_value"]):
            raise user_error(422, "VALUE_UNCHANGED")
        if dry_run:
            return {"parsed_value": numeric_value, "plain_value": numeric_value, "display": display_number(numeric_value, locale),
                    "decimal_separator": decimal_separator(locale), "locale": locale}
        revision = {
            "id": str(uuid4()), "revision_no": len(item["revisions"]) + 1, "action": "edit", "created_at": utc_now(),
            "numeric_value": numeric_value, "old_numeric_value": current["numeric_value"], "previous_revision_id": current["id"],
            "reason": payload.reason.strip(),
        }
        if not postgres_runtime:
            _append_edit(document, evidence_key, revision)
            affected = mark_answers_needing_update(session, document_id, evidence_key, current["id"])
            session["updated_at"] = utc_now()
            save_session(session)
    if postgres_runtime:
        # The database repeats the expected_revision_id check in its own
        # transaction, so this network call stays outside the catalog lock.
        # Memory changes only after the database has the edit.
        try:
            _runtime_for_owner(owner_id).append_evidence_revision(
                chat_id=UUID(session_id),
                document_id=UUID(document_id),
                evidence_key=evidence_key,
                revision=revision,
                expected_revision_id=UUID(current["id"]),
            )
        except PermissionError as exc:
            # Resource may have been archived/revoked after the initial read.
            # Do not append to RAM or expose the resource's continued existence.
            raise user_error(404, "DOCUMENT_NOT_FOUND") from exc
        except ValueError as exc:
            if str(exc) == "EVIDENCE_REVISION_CONFLICT":
                raise user_error(409, "EVIDENCE_REVISION_CONFLICT") from exc
            raise user_error(404, "EVIDENCE_NOT_FOUND") from exc
        with catalog_lock:
            _append_edit(document, evidence_key, revision)
            affected = mark_answers_needing_update(
                session, document_id, evidence_key, current["id"]
            )
            session["updated_at"] = utc_now()
    trace_id = trace_id_for(request)
    flow_log(
        "EVIDENCE_REVISION_APPENDED",
        trace_id=trace_id,
        session_id=session_id,
        document_id=document_id,
        evidence_key=evidence_key,
        old_value=current["numeric_value"],
        new_value=numeric_value,
        affected_answer_count=len(affected),
    )
    return {
        "document_id": document_id,
        "evidence_key": evidence_key,
        "data_revision": state["data_revision"],
        "revision": revision,
        "display": display_number(numeric_value, locale),
        "affected_message_ids": affected,
        "recalculation_required": bool(affected),
        "trace_id": trace_id,
    }


def _reading_evidence(
    document: dict[str, Any], artifact: dict[str, Any], evidence_key: str
) -> dict[str, Any] | None:
    """One number of the reading as with_chart_batches shows it (the artifact first, then the newest chart read), without copying the reading."""
    batches = [
        artifact["evidence_batch"],
        *(
            record["evidence_batch"]
            for record in reversed(document.get("chart_extractions") or [])
        ),
    ]
    return next(
        (
            evidence
            for batch in batches
            for evidence in batch["evidences"]
            if evidence["evidence_key"] == evidence_key
        ),
        None,
    )


def _requested_value(
    payload: EvidenceRevisionCreateRequest,
    locale: str | None,
    evidence: dict[str, Any] | None,
) -> str:
    """The exact decimal string the request asks for; a 422 when it is not one well-formed number."""
    try:
        if payload.numeric_value is not None:
            return exact_number(payload.numeric_value)
        percent = ((evidence or {}).get("semantic") or {}).get("unit") == "PERCENT"
        return read_typed_number(payload.input_text, locale, percent=percent)
    except AmbiguousNumberError as exc:
        raise user_error(422, "NUMBER_FORMAT_AMBIGUOUS", text=payload.input_text, extra={"readings": exc.readings}) from exc
    except TypedNumberError as exc:
        raise user_error(422, "INVALID_DECIMAL", message=exc.message) from exc


def normalize_search_text(value: str) -> str:
    """Normalize PDF extraction artifacts without changing persisted source text."""
    value = unicodedata.normalize("NFKC", str(value)).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", value).strip().casefold()


def relevant_pages(document: dict[str, Any], question: str, limit: int = 3) -> list[tuple[dict[str, Any], int]]:
    if document.get("extraction_status") != "ready":
        raise user_error(409, "EXTRACTION_NOT_READY")
    payload = read_extraction(document["extraction_name"])
    if "evidence_batch" not in payload:
        upgraded = extract_pdf_pages(cache_pdf(document["storage_name"]), document["id"], document["id"])
        if upgraded["status"] != "ready":
            raise user_error(409, "EXTRACTION_UPGRADE_FAILED")
        payload = _load_extraction_artifact(upgraded["extraction_name"])
        with catalog_lock:
            document["numeric_evidence_count"] = upgraded["numeric_evidence_count"]
            document["page_count"] = upgraded["page_count"]
            _publish_reading(document, upgraded["extraction_name"], payload)
        if not postgres_runtime:
            # With PostgreSQL the caller saves its own session; the whole cache would replay stale copies.
            save_catalog(catalog)
        flow_log("EXTRACTION_ARTIFACT_UPGRADED", document_id=document["id"], numeric_evidence_count=upgraded["numeric_evidence_count"])
    stop_words = {"bao", "nhiêu", "những", "của", "trong", "được", "với", "theo", "này", "là", "và", "cho", "một"}
    normalized_question = normalize_search_text(question)
    query_tokens = {token for token in re.findall(r"\w{2,}", normalized_question, flags=re.UNICODE) if token not in stop_words}
    compact_query = re.sub(r"\s+", "", normalized_question)
    ranked: list[tuple[dict[str, Any], int]] = []
    for page in payload.get("pages", []):
        if not page.get("text", "").strip():
            continue
        normalized_text = normalize_search_text(page.get("text", ""))
        text_tokens = set(re.findall(r"\w{2,}", normalized_text, flags=re.UNICODE))
        score = len(query_tokens & text_tokens)
        compact_text = re.sub(r"\s+", "", normalized_text)
        if compact_query and compact_query in compact_text:
            score += max(5, len(query_tokens) * 2)
        elif query_tokens:
            score += sum(1 for token in query_tokens if token in compact_text)
        ranked.append((page, score))
    ranked.sort(key=lambda item: (-item[1], int(item[0]["page"])))
    if not ranked:
        raise user_error(422, "NO_TEXT_EVIDENCE")
    return ranked[: max(1, limit)]


def ensure_document_evidence_state(document: dict[str, Any], artifact: dict[str, Any]) -> dict[str, Any]:
    """The number state of ``artifact``'s reading. Call under catalog_lock.

    ``artifact`` is the reading's extraction artifact (without chart reads).
    The state is its base numbers with the reading's log replayed; it is built
    once and then kept current by every event appended to the log.
    """
    if postgres_runtime:
        return _database_evidence_state(document, with_chart_batches(document, artifact))
    run_id = run_id_of(artifact)
    state = cached_evidence_state(document, run_id)
    if state is None:
        state = document["evidence_state"] = replay(artifact, document.get("number_log", []), read_at=document.get("extracted_at"))
    return state


def cached_evidence_state(document: dict[str, Any], run_id: str) -> dict[str, Any] | None:
    """The built number state of reading ``run_id``, with new chart reads logged; None when not built. Call under catalog_lock.

    Raises ReadingNotCurrent unless ``run_id`` is the document's current ready
    reading: a request that started before a re-extraction must not build or
    change the numbers of the reading it started with.
    """
    if document.get("extraction_status") != "ready" or document.get("extraction_run_id") != run_id:
        raise ReadingNotCurrent(document.get("id"), run_id)
    record_chart_reads(document)
    state = document.get("evidence_state")
    return state if state is not None and state.get("extraction_run_id") == run_id else None


def _database_evidence_state(document: dict[str, Any], extraction: dict[str, Any]) -> dict[str, Any]:
    """PostgreSQL mode: the state the database loaded, plus numbers it has no row for yet."""
    state = document.setdefault("evidence_state", {"data_revision": 0, "items": {}})
    state.setdefault("data_revision", 0)
    state.setdefault("event_count", 0)  # apply_event numbers each change it records
    items = state.setdefault("items", {})
    for evidence in (extraction.get("evidence_batch") or {}).get("evidences", []):
        key = evidence["evidence_key"]
        if key in items:
            _record_reread_value(state, items[key], evidence.get("numeric_value"))
            continue
        initial = {
            "id": str(uuid4()), "revision_no": 1, "action": "initialize", "created_at": utc_now(),
            "numeric_value": evidence.get("numeric_value"), "old_numeric_value": None,
            "previous_revision_id": None, "reason": "",
        }
        items[key] = {
            "evidence_key": key, "original_numeric_value": evidence.get("numeric_value"),
            "current_revision_id": initial["id"], "revisions": [initial],
        }
    return state


def _record_reread_value(state: dict[str, Any], item: dict[str, Any], value: str | None) -> None:
    """PostgreSQL mode: the value a later chart read supplies when the first read withheld it."""
    current = item["revisions"][-1]
    if value is None or current.get("numeric_value") is not None or current.get("action") == "edit":
        return
    revision = {
        "id": str(uuid4()), "revision_no": len(item["revisions"]) + 1, "action": "reread", "created_at": utc_now(),
        "numeric_value": value, "old_numeric_value": None, "previous_revision_id": current["id"],
        "reason": "",
    }
    item["revisions"].append(revision)
    item["current_revision_id"] = revision["id"]
    state["data_revision"] = state.get("data_revision", 0) + 1


def extraction_with_evidence_revisions(document: dict[str, Any], extraction: dict[str, Any], artifact: dict[str, Any]) -> dict[str, Any]:
    """Overlay the current revisions onto ``extraction``: ``artifact``, the reading's artifact, with or without its chart reads.

    A row with a revision is a new dict; neither input is changed.
    """
    with catalog_lock:
        items = ensure_document_evidence_state(document, artifact)["items"]
        current = {key: (item["revisions"][-1]["numeric_value"], item["revisions"][-1]["id"], item["revisions"][-1].get("action"))
                   for key, item in items.items()}
    evidences = []
    for evidence in (extraction.get("evidence_batch") or {}).get("evidences", []):
        if evidence["evidence_key"] in current:
            value, revision_id, action = current[evidence["evidence_key"]]
            evidence = {**evidence, "numeric_value": value, "current_revision_id": revision_id}
            if action == "edit":
                evidence["data_status"] = "valid"
        evidences.append(evidence)
    return {**extraction, "evidence_batch": {**(extraction.get("evidence_batch") or {}), "evidences": evidences}}


def snapshot_answer_revision(assistant_message: dict[str, Any]) -> None:
    """Append the first immutable answer snapshot for the local vertical slice."""
    if assistant_message.get("role") != "assistant" or assistant_message.get("answer_revisions"):
        return
    snapshot = {
        "id": str(uuid4()), "revision_no": 1, "created_at": assistant_message["created_at"],
        "answer_text": assistant_message.get("body", ""), "status": "answered",
        "question_plan": assistant_message.get("question_plan"),
        "calculation_result": assistant_message.get("calculation_result"),
        "answer_inputs": [dict(item) for item in assistant_message.get("answer_inputs", [])],
    }
    assistant_message["answer_revisions"] = [snapshot]
    assistant_message["current_answer_revision_id"] = snapshot["id"]
    assistant_message["needs_update"] = False


def mark_answers_needing_update(session: dict[str, Any], document_id: str, evidence_key: str, old_revision_id: str) -> list[str]:
    affected: list[str] = []
    for message in session.get("messages", []):
        if message.get("role") != "assistant" or message.get("document_id") != document_id:
            continue
        inputs = [item for revision in message.get("answer_revisions", []) for item in revision.get("answer_inputs", [])]
        if any(item.get("evidence_key") == evidence_key and item.get("evidence_revision_id") == old_revision_id for item in inputs):
            message["needs_update"] = True
            affected.append(message["id"])
    return affected


def _append_exchange(session: dict[str, Any], user_message: dict[str, Any], assistant_message: dict[str, Any], now: str, *, document: dict[str, Any] | None = None, marker: int | None = None) -> None:
    for message in (user_message, assistant_message):
        cleaned = storable(message)
        message.clear()
        message.update(cleaned)
    with catalog_lock:
        if document is not None:
            flag_if_inputs_changed(document, assistant_message, marker)
        session["messages"].extend([user_message, assistant_message])
        session["updated_at"] = now
    try:
        save_session(session)
    except Exception:
        # Not stored: keep the refused pair out of every later save.
        with catalog_lock:
            session["messages"] = [item for item in session["messages"] if item is not user_message and item is not assistant_message]
        raise


def _load_extraction_artifact(extraction_name: str) -> dict[str, Any]:
    return read_extraction(extraction_name)


def _persist_chart_read(session: dict[str, Any], document: dict[str, Any], result: dict[str, Any], region_key: str) -> None:
    """Store raw chart cache always, plus verified evidence when available."""
    store = _runtime_for_owner(session.get("owner_id", LOCAL_OWNER_ID))
    batch = result["evidence_batch"]
    try:
        record = {**result, "reader_version": CHART_READER_VERSION, "chart_region_key": region_key, "created_at": utc_now()}
        store.persist_chart_cache(
            chat_id=UUID(session["id"]),
            document_version_id=UUID(str(document.get("version_id") or document["id"])),
            chart_region_key=region_key,
            reader_version=CHART_READER_VERSION,
            chart_record=record,
        )
        if batch.get("evidences") and not result.get("visual_check_error"):
            store.persist_on_demand_chart(
                chat_id=UUID(session["id"]),
                document_version_id=UUID(str(document.get("version_id") or document["id"])),
                evidence_batch=batch,
                question_plan_id=str(batch["trigger"]["question_plan_id"]),
            )
            document["evidence_state"] = store.load_evidence_state(session["id"], document["id"])
    except Exception as exc:
        # The assistant gets a stable code, never database details, and can
        # still answer from the other evidence.
        flow_log("CHART_PERSISTENCE_FAILED", session_id=session["id"], document_id=document["id"], chart_region_key=region_key, error=type(exc).__name__)
        raise RuntimeError("CHART_EVIDENCE_PERSISTENCE_FAILED") from exc


def _base_extraction_or_none(document: dict[str, Any]) -> dict[str, Any] | None:
    try:
        return read_extraction(document["extraction_name"])
    except (KeyError, OSError, json.JSONDecodeError):
        return None


def _planner_history(session: dict[str, Any], document_id: str) -> list[dict[str, Any]]:
    """Earlier questions on this document with the plan each one got, newest last."""
    turns, question = [], None
    for message in session.get("messages", []):
        if message.get("document_id") != document_id:
            continue
        if message.get("role") == "user":
            question = message.get("body")
        elif message.get("role") == "assistant" and question and message.get("question_plan"):
            turns.append({"question": question, "plan": message["question_plan"]})
            question = None
    return turns[-4:]


def _planner_call() -> dict[str, Any]:
    client = planner_client()
    return {"complete": client.complete, "model_name": f"{client.mode}/{client.model}"} if client else {}


def _persist_unsupported(session, session_id, document, question, question_plan, trace, trace_id) -> dict[str, Any]:
    message = "Chưa trả lời được câu này. Thử hỏi về một số liệu trong báo cáo."
    trace.append(trace_event("question_unsupported", "stopped", code="QUESTION_UNSUPPORTED"))
    now = utc_now()
    user_message = {"id": str(uuid4()), "role": "user", "body": question, "document_id": document["id"], "created_at": now}
    assistant_message = {
        "id": str(uuid4()), "role": "assistant", "body": message, "document_id": document["id"], "created_at": now, "mode": "question_unsupported",
        "citations": [], "trace_id": trace_id, "question_plan": question_plan,
        "structured_answer": {"presentation": "unsupported_v1", "answer": message, "summary": "",
                              "sections": [], "formulas": [], "tables": [], "claims": [], "warnings": [], "cited_pages": []},
    }
    snapshot_answer_revision(assistant_message)
    trace.append(trace_event("persistence", "committed", artifact="runtime/sessions.json", assistant_message_id=assistant_message["id"], citation_pages=[]))
    assistant_message["trace"] = trace
    _append_exchange(session, user_message, assistant_message, now)
    flow_log("UNSUPPORTED_PERSISTED", trace_id=trace_id, session_id=session_id, document_id=document["id"], assistant_message_id=assistant_message["id"])
    return {"user_message": user_message, "assistant_message": assistant_message, "limitations": ["Câu hỏi ngoài phạm vi; không truy hồi hoặc tính toán"], "trace_id": trace_id}


@app.post(
    "/api/v1/sessions/{session_id}/messages",
    tags=["sessions"],
    summary="Ask a grounded document question",
    description=(
        "Data flow: question_received -> question_plan -> local evidence resolution/retrieval -> "
        "deterministic calculator hoac optional AI provider structured_json -> answer_generation -> "
        "persistence (persist user+assistant message cung trace). AI provider fail tra 502 va khong persist assistant answer; "
        "cau hoi mo ho tra clarification ma khong chay retrieval/calculator; retrieval yeu tra 422 NO_TEXT_EVIDENCE."
    ),
    response_model=MessageResponse,
    response_description="User message, assistant message, citations, structured_answer (neu co) va trace_id.",
    responses={**OPENAPI_COMMON_ERRORS, 502: {"description": "AI provider timeout/network/invalid structured output."}},
)
def ask_session_document(session_id: str, payload: SessionQuestionRequest, request: Request, response: Response) -> dict[str, Any]:
    idempotency_key = request.headers.get("Idempotency-Key")
    if not idempotency_key:
        return _ask_session_document(session_id, payload, request, response)
    # Same-key requests run one at a time: a duplicate waits for the first
    # and then gets its stored response instead of answering again.
    slot = (session_id, idempotency_key)
    while True:
        with catalog_lock:
            running = _idempotency_in_flight.get(slot)
            if running is None:
                _idempotency_in_flight[slot] = threading.Event()
                break
        running.wait()
    try:
        return _ask_session_document(session_id, payload, request, response)
    finally:
        with catalog_lock:
            _idempotency_in_flight.pop(slot).set()


_idempotency_in_flight: dict[tuple[str, str], threading.Event] = {}
# The route under which runtime_store keeps the resend keys of questions (its default).
IDEMPOTENT_ASK_ROUTE = "POST /api/v1/sessions/messages"


def _ask_session_document(session_id: str, payload: SessionQuestionRequest, request: Request, response: Response) -> dict[str, Any]:
    session = get_session(session_id, owner_id_for_request(request))
    # A durable worker reuses this pipeline as a computation.  Isolate its
    # working snapshot so temporary messages and intermediate saves cannot
    # become a second persisted conversation before the worker publishes the
    # result into the existing placeholder.
    # Only the in-process worker adapter sets this request-state marker; a
    # network client can send the X-Worker-Job header but cannot set state.
    worker_mode = getattr(request.state, "worker_job", False) is True
    if worker_mode:
        session = ScratchSession(deepcopy(session))
    trace_id = trace_id_for(request)
    trace = [trace_event("question_received", "ok", trace_id=trace_id, question_chars=len(payload.question))]
    idempotency_key = request.headers.get("Idempotency-Key")
    request_fingerprint = sha256(f"{payload.document_id}|{payload.question}".encode("utf-8")).hexdigest()
    request_keys = session.setdefault("request_keys", {})
    if idempotency_key and len(idempotency_key) > 200:
        raise user_error(422, "INVALID_IDEMPOTENCY_KEY")
    if idempotency_key and idempotency_key in request_keys:
        stored = request_keys[idempotency_key]
        if stored.get("request_hash") != request_fingerprint:
            raise user_error(409, "IDEMPOTENCY_KEY_REUSED")
        return stored["response"]
    def finish(response: dict[str, Any]) -> dict[str, Any]:
        if idempotency_key:
            request_keys[idempotency_key] = {"request_hash": request_fingerprint, "response": response, "created_at": utc_now()}
            if len(request_keys) > 128:
                oldest = min(request_keys, key=lambda key: request_keys[key].get("created_at", ""))
                request_keys.pop(oldest, None)
            save_session(session)
        return response
    document = next((item for item in session["documents"] if item["id"] == payload.document_id), None)
    if document is None:
        raise user_error(404, "DOCUMENT_NOT_FOUND")
    marker = extraction_marker(document)
    # PostgreSQL mode can move the expensive answer path out of the request.
    # The default stays synchronous for the offline compatibility tests; the
    # flag is explicit so operators cannot accidentally run a worker-less UI.
    if durable_job_queue and settings.async_answer_jobs and not worker_mode:
        now = utc_now()
        user_message = {"id": str(uuid4()), "role": "user", "body": payload.question, "document_id": document["id"], "created_at": now, "status": "accepted"}
        assistant_message = {
            "id": str(uuid4()), "role": "assistant", "body": "Đang tạo câu trả lời…", "document_id": document["id"], "created_at": now,
            "status": "processing", "mode": "answer_question_job", "citations": [], "trace_id": trace_id,
            "structured_answer": {"presentation": "processing_v1", "answer": "Đang tạo câu trả lời…", "summary": "Worker đang truy hồi evidence và kiểm tra cấu trúc trả lời.", "sections": [], "formulas": [], "tables": [], "claims": [], "warnings": [], "cited_pages": []},
        }
        queued_trace = [
            trace_event("question_received", "ok", trace_id=trace_id, question_chars=len(payload.question)),
            trace_event("job_enqueue", "queued", kind="answer_question"),
        ]
        if document.get("extraction_status") != "ready":
            queued_trace.append(trace_event("wait_for_document", "waiting", extraction_status=document.get("extraction_status", "queued")))
            assistant_message["body"] = "Đã nhận câu hỏi. Trợ lý sẽ trả lời ngay khi tài liệu sẵn sàng."
            assistant_message["structured_answer"]["answer"] = assistant_message["body"]
            assistant_message["structured_answer"]["summary"] = "Câu hỏi đang chờ tài liệu được đọc xong."
        assistant_message["trace"] = queued_trace
        with catalog_lock:
            session["messages"].extend([user_message, assistant_message])
            session["updated_at"] = now
        result: dict[str, Any] = {}

        def remember(store, job: dict[str, Any]) -> None:
            # The resend key is saved with the question, so a resend after an error never asks twice.
            result.update({"user_message": user_message, "assistant_message": assistant_message, "limitations": [], "trace_id": trace_id, "status": "queued", "job": job})
            if idempotency_key:
                stored = json.loads(json.dumps(result, default=str))
                store.put_idempotency_response(UUID(str(session.get("owner_id", LOCAL_OWNER_ID))), IDEMPOTENT_ASK_ROUTE, idempotency_key, request_fingerprint, stored)
                request_keys[idempotency_key] = {"request_hash": request_fingerprint, "response": stored, "created_at": utc_now(), "route": IDEMPOTENT_ASK_ROUTE}

        try:
            job = _save_with_job(
                session, kind="answer_question", dedup_key=f"answer:{assistant_message['id']}",
                payload={"session_id": session_id, "document_id": document["id"], "question": payload.question, "user_message_id": user_message["id"], "assistant_message_id": assistant_message["id"], "trace_id": trace_id},
                input_data_revision=int(session.get("data_revision") or 0), prepare=remember,
            )
        except Exception:
            with catalog_lock:
                session["messages"] = [item for item in session["messages"] if item is not user_message and item is not assistant_message]
                if idempotency_key:
                    request_keys.pop(idempotency_key, None)
            raise
        response.status_code = 202
        flow_log("ANSWER_JOB_QUEUED", trace_id=trace_id, session_id=session_id, document_id=document["id"], job_id=job.get("id"), assistant_message_id=assistant_message["id"])
        return result
    if str(document.get("source_format") or "pdf") != "pdf" or assistant_mode() == "tools":
        if document.get("extraction_status") != "ready":
            raise user_error(409, "EXTRACTION_NOT_READY")
        owner = session.get("owner_id", LOCAL_OWNER_ID)
        artifact = _load_extraction_artifact(document["extraction_name"])
        source_format = str(document.get("source_format") or "pdf")
        if source_format != "pdf":
            try:
                native = answer_native_document(
                    payload.question,
                    artifact,
                    source_format=source_format,
                    source_path=cache_document(document["storage_name"]) if source_format == "xlsx" else None,
                    document_version_id=str(document.get("version_id") or document["id"]),
                    trace_id=trace_id,
                    history=history_for_document(session, document["id"]),
                )
            except ProviderError as exc:
                raise ai_failure(exc.code, str(exc), trace_id, exc.http_status) from exc
            cited_source_regions = native.get("source_regions") or []
            for region in cited_source_regions:
                validate_source_region(region)
            if source_format == "xlsx" and postgres_runtime and cited_source_regions:
                stored_count = _runtime_for_owner(owner).persist_workbook_source_regions(
                    chat_id=UUID(str(session_id)),
                    document_id=UUID(str(document["id"])),
                    document_version_id=UUID(str(document.get("version_id") or document["id"])),
                    source_regions=cited_source_regions,
                )
                flow_log("WORKBOOK_SOURCES_PERSISTED", trace_id=trace_id, session_id=session_id,
                         document_id=document["id"], source_region_count=stored_count)
            now = utc_now()
            citations = native.get("evidence") or []
            body = str(native.get("answer") or "")
            answer_trace = [*trace, *[{**event, "at": event.get("at") or now} for event in native.get("trace", [])]]
            answer_generation = next((event for event in native.get("trace", []) if event.get("stage") == "answer_generation"), {})
            sections = native.get("sections") or []
            for event in native.get("trace", []):
                flow_log("NATIVE_ANSWER_STAGE", trace_id=trace_id, session_id=session_id, document_id=document["id"],
                         source_format=source_format, stage=event.get("stage"), status=event.get("status"))
            assistant_message = {
                "id": str(uuid4()), "role": "assistant", "body": body,
                "document_id": document["id"], "created_at": now,
                "status": "completed", "mode": f"ai:{answer_generation.get('provider', 'native_document')}",
                "trace_id": trace_id, "citations": citations,
                "structured_answer": {
                    "presentation": "document_answer_v1", "answer": body, "summary": "",
                    "sections": sections, "formulas": [], "tables": [],
                    "claims": [claim for section in sections for claim in section.get("claims", [])],
                    "warnings": native.get("warnings") or [], "cited_pages": [], "evidence": citations,
                    "source_format": source_format,
                },
                "answer_inputs": [],
            }
            snapshot_answer_revision(assistant_message)
            answer_trace.append(trace_event("persistence", "committed", assistant_message_id=assistant_message["id"], citation_count=len(citations)))
            assistant_message["trace"] = answer_trace
            user_message = {"id": str(uuid4()), "role": "user", "body": payload.question, "document_id": document["id"], "created_at": now}
            _append_exchange(session, user_message, assistant_message, now, document=document, marker=marker)
            flow_log("NATIVE_ANSWER_PERSISTED", trace_id=trace_id, session_id=session_id, document_id=document["id"], source_format=source_format, citation_count=len(citations))
            return finish({"user_message": user_message, "assistant_message": assistant_message, "limitations": native.get("limitations") or [], "trace_id": trace_id})
        try:
            return finish(answer_document(
                session, document, payload.question, trace_id, trace, catalog,
                overlay=lambda document, extraction: extraction_with_evidence_revisions(document, extraction, artifact),
                snapshot=snapshot_answer_revision,
                load_extraction=lambda name: artifact,
                resolve_pdf=cache_pdf,
                save=lambda value: save_session(session, owner),
                persist_chart=(lambda result, region_key: _persist_chart_read(session, document, result, region_key)) if postgres_runtime else None,
            ))
        except ProviderError as exc:
            raise ai_failure(exc.code, str(exc), trace_id, exc.http_status) from exc
        except AssistantError as exc:
            flow_log("ASSISTANT_INCOMPLETE", trace_id=trace_id, session_id=session_id, document_id=document["id"],
                     tool_errors=_tool_errors(exc))
            raise ai_failure("ASSISTANT_INCOMPLETE", str(exc), trace_id) from exc
    # Only a clarification asked about *this* document can be answered here;
    # a pending clarification on another PDF in the session must not be
    # merged into this question.
    previous_assistant = next(
        (item for item in reversed(session["messages"]) if item.get("role") == "assistant" and item.get("document_id") == document["id"]),
        None,
    )
    prior_clarification_plan = (
        previous_assistant.get("question_plan")
        if previous_assistant and previous_assistant.get("mode") == "question_clarification"
        else None
    )
    planning = plan_question(
        payload.question,
        document["id"],
        catalog=build_catalog(_base_extraction_or_none(document)),
        history=_planner_history(session, document["id"]),
        prior_clarification_plan=prior_clarification_plan,
        **_planner_call(),
    )
    question_plan = validate_question_plan_v2(planning.plan)
    trace.append(
        trace_event(
            "question_plan",
            question_plan["status"],
            question_plan_id=question_plan["question_plan_id"],
            operation=(question_plan.get("operation") or {}).get("type"),
            fact_keys=[item["fact_key"] for item in question_plan["facts"]],
            planner=planning.planner,
            planner_fallback=planning.fallback_code,
            rules_applied=planning.rules_applied,
        )
    )
    if question_plan["status"] == "unsupported":
        if planning.provider_error:
            # The rules alone call many answerable questions out of scope;
            # saying so would hide that the AI planner failed.
            raise ai_failure(planning.provider_error, "planner failed; rules fallback found the question unsupported", trace_id)
        return finish(_persist_unsupported(session, session_id, document, payload.question, question_plan, trace, trace_id))
    if question_plan["status"] == "needs_clarification":
        clarification = question_plan["clarification"]
        trace.append(trace_event("clarification_requested", "waiting_for_user", reason_code=clarification["reason_code"]))
        now = utc_now()
        user_message = {"id": str(uuid4()), "role": "user", "body": payload.question, "document_id": document["id"], "created_at": now}
        assistant_message = {
            "id": str(uuid4()),
            "role": "assistant",
            "body": clarification["question_to_user"],
            "document_id": document["id"],
            "created_at": now,
            "mode": "question_clarification",
            "citations": [],
            "trace_id": trace_id,
            "question_plan": question_plan,
            "structured_answer": {
                "presentation": "clarification_v1",
                "answer": clarification["question_to_user"],
                "summary": "",
                "sections": [{"heading": "Cần làm rõ", "points": clarification["options"], "evidence_pages": []}],
                "formulas": [],
                "tables": [],
                "claims": [],
                "warnings": [],
                "cited_pages": [],
            },
        }
        snapshot_answer_revision(assistant_message)
        trace.append(trace_event("persistence", "committed", artifact="runtime/sessions.json", assistant_message_id=assistant_message["id"], citation_pages=[]))
        assistant_message["trace"] = trace
        _append_exchange(session, user_message, assistant_message, now)
        flow_log("CLARIFICATION_PERSISTED", trace_id=trace_id, session_id=session_id, document_id=document["id"], assistant_message_id=assistant_message["id"], reason_code=clarification["reason_code"])
        return finish({"user_message": user_message, "assistant_message": assistant_message, "limitations": ["Đang chờ người dùng chọn cách hiểu trước khi truy hồi hoặc tính toán"], "trace_id": trace_id})
    retrieval_question = question_plan["original_question"]
    ranked_pages = relevant_pages(document, retrieval_question, limit=3)
    page, score = ranked_pages[0]
    context_pages = [item[0] for item in ranked_pages]
    retrieval_status = "ok" if score > 0 else "weak_match"
    context_manifest = [{"page": int(item[0]["page"]), "score": item[1], "chars": len(str(item[0].get("text", ""))), "text_sha256": sha256(str(item[0].get("text", "")).encode("utf-8")).hexdigest()} for item in ranked_pages]
    trace.append(trace_event("retrieval", retrieval_status, provider="local_token_overlap", pages=[item["page"] for item in context_pages], scores=[item[1] for item in ranked_pages], context_manifest=context_manifest))
    normalized_question = normalize_search_text(retrieval_question)
    summary_request = any(normalize_search_text(marker) in normalized_question for marker in ("tóm tắt", "tổng quan", "nội dung chính", "summary"))
    minimum_score = 2
    if score < minimum_score and not summary_request:
        trace.append(trace_event("answer_generation", "rejected", code="NO_TEXT_EVIDENCE"))
        flow_log("RETRIEVAL_REJECTED", trace_id=trace_id, session_id=session_id, document_id=document["id"], code="NO_TEXT_EVIDENCE", score=score, minimum_score=minimum_score, question_chars=len(payload.question))
        raise user_error(422, "NO_TEXT_EVIDENCE", extra={"trace_id": trace_id})
    flow_log(
        "RETRIEVAL_SELECTED",
        trace_id=trace_id,
        session_id=session_id,
        document_id=document["id"],
        page=page["page"],
        score=score,
        question_chars=len(payload.question),
        question_sha256=sha256(payload.question.encode("utf-8")).hexdigest(),
        provider="local_token_overlap",
    )
    selected_scores = {int(item[0]["page"]): item[1] for item in ranked_pages}
    operation = question_plan.get("operation") or {}
    facts = question_plan.get("facts", [])
    structured = operation.get("type") != "lookup" or any(fact.get("measure") != "unknown" and fact.get("period") for fact in facts)
    if not structured and any(fact.get("measure") != "unknown" and fact.get("subject") for fact in facts):
        # A lookup naming only a subject ("doanh thu vùng A") used to skip
        # evidence and charts entirely. Use them when they can answer: a
        # matching number, or a chart on the retrieved pages; otherwise keep
        # the text answer.
        artifact = _load_extraction_artifact(document["extraction_name"])
        probe_extraction = extraction_with_evidence_revisions(document, with_chart_batches(document, artifact), artifact)
        context_page_numbers = {int(item["page"]) for item in context_pages}
        probe = resolve_evidence(question_plan, probe_extraction, context_page_numbers)
        structured = probe["status"] == "resolved" or (
            probe["status"] == "chart_required"
            and any(int(region["page_number"]) in context_page_numbers for region in probe_extraction.get("chart_regions", []))
        )
    if structured:
        artifact = _load_extraction_artifact(document["extraction_name"])
        extraction = extraction_with_evidence_revisions(document, with_chart_batches(document, artifact), artifact)
        resolution = resolve_evidence(question_plan, extraction, {int(item["page"]) for item in context_pages})
        trace.append(
            trace_event(
                "evidence_resolution",
                resolution["status"],
                question_plan_id=question_plan["question_plan_id"],
                bindings=[{"fact_key": item["fact_key"], "evidence_revision_id": item["evidence_revision_id"], "page": item["page_number"]} for item in resolution["bindings"]],
                missing_fact_keys=resolution["missing_fact_keys"],
            )
        )
        allowed_chart_facts = set(question_plan["source_strategy"]["chart_fact_keys"]) & set(resolution["missing_fact_keys"])
        candidate_charts = [region for region in extraction.get("chart_regions", []) if int(region["page_number"]) in {int(item["page"]) for item in context_pages}]
        # Do not digitize all pictures on a relevant page. With multiple
        # candidates, defer until the planner/UI supplies a unique source.
        if len(candidate_charts) > 1:
            chart_terms = set(normalize_search_text(retrieval_question).split())
            ranked_charts = [(len(chart_terms & set(normalize_search_text(str(r.get("text", ""))).split())), r) for r in candidate_charts]
            best = max(score for score, _ in ranked_charts)
            candidate_charts = [r for score, r in ranked_charts if score == best] if best > 0 else []
            if len(candidate_charts) != 1:
                candidate_charts = []
        if resolution["status"] == "chart_required" and allowed_chart_facts and candidate_charts:
            chart_result = chart_reader.read(
                ChartReadRequest(
                    document_version_id=str(document.get("version_id") or document["id"]),
                    question_plan_id=question_plan["question_plan_id"],
                    fact_keys=tuple(sorted(allowed_chart_facts)),
                    chart_region_keys=tuple(region["chart_region_key"] for region in candidate_charts),
                    chart_regions=tuple(candidate_charts),
                    source_pdf_path=cache_pdf(document["storage_name"]),
                    page_numbers=tuple(int(item["page"]) for item in context_pages),
                    fact_requirements=tuple(
                        item for item in question_plan["facts"]
                        if item["fact_key"] in allowed_chart_facts
                    ),
                )
            )
            trace.append(
                trace_event(
                    "chart_read",
                    chart_result["status"],
                    policy="only_if_required_fact_unresolved",
                    fact_keys=chart_result["fact_keys"],
                    code=chart_result["code"],
                )
            )
            if chart_result.get("evidence_batch"):
                chart_batch_payload = chart_result["evidence_batch"]
                if postgres_runtime:
                    # Lazy chart extraction is still durable.  Persist before
                    # resolving the answer so every citation/input points to
                    # a real chat-local evidence revision, never an ``evr:``
                    # placeholder that cannot be inserted into PostgreSQL.
                    try:
                        chart_revision_ids = _runtime_for_owner(
                            UUID(str(session.get("owner_id", LOCAL_OWNER_ID)))
                        ).persist_on_demand_chart(
                            chat_id=UUID(session_id),
                            document_version_id=UUID(str(document.get("version_id") or document["id"])),
                            evidence_batch=chart_batch_payload,
                            question_plan_id=question_plan["question_plan_id"],
                        )
                    except (PermissionError, RuntimeError, ValueError) as exc:
                        trace.append(trace_event("chart_persistence", "failed", code=str(exc)))
                        raise user_error(503, "CHART_EVIDENCE_PERSISTENCE_FAILED", extra={"trace_id": trace_id}) from exc
                    for item in chart_batch_payload.get("evidences", []):
                        revision_id = chart_revision_ids.get(str(item.get("evidence_key")))
                        if revision_id:
                            item["current_revision_id"] = str(revision_id)
                    trace.append(
                        trace_event(
                            "chart_persistence",
                            "committed",
                            extraction_run_id=chart_batch_payload.get("extraction_run_id"),
                            revision_count=len(chart_revision_ids),
                        )
                    )
                # On-demand evidence augments this calculation only; the
                # immutable base extraction artifact is never overwritten.
                chart_artifact = dict(extraction)
                chart_batch = dict(extraction["evidence_batch"])
                chart_batch["evidences"] = [
                    *chart_batch.get("evidences", []),
                    *chart_result["evidence_batch"].get("evidences", []),
                ]
                chart_artifact["evidence_batch"] = chart_batch
                resolution = resolve_evidence(question_plan, chart_artifact, {int(item["page"]) for item in context_pages})
                trace.append(trace_event("evidence_resolution", resolution["status"], source="on_demand_chart", missing_fact_keys=resolution["missing_fact_keys"]))
        calculation = validate_calculation_result_v1(execute_calculation(question_plan, resolution))
        trace.append(
            trace_event(
                "calculation",
                calculation["status"],
                formula_id=calculation["formula_id"],
                reason_code=calculation["reason_code"],
                input_revision_ids=[item["evidence_revision_id"] for item in calculation["operands"]],
            )
        )
        answer, structured_answer = calculation_answer(question_plan, calculation, resolution["bindings"])
        if resolution["status"] == "chart_required":
            # The reason was only in the HTTP response's limitations, so the
            # saved answer just said "Không đủ dữ liệu" with no explanation.
            chart_attempted = any(event["stage"] == "chart_read" for event in trace)
            structured_answer["warnings"].append(
                "Đã đọc biểu đồ nhưng chưa xác minh được nhãn/trục, nên không dùng số đọc được; chế độ AI có bước kiểm tra trực quan."
                if chart_attempted else "Số liệu cần lấy từ biểu đồ nhưng chưa xác định được biểu đồ nguồn."
            )
        citations = [
            {
                "page": int(item["page_number"]),
                "bbox": item["bbox"],
                "score": selected_scores.get(int(item["page_number"]), 0),
                "evidence_revision_id": item["evidence_revision_id"],
                "method_label": item["method_label"],
            }
            for item in resolution["bindings"]
        ]
        now = utc_now()
        user_message = {"id": str(uuid4()), "role": "user", "body": payload.question, "document_id": document["id"], "created_at": now}
        input_by_fact = {item["fact_key"]: item for item in resolution["bindings"]}
        answer_inputs = [
            {**operand, "evidence_key": input_by_fact[operand["fact_key"]]["evidence_key"], "page_number": input_by_fact[operand["fact_key"]]["page_number"], "bbox": input_by_fact[operand["fact_key"]]["bbox"]}
            for operand in calculation["operands"]
            if operand["fact_key"] in input_by_fact
        ]
        assistant_message = {
            "id": str(uuid4()),
            "role": "assistant",
            "body": answer,
            "document_id": document["id"],
            "created_at": now,
            "mode": "deterministic_calculation",
            "citations": citations,
            "trace_id": trace_id,
            "question_plan": question_plan,
            "calculation_result": calculation,
            "answer_inputs": answer_inputs,
            "structured_answer": structured_answer,
        }
        snapshot_answer_revision(assistant_message)
        trace.append(trace_event("answer_generation", "ok", provider="deterministic_calculator", format="structured_answer_v1"))
        trace.append(trace_event("persistence", "committed", artifact="runtime/sessions.json", assistant_message_id=assistant_message["id"], citation_pages=structured_answer["cited_pages"], input_revision_ids=[item["evidence_revision_id"] for item in calculation["operands"]]))
        assistant_message["trace"] = trace
        _append_exchange(session, user_message, assistant_message, now, document=document, marker=marker)
        flow_log("ANSWER_PERSISTED", trace_id=trace_id, session_id=session_id, document_id=document["id"], assistant_message_id=assistant_message["id"], citation_pages=structured_answer["cited_pages"], mode="deterministic_calculation", calculation_status=calculation["status"])
        return finish({
            "user_message": user_message,
            "assistant_message": assistant_message,
            "limitations": (["Chưa xác định được nguồn biểu đồ hoặc số liệu đủ căn cứ; cần chọn vùng nguồn và xác minh nhãn/trục"] if resolution["status"] == "chart_required" else []),
            "trace_id": trace_id,
        })
    provider = None
    provider_answer = None
    mode = "deterministic_text_retrieval"
    limitations = ["Chưa dùng LLM", "Citation hiện ở mức trang; chưa có bbox cho PDF upload mới"]
    active_provider_mode = provider_mode()
    if active_provider_mode in {"gemini", "openrouter"}:
        provider_name = active_provider_mode
        default_model = "gemini-2.5-flash" if provider_name == "gemini" else "openai/gpt-6-luna"
        configured_model = os.getenv("GEMINI_MODEL" if provider_name == "gemini" else "OPENROUTER_MODEL", default_model)
        flow_log("AI_PROVIDER_REQUESTED", trace_id=trace_id, provider=provider_name, model=configured_model, context_pages=[item["page"] for item in context_pages])
        trace.append(trace_event("ai_provider", "running", provider=provider_name, model=configured_model, context_pages=[item["page"] for item in context_pages], response_format="structured_json"))
        try:
            provider = live_provider()
            provider_answer = provider.answer(payload.question, context_pages) if provider else None
        except ProviderError as exc:
            trace.append(trace_event("ai_provider", "failed", code=exc.code))
            flow_log("AI_PROVIDER_FAILED", trace_id=trace_id, code=exc.code)
            raise ai_failure(exc.code, str(exc), trace_id, exc.http_status) from exc
        if provider_answer is None:
            raise ai_failure("AI_NOT_CONFIGURED", "AI provider is not configured", trace_id)
        trace.append(trace_event("ai_provider", "validated", provider=provider_answer.provider, model=provider_answer.model, response_sha256=provider_answer.response_sha256, cited_pages=provider_answer.cited_pages))
        flow_log("AI_PROVIDER_ACCEPTED", trace_id=trace_id, provider=provider_answer.provider, model=provider_answer.model, response_sha256=provider_answer.response_sha256, cited_pages=provider_answer.cited_pages)
        answer = provider_answer.answer_text
        citation_pages = provider_answer.cited_pages
        mode = f"ai:{provider_answer.provider}"
        limitations = ["AI chỉ diễn đạt dựa trên context đã chọn", "Chưa có bbox cho PDF upload mới", "Phép tính số vẫn phải do calculator deterministic thực hiện"]
    else:
        compact = " ".join(page["text"].split())
        excerpt = compact[:700] + ("…" if len(compact) > 700 else "")
        answer = f"Nội dung liên quan nhất tôi tìm thấy ở trang {page['page']}: {excerpt}"
        citation_pages = [page["page"]]
        # Keep the local/offline path visually equivalent to the AI path.  The
        # excerpt remains verbatim retrieval text; this structure only adds a
        # presentation contract so the UI does not fall back to one plain blob.
        structured_answer = {
            "presentation": "retrieval_excerpt",
            "retrieved_excerpt": excerpt,
            "answer": f"Có nội dung liên quan ở trang {page['page']}; dưới đây là trích đoạn được truy hồi.",
            "summary": "Câu trả lời offline chỉ trình bày dữ liệu đã truy hồi, không suy diễn thêm.",
            "sections": [{
                "heading": f"Trích đoạn liên quan · trang {page['page']}",
                "points": [],
                "evidence_pages": [page["page"]],
            }],
            "formulas": [],
            "tables": [],
            "claims": [],
            "warnings": ["Đang dùng retrieval cục bộ; bật OpenRouter/Gemini để nhận phân tích có cấu trúc và bảng."],
            "cited_pages": citation_pages,
        }
        trace.append(trace_event("answer_generation", "ok", provider="deterministic_text_retrieval"))
    if provider_answer is None:
        assistant_structured_answer = structured_answer
    else:
        assistant_structured_answer = provider_answer.structured
    citations = [{"page": citation_page, "bbox": None, "score": selected_scores.get(citation_page, 0)} for citation_page in citation_pages]
    now = utc_now()
    user_message = {"id": str(uuid4()), "role": "user", "body": payload.question, "document_id": document["id"], "created_at": now}
    assistant_message = {
        "id": str(uuid4()), "role": "assistant", "body": answer, "document_id": document["id"], "created_at": now,
        "mode": mode, "citations": citations, "trace_id": trace_id, "question_plan": question_plan,
    }
    if assistant_structured_answer is not None:
        assistant_message["structured_answer"] = assistant_structured_answer
        if provider_answer is not None:
            trace.append(trace_event("answer_generation", "ok", provider=provider_answer.provider, format="structured_answer_v1"))
    snapshot_answer_revision(assistant_message)
    trace.append(trace_event("persistence", "committed", artifact="runtime/sessions.json", assistant_message_id=assistant_message["id"], citation_pages=citation_pages))
    assistant_message["trace"] = trace
    _append_exchange(session, user_message, assistant_message, now)
    flow_log(
        "ANSWER_PERSISTED",
        trace_id=trace_id,
        session_id=session_id,
        document_id=document["id"],
        assistant_message_id=assistant_message["id"],
        citation_pages=citation_pages,
        mode=mode,
    )
    return finish({"user_message": user_message, "assistant_message": assistant_message, "limitations": limitations, "trace_id": trace_id})


@app.get(
    "/api/v1/sessions/{session_id}/messages/{message_id}/trace",
    tags=["sessions"],
    summary="Inspect persisted message data flow",
    description="Doc trace da commit cung assistant message: retrieval, AI validation (neu co), answer_generation va persistence. Khong doc prompt/raw PDF.",
    response_model=MessageTraceResponse,
    response_description="Trace events theo thu tu thuc thi.",
    responses=OPENAPI_COMMON_ERRORS,
)
def read_session_message_trace(session_id: str, message_id: str, request: Request) -> dict[str, Any]:
    session = get_session(session_id, owner_id_for_request(request))
    message = next((item for item in session["messages"] if item["id"] == message_id), None)
    if message is None or message.get("role") != "assistant":
        raise user_error(404, "MESSAGE_TRACE_NOT_FOUND")
    return {"session_id": session_id, "message_id": message_id, "trace_id": message.get("trace_id"), "trace": message.get("trace", [])}


@app.post(
    "/api/v1/documents/uploads",
    tags=["documents"],
    summary="Legacy multi-format upload compatibility endpoint",
    description="Upload vào session tương thích. Luồng chính nên tạo session rồi POST /sessions/{session_id}/documents.",
    response_model=LegacyUploadResponse,
    response_description="Upload metadata và next_action theo định dạng tài liệu.",
    responses={413: {"description": "Tệp vượt quá 100 MiB hoặc giới hạn định dạng."}, 422: {"description": "Tệp không hợp lệ hoặc định dạng chưa được hỗ trợ."}},
)
def upload_document(request: Request, background_tasks: BackgroundTasks, file: UploadFile = File(...)) -> dict[str, Any]:
    """Compatibility upload: persist the file in a server-owned local session."""
    owner_id = owner_id_for_request(request)
    if postgres_runtime:
        created = create_session(SessionCreateRequest(title="Tài liệu tải lên"), request)
        result = _upload_into(get_session(created["session"]["id"],owner_id),owner_id,request,background_tasks,file)
        return {"upload": {**result["document"], "persistence": result["persistence"]}, "next_action": "Open the document in its format-specific reader."}
    default_id = f"legacy-upload-{owner_id}"
    with catalog_lock:
        if default_id not in catalog["sessions"]:
            now = utc_now()
            catalog["sessions"][default_id] = {"id": default_id, "owner_id": str(owner_id), "title": "Uploads", "created_at": now, "updated_at": now, "documents": [], "messages": []}
    with guest_upload_slot(owner_id):
        document = persist_pdf(file, catalog["sessions"][default_id])
    background_tasks.add_task(_extract_in_background, default_id, document["id"], trace_id_for(request), owner_id)
    return {"upload": {**document, "persistence": {"adapter": "cloudflare_r2" if uses_remote_object_storage() else "local_filesystem", "binary_retained": True, "max_bytes": MAX_DOCUMENT_BYTES, "max_pages": MAX_PDF_PAGES, "source_format": document.get("source_format", "pdf")}}, "next_action": "Open the document in its format-specific reader."}
