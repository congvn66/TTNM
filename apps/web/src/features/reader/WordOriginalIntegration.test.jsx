/** @vitest-environment jsdom */
import JSZip from "jszip";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

const { loadBytes, requestMock } = vi.hoisted(() => ({
  loadBytes: vi.fn(),
  requestMock: vi.fn(),
}));
vi.mock("./documentBytes.js", () => ({ loadDocumentBytes: loadBytes }));
vi.mock("../../shared/api/client.js", () => ({
  API: "http://localhost:8000",
  request: requestMock,
}));
// Deliberately use the installed renderer, not a renderAsync mock.
import { SourceViewer } from "./SourceViewer.jsx";
import { WORD_FRAME_HTML } from "./WordOriginalViewer.jsx";

const W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";

async function formattedDocument() {
  const zip = new JSZip();
  zip.file(
    "[Content_Types].xml",
    `<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/><Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/></Types>`,
  );
  zip.file(
    "_rels/.rels",
    `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rDocument" Type="${R}/officeDocument" Target="word/document.xml"/></Relationships>`,
  );
  zip.file(
    "word/_rels/document.xml.rels",
    `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rStyles" Type="${R}/styles" Target="styles.xml"/><Relationship Id="rHeader" Type="${R}/header" Target="header1.xml"/><Relationship Id="rFooter" Type="${R}/footer" Target="footer1.xml"/></Relationships>`,
  );
  zip.file(
    "word/styles.xml",
    `<w:styles xmlns:w="${W}"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/><w:sz w:val="24"/></w:rPr></w:rPrDefault></w:docDefaults><w:style w:type="paragraph" w:styleId="ReportTitle"><w:name w:val="Report Title"/><w:pPr><w:jc w:val="center"/></w:pPr><w:rPr><w:b/><w:color w:val="123456"/><w:sz w:val="40"/></w:rPr></w:style></w:styles>`,
  );
  zip.file(
    "word/header1.xml",
    `<w:hdr xmlns:w="${W}"><w:p><w:r><w:t>Đầu trang theo bản gốc</w:t></w:r></w:p></w:hdr>`,
  );
  zip.file(
    "word/footer1.xml",
    `<w:ftr xmlns:w="${W}"><w:p><w:r><w:t>Cuối trang theo bản gốc</w:t></w:r></w:p></w:ftr>`,
  );
  zip.file(
    "word/document.xml",
    `<w:document xmlns:w="${W}" xmlns:r="${R}"><w:body>
    <w:p><w:pPr><w:pStyle w:val="ReportTitle"/></w:pPr><w:r><w:t>Báo cáo định dạng gốc</w:t></w:r></w:p>
    <w:p><w:r><w:rPr><w:rFonts w:ascii="Arial"/><w:i/><w:sz w:val="32"/><w:color w:val="008800"/></w:rPr><w:t>Văn bản 16pt nghiêng</w:t></w:r></w:p>
    <w:tbl><w:tblPr><w:tblW w:w="7200" w:type="dxa"/><w:tblBorders><w:bottom w:val="double" w:sz="8" w:color="A00000"/></w:tblBorders></w:tblPr><w:tblGrid><w:gridCol w:w="3600"/><w:gridCol w:w="3600"/></w:tblGrid>
      <w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/><w:shd w:fill="1E40AF"/></w:tcPr><w:p><w:r><w:rPr><w:b/><w:color w:val="FFFFFF"/></w:rPr><w:t>Kết quả kinh doanh</w:t></w:r></w:p></w:tc></w:tr>
      <w:tr><w:tc><w:p><w:r><w:t>Doanh thu</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>0</w:t></w:r></w:p></w:tc></w:tr>
    </w:tbl>
    <w:p><w:r><w:br w:type="page"/></w:r></w:p><w:p><w:r><w:t>Nội dung trang hai</w:t></w:r></w:p>
    <w:sectPr><w:headerReference w:type="default" r:id="rHeader"/><w:footerReference w:type="default" r:id="rFooter"/><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720"/></w:sectPr>
  </w:body></w:document>`,
  );
  return zip.generateAsync({ type: "uint8array" });
}

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("renders real OOXML with original styles, merged tables, margins, headers, footers and manual page breaks", async () => {
  const bytes = await formattedDocument();
  const original = bytes.slice();
  loadBytes.mockResolvedValue(bytes.buffer);
  render(
    <SourceViewer
      report={{
        id: "original",
        sessionId: "chat",
        source_format: "docx",
        file_name: "Original.docx",
        extraction_status: "queued",
      }}
      onFocus={vi.fn()}
      onClearFocus={vi.fn()}
    />,
  );
  const frame = screen.getByTitle("Bản gốc Original.docx");
  frame.contentDocument.open();
  frame.contentDocument.write(WORD_FRAME_HTML);
  frame.contentDocument.close();
  fireEvent.load(frame);
  await waitFor(() => expect(frame.style.visibility).toBe("visible"), {
    timeout: 6000,
  });
  const doc = frame.contentDocument;
  const pages = doc.querySelectorAll("section.sl-word");
  expect(pages.length).toBe(2);
  expect(pages[0].style.width).toBe("595.3pt");
  expect(pages[0].style.paddingTop).toBe("72pt");
  expect(doc.querySelector("header").textContent).toContain(
    "Đầu trang theo bản gốc",
  );
  expect(doc.querySelector("footer").textContent).toContain(
    "Cuối trang theo bản gốc",
  );
  const run = [...doc.querySelectorAll("article span")].find(
    (node) => node.textContent === "Văn bản 16pt nghiêng",
  );
  expect(run.style.fontSize).toBe("16pt");
  expect(run.style.fontStyle).toBe("italic");
  expect(run.style.color).toBe("rgb(0, 136, 0)");
  expect(doc.querySelector("table td").colSpan).toBe(2);
  expect(doc.querySelector("table td").style.backgroundColor).toBe(
    "rgb(30, 64, 175)",
  );
  expect(doc.getElementById("word-styles").textContent).toContain(
    "ReportTitle".toLowerCase(),
  );
  expect(
    doc.querySelector('meta[http-equiv="Content-Security-Policy"]'),
  ).not.toBeNull();
  expect(document.querySelector(".sl-word")).toBeNull(); // File styles/content stay in the frame.
  expect(requestMock).not.toHaveBeenCalled(); // Viewing never waits for extraction.
  expect(bytes).toEqual(original); // The original uploaded ZIP is never modified.
});
