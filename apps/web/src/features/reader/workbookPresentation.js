import { format } from "ssf";

const number = (value, fallback, max = 409) =>
  Number.isFinite(Number(value))
    ? Math.min(max, Math.max(0, Number(value)))
    : fallback;
const color = (value) =>
  /^#[0-9a-f]{6}$/i.test(value ?? "") ? value : undefined;
const horizontal = new Set(["left", "center", "right", "justify"]);
const vertical = {
  top: "top",
  center: "middle",
  bottom: "bottom",
  justify: "middle",
  distributed: "middle",
};

export function worksheetCellStyle(presentation, address) {
  const source =
    presentation?.styles?.[presentation?.cell_styles?.[address] ?? "0"];
  if (!source) return {};
  const { font = {}, alignment = {}, borders = {} } = source;
  const style = {
    color: color(font.color),
    backgroundColor: color(source.fill),
    fontFamily:
      typeof font.name === "string" ? font.name.slice(0, 120) : undefined,
    fontSize: font.size_pt
      ? `${(number(font.size_pt, 11) * 4) / 3}px`
      : undefined,
    fontWeight: font.bold ? 700 : 400,
    fontStyle: font.italic ? "italic" : "normal",
    textDecoration:
      [font.underline && "underline", font.strike && "line-through"]
        .filter(Boolean)
        .join(" ") || "none",
    textAlign: horizontal.has(alignment.horizontal)
      ? alignment.horizontal
      : undefined,
    verticalAlign: vertical[alignment.vertical] ?? "bottom",
    whiteSpace: alignment.wrap ? "pre-wrap" : "pre",
    paddingLeft: `${3 + number(alignment.indent, 0, 250) * 7}px`,
  };
  for (const side of ["top", "right", "bottom", "left"]) {
    const border = borders[side];
    if (!border?.style) continue;
    const type =
      border.style === "double"
        ? "double"
        : /dot/i.test(border.style)
          ? "dotted"
          : /dash/i.test(border.style)
            ? "dashed"
            : "solid";
    const width =
      border.style === "double" || border.style === "thick"
        ? 3
        : /^medium/.test(border.style)
          ? 2
          : 1;
    style[`border${side[0].toUpperCase()}${side.slice(1)}`] =
      `${width}px ${type} ${color(border.color) ?? "#000000"}`;
  }
  return style;
}

export function worksheetDisplayValue(cell) {
  const fallback = cell.display_value ?? cell.value ?? "";
  if (cell.value_status === "missing_cache") return "";
  if (
    cell.value_kind === "boolean" ||
    (cell.value_kind === "formula" && /^(True|False)$/.test(String(cell.value)))
  )
    return String(cell.value).toUpperCase();
  if (!["number", "formula", "date"].includes(cell.value_kind)) return fallback;
  const raw =
    cell.value_kind === "formula"
      ? (cell.cached_value ?? cell.raw_value ?? cell.value)
      : (cell.raw_value ?? cell.value);
  if (raw == null || raw === "") return fallback;
  const numeric = Number(raw);
  // Formatting is presentation only. Never introduce float-rounded large source values.
  const coefficient = String(raw)
    .split(/[eE]/)[0]
    .replace(/(\.\d*?)0+$/, "$1")
    .replace(/[^0-9]/g, "")
    .replace(/^0+/, "");
  if (
    !Number.isFinite(numeric) ||
    coefficient.length > 15 ||
    (Number.isInteger(numeric) && !Number.isSafeInteger(numeric))
  )
    return fallback;
  try {
    return format(cell.number_format || "General", numeric, {
      date1904: cell.date_system === "1904",
    });
  } catch {
    return fallback;
  }
}

export function worksheetColumnWidth(presentation, column) {
  const width =
    presentation?.columns?.[column]?.width ??
    presentation?.defaults?.column_width ??
    8.43;
  return Math.max(1, Math.round(number(width, 8.43, 255) * 7 + 5));
}

export function worksheetRowHeight(presentation, row) {
  const value =
    presentation?.rows?.[row]?.height_pt ??
    presentation?.defaults?.row_height_pt ??
    15;
  return (number(value, 15) * 4) / 3;
}
