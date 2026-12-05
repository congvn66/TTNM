# Thiết kế mở rộng tài liệu đa định dạng

> Bản cập nhật 05/12/2026: branch có migrations 0017–0021. Migration 0019 loại bỏ toàn văn source region; 0020 đưa text evidence và cell XLSX về tham chiếu artifact/file R2; 0021 gộp các bản chart cache trùng. Migration chưa được áp dụng lên DB mục tiêu. Chi tiết: [migration](PLAN/19-multi-format-migration-plan.md), [multi-type handling](PLAN/20-multi-type-file-handling-plan.md), [UI refining](PLAN/21-multi-format-ui-refining-plan.md).


Ngày 04/12/2026. Trạng thái: **vertical slice có trong worktree; rollout chưa hoàn tất**. Phạm vi: PDF hiện có, bổ sung `.md`, `.markdown`, `.docx`, `.xlsx`. Kế hoạch: [Plan 18](PLAN/18-multi-format-implementation-plan.md).

## 1. Quyết định và giới hạn

- Dùng chung tài khoản, project, document version, chat, evidence revision, answer revision và PostgreSQL queue. Tách adapter đọc và viewer theo định dạng.
- File gốc bất biến trong R2. PostgreSQL giữ định danh, cấu trúc, vị trí nguồn, evidence và lịch sử. Bản dẫn xuất (derivative) để hiển thị có thể tái tạo, không thay bản gốc.
- Locator là cấu trúc xác định vị trí nguồn. Mỗi định dạng có locator thật; không tạo trang hoặc bbox giả cho Office/Markdown để vượt validator PDF.
- Upload chỉ xác minh và tạo manifest cấu trúc có giới hạn. Manifest là danh mục heading/block/sheet, chưa phải toàn bộ evidence. Đọc chi tiết theo câu hỏi/vùng được mở. Việc tạo manifest vẫn phải đọc cấu trúc file, không cam kết upload không cần parse.
- AI hiểu câu hỏi, chọn phạm vi và diễn đạt. Adapter xác định giá trị/vị trí; validator kiểm tra quyền/nguồn; calculator tính bằng code.
- Đợt đầu mỗi câu hỏi dùng một document version đang chọn. Hợp nhất nhiều tài liệu trong một câu trả lời là phạm vi sau.
- Chưa nhận `.doc`, `.xls`, `.docm`, `.xlsm`, file password, URL import; chưa sửa binary gốc, chạy macro, refresh external data hoặc xây engine Excel đầy đủ.
- Các gap recalculation/purge hiện có phải nghiệm thu riêng trước khi tuyên bố hoàn chỉnh correction/lifecycle đa định dạng.

## 2. Baseline trước vertical slice

Baseline: worktree `aaron/sidebar-projects`, có thay đổi chưa commit. Đọc code không chứng minh live Supabase/R2/provider hoạt động.

| Ranh giới | Hiện có | Việc cần đổi |
|---|---|---|
| Upload | `api/uploads.py`, `postgres/upload_repository.py`: MIME/tên/key PDF | Registry định dạng, sniff nội dung, MIME/key đúng format |
| SQL upload | Migration 0015 CHECK MIME PDF | Migration mới nới allowlist; không sửa migration đã phát hành |
| Worker | `worker/upload_handlers.py`: `_measure_pdf`, tempfile PDF, `_publish_upload` tạo extraction job | Dispatcher verify/prepare, giữ atomic publication |
| Extraction | `main.py::extract_pdf_pages`, `docling_extraction.py` dùng PyMuPDF/OCR theo trang | Adapter PDF giữ riêng; MD/DOCX/XLSX không đi qua PyMuPDF |
| Store/contracts | `runtime_store.py`, `revision_store.py`, evidence v2/provider v1 có page bắt buộc | Locator/version contract mới, bridge PDF cũ, audit JSON offline adapter |
| AI | `document_assistant_flow.py::fit_context` chia theo page, `quote_bbox` cho citations | Context theo block/sheet window; source resolver chung |
| Chart | Có on-demand tool và prefetch sau extraction | Format mới không prefetch mọi chart; đọc theo câu hỏi |
| UI | `PdfStage`, `Notes`, `DataPanel`, `ReaderApp`, helpers dùng page | SourceViewer dispatch, CitationLink/locator focus chung |
| Lifecycle | Archive, guest cleanup, upload reconciliation có; guest cleanup giờ xử lý artifact đa định dạng; purge_resource chưa dispatch | Hard-delete thường và registry chung cho mọi scoped artifact chưa có |

## 2.1. Tích hợp hiện có trong worktree

| Luồng | Hiện đã nối | Chưa được coi là hoàn tất |
|---|---|---|
| Upload | Registry PDF/Markdown/DOCX/XLSX; kiểm MIME/tên, sniff PDF, UTF-8 Markdown, cấu trúc OOXML và giới hạn kích thước | Migration 0018/0019 cần có trên DB đích; smoke upload qua R2 và validator worker cần chạy theo môi trường triển khai |
| Preparation | PDF tiếp tục adapter cũ; MD/DOCX đọc cấu trúc native; XLSX chỉ ghi manifest sheet | PDF vẫn có đường đọc nền hiện hữu; chưa đạt lazy read cho toàn bộ PDF/chart |
| Source/citation | Cùng envelope `source_region_id`, selector và origin native; vùng XLSX được materialize khi câu trả lời trích dẫn ô | Parser Markdown/DOCX chưa bao phủ toàn bộ dialect/parts; DOCX ảnh/footnote chưa hỗ trợ |
| Persistence | Representation và binding ghi qua `PostgresRuntimeStore`; XLSX citation tạo `on_demand_source` run | Chưa chạy migration/database thật; chưa kiểm crash giữa source publish và answer persistence |
| UI | PDF.js giữ nguyên; reader native cho Markdown/DOCX/XLSX; citation có vị trí theo nguồn | Chưa hoàn tất mobile, bàn phím grid và kiểm tra browser ở nhiều viewport |

## 3. Khả năng và viewer

| Loại | Nội dung đọc | Vị trí nguồn | Viewer |
|---|---|---|---|
| PDF | Text, bảng, OCR/chart như hiện tại | Trang + bbox khi có | PDF.js hiện có |
| MD | Heading, đoạn, fenced code, bảng pipe cơ bản | Region ID + `md_span` theo dòng + heading path | Source reader text; chưa render đầy đủ CommonMark/GFM |
| DOCX | Paragraph/heading của nội dung chính, table cells và merged spans | Part OOXML + block/paragraph/table/cell locator | Reader dòng chảy; chưa đọc header/footer/footnotes/images |
| XLSX | Manifest sheet; range đọc theo yêu cầu, type/format, merge, formula/cache | Sheet + A1 cell/range + region ID | Grid giới hạn theo range, tabs và chi tiết ô; chưa virtualized |

DOCX tracked changes chưa resolve được thì trả `DOCX_REVISION_REVIEW_REQUIRED`; không trộn deleted và inserted text. Footnote/endnote có part locator riêng. Header/footer không tự thành dữ liệu chính. XLSX hidden/filter scope phải explicit khi ảnh hưởng câu hỏi.

## 4. Luồng và trạng thái

```mermaid
sequenceDiagram
    participant U as Browser
    participant A as API
    participant R as R2
    participant D as PostgreSQL
    participant W as Worker
    U->>A: Tạo upload intent
    A->>D: Intent + owner/target
    A-->>U: Presigned PUT
    U->>R: File gốc
    U->>A: Complete
    A->>D: Enqueue validation
    W->>R: Đọc file bounded
    W->>W: Kiểm format/hash/an toàn
    W->>D: Version + prepare job trong transaction
    W->>W: Manifest cấu trúc nhẹ
    W->>D: Publish manifest nếu lease/quyền còn hợp lệ
    U->>A: Câu hỏi + version + source selection
    A->>D: Messages + answer job
    W->>W: Chọn scope, đọc adapter, tạo evidence
    W->>D: Publish scope extraction completed
    W->>W: Calculator + AI diễn đạt
    W->>D: Answer revision + inputs/scopes nếu fence hợp lệ
    U->>A: Mở citation theo region/version
    A-->>U: Locator + source window đã kiểm quyền
```

### 4.1 Trạng thái

- Upload lifecycle dùng trạng thái intent hiện tại; uploaded không có nghĩa đọc hết.
- `preparation_status`: queued/running/ready/failed. Ready nghĩa manifest dùng được, không khẳng định mọi vùng có evidence.
- `analysis_coverage`: scopes đã đọc và scopes bỏ qua; không dùng phần trăm toàn tệp suy đoán.
- Cho gõ và gửi ngay; placeholder giữ ID/thứ tự, hiện “Đã nhận câu hỏi. Đang mở tài liệu để tìm nguồn.” và Dừng. Nếu manifest chưa sẵn sàng, retry dependency có deadline, không chiếm worker chờ vô hạn. Manifest lỗi phải kết thúc câu hỏi rõ ràng.
- Thay check `extraction_status === ready` tại composer/API bằng capability theo tác vụ. Chỉ publish câu trả lời khi nguồn cần dùng đã được kiểm chứng.

### 4.2 Scoped read và cache

MD/DOCX parse cấu trúc tuần tự một lần để có outline. XLSX đọc sheet descriptors bounded, không dùng max_row/max_column để materialize toàn sheet. Khi hỏi đọc block/range liên quan và bổ sung trong ngân sách nếu cần.

Cache key: owner + version + adapter/version + options_hash + selector_hash. Selector được server normalize. Scope cache running có lease/TTL; không giữ transaction DB trong khi parse/provider. Completed extraction và toàn bộ regions/evidences publish cùng transaction trước khi answer dùng evidence IDs.

Region identity dựa version + canonical block/cell position; hai ô cùng số vẫn khác nguồn. Scope requests map sang canonical partitions, dùng lại cùng run/evidence cho vùng chồng nhau và giữ FK cùng run. Không chỉ dùng hash giá trị để dedup.

Đọc scope mới không làm answer cũ stale chỉ vì tăng cache coverage. Sửa evidence/chuyển source version thay đổi đầu vào mới tăng data_revision. Answer publication kiểm lease, owner, cancellation và data revision tại commit. Lịch sử giữ locator của version/parser cũ; không ghi đè source đã completed khi parser được nâng cấp.

## 5. SourceRegion và citation thống nhất

Contract hiện có trong code: SourceRegion/citation envelope ở adapter và API, migrations `0018_multi_format_representations`, `0019_remove_source_text_payload`, `0020_evidence_text_references`, `0021_compact_chart_read_cache`, cùng JSON Schema cho SourceRegion, citation và representation descriptor trong `services/backend/src/report_qa/resources`. Schema được validate ở response/context bounded và lúc tạo citation; chưa có OpenAPI schema cho toàn bộ payload, validator cho mọi PDF legacy hoặc xác nhận migration trên database mục tiêu.

Citation trả cho UI gồm `schema_version`, `source_region_id`, `document_version_id`, `source_format`, `quote` và thông tin điều hướng đã resolve như `representation_id`, `item_ref`, `selector`, `origins`. `evidence_revision_id` hiện để null cho câu trả lời native; nối số native vào correction/revision graph vẫn là phần còn thiếu. Model chỉ chọn ID được server cấp, không tự gửi locator để quyết định quyền hoặc vị trí:

```json
{
    "schema_version":  1,
    "id":  "region-uuid",
    "document_version_id":  "version-uuid",
    "representation_id":  "representation-uuid",
    "item_ref":  "#/tables/1",
    "kind":  "table_cell",
    "selector":  {
                     "type":  "table_cell",
                     "row":  3,
                     "column":  2
                 },
    "origins":  [
                    {
                        "type":  "xlsx_range",
                        "sheet_id":  "sheet-2",
                        "sheet_name":  "Q1",
                        "range":  "D14"
                    }
                ],
    "text":  "120"
}
```

Selector whole_item/text_span/table_cell/table_range dùng trên canonical item. Char span Unicode code point `[start,end)`, row/column 1-based; JS phải chuyển đổi offsets khi cần. item_ref chỉ có nghĩa trong representation, không dùng làm PK toàn hệ thống.

Origins giữ chi tiết nguồn riêng: PDF page+bbox; MD block/dòng/byte offsets gốc; DOCX OOXML part/path/cell; XLSX sheet/range/merge anchor. Một phần tử có thể có nhiều origins khi trải nhiều trang. Không bắt mỗi file có bbox/trang, không bịa địa chỉ để đạt schema. Không có native mapping thì chỉ dẫn canonical item và ghi rõ mức định vị; capability có native_origin_supported.

DoclingDocument là biểu diễn ưu tiên khi converter và source map đạt độ chính xác cần thiết; nó không tự bảo đảm native locators hoặc lazy đọc Excel. Runtime hiện dùng `docx-native`/OOXML qua `python-docx`, parser Markdown native và reader XLSX native; chưa gọi Docling converter cho DOCX. Representation kinds: `docling_json`, `legacy_pdf`, `indexed_native`. Loại indexed_native giữ index/scoped artifacts khi cần đọc theo vùng; không giả nó là JSON Docling. Xem [logic adapters](PLAN/20-multi-type-file-handling-plan.md).

Block IDs và refs ổn định trong representation/parser version, không hứa giữ nguyên khi reparse. Evidence giữ exact decimals, semantic/unit/period, verification/data status, provenance và source reference. Answer inputs chụp revisions đã dùng, answer scopes giữ đầy đủ phạm vi ảnh hưởng tổng/ranking. Cache raw shared không chứa correction overlay của chat.

## 6. Schema, dedup và migration

Quyết định chi tiết tại [Plan 19](PLAN/19-multi-format-migration-plan.md). Không tạo bảng document_manifests riêng: manifest là index/summary của document_representations.

| Thành phần | Thay đổi |
|---|---|
| document_representations mới | Version/parser/options/generation, kind, status, manifest summary, immutable artifact key/hash, error/timestamps |
| source_region_bindings mới | Sidecar append-only source_region_id PK, representation_id, item_ref, selector, origins, schema version; backfill không sửa completed source/evidence |
| document_renditions mới | Representation, loại ảnh/preview/sanitized snapshot, generator/options/status/key/hash; không tạo row mỗi window request |
| document_versions | Source format/MIME verified, active representation; page không bắt buộc cho non-PDF hoặc lỗi chưa đọc trang |
| upload_intents | MIME declaration và verification tách, format registry allowlist, request hash compatibility |
| extraction_runs | Representation, canonical partition/config/selector; thêm source_selection scope và CHECK theo scope |
| source_regions | Giữ ID/FK run và legacy page/bbox; cho page nullable có điều kiện |
| evidence/answer graph | Giữ ID/history; scopes thêm block/range selector và SourceRegion references |

MD/DOCX partitions theo canonical blocks; XLSX tile 64×16 vị trí, chỉ đọc cells thật. Request range chồng nhau map cùng partitions/run, không clone evidence. Một run hoàn tất/config/partition dùng lại và giữ FK region cùng run. Header dependencies ngoài tile có source refs. Đọc thêm coverage không tự tăng semantic data_revision; correction/source switch mới cần invalidate theo nghĩa đầu vào.

Original R2 keys cũ giữ nguyên. Key mới theo owner/document/version/format; representation/rendition/scoped artifact keys có registry/hash và retry cleanup. Local scratch bounded/TTL, không là nơi lưu bền. Không tự tái áp cache Windows đã từng được yêu cầu revert.

Migration expand→compatible readers→legacy snapshot/bindings backfill→non-PDF rollout→tighten. Legacy refs có namespace riêng, không giả #/texts của Docling; thiếu source có fallback/unavailable có nhãn, không parse lại rồi thay lịch sử. Không sửa raw evidence/answer/input IDs, không download/reupload toàn PDF chỉ để backfill.

Worker/backend mới deploy trước UI/capability. Backfill dry-run/checkpoint/resume/hash verify; giữ completed immutability, không bypass trigger tùy tiện. Rollback bằng flag và compatible readers; SQL destructive downgrade chỉ DB test trống. Chọn Alembic revision sau kiểm heads thực tế, không đóng đinh số 0018.

## 7. Adapter và các trường hợp khó

### Markdown

Dùng AST parser có source positions; hỗ trợ CommonMark và GFM tables. Pin version sau spike offset. UTF-8 có/không BOM, mapping CRLF giữ nguyên original. Invalid UTF-8 trả TEXT_ENCODING_UNSUPPORTED, không đoán encoding gây sai tiếng Việt. Heading/đoạn trùng nhau vẫn ID khác; code fence và nội dung tệp không được nâng thành instruction/tool policy. Frontmatter chỉ là metadata có nhãn. Bảng có cell/row locator, không chỉ một text blob. Không fetch remote images/include mặc định; HTML được sanitize.

### DOCX

Tạo adapter riêng, không gọi extract_docling_artifact hiện tại vì mở PyMuPDF. Dùng Docling cho structure/semantics và OOXML mapper cho part/path/cell. Spike phải chứng minh mapping; nếu không đạt, dùng direct OOXML structure và Docling enrichment. Không match text để gán paragraph index vì đoạn lặp sẽ sai.

Giữ paragraph/table xen kẽ, list numbering, run text, merge spans và header paths. Một số chia qua nhiều run vẫn một token có nguồn. Footnotes/endnotes/headers có part phân biệt. Tracked changes chưa resolve thì cảnh báo cần chọn revision, không trộn hai bản. Viewer reflow với block IDs; không hứa đúng phân trang Word. Ảnh nhúng có anchor, chỉ crop/chart read khi câu hỏi cần.

### XLSX

Adapter native cells dùng openpyxl/OOXML. Docling có thể bổ sung logical structure nhưng số và cell address lấy từ workbook. Dữ liệu lưu: raw_storage_value, cell_type, number_format, formula, cached_value, cached_status, display_text, sheet_id, cell_address, merge_anchor, hidden flags. Parse exact numeric XML token/Decimal có policy; không qua float rồi tuyên bố khôi phục precision gốc.

- Công thức và cached value là hai dữ liệu khác nhau. data_only đọc kết quả đã lưu, không tính công thức. Thiếu cache: FORMULA_VALUE_UNAVAILABLE. Có cache nhưng không chứng minh còn mới: FORMULA_CACHE_UNVERIFIED, nêu đó là giá trị lưu trong file. Không refresh external links.
- `0.125` với format `0.0%`: raw `0.125`, display `12.5%`; semantic percent chuẩn `12.5` và transformation nhân 100 có ghi nhận. Không normalize hai lần. Phép tăng trưởng và điểm phần trăm dùng operation riêng.
- Phân biệt số 0, blank, formula trả rỗng, lỗi #DIV/0!, #N/A, text ID 00123. Không đổi error/missing thành 0. Ngày có date system 1900/1904; không coi mọi số serial là ngày hoặc lấy tên sheet/năm upload làm kỳ chắc chắn.
- Ô gộp dùng top-left anchor; giữ merge range, không copy số vào mọi ô phủ. Header inheritance có derivation và source IDs.
- Mặc định scope visible-only với coverage rõ. Có hidden/filter ảnh hưởng câu “tổng toàn bộ” thì hỏi lại/cho chọn phạm vi; không lặng lẽ bỏ. Người dùng chọn hidden scope thì viewer hiện nhãn tương ứng.
- Named range chỉ resolve nội bộ có giới hạn; external/volatile không tự chạy. Native chart có series refs thì đọc ô nguồn, giữ provenance cell/series. DePlot dùng cho chart ảnh khi cần, không ghi đè ô native bằng số AI đọc từ ảnh.
- Không eval công thức workbook. Calculator hiện có chỉ tính operation do câu hỏi yêu cầu trên evidence đã chụp. Sửa evidence không ghi lại workbook.

## 8. API và tool contract

Giữ upload routes, capability bổ sung supported_formats, limits, viewer_kind và supported_operations. Upload request gồm tên, size, MIME khai báo, hash tùy chọn; MIME rỗng/octet-stream được sniff theo policy, mismatch thật phải reject.

| Endpoint đề xuất | Kết quả |
|---|---|
| GET .../documents/{id}/manifest?version_id= | Summary + outline/sheets; 202 chuẩn bị, lỗi có retry action; không dump workbook |
| GET .../documents/{id}/content?version_id=&block_id=&cursor=&limit= | Window blocks sanitize, tối đa 100; cursor bound version |
| GET .../documents/{id}/sheets/{sheet_id}/cells?version_id=&range= | Typed cells, headers/merges; tối đa 2.000 cells/window |
| GET .../documents/{id}/sources/{region_id}?version_id= | Resolve source thuộc owner/chat/version; locator + source window |
| GET .../documents/{id}/file | Original đúng MIME; PDF endpoint cũ tiếp tục hoạt động |
| POST .../messages | Thêm document_version_id, source_selection, context_mode auto/selection; snapshot vào job |

GET chỉ đọc readiness/source, không enqueue conversion. Thiếu derivative thì trả 202 cùng readiness/task reference nếu có; client gọi POST preparation/renditions có Idempotency-Key để ensure/retry. Không block API convert Office. Tool đọc nguồn trong answer đi qua application service với budget.

Client/model không gửi owner ID, SQL, Python, arbitrary XPath, storage path hoặc URL tùy ý. Server resolve selected source IDs và giới hạn trước enqueue. Tool nhận selectors đã typed: list_sections/read_blocks/list_sheets/read_cells; giữ chart/calculator adapters hiện có. Mỗi call trả IDs, typed data, coverage/omitted scopes, warnings, duration/cache hit. Cap tổng calls/bytes/cells/time cho toàn câu hỏi, không chỉ cap mỗi call.

AI context là outline + selected blocks/rows + evidence refs + lịch sử liên quan. Thay fit_context theo page bằng budget theo blocks/tokens; PDF có bridge. Thiếu nguồn thì đọc thêm trong budget hoặc trả thiếu dữ liệu/hỏi lại. Citation quote phải khớp exact span trong block đã cấp; citation số trỏ evidence revision thật. Model không tự sinh tọa độ. Response locator mới, page/bbox cũ chỉ thêm cho PDF.

## 9. Frontend và ngôn ngữ hiển thị

SourceViewer dispatch theo verified format, lazy import MarkdownViewer/WordViewer/WorkbookViewer; PDF giữ PdfStage. CitationLink và source focus controller dùng chung. Không cần thêm route độc lập cho từng extension, vẫn mở trong workspace hiện có.

| Viewer | Thao tác | Citation |
|---|---|---|
| MD | Outline, search, read/source modes | Scroll đúng block/dòng và span |
| DOCX | Outline, text/table/image, zoom chữ | Focus part/path hoặc cell, không lệ thuộc reflow |
| XLSX | Sheet tabs, virtual rows/columns, jump A1, formula bar, sticky headers | Mở sheet, fetch window, highlight range/merge |
| PDF | Trang, zoom, pan hiện có | Page/bbox normalized |

Desktop giữ đọc và chat cạnh nhau, panel resize trong giới hạn. Dưới 1.000px chuyển đọc/chat thành tabs; citation mở tab nguồn và có Quay lại câu trả lời. Focus bằng bàn phím rõ. Không cuộn chat khi đang xem lượt cũ; gửi câu hỏi mới hiển thị lượt đó ngay và có Dừng.

Citation nhãn: Trang 3; Mục Doanh thu · dòng 24–28; Bảng Kết quả · hàng 3 cột 2; Q1!D14. Dùng “Đang mở tài liệu”, “Đang tìm số liệu trong Q1”, “File chưa lưu kết quả ô công thức”. Không đưa parser/run/bbox vào nội dung phổ thông.

Query keys gồm account + version + manifest/rendition + selector/options. Logout/revoke xóa cache dữ liệu tài khoản. Scroll/active sheet là presentation state; không lưu workbook nhạy cảm vào localStorage mặc định. Request cũ file A bị abort/ignore khi mở B; đổi lại A dùng cache đúng version. Error/loading boundary và cleanup cho từng viewer.

## 10. An toàn, giới hạn và hiệu năng

Ngưỡng đề xuất để benchmark, chưa phải kết quả đã đo: original 100 MiB; Markdown 10 MiB; Office 10.000 ZIP entries, 512 MiB tổng giải nén, ratio 100:1 và actual-byte cap; XLSX 100 sheets, tối đa 200.000 nonempty cells xét mỗi câu hỏi. Không materialize sparse huge dimension. AST depth 64; cell response ≤2.000 và mục tiêu ≤512 KiB.

Prepare budget MD 30s, DOCX/XLSX 60s; scope read 20s trong tổng answer budget 90s gồm provider/tools. Parser cô lập process có timeout/resource cap, heartbeat độc lập; concurrency khởi điểm 2 parse jobs/worker, 1 heavy job/user, CRUD không đi chung hàng đợi nặng. Thay đổi các ngưỡng qua capability/config sau số đo.

Office ZIP kiểm content types/parts, không chỉ magic PK. Chặn password, macro, external XML entities/DTD, zip slip/bomb, embedded OLE; không tự tải links. Markdown/Word HTML sanitize + CSP. Tệp là dữ liệu không tin cậy, không cấp instruction priority cho nội dung tệp. Export CSV sau này phải chống formula injection.

Presigned URL chỉ một attempt/key; HEAD và stream validate size/hash. Logs có trace/IDs/duration/counts, không chứa signed URL/token/full text/prompt. Lỗi terminal format không retry; transient R2/provider retry bounded. Worker advertise đúng handlers/format cài được. Cancel/delete/revoke chặn publish; cleanup keys có retry, không xóa original còn source/chat khác dùng.

## 11. Nghiệm thu và rollout

1. Expand migration nullable/new tables; dual-read locator/PDF cũ; dual-write PDF metadata trong giai đoạn chuyển.
2. Backfill có dry-run, đối chiếu hash/count/source IDs. Không sửa original/raw evidence.
3. Deploy worker/backend trước. Bật MD → DOCX → XLSX theo flags/capability; không sửa UI accept list để bật riêng khi server chưa hỗ trợ.
4. Tighten constraints sau backfill. Rollback tắt format mới bằng compatibility release, giữ khả năng tải original và xem lịch sử đã có.

Nghiệm thu: bốn viewer đúng loại; citation sau reload/restart mở đúng version/vị trí; original hash giữ nguyên; correction chỉ chat đó; recalc cùng message tạo revision mới; scope/truncation/formula-cache ambiguity có nhãn rõ; owner isolation/race/crash không publish stale; PDF auth/UTF-8/zoom/bbox/chat/direct-upload regression pass.

## 12. Tài liệu kỹ thuật và spike

[Docling formats](https://docling-project.github.io/docling/usage/supported_formats/) hỗ trợ MD/DOCX/XLSX ở upstream; cần kiểm version cài trong repo. [Docling serialization](https://docling-project.github.io/docling/concepts/serialization/) giữ spans bảng ở JSON/HTML, Markdown flatten spans. [openpyxl workbook loading](https://openpyxl.readthedocs.io/en/stable/tutorial.html) phân biệt formula/cached value và giới hạn read-only.

Spike lưu package versions, fixture hashes, precision/locator mapping và số đo. Không nâng dependency latest hoặc cam kết Word fidelity trước khi chứng minh.

## 13. Cập nhật triển khai trong worktree

Trang đọc nguồn đã được giới hạn theo cả số SourceRegion và byte ước lượng; response trả `next_offset` thực tế, giới hạn outline và không cắt đôi locator/quote. UI mở cửa sổ nhỏ ban đầu, tải tiếp bằng cursor server và nạp cửa sổ quanh citation mà vẫn giữ vùng đang xem. Đây là giới hạn tải/hiển thị; parser Markdown/DOCX vẫn tạo representation cấu trúc lúc chuẩn bị tài liệu.

Parser Markdown phân biệt dấu `|` được escape hoặc nằm trong inline code khi tách ô bảng. Source locator ghi cờ header; Markdown lấy theo hàng đầu của GFM table, DOCX chỉ đánh dấu hàng được OOXML khai báo `tblHeader`. Viewer dùng semantic table header, table caption ẩn cho trợ năng, và báo khoảng chưa tải khi citation mở một cửa sổ rời.

Trang nguồn đã xem được cache trong bộ nhớ trình duyệt theo session/document/version/offset, tối đa 12 trang trong 3 phút. Không cache nội dung trong localStorage; đăng xuất hoặc đổi danh tính xóa cache ở tab hiện tại và phát tín hiệu sang tab khác.

Các giới hạn production vẫn giữ nguyên: trạng thái migrations 0018–0021 trên PostgreSQL mục tiêu và live R2/browser acceptance chưa được xác nhận trong đợt này; DOCX chưa dùng Docling, chưa đọc header/footer/footnote/ảnh; Markdown chưa bao phủ mọi extension; native numeric corrections và tính toán chưa nối revision graph. Không coi thay đổi worktree là production acceptance.
