# Kiểm thử API trực tiếp — snapshot lượt đầu 08/12/2026

> Lượt bổ sung và worktree hiện tại xem [Plan 26](26-trash-restore-and-ui-acceptance.md). Số 239/74 bên dưới là snapshot lịch sử; report ignored hiện có thể đã được cập nhật bởi lượt chạy mới. Lượt mới có cả Gemini 503, không được gọi tất cả report hiện tại đều pass.

## Kết quả và môi trường

Snapshot lượt acceptance trước đã thực hiện **239 HTTP request**, qua **74 bước/nhóm kiểm tra**, không có bước thất bại trong snapshot của lượt đó. Đây là kiểm thử qua backend đang chạy và worker thật, không dùng TestClient để thay cho lượt acceptance này. Mỗi nhóm có nhiều assertion; 74 không phải số endpoint hoặc số request.

| Thành phần | Môi trường đã kiểm tra | Giới hạn kết luận |
|---|---|---|
| API | FastAPI tại `127.0.0.1:8000`, auth cookie thật | Không phải kiểm thử tải nhiều người dùng |
| Worker | Tiến trình riêng, hai lane trả lời/đọc tài liệu, queue PostgreSQL | Chưa chứng nhận atomic publish trong mọi thời điểm crash |
| Database ghi | PostgreSQL 16 trong Docker, DB `sourcelens_qa`, schema `0022_native_source_scope` | Không phải ghi vào Supabase |
| DB regression | DB riêng `sourcelens_test` | Không chia sẻ job với app QA; một số test chủ động recover/cancel job |
| Storage | Bucket Cloudflare R2 đang cấu hình; PUT, copy, GET, HEAD thật | Chỉ dùng các tệp mock tự sinh |
| AI | Gemini theo cấu hình thực, model `gemini-3.5-flash-lite` | Không chứng nhận OpenRouter; đã gặp 503/quá thời gian ở các lượt trước |
| Docling | Đọc PDF mock có text thật | Chưa chứng nhận mọi scan/OCR, bảng phức tạp hoặc biểu đồ |
| Supabase | Probe **read-only** trả schema `0018_multiformat` | **Chưa apply 0019–0022 lên live** |

`.env` gốc không bị đổi sang database QA. Script start QA chỉ override môi trường của process. App tại cổng 8000/4173 hiện dùng QA; tài khoản thật trên Supabase không tự xuất hiện trong database này.

## Các bộ kiểm thử đã gọi

| Script | Bước/nhóm qua | Những điều đã xác nhận |
|---|---:|---|
| `scripts/check_product_flows.py` | 51/51 | Tạo hai tài khoản; project/folder; direct upload PDF/MD/DOCX/XLSX; CORS PUT; worker; download/hash/range; nguồn/citation; AI; metadata; preference; login/logout/revoke |
| `scripts/check_product_lifecycle.py` | 7/7 | Excel lưu cell citation; idempotency; khác payload cùng key bị 409; owner khác không cancel được; cancel; rename; CSRF; cây thư mục; tệp trùng tên; archive và job; profile |
| `scripts/check_revision_flow_api.py` | 8/8 | Giá trị gốc 100; sửa thành 110; stale edit 409; giữ input 100 của câu trả lời cũ; AI dùng 110; input mới trỏ đúng revision 110; khôi phục bằng revision mới; bytes R2 không đổi |
| `scripts/check_job_retry_api.py` | 5/5 | Dùng job AI đã thất bại thật của tài khoản mock; retry cùng ID; card processing ngay; giữ revision lỗi; chụp data revision hiện tại; retry trùng 409; hoàn tất vào cùng card |
| `scripts/check_account_api.py` | 2/2 | Password sai/thiếu độ dài; đổi password; phiên thiết bị khác bị revoke; password cũ không login được; Argon2 hash; rename/archive project; chặn xóa/đổi tên project mặc định |
| `scripts/check_calculation_api.py` | 1/1 | Model chọn Python, đọc số bằng `value(evidence_key)`; tăng từ 100 lên 120 = 20%; không gõ tay số báo cáo; PostgreSQL lưu hai revision input |

Report JSON lưu dưới `runtime/product-qa/api-*-report.json`, gồm mã HTTP, đường dẫn API, thời gian và `trace_id`. Không lưu signed URL, cookie hoặc key vào report. Tài khoản mock dùng miền `example.invalid`; credential QA ở file ignored `qa-account.json`, không đưa vào Git.

Các lượt thất bại trước được giữ tại `runtime/product-qa/history/` khi đã chụp snapshot. Log QA có thể bị mở lại khi restart; đây không phải kho audit lâu dài. Không xem báo cáo pass cuối là tỷ lệ thành công của provider qua mọi lần gọi.

## Latency quan sát được

Số dưới đây đo phía client HTTP trên máy hiện tại, DB QA ở localhost. Không suy ra tốc độ Supabase hoặc thời gian vẽ UI từ các số này.

| Thao tác | Thời gian |
|---|---:|
| Tạo project / folder | 13 / 14 ms trong lượt chính |
| PATCH/DELETE thành công, 10 request trong các report | median 14,63 ms; p95 34,78 ms |
| GET nội dung chat, 78 request | median 23,80 ms; p95 30,74 ms; max 35,15 ms |
| Nhận câu hỏi và enqueue, 10 request | median 79,61 ms; max 109,64 ms |
| Tạo intent → PUT R2 → complete → published document | 2,20–4,31 giây, bốn tệp mock |
| GET bytes gốc từ R2 qua API | 135–324 ms trong lượt chính |
| Trả lời có citation PDF / MD / DOCX | 1,71 / 1,71 / 2,55 giây trong lượt chính |
| Trả lời Excel | 10,01 giây trong lượt chính; 3,28 giây ở lượt lifecycle cuối |

Thời gian upload ở đây gồm round-trip R2, conditional copy, xác minh và nhịp poll; không phải chỉ thời gian truyền bytes. Mốc `worker reads` trong report là thời gian chờ còn lại sau khi đã kiểm tra download/range, không phải toàn bộ thời gian extraction. Fixture nhỏ, không phải benchmark tệp 100 MiB.

## Lỗi đã tái hiện và sửa

| Vấn đề | Sửa và bằng chứng |
|---|---|
| Excel đã đọc được nhưng không lưu được source | CHECK scope cũ còn sót sau 0018; migration 0022 thay đúng constraint scope/trigger, giữ các constraint status/time. DB mới và DB mẫu đã kiểm tra |
| Request từ Origin lạ sửa project được | Middleware chặn unsafe method từ origin ngoài allowlist hoặc `Sec-Fetch-Site: cross-site` không có Origin; trả 403 |
| Cancel/retry job owner khác trả sai mã | Kiểm tra owner trước mutation, trả 404 |
| Retry job nhưng card vẫn failed | Reset card và append processing revision trong cùng transaction requeue; giữ lịch sử failed; dùng data revision hiện tại |
| Xóa tài liệu nhưng worker tiếp tục retry | Archive metadata và cancel queued/running job cùng transaction; xóa lease; worker không publish lỗi muộn sau khi mất quyền publish |
| Mở PDF ngay sau upload đôi khi 503 | API `/file` stream R2 từng buffer 64 KiB, không tải vào cache worker. Có range 206/416 và đóng body. Không khôi phục bản sửa temporary-file từng bị yêu cầu revert |
| Số đúng nhưng cụm có đơn vị bị reject lặp | Chỉ nhận đơn vị thiếu khi một quote đã xác minh chứa cả khai báo đơn vị và số gốc cùng trang; không đoán từ câu hỏi. Quote cũ không ghi đè giá trị đã sửa |
| Excel có thể chờ nhiều timeout liên tiếp | Chọn vùng và sinh câu trả lời dùng chung client/deadline 60 giây; từng attempt chừa ngân sách cho retry, không tự tăng deadline |
| Terminal không cho biết đang chờ ở đâu | `FLOW AI_STEP` xuất ngay start/completed/failed của provider và tool, kèm trace/duration; dùng chung cho PDF và native formats |
| Runtime thiếu Argon2 | Cài dependency `argon2-cffi` đã khai báo trong extra postgres. Scrypt fallback trước đó vẫn là hash có salt; acceptance cuối xác minh Argon2 bằng thư viện thật |
| UI lưu vị trí khi tải folder fail | Không cho submit trước khi đã tải được danh sách; giữ dialog và nút thử lại |

`/file` vẫn là API trung chuyển có authentication. Upload đã đi thẳng R2; chưa thêm presigned GET vào frontend. Worker vẫn có cache xử lý riêng; thay đổi download này không tuyên bố đã xử lý mọi race/quota/TTL của cache worker.

## Giới hạn còn mở

1. **AI so sánh số gốc với số đã sửa:** câu hỏi yêu cầu ghi cả 100 gốc và 110 hiện tại bị validator coi 100 là số không còn hiệu lực, rồi bỏ nội dung. Acceptance hiện kiểm tra trả lời giá trị hiện tại và lịch sử bằng hai nhánh riêng. Cần schema có `basis: extracted_original | chat_current`, revision ID cho từng vế và dựng bảng so sánh bằng code; không nới toàn bộ gate chống dùng số cũ.
2. **Native calculation/correction:** Markdown/DOCX/XLSX chưa có đầy đủ evidence revision + calculator như PDF. Luồng native từ chối những phép tính nhận diện được và prompt cấm tự tính; không coi đây là bảo đảm tính toán hoàn chỉnh cho mọi cách diễn đạt. Cần hợp nhất contract operand/revision thay cho mở rộng danh sách regex.
3. **Purge/restore:** thao tác DELETE đã kiểm tra là soft-delete. DB giữ `deleted_at`, R2 giữ bản gốc để bảo toàn citation/history; không được nói file đã bị xóa vĩnh viễn. Restore/trash và purge tài khoản thường chưa được nghiệm thu.
4. **Live cutover:** Supabase ở 0018; cần backup, chạy preflight artifact/cell theo tài liệu storage, review forward migrations rồi mới apply. Auto-review đã chặn phép thử schema trên Supabase vì baseline migration có `DROP SCHEMA public` trong downgrade. Phép thử đó không chạy; không dùng search_path để vượt chặn. Các thử nghiệm migration đã chuyển sang Docker biệt lập.
5. **Độ ổn định provider:** từng gặp Gemini HTTP 503 báo high demand và timeout mạng. Gate không đổi lỗi provider thành câu trả lời giả; retry có giới hạn. Kết quả pass cuối không loại trừ sự cố nhà cung cấp sau đó.
6. **Phạm vi chưa kiểm:** OCR scan phức tạp/DePlot live, load/concurrency lớn, crash đúng điểm publish, bàn giao multi-user trên Supabase/R2 sau migration. UI browser mới xem public desktop; chưa chứng nhận toàn bộ responsive/dark/keyboard của phiên đăng nhập.
7. **Bundle:** production build qua nhưng main JS khoảng 525 KB có cảnh báo chia bundle; cần tách scene/viewer hợp lý ở vòng UI tiếp theo.

## Regression bổ sung

- Toàn bộ backend suite: **769 passed, 6 skipped**. Sáu skip gồm hai probe adapter opt-in (đã có bộ HTTP live riêng ở trên), thiếu fixture S2, thiếu binary Tesseract, thiếu pdfplumber cho legacy, và Windows memory isolation đã chủ ý hoãn.
- Toàn bộ frontend sau bổ sung timer retry: **245 passed**, production build qua. Integration PostgreSQL chạy lại sau sửa timer: **22 passed**. Timer dùng `processing_started_at`, không đổi thời gian/thứ tự câu hỏi.
- Baseline `run_flow_tests.py`: **13 passed**, kiểm consistency schema/mock và 117 liên kết tài liệu. `run_backend_skeleton_tests.py`: **682 passed, 4 skipped**; đây là tập con unit/contract của backend, không cộng dồn với 769.
- Migration từ PostgreSQL rỗng lên head và 21 integration test ở lượt Docker riêng đã qua; container tạm của lượt đó được xóa. Database giữ để chạy app QA được kiểm tra riêng, không dùng lại test container đã xóa.
- DSN không hợp lệ được từ chối đồng bộ trước khi tạo pool, tránh thread reconnect nền với cấu hình giả trong test.

## Chạy lại

Thư mục gốc là repository TTNM. Docker Desktop phải hoạt động; R2 và provider lấy theo `.env` hiện có. Cài dependencies theo README/DEPLOY, gồm extra postgres và object storage; nếu dùng Docling phải có bộ đọc đã cài/model cache tương ứng.

Khởi tạo **một bộ QA mới** (container được giữ để kiểm tra qua app, gồm hai DB riêng):

```powershell
.\.venv\Scripts\python.exe scripts/test_postgres_isolated.py --keep-container
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/start_product_qa.ps1 -Restart
```

Lệnh tạo QA mới ghi lại `runtime/test-db.env` và `runtime/qa-db.env`; để dùng fixture QA hiện tại chỉ chạy lệnh start, không cần tạo lại container. Script mặc định không `--keep-container` chỉ kiểm migration/integration rồi xóa đúng container vừa tạo.

Sau khi API và worker sẵn sàng, chạy theo thứ tự:

```powershell
.\.venv\Scripts\python.exe scripts/check_product_flows.py
.\.venv\Scripts\python.exe scripts/check_product_lifecycle.py
.\.venv\Scripts\python.exe scripts/check_revision_flow_api.py
.\.venv\Scripts\python.exe scripts/check_calculation_api.py
.\.venv\Scripts\python.exe scripts/check_account_api.py
.\.venv\Scripts\python.exe scripts/check_job_retry_api.py
```

`check_job_retry_api.py` cần một job thật đã failed của tài khoản mock. Nếu không có thì in SKIP; không được cộng thành pass. Unit/PostgreSQL integration vẫn kiểm tra retry bằng fixture xác định. `--no-ai` ở script flow cũng ghi rõ skip; không dùng kết quả đó để chứng nhận AI.

Xem hai luồng log ở hai terminal:

```powershell
Get-Content runtime/logs/product-qa/api.err.log -Encoding utf8 -Tail 20 -Wait
Get-Content runtime/logs/product-qa/worker.err.log -Encoding utf8 -Tail 20 -Wait
```

Lấy `trace_id` trong report hoặc `X-Trace-Id` response, tìm cùng ID ở `HTTP_IN/OUT`, `ANSWER_JOB_QUEUED`, `AI_STEP` và câu trả lời đã lưu. `HTTP_OUT` của stream đo tới response header; đo download hoàn chỉnh bằng elapsed phía client.

Các test dùng `SOURCELENS_TEST_DATABASE_URL` chỉ chạy với DB disposable; chúng có thể chủ động recover/cancel job. Không trỏ biến đó vào DB đang phục vụ người dùng. `SOURCELENS_LIVE_INTEGRATION` là cờ opt-in của bộ test adapter tổng quát, không điều khiển các script HTTP trên; các script HTTP đã gọi R2/AI thật.

Fixture/account được giữ trong QA và R2 để đối chiếu sau test. Không có lệnh xóa bucket theo prefix rộng; cleanup vĩnh viễn cần manifest owner/key đã kiểm tra và protocol purge riêng.
