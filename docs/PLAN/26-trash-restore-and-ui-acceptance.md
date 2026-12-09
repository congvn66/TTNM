# Plan 26 — Thùng rác và khôi phục

## Mục tiêu và hợp đồng

Xóa là đưa vào thùng rác, không xóa original R2 hoặc revision graph. Xóa dự án có tài liệu phải là một transaction khi client xác nhận `include_documents=true`; client cũ không gửi cờ vẫn nhận PROJECT_NOT_EMPTY. Dự án mặc định không được xóa.

Mỗi lần xóa lưu một `archive_operations`: owner, loại/ID gốc, tên hiển thị, thời điểm, context cha và manifest UUID chính xác của projects/chats/documents/folders đã chuyển trạng thái. Chỉ ghi mục đang live; mục đã xóa từ trước không thuộc manifest, không bị khôi phục theo dự án. Không chép file, text nguồn hoặc answer payload vào manifest.

Archive và publication dùng khóa user row theo owner trong transaction ngắn, sau đó khóa folder tree nếu cần, rồi resource/job. Không giữ khóa khi đọc R2 hoặc gọi model. Upload create đã dùng khóa owner; publication và runtime save phải dùng cùng thứ tự để archive không bỏ sót file đang được publish. Save snapshot cũ phải kiểm parent/chat còn live và dùng project hiện tại của chat.

## API

- GET `/api/v1/trash?kind=all&q=&limit=30&cursor=`: owner-scoped, cursor ổn định `(archived_at,id)`, tối đa 100. Trả tên, loại, context, số mục con, blocked_by và next_cursor. Không trả storage key/content.
- POST `/api/v1/trash/{operation_id}/restore`, body `{name?: string}`: khóa operation và owner; khôi phục đúng manifest với CAS `deleted_at=archived_at`; kiểm owner/parent và xung đột tên. Replay đã restored không làm sống lại resource vừa xóa lần nữa. Rename khi restore chỉ áp dụng project/folder, không overwrite mục live.
- DELETE project có `include_documents=true`: archive project + active chats/folders/docs của project; từ chối document có live context ở project khác. Cancel reading/answer jobs và pending upload intents trong cùng transaction.
- DELETE document/session/folder giữ response hiện tại và ghi manifest. Folder vẫn đưa tài liệu ra gốc; khôi phục folder không tự gom lại tài liệu người dùng đã sắp xếp sau đó.

Restore giữ source/evidence/answer revision nguyên vẹn. Reading chưa xong được enqueue job mới cùng transaction; job/answer đã cancel không tự chạy lại. Restore không gọi R2 hoặc model trong transaction.

## Scene T01 — Thùng rác

Route `/app/trash`, chỉ tài khoản đã đăng nhập. Guest thấy lý do và nút đăng nhập trong khung ứng dụng. Điểm vào từ sidebar, điểm ra về reader/settings hoặc mở tài liệu đã phục hồi.

Header gồm tên scene, mô tả ngắn và quay lại tài liệu; nội dung max-width 1100px. Thanh tìm tên, loại mục và tải lại. Danh sách cột Tên/Loại/Vị trí/Đã xóa/Thao tác; trên mobile thành card, không cuộn ngang toàn trang. Dùng font/token SourceLens hiện có, SVG thống nhất, nút khôi phục biểu tượng + nhãn, thời gian rõ theo locale.

Loading có skeleton/status; empty có lời giải thích; search rỗng có xóa bộ lọc; network error giữ hàng đã tải và nút thử lại. Restore pending chỉ khóa hàng đó và ngăn double submit. Thành công loại hàng ra, thông báo và cho mở mục nếu có document/session. Parent archived hiện chính xác cần khôi phục mục cha nào; không nút chết không giải thích. Name conflict mở dialog cho đổi tên, giữ dữ liệu khi lỗi. Escape/Tab/focus trả về đúng điều khiển; reduced-motion và dark mode dùng token chung.

Không có nút xóa vĩnh viễn khi protocol purge chưa hoàn thiện. Không hứa retention cố định chưa có cấu hình.

## Nghiệm thu

1. Archive project có nhiều file thành công/rollback toàn bộ; không xóa mục đã archived trước, account khác 404.
2. Restore giữ nguyên R2 key/hash, revision ID và lịch sử; chỉ thêm reading job nếu chưa completed.
3. Job đang chạy mất lease sau archive; pending upload không publish vào root đã xóa; không resurrection từ save cũ.
4. Restore lặp không nhân job, re-delete rồi gọi restore operation cũ không phục hồi lần xóa mới.
5. Parent archived và tên trùng có lỗi rõ, transaction không khôi phục một phần.
6. Pagination/filter không lặp/bỏ hàng; identity change không nhận response owner cũ.
7. UI thao tác thật ở desktop/mobile, xác minh API và PostgreSQL sau refresh/restart.

Migration 0023 chỉ tạo metadata/archive backfill cho tombstone cũ, không đổi bytes R2. Downgrade chỉ drop khi chưa có archive operation; có lịch sử phải dùng quy trình backup thay vì âm thầm mất lịch sử. Chỉ apply/test trên PostgreSQL disposable trong lượt triển khai, Supabase chưa được thay đổi.


## Kết quả thực thi bổ sung — 08/12/2026

Đã triển khai migration/store/routes, owner fence, giao diện `/app/trash`, sidebar entry và account menu trên Settings/Trash. Xóa dự án từ reader gọi một DELETE có include_documents, không xóa từng report. Giao diện có tìm kiếm/lọc, phân trang, loading/error/retry, restore theo hàng, tên trùng có dialog giữ input, parent archived có hướng xử lý. Component test đã tái hiện account switch, delayed response, restore double-submit, late-list resurrection, refresh thất bại và trang còn cursor nhưng không còn hàng. CSS có table desktop/card mobile, dùng token light/dark chung; kiểm ảnh/bàn phím trên browser thật còn mở.

### Bằng chứng API/DB

| Lượt | Kết quả | Phạm vi |
|---|---:|---|
| HTTP flow mới | 49 qua, 2 lỗi / 51 nhóm | Đủ 4 upload R2 thật và worker; câu hỏi PDF/MD qua, câu hỏi DOCX/XLSX gặp Gemini HTTP 503 high demand |
| HTTP lifecycle mới | 6 qua, 1 lỗi / 7 nhóm | CRUD, CSRF, cancel, idempotency, duplicate filename, profile qua; câu hỏi XLSX gặp cùng lỗi provider |
| HTTP retry | 5/5 qua | Retry job lỗi thật thành công cùng card/ID, giữ revision lỗi; không xóa kết quả thất bại khỏi báo cáo ban đầu |
| HTTP correction | 8/8 qua | 100 → 110 → revision phục hồi 100; answer_inputs cũ/mới đúng; R2 hash giữ nguyên; đã chạy sau atomic publication |
| HTTP calculator | 1/1 nhóm qua | Model gọi Python; growth 20%; exact input revisions lưu trong PostgreSQL |
| HTTP account | 2/2 nhóm qua | Đổi password mock, Argon2 thật, revoke thiết bị; bảo vệ dự án mặc định và rename/archive |
| HTTP trash | 11/11 nhóm qua | Quyền, hash bốn format, exact members, rollback trùng tên, replay lần xóa cũ, lịch sử bất biến; chạy lại sau restart cũng qua |
| Restart persistence | 10/10 qua | Restart PostgreSQL QA + API + worker; profile, password fingerprint, config, project/chat, original hashes, trash, revision graph trùng snapshot trước |
| Migration 0023 | 4/4 qua | Empty up; empty down/up; backfill tombstone mẫu tách riêng; downgrade có lịch sử bị chặn và giữ nguyên head/data |

Không gộp các lỗi provider thành pass vì retry sau đó thành công. Đây là số nhóm có nhiều assertion; không phải số endpoint. Báo cáo HTTP JSON nằm dưới ignored `runtime/product-qa/api-*-report.json`, có method/path/status/latency/trace, không có cookie, key hoặc signed URL. PostgreSQL ghi là Docker QA `sourcelens_qa`; generic DB integration ở DB riêng `sourcelens_test`. Supabase vẫn chưa được migrate; `.env` gốc không thay đổi.

Số đo lượt mới với fixture nhỏ: create project/folder 14/17 ms; intent→R2 PUT→validate/publish PDF 8,12 s, MD 3,62 s, DOCX 3,34 s, XLSX 4,47 s. Hai câu hỏi thành công ban đầu PDF 2,53 s, MD 7,48 s; DOCX thất bại sau 9,98 s và XLSX thất bại sau 29,71 s do 503. Không suy ra các số này là latency UI, Supabase, file lớn hoặc tải nhiều người.

### Lỗi môi trường QA đã tìm thấy và sửa

- `--keep-container` trước đây vẫn dùng Docker `--rm`, khiến container bị xóa khi daemon dừng. Nay container giữ được, có label riêng và restart policy; mặc định test không keep vẫn tự xóa đúng container tạo bởi invocation đó.
- Docker có thể đổi cổng host cấp ngẫu nhiên sau restart. `refresh_qa_connection.py` xác minh ID/label/container localhost, lấy binding thực, SELECT current_database, cập nhật riêng hai env QA trước khi start. Lần kiểm chứng đầu gặp login 503 vì cổng cũ; sau sửa đã đối chiếu 10/10 hash/metadata. Không che lỗi này bằng retry login vô hạn.
- Kiểm thêm đường đổi tên store: owner/chat/document phải hợp lệ trước khi update bất kỳ bảng nào, không chỉ kiểm ở cuối. Guest adoption chuyển cả operation và parent context, giữ chat có tài liệu đã archive để không làm mất đường phục hồi.

### Regression và giới hạn

- Frontend: **256 test qua**, build qua. Settings/Trash đã tách lazy chunk; main JS vẫn khoảng 517 KB và có cảnh báo bundle.
- Backend full run cuối: **797 passed, 6 skipped**. Flow baseline **13 qua**; skeleton **682 qua, 4 skip** trước hai assertion quota cuối. Không cộng các bộ chồng lặp. Formatter check 15 file mới và git diff --check qua.
- Generic live-adapter test opt-in vẫn skip; các HTTP script ở trên đã gọi R2/Gemini thật. Còn thiếu binary Tesseract, pdfplumber legacy, fixture S2 và Windows memory isolation chủ ý hoãn. Chưa nghiệm thu OCR scan/DePlot thực, toàn bộ native calculation/correction, purge tài khoản thường hoặc Supabase cutover.
- Browser host báo unavailable; getApp Chrome báo minimized, không nhận được bề mặt điều khiển. Không dùng component test/build để tuyên bố browser HCI đã đạt. Không thao tác tiếp lên cửa sổ người dùng khi không có trạng thái quan sát được.

### Chạy lại đúng môi trường

```powershell
# Chỉ lần đầu cần một bộ DB QA mới; lệnh này tạo tài khoản/dữ liệu QA mới ở lượt HTTP sau.
.\.venv\Scripts\python.exe scripts/test_postgres_isolated.py --keep-container
# Những lần sau giữ DB/tài khoản hiện có, xác minh lại port trước khi start.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/start_product_qa.ps1 -Restart
.\.venv\Scripts\python.exe scripts/check_product_flows.py
.\.venv\Scripts\python.exe scripts/check_product_lifecycle.py
.\.venv\Scripts\python.exe scripts/check_trash_api.py
.\.venv\Scripts\python.exe scripts/check_revision_flow_api.py
.\.venv\Scripts\python.exe scripts/check_calculation_api.py
.\.venv\Scripts\python.exe scripts/check_account_api.py
.\.venv\Scripts\python.exe scripts/check_job_retry_api.py
```

`check_persistence_api.py --phase before` chụp trạng thái; chỉ restart đúng container QA vừa xác minh và stack QA, rồi `--phase after`. Không khởi tạo DB QA mới giữa hai phase. `check_archive_migration.py` tạo một DB tạm riêng trong container QA, kiểm up/down rồi xóa đúng DB đó; không chạy trên DSN khác localhost/sourcelens_test. Dùng `SOURCELENS_TEST_DATABASE_URL` từ runtime/test-db.env cho pytest; không dùng URL Supabase vào integration có mutation/recovery.


### Số liệu chốt và lỗi tìm thấy qua API

11 báo cáo HTTP hiện ghi 423 request: 103 nhóm qua, 4 nhóm thất bại. Các nhóm lỗi đều ở completion Gemini HTTP 503. Retry DOCX bổ sung có 4 bước qua, 1 lỗi provider; không đổi model hoặc thay bằng câu trả lời giả. Guest recovery có 3/3 nhóm qua, quota/compatibility có 4/4 nhóm qua. Báo cáo riêng: api-retry-docx-report.json, api-guest-recovery-report.json, api-guest-quota-report.json. Timeout guest trước sửa được giữ trong runtime/product-qa/history.

PATCH/DELETE thành công (17 mẫu): median 20,69 ms, p95/max 45,00 ms. GET chat (194 mẫu): median 23,14 ms, p95 32,32 ms, max 45,45 ms. POST nhận câu hỏi/enqueue (10 mẫu): median 64,70 ms, p95/max 128,11 ms. Chỉ là HTTP QA localhost, không phải thời gian paint UI hoặc Supabase.

Live guest test đã tái hiện self-deadlock: quota giữ user row trên connection A, metadata publication chờ cùng row trên connection B; pg_stat_activity xác nhận blocker là connection của chính upload. Sửa: preflight commit trước file/R2 I/O; transaction metadata kiểm lại quota của document mới dưới owner fence. Gate tính pending direct intents, loại intent của chính document khi publish, không charge lại document đã có. Hai publication cạnh tranh slot cuối chỉ một commit. Preflight thấy reservation đã hết quota trả 429 trước storage. Legacy upload PostgreSQL dùng chung _upload_into và UUID session thật.

Guest adoption chuyển cả archive owner/context, remap dự án mặc định và giữ chat có tài liệu đã archive. Test HTTP + R2 thật đã khôi phục đúng hash dưới account mới. Sau các sửa cuối: 797 backend / 256 frontend qua; browser, Supabase cutover, OCR/DePlot và độ ổn định provider vẫn chưa được nghiệm thu.
