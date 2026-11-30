# Ưu tiên: presigned upload và cache phía trình duyệt

Trạng thái: **thiết kế đề xuất, chưa triển khai code**. Đối chiếu checkout `aaron/saturday-work` ngày 29/11/2026. Đường dẫn backend viết ngắn bên dưới tính từ `services/backend/src/report_qa/`.

## 1. Phạm vi và quyết định

Hai ưu tiên là upload PDF trực tiếp lên R2 qua URL ký có hạn và cache tài nguyên/metadata/các trang dữ liệu đã xem. Giữ giới hạn 100 MiB, một PUT/file. Multipart/resumable, resume theo byte và persistence cache nội dung offline chưa triển khai. Luồng xử lý tài liệu theo câu hỏi vẫn pending theo quyết định hiện tại; sau validation vẫn dùng extraction job đang có.

Presigned URL cấp quyền tạm thời cho một thao tác trên một object. Trình duyệt gửi bytes tới R2; FastAPI xử lý quyền, metadata, trạng thái và job. PDF gốc bất biến; PostgreSQL là nguồn chuẩn metadata, R2 là nguồn chuẩn bytes. Cache chỉ giúp đọc nhanh, không xác nhận thao tác ghi đã thành công.

Không tạo document hoạt động khi mới cấp URL. Tệp được upload vào staging (vùng tạm), sao chép sang final key do server kiểm soát, worker xác minh rồi mới công bố document và enqueue extraction. URL cũ chỉ ghi staging, không sửa được bản final đã xác minh.

## 2. Hiện trạng và khả năng tích hợp

| Code hiện có | Hành vi đã đọc | Thay đổi cần làm |
|---|---|---|
| `api/main.py:persist_pdf` | Đọc UploadFile theo chunk, hash, pypdf, R2, thêm record vào session | Giữ cho legacy/local; tách validation dùng chung, không dựng UploadFile giả cho presigned |
| `_upload_into`, `_store_upload`, `_save_with_job` | Guest slot bao quanh upload; lưu graph + enqueue extraction | Use case presigned riêng, reuse record mapping và enqueue cùng connection |
| `upload_project_document` | Chọn chat mới nhất của project hoặc dành chat mới | Capture target chat khi tạo intent, không chọn lại đích ở complete |
| `api/auth.py:guest_upload_slot` | Transaction tồn tại trong lúc upload, kiểm quota guest | Reservation ngắn ở DB; không giữ connection trong lúc browser PUT |
| `infrastructure/object_storage.py` | Có upload/download/delete/list/health; chưa presign/head/copy | Bổ sung adapter typed; local mode báo capability legacy |
| `api/object_storage_runtime.py` | PDF key hiện `documents/{id}.pdf`; local cache tải khi thiếu | Đọc key từ document_versions.storage_key; không dựng lại từ ID |
| `infrastructure/postgres/runtime_store.py` | `_document_version_id` nhận version_id hoặc uuid5; `_sync_document` tạo graph | Truyền version_id dành trước, viết command publication thay replay session |
| `infrastructure/postgres/job_queue.py` | enqueue nhận connection của caller; dedup theo key | Reuse transaction enqueue; mở rộng jobs.kind CHECK, payload và dispatch |
| `worker/runner.py` | Dispatch extraction/answer, có worker kinds | Thêm validation handler/lane, scheduler reconcile và heartbeat capability |
| `application/guest_cleanup.py` | Purge theo document_versions/storage_key | Dọn cả intent/staging chưa có document; chặn publish sau guest expiry |
| `migrations/versions/` | Checkout có chain tới 0014 | Tạo migration kế tiếp sau khi kiểm alembic heads, không sửa migration đã apply |
| Web `features/reader/useReports.js` | FormData upload, fallback project/session; pending list 120s; poll sessions 2s | Dùng coordinator chung; pending theo upload_id; không fallback vì 503 |
| Web `features/workspace/LibraryScreenV2.jsx` | Một FormData upload riêng và nhiều refresh | Gọi cùng coordinator, truyền project/folder/chat đích |
| Web `shared/api/client.js` | API prefix, cookie, timeout 180s, JSON parse và request metric | Giữ cho control API; transport R2 riêng, không gửi cookie/header API |
| Web `features/reader/useConversation.js` | Poll toàn session; failed question ở localStorage | Query cache theo account; bỏ raw question persistence mặc định |
| Web `features/reader/usePolling.js` | Một hook không overlap request | Scheduler chung cho cùng query key để Reader/Library không poll trùng |
| Web `app/providers.jsx`, package.json | Chưa có query-cache library | Đề xuất TanStack Query v5 trong provider chung, pin bản tương thích vào lockfile |

Tài liệu canonical được cập nhật cùng implementation: `data-model.md` mô tả 29 bảng sau migration 0015, `api-contract.md` ghi endpoints/status/error, `processing-flows.md` mô tả direct upload và cache, `cloudflare-r2-setup.md` ghi CORS/feature gate. Các phần chỉ được ghi là live sau khi có bằng chứng từ DB/R2 thật; test/reference docs không thay thế được.

## 3. Quan hệ project, session và document

- Giữ project → chat/session → document_version hiện có. Folder là vị trí thư viện qua project_documents, chat là nơi hội thoại và correction.
- Intent ghi project_id, target_chat_id, folder_id tùy chọn. Upload trong session lấy project từ session; upload trong Library capture chat đích ở lúc tạo intent.
- Nếu project chưa có chat, dành trước chat ID và create_target_chat=true; chỉ tạo chat trong publication transaction. Không FK tới row chưa tồn tại.
- Complete/validation kiểm lại owner, project, chat, folder chưa bị xóa và quan hệ chưa thay đổi. Move/xóa target trả UPLOAD_TARGET_CHANGED, không đưa file sang đích khác âm thầm. Rename folder không đổi đích.
- Hash trùng không mặc định gộp document. Hai intent khác nhau tạo hai tài liệu; chỉ retry cùng intent được dedup. Không tra global hash để lộ tài liệu user khác.
- PDF mới tạo version mới; đổi tên chỉ sửa metadata hiển thị. Không update bytes/hash/storage_key của version đã công bố.

## 4. Luồng upload chính

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as FastAPI
    participant D as PostgreSQL
    participant R as R2 private
    participant W as Worker
    B->>A: Create intent (target, size, Idempotency-Key)
    A->>D: T1 owner/quota reservation + intent
    A-->>B: upload_id, PUT URL, headers, expiry
    B->>R: PUT File lên staging, progress
    R-->>B: 2xx + ETag
    B->>A: Complete(upload_id, attempt_no)
    A->>D: T2 freeze intent/attempt + finalization token
    A->>R: HEAD source, conditional copy sang final key
    A->>R: HEAD final object
    A->>D: T3 intent validating + validation job
    A-->>B: 202 đang kiểm tra tệp
    W->>R: Đọc final, hash và parse giới hạn tài nguyên
    alt PDF hợp lệ và fence còn đúng
      W->>D: T4 document graph + extraction job + completed
      B->>A: GET intent
      A-->>B: document, version_id, session_id, extraction status
    else Tệp lỗi hoặc quyền/target thay đổi
      W->>D: rejected/cancelled, không công bố document
      W->>R: cleanup idempotent
    end
```

Complete không chờ Docling/DePlot. Validator chỉ kiểm tệp hợp lệ/giới hạn/hash/page count, không trích xuất toàn nội dung nghiệp vụ. Sau validation vẫn queue extraction theo hệ thống hiện tại.

## 5. API contract đề xuất

| Endpoint | Request | Response và quy tắc |
|---|---|---|
| POST `/api/v1/projects/{id}/uploads` | file_name, byte_size, content_type, target_chat_id?, folder_id?, client_sha256? | 201 created; Idempotency-Key bắt buộc |
| POST `/api/v1/sessions/{id}/uploads` | Như trên; project suy từ session | Alias cùng use case, không duplicate logic |
| POST `/api/v1/uploads/{id}/url` | expected_attempt_no | 200 URL mới khi created, tăng attempt; key retry giữ cùng attempt |
| POST `/api/v1/uploads/{id}/complete` | attempt_no, etag? | 202 validating; replay completed trả 200 cùng resource |
| GET `/api/v1/uploads/{id}` | Không body | Trạng thái, stage, retryable/error, document/job IDs nếu có; không URL/key/lease token |
| GET `/api/v1/uploads?active=true` | cursor?, limit<=50 | Khôi phục intent active sau refresh, owner scope |
| DELETE `/api/v1/uploads/{id}` | Không body | 204 idempotent trước publication; completed trả 409 để dùng document delete |

Create request ví dụ:

```json
{"file_name":"Bao-cao-Q1.pdf","byte_size":4821931,"content_type":"application/pdf","target_chat_id":"uuid","folder_id":null}
```

Create response (URL chỉ giữ memory, API trả no-store):

```json
{"upload_id":"uuid","document_id":"reserved-uuid","status":"created","phase":"uploading","attempt_no":1,"upload":{"method":"PUT","url":"<signed-url>","headers":{"Content-Type":"application/pdf"},"expires_at":"ISO-8601"},"intent_expires_at":"ISO-8601","limits":{"max_bytes":104857600}}
```

Complete response:

```json
{"upload_id":"uuid","status":"validating","validation_job":{"id":"uuid","kind":"validate_uploaded_object","status":"queued"},"trace_id":"uuid"}
```

GET intent sau thành công trả status completed, session_id/project_id và document theo DocumentUploadResponse hiện có: id/version_id/file_name/byte_size/sha256/page_count/storage status/file_url/extraction_status. Mã storage thật là document_versions.status=`uploaded` khi extraction queued; `stored` chỉ là DTO tương thích hiện tại. Không thêm giá trị stored vào DB CHECK bằng suy đoán.

Owner lấy từ cookie, không nhận owner_id/bucket/object path từ client. Lỗi theo envelope hiện tại `detail:{code,message,trace_id}`: 401 auth, 404 tài nguyên không thuộc owner, 409 conflict/key reuse, 410 intent expired, 413 kích thước, 422 PDF/name, 429 quota, 503 dependency. Map code mới trong api/user_messages.py; reuse INVALID_PDF, PDF_ENCRYPTED, EMPTY_PDF, PDF_TOO_LARGE, PDF_TOO_MANY_PAGES, OBJECT_STORAGE_UNAVAILABLE. Request_hash khác nhưng cùng Idempotency-Key trả IDEMPOTENCY_CONFLICT. Retry-After ở 429/503 nếu xác định được.

Capability response bổ sung direct_upload/upload_validation/legacy_upload. Web chọn flow trước khi upload; không fallback từ 503/timeout sang legacy vì có thể tạo trùng file. Legacy POST documents tiếp tục phục vụ local/test trong rollout, không bị xóa ngay.

## 6. Schema dự kiến và trạng thái bền vững

Tên đề xuất `upload_intents`; schema migration chi tiết phải đối chiếu FK/constraint hiện tại lúc triển khai.

| Nhóm | Trường và ràng buộc |
|---|---|
| Identity | id UUID PK, owner_id FK users, project_id, target_chat_id, create_target_chat, folder_id nullable; reserved document_id/version_id UNIQUE |
| Khai báo | file_name<=255; expected_size bigint CHECK 1..104857600; declared_content_type; client_sha256 nullable đúng 64 hex |
| Attempt | attempt_no>=1, staging_key UNIQUE, final_key UNIQUE nullable, source_etag, signed_expires_at, intent_expires_at |
| Concurrency | row_version bigint; finalization_token UUID; finalization_lease_until; cancelled_at |
| Validation | verified_size/hash/page_count, validator_version, validation_job_id, extraction_job_id |
| Lifecycle | status CHECK, error_code, retryable, cleanup_status/cleanup_after, created/updated/completed timestamps |
| Dedup/quota | UNIQUE(owner_id,project_id,idempotency_key), canonical request_hash, reserved_bytes/quota_day/reservation_status |
| Index | owner/status/created_at/id; status/expiry; cleanup_status/cleanup_after partial; project/chat lookup |

Composite FK hoặc transaction validation phải đảm bảo project/folder/chat cùng owner. Document/version dành trước chưa có row không FK trực tiếp tới resource chưa tồn tại. Không cascade mất intent/job đang chạy trước cancel/cleanup; giữ tombstone để ngăn publish muộn.

DB states: created → finalizing → validating → completed. Terminal khác: cancelled, expired, rejected, failed. uploading/uploaded là phase UI, không phải DB xác nhận document đã lưu.

| Chuyển trạng thái | Actor / điều kiện |
|---|---|
| created → finalizing | Complete CAS status/attempt; freeze fingerprint và token; một finalizer thắng |
| finalizing → validating | Final HEAD đúng, queue validation cùng transaction |
| finalizing → created | Retry transient sau lease recovery; không đổi frozen source âm thầm |
| validating → completed | Lease/fence còn đúng, PDF pass, target/owner còn quyền; publication atomic |
| created/finalizing/validating → cancelled | Owner cancel, target bị xóa hoặc guest expiry; job muộn không publish |
| created → expired | Intent TTL hết khi chưa nhận complete |
| validating → rejected | PDF terminal lỗi, cleanup pending |
| finalizing/validating → failed | Hết retry budget, error code và hướng xử lý rõ |

Intent TTL đề xuất 30 phút; URL TTL 5 phút; tối đa 3 active intents/user; validation deadline đề xuất 5 phút, cần tune bằng corpus. Intent đã vào validating không expire theo URL PUT. Renew trước finalize dùng staging key mới; lưu attempt cũ trong bảng attempt phụ hoặc manifest giới hạn để cleanup đủ mọi key. Không chỉ ghi đè staging_key rồi quên object cũ.

Quota reserve bằng transaction ngắn lock row owner/day: used+reserved+requested<=limit. Renew không reserve lại. Thành công consume; reject/cancel/expire release đúng một lần. Giới hạn tổng guest nếu giữ phải lock counter tổng, không chỉ count. Chưa giữ DB transaction qua PUT/copy/parser. Không giả định signed PUT tự chặn chính xác dung lượng từ Content-Length trình duyệt; kiểm size sau PUT, rate limit và cleanup xử lý abuse còn lại.

## 7. Transaction, retry và bất biến object

| Bước | Transaction / IO | Recovery |
|---|---|---|
| T1 | Owner/target/quota + create intent commit trước cấp URL | Cùng key trả lại intent; response mất không reserve hai lần |
| T2 | CAS freeze attempt/token; HEAD source ngoài transaction rồi CAS gắn fingerprint nếu token vẫn đúng | Concurrent complete chỉ một bên điều phối; source thay đổi không được bỏ qua |
| Copy IO | CopySourceIfMatch=ETag HEAD sang final key ngẫu nhiên theo intent/attempt/token | 412 trả source changed; final tồn tại kiểm HEAD, không ghi đè final đã chọn |
| T3 | Kiểm token/attempt/owner, ghi final key + enqueue validation bằng cùng connection | Crash sau copy được reconciler nhận biết final key và phục hồi; không tạo nhiều job |
| Validate IO | Worker claim, download final, stream SHA-256 và parse trong subprocess giới hạn CPU/RAM/time | Transient retry bounded; parser lỗi terminal reject |
| T4 | Lock owner lifecycle → target → intent → job, kiểm lease/cancel; tạo graph + extraction job + intent completed + validation job succeeded | Một commit; trước commit không có document hoạt động, sau commit replay đọc kết quả |
| Cleanup | Mark requested, IO xóa idempotent, ghi xác nhận | Không xóa final đang được version tham chiếu; retry sau lỗi R2 |

T4 ghi đủ documents, document_versions, chat_documents, project_documents, extraction_runs theo contract loader và extraction job. Reuse field mapper, viết command repository nhận connection; không gọi save_session snapshot cũ. Sau commit evict/reload catalog chat. Snapshot cũ không được upsert ghi lại hash/storage_key/status cũ: cần guard update của `_sync_document` trước khi enable flow mới.

Dedup validation `upload-validate:{owner}:{intent}:{attempt}`; extraction `extract:{version_id}:base:v1`. Chốt một quy tắc cho cả legacy/new/retry, không enqueue hai key cho cùng logical extraction. Queue payload chỉ IDs và trace; không ký URL/PDF bytes/credential.

Cancel XHR chỉ ngừng truyền, phải DELETE intent để hủy publish. URL đã ký có thể dùng lại tới hết hạn; không thể revoke ngay chỉ bằng đổi trạng thái DB. Cleanup xóa staging lần nữa sau signed_expires_at + grace 15 phút, kể cả late PUT. Reconciler mỗi 5 phút, không xóa theo prefix tuổi đơn thuần: đối chiếu DB intent/reference, giữ quarantine khi DB không truy cập được. Final orphan sau copy/DB crash phải có key gắn intent để tìm lại; dọn sau 24h nếu chắc không referenced. Không lifecycle-expire final prefix đang dùng.

ETag là fingerprint concurrency, không thay SHA-256. Validator hash bytes final; client hash chỉ là claim. Nếu SDK không hỗ trợ destination condition, unique final key/token + DB CAS chọn một key và dọn copy thừa. Không coi source/destination conditions của CopyObject là transaction DB/R2.

## 8. File/port dự kiến và worker rollout

| File đề xuất | Trách nhiệm |
|---|---|
| `api/uploads.py` | Router/models/error/auth/CSRF, include_router trong main |
| `application/uploads.py` | Create/Renew/Complete/Cancel/PublishValidatedUpload, không import FastAPI |
| `infrastructure/postgres/upload_repository.py` | CAS/quota/graph publication với connection chung queue |
| `infrastructure/object_storage.py` | presign_put/head_object/copy_object; typed metadata/error, không in URL |
| `application/pdf_validation.py` | Chính sách reuse 100 MiB/MAX_PDF_PAGES/hash/parser giới hạn |
| `worker/upload_handlers.py` | Validation, cleanup/reconcile handler, nhận lease token |
| `migrations/versions/<next>_upload_intents.py` | Intent/attempt/quota và mở rộng CHECK jobs.kind |
| Web `shared/api/uploads.js` | request() cho control; XMLHttpRequest PUT riêng để có progress |
| Web `features/documents/useUpload.js` | Coordinator Reader/Library, target snapshot/abort/retry/pending |

PUT body là File, không FormData. XHR credentials=false; chỉ headers server cấp, không X-Trace-Id/Authorization/cookie của API. CORS R2 allow đúng origin dev/deploy, PUT và headers đã ký, expose ETag nếu đọc; Content-Type phải khớp URL. Bucket vẫn private. Error do URL expired có thể hiện thành lỗi CORS/network; UI đọc lại intent để đưa retry, không đoán mọi TypeError là hết hạn.

Cập nhật runner dispatch, jobs.kind CHECK, worker kinds ở launcher trước enable capability. Validation lane concurrency khởi đầu 1, answer lane riêng; timeout validator không giết consumer chung. Handler T4 cần publisher transaction P0 trong secondary, không dùng queue.succeed commit riêng. Local adapter trả direct_upload=false, không tạo URL R2 giả.

## 9. Cache: lựa chọn và quyền sở hữu state

Đề xuất TanStack Query v5 cho server-state memory; chưa có trong package.json. Pin bản tương thích React hiện tại khi triển khai. QueryClient ở app/providers.jsx, ngoài vòng đời scene nhưng gắn account epoch. Giữ public API hook useReports để giảm thay đổi UI, chuyển implementation sang shared queries; Library không giữ server list riêng.

Dialog/draft/scroll/selection là UI state; không copy server list thành nhiều useState. Cache không chữa được SQL chậm, worker treo hoặc queue backlog: đo riêng.

| Cache | Chính sách |
|---|---|
| JS/CSS/font/icon có content hash | public, max-age=31536000, immutable; HTML no-cache/revalidate |
| Projects/library metadata | Memory query cache; stale 30s, GC 10 phút |
| Conversation/messages | Idle fresh 15s; active job poll 2s, không poll trùng |
| Evidence/revisions | Scope owner+chat+document version+data_revision; fresh 15s, GC 5 phút |
| Upload intent | Poll active 2s, terminal dừng, GC 5 phút |
| PDF | API private,no-store; PDF.js memory theo open task; chưa bật HTTP disk cache riêng tư |

No-cache cho phép lưu nhưng yêu cầu revalidate; no-store yêu cầu không lưu HTTP cache. Query cache memory là cơ chế riêng. Không có API đáng tin cậy để JavaScript xóa riêng PDF trong disk HTTP cache khi logout; do đó phase đầu chọn no-store, không hứa purge disk cache. Không thêm service worker/IndexedDB persistence ở đợt này.

## 10. Cache keys, revisions và pagination

Keys dạng mảng: `[ownerId, accountEpoch, resource, scope, filters]`; cùng key dùng chung request đang chạy. Evidence bắt buộc có chat_id vì correction cùng document ở chat A khác chat B.

| Resource | Key suffix | Version có nghĩa |
|---|---|---|
| Projects | projects | collection_revision khi có API |
| Library | library, projectId, folder/search/sort | collection_revision, row.version từng entity |
| Document | document, document_version_id | Bytes version bất biến; rename chỉ metadata |
| Conversation | conversation, chatId, filter | conversation_revision, không dùng evidence data_revision |
| Evidence | evidence, chatId, documentVersionId, dataRevision | chat.data_revision tăng khi correction/switch nguồn |
| Upload | upload, uploadId | attempt_no và intent row_version |

Conversation_revision cần tăng cùng append/edit/cancel/publish message; collection_revision tăng cùng CRUD membership/order. Không tự sinh revision phía client. API hiện chưa có đầy đủ fields/cursor: đợt đầu adapter cache GET sessions/library hiện tại, request generation guard + invalidation; pagination backend là task riêng. Không slice list ở client rồi nói DB đã phân trang.

Messages API đề xuất GET `/sessions/{id}/messages?before=<cursor>&limit=50`, response `{items,next_cursor,has_more,conversation_revision}`. Order sequence server tăng theo chat + ID tie-break; items ascending để render, before tải lịch sử cũ. Merge theo message_id/sequence/revision, không theo thời gian response. Reconnect phải refresh entity active dù ở trang trước, không chỉ trang cuối. Câu hỏi/answer giữ liên kết reply/request ID; không để query refresh xóa optimistic pending chưa được server nhận.

Library cursor theo tuple sort+ID và filter hash/project; đây là seek pagination, không tự có snapshot consistency. Nếu collection_revision đổi giữa các trang, reset cursor và re-fetch pages đang xem, dedup IDs; không ghép snapshot cũ/mới rồi báo đủ list. Owner luôn kiểm ở API dù cursor hợp lệ.

## 11. Đọc cache, invalidation và auth

1. Mở scene render memory cache fresh ngay, giữ selection/filter/scroll; stale thì revalidate nền với nhãn nhỏ.
2. Query function truyền AbortSignal vào request(). Query cùng key dedup, không thêm một usePolling khác cho cùng resource.
3. Trước mutation cancel query liên quan, chụp rollback nếu optimistic; response cũ có generation/revision thấp không được overwrite state sau mutation.
4. Mutation success patch entity và invalidate affected list; mutation failure rollback, không báo đã lưu. Retry mutation chỉ khi endpoint idempotent và giữ nguyên key.
5. Logout/đổi account tăng epoch, hủy queries/XHR/polling, clear query cache, destroy PDF tasks, xóa storage riêng tư, broadcast logout rồi chuyển auth. Response epoch cũ không ghi vào cache/UI mới.

| Sự kiện | Invalidation / phản hồi |
|---|---|
| Validation completed | Bỏ pending intent, upsert document/refresh project library và session đích |
| Rename | Entity và list chứa entity, không xóa PDF bytes version |
| Move folder/project/chat | List scope cũ/mới, session summary và target selection liên quan |
| Delete | Xóa detail/evidence/render cache, đóng viewer, refresh membership; không hồi sinh bởi GET cũ |
| Evidence edit | Evidence revisions, impacted answers, data_revision; giữ lịch sử cũ có nhãn |
| Answer/job stage change | Patch exact message ID, invalidation conversation summary; không reset toàn chat |
| 401 | Auth transition và purge toàn scope user |
| 403/404 | Xóa entity cache, không giữ stale dữ liệu đã bị thu hồi quyền |
| Network/5xx GET | Giữ cache cũ có nhãn chưa cập nhật, retry bounded tối đa 2 lần |
| Tab khác mutation | BroadcastChannel gửi IDs/type/revision, không raw content; refetch nếu scene active |

staleTime không tự tạo lịch poll: active job poll; idle chỉ refetch khi mount/focus/reconnect nếu stale; tab ẩn dừng/giảm nhịp. Broadcast message không là nguồn sự thật, API kiểm quyền lại. Đổi evidence không được invalidate nhầm chat khác nhưng chung document.

Dữ liệu local hiện tại phải migrate/purge: sourcelens-failed-v1 có raw question; sourcelens-asking-v1 có pending question; selected report/library project/charts/dismissed có key toàn browser. Bỏ raw question persistence mặc định, giữ failed/draft trong memory; nếu opt-in recovery thì owner namespace+TTL+logout purge. Intent/idempotency ID được giữ sessionStorage theo owner, không giữ signed URL. Theme/sidebar có thể giữ chung vì không chứa nội dung tài khoản.

## 12. Scene preload và PDF memory

Preload route chunk Reader/Library khi hover/focus menu hoặc idle sau auth; prefetch metadata target sắp mở, không prefetch mọi PDF/AI. Browser static cache không thay server-data query cache.

PDF authenticated endpoint hiện tại phải giữ cookie/owner check và Range 206/Content-Range đúng. Khởi đầu giữ tối đa 6 canvas gần viewport, budget render mục tiêu 128 MiB; evict canvas/task, giảm resolution khi vượt budget. Không tải blob toàn PDF rồi gọi là Range. `cache_pdf` hiện có thể tải toàn object R2 xuống server lúc cold: browser Range không chứng minh server→R2 đã streaming/range, cần đo riêng trước proxy-range improvement.

## 13. Thứ tự triển khai và dependency

| Task | Đầu ra | Gate |
|---|---|---|
| U0 | Contract/capability/target/quota schemas | Kiểm schema và guest semantics |
| U1 | R2 presign/head/copy adapter | Live CORS/copy smoke trên prefix riêng |
| U2 | Intent/attempt/quota repository, create/renew/cancel | Concurrent PostgreSQL tests |
| U3 | Finalize/reconciler/cleanup | Crash T2/T3, source changed/late PUT |
| U4 | Validator lane + atomic graph publish | P0 transaction/worker readiness trong secondary |
| U5 | Shared web coordinator thay hai FormData callers | Capability sẵn, E2E Reader/Library |
| C0 | Baseline metrics + QueryClient/account epoch | Song song U0–U3 |
| C1 | Shared sessions/projects/library query adapter | Bỏ poll trùng, chưa cần cursor mới |
| C2 | CRUD/auth invalidation + upload pending | C1 + U5 |
| C3 | Backend cursor/revisions rồi frontend pagination | Query performance task secondary |
| C4 | Route prefetch/PDF memory/tune TTL | Đo sau C2/C3; defer persistence |

Deploy additive: migration → worker hỗ trợ kind mới (flag off) → API/capability (flag off) → live smoke → bật nhóm nhỏ → web → mở rộng. Rollback tắt cấp intent mới nhưng worker tiếp tục drain; giữ schema và object, không downgrade phá dữ liệu. Worker cũ không claim unsupported kind.

## 14. Ma trận kiểm thử và nghiệm thu

| ID | Dàn dựng | Kết quả phải chứng minh |
|---|---|---|
| U01 | PDF text/scan/chart/bảng hợp lệ | Direct PUT; một intent/version/extraction job; hash final đúng |
| U02 | CORS/header sai, URL hết hạn, mất mạng | Retry rõ, không log signed URL; status API giúp phục hồi |
| U03 | Ghi lại staging sau HEAD/finalize | Copy conditional fail hoặc final vẫn đúng frozen bytes |
| U04 | 10 complete đồng thời/mất response | Một validation/publication, quota không đếm trùng |
| U05 | Cancel/target delete/guest expiry khi validate | Không publish; late PUT được cleanup sau hạn URL |
| U06 | PDF rỗng/hỏng/mã hóa/quá trang/size sai/parser treo | Rejected/failed có mã rõ, không extraction, quota release |
| U07 | Kill trước/sau T3/T4, R2/DB outage | Retry phục hồi, không orphan vĩnh viễn/graph nửa chừng |
| U08 | Restart API/worker và xóa local cache | Đọc lại R2, metadata/hash giữ nguyên |
| C01 | Reader→Library→Reader cache fresh | Không GET lặp cùng key, giữ scroll/filter |
| C02 | GET cũ trả sau rename/delete | Không hồi sinh tên/tài liệu cũ |
| C03 | A đang request rồi logout/login B | Không frame dữ liệu A, response muộn bị loại |
| C04 | Hai tab move/delete/correction | Invalidation đúng phạm vi, không reset chat |
| C05 | Answer xong ở trang message trước | Replace đúng ID/revision, không trùng/đảo thứ tự |
| C06 | Offline, 403/404, mutation fail | Stale chỉ cho lỗi mạng, revoke xóa cache, mutation không báo thành công |

Mục tiêu demo để đo, chưa là số đã đạt: click/pending p95<=100ms, scene cache fresh<=150ms, không hai GET cùng key đồng thời; CRUD API p95 mục tiêu<=1s khi mạng Supabase ổn định. Báo connection wait/SQL/network tách biệt. PUT/validation đo riêng với file 1/10/100 MiB; không gộp Docling/DePlot vào thời gian upload, không cam kết PDF lớn xong trong vài giây khi chưa có benchmark. Ghi cấu hình máy, mạng, sample size, cold/warm, request count/bytes/cache hit trước/sau.

Đủ điều kiện hoàn tất khi có PostgreSQL race/crash tests, R2 live smoke, browser E2E, kiểm DB rows/object keys/hash trước/sau và restart persistence. Reference suite chỉ chứng minh invariant reference, không chứng minh hai flow mới đã chạy thật.

## 15. Nguồn kỹ thuật đã đối chiếu

- [R2 presigned URLs](https://developers.cloudflare.com/r2/api/s3/presigned-urls/): quyền theo operation/key/hạn, ký phía server.
- [R2 CORS](https://developers.cloudflare.com/r2/buckets/cors/): origin/header cho browser, lỗi expiry có thể không đọc được body.
- [R2 conditional operations](https://developers.cloudflare.com/r2/api/s3/conditional-operations/): điều kiện copy source/destination kiểm ở thời điểm riêng; destination condition có trạng thái beta khi đối chiếu.
- [TanStack Query cancellation](https://tanstack.com/query/latest/docs/framework/react/guides/query-cancellation): query function cần dùng AbortSignal để hủy transport.
- [MDN Cache-Control](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Cache-Control): private/no-cache/no-store có ý nghĩa khác nhau.


## 16. Trạng thái triển khai và kiểm chứng (30/11/2026)

Đợt này đã triển khai code cho presigned upload và cache truy vấn chính. Trạng thái dưới đây phân biệt code đã viết với luồng đã được xác minh trên dịch vụ thật; không coi migration offline hoặc mock test là bằng chứng Supabase/R2 đã chạy.

| Task | Trạng thái code | Bằng chứng và giới hạn |
|---|---|---|
| C0 QueryClient/account scope | Đã triển khai | TanStack Query v5 trong `app/providers.jsx`; keys có account scope; retry GET mặc định tắt; logout/401 dọn query cache. |
| C1 project/session/library cache | Đã triển khai tranche đầu | `useReports` cache session 2 giây; Library cache project/library 30 giây; Reader và Library dùng chung QueryClient. |
| C2 CRUD/auth invalidation | Đã triển khai tranche đầu | Mutation ở Reader/Library invalidate cache; response cũ bị chặn theo account/sequence; upload, rename, delete và refresh có kiểm tra trong suite web. Chưa có đồng bộ cross-tab. |
| C3 cursor/message revisions | Chưa triển khai | API vẫn trả graph session hiện tại; chưa có cursor hoặc `conversation_revision`/`collection_revision`. |
| C4 preload/PDF LRU | Chưa triển khai | Chưa có route prefetch hoặc giới hạn LRU/budget bộ nhớ PDF. |
| U0 schema và capability | Đã viết migration/API | `0015_upload_intents` tạo intent, attempts và worker capabilities. Migration chain xuất SQL offline tới revision mới thành công; chưa apply lên Supabase/PostgreSQL thật. |
| U1 R2 presign/HEAD/copy | Đã triển khai adapter | Unit test xác nhận URL PUT, thời hạn bị giới hạn, ETag và copy có điều kiện. Chưa smoke-test R2 thật; CORS phải cấu hình ở bucket. |
| U2 intent/attempt repository | Đã triển khai code | Có idempotency, owner/target checks, reservation giới hạn và state transitions. Chưa chạy PostgreSQL concurrency/transaction integration tests. |
| U3 finalize/reconcile/API | Đã triển khai code | API create/renew/complete/get/list/cancel; copy staging sang final có điều kiện; cleanup worker ghi nhận attempt. Chưa có crash/retry test với DB và R2 thật. |
| U4 validator/atomic publish | Đã triển khai code | Worker kiểm tra chữ ký, kích thước, hash, mật khẩu, số trang và enqueue extraction cùng transaction publish. Chưa xác minh bằng worker chạy với schema thật; giới hạn RAM phụ thuộc cấu hình container/OS. |
| U5 web coordinator | Đã nối một phần | Coordinator dùng XHR PUT không gửi cookie tới R2, hiển thị progress qua callback và poll trạng thái API; có test mock đường đi và fallback legacy khi capability tắt. Chưa phục hồi danh sách intent đang chạy sau refresh, chưa chạy browser E2E/R2. |

Cache hiện ở memory, không phải offline/persistent cache. Conversation/messages/evidence chưa được đưa đầy đủ vào QueryClient; không cache PDF response riêng. Server pagination, cross-tab invalidation, PDF range/memory benchmark vẫn pending. `DIRECT_UPLOAD_ENABLED` mặc định `false`; khi capability tắt web tiếp tục dùng upload FormData cũ. Không bật flag đến khi apply migration, cấu hình R2 CORS và worker validator đang heartbeat.

### Kết quả chạy lại

| Lệnh | Kết quả | Diễn giải |
|---|---|---|
| `cd apps/web; npm.cmd test -- --run` | 28 file, 209 test pass | Có test QueryClient/account isolation và coordinator upload mock; không chứng minh R2 thật. |
| `cd apps/web; npm.cmd run build` | Pass | Vite production build hoàn tất. |
| `$env:PYTHONUTF8='1'; .\.venv\Scripts\python.exe -m pytest services/backend/tests/unit -q` | 606 pass, 3 fail, 2 skip | Fail ở chart label, bảng PDF không viền và giới hạn bộ nhớ calculator; đây là ba test ngoài thay đổi upload/cache và cần sửa ở backlog tương ứng. |
| `$env:PYTHONIOENCODING='utf-8'; .\.venv\Scripts\python.exe -m alembic -c services/backend/alembic.ini upgrade head --sql` | Pass, xuất SQL tới `0015_upload_intents` | Chỉ xác minh thứ tự/sinh SQL offline; không mở kết nối hay ghi Supabase. |

### Cổng còn lại trước khi bật upload trực tiếp

1. Apply migration `0015_upload_intents` lên DB mục tiêu bằng quy trình migration có backup; sau đó xác minh bảng, constraint và revision Alembic.
2. Cấu hình bucket R2 private với CORS origin chính xác, phương thức `PUT`, header `Content-Type`, expose `ETag`; chạy HEAD/PUT/copy/delete trên prefix test riêng.
3. Khởi động API và worker dùng cùng cấu hình; xác minh worker heartbeat có `validate_uploaded_object`, endpoint capability trả `enabled=true`.
4. Chạy browser E2E Reader và Library với PDF hợp lệ, sai, mã hóa, kích thước biên, cancel, URL hết hạn, mất mạng, retry, duplicate complete và user khác đọc chéo.
5. Kiểm tra PostgreSQL graph/job và R2 keys/hash trước/sau; restart API/worker để xác nhận intent và file vẫn phục hồi được. Chỉ sau đó đặt `DIRECT_UPLOAD_ENABLED=true`.
6. Hoàn thiện cache conversation/evidence, revisions/cursors, cross-tab invalidation và PDF memory/range đo latency.


### C?p nh?t sau khi ?p migration Supabase

Ng?y 30/11/2026: ?? ch?y Alembic upgrade v? x?c nh?n revision `0015_upload_intents`; ba b?ng upload ?? t?n t?i. Runtime capability ?ang b?o `waiting_for_validation_worker`: c?u h?nh direct upload/PostgreSQL/R2 ?? ??t gate c?u h?nh, nh?ng worker validator ch?a heartbeat. C?n ki?m tra CORS/PUT/copy th?t tr?n R2 tr??c khi cho ng??i d?ng s? d?ng lu?ng n?y.


### Smoke test runtime sau khi kh?i ??ng worker (30/11/2026)

- Worker heartbeat validator ???c x?c nh?n; `/api/v1/uploads/capability` tr? `enabled=true`, `available`.
- R2 object th? nghi?m d??i prefix `smoke/prio/` ?? PUT/HEAD/copy/x?a th?nh c?ng. Object th? nghi?m ?? ???c d?n.
- CORS preflight cho `Origin: http://127.0.0.1:4173`, `PUT`, header `Content-Type` tr? HTTP 403 v? kh?ng c? `Access-Control-Allow-Origin`. Browser direct PUT hi?n ch?a d?ng ???c; c?n c?u h?nh bucket CORS theo m?c 3.1 c?a `cloudflare-r2-setup.md`, sau ?? ch?y l?i preflight b?ng browser.
