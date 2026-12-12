# Protocol đánh giá HCI (chưa có kết quả người dùng)

Mời 6–8 người đúng bối cảnh, 20–30 phút/buổi. Xin phép ghi màn hình, không thu tài liệu cá nhân. Dùng bốn file giả lập trong `demo/files`. Mỗi người làm 5 tác vụ, đổi thứ tự file/task giữa người tham gia để giảm hiệu ứng học. Dùng mã P01…P08; không cần ghi tên thật.

| Task | Câu giao việc không gợi thao tác | Điều kiện thành công |
|---|---|---|
| T1 | Mở báo cáo minh họa và tìm doanh thu quý 2 | Đúng file, thấy 150 và đơn vị triệu đồng |
| T2 | Hỏi câu đó và kiểm tra căn cứ | Xác nhận đúng hàng/cột, không chỉ đọc câu trả lời |
| T3 | Đổi sang file khác rồi quay lại | Giữ đúng trang/range và draft, không nhầm file |
| T4 | Tác vụ báo lỗi, tiếp tục hoàn thành việc | Tìm được retry/sửa/dừng và không mất câu hỏi |
| T5 | Kiểm tra số sửa và lịch sử (nếu profile hỗ trợ) | Phân biệt bản gốc, revision mới và câu trả lời stale |

Trước buổi: pilot 1 người, chốt browser, resolution, profile, model và file hash. Local offline không dùng để đo chất lượng LLM hoặc auth cloud. Câu hỏi native có thể không trả lời khi không có provider; ghi failed/unsupported, không giả lập thành completed.

Ghi task success 1/0, số lần trợ giúp, thời gian tác vụ, lỗi/click thừa, SEQ sau mỗi task (1 rất khó, 7 rất dễ). Task thành công không trợ giúp / số task hợp lệ là tỉ lệ chính; báo riêng assisted success. Không bỏ lượt failed khỏi mẫu số mà không nêu quy tắc.

Thời gian: từ lúc đọc xong đề bài tới khi người tham gia xác nhận kết quả đúng. Ghi timeout định trước, tách censored task. Báo median và min/max với mẫu nhỏ; chỉ nêu p95 khi có đủ lượt kỹ thuật và n rõ. Không suy luận thống kê hoặc tổng quát hóa dân số từ 6–8 người.

Hỏi sau buổi: Bạn tin câu trả lời vì đâu? Trạng thái nào khó hiểu? Bạn có biết cách dừng hoặc mở đúng nguồn không? Ghi vấn đề, mức nghiêm trọng 0–4, tần suất và đề xuất sửa.

Nếu dùng SUS, dùng bộ 10 câu chuẩn đã dẫn nguồn riêng, thang 1–5. Với mỗi người: tổng (điểm câu lẻ−1) và (5−điểm câu chẵn), nhân 2,5. Thiếu câu thì không tự điền điểm trung bình. Điểm 0–100 không phải phần trăm. Bộ này chưa chứa kết quả SUS, không tự ghi 80/100 vào báo cáo.
