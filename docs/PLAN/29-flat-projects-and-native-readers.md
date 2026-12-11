# 29 — Dự án phẳng và trình đọc tài liệu liên tục

Ngày triển khai: 11/12/2026. Phạm vi theo yêu cầu: bỏ thư mục con trong dự án; đổi vị trí tương đối của file trong cùng dự án; cải thiện Word, Markdown và Excel.

## 1. Quyết định và ranh giới

| Nội dung | Quyết định |
|---|---|
| Dự án | Vẫn là đối tượng có kiểm owner trong PostgreSQL. Không đổi quyền sở hữu hoặc quan hệ tài liệu/chat. |
| Thư mục con | Bỏ cây, menu tạo/sửa/xóa/chọn thư mục khỏi reader chính. Mọi tài liệu cũ, kể cả đang thuộc thư mục lồng nhau, hiển thị trực tiếp trong dự án đúng một lần. Không xóa bản ghi folder hay file cũ để đổi cách trình bày. |
| Thứ tự file | Tùy chọn hiển thị trên trình duyệt, theo account + project. Không gọi API chuyển file, không tải lại object R2, không đổi document_id/session_id, folder_id hoặc lịch sử câu trả lời. |
| Tương thích | Backend folder API và dữ liệu legacy giữ nguyên để tránh mất dữ liệu và không ép các client khác đổi ngay. Frontend chính không gọi folder API khi mở/thu gọn dự án hoặc upload. |
| Word | Theo yêu cầu đã làm rõ: dựng trực tiếp file `.docx` gốc với docx-preview, giữ font/bảng/ảnh/header/footer/page break mà renderer hỗ trợ; khung giấy cuộn liên tục, fit/zoom. Không dùng danh sách đoạn trích làm bản xem mặc định. |
| Markdown | Artifact đọc có typography, heading, bảng, danh sách, liên kết, khối mã. Parser render thành React, không thực thi HTML trong file; ảnh ngoài chỉ hiện nhãn, không tự tải từ host bên ngoài. |
| Excel | Đọc font, fill, borders, alignment, kích thước hàng/cột từ workbook và number format để dựng sheet theo file gốc; giữ range/ô gộp/citation. Không tính lại công thức hoặc biến đổi giá trị gốc. |

## 2. Sắp xếp file

`ProjectDocuments` nhận danh sách đầy đủ thuộc dự án; bộ lọc chỉ ảnh hưởng các hàng đang hiển thị. `useDocumentLayout` lưu mảng document ID tại `sourcelens-document-order:{account}:{project}`. Không lưu tên file hay nội dung trong tùy chọn này. Đây là lựa chọn trên từng trình duyệt, chưa đồng bộ giữa các thiết bị.

- Kéo từ hàng tên file, không cần bấm đúng một tay nắm nhỏ. Vạch chèn cho biết vị trí trước/sau; chấp nhận khoảng trống trong danh sách và sau hàng cuối.
- Chỉ chấp nhận drag bắt đầu trong cùng component/dự án. Thả vào dự án khác hoặc kéo file từ hệ điều hành không làm đổi quan hệ.
- Menu file có `Đưa lên`, `Đưa xuống`; vô hiệu hóa ở đầu/cuối. `Alt + ↑/↓` là cách tương đương bằng bàn phím; focus và tài liệu đang mở không đổi.
- Hủy drag không ghi thứ tự. Click phát sinh ngay sau drag không mở nhầm tài liệu.
- Sắp xếp khi tìm kiếm đặt file tương đối với hàng nhìn thấy; giữ tất cả file bị ẩn. Không lưu danh sách đã lọc đè lên danh sách đầy đủ.
- File mới vẫn xuất hiện; ID của file đã xóa không tạo hàng giả. JSON hỏng hoặc storage bị chặn không làm crash ứng dụng.
- Tách key theo tài khoản/dự án; thay đổi từ tab khác cập nhật qua storage event. Chỉ ghi thứ tự khi người dùng thực hiện di chuyển.
- Dùng chuyển động FLIP 200 ms; tôn trọng `prefers-reduced-motion`. Có thông báo kết quả trong live region.

## 3. Word gốc và artifact Markdown

### Word

Mặc định đọc bytes `.docx` gốc bằng bộ tải có xác thực/cache riêng theo identity và phiên bản. `docx-preview` được import khi mở Word; không chờ extraction để bắt đầu xem. Không lấy các `source_regions` rồi ghép thành “Đoạn 1, Đoạn 2”.

Nội dung giữ style trong file: font, cỡ chữ, màu, paragraph/table style, ô gộp, lề, header/footer và ngắt trang mà renderer hỗ trợ. Các trang giấy nằm liên tục trong một vùng cuộn; thanh công cụ có `Vừa chiều rộng`, zoom 50/75/100/125/150/200% và `Tải tệp gốc`. Không ép font/cỡ chữ của giao diện lên nội dung Word. Vị trí cuộn, fit và zoom được giữ trong reader memory theo owner/chat/document/version.

Nội dung được dựng trong iframe sandbox không cho script. CSP chỉ cho style nội bộ và ảnh/font nhúng dạng data/blob; chặn tài nguyên ngoài, form và base URL. Tắt altChunk HTML. Không gửi file sang trình xem Office hoặc Google. Retry giữ CSP và xóa style từ lần render dở trước. Chuyển identity hoặc xóa đúng file hủy việc tải và chặn publish muộn.

Citation lấy source detail có kiểm quyền và version, sau đó đối chiếu locator cùng nội dung trên bản xem gốc. Paragraph bị trùng và chưa có cách phân biệt chắc chắn không được chọn bừa theo ordinal, vì ngắt trang có thể tách paragraph. Khi chưa định vị được, hiển thị trích đoạn đã xác minh cùng giải thích và `Thử lại`; không dựng bbox PDF giả.

### Markdown

Artifact có thanh `Mục lục`, `Cỡ chữ` 14/16/18/20 px và `Vị trí nguồn`. Nhãn kỹ thuật theo đoạn/dòng mặc định ẩn; vẫn chọn được căn cứ bằng nút tương ứng. Nội dung ở giữa, rộng tối đa 920 px; bảng rộng và khối mã cuộn bên trong, không làm cả trang tràn ngang.

Mục lục chỉ liệt kê heading đã tải, có giải thích khi chưa có heading. Chọn mục cuộn tới khối và chuyển focus; trên mobile đóng mục lục sau khi chọn. Parser React hỗ trợ GFM, không thực thi HTML hoặc tự tải ảnh từ URL ngoài. Lỗi tải renderer có văn bản tạm và retry rõ ràng.

API lấy từng cửa sổ nguồn. Khi gần cuối phần đang đọc, IntersectionObserver tải cửa sổ tiếp theo. Không tải trước toàn bộ file. Lỗi giữ phần đã mở và có `Thử tải tiếp`; trình duyệt không có observer vẫn dùng nút tải thêm. Cửa sổ citation tách rời không tự chèn các đoạn trước anchor đang xem. Locator source gốc được giữ nguyên.

## 4. Excel theo định dạng workbook

Reader là sheet có nhãn hàng/cột, tab trang tính, thanh địa chỉ và thanh `fx` hiển thị giá trị/công thức đang chọn. API trả dữ liệu nguồn và `presentation` riêng: font, màu, fill, borders, alignment, width/height và hidden. Presentation không phải fact, không làm đổi ID hoặc giá trị/công thức gốc.

- Dùng number format của workbook khi hiển thị số, phần trăm, ngày và currency; giữ raw/cached/formula để dẫn nguồn/tính toán. Số quá 15 chữ số có nghĩa hoặc không an toàn với JavaScript giữ display gốc, không tự làm tròn qua float.
- Ô công thức không có cached value hiển thị trống kèm giải thích khi chọn; không giả kết quả 0 hoặc tự tính lại workbook.
- Ô gộp giữ anchor và span trong phần đang xem. Anchor ở hàng/cột ẩn nhưng còn trong cửa sổ vẫn cung cấp nội dung/style cho phần gộp hiển thị. Anchor ngoài cửa sổ có nút mở ô gốc.
- Hàng/cột ẩn mặc định tuân theo file; `Hiện hàng/cột ẩn` chỉ đổi view, không ghi vào workbook. Citation tới ô ẩn tạm mở hàng/cột liên quan và có nhãn rõ; bỏ chọn thì quay lại chế độ trước.
- `Ngắt dòng ô` và `Hàng gọn` là tùy chọn xem, không thay đổi workbook hoặc gọi API mới. File gốc có nền/màu riêng; chrome/toolbar theo theme của ứng dụng.
- Range vẫn tối đa 64 hàng × 16 cột mỗi request; mặc định A1:P32. File rộng cuộn trong reader, không kéo tràn toàn trang.

Không dùng các thẻ trích xuất thay bảng tính gốc. Chưa có mục tiêu thay thế Excel editor hoặc chạy macro; limitations renderer được ghi ở mục 8.

## 5. Tiêu chí nghiệm thu

| ID | Điều kiện quan sát/kiểm tra |
|---|---|
| F01 | Dự án có tài liệu trong thư mục cũ hiển thị toàn bộ file trực tiếp, không trùng; không còn nút tạo/chọn thư mục; không gọi folder API. |
| F02 | Đổi thứ tự bằng menu, bàn phím, kéo đầu/giữa/cuối; có vạch chèn; file đang mở và focus không đổi. |
| F03 | Reload/remount giữ thứ tự; tài khoản/dự án khác có tùy chọn riêng; file mới/xóa vẫn đúng. |
| F04 | Cross-project/external drop/hủy drag không đổi membership, session, file gốc hoặc dữ liệu câu trả lời. |
| F05 | Tìm kiếm rồi di chuyển không làm biến mất file ẩn; storage lỗi không crash. |
| R01 | Word mở original khi extraction còn queued; giữ font/màu/style, bảng gộp, lề, đầu/chân trang và ngắt trang thủ công; cuộn liên tục, fit/zoom; không có thẻ “Đoạn 1/2”. |
| R02 | Markdown có danh sách/bảng/khối mã/link; không thực thi HTML hoặc tự tải ảnh ngoài; vẫn chọn đúng căn cứ. |
| R03 | Chỉ tải thêm khi gần cuối viewport; lỗi giữ nội dung đang mở, citation ưu tiên hơn vị trí đọc cũ. |
| R04 | Excel giữ kiểu ô/kích thước/number format/ô gộp/hàng-cột ẩn; zero và cached formula đúng; citation ô ẩn có giải thích; tùy chọn view không ghi source hoặc gọi API mới. |
| R05 | Desktop/mobile, sáng/tối: không chồng toolbar, không tràn toàn trang; bảng rộng chỉ cuộn trong reader; focus nhìn thấy. |

## 6. Kiểm chứng và phần tiếp tục

Regression bổ sung: `ProjectDocuments.test.jsx`, `NativeReaderRefinement.test.jsx`; cập nhật Sidebar regression theo yêu cầu mới. `ReaderApp.test.jsx` chờ lỗi API được render thay vì giả định lỗi xuất hiện đồng bộ ngay sau click.

Kết quả test và browser được bổ sung sau khi chạy; không coi assertion jsdom là bằng chứng pixel. Các gate revision graph native, context AI, chart/OCR và conflict PR deploy thuộc kế hoạch riêng, không dùng chúng để thu nhỏ hoặc đổi tiêu chí UI ở trên.


## 7. Làm rõ bản xem gốc — yêu cầu 11/12

Yêu cầu này thay thế phần mô tả Word có cấu trúc ở mục 3. `WordOriginalViewer` đọc original qua `loadDocumentBytes`, độc lập trạng thái extraction; renderer được tải theo nhu cầu. Tài liệu đặt trong iframe sandbox không cho script, CSP chặn kết nối/ảnh/font ngoài; tắt altChunk HTML và các liên kết thực thi. Citation chỉ đánh dấu khi locator và nội dung gốc khớp, không suy ra tọa độ trang giả hoặc chọn bừa một đoạn bị trùng.

Excel `/sheets/{sheet_name}/range` thêm `presentation` tách khỏi immutable source region: `styles`, `cell_styles`, `rows`, `columns`, `defaults`. Không thêm style vào fact hoặc thay region ID; không cần migration database cho payload trình bày trên request này. CSS chỉ nhận các thuộc tính cho phép. SSF dùng cho hiển thị format số; giá trị raw/cached/formula giữ nguyên, số quá lớn không được làm tròn qua float. XML dimensions chỉ giữ phần giao với range đang đọc.

Kiểm chứng cuối lượt:

| Kiểm tra | Kết quả thực chạy |
|---|---|
| Full frontend `npm.cmd test --prefix apps/web` | **59 file / 440 test qua**, 0 fail |
| Word renderer/lifecycle | 2 file / 10 test qua, gồm ZIP OOXML với docx-preview thật, retry/thu hồi quyền/zoom/citation/vị trí đọc |
| Unit + contract backend `scripts/run_backend_skeleton_tests.py` | **756 qua / 4 bỏ qua** |
| XLSX native + presentation mục tiêu | **6 qua** |
| Reference flow `scripts/run_flow_tests.py` | **13 qua / 150 liên kết thiết kế được kiểm tra**; bytes fixture mock được khôi phục sau generator |
| Production frontend build | Qua; còn cảnh báo bundle chính >500 kB |
| `git diff --check`, Black hai file Python mới | Qua |

Bốn test backend bỏ qua: thiếu fixture S2 ngoài checkout; chưa cài Tesseract binary; chưa cài pdfplumber; test cô lập bộ nhớ Calculator Windows đã chủ động deferred theo yêu cầu trước. Không coi những trường hợp này đã pass.


HTTP thật trên PostgreSQL + storage QA tách biệt: upload hai file Word/Excel giả lập, tải lại xác minh SHA-256 nguyên gốc, range Excel trả 32 ô/5 style, giữ zero/raw/cached formula/merged/hidden/dimensions. Download không có đăng nhập nhận 401. Đây là QA local, không phải smoke Supabase/R2 live.

Browser đã kiểm menu/remount và Word indexed ở lượt trước; không dùng bằng chứng đó để chứng nhận Word renderer mới. Lượt Computer Use sau bị người dùng dừng bằng Escape. Acceptance hình ảnh tệp thật/mobile/sáng-tối và drag bằng chuột trên browser cho bản mới vẫn mở.

Thư viện và giới hạn: [docx-preview](https://github.com/VolodymyrBaydalka/docxjs) dựng DOCX thành HTML; layout phức tạp/font không có trên máy có thể khác Word. Không dùng giới hạn này để quay về các thẻ đoạn trích; cần kiểm tệp thật và báo lỗi rõ khi không dựng được.


## 8. Giới hạn hiển thị cần biết

- DOCX dựng HTML từ OOXML; font không có trên thiết bị, tự phân trang theo chiều cao, floating shape, SmartArt và layout Word phức tạp có thể khác bản desktop. Kiểm thử đã xác nhận ngắt trang thủ công, không xác nhận pixel-identical cho mọi file.
- XLSX chưa dựng đầy đủ conditional formatting, gradient fill, rich text, xoay chữ, ảnh và biểu đồ nhúng. Số/công thức/locator gốc không được sửa để che giới hạn trình bày. Viewer mở sau khi manifest XLSX sẵn sàng; luồng xem XLSX trước extraction còn là hạng mục riêng.
- File dài/ZIP lớn cần đo thời gian render và heap trên browser thật; test DOM không đại diện cho tốc độ vẽ hoặc nghiệm thu hình ảnh.
- API/backend folder legacy giữ tương thích; không xóa folder DB để đạt giao diện phẳng.
- Thứ tự file là cấu hình trình duyệt, chưa đồng bộ thứ tự qua thiết bị khác.
