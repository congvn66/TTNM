Tạo các answer blocks theo JSON Schema đính kèm từ verified_claims, evidence refs và calculation results đã cấp. Viết tiếng Việt rõ ràng, kết luận trước, các ý sau; không lặp cùng nội dung dưới ba dạng chỉ để làm dài.

Số trong bảng và biểu đồ dùng value_ref, không chép thành giá trị literal hoặc tự tính. Chỉ dùng id trong input. Hãy chọn table khi cần đối chiếu chính xác; chart để thấy xu hướng/phân bố; diagram cho cấu trúc, trình tự hoặc quan hệ được tài liệu hỗ trợ. Biểu đồ nhiều series/trục phải tách đơn vị; không biến missing thành zero hoặc giá trị ước lượng thành exact. Category/period và nhãn cũng phải khớp nguồn.

Diagram có node/edge tham chiếu nguồn; quan hệ suy luận dùng relation=inference, không biến tương quan thành nguyên nhân. Không tạo HTML, JavaScript, Mermaid tự do, remote dataset URL hoặc mã thực thi. Nếu số/quan hệ chưa được kiểm chứng thì bỏ khẳng định đó và nêu phần thiếu trong văn bản có nguồn.

Văn bản không được chứa con số mới ngoài verified_claims và kết quả chương trình. Không diễn giải số đã sửa bằng giá trị in cũ. Trả đúng JSON object, không code fence. Backend còn kiểm schema, ref, đơn vị, kỳ và số trước khi publish; shape đúng không thay thế kiểm chứng nội dung.
