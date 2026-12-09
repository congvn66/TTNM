# Plan 24 — Hợp nhất deploy và hoàn thiện SourceLens

Ngày: 08/12/2026. Mục tiêu: dùng chung code đa định dạng hiện tại và hosting từ main; hoàn thiện tác vụ thật trên UI. Đây là bản theo dõi triển khai, không phải tuyên bố nghiệm thu.

## Phạm vi và quyết định

1. Giữ PDF/Markdown/DOCX/XLSX, migration 0017–0022, immutable originals và correction theo chat.
2. Nhận Docker/Caddy, backup/cache tooling, chart retry/overdue và Docling warm-up từ main. Không khôi phục việc đọc toàn bộ biểu đồ sau upload.
3. Giữ process riêng cho answer/document, cache theo danh tính, connection pool và account ownership ở mọi mutation.
4. UI chính là reader + sidebar dự án; không dựng lại test lab, payment hay trang Library trùng vai trò. Thư mục là thao tác trong sidebar.
5. Tiếp tục dùng bộ font và token đọc tài liệu hiện có, SVG icon thống nhất; không áp đề xuất pricing/payment tự động từ công cụ gợi ý thiết kế.

## Các tác vụ và bằng chứng nghiệm thu

| ID | Công việc | Nghiệm thu quan sát được | Trạng thái |
|---|---|---|---|
| M01 | Merge main và bảo toàn local | Không mất multi-format/migration; regression worker/chart/warm-up qua | Đã merge f90d361, regression qua |
| M02 | Hosting tương thích worker/schema | Compose chỉ khai báo handler thật; startup/model chỉ ở reader; tài liệu cutover/rollback rõ | Code/docs đã hợp nhất; chưa deploy production |
| U01 | Thư mục và quản lý tài liệu | Tạo/sửa/lưu trữ thư mục, mở/thu gọn cây, chọn thư mục cho upload, di chuyển bằng dialog; lỗi không làm mất cây | Đã triển khai + component/API test; cần browser acceptance đăng nhập |
| U02 | Trạng thái xóa và phục hồi | UI nói đúng archive; có khôi phục, dữ liệu/citation cũ không mất; live reload phản ánh đúng | Backend/API/scene trash đã triển khai và test; browser HCI còn mở (Plan 26) |
| U03 | Chat và chuyển tài liệu | Thứ tự cặp hỏi/đáp ổn định, hủy/retry/edit rõ, draft không mất khi đổi tệp; cache không lẫn account | Timeline/stop/draft/pagination có regression; Chrome thật đã hỏi/sửa/Enter/rail và giữ draft qua route trên sample PDF. DB/R2 readback qua; còn test browser lịch sử dài/dừng/lỗi (Plan 28) |
| U04 | Reader đa định dạng | PDF, MD, DOCX, XLSX hiển thị/đổi tệp, citation focus, download bản gốc; lỗi có thử lại | API bốn format/R2/citation qua. PDF browser có đúng ô/zoom; page/zoom, native anchor và Excel sheet/range có component regression. Browser đa định dạng chưa đủ |
| U05 | Điều hướng và HCI | Menu không bị clip, focus/escape/Tab đúng; desktop/tablet/mobile, light/dark; search/sort trạng thái rỗng rõ | Component test qua; Chrome riêng đã kiểm rail và light/dark desktop. Modal Ctrl+K phát hiện/sửa; responsive/zoom/keyboard đầy đủ còn mở |
| V01 | Test DB/API/storage thật | Schema head và health được đọc từ đúng DB; round-trip fixture tách biệt; không dùng test mock để chứng nhận live | Supabase đã cutover 0023 ngày 08/12, có backup/R2 readback/restart proof ở Plan 27; Gemini có pass và 503; chưa deploy production |
| V02 | Test browser và bàn giao | Kiểm thử tác vụ với tài liệu mock, đo latency, lưu lỗi/ảnh trong runtime ignored; báo phần chưa đạt | API 25–27 và browser sample/DB-R2 readback ở Plan 28; chưa đóng ma trận browser/đa định dạng |

## Quy tắc triển khai

- Mỗi tính năng dùng endpoint có thật và xác nhận dữ liệu trả về; UI không giả success khi API fail.
- Thao tác mạng phản hồi ngay bằng trạng thái rõ và giới hạn double-submit. Lỗi giữ dữ liệu người dùng đã nhập, đưa cách thử lại.
- Archive và xóa vĩnh viễn có hợp đồng khác nhau. Không gọi soft-delete là đã xóa PDF khỏi R2.
- Không chạy migration xóa payload trước khi xác minh nguồn/artifact và backup trên DB mục tiêu. Test schema riêng hoặc PostgreSQL disposable bảo vệ dữ liệu đang sử dụng.
- Báo cáo cuối phải phân biệt unit/component, database integration, live provider/storage và thao tác browser.


## Bằng chứng lượt API

Xem [25 — API acceptance](25-direct-api-acceptance.md): 239 request, 74 bước/nhóm qua; correction giữ giá trị gốc/giá trị sửa/lịch sử và exact revision của câu trả lời cũ/mới; phép tăng trưởng chạy bằng Python. UI 245 component/unit test và production build qua. Chưa được gọi đây là nghiệm thu production hoặc đã migrate Supabase.

Bổ sung [26 — Trash, atomic publication và restart](26-trash-restore-and-ui-acceptance.md): mô tả lượt API mới, gồm cả lỗi 503, crash injection answer và dữ liệu qua restart. Các snapshot số đếm ở báo cáo 25 thuộc lượt trước.


Tiếp [27 — Rehearsal cutover và immutable artifact](27-verified-cutover-and-source-backfill.md): 135 HTTP request, 51 nhóm và 4 kiểm tra hash artifact qua trên QA; backup Supabase restore thành clone và upgrade 0023 qua với 12.977 nguồn đã xác minh. Live Supabase vẫn chưa đổi; browser/native calculation/correction và các gate khác còn mở.


Cập nhật UI ngày 09/12/2026: [Plan 28](28-latency-conversation-and-interaction.md) là bằng chứng mới nhất của auth/projection latency, hội thoại và HCI. Các câu “live vẫn 0018” trong snapshot lịch sử phía trên chỉ mô tả thời điểm rehearsal, không phải trạng thái cutover đã commit. U03–U05 và V02 vẫn cần nghiệm thu browser; chưa được đóng chỉ bằng component/API test.
