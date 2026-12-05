# Plan 21 — UI refining cho tài liệu đa định dạng

Ngày 04/12/2026. Trạng thái: **đã nối viewer native và citation cho Markdown/DOCX/XLSX trong worktree; chưa hoàn tất toàn bộ HCI, responsive và keyboard acceptance**. Phụ thuộc [migration/SourceRegion](19-multi-format-migration-plan.md) và [logic đa định dạng](20-multi-type-file-handling-plan.md).

## 1. Mục tiêu và giữ đúng phạm vi

Một workspace, sidebar dự án/tài liệu, viewer phù hợp nguồn và hội thoại có citation. Người dùng không cần hiểu Docling, extraction, worker hay representation. Mỗi hành động có phản hồi ngay, đích rõ và dữ liệu còn sau reload khi đã lưu server.

Đã có PDF reader, chat/pending/stop/retry, data panel, sửa số/history, settings/theme và sidebar ghim/reorder trong code hiện tại. Plan này tinh chỉnh/tổng quát hóa những phần đó, không mô tả chúng như chưa có. Scene thư viện cũ đã được bỏ; không tạo lại tab Tài liệu trùng Workspace hoặc header upload trùng điểm tải lên trong dự án.

Không bổ sung payment/team/admin/audit-lab vào luồng chính. Trace kỹ thuật dành cho logs/diagnostic có quyền, không đưa vào canvas người dùng. Giữ thao tác kéo đổi thứ tự project và ghim hiện tại; không khôi phục drag tài liệu giữa projects đã được user yêu cầu bỏ.

## 2. Kiến trúc màn hình và bố cục

| Scene ID | Loại | Điểm vào/mục đích | Điểm ra/trạng thái giữ |
|---|---|---|---|
| UI-MF-01 | Workspace độc lập `/` hoặc route reader tương thích | Mở project/file hoặc trang chủ | Giữ selected file/version, chat, panel widths |
| UI-MF-02 | Empty/home state của workspace | Chưa chọn/chưa có tài liệu | Upload vào dự án hoặc chọn file, không route mới |
| UI-MF-03 | Upload/preparation state tại chỗ | Chọn file trong dự án | Progress/error/available, giữ sidebar/chat |
| UI-MF-04 | PDF/MD/DOCX/XLSX viewer variants | Selected format từ verified metadata | Chuyển file giữ view state riêng, không bốn scene độc lập |
| UI-MF-05 | Source detail/correction panel | Citation/ô số/Data action | Save/cancel/conflict, trả focus nguồn hoặc answer |
| UI-MF-06 | Chat turn states | Gửi/edit/retry/cancel/follow-up | Giữ turn IDs/order/history; không reset màn hình |
| UI-MF-07 | Dialogs phụ | Rename/delete/unsupported/hidden scope choice | Confirm/cancel, quay đúng opener |
| UI-MF-08 | Source version unavailable state | Citation lịch sử thiếu representation/original | Retry/download nếu có/return answer; không đổi version ngầm |

Desktop ≥1.440px: sidebar 248px (resize 224–320), workspace còn lại chia viewer/chat mặc định 62/38; chat 360–560px, viewer ít nhất 520px. Dùng CSS grid minmax(0,1fr), min-width:0 và một flex/grid owner rõ, tránh hardcoded absolute positioning làm chat trôi xuống sidebar.

1.000–1.439px: sidebar collapse mặc định 64px hoặc drawer, chat 340–420px và viewer phần còn lại. Nếu min widths không đủ thì tự chuyển single-pane tabs, không ép horizontal scroll toàn trang. <1.000px: tab Đọc/Hỏi đáp, một pane tại một thời điểm; sidebar drawer 280px tối đa 85vw. Citation chuyển tab đọc, có chip Quay lại câu trả lời. Mobile <640px: toolbar hai hàng compact; sheet tabs cuộn ngang, không thu bé ô để nhét toàn sheet.

App dùng height:100dvh; sidebar/list, viewer, chat messages có scroll container riêng. Header 56px; viewer toolbar 48px, chat header 48px; composer sticky ở đáy chat, tăng cao tối đa 160px rồi cuộn. Modal có max-height:calc(100dvh - 48px); menu dùng portal, không bị overflow sidebar cắt. Không có horizontal scrollbar ở body; bảng/grid/PDF có pan riêng.

## 3. Visual tokens và component chung

Tiếp tục font Plus Jakarta Sans đã có, verify đầy đủ glyph tiếng Việt; không thêm font CDN mới. UI body 14px/22px, label 13px/20px weight 500, heading 18px/26px weight 600, prose đọc tài liệu 16px/26px, metadata 12px/18px. Số liệu tabular-nums; formula/code dùng system monospace 13px/20px. PDF nguyên bản giữ font gốc.

| Token/role đề xuất | Light | Dark |
|---|---|---|
| --surface-app | #F6F7F9 | #131517 |
| --surface-panel | #FFFFFF | #1D2024 |
| --surface-raised | #FFFFFF | #272B30 |
| --surface-selected | #E9EEFF | #263655 |
| --text-primary | #18202A | #EEF1F5 |
| --text-secondary | #526071 | #B6C0CD |
| --border-default | #DEE3EB | #39414B |
| --action-primary | #3157D5 | #A9BDFF |
| --action-on-primary | #FFFFFF | #14244E |
| --status-warning | #8A4B00 | #FFD08A |
| --status-danger | #AD2828 | #FFB4AE |
| --source-highlight | rgba(245,190,40,.20) | rgba(245,190,40,.24) |

Map tokens về --rd-* hiện có trong một layer, không vừa giữ hardcoded màu cũ vừa thêm hệ màu song song. Verify contrast bằng browser/automated tool trên normal/hover/selected/error; bảng trên là giá trị thiết kế chưa được đo contrast trong app. Không dùng màu đơn độc cho loại tệp/trạng thái.

Spacing 4/8/12/16/24/32px; controls min-height 36px desktop, touch target ≥44px mobile; radius 8px controls, 12px panels, 16px dialogs. Border 1px. Focus ring 2px/action + offset 2px. Icon 16px toolbar, 20px nav; icon-only luôn có aria-label/tooltip. Shadow chỉ menu/modal; không làm mỗi bubble/card thành một khối nổi dày.

Transitions 120–180ms opacity/color, panel resize không transition width trong khi drag; project reorder hiện có khoảng 220ms, giữ reduced-motion. Loading dots/spinner dùng chung; không nhảy layout khi pending thành answer. Theme apply cả grid, Markdown tables, code, popover và empty/error states.

## 4. Toolbar và viewer theo loại nguồn

| Viewer | Toolbar visible | Interaction/source focus | Guardrails |
|---|---|---|---|
| PDF | Trang, +/- zoom, vừa chiều rộng, outline/thumbnails, search khi có | Pan/zoom, normalized bbox overlay cùng page surface | Không thay bbox bằng pixels màn hình; loading task/render race có cleanup |
| Markdown | Mục lục, tìm trong tài liệu, Nội dung/Mã nguồn, cỡ chữ | Block anchors và line span highlight; source mode có line numbers | Sanitize HTML, code read-only; không execute remote content |
| DOCX | Mục lục, tìm trong nội dung, cỡ chữ, original download trong menu | Paragraph/table order, merged cells, images, footnote anchors | Nhãn Nội dung Word; không tạo trang giả hoặc hứa giống Word layout |
| XLSX | Sheet tabs, ô địa chỉ, search, zoom grid, formula bar | Cell/range selection, sticky row/column headers, bounded window reads | Read-only workbook; correction riêng chat; raw/formula/cache tách biệt |

Không hiển thị các control không có nghĩa: MD không có page counter, XLSX không có fit PDF, DOCX không có rotate page. Toolbar overflow vào menu ở width hẹp, không đè title/profile. Filename truncate một dòng có tooltip; format icon/label và version context gần tên. File/action menu giữ Rename/Download/Delete; điểm upload nằm ở dự án/sidebar.

### Workbook chi tiết

Sheet tabs ở đáy viewer, formula bar ở trên grid. Name box hiển thị D14 hoặc D14:F18; nhập địa chỉ validate nội bộ sheet, không nhận URL/formula để execute. Cell selection có border + label, active cell dùng keyboard; arrow keys move, Shift+arrows mở rộng range, Enter mở chi tiết khi phù hợp, Esc bỏ selection. Khi focus composer không capture phím grid.

Ô công thức hiện formula và Kết quả lưu trong tệp; thiếu cache hiện — cùng nhãn Chưa có kết quả được lưu. Hidden sheet/rows không tự mở theo model nếu scope chưa được cấp; dialog chọn “Chỉ dữ liệu đang hiển thị”/“Bao gồm dữ liệu ẩn” khi câu hỏi cần. Ô gộp highlight whole merge nhưng data identity một anchor. Virtualization giữ sticky headers và focus có dự đoán; không mount 200.000 DOM cells.

## 5. Citation, chi tiết nguồn và correction

CitationLink nhận SourceRef chung (region/version/evidence revision). Trình tự: validate access→resolve SourceRegion→chọn đúng viewer/version→tải block/window→scroll→highlight→focus. Nếu đã ở đúng representation dùng cache; nếu response cũ không khớp current request token thì bỏ.

Nhãn người dùng: Trang 2; Doanh thu · dòng 24–28; Bảng Kết quả · hàng 3 cột 2; Q1!D14. Hover/focus có preview ngắn khi dữ liệu đã cache, không auto gọi AI. Click có feedback ngay, highlight giữ tới khi user chọn nguồn khác; người dùng có thể bỏ đánh dấu. Nhiều origins của một block có danh sách vị trí, không chỉ lấy bbox đầu.

Panel nguồn 360px desktop overlay hoặc thay một phần chat theo space, không làm viewer biến mất; mobile bottom sheet tối đa 85dvh. Thứ tự nội dung: nhãn/vị trí → trích đoạn/ô gốc → giá trị đang dùng → unit/kỳ/phương pháp → lịch sử → actions. Không hiện UUID/raw JSON cho người dùng phổ thông.

- Sửa mở form giá trị + lý do tùy chọn theo contract; preview parse và affected answers count khi backend cung cấp chắc chắn. Save pending ngay, success cập nhật chat overlay; conflict 409 giữ draft và nút Tải giá trị mới.
- Xác nhận đúng/Khôi phục số gốc chỉ bật khi backend capability verify/restore chạy thật; không giả nút action edit thành restore.
- Hiển thị rõ “Thay đổi chỉ dùng trong cuộc trò chuyện này”; original/raw source vẫn thấy. XLSX không gọi đây là sửa ô trong workbook.
- Tính lại answer giữ cùng card/message, hiển thị Đang cập nhật; chọn phiên bản V1/V2 sau RG-01 gate. Chưa có backend thì không dựng phiên bản giả hoặc gọi ask mới rồi gọi là revision.
- Source unavailable: giữ answer, ghi Không mở được nguồn của phiên bản này; Retry/Download original nếu có/Quay lại. Không redirect citation cũ sang file mới nhất.

## 6. Upload và chat

| Hành động | Phản hồi tức thì | Kết quả/khắc phục |
|---|---|---|
| Chọn file vào project | Hàng pending và tên file/format, progress bytes | Success đổi thành tài liệu thật; thất bại giữ retry/remove |
| File không hỗ trợ | Báo formats được phép trước upload nếu chắc chắn | Client validation chỉ hỗ trợ; server vẫn verify |
| File đang xác minh/chuẩn bị | Nhãn ngắn đúng stage, composer gõ/gửi được | Câu hỏi chờ dependency bounded, có Dừng |
| Enter câu hỏi | Turn user xuất hiện và pending assistant cùng vị trí | Không đợi provider mới hiển thị user; không reset chat |
| Dừng | Nút chuyển Đang dừng, gọi cancel server | Sau ack hiện Đã dừng; abort client không giả server đã dừng |
| Provider/parser lỗi | Error trong đúng turn, giữ câu hỏi | Retry theo idempotency hoặc Sửa câu hỏi, không lặp câu trả lời cũ |
| Đổi file | Viewer/chat state theo file, skeleton cục bộ | Không trắng toàn app, không response file A ghi vào B |

Enter gửi, Shift+Enter xuống dòng; composition tiếng Việt chỉ gửi sau commit, không double-send. Không cướp focus composer khi đang thao tác grid. Auto-scroll khi user vừa gửi hoặc đang theo dõi cuối chat; nếu đã cuộn lên thì hiện Có trả lời mới, không kéo xuống. Stop/retry/copy/edit icons có labels; copy chỉ khi answer hoàn tất.

Progress chỉ lấy từ bytes/stage thật; không phần trăm đọc toàn tệp giả hoặc câu “đang đọc toàn bộ” khi chỉ scope. Waiting lâu hơn dự kiến hiện thông báo có Dừng/Thử lại theo trạng thái backend, không spinner vô hạn. Thuật ngữ chuẩn: Tài liệu, Dự án, Cuộc trò chuyện, Nguồn, Số liệu; tránh đổi qua lại phiên/session/chat trong cùng scene.

## 7. Ma trận chuyển trạng thái

| Hiện tại | Thao tác | Tiếp theo | Giữ dữ liệu |
|---|---|---|---|
| Home | Upload vào dự án | Pending rồi viewer đúng format | Project selection, upload intent |
| Viewer A | Chọn B | Viewer B + chat B | Scroll/zoom/sheet/chat A theo version |
| Chat | Citation | Viewer focus/source panel | Message anchor, draft composer |
| Nguồn | Quay lại câu trả lời | Chat focus đúng turn | Source highlight/view state |
| Edit source | Cancel | Nguồn read-only | Không commit; giữ focus opener |
| Edit source | Save success | Giá trị mới + affected state | Original và lịch sử cũ |
| Edit source | Conflict | Form có draft + current value | Không overwrite draft tự động |
| Answer stale | Tính lại | Pending trên cùng card rồi revision mới | V1/input snapshots, message order |
| Historical source | Missing | Unavailable state | Answer/history vẫn đọc được |
| Upload | Cancel | Cancel pending/ack | Không tạo row fake thành ready |
| Narrow viewport | Citation | Tab Đọc | Nút Quay lại và chat position |
| Logout | Confirm | Auth/guest flow hiện có | Xóa private caches, không rò user trước |

## 8. Components và thứ tự triển khai

```text
features/source-viewer/
  SourceViewer.jsx              Dispatch/lazy boundaries
  SourceToolbar.jsx             Shared title/context + format controls
  SourceOutline.jsx             Blocks/sheets navigation
  SourceFocusController.js      Resolve/load/focus/return contract
  CitationLink.jsx              Ref-based link + loading/error
  viewers/MarkdownViewer.jsx
  viewers/WordViewer.jsx
  viewers/WorkbookViewer.jsx
  viewerState.js                Per-account/version presentation state
shared/ui/                      Dùng buttons/menu/dialog hiện có; bổ sung khi cần
```

PDF giữ PdfStage, không move file chỉ để tổ chức cây. ReaderApp compose viewer/chat/panel thay vì thêm nhánh parser/format sâu vào app component. REST client/cache giữ shared/api; UI không đọc R2 secret hay parse workbook nặng trong main thread.

| Task | Phụ thuộc | Đầu ra |
|---|---|---|
| UI-01 inventory/layout | SourceRegion contract | Các lỗi overlap thực tế, layout tokens/breakpoints, screenshot baseline |
| UI-02 shared shell | UI-01 | Grid/scroll/resize/menus portal, keyboard/focus |
| UI-03 source resolver controller | MIG-04 + HND API fixtures | Version-bound citations, stale fetch guards, return-to-answer |
| UI-04 viewer variants | UI-02/03 | MD/Word/Workbook theo từng HND slice; lazy load/error boundaries |
| UI-05 upload/status/copy | HND-01/03 | Format icons/capability, ngôn ngữ/pending/cancel đúng |
| UI-06 correction/history | UI-03 + RG-01 | Verify/restore/recalc revision thật, 409 draft handling |
| UI-07 theme/responsive | UI-02..06 | Dark/light consistency và narrow layout |
| UI-08 latency/usability acceptance | UI-07 + HND-10 | Browser recordings/screenshots, timings, blockers |

## 9. HCI và acceptance quan sát được

HCI (tương tác người–máy) được kiểm bằng hành vi, không chỉ cảm giác giao diện đẹp.

| ID/tiêu chí | Cách nghiệm thu |
|---|---|
| UI-AC01 trạng thái rõ | Upload/question/cancel có phản hồi visible ≤100ms sau event; backend chậm không làm trắng trang |
| UI-AC02 control đúng ngữ cảnh | Mỗi format chỉ hiện controls dùng được; không có button bấm không phản hồi |
| UI-AC03 nguồn đúng | Bấm citation mở đúng version/block/sheet/cell; label trùng nguồn thực |
| UI-AC04 bảo toàn thao tác | A→B→A giữ view/draft/chat; stale request không đổi B; reload giữ dữ liệu server |
| UI-AC05 lỗi có recovery | Parser/provider/source missing/409/offline có next action, giữ draft/câu hỏi |
| UI-AC06 user control | Dừng ack đúng, cancel không gửi ngầm; không auto-scroll khi đọc chat cũ |
| UI-AC07 consistency | Cùng tên/action/icons/theme/spacing ở toolbar/panel/settings/menu |
| UI-AC08 keyboard | Focus order sidebar→toolbar→viewer→chat, grid phím không chặn composer; Escape/return focus đúng |
| UI-AC09 responsive | 390/768/1024/1440/1920px không overlap/body horizontal scroll; bảng có scroll riêng |
| UI-AC10 visual readability | Tiếng Việt đủ glyph, light/dark labels và highlights đo contrast; status không chỉ màu |
| UI-AC11 latency/cache | Warm citation <500ms/window <200ms mục tiêu, cold window <2s; ghi số đo p50/p95 |
| UI-AC12 chart/table fidelity | Merge anchor/ranges giữ; percent/formula cache visible; PDF highlight không lệch khi zoom |

Các ngưỡng tốc độ là target cần đo, không phải kết quả hiện tại. Tooltips không thay aria-label; disabled có lý do khi user cần hiểu. Loading error focus không tự nhảy gây mất vị trí.

## 10. Kịch bản browser QA và cổng demo

1. Login user A; tạo project, upload cùng dataset bằng PDF/MD/DOCX/XLSX, đúng icons/viewers; mở lại sau reload.
2. Hỏi lookup/growth, quan sát turn xuất hiện ngay; bấm citation và quay về đúng answer; kiểm nguồn với fixture golden.
3. Workbook chọn sheet/range/ô merged, hỏi về vùng; kiểm unit/formula/cache; thử hidden scope và missing value.
4. Sửa evidence→conflict/cancel/save→recalc đúng card→xem V1/V2; chỉ chạy sau RG-01 verified.
5. Chuyển file nhanh/mất mạng/parser fail/provider timeout/stop giữa chừng; không reset/reorder/duplicate chat.
6. Kiểm desktop/narrow/mobile light/dark, IME tiếng Việt, keyboard, panel/menu không che; đổi cỡ chữ/zoom vẫn focus đúng.
7. Logout/login B; private content/cache không xuất hiện; 401 source/file có recovery hợp lý.

Component tests cho dispatch/controller/states; E2E có backend test thật cho flow; visual snapshots/recordings review tại viewports trên, không xem screenshot đẹp là chứng minh backend đúng. Bộ mock chỉ phục vụ phát triển. Demo chỉ bật format có capability và acceptance pass; không show UI thao tác backend chưa hỗ trợ.

## 11. Trạng thái triển khai hiện tại

### Cache và thao tác tải lại

- API không cho HTTP cache lưu PDF gốc hoặc dữ liệu nguồn riêng tư (`private, no-store`); các response thay đổi theo cookie/authorization.
- UI giữ tối đa 12 cửa sổ nguồn trong RAM 3 phút. Nút tải lại xóa cửa sổ của tài liệu trước khi gọi API, tránh dùng lại dữ liệu lỗi thời.
- Coverage Excel truyền vào model ghi rõ range đã đọc và các range/cell bị bỏ qua hoặc không đọc được. Câu trả lời phải nêu giới hạn nếu coverage không đầy đủ.

- Workspace chọn viewer theo `source_format`: PDF giữ PDF.js; Markdown/DOCX hiển thị đoạn văn và bảng native; XLSX có sheet tabs, đọc range nhỏ, merged cells, công thức/cache và chi tiết ô.
- Citation văn bản giữ locator theo đoạn/bảng; citation XLSX giữ sheet/cell và mở cửa sổ ô quanh nguồn. Citation văn bản nằm ngoài trang đầu tải đúng trang nguồn theo offset.
- Chưa hoàn tất responsive mobile/tablet cho mọi panel, điều hướng bàn phím đầy đủ trong grid, thông báo lỗi/khôi phục cho mọi viewer và browser QA. Các gate tại mục 10 vẫn chưa chạy.
- Đã thêm request sequence guard cho tải source và phân trang nội dung để response cũ không ghi đè document/view mới. Guard này chưa thay browser acceptance về đổi file liên tục, mất mạng và retry.
- Viewer dùng cửa sổ 40 vùng nguồn, phối hợp `next_offset` từ server thay vì giả định mỗi response luôn đủ 300 vùng; khi mở citation ngoài cửa sổ hiện tại, tải vùng lân cận và giữ trang đang đọc. Khoảng nội dung chưa tải được đánh dấu rõ. API giới hạn tối đa 64 region và khoảng 768 KiB cho phần regions.
- Bảng Markdown/DOCX dùng `<th>` cho header có provenance, có caption trợ năng, cuộn ngang riêng và target điều khiển tối thiểu 44px ở mobile. Định dạng chưa có viewer có trạng thái hỗ trợ rõ, không bị hiểu nhầm thành Markdown.
- Trang nguồn được cache trong RAM theo session/document/version/representation/offset, tối đa 12 trang trong 3 phút; cache không ghi nội dung sang localStorage. Đăng xuất/đổi danh tính và xóa tài liệu sẽ xóa cache, có thông báo qua BroadcastChannel để tab khác cũng xóa.
- Chưa đo latency thực, chưa chạy keyboard/responsive/browser acceptance; giới hạn 40 region là kích thước cửa sổ giao diện, không phải kết quả benchmark.
- Response/UI đã được chặn kích thước, nhưng request đầu vẫn phụ thuộc artifact JSON nguyên tệp: backend tải và parse toàn bộ artifact khi cache miss trước khi cắt trang. Muốn cold load nhanh thật cần chia artifact theo block/page/tile và đọc đúng partition; chưa triển khai bước đó.
