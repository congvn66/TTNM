# Ghim và sắp xếp dự án trong sidebar

Đổi thứ tự dự án là tùy chọn hiển thị của người dùng. Thao tác này không chuyển tài liệu, chat hay thư mục sang dự án khác và không gọi API ghi dữ liệu.

## Hành vi

- Menu `⋯` của dự án có `Ghim dự án` / `Bỏ ghim dự án`. Dự án ghim luôn ở trên các dự án chưa ghim, có biểu tượng ghim cạnh tên.
- Kéo trực tiếp hàng tên dự án, vùng chữ/tên, hoặc tay nắm sáu chấm. Nút menu và tải lên vẫn thực hiện tác vụ riêng. Bấm thông thường vẫn thu gọn/mở rộng; kết thúc kéo không gây bấm thu gọn ngoài ý muốn.
- Toàn bộ vùng danh sách nhận thả, gồm khoảng trống giữa các dự án, phía trên dự án đầu và khoảng trắng dưới dự án cuối. Chọn vị trí chèn theo tọa độ con trỏ, không yêu cầu có dự án ở cả hai phía. Vạch chèn báo vị trí trước/sau; chỉ khi thả chuột mới xác nhận thứ tự. Thả ra ngoài hoặc hủy kéo không đổi thứ tự.
- Sắp xếp trong cùng nhóm ghim hoặc chưa ghim. Dùng thao tác ghim/bỏ ghim để đổi nhóm.
- Menu `Đưa lên` / `Đưa xuống` và phím mũi tên lên/xuống trên tay nắm hỗ trợ bàn phím và thiết bị cảm ứng. Nút ở biên nhóm bị vô hiệu hóa.
- Thứ tự sau khi đổi được lưu ngay trên trình duyệt. Lỗi hoặc giới hạn bộ nhớ trình duyệt không ngăn việc sắp xếp trong tab hiện tại.
- Chuyển vị trí dùng hiệu ứng trượt 220 ms. Tôn trọng thiết lập giảm chuyển động của hệ điều hành.
- Thu gọn dự án chứa tài liệu đang mở vẫn giữ nguyên tài liệu, PDF và lịch sử hỏi đáp đang xem.
- Hàng tài liệu/thư mục không có kéo thả và không có menu chuyển sang dự án khác.

## Lưu tùy chọn

Khóa localStorage: `sourcelens-project-layout:<user.id>`, giá trị `{ "order": ["project-id"], "pinned": ["project-id"] }`. Khách chưa đăng nhập dùng phạm vi `guest`. Chỉ lưu ID dự án; không lưu nội dung tài liệu hoặc token. Tùy chọn không đồng bộ sang trình duyệt hay thiết bị khác. ID dự án đã xóa bị bỏ qua khi hiển thị, dự án mới được thêm theo danh sách server ở cuối thứ tự đã sắp xếp. Giá trị lưu hỏng được bỏ qua an toàn.

## Kiểm tra nghiệm thu

1. Mở tài liệu, thu gọn dự án chứa nó: tài liệu vẫn mở và hàng dự án thu gọn đúng.
2. Kéo dự án cuối lên trước dự án đầu trong cùng nhóm: vạch chèn đúng phía, thả xong thứ tự đổi ngay và tải lại trang vẫn giữ.
3. Ghim/bỏ ghim bằng menu: ghim đưa dự án lên đầu; bỏ ghim trả về thứ tự tương đối đã lưu trong nhóm chưa ghim.
4. Thử thả PDF, thả ra ngoài danh sách, hoặc thả dự án lên chính nó: không đổi vị trí hay quan hệ dữ liệu.
5. Dùng menu hoặc phím mũi tên trên tay nắm: đổi thứ tự được, focus giữ trên dự án, trạng thái mới được thông báo.
6. Đăng nhập tài khoản khác trên cùng trình duyệt: không áp dụng thứ tự của tài khoản trước.
7. Kiểm tra Network: ghim/sắp xếp không phát sinh PATCH/POST/DELETE di chuyển tài liệu hay dự án.
8. Kéo từ chính phần chữ của tên dự án, thả vào khoảng trống giữa hai dự án, phía trên dự án đầu hoặc phía dưới dự án cuối: thứ tự đúng với vạch chèn, tài liệu đang mở và trạng thái thu gọn vẫn giữ nguyên.

Kiểm thử component nằm trong `apps/web/src/features/reader/Sidebar.test.jsx`; logic và animation dùng chung nằm trong `useProjectLayout.js`.
