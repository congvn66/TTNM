# SourceLens (TTNM)

> Trạng thái live cập nhật 08/12/2026: Supabase đã commit schema **0023**, 97 artifact backfill đã có trên R2 và 12.977 tham chiếu nguồn được kiểm chứng. Counts/lịch sử trước–sau migration khớp. Smoke live 135 HTTP request / 51 nhóm và đối chiếu persistence sau restart đã qua; citation bốn format và ba mẫu legacy/chart đọc được. Latency vẫn cần cải thiện; các con số QA ở dưới là snapshot riêng. Chi tiết: [Plan 27](docs/PLAN/27-verified-cutover-and-source-backfill.md).


Đọc báo cáo PDF, DOCX, Markdown và XLSX; hỏi bằng tiếng Việt, mở nguồn dẫn và đối chiếu tài liệu gốc.

Cài và chạy trên máy: [docs/SETUP.md](docs/SETUP.md).

Trạng thái triển khai: [Plan 24](docs/PLAN/24-merge-and-product-completion.md), [API và persistence QA](docs/PLAN/26-trash-restore-and-ui-acceptance.md), [backup/clone migration và kiểm thử artifact](docs/PLAN/27-verified-cutover-and-source-backfill.md). Supabase live chưa được migrate; báo cáo phân biệt rõ clone, QA và cloud.
