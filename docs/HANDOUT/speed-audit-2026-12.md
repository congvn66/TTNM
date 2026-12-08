# Đo tốc độ đọc PDF: Docling, DePlot và Gemini Vision (01/12/2026)

Đức Anh nhờ xem đoạn xử lý bằng Docling và DePlot chậm ở đâu và có cách nào nhanh hơn. Đây là số đo thật, kèm script để đo lại.

**Tóm tắt** (đề xuất số 3, nạp sẵn mô hình Docling, đã làm trong cùng nhánh)
- **DePlot là nút thắt lớn nhất:** 16–67 giây cho mỗi biểu đồ, lần đầu 94 giây vì phải nạp mô hình. Gemini Vision (PR #14) đọc cùng biểu đồ trong khoảng 2–3 giây, và trên báo cáo mẫu đọc **đúng hơn**.
- **Docling** tốn khoảng 1–1,5 giây mỗi trang khi đã nạp mô hình. Lượt đọc đầu tiên sau khi khởi động mất thêm 4–7 giây để nạp mô hình.
- Chế độ bảng `FAST` của Docling nhanh hơn 38% trên báo cáo 8 trang, nhưng ra số lượng số khác một chút (1002 so với 998). Cần kiểm tra độ đúng trước khi đổi.

## Cách đo

- **Máy:** MacBook Apple M5, 10 nhân, 16 GB RAM, `OMP_NUM_THREADS=4`, chỉ dùng CPU. Máy chủ x86 4 vCPU sẽ **chậm hơn**: phải đo lại trên máy chủ thật trước khi chốt.
- **Code:** `main` (2ffd4db). Riêng Gemini dùng code PR #14 (`mondaywork`) với `gemini-3.5-flash-lite`.
- **"Lần đầu" và "lần sau":** lần đầu là một process mới, gồm cả nạp mô hình. Lần sau là lượt đọc thứ hai trong cùng process.
- **File:**
  - báo cáo mẫu `bao-cao-mau-huong-lua.pdf` (3 trang, 34 số, 2 biểu đồ);
  - `examples/tien-extraction/report.pdf` (1 trang);
  - một báo cáo môi giới 8 trang, nhiều bảng và hình (998 số, 19 vùng ảnh).
- Chưa đo được `Snapshot Q1-26 VI.pdf` (42 MB) vì máy này không có file đó. Chạy lại bằng script ở cuối tài liệu.

## Số đo

### Đọc PDF bằng Docling (bước chạy khi tải lên)

| File | Chế độ bảng | Lần đầu | Lần sau | Trong đó Docling | Tìm vùng biểu đồ | Phần còn lại |
|---|---|---|---|---|---|---|
| Mẫu, 3 trang | ACCURATE (mặc định) | 8,4 s | 0,9 s | 0,8 s | 0,05 s | 0,03 s |
| Mẫu, 3 trang | FAST | 4,1 s | 0,6 s | 0,5 s | 0,05 s | 0,03 s |
| 1 trang | ACCURATE | 3,9 s | 0,4 s | 0,4 s | 0 | 0,01 s |
| 1 trang | FAST | 4,8 s | 0,3 s | 0,3 s | 0 | 0,01 s |
| Môi giới, 8 trang | ACCURATE | 17,2 s | 13,2 s | 10,9 s | 0,4 s | 1,8 s |
| Môi giới, 8 trang | FAST | 11,8 s | **8,2 s** | 6,0 s | 0,4 s | 1,7 s |

- Gần như toàn bộ thời gian là Docling (bố cục + cấu trúc bảng). Phần code của mình (gán nhãn, đơn vị, kỳ) chỉ mất khoảng 1,8 s cho 998 số.
- Phần chênh giữa lần đầu và lần sau (4–7 s) là thời gian nạp mô hình. Worker phải trả khoản này cho báo cáo đầu tiên sau mỗi lần khởi động.

### Đọc biểu đồ

| File | Bộ đọc | Từng biểu đồ |
|---|---|---|
| Mẫu (2 biểu đồ) | DePlot | 19,8 s · 16,3 s |
| Môi giới (6/19 vùng) | DePlot | **93,8 s** (gồm nạp mô hình) · 16,1 · 38,5 · 48,8 · 66,7 · 19,1 s |
| Mẫu (2 biểu đồ) | Gemini Vision | 1,8 s · 3,1 s |
| Môi giới (3/19 vùng) | Gemini Vision | 2,7 · 2,1 · 2,3 s |

Gemini còn một lượt gọi kiểm tra bằng hình cho mỗi biểu đồ (không đo riêng; lượt này có ở cả hai bộ đọc).

### Độ đúng trên báo cáo mẫu

| Biểu đồ | DePlot | Gemini |
|---|---|---|
| Biểu đồ 1 (cột, có in số) | đúng cả 18 số | đúng cả 18 số |
| Biểu đồ 2 (đường, không in số) | lệch tới 0,1 (36,06 thay vì 36...), tên dãy ghi sai thành "Năm 2025 \| Năm 2025" | đúng cả 12 số (36, 34, 37, 38, 39, 40 và 39, 38, 42, 44, 46, 48), đối chiếu với ảnh |

DePlot còn trả tiêu đề tiếng Việt bị vỡ ký tự (`Bi<0xE1><0xBB><0x83>u đồ`). Mẫu thử mới có 2 biểu đồ, cần thử thêm trên bộ đánh giá.

### Bản scan (OCR)

Chưa đo được: máy này **chưa cài Tesseract**, nên bản scan của báo cáo mẫu ra **0 số**. `docs/SETUP.md` có ghi cần cài `tesseract-lang`; nên thêm bước kiểm tra vào `scripts/check_env.py` để máy nào thiếu thì báo ngay.

## Ý nghĩa với PR #14 (đọc biểu đồ nền khi tải lên)

- Báo cáo môi giới có **19 vùng ảnh**. Đọc trước tất cả bằng DePlot tốn khoảng 19 × 40 s ≈ **12–13 phút CPU** cho một lần tải lên trên máy này, trên máy chủ còn lâu hơn. Worker nền chỉ chạy một việc một lúc, nên các báo cáo tải lên sau phải xếp hàng chờ.
- Dùng Gemini thì khoảng 19 × 2 lượt gọi × 2–3 s, nhưng tốn **38 lượt gọi** quota cho một file. Gói miễn phí dễ gặp lỗi 429.
- Vì vậy: chỉ đọc trước những vùng đã được nhận là biểu đồ, và giới hạn số vùng cho mỗi file.

## Đề xuất (theo thứ tự lợi / công)

1. **Dùng Gemini Vision làm bộ đọc biểu đồ mặc định khi có key** (PR #14). DePlot giữ lại cho chế độ offline. Nhanh hơn 10–20 lần và đúng hơn trên mẫu thử. Máy chủ bớt khoảng 1 GB RAM và không phải tải mô hình 1 GB.
2. **Không đọc trước mọi vùng ảnh.** Chỉ đọc vùng là biểu đồ, có giới hạn mỗi file. Với DePlot thì không đọc trước, chỉ đọc khi câu hỏi cần (như `main` đang làm).
3. **Nạp sẵn mô hình Docling khi khởi động: đã làm trong nhánh này.** Worker (hoặc API ở chế độ json, vì API tự đọc PDF) gọi `warm_up()` trong một thread nền. Server vẫn khởi động ngay, không phải chờ. `REPORT_QA_WARM_MODELS=0` để tắt. Đo lại sau khi sửa:

   | File | Báo cáo đầu tiên, không nạp sẵn | Nạp sẵn (chạy nền) | Báo cáo đầu tiên sau khi nạp |
   |---|---|---|---|
   | Mẫu, 3 trang | 5,4 s | 3,3 s | **1,1 s** |
   | Môi giới, 8 trang | 16,1 s | 4,3 s | **12,7 s** (bằng một lượt đọc bình thường) |

   Một upload đến khi đang nạp sẽ chờ đúng bộ chuyển đổi đó (có khóa), không nạp mô hình lần thứ hai. Trên máy chủ, vẫn nên đưa mô hình vào image (xem `docs/HOSTING.md`) để khỏi tải từ mạng.
4. **Thử chế độ bảng `FAST`:** nhanh hơn 38% trên báo cáo dày. Chỉ đổi sau khi so số đọc được trên bộ đánh giá (`scripts/eval_*`), vì số lượng số đã khác (998 → 1002).
5. **Cài Tesseract** trên máy dev và máy chủ, rồi đo OCR riêng. OCR chạy `scale=4` cả trang nên có thể là khoản chậm tiếp theo với bản scan.

**Hướng "tham vọng hơn":** bỏ hẳn bước Docling cho các trang chỉ có chữ, và cho Gemini đọc thẳng ảnh trang với bản scan. Cách này đổi chi phí CPU lấy chi phí gọi API, nên cần đo quota và độ đúng trước.

## Đo lại

```bash
.venv/bin/python scripts/bench_extraction.py "Snapshot Q1-26 VI.pdf" accurate
.venv/bin/python scripts/bench_extraction.py "Snapshot Q1-26 VI.pdf" fast
.venv/bin/python scripts/bench_charts.py "Snapshot Q1-26 VI.pdf" deplot 5
# Gemini: cần code PR #14, CHART_READER_BACKEND=gemini và GEMINI_API_KEY trong môi trường
.venv/bin/python scripts/bench_charts.py "Snapshot Q1-26 VI.pdf" gemini 5
```

Mỗi lệnh in một dòng JSON với thời gian từng bước.
