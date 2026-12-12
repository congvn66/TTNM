# ADR 0003 — Stack local đầy đủ qua một launcher

- Ngày: 12/12/2026
- Trạng thái: chấp nhận theo yêu cầu chạy local trên main

## Quyết định

`python start.py` là entrypoint local chính. PostgreSQL 16 chạy bằng Docker, database bind ở loopback; file gốc/artifact lưu tại `runtime/local`. API, worker supervisor và Vite chạy trên máy, do launcher giám sát. Auth, ownership, revisions và durable jobs vẫn dùng cùng các store PostgreSQL của ứng dụng.

Không dùng JSON làm đường chạy mặc định của launcher. Không sao chép hay migrate dữ liệu Supabase về máy tự động. Launcher không sử dụng DATABASE_URL/R2 trong `.env`; chỉ kế thừa cấu hình provider để tương thích với key đã có. `.env.local` là file cấu hình local công khai tên biến, được Git bỏ qua; mật khẩu DB được sinh riêng trong runtime và tái sử dụng với volume.

Schema được cập nhật bằng Alembic trước khi khởi động API/worker. Readiness đòi schema hiện hành, heartbeat của lane trả lời/đọc tài liệu và frontend HTTP 200. Một instance lock ngăn hai launcher cùng sở hữu stack. Dừng app chỉ dừng các process do launcher tạo; database volume và file được giữ lại.

Frontend gọi API cùng origin qua Vite proxy. API base được chuẩn hóa thành URL tuyệt đối để trình đọc PDF/Word có thể resolve đường dẫn file. Citation native có source_region_id vẫn được mở khi quote đã chuyển khỏi payload DB về artifact; frontend không đòi bản sao quote để hiển thị nút nguồn.

## Hệ quả

- Người chạy không cần tài khoản Supabase/R2 để dùng tài khoản, CRUD, file, chat và lịch sử ở local.
- AI thật vẫn dùng provider/key đã chọn; tùy chọn `--offline` giữ tài khoản/jobs nhưng không gọi provider AI.
- Docker Desktop phải sẵn sàng; file local và DB volume cần được backup cùng nhau.
- Triển khai cloud tiếp tục dùng adapter/cấu hình khác; thay đổi không rewrite dữ liệu hay schema cloud.

## Kiểm chứng

Smoke local đã tạo tài khoản, đổi tên dự án/tài liệu, upload/readback bốn định dạng, kiểm truy cập khác owner, cập nhật preferences và archive/restore. Gemini trả câu có nguồn. Sau restart container PostgreSQL và app, tài khoản, câu trả lời, preferences và bốn SHA-256 file vẫn khớp.

Chi tiết lệnh và vận hành: [local-development.md](../local-development.md).
