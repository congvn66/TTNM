# Chạy và kiểm thử: chọn đúng profile

## A. Local không key, không database cloud

Cài Python 3.12 và Node theo engine trong `apps/web/package-lock.json`. Từ root repo:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,postgres,object-storage]"
npm.cmd ci --prefix apps/web
```

API hiện có router import thư viện DB/cloud nên nhóm postgres và object-storage vẫn cần cài. Cài thư viện không đồng nghĩa cần tài khoản hoặc sẽ kết nối cloud trong profile offline.

Terminal API:

```powershell
.\.venv\Scripts\python.exe scripts/start_local_demo.py api
```

Terminal frontend:

```powershell
.\.venv\Scripts\python.exe scripts/start_local_demo.py web
```

Mở http://127.0.0.1:4173. Dừng bằng Ctrl+C tại từng terminal. Linux/macOS dùng `.venv/bin/python` và npm không có hậu tố .cmd. Launcher không đọc/ghi `.env`, dùng loopback 8000/4173, không bật reload và không tự kill process đang chiếm cổng.

Runtime riêng: `runtime/local-demo/sessions.json`, `sessions/`, `uploads/`, `extracted/`, `number-state/`. Dữ liệu local còn sau restart trên cùng máy nếu giữ thư mục. Đây không phải lưu trữ multi-user cloud; xóa runtime sẽ mất dữ liệu demo. Chỉ dùng với dữ liệu giả lập.

`PERSISTENCE_BACKEND=json`, `STORAGE_BACKEND=local`, `AUTH_REQUIRED=false`, `ASYNC_ANSWER_JOBS=false`, `REPORT_QA_AI_MODE=deterministic`, `REPORT_QA_PLANNER_MODE=none`, `PDF_EXTRACTION_BACKEND=legacy`, `CHART_READER_BACKEND=vector`. Key để trống là cố ý trong profile này; không có LLM thật. PDF lookup có thể trả excerpt hoặc unsupported; Word/MD/XLSX hỏi đáp thật cần provider. Không nhận login/jobs/Supabase/R2 đã được test bằng offline.

## B. Tích hợp thật: PostgreSQL + R2 + AI

1. Tạo project Supabase hoặc PostgreSQL riêng. Copy connection string từ Connect, dùng password thật đã URL-encode, bỏ dấu ngoặc placeholder. Với mạng IPv4, kiểm session pooler; không tự ghép host/username. Direct IPv6 hoặc session pooler theo hướng dẫn chính thức. Không dùng URL dashboard làm DATABASE_URL.
2. Tạo bucket R2 private. Tạo credential S3 giới hạn bucket cần dùng, lấy endpoint/account, access key ID, secret. R2 không phải database và không bắt buộc public bucket.
3. Copy `.env.example` sang `.env`, chỉnh PERSISTENCE_BACKEND=postgres, STORAGE_BACKEND=r2, AUTH_REQUIRED=true, AUTH_COOKIE_SECURE=false cho HTTP loopback, ASYNC_ANSWER_JOBS=true. Điền DATABASE_URL và các R2_* đúng tên trong mẫu. Không đưa key vào VITE_*.
4. Cài `pip install -e ".[dev,postgres,object-storage,pdf-extraction,docling-deplot]"`. Docling/DePlot cần model và tài nguyên; Tesseract/tiếng Việt cho OCR theo docs/SETUP.md. Chưa cài thì readiness báo thiếu, không giả là đọc scan được.
5. Chọn provider `REPORT_QA_AI_MODE=openrouter`, `REPORT_QA_PLANNER_MODE=openrouter`, `REPORT_QA_ASSISTANT_MODE=tools`; điền OPENROUTER_API_KEY và OPENROUTER_MODEL hợp lệ. Hoặc Gemini với GEMINI_API_KEY/GEMINI_MODEL và mode gemini. Model câu trả lời khác lựa chọn CHART_READER_BACKEND=deplot hoặc gemini. Không khẳng định một model miễn phí/luôn khả dụng.
6. Trên database mới chưa có dữ liệu chạy scripts/migrate.ps1 hoặc migrate.sh. DB có dữ liệu: backup, xem revision/cutover trước, không chạy compact/backfill tùy tiện. Head schema hiện 0023.
7. Mở API, worker và web bằng scripts/start_backend.ps1, start_worker.ps1, start_frontend.ps1. Ba tiến trình cần cùng config. Worker không chạy chỉ vì uvicorn đã chạy.
8. Kiểm /health và /health/ready; gọi smoke checks theo docs, sau đó register/login, upload mock, hỏi, mở nguồn, đổi tên, lưu trữ/khôi phục và reload/restart. Quyền khác owner phải bị từ chối.
9. Nếu direct upload bật, CORS R2 phải có origin đúng frontend, GET/PUT/HEAD và header phù hợp (Content-Type, Range/checksum theo request thực). CORS không cấp quyền đọc object thay auth. Signed URL có hạn, không lưu như URL public vĩnh viễn.

## C. Khi thiếu cấu hình

- Không dùng `PERSISTENCE_BACKEND=none` hay `STORAGE_BACKEND=none`: giá trị hợp lệ lần lượt json/postgres và local/r2. Muốn không dùng cloud hãy chọn launcher local, không đặt none tùy ý.
- Chọn postgres/r2 nhưng credential sai: phải báo lỗi, không âm thầm ghi JSON/local thay cho cloud.
- Port in use: xác định process hoặc dừng terminal cũ, không mở thêm server rồi nghĩ code đã đổi.
- PDF 401: kiểm cookie/token/origin và quyền owner. Đừng mở public bucket để chữa lỗi auth.
- Model timeout/429/503: giữ câu hỏi, ghi trace, retry có giới hạn; không lặp đáp án cũ hoặc tự thay bằng câu “AI” giả.

Nguồn: https://supabase.com/docs/guides/database/connecting-to-postgres và https://developers.cloudflare.com/r2/buckets/cors/ . Chi tiết dự án: README.md, docs/SETUP.md, docs/cloudflare-r2-setup.md.


## D. PostgreSQL local bằng Docker (tùy chọn)

Không cần Supabase khi chọn PostgreSQL trên máy. Ví dụ cho database demo mới, không phải DB dùng chung:

```powershell
docker run --name sourcelens-demo-pg -e POSTGRES_USER=sourcelens -e POSTGRES_PASSWORD=change-this-demo-password -e POSTGRES_DB=sourcelens -p 127.0.0.1:5432:5432 -v sourcelens-demo-pg:/var/lib/postgresql/data -d postgres:16-alpine
```

DATABASE_URL tương ứng: `postgresql://sourcelens:change-this-demo-password@127.0.0.1:5432/sourcelens` (chỉ ví dụ localhost). Dùng volume `sourcelens-demo-pg` để dữ liệu còn sau khi dừng container. Đừng xóa volume nếu cần giữ dữ liệu. Uvicorn chạy API, không khởi tạo server PostgreSQL. Database mới vẫn cần migrate bằng script của repo.

## E. File cấu hình mẫu và cách kiểm tra cloud

- `cloud.env.example`: tên biến chính xác, chỉ placeholder. Chọn một provider thật; không dùng chuỗi placeholder làm key/model.
- Supabase: Dashboard → project → Connect → copy đúng host/user/port và mode. Session pooler dùng username khác direct; copy nguyên mẫu rồi thay password đã URL-encode, không giữ `[]`.
- R2: Dashboard → R2 → tạo bucket private → quản lý API token/credential S3 cho bucket đó. Điền endpoint, bucket, access key ID, secret riêng. Không biến bucket thành public để sửa lỗi 401.
- CORS: Dashboard → bucket → Settings → CORS, dùng `r2-cors.example.json` và sửa origin theo web thực. Có CORS không đồng nghĩa người dùng được cấp quyền; URL ký và owner check vẫn quyết định truy cập.
- Khi public qua HTTPS: AUTH_COOKIE_SECURE=true, WEB_ORIGINS đúng hostname HTTPS, không dùng cấu hình loopback HTTP làm cấu hình public.
- Từ root repo, `python scripts/check_integrations.py --help`, `python scripts/check_postgres.py --help`, `python scripts/check_r2.py --help` để xem chế độ kiểm hiện có trước khi gọi live. Không tự bật phép thử ghi/xóa trên dữ liệu thật.
- Xác minh persistence: tạo tài khoản/mock thuộc tài khoản thử riêng, thêm/đổi tên/lưu trữ/khôi phục, reload rồi restart API+worker. Kiểm metadata qua API/DB owner-scoped và object/hash qua R2; UI toast chưa đủ chứng minh dữ liệu đã lưu.

Máy cá nhân có thể chạy API/worker để demo, nhưng web không hoạt động khi máy tắt. Dữ liệu trong Supabase/R2 vẫn bền nếu dịch vụ và tài khoản còn hoạt động; chúng không tự giữ API của máy luôn online. Khả năng chịu tải cần đo riêng, không lấy demo một người làm bằng chứng multi-user.
