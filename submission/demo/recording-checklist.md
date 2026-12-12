# Preflight và quay video thật

- Độ dài đích 3 phút; 1920×1080 nếu máy hỗ trợ, cỡ chữ dễ đọc; 30 fps đủ cho UI.
- Đóng thông báo, không quay tab cá nhân/terminal có key. Có thể dùng OBS hoặc công cụ quay sẵn trên máy, không cần tải lên dịch vụ bên ngoài.
- Chọn profile trước: local offline hoặc cloud có API/worker/provider. Ghi profile trong opening/caption.
- Làm thử toàn bộ shot một lần. Chỉ quay tính năng sửa số/tính lại nếu tự kiểm API/readback đúng trên sample, nếu không dùng sơ đồ có nhãn “thiết kế”.
- Chỉ dùng file giả lập kèm theo hoặc file đã được cho phép. Không lấy tài liệu riêng làm hình minh họa trong repo.
- Với AI thật: preflight một câu có đáp án chuẩn, một câu thiếu dữ liệu và một retry/cancel. Không che lỗi model bằng đoạn video mô phỏng mà vẫn gọi live.
- Không tăng tốc cảnh chờ để quảng cáo latency. Nếu cắt chờ, ghi rõ “đã rút ngắn thời gian chờ”.
- Quay cảnh nguồn đủ lâu để thấy nhãn/kỳ/đơn vị. Cursor di chuyển có mục đích; không lia nhanh qua menu.
- Âm thanh rõ, lời dẫn khớp thao tác, phụ đề không che giá trị hoặc nút. Không cần nhạc nền.
- Kết thúc có GitHub đọc được và cách chạy trong README. Chưa có bản ghi MP4 trong bộ này: HTML là mô phỏng/kịch bản để chuẩn bị quay.
