# Secondary backlog: P0/P1 sau hai luồng ưu tiên

Trạng thái: thiết kế backlog; không bao gồm presigned upload và browser/client cache vì hai phần đó nằm trong [prio-improvement.md](prio-improvement.md).

## Thứ tự và tiêu chí

P0 xử lý trước khi dựa vào chat/evidence như dữ liệu đáng tin. P1 xử lý trước khi mở rộng tải hoặc bàn giao người dùng/nhóm rộng. Mục “hỏi đến đâu xử lý đến đó” được giữ **pending theo quyết định hiện tại**, chưa đưa vào implementation scope.

## P0 — Tính đúng của answer revision và publish job

### P0.1 Publish kết quả trong một transaction

Hiện worker kiểm tra lease/fence, lưu session/answer rồi hoàn tất job bằng các bước database riêng. Nếu người dùng hủy/sửa sau lần kiểm tra, hoặc worker crash giữa lần lưu answer và ack job, message và job có thể lệch.

Thiết kế đích:

1. AI/retrieval/calculation chạy ngoài transaction.
2. Tạo object kết quả có cấu trúc trong memory; chưa cập nhật message.
3. Mở transaction ngắn, lock theo thứ tự `owner lifecycle → chat → message → job`; cancel/delete/edit dùng cùng thứ tự.
4. Kiểm owner, message chưa bị xóa, job `running`, lease token đúng và chưa hết hạn, `chat.data_revision == job.input_data_revision`.
5. Ghi `answer_revision`, `answer_inputs`, `answer_scopes`, current revision pointer, message `completed`, job `succeeded` và event cuối trong cùng transaction.
6. Nếu fence stale/cancelled, không ghi kết quả; đánh dấu `superseded`/`cancelled` an toàn.

Acceptance: inject crash trước transaction, trong transaction và sau commit; không để câu trả lời hiển thị completed trong khi job còn running hoặc ngược lại; huỷ/sửa ngay trước publish không thể công bố output cũ.

### P0.2 Hoàn thiện revision graph

Các bảng `extracted_evidences`, `chat_evidences`, `evidence_revisions`, `answer_revisions`, `answer_inputs`, `answer_scopes` cần được nối thành luồng runtime đầy đủ.

Việc cần làm:

- Ghi `answer_revisions.input_data_revision` bằng snapshot thật của chat, không hằng số 0.
- Ghi `answer_inputs` với exact `evidence_revision_id` cho từng operand/căn cứ số được dùng.
- Ghi `answer_scopes` cho toàn bộ candidate có thể ảnh hưởng kết luận: bảng xếp hạng, sum theo nhóm, so sánh nhiều đơn vị, phạm vi period/filter.
- Khi edit/verify/restore evidence, tạo revision bất biến, update current pointer và tăng `chat.data_revision` trong cùng transaction.
- Tìm answer bị ảnh hưởng theo cả direct input lẫn scope; đánh dấu needs-update và enqueue recalculation deduplicated theo `(message_id, data_revision)`.
- Recalculation tạo revision mới; giữ answer, inputs, sources và công thức cũ để audit.

Acceptance: sửa một operand làm answer dùng trực tiếp nó stale; sửa một đối thủ trong bảng xếp hạng cũng làm rank answer stale; answer cũ vẫn xem được và liên kết đúng revision cũ; concurrent edit stale nhận 409.

### P0.3 Worker lifecycle và cancel trên Windows

Runner hiện có hành vi thoát process khi hủy tác vụ đang chạy; launcher Bash có vòng lặp restart, launcher PowerShell không có cùng semantics. Worker chết có thể để lại queue không người nhận.

Việc cần làm:

- Thống nhất exit code/restart policy cho Windows và Linux.
- Mỗi job dài có thể bị terminate mà không buộc toàn worker thoát; nếu chưa thể, supervisor phải khởi động lại và ghi trạng thái restart.
- Graceful shutdown: ngừng claim job mới, heartbeat đến khi drain hoặc trả lease, xử lý SIGTERM/crash.
- Retry transient theo backoff bounded; lỗi terminal có error code ổn định; job hết attempts phải chuyển terminal.

Acceptance: hủy extraction/DePlot trên Windows xong worker nhận job kế tiếp; kill worker đột ngột thì lease hết hạn và job được reclaim; không publish sau cancellation.

### P0.4 Worker health và queue visibility

`/health` hiện thể hiện worker như capability cần process ngoài, chưa xác nhận heartbeat consumer đang sống.

Bổ sung:

- `worker_instances` hoặc heartbeat row: worker ID, kinds, heartbeat time, process version, concurrency.
- Health liveness riêng cho API và readiness dependency; readiness báo degraded nếu cần async worker nhưng chưa có worker heartbeat hợp lệ.
- Queue metrics: oldest queued age, counts by kind/status, retries/failures, active leases, worker capacity.
- Alert/status khi tuổi queue vượt SLA; không để UI spinner không thời hạn.

Acceptance: tắt worker thì health/operator view báo đúng; upload/chat trả trạng thái queued có thể quan sát; job quá ngưỡng có actionable error/retry.

## P1 — Upload reading path và hiệu năng

### P1.1 Xử lý tài liệu theo câu hỏi — pending

**Tạm pending theo quyết định hiện tại.** Luồng hiện upload tạo extraction job; chat/tools yêu cầu document `ready`. Khi làm lại, yêu cầu sản phẩm là upload lưu bản gốc/metadata trước; câu hỏi xác định trang và loại nguồn cần đọc; text/table/OCR/chart chạy lười theo phạm vi; kết quả được cache theo document version, page/region và extractor version. DePlot chỉ chạy nếu câu hỏi cần chart và text/evidence chưa đủ.

Không triển khai trong hai ưu tiên hiện tại. Khi mở lại, acceptance phải chứng minh câu hỏi text không gọi DePlot và không chờ OCR toàn bộ PDF; câu hỏi scan chỉ OCR trang liên quan; retry page không trích xuất lại các page đã hoàn tất.

### P1.2 Tách application service khỏi HTTP route

`api/main.py` lớn và worker hiện gọi domain qua adapter dựng Request/Response giả. Tách theo use case: `UploadDocument`, `AnswerQuestion`, `CorrectEvidence`, `PublishAnswer`; API route chịu validation/HTTP mapping; worker gọi cùng service trực tiếp; ports/repositories làm ranh giới persistence.

Acceptance: cùng use case gọi được từ route và worker không cần object HTTP giả; test use case không cần FastAPI TestClient; domain không import `report_qa.api`.

### P1.3 Bỏ đồng bộ snapshot rộng và đo query/database latency

RuntimeStore vẫn đồng bộ session graph, có nhiều SQL kết nối mới theo thao tác. Điều này có thể làm CRUD, polling và tải session chậm khi message/evidence tăng.

- Chuyển sang repository method theo aggregate/command, không replay toàn bộ session để rename/status.
- Phân trang messages, documents, evidence bằng cursor và thứ tự ổn định.
- Dùng pool kết nối có giới hạn phù hợp API/worker và Supabase pooler; timeout/statement timeout rõ.
- Đo query count, connection wait, DB round trip, serialized payload size; tối ưu dựa trên p50/p95.

Acceptance: GET trang đầu không đọc hết lịch sử; rename không ghi lại evidence/answers; p95 theo ngưỡng đã đo trong smoke test.

## P1 — Độ tin cậy AI, số liệu và tool

### P1.4 Chuẩn hóa planner/context và semantics nguồn

Hai nhánh assistant/planner có thể áp dụng cách hiểu khác nhau. Context cap theo ký tự thay vì token; kiểm tra số xuất hiện trong nguồn không đủ để xác nhận measure/period/unit/basis.

- Chốt một orchestration flow và versioned question plan schema.
- Lưu plan: measure, subject, period, unit, filters, operation, comparison scope, assumptions/ambiguity.
- Context chỉ gồm trang/evidence đã chọn, kèm manifest và provenance; cap theo token/model limits.
- Xử lý xung đột consolidated/parent-only, quý/lũy kế, revenue/bookings, percentage/percentage-points; thiếu hoặc mơ hồ thì hỏi lại.
- LLM diễn đạt/call tools theo contract; code xác định phép tính và kiểm tra evidence lineage.

Acceptance: golden cases cho ambiguous period, unit mismatch, conflicting rates, no source, ranking ties; mọi con số trả lời trace về evidence hoặc kết quả calculator.

### P1.5 Nâng calculator sandbox và operation registry

Calculator AST/subprocess có giới hạn cơ bản nhưng chưa phải sandbox đa tenant đã được gia cố. Cần hard limits CPU/RAM/process/time/network/filesystem ở OS/container; timeout và kill process tree; test escape attempts. Với phép tính phổ biến ưu tiên operation registry typed (`sum`, `difference`, `growth_rate`, `percentage_point_change`, `rank`) thay vì script tùy ý; giữ script sandbox cho use case cần biểu thức linh hoạt.

Acceptance: subprocess calculator không truy cập network/secret/file ngoài sandbox; resource exhaustion bị dừng; typed operations phân biệt rõ tỷ lệ phần trăm với điểm phần trăm và xử lý chia 0/đơn vị.

## P1 — Vận hành và tài khoản

### P1.6 Observability cho từng chặng

Hiện có HTTP/flow log rời rạc và job events; cần trace nhất quán API → queue → worker → extraction/retrieval/tool/provider → persistence.

- Correlation: `trace_id`, `job_id`, `invocation_id`, owner hash; không log raw prompt/PDF, credential, signed URL hoặc PII.
- Ghi queue wait, claim, mỗi stage start/end/duration, retry, provider HTTP status/request ID/latency/token-cost khi có, result validation, publish.
- Job event progress có stage có nghĩa (`loading_pdf`, `extracting_pages`, `retrieving`, `calling_provider`, `validating`, `publishing`) thay cho heartbeat `running` chung.
- UI hiển thị lỗi/retry và thời gian chờ có ý nghĩa; log terminal xem được bằng `trace_id`.

Acceptance: một chat trace có thể trả lời “đang ở bước nào, mất bao lâu, gọi provider chưa, kết quả có được lưu không” mà không lộ nội dung nhạy cảm.

### P1.7 Hoàn thiện auth production basics

Cookie HttpOnly và hash token/session là nền tảng tốt. Còn cần triển khai email thật cho reset password, rate limit login/register/forgot password, chống enumeration, policy rotate/revoke, audit cho thay đổi credential, CSRF/CORS cookie review theo domain triển khai. Giữ DB role least privilege; không đưa service credentials vào frontend.

Acceptance: reset token một lần, TTL hữu hạn, không trả token trong production; brute force bị throttle; user đổi account không xem cache/session của người khác.

### P1.8 Reproducible build và handoff

Pin version frontend/backend bằng lock file; pin OCR/model revision và lưu extractor/provider model/version trong `extraction_runs`/answer metadata. CI chạy lint/type, unit/integration/contract, migration up trên DB rỗng và DB có fixture, frontend build/E2E. Cập nhật handout để phản ánh runtime thật, không gọi thiết kế “final” nếu chưa đạt acceptance.

Acceptance: thành viên mới dựng môi trường từ hướng dẫn; cùng lock/model/config tạo contract tương thích; migration có thể chạy và kiểm chứng từ đầu.

## Phụ thuộc và thứ tự

```text
P0.2 revision/fence ─┐
P0.1 atomic publish ─┼→ P0.4 health/progress → P1.6 telemetry/UI status
P0.3 worker lifecycle┘
P1.2 application services → P1.1 lazy processing (khi bỏ pending)
P1.3 query/pagination ─┐
P1.6 cache telemetry ──┴→ đo rồi mới đặt ngưỡng cache/performance
P1.4 planner/contracts → P1.5 calculator/evidence correctness
P1.7 auth hardening + P1.8 reproducible handoff chạy song song sau P0
```

Không thêm Redis/Kafka/microservice chỉ để giải quyết các vấn đề trên; PostgreSQL queue hiện tại đủ cho quy mô này nếu transaction, worker lifecycle, heartbeat và giới hạn tải được hoàn thiện.

## 9. Đối chiếu code và phạm vi tích hợp

Rà soát checkout `aaron/saturday-work` ngày 29/11/2026. Đường dẫn backend viết ngắn tính từ `services/backend/src/report_qa/`. Đây là backlog thiết kế; reference test pass không chứng minh runtime PostgreSQL đã thực hiện đủ invariants.

| ID | Điểm code | Khoảng trống | Deliverable |
|---|---|---|---|
| P0.1 | worker/runner.py:complete_answer_job, run; infrastructure/postgres/job_queue.py:can_publish, succeed | Guard, lưu answer và ack job riêng transaction | PublishAnswer service dùng một connection/CAS |
| P0.2 | infrastructure/postgres/runtime_store.py:INSERT answer_revisions/answer_inputs; docs/initial-schema.sql:answer_scopes | Có input_data_revision hằng 0, chưa ghi scopes runtime tương ứng | Snapshot builder, dependency resolver, legacy provenance policy |
| P0.3 | worker/runner.py:_heartbeat_loop dùng os._exit(75) | Đã thêm supervisor tách answer/background lane bằng process và restart lane bị hủy; chưa smoke test với queue thật trên Windows/Linux | Smoke test process lifecycle, graceful shutdown và reclaim lease; xem kết quả đợt 1 tại [Plan 22](22-system-audit-and-improvement-plan.md#10-báo-cáo-triển-khai-đợt-1) |
| P0.4 | infrastructure/integrations.py và queue claim/heartbeat | Health chưa chứng minh có consumer đúng kind | Worker heartbeat/capability/lane readiness |
| P1.2/P1.3 | api/main.py, runtime_store.py:_sync_document/session sync | Snapshot cũ có thể ghi metadata/status cũ; list rộng | Command repository, guarded updates và cursor queries |
| P1.4 | Planner/assistant/provider adapters | Context/semantics chưa thống nhất mọi branch | QuestionPlan có version, manifest và golden tests |
| P1.5 | Calculator AST/subprocess | AST filter không chứng minh resource isolation | Typed operations + subprocess/container budget |
| P1.6 | Flow logs/job_events và web shared/api/client.js metric | Chưa nối đủ queue/provider/publish; abort dễ nhầm timeout | Unified trace, phân biệt cancel/network/timeout |
| P1.7 | api/auth.py, application/guest_cleanup.py | Guest claim/account revoke/cache cần race test | Security matrix và ownership transfer protocol |
| P1.8 | Migration chain và handout | Nhãn final/capability chưa luôn khớp runtime | Matrix trạng thái theo test evidence, lockfile, runbook |

Tài liệu ưu tiên presigned/cache ở [prio-improvement.md](prio-improvement.md) dùng lại queue và record mapping, nhưng publication handler mới bắt buộc có P0.1. Cache có thể triển khai từng phần trước revision graph; cache evidence/câu trả lời phụ thuộc chỉ bật khi revision metadata đúng.

## 10. Revision graph: vấn đề và thiết kế thực thi

### 10.1 Vì sao answer_inputs chưa đủ

Câu hỏi “Đơn vị nào tăng trưởng doanh thu cao nhất?” có A=38%, B=35%. Đáp án A đứng đầu có thể chỉ trích A, nhưng sửa B thành 58% phải làm đáp án stale. Chỉ tìm answer_inputs chứa revision A sẽ bỏ sót B. answer_scopes lưu phạm vi tìm người đứng đầu để phát hiện loại thay đổi này.

```mermaid
flowchart LR
    PDF[PDF version bất biến] --> RUN[Extraction run]
    RUN --> RAW[Extracted evidence gốc]
    RAW --> CE[Chat evidence]
    CE --> ER[Evidence revision cụ thể]
    ER --> IN[Answer inputs]
    SRC[Chat source và filter phạm vi] --> SC[Answer scopes]
    IN --> AR[Answer revision]
    SC --> AR
    AR --> M[Message current revision pointer]
```

### 10.2 Snapshot contract đề xuất

AnswerSnapshot gồm chat_id, message_id, input_data_revision, question_plan_version, source_versions, inputs[], scopes[], operation, computed_result, structured_answer, provider/model/config_version và job_id. Số chính xác đi bằng decimal string; đơn vị/kỳ lấy từ evidence; bbox chuẩn hóa 0..1, trang 1-based.

| Thành phần | Quy tắc |
|---|---|
| inputs | Exact evidence_revision_id, role theo enum hiện có operand/comparison_group/context_text, param_key; không thay bằng current revision khi publish |
| scopes | chat_source_id và filter JSON có schema version; measure/period/unit/subject/table/chart/group do planner chọn |
| candidate set | Với rank/sum/filter cần lưu tập ứng viên hoặc assessment đủ để tái hiện kết luận, không chỉ người thắng |
| source manifest | Document/extraction version, page/region, extractor method/version; phân biệt direct_label và axis_estimation |
| result | Formula/operands/result và validation status; không để LLM tự tính |

V1 ưu tiên đúng: nếu scope resolver chưa hiểu filter thì stale mọi answer trong cùng source/chat, chấp nhận tính lại thừa. V2 mới tối ưu theo semantics đã kiểm chứng. Không tạo bảng dependency mới thay thế answer_scopes đang có mà chưa đánh giá migration.

### 10.3 Edit, restore và recalculation

1. API nhận expected_revision_id và giá trị mới/metadata; kiểm owner/chat/evidence. Stale trả 409 cùng revision hiện tại để so sánh, không tự merge hai số.
2. Transaction lock chat rồi chat_evidence; append revision_no mới, cập nhật current pointer, tăng chat.data_revision. Restore cũng append revision mới, giữ nguyên extracted_evidences/raw_value.
3. Tìm impacted answers bằng direct inputs UNION scopes; đánh needs_update, enqueue recalculation trong cùng transaction. Dedup theo message_id và data_revision đích.
4. Worker chụp input nhất quán, tính ngoài transaction, publish bằng P0.1. Edit mới giữa lúc tính khiến output cũ không publish.
5. Thiếu dữ liệu/chia 0/sai đơn vị tạo revision trạng thái rõ, không giữ kết quả cũ rồi gắn là kết quả mới. UI giữ lịch sử cũ với nhãn cần cập nhật.

Test bắt buộc: sửa operand; sửa đối thủ ranking; thêm/xóa candidate khỏi scope; sửa period/unit; restore; hai editor cùng revision; edit trong lúc recalculation; source switch; missing khác 0; tie ranking.

### 10.4 Dữ liệu cũ và migration

Không rewrite input_data_revision=0 của answer cũ thành current revision vì không chứng minh được snapshot đó. Đánh provenance unverified bằng assessment revision mới hoặc sidecar phù hợp append-only, rồi đề nghị/enqueue tính lại. Không bịa exact lineage bằng current pointer nếu legacy answer chỉ có page citation. Scope backfill chỉ từ plan/source manifest đủ; thiếu thì conservative scope và ghi lý do.

Migrations thêm field/constraint theo additive, backfill trước NOT NULL. Giữ lịch sử và links cũ; không sửa revision immutable để làm test xanh. Cập nhật docs/data-model.md, postgres-revision-graph.md và API schema cùng PR triển khai.

## 11. Atomic publication gắn queue hiện có

PostgresJobQueue.enqueue(connection=...) đã tham gia transaction caller. Cần publisher repository hoặc succeed nhận connection để graph/message/job/event cùng commit. Không gọi save_session và queue.succeed riêng rồi coi là atomic.

```text
snapshot = read_consistent_inputs()
result = run_tools_and_provider(snapshot)    # không giữ DB transaction
with transaction(connection):
    lock_owner_chat_message_job_in_global_order()
    assert owner_active and target_not_deleted
    assert message_request_generation_matches
    assert job_running and lease_token_matches and lease_not_expired
    assert chat.data_revision == snapshot.input_data_revision
    assert job.input_data_revision == snapshot.input_data_revision
    insert_answer_revision_inputs_scopes(result)
    update_message_pointer_and_status_compare_and_set()
    mark_job_succeeded_using_same_connection()
    append_final_event_using_same_connection()
```

Lock order đề xuất owner lifecycle → chat → message → job; cancel/delete/edit phải thống nhất thứ tự, tránh publisher chat→job nhưng cancel job→chat gây deadlock. Kiểm quyền một lần trước provider chưa đủ: owner/session/guest có thể bị revoke trong lúc đợi AI.

Nếu stale thì rollback publish, sau đó transaction riêng CAS job→superseded nếu lease còn thuộc worker. Không ném exception trong transaction rồi mong update trước exception được giữ. Không supersede job đã được worker khác hoàn tất. Response mất sau commit đọc lại job/message ID, không gọi provider lần hai chỉ vì HTTP timeout.

Sửa/gửi lại câu hỏi phải tăng request_generation hoặc tạo message attempt mới; publisher kiểm đúng generation để job cũ không trả lời thay câu hỏi đã sửa. Upload validation dùng intent fence theo cùng nguyên tắc; không dựa vào chat.data_revision cho dữ liệu chưa thành document.

## 12. Worker/queue/provider: hành vi và giới hạn

| Tình huống | Thiết kế | Test |
|---|---|---|
| Parser/DePlot treo | Timeout từng stage + overall deadline; terminate child process tree | Answer lane vẫn nhận việc, lỗi có stage |
| Lease hết hạn | Heartbeat/CAS, reclaim bounded, stale worker không publish | Kill/restart và hai worker cạnh tranh |
| Cancel Windows | Supervisor restart exit 75 như Linux; ưu tiên cancel child | Cancel rồi job kế tiếp vẫn chạy |
| Kind mới | Consumer quảng bá supported kinds/version; flag API phụ thuộc capability | Worker cũ không claim validation kind mới |
| User tạo nhiều job | Giới hạn concurrent/owner; answer priority có fairness | User khác không chờ vô hạn |
| Provider 429/timeout/5xx | Retry bounded, Retry-After, tổng budget; auth/model lỗi terminal | Không im lặng fallback offline rồi báo AI thành công |
| Output sai schema | Validate; tối đa một repair nếu policy cho | Không repair loop, không render JSON lỗi |

Heartbeat khởi đầu 10s, stale 45s, dùng DB time để so freshness; đây là cấu hình đề xuất cần tune. Không coi API live là AI/worker ready. Readiness phân biệt lane validation/extraction/answer và credential dependency. Queue_wait/provider/extraction/publish latency đo riêng.

UI dùng ngôn từ tác vụ: “Đang đọc phần liên quan”, “Đang tạo câu trả lời”, lỗi/retry/cancel; stage kỹ thuật ở terminal/operator logs. Không log raw PDF/prompt/token/signed URL. Trace nối HTTP request_id → job_id → invocation_id → tool/provider request ID → publication revision. Client timeout khác user abort và khác provider timeout.

## 13. Edge cases tài liệu và tương thích tool

| Nhóm | Hành vi yêu cầu | Bằng chứng |
|---|---|---|
| PDF scan/mixed | Phân biệt text layer rỗng/scan, không kết luận không có dữ liệu chỉ vì không có text | Fixture text+scan trong cùng file |
| Bảng merged/header nhiều tầng | Cell row/col/span, provenance header và unit/period inherited rõ | Operand nhảy đúng cell/header |
| Chart | Lưu label/axis_estimation, đơn vị/kỳ/bbox và bất định; không đoán log scale | Trả lời phân biệt số trực tiếp và ước lượng |
| Duplicate/conflict | Tách consolidated/parent-only, quý/lũy kế, revenue/bookings | Hỏi lại hoặc giải thích xung đột |
| Restatement/footnote | Giữ số điều chỉnh/ghi chú/version và liên kết | Citation tới cả số và note cần thiết |
| Tool contract | Version/capability/error/timeout có schema | Unsupported version fail rõ, không coercion âm thầm |
| Prompt injection PDF | Nội dung PDF là dữ liệu; không cấp quyền tool theo lệnh trong PDF | PDF chứa lệnh giả không truy URL/secret/path |

Đây là đầu việc cần kiểm chứng/bổ sung, không khẳng định Docling/DePlot hiện hỗ trợ đầy đủ. Không dồn nghiệp vụ này vào upload validator; validator chỉ kiểm file trong giới hạn tài nguyên. Lazy extraction vẫn pending.

## 14. Auth, config và môi trường nhiều người dùng

- Guest→account claim phải chuyển ownership intent/job/document graph và xử lý epoch cache theo một protocol; nếu chưa hỗ trợ transfer intent active thì chặn claim khi upload hoặc cancel intent rõ ràng, không để nửa graph thuộc guest/nửa thuộc account.
- Logout chỉ revoke session hiện tại theo API; revoke-all/password change dùng policy rõ. Worker kiểm owner lifecycle khi publish; không giữ cookie của browser trong payload job.
- Preferences server theo user, UI preference không nhạy cảm có thể local; provider key/config nhạy cảm chỉ backend. Job chụp config_version lúc enqueue, không tự đổi model giữa retry mà mất provenance.
- Reset password gửi email thật, token hash một lần/TTL, không trả token production; login/register/reset throttle, chống enumeration, CSRF và SameSite/CORS theo deploy domain.
- DB service credential không frontend; policy least privilege/owner predicates kiểm ở repository. RLS nếu bật phải kiểm với role runtime thực, không suy luận có Supabase là mọi query đã được RLS bảo vệ.

## 15. Thứ tự PR, dependency và nghiệm thu

| PR | Nội dung | Gate |
|---|---|---|
| S0 | Transaction publisher | PostgreSQL crash/cancel/fence tests |
| S1 | Revision snapshot/inputs/scopes, legacy provenance | S0; ranking/sum/restore/concurrent edit |
| S2 | Supervisor/heartbeat/kinds | Đóng gate U4 trong priority |
| S3 | Application services/command repositories | API và worker dùng cùng service, không Request giả |
| S4 | Planner/context/calculator semantics | Golden cases + schema/provider fixture |
| S5 | Query pool/cursor/revisions | Phối hợp C3 priority, profile trước/sau |
| S6 | Auth/reset/guest claim/config isolation | Cross-owner/revoke/claim race/cache purge |
| S7 | CI/lockfile/live smoke/handoff | Capability matrix có bằng chứng |

Reference tests kiểm invariants mô hình; unit kiểm operations/planner; PostgreSQL integration kiểm FK/lock/transaction; R2 integration kiểm presign/copy/cleanup; browser E2E kiểm scene/auth/upload/chat. Mock provider không thay live OpenRouter smoke; live smoke không thay deterministic race test.

Mỗi task Done phải có lệnh chạy, seed fixture, expected result, rows/keys/hash trước/sau và failure injection liên quan. Test restart API/worker; user B biết UUID vẫn không đọc được user A. Live tests trên user/project/prefix riêng, cleanup đúng namespace.

Migration tiếp theo phải kiểm alembic heads thực tế; không sửa 0001/0014 đã apply. Rollback giữ schema/data/history/object referenced, chỉ tắt feature mới và drain job đang chạy. Không gọi hoàn tất production khi chỉ có in-memory/reference test pass.

Multipart/resumable ngoài phạm vi; P1.1 on-demand extraction pending. Không phát sinh task ngầm từ hai mục này.

## 16. Bằng chứng kiểm tra khi rà soát tài liệu (29/11/2026)

Change hiện tại chỉ sửa docs, chưa sửa runtime. Các kết quả dưới đây là snapshot kiểm tra để lên task, không phải xác nhận các flow mới đã triển khai.

| Lệnh/nhóm | Kết quả | Nhận định và việc cần làm |
|---|---|---|
| `python scripts/run_flow_tests.py` với PYTHONIOENCODING=utf-8 | 13 pass, validator design/mock pass | Reference baseline đúng, không thay test DB/R2/browser |
| `python scripts/run_backend_skeleton_tests.py` với PYTHONIOENCODING=utf-8 | 602 pass, 7 fail, 2 skip | Runtime suite chưa xanh; xem phân loại dưới đây |
| Chạy lại 4 tests fixture với PYTHONUTF8=1 | 4 pass | Lỗi encoding mặc định cp1252, không phải bằng chứng provider hỏng |

Bốn test fixture: test_document_assistant.py gồm chart_batch_is_persisted, chart_read_with_a_failed_visual_check, value_withheld_by_a_failed_check; test_text_evidence.py gồm flow_returns_located_text_and_data_evidence. Tests đọc document.json bằng read_text() không chỉ định encoding. Task P1.8: dùng UTF-8 rõ khi đọc text/fixture và chuẩn hóa môi trường launcher; PYTHONIOENCODING chỉ đổi standard IO, không đổi mọi lần đọc file.

Ba lỗi chức năng còn lại quan sát trong full suite, chưa sửa trong change docs:

| Test | Lỗi quan sát | Backlog/gate |
|---|---|---|
| test_chart_tool.py::test_each_bar_of_the_s1_orders_chart_points_at_its_printed_label | Nhãn cột kỳ T1/Miền Bắc trả text=None thay vì 38 | Định vị chart label cần regression fixture, không coi evidence bbox đã chính xác toàn bộ |
| test_legacy_extraction.py::test_player_table_without_row_borders_keeps_names_and_headers | Thiếu cell Kylian Gamma / Total Distance (m) | P1 extraction bảng không viền/header mapping, kiểm lại cả value và tọa độ |
| test_python_calculator.py::test_memory_hungry_script_is_stopped_on_every_platform | Script cấp phát list lớn trả succeeded thay vì failed | P1.5 resource enforcement cần xử lý theo OS, không chỉ AST |

Không cộng kết quả rerun riêng thành một full suite xanh. Cần sửa và chạy lại các regression liên quan trong PR triển khai; live PostgreSQL/R2/OpenRouter và browser E2E chưa chạy trong lần sửa docs này.

## 17. Kết quả kiểm thử sau triển khai priority plan (30/11/2026)

Đợt triển khai presigned upload/cache đã chạy lại test đầy đủ. Kết quả mới nhất thay cho snapshot cũ ở mục 16:

| Hạng mục | Kết quả mới nhất | Giới hạn |
|---|---|---|
| Frontend Vitest | 28 file, 209 test pass | Upload sử dụng XHR giả lập; chưa PUT tới R2 thật. |
| Frontend production build | `npm.cmd run build` pass | Chưa chạy browser E2E trên origin có CORS. |
| Backend unit suite | 606 pass, 3 fail, 2 skip | Ba lỗi vẫn ở chart label, bảng không viền và giới hạn bộ nhớ calculator như mục 16. |
| Alembic offline SQL | Xuất thành công tới `0015_upload_intents` | Chưa apply migration lên Supabase; không xác minh lock/constraint trên server thật. |
| R2 / worker publish | Chưa chạy live | Cần credentials/bucket CORS, migration đã apply và worker heartbeat để kiểm tra end-to-end. |

Các test frontend/backend ở đây là test local. Không dùng kết quả này để tuyên bố direct upload hoặc persistence đã hoạt động trên Supabase/R2; checklist bật capability nằm trong [prio-improvement.md](prio-improvement.md).
