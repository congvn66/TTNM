/** @vitest-environment jsdom */
import { afterEach, expect, it } from "vitest";
import { cleanup, render } from "@testing-library/react";
import { AnswerText, answerBlocks } from "./AnswerText.jsx";

afterEach(cleanup);

it("splits an answer into paragraphs and lists", () => {
  expect(answerBlocks("Doanh thu tăng:\n - Miền Bắc: 3.110\n - Miền Nam: 1.490\n\nCả hai miền tăng.\n1. Một\n2) Hai")).toEqual([
    { type: "p", lines: ["Doanh thu tăng:"] },
    { type: "ul", lines: ["Miền Bắc: 3.110", "Miền Nam: 1.490"] },
    { type: "p", lines: ["Cả hai miền tăng."] },
    { type: "ol", lines: ["Một", "Hai"] },
  ]);
});

it("renders bold and lists as elements and never runs markup from the text", () => {
  const view = render(<div><AnswerText text={"Tăng **3.110** <img src=x onerror=alert(1)>\n- **Bắc**: 3.110"} /></div>);
  expect(view.container.querySelector("p.answer-lead strong").textContent).toBe("3.110");
  expect(view.container.querySelector("ul.answer-list li strong").textContent).toBe("Bắc");
  expect(view.container.querySelector("img")).toBeNull();
  expect(view.container.textContent).toContain("<img src=x onerror=alert(1)>");
});


it("renders a real table with aligned columns, escaped pipes and code, then preserves following paragraphs",()=>{
  const {container}=render(<div><AnswerText text={"| Method | Path | Giá trị |\n| :--- | :--- | ---: |\n| GET | `/demo/v1/items` | **0** |\n| POST | `a|b` | x\\|y |\n\nSau bảng."}/></div>);
  expect(container.querySelectorAll("table")).toHaveLength(1);
  expect(container.querySelectorAll("thead th")).toHaveLength(3);
  expect(container.querySelectorAll("tbody tr")).toHaveLength(2);
  expect(container.querySelector("tbody td:last-child").style.textAlign).toBe("right");
  expect(container.querySelector("td code").textContent).toBe("/demo/v1/items");
  expect(container.textContent).toContain("a|b");expect(container.textContent).toContain("x|y");
  expect(container.querySelector("table strong").textContent).toBe("0");
  expect(container.querySelector("p").textContent).toBe("Sau bảng.");
});

it("does not interpret fenced code as table markup or execute HTML in a cell",()=>{
 const {container}=render(<div><AnswerText text={"```text\n| a | b |\n| --- | --- |\n```\n\n| A | B |\n| --- | --- |\n| <img src=x onerror=alert(1)> | `<script>x</script>` |"}/></div>);
 expect(container.querySelectorAll("table")).toHaveLength(1);
 expect(container.querySelector("pre").textContent).toContain("| --- | --- |");
 expect(container.querySelector("img,script")).toBeNull();
 expect(container.textContent).toContain("<img src=x onerror=alert(1)>");
});
