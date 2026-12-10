# Plan 28 — Độ trễ, lịch sử chat và phản hồi tương tác

Ngày 09/12/2026. Sau cutover Supabase 0023 đã commit ở Plan 27. Giữ nguyên phạm vi sản phẩm Plan 24; đây là đợt tối ưu tiếp theo, không thu hẹp mục tiêu hoàn thiện UI/UX và tính năng.

## Bằng chứng bắt đầu

- Smoke thật trước tối ưu: upload file nhỏ 27–35 s, mở original 1,12–3,33 s, câu hỏi tới trả lời 31,84–81,16 s. Một mẫu/format, chưa phải p95.
- `useConversation` poll toàn bộ `GET /sessions/{id}` mỗi 1,5 s rồi lọc document ở browser. Store hydrate evidence revisions/chart reads/request keys của cả owner dù chat chỉ cần message.
- Auth hiện SELECT user/session rồi gửi UPDATE last_seen riêng cho mọi request, kể cả UPDATE không thay row. Không cache auth dài: revoke phải có hiệu lực ở request kế tiếp.
- Provider đã có metadata timing cho một số flow; chưa có tổng SQL/pool/commit/storage theo cùng trace, nên chưa quy toàn bộ thời gian chậm cho provider hoặc queue.

## 1. Đo trước khi đổi hành vi

Bổ sung scope đo bằng ContextVar (ngữ cảnh riêng cho mỗi request/job), cursor/connection có timing và log metadata. Không ghi SQL, params, prompt, response text, filename hay DSN. Các nhóm: checkout, execute count/time, commit/rollback, storage request/body, provider. Đây là component timings; một số scope lồng nhau, không cộng mù thành tổng latency.

HTTP dùng `Server-Timing` và log HTTP_OUT; worker có JOB_STARTED/JOB_FINISHED cùng trace/job, queue wait từ đồng hồ DB và wall execution. Tiếp tục tách answer/background lane. Không thêm UI audit/test lab.

Script latency chỉ dùng account mock của workflow được nêu rõ, đọc các endpoint liên quan, lưu request ID/status/count/time vào ignored runtime. Không thay dữ liệu user cũ. Nếu cần hỏi AI thì tạo cuộc hội thoại mock riêng và ghi rõ provider/model thật. Đo warm/cold riêng; không lấy local DB thay Supabase để kết luận UX live.

## 2. Giảm round trip auth

Một câu SQL lấy session/user hợp lệ và cập nhật last_seen có điều kiện bằng CTE. Vẫn kiểm token hash, revoke/expiry, user deleted, guest expiry tại mỗi request. Không giữ user trong cache xuyên request, không nới CSRF/owner. Test real PostgreSQL: valid/revoked/expired/guest và last_seen chỉ tăng khi quá một phút.

## 3. API lịch sử chat chuyên biệt

`GET /api/v1/sessions/{session_id}/messages`:

- `document_id`: UUID bắt buộc; server kiểm owner/chat/document/version link còn hoạt động trong cùng SQL.
- `limit`: số lượt hỏi/đáp (mặc định 30, tối đa 100). Không cắt một cặp hỏi/đáp để tạo orphan trên UI.
- `before_sequence`: keyset trước sequence của lượt cũ nhất; không dùng timestamp làm watermark vì transaction commit muộn có thể bị bỏ sót.
- `after_sequence`: keyset lấy lượt mới tăng dần, không dùng đồng thời với before; tiếp tục từ latest_sequence đến khi has_more=false.
- `watch_ids`: tối đa 20 assistant IDs đang xử lý mà client biết; luôn trả đúng cặp của các ID này dù đã ra khỏi cửa sổ gần nhất, kể cả vừa hoàn tất. Mọi watch đều lọc theo cùng owner/chat/document.
- Response: `messages` theo sequence, `has_more`, `next_before_sequence`, `latest_sequence`, `direction` và `conversation_revision`. Thêm `sequence_no` để merge ổn định; giữ nguyên các field của message hiện có, structured answer/citation/revision hiện hành.
- GET này không hydrate evidence state, chart cache, request keys hay session khác. Không gọi R2 hoặc AI. Full session endpoint giữ để worker và flow cũ tương thích.
- Cache-Control private/no-store. Không dùng cache nội dung để bỏ kiểm quyền. Không đánh dấu 304 chỉ vì số message chưa tăng: answer completion/edit có thể đổi revision của cùng message.

PostgreSQL dựng projection trong một câu SQL. Account JSON offline có projection tương đương. Tests: hai owner, report khác, archive, nhiều document chung session, 1.001 lượt, boundary giữa cặp, watch completion ngoài trang mới nhất, sửa revision trong cùng message. Pagination phải không lặp/mất câu hỏi khi thêm mới ở đầu.

## 4. UI/UX lịch sử và trạng thái

Tiếp tục UI/UX Pro Max; giữ Plus Jakarta Sans, navy/blue và nền giấy của reader. Kết quả search storytelling/vibrant không hợp với công cụ đọc báo cáo nên không áp pattern landing hoặc đổi palette. Chỉ lấy quy tắc loading feedback, recovery, keyboard/focus và reduced motion.

- Mở chat: hiện cache theo account/report ngay; cold load có skeleton ngắn, không hiển thị empty state nhầm khi request lỗi.
- Nút "Xem tin nhắn trước" ở đầu lịch sử; có loading/error/retry, thêm trang cũ giữ anchor cuộn, không kéo người đang đọc xuống cuối.
- Poll chỉ cửa sổ gần nhất + watch IDs, merge theo ID/sequence và revision. Request cũ khác report/account không được ghi đè state.
- Lỗi tải lịch sử giữ nội dung đang có, có nút Thử lại ngay tại khu vực lỗi. Mất kết nối không xóa draft/pending hoặc giả thành câu trả lời.
- Enter gửi: giữ optimistic question/placeholder ngay, scroll xuống lượt mới đúng lúc; completion tự cuộn chỉ khi người dùng còn ở cuối. Dừng/edit/retry hiện hành phải giữ.
- Không công bố phần trăm tiến độ giả hoặc đổi sang model khác để che lỗi/latency.

## 5. Gate đo và nghiệm thu

| Gate | Mục tiêu/điều kiện |
|---|---|
| Phản hồi local khi gửi/đổi tab | State đổi trong một render; không chờ API mới tạo card |
| Auth | Một execute/request; revoke hiệu lực ngay request sau |
| Conversation GET | Một SQL projection + auth; payload giới hạn cửa sổ, không phụ thuộc toàn history |
| Pagination | Đủ toàn bộ lượt khi duyệt; không duplicate/mất pair; watch cập nhật ngoài tail |
| Latency live | So sánh cùng endpoint/report và số mẫu; công bố p50/p95 thực tế, không tự coi đạt vì test qua |
| Worker | Tách queue wait / SQL / provider / storage / publish; failure có mã, không trả kết quả quá lease/revision |
| Regression | Unit/contract + PG integration, component, baseline docs, build; browser HCI khi có surface điều khiển được |

Ưu tiên warm GET/CRUD p95 dưới 2 s và request nhận câu hỏi dưới 1,5 s trên môi trường demo; phần thời gian ngoài provider của chat hướng tới dưới 5 s. Đây là mục tiêu cần đo; chưa có bằng chứng đã đạt. PDF scan/chart inference có budget và thông báo riêng, không dùng chúng để chấp nhận mọi thao tác metadata chậm.

## 6. Phụ thuộc và cổng sau đợt này

Metrics → baseline live → auth/projection → UI pagination/state → regression → đo lại. Sau đó tiếp tục native calculation/correction bốn format, context của hội thoại, re-extraction generations, OCR/chart thật, cache/purge budget và browser acceptance. Không coi tối ưu lịch sử chat là đã hoàn thiện các khả năng đó.


## 7. Trạng thái triển khai ngày 09/12/2026

Đã có `ConversationViewport`, `ReaderPanels`, `QuestionNavigator`, readerMemory và useViewerPosition. Cơ sở HCI, kích thước, tương tác và acceptance tại [design.md, mục 10](../../design.md). Đây là reader chính, không mở lại UI test lab.

- API projection, auth một round trip và state theo account/report đã nối frontend. Cold load lấy recent đầu tiên, forward cho lượt mới, before cho lịch sử cũ và watch answer đang chạy. Revision token đổi sẽ refresh lịch sử đã tải theo batch có giới hạn. Đã sửa `loaded:false` bị hiểu thành object truthy.
- Dải câu hỏi có hover 350 ms, preview bên trái, click/drag, keyboard và Escape. Tick minh họa được giảm mật độ cho lịch sử dài; mọi câu đã tải vẫn truy cập được. Active marker dùng binary search, tránh đọc 1.001 bounding rectangle mỗi scroll. Preview được giới hạn trong chiều cao lịch sử, thu gọn trên cửa sổ thấp.
- Draft và anchor chat giữ qua đổi route/tài liệu. PDF thêm trang/zoom/fit/scroll; Word/Markdown thêm anchor và một cửa sổ source khi cần; Excel thêm sheet/range thành công/cell/scroll. RAM tối đa 30 ngữ cảnh, TTL 10 phút; owner/session/document/version và representation ngăn dùng nhầm. Không thêm nội dung file vào PostgreSQL/R2 hoặc JSON local để nhớ UI.
- Identity/deletion invalidation từ chối stale writer; archive dự án phát cùng sự kiện xóa cache cho từng tài liệu. Hidden mobile panel không ghi đè vị trí bằng 0. Citation mới được ưu tiên hơn vị trí lưu.
- Composer kiểm 2.000 code point Unicode trước API, giữ nội dung khi sai. HTTP thật: OpenAPI có limit, câu 2.001 ký tự nhận 422 và không tạo thêm message; receipt ignored `runtime/latency/hci-question-limit-20261209.json`.
- Đã sửa scope arrow/Escape chỉ ở PDF; Ctrl+K trong modal phải hủy cả default của browser. PDF fit async không được ghi đè zoom tay sau khi người dùng đổi ý. Response sheet cũ không được đổi lại range của sheet mới. Sheet ẩn không tự mở lại chỉ vì snapshot của lượt trước.

## 8. Kiểm thử và số đo HTTP

Frontend mới nhất: **53 file / 411 test qua**, production build qua ngày 09/12/2026. Có cảnh báo main chunk ~563 kB trước gzip (~173 kB gzip); chưa coi bundle đã tối ưu. Các regression mới gồm lifecycle ready/hidden/unmount, đổi identity, native anchor ngoài trang đầu, resume failure, hidden sheet, range sai, keyboard tabs, response đảo thứ tự, fit/zoom race và làm mới tại chỗ giữ anchor/vùng ô hiện tại.

Backend full regression gần nhất: **900 qua, 6 skip** trên PostgreSQL QA disposable ở lượt trước. Lượt citation mới chạy **87 test mục tiêu qua**, gồm source-reference, parser XLSX và session API; không chạy lại toàn bộ backend/DB matrix và không lấy test mock để chứng nhận provider thật. Sáu skip gồm nhóm opt-in live và các capability/fixture có điều kiện đã ghi ở Plan 27. Reference flow cuối: **13 qua**, design consistency **147 liên kết**; đã giữ nguyên bytes của 26 fixture sau generator. Black/syntax check script readback và git diff --check qua.

Số đo HTTP warm trên cùng mock account/Supabase, 7 mẫu mỗi endpoint:

| Endpoint | p50 trước (ms) | p50 sau (ms) | p95 mẫu sau (ms) | SQL trước → sau |
|---|---:|---:|---:|---:|
| auth/me | 737,89 | 108,51 | 109,32 | 2 → 1 |
| projects | 1.139,24 | 510,47 | 544,13 | 4 → 3 |
| lịch sử hội thoại | 2.670,93 | 207,81 | 708,79 | 10 → 2 gồm auth |

Receipt ignored `runtime/latency/before-conversation-20261208T172448Z.json` và `after-conversation-20261209T024442Z.json`. Trước là full session; sau là projection đúng nghiệp vụ chat. Khác ngày/mạng; không quy toàn bộ chênh lệch cho code. Không đo browser paint/PDF raster hay thời gian AI.

## 9. Browser thật và đọc lại dữ liệu thật

Cửa sổ Chrome kiểm thử riêng, báo cáo mẫu **giả lập** Hương Lúa, 3 trang. Tải qua UI công khai, dùng guest của workflow này. Không thao tác tài liệu cá nhân trong cửa sổ khác.

| Kịch bản | Quan sát/bằng chứng |
|---|---|
| Upload và mở PDF | UI chuyển từ trạng thái đang đọc sang PDF 3 trang; bản gốc và artifact có trên R2 |
| Hỏi số liệu | Miền Bắc Q1/2026 nhận 18.240 triệu đồng, có citation |
| Click citation và zoom | Nhảy đúng ô 18.240 trên trang 1, highlight giữ đúng ở 160% và 175% |
| Sửa câu hỏi rồi Enter | Thẻ hỏi mới và Đang trả lời/Dừng xuất hiện ngay; textarea được xóa để soạn tiếp, không đợi model mới tạo thẻ |
| Hỏi chênh lệch | Kết quả 7.590 triệu đồng, hiển thị hai đầu vào 42.290 và 49.880; UI không reset |
| Dải mốc | Hover có preview bên trái; click, drag, Home và Escape tới/đóng đúng câu trong hai lượt |
| Chuyển màn hình | Bản nháp giữ qua về trang danh sách rồi mở lại báo cáo; không tự gửi |
| Theme | Đã quan sát sáng/tối desktop, khôi phục tùy chọn Tự động sau test; chưa coi là full contrast audit |
| Modal Ctrl+K | Quan sát lỗi native focus lên thanh địa chỉ; code/regression đã sửa, chưa kiểm lại trên Chrome vì người dùng nhấn Escape dừng Computer Use |

[Script readback](../../scripts/check_hci_browser_readback.py) chỉ đọc, kiểm guest + hash sample đóng gói trước khi nhận document. SQL chạy read-only; không login hộ guest, không tạo câu hỏi mới, không gọi AI. Hai cặp đã lưu đúng sequence **1–2 và 3–4**, status completed, lần lượt 3 và 4 citation; hash original và representation khớp R2. Lượt chênh lệch có Python calculation succeeded ra đúng 7.590, không có số liệu nhập tay; hai input revisions 42.290 và 49.880 được đối chiếu trực tiếp trong answer_inputs. Receipt ignored `runtime/latency/hci-browser-readback-20261209.json`.

| Job | Queue wait (ms) | Thực thi (ms) | Kết quả |
|---|---:|---:|---|
| Đọc sample | 2.866,11 | 13.523,94 | succeeded, 1 attempt |
| Trả lời câu 1 | 2.702,13 | 6.102,50 | succeeded, 1 attempt |
| Trả lời câu 2 | 3.431,92 | 7.327,02 | succeeded, 1 attempt |

DB question-created → answer-updated là **8.804,63 ms** và **10.758,95 ms**. Chỉ hai câu trên một PDF mock nhỏ; đây không phải p95, không đo paint và không chứng minh file scan/chart/mọi format có latency tương tự.

## 10. Gate còn mở

- Browser ma trận 375/768/1024/1440 px, 200% zoom, tooltip rất dài, 1.001 câu và lịch sử cũ theo pagination. Native Chrome đã chạy được nên không còn dùng lý do “browser unavailable” để mô tả toàn bộ đợt.
- Kiểm browser các vị trí reader mới, Word/Markdown bảng rộng, Excel sheet/range và thao tác bằng bàn phím; kiểm lại modal Ctrl+K. Component geometry chỉ là mô phỏng, chưa phải nghiệm thu pixel.
- Native calculation/correction đủ bốn format, context hội thoại, re-extraction generations, OCR/chart thật, cache/purge budget và rollout hosting theo Plan 24/27. Không đóng các gate này bằng kết quả hai câu PDF.
- PDF đã có recovery tại chỗ (mục 11); còn nghiệm thu browser với lỗi mạng/R2 hoặc PDF hỏng thật.
- Không giữ UI snapshot qua reload/thiết bị khác; chưa giữ scroll ngang từng bảng Word/Markdown hay mọi range của mọi sheet.

Chưa commit/push các thay đổi đợt này.

## 11. Recovery PDF và cache request scope (09/12/2026)

PdfStage có wrapper retry chỉ remount task của PDF hiện tại, giữ chat và scoped readerMemory. Nút Thử lại giữ trang đích/zoom, force refresh bytes của đúng file và trả focus về reader. Error card không thay layout cuộn, không hiển thị raw error URL. Canvas trang cũ được ẩn khi chưa vẽ đúng trang mới hoặc gặp lỗi; không để indicator trang mới đi cùng ảnh trang cũ.

Byte cache thêm latest-request token theo key; phản hồi cũ không publish đè cache sau force refresh. Abort và identity epoch được kiểm cả trước khi dùng cache và trước khi xử lý HTTP status; stale 401 không phát auth-required cho account mới. File lớn hơn giới hạn 48 MiB được chuyển thẳng vào worker mà không tạo thêm bản sao toàn file ngoài cache.

Lượt regression trước khi sửa tái hiện 5 lỗi/thiếu: không có retry, raw URL bị lộ trong error text, canvas trang cũ còn hiển thị, force refresh bỏ qua cache không đúng và response cũ thay cache mới. Hai test bổ sung tái hiện stale 401 và aborted-cache hit trên code trước guard. Sau sửa: **49 file / 357 test qua**, build qua. Chi tiết hành vi tại design.md 10.8. Các test geometry/exception là mô phỏng; không ghi chúng thành browser acceptance.

## 12. Reader không mất dữ liệu khi lỗi phụ; auth/cache không lặp callback cũ

Đã sửa và có regression cho Word/Markdown tải tiếp lỗi vẫn giữ đoạn đang đọc, retry đúng cursor; làm mới Word/Excel lỗi vẫn giữ dữ liệu cùng representation và vị trí. 403/410 hoặc document 404 làm ẩn nội dung và xóa source/range cache; `XLSX_SHEET_NOT_FOUND` xử lý riêng. Request trang cũ bị abort và không publish vào cache sau khi scope mất quyền.

Lớp HTTP có identity epoch, hủy request cũ khi identity đổi, phân biệt CANCELLED/TIMEOUT và deadline toàn response 30 s (multipart fallback 180 s). Sáu regression tái hiện stale 401, stale body, cancellation bị báo timeout, timeout không bao trùm body, pre-aborted request vẫn gửi và invalid JSON bị biến thành dữ liệu rỗng. Server error hiện hành giữ status/message; auth forms xử lý sai credential tại chỗ.

AuthGate dịch thông báo identity từ tab khác thành một lần clear/recheck `/auth/me`; nhớ nonce để bỏ echo, không rebroadcast loop. Kiểm tra phiên/action có sequence fence; identity đổi remount subtree user, xóa password/token form. Logout có pending/error/success đúng ack server. Test dùng client thật với fetch và BroadcastChannel điều khiển, không phải browser/cookie live.

Query cache không retry loader đã bị hủy; clear có epoch fence cả qua await của force refresh. Chat lạnh giữ loading khi request thay thế còn chờ; cancellation không thành lỗi UI. Folder force refresh thực sự thay request đang chạy và chỉ task mới nhất được sửa trạng thái/data.

Toàn frontend cuối đợt: **49 file / 357 test qua**, production build qua; vẫn còn main bundle ~550 kB trước gzip. Browser tích hợp hiện unavailable, cửa sổ QA cũ đã đóng; chưa có nghiệm thu visual mới cho recovery/auth hai tab. Không sửa DB schema, không migrate hoặc gọi AI để giả các test này.


## 13. Citation native và vị trí trong nguồn thật

Lượt 09/12/2026 tái hiện 3 thiếu sót Word/Markdown: hai detail request cho cùng citation, không có loading feedback và không có retry khi lookup lỗi. Tách [useNativeCitation](../../apps/web/src/features/reader/useNativeCitation.js) thành một intent có abort/scope fence; chỉ một lookup rồi lấy cửa sổ bounded. UI giữ đoạn đang đọc, hiển thị trạng thái và thử lại; không coi quote ở client là nguồn đã xác minh.

Đã phát hiện sai lệch thật sau compact: nhánh R2 `read_source_reference` luôn trả offset null dù region thuộc active artifact. API hiện chỉ gắn ordinal nếu hash artifact đã kiểm chứng trùng active `extraction_sha256` và reading ready. Nguồn historical/sidecar/legacy không trong mảng vẫn trả null, có excerpt riêng; không lấy ordinal từ artifact khác. Không đổi schema hoặc migration.

| Kiểm tra | Kết quả và giới hạn |
|---|---|
| Native citation component | 12 regression qua: lookup một lần, progress, retry/focus, nguồn đã tải, historical excerpt, context fail, exact fallback, target mất, wrong-ID, 404/403 và response đảo thứ tự/version |
| Excel citation component | 12 regression qua: sheet mất, 4 địa chỉ sai, mép XFD1048576, hidden sheet, retry, version khác, ô gộp, vùng gộp rất lớn và response sai sheet |
| Toàn frontend | 51 file / 381 test qua; build qua, main bundle ~554 kB/170 kB gzip vẫn là debt |
| Backend mục tiêu | 87 qua: source reference + HTTP contract, native XLSX parser và session API. Full QA DB matrix không chạy lại vì không đổi persistence/schema |
| Supabase/R2 HTTP sau restart API | 4 format mock đều 200, đúng ID/text, private/no-store, không lộ storage key. Markdown/Word có ordinal và GET source offset/limit=1 khớp đúng ID/text |
| Legacy sau restart | 3 loại base_legacy/chart/preservation_only đọc được nguồn đã xác minh; không đưa run này thành active và không sửa dữ liệu cũ |
| Browser mới | Chưa chạy visual/interaction cho các trạng thái native mới; người dùng đã dừng Computer Use ở lượt trước, không coi component DOM là nghiệm thu browser |

Lượt đọc thật dùng account synthetic hiện có, không hỏi AI hoặc sửa artifact/document/evidence. Login có tạo phiên kiểm thử; SQL kiểm chứng chạy read-only. Receipt private ignored `runtime/cutover/.../source-readback-*.json`. Detail HTTP khoảng 860–1.058 ms/mẫu format trong lượt cuối, chưa bao gồm paint và không phải p95.

Excel không đổi danh tính căn cứ khi citation rơi vào ô phủ của vùng gộp: giữ địa chỉ gốc trong chi tiết, highlight anchor và giải thích. Phần giao vùng gộp chỉ được duyệt trong cửa sổ đang xem; anchor ở ngoài có nút mở riêng, không hiển thị một số liệu giả. Lỗi range có retry đúng đích và bỏ cached response sai. Chưa thêm lookup bắt buộc cho mọi cell đang hiển thị hoặc chứng nhận mọi citation legacy đều có active-layout tương ứng.

API đã restart bằng cấu hình Supabase/R2 hiện tại; frontend Vite và worker đang chạy được giữ nguyên. Không commit/push. Tiếp tục các gate mục 10, không đánh dấu cả Plan 24 hoàn tất bằng test citation này.


## 14. Đổi tài liệu và sửa số liệu: đợt triển khai tiếp

Quan sát code sau mục 13: PDF chính dùng PdfStage trực tiếp, không tải `/source` của native khi đổi file. Chưa kết luận việc tải nguồn native là nguyên nhân chậm PDF. Tuy nhiên `/evidences` và `/brief` đang gọi lại mỗi lần đổi về file cũ; key số liệu chưa bao gồm account/version/artifact đầy đủ. Lỗi evidences bị biến thành data null, panel ghi “Không có số nào”. Form sửa vẫn cho nhập/hủy khi commit chạy. ReadingCard dùng thời gian/số trang để dựng phần trăm tới 95%, không phải tiến độ backend.

Thiết kế triển khai:

- Cache GET số liệu/tổng quan riêng theo account/session/document/version/run/artifact, đọc lại sau 30 giây và có Làm mới. Tối đa 12 entry, mỗi entry 4 MiB UTF-8 và tổng 8 MiB payload; đây là budget serialized payload, không phải đo toàn bộ heap browser. Entry quá lớn vẫn dùng cho view hiện hành nhưng bỏ cache. Không thêm JSON/localStorage hoặc cache response mutation.
- Khi đổi file/version, không có frame hiển thị số liệu của file cũ. Response muộn không publish vào scope mới. Clear identity/deletion vô hiệu cache/callback; sửa số liệu thông báo các view/tab cùng account/document để đọc lại. Freshness ở UI không thay server owner check và expected revision.
- Reload thất bại giữ phần đang đọc cùng fingerprint và hiện lỗi/thử lại. DataPanel phân biệt loading/empty/filter-empty/error và có manual refresh. Overview GET chỉ đọc; POST AI chỉ khi người dùng yêu cầu, có khóa gửi trùng và không khởi tạo bằng callback của tài liệu đã rời.
- Form sửa có hai giai đoạn: kiểm số và lưu. Khóa fields/nút hủy trong request gửi lưu/submit; response cũ/preview bị hủy không đổi form mới. Conflict giữ nội dung, hủy preview cũ và yêu cầu kiểm tra revision mới; không tự âm thầm ghi đè.
- Trạng thái đọc tài liệu chỉ hiển thị giai đoạn backend biết, spinner và thời gian đã chờ nếu cần. Không gán aria-valuenow hay vẽ phần trăm từ ước lượng số trang. Người dùng vẫn đọc file và soạn câu hỏi.

Nghiệm thu dự kiến: A→B→A không phát GET trùng trong TTL; đổi owner/run/version buộc scope mới; quá TTL hoặc Làm mới tải lại; lỗi không giả thành empty; lưu chỉ một request, form không bị sửa/hủy giữa commit; mất quyền bỏ nội dung; stale response không đổi file mới. Phải chạy component/logic, build và đọc số đo HTTP riêng; không lấy cache-hit unit test làm thời gian paint thực tế.


Kết quả code/test đợt 14 ngày 09/12:

- [useReportResource](../../apps/web/src/features/reader/useReportResource.js) đã nối vào ReaderApp cho evidences và brief, dùng QueryClient hiện có thay vì một cache response tự phát. Có key đầy đủ, pruning byte/count, stale TTL 30 giây, identity/deletion/correction events và cross-tab. Cache giữ tối đa 12 entry đã settle; request đang chạy không bị pruning như dữ liệu đã cache.
- 16 test resource qua, gồm A→B→A, owner/version/artifact, TTL/refresh, malformed response, identity/deletion, ACK file cũ, scope callback, budget, no-auto-AI/double generation và invalidation giữa POST. Trường hợp cuối đã tái hiện loading không kết thúc rồi sửa bằng đọc lại sau một generation duy nhất.
- 10 test form/inspector qua; 5 lỗi trước sửa đã tái hiện. Có khóa submit/input/hủy/đóng/Escape khi ghi, preview AbortSignal, conflict giữ dữ liệu và kiểm lại revision mới, error/filter-empty/history retry và không giành focus sau RAF.
- ReaderApp thêm integration chuyển qua lại giữ GET cache và lỗi/thử lại inspector. ReadingCard bỏ percent giả; state dùng backend và elapsed. Đây là component integration với HTTP mock, không phải số đo browser paint.
- Toàn frontend **53 file / 409 test qua**, production build qua. Main bundle **563,06 kB / 173,05 kB gzip**, còn cảnh báo >500 kB; cache số liệu không xử lý debt initial bundle này.
- Không đổi backend/schema trong đợt 14. Không chạy lại toàn bộ backend hay gọi AI/provider thật để chứng nhận các test UI. Lượt 87 backend/API thật ở mục 13 là bằng chứng của thay đổi source-reference trước đó.

Gate còn mở: browser visual/keyboard mới, cold/warm paint trên tài liệu lớn, hội thoại dài và bốn định dạng. Native number correction/calculation graph, phiên bản tóm tắt khi số liệu đổi và context hội thoại vẫn cần hoàn thiện theo Plan 24/20; không coi việc cache/refresh này là đã giải quyết chúng. Server overview hiện dedup theo extraction marker, nên chưa thể khẳng định correction luôn tạo lại overview mới. Không commit/push.


Browser đợt 14: browser integration host vẫn trả unavailable. Đã tạo cửa sổ Chrome riêng và mở landing ở phiên ẩn danh sạch; quan sát được bố cục public 1536×816, upload zone, nút mẫu/đăng nhập và sidebar. Phiên Chrome thường tự mở tài liệu đang chọn của account hiện có; không thực hiện mutation hoặc gọi AI trên tài liệu đó, đã chuyển sang phiên sạch. Chưa xác nhận được thao tác mở mẫu: native automation báo geometry unavailable, cached element unavailable rồi foreground window không có process ID. Inventory sau cùng không còn các cửa sổ QA. Dừng browser; không mở lại cửa sổ cá nhân để thử tiếp. Vì vậy form/cache/citation mới vẫn chưa được nghiệm thu browser; không chuyển các test component thành kết quả visual.


## 15. Kiểm tra trước đóng gói PR ngày 09/12/2026

Nhánh đóng gói: `feat/hci-reader-persistence`, tách từ trạng thái hiện có để không cập nhật PR #17 đang nhắm main. Đích develop chưa tồn tại ở origin tại lúc kiểm tra; chưa tạo mới hoặc đổi đích PR khi chưa rõ yêu cầu.

- Lượt frontend đầu tiên có 408 pass/1 fail: inspector Số liệu bị reset sau một thao tác mở sớm. Đã bỏ reset bằng effect muộn, dùng state theo scope và bảo đảm A→B→A không làm sống lại panel đang đóng. Thêm hai regression cho scope trở lại và thao tác đổi báo cáo/inspector.
- Một lượt kiểm tra sau có test PDF recovery đọc scroll trước khi React commit renderedPage/layout. Assertion hiện đợi view hoàn tất và vẫn yêu cầu đúng scroll 400/100; không bỏ kiểm tra vị trí.
- Lượt cuối: **53 file / 411 test frontend qua**, build qua. Main chunk **563,04 kB / 173,06 kB gzip**, cảnh báo kích thước còn tồn tại.
- Backend full suite chạy trên PostgreSQL 16 Docker mới, port ngẫu nhiên chỉ localhost, upgrade head 0023: **905 qua / 6 skip**. Container kiểm thử riêng đã được xóa sau chạy; không sử dụng hoặc mutate Supabase trong đợt đóng gói.
- Sáu skip: hai smoke adapter live opt-in, thiếu fixture S2, chưa có binary Tesseract, chưa có thư viện pdfplumber và isolation bộ nhớ calculator Windows đã chủ động hoãn theo yêu cầu. Các proof live trước đó ở Plan 27/28 không bị đổi thành kết quả của lượt full suite này.
- Reference flow **13 qua**, consistency **147 liên kết**; giữ nguyên bytes 26 fixture sau generator. Black đã kiểm/format 66 file Python mới; diff whitespace check qua.
- Rà soát 188 file dự kiến đưa vào commit không thấy credential theo giá trị secret thực trong env hoặc các mẫu token/private key. `.env`, runtime, AGENTS.md, cấu hình agent, cache/build và báo cáo chứa dữ liệu kiểm thử vẫn được ignore.

Phạm vi gồm backend/persistence/queue, UI reader đa định dạng và tài liệu tích lũy trước khi tạm dừng mục tiêu UI. Các gate browser/native graph/context/tổng quan nêu ở mục 14 vẫn mở; không ghi đây là nghiệm thu production đầy đủ.
