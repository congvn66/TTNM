# Plan 27 — Cutover dữ liệu có kiểm chứng và hoàn thiện sản phẩm

Ngày: 08/12/2026. Branch `feat/saturday_work`, sau merge `f90d361`. Các mục 1–7 giữ snapshot lịch sử. Mục 8 cập nhật cutover Supabase đã commit và các cổng kiểm chứng còn mở.

## 1. Snapshot trước rehearsal (lịch sử)

| Phạm vi | Bằng chứng | Kết luận |
|---|---|---|
| Backend sau schema gate | 809 passed, 6 skipped trong một lượt full suite | Có regression DB QA; số này chưa bao gồm các test mới thêm sau lượt chạy |
| Migration trên DB mẫu có lịch sử | `check_populated_payload_migration.py` | Giữ ID, giá trị đã sửa, exact answer inputs; crash trước commit rollback cả payload và guard |
| Restore backup QA | `restore_public_backup_qa.py`, PostgreSQL 17 mới | Restore và đọc 14 bảng qua; không phải restore backup Supabase |
| Supabase live | Inventory chỉ đọc: schema 0018, PostgreSQL 17.12 | Chưa tương thích release yêu cầu 0023 |
| Preflight trước bỏ payload | 539 tham chiếu xác minh, 12.291 vấn đề | Không được chạy migration bỏ cột trên live |
| Audit artifact legacy | 12.306 nguồn / 97 run, 135 artifact đã đọc | 63 run có candidate khớp 11.803 nguồn; 34 run còn bị chặn |
| UI browser | Cửa sổ kiểm thử trước bị người dùng dừng bằng Esc; browser host không khả dụng | Chưa nghiệm thu desktop/mobile/light/dark qua browser. Component test không thay thế cổng này |

Inventory live tại thời điểm đọc: 115 document/version, 145 extraction run, 12.977 source region, 10.428 extracted evidence, 10.438 evidence revision, 203 answer revision. Những con số này thuộc snapshot lúc kiểm tra; không phải bộ đếm thời gian thực.

Các kết quả API trước nằm ở [Plan 26](26-trash-restore-and-ui-acceptance.md): 423 HTTP request, 103/107 nhóm qua, 4 lỗi Gemini 503. Không sửa báo cáo cũ thành pass sau khi retry thành công.

## 2. Nguyên nhân và cách xử lý nguồn legacy

Migration 0018 tạo representation cho lịch sử trước đó với `manifest.legacy_backfill=true`, status `retired`, chưa có artifact key/hash. Nó cũng tạo binding bất biến dạng `#/legacy_regions/{source_region_id}`. Vì vậy không thể chỉ lấy một tên JSON tương tự rồi đánh dấu `ready`.

Audit mới kiểm tra đúng đoạn chữ bằng SHA-256, trang/bbox, giá trị số thập phân, trạng thái và semantic (đơn vị/kỳ/chỉ tiêu). Candidate chỉ được ghi nhận khớp khi toàn bộ nguồn đang lưu của run khớp. Hai artifact có cùng filename prefix không đủ chứng minh cùng lần trích xuất.

| Nhóm còn thiếu | Số run | Việc phải làm |
|---|---:|---|
| Base document không có artifact phù hợp | 4 | Một run không có candidate; ba run có JSON nhưng thiếu các source key đang dùng. Chụp nguồn từ DB backup thành artifact di trú bất biến hoặc tìm mapping có chứng cứ; không xóa nguồn để vượt gate |
| On-demand chart thiếu representation/binding | 30 | 346 vùng chart cần bảo toàn nguồn/giá trị/locator; tạo representation sidecar và binding lần đầu, không sửa số liệu hay chạy lại chart reader để thay lịch sử |
| Base document có candidate khớp | 63 | Re-download và kiểm hash trước publish; bổ sung projection `source_regions` giữ nguyên UUID/item_ref lịch sử nếu artifact cũ chưa có. Không overwrite artifact cũ |
| Nguồn đã có representation ready | Đối chiếu toàn bộ ở preflight | Không suy từ audit legacy rằng mọi nguồn ready đã qua. Phải chạy lại preflight tất cả nguồn trước bỏ payload |

Bốn base run không khớp tổng cộng 157 nguồn. Audit chỉ đọc chưa thay đổi metadata/artifact trên cloud. Các run không có source row vẫn phải kiểm tra trải nghiệm mở tài liệu riêng; không có nguồn để xóa không đồng nghĩa tài liệu dùng được.

### Hợp đồng backfill cần triển khai

1. Đọc nguồn từ một snapshot nhất quán trên clone đã restore; giữ nguyên UUID, giá trị thập phân, raw text, trang/bbox và semantic. Nguồn gốc phải ghi rõ là dữ liệu đã lưu trước migration, không giả là Docling mới chạy.
2. Artifact tương thích giữ nội dung parse cũ đã xác minh khi có, cộng `source_regions` theo định danh DB. Với run không có artifact, snapshot chỉ khẳng định dữ liệu cũ được bảo toàn; không giả full-page OCR hay đầy đủ chart chưa từng đọc.
3. Key mới `extractions/legacy-{run_id}-{sha256}.json`. Không overwrite original/parse cũ, không chọn artifact bằng thời gian mới nhất. Lưu hash/key nguồn và phiên bản script trong manifest, không lưu key bí mật/prompt.
4. Upload object mới ngoài transaction DB; tải lại và kiểm hash/size. DB chỉ ghi key/hash sau xác minh. Mất mạng trước commit không làm mất nguồn SQL; object chưa được tham chiếu được ghi vào manifest để dọn sau, không purge tự động.
5. Transaction ngắn kiểm schema 0018, run/version/owner, trạng thái và fingerprint nguồn còn đúng. Chỉ hoàn thiện placeholder legacy được nhận diện rõ, thêm binding còn thiếu; không UPDATE binding/revision/completed extraction.
6. Không tự đổi `active_representation_id` của tài liệu đã có representation khác. Với base legacy chưa có active, chỉ chọn run completed mới nhất sau xác minh; chart representation không trở thành active base reader.
7. Rerun có tính idempotent: cùng content hash/key không tạo bản mới; metadata khác, hash khác hoặc binding mâu thuẫn thì dừng. Chạy trên clone trước live.
8. Preflight toàn bộ phải bằng 0 vấn đề. So sánh số row, IDs lịch sử, value/semantic đã sửa và answer inputs trước/sau. Thử đọc citation qua API khi xóa cache QA để chứng minh không dựa vào bản cache trên máy.

Đây là phần chưa triển khai apply live. Không dùng SQL `UPDATE status='ready'` hàng loạt hoặc tắt trigger để thay cho quy trình này.

## 3. Chuỗi backup → rehearsal → cutover

```mermaid
flowchart TD
    A[Inventory chỉ đọc] --> B[Backup hoàn tất có manifest và SHA-256]
    B --> C[Restore vào PostgreSQL 17 tách biệt]
    C --> D[Đối chiếu counts và lịch sử]
    D --> E[Backfill artifact và binding trên clone]
    E --> F{Preflight toàn bộ bằng 0?}
    F -- Chưa --> E
    F -- Có --> G[Upgrade clone 0018 → 0023]
    G --> H[API / worker / nguồn / correction / restart trên clone]
    H --> I[Chặn ghi và dừng worker của live]
    I --> J[Backup mới và đối chiếu fingerprint live]
    J --> K[Backfill live rồi preflight lại]
    K --> L[Apply forward migrations trong transaction]
    L --> M[Readiness / CRUD / nguồn / job smoke]
    M --> N[Mở ghi và theo dõi]
```

### Backup và restore

```powershell
# Chỉ đọc DATABASE_URL từ .env; output riêng trong runtime/cutover, không lên Git.
.\.venv\Scripts\python.exe scripts/backup_public_database.py
# Chỉ dùng khi COPY qua pooler bị ngắt; giữ lại log của lượt lỗi đầu.
.\.venv\Scripts\python.exe scripts/backup_public_database.py --insert-statements
# Thay bằng tên .dump thật đã hoàn tất, không dùng .partial.
.\.venv\Scripts\python.exe scripts/restore_public_backup_qa.py --backup runtime/cutover/public-<tag>.dump --keep-container
```

- Backup đầu qua COPY đã thất bại do SSL đóng giữa chừng. File `.partial` không dùng được để khôi phục.
- Backup batch đang chạy phải được xác minh terminal exit 0; kích thước tăng chỉ chứng minh còn tiến triển, không chứng minh backup hoàn chỉnh.
- Restore chỉ nhận tên/kích thước/SHA trùng manifest, chỉ ghi vào container mới có label `sourcelens.scope=backup-restore-qa`, cổng bind 127.0.0.1. Không đọc `.env`, không chọn server từ DSN live, không DROP schema của database hiện có.
- Mặc định xóa đúng container do invocation tạo sau kiểm thử. `--keep-container` giữ clone và ghi credential cục bộ vào ignored `runtime/cutover/restore-db.env`. Không commit/chia sẻ file này.
- Phạm vi backup là `public` schema/data của ứng dụng; không phải snapshot toàn bộ Supabase, role hệ thống hoặc schema nhà cung cấp. R2 giữ object riêng; cần manifest key/hash cho nguồn đã tham chiếu.
- Sau drop payload, `alembic downgrade` chỉ tạo lại cột, không khôi phục giá trị bị bỏ. Rollback cần backup trước cutover và bản application phù hợp. Không xóa artifact cũ trong đợt cutover.

### Rehearsal migration có dữ liệu

```powershell
# Đọc SOURCELENS_TEST_DATABASE_URL từ runtime/test-db.env vào process test.
.\.venv\Scripts\python.exe scripts/check_populated_payload_migration.py
.\.venv\Scripts\python.exe scripts/audit_legacy_source_backfill.py
# Preflight cần process được nạp env phù hợp và chạy trước 0019/0020.
.\.venv\Scripts\python.exe scripts/preflight_evidence_text_migration.py --progress
```

`check_populated_payload_migration.py` chỉ tạo/xóa database tên riêng trên server test localhost đã xác minh. Nó kiểm cả crash rollback. Audit legacy chỉ đọc Supabase/R2, cache/báo cáo private nằm dưới runtime.

## 4. Migration 0020 và tương thích release

Lỗi đã tái hiện trên schema 0018 có dữ liệu: UPDATE compact payload bị immutable trigger chặn; constraint text revision cũ cũng chưa cho bỏ text initialize. Empty migration test không phát hiện lỗi này.

Bản sửa 0020 dùng DDL trong cùng transaction: giữ chính xác định nghĩa guard đang có, thêm điều kiện rất hẹp cho phép bỏ đúng payload nguồn, đổi constraint trước khi compact, rồi phục hồi nguyên guard trước commit. Không có cờ bypass runtime, không tắt trigger và không dùng guest-purge để sửa lịch sử. Crash thử sau compact answer đã rollback cả dữ liệu và định nghĩa guard.

Release yêu cầu schema `0023_archive_operations`. Health trả `schema_revision`, `schema_revisions`, `required_revision`, status `schema_mismatch` và code `DATABASE_SCHEMA_MISMATCH` khi lệch. Không báo ready chỉ vì TCP kết nối thành công. Worker CLI từ chối warm-up/consume job khi schema sai.

Owner write fence và create upload kiểm schema ngay trong câu SELECT hiện có; không thêm lượt network cho mỗi thao tác này. Mismatch trả HTTP 503 với lời nhắn bảo trì; không hiện số migration/SQL cho người dùng cuối. Đây không thay thế chế độ chặn ghi toàn hệ thống trong cutover: login/profile hoặc đường adapter độc lập chưa chắc đi qua cùng fence. Vận hành vẫn phải dừng worker và chặn mutation ở ingress.

## 5. Correction được siết lại

Repository sửa evidence tự khóa owner → chat rồi working copy, kiểm parent/document còn hoạt động. Không tin việc API đã kiểm quyền là đủ. Revision mới giữ semantic của revision cha; lịch sử cũ từng thiếu semantic dùng semantic gốc làm fallback. Sửa số không tự làm mất đơn vị/kỳ.

- Hai edit có cùng expected revision: một commit, một `EVIDENCE_REVISION_CONFLICT`; không có lost update.
- Archive và correction dùng cùng owner fence; sửa resource đã archive bị từ chối trước INSERT.
- Original extracted evidence và revision cũ giữ nguyên; `data_revision` tăng và answer phụ thuộc được đánh dấu cần cập nhật.
- Test DB mới bao phủ cross-owner, archive, concurrency, semantic và history. Cần thêm cùng trường hợp qua UI native formats khi hoàn thiện native correction.

## 6. Cổng sản phẩm còn mở

| Ưu tiên | Việc còn lại | Bằng chứng cần có |
|---|---|---|
| P0 | Legacy backfill, live restore rehearsal và Supabase cutover | Không còn tham chiếu lỗi; head 0023; lịch sử/nguồn/hash qua API sau restart |
| P0 | Browser acceptance trên bề mặt có thể điều khiển | CRUD/folder/trash/conflict/chat/stop/retry/edit/citation bốn format; keyboard và light/dark ở desktop/mobile, không clip menu |
| P0 | Native calculation/correction | Giá trị được gắn revision/locator trước khi tính; phép tính bằng code; exact inputs và invalidation đầy đủ, không regex từ chối mọi câu tính rồi coi là xong |
| P1 | OCR scan và chart reader thật | Fixture scan/merged/rotated/axis; timeout và method label được kiểm thực; không lấy module installed làm bằng chứng inference |
| P1 | Provider resilience | Lưu lỗi 503 đúng card, retry có giới hạn/cancel, không publish quá hạn; live call thành công cho DOCX/XLSX với báo cáo riêng |
| P1 | Pagination chat và tải nhiều người | Cursor/delta contract, account-scoped cache; đo click→paint, queue wait, provider và storage tách biệt |
| P1 | Purge và cache budget | Policy rõ, manifest object, quyền thu hồi, cleanup có budget/TTL; chỉ archive không được mô tả là xóa bytes R2 |

Giữ các quyết định đã chấp nhận: không payment/test lab, không đọc toàn bộ chart sau upload, không áp lại các patch Windows/DePlot đã được yêu cầu revert, không tự chuyển sang model khác khi Gemini lỗi.

## 7. Bằng chứng sau rehearsal và kiểm thử lại

### Backup và clone thật

- Backup Supabase batch đã hoàn tất, file 4.406.091 byte, SHA-256/manifest được lưu riêng dưới ignored runtime. Không dùng bản COPY `.partial` bị SSL đóng trước đó.
- Đã restore backup vào container PostgreSQL 17 mới chỉ bind localhost, đối chiếu 14 bảng. Clone có đúng 24 user, 115 document/version, 145 run, 12.977 source region, 10.438 evidence revision, 203 answer revision và 192 answer input như snapshot backup.
- `rehearse_legacy_source_backfill.py --migrate` đã chạy trên clone: tạo projection cho 97 run, thêm 30 representation sidecar và 346 binding còn thiếu. Preflight **12.977/12.977 nguồn qua**, sau đó upgrade 0018 → 0023 qua. Counts/IDs lịch sử, fingerprint evidence history và exact answer inputs trước/sau khớp.
- 97 artifact mới vẫn nằm local trong `runtime/cutover/staged`; preflight rehearsal dùng chúng cùng các artifact R2 cũ chỉ đọc. Đây chưa phải bằng chứng đã publish chúng lên R2 hay apply Supabase. Không chạy app với clone bằng R2 thật cho tới khi các artifact mới được publish/verify.
- Bốn base run không tìm được parse đầy đủ chỉ có snapshot bảo toàn nguồn đã lưu, không được chọn thành active full-document reading. Nguồn lịch sử được giữ; trải nghiệm đọc lại toàn bộ bốn tài liệu này vẫn là việc riêng cần hoàn thiện.

### Ba lỗi hash và lỗi đường dẫn đã xác định

Không có biến thể serialize JSON/LF/CRLF nào tạo được hash đang lưu từ alias theo version. Audit tiếp các object cùng document/version tìm được đúng một artifact gốc khớp SHA-256 lịch sử cho mỗi representation. Trên clone chỉ sửa pointer về object gốc đó; không sửa expected hash, source text hoặc revision/binding cũ.

Test HTTP mới phát hiện hai lớp cùng gây lỗi:

1. Worker ép tên `<version_id>.json` cho mọi attempt, có thể ghi đè alias khi retry.
2. `_sync_document` lại đổi tên artifact/cache về alias này, kể cả khi worker đã dùng tên theo run. Tầng read session cũng còn di chuyển cache legacy khi đọc.

Đã sửa: worker dùng tên theo document + run; repository giữ nguyên key đã publish và không di chuyển file khi đọc/sync. Replay sau commit nhưng trước queue ACK dùng lại representation ready; mất quyền/session khi hydrate thì dừng, không dùng snapshot RAM cũ. Các sửa này không thay giao thức download cache Windows đã được yêu cầu revert.

Lượt HTTP đầu có 51/51 nhóm chức năng qua nhưng **4/4 kiểm tra key/hash cuối lượt thất bại**; log/báo cáo vẫn được giữ trong `runtime/product-qa/immutable-reading-204e04648a`. Sau sửa adapter, lượt mới trong `immutable-reading-7a0368ef8d` có:

- **135 request HTTP, 51/51 nhóm chức năng qua, 4/4 kiểm tra artifact theo run và hash R2 ↔ PostgreSQL qua**.
- Hai tài khoản mock; đăng nhập/đăng xuất/revoke thiết bị, quyền chéo owner, project/folder CRUD, stale update, lưu theme qua login mới.
- Presigned PUT, download nguyên bản và byte range, worker chuẩn bị, nguồn của PDF/MD/DOCX/XLSX và XLSX sparse/merged đều qua.
- AI thật Gemini trả lời có citation cho cả bốn định dạng trong lượt này. Các lỗi 503 lịch sử ở Plan 26 vẫn là lỗi đã xảy ra, không bị đổi thành pass.

Lệnh lặp, mỗi lượt tạo namespace/report/account mock riêng và giữ account/report QA cũ:

```powershell
.\.venv\Scripts\python.exe scripts/check_immutable_readings_api.py
```

| Định dạng | Intent → upload/validate/publish | Chờ worker sẵn sàng sau upload | Hỏi → AI có citation |
|---|---:|---:|---:|
| PDF | 11,28 s | 4,65 s | 9,15 s |
| Markdown | 6,39 s | 1,58 s | 14,17 s |
| DOCX | 18,89 s | 2,35 s | 2,57 s |
| XLSX | 11,33 s | 2,34 s | 5,88 s |

Mẫu nhỏ, một lượt trên máy này với R2/Gemini thật, PostgreSQL QA local. Không phải p95, click→paint browser, Supabase latency hay bằng chứng đạt mục tiêu upload nhanh. Upload nhỏ DOCX gần 19 s vẫn cần phân rã network/validation/queue và tối ưu tiếp.

### Regression chốt lượt này

- Backend: **829 passed, 6 skipped** sau sửa adapter cuối. Hai generic live-adapter test opt-in vẫn skip; HTTP riêng ở trên đã gọi R2/Gemini thật. Các skip khác: thiếu fixture S2, binary Tesseract, pdfplumber legacy và Windows process memory isolation chủ ý hoãn.
- Frontend: **256 test / 35 file qua**, production build qua; main JS 516,87 KB vẫn có cảnh báo bundle. Chưa có browser acceptance; không gọi component/build là đã kiểm layout/render thực tế.
- Executable baseline: **13 qua**; skeleton **712 qua, 4 skip**. Hai bộ có phần chồng nhau, không cộng số đếm. PDF fixture được trả lại đúng bytes trước generator; không có diff fixture hoặc `.env`.
- Formatter check cho 17 file công cụ/guard/regression mới và format vùng sửa ở runtime; `git diff --check` qua. Backup, credential test, staged artifact, cache và báo cáo raw đều được `.gitignore` bảo vệ.

### Việc tiếp theo vẫn bắt buộc

1. Xây publication artifact vào R2 có verify/retry/idempotency; metadata live chỉ nhận pointer sau khi object mới đã kiểm hash. Chưa ghi backfill/migration lên Supabase.
2. Bổ sung transaction fence cho extraction publish + queue ACK: replay idempotent đã có, nhưng check lease ở callback trước save chưa tự chứng minh atomicity của mọi loại job như answer publication. Cần test cancel/lease loss giữa guard và commit.
3. Sau đó cutover theo mục 3 với nguồn/fingerprint live được đối chiếu lại; không áp bản clone một cách mù quáng nếu live đã thay đổi.
4. Tiếp tục các cổng UI browser, native calculation/correction, OCR/chart thật, pagination và cache/purge trong mục 6. Giữ nguyên phạm vi sản phẩm của Plan 24.

## 8. Cutover Supabase thật — bằng chứng tiếp theo 08/12/2026

Mục này thay trạng thái chưa publish/chưa migrate ở snapshot mục 7. Không sửa các báo cáo thất bại trước đó thành pass.

### R2 đã publish đủ và không overwrite

Sau xác nhận cụ thể của người dùng cho bucket `ttnm`, `publish_backfill_artifacts.py` đã publish **97/97 artifact** bằng conditional PUT, tải lại và kiểm size/SHA-256. Receipt có `status=verified`, failures 0, không ghi database. Cả original lẫn artifact cũ được giữ. Key mới có content hash và run ID; không dùng alias theo version.

Conditional PUT và kiểm object hiện có theo [Cloudflare R2 conditional operations](https://developers.cloudflare.com/r2/api/s3/conditional-operations/). Nếu object đã tồn tại, runtime chỉ dùng khi bytes/hash đúng; không ghi đè để chữa hash lệch.

### Rehearsal nguyên tử có rollback

`atomic_data_cutover.py --rehearse` đã:

1. Xác minh clone gốc còn đúng fingerprint 34 bảng và schema 0018 của backup.
2. Trong một transaction trên clone, hoàn thiện 67 placeholder representation, thêm 30 chart representation, 346 binding và khôi phục ba pointer tới artifact gốc đúng hash.
3. Stream/verify **107 artifact R2**, đối chiếu **12.977/12.977 nguồn**, không có issue. Đây là object R2 thật, không thay bằng staged file local.
4. Upgrade 0018 → 0023 trên cùng connection; so sánh đầy đủ lịch sử evidence, exact answer inputs, nội dung answer/claim, kết quả/công thức và locator. Phần source payload được loại khỏi fingerprint chỉ đúng các trường duplicate được migration thiết kế bỏ.
5. Cố ý rollback rồi so sánh lại fingerprint cả 34 bảng và định nghĩa constraint/trigger/function với clone ban đầu. Proof có `status=rollback_verified`.

Có lượt preflight gặp `ConnectionResetError 10054` khi đọc response body R2; lượt đó rollback, không chạy DDL live. Đã thêm retry toàn bộ GET tối đa ba lần cho lỗi mạng tạm thời, reset hash và đóng body giữa attempts; lỗi JSON/hash/budget vẫn chặn. Đồng thời sửa chẩn đoán khi SDK exception có `response=None`. Test regression qua; không thay downloader/cache Windows đã được yêu cầu revert.

### Live đã commit

`atomic_data_cutover.py --apply-live` hoàn tất lúc **16:43:53 UTC ngày 08/12/2026**. Receipt private: `runtime/cutover/atomic-cutover-live.json`, `status=committed`, schema `0023_archive_operations`.

Operator kiểm đúng hash code/migration/receipt/manifest và định danh Supabase đã rehearsal; lấy advisory lock, khóa 34 bảng, so lại dữ liệu live với backup rồi mới backfill/DDL. Không có storage/provider I/O trong transaction live. Nếu fingerprint lệch hoặc lock quá 15 giây thì rollback/dừng, không ghi đè dữ liệu live mới hơn.

| Dữ liệu | Trước → sau tại commit |
|---|---:|
| Source regions | 12.977 → 12.977 |
| Extracted evidences | 10.428 → 10.428 |
| Evidence revisions | 10.438 → 10.438 |
| Answer revisions | 203 → 203 |
| Exact answer inputs | 192 → 192 |
| Source region bindings | 12.631 → 12.977 |
| Representations | 114 → 144 |

UUID, số liệu gốc/sửa, semantic, nội dung câu trả lời/công thức và liên kết lịch sử khớp fingerprint trước/sau theo hợp đồng compact. Các bảng ngoài phạm vi migration giữ fingerprint đầy đủ. Counts này thuộc **thời điểm commit**; sau khi bật worker, cleanup guest hết hạn và test tạo tài khoản mới có thể làm counts vận hành thay đổi hợp lệ.

Không phải mọi dữ liệu văn bản đều bị xóa: chỉ các bản sao nguồn full text/cell payload/quote bị compact khỏi SQL theo migrations 0019–0021. Câu hỏi, câu trả lời, override người dùng, numeric facts và revision graph còn lưu PostgreSQL; bản nguồn có hash/locator nằm R2. Backup/PITR không bị purge trong cutover.

### Publication/ACK và chi phí SQL

Đã hoàn thành mục 7.2 còn thiếu: extraction ready/failure và ACK/fail-retry queue cùng một transaction owner/chat/job/version fence; expired heartbeat/succeed/fail/supersede bị từ chối theo `clock_timestamp`. Crash/hủy/expiry/input revision đổi không được publish SQL. Replay ready không parse lại hay overwrite artifact. Test thực gồm lô 100 và 1.001 fact, decimal dài, 0/missing, cross-owner và SQL NULL cho native text.

Đo 100 fact local: **925 → 33** lần gọi SQL của store, **1.161,26 → 176,05 ms**. Không suy thành thời gian Supabase hoặc SLA toàn bộ tác vụ. Heartbeat có regression riêng để không báo mất lease giả khi phản hồi network về sau lúc chính worker đã ACK và đặt stop; mất lease/cancel thật vẫn giữ fence.

### Smoke và cổng còn mở

- API/worker live riêng tại cổng 8001 đã dùng Supabase/R2 thực; QA tại 8000/4173 vẫn tách biệt trong lúc kiểm chứng.
- `check_live_cutover_api.py --phase create --allow-live-synthetic-writes --port 8001` chỉ gửi các thao tác sản phẩm vào tài khoản `example.invalid` mới và bốn file mock tự sinh; sau restart dùng `--phase verify` so profile/config/chat/revision graph và hash originals/artifacts.
- Worker vận hành vẫn có policy cleanup guest hết hạn; log khởi động ghi nhận đã dọn một guest hết hạn. Đây là tác vụ vận hành riêng, không phải mất row trong migration. Không dùng số đếm tổng sau smoke để so mù với snapshot commit.
- Smoke này đang chạy tại thời điểm viết mục 8; chưa ghi pass cho các bước chưa terminal. Kết quả và độ trễ hoàn tất sẽ được bổ sung ngay dưới đây.
- Native calculation/correction đủ bốn format, browser HCI, OCR/chart inference thật và purge/cache budget của mục 6 vẫn chưa được coi hoàn tất. Cutover thành công không đóng các cổng này.

## 9. Smoke live và đọc nguồn sau restart — hoàn tất lượt 08–09/12/2026

### Kết quả chức năng/persistence

- **135 HTTP request, 51/51 nhóm qua** trên Supabase + R2 + Gemini thật với hai tài khoản mới và bốn file mock. PDF/Markdown/DOCX/XLSX đều có câu trả lời dùng giá trị mong đợi và citation.
- Kiểm trực tiếp PostgreSQL metadata/owner/folder/hash, download/range/CORS, quyền chéo tài khoản, stale update, theme qua login mới, revoke thiết bị và logout qua.
- Tám object original/artifact của bốn file được kiểm SHA-256 với PostgreSQL; key artifact không phải alias theo version. Rename/archive/restore giữ version và bytes gốc.
- Lượt script bổ sung đầu dừng vì đọc nhầm `operation_id` trong response DELETE. Hợp đồng đúng trả `storage=soft_deleted`; operation phải lấy từ danh sách trash. Đã sửa script và resume cùng namespace mock, không tạo lại tài khoản/file để che lỗi.
- Restart đúng API/worker của đợt kiểm tra, dùng **thư mục processing-cache mới rỗng**, rồi login lại cùng account: profile/password fingerprint, preferences, projects, file metadata, chat/messages, answer graph và hash bốn originals đều khớp checkpoint (`changed_fields=[]`). R2 artifact hashes cũng qua sau restart.
- Cấu hình `.env` không bị sửa. API hiện phục vụ **8000**, web **4173**, worker tách answer/background lane dùng Supabase/R2 thật. Cổng 8001 và API/worker QA của đợt kiểm tra đã dừng sau khi xác nhận không có job live đang chạy. Container DB QA/clone và backup được giữ để điều tra/rollback.

Snapshot chỉ đọc sau smoke xác nhận schema 0023; **0** cột `source_regions.extracted_text` / `extracted_evidences.raw_text` còn tồn tại; **0** initialize revision còn chép text nguồn; **0** XLSX source meta còn `value/display_value/raw_value/formula/cached_value`; không có job queued/running tại lần đọc này. Tài khoản mới và policy cleanup guest làm tổng row khác snapshot commit; không dùng counts hậu smoke để kết luận mất lịch sử do migration.

### Citation chart/legacy: bug thật được tìm và sửa

Endpoint trước chỉ tìm nguồn trong artifact active, sau đó chỉ có fallback riêng cho XLSX. Vì vậy chart sidecar hoặc snapshot bảo toàn nguồn legacy có thể tồn tại đúng trong R2/SQL nhưng HTTP không đọc được. Nay nguồn được resolve trước theo binding của **owner + chat còn hoạt động + version được liên kết + run completed**, rồi dùng đúng representation/key/hash đó. Không bắt phải có active base reading đầy đủ để mở một citation lịch sử đã có.

`source_reference.py` stream và kiểm hash/size trước khi parse, kiểm source ID/version/representation/item_ref/selector/origins và JSON Schema; không trả storage key ra HTTP. Nguồn chưa tải/không xác minh được trả `SOURCE_CONTENT_UNAVAILABLE` HTTP 503 với thông báo có thể thử lại. Selector legacy dạng origin được chuyển DTO sang `whole_item` cùng origins gốc; binding bất biến không bị UPDATE.

PDF legacy có thể có UUID run do parser tự tạo khác canonical run trong PostgreSQL. Khi artifact giữ nguồn ở `paragraphs`/`evidence_batch`, resolver dùng **run DB được kiểm quyền** và key để đối chiếu UUID nguồn, cùng page/bbox/type và hash representation; không đoán bằng chuỗi text hay sửa artifact để ép run ID trùng. Đây là tương thích lịch sử có mapping tường minh, không phải xác nhận đã thống nhất hoàn toàn danh tính parser/run cho mọi adapter.

Kiểm thử sau sửa:

- Endpoint source thật **4/4 format qua** sau restart, ID/locator/text và private/no-store header đúng, không lộ storage key. PDF numeric legacy từng trả 503 trong lượt phát hiện đầu; kết quả lỗi được giữ, lượt sau sửa trả 200.
- Ba mẫu dữ liệu cũ đọc lại từ R2 qua đúng binding: **base legacy, on-demand chart và preservation-only** đều qua. Đây là ba mẫu runtime riêng, không thay thế proof preflight đầy đủ 12.977 nguồn trước compact.
- Unit/HTTP regression chặn hash lệch, locator/UUID/version sai, duplicate ID, quá budget; xác minh body đóng sau lỗi. DB integration chặn owner khác, chat không liên kết và chat archive.

Lệnh lặp chỉ đọc nguồn, login duy nhất account mock đã tạo:

```powershell
.\.venv\Scripts\python.exe scripts/check_live_source_readback.py --allow-live-readback --port 8000
.\.venv\Scripts\python.exe scripts/check_live_cutover_api.py --phase verify --allow-live-synthetic-writes --port 8000
```

Báo cáo/credential raw nằm trong ignored `runtime/cutover/live-smoke-...`; không đưa lên Git. `--phase create` tạo tài khoản/file mới; không chạy lại chỉ để xem kết quả cũ. `--resume-flow` chỉ dùng namespace mock đã có đủ 51 nhóm qua khi phần kiểm chứng bổ sung bị ngắt.

### Latency live: chưa đạt mục tiêu tương tác

Một mẫu mỗi định dạng trên máy này, Supabase + R2 + Gemini thật. Upload bao gồm intent/PUT/validation/publish; AI bao gồm enqueue/chờ worker/xử lý/công bố và polling. Không phải p95, tốc độ click→paint hoặc kết quả chỉ đo provider.

| Định dạng | Upload/validation | Mở original | Chờ ready sau upload | Gửi câu hỏi → nhận câu trả lời |
|---|---:|---:|---:|---:|
| PDF | 27,19 s | 3,33 s | 15,16 s | 35,36 s |
| Markdown | 32,92 s | 1,12 s | 9,02 s | 31,84 s |
| DOCX | 35,25 s | 1,18 s | 12,34 s | 56,59 s |
| XLSX | 34,59 s | 1,97 s | 12,50 s | 81,16 s |

Tạo project/folder lần lượt khoảng 1,88/1,80 s. Nguồn citation HTTP khoảng 2,02–3,81 s ở lượt kiểm cuối. Các con số này **chưa đủ nhanh cho UX mong muốn**; migration/batch SQL đúng không giải quyết hết latency qua mạng. Không dùng kết quả 176 ms local để che thời gian live.

Ưu tiên tiếp theo: trace tách connection/pool, số round trip SQL, queue wait, validation/storage, provider và publication; giảm hydrate toàn bộ session/history khi polling và lặp auth/metadata; đo cold/warm và ít nhất nhiều mẫu để có p50/p95. Chỉ cache nội dung bất biến theo version/hash, kiểm quyền lại trước phục vụ; không cache auth dài để né DB hoặc giả trả lời khi chưa có nguồn.

### Regression cuối và UI

- Full backend sau source resolver và bọc lỗi transport cuối: **881 passed, 6 skipped**. Hai generic live-adapter test opt-in vẫn skip; các script HTTP riêng ở trên đã gọi R2/Gemini thật. Các skip còn lại: fixture S2, binary Tesseract, pdfplumber legacy, Windows memory isolation đã chủ ý hoãn.
- Frontend baseline gần nhất của worktree: **256 test/35 file và build qua**; lượt này không sửa UI code nên không tự ghi một kết quả browser mới.
- Browser inventory ngày 09/12 báo `The browser access host is unavailable`. Không có browser acceptance mới về layout/responsive/keyboard; API pass không đóng cổng HCI.
- Vẫn còn các cổng native calculation/correction đủ định dạng, OCR/chart inference đầy đủ, pagination/load nhiều user và purge/cache budget. Không đánh dấu toàn bộ sản phẩm production hoàn tất từ kết quả cutover này.

Chốt kiểm tra cuối: executable reference/design **13 qua**, unit/contract skeleton **743 qua, 4 skip**, design consistency **139 link**, formatter check cho 10 file operator/source/regression mới qua và `git diff --check` qua. Các suite có phần chồng nhau, không cộng thành tổng test. Bytes của 20 PDF fixture và `.env` không có diff; backup, receipt và credential mock được ignore.

Probe cuối sau khi nạp bản API cuối: web 4173 HTTP 200; API 8000 HTTP 200, database `postgres` schema 0023/status ok, R2 status ok, readiness ready. Đây là probe adapter, không tự kiểm latency hoặc suy ra browser layout đúng.

Theo dõi log trong terminal tại workspace:

```powershell
Get-Content .\runtime\logs\live-product\api-final.err.log -Tail 80 -Wait
# Terminal khác:
Get-Content .\runtime\logs\live-product\worker.err.log -Tail 80 -Wait
```

Không chạy lại publisher/backfill để chỉ xem kết quả sau cutover: worker có thể đã purge nguồn của guest hết hạn theo policy; re-upload snapshot cũ có thể tạo orphan và làm sai retention. Dùng các lệnh readback/verify ở trên, receipt đã lưu và probe chỉ đọc. Repair nguồn riêng cần kiểm owner/retention và tham chiếu hiện tại trước thao tác ghi.
