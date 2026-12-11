# Hop dong API MVP

## Luồng API chính

FastAPI cung cấp một contract session/document duy nhất. Runtime có hai adapter rõ ràng: JSON offline (mặc định cho test) và PostgreSQL khi bật `PERSISTENCE_BACKEND=postgres`:

- `GET /health` — liveness + capability/readiness summary; không gọi model AI.
- `GET /health/ready` — readiness thật của các adapter đang chọn; trả `503` và
  `blockers` nếu PostgreSQL/R2/extractor bắt buộc chưa sẵn sàng.
- `POST /api/v1/sessions` — tạo phiên tài liệu.
- `/health.storage` reports the selected object-store adapter; R2 reports only
  backend, bucket, configuration and readiness, never credentials or object keys.
- `POST /api/v1/sessions/{session_id}/documents` — upload và bắt đầu trích xuất PDF.
- `POST /api/v1/sessions/{session_id}/messages` — hỏi tài liệu theo flow planner → evidence → calculator → answer.
- `GET /api/v1/sessions/{session_id}/messages/{message_id}/trace` — audit flow đã lưu.

FastAPI sinh OpenAPI tại `/openapi.json` và Swagger UI tại `/docs`. Contract local này chưa phải auth-ready public API.

## 1. Quy uoc

- Base path: `/api/v1`; JSON UTF-8; timestamp RFC 3339 UTC.
- ID la UUID do server tao. Client khong gui `owner_id` cho resource so huu.
- So chinh xac (`NUMERIC`) la chuoi thap phan, vi du `"58"`, `"154.054054"`.
- Page bat dau tu 1. Bbox chuan hoa `[x0,y0,x1,y1]` voi goc tren-trai.
- Mutation co nguy co retry nhan `Idempotency-Key`; edit co `expected_revision_id`.
- List dung cursor; response co `items`, `next_cursor`.
- Job dai tra `202 Accepted` voi `job_id` va resource placeholder.

## 2. Error envelope

```json
{
  "error": {
    "code": "revision_conflict",
    "message": "Can cu da co phien ban moi. Hay tai lai truoc khi sua.",
    "details": {"current_revision_id": "..."},
    "request_id": "..."
  }
}
```

Ma toi thieu: `validation_error`, `unauthenticated`, `forbidden`, `not_found`, `revision_conflict`, `idempotency_conflict`, `unsupported_pdf`, `job_failed`, `rate_limited`.

## 3. Endpoint map

### Identity

- `POST /auth/register`, `/auth/login`, `/auth/logout`
- `POST /auth/password/forgot`, `/auth/password/reset`
- `GET /me`, `PATCH /me`

### Projects/documents

- `GET|POST /projects`; `GET|PATCH|DELETE /projects/{id}`
- `GET|POST /documents`; `GET|PATCH|DELETE /documents/{id}`
- `POST /documents/{id}/versions` (multipart upload, idempotent)
- `GET /document-versions/{id}`; `GET /document-versions/{id}/extraction-runs`
- `GET /jobs/{id}`; `GET /jobs/{id}/events?after=` (SSE hoac polling fallback)

### Chats/messages

- `GET|POST /chats`; `GET|PATCH|DELETE /chats/{id}`
- `POST /chats/{id}/sources`; `PATCH /chats/{id}/sources/{source_id}`
- `GET /chats/{id}/messages?cursor=`
- `POST /chats/{id}/messages` de dat cau hoi
- `GET /messages/{id}/answer-revisions`; `GET /answer-revisions/{id}`
- `POST|DELETE /messages/{id}/pin`

### Evidence

- `GET /chats/{id}/evidences?source_id=&cursor=`
- `GET /chat-evidences/{id}`; `GET /chat-evidences/{id}/revisions`
- `POST /chat-evidences/{id}/revisions` voi action `verify|edit|mark_error|restore`
- `POST /messages/{id}/recalculate`

## 4. Payload mau

### Dat cau hoi

```json
{
  "content": "Trong quy 3, khu vuc nao tang nhieu nhat so voi quy 1?",
  "context": {
    "active_source_ids": ["uuid"],
    "focused_region_id": null
  }
}
```

Response `202`:

```json
{
  "user_message_id": "uuid",
  "assistant_message_id": "uuid",
  "job_id": "uuid",
  "input_data_revision": 7
}
```

### Sua can cu

```json
{
  "expected_revision_id": "uuid",
  "action": "edit",
  "reason": "Nhan tren bieu do ghi 58, khong phai 38",
  "data_status": "valid",
  "numeric_value": "58",
  "text_value": null,
  "semantic": {
    "measure": {"label": "Doanh thu thuan"},
    "subject": {"label": "Mien Bac"},
    "unit": {"code": "VND_MILLION", "label": "trieu dong", "multiplier": "1000000"},
    "period": {"status": "partial", "label": "Quy 1", "start": null, "end": null, "basis": "explicit"},
    "dimensions": {},
    "value_operator": "eq"
  }
}
```

Response gom revision moi, `chat_data_revision`, `affected_message_ids`, `job_ids`.

### Structured answer cua AI (local vertical slice)

Khi `REPORT_QA_AI_MODE=gemini` hoac `openrouter`, assistant message co them
`structured_answer`. Day la presentation contract, khong phai ket qua tinh toan
authoritative:

```json
{
  "answer": "Doanh thu mảng trò chơi trực tuyến tăng trong kỳ.",
  "summary": "Tóm tắt ngắn, chỉ dựa trên context máy chủ đã chọn.",
  "sections": [{"heading": "Tăng trưởng", "points": ["..."], "evidence_pages": [2]}],
  "formulas": [],
  "tables": [],
  "claims": [{
    "claim": "Tổng bookings tăng 48% so với cùng kỳ.",
    "evidence_pages": [3],
    "evidence_quotes": ["Tổng bookings tăng 48% YoY"]
  }],
  "warnings": [],
  "cited_pages": [2, 3]
}
```

Server chỉ nhận `evidence_pages` trong ba trang retrieval đã gửi cho provider.
Mỗi `evidence_quotes` phải xuất hiện trong text context sau chuẩn hóa Unicode và
khoảng trắng; nếu không, request bị từ chối với `AI_UNSUPPORTED_EVIDENCE`.
`trace` lưu `context_manifest` gồm trang, điểm retrieval, số ký tự và SHA-256
của text, không lưu toàn bộ prompt hoặc nội dung PDF vào log.

### Answer revision rut gon

```json
{
  "id": "uuid",
  "status": "answered",
  "answer_text": "...",
  "operation": {"name": "growth_rate_ranking", "rounding": {"display_decimals": 2}},
  "result": {"winner_subjects": ["Mien Nam"], "value": "80"},
  "assessment": {"complete": true, "reasons": []},
  "inputs": [
    {"param_key": "MN_Q1", "role": "comparison_group", "evidence_revision_id": "uuid"}
  ],
  "scopes": [
    {"chat_source_id": "uuid", "filter": {"measure": "Doanh thu", "periods": ["Q1", "Q3"], "all_subjects": true}}
  ],
  "claims": [
    {"text": "...", "evidence_revision_ids": ["uuid"], "source_regions": [{"page": 2, "bbox": [0.1, 0.2, 0.7, 0.8]}]}
  ]
}
```

`claims` co the duoc luu trong `result/assessment` o prototype, nhung neu can query doc lap thi tao ADR va table moi; khong them schema ngam.

## 5. Concurrency va idempotency

- Cung owner + route + key + request hash: tra response da luu.
- Cung key nhung khac hash: `409 idempotency_conflict`.
- Evidence edit dung optimistic concurrency qua `expected_revision_id`.
- Answer publish dung server-side `input_data_revision`; client khong the ep publish revision cu.

## 6. Quyen va loc du lieu

Moi query resource phai loc theo authenticated user o DB/repository. `404` duoc uu tien cho resource khong thuoc owner de tranh ro ri ton tai. Signed URL chi tao sau ownership check va het han ngan.

## 7. Header va HTTP semantics

| Header | Dung cho | Quy tac |
|---|---|---|
| `Idempotency-Key` | POST upload/message/retry/purge | Bat buoc voi mutation co the retry; 24-72h retention |
| `If-Match` hoac body `expected_revision_id` | evidence/source state change | Mismatch -> 409 `revision_conflict` |
| `X-Request-ID` | moi request | Server chap nhan hop le hoac sinh moi, tra lai |
| `Retry-After` | 429/503 | Seconds hoac HTTP date |
| `Last-Event-ID` | SSE reconnect | Resume job events; client van GET final resource |

HTTP: 200 read/update sync; 201 resource sync; 202 job async; 204 delete/unpin; 400 malformed; 401 no session; 404 hidden/not found; 409 state/idempotency conflict; 413 size; 415 media; 422 domain validation; 429 limit; 503 dependency unavailable.

## 8. Resource representation bat buoc

- Moi resource co `id`, relevant version/state, `created_at`; mutable resource co `updated_at`.
- Chat response co `data_revision` va active source summaries.
- Evidence response tach `origin`, `current_revision`, `history_summary`.
- Answer response tach `question_context`, `operation`, `result`, `assessment`, `inputs`, `scopes`, `claims`.
- Job response co `kind/status/attempts/progress/error_code/resource_ids`; khong tra stack/provider raw response.

## 9. Endpoint authorization matrix

| Resource | Read | Create/update | Ghi chu |
|---|---|---|---|
| project/document/version | owner | owner | document version bytes bat bien |
| extraction run/region | owner qua document | system worker; user schedule qua API | completed payload read-only |
| chat/source/message | owner | owner/system worker | source phai cung owner |
| evidence revision | owner | owner qua expected revision | raw origin khong sua |
| answer revision | owner | system worker only | user chi retry/recalc request |
| job/events | owner qua resource | system worker | client khong set lease/status |
| audit/request key | khong public hoac gioi han | system | khong expose secret/hash |

## 10. Pagination, sorting va expansion

- Cursor opaque encode sort key + ID; khong offset cho message/history lon.
- Message sort `sequence_no ASC`; revision `revision_no DESC`; chat list `updated_at DESC,id`.
- `limit` default 50, max 200.
- Expansion allowlist, vi du `include=current_answer,input_summary`; khong co arbitrary join.
- Bbox/source signed URL lay endpoint rieng de quyen va TTL ro.

## 11. Job event contract

SSE event:

```text
id: 4
event: progress
data: {"job_id":"...","status":"running","stage":"extract_tables","progress":0.6}
```

Progress la hint 0..1, co the null; `event_no` monotonic trong job. Event final gom resource IDs. SSE disconnect khong huy job.

## 12. Contract evolution

- API major trong path; additive field khong can major bump.
- Enum moi co the lam client strict vo, nen contract client phai co unknown-state fallback hoac bump phu hop.
- JSONB document co `schema_version`; migration/reader ho tro transition.
- OpenAPI snapshot duoc diff trong CI; breaking change can ADR/migration plan.

## 13. Session/document endpoints

These endpoints are a local vertical slice, not the final authenticated production surface:

| Method/path | Purpose |
|---|---|
| `GET /api/v1/sessions` | List server-owned local sessions and nested documents |
| `POST /api/v1/sessions` | Create a session; accepts title only, never client `owner_id` |
| `GET /api/v1/sessions/{session_id}` | Read session, documents and message history |
| `POST /api/v1/sessions/{session_id}/documents` | Stream, validate, hash and persist one PDF, maximum 100 MiB and 500 pages |
| `GET /api/v1/sessions/{session_id}/documents/{document_id}/file` | Return the immutable original PDF inline |
| `POST /api/v1/sessions/{session_id}/messages` | Retrieve up to three pages, reject low-overlap non-summary questions (score < 2), and persist question/answer/citation |
| `GET /api/v1/sessions/{session_id}/messages/{message_id}/trace` | Read the persisted stage trace for one assistant answer |
| `GET /api/v1/sessions/{session_id}/documents/{document_id}/evidences` | List numeric evidence with immutable original value, current value and current revision ID |
| `GET /api/v1/sessions/{session_id}/documents/{document_id}/evidences/{evidence_key}/revisions` | Read append-only revision history for a numeric evidence item |
| `POST /api/v1/sessions/{session_id}/documents/{document_id}/evidences/{evidence_key}/revisions` | Append an edit using `numeric_value`, `reason`, `expected_revision_id`; return affected answer message IDs |

Upload publication is atomic. A failed or oversized upload must remove its temporary file and must not add document metadata. By default chat responses declare `mode=deterministic_text_retrieval`; page citations have `bbox=null` until a layout extractor produces evidence coordinates.

### Week 1 local evidence-revision slice

On extraction completion, the local runtime creates an `initialize` revision for
every numeric evidence. The extraction artifact remains immutable. A correction
appends an `edit` revision containing `old_numeric_value`, `numeric_value`,
`previous_revision_id`, `reason` and timestamp. A stale
`expected_revision_id` returns `409 EVIDENCE_REVISION_CONFLICT`.

Every deterministic answer stores an `answer_revisions[0].answer_inputs`
snapshot. Each input includes the `evidence_key`, exact current
`evidence_revision_id`, decimal value and locator. When that revision is
superseded, the local runtime marks only answers that used that exact revision
as `needs_update=true`; it does not rewrite their historical snapshot.

`REPORT_QA_AI_MODE=deterministic` is the default. `REPORT_QA_AI_MODE=gemini` enables Gemini 2.5 Flash and `REPORT_QA_AI_MODE=openrouter` enables OpenRouter with `OPENROUTER_API_KEY`/`OPENROUTER_MODEL`. Both adapters request structured JSON and persist `structured_answer` containing `answer`, `summary`, `sections`, `formulas`, `tables`, `claims`, `warnings` and `cited_pages`. Every evidence page must belong to the server-selected context and each claim quote must occur in that context. The model cannot write evidence, bbox or authoritative numeric results.

## 14. Cach doc Swagger va trace

Swagger duoc mo tai `/docs`; mo tag `sessions` de xem luong PDF -> question plan -> evidence -> calculator -> answer -> persistence. Mo `/openapi.json` de dung lam contract snapshot.

Endpoint quan trong nhat de audit la `POST /api/v1/sessions/{session_id}/messages`: response tra `trace_id` va `assistant_message.id`; dung hai gia tri nay de goi `GET /api/v1/sessions/{session_id}/messages/{message_id}/trace`. Chi trace co stage `persistence=committed` moi xac nhan assistant message da ghi vao `runtime/sessions.json`.

### P0 question/evidence/calculation payload

`assistant_message` có thể mang thêm:

- `question_plan`: payload `question-plan-v2`;
- `calculation_result`: payload `calculation-result-v1` khi operation cần tính;
- `answer_inputs`: exact `evidence_revision_id`, decimal value và unit đã bind;
- `citations[].bbox`: locator normalized của từng số;
- `citations[].method_label`: “đọc từ văn bản”, “đọc từ ô bảng”, sau này là “đọc từ nhãn” hoặc “ước lượng theo trục”.

Nếu planner trả `needs_clarification`, response vẫn là `200` và được lưu tuần tự trong chat, nhưng không có retrieval/calculation/citation. Nếu base evidence thiếu fact bắt buộc, chart port chỉ được gọi cho fact thiếu; adapter local hiện trả `CHART_READER_NOT_IMPLEMENTED` và calculator trả `missing_data`, không đoán số.

The stable presentation shape is:

```json
{
  "answer": "Một câu trả lời ngắn",
  "summary": "Tóm tắt kết luận",
  "sections": [{"heading": "Ý chính", "points": ["..."], "evidence_pages": [2]}],
  "formulas": [{"name": "Tăng trưởng", "expression": "(mới-cũ)/cũ", "substitution": "120/100", "result": "20", "unit": "%", "evidence_pages": [2], "calculation": {"status": "verified", "computed_result": "20", "unit": "%", "calculator": "decimal_growth_v1"}}],
  "tables": [{"title": "So sánh", "columns": ["Kỳ", "Giá trị"], "rows": [["Q1", "120"]], "evidence_pages": [2]}],
  "claims": [{"claim": "Bookings tăng 48% so với cùng kỳ.", "evidence_pages": [3], "evidence_quotes": ["Tổng bookings tăng 48% YoY"]}],
  "warnings": [],
  "cited_pages": [2]
}
```

`answer`/`summary` are display text; `expression`/`substitution`/`result` are presentation fields and must not replace the deterministic calculator. The UI renders each field separately and keeps page citations clickable.

For an OpenRouter test, set `REPORT_QA_AI_MODE=openrouter`, `OPENROUTER_API_KEY` and `OPENROUTER_MODEL` (default `openai/gpt-6-luna`). The adapter uses `/api/v1/chat/completions` with `response_format.type=json_schema` and validates the same structured answer contract before persistence.

## Durable job endpoints (PostgreSQL mode)

The extraction queue is owner-scoped and exposes only safe status fields. The API never returns PDF bytes, prompt context or provider responses from these endpoints.

| Method | Endpoint | Semantics |
|---|---|---|
| GET | `/api/v1/jobs?status=queued` | List the current owner’s queued jobs |
| GET | `/api/v1/jobs/{job_id}` | Read status, attempts, lease-safe progress and result reference |
| POST | `/api/v1/jobs/{job_id}/cancel` | Cancel a queued/running job with compare-and-set |

`POST /api/v1/sessions/{session_id}/documents` returns a `job` object when `PERSISTENCE_BACKEND=postgres`; the PDF remains `queued` until `scripts/start_worker.ps1` claims and publishes the extraction. JSON mode keeps the compatibility background task for offline tests.

## 15. Project, library and device-session contracts

`projects` là lớp nhóm của thư viện. Một `chat` (UI gọi là phiên làm việc)
thuộc tối đa một project; một document có thể xuất hiện trong nhiều project qua
`project_documents`. Vì vậy đổi tên project không làm đổi dữ liệu tài liệu và
xoá liên kết khỏi project không xoá file gốc.

| Method/path | Auth | Purpose | Persistence/guard |
|---|---|---|---|
| `GET /api/v1/projects` | owner | Liệt kê project của người dùng, kèm `session_count`, `document_count` | Không trả project của owner khác |
| `POST /api/v1/projects` | owner | Tạo project từ `name` | Tên đã trim; unique theo owner trên bản ghi chưa xoá |
| `PATCH /api/v1/projects/{project_id}` | owner | Đổi tên project | Không cho đổi project của owner khác |
| `DELETE /api/v1/projects/{project_id}` | owner | Xoá project rỗng | `409 PROJECT_NOT_EMPTY` nếu còn session hoặc document |
| `GET /api/v1/projects/{project_id}/library` | owner | Trả project, folder, session và document để render LibraryScreen | Cùng một snapshot DB; không đọc local JSON |
| `PATCH /api/v1/sessions/{session_id}/project` | owner | Chuyển session sang project | Upsert các document của session vào `project_documents` trong cùng transaction |
| `PATCH /api/v1/projects/{project_id}/documents/{document_id}` | owner | Đổi folder hoặc tên hiển thị của document trong project | Có `expected_version` để chống ghi đè cập nhật cạnh tranh |
| `GET /api/v1/auth/sessions` | owner | Liệt kê phiên đăng nhập đang hoạt động | Chỉ trả metadata thiết bị, không trả token/raw IP |
| `DELETE /api/v1/auth/sessions/{session_id}` | owner | Thu hồi một phiên đăng nhập | CSRF check; thu hồi current session thì xoá cookie |
| `POST /api/v1/auth/sessions/revoke-others` | owner | Thu hồi tất cả phiên khác phiên hiện tại | Idempotent; trả `revoked_count` |

Payload tối thiểu:

```json
{"name":"Nghiên cứu Q1"}
```

```json
{
  "project_id":"uuid",
  "folder_id":"uuid|null",
  "display_name":"Bao cao Q1.pdf",
  "expected_version":3
}
```

`GET /projects/{id}/library` trả các danh sách đã owner-filter:
`project`, `folders`, `sessions`, `documents`. Mỗi document có
`document_id`, `folder_id`, `display_name`, `version`, `file_name`,
`byte_size`, `page_count`, `extraction_status`, `session_id` và
`session_title`. UI không được tự suy diễn quan hệ từ tên file; mọi thay đổi
phải gọi endpoint tương ứng và reload snapshot sau khi thành công.

Device list chỉ dùng `user_agent`, `created_at`, `last_seen_at`, `expires_at`,
`current`, `revoked`; `token_hash`, IP hash và cookie không bao giờ xuất hiện
trong response. Khi chưa đăng nhập, UI phải hiển thị trạng thái yêu cầu đăng
nhập thay vì danh sách giả.

## 16. Presigned PDF upload (migration 0015)

Các endpoint này có hiệu lực chỉ khi `DIRECT_UPLOAD_ENABLED=true`, persistence
là PostgreSQL, storage là R2 và worker heartbeat quảng bá
`validate_uploaded_object`. Khi capability chưa sẵn sàng, trình duyệt dùng
endpoint multipart hiện có; không được fallback sang multipart sau khi intent
đã tạo hoặc PUT/copy có thể đã thành công.

| Method | Endpoint | HTTP | Ý nghĩa |
|---|---|---:|---|
| GET | `/api/v1/uploads/capability` | 200 | Trả `enabled`, `status`, `max_bytes`; `Cache-Control: no-store, private`. Không yêu cầu signed-in owner vì chỉ công bố capability môi trường. |
| POST | `/api/v1/projects/{project_id}/uploads` | 201 | Tạo intent trong project; body có `file_name`, `byte_size`, `content_type`, `client_sha256?`, `target_chat_id?`, `folder_id?`. Header `Idempotency-Key` bắt buộc. |
| POST | `/api/v1/sessions/{session_id}/uploads` | 201 | Tạo intent vào phiên hiện có; project được resolve từ session; body có `file_name`, `byte_size`, `content_type`, `client_sha256?`, `folder_id?`; header idempotency bắt buộc. |
| POST | `/api/v1/uploads/{upload_id}/renew` | 200 | Cấp attempt/key PUT mới nếu intent còn `created` và chưa hết TTL; URL cũ không được xem là đã thu hồi. |
| POST | `/api/v1/uploads/{upload_id}/complete` | 202 | Body `{"attempt_no":1}`. API tự HEAD staging, freeze ETag/size, conditional-copy sang final và enqueue validator; không chờ extraction. |
| GET | `/api/v1/uploads/{upload_id}` | 200 | Trạng thái owner-scoped; không trả URL hoặc object key. Khi hoàn tất, có thể trả document projection và `session_id`. |
| GET | `/api/v1/uploads` | 200 | Danh sách intent active của owner để phục hồi trạng thái upload. Hiện tại web chưa tự phục hồi danh sách này sau refresh. |
| DELETE | `/api/v1/uploads/{upload_id}` | 204 | Hủy intent trước publication; lệnh lặp idempotent. Intent completed trả conflict để xóa document qua API document. |

Payload create mẫu:

```json
{
  "file_name": "Bao-cao-Q1.pdf",
  "byte_size": 4821931,
  "content_type": "application/pdf",
  "target_chat_id": "00000000-0000-4000-8000-000000000001",
  "folder_id": null
}
```

Create response trả `upload_id`, UUID document dành trước, `status`,
`attempt_no`, expiry và signed URL PUT có hạn trong object `upload`. Signed URL
chỉ có ở response create/renew; không ghi log, localStorage, query cache hoặc
GET status. Trình duyệt gửi file bytes trực tiếp tới URL đó với header
`Content-Type: application/pdf` và không gửi cookie API. Sau PUT, client gọi
complete rồi poll GET status. `completed` chỉ xảy ra sau khi worker xác minh
final object và transactionally công bố document/version + extraction job.

Lỗi được trả theo FastAPI envelope hiện hành `detail:{code,message}`. Các mã
ổn định gồm `DIRECT_UPLOAD_UNAVAILABLE`, `UPLOAD_WORKER_UNAVAILABLE`,
`IDEMPOTENCY_CONFLICT`, `UPLOAD_QUOTA_EXCEEDED`, `UPLOAD_TARGET_CHANGED`,
`UPLOAD_SIZE_MISMATCH`, `UPLOAD_SOURCE_CHANGED`, `INVALID_PDF`,
`PDF_ENCRYPTED`, `PDF_TOO_MANY_PAGES` và
`OBJECT_STORAGE_UNAVAILABLE`. Owner không sở hữu upload nhận 404 để không tiết
lộ sự tồn tại của resource. Signed URL hết hạn có thể yêu cầu renew nếu intent
còn trạng thái `created`; complete replay không được tạo document/job trùng.

## 17. Đọc nguồn đa định dạng

Các response đọc PDF gốc, SourceRegion và cửa sổ Excel đặt `Cache-Control: private, no-store`, `Pragma: no-cache` và `Vary: Cookie, Authorization`. UI chỉ dùng bộ nhớ trình duyệt giới hạn theo cửa sổ; không lưu nội dung nguồn trong localStorage/sessionStorage. Đây là chính sách triển khai hiện tại; ETag/private revalidation ở đề xuất tổng quát chưa được bật.

Các route nguồn yêu cầu cùng quyền sở hữu session/document như route tài liệu. `source_region_id` chỉ định vị trong đúng `document_version_id`; client không tự gửi đường dẫn storage hay locator có quyền.

| Method | Endpoint | Hành vi |
|---|---|---|
| GET | `/api/v1/sessions/{session_id}/documents/{document_id}/source?offset=0&limit=40` | Trả manifest/outline và một cửa sổ SourceRegion. `limit` tối đa 64; phần SourceRegion của response tối đa xấp xỉ 768 KiB, nhưng không cắt một region/citation ở giữa. `next_offset` là offset thực tế của trang sau, không suy ra bằng `offset + limit`. Outline giới hạn 200 mục và có `outline_truncated`. |
| GET | `/api/v1/sessions/{session_id}/documents/{document_id}/source-regions/{source_region_id}` | Resolve citation trong artifact đúng phiên bản. Với Markdown/DOCX có `source_offset` để mở cửa sổ quanh đoạn; với XLSX, vùng chỉ xuất hiện sau khi đã đọc theo câu hỏi và có thể không có offset tuần tự. |
| GET | `/api/v1/sessions/{session_id}/documents/{document_id}/sheets/{sheet_name}/range?cell_range=A1:P32` | Đọc một vùng workbook theo yêu cầu; giới hạn 64 hàng × 16 cột. Giữ riêng giá trị gốc, công thức và kết quả đã lưu. Không chạy lại công thức Excel. |

Trong luồng hỏi đáp Excel, tối đa ba vùng do bộ chọn nguồn đề xuất được đọc; context gửi model bị giới hạn 256 ô và 48.000 ký tự JSON. Ô trống thuần được bỏ khỏi prompt. Nếu ô/vùng bị lược vì ngân sách hoặc nội dung một ô vượt giới hạn, trace đánh dấu coverage và câu trả lời phải nêu rằng chỉ dựa trên phần đã gửi; không được kết luận toàn sheet.

Client phải dùng `next_offset` từ response, bỏ qua response cũ khi đổi tài liệu, và định vị citation bằng `source_region_id` thay vì đoán page/chunk size. Markdown/DOCX được hiển thị thành nội dung reflow; locator lần lượt là dòng/block hoặc ô bảng, không giả lập trang PDF. XLSX dùng sheet và địa chỉ ô. PDF tiếp tục dùng PdfStage và bbox/page hiện có.

Answer mới trả quote để UI hiển thị ngay. PostgreSQL chỉ lưu locator của citation trong lịch sử và response idempotency; khi người dùng mở citation, UI gọi `GET .../source-regions/{source_region_id}` để lấy nội dung theo phiên bản. Vì vậy citation trong lịch sử hoặc response replay có thể không mang trường `quote` hoặc `text`; client phải dựa vào ID/locator để mở nguồn.

Lỗi chuẩn: `404 DOCUMENT_NOT_FOUND` hoặc `SOURCE_REGION_NOT_FOUND`, `409 EXTRACTION_NOT_READY`, `415 SOURCE_FORMAT_NOT_SUPPORTED`, `422 INVALID_CELL_RANGE`/`XLSX_RANGE_LIMIT`. Client giữ câu hỏi/nội dung đang xem, hiển thị cách thử lại khi phù hợp, và không diễn giải lỗi nguồn thành câu trả lời rỗng.


## 18. Bổ sung API đã kiểm chứng 08/12/2026

- Session document projection có `folder_id` (nullable) và `library_version` cho optimistic concurrency của vị trí thư viện. Client lưu vị trí bằng `PATCH /projects/{id}/documents/{document_id}`, gửi version đang xem; stale trả 409.
- Update parent folder từ chối self/descendant 422. DELETE folder archive cả subtree, trả `archived_folder_ids`, `documents_moved`; tài liệu trong subtree chuyển ra gốc dự án, không bị xóa theo folder.
- DELETE project mặc định trả 409 `PROJECT_DEFAULT_ARCHIVE`, dù project rỗng; rename trả `PROJECT_DEFAULT_RENAME`. Project thường còn report trả `PROJECT_NOT_EMPTY`.
- Unsafe request từ Origin lạ hoặc cross-site không có Origin trả 403 `CSRF_ORIGIN_REJECTED`. CLI không có Origin và không khai cross-site vẫn phải qua authentication/owner check.
- Cancel/retry job owner khác trả 404 `JOB_NOT_FOUND`. Retry job failed phải còn resource hoạt động; cùng transaction append processing revision và requeue cùng job ID theo data revision hiện tại. Retry job đang queued/running/completed/cancelled hoặc resource đã archive trả 409 `JOB_NOT_RETRYABLE`.
- Hủy câu trả lời giữ message status `failed` theo schema hiện hành, với `structured_answer.error_code=ANSWER_CANCELLED`, `presentation=cancelled_v1`; UI hiển thị đã dừng. Không suy ra hủy chỉ từ câu chữ.
- Archive document/chat hủy job liên quan đang queued/running, vô hiệu lease và ghi event `cancelled` reason `RESOURCE_ARCHIVED`; archive không hard-delete bytes R2.
- GET `/file` trên R2 stream original sau owner check, buffer 64 KiB; không cần cache worker tồn tại. Full GET 200, single byte range 206 và `Content-Range`, range không hợp lệ/đa range 416. Header private/no-store, Vary, inline UTF-8 filename và nosniff. Local offline adapter vẫn dùng FileResponse.

Bằng chứng và giới hạn live: [API acceptance](PLAN/25-direct-api-acceptance.md). Chưa coi pass ở QA là đã migrate Supabase.

Processing message có `processing_started_at` lấy từ revision đang xử lý; client dùng mốc này cho timer retry, giữ `created_at` để không đảo thứ tự câu hỏi. Job retry reset `started_at` để lần claim mới có thời điểm bắt đầu mới.


## 19. Thùng rác và phục hồi có owner

| Method | Endpoint | Contract |
|---|---|---|
| GET | `/api/v1/trash?kind=all&q=&limit=30&cursor=` | Cookie auth; owner-scoped. kind all/project/session/document/folder; q tối đa 120, tìm chuỗi literal; limit 1..100; opaque cursor cặp thời gian/ID. Trả `items`, `next_cursor` |
| POST | `/api/v1/trash/{operation_id}/restore` | Body `{}` hoặc `{ "name": "Tên khác" }`; name chỉ cho project/folder, trim 1..120. Phục hồi một transaction; không overwrite mục trùng tên |
| DELETE | `/api/v1/projects/{project_id}?include_documents=true` | Cờ opt-in xóa cùng active chats/folders/docs. Không cờ: giữ `PROJECT_NOT_EMPTY`; dự án mặc định luôn bị chặn |

TrashItem gồm `operation_id`, `resource_kind`, `resource_id`, `display_name`, `archived_at`, `counts` theo tên bảng, `context`, `blocked_by` nullable và `status=archived`. `blocked_by` có kind/id của mục cha cần phục hồi trước. Không trả storage key, quote hoặc file bytes.

RestoreResponse có cùng định danh/counts, `status=restored|already_restored`, `reading_jobs` và context. `display_name` là tên của operation lúc xóa; name mới được thể hiện ở resource sau restore. Reading chưa hoàn tất có thể được enqueue mới trong cùng transaction; không tự gửi lại câu hỏi đã cancel, không tiếp tục upload đã cancel.

| Mã | HTTP | Cách xử lý |
|---|---:|---|
| `ARCHIVE_NOT_FOUND` | 404 | Không tồn tại hoặc thuộc owner khác; không phân biệt hai trường hợp |
| `ARCHIVE_PARENT_REQUIRED` | 409 | Phục hồi project/session/folder cha trước, tải lại danh sách |
| `PROJECT_NAME_CONFLICT`, `FOLDER_NAME_CONFLICT` | 409 | Giữ operation; cho nhập tên khác khi restore |
| `ARCHIVE_STATE_CHANGED` | 409 | Manifest/trạng thái đã thay đổi; không phục hồi một phần |
| `PROJECT_SHARED_DOCUMENT` | 409 | Dự án chứa tài liệu đang dùng trong live chat ngoài dự án; từ chối cascade |
| `INVALID_TRASH_CURSOR`, `INVALID_RESTORE_NAME` | 422 | Sửa request; cursor không được dùng để tự gửi SQL/order tùy ý |
| `TRASH_UNAVAILABLE` | 503 | Persistence/schema không hỗ trợ; không giả thành danh sách rỗng |

GET/POST đặt private/no-store, Pragma no-cache, Vary Cookie/Authorization. Unsafe Origin lạ bị chặn 403 trước mutation. Endpoint có response/request models trong OpenAPI, có contract test và lượt gọi HTTP thật tại [Plan 26](PLAN/26-trash-restore-and-ui-acceptance.md).

DELETE document/session vẫn giữ response compatibility. DELETE lặp có thể trả 404 khi resource đã bị ẩn; không tạo thêm operation hoặc job. Backend store nhận lại tombstone trả operation đang active; replay restore operation cũ là `already_restored` kể cả khi resource vừa được xóa ở operation mới.


## 20. Readiness và schema không tương thích

GET `/health` trả database.schema_revision/schema_revisions/required_revision. Kết nối thành công nhưng revision khác release 0023 trả status `schema_mismatch`, error_code `DATABASE_SCHEMA_MISMATCH`; readiness degraded. Worker CLI từ chối chạy. Mutation đi qua owner write fence hoặc tạo upload intent gặp schema sai trả HTTP 503 với detail.code `DATABASE_SCHEMA_MISMATCH`, lời nhắn bảo trì, không có SQL/DSN. Đây không phải xác nhận mọi đường ghi độc lập được chặn; cutover vẫn phải chặn ingress và dừng worker.

Evidence correction giữ nguyên semantic của revision cha, kiểm quyền tại repository, không nhận tài liệu/chat đã archive. Hai edit cùng expected revision chỉ một commit; request stale giữ lỗi conflict hiện có. Chi tiết bằng chứng và giới hạn: [Plan 27](PLAN/27-verified-cutover-and-source-backfill.md).

### Thực thi job đọc tài liệu và nguồn bất biến — 08/12/2026

Các URL/request/response hiện hành giữ nguyên. Khi worker công bố kết quả, server kiểm lại owner, document version, trạng thái archive, input revision, token và lease; không dựa vào việc HTTP enqueue trước đó đã được chấp nhận. Metadata nguồn/ready và ACK queue commit chung; kết quả quá hạn hoặc bị hủy không được xuất hiện như một câu trả lời/tài liệu đã hoàn tất. API đọc metadata không đổi tên hoặc di chuyển artifact cache đã công bố.

R2 lưu original và artifact theo run bất biến; PostgreSQL giữ key/hash, locator, numeric facts và revision graph. Source quote được đọc qua nguồn được kiểm quyền; lịch sử câu hỏi/câu trả lời do người dùng tạo vẫn được lưu. `DELETE` sản phẩm là archive có thể phục hồi, không khẳng định đã xóa bytes R2. Xem protocol trong [processing-flows](processing-flows.md) và [storage runtime](storage-and-data-runtime.md).

### Đọc citation sau compact — 09/12/2026

`source_offset` là ordinal bắt đầu từ 0 trong mảng nguồn của artifact đang hoạt động, không phải số trang. Chỉ trả ordinal khi hash artifact được kiểm chứng trùng `extraction_sha256` của reading đang ready; chart sidecar, nguồn lịch sử hoặc nguồn legacy không nằm trong mảng vẫn trả `null`. Client không dùng offset của artifact khác để cuộn/đánh dấu tài liệu hiện tại. Không đổi schema hoặc URL endpoint.

`GET .../source-regions/{id}` resolve binding từ owner/chat/version/run completed trước khi đọc representation; chart sidecar và nguồn preservation-only không cần trở thành active full reading. Hash/size và schema/locator được xác minh từ R2. Lỗi nguồn không xác minh được trả HTTP 503 `SOURCE_CONTENT_UNAVAILABLE`; response không có key storage và dùng `private, no-store`.

Artifact PDF legacy có run UUID của parser khác canonical run DB. Locator numeric/paragraph được đối chiếu bằng UUID từ run DB + source key, page/bbox/type và representation hash; không sửa binding hoặc artifact. Mở citation đã lưu không có nghĩa toàn bộ tài liệu thiếu parse đã được đọc lại. Xem proof/lượt lỗi rồi sửa tại [Plan 27 mục 9](PLAN/27-verified-cutover-and-source-backfill.md#9-smoke-live-và-đọc-nguồn-sau-restart--hoàn-tất-lượt-0809122026).


## Lịch sử hội thoại phân trang (09/12/2026)

`GET /api/v1/sessions/{session_id}/messages` giữ POST tạo câu hỏi ở cùng path.

| Tham số | Ràng buộc |
|---|---|
| document_id | UUID bắt buộc; document phải thuộc owner và còn link trong chat |
| limit | Số lượt hỏi/đáp; mặc định 30, 1..100; không tách cặp |
| before_sequence | Số nguyên 1..9223372036854775807, exclusive, lấy lịch sử cũ |
| after_sequence | Số nguyên 0..9223372036854775807, exclusive, lấy lượt mới tăng dần; loại trừ before |
| watch_ids | Query lặp lại UUID assistant, tối đa 20; cùng owner/chat/document; có thể ở ngoài cửa sổ |

Response gồm messages (sequence tăng dần), has_more, next_before_sequence, latest_sequence, direction (recent/older/newer), conversation_revision. latest_sequence là sequence lượt đã chọn, không bị watch kéo lên; client phải duyệt tiếp khi has_more=true để tránh bỏ sót burst. next_before_sequence chỉ phục vụ recent/older. Revision token phát hiện nội dung/status/revision/needs_update của cùng message thay đổi dù số lượng message không tăng.

Messages giữ structured_answer và revision hiện hành, thêm sequence_no/updated_at/job_id/processing_stage nếu có. Header private/no-store và Vary theo cookie/authorization; không bỏ kiểm quyền bằng cache. UUID/cursor/watch sai trả 422; chat/document không truy cập được hoặc bị archive trả 404; DB outage trả 503. Projection không gọi provider hoặc object storage. OpenAPI response được sinh từ ConversationPageResponse; serializer full session cũ vẫn giữ hợp đồng tương thích.


### Metadata trình bày XLSX — 11/12/2026

`GET /api/v1/sessions/{session_id}/documents/{document_id}/source/range?sheet=...&range=...` trả thêm object tùy chọn `presentation`: map `cell_styles` địa chỉ ô → style ID; map `styles` gồm font/fill/borders/alignment; `rows` chiều cao pt/trạng thái ẩn; `columns` chiều rộng/trạng thái ẩn; `defaults`. Map kích thước chỉ gồm phần giao cửa sổ tối đa 64 hàng × 16 cột như trước. Client cũ có thể bỏ qua trường này.

Các bản ghi trong `cells` giữ schema source-region v1, ID và giá trị/locator hiện có. Presentation không được dùng làm giá trị tính toán. Cửa sổ được padding ô trống tới đúng bounds được yêu cầu; số 0 khác ô trống. Không thay nguyên bản XLSX, không cập nhật dữ liệu nguồn trong database chỉ để render styles. Tham chiếu [Plan 29](PLAN/29-flat-projects-and-native-readers.md).


XLSX presentation: `columns[column_index].hidden` và `rows[row_index].hidden` dùng chỉ số 1-based dưới dạng key JSON string. Width theo đơn vị ký tự Excel, height theo point; UI đổi sang pixel để hiển thị. Bỏ ẩn hoặc wrap/density chỉ thay view, không update source. Citation ô ẩn được phép tạm hiển thị kèm thông báo, không đổi metadata workbook. `presentation` là optional để client đọc được response cũ; source-region-v1 vẫn không chứa CSS/style.


PDF text citation hiện có thêm `boxes: number[][]` (các fragment chuẩn hóa theo trang đã xoay); `bbox` vẫn là union để tương thích client cũ. Client mới ưu tiên `boxes` khi có. Không có vị trí kiểm chứng được thì `boxes=[]`, `bbox=null`; không tạo khung ước đoán từ đầu/cuối quote. Không thay schema hay sửa quote của answer revision đã lưu trước đó. Xem [báo cáo 31](PLAN/31-reader-and-prompt-regression-review.md).
