# Metric: định nghĩa, mục tiêu và kết quả

| Metric | Mục tiêu thiết kế / cách đo | Kết quả hiện có |
|---|---|---|
| Input→pending paint | ≤100 ms, performance marks + rAF | Chưa có mẫu đại diện |
| File switch warm | Đề xuất p95 ≤1 giây, cố định file size/cache | Chưa xác nhận đạt |
| Click nguồn→visible | Đề xuất p95 ≤1 giây khi nguồn cached | Chưa xác nhận đạt |
| Submit→202 | Đề xuất p95 ≤1 giây, trace API | 2 log cũ khoảng 11–15 s, chưa đạt |
| Model call | Ghi riêng timeout/retry và n | 2 call gốc khoảng 1,5–3,5 s |
| Task success | Không trợ giúp / tổng task hợp lệ | Chưa có người tham gia |
| SEQ | Câu hỏi độ dễ sau task, 1–7 | Chưa thu thập |
| SUS | Thang 10 câu chuẩn, điểm 0–100 | Chưa thu thập |

Các mốc 0,1/1/10 giây của Nielsen mô tả cảm nhận tương tác, không là SLA AI bắt buộc. Mục tiêu p95 trong bảng do nhóm đề xuất. Không lấy test mock để điền vào cột kết quả thực.
