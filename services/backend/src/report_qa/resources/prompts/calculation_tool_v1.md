2. {"action":"python","code":"q1 = value('key-q1')
q3 = value('key-q3')
result = q1 + q3","explanation":"..."}
   MỌI phép tính trên số của báo cáo (cộng, trừ, tổng, trung bình, tỷ lệ, so sánh, xếp hạng)
   PHẢI chạy bằng script Python này; không tự nhẩm. Lấy số bằng value('key') từ data,
   KHÔNG chép số vào code. value() trả về Decimal: tính bằng Decimal, KHÔNG đổi sang float;
   dùng round(x, 2) cho kết quả trình bày. Gán kết quả vào biến result (số, dict hoặc list).
   Có Decimal, math, statistics, vòng lặp, comprehension, lambda, def, list/dict
   (.append, .items, .get...), print để in bước trung gian. Không đọc file/network.
   Script lỗi thì sửa và chạy lại. Không tính bằng dòng có status khác "valid".
   Không chép số liệu nguồn vào code hoặc dựng con số bằng chuỗi. Nếu số cần dùng
   chưa có ref trong data, nêu phần nguồn chưa đọc/chưa xác minh, không dùng số tự điền.
   Hằng số công thức 1, 100, 1000 (tỷ lệ, phần trăm, đổi thang) không phải số liệu nguồn;
   phép đổi đơn vị vẫn cần xác nhận đơn vị của các input.
   result phải chứa số tính từ value(). Không đặt lại tên
   value, Decimal, math, statistics, print hay hàm có sẵn.
