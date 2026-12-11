> Cập nhật đóng gói 11/12: [báo cáo 31](PLAN/31-reader-and-prompt-regression-review.md) ghi rollout stable, lỗi citation/format và giới hạn chất lượng/latency còn mở. Plan 30 chưa hoàn tất executor/visual; context PDFium chỉ opt-in.

# Bo tai lieu thiet ke - Report QA co provenance va correction

> Mở rộng mục tiêu 11/12/2026: [Plan 30 — Hỏi đáp nhiều bước và answer artifacts](PLAN/30-multistage-reasoning-and-answer-artifacts.md). Nền prompt/context đã có code và 866 test backend qua/4 skip; executor/native calculator/renderer AI mới chưa hoàn tất. Mục 12 ghi bằng chứng và các gate còn mở.

> UI 11/12/2026: dự án phẳng, sắp xếp file trong cùng dự án và trình đọc Word/Markdown/Excel theo [Plan 29](PLAN/29-flat-projects-and-native-readers.md). Tương tác thư mục con ở các thiết kế trước được thay thế; dữ liệu legacy không bị xóa.

> UI cập nhật 09/12/2026: reader có phân trang hội thoại, phục hồi lỗi, tab Tài liệu/Hỏi đáp trên mobile, dải mốc câu hỏi và giữ ngữ cảnh đọc theo tài liệu. Chrome thật đã hỏi hai câu PDF/citation/rail, có readback Supabase/R2; ma trận browser đa định dạng vẫn còn mở. Cơ sở HCI/acceptance tại [design.md, mục 10](../design.md), triển khai và đo latency tại [Plan 28](PLAN/28-latency-conversation-and-interaction.md). Đã bổ sung progress/retry citation Word/Markdown/Excel và đối chiếu ordinal native qua HTTP Supabase/R2 thật (Plan 28 mục 13); frontend hiện 53 file / 411 test qua; số liệu/tổng quan có cache ngắn theo phiên bản, form sửa có khóa lưu và phục hồi lỗi (mục 14). Test component không thay thế nghiệm thu hình ảnh browser.

> Trạng thái live cập nhật 08/12/2026: Supabase đã commit schema **0023**, 97 artifact backfill đã publish/verify trên R2; 12.977 nguồn và lịch sử được bảo toàn. [Plan 27](PLAN/27-verified-cutover-and-source-backfill.md), mục 8 ghi proof và giới hạn. Smoke Supabase thật 135 request / 51 nhóm và persistence sau restart đã qua, nguồn bốn format và ba mẫu legacy/chart đọc lại được. Latency còn chậm; các snapshot cũ bên dưới không phải trạng thái hiện tại.



> Tiếp tục 08/12/2026: [27 — Cutover có kiểm chứng và nguồn legacy](PLAN/27-verified-cutover-and-source-backfill.md). Đã restore backup Supabase vào clone, backfill/preflight 12.977 nguồn và upgrade clone 0023; 135 HTTP request / 51 nhóm và 4 hash artifact qua. Supabase live vẫn 0018, chưa compact.
> Cập nhật tiếp 08/12/2026: [26 — Trash, API retry và persistence qua restart](PLAN/26-trash-restore-and-ui-acceptance.md). QA schema 0023; Supabase chưa đổi; có lỗi Gemini 503 được ghi rõ.
> Snapshot lượt đầu 08/12/2026: [25 — API acceptance](PLAN/25-direct-api-acceptance.md), kèm [24 — Hợp nhất và hoàn thiện](PLAN/24-merge-and-product-completion.md). 239 request / 74 bước kiểm tra qua trên PostgreSQL QA + R2/Gemini thật; Supabase live vẫn ở 0018 và chưa migrate.

> Bộ plan chi tiết: [19 — Migration](PLAN/19-multi-format-migration-plan.md), [20 — Multi-type handling](PLAN/20-multi-type-file-handling-plan.md), [21 — UI refining](PLAN/21-multi-format-ui-refining-plan.md). Branch có migrations 0017–0023; phải xác minh/apply các revision còn thiếu trên từng PostgreSQL mục tiêu. Báo cáo trước và giới hạn còn lại tại [báo cáo 23](PLAN/23-reader-latency-and-multi-format-fixes.md).

> Mở rộng ngày 04/12/2026: PDF, Markdown, DOCX, XLSX. Xem [thiết kế đa định dạng](multi-format-design.md) và [Plan 18](PLAN/18-multi-format-implementation-plan.md). Các thống kê test bên dưới là baseline lịch sử; báo cáo 23 ghi lượt kiểm tra mới.

## 1. Trang thai va muc dich

Bo tai lieu nay la source of truth cho MVP hoi dap tren PDF co can cu, phep tinh deterministic, correction theo chat va recalculation co version fence.

- Trạng thái tài liệu: code có vertical slice PDF/Markdown/DOCX/XLSX; không xác nhận trạng thái schema trên Supabase trong thay đổi này. Chưa hoàn tất toàn bộ acceptance production của Plan 22.
- Data design: PostgreSQL là source of truth cho metadata và trạng thái khi `PERSISTENCE_BACKEND=postgres`; PDF gốc dùng R2 khi `STORAGE_BACKEND=r2`, thư mục runtime local chỉ là cache xử lý.
- Week 1 evidence-revision slice: giá trị gốc, giá trị sửa, lịch sử append-only và answer-input snapshot đã được ghi vào revision graph PostgreSQL; JSON vẫn giữ làm adapter offline cho test.
- Baseline test được ghi ở lượt kiểm tra trước: frontend 209/209 test và production build pass; backend 606 pass, 3 fail, 2 skip. Đây không phải kết quả kiểm tra của lượt triển khai này; chưa chạy live Supabase/R2 hoặc browser E2E presigned upload.
- Khong nam trong pham vi: multi-user collaboration, `.doc`/`.xls` cu, macro, workbook recalculation va document merge. Các khả năng ngoài bốn định dạng đang hỗ trợ cần plan riêng.

## 2. Ban do tai lieu

### San pham va yeu cau

| Tai lieu | Noi dung |
|---|---|
| [product-scope.md](product-scope.md) | Problem, actor, scope, success criteria va non-goals |
| [requirements.md](requirements.md) | FR/DI/NFR co ID va acceptance criteria |
| [domain-rules.md](domain-rules.md) | Tu vung, states, action decision, unit/time, formula va dependency rules |
| [traceability.md](traceability.md) | Mapping requirement -> design -> executable/backend test |

### Kien truc va hop dong

| Tai lieu | Noi dung |
|---|---|
| [workspace-structure.md](workspace-structure.md) | Cay monorepo, ownership, ranh gioi va thu tu scaffold |
| [data-flow-code-skeleton.md](data-flow-code-skeleton.md) | Khung code domain/application/adapter va cac data flow chinh |
| [frontend-demo.md](frontend-demo.md) | Demo web evidence-first, pham vi mock state va ke hoach noi API |
| [architecture.md](architecture.md) | Context, component, trust boundary, module dependency va deployment |
| [processing-flows.md](processing-flows.md) | Upload, question, publish, edit, recalc, version switch va failure compensation |
| [api-contract.md](api-contract.md) | REST conventions, endpoint, payload/error, idempotency/concurrency |
| [security-operations.md](security-operations.md) | Threat model, auth/upload, logging, metrics, backup, purge, incident |
| [data-flow-observability.md](data-flow-observability.md) | Cach audit request that, trace stage, persistence va failure semantics |
| [final-design.md](final-design.md) | Bản tổng hợp chuẩn: data flow, persistence, invariant và trạng thái triển khai |
| [production-saas-audit.md](production-saas-audit.md) | Audit bàn giao SaaS: scene, API mapping, trạng thái UI, lỗ hổng còn lại và checklist nghiệm thu |
| [persistence-security-audit.md](persistence-security-audit.md) | Audit persistence Supabase/R2, protocol archive/purge, auth/access control và cleanup runtime |
| [multi-user-session-token-cache-config.md](multi-user-session-token-cache-config.md) | Handout multi-user: owner isolation, session/token, device revoke, cache, config, worker và transaction publish |
| [HANDOUT/README.md](HANDOUT/README.md) | Luồng triển khai duy nhất, phân công Tiền/Đức Anh, contract tích hợp và handoff 21-11 |

### Data

| Tai lieu | Noi dung |
|---|---|
| [data-model.md](data-model.md) | ERD, baseline qua migration 0015, representation/binding/rendition 0018, loại bỏ payload nguồn trùng và chuẩn hóa chart cache ở 0019–0021 |
| [storage-and-data-runtime.md](storage-and-data-runtime.md) | Ranh giới lưu trữ hiện tại giữa PostgreSQL, R2 và cache runtime; publication, deletion và phần còn thiếu |
| [cloudflare-r2-setup.md](cloudflare-r2-setup.md) | Setup bucket, scoped token, runtime environment va readiness probe R2 |
| [postgres-revision-graph.md](postgres-revision-graph.md) | Transaction graph, cutover contract va capability matrix cho PostgreSQL/OCR/chart |
| [initial-schema.sql](initial-schema.sql) | PostgreSQL 16 baseline voi FK/check/index/trigger |
| [evaluation-dataset.md](evaluation-dataset.md) | Dataset nghien cuu 180 cau, split, annotation va metrics |
| [mock-data-and-executable-spec.md](mock-data-and-executable-spec.md) | Fixture deterministic va reference flow test |

### Delivery va decisions

| Tai lieu | Noi dung |
|---|---|
| [PLAN/README.md](PLAN/README.md) | Code review, implementation/data/test plan va execution backlog |
| [PLAN/15-implementation-status.md](PLAN/15-implementation-status.md) | Trạng thái thực tế và bằng chứng triển khai plan 07–14 |
| [PLAN/prio-improvement.md](PLAN/prio-improvement.md) | Triển khai presigned upload/cache trình duyệt, trạng thái và cổng kiểm chứng còn lại |
| [PLAN/secondary.md](PLAN/secondary.md) | Backlog P0/P1 còn lại và kết quả kiểm thử cập nhật |
| [PLAN/17-persistence-security-and-cleanup-plan.md](PLAN/17-persistence-security-and-cleanup-plan.md) | P0 plan kiểm chứng persistence, hardening bảo mật, purge và cleanup an toàn |
| [test-roadmap.md](test-roadmap.md) | Test layers, flow/race/security cases, gates va CI |
| [delivery-roadmap.md](delivery-roadmap.md) | Milestone va exit gate |
| [open-questions.md](open-questions.md) | P0/P1/P2 decisions can spike/chot |
| [adr/0001-mvp-architecture.md](adr/0001-mvp-architecture.md) | Modular monolith + PostgreSQL queue |
| [adr/0002-immutable-evidence-revisions.md](adr/0002-immutable-evidence-revisions.md) | Append-only evidence/answer revision |

## 3. Thu tu review

1. `product-scope.md` + `requirements.md`.
2. `domain-rules.md` + `traceability.md`.
3. `architecture.md` + ADR.
4. `data-model.md` + `initial-schema.sql`.
5. `HANDOUT/README.md` và ba handout giao việc.
6. `api-contract.md` + `processing-flows.md`.
7. `mock-data-and-executable-spec.md` + chay test.
8. `security-operations.md`, `test-roadmap.md`, `delivery-roadmap.md`.

## 4. Chay executable specification

```powershell
$env:PYTHONIOENCODING='utf-8'
python scripts/run_flow_tests.py
```

Kiểm tra adapter thật (không in secret) dùng:

```powershell
.\.venv\Scripts\python.exe scripts/check_integrations.py
```

Chi tiết và cách bật probe OpenRouter/PDF thật: [HANDOUT/integration-readiness.md](HANDOUT/integration-readiness.md).

Expected baseline:

- 23 domain tables, moi bang co fixture.
- 20 mock PDF.
- 180 evaluation questions (120 dev, 60 final).
- 12 mutation scenarios.
- 13 reference/design tests pass.

## 5. Source of truth va xung dot

Thu tu uu tien:

1. Requirement ID + ADR accepted.
2. Domain/data/API contract.
3. Executable tests/fixtures.
4. Roadmap va prose vi du.

Neu docs va test xung dot, khong sua test de "cho xanh" ma khong xac dinh y dinh. Cap nhat requirement/ADR/traceability, sau do sua docs + generator + test trong cung change.

## 6. Quy tac thay doi

- Schema: migration + data model + mock generator + validator + negative test.
- API/state/error: API contract + domain rules + requirement/traceability + contract test.
- Formula/scope: calculator/domain rule + fixture oracle + regression test.
- Provider: adapter contract + recorded fixture + privacy/cost/latency decision.
- Retention/security: security operations + data lifecycle + runbook/test.
