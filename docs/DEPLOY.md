# Deploy SourceLens lên Oracle Cloud (miễn phí)

Hướng dẫn từng bước cho người vận hành. Lý do của từng lựa chọn nằm trong `docs/HOSTING.md`.

Server chạy 5 dịch vụ bằng Docker Compose (`infra/compose/prod.yml`):

| Dịch vụ | Việc |
|---|---|
| `caddy` | HTTPS, phục vụ web; chuyển `/api` và `/health` sang `api` |
| `api` | Nhận request; mọi lượt đọc PDF được xếp vào hàng đợi |
| `worker-read` | Đọc PDF, đọc trước biểu đồ, kiểm tra file tải thẳng lên R2, dọn dữ liệu hết hạn |
| `worker-answer` | Chỉ trả lời câu hỏi, nên câu hỏi không phải chờ một lượt đọc PDF dài |
| `migrate` | Cập nhật bảng trong database rồi dừng |

Database (Supabase), file (R2) và AI (Gemini) nằm ngoài server. Server hỏng thì dựng lại theo phần 1.

## 0. Chuẩn bị

- **Máy Oracle:**
  - Oracle Linux 9 (mặc định của Oracle) hoặc Ubuntu 24.04, Ampere `VM.Standard.A1.Flex` (4 OCPU / 24 GB; 1 OCPU / 6 GB vẫn chạy được, chỉ đọc PDF chậm hơn), có IP công khai.
  - Nếu lúc tạo không chỉnh được OCPU: tạo với 1 / 6, rồi vào trang instance → Edit → Edit shape để nâng lên 4 / 24.
  - Trong Security List của mạng, thêm Ingress cho TCP 80 và 443 từ `0.0.0.0/0`.
- **Tên miền:** một tên DuckDNS trỏ về IP của máy. Kiểm tra bằng `dig +short <tên>`.
- **Supabase:** một project riêng cho bản chạy thật, vùng Singapore. Lấy chuỗi "Session pooler" (bắt đầu bằng `postgresql://`).
- **R2:**
  - Một bucket riêng (`sourcelens-prod`) và API token chỉ có quyền trên bucket đó.
  - Thêm luật CORS cho `https://<tên miền>` (`docs/cloudflare-r2-setup.md`).
- **Gemini:** một key tạo trong Google AI Studio (gói miễn phí).

Key chỉ gõ thẳng vào `.env` trên server. Không dán vào nhóm chat.

## 1. Deploy lần đầu

```bash
ssh opc@<IP>                      # Ubuntu: ssh ubuntu@<IP>
git clone https://github.com/congvn66/TTNM.git && cd TTNM
scripts/server_setup.sh          # Docker, mở cổng 80/443, lịch dọn cache và sao lưu
exit                              # đăng nhập lại để dùng docker không cần sudo

ssh opc@<IP>
cd TTNM
cp .env.production.example .env && chmod 600 .env
openssl rand -hex 32              # dán kết quả vào AUTH_IP_HASH_SALT
nano .env                         # điền tên miền, Supabase, R2, Gemini
scripts/deploy.sh
```

- **Lần build đầu mất khoảng 15–25 phút,** vì phải tải torch, Docling và mô hình. Các lần sau chỉ build lại phần code đã đổi.
- **Script dừng khi `/health/ready` trả 200** và in ra địa chỉ. Caddy tự lấy chứng chỉ HTTPS trong lần truy cập đầu.
- **Nếu một giá trị trong `.env` có ký tự `$`,** đặt nó trong dấu nháy đơn, ví dụ `DATABASE_URL='postgresql://...'`.

## 2. Deploy lại và quay về

```bash
scripts/deploy.sh                # bản mới nhất của main
scripts/deploy.sh 3f5c0dc        # một commit cụ thể, ví dụ để quay về
```

Migration không tự lùi. Trước khi quay về qua một commit có thêm migration, hỏi người viết migration đó.

## 3. Xem tình trạng

```bash
alias sl='docker compose --env-file .env -f infra/compose/prod.yml'
sl ps                                   # dịch vụ nào đang chạy, có healthy không
sl logs -f --tail 100 api worker-read   # log; tìm theo trace_id trong các dòng FLOW
sl exec api curl -s http://127.0.0.1:8000/health/ready   # blockers: database, storage...
docker stats --no-stream                # RAM và CPU của từng dịch vụ
```

## 4. Kiểm tra sau mỗi lần deploy lớn

Làm theo checklist ở `docs/HOSTING.md` phần 9. Tối thiểu:

1. Đăng nhập.
2. Tải lên báo cáo mẫu và chờ tới "Sẵn sàng".
3. Hỏi một câu và thấy câu trả lời có trích nguồn.

## 5. Đổi key

1. Sửa `.env`.
2. Chạy `sl up -d`. Các dịch vụ sẽ khởi động lại với giá trị mới.
3. Thu hồi key cũ ở trang của nhà cung cấp.

## 6. Sao lưu và khôi phục

- **Lịch chạy:** cron chạy `scripts/backup_db.sh` lúc 03:45 mỗi đêm.
- **Nơi lưu:** file nằm trong `~/backups`, giữ 14 ngày.
- **Log:** xem trong `~/backups/cron.log`.
- **Khôi phục vào một database thử** (không phải database đang chạy):

```bash
gunzip -c ~/backups/sourcelens-2026-12-05.sql.gz | docker run --rm -i postgres:17-alpine psql "<chuỗi kết nối database thử>"
```

## 7. Sự cố thường gặp

| Triệu chứng | Nguyên nhân hay gặp | Cách xử lý |
|---|---|---|
| Caddy không lấy được chứng chỉ | DuckDNS chưa trỏ đúng IP, hoặc cổng 80 bị chặn | `dig +short <tên>`; kiểm tra Security List; `sudo firewall-cmd --list-services` (Oracle Linux) hoặc `sudo iptables -L INPUT -n \| head` (Ubuntu); `sl logs caddy` |
| Trang báo lỗi 502 | `api` chưa sẵn sàng hoặc đã dừng | `sl ps`; `sl logs api` |
| `/health/ready` trả 503 | Sai `DATABASE_URL` hoặc key R2 | Xem `blockers` trong kết quả, sửa `.env`, chạy `sl up -d` |
| Báo cáo đứng ở "Đang đọc" | `worker-read` dừng hoặc đang đọc một file dài | `sl ps`; `sl logs worker-read` |
| Câu hỏi không có trả lời | `worker-answer` dừng, hoặc Gemini báo hết quota (429) | `sl logs worker-answer`; giảm `AUTH_GUEST_UPLOADS_PER_DAY_TOTAL` |
| Đĩa đầy | Cache hoặc image cũ | `df -h`; `docker system df`; `scripts/prune_cache.sh`; `docker image prune` |
| Máy Oracle bị dừng sau vài ngày không ai dùng | Oracle thu hồi máy miễn phí để không | Khởi động lại trong Oracle Console; về lâu dài xem `docs/HOSTING.md` |
