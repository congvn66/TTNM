# Chuẩn bị hỏi đáp cho mọi thành viên

1. Vì sao chia tài liệu và chat cạnh nhau? Giảm chuyển ngữ cảnh, nhưng tablet/mobile cần đổi layout để không nén chữ.
2. Queue khác realtime như thế nào? Queue tách công việc dài khỏi request, status cập nhật UI; không chứng minh token streaming hay model nhanh hơn.
3. Citation đúng chuỗi đã đủ chưa? Chưa: còn nhãn, đơn vị, kỳ, phạm vi so sánh và semantic.
4. Cache có làm lộ dữ liệu không? Phải scope owner/version, có giới hạn, clear khi logout/deny; cache không thay kiểm quyền server.
5. Vì sao PostgreSQL và R2? Metadata/revision/job cần transaction; file lớn/artifact ở object storage. Cache backend là bản xử lý có thể bỏ.
6. Sửa số có đổi bản gốc không? Không. Tạo revision trong chat và đánh dấu câu trả lời liên quan cần cập nhật.
7. Có user study chưa? Chưa có số liệu người dùng, mới có protocol. Phân biệt unit/contract/UI tests với usability.
8. Thiếu provider key thì sao? Profile offline vẫn thử reader/lifecycle cục bộ; không có LLM thật, native QA/auth/cloud không tương đương profile đầy đủ.
9. Docling và DePlot làm gì? Đọc văn bản/bảng/vị trí và đọc biểu đồ theo backend đã chọn. Không phải tất cả câu đều gọi mọi tool.
10. Giới hạn lớn nhất? Độ trễ tiếp nhận câu hỏi và diễn giải bố cục đa cột, chưa hoàn tất native calculator/answer artifact v2.

Mỗi thành viên cần chạy ít nhất một luồng end-to-end và giải thích lỗi/cách phục hồi, không chỉ trình bày phần được phân công.
