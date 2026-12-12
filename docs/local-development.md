# Chạy SourceLens trên máy cá nhân

## Khởi động

Yêu cầu Python 3.12+, Node.js 22.12+ và Docker Desktop chạy Linux containers.

```bash
python start.py
```

Lần đầu, launcher tạo `.venv`, cài Python/npm dependency, tạo `.env.local` nếu chưa có, khởi tạo PostgreSQL và chạy Alembic. Các lần tiếp theo tái sử dụng dependency, database và file đã lưu. Web mở ở `http://127.0.0.1:4173`.

`python start.py stop` yêu cầu supervisor dừng các process do chính nó tạo. Ctrl+C thực hiện cùng quy trình. Lệnh dừng không xóa file, schema hoặc volume. PostgreSQL tiếp tục chạy trong Docker để giữ dữ liệu và giảm thời gian khởi động lại.

## Cấu hình

`.env.local` chứa key/model và các cổng local. Launcher chỉ đọc cấu hình AI từ `.env` cũ để giữ tương thích; không lấy DATABASE_URL, R2 credential hoặc auth setting từ file đó. Giá trị AI khác rỗng trong `.env.local` ghi đè `.env`; biến môi trường export có ưu tiên cuối cùng cho key/model/port. DATABASE_URL và storage luôn được launcher đặt về local.

- PostgreSQL: `127.0.0.1:5433/sourcelens`, user `sourcelens`.
- Mật khẩu: ngẫu nhiên, sinh một lần trong `runtime/local/database.env`.
- Volume: `sourcelens-local_postgres-data`.
- Binary và artifact: `runtime/local/uploads/` và `runtime/local/extracted/`.
- Log: `runtime/local/logs/api.log`, `worker.log`, `web.log`; đồng thời hiện ở terminal chạy launcher.
- `.env` Supabase/R2 hiện có không bị sửa; dữ liệu cloud không được migrate hay chép về tự động.

Không xóa `runtime/local/database.env` khi vẫn giữ volume PostgreSQL: PostgreSQL đã khởi tạo không đổi password chỉ vì biến môi trường thay đổi. Khi chuyển máy, sao lưu database bằng `pg_dump`, file gốc/artifact và cấu hình local tương ứng.

Đổi cổng bằng LOCAL_DATABASE_PORT, LOCAL_API_PORT, LOCAL_WEB_PORT. Chỉ bind loopback; không dùng cấu hình này để mở cổng public. Vite proxy `/api` và `/health` tới API local theo VITE_BACKEND_TARGET; cookie được dùng cùng origin web.

## Hỏi đáp và công cụ đọc

Gemini hoặc OpenRouter dùng key trong `.env.local`. Model mặc định Gemini là `gemini-3.5-flash-lite`; model có thể đổi bằng GEMINI_MODEL hoặc OPENROUTER_MODEL. Không có key, app vẫn quản lý tài khoản, tài liệu và hội thoại, nhưng muốn hỏi đáp AI cần cấu hình provider.

PDF dùng bộ đọc được cấu hình; máy mới mặc định bộ đọc nhẹ. `python start.py --with-readers` cài Docling/DePlot và chọn chúng cho lần chạy đó. Muốn giữ lựa chọn, đặt PDF_EXTRACTION_BACKEND=docling và CHART_READER_BACKEND=deplot trong `.env.local`. Docling/DePlot tải model ở lần đầu; OCR tiếng Việt cần Tesseract và `vie`. `--offline` bỏ toàn bộ API key khỏi các process con, dùng bộ trả lời cục bộ, vẫn giữ tài khoản và queue PostgreSQL.

API và worker là process riêng. Worker supervisor tạo một lane trả lời và một lane đọc tài liệu. Launcher chỉ báo ready sau khi API kết nối được schema hiện tại, hai lane đã ghi heartbeat và frontend trả HTTP 200. Migration chạy trước khi khởi động các process nghiệp vụ.

## Kiểm thử local

Cài nhóm test nếu cần:

```bash
.venv/Scripts/python.exe -m pip install -e ".[dev,postgres,pdf-extraction]"
.venv/Scripts/python.exe scripts/check_local_app.py
```

Script tạo tài khoản thử và bốn file giả lập trên app local, kiểm CRUD, preferences, quyền owner, tải byte gốc, đọc nguồn, gọi AI và archive/restore. Kết quả lưu ở `runtime/local/smoke-report.json`; credential tài khoản thử nằm trong `runtime/local/smoke-account.json`, không được commit.

Chạy `--skip-ai` để kiểm các chức năng không gọi provider, hoặc `--ask` để kiểm lại AI với tài khoản thử đang có. Lỗi provider không được đổi thành kết quả giả thành công.

Kiểm persistence:

1. Chạy smoke test trước restart.
2. `python start.py stop`.
3. Khởi động lại app; có thể restart container PostgreSQL local để kiểm volume.
4. `.venv/Scripts/python.exe scripts/check_local_app.py --verify`.

Lệnh verify đăng nhập lại, kiểm tên hồ sơ, theme, bốn tài liệu đã đọc, câu trả lời đã lưu và SHA-256 của từng file gốc. Không áp dụng lên Supabase/R2.

Trên Linux/macOS dùng `.venv/bin/python`.

## Xử lý lỗi khởi động

| Hiện tượng | Cách xử lý |
|---|---|
| Docker engine chưa chạy | Mở Docker Desktop, chờ engine ready rồi chạy lại |
| Port đang dùng | Dừng app cũ hoặc đổi LOCAL_API_PORT/LOCAL_WEB_PORT; launcher không tự giết process lạ |
| `EPERM` khi npm cài dependency | Dừng Vite/test runner đang dùng cùng node_modules rồi chạy lại |
| Database auth failed | Kiểm file runtime/local/database.env đúng với volume hiện có; không xóa volume để sửa lỗi |
| HTTP 503 từ AI | Xem provider code trong worker.log; thử lại hoặc chọn model khác được key cho phép |
| Không đọc được scan | Kiểm Tesseract/ngôn ngữ và bộ đọc đã chọn; không chỉ kiểm package Python |
| Upload giữ ở trạng thái xử lý | Kiểm heartbeat worker và lỗi extract_document trong worker.log |

## Bản thay đổi 12/12/2026

Main local được cập nhật từ origin/deploy/live tại c58f285 bằng fast-forward. Nhánh backup/main-before-local-20261212 giữ ref main trước khi cập nhật. Không rewrite origin/main.

Launcher local không chuyển về JSON, không tắt auth và không bỏ queue. Supabase/R2 vẫn là adapter triển khai khác trong code; đường chạy `start.py` dùng PostgreSQL và file trên máy.

## Kết quả kiểm chứng 12/12/2026

| Phạm vi | Kết quả |
|---|---|
| Backend unit/contract/session API | 896 passed, 3 skipped |
| Frontend | 447 passed, 60 file; production build qua |
| Reference flow | 13 passed |
| Backend skeleton | 831 passed, 3 skipped |
| Local CRUD/auth/storage | 39 request qua; bốn tài liệu ready và byte gốc khớp |
| Gemini qua durable queue | Câu trả lời hoàn tất khoảng 3,2 giây; 3 citation đã xác minh |
| Restart PostgreSQL và app | Đăng nhập, tên hồ sơ, theme, hội thoại, bốn file/hash giữ nguyên |
| Chrome thật | Login; mở PDF/Word/Markdown/Excel; mở citation tới ô 150 trong Markdown |

Một lần gọi model trả 503 do provider quá tải; lượt kiểm lại thành công. Đây là kết quả mẫu local, không phải cam kết latency. Build còn cảnh báo chunk lớn hơn 500 kB. Ba skip backend liên quan fixture scan ngoài repo, Tesseract binary chưa có và memory isolation Windows đã hoãn.

Hai lỗi UI được tìm và sửa trong lượt kiểm: API base rỗng làm new URL của PDF/Word lỗi khi dùng proxy; citation native không có quote trong payload bị ẩn dù có source_region_id. Cả hai có regression test.
