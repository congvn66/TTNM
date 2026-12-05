# Plan 22 — Audit tính đúng đắn, hiệu năng và trải nghiệm SourceLens

Ngày: 05/12/2026. Trạng thái: kế hoạch đã triển khai một phần; xem mục 10 để biết bằng chứng và phần còn chờ nghiệm thu.
Baseline lúc audit: branch `aaron/sidebar-projects`, HEAD `b03e1cc`, cộng worktree hiện tại tại thời điểm viết (đa định dạng, sidebar, migrations 0017/0018 và việc bỏ producer chart-prefetch). Không coi worktree là nội dung đã commit. Migration 0019 được bổ sung sau baseline này.

## 1. Phạm vi và phương pháp

Đọc chéo React → API → PostgreSQL/R2 → worker → publish → UI. Đối chiếu log HTTP có sẵn trong `runtime/logs/backend.err.log`; lượt audit này không tạo account, không gọi provider thật, không sửa DB/R2, không chạy browser E2E. Số đo dưới đây thuộc log lần kiểm tra trước, không phải benchmark mới.

Phân biệt ba mức bằng chứng:

- **Xác nhận trong code/log:** có đoạn code và điều kiện gây lỗi cụ thể; ghi thêm nếu chưa chạy tái hiện.
- **Rủi ro thiết kế:** thiếu cơ chế bảo vệ; cần thử race/failure để xác định mức ảnh hưởng thực tế.
- **Chưa kiểm chứng:** cần browser, database, object storage hoặc provider thật. Không đánh dấu đã đạt bằng mock test.

Không mở rộng payment, khả năng tiếp cận chuyên biệt, multipart/resumable upload trong plan này. Vẫn phải dùng HTML semantic, bàn phím và focus cơ bản. Không tự áp lại các thay đổi Windows Job Object, DePlot process timeout hoặc R2 temporary-file mà người dùng từng yêu cầu revert; các quyết định đó cần giải pháp riêng có bằng chứng trước khi triển khai.

## 2. Những gì đã có, cần giữ

| Khả năng | Bằng chứng | Giới hạn |
|---|---|---|
| Browser PUT thẳng R2 bằng presigned URL | `shared/api/uploads.js`, `api/uploads.py`, `object_storage.presign_put` | Chỉ hoạt động khi capability/config/validation worker sẵn sàng; CORS phải test thật |
| Upload intent/attempt, idempotency, validate rồi publish | `postgres/upload_repository.py`, `worker/upload_handlers.py`, migration 0015 | Không đồng nghĩa luồng download đã tối ưu |
| Cache metadata/chat trong bộ nhớ theo account | `shared/api/queryCache.js`, `useReports`, `useProjects`, `useConversation` | Có cache khác ngoài QueryClient cần kiểm kê |
| Cache file backend, LRU artifact JSON | `api/object_storage_runtime.py` | Chưa có budget đĩa/byte LRU rõ ràng; file lạnh phải tải nguyên object |
| Revision graph và immutable sources | `postgres/runtime_store.py`, `revision_store.py` | Chưa chứng minh mọi đường publish/recalc đều giữ bất biến |
| Cookie HttpOnly, token hash, thu hồi session, kiểm tra owner | `api/auth.py`, `api/devices.py`, repositories | Cần audit đầy đủ mutation và thử cross-owner |
| Polling tuần tự | `reader/usePolling.js` | Một vòng đợi request xong rồi mới chờ tiếp; không kết luận polling hiện đang overlap trong cùng hook |
| ScratchSession khi worker gọi lại pipeline | `api/main.py`, `worker/runner.py` | Đã chặn save_session trung gian; không báo nhầm là worker luôn ghi cặp message tạm |
| Lane trả lời và lane xử lý nền | `worker/runner.py::main` | Hai thread vẫn cùng process, hủy bằng os._exit ảnh hưởng cả hai |
| UI citation/focus, sửa số PDF, project CRUD, ghim/sắp thứ tự | reader components và worktree | Cần acceptance theo capability, không xây lại UI đã có |

Không merge lại nguyên `feat/prio-upload-cache`: upload/auth/chat nhiều file đã giống nhau hoặc đã được tích hợp qua squash; số commit khác nhau không chứng minh thiếu feature. Giữ migrations đã phát hành, worker separation, UI dự án và các sửa lỗi main.

## 3. Số đo và cách diễn giải

| Route GET trong log | Mẫu | Trung vị | P95 |
|---|---:|---:|---:|
| `/sessions` | 40 | 2,18 s | 2,47 s |
| `/sessions/{id}` | 16 | 5,63 s | 6,54 s |
| `.../file` | 15 | 5,60 s | 6,30 s |
| `.../evidences` | 12 | 5,59 s | 6,67 s |
| `.../brief` | 12 | 5,51 s | 6,57 s |

Các route cùng gọi `get_session` và có độ trễ tương tự: đây là bằng chứng hỗ trợ giả thuyết chi phí hydrate session/DB chi phối; chưa tách được thời gian connect/query/R2/serialize. `HTTP_OUT` middleware không đủ đo đến byte cuối và đến lúc PDF được vẽ. Không cộng các request song song thành tổng latency người dùng.

Đo chuẩn cho mỗi lần mở: click → state phản hồi → metadata → URL/first byte → tải range → PDF trang đầu render; chat: click → cache paint → history mới; upload: chọn tệp → intent → PUT → complete → validation → xuất hiện trong danh sách. Báo riêng cold/warm, p50/p95, số mẫu, kích thước file, mạng và lỗi.

## 4. Danh mục phát hiện

| ID | Mức | Phát hiện và bằng chứng | Ảnh hưởng | Xử lý |
|---|---|---|---|---|
| A01 | P0, code/log | `native_document.read_xlsx_range` đọc `cell.coordinate` trên read-only EmptyCell; log có AttributeError cùng vị trí | Mở sheet có ô trống trả 500 | T01 |
| A02 | P0, code/race | `get_session` khi PostgreSQL trả None vẫn fallback `catalog` | Session đã archive/không còn truy cập có thể còn đọc được nếu cache cũ giữ bản ghi; chưa thử exploit cross-owner | T02 |
| A03 | P0, code | Heartbeat gọi `os._exit(75)` khi cancel; main chạy hai lane thread chung PID | Hủy đọc tài liệu có thể giết chat đang chạy và ngược lại | T03 |
| A04 | P0, thiết kế | `can_publish` kiểm tra qua connection riêng, rồi `complete_answer_job` gọi save_session, rồi queue.succeed | Có cửa sổ revision/cancel/lease thay đổi giữa check và commit | T04 |
| A05 | P1, code/log | `/file`, `/source`, `/evidences`, `/brief` dùng get_session; `_load_session` query evidence/chart từng doc và revision từng assistant | N+1 và đọc thừa; mở một doc kéo dữ liệu toàn phiên nhiều lần | T05 |
| A06 | P1, code | `revision_store.transaction`, `job_queue._connect` mở connection mới; auth/library cũng có ranh kết nối riêng | Nhiều TLS/auth round trip; chưa đo riêng connect | T05 |
| A07 | P1, code | `/file` cache_document rồi FileResponse no-store; chỉ có presign_put, chưa có presign_get | File lạnh phải về backend trước; đổi lại file không tận dụng fresh browser HTTP cache | T06 |
| A08 | P1, code/race | queryCache force cancel/remove; handler cancelled gọi fetch lại; nhiều consumer có thể làm mất cache đang hiển thị | Có nguy cơ hủy nhau, refetch thừa hoặc tải lại sau logout | T07 |
| A09 | P1, code | useConversation pending/failed lưu storage theo reportId; SourceViewer Map không có account scope, không được clearQueryCache xóa | Tồn lưu câu hỏi/nội dung khi đổi danh tính; chưa chứng minh tài khoản khác nhận dữ liệu qua UI | T07 |
| A10 | P1, code | useConversation tải full session để lọc document; pending polling 1,5 s, catalog processing polling 2 s | History chậm và tải DB lặp; polling tuần tự vẫn gửi payload lớn | T08 |
| A11 | P1, code | cancelAnswer khi không có jobId lấy 50 job gần nhất rồi tìm | Không tìm thấy job cũ ngoài cửa sổ; UI tưởng hết job trong khi vẫn chạy | T08 |
| A12 | P1, code | useReports load GET rỗng thì POST tạo session trong query function | Tải trang/đa tab có thể tạo session rỗng ngoài ý muốn | T08 |
| A13 | P1, code | Worker advertised kinds có purge_resource/recalculate_answer nhưng dispatcher không có nhánh tương ứng | Nếu các kind này được enqueue, job bị UNSUPPORTED_JOB_KIND; chưa xác nhận UI hiện enqueue chúng | T09 |
| A14 | P1, code | Native `_retrieve`: table_cell được cộng 0,25 cả khi không khớp từ khóa; top 16; text cắt 8k nhưng coverage cho MD/DOCX chưa mô tả đủ | Context không liên quan, thiếu header/đơn vị; trả lời thiếu phạm vi | T10 |
| A15 | P1, code | Native chặn phép tính bằng regex, nhánh còn lại chỉ kiểm quote tồn tại, không chứng minh claim/số được quote hỗ trợ | Cách diễn đạt khác có thể lọt, LLM tự tính trái yêu cầu; có citation chưa đủ đúng số | T10 |
| A16 | P1, code/design | Archive document là soft delete; guest purge có manifest retry, chưa chứng minh purge account thường; cache không có quota/TTL tổng | Người dùng tưởng xóa vật lý, cache/phần dư tăng theo thời gian | T11 |
| A17 | P1, thiết kế | Auth có cookie/hash/CSRF guard ở auth, nhưng chưa xác nhận limiter chung cho login/reset và origin guard ở mọi mutation | Rủi ro abuse và thiết kế bảo mật chưa đủ bằng chứng nghiệm thu | T12 |
| A18 | P2, code/docs | main chứa orchestration lớn, worker import API, docs còn baseline lịch sử và trạng thái migration cũ | Khó debug, dễ sửa lệch contract và hiểu sai trạng thái | T13 |

Lỗi R2 Windows dùng chung `.downloading` vẫn tồn tại trong adapter sau lần revert được yêu cầu; không ghi là đã sửa. Ghi nhận tại T11 như một lựa chọn thiết kế cần chốt, không lén đưa patch cũ trở lại.

## 5. Tasks triển khai chi tiết

### T00 — Chốt baseline và đo được trước khi sửa

- Checkpoint worktree có cả untracked multi-format; commit riêng theo phạm vi khi được giao commit, không reset/stash phá công việc.
- Ghi version SHA, schema head thực tế từ đúng database mục tiêu, worker PID/kinds và config đã che secrets. Docs đang ghi 0018 chưa apply; phải kiểm tra trước khi cập nhật, không suy từ file migration có sẵn.
- Instrument request_id/trace_id, owner dạng opaque, document/version, cache hit/miss, bytes, db_connect_ms, query_count/query_ms, r2_ms, serialize_ms, queue_wait_ms, provider_ms, render_ms. Không log file content, prompt đầy đủ, password, cookie hay signed URL.
- Server-Timing cho request phù hợp, log stage cho worker; frontend performance marks đo đến trang đầu render và chat paint. Tránh debug panel rác trên UI chính.
- Đầu ra: script benchmark và JSON/Markdown report trong thư mục kết quả ignored; 20 lần cho từng case, phân warm/cold; sau đó 5 người dùng × 2 file để xem contention. Chỉ tăng tải khi instance còn budget.
- Nghiệm thu: ghép được một click với các span, không đánh đồng middleware duration với thời gian tải/render toàn file. Không lưu credentials trong report.

### T01 — XLSX ô trống/merged cell và đóng workbook (A01)

- Tính địa chỉ từ row/column của iterator bằng tiện ích openpyxl; không phụ thuộc coordinate của EmptyCell. Mọi workbook đóng bằng try/finally kể cả exception ở giữa vòng lặp.
- Giữ empty khác zero; formula thiếu cached result khác 0; merged child liên kết anchor; bảo toàn date system/number_format và raw decimal.
- File: `application/native_document.py`; chuẩn hóa error 422 cho range sai/không hỗ trợ, không biến lỗi nội bộ bất kỳ thành 422.
- Regression: sparse sheet, ô A1 trống, merged block, sheet rỗng, formula thiếu cache, ngày 1900/1904, lỗi parser sau khi mở workbook; mở/đổi range nhiều lần không rò file handle.
- Nghiệm thu: case XLSX trong log không còn 500, đọc đúng cell ID/giá trị/anchor; citation click tới đúng ô.

### T02 — DB là nguồn quyền truy cập duy nhất (A02)

- PostgreSQL mode: DB trả None phải kết thúc bằng 404; evict snapshot cũ. DB lỗi trả 503 với mã retryable, không fallback sang JSON hoặc memory.
- Tạo owner-scoped repository `find_document_access(owner, chat, document, version)` trả metadata tối thiểu, xác minh chat/document active và quan hệ version. Client không chọn storage_key.
- Bảo vệ cả file/source/brief/evidences/history/download URL và các tool worker. Không đưa cache lên trước quyền truy cập.
- Regression: mở ở tab A → xóa ở tab B → A gọi lại; account switch; guest chuyển account; user khác dùng UUID; mất DB; file URL sau archive.
- Nghiệm thu: dữ liệu không hợp lệ không được trả từ catalog; không có 200 stale sau khi DB đã thu hồi quyền, trừ thời hạn signed URL đã công bố tại T06.

### T03 — Hủy job không làm chết công việc khác (A03)

- Chạy lane answer và extraction/validation trong process riêng có supervisor trên Windows/Linux, connection pool riêng. Không dùng thread làm ranh giới cô lập nếu còn os._exit.
- Tách token hủy của một job; nếu thư viện không hỗ trợ dừng, cô lập job không dừng được trong process có thể thu hồi theo policy đã duyệt. Không tự áp lại thay đổi DePlot timeout đã bị revert.
- Giới hạn concurrency theo CPU/RAM/provider; account có quota in-flight để một người không chiếm mọi slot. Mặc định ban đầu 1 extraction và 1 answer mỗi instance, đo rồi chỉnh.
- Regression: cancel extraction lúc chat chạy; cancel chat lúc validate upload; DB mất heartbeat; lease bị reclaim; SIGTERM; worker restart.
- Nghiệm thu: chỉ job bị hủy dừng; job kia không đổi attempt vì process chết. Không publish sau cancel; không chờ vô hạn vì thiếu supervisor.

### T04 — Publish answer/extraction có transaction fence (A04)

- Đưa orchestration ra use case trả result chưa persist, giữ ScratchSession trong giai đoạn chuyển tiếp. Worker không cần giả HTTP request về lâu dài.
- Chốt transaction publish: lock theo thứ tự chat → job, kiểm owner active, document/version active, lease_token/status/expiry, input revision và extraction marker; ghi answer revision, inputs/scopes, cập nhật placeholder và ack job trong cùng transaction.
- Evidence edit/cancel phải dùng thứ tự lock tương thích hoặc conditional update để không có check-then-write race; không giữ transaction trong lúc gọi LLM/Docling/R2.
- Đầu vào tính toán là snapshot có revision ID; result stale phải superseded, không ghi đè answer hiện hành. Failure publish cũng dùng fence, không overwrite trạng thái đã cancelled/completed.
- Regression crash: trước commit, sau commit trước HTTP/log ack, sửa evidence ngay sau check, revoke/archive trong lúc provider chạy; retry hai lần chỉ có một revision/result cho cùng job attempt publication.
- Nghiệm thu: không có answer mới dùng đầu vào cũ sau revision fence, không resurrection message đã xóa; cả status job và message nhất quán sau restart.

### T05 — Truy vấn gọn, batch và connection pool (A05/A06)

- Dùng document access từ T02 thay get_session cho read routes; không load history, request_keys, evidence_state/chart nếu không cần.
- Session summary tách history và evidence; batch answer revisions bằng JOIN/ANY, batch evidence/chart theo version. Query count không tăng tuyến tính theo số assistant hoặc số doc khi chỉ mở một doc.
- Shared pool theo process, lấy connection theo request/UoW; không chia sẻ `_connection` mutable của một store giữa threads. Tổng connection = API replicas + workers nằm trong budget Supabase; pool timeout trả 503 nhanh, có metrics wait.
- Đo EXPLAIN ANALYZE trên dữ liệu mẫu cho owner/chat_documents/extraction latest/job filters. Chỉ thêm index theo execution plan; migration mới, không sửa migration đã phát hành.
- Nghiệm thu: metadata access dùng 1 query xác minh ngoài auth; history một trang dùng số query cố định; 100/1000 messages không làm tải file phải đọc 100/1000 revisions.

### T06 — Download và cache object theo phiên bản (A07)

- Thêm endpoint owner-scoped trả signed GET TTL đề xuất 60–120 giây, không lưu signed URL vào DB/localStorage/log. Response cấp URL private,no-store. Nếu cần thu hồi tức thì, dùng proxy Range thay signed URL.
- Browser PDF tải R2 trực tiếp với credentials false; API control-plane vẫn credentials include. Cấu hình R2 CORS theo origin cụ thể, GET/HEAD/PUT, allow Range/Content-Type theo browser; expose ETag/Accept-Ranges/Content-Range/Content-Length. Test thực tế preflight và 206.
- Tài liệu bất biến theo version/hash; viewer cache trong RAM khóa account+version, budget byte/count, cancel reader cũ. Cache binary chỉ với consent/policy rõ ràng; logout/danh tính đổi phải dispose viewer và xóa cache. Không dùng TTL dài hay immutable vô điều kiện cho dữ liệu riêng tư.
- Hết URL/403: xin lại URL một lần nếu vẫn có quyền, không loop. R2 lỗi hiện retry và giữ doc đang chọn. Khi xóa, token URL đã cấp còn dùng được đến expiry: công bố tradeoff; nếu không chấp nhận thì proxy.
- Fallback backend FileResponse vẫn phải hỗ trợ Range/ETag đúng và dùng targeted ownership lookup. Cold file không được cần full session trước khi cấp URL.
- Nghiệm thu: PDF mở từ R2 trực tiếp; lần warm không tải lại toàn bộ bytes khi cache hit; file đổi version không dùng bytes cũ; account B không tái sử dụng viewer của A.

### T07 — Cache và dữ liệu cục bộ theo danh tính (A08/A09)

- Inventory tất cả QueryClient, SOURCE_PAGE_CACHE, selected report, pending/failed questions, chart snapshots và project layout. Dữ liệu nội dung phải có account/session/version/representation/revision đúng loại.
- Identity epoch: request bắt đầu ở A hoàn thành sau logout không được populate cache/state của B; abort pending reads và chặn stale completion. Logout clear cả custom Map và storage chứa nội dung, không chỉ QueryClient.
- Bỏ cancel/remove thường xuyên khi refresh; invalidate/refetch có dedupe, giữ dữ liệu đang hiển thị. Phân biệt abort do đổi danh tính với lỗi mạng; không tự fetch lại query bị abort do logout.
- Pending/failed storage ghi account ID; không lưu prompt lỗi vô thời hạn. Resume theo idempotency key/request ID, không chỉ so sánh body câu hỏi.
- Regression: hai consumer force cùng key, A→B→A, logout trong lúc source tải, same report ID được chuyển ownership, hỏi trùng nội dung có chủ ý.
- Nghiệm thu: không hiển thị nội dung sai danh tính dù response về trễ; cache hit có kiểm revision; hit/miss và memory budget đo được.

### T08 — Chat nhanh, tuần tự và trạng thái rõ ràng (A10/A11/A12)

- Endpoint messages theo document, cursor dựa sequence_no+id, giới hạn số/byte; POST trả stable user/assistant IDs, sequence_no và job_id ngay sau durable acceptance.
- Render cặp question/answer theo reply_to_message_id và sequence, không timestamp client. Gửi xong đưa câu hỏi vào danh sách ngay; spinner nằm đúng cặp. Chỉ hiện copy khi có nội dung hoàn tất; edit tạo request mới có quan hệ tới lượt cũ.
- Poll job/message delta thay full session; polling backoff khi mất mạng/tab ẩn; SSE là tùy chọn sau khi delta ổn định, có Last-Event-ID/cursor và reconnect snapshot. Không bắt buộc thêm Redis.
- Stop gọi trực tiếp job_id; trường hợp reload tìm bằng message_id có endpoint chuyên biệt, không tìm trong 50 job gần nhất. UI phân biệt yêu cầu dừng và xác nhận stopped; lỗi cancel hiện retry.
- Không tạo session từ query GET rỗng; tạo có chủ ý lúc upload/nhấn tạo mới, idempotent để đa tab không sinh phiên rỗng.
- Giữ draft/page/zoom/scroll theo document và account; câu hỏi gửi ở file A rồi chuyển B không xuất hiện ở B. Không xóa draft vì polling metadata.
- Nghiệm thu: 20 lượt hỏi liên tiếp, hai câu giống nhau, stop/retry/edit, refresh lúc queued, offline/reconnect, đổi file khi request đang gửi: không reset chat, không duplicate hoặc đảo cặp; focus ổn định.

### T09 — Job kinds và lịch chờ (A13)

- Bảng dispatch registry là nguồn duy nhất cho supported kinds và worker heartbeat; enqueue phải từ chối kind không được worker hỗ trợ.
- Triển khai recalculate_answer/purge_resource nếu API hiện cần; nếu chưa có use case thì ẩn capability và trả error rõ ràng trước enqueue. Không quảng cáo đã hỗ trợ rồi mới fail trong worker.
- RetryLater vì tài liệu chưa ready không được đốt hết max_attempts của provider; dùng blocked dependency hoặc wait deadline riêng có terminal status. Reconcile job terminal ↔ placeholder/upload status.
- Nghiệm thu: mọi advertised kind có handler+contract test; job chờ extraction 5 phút không biến thành ANSWER_FAILED chỉ vì hết lượt chờ; lỗi đọc tài liệu truyền tới chat với cách khắc phục.

### T10 — Context, kiểm số và revision thống nhất (A14/A15)

- Bỏ bonus table_cell nếu không có lexical match. Thêm header hàng/cột, heading, đơn vị và kỳ cho source selection; nguồn được cắt phải có coverage rõ ràng. Whole-document summary cần chiến lược theo phần và budget, không lấy 16 cell tùy ý.
- Cùng một question plan/schema cho PDF/MD/DOCX/XLSX; AI đề xuất operation/input nhưng code kiểm đơn vị/kỳ/zero/missing/mâu thuẫn/ambiguous và tính Decimal. Regex chỉ hỗ trợ validate, không quyết định toàn bộ intent.
- Claim có nguồn hợp lệ chưa đủ: kiểm numeric literals/scale/unit liên kết source hoặc calculator result; không cho model đưa số tính mới chỉ vì quote tồn tại. Khi không đủ đầu vào trả needs_data/clarification, giữ câu hỏi và source context.
- Chuẩn hóa source numeric values sang evidence revision/answer_inputs; correction không mutate raw extraction. Trước khi xong không quảng cáo sửa/tính lại native file như đã tương đương PDF.
- Regression: cách hỏi không có từ khóa regex nhưng yêu cầu tính, câu hỏi không dấu, trùng metric khác kỳ, 0 so với blank, raw 0.12 hiển thị 12%, formula missing cache, context vượt budget, prompt injection trong file.
- Nghiệm thu: sửa một input tạo revision mới và đánh dấu/tính lại đúng answer phụ thuộc; mỗi phép tính có input revision+program/result; không có số mới chỉ do LLM tính.

### T11 — Lifecycle R2/cache/purge (A16)

- Quy định UI archive/khôi phục/xóa vĩnh viễn; archive không hứa xóa R2 ngay. Purge account thường cần manifest key chính xác, tombstone/outbox, retry idempotent; không xóa theo prefix suy từ tên người dùng.
- Chốt read-access revocation trước khi xóa vật lý; chỉ xóa shared object khi không còn reference. Download URL từ T06 còn sống đến TTL là trường hợp phải ghi rõ.
- Cache backend có byte quota/TTL, active-file pin/reference; cleaner không unlink file đang parse/serve. Theo dõi disk watermarks; không quét xóa runtime tùy tiện.
- Lỗi `.downloading` dùng chung đang là known risk sau revert: trước khi chọn lock/process-private cache/R2 range stream cần tái hiện race có kiểm soát; không áp lại patch đã revert trong task này.
- Nghiệm thu: crash sau mỗi bước purge, retry không xóa nhầm, DB/R2 manifest khớp, local cache mất hoàn toàn vẫn phục hồi từ R2; hai worker đọc cùng object không lỗi hoặc publish file chưa hoàn chỉnh.

### T12 — Bảo mật có thể kiểm chứng (A17)

- Có sẵn password hash, HttpOnly cookie, token hash và auth sessions: giữ. Kiểm mọi read/write owner isolation và origin/CSRF ở mutation, không coi CORS là cơ chế auth.
- Rate limit login/reset/register/guest và quota job/upload theo IP/account; lưu bounded state hoặc dùng gateway/DB phù hợp scope demo. Không cần Redis chỉ để thêm tên công nghệ.
- Production profile bắt HTTPS+Secure cookie, trusted proxy chính xác, CORS allowlist, API không lộ DB admin/R2 secret/signed URLs; giới hạn file OOXML expansion và external link/script.
- Dùng hai account mới kiểm 403/404 cho project/folder/file/evidence/job/source/presign; revoke session phải chặn request tiếp theo; logout provider thất bại không được UI tuyên bố cookie đã bị thu hồi chắc chắn.
- Nghiệm thu: negative tests không chỉ happy path; audit không in secret; nếu chưa triển khai limiter ghi capability chưa đạt thay vì ghi production-ready.

### T13 — Dọn kiến trúc và trải nghiệm sau khi đúng (A18)

- Tách access query service, download service, conversation use case, publish UoW và job registry khỏi main; API/worker gọi chung use case. Làm từng slice sau regression, không rewrite toàn hệ thống.
- Một capability response theo format: view/search/ask/calculate/edit/recalculate; UI chỉ hiển thị action thực thi được. MD/DOCX viewer là nội dung có cấu trúc, không hứa bố cục giống Word; XLSX có sheet/range/header cố định và trạng thái missing cache.
- Thông báo phổ thông: “Đã tải lên”, “Đang đọc nội dung cần cho câu hỏi”, “Đang trả lời”, “Chưa đọc được tài liệu — Thử lại”; trạng thái kỹ thuật và log để developer. Không spinner không hạn, không auto-reset view.
- Bố cục: menu popover portal/anchored, không cắt trong sidebar; profile bám phải; panel min/max/resizable; kiểm 1280/1440/1920, tablet, 390px và zoom 200%; keyboard/IME/contrast light-dark.
- Một trang trạng thái triển khai có SHA/schema/test report ngày đo. Sửa docs sai trạng thái dựa trên bằng chứng, giữ baseline cũ trong mục lịch sử. Không xóa docs/nhánh trước khi xác định còn được tham chiếu.

## 6. Thứ tự, dependency và khối lượng tương đối

| Đợt | Task | Dependency | Kích thước tương đối | Đầu ra kiểm tra được |
|---|---|---|---|---|
| 0 | T00 | Không | S | Baseline và phép đo có breakdown |
| 1 | T01, T02, T03 | T00 | S / M / L | Excel không 500, fail-closed, cancel cô lập |
| 2 | T04, T05 | T02/T03; baseline T00 | L / L | Transaction publish fenced; query gọn+pool |
| 3 | T06, T07 | T02/T05; T07 đi trước cache binary | L / M | Download trực tiếp, cache có identity và budget |
| 4 | T08, T09 | T04/T05/T07 | L / M | Chat delta, ID ổn định, dispatcher thật |
| 5 | T10, T11, T12 | T04/T05/T06/T09 | L / L / M | Evidence native, purge, access/security gates |
| 6 | T13 | Các flow cốt lõi đã có regression | M | UI và docs khớp capability, use case tái sử dụng |

S/M/L là độ phức tạp tương đối, chưa phải hứa số ngày. P0 blocker phải xong trước demo multi-user; có thể làm T05 đo/query song song về lịch công việc nhưng không bỏ qua T02 quyền truy cập. Chưa cần microservices, Kafka, Redis cache, billing hoặc thay toàn bộ frontend framework.

## 7. Mục tiêu đo nghiệm thu đề xuất

Các mục tiêu dưới đây cần chốt lại bằng T00 trên máy/mạng demo cụ thể; chưa tuyên bố đã đạt.

| Hành vi | Mục tiêu ban đầu | Điều kiện đo |
|---|---|---|
| Phản hồi nút/hiện câu hỏi pending | <=100 ms | Không đợi network |
| Đổi file đã cache/history đã cache | <=200 ms để paint dữ liệu sẵn có | Đúng version/account, tách refresh background |
| Metadata/history một trang | p95 <=1 s | Connection warm; đo auth+pool+query |
| PDF trang đầu đã upload | p95 <=2 s với PDF text 1–10 MiB | Đo click→canvas; cold/warm riêng, không coi TTFB là kết quả |
| Accept câu hỏi vào queue | p95 <=1 s | Chưa tính model response |
| Cập nhật trạng thái chat/job | <=2 s từ server event | Tab active, mạng bình thường |
| Hủy job độc lập | <=1 s xác nhận server; dừng compute theo policy T03 | Không giết job khác, không publish muộn |
| Upload | Báo riêng PUT throughput, validate time, tổng thời gian | 1/10/50/100 MiB, không gán SLA cố định không phụ thuộc mạng |
| AI hoàn tất | Báo p50/p95 queue/provider/tool tổng | Không hứa thời gian cố định provider; có deadline và trạng thái có thể thử lại |

## 8. Ma trận kiểm thử và điều kiện hoàn tất

- Fixtures: PDF text/scan/landscape/rotated, chart hai trục; MD UTF-8/code/table; DOCX merged/nested table; XLSX sparse/merged/formula/date/hidden sheets; file sai MIME/hỏng/quá lớn.
- Identity: guest, A, B; hai tab, revoke, guest→account, signed URL hết hạn. Chỉ dùng account và object tạo cho test, namespace riêng.
- Concurrency: hỏi A trong khi upload B, đổi file 20 lần, hai request refresh, sửa evidence trong lúc model trả lời, cancel giữa publish, worker crash/DB timeout.
- Persistence: restart API/worker, xóa cache cục bộ trong môi trường test có xác nhận path, tải lại từ R2, kiểm DB rows/FK/revisions và R2 manifest sau rename/archive/purge. Không xóa PDF thật để thử.
- Test layers: unit cho EmptyCell/query/intent; contract payload+capability; Postgres integration cho lease/transaction/ownership; browser E2E cho render/chat/file/menus; live smoke R2/provider riêng với env thật.
- Đầu ra mỗi task: code+test cần thiết+contract/docs thay đổi, log/số đo trước-sau, failure cases và hạn chế còn lại. Không sửa test để che khác biệt nghiệp vụ.
- Release gate: các P0 có regression chạy được; migrations kiểm head/up trên DB disposable; không UI action rỗng; không mock provider được trình bày như live; không gọi “đạt production” chỉ vì build thành công.

## 9. Quyết định cần ghi thành ADR khi triển khai

1. Signed GET chấp nhận cửa sổ thu hồi 60–120 s hay proxy Range để thu hồi mỗi request; mặc định đề xuất signed GET ngắn hạn cho demo có kiểm quyền lúc cấp.
2. Cô lập worker bằng process/supervisor để bỏ tác dụng phụ os._exit; giữ PostgreSQL queue.
3. HTTP cache nhạy cảm: mặc định cache nội dung trong RAM có identity/budget; cache đĩa trình duyệt cần policy rõ ràng, không tự bật dài hạn.
4. Một question/calculation/evidence contract đa định dạng; native calculate/edit/recalculate chưa xong phải thể hiện đúng capability.
5. Retention archive/purge và quota cache cần giá trị cấu hình dựa trên máy triển khai; không hardcode chính sách xóa file người dùng.

## 10. Báo cáo triển khai đợt 1

Worktree vẫn ở branch `aaron/sidebar-projects` và chưa commit. Mọi thay đổi chưa commit có từ trước lượt này vẫn được giữ.

| Task | Trạng thái | Thay đổi và bằng chứng |
|---|---|---|
| T01 — XLSX sparse/merged | Đã sửa, unit pass | Tạo cell address từ offset iterator để `EmptyCell` không cần `coordinate`; mở/đóng cả hai workbook qua `finally`; regression gồm ô trống, merged anchor, 0, formula thiếu cache, ngày và lỗi sau khi mở workbook. |
| T02 — Quyền đọc session | Đã sửa một phần | PostgreSQL là authoritative; miss trả 404 và xóa snapshot RAM cùng owner; lỗi `psycopg` kết nối trả 503, không fallback. Các route còn tự hydrate session đang dùng policy này. Cross-owner test thực DB vẫn cần. |
| T03 — Cô lập worker | Code và test topology xong; vận hành chưa nghiệm thu | Default CLI dùng supervisor/process riêng cho answer và background lane; cancel chỉ reaps lane process hiện tại. Test xác nhận hai process độc lập; chưa smoke start/restart process với Postgres thật trên Windows/Linux. |
| T04 — Atomic publish fence | Chưa làm | `can_publish`, ghi revision/session và `queue.succeed` vẫn có cửa sổ giữa các transaction. Cần integration test race/crash trên PostgreSQL disposable trước khi sửa. |
| T05 — Giảm N+1/đọc thừa | Batch và pool đã có; chưa đo live p95 | Evidence/chart/answer revisions được batch; file/source/range đọc metadata tối thiểu. Đã thêm pool auth/revision-store và đo live Supabase/Chrome ở [báo cáo 23](23-reader-latency-and-multi-format-fixes.md); chưa tối ưu toàn bộ repository hay load test. |
| T06 — Download PDF qua R2 | Chưa làm | Vẫn proxy/cache qua backend; chưa có signed GET/Range, CORS/206 chưa smoke test. Cần chốt cửa sổ thu hồi URL trước. |
| T07 — Cache theo account | Đã sửa PDF/source/range và chat snapshot | Pending/failed chat tách account. PDF binary RAM có quota/TTL, bản sao riêng cho worker và identity invalidation; source cache clear cả khi viewer unmounted. Xem báo cáo 23 về giới hạn TTL và regression. |
| T08 — Chat delta/cursor | Chưa làm | Hook chat vẫn lấy session đầy đủ; cần endpoint cursor/page và API contract. |
| T09 — Job ID/dispatcher | Đã sửa phần capability và GET side effect | Worker chỉ quảng bá kind có handler; kind `purge_resource`/`recalculate_answer` bị từ chối ở cấu hình worker. GET session list không tự tạo session; thao tác upload tạo session mặc định khi cần. Job cancel fallback còn phụ thuộc list jobs. |
| T10 — Native evidence/claim grounding | Chưa làm trong đợt này | Citation chỉ chứng minh quote/region tồn tại; chưa có kiểm chứng claim-value/period/unit hoặc calculator đủ cho native formats. |
| T11 — Purge/cache quota | Chưa làm | Account purge thường và cache disk budget/TTL chưa được nghiệm thu; không đưa lại patch temp-file Windows đã revert. |
| T12 — Security gates | Đã làm fail-closed read, còn lại chưa làm | Chưa có test matrix đầy đủ rate limit/origin/cross-owner cho mọi mutation, R2 signed URL chưa có. |
| T13 — UI/UX/docs/capability | Đã sửa UX dữ liệu và docs; chưa visual E2E | Tránh POST ẩn trong GET; session chỉ tạo khi người dùng upload cần đích. Web component/flow suite và build pass; chưa chạy browser E2E đa kích cỡ màn hình. |

### Kiểm thử đợt 1

- `npm.cmd test`: 227 test pass trên 28 file; `npm.cmd run build`: pass, còn cảnh báo chunk app ~501 KB và PDF worker ~1.27 MB.
- `pytest services/backend/tests/integration/test_session_api.py -q`: 65 pass; phát hiện/sửa PDF vượt page limit (trước đó message thiếu `max_pages`, thành 500; sau sửa trả 413 đúng contract).
- `pytest services/backend/tests -q`: 689 pass, 19 skip, 1 fail. 14 Postgres integration cần `SOURCELENS_TEST_DATABASE_URL`; live adapters cần `SOURCELENS_LIVE_INTEGRATION`; ba skip còn lại thiếu fixture chart cục bộ, Tesseract và pdfplumber.
- Unit mục tiêu XLSX, fail-closed/503, metadata lookup, batch query và worker: pass trong lượt full suite.
- `scripts/run_flow_tests.py`: 13 flow pass; design/schema/mock-data consistency pass.
- Một test tài nguyên tính toán thất bại trên Windows: `test_memory_hungry_script_is_stopped_on_every_platform` kỳ vọng chặn script cấp phát 800 MB. Không áp lại Windows Job Object đã được yêu cầu revert. Cần quyết định giải pháp cách ly/resource limit trước khi production demo có tính toán không tin cậy.
- Không có browser E2E, live Supabase/R2/OpenRouter smoke hoặc đo p50/p95 mới trong đợt này. Log cũ chỉ là baseline, không dùng làm số sau sửa.
