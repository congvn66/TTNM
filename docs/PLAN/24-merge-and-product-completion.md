# Plan 24 — Hợp nhất deploy và hoàn thiện SourceLens

Ngày: 08/12/2026. Mục tiêu: dùng chung code đa định dạng hiện tại và hosting từ main; hoàn thiện tác vụ thật trên UI. Đây là bản theo dõi triển khai, không phải tuyên bố nghiệm thu.

## Phạm vi và quyết định

1. Giữ PDF/Markdown/DOCX/XLSX, migration 0017–0021, immutable originals và correction theo chat.
2. Nhận Docker/Caddy, backup/cache tooling, chart retry/overdue và Docling warm-up từ main. Không khôi phục việc đọc toàn bộ biểu đồ sau upload.
3. Giữ process riêng cho answer/document, cache theo danh tính, connection pool và account ownership ở mọi mutation.
4. UI chính là reader + sidebar dự án; không dựng lại test lab, payment hay trang Library trùng vai trò. Thư mục là thao tác trong sidebar.
5. Tiếp tục dùng bộ font và token đọc tài liệu hiện có, SVG icon thống nhất; không áp đề xuất pricing/payment tự động từ công cụ gợi ý thiết kế.

## Các tác vụ và bằng chứng nghiệm thu

| ID | Công việc | Nghiệm thu quan sát được | Trạng thái |
|---|---|---|---|
| M01 | Merge main và bảo toàn local | Không mất multi-format/migration; regression worker/chart/warm-up qua | Đang kiểm chứng |
| M02 | Hosting tương thích worker/schema | Compose chỉ khai báo handler thật; startup/model chỉ ở reader; tài liệu cutover/rollback rõ | Đang kiểm chứng |
| U01 | Thư mục và quản lý tài liệu | Tạo/sửa/lưu trữ thư mục, mở/thu gọn cây, chọn thư mục cho upload, di chuyển bằng dialog; lỗi không làm mất cây | Chưa xong |
| U02 | Trạng thái xóa và phục hồi | UI nói đúng archive; có khôi phục, dữ liệu/citation cũ không mất; live reload phản ánh đúng | Chưa xong |
| U03 | Chat và chuyển tài liệu | Thứ tự cặp hỏi/đáp ổn định, hủy/retry/edit rõ, draft không mất khi đổi tệp; cache không lẫn account | Chưa xong |
| U04 | Reader đa định dạng | PDF, MD, DOCX, XLSX hiển thị/đổi tệp, citation focus, download bản gốc; lỗi có thử lại | Chưa xong |
| U05 | Điều hướng và HCI | Menu không bị clip, focus/escape/Tab đúng; desktop/tablet/mobile, light/dark; search/sort trạng thái rỗng rõ | Chưa xong |
| V01 | Test DB/API/storage thật | Schema head và health được đọc từ đúng DB; round-trip fixture tách biệt; không dùng test mock để chứng nhận live | Chưa xong |
| V02 | Test browser và bàn giao | Kiểm thử tác vụ với tài liệu mock, đo latency, lưu lỗi/ảnh trong runtime ignored; báo phần chưa đạt | Chưa xong |

## Quy tắc triển khai

- Mỗi tính năng dùng endpoint có thật và xác nhận dữ liệu trả về; UI không giả success khi API fail.
- Thao tác mạng phản hồi ngay bằng trạng thái rõ và giới hạn double-submit. Lỗi giữ dữ liệu người dùng đã nhập, đưa cách thử lại.
- Archive và xóa vĩnh viễn có hợp đồng khác nhau. Không gọi soft-delete là đã xóa PDF khỏi R2.
- Không chạy migration xóa payload trước khi xác minh nguồn/artifact và backup trên DB mục tiêu. Test schema riêng hoặc PostgreSQL disposable bảo vệ dữ liệu đang sử dụng.
- Báo cáo cuối phải phân biệt unit/component, database integration, live provider/storage và thao tác browser.
