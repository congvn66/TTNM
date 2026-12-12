"""Generate the requested editable, offline HCI submission kit. No cloud calls."""

from pathlib import Path
import csv, html, json, math, shutil, sys, textwrap
from datetime import date
from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor
from reportlab.platypus import Paragraph, Table, TableStyle
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_LEFT

sys.dont_write_bytecode = True
from content import PAGES, SLIDES, SHOTS, TEAM, TEAM_NOTE, SOURCES, GITHUB

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "submission"
for folder in [
    "pdf/images",
    "pdf/diagrams",
    "pdf/evaluation",
    "slide/images",
    "demo/images",
    "demo/files",
]:
    (OUT / folder).mkdir(parents=True, exist_ok=True)
FONT = Path("C:/Windows/Fonts/arial.ttf")
BOLD = Path("C:/Windows/Fonts/arialbd.ttf")
if not FONT.exists():
    FONT = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    BOLD = FONT.with_name("DejaVuSans-Bold.ttf")
pdfmetrics.registerFont(TTFont("SL", str(FONT)))
pdfmetrics.registerFont(TTFont("SLBold", str(BOLD)))
INK = "#17181A"
BLUE = "#2F5BEA"
MUTED = "#59616E"
BG = "#F6F6F3"
LINE = "#DDE1EA"
esc = html.escape


def write(name, text):
    p = OUT / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf8")


class Figure:
    def __init__(self, title, subtitle):
        self.im = Image.new("RGB", (1600, 900), BG)
        self.d = ImageDraw.Draw(self.im)
        self.svg = [
            '<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="900" viewBox="0 0 1600 900"><rect width="1600" height="900" fill="'
            + BG
            + '"/>'
        ]
        self.text(64, 42, title, 40, True)
        self.text(64, 104, subtitle, 23, color=MUTED)

    def rect(self, x, y, w, h, fill="white", outline=LINE, r=18):
        self.d.rounded_rectangle(
            (x, y, x + w, y + h), radius=r, fill=fill, outline=outline, width=2
        )
        self.svg.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{outline}" stroke-width="2"/>'
        )

    def text(self, x, y, s, size=26, bold=False, color=INK, width=None):
        font = ImageFont.truetype(str(BOLD if bold else FONT), size)
        lines = []
        for raw in str(s).split("\n"):
            line = ""
            for word in raw.split():
                if (
                    width
                    and line
                    and self.d.textlength(line + " " + word, font=font) > width
                ):
                    lines.append(line)
                    line = word
                else:
                    line = (line + " " + word).strip()
            lines.append(line)
        for i, line in enumerate(lines):
            yy = y + i * int(size * 1.4)
            self.d.text((x, yy), line, font=font, fill=color)
            self.svg.append(
                f'<text x="{x}" y="{yy+size}" font-family="Arial,sans-serif" font-size="{size}" font-weight="{700 if bold else 400}" fill="{color}">{esc(line)}</text>'
            )
        return y + len(lines) * int(size * 1.4)

    def arrow(self, a, b, label=""):
        self.d.line([a, b], fill=BLUE, width=4)
        angle = math.atan2(b[1] - a[1], b[0] - a[0])
        pts = [
            b,
            (b[0] - 15 * math.cos(angle - 0.45), b[1] - 15 * math.sin(angle - 0.45)),
            (b[0] - 15 * math.cos(angle + 0.45), b[1] - 15 * math.sin(angle + 0.45)),
        ]
        self.d.polygon(pts, fill=BLUE)
        self.svg.append(
            f'<path d="M{a[0]} {a[1]} L{b[0]} {b[1]}" fill="none" stroke="{BLUE}" stroke-width="4"/><polygon points="'
            + " ".join(f"{x},{y}" for x, y in pts)
            + f'" fill="{BLUE}"/>'
        )
        if label:
            self.text(
                (a[0] + b[0]) / 2 + 8, (a[1] + b[1]) / 2 - 30, label, 20, color=MUTED
            )

    def node(self, x, y, w, h, title, body="", fill="white"):
        self.rect(x, y, w, h, fill)
        self.text(x + 22, y + 18, title, 28, True, width=w - 44)
        if body:
            self.text(x + 22, y + 62, body, 23, width=w - 44, color=MUTED)

    def save(self, name):
        self.text(
            64,
            852,
            "SourceLens | Sơ đồ biên soạn từ code và thiết kế; không phải ảnh chụp hay kết quả nghiên cứu người dùng",
            18,
            color=MUTED,
        )
        self.im.save(OUT / f"pdf/images/{name}.png")
        self.svg.append("</svg>")
        write(f"pdf/diagrams/{name}.svg", "".join(self.svg))


def make_figures():
    f = Figure(
        "Một không gian đọc và kiểm chứng",
        "Tài liệu được giữ cạnh câu hỏi, câu trả lời và nguồn",
    )
    f.rect(64, 180, 1472, 600)
    f.rect(64, 180, 250, 600, "#EDF1FF")
    f.text(90, 210, "SourceLens", 30, True, color=BLUE)
    for i, t in enumerate(
        ["Báo cáo của tôi", "Q2-2026.pdf", "Kế hoạch.docx", "Tổng hợp.xlsx"]
    ):
        f.text(92, 300 + i * 70, t, 25)
    f.rect(348, 210, 670, 536, "#F3F2EF")
    f.rect(425, 240, 510, 466)
    f.text(455, 280, "BÁO CÁO MINH HỌA", 28, True)
    f.rect(448, 384, 452, 44, "#FFF2C4", "#C18B00", 8)
    f.text(455, 345, "Quý 1: 120\nQuý 2: 150\nĐơn vị: triệu đồng", 27)
    f.text(1056, 240, "Hỏi tài liệu", 30, True)
    f.text(
        1056,
        310,
        "Doanh thu quý 2?\n\n150 triệu đồng\n\nXem nguồn: trang 1",
        27,
        width=410,
    )
    f.rect(1050, 610, 430, 100, "#EDF1FF")
    f.text(1070, 636, "Câu hỏi luôn gắn với file", 24, color=BLUE, width=388)
    f.save("overview")
    f = Figure(
        "Hai persona giả định",
        "Dùng để định hướng thiết kế; chưa phải dữ liệu phỏng vấn",
    )
    for x, name, role, need, pain in [
        (
            64,
            "Linh",
            "Sinh viên nghiên cứu",
            "Trích dẫn đúng khi viết bài",
            "Khó tìm lại đoạn đã dùng",
        ),
        (
            836,
            "Minh",
            "Người tổng hợp số liệu",
            "Kiểm tra số, kỳ, đơn vị",
            "Chờ lâu và kết luận thiếu nguồn",
        ),
    ]:
        f.node(x, 200, 700, 540, name, role, "#FFFFFF")
        f.rect(x + 28, 320, 644, 130, "#EDF1FF")
        f.text(x + 48, 340, "Nhu cầu", 24, True, color=BLUE)
        f.text(x + 48, 383, need, 27, width=600)
        f.text(x + 48, 495, "Điểm đau", 24, True)
        f.text(x + 48, 538, pain, 27, width=600)
        f.text(x + 48, 645, "Giả thuyết cần kiểm chứng", 21, color=MUTED)
    f.save("personas")
    f = Figure(
        "Hành trình của người đọc", "Các bước chuyển ngữ cảnh và điều cần hỗ trợ"
    )
    titles = ["Tìm báo cáo", "Mở và đọc", "Đặt câu hỏi", "Xem nguồn", "Đưa vào bài"]
    notes = [
        "Chọn đúng file",
        "Giữ trang đang đọc",
        "Hiểu trạng thái chờ",
        "Xác nhận nhãn + số",
        "Giữ link và phiên bản",
    ]
    for i, (t, n) in enumerate(zip(titles, notes)):
        x = 64 + i * 300
        f.node(x, 260, 272, 210, f"{i+1:02}  {t}", n, "#EDF1FF" if i == 3 else "white")
        if i < 4:
            f.arrow((x + 272, 365), (x + 296, 365))
    f.node(
        64,
        550,
        1472,
        180,
        "Câu hỏi đánh giá",
        "Người dùng hoàn tất tác vụ được không? Mất bao lâu? Có biết căn cứ nằm ở đâu và kết quả có đủ tin cậy không?",
    )
    f.save("journey")
    f = Figure(
        "Luồng chính và phục hồi", "Phản hồi tại từng thao tác, không làm mất câu hỏi"
    )
    for x, t, b in [
        (64, "1. Chọn tài liệu", "PDF / Word / MD / XLSX"),
        (570, "2. Hỏi báo cáo", "Giữ câu hỏi và trạng thái"),
        (1076, "3. Kiểm chứng", "Mở đúng nguồn đã dùng"),
    ]:
        f.node(x, 220, 460, 160, t, b)
    f.arrow((524, 300), (563, 300))
    f.arrow((1030, 300), (1068, 300))
    f.node(
        64, 520, 460, 200, "Tải lỗi", "Giữ file đã chọn\nThử lại hoặc hủy", "#FFF6E8"
    )
    f.node(
        570,
        520,
        460,
        200,
        "AI lỗi / chậm",
        "Dừng, hỏi lại, sửa câu hỏi\nGiữ đúng timeline",
        "#FFF6E8",
    )
    f.node(
        1076,
        520,
        460,
        200,
        "Nguồn lỗi",
        "Giữ câu trả lời\nThử mở hoặc báo mất quyền",
        "#FFF6E8",
    )
    for x in [294, 800, 1306]:
        f.arrow((x, 382), (x, 510), "lỗi / chậm")
    f.save("flow")
    f = Figure("Kiến trúc thông tin", "Tên khu vực theo nhiệm vụ người dùng")
    f.node(
        64,
        210,
        430,
        530,
        "Dự án và tài liệu",
        "Dự án\nDanh sách file\nTìm kiếm\nSắp xếp hiển thị\nMở tài liệu",
        "#EDF1FF",
    )
    f.node(
        570,
        210,
        450,
        260,
        "Không gian đọc",
        "Nội dung tài liệu\nHội thoại theo file\nCitation / dữ liệu",
    )
    f.node(
        1090,
        210,
        446,
        260,
        "Khu vực tài khoản",
        "Đăng nhập / đăng ký\nProfile / cài đặt\nThiết bị và phiên",
    )
    f.node(
        570,
        540,
        966,
        200,
        "Panel và dialog theo ngữ cảnh",
        "Đổi tên, lưu trữ, khôi phục, sửa số và xem lịch sử. Không cần một route độc lập cho mọi endpoint.",
    )
    f.arrow((494, 330), (560, 330))
    f.save("information")
    f = Figure(
        "Trạng thái hỏi đáp bất đồng bộ",
        "Sơ đồ trạng thái, không đồng nghĩa token streaming",
    )
    for i, (t, b) in enumerate(
        [
            ("Draft", "Đang nhập"),
            ("Accepted", "Server đã nhận"),
            ("Queued", "Chờ worker"),
            ("Running", "Đang xử lý"),
            ("Completed", "Có kết quả"),
        ]
    ):
        x = 64 + i * 300
        f.node(x, 220, 272, 160, t, b, "#EDF1FF" if i == 3 else "white")
        if i < 4:
            f.arrow((x + 272, 300), (x + 297, 300))
    f.node(420, 550, 390, 170, "Cancelled", "Không publish kết quả trễ", "#FFF6E8")
    f.node(
        930, 550, 450, 170, "Failed / retry", "Giữ câu hỏi, lỗi có hành động", "#FDEEEB"
    )
    f.arrow((1100, 385), (620, 535))
    f.arrow((1170, 385), (1170, 535))
    f.save("states")
    f = Figure(
        "Màu sắc có vai trò cụ thể",
        "Token lấy từ reader hiện tại, không phải bộ nhận diện mới",
    )
    swatches = [
        ("Nền", "#F6F6F3"),
        ("Surface", "#FFFFFF"),
        ("Chữ", "#17181A"),
        ("Hành động", "#2F5BEA"),
        ("Cảnh báo", "#B45309"),
        ("Lỗi", "#B42318"),
    ]
    for i, (label, color) in enumerate(swatches):
        x = 64 + i * 248
        f.rect(x, 235, 220, 180, color)
        f.text(x, 445, label, 25, True)
        f.text(x, 487, color, 24, color=MUTED)
    f.node(
        64,
        605,
        1472,
        150,
        "Typography và tương tác",
        "UI 14–16 px; spacing 4/8/12/16/24/32; focus rõ; trạng thái luôn có chữ; giảm chuyển động khi người dùng yêu cầu.",
    )
    f.save("tokens")
    f = Figure(
        "Bố cục theo kích thước màn hình",
        "Giữ nội dung đọc được thay vì nén mọi panel cùng lúc",
    )
    f.rect(64, 205, 980, 530)
    f.rect(80, 225, 175, 490, "#EDF1FF")
    f.rect(275, 225, 450, 490)
    f.rect(745, 225, 278, 490, "#EDF1FF")
    f.text(92, 250, "Dự án", 25, True)
    f.text(310, 380, "Tài liệu", 35, True)
    f.text(790, 380, "Hỏi đáp", 28, True)
    f.rect(1160, 180, 310, 580)
    f.text(1190, 225, "Tài liệu   Hỏi đáp", 22, True)
    f.rect(1180, 285, 270, 380, "#EDF1FF")
    f.text(1220, 405, "Một nhiệm vụ\nmỗi lần", 26, True)
    f.text(64, 780, "Desktop: các vùng làm việc cạnh nhau", 23, color=MUTED)
    f.text(1130, 780, "Mobile: chuyển tab", 23, color=MUTED)
    f.save("layout")
    f = Figure(
        "Câu trả lời gắn với nguồn có phiên bản",
        "Một source envelope, selector phù hợp từng định dạng",
    )
    f.node(
        64,
        260,
        410,
        310,
        "Ý trả lời",
        "Doanh thu quý 2: 150\nNhấn “Xem nguồn”",
        "#EDF1FF",
    )
    f.node(
        560,
        220,
        470,
        410,
        "Source reference",
        "document version\nrepresentation\nsource region ID\nquote / selector\nrevision nếu có",
    )
    f.node(
        1110,
        220,
        426,
        410,
        "Vị trí cụ thể",
        "PDF: page + boxes\nWord: block / cell\nMD: dòng / heading\nXLSX: sheet + cell",
    )
    f.arrow((474, 410), (550, 410))
    f.arrow((1030, 410), (1100, 410))
    f.save("evidence")
    f = Figure(
        "Sửa số tạo lịch sử mới",
        "Dữ liệu gốc được giữ nguyên; câu trả lời dùng đúng input revision",
    )
    f.node(64, 230, 430, 220, "Dữ liệu gốc", "Raw value: 120\nKhông ghi đè")
    f.node(
        570, 230, 430, 220, "Evidence revision", "v1: 120\nv2: 150 + lý do", "#EDF1FF"
    )
    f.node(
        1080,
        230,
        456,
        220,
        "Answer revision",
        "Snapshot input v1 hoặc v2\nPhân biệt lịch sử và hiện tại",
    )
    f.arrow((494, 340), (560, 340))
    f.arrow((1000, 340), (1070, 340))
    f.node(
        180,
        580,
        1240,
        150,
        "Cổng công bố kết quả",
        "Chỉ publish khi owner, lease và input revision còn hợp lệ. Sửa dữ liệu trong lúc job chạy không được biến kết quả cũ thành kết quả mới.",
    )
    f.save("revision")
    f = Figure(
        "Kiến trúc hỗ trợ trải nghiệm tương tác",
        "Một backend codebase, API và worker là hai tiến trình",
    )
    f.node(64, 260, 360, 180, "React / Vite", "Reader, chat, cache UI", "#EDF1FF")
    f.node(540, 180, 400, 180, "FastAPI", "Auth, scope, nhận request")
    f.node(540, 530, 400, 180, "PostgreSQL", "Metadata, jobs, revisions")
    f.node(1070, 180, 466, 180, "Worker", "Đọc tài liệu, chạy tool, AI")
    f.node(1070, 530, 466, 180, "R2 và provider", "File/artifact; model theo config")
    f.arrow((424, 345), (530, 270), "HTTP")
    f.arrow((740, 365), (740, 520), "job")
    f.d.line([(940, 620), (1000, 620), (1000, 270)], fill=BLUE, width=4)
    f.svg.append(
        '<path d="M940 620 L1000 620 L1000 270" fill="none" stroke="#2F5BEA" stroke-width="4"/>'
    )
    f.arrow((1000, 270), (1060, 270))
    f.text(960, 410, "claim", 18, color=MUTED)
    f.arrow((1300, 365), (1300, 520))
    f.save("architecture")
    f = Figure(
        "Ranh giới lưu trữ và cache",
        "Local offline và profile cloud có mục đích khác nhau",
    )
    for x, t, b in [
        (
            64,
            "Browser",
            "Draft, metadata, bytes\nScope owner/version\nCache có giới hạn",
        ),
        (
            570,
            "PostgreSQL",
            "Owner, metadata, jobs\nEvidence/answer revisions\nPointer/hash artifact",
        ),
        (
            1076,
            "Cloudflare R2",
            "File gốc và artifact lớn\nPrivate bucket\nURL ký có thời hạn",
        ),
    ]:
        f.node(x, 220, 460, 370, t, b)
    f.node(
        64,
        660,
        1472,
        125,
        "Profile local demo",
        "JSON và tệp ở runtime/local-demo. Không có LLM, auth đa người dùng hay queue PostgreSQL trong profile offline.",
    )
    f.save("storage")
    f = Figure(
        "Đo từng chặng của một thao tác",
        "Các giá trị dưới đây là quan sát từ 2 log lỗi, không phải benchmark p95",
    )
    f.node(
        64,
        240,
        470,
        230,
        "API nhận câu hỏi",
        "11–15 giây\nNút thắt còn tồn tại",
        "#FFF6E8",
    )
    f.node(
        620,
        240,
        470,
        230,
        "Lời gọi model",
        "1,5–3,5 giây\nKhông phải toàn bộ thời gian",
        "#EDF1FF",
    )
    f.node(
        1176, 240, 360, 230, "UI cảm nhận", "Input → pending\nChưa có số đo đại diện"
    )
    f.node(
        64,
        590,
        1472,
        160,
        "Bộ đo đề xuất",
        "Ghi n, file size/pages, cold/warm cache; tách queue/provider/publish/paint. Usability đo success, thời gian tác vụ và SEQ với người dùng thật.",
    )
    f.save("metrics")
    f = Figure(
        "Bằng chứng kỹ thuật và khoảng trống đánh giá",
        "Snapshot 11/12/2026; không suy ra tỉ lệ hoàn thành tác vụ của người dùng",
    )
    for i, (n, t, b) in enumerate(
        [
            ("444", "Frontend test qua", "60 file kiểm thử"),
            ("880", "Backend test qua", "4 skip có lý do"),
            ("13", "Reference flow qua", "Build production qua"),
        ]
    ):
        x = 64 + i * 506
        f.rect(x, 220, 460, 310)
        f.text(x + 28, 250, n, 84, True, color=BLUE)
        f.text(x + 28, 365, t, 28, True)
        f.text(x + 28, 420, b, 24, color=MUTED)
    f.node(
        64,
        620,
        1472,
        145,
        "Chưa có kết quả usability",
        "SUS, SEQ, task success và thời gian tác vụ: chưa thu thập. Bộ biểu mẫu kèm theo dùng để đo thật, không điền sẵn điểm giả.",
    )
    f.save("results")
    f = Figure(
        "Định dạng gốc, nguồn thống nhất",
        "Reader khác nhau, cùng nguyên tắc định vị và kiểm chứng",
    )
    for i, (t, b) in enumerate(
        [
            ("PDF", "Trang, zoom, vùng nguồn"),
            ("Word", "Đoạn, bảng, page break"),
            ("Markdown", "Heading, list, code"),
            ("Excel", "Sheet, cell, format"),
        ]
    ):
        x = 64 + i * 376
        f.node(x, 230, 344, 310, t, b, "#EDF1FF" if i % 2 else "white")
    f.node(
        64,
        640,
        1472,
        140,
        "Không nhận tính năng chưa có",
        "Không sửa nguyên file Office, không chạy macro/công thức workbook, không ép mọi selector thành tọa độ PDF.",
    )
    f.save("formats")


def caption(figure):
    return (
        "Ảnh chụp app thật, profile local offline, tài liệu giả lập; không chứng minh AI/cloud."
        if figure.startswith("ui-")
        else "Sơ đồ do nhóm biên soạn từ code/thiết kế; persona và ngưỡng chưa đo được ghi rõ."
    )


CSS = """*{box-sizing:border-box}html{color-scheme:light}body{margin:0;font:16px/1.6 Arial,sans-serif;color:#17181a;background:#f6f6f3}a{color:#2148c9}button{font:inherit;cursor:pointer;border:1px solid #d3d8e4;background:white;border-radius:10px;padding:10px 16px;color:inherit}button:hover{background:#edf1ff}button:focus-visible,a:focus-visible{outline:3px solid #2f5bea;outline-offset:3px}button:disabled{opacity:.5;cursor:default}header.bar{display:flex;align-items:center;gap:20px;justify-content:space-between;padding:16px 4vw;border-bottom:1px solid #dde1ea;background:white;position:sticky;top:0;z-index:20}nav{display:flex;gap:20px}main{max-width:1200px;margin:auto;padding:36px 24px}h1,h2,h3{line-height:1.2;letter-spacing:-.025em}h1{font-size:44px}h2{font-size:30px}p{max-width:82ch}figure{margin:22px 0}figure img{display:block;width:100%;height:auto;border:1px solid #dde1ea;border-radius:10px}figcaption,.muted{font-size:13px;color:#59616e}.tag{font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:#2148c9;font-weight:bold}table{border-collapse:collapse;width:100%;font-size:14px;margin:18px 0}th,td{padding:12px;border:1px solid #dde1ea;text-align:left;vertical-align:top}th{background:#edf1ff}ul{padding-left:24px}.notice{border-left:4px solid #b45309;background:#fff6e8;padding:16px 20px}.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:24px}.card{background:white;border:1px solid #dde1ea;border-radius:18px;padding:28px;text-decoration:none;color:inherit}.card h2{font-size:28px}.card:hover{border-color:#2f5bea}.hero{padding:48px 0}.hero h1{font-size:62px;max-width:900px}.page{background:white;padding:42px 48px;margin:28px auto;max-width:900px;border:1px solid #dde1ea;border-radius:8px;page-break-after:always}.page h1{font-size:30px}.page-number{color:#59616e;font-size:12px}.table-wrap{overflow:auto}footer{padding:24px;color:#59616e;font-size:13px}pre{white-space:pre-wrap;background:#edf1ff;padding:16px;border-radius:12px}img{max-width:100%}@media(max-width:750px){nav{gap:12px}.cards{grid-template-columns:1fr}.hero h1{font-size:38px}.page{padding:24px 18px}header.bar{position:relative;flex-wrap:wrap}main{padding:20px 14px}}@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important;transition:none!important;animation:none!important}}@media print{header.bar,.no-print{display:none!important}body{background:white}.page{border:0;border-radius:0;margin:0;padding:0;max-width:none;break-after:page}.page:last-child{break-after:auto}@page{size:A4;margin:16mm}}
"""


def shell(title, body, rel="..", script=""):
    return (
        '<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'
        + esc(title)
        + "</title><style>"
        + CSS
        + '</style></head><body><header class="bar"><strong>SourceLens / HCI</strong><nav><a href="'
        + rel
        + '/index.html">Bộ bàn giao</a><a href="'
        + rel
        + '/pdf/index.html">Báo cáo</a><a href="'
        + rel
        + '/slide/index.html">Slide</a><a href="'
        + rel
        + '/demo/index.html">Demo</a></nav></header>'
        + body
        + script
        + "</body></html>"
    )


def html_table(headers, rows):
    return (
        '<div class="table-wrap"><table><thead><tr>'
        + "".join("<th>" + esc(str(v)) + "</th>" for v in headers)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>" + "".join("<td>" + esc(str(v)) + "</td>" for v in row) + "</tr>"
            for row in rows
        )
        + "</tbody></table></div>"
    )


def html_figure(name, base="images"):
    return f'<figure><img src="{base}/{name}.png" alt="{esc(name.replace("-"," "))}"><figcaption>{esc(caption(name))}</figcaption></figure>'


def create_report():
    md = ["# SourceLens: báo cáo HCI", "", f"Mã nguồn: {GITHUB}", "", TEAM_NOTE, ""]
    pages = []
    for i, p in enumerate(PAGES, 1):
        content = f'<article class="page" id="page-{i}"><div class="tag">Báo cáo bài tập lớn / {i:02}–24</div><h1>{esc(p["title"])}</h1>'
        md.extend([f'## Trang {i:02}. {p["title"]}', ""])
        for j, t in enumerate(p["body"]):
            content += "<p>" + esc(t) + "</p>"
            md.extend([t, ""])
            if p["table"] and (
                (i == 1 and j == 3) or (i != 1 and j == len(p["body"]) - 1)
            ):
                headers, rows = p["table"]
                content += html_table(headers, rows)
                md.extend(
                    [
                        "| " + " | ".join(headers) + " |",
                        "|" + "|".join("---" for _ in headers) + "|",
                        *["| " + " | ".join(row) + " |" for row in rows],
                        "",
                    ]
                )
        if p["figure"]:
            content += html_figure(p["figure"])
            md.extend([f'![{caption(p["figure"])}](images/{p["figure"]}.png)', ""])
        content += f'<div class="page-number">SourceLens · {i}/24 · github.com/congvn66/TTNM</div></article>'
        pages.append(content)
    body = (
        '<main><h1 class="no-print">Báo cáo 24 trang</h1><p class="notice no-print">Dùng bản PDF đã kiểm trang để nộp. HTML là nguồn có thể sửa; in lại từ trình duyệt có thể đổi số trang. Bảng 4 thành viên chia đều cần thay tên/MSSV.</p><p class="no-print"><a href="bao-cao-sourcelens.pdf">Mở bản PDF 24 trang</a> · <a href="gallery.html">Thư viện ảnh đầy đủ</a></p>'
        + "".join(pages)
        + "</main>"
    )
    write("pdf/index.html", shell("Báo cáo HCI SourceLens", body))
    write("pdf/noi-dung-bao-cao.md", "\n".join(md))
    c = canvas.Canvas(
        str(OUT / "pdf/bao-cao-sourcelens.pdf"), pagesize=(595.276, 841.89)
    )
    c.setTitle("SourceLens - Báo cáo bài tập lớn HCI")
    c.setAuthor("Nhóm SourceLens")
    normal = ParagraphStyle(
        "body",
        fontName="SL",
        fontSize=11,
        leading=16.4,
        textColor=HexColor(INK),
        spaceAfter=10,
    )
    title = ParagraphStyle(
        "title",
        fontName="SLBold",
        fontSize=21,
        leading=26,
        textColor=HexColor(INK),
        spaceAfter=15,
    )
    small = ParagraphStyle(
        "small", parent=normal, fontSize=8.1, leading=11.3, textColor=HexColor(MUTED)
    )
    bounds = []
    for i, p in enumerate(PAGES, 1):
        c.setFillColor(HexColor(BLUE))
        c.rect(0, 822, 595.276, 20, fill=1, stroke=0)
        c.setFont("SLBold", 8)
        c.setFillColor(HexColor(BLUE))
        c.drawString(43, 795, "SOURCELENS / TƯƠNG TÁC NGƯỜI MÁY")
        y = 767

        def para(text, style=normal):
            nonlocal y
            q = Paragraph(esc(text), style)
            _, h = q.wrap(509, y - 46)
            q.drawOn(c, 43, y - h)
            y -= h + style.spaceAfter

        para(p["title"], title)
        for j, t in enumerate(p["body"]):
            para(t)
            if p["table"] and (
                (i == 1 and j == 3) or (i != 1 and j == len(p["body"]) - 1)
            ):
                heads, rows = p["table"]
                n = len(heads)
                widths = [78, 370, 61] if i == 1 else [509 / n] * n
                data = [
                    [
                        Paragraph(
                            esc(str(v)),
                            ParagraphStyle(
                                "cell",
                                parent=small,
                                fontName="SLBold" if k == 0 else "SL",
                                textColor=HexColor(INK),
                            ),
                        )
                        for v in row
                    ]
                    for k, row in enumerate([heads, *rows])
                ]
                table = Table(data, colWidths=widths, hAlign="LEFT")
                table.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), HexColor("#EDF1FF")),
                            ("GRID", (0, 0), (-1, -1), 0.4, HexColor(LINE)),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("LEFTPADDING", (0, 0), (-1, -1), 7),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                            ("TOPPADDING", (0, 0), (-1, -1), 7),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                        ]
                    )
                )
                _, h = table.wrap(509, y)
                table.drawOn(c, 43, y - h)
                y -= h + 12
        if p["figure"]:
            path = OUT / f'pdf/images/{p["figure"]}.png'
            im = Image.open(path)
            ratio = im.height / im.width
            height = min(509 * ratio, y - 85)
            if height < 120:
                raise ValueError(f"Page {i}: insufficient illustration area {height}")
            width = height / ratio
            c.drawImage(str(path), 43 + (509 - width) / 2, y - height, width, height)
            y -= height + 8
            para(caption(p["figure"]), small)
        if y < 52:
            raise ValueError(f"Page {i} overflows: {y}")
        bounds.append({"page": i, "bottom_y": round(y, 1)})
        c.setStrokeColor(HexColor(LINE))
        c.line(43, 42, 552, 42)
        c.setFillColor(HexColor(MUTED))
        c.setFont("SL", 8)
        c.drawString(43, 27, "github.com/congvn66/TTNM")
        c.drawRightString(552, 27, f"{i} / 24")
        c.linkURL(GITHUB, (43, 20, 235, 37), relative=0)
        c.showPage()
    c.save()
    write("pdf/layout-check.json", json.dumps(bounds, indent=2))


SLIDE_CSS = """body{background:#101727;color:#f2f5fa}.bar{color:#17181a}.deck{max-width:1400px;padding:18px}.slide{display:none;aspect-ratio:16/9;background:#f6f6f3;color:#17181a;padding:40px 50px;position:relative;border-radius:12px;overflow:hidden}.slide.active{display:flex;flex-direction:column}.slide h1{font-size:38px;margin:8px 0 10px}.slide .subtitle{font-size:21px;color:#59616e;margin:0 0 20px}.slide figure{margin:0;min-height:0;flex:1;display:flex;flex-direction:column;align-items:center}.slide figure img{max-height:100%;object-fit:contain;border:0;border-radius:0;min-height:0}.slide figcaption{font-size:10px}.slide ul{font-size:24px;margin:10px 0 0}.slide li{margin:9px 0}.slide .teamlist{font-size:20px;line-height:1.5;list-style:none;padding:0}.slide .teamlist li{padding:14px;border-bottom:1px solid #d3d8e4}.slide footer{padding:8px 0 0;font-size:11px;display:flex;justify-content:space-between;gap:12px}.slide.cover{background:#142040;color:white}.slide.cover .subtitle{color:#d6dff8}.controls{display:flex;gap:12px;align-items:center;justify-content:center;margin:18px}.notes{display:none;background:#202d46;padding:20px;line-height:1.7}.notes.visible{display:block}.clock{font-variant-numeric:tabular-nums;min-width:80px}.slide small{color:inherit}.slide.cover figure img{border-radius:12px}.slide.split .exhibit{display:grid;grid-template-columns:2fr 1fr;gap:24px;min-height:0;flex:1}.slide.split .exhibit ul{font-size:21px}.slide.split figure img{max-height:410px}.slide:not(.split) figure img{max-height:420px}@media(max-width:800px){.slide{aspect-ratio:auto;min-height:70vh;padding:22px}.slide h1{font-size:28px}.slide ul{font-size:18px}.slide.split .exhibit{display:block}.slide figure img{max-height:45vh}.slide .teamlist{font-size:16px}.slide .subtitle{font-size:17px}.controls{flex-wrap:wrap}}@media print{body{background:white}.slide{display:flex;aspect-ratio:16/9;break-after:page;border-radius:0;height:180mm}.slide:last-child{break-after:auto}.controls,.notes{display:none!important}.deck{padding:0;max-width:none}@page{size:A4 landscape;margin:8mm}}
"""
SLIDE_CSS += "\n.slide.cover .tag{color:#b9c9ff}.slide.cover figcaption,.slide.cover footer{color:#cbd5e1}\n"

SLIDE_CSS += "\n@media screen and (min-width:801px){\nbody.deck-mode{height:100dvh;overflow:hidden;display:flex;flex-direction:column}\n.deck-mode>.bar{position:relative;flex:none;padding:10px 24px}\n.deck-mode .deck{flex:1;min-height:0;width:100%;padding:12px 24px;display:flex;align-items:center;justify-content:center}\n.deck-mode .slide{width:100%;height:100%;aspect-ratio:auto;max-width:1280px;padding:24px 36px}\n.deck-mode .slide h1{font-size:clamp(26px,2.7vw,38px);flex:none;margin:5px 0 8px}\n.deck-mode .slide .subtitle{font-size:19px;margin-bottom:12px;flex:none}\n.deck-mode .slide>figure{flex:1;min-height:0}\n.deck-mode .slide figure{display:grid;grid-template-rows:minmax(0,1fr) auto;min-height:0;height:100%;margin:0}\n.deck-mode .slide figure img{height:100%;width:100%;max-height:100%;object-fit:contain;border-radius:0}\n.deck-mode .slide.split .exhibit{grid-template-columns:minmax(0,2fr) minmax(0,1fr);align-items:center;min-height:0}\n.deck-mode .slide.split .exhibit ul{font-size:19px}\n.deck-mode .slide footer{flex:none;padding-top:7px}\n.deck-mode .controls{flex:none;gap:10px;margin:6px 12px}\n.deck-mode>.notes{flex:none;max-height:20vh;overflow:auto;padding:12px 24px}\n.deck-mode>footer{flex:none;padding:6px 24px;font-size:12px}\n.deck-mode .slide .teamlist{font-size:18px;margin:0}\n.deck-mode .slide .teamlist li{padding:8px 12px}\n}\n"

SLIDE_CSS += "\n.deck-mode .controls button{color:#17181a;background:#ffffff}.deck-mode .controls button:disabled{color:#59616e;opacity:.65}.deck-mode>footer{color:#b9c5df}\n"

SLIDE_JS = """<script>
const slides=[...document.querySelectorAll('.slide')];let current=Math.max(0,Math.min(slides.length-1,Number(location.hash.slice(1)||1)-1));let elapsed=0,running=false;
function show(n){current=Math.max(0,Math.min(slides.length-1,n));slides.forEach((s,i)=>s.classList.toggle('active',i===current));document.getElementById('counter').textContent=`${current+1} / ${slides.length}`;document.getElementById('notes').textContent=slides[current].dataset.notes;history.replaceState(null,'','#'+(current+1));document.getElementById('prev').disabled=current===0;document.getElementById('next').disabled=current===slides.length-1;}
document.getElementById('prev').onclick=()=>show(current-1);document.getElementById('next').onclick=()=>show(current+1);document.getElementById('note-toggle').onclick=()=>document.getElementById('notes').classList.toggle('visible');document.getElementById('timer').onclick=()=>{running=!running;document.getElementById('timer').textContent=running?'Tạm dừng giờ':'Bắt đầu giờ';};
document.addEventListener('keydown',e=>{if(/INPUT|TEXTAREA|SELECT/.test(e.target.tagName))return;if(['ArrowRight','PageDown',' '].includes(e.key)){e.preventDefault();show(current+1)}if(['ArrowLeft','PageUp'].includes(e.key)){e.preventDefault();show(current-1)}if(e.key==='Home')show(0);if(e.key==='End')show(slides.length-1);if(e.key.toLowerCase()==='n')document.getElementById('note-toggle').click();if(e.key.toLowerCase()==='f'){if(document.fullscreenElement)document.exitFullscreen();else document.documentElement.requestFullscreen?.();}});
setInterval(()=>{if(running){elapsed++;document.getElementById('clock').textContent=`${String(Math.floor(elapsed/60)).padStart(2,'0')}:${String(elapsed%60).padStart(2,'0')}`;if(elapsed>=600)document.getElementById('clock').style.color='#ffb1a8';}},1000);show(current);
</script>"""


def create_slides():
    body = '<main class="deck">'
    notes = [
        "# Kịch bản thuyết trình",
        "",
        f"Tổng thời gian dự kiến: {sum(s[1] for s in SLIDES)} giây (8 phút 50 giây). Dành phần còn lại cho chuyển cảnh; Q&A ngoài khung 10 phút.",
        "",
    ]
    for i, (title, seconds, sub, figure, bullets, note) in enumerate(SLIDES, 1):
        attrs = "cover" if i == 1 else ("split" if figure and bullets else "")
        body += f'<section class="slide {attrs}" id="s{i}" data-notes="{esc(note,quote=True)}"><div class="tag">SourceLens / HCI</div><h1>{esc(title)}</h1><p class="subtitle">{esc(sub)}</p>'
        exhibit = html_figure(figure, "../pdf/images") if figure else ""
        if bullets:
            exhibit += (
                '<ul class="'
                + ("teamlist" if i == 2 else "")
                + '">'
                + "".join("<li>" + esc(t) + "</li>" for t in bullets)
                + "</ul>"
            )
        body += (
            '<div class="exhibit">' + exhibit + "</div>"
            if attrs == "split"
            else exhibit
        )
        if i == 2:
            body += '<p class="muted">' + esc(TEAM_NOTE) + "</p>"
        body += f"<footer><span>github.com/congvn66/TTNM</span><span>{seconds} giây dự kiến</span><span>{i}/14</span></footer></section>"
        notes.extend(
            [
                f"## {i:02}. {title} ({seconds} giây)",
                sub,
                "",
                note,
                "",
                "Nguồn: code và docs tại commit db8bde5; snapshot kiểm thử 11/12/2026. Các nguyên tắc HCI: xem SOURCES.md.",
                "",
            ]
        )
    body += '</main><div class="controls"><button id="prev">Trước</button><output id="counter" aria-live="polite"></output><button id="next">Tiếp</button><button id="note-toggle">Ghi chú (N)</button><button id="timer">Bắt đầu giờ</button><output id="clock" class="clock">00:00</output></div><aside class="notes" id="notes" aria-label="Ghi chú người trình bày"></aside><footer>Phím ←/→ để chuyển slide, N ghi chú, F toàn màn hình. Deck dùng ngoại tuyến, không cần CDN.</footer>'
    write(
        "slide/index.html",
        shell("SourceLens / slide thuyết trình", body, script=SLIDE_JS)
        .replace("<body>", '<body class="deck-mode">')
        .replace("</style>", "\n" + SLIDE_CSS + "</style>"),
    )
    write("slide/speaker-notes.md", "\n".join(notes))
    write(
        "slide/outline.md",
        "# Dàn ý 14 slide\n\n"
        + "\n".join(
            f'{i}. **{s[0]}** — {s[1]} giây. Hình: `{s[3] or "bảng phân công"}`.'
            for i, s in enumerate(SLIDES, 1)
        ),
    )
    # A portable slide PDF is a companion to the HTML, not a PPTX.
    c = canvas.Canvas(str(OUT / "slide/slide-sourcelens.pdf"), pagesize=(960, 540))
    c.setTitle("SourceLens - HCI presentation")
    for i, (title, seconds, sub, figure, bullets, note) in enumerate(SLIDES, 1):
        c.setFillColor(HexColor(BG))
        c.rect(0, 0, 960, 540, fill=1, stroke=0)
        c.setFillColor(HexColor(BLUE))
        c.setFont("SLBold", 10)
        c.drawString(38, 508, "SOURCELENS / HCI")
        font_size = 25
        while pdfmetrics.stringWidth(title, "SLBold", font_size) > 884:
            font_size -= 0.5
        c.setFillColor(HexColor(INK))
        c.setFont("SLBold", font_size)
        c.drawString(38, 466, title)
        c.setFont("SL", 14)
        c.setFillColor(HexColor(MUTED))
        c.drawString(38, 437, sub)
        if figure:
            im = Image.open(OUT / f"pdf/images/{figure}.png")
            w = 610 if bullets else 860
            h = min(w * im.height / im.width, 345)
            w = h * im.width / im.height
            c.drawImage(
                str(OUT / f"pdf/images/{figure}.png"),
                38 if bullets else (960 - w) / 2,
                78,
                w,
                h,
            )
        if bullets:
            x = 685 if figure else 48
            y = 393
            w = 235 if figure else 854
            for t in bullets:
                q = Paragraph(
                    esc(t),
                    ParagraphStyle(
                        "bullet",
                        fontName="SL",
                        fontSize=13.5 if figure else 18,
                        leading=20 if figure else 26,
                        textColor=HexColor(INK),
                    ),
                )
                _, h = q.wrap(w, 350)
                q.drawOn(c, x, y - h)
                y -= h + 18
            if i == 2:
                q = Paragraph(
                    esc(TEAM_NOTE),
                    ParagraphStyle("note", fontName="SL", fontSize=9, leading=13),
                )
                _, h = q.wrap(850, 80)
                q.drawOn(c, 48, 65 - h)
        c.setFillColor(HexColor(MUTED))
        c.setFont("SL", 8)
        c.drawString(38, 23, GITHUB)
        c.drawRightString(922, 23, f"{i} / 14")
        c.linkURL(GITHUB, (38, 17, 300, 35))
        c.showPage()
    c.save()


def create_demo():
    # This HTML intentionally announces itself as a simulation, never as a live AI transcript.
    stages = [
        (
            "Chọn tài liệu",
            "Chọn báo cáo trong dự án. Nội dung bên trái và chat bên phải giữ cùng ngữ cảnh.",
        ),
        (
            "Đặt câu hỏi",
            "Doanh thu quý 2 là bao nhiêu? Câu hỏi phải được giữ trong timeline ngay sau Enter.",
        ),
        (
            "Đang trả lời",
            "Mô phỏng chờ có thể dừng. Không gọi API/provider trong trang này.",
        ),
        (
            "Đã có câu trả lời",
            "Theo bộ dữ liệu minh họa: doanh thu quý 2 là 150 triệu đồng. Hãy mở nguồn để kiểm chứng.",
        ),
        (
            "Xem nguồn",
            "Đánh dấu ô Quý 2: 150, đơn vị triệu đồng. Đây là số giả lập, không phải báo cáo thật.",
        ),
        (
            "Lỗi và thử lại",
            "Mô phỏng timeout: giữ câu hỏi, cho thử lại hoặc sửa. Không reset cuộc trò chuyện.",
        ),
    ]
    body = """<main><div class="tag">Bản mô phỏng tương tác HCI</div><h1>Đọc, hỏi và kiểm tra nguồn</h1><p class="notice">Trang này dùng dữ liệu giả lập và trạng thái được lập trình sẵn để diễn giải thiết kế. Không kết nối AI, PostgreSQL hay R2. Khi quay video sản phẩm thật, dùng app và ghi rõ profile thực chạy.</p><div class="demo-shell"><aside><h3>Dự án minh họa</h3><button class="file active">Báo cáo 2026.pdf</button><p class="muted">Một file, một ngữ cảnh hỏi đáp</p><h3>Cảnh trình diễn</h3><div id="steps"></div></aside><section class="paper"><div class="tag">Tài liệu giả lập</div><h2>Kết quả kinh doanh</h2><p>Đơn vị: triệu đồng</p><table><thead><tr><th>Chỉ tiêu</th><th>Quý 1</th><th>Quý 2</th></tr></thead><tbody><tr><td>Doanh thu</td><td>120</td><td id="source-cell">150</td></tr><tr><td>Lợi nhuận</td><td>30</td><td>42</td></tr></tbody></table><p class="muted">Không dùng các số này làm kết quả đánh giá hệ thống.</p><p id="source-note" role="status"></p></section><section class="chat"><h3>Hỏi tài liệu</h3><div id="chat" aria-live="polite"></div><form id="ask"><label for="question">Câu hỏi minh họa</label><textarea id="question" rows="3">Doanh thu quý 2 là bao nhiêu?</textarea><button id="send" type="submit">Gửi mô phỏng</button><button id="stop" type="button" hidden>Dừng</button></form></section></div><div class="controls"><button id="reset">Bắt đầu lại</button><button id="play">Chạy các cảnh</button><button id="next">Cảnh tiếp</button></div><h2>Kịch bản quay video thật</h2>"""
    body += (
        html_table(
            ["Thời gian", "Mục tiêu", "Thao tác trên app"],
            [[s[0], s[1], s[2]] for s in SHOTS],
        )
        + "</main>"
    )
    data = json.dumps(stages, ensure_ascii=False)
    script = """<script>const stages=STAGES;let step=0,timer=null;const chat=document.getElementById('chat'),cell=document.getElementById('source-cell'),question=document.getElementById('question');function cancelTimer(){clearTimeout(timer);timer=null;document.getElementById('play').textContent='Chạy các cảnh'}function show(n){step=Math.max(0,Math.min(stages.length-1,n));document.querySelectorAll('[data-step]').forEach((b,i)=>b.setAttribute('aria-current',i===step?'step':'false'));cell.classList.toggle('highlight',step===4);document.getElementById('source-note').textContent=step===4?'Ô nguồn đang chọn: Quý 2, doanh thu, 150 triệu đồng.':'';chat.replaceChildren();const h=document.createElement('h3');h.textContent=stages[step][0];chat.append(h);const p=document.createElement('p');p.textContent=stages[step][1];chat.append(p);if(step>=3){const b=document.createElement('button');b.textContent=step===5?'Thử lại':'Xem nguồn';b.onclick=()=>{cancelTimer();show(step===5?2:4)};chat.append(b)}document.getElementById('stop').hidden=step!==2;document.getElementById('send').disabled=step===2;document.getElementById('next').disabled=step===stages.length-1;}stages.forEach((s,i)=>{const b=document.createElement('button');b.dataset.step=i;b.textContent=(i+1)+'. '+s[0];b.onclick=()=>{cancelTimer();show(i)};document.getElementById('steps').append(b)});document.getElementById('ask').onsubmit=e=>{e.preventDefault();cancelTimer();if(question.value.trim().toLocaleLowerCase('vi')!=='doanh thu quý 2 là bao nhiêu?'){show(1);const note=document.createElement('p');note.textContent='Mô phỏng chỉ có câu hỏi mẫu đã chuẩn bị. Mở app thật để hỏi nội dung khác.';chat.append(note);return}show(2);timer=setTimeout(()=>{timer=null;show(3)},1800)};question.onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();document.getElementById('ask').requestSubmit()}};document.getElementById('stop').onclick=()=>{cancelTimer();show(1);const p=document.createElement('p');p.textContent='Đã dừng mô phỏng. Câu hỏi còn nguyên để sửa hoặc gửi lại.';chat.append(p)};document.getElementById('next').onclick=()=>{cancelTimer();show(step+1)};document.getElementById('reset').onclick=()=>{cancelTimer();show(0)};document.getElementById('play').onclick=()=>{if(timer){cancelTimer();return}show(0);document.getElementById('play').textContent='Dừng chạy cảnh';function tick(){if(step>=stages.length-1){cancelTimer();return}show(step+1);timer=setTimeout(tick,3500)}timer=setTimeout(tick,3500)};show(0);</script>""".replace(
        "STAGES", data
    )
    style = """.demo-shell{display:grid;grid-template-columns:220px minmax(0,1.2fr) minmax(0,1fr);gap:18px;background:#e9e8e4;padding:18px;border:1px solid #dde1ea;border-radius:16px}.demo-shell>aside,.paper,.chat{background:white;border-radius:12px;padding:22px}.demo-shell aside button{width:100%;margin:7px 0;text-align:left}.demo-shell aside [aria-current="step"]{background:#edf1ff;border-color:#2f5bea}.paper h2{font-size:26px}.paper .highlight{outline:3px solid #b45309;background:#fff2c4}.chat textarea{display:block;width:100%;font:inherit;border:1px solid #d3d8e4;border-radius:9px;padding:10px;margin:10px 0}.chat #chat{min-height:230px}.chat label{font-weight:bold}.chat button{margin:6px 3px}@media(max-width:950px){.demo-shell{grid-template-columns:1fr}.demo-shell>aside{display:none}}
"""
    write(
        "demo/index.html",
        shell("SourceLens / mô phỏng và kịch bản demo", body, script=script).replace(
            "</style>", style + "</style>"
        ),
    )
    storyboard = [
        "# Kịch bản video demo 3 phút",
        "",
        "Đây là kịch bản quay, không phải video đã ghi. Trang HTML là mô phỏng HCI có nhãn. App thật và mockup phải được phân biệt trong bản quay.",
        "",
    ]
    for s in SHOTS:
        storyboard.extend(
            [f"## {s[0]} — {s[1]}", f"**Thao tác:** {s[2]}", f"**Lời dẫn:** {s[3]}", ""]
        )
    write("demo/storyboard.md", "\n".join(storyboard))
    write(
        "demo/voiceover.md",
        "# Lời dẫn theo cảnh\n\n" + "\n\n".join(s[0] + "\n\n" + s[3] for s in SHOTS),
    )


def create_samples():
    from docx import Document
    from openpyxl import Workbook

    c = canvas.Canvas(str(OUT / "demo/files/bao-cao-hci.pdf"))
    c.setFont("SLBold", 22)
    c.drawString(55, 770, "Báo cáo minh họa HCI 2026")
    c.setFont("SL", 12)
    c.drawString(
        55, 730, "DỮ LIỆU GIẢ LẬP — dùng để kiểm thử, không phải báo cáo thực tế."
    )
    rows = [
        ["Chỉ tiêu", "Quý 1", "Quý 2"],
        ["Doanh thu", "120", "150"],
        ["Lợi nhuận", "30", "42"],
    ]
    for r, row in enumerate(rows):
        for col, value in enumerate(row):
            c.rect(55 + col * 160, 650 - r * 40, 160, 40)
            c.drawString(65 + col * 160, 665 - r * 40, value)
    c.drawString(55, 525, "Đơn vị: triệu đồng. Không suy ra nguyên nhân tăng trưởng.")
    c.save()
    d = Document()
    d.add_heading("Báo cáo minh họa HCI 2026", 0)
    d.add_paragraph(
        "Dữ liệu giả lập để kiểm thử định dạng và căn cứ. Đơn vị: triệu đồng."
    )
    t = d.add_table(rows=0, cols=3)
    t.style = "Light Shading Accent 1"
    for row in rows:
        for cell, value in zip(t.add_row().cells, row):
            cell.text = value
    d.add_paragraph("Doanh thu quý 2 được ghi là 150 triệu đồng.")
    d.add_page_break()
    d.add_heading("Ghi chú", 1)
    d.add_paragraph("Trang 2 để kiểm tra ngắt trang tường minh.")
    d.save(OUT / "demo/files/bao-cao-hci.docx")
    write(
        "demo/files/bao-cao-hci.md",
        "# Báo cáo minh họa HCI 2026\n\nDữ liệu giả lập. Đơn vị: triệu đồng.\n\n| Chỉ tiêu | Quý 1 | Quý 2 |\n|---|---:|---:|\n| Doanh thu | 120 | 150 |\n| Lợi nhuận | 30 | 42 |\n\n## Ghi chú\n\n- Doanh thu quý 2: **150 triệu đồng**.\n- Chưa có dữ liệu về nguyên nhân tăng trưởng.\n\n```text\nNguồn minh họa, không phải dữ liệu thật.\n```\n",
    )
    w = Workbook()
    s = w.active
    s.title = "Kết quả"
    s.append(["Báo cáo minh họa HCI"])
    s.merge_cells("A1:C1")
    s.append(["Đơn vị: triệu đồng"])
    for row in rows:
        s.append(row)
    from openpyxl.styles import Font, PatternFill, Alignment

    for cell in s[3]:
        cell.fill = PatternFill("solid", fgColor="2F5BEA")
        cell.font = Font(color="FFFFFF", bold=True)
    s.column_dimensions["A"].width = 30
    for col in ["B", "C"]:
        s.column_dimensions[col].width = 18
    for row in s.iter_rows(min_row=4, max_row=5, min_col=2, max_col=3):
        for cell in row:
            cell.value = int(cell.value)
            cell.number_format = "#,##0.00"
    s.freeze_panes = "B4"
    s.sheet_view.showGridLines = True
    w.save(OUT / "demo/files/bao-cao-hci.xlsx")


def supporting_files():
    write(
        "team.json",
        json.dumps(
            {
                "allocation": "4 thành viên, chia đều theo yêu cầu",
                "note": TEAM_NOTE,
                "members": TEAM,
            },
            ensure_ascii=False,
            indent=2,
        ),
    )
    write(
        "SOURCES.md",
        "# Nguồn nội dung và hình ảnh\n\nNgày đối chiếu: 12/12/2026. Nội dung sản phẩm bám commit db8bde5. Snapshot test: 11/12/2026.\n\n"
        + "\n".join(f"- [{label}]({url})" for label, url in SOURCES)
        + "\n\n## Nguồn nội bộ\n\n- `design.md`: scene, token, responsive và acceptance.\n- `docs/PLAN/29-flat-projects-and-native-readers.md`: dự án phẳng và reader native.\n- `docs/PLAN/31-reader-and-prompt-regression-review.md`: test/latency/quality và giới hạn.\n- `docs/processing-flows.md`, `docs/storage-and-data-runtime.md`: giao tiếp và dữ liệu.\n\n## Hình ảnh\n\nPNG sơ đồ được tự dựng từ thiết kế và có SVG nguồn để chỉnh sửa. Persona là giả định. Ảnh `ui-*.png` chụp ứng dụng thực bằng Chrome, profile local không key, tài liệu công khai giả lập. Không dùng ảnh cá nhân, credential hoặc nội dung tài liệu riêng. Có thể thấy biểu tượng extension ngoài app ở mép ảnh.\n",
    )
    write(
        "pdf/outline.md",
        "# Phân bổ 24 trang\n\nTrang đầu đã chứa bảng 4 thành viên và GitHub. Toàn bộ PDF, gồm tài liệu tham khảo, nằm trong 24 trang.\n\n"
        + "\n".join(f'{i:02}. {p["title"]}' for i, p in enumerate(PAGES, 1)),
    )
    write(
        "pdf/design-tokens.md",
        "# Token và cơ sở HCI\n\n"
        + PAGES[10]["body"][0]
        + "\n\n"
        + PAGES[10]["body"][1]
        + "\n\n"
        + PAGES[10]["body"][3]
        + "\n\n"
        + "\n".join(f"- [{a}]({b})" for a, b in SOURCES[2:6]),
    )
    write(
        "pdf/task-contributions.md",
        "# Phân công 4 thành viên\n\n"
        + TEAM_NOTE
        + "\n\n"
        + "\n\n".join(
            f'## {m["name"]}: {m["share"]}%\n\n{m["work"]}.\n\nMinh chứng khi xác nhận đóng góp thực tế: PR/commit, tài liệu thiết kế, testcase và khả năng giải thích luồng tại Q&A.'
            for m in TEAM
        ),
    )
    protocol = """# Protocol đánh giá HCI (chưa có kết quả người dùng)

Mời 6–8 người đúng bối cảnh, 20–30 phút/buổi. Xin phép ghi màn hình, không thu tài liệu cá nhân. Dùng bốn file giả lập trong `demo/files`. Mỗi người làm 5 tác vụ, đổi thứ tự file/task giữa người tham gia để giảm hiệu ứng học. Dùng mã P01…P08; không cần ghi tên thật.

| Task | Câu giao việc không gợi thao tác | Điều kiện thành công |
|---|---|---|
| T1 | Mở báo cáo minh họa và tìm doanh thu quý 2 | Đúng file, thấy 150 và đơn vị triệu đồng |
| T2 | Hỏi câu đó và kiểm tra căn cứ | Xác nhận đúng hàng/cột, không chỉ đọc câu trả lời |
| T3 | Đổi sang file khác rồi quay lại | Giữ đúng trang/range và draft, không nhầm file |
| T4 | Tác vụ báo lỗi, tiếp tục hoàn thành việc | Tìm được retry/sửa/dừng và không mất câu hỏi |
| T5 | Kiểm tra số sửa và lịch sử (nếu profile hỗ trợ) | Phân biệt bản gốc, revision mới và câu trả lời stale |

Trước buổi: pilot 1 người, chốt browser, resolution, profile, model và file hash. Local offline không dùng để đo chất lượng LLM hoặc auth cloud. Câu hỏi native có thể không trả lời khi không có provider; ghi failed/unsupported, không giả lập thành completed.

Ghi task success 1/0, số lần trợ giúp, thời gian tác vụ, lỗi/click thừa, SEQ sau mỗi task (1 rất khó, 7 rất dễ). Task thành công không trợ giúp / số task hợp lệ là tỉ lệ chính; báo riêng assisted success. Không bỏ lượt failed khỏi mẫu số mà không nêu quy tắc.

Thời gian: từ lúc đọc xong đề bài tới khi người tham gia xác nhận kết quả đúng. Ghi timeout định trước, tách censored task. Báo median và min/max với mẫu nhỏ; chỉ nêu p95 khi có đủ lượt kỹ thuật và n rõ. Không suy luận thống kê hoặc tổng quát hóa dân số từ 6–8 người.

Hỏi sau buổi: Bạn tin câu trả lời vì đâu? Trạng thái nào khó hiểu? Bạn có biết cách dừng hoặc mở đúng nguồn không? Ghi vấn đề, mức nghiêm trọng 0–4, tần suất và đề xuất sửa.

Nếu dùng SUS, dùng bộ 10 câu chuẩn đã dẫn nguồn riêng, thang 1–5. Với mỗi người: tổng (điểm câu lẻ−1) và (5−điểm câu chẵn), nhân 2,5. Thiếu câu thì không tự điền điểm trung bình. Điểm 0–100 không phải phần trăm. Bộ này chưa chứa kết quả SUS, không tự ghi 80/100 vào báo cáo.
"""
    write("pdf/evaluation/protocol.md", protocol)
    with (OUT / "pdf/evaluation/usability-results.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as file:
        writer = csv.writer(file)
        writer.writerow(
            [
                "participant",
                "task",
                "profile",
                "success_0_1",
                "assisted_0_1",
                "seconds",
                "errors",
                "seq_1_7",
                "notes",
            ]
        )
        for person in range(1, 9):
            for task in range(1, 6):
                writer.writerow(
                    [
                        f"P{person:02}",
                        f"T{task}",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "",
                        "CHUA_THU_THAP",
                    ]
                )
    write(
        "pdf/evaluation/metrics.md",
        """# Metric: định nghĩa, mục tiêu và kết quả

| Metric | Mục tiêu thiết kế / cách đo | Kết quả hiện có |
|---|---|---|
| Input→pending paint | ≤100 ms, performance marks + rAF | Chưa có mẫu đại diện |
| File switch warm | Đề xuất p95 ≤1 giây, cố định file size/cache | Chưa xác nhận đạt |
| Click nguồn→visible | Đề xuất p95 ≤1 giây khi nguồn cached | Chưa xác nhận đạt |
| Submit→202 | Đề xuất p95 ≤1 giây, trace API | 2 log cũ khoảng 11–15 s, chưa đạt |
| Model call | Ghi riêng timeout/retry và n | 2 call gốc khoảng 1,5–3,5 s |
| Task success | Không trợ giúp / tổng task hợp lệ | Chưa có người tham gia |
| SEQ | Câu hỏi độ dễ sau task, 1–7 | Chưa thu thập |
| SUS | Thang 10 câu chuẩn, điểm 0–100 | Chưa thu thập |

Các mốc 0,1/1/10 giây của Nielsen mô tả cảm nhận tương tác, không là SLA AI bắt buộc. Mục tiêu p95 trong bảng do nhóm đề xuất. Không lấy test mock để điền vào cột kết quả thực.
""",
    )
    write(
        "slide/qa.md",
        """# Chuẩn bị hỏi đáp cho mọi thành viên

1. Vì sao chia tài liệu và chat cạnh nhau? Giảm chuyển ngữ cảnh, nhưng tablet/mobile cần đổi layout để không nén chữ.
2. Queue khác realtime như thế nào? Queue tách công việc dài khỏi request, status cập nhật UI; không chứng minh token streaming hay model nhanh hơn.
3. Citation đúng chuỗi đã đủ chưa? Chưa: còn nhãn, đơn vị, kỳ, phạm vi so sánh và semantic.
4. Cache có làm lộ dữ liệu không? Phải scope owner/version, có giới hạn, clear khi logout/deny; cache không thay kiểm quyền server.
5. Vì sao PostgreSQL và R2? Metadata/revision/job cần transaction; file lớn/artifact ở object storage. Cache backend là bản xử lý có thể bỏ.
6. Sửa số có đổi bản gốc không? Không. Tạo revision trong chat và đánh dấu câu trả lời liên quan cần cập nhật.
7. Có user study chưa? Chưa có số liệu người dùng, mới có protocol. Phân biệt unit/contract/UI tests với usability.
8. Thiếu provider key thì sao? Profile offline vẫn thử reader/lifecycle cục bộ; không có LLM thật, native QA/auth/cloud không tương đương profile đầy đủ.
9. Docling và DePlot làm gì? Đọc văn bản/bảng/vị trí và đọc biểu đồ theo backend đã chọn. Không phải tất cả câu đều gọi mọi tool.
10. Giới hạn lớn nhất? Độ trễ tiếp nhận câu hỏi và diễn giải bố cục đa cột, chưa hoàn tất native calculator/answer artifact v2.

Mỗi thành viên cần chạy ít nhất một luồng end-to-end và giải thích lỗi/cách phục hồi, không chỉ trình bày phần được phân công.
""",
    )
    write(
        "demo/recording-checklist.md",
        """# Preflight và quay video thật

- Độ dài đích 3 phút; 1920×1080 nếu máy hỗ trợ, cỡ chữ dễ đọc; 30 fps đủ cho UI.
- Đóng thông báo, không quay tab cá nhân/terminal có key. Có thể dùng OBS hoặc công cụ quay sẵn trên máy, không cần tải lên dịch vụ bên ngoài.
- Chọn profile trước: local offline hoặc cloud có API/worker/provider. Ghi profile trong opening/caption.
- Làm thử toàn bộ shot một lần. Chỉ quay tính năng sửa số/tính lại nếu tự kiểm API/readback đúng trên sample, nếu không dùng sơ đồ có nhãn “thiết kế”.
- Chỉ dùng file giả lập kèm theo hoặc file đã được cho phép. Không lấy tài liệu riêng làm hình minh họa trong repo.
- Với AI thật: preflight một câu có đáp án chuẩn, một câu thiếu dữ liệu và một retry/cancel. Không che lỗi model bằng đoạn video mô phỏng mà vẫn gọi live.
- Không tăng tốc cảnh chờ để quảng cáo latency. Nếu cắt chờ, ghi rõ “đã rút ngắn thời gian chờ”.
- Quay cảnh nguồn đủ lâu để thấy nhãn/kỳ/đơn vị. Cursor di chuyển có mục đích; không lia nhanh qua menu.
- Âm thanh rõ, lời dẫn khớp thao tác, phụ đề không che giá trị hoặc nút. Không cần nhạc nền.
- Kết thúc có GitHub đọc được và cách chạy trong README. Chưa có bản ghi MP4 trong bộ này: HTML là mô phỏng/kịch bản để chuẩn bị quay.
""",
    )
    write(
        "demo/test-cases.md",
        """# Đáp án chuẩn và giới hạn demo

Dataset giả lập của bộ nộp: doanh thu Q1=120, Q2=150 triệu đồng; lợi nhuận Q1=30, Q2=42. Các file PDF, DOCX, MD, XLSX giữ cùng ý nghĩa. Không dùng sample “Hương Lúa” để đối chiếu các số này vì sample đó là dữ liệu khác.

1. Tra cứu doanh thu quý 2: 150 triệu đồng, đúng hàng Doanh thu/cột Quý 2.
2. Tra cứu lợi nhuận quý 1: 30 triệu đồng.
3. Nguyên nhân tăng trưởng: nguồn chưa nêu, không suy đoán.
4. Lợi nhuận quý 3: không có dữ liệu.
5. Tổng/chênh lệch cần code calculator, không để LLM tự nhẩm. Native multi-step hiện chưa hoàn tất, không nhận là test passed.
6. Offline không có provider: câu trả lời retrieval/unsupported là đúng giới hạn, không được trình bày như AI thật.

Ảnh UI chụp từ app với sample công khai “Hương Lúa”, đã ghi nhãn offline. Ảnh mô phỏng mới dùng bộ số 120/150; không trộn hai dataset trong cùng khẳng định kết quả.
""",
    )
    write("demo/setup.md", SETUP)
    write(
        "requirements.txt",
        "reportlab>=4.2,<5\nPillow>=10,<13\nPyMuPDF>=1.24,<3\npython-docx>=1.1,<2\nopenpyxl>=3.1,<4\n",
    )
    write("README.md", README)
    body = (
        '<main><div class="hero"><div class="tag">Bài tập lớn / Tương tác người máy</div><h1>SourceLens: bộ nội dung để báo cáo và trình diễn</h1><p>Báo cáo, slide và kịch bản demo cùng một câu chuyện: người dùng hỏi, hiểu trạng thái xử lý và mở được căn cứ để kiểm tra.</p></div><div class="cards">'
        + "".join(
            f'<a class="card" href="{folder}/index.html"><div class="tag">{tag}</div><h2>{title}</h2><p>{desc}</p></a>'
            for folder, tag, title, desc in [
                (
                    "pdf",
                    "01 / 24 trang",
                    "Báo cáo",
                    "Nội dung HCI, thiết kế, kiến trúc, đánh giá và PDF có thể nộp sau rà soát.",
                ),
                (
                    "slide",
                    "02 / 8 phút 50 giây",
                    "Thuyết trình",
                    "14 slide, chuyển bằng phím, có timer, ghi chú và bộ hỏi đáp.",
                ),
                (
                    "demo",
                    "03 / 3 phút",
                    "Demo tương tác",
                    "Mô phỏng có nhãn, storyboard, lời dẫn, file mẫu và checklist quay thật.",
                ),
            ]
        )
        + "</div><h2>Bằng chứng và tính trung thực</h2><p>4 thành viên, mỗi người phân bổ 25%. Persona là giả định. Kiểm thử code snapshot 11/12 được ghi riêng với usability chưa thu thập. Những tính năng backlog không được đưa thành kết quả đã đạt.</p>"
        + html_figure("ui-workspace", "pdf/images")
        + '<p><a href="'
        + GITHUB
        + '">Mã nguồn GitHub và README</a> · <a href="pdf/bao-cao-sourcelens.pdf">Mở PDF 24 trang</a> · <a href="slide/slide-sourcelens.pdf">Slide PDF dự phòng</a></p></main>'
    )
    write("index.html", shell("SourceLens / bộ bàn giao HCI", body, rel="."))


SETUP = """# Chạy và kiểm thử: chọn đúng profile

## A. Local không key, không database cloud

Cài Python 3.12 và Node theo engine trong `apps/web/package-lock.json`. Từ root repo:

```powershell
py -3.12 -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install -e ".[dev,postgres,object-storage]"
npm.cmd ci --prefix apps/web
```

API hiện có router import thư viện DB/cloud nên nhóm postgres và object-storage vẫn cần cài. Cài thư viện không đồng nghĩa cần tài khoản hoặc sẽ kết nối cloud trong profile offline.

Terminal API:

```powershell
.\\.venv\\Scripts\\python.exe scripts/start_local_demo.py api
```

Terminal frontend:

```powershell
.\\.venv\\Scripts\\python.exe scripts/start_local_demo.py web
```

Mở http://127.0.0.1:4173. Dừng bằng Ctrl+C tại từng terminal. Linux/macOS dùng `.venv/bin/python` và npm không có hậu tố .cmd. Launcher không đọc/ghi `.env`, dùng loopback 8000/4173, không bật reload và không tự kill process đang chiếm cổng.

Runtime riêng: `runtime/local-demo/sessions.json`, `sessions/`, `uploads/`, `extracted/`, `number-state/`. Dữ liệu local còn sau restart trên cùng máy nếu giữ thư mục. Đây không phải lưu trữ multi-user cloud; xóa runtime sẽ mất dữ liệu demo. Chỉ dùng với dữ liệu giả lập.

`PERSISTENCE_BACKEND=json`, `STORAGE_BACKEND=local`, `AUTH_REQUIRED=false`, `ASYNC_ANSWER_JOBS=false`, `REPORT_QA_AI_MODE=deterministic`, `REPORT_QA_PLANNER_MODE=none`, `PDF_EXTRACTION_BACKEND=legacy`, `CHART_READER_BACKEND=vector`. Key để trống là cố ý trong profile này; không có LLM thật. PDF lookup có thể trả excerpt hoặc unsupported; Word/MD/XLSX hỏi đáp thật cần provider. Không nhận login/jobs/Supabase/R2 đã được test bằng offline.

## B. Tích hợp thật: PostgreSQL + R2 + AI

1. Tạo project Supabase hoặc PostgreSQL riêng. Copy connection string từ Connect, dùng password thật đã URL-encode, bỏ dấu ngoặc placeholder. Với mạng IPv4, kiểm session pooler; không tự ghép host/username. Direct IPv6 hoặc session pooler theo hướng dẫn chính thức. Không dùng URL dashboard làm DATABASE_URL.
2. Tạo bucket R2 private. Tạo credential S3 giới hạn bucket cần dùng, lấy endpoint/account, access key ID, secret. R2 không phải database và không bắt buộc public bucket.
3. Copy `.env.example` sang `.env`, chỉnh PERSISTENCE_BACKEND=postgres, STORAGE_BACKEND=r2, AUTH_REQUIRED=true, AUTH_COOKIE_SECURE=false cho HTTP loopback, ASYNC_ANSWER_JOBS=true. Điền DATABASE_URL và các R2_* đúng tên trong mẫu. Không đưa key vào VITE_*.
4. Cài `pip install -e ".[dev,postgres,object-storage,pdf-extraction,docling-deplot]"`. Docling/DePlot cần model và tài nguyên; Tesseract/tiếng Việt cho OCR theo docs/SETUP.md. Chưa cài thì readiness báo thiếu, không giả là đọc scan được.
5. Chọn provider `REPORT_QA_AI_MODE=openrouter`, `REPORT_QA_PLANNER_MODE=openrouter`, `REPORT_QA_ASSISTANT_MODE=tools`; điền OPENROUTER_API_KEY và OPENROUTER_MODEL hợp lệ. Hoặc Gemini với GEMINI_API_KEY/GEMINI_MODEL và mode gemini. Model câu trả lời khác lựa chọn CHART_READER_BACKEND=deplot hoặc gemini. Không khẳng định một model miễn phí/luôn khả dụng.
6. Trên database mới chưa có dữ liệu chạy scripts/migrate.ps1 hoặc migrate.sh. DB có dữ liệu: backup, xem revision/cutover trước, không chạy compact/backfill tùy tiện. Head schema hiện 0023.
7. Mở API, worker và web bằng scripts/start_backend.ps1, start_worker.ps1, start_frontend.ps1. Ba tiến trình cần cùng config. Worker không chạy chỉ vì uvicorn đã chạy.
8. Kiểm /health và /health/ready; gọi smoke checks theo docs, sau đó register/login, upload mock, hỏi, mở nguồn, đổi tên, lưu trữ/khôi phục và reload/restart. Quyền khác owner phải bị từ chối.
9. Nếu direct upload bật, CORS R2 phải có origin đúng frontend, GET/PUT/HEAD và header phù hợp (Content-Type, Range/checksum theo request thực). CORS không cấp quyền đọc object thay auth. Signed URL có hạn, không lưu như URL public vĩnh viễn.

## C. Khi thiếu cấu hình

- Không dùng `PERSISTENCE_BACKEND=none` hay `STORAGE_BACKEND=none`: giá trị hợp lệ lần lượt json/postgres và local/r2. Muốn không dùng cloud hãy chọn launcher local, không đặt none tùy ý.
- Chọn postgres/r2 nhưng credential sai: phải báo lỗi, không âm thầm ghi JSON/local thay cho cloud.
- Port in use: xác định process hoặc dừng terminal cũ, không mở thêm server rồi nghĩ code đã đổi.
- PDF 401: kiểm cookie/token/origin và quyền owner. Đừng mở public bucket để chữa lỗi auth.
- Model timeout/429/503: giữ câu hỏi, ghi trace, retry có giới hạn; không lặp đáp án cũ hoặc tự thay bằng câu “AI” giả.

Nguồn: https://supabase.com/docs/guides/database/connecting-to-postgres và https://developers.cloudflare.com/r2/buckets/cors/ . Chi tiết dự án: README.md, docs/SETUP.md, docs/cloudflare-r2-setup.md.
"""
SETUP += "\n\n## D. PostgreSQL local bằng Docker (tùy chọn)\n\nKhông cần Supabase khi chọn PostgreSQL trên máy. Ví dụ cho database demo mới, không phải DB dùng chung:\n\n```powershell\ndocker run --name sourcelens-demo-pg -e POSTGRES_USER=sourcelens -e POSTGRES_PASSWORD=change-this-demo-password -e POSTGRES_DB=sourcelens -p 127.0.0.1:5432:5432 -v sourcelens-demo-pg:/var/lib/postgresql/data -d postgres:16-alpine\n```\n\nDATABASE_URL tương ứng: `postgresql://sourcelens:change-this-demo-password@127.0.0.1:5432/sourcelens` (chỉ ví dụ localhost). Dùng volume `sourcelens-demo-pg` để dữ liệu còn sau khi dừng container. Đừng xóa volume nếu cần giữ dữ liệu. Uvicorn chạy API, không khởi tạo server PostgreSQL. Database mới vẫn cần migrate bằng script của repo.\n\n## E. File cấu hình mẫu và cách kiểm tra cloud\n\n- `cloud.env.example`: tên biến chính xác, chỉ placeholder. Chọn một provider thật; không dùng chuỗi placeholder làm key/model.\n- Supabase: Dashboard → project → Connect → copy đúng host/user/port và mode. Session pooler dùng username khác direct; copy nguyên mẫu rồi thay password đã URL-encode, không giữ `[]`.\n- R2: Dashboard → R2 → tạo bucket private → quản lý API token/credential S3 cho bucket đó. Điền endpoint, bucket, access key ID, secret riêng. Không biến bucket thành public để sửa lỗi 401.\n- CORS: Dashboard → bucket → Settings → CORS, dùng `r2-cors.example.json` và sửa origin theo web thực. Có CORS không đồng nghĩa người dùng được cấp quyền; URL ký và owner check vẫn quyết định truy cập.\n- Khi public qua HTTPS: AUTH_COOKIE_SECURE=true, WEB_ORIGINS đúng hostname HTTPS, không dùng cấu hình loopback HTTP làm cấu hình public.\n- Từ root repo, `python scripts/check_integrations.py --help`, `python scripts/check_postgres.py --help`, `python scripts/check_r2.py --help` để xem chế độ kiểm hiện có trước khi gọi live. Không tự bật phép thử ghi/xóa trên dữ liệu thật.\n- Xác minh persistence: tạo tài khoản/mock thuộc tài khoản thử riêng, thêm/đổi tên/lưu trữ/khôi phục, reload rồi restart API+worker. Kiểm metadata qua API/DB owner-scoped và object/hash qua R2; UI toast chưa đủ chứng minh dữ liệu đã lưu.\n\nMáy cá nhân có thể chạy API/worker để demo, nhưng web không hoạt động khi máy tắt. Dữ liệu trong Supabase/R2 vẫn bền nếu dịch vụ và tài khoản còn hoạt động; chúng không tự giữ API của máy luôn online. Khả năng chịu tải cần đo riêng, không lấy demo một người làm bằng chứng multi-user.\n"

README = """# Bộ bàn giao HCI SourceLens

Mở `index.html` để đi tới ba phần. Không cần Internet/CDN để xem hình và nội dung. Tất cả file là bản chuẩn bị có thể sửa, không tự nộp lên hệ thống của môn học.

```text
submission/
├── index.html, README.md, SOURCES.md, team.json
├── pdf/     báo cáo PDF 24 trang, HTML/Markdown, PNG/SVG, evaluation
├── slide/   HTML 14 slide, PDF dự phòng, speaker notes, Q&A, ảnh slide
└── demo/    HTML mô phỏng, storyboard/lời dẫn, setup, mock files, hình cảnh
```

## Dùng ngay

- Báo cáo: `pdf/bao-cao-sourcelens.pdf` có 24 trang, gồm bảng đóng góp ở trang đầu và link GitHub. `pdf/index.html` là nguồn web, `pdf/noi-dung-bao-cao.md` là nội dung sửa được.
- Slide: `slide/index.html`, phím ←/→, N ghi chú, F fullscreen, timer tùy chọn. 14 slide, 530 giây dự kiến. Slide 2 là bảng phân công. Có `slide/slide-sourcelens.pdf` để dự phòng.
- Demo: `demo/index.html` là mô phỏng có nhãn, không gọi AI. Quay app thật theo `demo/storyboard.md`, `voiceover.md`, `recording-checklist.md`.
- Chạy app thật/local: `demo/setup.md` và README gốc. Bộ nộp không chứa key, tài liệu riêng hay backup DB.

## Cần nhóm rà trước nộp

1. Thay tên/MSSV bốn thành viên trong team.json và nội dung nguồn rồi build lại; tỷ lệ phân bổ 25% mỗi người theo yêu cầu, chưa kiểm chứng đóng góp cá nhân.
2. Kiểm URL GitHub mở được, checkout đúng branch/commit nếu tính năng chưa merge vào default branch. Đây là bản theo db8bde5; PR #20 vào deploy/live.
3. Thực hiện usability nếu muốn báo cáo kết quả người dùng. CSV đang trống; persona/threshold giả định có nhãn. Không tự ghi SUS/task success.
4. Mở lại PDF, giữ tối đa 30 trang. Không thêm phụ lục riêng vượt trần. HTML print có thể đổi phân trang, ưu tiên PDF đã kiểm.
5. Rehearse slide dưới 10 phút, mỗi thành viên hiểu luồng end-to-end. Video 3 phút là kịch bản, chưa có MP4 được ghi.
6. Thay ảnh thực ở môi trường tích hợp nếu muốn chứng minh AI/cloud. Ảnh hiện chụp app thật profile offline, các sơ đồ/prototype có nhãn riêng.

## Build và kiểm tra

Nguồn: `content.py` và `build.py`. Cài `pip install -r submission/requirements.txt`, chạy `python submission/build.py` từ repo root, rồi `python submission/validate.py`. Font mặc định Arial trên Windows, DejaVu Sans trên Linux. Ảnh UI hiện có được giữ; generator không khởi động app hoặc gửi tài liệu tới provider. Muốn sửa thành viên, chỉnh team.json trước khi build.

Có thể mở bằng file://. Hoặc từ root repo: `python -m http.server 8085 --bind 127.0.0.1 --directory submission`, rồi vào http://127.0.0.1:8085. Static server này chỉ phục vụ bộ tài liệu; app API/web dùng cổng khác.

## Tra cứu nhanh

- [Gallery ảnh và sơ đồ](pdf/gallery.html), mỗi ảnh có nhãn nguồn và giới hạn.
- [Quan sát khi kiểm thử UI](demo/observations.md) và [biên bản kiểm tra](demo/verification.json).
- [Cấu hình cloud mẫu](demo/cloud.env.example) và [CORS R2 mẫu](demo/r2-cors.example.json), không chứa key thật.
- [Nguồn tham khảo](SOURCES.md) và [kế hoạch đánh giá người dùng](pdf/evaluation/protocol.md).
"""

if __name__ == "__main__":
    import sys

    sys.dont_write_bytecode = True
    config = OUT / "team.json"
    if config.exists():
        members = json.loads(config.read_text(encoding="utf8"))["members"]
        if len(members) != 4 or sum(m["share"] for m in members) != 100:
            raise ValueError("Four members and total share 100 are required")
        TEAM[:] = members
        PAGES[0]["table"] = (
            ["Thành viên", "Đóng góp phân bổ", "Tỷ lệ"],
            [[m["name"], m["work"], str(m["share"]) + "%"] for m in TEAM],
        )
        row = list(SLIDES[1])
        row[4] = [
            m["name"] + ": " + m["work"] + " (" + str(m["share"]) + "%)" for m in TEAM
        ]
        SLIDES[1] = tuple(row)
    make_figures()
    mapping = {
        "ui-home": "home",
        "ui-workspace": "reader",
        "ui-evidence": "evidence",
        "ui-edit-observed": "edit",
    }
    for target, source in mapping.items():
        existing = OUT / f"pdf/images/{target}.png"
        if not existing.exists():
            f = Figure(
                "Ảnh app chưa được chụp", "Không thay ảnh thực bằng mockup không nhãn"
            )
            f.save(target)
    create_report()
    create_slides()
    create_demo()
    create_samples()
    supporting_files()
    for name in [
        "overview",
        "flow",
        "architecture",
        "states",
        "personas",
        "tokens",
        "layout",
        "evidence",
        "results",
        "ui-workspace",
        "ui-evidence",
    ]:
        shutil.copyfile(OUT / f"pdf/images/{name}.png", OUT / f"demo/images/{name}.png")
    import pymupdf

    for kind, filename in [
        ("pdf", "bao-cao-sourcelens.pdf"),
        ("slide", "slide-sourcelens.pdf"),
    ]:
        with pymupdf.open(OUT / kind / filename) as document:
            for page_index, page in enumerate(document, 1):
                page.get_pixmap(matrix=pymupdf.Matrix(1.25, 1.25)).save(
                    OUT / kind / "images" / f"page-{page_index:02}.png"
                )
    print(
        json.dumps(
            {
                "report_pages": len(PAGES),
                "slides": len(SLIDES),
                "speech_seconds": sum(s[1] for s in SLIDES),
                "output": str(OUT),
            },
            ensure_ascii=False,
        )
    )
