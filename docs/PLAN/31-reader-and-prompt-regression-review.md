# Kiểm chứng reader, prompt và citation — 11/12/2026

## Phạm vi và trạng thái

Bản thay đổi gồm dự án phẳng, sắp xếp file trong dự án ở trình duyệt, trình đọc Word gốc, Markdown, định dạng Excel và nền prompt/context có version. Đây không phải bản hoàn tất orchestrator nhiều bước hoặc bằng chứng chất lượng model đã đạt nghiệm thu. Mục tiêu mở rộng Plan 30 đã dừng; A04–A09 là backlog, chưa được thực thi đầy đủ.

## Sửa lỗi đã có kiểm thử

- Chat render bảng Markdown bằng table semantic, cuộn ngang, inline code và code block. Số có nguồn trong ô vẫn click được; chữ số trong đường dẫn API đặt trong code không bị biến thành chip số liệu.
- Native citation không âm thầm nhận một citation hợp lệ rồi bỏ citation sai còn lại trong cùng ý. Quote ghép các ô liền nhau trong cùng hàng chỉ được tách khi khớp nguyên văn toàn bộ ô, đúng tài liệu/phiên bản/bảng/hàng. Không ghép khác hàng hoặc đổi số. Quote sai được sửa tối đa một lần trong cùng deadline; lỗi còn lại có warning và bộ đếm trace.
- Table context gửi model tham chiếu index của sources thay vì lặp UUID; vẫn giữ ô, hàng/cột, span, merge anchor, header labels/edges và coverage. Canonical schema không đổi; không tạo bản sao nội dung mới trong PostgreSQL.
- PDF citation có `boxes` từng fragment chuẩn hóa, giữ `bbox` để tương thích. Không dùng vùng ghép đầu/cuối không kiểm chứng. Tọa độ theo trang đã xoay; UI ưu tiên fragments. Quote lịch sử có ký tự điều khiển được báo chữ chưa rõ và cho mở bản gốc, không viết lại snapshot lịch sử.
- Markdown khôi phục vị trí sau khi formatter lazy sẵn sàng; `aria-busy` thể hiện trạng thái tải. Test phải chờ layout sẵn sàng, không coi thời điểm plain text vừa paint là định dạng cuối.

## Rollout prompt và Unicode

`REPORT_QA_PROMPT_PROFILE=stable` là mặc định: prompt ngắn dựa trên protocol đang thực chạy, có version/hash. `experimental` giữ các bundle v2 để so sánh có kiểm soát. Không đổi provider/model/key, timeout hoặc schema database trong thay đổi này.

PDFium giải mã lại được 92 ký tự lỗi trong mẫu PDF thật về 0. Tuy nhiên, chữ đọc rõ không chứng minh model ghép đúng nhãn với số trên trang nhiều cột. Vì vậy **thay toàn văn context bằng PDFium mặc định tắt**, chỉ bật thử bằng `REPORT_QA_PDF_UNICODE_FALLBACK=1`. Tìm vị trí quote bằng PDFium vẫn được sử dụng khi định vị nguồn; không thay original/extraction bất biến.

## Kiểm thử live có sự cho phép

Chỉ gửi hai tài liệu/câu hỏi đã được người dùng cho phép tới Gemini `gemini-3.5-flash-lite`; không tạo tin nhắn hoặc sửa dữ liệu. Kết quả và payload riêng nằm dưới `runtime/prompt-quality/`, không đưa vào Git. Đây là kiểm thử prompt/pipeline trực tiếp, không phải browser E2E; không đọc biểu đồ bằng DePlot/vision trong phép so sánh này và history để trống để cô lập câu hỏi.

| Phép đo | Kết quả quan sát | Giới hạn |
|---|---|---|
| So sánh đầu với context cũ | Native baseline 5,159 s, experimental 4,651 s; cả hai đủ 9/9 endpoint. PDF khoảng 1,4 s. | Một lượt mỗi biến thể, không phải p50/p95. |
| Native với context nén | Stable 8,686 s, experimental 4,319 s; cả hai đủ 9/9 endpoint, một provider call, không bỏ claim. | Không chứng minh prompt ngắn luôn nhanh hơn. |
| Request native | 50.294 ký tự trước; 32.301 với stable/context nén. | Giảm payload không đồng nghĩa giảm latency tương ứng. |
| PDF với context PDFium | Stable 2,626 s, experimental 1,977 s; **cả hai chưa trả đúng tiêu chí lớn nhất**. | Chưa đạt chất lượng; fallback context được giữ opt-in. |
| Log hai request lỗi gốc | HTTP nhận câu hỏi mất 11–15 s; model khoảng 1,5–3,5 s. | Chưa phân rã load session, sync graph, commit/job/pool wait; chưa sửa nút thắt này. |

Không suy ra chất lượng tổng thể từ việc JSON đúng schema hay test mock qua. Cần bộ câu hỏi lớn hơn kiểm đúng/sai, scope so sánh, nhãn–số đa cột, công thức và latency từng chặng. Hai mẫu live chưa đủ nghiệm thu toàn bộ AI.

## Việc còn tồn tại

1. Profile API nhận câu hỏi và bỏ replay graph không cần thiết khi enqueue; bảo toàn atomic transaction, owner, idempotency, sequence và lease/revision fence. Chưa triển khai trong PR này.
2. Xác minh đầy đủ các chỉ tiêu cùng đơn vị/phạm vi khi hỏi lớn nhất; giữ vị trí và liên kết nhãn–số trên layout đa cột. Không chỉ sửa prompt hoặc làm sạch chữ.
3. Executor nhiều bước, calculator native và answer artifacts chart/diagram v2 chưa hoàn tất.
4. Word browser có thể khác Microsoft Word về automatic pagination/font; cần nghiệm thu hình ảnh thật. Markdown chia trang nguồn, không chỉnh sửa tệp gốc. Excel chưa thực thi lại công thức, macro hoặc file .xls cũ.
5. Sắp xếp file chỉ là preference theo tài khoản/dự án/trình duyệt; chưa đồng bộ thứ tự giữa các thiết bị.

## Kiểm thử code

Backend trước đóng gói PR: 880 qua, 4 skip trong unit/contract/session API. Frontend: **444/444 test trong 60 file qua** (`npm test -- --maxWorkers=4`); build production qua, còn cảnh báo main chunk khoảng 644,5 kB. Reference flow 13/13 qua và 159 liên kết thiết kế được kiểm tra. Test lazy Markdown chờ trạng thái formatter sẵn sàng; không bỏ assertion vị trí đọc. Skip backend gồm fixture ngoài checkout, Tesseract/pdfplumber thiếu và Windows memory isolation đã được hoãn. Không apply migration hoặc thay dữ liệu live trong lượt đóng gói này.
