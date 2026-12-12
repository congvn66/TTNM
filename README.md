<div align="center">

<img src="apps/web/public/assets/brand/sourcelens-mark.svg" width="64" alt="SourceLens" />

# SourceLens

### Đọc tài liệu. Đặt câu hỏi. Kiểm chứng tại nguồn.

Không gian làm việc với báo cáo PDF, Word, Markdown và Excel — kết hợp trình đọc tài liệu, trợ lý AI và trích dẫn có thể kiểm tra.

[Bắt đầu](#bắt-đầu) · [Tính năng](#tính-năng) · [Cấu hình](#cấu-hình) · [Phát triển](#phát-triển)

</div>

![Không gian làm việc SourceLens](docs/images/workspace.png)

## Tính năng

- **Quản lý tài liệu:** tổ chức theo dự án, tìm kiếm, đổi tên, ghim, sắp xếp, lưu trữ và khôi phục.
- **Trình đọc đa định dạng:** PDF có zoom và điều hướng trang; Word giữ bố cục; Markdown hiển thị nội dung có cấu trúc; Excel giữ sheet, bảng và định dạng ô.
- **Hỏi đáp với AI:** hội thoại theo tài liệu, câu trả lời có tiêu đề, danh sách, bảng và trích dẫn.
- **Kiểm chứng số liệu:** mở vị trí nguồn, xem dữ liệu đầu vào, chỉnh sửa căn cứ PDF và theo dõi lịch sử thay đổi.
- **Tương tác liên tục:** tài liệu và chat nằm cạnh nhau; hỗ trợ dừng, sửa câu hỏi và thử lại.
- **Tài khoản cá nhân:** đăng ký, đăng nhập, quản lý hồ sơ, phiên đăng nhập và giao diện sáng/tối.

## Bắt đầu

**Yêu cầu:** Python 3.12+, Node.js 22.12+ và Docker Desktop đang chạy.

```bash
git clone https://github.com/congvn66/TTNM.git
cd TTNM
python start.py
```

Launcher cài dependency khi cần, khởi tạo PostgreSQL local, cập nhật schema và bật API, worker, frontend. Trình duyệt mở tại **http://127.0.0.1:4173**.

Để bật hỏi đáp AI, thêm key vào `.env.local` rồi khởi động lại:

```dotenv
GEMINI_API_KEY=your-api-key
GEMINI_MODEL=gemini-3.5-flash-lite
```

Chọn tài liệu trong dự án, tải file lên và đặt câu hỏi. Nhấn trích dẫn trong câu trả lời để mở đúng phần nội dung nguồn.

### Các lệnh thường dùng

| Lệnh | Chức năng |
|---|---|
| `python start.py` | Bật toàn bộ ứng dụng |
| `python start.py stop` | Dừng API, worker và frontend |
| `python start.py status` | Kiểm tra ứng dụng |
| `python start.py --setup` | Cài dependency và chuẩn bị database |
| `python start.py --with-readers` | Cài và bật Docling, DePlot |
| `python start.py --offline` | Chạy không gọi dịch vụ AI |

Có thể dừng bằng **Ctrl+C** trong terminal đang chạy app. Dữ liệu được giữ lại khi dừng hoặc khởi động lại.

## Cấu hình

Thiết lập local nằm trong `.env.local`; tham khảo [`.env.local.example`](.env.local.example).

### Nhà cung cấp AI

Gemini dùng `GEMINI_API_KEY` và `GEMINI_MODEL`. Để sử dụng OpenRouter:

```dotenv
REPORT_QA_AI_MODE=openrouter
OPENROUTER_API_KEY=your-api-key
OPENROUTER_MODEL=your-model
```

### Đọc tài liệu

PDF văn bản và các định dạng Word, Markdown, Excel chạy với bộ đọc mặc định. Cài bộ đọc nâng cao bằng `python start.py --with-readers`, sau đó lưu lựa chọn:

```dotenv
PDF_EXTRACTION_BACKEND=docling
CHART_READER_BACKEND=deplot
```

OCR tiếng Việt cần Tesseract cùng dữ liệu ngôn ngữ `vie`; xem [hướng dẫn cài đặt](docs/SETUP.md).

### Cổng dịch vụ

| Dịch vụ | Địa chỉ mặc định |
|---|---|
| Ứng dụng | http://127.0.0.1:4173 |
| API / Swagger | http://127.0.0.1:8000/docs |
| PostgreSQL | `127.0.0.1:5433` |

Đổi cổng bằng `LOCAL_WEB_PORT`, `LOCAL_API_PORT`, `LOCAL_DATABASE_PORT` trong `.env.local`.

## Lưu trữ

- **PostgreSQL local:** tài khoản, dự án, hội thoại, công việc nền, số liệu và lịch sử phiên bản. Dữ liệu nằm trong Docker volume `sourcelens-local_postgres-data`.
- **`runtime/local/uploads/`:** tài liệu gốc.
- **`runtime/local/extracted/`:** nội dung và vị trí nguồn đã đọc.
- **`runtime/local/logs/`:** log API, worker và frontend.

Mật khẩu database được tạo tự động và lưu trong `runtime/local/database.env`. Sao lưu Docker volume cùng thư mục `runtime/local` để giữ đầy đủ dữ liệu. Không đưa `.env.local` hoặc thư mục runtime lên Git.

## Kiến trúc

```mermaid
flowchart LR
    Web[React · Vite] --> API[FastAPI]
    API <--> DB[(PostgreSQL)]
    Worker[Worker] <--> DB
    API <--> Files[Tài liệu và artifact]
    Worker <--> Files
    Worker --> Readers[Docling · DePlot]
    Worker --> AI[Gemini · OpenRouter]
```

API xử lý tài khoản và thao tác tài liệu. Worker đọc nội dung, gọi công cụ và tạo câu trả lời qua hàng đợi PostgreSQL. Frontend cập nhật trạng thái tác vụ trong hội thoại.

```text
apps/web/           React, trình đọc và giao diện hội thoại
services/backend/   FastAPI, nghiệp vụ, lưu trữ và worker
contracts/          Hợp đồng API và schema dữ liệu
infra/              Docker và cấu hình triển khai
docs/               Thiết kế, hướng dẫn và handout
scripts/            Công cụ phát triển và kiểm thử
tests/              Dữ liệu mẫu và kiểm thử luồng
start.py            Khởi động ứng dụng local
```

## Phát triển

```bash
# Backend
.venv/Scripts/python.exe -m pip install -e ".[dev,postgres,pdf-extraction]"
.venv/Scripts/python.exe -m pytest services/backend/tests/unit services/backend/tests/contract

# Frontend
npm --prefix apps/web test -- --maxWorkers=4
npm --prefix apps/web run build
```

Trên Linux/macOS, dùng `.venv/bin/python` thay cho `.venv/Scripts/python.exe`.

## Tài liệu

[Thiết kế giao diện](design.md) · [Kiến trúc](docs/architecture.md) · [Mô hình dữ liệu](docs/data-model.md) · [API](docs/api-contract.md) · [Luồng xử lý](docs/processing-flows.md) · [Hướng dẫn vận hành local](docs/local-development.md)
