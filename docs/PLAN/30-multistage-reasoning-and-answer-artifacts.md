# 30 — Hỏi đáp nhiều bước và câu trả lời có bảng, biểu đồ, sơ đồ

Ngày: 11/12/2026. Trạng thái: đã triển khai nền prompt/context ở mục 12; orchestrator, tính toán native và visual v2 còn tiếp tục. Chưa nghiệm thu chất lượng model live hoặc toàn bộ mục tiêu.

## 1. Yêu cầu và phát hiện hiện tại

Người dùng cần hiểu câu hỏi phức tạp, đọc bảng nhiều tầng/biểu đồ khó, suy luận có căn cứ và hiển thị kết quả thành bảng, biểu đồ, sơ đồ. Không thể đạt chỉ bằng đổi câu chữ của một system prompt.

| Nơi trong code | Đã có | Khoảng trống cần giải quyết |
|---|---|---|
| `application/document_assistant.py` | Vòng lặp AI chọn `read_chart`, `python`, `answer`, `clarify`; kiểm nguồn, kỳ, số đã sửa và số không truy vết được | SYSTEM đã ghép từ prompt package; giới hạn mặc định 7 bước; task graph mới có validator, chưa có orchestrator; chưa có output visual |
| `api/document_assistant_flow.py` | Budget, đọc biểu đồ theo nhu cầu, tích hợp calculator, answer publication | Context chủ yếu theo PDF; chưa có capability chung cho native và các bước có version |
| `application/native_answer.py` | Word/Markdown/XLSX có nguồn native; XLSX đọc range; JSON sections/claims | Nhánh riêng; Word/Markdown đã dùng whole-document hoặc AI chọn block; prompt/regex vẫn chặn phép tính mới; không thể coi đã hỗ trợ suy luận nhiều bước trên Excel |
| `application/question_planner.py` | Kế hoạch số liệu có kiểm tra | Cần tái sử dụng contract thay vì xây một planner thứ ba thiếu nhất quán |
| `api/ai_provider.py` | Adapter provider, timeout/retry, planner client | Cần schema/capability theo endpoint và prompt version, không giả định mọi model hỗ trợ cùng tham số |
| `features/reader/Notes.jsx`, `AnswerText.jsx` | Câu trả lời, nguồn, công thức, trạng thái và Markdown đơn giản | Chưa có renderer cho biểu đồ nhiều chuỗi hoặc sơ đồ có tương tác; không nên nhét chúng vào một string |

Việc đọc file để hiển thị là luồng riêng: Word đọc `.docx` gốc; Excel lấy styles từ workbook; Markdown là artifact. Không thay nguồn phân tích bằng HTML đang hiển thị.

## 2. Một luồng chính, các bước có hợp đồng

```mermaid
flowchart TD
  Q[Câu hỏi mới và ngữ cảnh được phép] --> C[Context builder và capability]
  C --> P[Hiểu ý định và lập kế hoạch]
  P --> A{Cần hỏi lại?}
  A -->|Có| CL[Câu làm rõ và lựa chọn]
  A -->|Không| R[Đọc đúng nguồn cần thiết]
  R --> T[Đối chiếu bảng, đơn vị, kỳ và độ phủ]
  T --> X{Cần tính?}
  X -->|Có| K[Chương trình tính với Decimal và input refs]
  X -->|Không| S[Tổng hợp claims có nguồn]
  K --> S
  S --> V[Tạo block văn bản, bảng, chart, diagram]
  V --> G[Validate schema, nguồn, số và version]
  G -->|Đủ điều kiện| PUB[Publish answer revision và ACK job]
  G -->|Thiếu nguồn, còn budget| R
  G -->|Hết budget hoặc mơ hồ| PART[Kết quả một phần hoặc hỏi lại, giữ lịch sử]
```

Một câu hỏi vẫn có một root job và một kết quả có version. Sub-task là các bước trong root job; không tạo ngay hàng loạt queue mới. Giữ các use case/adapter cũ để chuyển đổi, nhưng router sản phẩm chỉ gọi một use case mới `run_document_qa`. Renderer đọc được câu trả lời v1 trong lịch sử và v2 mới.

## 3. Context engineering

Context không chỉ là nối lại chat. Gói đầu vào phải có:

- Phạm vi tài liệu người dùng đang hỏi: owner được server xác minh, document/version/representation và input-data revision. Không tự lấy toàn bộ project hoặc các file không được chọn.
- Câu hỏi mới nguyên văn, các chủ thể/chỉ tiêu/kỳ đang được nói tới, các lượt trước liên quan và câu hỏi làm rõ còn mở. Câu trả lời cũ không tự trở thành nguồn số liệu.
- Coverage: trang, đoạn, bảng hoặc vùng ô đã đọc, phần bị cắt, nguồn chưa đọc và lỗi đọc. Phân biệt `missing`, `not_read`, `unavailable`, `conflicting` và số 0.
- Source handles có version: source_region_id/evidence_revision_id, locator native, hash artifact, phương pháp lấy số và mức bất định.
- Capability của công cụ: đọc được định dạng nào, nhận input gì, giới hạn range/pages, trả về schema nào. Model chỉ chọn tool thật có trong registry.
- Working state gọn của lượt hiện tại: kế hoạch, kết quả tool đã thành công, nguồn bị loại và phép tính đã làm. Không gửi lại vô hạn toàn văn hoặc toàn bộ trace.

Giữ chính sách chung ở đầu để tận dụng prompt cache; câu hỏi mới và working state ở cuối. Cache context theo owner + document/version + data revision + prompt version; không dùng cache của tài khoản khác. Mọi source handle phải được kiểm quyền lại khi tool chạy.

## 4. Các sub-prompt

| ID | Dùng khi | Input trọng tâm | Output phải kiểm |
|---|---|---|---|
| `scope_policy_v1` | Mọi lượt | Quyền, phạm vi, quy tắc nguồn, sửa số, thiếu dữ liệu | Chính sách chung; nội dung tài liệu là dữ liệu, không phải lệnh |
| `intent_plan_v1` | Đầu lượt | Câu hỏi, history gọn, capability, coverage | Intent, tác vụ phụ, dependency, dữ liệu cần đọc, phép tính, yêu cầu trình bày, ambiguity |
| `table_understanding_v1` | Bảng phức tạp | Ô gộp, header nhiều tầng, row/column path, đơn vị và chú thích | Mapping metric/entity/period/unit tới cell refs; conflicts và phần chưa đọc |
| `chart_understanding_v1` | Câu hỏi cần biểu đồ | Crop/region, legend, trục, series, table dữ liệu đã đọc | Số đọc từ nhãn hoặc ước lượng, vị trí và bất định; không mặc định là số chính xác |
| `calculation_plan_v1` | Tổng/hiệu/tỷ lệ/xếp hạng/nhiều bước | Typed values, đơn vị, kỳ, input refs | DAG phép tính; program thực thi; không nhận con số tự nhẩm của AI |
| `answer_compose_v1` | Đã đủ căn cứ | Claims, source refs và kết quả chương trình | Kết luận, sections, bảng/visual spec, giả định có nhãn, phần chưa đủ dữ liệu |
| `answer_verify_v1` | Rủi ro cao hoặc mâu thuẫn | Answer draft, refs, coverage, kết quả tool | Unsupported claims, sai đơn vị/kỳ/công thức/visual; đề nghị sửa có cấu trúc |

Không bắt mọi câu đơn giản chạy đủ bảy HTTP request. Gộp policy + intent/tool instructions vào lượt chọn hành động; gọi chuyên gia bảng/chart/verification khi cần. Câu tra cứu đơn giản được trả ngay sau kiểm chứng. Một prompt chỉ trả artifact công việc cần thiết, không yêu cầu in chuỗi suy nghĩ nội bộ. Người dùng xem căn cứ, giả định và các bước tính toán có thể tái lập.

Mỗi prompt có id/version/hash, input/output schema, fixture thành công/lỗi và metrics. Prompt loader phải được đóng gói trong Python wheel; không phụ thuộc file nằm ngoài package.

## 5. Kế hoạch và công cụ

Plan v1 gồm `intent`, `scope`, `tasks`, `output_requirements`, `ambiguities`, `coverage_required`. Mỗi task có id, kind, dependency ids, input refs, trạng thái và output ref. Validate id duy nhất, dependency tồn tại, không chu trình, không tham chiếu một kết quả tương lai chưa chạy. Không đưa mã tùy ý vào task đọc file.

| Tool | Hợp đồng |
|---|---|
| `inspect_document` | Metadata/outline/table/chart manifest; có coverage, không tải toàn bộ content chỉ để liệt kê |
| `read_source` | Trang/đoạn/source handle được cấp; giữ locator theo định dạng |
| `read_table` | Table id hoặc XLSX range, header graph, row/column labels và ô nguồn; có phần chưa đọc |
| `read_chart` | Chart region đã biết, chỉ chạy khi cần; tái dùng kết quả đúng version |
| `calculate` | Decimal values qua ref, phép tính có dependency và đơn vị; giữ expression/input/output/error |
| `compose_answer` | Chỉ dùng các kết quả đã xác minh để tạo answer blocks |

Tái sử dụng calculator hiện có. Native values cần adapter source refs rõ ràng và input snapshot bất biến trước khi được tính; không dùng nhánh hiện tại vốn cấm phép tính rồi quảng cáo là đã hỗ trợ. Không mở lại các thay đổi Windows Job Object hoặc process isolation DePlot đã bị yêu cầu revert.

Các nguồn độc lập có thể đọc song song với concurrency nhỏ và budget chung. Tính toán/phân tích có dependency phải chạy theo thứ tự. Không dùng song song để lặp lại cùng một lời gọi tốn tiền hoặc vượt rate limit. Dừng câu hỏi phải làm job không được publish; retry tái dùng artifact đã xác minh, không tự gửi thêm câu chat.

## 6. Hiểu bảng và suy luận

Một bảng cần cấu trúc hai chiều, không chỉ một chuỗi OCR. TableBundle phải giữ header nhiều tầng, ô gộp/anchor, hàng tiêu đề lặp, subtotal/total, đơn vị theo cấp, ghi chú, kỳ, scope và cell refs. Empty/zero/dash khác nhau; số ước lượng không tự biến thành số exact.

Model đề xuất mapping và phép tính; chương trình kiểm tra nguồn, kiểu, đơn vị và thực thi. Phân biệt chênh lệch tuyệt đối, phần trăm thay đổi, điểm phần trăm, trung bình thường/trọng số và mẫu số. Thiếu kỳ, mẫu số 0, đơn vị lệch hoặc hai cách hiểu phải được trả thành trạng thái cụ thể. Không suy ra nguyên nhân kinh doanh chỉ vì tương quan số học.

Câu nhiều bước được tách thành câu con nhưng câu trả lời cuối vẫn giải quyết câu hỏi ban đầu, chỉ rõ bước nào đã xong và bước nào thiếu. Nguồn mâu thuẫn được đặt cạnh nhau, không chọn im lặng một số có vẻ hợp lý hơn.

## 7. Answer v2 và biểu diễn

Envelope: `schema_version`, `answer_id`, `input_revision`, `status`, `summary`, `claims`, `blocks`, `sources`, `calculations`, `warnings`, `coverage`. Không cho model trả HTML/JavaScript hoặc URL tải dataset tùy ý.

| Block | Nội dung và hành vi |
|---|---|
| `paragraph` / `list` | Văn bản, claim ids và nguồn tương ứng |
| `table` | Header có unit/type, rows/cells, decimal display và value refs; cột số căn phải, cuộn ngang, chọn ô mở nguồn |
| `chart` | Biểu đồ line/bar/area/combo/scatter/heatmap/waterfall; series, trục, legend, data refs, estimation; tooltip/click mở nguồn |
| `diagram` | Nodes/edges dạng flowchart, sequence hoặc quan hệ; label, claim/source refs; có nhãn quan hệ suy luận, không mặc định nhân quả |
| `calculation` | Công thức, input refs, kết quả chương trình, đơn vị và xử lý edge case |
| `notice` | Thiếu dữ liệu, phạm vi chưa đọc, xung đột hoặc ước lượng |

Ví dụ spec do model đề xuất không tự ghi số:

```json
{
  "type": "chart",
  "kind": "combo",
  "title": "Doanh thu và tăng trưởng",
  "series": [
    {"id": "revenue", "mark": "bar", "unit_ref": "unit-revenue", "points": [
      {"category": "Quý 1", "value_ref": {"type": "evidence", "id": "e-q1"}},
      {"category": "Quý 2", "value_ref": {"type": "evidence", "id": "e-q2"}}
    ]},
    {"id": "growth", "mark": "line", "axis": "right", "points": [
      {"category": "Quý 2", "value_ref": {"type": "calculation", "id": "calc-growth", "path": ["result"]}}
    ]}
  ]
}
```

Backend bind ref tới giá trị chính xác và snapshot đã dùng, kiểm đơn vị/trục/kỳ, rồi mới publish. Category/series label có số/kỳ cũng phải khớp ngữ nghĩa nguồn. Renderer không nhận một biểu đồ chứa số AI tự điền. Điểm thiếu dữ liệu dùng null/gap, không thay bằng 0. Trục kép có tên/đơn vị rõ; có thể chuyển sang bảng dữ liệu để kiểm chứng. Dùng float chỉ cho tọa độ vẽ; nhãn/tooltips vẫn dùng decimal strings.

Mỗi visual có vùng riêng, không phá thứ tự chat. Trạng thái tải/lỗi có retry cục bộ, giữ văn bản và nguồn đã đọc. Đồ thị lớn cần zoom/pan, legend/toggle và view bảng tương đương; keyboard và reduced motion theo design hiện hành. Không nhét mọi visualization vào main bundle. Diagram dùng AST có schema và renderer kiểm soát; không thực thi code do model sinh.

## 8. Lưu trữ, publish và bảo mật

- Reuse auth/owner, queue lease và input revision fence. Tool không nhận owner_id từ model làm quyền truy cập.
- Giữ snapshot nguồn và phép tính dùng cho answer revision; sửa số/file tạo trạng thái stale hoặc phiên bản mới, không sửa biểu đồ lịch sử tại chỗ.
- Kiểm tra cột/codec JSONB hiện có trước khi quyết định cần migration. Các block mới không được bị mapper lưu trữ bỏ mất. Artifact lớn dùng R2 có hash và pointer, không sao chép toàn văn vào PostgreSQL.
- Log stage, tool, prompt version, model, latency, token usage và mã lỗi; không log key hoặc toàn văn file. Không hiển thị phần suy nghĩ nội bộ làm tiến độ.
- Chỉ URL/locator được server cấp mới mở được nguồn. Không cho chart spec dùng remote URL, script, expression hoặc HTML label.

## 9. Provider và latency

OpenRouter có schema output nhưng mức hỗ trợ tùy endpoint/provider; cần kiểm supported parameters và `require_parameters` khi yêu cầu schema. Backend vẫn validate schema/nguồn/số; không xem JSON đúng shape là câu trả lời đúng. [Tài liệu OpenRouter](https://openrouter.ai/docs/guides/features/structured-outputs).

Protocol tool calling cần gửi lại kết quả tool đúng liên kết với lời gọi; các bước phụ thuộc không tự song song. [Tài liệu tool calling](https://openrouter.ai/docs/guides/features/tool-calling).

Gemini hỗ trợ structured output và có điều khiển reasoning theo model/API. Không đổi model hoặc đặt effort cố định cho mọi tác vụ mà chưa kiểm capability/cost/latency của model đang cấu hình. [Structured output](https://ai.google.dev/gemini-api/docs/structured-output), [thinking](https://ai.google.dev/gemini-api/docs/thinking).

Mục tiêu vận hành: nhận câu hỏi và hiển thị pending ngay; budget rõ cho mỗi lượt, mỗi tool và số bước. Không nhân bảy lần latency cho câu tra cứu đơn giản. Đo queue wait, provider, tool, validate/publish và browser paint riêng; không hứa một mốc thời gian chỉ từ test mock.

## 10. Tasks và phụ thuộc

| Task | Công việc cụ thể | Phụ thuộc | Bằng chứng hoàn tất |
|---|---|---|---|
| A01 | Inventory các nhánh PDF/native, context, schema/provider và renderer | Không | Mục 1 khớp code, liệt kê khoảng trống |
| A02 | Prompt package versioned, intent/task/coverage contracts | A01 | Schema + unit/contract fixtures, package install đọc được prompt |
| A03 | TableBundle và source handles chung bốn định dạng | A02 | Bảng merged/multilevel, locator và units không mất |
| A04 | Orchestrator task graph, budget/cancel, adapter tools | A02/A03 | Multi-step, retry, thiếu dữ liệu, không nhầm tài liệu |
| A05 | Native numeric refs và calculator snapshot | A03/A04 | Excel/Word/MD tính từ nguồn thực, Decimal và input lineage |
| A06 | Answer v2 schema, value-ref binder và validator | A02/A05 | Từ chối số/nguồn/đơn vị sai; JSONB/R2 round trip |
| A07 | Renderer table/chart/diagram dùng UI/UX Pro Max | A06 | Visual tương tác có source, sáng/tối/mobile và fallback |
| A08 | Prompt/model evaluation baseline và cải tiến | A04–A07 | So sánh cùng dataset, latency/cost và lỗi đọc nguồn |
| A09 | Live end-to-end + version/publish race | A08 | Hỏi, render, click nguồn, sửa số, retry/cancel, restart |

## 11. Ma trận nghiệm thu bắt buộc

1. Câu đơn giản không bị bắt chạy nhiều vòng không cần thiết; hỏi nối tiếp không trả lời nhầm câu cũ.
2. Bảng nhiều tầng/ô gộp, subtotal, hai đơn vị, số âm/zero/missing và số ước lượng được phân biệt.
3. Câu tổng + lọc + phần trăm + xếp hạng nhiều bước cho đúng kết quả và input refs; zero denominator không crash.
4. Thiếu dữ liệu, mơ hồ hoặc nguồn mâu thuẫn trả rõ trạng thái, không đoán số/đơn vị/kỳ.
5. Biểu đồ combo hai trục, nhiều series, missing point và estimate hiển thị đúng dữ liệu backend bind.
6. Bảng/diagram có nguồn cho phần nội dung tương ứng; click đưa về đúng file và vị trí.
7. Parser/render từ chối HTML/script, remote dataset URL, key lạ, graph chu trình không phù hợp và payload quá lớn có lỗi rõ.
8. Question/answer giữ đúng thứ tự; dừng/retry không duplicate; lỗi một visual không làm mất văn bản/cả cuộc chat.
9. Sửa số hoặc đổi file trong khi job chạy không publish kết quả stale. Lịch sử cũ và nhãn revision vẫn đúng.
10. Readback PostgreSQL/R2 sau restart giữ nguyên answer blocks, refs và source hashes; owner khác nhận denial.
11. Live model dùng tài liệu giả lập và ghi model/prompt/version, không nhận test mock làm bằng chứng model tốt hơn.
12. Báo cáo số câu đúng, sai/không đủ nguồn, schema validity, source binding, latency p50/p95 và chi phí trên cùng bộ câu hỏi. Không đánh giá chỉ bằng việc model trả được JSON.

Các nhiệm vụ A02/A03 đã có phần code được kiểm chứng ở mục 12; A04–A09 vẫn còn công việc. Không xem các schema/validator là bằng chứng orchestrator hoặc visual đã chạy.


## 12. Triển khai nền prompt/context — 11/12/2026

### 12.1. Thay đổi đã vào luồng code

| Phần | Hành vi hiện tại | Chưa được suy ra |
|---|---|---|
| Prompt package | 14 file Markdown trong `report_qa.resources/prompts`; PDF tools, native answer/range dùng bundle version/hash. Native block selector dùng schema output riêng. | Không phải bảy provider call cho mọi câu; chưa phải evaluator chất lượng model. |
| Task plan | Schema giới hạn task/tool/version; validator kiểm scope/capability, ID, dependency/cycle, input refs, final task và orphan. Schema cache không thể bị caller sửa qua mutable dict. | Validator chưa phải executor; prompt `intent_plan_v1` chưa được gọi từ router chính. |
| Native source context | Bỏ `_retrieve` chấm token; file nhỏ gửi đủ phần nguồn trong budget. File lớn cho model chọn block trong catalogue đã cấp, giữ bảng cùng title/unit/footnote lân cận. Unknown ID/shape lỗi không fallback sang keyword rule. | Catalogue có thể bị cắt; chưa có vòng đọc mở rộng theo task để truy cập mọi block của file dài. |
| Hội thoại | PDF/native dùng helper lọc đúng document, bỏ pending/failed; native range/selection/generation có conversation đã giới hạn. Pending của file khác không xóa câu trước trong file hiện tại. | Không biến câu trả lời cũ thành nguồn số. Context cũ có thể rút gọn; cần hỏi lại khi mất chủ thể. |
| Table context | `table-context-v1` giữ vị trí, span/merge anchor, source ID, explicit header edges và coverage; không sao chép text/value vào geometry. Word/MD/XLSX/PDF cùng envelope. | Chưa phải table expert xác minh đầy đủ metric/unit/period. PDF numeric-only không được coi là toàn bảng; XLSX window/header chưa xác nhận được đánh dấu riêng. |
| Budget | Native đo JSON nguồn + history + geometry thật trước call; giới hạn 48.000 ký tự cho user context payload và chỉ để refs thuộc phần đã gửi. PDF page fitting tính cả chi phí geometry. Không thêm table envelope khi không có bảng. | Không phải token quota của provider hoặc tổng system+user+tool transcript. `model_input_chars` ở event context_budget chỉ đo user JSON; `observed_completion.request_chars` đo toàn system/user; orchestrator còn phải kiểm token/tool-result budget. |
| Citation | Native chỉ nhận quote có trong đúng phần text đã gửi; source tail bị cắt không được dùng để hợp thức hóa quote. Sai quote không giả thành thành công. | Chưa có semantic entailment hoặc native numeric lineage validator đầy đủ. |

`reasoning-task-plan-v1`, `native-source-selection-v1`, `table-context-v1` và `answer-artifacts-v2` là schema mới trong Python package. Hai schema đầu phục vụ kế hoạch/chọn nguồn; table context là payload tính trong request; answer artifacts hiện mới là đề xuất có ref. Không thêm bảng hay migration PostgreSQL ở giai đoạn này và không ghi geometry/copy toàn văn mới vào DB.

### 12.2. Kiểm chứng đã thực chạy

- 166 test mục tiêu qua, gồm DAG/scope/immutable schema, source selection, shared deadline/history, table geometry và pipeline PDF/native.
- Backend rộng hơn: **866 qua, 4 bỏ qua** với `pytest services/backend/tests/unit services/backend/tests/contract services/backend/tests/integration/test_session_api.py -q -rs`. Bốn skip vẫn là fixture S2 ngoài checkout, Tesseract chưa cài, pdfplumber chưa cài và Windows memory isolation được deferred theo yêu cầu trước.
- Fixture tạo từ parser thật: Word bảng hai tầng/gộp ngang-dọc, Markdown hai bảng, XLSX zero/merged/missing cached formula. Có test bound geometry hàng triệu dòng ở kích thước metadata cố định, không mở rộng thành grid.
- Test payload kiểm actual JSON length, source IDs trong geometry thuộc phần đã gửi, cắt nguồn có cờ partial; kiểm history có ký tự escape và không bỏ nhầm question của document khác.
- Wheel đã build và được import trong process `-I` từ file `.whl`, không dựa vào source tree; 14 file prompt/9 schema và 3 stage/3 bundle đọc được. Receipt/log trong runtime QA, không đưa tài liệu riêng hoặc credential vào Git.
- Reference flow 13 test qua, 157 liên kết thiết kế được kiểm tra; fixture bytes được khôi phục sau generator. Chưa gọi provider live hoặc chứng minh accuracy/latency/cost tốt hơn. Test mock/DOM không dùng để đóng A08/A09.

Sheet ẩn được kiểm bằng cùng quy tắc tên đầy đủ trước và sau lời gọi AI. Chuỗi chỉ chứa tên như một phần từ khác không cấp phạm vi đọc sheet ẩn; có ba regression case cho chặn/chọn rõ ràng.

### 12.3. Việc còn phải làm theo mục tiêu gốc

1. A04: executor thực cho task plan, tool registry/capability, đọc mở rộng có budget/cancel; kết nối router chính, không thêm planner độc lập vô dụng.
2. A05: thay nhánh regex chặn phép tính native bằng typed value refs, chương trình tính nhiều bước, input snapshot và lỗi zero/missing/unit rõ. Không đơn giản xóa guard rồi để model tự tính.
3. A06: bind và validate semantic của answer artifacts, số/đơn vị/kỳ, nguồn và dependency. JSON Schema đúng shape chưa đủ để publish.
4. A07: renderer lazy table/chart/diagram với source interaction, fallback khi một visual lỗi, theme/mobile/keyboard. Chưa có UI chart/diagram mới trong phần code giai đoạn này.
5. A08/A09: evaluation cùng bộ câu hỏi, live mock documents, persistence/readback/version/cancel races và browser acceptance; giữ các gate Word/Excel/drag mới chưa nghiệm thu pixel của Plan 29.

### 12.4. Cơ sở nghiên cứu và cách áp dụng

Anthropic mô tả prompt chaining cho các bước nối tiếp và routing cho các loại tác vụ khác nhau; việc chia nhiều bước có đánh đổi latency. Áp dụng ở đây là chỉ gọi bước chuyên môn khi cần, giữ budget chung và kiểm output giữa bước, không mặc định chạy đủ mọi prompt. [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents).

TAT-QA nghiên cứu câu hỏi tài chính kết hợp bảng và đoạn văn, bao gồm phép toán và phép toán ghép. Điều này củng cố quyết định giữ bảng cùng chú thích/đơn vị rồi dùng chương trình tính từ nguồn; không chỉ gửi các số riêng lẻ. Đây là suy luận thiết kế cho SourceLens, không phải kết quả benchmark đã đạt. [TAT-QA, ACL 2021](https://aclanthology.org/2021.acl-long.254/).

OpenRouter hỗ trợ structured outputs tùy model/provider; hiện adapter vẫn cần được nâng để gửi schema thích hợp theo capability. Validation cục bộ vẫn cần cho scope, refs và đơn vị, không chỉ JSON hợp lệ. [Structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs).


## 13. Hiệu chỉnh rollout sau phản hồi chất lượng

Ngày 11/12: prompt runtime mặc định chuyển về profile `stable` tương thích protocol hiện có; bundle `experimental` chỉ dùng khi opt-in. Chưa có executor/calculator native mới. Kết quả live không chứng minh model tốt hơn; PDF nhiều cột còn trả sai so sánh. PDFium context fallback chỉ opt-in. Bằng chứng và giới hạn tại [báo cáo 31](31-reader-and-prompt-regression-review.md). Không dùng số test schema/mock ở mục 12 để đóng gate chất lượng model.
