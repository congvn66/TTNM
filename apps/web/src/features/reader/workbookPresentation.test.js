import { expect, it } from "vitest";
import {
  worksheetCellStyle,
  worksheetColumnWidth,
  worksheetDisplayValue,
  worksheetRowHeight,
} from "./workbookPresentation.js";

it("keeps exact source values while applying original number formats to display", () => {
  const cell = {
    value: "0",
    raw_value: "0",
    value_kind: "number",
    number_format: "#,##0.00",
  };
  expect(worksheetDisplayValue(cell)).toBe("0.00");
  expect(cell.value).toBe("0");
  expect(
    worksheetDisplayValue({
      ...cell,
      value: "25%",
      raw_value: "0.25",
      number_format: "0%",
    }),
  ).toBe("25%");
  expect(
    worksheetDisplayValue({
      ...cell,
      value: "9007199254740993",
      raw_value: "9007199254740993",
    }),
  ).toBe("9007199254740993");
  expect(
    worksheetDisplayValue({
      ...cell,
      value_kind: "formula",
      value_status: "missing_cache",
      value: null,
    }),
  ).toBe("");
});
it("maps original font, color, alignment, borders and dimensions using controlled CSS fields", () => {
  const presentation = {
    cell_styles: { A1: "1" },
    styles: {
      1: {
        font: {
          name: "Times New Roman",
          size_pt: 18,
          bold: true,
          color: "#FFFFFF",
        },
        fill: "#1E40AF",
        alignment: { horizontal: "center", vertical: "center", wrap: true },
        borders: { bottom: { style: "double", color: "#FF0000" } },
      },
    },
    columns: { 1: { width: 27 } },
    rows: { 1: { height_pt: 32 } },
  };
  expect(worksheetCellStyle(presentation, "A1")).toMatchObject({
    fontFamily: "Times New Roman",
    fontSize: "24px",
    fontWeight: 700,
    color: "#FFFFFF",
    backgroundColor: "#1E40AF",
    textAlign: "center",
    whiteSpace: "pre-wrap",
    borderBottom: "3px double #FF0000",
  });
  expect(worksheetColumnWidth(presentation, 1)).toBe(194);
  expect(worksheetRowHeight(presentation, 1)).toBeCloseTo(42.6666, 3);
  expect(
    worksheetCellStyle(
      {
        cell_styles: { A1: 0 },
        styles: {
          0: {
            font: { color: "url(https://bad.example)" },
            fill: "red;position:fixed",
          },
        },
      },
      "A1",
    ).backgroundColor,
  ).toBeUndefined();
});
