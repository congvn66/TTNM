# Plan 18 — Triển khai tài liệu đa định dạng

> Chi tiết cập nhật: [Plan 19 migration](19-multi-format-migration-plan.md), [Plan 20 xử lý đa loại tệp](20-multi-type-file-handling-plan.md), [Plan 21 UI refining](21-multi-format-ui-refining-plan.md). Dùng SourceRegion chung; manifest thuộc document_representations, native locators nằm trong origins. Ba plan này là chi tiết triển khai ưu tiên khi thuật ngữ cũ trong master khác nhau.


Ngày 04/12/2026. Trạng thái: **đã có vertical slice trong worktree; migration và acceptance còn mở**. Phần code hiện gồm upload/parser/viewer PDF, Markdown, DOCX, XLSX cùng source citation chung. Thiết kế: [multi-format-design.md](../multi-format-design.md); trạng thái chi tiết ở [Plan 19](19-multi-format-migration-plan.md), [Plan 20](20-multi-type-file-handling-plan.md), [Plan 21](21-multi-format-ui-refining-plan.md).

## 1. Đầu ra và thứ tự

Mục tiêu: upload, đọc, hỏi đáp, citation và correction cho MD/DOCX/XLSX bên cạnh PDF. Dùng chung auth, storage, calculator, queue và revision graph. Từng format có vertical slice (một luồng hoàn chỉnh từ upload đến câu trả lời/nguồn), không chỉ parser demo.

```mermaid
flowchart TD
    A[MF-00 Baseline và spike] --> B[MF-01 Contracts]
    B --> C[MF-02 Schema và store]
    B --> D[MF-03 Upload registry]
    C --> E[MF-04 Scoped worker]
    D --> E
    E --> F[MF-05 AI context và tools]
    B --> G[MF-06 Viewer shell]
    F --> H[MF-07 Markdown]
    G --> H
    H --> I[MF-08 DOCX]
    I --> J[MF-09 XLSX]
    J --> K[MF-10 Integration và security]
    R[RG-01 Recalc và purge gaps] --> K
    K --> L[MF-11 Latency và rollout]
```

MF-02/03 có thể làm song song sau khi freeze MF-01. Frontend shell dùng fixture contract trong lúc backend xây dựng; chỉ bật capability khi cả hai qua gate. Không đổi route hay làm lại sidebar không liên quan.

Ước lượng sơ bộ một dev hiểu repo: nền tảng MF-00..06 khoảng 8–12 ngày công; MD 2–3; DOCX 4–6; XLSX 5–8; integration/performance 3–5. RG-01 khoảng 3–5 ngày nếu audit xác nhận gap cũ. Đây là khoảng để lập kế hoạch, không phải deadline; điều chỉnh sau spike và kết quả regression.

## 2. Tasks chi tiết

### MF-00 — Baseline và spike khả thi

**P0. Phụ thuộc:** không. **Owner đề xuất:** integration.

- Ghi commit SHA/worktree diff; giữ thay đổi sidebar/mock PDF đang có, không reset để dựng baseline.
- Inventory page_number/application/pdf/.pdf/PDF.js/quote_bbox, source/evidence validators, storage keys và helper copy/confidence/reportChecks.
- Kiểm dependency từ `pyproject.toml` ở repo root và environment thật; không giả định có manifest trong services/backend. Ghi version Docling/openpyxl/Markdown parser.
- Spike MD offset với CRLF/BOM/emoji; DOCX paragraph trùng, OOXML mapping và merge; XLSX raw precision/formula/cache/date/merge. Chốt canonical block/tile dedup.
- Ghi hành vi PDF hiện tại: upload/auth/chat/citation/correction/cache; tách kết luận đọc code và runtime test.

**Đầu ra:** file kết quả spike khi triển khai, package/version decision, fixture manifest và danh sách unknowns. **Gate:** locator/precision chứng minh bằng fixture; không coi extension supported là citation đúng.

### MF-01 — Contracts và domain locator

**P0. Phụ thuộc:** MF-00. **Owner:** backend/data.

**Tạo dự kiến:** `source-region-v1`, `document-representation-v1`, `source-block-v1`, `document-evidence-v3`, `provider-extraction-v2`, `source-citation-v1`, `question-plan-v3` trong contracts cùng examples/schema.json.

- Validator discriminated union, offsets/ranges, types, size caps, coverage/omitted scopes và exact decimals.
- Block/cell identities gắn version/parser; text selector Unicode convention rõ; server IDs thay tọa độ do model tự tạo.
- Snapshot formula metadata và provenance; map enum mới/cũ có kiểm soát. Semantic/calculation schema giữ version nếu không đổi nghĩa, tăng version khi đổi breaking.
- Bridge PDF v2→v3 giữ IDs/meaning; không sửa contract v2 tại chỗ để nhận non-PDF.
- Cập nhật contracts README, api-contract/domain-rules/requirements/traceability. FR-MF-UPLOAD/READ/LOCATOR/CORRECT/CACHE/ERROR có ID và case liên kết.

**Gate:** bốn format có valid fixture; reject trang giả, range/offset ngoài source, bbox sai, version thiếu; bridge round-trip PDF; contract test model tool/output và HTTP consumer cùng version.

### MF-02 — Migration, repository và backfill

**P0. Phụ thuộc:** MF-01. **Owner:** backend/data.

**Sửa:** migration kế tiếp, domain models/types, `postgres/runtime_store.py`, `revision_store.py`, `upload_repository.py`, JSON offline adapter, schema inventory/generator. Tạo repositories cho manifests/renditions khi cần, không dồn thêm SQL vào main.py.

- Kiểm Alembic heads; worktree có 0017 chưa commit. Nối revision đúng head, không đóng đinh số tiếp theo từ plan.
- Thêm document_representations/source_region_bindings/document_renditions theo Plan 19; page_count/page_number có CHECK theo format. Không tạo bảng manifest riêng, không UPDATE completed evidence để backfill. Provenance và extraction scope enum đồng bộ contract.
- Canonical partition unique version/adapter/options: block IDs hoặc sheet tiles; scopes overlap dùng lại cùng completed run/regions. Header dependencies giữ source refs; không double-count.
- Backfill PDF locator có dry-run counts/hash/invalid records; giữ evidence/answer IDs và immutability. Không bypass trigger tùy tiện.
- Save/load không hardcode PDF/page_count=1; GET session summary không chứa workbook/manifest đầy đủ. Owner-scoped joins/FKs được kiểm.

**Gate:** migration DB trống và DB có PDF/history/corrections, PDF hash/IDs giữ; restart đọc non-PDF locator; unique/concurrent writes không duplicate. Downgrade chỉ DB test trống; rollout rollback bằng flag/bridge. Cập nhật data-model/initial-schema/generator cùng PR implementation.

### MF-03 — Upload đa định dạng

**P0. Phụ thuộc:** MF-01. **Owner:** upload/backend.

**Tạo đề xuất:** `application/ingestion/formats.py`, `validation.py`. **Sửa:** api/uploads, upload repository, worker/upload_handlers, legacy API edge, shared/api/uploads.js và useReports.

- Registry extension/MIME/sniffer/adapter/viewer/caps; verified MIME từ nội dung thật, OOXML part/content types phân biệt DOCX/XLSX.
- MIME rỗng/octet-stream có policy sniff; mismatch chắc chắn reject. Không đổi tên/suffix thành PDF, tempfile/key có đúng loại; hash nguyên bytes gốc.
- Giữ presigned attempt/renew/cancel/idempotency. Version + prepare job + intent published commit atomically như pattern hiện có.
- Giới hạn compressed/uncompressed actual bytes, file password/macro/ZIP lỗi/UTF-8 lỗi; không chỉ kiểm PK hoặc Content-Type client.
- Legacy PDF còn hoạt động trong rollout; UI không fallback non-PDF vào persist_pdf. Capability phản ánh migration và heartbeat worker thật.

**Gate:** mỗi format create→PUT→complete→prepare; mismatch/oversize/zero/macro/password/zip bomb reject có mã; cancel/complete race và duplicate Idempotency-Key không tạo duplicate resource; không log signed URLs.

### MF-04 — Preparation và scoped worker

**P0. Phụ thuộc:** MF-02/03. **Owner:** worker/backend.

**Tạo đề xuất:** ingestion service/ports/adapters; `worker/document_handlers.py`. **Sửa:** runner dispatch, queue capability/priority/failure handling, _publish_upload và cache helpers.

- Job prepare_document tạo manifest bounded. Đọc scope trong answer job qua service với lease/cache riêng ở bản đầu; chưa dùng job con khiến worker cha đợi worker con.
- Normalize selector→partitions/hash, dedup/reclaim, heartbeat độc lập. Không giữ DB transaction khi parse/provider; parsing timeout hủy được.
- Manifest ready không đồng nghĩa full evidence ready. Tắt prefetch mọi chart cho non-PDF; hành vi PDF prefetch cũ chỉ thay ở PR riêng có gate.
- Publish completed extraction/regions/evidence trong transaction sau lease/owner check; IDs phải durable trước answer inputs.
- Preparation chưa xong: bounded dependency retry, không spinner/job vô hạn. Terminal parse lỗi kết thúc message có action; transient retry bounded.
- Registry artifact và scratch TTL/quota/finally; cancellation/revocation/deletion check trước publication.

**Gate:** hai worker cùng scope, scopes overlap, crash trước/sau commit, reclaim, xóa nguồn khi chạy; một kết quả visible/không trùng evidence/không orphan. Không tự áp lại các thay đổi Windows cache đã được user revert trước đây.

### MF-05 — Context engineering và tools

**P0. Phụ thuộc:** MF-04. **Owner:** AI/backend.

**Sửa:** document_assistant_flow, document_assistant, question_planner, p0_pipeline, citation validators và calculator binding.

- Context outline→scopes theo block/sheet/range với ngân sách tổng calls/bytes/tokens/cells/time. PDF qua bridge; không giả một sheet là một page.
- Tools list_sections/read_blocks/list_sheets/read_cells và chart/calculator hiện có có schema/allowlist; tool không vượt owner/version/selected scope.
- Follow-up giữ câu hỏi/selection/version liên quan nhưng lấy current evidence revision. Ambiguity sheet/period/unit hỏi lại, thiếu nguồn có coverage/omission rõ.
- Citation text exact quote/span trong block đã cấp; numeric bind evidence revision. Model không tự tạo locator.
- Formula cache status ảnh hưởng cách diễn đạt; calculator chụp inputs/scopes đầy đủ, phân biệt growth và điểm phần trăm.
- Trace dùng tool-invocation-v1: ID, duration, size, cache hit; không log full prompt/text/token.

**Gate:** mock model happy/failure và provider smoke cùng contract; malicious tool args/source ngoài phạm vi bị reject; cùng dữ liệu bốn format cho cùng numeric result; không trả lời như đã xác minh phần chưa đọc.

### MF-06 — Viewer shell và citation controller

**P0. Phụ thuộc:** MF-01. **Owner:** frontend.

**Tạo đề xuất:** features/source-viewer/SourceViewer.jsx, CitationLink.jsx, SourceOutline.jsx, viewerState.js; giữ PdfStage tại chỗ trong giai đoạn đầu.

**Sửa:** ReaderApp/useReports/Notes/AnswerText/DataPanel/CellCard cùng helpers cells/charts/reportChecks.

- Dispatch/lazy import theo verified format/capability. PDF cũ không bị gộp với Office parser.
- Citation focus: đúng version→sheet/block→fetch window→highlight; có Quay lại câu trả lời. Request cũ abort/ignore khi đổi file.
- Không hiển thị trang giả. Nhãn chung Tài liệu, per-format metadata ở context cần thiết; không thêm scene thư viện cũ đã bỏ.
- Cache account/version/rendition/options, logout clear; restore sheet/scroll/selection an toàn. Không lưu workbook vào localStorage mặc định.
- Composer không khóa theo full extraction; pending/dừng/error cùng turn. Responsive dưới 1.000px đọc/chat tabs; keyboard/focus return và error boundary từng viewer.

**Gate:** component dispatch/citation routing tests; không gọi PDF.js với non-PDF; PDF bbox/auth/zoom pass; A→B→A response race; nội dung không bị menu/panel che.
### MF-07 — Markdown vertical slice

**P1. Phụ thuộc:** MF-04/05/06. **Owner:** adapter/frontend.

Tạo AST adapter/source map và MarkdownViewer. Preserve UTF-8 original, BOM/CRLF offsets, duplicate headings, code/list/GFM table locators. Sanitize HTML; không remote fetch/include. Read/source mode dùng cùng block identity. Chạy slice upload→hỏi text→hỏi bảng→citation→sửa số→reload/history; correction gate cuối chờ RG-01.

**Gate:** tiếng Việt/emoji/escaped pipes/code/math, heading/quote trùng có vị trí đúng; encoding lỗi rõ; follow-up không parse lại toàn tệp khi manifest còn hợp lệ.

### MF-08 — DOCX vertical slice

**P1. Phụ thuộc:** MF-07 + spike mapping. **Owner:** adapter/frontend.

Tạo DOCX adapter/OOXML source map, WordViewer và owner-scoped embedded assets. Giữ paragraph/table order, run text, list/merged headers, footnotes/image anchors; track-changes policy explicit. Không OCR text native. Viewer reflow/table cuộn ngang, highlight bám part/path/cell dù đổi theme/font/width. Không ghi correction vào binary.

**Gate:** paragraph trùng, nested/merged table, table xen paragraph, ảnh chart và footnote; locator sống sau restart; unsupported content có coverage warning. Mapping Docling→OOXML không đạt thì direct mapper theo quyết định MF-00, không text matching suy đoán.

### MF-09 — XLSX vertical slice

**P1. Phụ thuộc:** MF-08. **Owner:** spreadsheet/backend/frontend.

Tạo workbook adapter + bounded sheet/cell API + WorkbookViewer. Pin openpyxl sau spike, bổ sung raw XML numeric token reader khi cần. Metadata sheet/merge/date system/named range, number format/raw/display/formula/cache tách biệt.

Đọc canonical tiles khi người dùng hỏi hoặc mở vùng. Grid virtualized rows/columns, sheet tabs, sticky headers, range picker, jump A1 và formula bar. Merged header có provenance; hidden/filter chọn scope rõ. Native chart resolve cell series, chart ảnh mới dùng image tool khi cần. Không eval workbook hoặc gửi toàn sheet tới LLM.

**Gate:** zero/blank/negative/text IDs/date/percent/high precision, nhiều sheet trùng cell address, formula cache thiếu/lỗi/external, merged/hidden/filter; lookup/sum/growth đúng scope/unit; sửa evidence chỉ ảnh hưởng chat và original SHA-256 giữ nguyên.

### RG-01 — Các gap runtime cần đóng trước nghiệm thu correction/lifecycle

**P0 release gate, PR riêng. Owner:** backend/runtime. Đây là việc hoàn thiện phần đã có, không gọi generic sửa số/history là chưa có.

- Audit lại loader answer revisions (hiện chỉ current), sync lấy `[0]`, input_data_revision ghi 0 và dirty marking qua revisions cũ trong baseline.
- Nối recalculate endpoint/worker vào cùng assistant message, tăng answer revision, check fence/quyền/lease khi commit; UI chọn v1/v2 và inputs đúng từng bản.
- Nối verify/restore từ domain xuống API/store/UI; verify không làm stale nếu value/semantics không đổi; action append-only.
- Purge user resource có dispatcher, registry keys và retry. Không dùng guest purge toàn owner để xóa một document; original có reference khác phải giữ.

**Gate:** sửa một số→chỉ affected answers stale→tính lại cùng message ID tạo revision mới→restart xem v1/v2 đúng inputs. Cancel/delete/retry không publish stale hoặc xóa nguồn còn dùng. Các slice có thể mở demo read/chat trước gate này, nhưng không tuyên bố correction/lifecycle hoàn chỉnh.

### MF-10 — Integration, security, lifecycle

**P0 release gate. Phụ thuộc:** formats được bật + RG-01. **Owner:** QA/backend.

Hai tài khoản trong DB test biệt lập, upload/mở/hỏi từng format; thử cross-owner file/manifest/asset/source/job/IDs. CRUD/rename không đổi binary; trùng tên không overwrite; cùng hash khác owner không chia quyền. Xóa khi prepare/read/answer running, revoke khi fetch window, edit khi provider đang chạy; R2 cleanup retry sau network failure.

Kiểm XSS/SSRF, XML external entities, ZIP traversal/bomb, macro/password, sparse huge dimension và malformed formulas; parser bounded. Restart API/worker/browser, wipe local cache, kiểm PostgreSQL/R2 persistent data và original hash. Mock pass không thay live smoke; môi trường test ghi rõ, không seed/drop DB thật mặc định.

**Gate:** test matrix dưới có evidence pass hoặc blocker rõ; live adapter versions/env/commit lưu không có secrets. Chưa đủ gate thì flag format đó tắt.

### MF-11 — Latency, vận hành và rollout

**P1. Phụ thuộc:** MF-10. **Owner:** integration/frontend.

Đo tách upload transfer/validation/manifest ready/question accepted/queue wait/parser/tools/provider/commit/viewer first content/citation focus. Cold/warm, p50/p95, file size/rows/blocks/pages, machine/network/package versions. Không gom provider delay vào “database chậm”. Test ít nhất 20 lượt cold và 20 warm mỗi class fixture nếu có thể; sample nhỏ phải báo giới hạn.

Mục tiêu benchmark, chưa phải kết quả: CRUD p95 <1s trên mạng demo; phản hồi pending UI <100ms; window warm <200ms; window cold <2s với ≤2.000 ô; citation warm <500ms; answer trong budget 90s kết thúc success/error/cancel rõ. Nếu không đạt phải lưu số đo/bottleneck trước khi nâng giới hạn.

Flags đề xuất DOCUMENT_FORMATS_ENABLED/SOURCE_LOCATOR_V1_ENABLED/LAZY_SOURCE_READ_ENABLED. Bật nội bộ MD→DOCX→XLSX sau capability/schema/worker/UI check. Tắt format mới không làm PDF/history/original của file đã upload mất khả năng mở. Smoke sau deploy, rehearsal rollback bridge. CRUD không queue cùng parser/provider nặng.

## 3. Fixture và kiểm thử

Fixture giả được generator tạo ở `tests/fixtures/multi_format/`, golden manifest có hashes/expected values/locator và parser version. Không commit file người dùng; không overwrite 20 mock PDFs baseline khi chỉ thêm fixture mới.

| Case | Thao tác/fixture | Điều kiện quan sát được |
|---|---|---|
| MF-T01 | Cùng bảng doanh thu ở bốn format | Cùng result/decimal/unit/kỳ; source locator đúng từng loại |
| MF-T02 | MD CRLF/BOM/emoji/heading trùng | Bytes/dòng/block đúng; read/source highlight cùng nội dung |
| MF-T03 | DOCX đoạn lặp, table merged/xen paragraph | Không focus sai đoạn/ô, giữ span/header path/order |
| MF-T04 | XLSX D14 ở ba sheets | Citation đúng sheet, không lấy cùng địa chỉ sheet khác |
| MF-T05 | Zero/blank/text ID/percent/date/precision | Raw/display/type/semantic phân biệt; không nhân percent hai lần |
| MF-T06 | Formula thiếu cache/lỗi/external | Không đoán hoặc fetch network; thông báo hành động rõ |
| MF-T07 | Hidden/filter/merged range | Scope explicit, không double count, ambiguity hỏi lại |
| MF-T08 | Hai workers đọc scope trùng/chồng | Lease/dedup đúng và cùng evidence IDs |
| MF-T09 | Chat A sửa số, chat B/user B mở | Isolation đầy đủ, original không đổi |
| MF-T10 | Recalc/restart/xem lịch sử | Cùng message ID, revisions/input snapshots đúng |
| MF-T11 | Xóa/revoke khi worker chạy | Không publish stale, cleanup retry idempotent |
| MF-T12 | Script/remote image/XML/ZIP độc | Không execute/fetch, bounded rejection và không orphan |
| MF-T13 | A→B→A khi response A chậm | Không ghi stale response vào B, sheet/chat state đúng |
| MF-T14 | PDF baseline | Auth, UTF-8, zoom/bbox, direct upload, thứ tự chat không hồi quy |
| MF-T15 | Mất DB/R2/provider, retry/reclaim | Không duplicate pair/revisions, terminal state rõ |
| MF-T16 | Workbook sparse/dimension cực lớn | Không materialize empty grid, RAM/payload/quota có giới hạn |
| MF-T17 | Nâng parser/file version | Citation cũ vẫn mở representation cũ hoặc báo unavailable rõ; không đổi sang source mới |
| MF-T18 | Cancel/complete cùng lúc, renew attempt | Không publish sau cancel, stale attempt không thay original |

Unit: sniff/locator/decimal/merge/formula metadata. Contract: HTTP/tool/model output schemas. PostgreSQL integration: migration/FK/owner/transaction/fence/dedup. Component/E2E: viewer/selection/citation/pending/cancel/correction. Live smoke: parser thật, OpenRouter theo config, Supabase/R2 môi trường test. Không dùng việc tên test tồn tại để ghi pass.

## 4. Ranh giới PR và bàn giao

| PR | Tasks | Gate trước merge |
|---|---|---|
| 1 | MF-00/01 | Adapter decisions + contracts/bridge fixtures |
| 2 | MF-02/03/04, tách nhỏ nếu diff lớn | Migrations + verified upload/manifest + lease/race |
| 3 | MF-05/06/07 | Markdown end-to-end, PDF regression |
| 4 | MF-08 | DOCX citation/merged/native text |
| 5 | MF-09 | XLSX precision/formula/cache/scope/grid |
| R | RG-01 | Revision graph/purge runtime acceptance |
| 6 | MF-10/11 | Live security/persistence/latency + rollback |

Implementation PR phải cập nhật `product-scope.md`, `data-model.md`, `initial-schema.sql`, `processing-flows.md`, `api-contract.md`, `security-operations.md`, `HANDOUT/README.md`, env/setup và contract/schema inventory tương ứng. Các mô tả PDF-only trở thành baseline lịch sử khi feature flag được rollout, không chỉ vì upstream Docling nhận Office.

Lưu test evidence ở CI artifact hoặc `runtime/test-results/multi-format/` đã gitignore: commit/config/package versions/fixture hashes/p50/p95/pass-fail-skip/blockers. Không lưu credentials/full tài liệu thật. Mỗi PR ghi rõ capabilities bật/tắt và chưa verified.

## 5. Kiểm tra docs và lệnh test khi triển khai

Repo AGENTS yêu cầu baseline `python scripts/run_flow_tests.py`; script gọi generator và có thể rewrite mock PDFs. Worktree hiện có mock PDF thay đổi, cần snapshot/đối chiếu trước khi chạy; không reset fixture để lấy test xanh. Đợt viết plan dùng design consistency validator không ghi fixture, không gọi là đã kiểm thử tính năng đa định dạng.

Khi code được triển khai: `.venv/Scripts/python.exe -m pytest` theo paths tests mới; `python scripts/run_backend_skeleton_tests.py` chạy unit/contract; trong `apps/web` chạy `npm test -- --reporter=dot` và `npm run build`. Migration/integration dùng database test rõ ràng, không lấy production DATABASE_URL mặc định để seed/drop. Chạy baseline generator khi worktree được bảo vệ.

Báo riêng từng lớp: đã chạy/pass/fail/skip/chưa chạy và lý do. Tạo tài liệu không chứng minh adapter/provider/network/live DB đã đạt gate.
