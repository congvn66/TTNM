# Luong xu ly va ranh gioi giao dich

## Cập nhật lưu trữ hiện hành (05/12/2026)

Các mục upload/extraction cũ bên dưới mô tả lịch sử phát triển; quy tắc hiện hành là:

- File gốc và artifact đọc đầy đủ nằm trong R2. PostgreSQL giữ metadata, version/hash, locator vùng nguồn, evidence có cấu trúc và lịch sử câu trả lời.
- Migrations `0019–0020` bỏ `source_regions.extracted_text`, `extracted_evidences.raw_text`, text nguồn trong revision `initialize`, payload cell XLSX trong metadata và quote/text payload lồng trong answer result, assessment và response idempotency. Migration `0021` bỏ các cột raw/parsed dẫn xuất khỏi chart cache, giữ một chart record chuẩn cho audit/retry. Citation văn bản được resolve từ artifact/file R2 theo locator; revision có text chỉ lưu nội dung do người dùng sửa. Nội dung câu trả lời hội thoại được giữ nguyên.
- Worker ghi artifact tại key cuối trong R2 trước khi PostgreSQL publish trạng thái `ready`. Không có bản upload thứ hai sau khi DB commit. Nếu DB commit lỗi, object có thể mồ côi và phải được đối soát/cleanup riêng.
- Khi dùng R2, `runtime/uploads` và `runtime/extracted` là cache cục bộ có thể tạo lại; không phải persistence hoặc cache dùng chung giữa worker/API instance.
- File migration trong repository không chứng minh DB Supabase đã chạy migration. Kiểm tra Alembic revision trên đúng môi trường trước khi deploy.

## 1. Nap tai lieu

1. API xac thuc owner, validate ten/MIME/magic byte/kich thuoc/page limit so bo.
2. Tao `document` neu moi, `document_version`, storage key va job `extract_document` trong mot giao dich.
3. Upload/commit file theo co che da chon; neu storage loi, danh dau phien ban loi va cho retry/cleanup.
4. Worker claim job bang lease, tao `extraction_run=running`.
5. Adapter tao source regions va extracted evidence; validator kiem page, bbox, value/status/semantic.
6. Ghi ket qua theo batch; chi chuyen run sang `completed` khi toan bo batch hop le. Run `failed` khong duoc chon lam chat source.

Ket qua `completed` bat bien. Re-extract tao run moi, khong ghi de run cu.

## 2. Dat cau hoi va tra loi

### Giao dich A - tiep nhan

1. Kiem ownership va `Idempotency-Key`.
2. Ghi user message voi `sequence_no` moi.
3. Ghi assistant placeholder `processing`, lien ket `reply_to_message_id`.
4. Chup `chat.data_revision`, tao job `answer_question`.

### Worker - xu ly

1. Tai history can thiet va chat sources dang active tai cung data revision.
2. Parse `question_context`: measure, subject, requested periods, operation, comparison scope, `time_required`.
3. Neu mo ho: tao answer revision `needs_clarification`; khong tu chon cach hieu.
4. Retrieve text/table evidence; chi goi chart adapter cho chart lien quan.
5. Normalize va validate value, unit, period, extraction method, status.
6. Tao chat evidence/revision dau neu can.
7. Calculator code chay operation; LLM (neu dung) chi dien dat tu structured result.

### Giao dich B - cong bo

1. Lock chat/message can thiet va kiem lease + quyen + `data_revision` van bang snapshot.
2. Ghi `answer_revision`, `answer_inputs`, `answer_scopes`.
3. Chuyen `current_answer_revision_id`, message `completed`, `needs_update=false`.
4. Ghi job event/final status va idempotent response.

Neu data revision da doi, bo ket qua, tao/requeue job cho revision moi neu van can.

## 3. Sua hoac xac nhan can cu

Request gui `chat_evidence_id`, `expected_revision_id`, noi dung moi va ly do neu edit/error/restore.

Trong mot giao dich:

1. Kiem owner va current revision trung `expected_revision_id`; neu khong tra `409 revision_conflict`.
2. Validate value/status/semantic. Tao `evidence_revision` day du, bat bien.
3. Chuyen `current_revision_id`, tang `chat.data_revision`.
4. Tim answer hien hanh bi anh huong boi:
   - direct dependency qua `answer_inputs`; hoac
   - scope match qua `answer_scopes` (bat buoc voi ranking/group comparison).
5. Dat message `needs_update=true` va tao duy nhat mot recalculate job cho `(message, data_revision)`.
6. Commit truoc khi goi model/calculator.

Neu tinh lai loi, revision vua sua van ton tai; UI hien cau tra loi can update va nut retry.

### Week 1 local runtime implementation

The running local session API implements the persistence half of this flow:
it creates an immutable `initialize` snapshot for each extracted number,
appends an `edit` snapshot with both old/new values and reason, checks
`expected_revision_id`, and marks answer messages whose saved `answer_inputs`
refer to the superseded revision as `needs_update`. Automatic recalculation is
the next worker-backed step; the Week 1 local endpoint deliberately does not
rewrite a historical answer after an edit.

## 4. Tinh lai

- Lay lai toan bo scope, khong chi thay mot operand trong ket qua cu.
- Dung current evidence revisions tai snapshot.
- Tao answer revision moi; ban cu va input cu van bat bien.
- Cong bo chi khi revision fence con hop le.
- Pin gan answer revision cu van mo duoc va hien co ban moi.

## 5. Chuyen document version trong chat

- Them chat source moi sau khi extraction run moi completed.
- Danh source cu inactive cho cau hoi tiep theo; khong xoa.
- Khong tu dong mang edit cu sang evidence moi. UI cung cap doi chieu va thao tac xac nhan chuyen doi.
- Answer cu tiep tuc tro dung document version/extraction run cu.

## 6. Failure matrix

| Loi | Trang thai/hanh vi |
|---|---|
| PDF khong hop le/qua gioi han | 422, khong tao extraction job |
| Extractor timeout/crash | run/job failed, cho retry co gioi han |
| AI output sai schema | retry toi da N; sau do processing_error, luu diagnostic an toan |
| Missing data | answer `insufficient_data`; khong thay bang 0 |
| Ambiguous operation/period | `needs_clarification` |
| Conflicting table/chart | `source_conflict`, yeu cau chon nguon |
| Division by zero | structured undefined result, khong Infinity/NaN |
| Unit incompatible | khong tinh; neu ro hai unit |
| Concurrent edit | 409, client tai current revision |
| Stale worker result | discard, event `superseded` |
| Reconnect | UI tai `job_events` tu event number cuoi |

## 7. Precondition va postcondition theo use case

| Use case | Precondition | Commit point | Postcondition |
|---|---|---|---|
| Upload | owner active, PDF envelope hop le | version + extraction job | response 202 co IDs; retry khong tao duplicate |
| Complete extraction | worker co lease, run running | payload + run completed | payload bat bien, run co the activate |
| Submit question | owner co chat/source active | 2 messages + answer job + request key | sequence lien tuc, response replay duoc |
| Publish answer | job/lease/fence/quyen hop le | revision + input + scope + pointer | message completed, history cu giu nguyen |
| Edit evidence | expected current revision khop | revision + pointer + fence + jobs | edit ton tai ke ca recalc that bai |
| Recalculate | job fence bang current | answer revision moi + pointer | needs_update false; job succeeded |
| Switch source | new run completed/cung owner | old inactive + new active + fence | answer cu van tro source cu |
| Purge | retention cho phep, resource tombstoned | dependency/object cleanup state | idempotent, khong orphan reference |

## 8. Sequence - sua va tinh lai

```mermaid
sequenceDiagram
    participant UI
    participant API
    participant DB
    participant W as Worker
    UI->>API: POST evidence revision(expected_revision_id)
    API->>DB: lock chat_evidence + chat
    DB-->>API: current revision
    API->>DB: insert revision, move pointer, increment fence
    API->>DB: mark affected + enqueue dedup recalc jobs
    API-->>UI: revision + affected messages + jobs
    W->>DB: claim job + lease
    W->>DB: read full scope at input_data_revision
    W->>W: validate + deterministic calculate
    W->>DB: lock chat/message/job and recheck fence/lease
    alt fence valid
        W->>DB: insert answer graph + move pointer + succeed
        DB-->>UI: progress/final state
    else stale
        W->>DB: mark superseded, no publish
    end
```

## 9. Compensation va retry

- Storage upload thanh cong nhung DB fail: object o staging prefix, cleanup theo TTL.
- DB metadata thanh cong nhung object finalize fail: version `failed`, retry finalize hoac purge; khong schedule extract.
- Worker crash sau domain commit truoc ack: reclaim job thay final state/dedup va khong lap effect.
- Provider timeout: retry co backoff neu transient; invalid schema retry toi da policy, sau do `processing_error`.
- Publish conflict do fence: khong retry cung output; job superseded va schedule snapshot moi neu message van can.
- Recalc fail: evidence edit van current, message giu `needs_update=true`, UI co retry.

## 10. Ordering va lock

Thu tu lock: owner resource -> chat -> source/evidence -> message -> job. Message sequence cap tu `chats.next_sequence_no` duoi chat lock. Revision number cap duoi parent lock. Khong dung `MAX()+1` ngoai lock.

## 11. Event semantics

`job_events` la progress transport, khong phai source of truth. Event toi thieu: queued, started, progress, retrying, succeeded, failed, cancelled, superseded. Client sau reconnect dung `after=event_no`, sau event final van GET resource de xac nhan state.

## 12. Local session upload and retrieval slice

1. Server resolves the session with its fixed local owner; the client cannot supply `owner_id`.
2. Upload validates `.pdf` name and PDF magic bytes, then streams 1 MiB chunks to a temporary file while updating SHA-256 and byte count.
3. If the count exceeds 100 MiB or validation fails, delete the temporary file and do not publish metadata.
4. Atomically move the completed binary to `runtime/uploads/{document_id}.pdf` and append document metadata to `runtime/sessions.json`.
5. Extract text by page to `runtime/extracted/{document_id}.json`; store a visible `ready/failed` extraction status.
6. A document question retrieves up to three pages with deterministic token overlap, records a context manifest, and rejects a non-summary question below the minimum retrieval score (currently 2) as `NO_TEXT_EVIDENCE` instead of sending unrelated context to an AI provider. A successful question appends user/assistant messages and page citations, then persists the session catalog.

This slice intentionally has no fabricated bbox. Citation `bbox` remains null until a layout-aware extraction provider succeeds.

## 13. Terminal audit for the local slice

The API emits structured `FLOW` log lines for every HTTP request and for the session data path. The records include `trace_id`, resource IDs, status, byte size/hash, extraction state, selected page/score and persistence outcome. They do not include PDF text, user questions, prompts, provider payloads or tokens.

For an upload, the expected order is `HTTP_IN -> UPLOAD_ACCEPTED -> DOCUMENT_STORED -> EXTRACTION_STARTED -> EXTRACTION_FINISHED -> HTTP_OUT`. For a question, the target order is `HTTP_IN -> QUESTION_PLAN_CREATED -> BASE_EVIDENCE_RESOLVED -> CHART_READ_REQUESTED? -> OPERANDS_BOUND -> CALCULATION_SUCCEEDED|CALCULATION_REJECTED -> ANSWER_PERSISTED -> HTTP_OUT`. The `X-Trace-Id` response header and terminal `trace_id` correlate the request; the persisted message trace is the only product trace surface.

P0 runtime implements the same sequence with persisted lower-case trace stages: `question_received -> question_plan -> retrieval -> evidence_resolution -> chart_read? -> calculation -> answer_generation -> persistence`. A clarification takes the shorter branch `question_received -> question_plan -> clarification_requested -> persistence`. The chart stage is absent when all facts resolve from base text/table evidence.

Nếu message gần nhất là clarification về operation, câu trả lời ngắn như “tỷ lệ phần trăm” hoặc “mức tuyệt đối” được ghép với original question để tạo một question plan mới. Plan cũ vẫn nằm trong message cũ; hệ thống không mutate lịch sử.

## 14. Gemini structured-answer path

When `REPORT_QA_AI_MODE=gemini`, retrieval still happens first and only the top three extracted pages are sent to `gemini-2.5-flash`. The request uses `responseMimeType=application/json` and `responseSchema`. When `REPORT_QA_AI_MODE=openrouter`, the same context and schema are sent to the configured OpenRouter model through `/api/v1/chat/completions` using `response_format.type=json_schema`. The server parses the provider envelope, validates every string/array/table/formula, requires claim quotes to occur in the selected page text, and rejects any `cited_pages` or `evidence_pages` outside the selected context. Only after validation is `structured_answer` persisted alongside the plain-text fallback and page citations.

The trace order becomes `question_received -> retrieval -> ai_provider(running) -> ai_provider(validated) -> answer_generation -> persistence`. Retrieval includes a `context_manifest` with selected page scores, character counts and text hashes so an audit can prove what context was sent without dumping PDF text. A provider error produces a 502 with a stable code and no assistant message. Formula fields are never executed as model code: the server recognizes the supported growth shape and calculates it with Decimal (`calculator=decimal_growth_v1`); unsupported shapes remain `unverified` and are shown as presentation-only.

## 15. Sửa luồng upload/extraction ngày 23-11-2026

Upload lưu PDF và enqueue `extract_document`; Docling chạy trong worker riêng.
DePlot chỉ được gọi bởi pipeline trả lời khi cần một vùng biểu đồ, không chạy
trong bước upload. Mỗi extraction job phải hydrate lại phiên từ PostgreSQL,
kể cả phiên đã có trong cache worker, để thấy file mới trong cùng phiên.

Worker publish `processing` trước khi đọc. PostgreSQL extraction run dùng
`running`, được API ánh xạ thành `processing`. Thành công publish artifact và
evidence rồi chuyển `ready`; lỗi đọc/publish chuyển document thành `failed`
và ném lỗi cho queue để retry hữu hạn, không acknowledge job thành công.
Mất kết nối DB vẫn cần phục hồi lease; không được xem là đã publish lỗi.

Người dùng được soạn và gửi câu hỏi khi tài liệu đang đọc. Trong runtime có
durable queue, API lưu câu hỏi cùng assistant message ở trạng thái `processing`,
trả HTTP 202 và enqueue `answer_question`. Nếu nguồn chưa sẵn sàng, giao diện
hiển thị câu hỏi đã nhận và thông báo đang chờ tài liệu; chưa sinh câu trả lời
thiếu nguồn. Worker phải được vận hành cùng API; bật riêng Uvicorn chưa đủ.

Migration `0008_drop_legacy_evidence_checks` bỏ hai constraint baseline còn sót
để evidence `ambiguous`/`unreadable` hợp lệ có thể được publish. Các constraint
value-shape từ migration 0007 vẫn giữ hiệu lực. Migration 0008 dùng forward fix;
downgrade không khôi phục các constraint baseline không tương thích.

## 17. Cập nhật audit luồng và hiệu năng ngày 05-12-2026

PostgreSQL là nguồn sự thật khi `PERSISTENCE_BACKEND=postgres`. Nếu database
không tìm thấy chat/tài liệu trong phạm vi owner thì API trả 404 và loại bỏ
snapshot RAM cũ của chat đó. Lỗi kết nối PostgreSQL trả `DATABASE_UNAVAILABLE`
với HTTP 503; API không đọc bản snapshot cache để giả lập thành công.

Đọc PDF qua `/file`, các trang `/source` và cửa sổ `/sheets/{sheet}/range` chỉ
truy vấn metadata của đúng chat và tài liệu, gồm owner, storage key, content
type và version. Luồng nhảy tới citation native đã lưu cũng truy vấn source
region trực tiếp; chỉ fallback sang toàn bộ chat history khi locator chưa có
trong base artifact hoặc bảng source regions. Các màn hình cần cả lịch sử vẫn dùng
`load_session`; thao tác dựng session gom revision câu trả lời bằng một truy vấn,
gom evidence theo chat bằng một truy vấn và gom chart của các version bằng tối đa
hai truy vấn. Đây là giảm N+1 trong code; chưa có số p50/p95 mới từ Supabase để
khẳng định thời gian phản hồi thực tế đã đạt mục tiêu.

Worker mặc định được supervisor khởi chạy thành hai process độc lập: lane trả
lời và lane tài liệu. Nếu heartbeat phát hiện job bị hủy, process sở hữu job đó
mới thoát bằng mã 75; supervisor khởi động lại lane bị thoát. Hủy tác vụ dài
không còn gọi `os._exit` trong process đang chứa lane còn lại. Dừng supervisor
đặt stop event, chờ process thoát tối đa 15 giây rồi mới terminate. Job chỉ được
quảng bá/nhận khi dispatcher có handler; các kind chưa triển khai như
`purge_resource` và `recalculate_answer` không được quảng bá như thể đã chạy được.
Kiểm thử hiện xác minh topology và danh sách kind bằng process giả; cần smoke test
khởi động supervisor thật trên Windows/Linux trước khi nghiệm thu vận hành.

Đọc XLSX dùng row/column của iterator để tạo địa chỉ ô, nên ô trống trong
read-only workbook không cần thuộc tính `coordinate`. Fixture kiểm tra ô rỗng,
ô gộp, số 0, công thức thiếu cached value và ngày tháng. Giới hạn số trang PDF
được lấy từ một hằng số tại adapter định dạng; khi vượt ngưỡng API trả 413 với
thông báo có số trang tối đa, không biến lỗi định dạng thành 500.

Trên browser, cache câu hỏi gửi dở/thất bại dùng key có account scope; response
trễ sau khi đổi danh tính bị bỏ. Khi tải danh sách session rỗng, GET vẫn chỉ đọc;
session mặc định chỉ được tạo trong thao tác upload nếu chưa có project/session
đích.

## 16. Upload trực tiếp từ trình duyệt lên R2

Đây là flow opt-in; migration `0015_upload_intents` phải apply trước khi chạy
PostgreSQL runtime. PDF không đi qua FastAPI trong bước truyền bytes. FastAPI
vẫn là control plane: xác minh owner/target, đặt reservation, ký URL và điều
phối finalize. R2 private giữ bytes; PostgreSQL giữ intent, attempt, job và
metadata.

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as FastAPI
    participant D as PostgreSQL
    participant R as Private R2
    participant W as Worker
    B->>A: GET /uploads/capability
    A->>D: Check fresh worker_capabilities
    A-->>B: enabled only if Postgres + R2 + worker ready
    B->>A: POST project/session uploads + Idempotency-Key
    A->>D: T1 owner, target, quota, intent + attempt
    A-->>B: upload_id + short-lived signed PUT URL (no-store)
    B->>R: PUT PDF bytes to unique staging key (no API cookie)
    R-->>B: 2xx + ETag
    B->>A: POST /uploads/{id}/complete (attempt_no)
    A->>D: T2 CAS intent to finalizing; freeze token
    A->>R: HEAD staging; conditional copy to private final key; HEAD final
    A->>D: T3 validating + validate_uploaded_object job
    A-->>B: 202 validating
    W->>D: Claim job + lease
    W->>R: Download final object
    W->>W: Check PDF signature, size, SHA-256, encryption, pages
    alt valid and owner/target/lease fence still valid
      W->>D: T4 document graph + extraction job + intent completed + validation ack
    else invalid/cancelled/stale
      W->>D: Record terminal state; do not publish document
      W->>R: Delete unreferenced final object (retryable cleanup)
    end
    B->>A: GET /uploads/{id}
    A-->>B: status and document projection when publication completes
```

### 16.1 Data commit points

| Điểm | Ghi PostgreSQL | I/O bên ngoài | Điều kiện để tiến tiếp |
|---|---|---|---|
| T1 tạo intent | `upload_intents`, `upload_attempts`; chụp owner/project/chat/folder, TTL, idempotency | Ký URL sau transaction | Owner và đích cùng owner; quota còn; key mới. |
| PUT staging | Không ghi xác nhận từ browser vào DB như bằng chứng file đã tồn tại | Browser gửi bytes thẳng R2 | Chỉ 2xx của R2 mới là phản hồi transport; server vẫn phải HEAD/verify. |
| T2/T3 finalize | Fence token/attempt; sau copy enqueue validation job và đặt `validating` | HEAD, conditional copy, HEAD final | ETag source không đổi; size khớp; final object xác nhận được. |
| T4 publish | Document/version/chat link, extraction job, intent `completed`, validation job success | Worker đã tải và parse object final | Tất cả cùng transaction và cùng lease/fence; không có row document đang hoạt động trước T4. |
| Cleanup | Cập nhật trạng thái cleanup | Xóa staging/final chưa được tham chiếu | Lặp an toàn; giữ final nếu document version đã tham chiếu. |

Complete không chạy Docling hoặc DePlot và không chờ extraction. Sau T4,
`extract_document` chạy theo pipeline hiện có. Cancel trong lúc validator chạy
phải khiến T4 fail fence; object không được publish và janitor xóa sau grace
period. Client timeout sau PUT/complete phải đọc lại intent, không tạo intent
mới chỉ vì mất response. Hợp đồng field đầy đủ nằm trong
[`api-contract.md`](api-contract.md) và [`data-model.md`](data-model.md).

### 16.2 Retry, lỗi và giới hạn hiện tại

- Retry create dùng lại `Idempotency-Key`; cùng key/khác request trả 409.
- URL hết hạn trước finalize có thể renew thành attempt/key khác. Attempt cũ
  được giữ để janitor xóa late PUT sau khi URL hết hạn cộng grace period.
- Complete đồng thời được serialize bằng row lock và finalization token; replay
  trong `validating/completed` trả cùng intent/job.
- R2 2xx không đồng nghĩa file hợp lệ. Worker tự tính SHA-256 và đọc PDF trong
  subprocess timeout; limit RAM cần đặt ở môi trường worker.
- Trạng thái upload có API list/get bền vững, nhưng web chưa khôi phục danh sách
  intent active sau reload. Khi poll vượt timeout, UI hướng dẫn làm mới danh
  sách; tính năng resume tự động vẫn là việc cần hoàn thiện.
- Hiện mới có mock browser transport, unit adapter và xuất migration offline.
  Chưa apply migration, kiểm tra CORS/PUT/copy trên bucket thật hoặc chạy
  crash/retry trên PostgreSQL/R2.

## 17. Cache dữ liệu phía trình duyệt

QueryClient chia sẻ giữa Reader và Library, nhưng chỉ cache metadata/list GET
trong memory. Dùng cache key có `accountScope` để dữ liệu hai tài khoản không
trộn; query function nhận `AbortSignal`. Session list stale sau 2 giây, project
và library stale sau 30 giây; cache được giữ tối đa 10 phút sau khi không còn
người dùng. Đây là khoảng làm mới giao diện, không phải chính sách lưu bền.

Sau mutation thành công, UI invalidate nhóm query liên quan rồi tải snapshot
mới từ API. Logout/401 dọn QueryClient; response từ lần tải/account cũ bị loại
bỏ bằng account/sequence guard. Lỗi mạng khi force refresh không được trình bày
như mutation thành công. PDF dùng cache ArrayBuffer riêng trong RAM tab, tối đa
4 tệp/tổng 48 MiB và TTL 60 giây; bản sao được chuyển cho mỗi worker PDF.js.
Identity change/document deletion xóa cache, kể cả event từ tab khác; response
của identity cũ không được ghi lại. Source page và Excel range có key theo
version/representation. Chat snapshot tách account được hiển thị ngay khi mở
lại và refresh ở nền. Không có IndexedDB/service worker/offline cache; response
authenticated vẫn theo HTTP policy hiện có. Cache có thể mất khi reload và
không phải nguồn dữ liệu chuẩn. Chi tiết pool, cache và số đo live tại
[báo cáo reader](PLAN/23-reader-latency-and-multi-format-fixes.md).


## 18. Retry, archive và original stream (08/12/2026)

Retry answer khóa chat trước job, kiểm resource/owner, append answer revision `processing`, thay card pointer và requeue job trong cùng transaction. Job chụp `chats.data_revision` hiện tại; revision thất bại cũ không bị sửa. Duplicate retry trả conflict. Không retry lại resource đã archive.

Archive document khóa chat, ghi `deleted_at` và cancel job thuộc owner/document trong cùng transaction. Archive chat cancel job thuộc chat. Job cancellation xóa lease, ghi event và kết thúc card bằng revision cancellation. Worker kiểm quyền publish trước cả nhánh lưu failure để một lỗi provider trả về muộn không ghi đè card đã hủy. Đây chưa phải chứng minh atomic publish trong mọi crash; fence và data commit còn cần kiểm thử tại cổng Plan 22.

API original download trên R2 đi theo `owner check → server-owned key → GetObject(range) → stream 64 KiB → close body`. Đường này không tải bản sao vào cache worker. Cache xử lý của worker giữ contract hiện hành; không gắn quyền tải file với trạng thái Docling hoặc việc cache đã sẵn sàng.

PDF và native answer đều có deadline cho một câu trả lời. Với XLSX, chọn range và sinh câu trả lời chia cùng deadline/client; không nhân timeout riêng cho từng stage. Log `FLOW AI_STEP` phát tại thời điểm gọi/hoàn tất/lỗi, không chờ cả câu trả lời mới phát các stage này.


## 19. Atomic answer publication và phục hồi (08/12/2026)

Worker chạy provider/tools trên ScratchSession, không lưu cặp hỏi/đáp tạm. Đường publish answer dùng `postgres/answer_publication.py`, chỉ truy cập PostgreSQL:

```mermaid
sequenceDiagram
  participant W as Worker
  participant AI as Provider / tool
  participant PG as PostgreSQL
  W->>AI: Tính kết quả ngoài transaction
  AI-->>W: Câu trả lời có nguồn / lỗi có mã
  W->>PG: BEGIN; khóa owner, chat, job và document
  W->>PG: Kiểm lease_token, lease chưa hết hạn, owner/resource live, input_data_revision
  alt Hợp lệ
    W->>PG: Thay đúng placeholder + append answer revision
    W->>PG: Cùng connection: job succeeded hoặc failed + event
    W->>PG: COMMIT
  else Cancel / archive / dữ liệu mới / mất lease
    W->>PG: ROLLBACK, không đổi card đã dừng
  end
```

Giữ ID, document ID và `created_at` của assistant placeholder đã nhận câu hỏi; không lấy thời điểm cặp tạm do AI tạo để xếp chat. Lỗi provider cũng kết thúc card và job trong cùng transaction. Không giữ khóa khi gọi model/R2. Owner fence dùng `FOR NO KEY UPDATE`, tiếp đó chat/resource/job; cancel/retry, metadata upload publication, runtime save và lệnh quản lý library dùng cùng thứ tự. Chỉ serialize transaction metadata ngắn trong một account, không serialize thời gian inference.

Integration đã chèn lỗi ngay sau ghi answer và trước queue ACK: cả card, revision mới và ACK rollback; thử lại cùng lease còn hiệu lực commit được. Kiểm thêm cancel đang chờ owner lock, lease expired/replaced, stale data revision, foreign owner và archived document. Bằng chứng này áp dụng đường answer mới; không chứng nhận toàn bộ crash window của extraction/artifact hoặc guest purge.

Archive: khóa owner/tree → kiểm live root → thu manifest active members → đặt cùng deleted_at → cancel pending upload + queued/running jobs, xóa lease và append cancellation card → commit. Project cascade thực hiện bằng một API, không phải vòng lặp xóa từng file phía frontend. Restore kiểm exact membership/CAS/name/parent và phục hồi cùng transaction. Chỉ tạo lại reading chưa completed; không autoresume AI hay upload đã dừng.

Trình duyệt invalidates query theo owner và phát library-change sang các tab cùng account. Response tải danh sách cũ không đưa lại operation đã restore; đổi account không nhận hàng của owner cũ. Settings và Trash được tải bằng scene chunk riêng. Dữ liệu chuẩn vẫn là API/PostgreSQL, không phải optimistic list hoặc localStorage.

Tài liệu nghiệm thu và runbook: [Plan 26](PLAN/26-trash-restore-and-ui-acceptance.md).


## Cutover có dữ liệu và correction concurrency — 08/12/2026

Chuỗi bắt buộc: backup hoàn tất/hash → restore PostgreSQL tách biệt → backfill nguồn legacy trên clone → preflight toàn bộ → upgrade populated clone/crash rollback → smoke API/worker → chặn ghi live/backup mới → backfill/preflight live → forward migration → mở lại. File .partial hoặc chỉ empty upgrade qua không đủ để bỏ source columns. Runbook và tình trạng thực tế: [Plan 27](PLAN/27-verified-cutover-and-source-backfill.md).

Correction transaction khóa owner → chat → working copy, kiểm owner/resource active và expected_revision_id trước INSERT, giữ semantic cha, append revision rồi đổi current_revision_id và tăng data_revision. Archive và worker answer publication cùng owner fence; không có external I/O trong fence. Nếu một edit khác đã commit, transaction stale rollback toàn bộ và trả conflict.

## Extraction publish và ACK cùng transaction — cập nhật 08/12/2026

```mermaid
sequenceDiagram
    participant W as Worker
    participant R as Cloudflare R2
    participant P as PostgreSQL
    W->>P: Nhận job và token/lease; kiểm owner/version
    W->>W: Đọc đúng document version
    W->>R: Conditional PUT artifact theo run, If-None-Match: *
    W->>R: GET committed object; xác minh SHA-256 và size
    W->>P: BEGIN; khóa owner, chat, job, document/version
    W->>P: Kiểm lease theo clock_timestamp, input revision và archive
    alt Mọi fence còn hợp lệ
        W->>P: Ghi theo lô regions/bindings/facts + revision đầu
        W->>P: Đặt representation/document ready + ACK đúng lease
        W->>P: COMMIT
    else Crash, hủy, hết lease, khác revision hoặc mất quyền
        W->>P: ROLLBACK; không công bố kết quả SQL
        Note over W,R: Artifact chưa có tham chiếu được giữ để xử lý theo retention
    end
```

`mark_worker_extraction_started` chỉ chuyển trạng thái dưới lease hợp lệ, không gọi storage/provider trong transaction. `publish_worker_extraction` tải session mới dưới fence và chỉ đồng bộ tài liệu đích. Nhánh lỗi công bố trạng thái lỗi và fail/retry queue cùng connection; không ACK lại ở runner khi đã công bố/ACK nguyên tử.

Artifact trùng key bị từ chối ghi đè. Khi nhận HTTP 412, runtime đọc object hiện có và chỉ tiếp tục nếu hash/size đúng; khác bytes thì dừng. Điều kiện PUT được R2 xử lý nguyên tử theo [Cloudflare R2 conditional operations](https://developers.cloudflare.com/r2/api/s3/conditional-operations/).

Các test PostgreSQL thực tái hiện: crash trước ACK, hủy/đổi owner/archive, token sai, expiry trước và tại ACK, input revision đổi, retry lỗi, replay ready và lô 1.001 fact. Không thay chúng bằng mock kiểm thứ tự gọi hàm.


## Hiển thị lịch sử và điều hướng câu hỏi (09/12/2026)

1. Reader lấy cache theo account/session/document, cold load có skeleton. GET messages recent trả số lượt giới hạn bằng một projection SQL sau kiểm auth.
2. Poll visible/online lấy forward + watch; merge theo ID/sequence/revision. Còn backlog thì tiếp tục batch giới hạn, không nhảy cursor tới max toàn chat. Revision đổi thì đọc lại phần đã tải để nhận edit/needs_update cũ.
3. Xem tin nhắn trước dùng before cursor, giữ anchor thẻ theo ID/offset. Lỗi giữ thẻ và cho thử lại; không nhận old messages là new answer.
4. Dải mốc dùng câu hỏi của timeline đã tải. Hover chỉ đọc state UI, không gọi AI/DB. Bấm/kéo/keyboard cuộn đến đúng data-turn-id, vẫn giữ liên kết question/reply. Source citation tiếp tục kiểm owner/version ở API nguồn riêng.
5. Đổi report/account cô lập state ngay trước effects; response cũ không ghi vào scope mới. Mobile đổi Tài liệu/Hỏi đáp không unmount viewer hoặc composer. Kết quả AI không tự đổi nguồn đang xem.

Đây là luồng đọc UI, không tạo evidence revision/answer revision mới chỉ vì cuộn hay đổi tab. Dừng job tiếp tục đi qua API cancel và lease fence hiện hành, không chỉ tắt spinner trên browser.


## Mở citation native đúng ngữ cảnh (09/12/2026)

1. Word/Markdown dùng source-region đã tải nếu có; ngoài cửa sổ thì một request detail kiểm owner/chat/version và đọc nguồn R2 đã xác minh hash/schema/binding.
2. API chỉ gắn ordinal từ mảng artifact khi cùng hash với active reading ready. Không lấy vị trí của sidecar/historical run để đánh dấu active source. Nguồn khác vẫn trả nội dung đã xác minh cùng offset null.
3. Với ordinal hợp lệ, UI lấy cửa sổ 40 vùng quanh đích; nếu byte budget khiến đích chưa có thì lấy thêm đúng một vùng. Chỉ cuộn vào tài liệu khi ID đích có thật. Không có vị trí thì cuộn tới excerpt có nhãn và giải thích, không suy đoán từ quote ở client.
4. Đổi citation/document/version hoặc mất quyền hủy/bỏ response cũ. Lỗi lookup giữ tài liệu và có thử lại; mất quyền document ẩn nguồn và xóa cache theo protocol hiện hành.
5. Excel kiểm sheet/address/version được cung cấp trước khi đổi vùng; đọc range có giới hạn. Vùng gộp chỉ xử lý phần giao cửa sổ, giữ locator gốc trong chi tiết và trỏ rõ tới ô anchor. Retry chỉ đọc; không tạo evidence/answer revision hay job AI.

Lượt này không thêm bảng, migration hoặc thay original/artifact. Cửa sổ Excel vẫn dùng locator citation do backend trả về; chưa thêm một detail-lookup bắt buộc cho mọi thao tác chọn ô đang hiển thị. Nghiệm thu browser đa định dạng còn trong Plan 28.


## Bản xem Word/Excel từ định dạng gốc (11/12/2026)

1. Word lấy file đã kiểm quyền bằng `loadDocumentBytes`; cache bytes theo URL/version/hash và bị xóa khi identity/file bị thu hồi. Trình xem không đợi extraction và không lấy source_regions để dựng thẻ đoạn.
2. Renderer DOCX tải theo nhu cầu, dựng liên tục trong iframe không cho script; CSP chặn kết nối ngoài. Fit/zoom và vị trí đọc là state UI, không ghi original/R2/PostgreSQL. Lỗi có retry/tải original; cleanup chặn late publish và style dở của lần lỗi trước.
3. Citation Word vẫn đi qua source detail kiểm owner/version. Locator + nội dung phải xác minh được trên DOM gốc; lặp text hoặc không xác định được thì giải thích cùng excerpt, không đoán vùng.
4. Excel lấy manifest extraction hiện hành rồi gọi range có giới hạn. Server đọc kiểu ô và dimensions vào presentation riêng, giữ các trường raw_value/formula/cached_value/region ID. Client chỉ định dạng hiển thị; thiếu cached formula không thành 0.
5. Hàng/cột ẩn tuân theo workbook; xem tạm ô bị ẩn do citation có thông báo và không ghi ngược vào file. Chọn/bỏ chọn/wrap/density không phát sinh answer/evidence revision.

Không có migration DB trong thay đổi renderer này. Test actual DOCX dùng OOXML tổng hợp và thư viện thật; HTTP QA đối chiếu hash original và style response. Matrix browser tệp thật còn mở; không dùng test DOM hoặc QA local để chứng nhận Supabase/R2 live.


## Context có cấu trúc và prompt version — 11/12/2026

1. PDF/native dùng prompt package có id/version/hash; log chỉ metadata và timing. PDF tiếp tục action loop hiện có, chưa chuyển sang executor task graph mới.
2. Hội thoại lấy đúng document và bỏ lượt pending/lỗi. Native dùng cùng history cho chọn range/block và trả lời; nguồn số vẫn là file/ref hiện tại, không phải nội dung assistant cũ.
3. Word/Markdown nhỏ gửi toàn bộ nguồn trong budget; file lớn dùng AI chọn block ID trong catalogue được cấp. Table block kèm nguồn tiêu đề/chú thích gần đó; ID ngoài catalogue hoặc JSON sai được báo lỗi, không rẽ sang token-overlap fallback.
4. Table context chỉ chứa geometry/header/source refs và coverage, không copy cell text/value. Word/Markdown có thể biết full-table; XLSX là window, PDF là numeric-only. Chưa xác nhận header thì giữ trạng thái unknown.
5. JSON user context native (nguồn, history, geometry) tối đa 48.000 ký tự; phần bị cắt có cờ partial. PDF page-fitting tính cả geometry. Citation native chỉ khớp đoạn text đã thực gửi model, không nhận tail chưa gửi.
6. Giữ deadline/provider adapter và job publication fence hiện có. Giai đoạn này chưa bật task executor, native calculator hoặc answer visual v2; xem [Plan 30 mục 12](PLAN/30-multistage-reasoning-and-answer-artifacts.md#12-triển-khai-nền-promptcontext--11122026).
