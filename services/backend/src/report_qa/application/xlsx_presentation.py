"""Original workbook presentation, separate from immutable numeric/source records."""

from __future__ import annotations

import colorsys
import math
import re
from typing import Any
from xml.etree import ElementTree


def theme_palette(workbook: Any) -> list[str | None]:
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    palette = []
    try:
        root = ElementTree.fromstring(workbook.loaded_theme or b"")
        scheme = root.find("a:themeElements/a:clrScheme", ns)
        for name in (
            "lt1",
            "dk1",
            "lt2",
            "dk2",
            "accent1",
            "accent2",
            "accent3",
            "accent4",
            "accent5",
            "accent6",
            "hlink",
            "folHlink",
        ):
            item = scheme.find(f"a:{name}", ns) if scheme is not None else None
            color = item[0] if item is not None and len(item) else None
            palette.append(
                (color.get("lastClr") or color.get("val"))
                if color is not None
                else None
            )
    except (ElementTree.ParseError, TypeError):
        return []
    return palette


def rgb_color(color: Any, palette: list[str | None]) -> str | None:
    if color is None:
        return None
    value = None
    if color.type == "rgb":
        value = color.rgb
    elif (
        color.type == "theme"
        and isinstance(color.theme, int)
        and 0 <= color.theme < len(palette)
    ):
        value = palette[color.theme]
    elif color.type == "indexed":
        from openpyxl.styles.colors import COLOR_INDEXED

        if isinstance(color.indexed, int) and 0 <= color.indexed < len(COLOR_INDEXED):
            value = COLOR_INDEXED[color.indexed]
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{6,8}", value):
        return None
    value = value[-6:]
    tint = float(color.tint or 0)
    if tint:
        r, g, b = (int(value[index : index + 2], 16) / 255 for index in (0, 2, 4))
        hue, light, saturation = colorsys.rgb_to_hls(r, g, b)
        light = light * (1 + tint) if tint < 0 else light * (1 - tint) + tint
        channels = colorsys.hls_to_rgb(hue, max(0, min(1, light)), saturation)
        value = "".join(f"{round(channel * 255):02X}" for channel in channels)
    return "#" + value.upper()


def cell_presentation(cell: Any, palette: list[str | None]) -> dict[str, Any]:
    font, fill, border, alignment = cell.font, cell.fill, cell.border, cell.alignment
    result: dict[str, Any] = {}
    if font is not None:
        result["font"] = {
            "name": font.name,
            "size_pt": font.sz,
            "bold": bool(font.b),
            "italic": bool(font.i),
            "underline": font.u,
            "strike": bool(font.strike),
            "color": rgb_color(font.color, palette),
        }
    if fill is not None and getattr(fill, "patternType", None) == "solid":
        result["fill"] = rgb_color(fill.fgColor, palette)
    if border is not None:
        result["borders"] = {
            name: {"style": side.style, "color": rgb_color(side.color, palette)}
            for name in ("top", "right", "bottom", "left")
            if (side := getattr(border, name, None)) is not None and side.style
        }
    if alignment is not None:
        result["alignment"] = {
            "horizontal": alignment.horizontal,
            "vertical": alignment.vertical,
            "wrap": bool(alignment.wrap_text),
            "indent": alignment.indent or 0,
            "rotation": alignment.textRotation or 0,
            "shrink": bool(alignment.shrinkToFit),
        }
    return result


def dimension_number(value: Any, default: float, maximum: float = 409) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return min(maximum, number) if math.isfinite(number) and number >= 0 else default
