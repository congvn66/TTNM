# Kiểm thử reader, cache và đa định dạng — 05/12/2026

## 1. Môi trường và phạm vi

Branch `aaron/sidebar-projects`, Chrome/Playwright 1500×950 và 390×844, Uvicorn + worker Windows, Supabase + R2 cấu hình thật. Dùng tệp mock Markdown/Word/Excel, PDF tổng hợp và `Benchmark.pdf` từ Downloads với cho phép rõ ràng của người dùng. Test state/cookie và screenshot chỉ ở thư mục runtime/tmp bị gitignore.

Đây là một đợt sửa tiếp Plan 22, không phải kết luận mọi hạng mục production đã hoàn tất.

## 2. Nguyên nhân và sửa đổi

| Vấn đề đã xác minh | Cách sửa |
|---|---|
| Mở connection Supabase mới mất 2.417 ms; auth và repository mở riêng | Pool kết nối có giới hạn cho auth/revision/runtime stores. Không cache quyết định phân quyền. |
| Word/Markdown fail sau khi parse thành công | Worker thật báo `source_regions_bbox_check`. Adapter gửi JSON `null` thay SQL `NULL` cho bbox không tồn tại. Bind Python None trực tiếp; giữ constraint PDF, thêm regression. Retry mock trên DB thật đã ready. |
| Mỗi mount PDF lại tải binary | Cache ArrayBuffer trong RAM tab; đưa bản sao riêng cho PDF.js để buffer gốc không bị worker transfer/detach. |
| Chat rỗng trong lúc chờ GET khi mở lại | Hiển thị snapshot cùng account/document ngay, refresh ở nền; response của account/document cũ bị bỏ. |
| Excel phải đọc range lại | Cache theo session/document/version/representation/sheet/range. Đổi sheet không trình bày dữ liệu cũ dưới tab mới. |
| Pointer bản trích xuất bị suy ra từ version | Đọc active representation cùng metadata; dùng artifact key/hash/representation id đã lưu làm pointer và key cache. |
| Cache source không clear nếu viewer unmounted | Listener cấp module và BroadcastChannel; không ghi response cũ vào cache sau identity change. |
| PDF task trả về sau unmount | Hủy render/thumbnail, đợi render settle trước destroy; không áp text response sau cancel, không nuốt lỗi render thật. |
| Tất cả thumbnail PDF được render ngay | Dùng IntersectionObserver để render vùng đang thấy và phần gần đó; giảm áp lực lên PDF worker khi tài liệu nhiều trang. |
| Sau restart còn traceback từ code cũ | Xác minh và dừng hai process spawn của worker cũ. Khi restart phải quản lý cả process tree. |

Markdown inline bold/emphasis/code được render bằng React, không chạy HTML trong tài liệu. Word/Markdown hiển thị paragraph/table; Excel hiển thị sheet/range/ô gộp/zero/percentage.

## 3. Cache và pool

- PDF: RAM tab, tối đa 4 tệp/tổng 48 MiB, TTL 60 giây; không ghi binary vào localStorage/IndexedDB/service worker. Tệp quá quota không giữ. Xóa khi identity/document-deleted trong cùng tab và qua BroadcastChannel. Response cũ bị bỏ khi identity đổi. Server revoke có thể mất tối đa TTL với bản đã tải.
- Source: 12 page, TTL 3 phút, key gồm session/document/version/representation/hash. Refresh xóa page/range.
- Excel range: staleTime 60 giây, gcTime 3 phút; clear khi identity đổi, kể cả viewer không mounted.
- Chat: snapshot tách account/session/document, GET mới refresh nền khi stale. Chưa có chat delta/cursor.
- Pool: cài `[postgres]` gồm `psycopg-pool`; mặc định bật. Mỗi process/chế độ autocommit có pool riêng: min 0, max 4, max_waiting 32, checkout 10s, idle 60s, lifetime 300s. Mỗi checkout có transaction riêng; không chia sẻ connection đồng thời giữa owner/thread. `prepare_threshold=None` tương thích transaction pooler. Có thể chẩn đoán bằng `DATABASE_POOL_ENABLED=false`.
- Queue, một số library/upload repository và health probe vẫn có đường mở connection riêng; chưa tối ưu toàn bộ đường DB.

## 4. Số đo quan sát

PDF đo đến khi `renderTask.promise` hoàn tất, qua marker `data-rendered-page`; không chỉ chờ canvas được cấp kích thước. Đây là mẫu nhỏ, không phải p50/p95 hay load test.

| Thao tác | Thời gian |
|---|---|
| Benchmark.pdf, mở trong lượt đo đầu | 1.397 ms |
| Benchmark.pdf, hai lần quay lại | 373 / 266 ms |
| Word mock, mở đầu | 925 ms |
| Word, hai lần quay lại | 46 / 63 ms |
| Excel mock, manifest + range đầu | 1.900 ms |
| Excel, hai lần quay lại | 73 / 76 ms |
| Markdown, hai lần quay lại | 62 / 43 ms |
| Chọn Benchmark.pdf để upload → thấy canvas | 7,85 giây |
| Enter → pending card | 18 ms |
| Enter → câu trả lời Markdown có nguồn | 21,079 giây |
| GET sessions khi pool đã làm nóng | Khoảng 0,8–0,9 giây |

Markdown được route tự mở sẵn nên không lấy first-pass làm cold load. Warm đo trong TTL, hard refresh/tab mới/TTL hết vẫn tải lại. Số upload bao gồm lưu/xác nhận, khác số mở tệp. Số answer gồm API, queue, truy cập data và provider; cache UI không rút ngắn inference.

## 5. Nghiệm thu đã chạy

- Word: paragraph, bảng, click ô focus đúng căn cứ. Markdown: heading/table/text và hỏi đáp giá trị có nguồn.
- Excel: đổi sheet Doanh thu/Chi phí, chọn ô, hiển thị 0 và 25%, merged A1:C1; không tự chạy lại công thức Excel.
- PDF: upload tệp thật và PDF tổng hợp, render, mở lại, đổi nhanh qua Markdown. Lượt đo cuối không có pageerror/API failure.
- Renderer isolation: route trình duyệt cung cấp PDF tổng hợp 100 trang, không upload tệp này. Chỉ 15 thumbnail render ban đầu; mở trang 6 và remount năm lần pass, không pageerror. Đây là test renderer, không được tính là live storage test.
- Chat: trả lời “Doanh thu quý 1 là 120 tỷ đồng”, có nguồn; mở lại giữ câu hỏi/câu trả lời. Regression bảo vệ account isolation và response cũ.
- Guest đã đủ ba tệp trả 429 khi thêm tệp thứ tư, đúng giới hạn thiết kế.
- Frontend: 235 test pass. Backend: 691 pass, 19 skip, 1 deselected. Test Windows memory limit đã biết được loại riêng vì chức năng đó đã được yêu cầu revert; 19 skip còn thiếu DB disposable/live flags hoặc dependency/fixture. Bộ mục tiêu 85 test API/native/metadata cũng pass, là tập con của full suite.
- Build pass; cảnh báo app chunk vượt 500 kB vẫn còn.

## 6. Đo lại

```powershell
.venv\Scripts\python.exe -m pip install playwright
.venv\Scripts\python.exe scripts\check_reader_ui.py --storage-state runtime\test-browser-state.json
```

Script chỉ đọc, không upload/tạo user/gọi AI. Cần Chrome, API/UI đang bật, và browser state của tài khoản thử nghiệm có tệp. Tạo state bằng Playwright `context.storage_state(path=...)` sau khi đăng nhập/khởi tạo guest; state chứa cookie, không chia sẻ hoặc commit.

Script ghi screenshot và `result.json` với first_pass/warm, lỗi JS và request API lỗi. Report được route tự mở sẵn có thể được cache trước first_pass. Bằng chứng lượt này: `runtime/reader-ui-check-pdf/`, `runtime/reader-ui-check-native/`, `tmp/reader-check/`.

## 7. Các phần còn lại

1. Upload 7,85 giây và answer 21,1 giây còn chậm. Chưa có breakdown/p95 theo queue/provider; không tuyên bố đạt toàn bộ ngưỡng latency.
2. Một background lane có thể đặt native extraction sau PDF Docling chạy lâu; tệp native mới vẫn có thể chờ ready. Cần scheduling tác vụ nhẹ/nặng, giám sát queue; chưa thay policy xử lý toàn bộ PDF trong lượt này.
3. `/file` vẫn proxy/cache backend, chưa signed GET R2. TT font warning có thể xuất hiện với PDF khác; không tắt warning để che lỗi tài liệu. React DevTools là thông báo development; `runtime.lastError` cần đối chiếu browser profile không extension. Các lượt Chrome kiểm thử không ghi nhận lỗi extension/PDF.js đã nêu.
4. Word viewer đọc cấu trúc, không dựng layout/pagination như Microsoft Word; ảnh/style phức tạp cần thêm. Markdown mới là subset, chưa renderer GFM đầy đủ.
5. Chưa load test nhiều user, chưa benchmark 100 MiB, chưa kiểm thử mọi trang của mọi PDF, chưa hoàn tất crash/cancel acceptance và atomic publish fence của Plan 22.
