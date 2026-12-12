# Kịch bản thuyết trình

Tổng thời gian dự kiến: 530 giây (8 phút 50 giây). Dành phần còn lại cho chuyển cảnh; Q&A ngoài khung 10 phút.

## 01. Đọc báo cáo, kiểm chứng ngay tại nguồn (15 giây)
SourceLens cho môn Tương tác người máy

Mở đầu bằng tình huống cần biết một số có đúng nguồn hay không. Giới thiệu hệ thống đọc tài liệu cạnh hội thoại, không hứa AI luôn đúng.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 02. Phân công của nhóm (30 giây)
4 thành viên, phân bổ 25% mỗi người

Phân công chia đều theo yêu cầu của nhóm. Tỷ lệ 25% là phương án phân bổ, chưa phải kết quả đo đóng góp cá nhân. Thay tên, MSSV và đối chiếu công việc thực tế trước khi nộp. Người thuyết trình có thể bàn giao theo các phần UI, backend, extraction và AI/đánh giá.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 03. Tìm được câu trả lời vẫn cần kiểm chứng (40 giây)
Người dùng cần biết ý nào dựa trên đoạn hoặc ô nào

Mô tả chi phí chuyển công cụ và việc kiểm chứng. Đây là lập luận theo bài toán và phản hồi dự án, chưa phải khảo sát định lượng.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 04. Hai nhu cầu định hướng tương tác (35 giây)
Persona giả định, sẽ kiểm chứng bằng nghiên cứu người dùng

Không nói nhóm đã phỏng vấn hai người cụ thể. Giải thích quyết định UI xuất phát từ nhu cầu, không từ sở thích màu sắc.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 05. Một luồng đọc, hỏi và đối chiếu (45 giây)
Mọi bước chờ hoặc lỗi đều có đường đi tiếp

Đi qua từng nút. Nhấn nhánh lỗi giữ câu hỏi và retry, nguồn lỗi không làm mất câu trả lời. Luồng hiện tại vẫn có xử lý tài liệu ở upload.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 06. Tài liệu và hội thoại trong cùng ngữ cảnh (45 giây)
Tên file, vị trí đọc và câu hỏi luôn gắn với nhau

Cho người xem thấy screenshot thật profile offline. Nêu rõ ảnh này chứng minh UI, không chứng minh cloud hay model thật.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 07. Căn cứ có thể mở và kiểm tra (50 giây)
Từ một ý trả lời tới đúng vùng hoặc ô nguồn

Giải thích source reference chung nhưng không ép Word/Excel thành tọa độ PDF. Chuỗi quote đúng chưa đủ bảo đảm semantic đúng.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 08. Chờ có phản hồi và có quyền dừng (45 giây)
Tách phản hồi thao tác khỏi thời gian xử lý AI

Nêu đây là async job/status, không tự nhận token streaming. Cancel phải chặn publish trễ ở worker, không chỉ ẩn spinner.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 09. Quy chuẩn giúp thao tác nhất quán (30 giây)
Token màu, typography và trạng thái có vai trò rõ

Dẫn chứng accent cho hành động, màu cảnh báo/lỗi kèm chữ. Không dùng jargon database/provider trong luồng người dùng. Theme tài liệu gốc không nhất thiết đảo màu.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 10. Giữ khả năng đọc trên màn hình nhỏ (35 giây)
Chuyển panel theo nhiệm vụ, giữ anchor và draft

Mô tả keyboard, focus và vùng bảng cuộn riêng. Nêu đây là tiêu chí cần nghiệm thu browser, không chỉ test DOM.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 11. Kiến trúc phục vụ tương tác bất đồng bộ (40 giây)
API, worker và storage có trách nhiệm riêng

Nêu React/FastAPI/worker/PostgreSQL/R2. Queue không làm model nhanh hơn. Local JSON là profile thử UI tách biệt, không là kiến trúc multi-user production.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 12. Đánh giá bằng tác vụ và trace (50 giây)
Phân biệt kiểm thử code, AI và usability

Giải thích 4 skip. Giới thiệu protocol 6–8 người, success/time/SEQ và phân rã latency. Không suy ra UX tốt từ số test.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 13. Hai hạn chế cần ưu tiên (40 giây)
Latency nhận câu hỏi và hiểu đúng layout đa cột

Không đổ hết cho prompt. Cần đo DB/sync/queue riêng và đánh giá nhãn–số có ground truth. Bản PDFium toàn văn vẫn opt-in.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.

## 14. Kiểm chứng nguồn là trọng tâm của SourceLens (30 giây)
https://github.com/congvn66/TTNM

Kết thúc khoảng 8 phút 50 giây, còn thời gian chuyển cảnh. Mời hỏi đáp về HCI, persistence, extraction và AI. Nhóm không nhận các backlog là đã hoàn tất.

Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.
