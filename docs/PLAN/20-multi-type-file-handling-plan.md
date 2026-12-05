# Plan 20 — Logic xử lý nhiều loại tệp

Ngày 04/12/2026. Trạng thái: **đã nối vertical slice PDF/Markdown/DOCX/XLSX trong worktree; chưa qua acceptance với PostgreSQL, R2 và provider thật**.

Phụ thuộc [migration/SourceRegion](19-multi-format-migration-plan.md); kết hợp [UI refining](21-multi-format-ui-refining-plan.md). Master task IDs MF-00..11 giữ trong [Plan 18](18-multi-format-implementation-plan.md); HND tasks dưới đây chia nhỏ phần implementation.

## 1. Một pipeline, adapter theo khả năng

```text
Upload intent → R2 → Verify format/hash → Publish version
  → Prepare structure/representation → User question
  → Resolve version/selection → Plan → Bounded source reads
  → Publish source/evidence → Calculator → Structured answer
  → Publish answer revision + inputs/scopes → Resolve citation
```

Dùng chung SourceRegion envelope và citation reference. Các adapter khác nhau ở cách đọc/ánh xạ origin, không tạo chat hoặc database facts riêng cho mỗi extension. Original bất biến; sửa evidence chỉ trong chat. Một câu hỏi giai đoạn đầu chọn một version. Model không tự đổi document/version hoặc cấp quyền.

### Vai trò Docling

DoclingDocument là representation ưu tiên khi converter tạo được nội dung/structure phù hợp. Docling không tự cung cấp upload service, ownership, lazy cell fetch, correction graph hoặc UI renderer. Tính năng upstream hỗ trợ extension không chứng minh native locator chính xác; phải pin version và test.

Không coi gọi convert toàn file là lazy read. MD/DOCX thường cần parse structure tuần tự để có outline/order; có thể giữ text native trong representation nhưng chưa tạo evidence cho mọi số và chưa gọi model phân tích toàn tài liệu. XLSX lớn dùng native sheet index/range reader, không chạy full Docling conversion trước mỗi câu hỏi.

Representation kinds chốt: `legacy_pdf`, `docling_json`, `indexed_native`. indexed_native giữ manifest + source partition artifacts, không giả schema DoclingDocument. Adapter xuất cùng SourceRegion, selector và typed blocks; UI/AI không phân nhánh theo representation_kind. Chỉ gọi indexed_native khi full convert vượt budget hoặc không giữ native origin cần thiết, ghi rõ reason/capability.

## 2. Format registry và capability

Tạo registry server một nơi có: source_format, allowed_extensions, MIME declarations, sniffer, validator, preparation adapter, scope reader, viewer_kind, supported_operations, limits, installed/ready state.

| Format | MIME xác minh | Reader/capability |
|---|---|---|
| pdf | application/pdf | PDF inspect/text/table/OCR/chart theo config hiện có |
| markdown | text/markdown hoặc canonical text/plain với format markdown verified | UTF-8 AST, block/text/table source map |
| docx | application/vnd.openxmlformats-officedocument.wordprocessingml.document | OOXML inspect, Docling structure + native map |
| xlsx | application/vnd.openxmlformats-officedocument.spreadsheetml.sheet | OOXML inspect, native sheet/range/formula metadata |

GET upload capability trả schema/version, enabled formats, per-format limits, viewer_kind, native_origin_supported, chart capabilities và worker readiness. Frontend accept list lấy từ response; worker chưa có adapter thì không advertise format. Không bắt user chọn tên parser.

Declaration tên/MIME chỉ là hint; PDF kiểm parser, Office kiểm package parts/content types, MD kiểm text encoding/binary detection. MIME rỗng/octet-stream được verify nội dung; mismatch rõ trả FORMAT_MISMATCH. Không sửa tên user thành .pdf. Legacy multipart PDF giữ compatibility; non-PDF chỉ đi path có verifier đúng.

## 3. Adapter ports và module boundaries

Module tên đề xuất dưới services/backend/src/report_qa:

```text
application/ingestion/
  formats.py          Registry và capability
  service.py          Verify/prepare/read orchestration
  models.py           Typed representation/selector/read result
  ports.py            Storage/repository/format-reader interfaces
  source_resolution.py  Validate IDs, selectors, origin and citation
infrastructure/parsers/
  pdf_adapter.py      Bridge extractor PDF hiện có
  markdown_adapter.py AST + source offsets
  docx_adapter.py     Docling + OOXML source mapping
  xlsx_adapter.py     Native index/range reader
worker/document_handlers.py  Prepare job entrypoint
api/sources.py        HTTP manifest/content/source resolve
```

Không di chuyển toàn backend theo cây mới trong PR này. Các helper business đọc file/context/citation ra application service dần; api/main.py chỉ bridge legacy khi cần. Worker/API cùng codebase/contract.

Port tối thiểu: inspect(original, limits)→VerifiedFile; prepare(version, generation, options)→RepresentationDraft; list_sources(rep, cursor)→SourceSummaryPage; read_scope(rep, selector, budget)→ScopedReadResult; resolve_source(region_id, access)→SourceRegion/window. Mỗi result có counts/coverage/warnings; method không nhận owner_id từ client làm quyền.

Ở indexed_native, item_ref dùng namespace canonical của index (ví dụ sheet/tile/cell), không dùng #/texts hay #/tables nếu artifact không phải Docling JSON. Source resolver kiểm ref thật trong artifact partition đã hash; completed index và completed partition runs độc lập, không mutate completed representation JSON để thêm cells.

## 4. State machine và transaction

| State | Entry/commit | Giao diện và recovery |
|---|---|---|
| uploading | Intent/attempt created, chưa version visible | Progress thật theo bytes; cancel/renew |
| validating | Complete enqueue verifier | Kiểm tệp; timeout/error không tạo document ready |
| preparing | Verified version + prepare job commit cùng intent | PDF original có thể mở; câu hỏi được nhận và chờ manifest bounded |
| available | Representation completed/activated | Hỏi và mở sources; chưa có nghĩa mọi vùng đã đọc |
| scope_reading | Answer đọc partitions cần | Progress stage theo job events; không phần trăm giả |
| answered | Answer revision/inputs/scopes/pointer commit | Trả lời có citations đã durable |
| failed/cancelled | Error terminal hoặc cancel acknowledged | Giữ lượt hỏi và thao tác retry/sửa; không reset chat |

T1: intent+attempt/idempotency. T2: verified version+prepare job+intent publication cùng transaction sau object check. T3: representation artifact tồn tại/hash đúng→complete+activate atomically. T4: user/assistant placeholders+answer job+selected version snapshot. T5: source scope extraction+regions+bindings+evidences completed. T6: answer revision+inputs+scopes+pointer+job success nếu lease/quyền/fence còn hợp lệ.

Không giữ transaction qua download/parser/model. Publication check ngay trong transaction, không chỉ kiểm một lần trước model. Khi cần lock dùng thứ tự nhất quán owner/resource→chat→source→message→job theo docs hiện có. Constraint/unique là lớp chống race, không chỉ mutex memory giữa processes.

Chờ preparation: answer job retry theo dependency tối đa deadline tổng, không sleep giữ slot hoặc polling DB vô hạn. UI nhận message ID ngay và có Dừng. Failed prepare kết thúc lượt hỏi rõ với DOCUMENT_PREPARATION_FAILED. Retry giữ idempotency turn, không chèn duplicate user messages.

## 5. Selector, partition và ngân sách

User/model chọn source IDs hoặc selectors schema chuẩn; resolver bind vào version/representation đã cấp. Không URL/path/SQL/XPath tùy ý. Explicit selection scope chỉ mở rộng khi user cho phép hoặc hỏi lại, không âm thầm đọc ngoài selection.

- MD/DOCX canonical partition theo block ID; logical table cells có stable row/column identity.
- XLSX tile 64×16 positions, chỉ materialize ô thật. Range được map sang tiles, content output chỉ trả requested range + header context cần thiết đã ghi provenance.
- Một completed run/config/partition tái sử dụng; ranges chồng nhau không clone evidence. Dùng unique/dedup+lease; header scope phụ thuộc nguồn khác phải lưu dependency.
- Cache raw read theo owner/version/representation/parser/options/partition. Correction overlay lấy current chat evidence revision, không ghi shared raw cache; view chat A không thấy correction chat B.
- Lịch sử answer cũ dùng raw source và evidence revision snapshot cũ. Bổ sung coverage không tự tăng semantic data_revision; sửa value/unit/period hoặc switch active version làm stale theo scopes.

Budget khởi điểm đề xuất: scope 20s trong answer 90s; tối đa 12 tool calls, 200.000 cells xét và tối đa 2 MiB serialized tool output tổng; context AI cap theo model token budget và safety reserve, cắt theo blocks/ranges có coverage rõ. Không truncate từng số/đơn vị giữa chừng. Giảm cap trước rollout nếu máy benchmark không đạt.

Tool response quá lớn: cursor/next selectors hoặc lời yêu cầu thu hẹp phạm vi; không nhét mọi cells vào prompt. “Tổng toàn sheet” cần quét đủ numeric scope bằng code trong cap hoặc báo TOO_MUCH_DATA/ask narrower scope, không cộng phần sample rồi gọi là tổng.

## 6. Xử lý theo format

| Format | Native read | Những dữ liệu phải giữ | Không suy đoán |
|---|---|---|---|
| MD | AST source map, text/table blocks | Original UTF-8 offsets/dòng, order, code/table boundaries | Heading trùng không cùng ID; frontmatter không mặc định là số liệu |
| DOCX | Docling structure + OOXML map | Paragraph/table order, run text, list, cell spans, part/path | Không page/bbox giả, không match text để tìm paragraph lặp |
| XLSX | Native XML/openpyxl ranges | raw token/type/format/formula/cache/merge/sheet/date system | Không dùng LLM/OCR thay native cell; không eval workbook |
| PDF | Bridge extractor/chart tool hiện tại | Pages/bboxes, original/extraction history | Không hồi quy auth/scale/citation/chat |

MD invalid UTF-8 lỗi rõ; HTML sanitize, code instructions không thành tool policy. DOCX tracked changes phải được review hoặc có accepted mode trong options; footnote/endnote/header/footer có role riêng; ảnh/chart chỉ đọc theo câu hỏi.

XLSX percent raw .125 format % có display 12.5%, canonical semantic percent 12.5 với transform ghi rõ. Giữ zero/blank/formula empty/text ID/error; date system 1900/1904. Công thức cached được ghi là kết quả lưu trong file, freshness unverified; thiếu cache không đoán. Native chart series nội bộ dùng cells nguồn; chart raster mới gọi DePlot theo nhu cầu. Hidden/filter scope có coverage và user choice; merged cell chỉ một ô neo có số, không double count.

## 7. Tools, structured answer và nguồn

Tool list_sections/read_blocks/list_sheets/read_cells/read_chart/calculator đi qua cùng tool-invocation contract và trace. Model chỉ chọn IDs server trả; validate arguments/output bounded trước khi ghi. Adapter không khả dụng trả tool unavailable, không tự fallback sang câu trả lời không nguồn.

Structured answer giữ sections/tables/formulas/warnings và citation references chung. Text claim verify exact quote/span; numeric claim kiểm evidence revision thuộc chat/current operation. Calculator dùng Decimal và snapshot unit/period/scope; AI không tự tính. Mơ hồ cần hỏi lại, thiếu dữ liệu/0 denominator/unit mismatch có status rõ.

Câu follow-up giữ document/version/selected scope/intent liên quan; không dùng stale raw values từ history làm inputs authoritative. Provider không được chuyển version. Thay đổi default answer style chỉ tác động cách trình bày, không thay nguồn hoặc bỏ warning.

## 8. API và cache

Base owner-scoped route `.../sessions/{session_id}/documents/{document_id}`. Mọi version/representation/region phải thuộc document và source được cấp trong chat, không chỉ user sở hữu là đủ.

- GET `/manifest?version_id=`: summary readiness/outline cursor/sheets/capability.
- GET `/content?representation_id=&block_id=&cursor=&limit=`: sanitized typed blocks, cap 100.
- GET `/sheets/{sheet_id}/cells?representation_id=&range=`: view window cap 2.000, metadata type/merge/formula.
- GET `/sources/{region_id}?version_id=`: SourceRegion/window hoặc source unavailable rõ.
- POST `/preparation` và POST `/renditions`: explicit async ensure/retry, Idempotency-Key; GET không enqueue side effect.
- POST `/messages`: selected version/source_selection/context_mode; response turn IDs và job reference như lifecycle hiện có.
- GET `/file`: original đúng MIME; PDF.js path giữ withCredentials.

Private source JSON hỗ trợ ETag representation/partition hash, Cache-Control private revalidate; không public cache dữ liệu user. API response không trả signed URL trong status/list. Signed original URL nếu dùng TTL ngắn, chỉ sau owner check và không log URL. Local scratch bounded/finally/TTL; window cache không là persistence authoritative.

## 9. Failure, cancellation và cleanup

| Lỗi | Hành vi |
|---|---|
| FORMAT_UNSUPPORTED/MISMATCH, TEXT_ENCODING_UNSUPPORTED | Terminal, chọn file khác; không retry provider |
| FILE_ENCRYPTED/ARCHIVE_LIMIT_EXCEEDED/INVALID_DOCUMENT | Terminal, giới hạn tài nguyên thật, cleanup rejected object |
| PARSER_UNAVAILABLE | Capability tắt; file đã có vẫn tải original được |
| PREPARATION_TIMEOUT/SCOPE_READ_TIMEOUT | Kết thúc/retry bounded, có diagnostic IDs |
| FORMULA_VALUE_UNAVAILABLE | Giải thích ô không có kết quả đã lưu, chọn nguồn khác/mở file lưu lại |
| SOURCE_UNAVAILABLE/REPRESENTATION_MISMATCH | Không tự chuyển version; hiển thị lỗi đúng citation |
| LEASE_LOST/STALE_DATA_REVISION/CANCELLED | Không publish; stale superseded, cancel acknowledged |
| DB/R2/provider transient | Retry backoff trong attempts/deadline, không duplicate turn/evidence |

Cancel browser abort không có nghĩa job server đã dừng: gọi cancel, cập nhật UI riêng acknowledged/pending, worker kiểm fence trước publish. Deletion/revoke ngăn parser/provider output tới người dùng. Guest-expiry purge hiện thu thập original/representation/rendition/readings và xóa theo thứ tự FK; chưa có hard-delete/purge dùng chung cho tài khoản thường, chưa có handler cho job `purge_resource`, và chưa có registry riêng cho mọi scoped artifact. Đây vẫn là gap lifecycle; soft-delete giữ tài liệu có thể khôi phục.

Bảo mật: zip bomb/zip slip/XML external entities/remote relationships/MD XSS/SSRF/macro đều chặn; size/depth/time cap actual bytes; logs không full source/prompt/secret. Dùng parser process bounded và worker heartbeat tách biệt, không chặn request CRUD bởi công việc nặng.

## 10. Tasks và kiểm chứng

| ID | Phụ thuộc | Kết quả cần review |
|---|---|---|
| HND-01 registry/inspect | MIG-02 | MIME/format/capability tests, package version spike |
| HND-02 upload dispatcher | MIG-03,HND-01 | Atomic verified publication, renewal/cancel/idempotency |
| HND-03 prepare service | MIG-04,HND-02 | Representation/manifest worker, bounded lifecycle |
| HND-04 scopes/cache | HND-03 | Partitions, overlap dedup, lease/reclaim, chat overlay |
| HND-05 context/tools | HND-04 | ID-based tools/citations/calculator, coverage/budget |
| HND-06 MD adapter | HND-05 | UTF-8/table/source map full slice |
| HND-07 DOCX adapter | HND-06 | OOXML mapping/merge/parts/image source slice |
| HND-08 XLSX adapter | HND-07 | Precision/formula/cache/hidden/grid window slice |
| HND-09 lifecycle | HND-06..08,RG-01 | Delete/revoke/cancel/retry crash và persistence |
| HND-10 live/performance | HND-09 + UI gates | Per-stage latency report/capability rollout |

Test matrix tối thiểu: same data bốn formats cùng numeric result; duplicate paragraphs/headings; selectors outside bounds/cross-owner; missing formula cache; hidden/merged/percent/date; overlapping scope jobs; provider hallucinated ID; original missing; A→B response races; cancel/crash/restart; parser upgrade retains historical source.

Không đổi PDF full-extraction/prefetch cũ âm thầm trong feature non-PDF. PDF lazy modernization là follow-up riêng; report capability hiện tại cho đúng. Các acceptance tests thật chạy ở implementation, không coi docs/fixtures mock là live verification.

## 11. Trạng thái triển khai và giới hạn còn lại

- Upload kiểm tra extension/MIME, chữ ký PDF, UTF-8 Markdown và cấu trúc OOXML DOCX/XLSX; có giới hạn kích thước, số trang, số sheet và giải nén.
- Markdown và DOCX tạo vùng nguồn native có `selector`/`origins`; XLSX chỉ tạo manifest sheet ban đầu, sau đó model đề xuất tối đa ba vùng đọc nhỏ và backend kiểm tra lại tên sheet, giới hạn ô, giá trị công thức/cache và citation.
- DOCX hiện đọc nội dung chính trong `word/document.xml` bằng `python-docx`/OOXML; Docling chưa được nối cho DOCX, và chưa đọc header/footer, footnote, comment, text nằm trong ảnh hoặc object nhúng. Markdown parser hiện là parser native tối giản, chưa hỗ trợ đầy đủ mọi extension CommonMark/GFM.
- Các phép tính tổng, hiệu, phần trăm và xếp hạng trên nguồn native hiện bị từ chối có chủ đích; cần nối QuestionPlan, typed values và calculator trước khi bật.
- Chưa có OCR cho ảnh nằm trong DOCX, chưa kiểm thử merged cells phức tạp trên bộ workbook đại diện, chưa chạy ca migration, race, retry hay provider thật. Chưa nên quảng bá các định dạng này là đạt production.
- Guest expiry cleanup đã lưu và xóa các key representation/rendition theo thứ tự FK; hard-delete thường, worker `purge_resource` và xóa scoped artifacts dùng chung chưa có.
- Provider chọn sheet không nhận tên/kích thước của sheet ẩn trừ khi người dùng gọi tên sheet đó trong câu hỏi; backend vẫn kiểm tra lại đề xuất trước khi đọc.
- Parser Markdown đã tách pipe không escaped và pipe nằm trong inline-code khi dựng ô GFM; locator ô giữ dòng, hàng/cột và cờ header. DOCX giữ merged-cell span và nhận diện hàng header khi OOXML khai báo `tblHeader`; đây chưa phải parser đầy đủ CommonMark/GFM hay toàn bộ OOXML parts.
- API đọc nguồn hiện giới hạn trang theo cả số region và kích thước payload, outline bị giới hạn; không chia đôi region để tránh làm sai quote/locator. Đây chỉ là giới hạn response, chưa biến việc parse MD/DOCX thành query-time parsing.
- Giới hạn trên không làm giảm cold-read của artifact: backend hiện tải/đọc JSON extraction artifact nguyên tệp rồi cache tối đa bốn artifact đã parse trong RAM của từng process. Chưa có partition object theo block/tile hay offset read trực tiếp từ R2; đo p95 và partition artifact vẫn là việc còn lại trước khi tuyên bố scale nhiều người dùng.
- Contract SourceRegion cho XLSX cho phép các trường `value/display_value/raw_value/formula/cached_value/number_format/date_system/merge_range/merge_anchor/value_status/value_kind` mà range reader thực sự phát ra. Trước khi gọi answer model, context hiện loại ô trống thuần và giới hạn 256 ô/48.000 ký tự JSON; trace ghi ô bị lược/cắt, prompt buộc nêu rõ nếu coverage bị giới hạn. Đây là cap an toàn ban đầu, chưa được benchmark theo token hay provider thật.
