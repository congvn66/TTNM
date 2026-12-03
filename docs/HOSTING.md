# Kế hoạch host SourceLens (miễn phí)

Người phụ trách: Tiền. Cập nhật 03/12/2026, theo `main` sau PR #14.

- **Tài liệu này** giải thích chọn gì và vì sao.
- **Các bước làm** nằm trong `docs/DEPLOY.md`.
- **Các file deploy:** `infra/docker/Dockerfile`, `infra/compose/{prod,home}.yml`, `infra/caddy/Caddyfile`, `.env.{production,home}.example`, `scripts/{server_setup,deploy,prune_cache,backup_db}.sh`.

**Tóm tắt**
- **Chi phí 0 đồng.**
- **Bây giờ:** laptop Debian 13 của Tiền ở nhà, chạy Docker Compose.
  - Postgres và file PDF nằm ngay trên máy.
  - Tailscale Funnel cho một địa chỉ HTTPS cố định (`https://<máy>.<tailnet>.ts.net`), không phải mở cổng router.
  - Site chỉ chạy khi laptop bật và có mạng.
- **Sau này:** Oracle Cloud Always Free (ARM, Singapore), luôn chạy.
  - 03/12 Oracle báo hết máy A1 ở Singapore, kể cả cỡ 1 nhân / 6 GB, nên đợi lúc có chỗ.
  - Khi đó dùng Supabase và R2, cùng bộ file deploy.
- Máy chạy hỏng thì dựng lại theo `docs/DEPLOY.md` trong khoảng một giờ.

## 1. Hình dạng

```
Người dùng ── HTTPS ──> https://<tên>.duckdns.org
  Oracle Ampere A1 · 4 nhân / 24 GB · Oracle Linux 9 · Docker Compose
  ├─ caddy          TLS tự động; phục vụ web; /api/* và /health* → api
  ├─ api            ở chế độ Postgres không tự đọc PDF mà xếp việc vào hàng đợi
  ├─ worker-read    đọc PDF, đọc trước biểu đồ, kiểm tra file tải lên, dọn dữ liệu
  ├─ worker-answer  chỉ trả lời câu hỏi
  └─ migrate        cập nhật bảng database mỗi lần deploy
Bên ngoài: Supabase Postgres · Cloudflare R2 · Gemini
```

**Vì sao tách hai worker thành hai container**
- `main` chạy hai làn (đọc và trả lời) bằng hai thread trong một process (`worker/runner.py:351`).
- Khi một lượt đọc bị hủy, process thoát bằng `os._exit(75)` (`worker/runner.py:195`) và làn trả lời chết theo.
- Mỗi container đặt `SOURCELENS_WORKER_KINDS` riêng thì chỉ chạy một làn (`worker/runner.py:359`). Không cần sửa code.

**Vì sao dùng chung một địa chỉ cho web và API**
- Cookie đăng nhập đặt `samesite=lax` và không có domain (`api/auth.py:176-185`).
- CORS và CSRF chỉ tin `WEB_ORIGINS` (`api/auth.py:160-173`).
- Bản build web gọi API ở chính origin của trang (`apps/web/src/shared/api/client.js:29-33`).
- Vì vậy không thể tách web lên Vercel hay Netlify.

**Vì sao chọn Singapore** cho cả máy chủ và database:
- gần người dùng ở Việt Nam;
- mỗi request gọi database nhiều lần, nên máy chủ và database phải ở cùng vùng.

## 2. Chọn nơi host khi không có ngân sách

| Lựa chọn | Chi phí | Kết luận |
|---|---|---|
| **Laptop Debian ở nhà + Tailscale Funnel** | 0, không cần thẻ | **Đang dùng.** Có ngay; chỉ chạy khi máy bật và có mạng |
| **Oracle Cloud Always Free**, ARM 4 nhân / 24 GB, ổ 200 GB | 0, cần thẻ Visa/Mastercard để xác minh (giữ tạm khoảng 1 USD) | **Chuyển sang khi có chỗ.** Luôn chạy, RAM gấp 3 lần mức cần. 03/12 báo "Out of capacity" ở Singapore |
| Azure for Students | 100 USD credit, không cần thẻ | Đủ cho một máy nhỏ vài tháng, không lâu dài |
| Hugging Face Spaces | 0 | Không chọn: thường chặn cổng 5432 ra Supabase, ngủ sau 2 ngày không ai vào |
| Render / Railway / Fly gói miễn phí | 0 | Không chọn: khoảng 512 MB RAM, không chạy nổi Docling |
| VM trả phí (DigitalOcean có 200 USD credit sinh viên, Hetzner) | khoảng 30–48 USD/tháng | Nếu sau này có ngân sách |

**Rủi ro của Oracle và cách xử lý**

| Rủi ro | Cách xử lý |
|---|---|
| Báo "Out of capacity" khi tạo máy ở Singapore | Thử lại vào lúc khác, hoặc tạo 2 nhân / 12 GB trước. Vùng chọn lúc đăng ký là cố định |
| Oracle thu hồi máy miễn phí để không quá lâu (CPU, mạng, RAM đều thấp trong 7 ngày) | Kiểm tra sống mỗi 5 phút (phần 6) giữ máy có hoạt động. Nếu vẫn bị dừng: khởi động lại trong Console; nâng tài khoản lên Pay As You Go thì hết bị thu hồi, vẫn 0 đồng nếu chỉ dùng tài nguyên Always Free (lúc nâng có thể bị giữ tạm tiền trên thẻ) |
| ARM thay vì x86 | Image build được trên cả hai. Đã build và chạy thử cả stack trên máy Mac ARM (03/12): đăng ký, tải lên, đọc PDF, trả lời đều chạy; cả stack dùng khoảng 1,5 GB RAM sau khi đọc báo cáo mẫu |
| Tường lửa có hai lớp | Security List trên Oracle phải mở 80/443. Trong máy, `scripts/server_setup.sh` mở cổng bằng `firewalld` (Oracle Linux) hoặc `iptables` (Ubuntu; Oracle khuyên không dùng `ufw` trên image của họ) |
| Form tạo máy không cho chỉnh OCPU/RAM | Tạo với 1 nhân / 6 GB (vẫn miễn phí), rồi Edit shape lên 4 / 24 sau khi máy chạy. 1 / 6 vẫn đủ vì biểu đồ và câu trả lời dùng Gemini, chỉ đọc PDF chậm hơn |

**Máy ở nhà: cần biết**

| Điểm | Cách xử lý |
|---|---|
| Site tắt khi laptop ngủ, gập máy hoặc mất mạng | `server_setup.sh --home` tắt chế độ ngủ và bỏ qua việc gập máy. Laptop cắm điện, để chỗ thoáng |
| Không mở cổng nào trong mạng nhà | Caddy chỉ nghe `127.0.0.1:8080` (`infra/compose/home.yml`); Funnel là đường vào duy nhất |
| IP khách đi qua tunnel | Caddy chỉ tin `X-Forwarded-For` từ địa chỉ nội bộ, đọc từ phải sang trái (`trusted_proxies_strict`), nên khách không giả được IP. Nếu Funnel không gửi header này, mọi khách chung một giới hạn |
| Dữ liệu chỉ nằm trên laptop | Mỗi đêm dump database và nén thư mục PDF vào `~/backups`. Thỉnh thoảng chép sang chỗ khác |
| Chuyển sang Oracle sau này | Dump/restore database vào Supabase, đẩy file lên R2 (`scripts/backfill_r2_readings.py`), đổi `.env` |

## 3. Những gì code yêu cầu

| Điểm | Vì sao quan trọng | Ở đâu |
|---|---|---|
| Worker là bắt buộc với Postgres | Mọi lượt đọc PDF đi qua hàng đợi; không có worker thì báo cáo đứng ở "Đang đọc" | `api/main.py:420` |
| Worker thoát mã 75 khi hủy job | Cần tự khởi động lại: `restart: unless-stopped` | `worker/runner.py:173` |
| IP khách sau proxy | Thiếu `AUTH_CLIENT_IP_HEADER` thì mọi khách chung một giới hạn. Caddy ghi đè `X-Real-IP` nên khách không giả được | `api/auth.py:190-207` |
| Muối băm IP | `AUTH_IP_HASH_SALT` mặc định là giá trị dev | `api/auth.py:213` |
| Đường dẫn của SPA | `/app/...`, `/login` cần trả về `index.html` (`try_files` trong Caddyfile) | `apps/web/src/app/AppRouter.jsx` |
| Giới hạn file | 100 MB mỗi PDF; Caddy cho body tới 110 MB | `api/main.py:290` |
| Biến `VITE_*` | Gắn cứng vào bản build, nên `VITE_AUTH_REQUIRED=true` truyền lúc build image | `apps/web/src/app/App.jsx:15` |
| Cache trên đĩa không tự xóa | Dọn mỗi đêm bằng `scripts/prune_cache.sh` (R2 giữ bản gốc) | `api/object_storage_runtime.py:31-42` |
| Mô hình tải ở lần dùng đầu | Tải sẵn lúc build image (`scripts/download_models.py`), lúc chạy đặt `HF_HUB_OFFLINE=1` | `application/docling_extraction.py:40-69` |
| torch | Cài bản chỉ CPU, nếu không image kéo thêm vài GB thư viện CUDA | `infra/docker/Dockerfile` |
| Đọc bản scan | Tesseract với gói `vie` và `eng`, cài trong image | `application/ocr_extraction.py:34` |
| Migration đọc `docs/initial-schema.sql` | Image giữ đúng vị trí file như trong repo | `migrations/versions/0001_initial_schema.py:22` |
| Quên mật khẩu | Không có dịch vụ gửi email, link không tới ai: ẩn hoặc ghi rõ | `api/auth.py:548-566` |

## 4. Gemini gói miễn phí

- Quota tính theo project Google, theo phút và theo ngày.
- **Đọc trước biểu đồ phải tắt:** `CHART_PREFETCH_MAX_PER_FILE=0`, cần PR sửa lỗi host.
  - PR #14 đọc trước mọi vùng ảnh khi tải lên, mỗi vùng 2 lượt gọi.
  - Báo cáo môi giới 8 trang có 19 vùng ảnh, tức 38 lượt gọi cho một file.
  - Khi tắt, biểu đồ vẫn được đọc lúc có câu hỏi cần tới nó.
- **Giới hạn khách:** `AUTH_GUEST_UPLOADS_PER_DAY_TOTAL=20` (mặc định là 500/ngày).
- **Khi Gemini trả 429,** câu trả lời báo lỗi tạm thời. PR sửa lỗi host làm cho lần hỏi sau đọc lại biểu đồ, thay vì giữ kết quả lỗi mãi.
- **Trước buổi demo,** thử tải vài file và hỏi liên tục để xem quota có đủ không.

## 5. Phải merge trước khi mở ra internet

- **`fix/hosting-blockers`:**
  - giới hạn và công tắc đọc trước biểu đồ;
  - đọc lại biểu đồ lỗi;
  - bỏ qua dấu "đang đọc" bị treo;
  - worker chỉ trả lời thì không chạy việc dọn dẹp;
  - sửa test web.
- **`docs/speed-audit`:** nạp sẵn mô hình Docling khi worker khởi động.
- **Nhánh này:** các file deploy.

## 6. Vận hành

| Việc | Cách làm |
|---|---|
| Biết khi app sập | UptimeRobot (miễn phí) gọi `https://<tên>/health/ready` mỗi 5 phút. Endpoint này kiểm tra cả database, nên cũng giữ project Supabase miễn phí không bị tạm dừng vì không hoạt động |
| Log, deploy lại, quay về, đổi key | `docs/DEPLOY.md` phần 2–5 |
| Sao lưu | `pg_dump` mỗi đêm vào `~/backups`, giữ 14 ngày. Thử khôi phục một lần |
| Đĩa | Dọn cache mỗi đêm; `scripts/deploy.sh` xóa image cũ |

## 7. Kiểm tra sau khi lên mạng

- [ ] `/health/ready` trả 200; `database` và `storage` đều báo ổn.
- [ ] Đăng ký, đăng xuất rồi đăng nhập lại qua HTTPS.
- [ ] Khách tải lên được 3 file; file thứ 4 bị từ chối (`api/auth.py:36`).
- [ ] Tải thẳng lên R2: báo cáo chuyển sang "Sẵn sàng".
- [ ] Hỏi một câu và nhận câu trả lời có trích nguồn; sửa một số và thấy dấu "đã sửa".
- [ ] Trong lúc một PDF dày đang được đọc, hỏi một câu ở báo cáo khác: câu trả lời không phải chờ.
- [ ] Hủy một lượt đọc: `worker-read` tự chạy lại, `worker-answer` vẫn trả lời bình thường.
- [ ] Câu hỏi về biểu đồ và một file scan đều chạy được.
- [ ] Sau `docker compose restart`: không có mô hình nào phải tải lại từ mạng.
- [ ] Sau vài ngày, dung lượng đĩa không tăng mãi.

## 8. Chi phí

| Khoản | Chi phí |
|---|---|
| Máy chủ Oracle Always Free | 0 |
| Supabase gói miễn phí (500 MB) | 0 |
| R2, dưới 10 GB | 0 |
| Gemini gói miễn phí | 0 |
| DuckDNS | 0 |

## 9. Để sau

- GitHub Actions: chạy test, build image, deploy khi merge vào `main`.
- Gửi email "Quên mật khẩu".
- Nếu có ngân sách: bật thanh toán Gemini để mở lại việc đọc trước biểu đồ.
