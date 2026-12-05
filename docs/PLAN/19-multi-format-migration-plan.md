# Plan 19 — Migration sang nguồn tài liệu thống nhất

Ngày: 04/12/2026. Trạng thái: **worktree có migration 0018 và 0019; trạng thái trên PostgreSQL mục tiêu chưa được xác minh trong thay đổi hiện tại**. Migration và acceptance gate vẫn cần kiểm tra trước khi bật định dạng mới trên DB dùng chung.

Đọc cùng [logic xử lý đa loại tệp](20-multi-type-file-handling-plan.md), [UI refining](21-multi-format-ui-refining-plan.md) và [master plan](18-multi-format-implementation-plan.md). Các quyết định ở ba plan 19–21 cập nhật chi tiết cho Plan 18; thiết kế dữ liệu trong plan này là chuẩn khi thuật ngữ cũ khác nhau.

## 1. Kết quả cần đạt

Một citation của PDF, Markdown, DOCX hay XLSX đều tham chiếu `source_region_id`. Backend resolve ra nội dung chuẩn hóa và vị trí gốc. Không yêu cầu frontend/model tự hiểu tất cả chi tiết parser.

- Original trong R2 bất biến; giữ nguyên key/hash/IDs của tài liệu đã có.
- DoclingDocument là biểu diễn chuẩn hóa ưu tiên. Representation có ID riêng và loại `docling_json`, `legacy_pdf` hoặc `indexed_native`; không gán nhãn Docling cho artifact PDF cũ không đúng schema.
- Manifest (outline, sheets, counts, coverage) là thành phần của representation. **Không tạo bảng document_manifests riêng.**
- Rendition chỉ là nội dung dẫn xuất để xem như ảnh/HTML snapshot, không trùng vai trò representation.
- Citation bind đúng document version và representation cũ; reparse hoặc upload version mới không sửa lịch sử cũ.
- Không thay đổi mô hình users/projects/chats chỉ để thêm định dạng. Không coi việc migration xong là recalculate/purge runtime đã xong.

## 2. Đối chiếu schema thật và quyết định nâng cấp

Baseline đọc worktree `aaron/sidebar-projects`. Phải kiểm migration head thực tế trước implementation: có file 0017 trong worktree chưa commit.

| Nơi hiện tại | Ràng buộc cần xử lý | Quyết định |
|---|---|---|
| document_versions | content_type mặc định PDF; CHECK ready/failed yêu cầu page_count | Format xác minh riêng; ready non-PDF không cần page; failed validation không bắt có page |
| upload_intents, migration 0015 | declared_content_type chỉ PDF | Nới allowlist; MIME khai báo không phải verified MIME |
| source_regions | page_number NOT NULL; bbox; FK extraction run | page nullable cho non-PDF; giữ IDs/FK; thêm bindings nguồn thống nhất |
| extraction_runs | scope base_document/on_demand_chart, trigger CHECK theo scope | Thêm representation và source_selection scope; preparation ở representation/job, validate trigger/selector theo scope |
| extracted_evidences | FK region cùng extraction_run | Giữ FK; không chuyển region sang run khác khi backfill/dedup |
| completed extraction/revisions | Trigger bất biến | Không UPDATE evidence/completed artifact để đổi locator |
| runtime_store/revision_store/JSON adapter | page/MIME/filename PDF assumptions | Dual-read/write và SourceRegion projection ở repository |
| answer_inputs/answer_scopes | Dependency graph hiện có | Giữ references; extension selectors và gap runtime được kiểm riêng |

## 3. Hợp đồng nguồn chung

Citation HTTP/model output dùng reference; chưa cần serialize origin đầy đủ trong mỗi câu trả lời:

```json
{
  "schema_version": 1,
  "source_region_id": "region-uuid",
  "document_version_id": "version-uuid",
  "evidence_revision_id": null
}
```

`evidence_revision_id` bắt buộc với citation số đã dùng làm đầu vào; text citation có thể null. Resolver trả `SourceRegion`:

```json
{
  "schema_version": 1,
  "id": "region-uuid",
  "document_version_id": "version-uuid",
  "representation_id": "representation-uuid",
  "item_ref": "#/tables/1",
  "kind": "table_cell",
  "selector": {"type": "table_cell", "row": 3, "column": 2},
  "origins": [{"type": "xlsx_range", "sheet_id": "sheet-2", "sheet_name": "Q1", "range": "D14"}],
  "text": "120"
}
```

- `origins` là danh sách vì một block có thể trải nhiều trang; không đặt bbox ở root chung.
- `selector.type`: whole_item, text_span, table_cell, table_range. Row/column 1-based theo bảng canonical, không nhất thiết là địa chỉ Excel; origins giữ địa chỉ gốc.
- text_span dùng Unicode code point `[start,end)` theo canonical text; JS chuyển offset rõ ràng. Byte/dòng MD nằm trong origin, không trộn với char offset.
- item_ref chỉ có nghĩa trong representation cụ thể, không dùng làm PK toàn hệ thống. Không match đoạn bằng nội dung để tái gán IDs khi reparse.
- Không có native origin vẫn có thể dẫn tới canonical item nếu đọc được; UI ghi “Vị trí trong nội dung đã đọc”, không hứa bbox/dòng gốc. Adapter công bố khả năng native location trước khi format được nghiệm thu.

## 4. Bảng và cột cần thêm

### 4.1 document_representations

| Trường | Kiểu/ý nghĩa |
|---|---|
| id | UUID PK |
| document_version_id | FK version; owner resolve qua document |
| representation_kind | legacy_pdf/docling_json/indexed_native; indexed_native có index và partition artifacts theo Plan 20 |
| parser_name, parser_version, options_hash | Định danh parser/config dùng để tạo nội dung |
| input_sha256 | Hash original thực sự đã đọc |
| generation | Số tăng cho lần chuẩn bị có chủ đích; retry dùng cùng generation |
| status | queued/running/completed/failed/cancelled |
| manifest | JSONB summary/outline/sheet descriptors bounded; content lớn ở R2 |
| artifact_key, artifact_sha256 | Docling JSON hoặc legacy snapshot đã freeze; có thể null khi chưa completed |
| error_code, created_at, completed_at | Lifecycle/diagnostic an toàn |

Unique `(document_version_id, parser_name, parser_version, options_hash, generation)`. Retry không tạo generation mới. Index `(document_version_id,status,created_at DESC)`; completed payload bất biến. Không tạo FK active_representation ở cả hai phía gây circular insertion: version có active_representation_id nullable được cập nhật sau publication, FK deferred hoặc validate cùng transaction; chưa completed không activate.

Manifest chứa block descriptors và sheet inventory theo cursor nếu lớn; không dump toàn bộ text/workbook. Docling refs được bổ sung bằng native origin map do adapter tạo khi cần, có hash cùng artifact.

### 4.2 source_region_bindings — sidecar cho vùng nguồn

Bảng mới append-only: `source_region_id PK/FK`, `representation_id FK`, `item_ref TEXT`, `selector JSONB`, `origins JSONB`, `binding_schema_version`, `created_at`.

Đây là cách backfill metadata mà không sửa rows source/evidence thuộc extraction completed. SourceRegion là projection join source_regions + binding + representation/version; **không tạo một định danh evidence thứ hai**.

Kiểm binding: representation.version phải bằng extraction_run.version của source_region; selector hợp lệ trên item tồn tại; origins chỉ nằm trong đúng original. Binding đã publish không UPDATE; tái parse tạo run/region/binding mới, lịch sử cũ giữ. Nếu backfill gặp nguồn không đủ locator thì ghi coverage gap và giữ fallback PDF cũ, không bịa item_ref.

### 4.3 document_renditions

`id`, `representation_id FK`, `kind`, `generator/version`, `options_hash`, `status`, `artifact_key/hash`, `error_code`, timestamps. Unique representation/kind/generator/options; kind: embedded_image, sanitized_html_snapshot, page_preview. Sheet window/text block response là projection API có cache, **không tạo hàng rendition cho từng request cuộn**.

### 4.4 Các bảng hiện có

- document_versions thêm `source_format` nullable khi migrate, `verified_content_type`, `active_representation_id`; giữ content_type legacy trong dual-write. preparation_status có thể derive từ active/pending representation; API không persist thêm state trùng nếu không cần query.
- source_regions.page_number bỏ NOT NULL khi backend bridge đã triển khai; CHECK page >0 nếu có. Không sửa region_type để biểu diễn file type; region_type vẫn paragraph/table/cell/image/chart.
- extraction_runs thêm representation_id, partition_key/selector_hash và scope_selector. Unique completed canonical partition/config; lease/claim cho running theo job/repository, không chỉ unique completed rồi để chạy duplicate tự do.
- upload_intents thêm source_format declaration/verified metadata hoặc validation_result JSONB; nới MIME CHECK theo policy sniff và giữ request hash version để replay idempotency không đổi nghĩa.
- Method vocabulary native/cached formula đi qua mapping đã version; nới DB CHECK trong migration riêng nếu cần. Không âm thầm ghi enum lạ vào extraction_method cũ.

## 5. Backfill PDF đang có

1. Dry-run thống kê versions, runs, regions, missing artifact, page invalid, evidence/answer pointers và orphan storage metadata; xuất IDs/counts, không dump tài liệu thật.
2. Tạo legacy representation theo version/run/config, ID deterministic và checkpoint; freeze snapshot từ artifact đang có. Một version có nhiều extraction generations được giữ representation tương ứng, không gộp hết vào bản mới nhất.
3. Item refs legacy dùng namespace `#/legacy_regions/{region_id}` trong snapshot thật. Không fake `#/texts/N` của Docling khi chưa convert.
4. Tạo sidecar bindings có origin PDF từ page/bbox hiện có. Không chỉnh evidence raw values, message sequences, answer IDs, input links hay original storage key.
5. Artifact đã thiếu: không tạo completed representation giả. Giữ PDF fallback nếu original còn; đánh dấu legacy source unavailable và lên repair job có chủ đích. Không chạy lại parser rồi thay nguồn lịch sử bằng kết quả mới.
6. Batch 200 versions khởi điểm, transaction ngắn theo batch; ON CONFLICT kiểm payload hash bằng nhau trước khi skip. Resume từ checkpoint; rerun không duplicate.
7. Đối soát before/after counts/hash/FK/samples; active pointer chỉ trỏ completed đúng version. Dừng backfill khi mismatch, không best-effort bỏ lỗi rồi tighten.

Bản gốc R2 không được download/reupload hàng loạt chỉ để backfill metadata. Snapshot mới ghi staging→publish DB reference; DB commit fail thì orphan cleanup dùng registry/TTL; không đánh dấu completed trước khi artifact được xác nhận tồn tại/hash đúng.

## 6. Các release migration

| Bước | DB | App/worker/UI | Gate |
|---|---|---|---|
| MIG-A expand | Bảng/cột nullable, index/FK mới, enum mở rộng | Code cũ vẫn chạy PDF | Migration trên DB clone, lock/timeout kiểm chứng |
| MIG-B compatible readers | Chưa bỏ legacy fields | Source resolver dual-read; PDF dual-write; workers advertise schema capability | PDF regression và owner tests |
| MIG-C backfill | Bindings/snapshots + checkpoint | Job backfill riêng, không chặn CRUD | Counts/hash/links khớp, gaps được xử lý |
| MIG-D non-PDF | Nới NOT NULL/CHECK có điều kiện | Backend+worker mới trước; feature flags MD→DOCX→XLSX | Mỗi format đạt handling/UI gate |
| MIG-E tighten | VALIDATE constraints mới cho dữ liệu mới | Ngừng legacy writes sau đo compatibility | Không còn caller ghi sai contract |
| MIG-F retire | Chưa đặt lịch drop | Telemetry chứng minh hết fallback | PR riêng, có retention/rollback review |

Số Alembic revision chọn sau `alembic heads/history/current`; không sửa migration 0015/0017 đã phát hành. Index CONCURRENTLY dùng bước ngoài transaction theo Alembic nếu dữ liệu đủ lớn; CHECK NOT VALID rồi VALIDATE khi phù hợp. Chọn lock_timeout/statement_timeout và kiểm pg_locks trên DB test, không để ALTER vô hạn.

Rollback vận hành: tắt nhận format mới, giữ compatible release đọc dữ liệu đã upload; hoàn nguyên flag/job routing, không drop bảng chứa non-PDF. Code cũ thuần PDF chỉ an toàn nếu không còn request/resources non-PDF đi vào nó. SQL downgrade destructive chỉ trên DB test trống, không phải chiến lược production rollback.

## 7. Giao việc và tiêu chí hoàn thành

| Task | Phụ thuộc | Đầu ra/gate |
|---|---|---|
| MIG-01 inventory | Không | SQL/code caller inventory + heads + baseline counts |
| MIG-02 schemas | MIG-01 | source-region-v1/source-citation-v1/representation-v1 + examples/validators |
| MIG-03 expand | MIG-02 | Migration, FK/index/CHECK, DB clone test |
| MIG-04 repository bridge | MIG-03 | Postgres/JSON adapter load-save dual-read, owner scoping |
| MIG-05 backfill tooling | MIG-04 | Dry-run/apply/resume/verify commands, idempotency/checkpoints |
| MIG-06 PDF compatibility | MIG-04/05 | Viewer/chat/correction inputs không đổi |
| MIG-07 rollout/tighten | MIG-06 + handling/UI gates | Capability flags, lock report, rollback rehearsal |

Mỗi task sửa contracts/docs/data-model/processing-flows và tests tương ứng khi implementation. Migration 0018/0019 cần được apply theo đúng thứ tự trên từng DB đích; không sửa `initial-schema.sql` để giả lập trạng thái live.

## 8. Kiểm thử và protocol thao tác

- DB test rỗng và clone có PDF, nhiều runs, corrected evidence, answers/scopes; backfill hai lần và dừng/restart giữa batch.
- Cross-owner/version binding reject ở repository và constraint/trigger khi phù hợp. Binding trỏ item không có, selector ngoài bounds, invalid origins không publish.
- Completed immutability vẫn bật; raw values/original hash/answer-input counts giữ nguyên; PDF cũ cần nhiều bbox giữ đủ origins.
- Crash sau artifact write/trước DB commit, active pointer stale, old worker publish sau migrate đều có test.
- Missing artifact có thông báo/repair path, không thay nguồn lịch sử bằng nội dung parse mới.
- Không seed/drop default DATABASE_URL production để test. Runbook nhận DSN qua env, redacted identity/db name, xác nhận schema target; không in credential.
- Evidence report: commit SHA, migration heads, counts before/after, violations, link samples, rollback result. Dữ liệu nhạy cảm chỉ trong artifact riêng có kiểm soát.

**Hoàn tất MIG:** nguồn chung đọc được mọi PDF baseline, dữ liệu lịch sử và owner isolation giữ, migration resume/rollback rehearsal pass, flag non-PDF chỉ mở sau task handling/UI tương ứng. Các gate này chưa chạy.

## 9. Trạng thái triển khai hiện tại

- `0018_multi_format_representations.py` bổ sung `source_format`, `document_representations`, `source_region_bindings`, `document_renditions`, cho phép `page_number` rỗng với nguồn native và thêm scope `on_demand_source` cho vùng bảng tính được đọc theo câu hỏi. Binding có trigger append-only; guest purge là đường xóa được cấp phép.
- Backfill giữ nguyên run và vùng nguồn lịch sử; representation cũ được đánh dấu `retired` khi chưa xác minh được artifact. Generation lấy từ `run_no` để tránh xung đột ở tài liệu từng chạy lại.
- XLSX: các ô được dùng làm căn cứ được ghi thành `source_regions` bất biến trong một run theo yêu cầu; câu trả lời giữ citation ID và locator tương ứng.
- Đây mới là migration trong working tree. Chưa chạy `alembic upgrade`, chưa đo lock trên Supabase, chưa diễn tập rollback và chưa kiểm đếm dữ liệu production.
- Guest cleanup đã được nối với registry đa định dạng: trước khi xóa guest, lưu R2 keys của representation/rendition, xóa binding/rendition, gỡ active pointer rồi xóa representation theo thứ tự FK. Chưa có hard-delete/purge dùng chung cho tài khoản thường hoặc handler cho job `purge_resource`.
- JSON Schema đã được thêm cho `SourceRegion`, citation và representation descriptor; `jsonschema` validator hiện kiểm descriptor khi tạo representation, regions trong context/response có giới hạn và citation trước khi publish. Chưa có validator tương đương áp cho mọi PDF cũ hoặc mọi row đã có trong DB.
