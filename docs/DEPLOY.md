# Deploy SourceLens (miễn phí)

Hướng dẫn từng bước cho người vận hành. Lý do của từng lựa chọn nằm trong `docs/HOSTING.md`.

Có hai nơi chạy, dùng cùng một bộ file:

| | Máy ở nhà (đang dùng) | Oracle Cloud (khi có chỗ) |
|---|---|---|
| Máy | Laptop Debian 13 cắm điện, không ngủ | Ampere A1 Always Free, Singapore |
| Địa chỉ | `https://<máy>.<tailnet>.ts.net` qua Tailscale Funnel | Tên DuckDNS, Caddy tự lấy HTTPS |
| Database | Postgres trong container trên máy | Supabase |
| File PDF | Ổ đĩa của máy | Cloudflare R2 |
| `.env` mẫu | `.env.home.example` | `.env.production.example` |
| Chạy khi | Máy bật và có mạng | Luôn luôn |

Cả hai chạy các dịch vụ sau bằng Docker Compose (`infra/compose/prod.yml`, thêm `infra/compose/home.yml` cho máy ở nhà):

| Dịch vụ | Việc |
|---|---|
| `caddy` | Phục vụ web; chuyển `/api` và `/health` sang `api` |
| `api` | Nhận request; mọi lượt đọc PDF được xếp vào hàng đợi |
| `worker-read` | Đọc PDF/Markdown/DOCX/XLSX, kiểm tra file tải lên, dọn dữ liệu khách hết hạn; biểu đồ chỉ đọc khi câu hỏi cần |
| `worker-answer` | Chỉ trả lời câu hỏi, nên câu hỏi không phải chờ một lượt đọc PDF dài |
| `migrate` | Cập nhật bảng trong database rồi dừng |
| `db` | Chỉ ở máy nhà: Postgres |

Key chỉ gõ thẳng vào `.env` trên máy chạy. Không dán vào nhóm chat.

### Tương thích với bản đa định dạng (08/12/2026)

- Nhánh tích hợp giữ migration 0017–0021, không checkout bản PDF-only lên database đã bỏ các cột payload nguồn. Code và schema phải được triển khai cùng phiên bản.
- Dùng `scripts/preflight_evidence_text_migration.py` trước khi bỏ payload nguồn cũ: kiểm tra artifact R2 và SHA-256/locator còn đọc được. Script cần schema cũ có các cột cần kiểm tra; chỉ áp migration sau khi preflight và backup đạt.
- Chart không tự đọc sau upload. Giữ `CHART_PREFETCH_WAIT_SECONDS` để phục hồi marker từ job cũ; các job `prefetch_chart` tồn đọng vẫn được xử lý tương thích.
- Worker chỉ khai báo các kind đã có handler: `answer_question`, `extract_document`, `validate_uploaded_object`, `prefetch_chart`. Recalculation hiện đi qua use case/API; chưa quảng cáo một purge job chưa triển khai.
- Docling tải sẵn trong process đọc: container `worker-read` hoặc child background trên máy dev. Process answer và supervisor không giữ model thừa.
- Mẫu home dùng PostgreSQL/Docker volume và disk. Mẫu production dùng Supabase/R2. Chọn mẫu theo nơi lưu dữ liệu thực tế; không thay `.env` hiện có bằng mẫu một cách tự động.

## 1. Máy ở nhà (Debian 13 + Tailscale Funnel)

**Cần có:**
- Laptop Debian 13, RAM từ 8 GB, ổ trống từ 20 GB, cắm điện.
- Một tài khoản Tailscale (miễn phí, đăng nhập bằng GitHub được).
- Một Gemini key tạo trong Google AI Studio.

**Các bước, gõ trên laptop:**

```bash
sudo apt install -y git
git clone https://github.com/congvn66/TTNM.git && cd TTNM
scripts/server_setup.sh --home   # Docker, Tailscale, tắt chế độ ngủ, lịch sao lưu
# Đăng xuất rồi đăng nhập lại (để dùng docker không cần sudo), rồi:
cd TTNM
sudo tailscale up                # mở link nó in ra để đăng nhập Tailscale
sudo tailscale funnel --bg 8080  # lần đầu: mở link nó in ra để cho phép Funnel, rồi chạy lại
tailscale funnel status          # in ra địa chỉ https://<máy>.<tailnet>.ts.net
cp .env.home.example .env && chmod 600 .env
openssl rand -hex 24             # dán vào POSTGRES_PASSWORD
openssl rand -hex 32             # dán vào AUTH_IP_HASH_SALT
nano .env                        # điền WEB_ORIGINS (địa chỉ ở trên) và GEMINI_API_KEY
scripts/deploy.sh                # bản đã tích hợp trên main; hoặc truyền ref đã được kiểm thử
```

- **Lần build đầu mất khoảng 15–25 phút,** vì phải tải torch, Docling và mô hình.
- **Script dừng khi app sẵn sàng** và in ra địa chỉ.
- **Bảo mật:**
  - App chỉ nghe ở `127.0.0.1:8080`. Không ai trong mạng nhà vào thẳng được, và không cần mở cổng trên router.
  - Funnel là đường vào duy nhất từ internet.
- **Laptop không ngủ:** `server_setup.sh --home` đã tắt chế độ ngủ. Gập máy sẽ không làm máy ngủ sau lần khởi động lại kế tiếp. Cách bật lại có ở cuối phần đó của script.
- **Mất điện hoặc khởi động lại:** Docker và Tailscale tự chạy lại, kèm cả Funnel. App lên lại sau khoảng một phút.

## 2. Oracle Cloud (khi có chỗ)

**Cần có:**
- **Máy Oracle:**
  - Ubuntu 24.04 hoặc Oracle Linux 9, Ampere `VM.Standard.A1.Flex`. 4 OCPU / 24 GB là tốt nhất; 1 OCPU / 6 GB vẫn chạy được, chỉ đọc PDF chậm hơn. Có IP công khai.
  - Nếu báo "Out of capacity", thử lại sau. Vùng Singapore hay hết máy.
  - Nếu công tắc "public IPv4" bị khóa lúc tạo: sau khi tạo, vào Attached VNICs → IPv4 Addresses → Edit → Ephemeral public IP.
  - Trong Security List của mạng, thêm Ingress cho TCP 80 và 443 từ `0.0.0.0/0`.
- **Tên miền:** một tên DuckDNS trỏ về IP của máy. Kiểm tra bằng `dig +short <tên>`.
- **Supabase:** một project riêng, vùng Singapore. Lấy chuỗi "Session pooler" (bắt đầu bằng `postgresql://`).
- **R2:**
  - Một bucket riêng (`sourcelens-prod`) và API token chỉ có quyền trên bucket đó.
  - Thêm luật CORS cho `https://<tên miền>` (`docs/cloudflare-r2-setup.md`).
- **Gemini:** một key tạo trong Google AI Studio.

**Các bước:**

```bash
ssh ubuntu@<IP>                   # Oracle Linux: ssh opc@<IP>
git clone https://github.com/congvn66/TTNM.git && cd TTNM
scripts/server_setup.sh           # Docker, mở cổng 80/443, lịch dọn cache và sao lưu
exit                              # đăng nhập lại để dùng docker không cần sudo

ssh ubuntu@<IP>
cd TTNM
cp .env.production.example .env && chmod 600 .env
openssl rand -hex 32              # dán vào AUTH_IP_HASH_SALT
nano .env                         # điền tên miền, Supabase, R2, Gemini
scripts/deploy.sh
```

Nếu một giá trị trong `.env` có ký tự `$`, đặt nó trong dấu nháy đơn, ví dụ `DATABASE_URL='postgresql://...'`.

## 3. Deploy lại và quay về

```bash
scripts/deploy.sh                # bản mới nhất của main
scripts/deploy.sh 3f5c0dc        # một commit cụ thể, ví dụ để quay về
```

Migration không tự lùi. Trước khi quay về qua một commit có thêm migration, hỏi người viết migration đó.

## 4. Xem tình trạng

```bash
. scripts/_compose.sh                    # cho lệnh `compose` dùng đúng các file của máy này
compose ps                               # dịch vụ nào đang chạy, có healthy không
compose logs -f --tail 100 api worker-read   # log; tìm theo trace_id trong các dòng FLOW
compose exec api curl -s http://127.0.0.1:8000/health/ready   # blockers: database, storage...
docker stats --no-stream                 # RAM và CPU của từng dịch vụ
tailscale funnel status                  # (máy nhà) Funnel còn bật không
```

## 5. Kiểm tra sau mỗi lần deploy lớn

Làm theo checklist ở `docs/HOSTING.md` phần 7. Tối thiểu:

1. Đăng nhập.
2. Tải lên báo cáo mẫu và chờ tới "Sẵn sàng".
3. Hỏi một câu và thấy câu trả lời có trích nguồn.

## 6. Đổi key

1. Sửa `.env`.
2. Chạy `compose up -d` (sau `. scripts/_compose.sh`). Các dịch vụ sẽ khởi động lại với giá trị mới.
3. Thu hồi key cũ ở trang của nhà cung cấp.

## 7. Sao lưu và khôi phục

- **Lịch chạy:** cron chạy `scripts/backup_db.sh` lúc 03:45 mỗi đêm. Log nằm trong `~/backups/cron.log`.
- **Database:** `~/backups/sourcelens-<ngày>.sql.gz`, giữ 14 ngày.
- **File PDF (chỉ máy nhà):** `~/backups/sourcelens-files-<ngày>.tgz`, giữ 3 ngày. Thỉnh thoảng nên chép thư mục `~/backups` sang chỗ khác (USB, Google Drive).
- **Khôi phục vào một database thử** (không phải database đang chạy):

```bash
gunzip -c ~/backups/sourcelens-2026-12-05.sql.gz | docker run --rm -i postgres:17-alpine psql "<chuỗi kết nối database thử>"
```

## 8. Sự cố thường gặp

| Triệu chứng | Nguyên nhân hay gặp | Cách xử lý |
|---|---|---|
| (Máy nhà) địa chỉ `ts.net` không vào được | Laptop ngủ hoặc mất mạng, hoặc Funnel tắt | Kiểm tra laptop; `tailscale funnel status`; `sudo tailscale funnel --bg 8080` |
| (Oracle) Caddy không lấy được chứng chỉ | DuckDNS chưa trỏ đúng IP, hoặc cổng 80 bị chặn | `dig +short <tên>`; kiểm tra Security List; `sudo firewall-cmd --list-services` (Oracle Linux) hoặc `sudo iptables -L INPUT -n \| head` (Ubuntu); `compose logs caddy` |
| Trang báo lỗi 502 | `api` chưa sẵn sàng hoặc đã dừng | `compose ps`; `compose logs api` |
| `/health/ready` trả 503 | Database không kết nối được, hoặc sai key R2 | Xem `blockers` trong kết quả, sửa `.env`, chạy `compose up -d` |
| Báo cáo đứng ở "Đang đọc" | `worker-read` dừng hoặc đang đọc một file dài | `compose ps`; `compose logs worker-read` |
| Câu hỏi không có trả lời | `worker-answer` dừng, hoặc Gemini báo hết quota (429) | `compose logs worker-answer`; giảm `AUTH_GUEST_UPLOADS_PER_DAY_TOTAL` |
| Đĩa đầy | Cache, image cũ hoặc bản sao lưu | `df -h`; `docker system df`; `docker image prune`; xóa bớt `~/backups` |
