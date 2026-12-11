# SourceLens

**Đọc báo cáo, hỏi đáp và kiểm tra từng căn cứ ngay trên tài liệu gốc.**

SourceLens là ứng dụng web hỗ trợ làm việc với báo cáo PDF, Word, Markdown và Excel. Người dùng tổ chức tài liệu theo dự án, đặt câu hỏi bằng tiếng Việt, mở nguồn trích dẫn và đối chiếu dữ liệu dùng trong câu trả lời. Luồng số liệu PDF có lịch sử chỉnh sửa và các phiên bản câu trả lời để truy vết thay đổi.

[Khởi động](#khởi-động-trên-máy) · [Kiến trúc](#kiến-trúc-và-lưu-trữ) · [Kiểm thử](#kiểm-thử) · [Tài liệu](#tài-liệu-dự-án)

## Chức năng

- **Không gian làm việc:** dự án với danh sách file phẳng, sắp xếp file trong dự án, quản lý tài liệu, tìm kiếm, đổi tên, lưu trữ và khôi phục từ thùng rác.
- **Trình đọc tài liệu:** xem PDF với phóng to, di chuyển trang và vùng đánh dấu; xem Word từ `.docx` gốc với bố cục giấy liên tục và zoom; đọc Markdown dạng artifact; xem Excel với kiểu ô, định dạng số, ô gộp và kích thước hàng/cột của workbook.
- **Hỏi đáp có nguồn:** câu trả lời có cấu trúc, trích dẫn mở tới vị trí tương ứng; theo dõi câu hỏi đang xử lý, dừng, thử lại và sửa câu hỏi.
- **Kiểm tra số liệu:** mở căn cứ, xem dữ liệu đầu vào và phép tính; sửa số liệu PDF trong phạm vi hội thoại, giữ giá trị gốc và lịch sử phiên bản.
- **Tài khoản và cá nhân hóa:** đăng ký, đăng nhập, quản lý phiên đăng nhập, hồ sơ và giao diện sáng/tối.
- **Xử lý nền:** upload, đọc tài liệu và trả lời dài chạy qua job; API và worker là hai tiến trình riêng trong cùng codebase.

### Định dạng hỗ trợ

| Định dạng | Cách đọc và hiển thị | Định vị nguồn |
|---|---|---|
| PDF | Văn bản, bảng; OCR khi có dependency tương ứng; đọc biểu đồ theo cấu hình | Trang và bounding box — khung tọa độ chuẩn hóa trên trang |
| DOCX | Bản xem original có style, bảng, đầu/chân trang và ngắt trang được renderer hỗ trợ | Khối nội dung, đoạn văn hoặc ô bảng |
| Markdown | Nội dung có heading, danh sách, bảng và khối mã | Đoạn nguồn, dòng và đường dẫn heading |
| XLSX | Sheet/range có style, number format, ô gộp, kích thước và hàng/cột ẩn | Sheet, địa chỉ ô và range |

Khả năng xem và dẫn nguồn đã có cho bốn định dạng. Tính toán, chỉnh sửa và cập nhật câu trả lời phụ thuộc trên Word/Markdown/Excel còn cần hoàn thiện; xem [giới hạn hiện tại](#giới-hạn-hiện-tại).

## Kiến trúc và lưu trữ

| Thành phần | Công nghệ | Trách nhiệm |
|---|---|---|
| Web | React, Vite, TanStack Query, PDF.js | Tổ chức tài liệu, trình đọc, chat, hiển thị nguồn và trạng thái thao tác |
| API | FastAPI, Pydantic | Xác thực, kiểm quyền, CRUD, cấp quyền upload/download, giao tiếp với worker |
| Worker | Python, hàng đợi PostgreSQL | Đọc tài liệu, chạy công cụ và provider AI, công bố kết quả job |
| Database | PostgreSQL; có thể dùng Supabase | Tài khoản, phiên đăng nhập, metadata, job, liên kết nguồn, revisions và lịch sử |
| Object storage | Cloudflare R2, giao thức S3 | File gốc và artifact nội dung đã trích xuất |
| Đọc và suy luận | Docling, DePlot/Gemini, adapter OpenRouter/Gemini | Đọc tài liệu/biểu đồ, hiểu câu hỏi và soạn câu trả lời theo cấu hình |

```mermaid
flowchart LR
    Web["Web · React"] --> API["API · FastAPI"]
    Web -. "Upload trực tiếp nếu bật" .-> R2["Cloudflare R2"]
    API <--> DB["PostgreSQL · metadata, revisions, jobs"]
    API <--> R2
    Worker["Worker · đọc tài liệu và trả lời"] <--> DB
    Worker <--> R2
    Worker --> Readers["Docling / công cụ đọc biểu đồ"]
    Worker --> AI["Provider AI"]
```

**Ranh giới dữ liệu:** PostgreSQL giữ dữ liệu nghiệp vụ và quan hệ; file nặng và artifact nguồn nằm trên R2. Database vẫn giữ các giá trị số, tham chiếu, căn cứ đã chọn và lịch sử cần thiết cho kiểm chứng. Đây không phải thiết kế chỉ lưu một URL cho mọi dữ liệu.

**Cache:** trình duyệt giữ một phần dữ liệu đã đọc để chuyển tài liệu nhanh hơn; API/worker có cache xử lý trên máy chạy dịch vụ. Cache không thay thế bản gốc trên R2. Dữ liệu gắn với tài khoản, tài liệu và phiên bản; thay đổi quyền hoặc phiên đăng nhập phải vô hiệu hóa dữ liệu liên quan.

**Tính nhất quán:** file gốc và kết quả trích xuất hoàn tất được giữ bất biến. Chỉnh sửa tạo revision — một bản ghi phiên bản mới. Job chỉ được công bố khi quyền truy cập, lease — quyền xử lý job có thời hạn — và phiên bản đầu vào còn hợp lệ. Phép tính được thực hiện bằng chương trình, không lấy kết quả số do mô hình tự suy diễn.

Thiết kế chi tiết: [kiến trúc](docs/architecture.md), [lưu trữ thực tế](docs/storage-and-data-runtime.md), [luồng xử lý](docs/processing-flows.md).

## Cấu trúc repository

```text
TTNM/
├── apps/web/                    # React, component và integration test giao diện
│   └── src/
│       ├── app/                 # Khởi tạo ứng dụng và shell
│       ├── features/            # Workspace, tài liệu, reader, chat, evidence...
│       └── shared/              # API client, UI, hooks và tiện ích dùng chung
├── services/backend/
│   ├── src/report_qa/           # API, application, domain, infrastructure, worker
│   ├── migrations/             # Alembic migrations
│   └── tests/                  # Unit, contract và integration test backend
├── contracts/                  # Schema/hợp đồng dữ liệu có version
├── infra/                      # Docker Compose, image, proxy và cấu hình hạ tầng
├── scripts/                    # Khởi động, migration, kiểm thử và vận hành
├── tests/                      # Reference flow và fixture dùng chung
├── datasets/                   # Dữ liệu và schema phục vụ đánh giá
├── docs/                       # Thiết kế, ADR, kế hoạch và handout
├── design.md                   # Thiết kế giao diện và tiêu chí nghiệm thu
├── pyproject.toml              # Dependency và cấu hình Python
└── .env.example                # Mẫu cấu hình; không chứa credential thật
```

## Khởi động trên máy

### 1. Chuẩn bị

- Git, **Python 3.12** và **Node.js 22.12 trở lên** tương thích với engine trong lockfile frontend.
- Một PostgreSQL đã cấu hình và bucket Cloudflare R2 nếu chạy luồng lưu trữ bền vững.
- API key và model được tài khoản provider cho phép sử dụng để hỏi đáp AI thật.
- Docker chỉ cần cho kiểm thử PostgreSQL tách biệt hoặc triển khai bằng Compose.
- Đọc tài liệu scan cần OCR; cấu hình Tesseract và ngôn ngữ tiếng Việt theo [hướng dẫn cài đặt](docs/SETUP.md).

Checkout nhánh hoặc commit cần chạy trước khi cài dependency. Các lệnh dưới đây thực hiện tại thư mục gốc repository, trừ khi có ghi khác.

### 2. Cài dependency

**Windows · PowerShell**

```powershell
git clone https://github.com/congvn66/TTNM.git
cd TTNM
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,postgres,object-storage,pdf-extraction,docling-deplot]"
npm.cmd ci --prefix apps/web
Copy-Item .env.example .env
```

**Linux / macOS**

```bash
git clone https://github.com/congvn66/TTNM.git
cd TTNM
python3.12 -m venv .venv
.venv/bin/python -m pip install -e ".[dev,postgres,object-storage,pdf-extraction,docling-deplot]"
npm ci --prefix apps/web
cp .env.example .env
```

Nhóm dependency `docling-deplot` cài cả thư viện mô hình; lần sử dụng đầu có thể cần tải thêm model. Thời gian tải/khởi tạo model khác với thời gian trả lời thông thường. API và worker cần dùng cùng môi trường Python và cấu hình.

### 3. Cấu hình `.env`

`.env.example` chứa nhiều lựa chọn phát triển, trong đó có chế độ JSON/offline. Để chạy tài khoản, job và dữ liệu bền vững, sửa các khóa tương ứng trong `.env` theo mẫu dưới đây. Thay toàn bộ placeholder bằng thông tin môi trường của bạn.

```dotenv
# PostgreSQL / Supabase
PERSISTENCE_BACKEND=postgres
DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/postgres?sslmode=require

# Cloudflare R2
STORAGE_BACKEND=r2
R2_ENDPOINT=https://ACCOUNT_ID.r2.cloudflarestorage.com
R2_BUCKET=your-bucket
R2_ACCESS_KEY_ID=your-access-key
R2_SECRET_ACCESS_KEY=your-secret-key
R2_REGION=auto

# Tài khoản và job; false cho cookie trên localhost HTTP
AUTH_REQUIRED=true
AUTH_COOKIE_SECURE=false
AUTH_EXPOSE_RESET_TOKEN=false
ASYNC_ANSWER_JOBS=true

# Ví dụ dùng OpenRouter; model-id phải thuộc tài khoản đang dùng
REPORT_QA_AI_MODE=openrouter
REPORT_QA_PLANNER_MODE=openrouter
REPORT_QA_ASSISTANT_MODE=tools
OPENROUTER_API_KEY=your-api-key
OPENROUTER_MODEL=your-model-id
REPORT_QA_AI_TIMEOUT_SECONDS=60
REPORT_QA_AI_RETRIES=1

# Đọc tài liệu
PDF_EXTRACTION_BACKEND=docling
CHART_READER_BACKEND=deplot

# Bật sau khi thiết lập CORS cho bucket
DIRECT_UPLOAD_ENABLED=false
```

- `DATABASE_URL` là chuỗi kết nối PostgreSQL, khác với URL dashboard/API của Supabase. Mật khẩu có ký tự đặc biệt phải được mã hóa theo URL; không giữ dấu `[]` của placeholder.
- Có thể dùng Gemini thay OpenRouter bằng cấu hình provider tương ứng trong [.env.example](.env.example). Provider soạn câu trả lời và công cụ đọc biểu đồ là hai lựa chọn riêng.
- Khi `DIRECT_UPLOAD_ENABLED=true`, trình duyệt dùng **presigned URL** — URL ký sẵn có thời hạn — để tải thẳng lên R2. Cần CORS của bucket cho đúng origin frontend, phương thức và header; xem [thiết lập R2](docs/cloudflare-r2-setup.md).
- Trên HTTPS, bật `AUTH_COOKIE_SECURE=true` và đặt `WEB_ORIGINS` đúng địa chỉ web. Không đưa key storage/provider hay chuỗi kết nối database vào biến `VITE_*` hoặc mã frontend.
- Không commit `.env`, token, backup hoặc dữ liệu tài liệu người dùng.

### 4. Khởi tạo database

Với **database mới, chưa có dữ liệu**:

```powershell
.\scripts\migrate.ps1
```

Linux/macOS: `bash scripts/migrate.sh`.

Head migration hiện tại là **0023**. Với database đã có dữ liệu, cần xác định revision hiện tại, backup và kiểm tra artifact nguồn trước khi nâng cấp; các migration thu gọn dữ liệu có quy trình riêng. Đọc [cutover và backfill](docs/PLAN/27-verified-cutover-and-source-backfill.md) trước khi chạy trên database dùng chung. Đổi nhánh Git không tự áp dụng migration.

### 5. Chạy ba tiến trình

Mở ba terminal tại thư mục gốc, mỗi terminal chạy một lệnh:

| Terminal | Windows · PowerShell | Linux / macOS |
|---|---|---|
| API | `.\scripts\start_backend.ps1` | `bash scripts/start_backend.sh` |
| Worker | `.\scripts\start_worker.ps1` | `bash scripts/start_worker.sh` |
| Frontend | `.\scripts\start_frontend.ps1` | `bash scripts/start_frontend.sh` |

| Địa chỉ | Mục đích |
|---|---|
| [127.0.0.1:4173](http://127.0.0.1:4173) | Ứng dụng web |
| [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | OpenAPI/Swagger của backend |
| [127.0.0.1:8000/health](http://127.0.0.1:8000/health) | Kiểm tra API |
| [127.0.0.1:8000/health/ready](http://127.0.0.1:8000/health/ready) | Kiểm tra readiness của dịch vụ |

API chạy được không đồng nghĩa worker đã chạy. Trong chế độ PostgreSQL, upload tạo job xử lý tài liệu; với cấu hình trên, câu hỏi cũng chạy qua job. Thiếu worker thì tác vụ có thể nằm chờ dù web vẫn mở bình thường.

### 6. Kiểm tra luồng đầu tiên

1. Đăng ký/đăng nhập và tạo một dự án.
2. Tải tài liệu từ dự án; kiểm tra file gốc mở được và trạng thái xử lý được cập nhật.
3. Đặt câu hỏi; kiểm tra thứ tự hội thoại, trạng thái chờ và kết quả hoặc thông báo lỗi.
4. Bấm trích dẫn để mở đúng trang, đoạn văn hoặc ô dữ liệu.
5. Với số liệu PDF được hỗ trợ, sửa một giá trị và kiểm tra lịch sử cùng phiên bản câu trả lời liên quan.
6. Đổi tên, lưu trữ và khôi phục tài liệu; tải lại trang để kiểm tra trạng thái đã lưu.

## Kiểm thử

Chạy từ thư mục gốc trên Windows; Linux/macOS thay `.\.venv\Scripts\python.exe` bằng `.venv/bin/python` và `npm.cmd` bằng `npm`.

```powershell
# Frontend: component/integration test và build
npm.cmd test --prefix apps/web
npm.cmd run build --prefix apps/web

# Backend: unit và contract test
.\.venv\Scripts\python.exe scripts/run_backend_skeleton_tests.py

# Migration và ba nhóm integration PostgreSQL trên database Docker tạm
.\.venv\Scripts\python.exe scripts/test_postgres_isolated.py

# Reference flow, schema và tính nhất quán tài liệu/fixture
.\.venv\Scripts\python.exe scripts/run_flow_tests.py
```

Script PostgreSQL tách biệt tạo container riêng, dùng cổng localhost ngẫu nhiên và dọn container khi xong; không dùng Supabase thật. Reference flow sinh lại fixture trong `tests/mock_data/`; kiểm tra diff trước khi commit.

Để chạy toàn bộ backend có DB, dùng `pytest services/backend/tests` với `SOURCELENS_TEST_DATABASE_URL` trỏ tới **database kiểm thử riêng**. Test provider/storage live chỉ chạy khi có cấu hình và bật opt-in; không suy ra live hoạt động chỉ từ test dùng mock.

**Lượt kiểm chứng đóng gói ngày 09/12/2026:**

| Phạm vi | Kết quả ghi nhận |
|---|---|
| Frontend | 53 file, **411 test qua**; build qua |
| Backend đầy đủ trên PostgreSQL 16 tách biệt | **905 test qua, 6 bỏ qua** |
| Reference flow | **13 test qua**, kiểm tra **147 liên kết** |

Lượt cập nhật reader ngày 11/12: 59 file / **440 test frontend qua**, build qua; unit/contract backend 756 qua/4 bỏ qua; reference flow 13 qua/150 liên kết. Có test Word bằng renderer thật và HTTP trên dữ liệu mẫu; [Plan 29](docs/PLAN/29-flat-projects-and-native-readers.md) ghi rõ phạm vi và các gate browser còn mở.

Đây là snapshot kiểm thử của nhánh, không phải cam kết mọi môi trường đều đã được nghiệm thu. Sáu test bỏ qua và các tiêu chí browser còn mở được ghi rõ tại [Plan 28, mục 15](docs/PLAN/28-latency-conversation-and-interaction.md#15-kiểm-tra-trước-đóng-gói-pr-ngày-09122026). Các bằng chứng Supabase/R2 live được ghi riêng trong [Plan 27](docs/PLAN/27-verified-cutover-and-source-backfill.md).

## Triển khai

Repository có [Docker Compose cho server](infra/compose/prod.yml), API, hai worker chuyên biệt và Caddy phục vụ HTTPS/web. Môi trường cloud dùng [.env.production.example](.env.production.example); phương án máy cá nhân có [.env.home.example](.env.home.example) và cấu hình Compose riêng.

Làm theo [hướng dẫn triển khai](docs/DEPLOY.md), kiểm tra cấu hình, migration và backup trước khi chạy. `scripts/deploy.sh` fetch và checkout Git ref được chọn, build image và chạy migration; cần chỉ rõ ref nếu không muốn dùng mặc định `origin/main`.

## Xử lý sự cố

| Hiện tượng | Kiểm tra trước |
|---|---|
| Web báo không kết nối được | Terminal API, `/health`, cổng 8000, URL API và origin web |
| Tác vụ chờ lâu, không có kết quả | Terminal worker, job/lease trong PostgreSQL, log provider và model đang khởi tạo |
| PDF lỗi 401 | Phiên đăng nhập/cookie, origin và quyền sở hữu tài liệu; không công khai bucket để né kiểm quyền |
| Upload trực tiếp bị chặn | CORS R2, thời hạn presigned URL, header và cấu hình `DIRECT_UPLOAD_ENABLED` |
| Đăng nhập lỗi hoặc schema không tương thích | `PERSISTENCE_BACKEND=postgres`, kết nối và revision database |
| Cổng 4173 đã được dùng | Kiểm tra tiến trình frontend đang chạy; tránh bật thêm một Vite trùng cổng |

Log API/worker có trace ID và timing để nối request với job/provider; xem [observability](docs/data-flow-observability.md). Khi báo lỗi, cung cấp thời điểm, thao tác, mã lỗi và trace ID; không gửi token hoặc nội dung tài liệu riêng.

## Giới hạn hiện tại

- Revision graph và calculator cho dữ liệu native Word/Markdown/Excel chưa hoàn chỉnh như luồng số liệu PDF.
- Trình đọc Word dùng tệp gốc và giữ formatting được docx-preview hỗ trợ; chưa bảo đảm giống từng điểm ảnh của Microsoft Word. Font/layout phức tạp, SmartArt và tự phân trang cần kiểm thử thêm. Excel chưa dựng đầy đủ conditional formatting, gradient, ảnh và biểu đồ nhúng. [Chi tiết và bằng chứng](docs/PLAN/29-flat-projects-and-native-readers.md).
- Excel đọc dữ liệu/cached formula có sẵn; không chạy macro hoặc thay thế bộ máy tính lại công thức của Excel. Không hỗ trợ `.doc`/`.xls` cũ.
- Chất lượng đọc biểu đồ phụ thuộc adapter, model và hình ảnh nguồn; chi phí, latency và lỗi provider cần theo dõi riêng.
- Context hội thoại và độ mới của tóm tắt sau chỉnh sửa/re-extraction còn việc cần hoàn thiện.
- Nghiệm thu browser đa thiết bị, lịch sử dài và latency chuyển file chưa đầy đủ. Main bundle còn cảnh báo kích thước khoảng 563 kB trước gzip ở lượt build được ghi nhận.

Các điểm trên có kế hoạch và tiêu chí kiểm chứng trong [Plan 24](docs/PLAN/24-merge-and-product-completion.md) và [Plan 28](docs/PLAN/28-latency-conversation-and-interaction.md).

## Tài liệu dự án

| Tài liệu | Nội dung |
|---|---|
| [Mục lục thiết kế](docs/README.md) | Yêu cầu, quyết định và bản đồ tài liệu |
| [Cài đặt](docs/SETUP.md) / [Triển khai](docs/DEPLOY.md) | Chạy trên máy và cấu hình server |
| [Thiết kế giao diện](design.md) | Scene, thành phần, tương tác và tiêu chí nghiệm thu |
| [Kiến trúc](docs/architecture.md) / [Luồng xử lý](docs/processing-flows.md) | Ranh giới thành phần, request, job và transaction |
| [Data model](docs/data-model.md) / [Storage runtime](docs/storage-and-data-runtime.md) | Schema, revisions, PostgreSQL/R2 và vòng đời dữ liệu |
| [API contract](docs/api-contract.md) / [Contracts](contracts/) | Endpoint và schema giao tiếp |
| [Đa định dạng](docs/multi-format-design.md) | Reader, locator và luồng PDF/Word/Markdown/Excel |
| [Multi-user](docs/multi-user-session-token-cache-config.md) | Auth, session, cách ly dữ liệu và cache |
| [Handout](docs/HANDOUT/README.md) | Hướng dẫn bàn giao và phần tích hợp |
| [Bằng chứng cutover](docs/PLAN/27-verified-cutover-and-source-backfill.md) / [Kiểm chứng UI và latency](docs/PLAN/28-latency-conversation-and-interaction.md) | Kết quả thực tế, giới hạn và bước tiếp theo |

## Đóng góp

Tạo nhánh riêng, giữ thay đổi theo từng mục đích và gửi PR về nhánh đích đã thống nhất. Thay đổi schema cần migration; thay đổi API/luồng nghiệp vụ cần cập nhật hợp đồng, tài liệu và test liên quan. Mô tả PR ghi rõ hành vi thay đổi, lệnh kiểm thử đã chạy và giới hạn còn lại. Giữ credential, tài liệu riêng, model cache, runtime và build output ngoài Git.
