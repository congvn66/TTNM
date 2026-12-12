"""Authored Vietnamese content for a local, editable HCI submission kit."""

GITHUB = "https://github.com/congvn66/TTNM"
TEAM = [
    {
        "name": "Thành viên 1",
        "student_id": "Điền MSSV",
        "share": 25,
        "work": "Giao diện React, hệ thống thiết kế, luồng tác vụ và đánh giá HCI",
    },
    {
        "name": "Thành viên 2",
        "student_id": "Điền MSSV",
        "share": 25,
        "work": "FastAPI, tài khoản, PostgreSQL/R2, quyền truy cập và persistence",
    },
    {
        "name": "Thành viên 3",
        "student_id": "Điền MSSV",
        "share": 25,
        "work": "Docling, đọc bảng/biểu đồ, locator nguồn và dữ liệu đa định dạng",
    },
    {
        "name": "Thành viên 4",
        "student_id": "Điền MSSV",
        "share": 25,
        "work": "AI context, công cụ tính toán, citation, kiểm thử và tổng hợp kết quả",
    },
]
TEAM_NOTE = "Phân công chia đều theo yêu cầu của nhóm. Tỷ lệ 25% là phương án phân bổ, chưa phải kết quả đo đóng góp cá nhân. Thay tên, MSSV và đối chiếu công việc thực tế trước khi nộp."
SOURCES = [
    ("Mã nguồn và hướng dẫn chạy", GITHUB),
    ("PR thay đổi reader và câu trả lời", GITHUB + "/pull/20"),
    (
        "Nielsen: 10 nguyên tắc usability",
        "https://www.nngroup.com/articles/ten-usability-heuristics/",
    ),
    (
        "Nielsen: các mốc thời gian phản hồi",
        "https://www.nngroup.com/articles/response-times-3-important-limits/",
    ),
    (
        "W3C: tương phản chữ WCAG 2.2",
        "https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html",
    ),
    (
        "W3C: kích thước vùng bấm tối thiểu",
        "https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html",
    ),
    (
        "Supabase: kết nối PostgreSQL",
        "https://supabase.com/docs/guides/database/connecting-to-postgres",
    ),
    ("Cloudflare R2: CORS", "https://developers.cloudflare.com/r2/buckets/cors/"),
]


def P(title, body, figure=None, table=None, caption=None):
    return dict(title=title, body=body, figure=figure, table=table, caption=caption)


PAGES = [
    P(
        "SourceLens: hỏi đáp báo cáo có căn cứ",
        [
            "BÁO CÁO BÀI TẬP LỚN MÔN TƯƠNG TÁC NGƯỜI MÁY",
            "Thiết kế một môi trường đọc tài liệu và hỏi đáp, trong đó người dùng kiểm tra câu trả lời tại đúng vùng nguồn, giữ ngữ cảnh khi chuyển file và kiểm soát tác vụ AI đang chạy.",
            "Trọng tâm: thiết kế tương tác trên một hệ thống phần mềm có API, worker, database và object storage. Không đánh đồng giao diện đang chờ với hệ thống đang hoạt động đúng.",
            TEAM_NOTE,
            "Mã nguồn đầy đủ, cài đặt và chạy chương trình: " + GITHUB,
            "Bản chuẩn bị ngày 12/12/2026. Nội dung bám theo commit db8bde5; số kiểm thử kỹ thuật là snapshot ngày 11/12. Chưa có nghiên cứu người dùng định lượng.",
        ],
        table=(
            ["Thành viên", "Đóng góp phân bổ", "Tỷ lệ"],
            [[m["name"], m["work"], "25%"] for m in TEAM],
        ),
    ),
    P(
        "Tóm tắt và cấu trúc báo cáo",
        [
            "SourceLens hỗ trợ PDF, Word, Markdown và Excel. Không gian đọc đặt tài liệu và hội thoại cạnh nhau, với trích dẫn có thể tương tác. Người dùng tìm thông tin, đối chiếu nguồn và kiểm tra số liệu mà không liên tục chuyển giữa công cụ.",
            "Vấn đề HCI chính là chi phí chuyển ngữ cảnh, khó biết AI đang làm gì và khó xác minh câu trả lời. Giải pháp tập trung vào trạng thái rõ, nguồn dễ mở, thứ tự hội thoại ổn định và khả năng phục hồi khi lỗi.",
            "Trang 3–7: bài toán, người dùng, tác vụ và yêu cầu. Trang 8–11: kiến trúc thông tin, luồng và thiết kế. Trang 12–18: màn hình và tương tác. Trang 19–20: kiến trúc phần mềm, dữ liệu và bảo mật. Trang 21–23: đánh giá, kết quả và hạn chế. Trang 24: chạy chương trình, phân công và nguồn tham khảo.",
            "Giới hạn bắt buộc: báo cáo gồm 24 trang, kể cả trang đầu và tài liệu tham khảo. Slide gồm 14 trang, khoảng 8 phút 50 giây. Kịch bản video khoảng 3 phút.",
        ],
        "overview",
    ),
    P(
        "Bài toán và phạm vi sản phẩm",
        [
            "Người đọc báo cáo cần tìm một chỉ tiêu, so sánh các kỳ, hiểu bảng hoặc biểu đồ và kiểm tra căn cứ. Cách làm thủ công buộc họ tìm trang, đọc nhãn, ghi số, tính và quay lại đối chiếu. Một câu trả lời AI thiếu vị trí nguồn làm việc kiểm tra khó hơn.",
            "Mục tiêu của SourceLens: giảm thao tác tìm và đối chiếu, đồng thời giúp người dùng nhận biết mức độ chắc chắn. Số đo hiệu quả phải gắn với tác vụ, ví dụ thời gian từ câu hỏi đến khi xác nhận đúng ô nguồn, thay vì chỉ đếm số tính năng.",
            "Phạm vi hiện có: tổ chức dự án/tài liệu, đọc nhiều định dạng, hỏi đáp có nguồn, thao tác hội thoại, sửa số liệu PDF và lịch sử trong các luồng được hỗ trợ. Auth, job và lưu trữ cloud cần profile PostgreSQL/R2 đầy đủ.",
            "Ngoài phạm vi hoặc chưa hoàn tất: chỉnh sửa nguyên tệp Word/Excel, macro, chạy lại công thức Excel, cộng tác đồng thời, tính toán native nhiều bước và renderer biểu đồ/sơ đồ v2. Không nhận là hệ thống đã đạt chuẩn production toàn diện.",
        ],
        "journey",
    ),
    P(
        "Bối cảnh sử dụng và nhu cầu",
        [
            "Người dùng mục tiêu gồm sinh viên nghiên cứu, người tổng hợp số liệu và người kiểm tra báo cáo. Họ có thể biết Excel/PDF nhưng không biết thuật ngữ như indexing, lease hoặc object storage. Ngôn từ trên UI cần nói theo nhiệm vụ của họ.",
            "Bối cảnh giả định: laptop màn hình 1366×768 hoặc desktop, chuột và bàn phím, mạng có thể chậm. Người dùng mở nhiều tài liệu, quay lại đoạn chat cũ và cần dừng tác vụ kéo dài. Đây là giả định thiết kế, chưa phải kết quả phỏng vấn.",
            "Nhu cầu: biết tài liệu nào đang chọn, đặt câu hỏi đúng phạm vi, mở nguồn nhanh, giữ vị trí khi đổi file và hiểu lỗi có thể làm gì tiếp. Tác vụ AI kéo dài không được làm mất câu hỏi hoặc khóa việc đọc tài liệu.",
            "Kế hoạch xác minh: tuyển 6–8 người đúng nhóm mục tiêu, hỏi về lần đọc báo cáo gần nhất, quan sát thao tác và ghi tình huống mất ngữ cảnh. Tránh hỏi câu dẫn dắt như “Bạn có thích AI không?”.",
        ],
        table=(
            ["Nhu cầu", "Hệ quả thiết kế", "Cách xác minh"],
            [
                [
                    "Tìm đúng căn cứ",
                    "Citation mở đúng trang/ô",
                    "Task mở nguồn có đáp án chuẩn",
                ],
                [
                    "Biết tác vụ đang chạy",
                    "Queued/running/error rõ",
                    "Hỏi người dùng diễn giải trạng thái",
                ],
                [
                    "Không mất công việc",
                    "Giữ draft/vị trí/file",
                    "Chuyển file, reload, quay lại",
                ],
            ],
        ),
    ),
    P(
        "Persona giả định để định hướng thiết kế",
        [
            "Persona là chân dung đại diện để giữ thiết kế bám nhu cầu. Hai persona dưới đây là giả thuyết, không gán cho người dùng đã phỏng vấn hay một khảo sát chưa diễn ra.",
            "Linh, sinh viên làm tiểu luận: cần trích dẫn đúng để đưa số liệu vào bài. Đọc báo cáo bằng laptop, thường lưu câu trả lời sang tài liệu khác. Điểm đau là tìm lại câu/ô đã dùng sau khi hỏi nhiều lần.",
            "Minh, người tổng hợp báo cáo: cần kiểm tra giá trị và thay đổi giữa kỳ. Ưu tiên khả năng mở nguồn, xem cách tính và phân biệt dữ liệu sửa với dữ liệu gốc. Không muốn đợi vô hạn hoặc nhận câu trả lời nghe hợp lý nhưng sai phạm vi.",
            "Từ persona tới quyết định: Linh cần chỉ dấu câu hỏi và vị trí nguồn rõ; Minh cần lịch sử revision và trạng thái dữ liệu. Cả hai cần nội dung dễ đọc, nút dừng và thông báo lỗi có hành động.",
        ],
        "personas",
    ),
    P(
        "Phân tích tác vụ và hành trình",
        [
            "Tác vụ chính T1: mở dự án, thêm báo cáo, mở tệp và nhận biết tài liệu đang chọn. Kết quả là tệp gốc hiển thị được, tên/trạng thái nhất quán. Upload xong không đồng nghĩa AI đã hiểu toàn bộ nội dung.",
            "T2: hỏi một câu có thể xác minh, ví dụ “Doanh thu quý 2 là bao nhiêu?”. Hệ thống giữ câu hỏi ngay trong hội thoại, thể hiện tiến độ và cho đọc tiếp. Khi hoàn tất, người dùng mở citation để xác nhận nhãn, kỳ và đơn vị.",
            "T3: sửa một số được trích xuất trong phạm vi chat. Người dùng xem giá trị cũ/mới, lý do và câu trả lời bị ảnh hưởng. Hệ thống tạo revision mới, không viết đè nguồn gốc. Chức năng cụ thể còn tùy format và nhánh xử lý.",
            "T4: xử lý lỗi hoặc chờ lâu. Người dùng dừng/hỏi lại/sửa câu hỏi. Cần giữ câu hỏi gốc, không tạo câu trả lời trùng, không tự cuộn người dùng khỏi đoạn đang đọc nếu họ đã cuộn lên.",
        ],
        "journey",
    ),
    P(
        "Yêu cầu và tiêu chí nghiệm thu",
        [
            "Yêu cầu chức năng cần đi cùng tiêu chí quan sát được. Một màn hình đẹp nhưng không mở được file hoặc mất câu hỏi sau lỗi chưa đáp ứng tác vụ. Bảng dưới là cổng nghiệm thu đề xuất, không phải mọi hàng đều đã đạt.",
            "Không dùng số 0 thay cho missing. Không dùng phần trăm tiến độ giả khi không biết tổng khối lượng. Khi không đọc được biểu đồ, nói chưa đọc được thay vì khẳng định tài liệu không có dữ liệu.",
        ],
        table=(
            ["ID", "Yêu cầu", "Điều kiện kiểm tra"],
            [
                [
                    "FR1",
                    "Tổ chức tài liệu",
                    "Thêm/đổi tên/lưu trữ; reload giữ trạng thái",
                ],
                [
                    "FR2",
                    "Đọc đa định dạng",
                    "Mở 4 format, không lộ file của owner khác",
                ],
                [
                    "FR3",
                    "Hỏi đáp có căn cứ",
                    "Mỗi ý chính có nguồn mở được đúng phạm vi",
                ],
                [
                    "FR4",
                    "Sửa dữ liệu có lịch sử",
                    "Giữ giá trị cũ/mới, tạo revision mới",
                ],
                [
                    "HCI1",
                    "Phản hồi tức thời",
                    "Mục tiêu pending hiển thị ≤100 ms sau Enter",
                ],
                [
                    "HCI2",
                    "Kiểm soát tác vụ",
                    "Dừng/thử lại không duplicate hoặc mất câu hỏi",
                ],
                [
                    "HCI3",
                    "Vị trí đọc ổn định",
                    "Đổi file và quay lại giữ anchor theo phiên bản",
                ],
                [
                    "HCI4",
                    "Tiếp cận cơ bản",
                    "Focus rõ, dùng bàn phím, màu không là tín hiệu duy nhất",
                ],
            ],
        ),
    ),
    P(
        "Kiến trúc thông tin và điều hướng",
        [
            "Dự án là nhóm tài liệu trong sidebar. Mỗi tài liệu mở vào không gian đọc gồm vùng nội dung, hội thoại và các panel phụ. Thứ tự file là preference hiển thị ở trình duyệt, không phải chuyển ownership hoặc đối tượng storage.",
            "Các khu vực phụ gồm tài khoản/đăng nhập, cài đặt, thùng rác và dữ liệu nguồn. Một panel hoặc dialog không được đặt thành một route độc lập nếu nhiệm vụ không thay đổi đáng kể. Địa chỉ và breadcrumb phải diễn đạt được nơi người dùng đang đứng.",
            "Giữ khi chuyển tài liệu: file/page/range đang xem, draft câu hỏi, vị trí chat và lựa chọn nguồn trong đúng scope tài khoản–chat–document version. Clear cache liên quan khi đăng xuất hoặc server từ chối quyền.",
            "Điểm cần giải thích trong demo: “Dự án” là khu vực tổ chức, “Hỏi đáp” là tác vụ trong tài liệu. Không tạo hai tab có cùng nội dung chỉ để trông nhiều tính năng.",
        ],
        "information",
    ),
    P(
        "Luồng chính và các nhánh phục hồi",
        [
            "Luồng chuẩn bắt đầu từ chọn dự án, thêm file, mở tài liệu, hỏi, nhận phản hồi và kiểm chứng nguồn. Mỗi bước có đường quay lại hoặc thử lại mà không mất dữ liệu đã nhập.",
            "Upload thất bại: giữ thông tin tệp và cho thử lại; không báo thành công trước khi server xác nhận. Tài liệu đang xử lý: hiển thị trạng thái đúng và giữ việc đọc/draft. Chưa có bằng chứng về “hỏi đến đâu đọc đến đó” cho toàn pipeline hiện tại.",
            "Câu trả lời lỗi hoặc timeout: giữ thẻ câu hỏi và lỗi theo đúng thứ tự. Nút hỏi lại tạo request có kiểm soát; không đổi một câu hỏi thành nhiều assistant message trùng. Dừng phải ngăn publish kết quả trễ theo lease/cancel contract.",
            "Nguồn không mở được: giữ câu trả lời, cho thử mở nguồn và báo rõ lỗi quyền/phiên bản. Không chuyển im lặng sang tài liệu hoặc vùng gần giống.",
        ],
        "flow",
    ),
    P(
        "Quy trình thiết kế và quyết định sửa đổi",
        [
            "Quy trình: tổng hợp yêu cầu và vấn đề quan sát từ các lần thử, phân tích tác vụ, phác thảo bố cục, tạo component, kiểm thử theo luồng và sửa lỗi. Đây là lịch sử cải tiến của dự án; không gọi các phản hồi kỹ thuật là nghiên cứu người dùng chính thức.",
            "Các lỗi đã định hướng thiết kế: thuật ngữ “lập chỉ mục” khó hiểu; trạng thái chờ kéo dài; chat sai thứ tự; menu tài liệu bị cắt; bounding box lệch khi zoom; tải lại PDF/chat chậm; nội dung Word/Excel mất định dạng.",
            "Quyết định hiện tại: giảm trùng lặp điều hướng, giữ vùng đọc và chat đồng thời, dùng nguồn có locator theo format, không khóa toàn trang vì job AI. Câu trả lời nhiều ý dùng heading/list/table, còn API/provider/DB dành cho tài liệu kỹ thuật.",
            "Trade-off: file Word dùng renderer gốc tăng độ giống tài liệu nhưng phân trang tự động/font có thể khác Word. Cache giúp quay lại nhanh nhưng phải scope theo owner/version và vô hiệu hóa khi mất quyền.",
        ],
        table=(
            ["Vấn đề", "Thay đổi", "Còn cần đánh giá"],
            [
                [
                    "Khó tìm căn cứ",
                    "Citation và vùng đánh dấu",
                    "Đúng nhãn/số trên layout đa cột",
                ],
                [
                    "Chờ không rõ",
                    "Pending, dừng, retry",
                    "Latency nhận request còn cao",
                ],
                [
                    "Mất format",
                    "Reader native theo format",
                    "Nghiệm thu hình ảnh browser",
                ],
            ],
        ),
    ),
    P(
        "Hệ thống thiết kế và ngôn từ",
        [
            "Bộ token lấy từ reader hiện tại, không thay màu ứng dụng chỉ để minh họa báo cáo. Nền sáng #F6F6F3, surface #FFFFFF, chữ #17181A, accent #2F5BEA; cảnh báo #B45309 và lỗi #B42318. Dark theme có bộ token riêng, không đảo màu PDF gốc.",
            "Giao diện dùng IBM Plex Sans với font dự phòng hỗ trợ tiếng Việt. Bộ tài liệu này dùng Arial để đóng gói ngoại tuyến. Nội dung UI 14–16 px, dòng 1,5–1,6; thang khoảng cách 4/8/12/16/24/32; vùng bấm chính hướng tới 44 px, focus hiện rõ.",
            "Ngôn từ: “Đang đọc tài liệu”, “Đang trả lời”, “Thử lại”, “Xem nguồn”, “Lưu trữ”. Thông báo cần nói kết quả và bước tiếp theo. Không đưa trạng thái nội bộ như PostgreSQL online hoặc lease expired vào luồng người dùng.",
            "Tham chiếu WCAG: tương phản chữ thường tối thiểu 4,5:1, chữ lớn 3:1; target size AA 24 CSS px có ngoại lệ về khoảng cách, mục tiêu thiết kế chính dùng 44 px. Đây là tiêu chí áp dụng, chưa phải chứng nhận toàn sản phẩm.",
        ],
        "tokens",
    ),
    P(
        "Không gian đọc và tổ chức dự án",
        [
            "Bố cục desktop: sidebar để chọn dự án/file, vùng tài liệu làm trung tâm, hội thoại bên cạnh. Header giữ tên file và công cụ theo ngữ cảnh. Các lệnh ít dùng ở menu riêng thay vì rải toàn thanh trên.",
            "Khi đổi tên hoặc lưu trữ, dialog giữ focus và hiển thị lỗi tại chỗ. Sau thao tác thành công, tên mới xuất hiện ở sidebar/header và còn nguyên sau reload. Lưu trữ có đường khôi phục, phân biệt với xóa vĩnh viễn.",
            "Kéo sắp xếp file chỉ đổi vị trí hiển thị trong dự án, không chuyển file giữa owner hoặc copy blob. Có phương án bàn phím và reduced motion. Điều này cần ghi đúng trong báo cáo để không nhầm với tính năng di chuyển dữ liệu.",
            "Ảnh minh họa tại đây phải có nhãn nguồn. Ảnh chụp profile local chỉ chứng minh bố cục và tương tác offline, không chứng minh auth/Supabase/R2 hoặc AI thật hoạt động.",
        ],
        "ui-workspace",
    ),
    P(
        "Trình đọc theo định dạng tài liệu",
        [
            "PDF: hiển thị tệp gốc, chuyển trang/zoom/fit và đánh dấu vùng nguồn theo tọa độ chuẩn hóa. Nhiều fragment khác cột không ghép thành một khung tô rộng che nội dung không liên quan.",
            "DOCX: docx-preview render từ bytes của file gốc trong iframe sandbox. Giữ paragraph/table/header/footer và page break có sẵn; automatic pagination có thể khác Microsoft Word. Không gọi đây là chức năng sửa nội dung Word.",
            "Markdown: renderer nội dung có heading/list/table/code, chặn raw HTML và remote image tự tải. XLSX: sheet/range, merged cells, number format và style gốc được giữ trong vùng hỗ trợ; công thức hiển thị cached value, không tự tính lại workbook.",
            "Locator chung dùng source reference có version/representation và selector theo format: PDF page+bbox; Word block/cell; Markdown dòng/heading; Excel sheet/cell/range. Chung envelope không có nghĩa mọi file có tọa độ trang PDF.",
        ],
        "ui-word",
    ),
    P(
        "Hội thoại bất đồng bộ và phản hồi tương tác",
        [
            "Tách hai loại thời gian: phản hồi UI sau thao tác và thời gian hoàn thành nghiệp vụ. Enter phải đưa câu hỏi vào timeline ngay. Server nhận request, tạo placeholder/job và trả trạng thái; worker xử lý, kết quả cập nhật lại đúng placeholder.",
            "Queue/worker giúp API không ôm tác vụ AI dài, nhưng không tự làm model nhanh hơn. Ứng dụng hiện dùng job và cơ chế cập nhật theo trạng thái; không trình bày là đã có token streaming hoặc WebSocket nếu code chưa có.",
            "Trong lúc chờ: cho đọc tài liệu, giữ draft theo file, hiển thị nút dừng. Khi người dùng đang xem đoạn cũ, không ép cuộn xuống. Có thể báo câu trả lời mới và cho nhảy về cuối theo lựa chọn.",
            "Không đặt phần trăm tiến độ khi không có cách đo tổng thực. Sau ngưỡng chậm, diễn đạt rõ đang chờ gì và cách dừng/thử lại. Thông báo lỗi giữ nguyên câu hỏi và vị trí thay vì reset toàn cuộc trò chuyện.",
        ],
        "states",
    ),
    P(
        "Citation: nối câu trả lời với vùng nguồn",
        [
            "Căn cứ tốt phải cho người dùng trả lời được: ý nào dựa vào đâu, trang/ô nào và phiên bản nào. Chỉ số trang đơn lẻ không đủ khi trang chứa nhiều bảng hoặc nhiều cột.",
            "Native claim dùng source_region_id và quote nguyên văn thuộc phần context đã gửi. Khi model gộp Method và Path thành quote của một ô, chỉ tách khi khớp các ô liền nhau cùng hàng. Quote sai được sửa trong budget, không âm thầm bỏ các ý rồi trả phần tóm tắt chung như đã đủ.",
            "PDF trả nhiều boxes theo fragment, giữ bbox tương thích. UI click nguồn mở đúng vùng và giữ lựa chọn. Khi lịch sử chứa chữ lỗi, báo chưa đọc rõ và mở bản gốc; không tự sửa quote đã lưu thành lời văn đẹp nhưng không còn nguyên văn.",
            "Một citation khớp chuỗi chưa chứng minh ý diễn giải đúng, số gắn đúng nhãn hoặc kết luận lớn nhất đúng phạm vi. Đây là giới hạn quan trọng của validator hiện tại.",
        ],
        "evidence",
    ),
    P(
        "Sửa số liệu và tính nhất quán",
        [
            "Dữ liệu gốc và kết quả trích xuất hoàn tất là bất biến. Người dùng sửa một số trong chat sẽ tạo evidence revision mới, có giá trị trước/sau và lý do. Không ghi đè raw_value để “sửa cho sạch”.",
            "Answer revision chụp các input revision đã dùng. Khi dữ liệu liên quan đổi, câu trả lời cần được đánh dấu cần cập nhật. Tính lại phải dùng chương trình với Decimal hoặc decimal strings, phân biệt missing với 0 và xử lý chia cho 0/khác đơn vị.",
            "Kết quả job chỉ được publish nếu quyền owner, lease token và input data revision còn hợp lệ. Đó là phần hỗ trợ HCI: người dùng không được nhận câu trả lời cũ như thể dùng số vừa sửa.",
            "Phạm vi đã có khác nhau giữa PDF và native. Calculator native nhiều bước và semantic dependency hoàn chỉnh vẫn là backlog. Video chỉ quay luồng sửa/tính lại đã kiểm được, không giả vờ mọi file đều có đầy đủ.",
        ],
        "revision",
    ),
    P(
        "Trạng thái lỗi, phục hồi và quyền kiểm soát",
        [
            "Lỗi phải có thông điệp người dùng hiểu và hành động cụ thể. Ví dụ “Chưa mở được tài liệu. Kiểm tra kết nối và thử lại”, thay vì stack trace hoặc mã database. Log terminal giữ mã lỗi/trace_id để nhóm debug riêng.",
            "Không mất dữ liệu nhập: rename dialog giữ tên đang sửa; draft câu hỏi còn sau lỗi; file đã mở vẫn đọc được khi tải trang nguồn tiếp theo thất bại. Mất quyền thì xóa cache có liên quan, không tiếp tục hiển thị bản cũ.",
            "Ngăn lỗi trước: vô hiệu hóa gửi lặp trong trạng thái xử lý thích hợp, cảnh báo thao tác xóa vĩnh viễn và chỉ chấp nhận kiểu file/kích thước được hỗ trợ. Dialog destructive phải nói rõ đối tượng bị tác động.",
            "Dừng tác vụ là yêu cầu nghiệp vụ, không chỉ ẩn spinner. Worker phải không công bố kết quả sau khi cancellation có hiệu lực. Cần kiểm thử race giữa cancel, retry, sửa dữ liệu và hoàn tất model.",
        ],
        table=(
            ["Tình huống", "Phản hồi UI", "Hành động"],
            [
                ["Provider timeout", "Thẻ lỗi giữ câu hỏi", "Thử lại / sửa câu hỏi"],
                [
                    "Nguồn lỗi quyền",
                    "Nói tài liệu không còn truy cập",
                    "Quay lại / đăng nhập",
                ],
                ["Tải tiếp lỗi", "Giữ phần nội dung đã mở", "Thử tải tiếp"],
                [
                    "Xóa/khôi phục",
                    "Xác nhận và kết quả rõ",
                    "Khôi phục nếu còn trong trash",
                ],
            ],
        ),
    ),
    P(
        "Responsive, bàn phím và tải nhận thức",
        [
            "Desktop giữ nội dung và chat cạnh nhau. Khi không đủ chiều rộng, chuyển panel thành tab tài liệu/hỏi đáp thay vì nén cả hai tới mức không đọc được. Sidebar mobile mở như drawer và có cách đóng rõ.",
            "Bảng rộng cuộn trong vùng riêng, không làm toàn viewport kéo ngang. File Word/PDF có fit-width và zoom; khi chuyển tab cần giữ vị trí đọc. UI tài liệu gốc có thể giữ nền trắng ngay cả trong dark theme để bảo toàn khả năng đọc.",
            "Bàn phím: thứ tự focus theo nhiệm vụ, phím Escape đóng dialog/menu, focus quay về nút mở. Trích dẫn và điều khiển icon có nhãn. Chuyển thứ tự file không chỉ phụ thuộc kéo thả; trạng thái selected/loading/error có chữ hoặc hình dạng.",
            "Cognitive load: giảm menu trùng, giữ tên tài liệu gần vùng làm việc, dùng recognition thay vì bắt nhớ trang/giá trị. Hiệu ứng 150–250 ms, tắt chuyển động không cần thiết khi prefers-reduced-motion. Chưa có tuyên bố chứng nhận accessibility toàn sản phẩm.",
        ],
        "layout",
    ),
    P(
        "Kiến trúc phần mềm hỗ trợ trải nghiệm",
        [
            "Frontend React/Vite tổ chức theo feature và shared component. FastAPI cung cấp API cho tài khoản, dự án, file, chat và nguồn. API và worker dùng chung codebase domain/application; worker là process riêng, không phải một frontend thứ hai.",
            "PostgreSQL là nguồn sự thật cho metadata, owner, chat, jobs và revisions khi chọn profile postgres. Cloudflare R2 giữ file gốc và artifact lớn. Máy chạy backend có cache xử lý có giới hạn; cache không thay bản gốc bền vững.",
            "Browser cache giữ bytes/metadata/anchor có scope theo tài khoản, tài liệu và phiên bản. Không cache vô hạn mọi PDF; không giữ signed URL như URL vĩnh viễn. Signed URL hết hạn phải xin lại theo quyền hiện tại.",
            "Docling đọc văn bản/bảng và vị trí; chart tool có thể dùng DePlot hoặc backend Gemini chart theo cấu hình; model hỏi đáp dùng provider đã chọn. Không khẳng định các provider được nối cùng lúc hoặc tất cả gọi ở mọi câu hỏi.",
        ],
        "architecture",
    ),
    P(
        "Dữ liệu bền vững, quyền và giao tiếp",
        [
            "Bốn ranh giới cần trình bày: client gửi ý định, API kiểm owner/scope, worker chỉ đọc nguồn đã được cấp, storage trả object đúng quyền. Backend không tin owner_id do browser/model tự cung cấp.",
            "Database giữ IDs, quan hệ, trạng thái, decimal, revisions và pointer/hash của artifact; R2 giữ file nặng và nội dung artifact. Các đoạn evidence được chọn hoặc snapshot có thể vẫn cần cho lineage. Không mô tả là database chỉ lưu URL hoặc tuyệt đối không lưu text.",
            "Upload direct dùng presigned URL khi profile/capability cho phép: xin upload intent, PUT object, complete và validation job rồi mới publish. Demo local dùng upload qua API và file local. Hai profile có mục đích khác nhau, không lấy offline làm bằng chứng cloud an toàn.",
            "Lưu trữ/khôi phục là vòng đời tài liệu; purge object và bản ghi cần protocol có kiểm quyền và retry. Kiểm tra persistence bằng reload/restart + API/DB readback, không chỉ thấy toast thành công.",
        ],
        "storage",
    ),
    P(
        "Thiết kế đánh giá HCI và hiệu năng",
        [
            "Chưa có số SUS, tỉ lệ hoàn thành tác vụ hoặc khảo sát người dùng thật. Bộ nộp kèm protocol, task cards và CSV trống để nhóm tự tiến hành, không điền dữ liệu giả làm kết quả.",
            "Đề xuất 6–8 người đúng persona, mỗi người làm 5 tác vụ: mở/tìm file, hỏi và xác nhận nguồn, quay lại vị trí sau đổi file, khôi phục sau lỗi, kiểm tra số sửa. Counterbalance thứ tự tài liệu; ghi phần được trợ giúp và lý do thất bại.",
            "Metric: task success = số hoàn tất không trợ giúp / số lượt hợp lệ; time-on-task tính từ đọc task tới xác nhận kết quả; số lỗi/click thừa; SEQ 1–7 sau từng task; phỏng vấn sau buổi. Với SUS, dùng bộ 10 câu chuẩn, tính riêng từng người và công bố mẫu/cách tính, không gọi điểm 0–100 là phần trăm.",
            "Đo kỹ thuật riêng: input→pending paint, submit→202, queue wait, provider, validate/publish, file switch→render và click citation→visible. Nêu n, môi trường, file size/pages, cold/warm cache, median/p95 nếu đủ mẫu. Không lấy một request để suy p95.",
        ],
        "metrics",
    ),
    P(
        "Kết quả kỹ thuật và điều chưa chứng minh",
        [
            "Snapshot kiểm thử ngày 11/12/2026 trên nhánh feature: 444 frontend test qua trong 60 file; backend unit/contract/session API 880 qua, 4 skip; reference flow 13 qua. Build production thành công, còn cảnh báo main chunk khoảng 644,5 kB. Đây là bằng chứng kiểm thử code, không phải kết quả usability.",
            "Bốn skip: fixture báo cáo S2 ngoài checkout, Tesseract chưa cài, pdfplumber chưa cài và Windows memory isolation được hoãn. Không viết “tất cả test đều pass” mà bỏ qua các lớp chưa chạy.",
            "Live hai mẫu được cho phép: native liệt kê đủ 9/9 mục trong lượt so sánh. PDF nhiều cột vẫn sai câu hỏi lớn nhất khi thay context bằng PDFium dù số ký tự lỗi giảm. Vì vậy fallback toàn văn PDFium giữ opt-in, prompt experimental không bật mặc định.",
            "Log hai request báo lỗi cũ: API mất khoảng 11–15 s trước phản hồi nhận câu hỏi; model khoảng 1,5–3,5 s. Không kết luận prompt là nguyên nhân duy nhất. Chưa có p50/p95 đại diện hay số liệu cải thiện năng suất người dùng.",
        ],
        "results",
    ),
    P(
        "Hạn chế, bài học và thứ tự cải tiến",
        [
            "Hạn chế P0: độ trễ nhận câu hỏi, đọc layout đa cột và gắn nhãn/số, kiểm chứng semantic sau citation. Một quote đúng chuỗi chưa đủ để xác nhận kết luận đúng. Cần đo và sửa ở đúng chặng trước khi tối ưu spinner.",
            "Ưu tiên gần: profile load session/sync graph/commit/queue, cắt replay không cần thiết nhưng giữ transaction và idempotency. Sau đó mở rộng tập đánh giá có ground truth, kiểm nhãn–số/đơn vị/kỳ và xác minh câu trả lời sau sửa dữ liệu.",
            "UI cần nghiệm thu thật trên desktop/mobile với file dài, font tiếng Việt, menu/dialog và bàn phím. Browser DOM test không chứng minh pixel tốt trên mọi máy. Word/Excel giữ định dạng tốt hơn nhưng không thay thế Office hoàn chỉnh.",
            "Bài học HCI: visibility của trạng thái phải phản ánh hệ thống thật; quyền dừng phải có hiệu lực backend; cache phải giữ đúng scope và quyền; trình bày hạn chế rõ giúp người dùng quyết định có cần kiểm nguồn. Mở rộng tính năng cần đo hiệu quả tác vụ thay vì chỉ làm giao diện phức tạp.",
        ],
        table=(
            ["Ưu tiên", "Công việc", "Bằng chứng cần có"],
            [
                [
                    "P0",
                    "Giảm thời gian nhận câu hỏi",
                    "Trace từng chặng và benchmark nhiều lần",
                ],
                [
                    "P0",
                    "Gắn đúng nhãn–số đa cột",
                    "Bộ câu hỏi có ground truth và nguồn",
                ],
                ["P1", "Nghiệm thu reader đa thiết bị", "Video/browser checklist"],
                [
                    "P1",
                    "Native calculator/visual v2",
                    "Value refs, Decimal, lineage, UI tương tác",
                ],
            ],
        ),
    ),
    P(
        "Bàn giao, tái lập và tài liệu tham khảo",
        [
            "Mã nguồn đầy đủ: "
            + GITHUB
            + " . PR nội dung reader: "
            + GITHUB
            + "/pull/20 . Bản báo cáo ghi theo commit db8bde5; người chạy cần checkout đúng nhánh/commit để thấy cùng tính năng.",
            "Chạy local không key: cài Python/Node và dependency theo README; mở hai terminal chạy python scripts/start_local_demo.py api và python scripts/start_local_demo.py web. Dữ liệu nằm ở runtime/local-demo; không có tài khoản cloud/job bền hoặc LLM thật trong profile này.",
            "Chạy đầy đủ: tạo PostgreSQL/Supabase, bucket R2 riêng, cấu hình DATABASE_URL/R2/provider keys ở .env, migrate database mới và bật API+worker+web. Không chạy migration thu gọn trên DB có dữ liệu nếu chưa backup và đọc hướng dẫn cutover.",
            "Phân công chia đều: TV1 giao diện/HCI; TV2 backend/persistence; TV3 đọc tài liệu/locator; TV4 AI/citation/đánh giá. Mỗi thành viên cần giải thích một luồng đầy đủ và biết giới hạn hiện tại, không chỉ biết file mình sửa.",
            "Nguồn ngoài: Nielsen Norman Group, 10 usability heuristics và response time limits; W3C WCAG 2.2 contrast/target size. Danh mục link đầy đủ trong SOURCES.md của bộ nộp. Các ngưỡng HCI trong báo cáo là tiêu chí thiết kế/đánh giá, không phải tuyên bố đã đạt chứng nhận.",
        ],
        table=(
            ["Tài liệu tham khảo", "Đường dẫn"],
            [
                ["Source code và cài đặt", "https://github.com/congvn66/TTNM"],
                [
                    "Nielsen: usability heuristics",
                    "https://www.nngroup.com/articles/ten-usability-heuristics/",
                ],
                [
                    "Nielsen: response times",
                    "https://www.nngroup.com/articles/response-times-3-important-limits/",
                ],
                [
                    "WCAG: contrast minimum",
                    "https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html",
                ],
                [
                    "WCAG: target size",
                    "https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html",
                ],
                [
                    "Kết quả và giới hạn trong repo",
                    "docs/PLAN/31-reader-and-prompt-regression-review.md",
                ],
            ],
        ),
    ),
]

SLIDES = [
    (
        "Đọc báo cáo, kiểm chứng ngay tại nguồn",
        15,
        "SourceLens cho môn Tương tác người máy",
        "overview",
        [],
        "Mở đầu bằng tình huống cần biết một số có đúng nguồn hay không. Giới thiệu hệ thống đọc tài liệu cạnh hội thoại, không hứa AI luôn đúng.",
    ),
    (
        "Phân công của nhóm",
        30,
        "4 thành viên, phân bổ 25% mỗi người",
        None,
        [m["name"] + ": " + m["work"] for m in TEAM],
        TEAM_NOTE
        + " Người thuyết trình có thể bàn giao theo các phần UI, backend, extraction và AI/đánh giá.",
    ),
    (
        "Tìm được câu trả lời vẫn cần kiểm chứng",
        40,
        "Người dùng cần biết ý nào dựa trên đoạn hoặc ô nào",
        "journey",
        [
            "Tìm lại nguồn sau nhiều lượt hỏi rất tốn thao tác.",
            "Chờ lâu và không rõ trạng thái làm giảm khả năng kiểm soát.",
        ],
        "Mô tả chi phí chuyển công cụ và việc kiểm chứng. Đây là lập luận theo bài toán và phản hồi dự án, chưa phải khảo sát định lượng.",
    ),
    (
        "Hai nhu cầu định hướng tương tác",
        35,
        "Persona giả định, sẽ kiểm chứng bằng nghiên cứu người dùng",
        "personas",
        [
            "Sinh viên: cần trích dẫn đúng khi viết bài.",
            "Người tổng hợp: cần số, kỳ, đơn vị và lịch sử sửa.",
        ],
        "Không nói nhóm đã phỏng vấn hai người cụ thể. Giải thích quyết định UI xuất phát từ nhu cầu, không từ sở thích màu sắc.",
    ),
    (
        "Một luồng đọc, hỏi và đối chiếu",
        45,
        "Mọi bước chờ hoặc lỗi đều có đường đi tiếp",
        "flow",
        [],
        "Đi qua từng nút. Nhấn nhánh lỗi giữ câu hỏi và retry, nguồn lỗi không làm mất câu trả lời. Luồng hiện tại vẫn có xử lý tài liệu ở upload.",
    ),
    (
        "Tài liệu và hội thoại trong cùng ngữ cảnh",
        45,
        "Tên file, vị trí đọc và câu hỏi luôn gắn với nhau",
        "ui-workspace",
        [
            "Dự án phẳng, ít điều hướng trùng.",
            "Word, Markdown, Excel có reader theo định dạng.",
        ],
        "Cho người xem thấy screenshot thật profile offline. Nêu rõ ảnh này chứng minh UI, không chứng minh cloud hay model thật.",
    ),
    (
        "Căn cứ có thể mở và kiểm tra",
        50,
        "Từ một ý trả lời tới đúng vùng hoặc ô nguồn",
        "evidence",
        [
            "Locator theo định dạng, gắn phiên bản.",
            "PDF dùng nhiều fragment, không tô tràn qua cột.",
        ],
        "Giải thích source reference chung nhưng không ép Word/Excel thành tọa độ PDF. Chuỗi quote đúng chưa đủ bảo đảm semantic đúng.",
    ),
    (
        "Chờ có phản hồi và có quyền dừng",
        45,
        "Tách phản hồi thao tác khỏi thời gian xử lý AI",
        "states",
        [
            "Câu hỏi xuất hiện ngay, tài liệu vẫn đọc được.",
            "Dừng, thử lại và sửa câu hỏi giữ đúng timeline.",
        ],
        "Nêu đây là async job/status, không tự nhận token streaming. Cancel phải chặn publish trễ ở worker, không chỉ ẩn spinner.",
    ),
    (
        "Quy chuẩn giúp thao tác nhất quán",
        30,
        "Token màu, typography và trạng thái có vai trò rõ",
        "tokens",
        [],
        "Dẫn chứng accent cho hành động, màu cảnh báo/lỗi kèm chữ. Không dùng jargon database/provider trong luồng người dùng. Theme tài liệu gốc không nhất thiết đảo màu.",
    ),
    (
        "Giữ khả năng đọc trên màn hình nhỏ",
        35,
        "Chuyển panel theo nhiệm vụ, giữ anchor và draft",
        "layout",
        [
            "Desktop: tài liệu cạnh chat.",
            "Mobile: tab đọc/hỏi đáp, sidebar thành drawer.",
        ],
        "Mô tả keyboard, focus và vùng bảng cuộn riêng. Nêu đây là tiêu chí cần nghiệm thu browser, không chỉ test DOM.",
    ),
    (
        "Kiến trúc phục vụ tương tác bất đồng bộ",
        40,
        "API, worker và storage có trách nhiệm riêng",
        "architecture",
        [],
        "Nêu React/FastAPI/worker/PostgreSQL/R2. Queue không làm model nhanh hơn. Local JSON là profile thử UI tách biệt, không là kiến trúc multi-user production.",
    ),
    (
        "Đánh giá bằng tác vụ và trace",
        50,
        "Phân biệt kiểm thử code, AI và usability",
        "results",
        [
            "444 frontend, 880 backend qua trong snapshot 11/12.",
            "Chưa có SUS hay tỉ lệ hoàn thành tác vụ của người dùng.",
        ],
        "Giải thích 4 skip. Giới thiệu protocol 6–8 người, success/time/SEQ và phân rã latency. Không suy ra UX tốt từ số test.",
    ),
    (
        "Hai hạn chế cần ưu tiên",
        40,
        "Latency nhận câu hỏi và hiểu đúng layout đa cột",
        "metrics",
        [
            "API nhận câu hỏi từng mất 11–15 giây trong log lỗi.",
            "PDF nhiều cột vẫn có ca so sánh sai.",
        ],
        "Không đổ hết cho prompt. Cần đo DB/sync/queue riêng và đánh giá nhãn–số có ground truth. Bản PDFium toàn văn vẫn opt-in.",
    ),
    (
        "Kiểm chứng nguồn là trọng tâm của SourceLens",
        30,
        GITHUB,
        "overview",
        [
            "Đọc, hỏi và đối chiếu trong một không gian.",
            "Bộ mã nguồn và hướng dẫn local/cloud có trong repository.",
        ],
        "Kết thúc khoảng 8 phút 50 giây, còn thời gian chuyển cảnh. Mời hỏi đáp về HCI, persistence, extraction và AI. Nhóm không nhận các backlog là đã hoàn tất.",
    ),
]

SHOTS = [
    (
        "00:00–00:15",
        "Vấn đề và mục tiêu",
        "Mở khung toàn app, tên SourceLens và báo cáo mẫu.",
        "Khi đọc báo cáo, một câu trả lời nhanh chưa đủ. Chúng ta cần biết thông tin nằm ở đâu và có đúng kỳ, đơn vị hay không.",
    ),
    (
        "00:15–00:35",
        "Chọn dự án và tài liệu",
        "Mở dự án, thêm báo cáo mẫu, chỉ tên file và vùng đọc.",
        "SourceLens đặt tài liệu và hội thoại cạnh nhau. Tôi chọn báo cáo trong dự án để bắt đầu đọc và đặt câu hỏi.",
    ),
    (
        "00:35–00:55",
        "Hỏi và chờ có kiểm soát",
        "Nhập câu hỏi, Enter, chỉ pending và nút dừng.",
        "Câu hỏi xuất hiện ngay trong cuộc trò chuyện. Trong lúc hệ thống xử lý, tôi vẫn có thể đọc báo cáo và dừng tác vụ nếu cần.",
    ),
    (
        "00:55–01:20",
        "Câu trả lời và vùng căn cứ",
        "Bấm trích dẫn, zoom vùng nguồn.",
        "Câu trả lời chia ý rõ. Khi chọn nguồn, trình đọc đưa tôi tới đúng vùng để kiểm tra nhãn, kỳ và con số. Đây là bước xác nhận, không chỉ xem số trang.",
    ),
    (
        "01:20–01:40",
        "Sửa số và lịch sử",
        "Chỉ quay nếu luồng PDF đã qua preflight; nếu chưa, dùng sơ đồ có nhãn thiết kế.",
        "Ở luồng được hỗ trợ, sửa số tạo phiên bản mới với giá trị trước và sau. Dữ liệu gốc được giữ, câu trả lời liên quan cần được cập nhật.",
    ),
    (
        "01:40–02:00",
        "Định dạng khác và giữ ngữ cảnh",
        "Mở Word/Markdown/Excel, quay lại PDF.",
        "Mỗi định dạng có cách đọc phù hợp. Khi quay lại tài liệu cũ, hệ thống cố gắng giữ vị trí đọc và bản nháp câu hỏi để tránh mất ngữ cảnh.",
    ),
    (
        "02:00–02:20",
        "Phục hồi lỗi",
        "Dùng môi trường thử, tái hiện lỗi có kiểm soát và thử lại.",
        "Nếu tác vụ thất bại, câu hỏi vẫn còn. Thông báo cho biết việc gì chưa xong và cung cấp đường thử lại, thay vì reset cả cuộc trò chuyện.",
    ),
    (
        "02:20–02:40",
        "HCI và đánh giá",
        "Đưa sơ đồ trạng thái và bảng metric lên màn hình.",
        "Nhóm đánh giá khả năng hoàn thành tác vụ, thời gian và khả năng mở đúng nguồn. Số test kỹ thuật được báo riêng với kết quả nghiên cứu người dùng.",
    ),
    (
        "02:40–03:00",
        "Giới hạn và Github",
        "Hiện URL, hướng dẫn chạy, các hạn chế ngắn.",
        "Hệ thống còn hạn chế về độ trễ và một số báo cáo nhiều cột. Mã nguồn, cấu hình local và cloud, cùng checklist kiểm thử được cung cấp trên GitHub.",
    ),
]
