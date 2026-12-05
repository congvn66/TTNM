# Lưu trữ và vòng đời dữ liệu

Tài liệu này mô tả ranh giới dữ liệu theo code hiện tại. PostgreSQL giữ dữ liệu quan hệ và dữ liệu cần truy vấn; Cloudflare R2 giữ tệp gốc cùng artifact đọc; thư mục runtime chỉ là cache tải lại được.

## Quy tắc nguồn sự thật

| Dữ liệu | Nguồn sự thật | PostgreSQL giữ gì | Ghi chú |
|---|---|---|---|
| PDF, DOCX, Markdown, XLSX gốc | R2 | `storage_key`, version, content type, kích thước, SHA-256, trạng thái | Không lưu binary trong PostgreSQL |
| Nội dung đã đọc và cấu trúc theo định dạng | Artifact JSON trên R2 | Key/hash artifact, representation, parser/version, manifest, locator | Migration 0019 bỏ `source_regions.extracted_text`; artifact mới được ghi một lần vào key cuối trước khi DB đánh dấu ready |
| Vùng nguồn | Artifact R2 cho nội dung; PostgreSQL cho định vị | page/bbox hoặc selector, item ref, origins, loại region | Không chép toàn văn region vào cột PostgreSQL |
| Evidence số và trích dẫn được chọn | PostgreSQL revision graph + artifact R2 | raw numeric/text theo evidence, semantic, status, phương thức, revision và liên kết câu trả lời | Đây là các evidence đã chọn cần cho tính toán/kiểm tra; không phải bản sao toàn bộ tài liệu |
| Ô XLSX được hỏi đến | Tệp XLSX gốc trên R2 | Locator, metadata của ô đã chọn, evidence/revision liên quan | Parser chỉ đọc vùng được câu hỏi cần; không chép toàn workbook vào DB |
| Session, project, document version, message, answer | PostgreSQL khi `PERSISTENCE_BACKEND=postgres` | Quan hệ, chủ sở hữu, trạng thái, lịch sử | JSON local chỉ dùng adapter/offline mode |
| Job, upload intent, attempt, sự kiện | PostgreSQL | Lease, retry, trạng thái và idempotency | Worker riêng xử lý job; Redis không phải nguồn sự thật |
| Cache bytes/artifact | Máy chạy API/worker | Không lưu | `runtime/uploads` và `runtime/extracted` là bản cache tái tạo từ R2; không dùng để backup hay chia sẻ giữa nhiều máy |

### Nội dung nào bị loại khỏi PostgreSQL

Migration `0019_remove_source_text_payload` xóa cột `source_regions.extracted_text`. Code không ghi toàn văn vùng vào cột này nữa; sau khi migration chạy, nội dung vùng được lấy từ artifact R2 theo locator.

`extracted_evidences.raw_text`, giá trị của các ô được truy vấn, nội dung câu trả lời và trích dẫn vẫn có thể xuất hiện trong PostgreSQL. Đó là payload của một evidence cụ thể hoặc bản chụp lịch sử cần thiết cho provenance/revision; migration 0019 không xóa các trường này. Nếu muốn bỏ cả những bản chụp evidence đã chọn, cần thiết kế lại cách dựng lại lịch sử và cách trả lời citation trước khi đổi schema.

Migration xóa cột khỏi database đang chạy nhưng không xóa các bản sao nằm trong backup/PITR của Supabase; thời hạn lưu backup do nhà cung cấp cấu hình. Không chạy migration này trên DB production nếu chưa biết quy trình backup và thời hạn retention áp dụng.

## Luồng upload và publish

```mermaid
sequenceDiagram
    participant B as Browser
    participant A as FastAPI
    participant D as PostgreSQL
    participant R as R2
    participant W as Worker
    B->>A: Xin upload intent/presigned URL
    A->>D: Tạo intent, attempt, staging key và job
    A-->>B: Trả URL ký có hạn
    B->>R: Upload bytes trực tiếp vào staging
    B->>A: Hoàn tất upload
    A->>D: Enqueue validation job
    W->>R: Đọc staging, kiểm hash/kích thước/định dạng
    W->>R: Publish object gốc vào final key
    W->>D: Transaction tạo document/version và job đọc
    W->>R: Đọc file gốc, tạo artifact đọc tại key cuối
    W->>D: Lưu locator/evidence/representation rồi đánh dấu ready
```

Các điều kiện cần giữ:

1. Browser chỉ upload vào staging key do server ký; không tự chọn final key.
2. Worker xác minh kích thước, SHA-256, MIME và định dạng thực tế trước khi publish metadata.
3. Tệp gốc và artifact được ghi R2 trước khi PostgreSQL công bố trạng thái có thể đọc. Nếu lưu DB thất bại, có thể còn object mồ côi trên R2; cần đối soát/cleanup riêng, không được báo tài liệu sẵn sàng.
4. PostgreSQL lưu reference tới object đã xác minh; mọi truy vấn đều lọc theo owner/chat và document version.
5. Artifact nguồn đọc được tải lên đúng key cuối một lần. Không tạo bản sao tạm rồi copy thêm lần nữa sau transaction.

## Luồng đọc và hỏi đáp

1. API lấy metadata/version từ PostgreSQL.
2. Khi cần đọc nội dung, adapter tải object/artifact từ R2 vào cache local nếu cache miss.
3. Retrieval dùng artifact; citation giữ định danh và locator của vùng nguồn. XLSX chỉ materialize cell/range được hỏi đến.
4. Evidence dạng số, revision chỉnh sửa và liên kết answer inputs được ghi trong PostgreSQL transaction.
5. Khi mở citation, API kiểm tra quyền sở hữu rồi trả vùng nguồn từ artifact hoặc từ file gốc theo locator.

API không được lấy nội dung tài liệu từ JSON local khi PostgreSQL đang bật. Nếu PostgreSQL báo không có record, phản hồi là not found; không khôi phục bản snapshot cũ từ RAM/JSON.

## Cache trên máy chạy dịch vụ

Cache giúp giảm thời gian tải cùng một tệp nhiều lần trên **cùng máy**. Cache không phải persistent storage và không được chia sẻ tự động giữa các instance API/worker. Xóa cache không làm mất tệp gốc; lần đọc sau tải lại từ R2.

Hiện code có cache theo đường dẫn runtime. TTL, giới hạn tổng dung lượng và chính sách dọn cache trên máy chạy dịch vụ chưa được xác nhận đầy đủ. Vì vậy khi chạy nhiều instance, không dựa vào cache để đồng bộ; khi chạy trên máy cá nhân, cache chiếm ổ đĩa của máy đó và cần theo dõi dung lượng.

## Archive, xóa và retention

- Xóa tài liệu trong workspace hiện chủ yếu archive/soft-delete metadata để giữ lịch sử và liên kết. Không xem thao tác archive là hard delete object R2.
- Cleanup guest có quy trình riêng; không đồng nghĩa mọi tài khoản thường đã có hard-delete protocol hoàn chỉnh.
- Xóa vĩnh viễn phải phối hợp DB metadata, chat/evidence/answer foreign keys, artifact R2, tệp gốc, rendition, cache runtime và log/backup retention. Chỉ xóa object sau khi xác minh owner/version và có trạng thái cleanup có thể retry.
- Với object mồ côi sau crash, cần đối soát theo registry/intent và tuổi object. Không xóa dựa trên prefix hoặc tên tệp đơn lẻ.

## Migrations và triển khai

Worktree có migrations 0017, 0018 và 0019. 0018 tạo representation/binding/rendition và hỗ trợ nguồn nhiều định dạng; 0019 loại cột toàn văn `source_regions.extracted_text`. Trạng thái schema của Supabase/RDS cụ thể phải đọc bằng Alembic trước khi deploy; file migration trong repo không chứng minh migration đã chạy trên môi trường thật.

Chạy migration bằng lệnh dự án từ `services/backend` sau khi cấu hình `DATABASE_URL` đúng DB và xác nhận backup; xem `scripts/migrate.ps1` hoặc `scripts/migrate.sh`. Không dùng chuỗi `DATABASE_URL` từ log để chẩn đoán và không commit credentials.

```powershell
cd services/backend
uv run alembic current
uv run alembic heads
uv run alembic upgrade head
uv run alembic current
```

Nếu môi trường không dùng `uv`, chạy cùng lệnh `alembic` trong virtualenv đã cài dependencies. Kiểm tra `current` bằng `head` sau triển khai. Không rollback 0019 để khôi phục nội dung đã xóa; dùng bản backup trước migration nếu cần khôi phục.

## Khoảng trống cần đóng trước khi tuyên bố production

| Vấn đề | Tác động | Việc cần làm |
|---|---|---|
| Migration 0019 chưa xác nhận trên DB mục tiêu | Cột cũ vẫn còn dữ liệu trùng ở môi trường chưa migrate | Chạy migration có backup và xác minh schema/data sau chạy |
| Object mồ côi sau lỗi giữa R2 và DB | Tốn dung lượng, registry không tham chiếu | Thêm job đối soát có dry-run, hash và điều kiện tuổi |
| Cache local chưa có ngưỡng/TTL đã kiểm chứng | Đĩa server có thể tăng theo thời gian | Đặt quota/TTL và kiểm tra cleanup khi có worker đang dùng file |
| Hard delete cho tài khoản thường chưa khép kín | Object và metadata có thể tồn tại sau thao tác xóa UI | Hoàn thiện state machine purge, retry và audit trước khi hứa xóa vĩnh viễn |
| Backup/PITR | Cột drop không xóa snapshot lịch sử do nhà cung cấp giữ | Công bố retention và kiểm tra yêu cầu xóa theo chính sách DB |

## Kiểm tra chấp nhận

- Schema sau migration không còn `source_regions.extracted_text`; source region vẫn lưu locator và evidence numeric.
- PDF/MD/DOCX/XLSX gốc và artifact vẫn mở được từ R2 khi runtime cache bị xóa.
- Tài liệu chỉ chuyển sang `ready` khi object gốc và artifact tồn tại, hash/metadata đúng.
- Truy vấn citation theo owner/version trả đúng vùng từ artifact/file nguồn; owner khác nhận 404.
- Chỉnh một số vẫn ghi được giá trị gốc, giá trị sửa, revision và answer input; nội dung file không bị chép vào cache trình duyệt persistent.
- Archive không báo xóa vĩnh viễn; purge được kiểm bằng DB rows và object key riêng.
