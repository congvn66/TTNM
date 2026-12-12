# Bộ bàn giao HCI SourceLens

Mở `index.html` để đi tới ba phần. Không cần Internet/CDN để xem hình và nội dung. Tất cả file là bản chuẩn bị có thể sửa, không tự nộp lên hệ thống của môn học.

```text
submission/
├── index.html, README.md, SOURCES.md, team.json
├── pdf/     báo cáo PDF 24 trang, HTML/Markdown, PNG/SVG, evaluation
├── slide/   HTML 14 slide, PDF dự phòng, speaker notes, Q&A, ảnh slide
└── demo/    HTML mô phỏng, storyboard/lời dẫn, setup, mock files, hình cảnh
```

## Dùng ngay

- Báo cáo: `pdf/bao-cao-sourcelens.pdf` có 24 trang, gồm bảng đóng góp ở trang đầu và link GitHub. `pdf/index.html` là nguồn web, `pdf/noi-dung-bao-cao.md` là nội dung sửa được.
- Slide: `slide/index.html`, phím ←/→, N ghi chú, F fullscreen, timer tùy chọn. 14 slide, 530 giây dự kiến. Slide 2 là bảng phân công. Có `slide/slide-sourcelens.pdf` để dự phòng.
- Demo: `demo/index.html` là mô phỏng có nhãn, không gọi AI. Quay app thật theo `demo/storyboard.md`, `voiceover.md`, `recording-checklist.md`.
- Chạy app thật/local: `demo/setup.md` và README gốc. Bộ nộp không chứa key, tài liệu riêng hay backup DB.

## Cần nhóm rà trước nộp

1. Thay tên/MSSV bốn thành viên trong team.json và nội dung nguồn rồi build lại; tỷ lệ phân bổ 25% mỗi người theo yêu cầu, chưa kiểm chứng đóng góp cá nhân.
2. Kiểm URL GitHub mở được, checkout đúng branch/commit nếu tính năng chưa merge vào default branch. Đây là bản theo db8bde5; PR #20 vào deploy/live.
3. Thực hiện usability nếu muốn báo cáo kết quả người dùng. CSV đang trống; persona/threshold giả định có nhãn. Không tự ghi SUS/task success.
4. Mở lại PDF, giữ tối đa 30 trang. Không thêm phụ lục riêng vượt trần. HTML print có thể đổi phân trang, ưu tiên PDF đã kiểm.
5. Rehearse slide dưới 10 phút, mỗi thành viên hiểu luồng end-to-end. Video 3 phút là kịch bản, chưa có MP4 được ghi.
6. Thay ảnh thực ở môi trường tích hợp nếu muốn chứng minh AI/cloud. Ảnh hiện chụp app thật profile offline, các sơ đồ/prototype có nhãn riêng.

## Build và kiểm tra

Nguồn: `content.py` và `build.py`. Cài `pip install -r submission/requirements.txt`, chạy `python submission/build.py` từ repo root, rồi `python submission/validate.py`. Font mặc định Arial trên Windows, DejaVu Sans trên Linux. Ảnh UI hiện có được giữ; generator không khởi động app hoặc gửi tài liệu tới provider. Muốn sửa thành viên, chỉnh team.json trước khi build.

Có thể mở bằng file://. Hoặc từ root repo: `python -m http.server 8085 --bind 127.0.0.1 --directory submission`, rồi vào http://127.0.0.1:8085. Static server này chỉ phục vụ bộ tài liệu; app API/web dùng cổng khác.

## Tra cứu nhanh

- [Gallery ảnh và sơ đồ](pdf/gallery.html), mỗi ảnh có nhãn nguồn và giới hạn.
- [Quan sát khi kiểm thử UI](demo/observations.md) và [biên bản kiểm tra](demo/verification.json).
- [Cấu hình cloud mẫu](demo/cloud.env.example) và [CORS R2 mẫu](demo/r2-cors.example.json), không chứa key thật.
- [Nguồn tham khảo](SOURCES.md) và [kế hoạch đánh giá người dùng](pdf/evaluation/protocol.md).
