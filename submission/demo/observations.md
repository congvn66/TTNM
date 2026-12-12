# Quan sát trực tiếp UI ngày 12/12/2026

Môi trường: Chrome 1536×864, profile local offline không key, loopback 8000/4173. Dữ liệu giả lập. Không kết nối Supabase/R2/provider.

| Ca | Quan sát | Kết luận đúng phạm vi |
|---|---|---|
| PDF gốc | Mở được sample công khai Hương Lúa 3 trang | Reader/render hoạt động trên mẫu này |
| Hỏi offline | Giữ câu hỏi, trả lời retrieval với cảnh báo không có provider | Không dùng làm minh chứng LLM trả đúng số |
| Chọn số PDF | Chọn 21.350, mở thẻ nguồn | Có tương tác nguồn trên mẫu; parser legacy còn nhãn sai ở vài số khác |
| Form sửa | Popover gần đáy có phần bị cắt trong ảnh ui-edit-observed | Vấn đề HCI còn tồn tại, cần sửa trước cảnh quay sửa số |
| Word | Render từ DOCX gốc, bảng và heading hiện được | Ảnh ui-word; chưa so sánh mọi kiểu pagination với Word |
| Markdown | Heading, bảng và bullet được render | Ảnh ui-markdown, không gọi AI |
| Excel | Vùng sheet hiện 120.00/150.00, header và merge | Ảnh ui-excel; không chạy lại công thức |

Các vấn đề cần ưu tiên trước video thật: popover sửa số cần giới hạn chiều cao/cuộn/đổi hướng, metadata header Word cần khoảng cách, marker Markdown viết “MAR” có thể đổi thành “MD”, nhãn số legacy còn sai. Đây là audit quan sát, không nhận là đã fix trong bộ tài liệu.
