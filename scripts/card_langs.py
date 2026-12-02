#!/usr/bin/env python3
"""语言分布卡片：左侧饼图 + 右侧堆叠条与全语言图例，一张卡片搞定。深浅两套主题。

对外：render(data, theme_name) -> str（完整 SVG 字符串）。
饼图扇形几何复用 card_pie 的实现（角度和恰为 360°）。
"""

import math
import theme


def _percent_of(item):
    try:
        return float(item.get("percent") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _legible(color, theme_name, colors, fallback):
    """暗色主题下把低对比度语言色提亮（HSL 只调亮度，不动色相）。"""
    if not color:
        return fallback
    color = color.lstrip("#")
    if len(color) != 6:
        return fallback
    r, g, b = [int(color[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    if theme_name == "dark":
        while lum < 0.28:
            r, g, b = [min(1.0, c * 1.18 + 0.03) for c in (r, g, b)]
            lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "#%02x%02x%02x" % tuple(int(c * 255) for c in (r, g, b))


def _polar(cx, cy, r, deg):
    rad = math.radians(deg)
    return cx + r * math.sin(rad), cy - r * math.cos(rad)


def _arc_path(cx, cy, r, start_deg, end_deg):
    """12 点起算的顺时针扇形 path（large-arc 处理 >180°）。"""
    start_deg = float(start_deg) % 360.0
    end_deg = float(end_deg) % 360.0
    if end_deg <= start_deg:
        end_deg += 360.0
    sweep = end_deg - start_deg
    if sweep >= 359.999:
        start_deg -= 0.02
        end_deg = start_deg + 360.0
        sweep = 360.0
    x1, y1 = _polar(cx, cy, r, start_deg)
    x2, y2 = _polar(cx, cy, r, end_deg)
    return "M %.2f %.2f L %.2f %.2f A %.2f %.2f 0 %d 1 %.2f %.2f Z" % (
        cx, cy, x1, y1, r, r, 1 if sweep > 180.0 else 0, x2, y2)


def _slice_angles(segments):
    total = sum(s["percent"] for s in segments)
    spans, used = [], 0.0
    for index, seg in enumerate(segments):
        span = 360.0 - used if index == len(segments) - 1 else (
            360.0 * seg["percent"] / total if total > 0 else 0.0)
        spans.append(span)
        used += span
    return spans

WIDTH, HEIGHT = 880, 300
PAD = 28
DIVIDER_Y = 56

PIE_CX, PIE_CY, PIE_R = 112.0, 175.0, 72.0
PIE_R_IN = PIE_R - 1.0
SEG_STROKE_W = 2.0

RIGHT_X = 230.0
RIGHT_W = WIDTH - PAD - RIGHT_X
BAR_Y = 92.0
BAR_H = 14.0
BAR_GAP = 2.0
LEGEND_TOP = 138.0
LEGEND_ROW_H = 26.0
LEGEND_COLS = 2
LEGEND_COL_W = RIGHT_W / 2.0 + 20.0

MIN_PERCENT = 0.6
MAX_SEGMENTS = 10


def _fmt_percent(v):
    v = float(v or 0.0)
    return ("%.2f%%" if v < 1 else "%.1f%%") % v


def _total_bytes(data):
    total = data.get("language_bytes")
    if total:
        return int(total)
    return sum(int(i.get("bytes") or 0) for i in data.get("languages") or [])


def _segments(langs):
    """堆叠条分段：<0.6% 合并「其他」，最多 10 段。"""
    ordered = sorted(langs, key=_percent_of, reverse=True)
    big = [i for i in ordered if _percent_of(i) >= MIN_PERCENT]
    small = [i for i in ordered if _percent_of(i) < MIN_PERCENT]
    if len(big) > MAX_SEGMENTS - 1:
        small = big[MAX_SEGMENTS - 1:] + small
        big = big[:MAX_SEGMENTS - 1]
    segs = [{"name": i.get("name") or "未知", "percent": _percent_of(i),
             "color": i.get("color"), "other": False} for i in big]
    if small:
        segs.append({"name": "其他", "percent": sum(_percent_of(i) for i in small),
                     "color": None, "other": True})
    return segs


def render(data, theme_name):
    name = theme_name if theme_name in theme.THEMES else "light"
    t = theme.THEMES[name]
    esc = theme.esc
    langs = sorted(data.get("languages") or [], key=_percent_of, reverse=True)
    repos = len(data.get("repos") or [])
    total = _total_bytes(data)
    segs = _segments(langs) if langs else []
    spans = _slice_angles(segs) if segs else []

    css = [
        "text{font-family:%s}" % theme.FONT,
        ".title{font-size:15px;font-weight:650;fill:%s;letter-spacing:.2px}" % t["text"],
        ".kicker{font-size:8.6px;fill:%s;letter-spacing:1.7px}" % t["faint"],
        ".meta{font-size:11px;fill:%s}" % t["muted"],
        ".lname{font-size:12px;font-weight:600;fill:%s}" % t["text"],
        ".pct{font-size:11.5px;fill:%s;font-variant-numeric:tabular-nums}" % t["muted"],
        ".vol{font-size:10.5px;fill:%s;font-variant-numeric:tabular-nums}" % t["faint"],
        ".note{font-size:10.5px;fill:%s}" % t["faint"],
    ]

    parts = []

    # 卡片底与头部
    parts.append('<rect x="0.5" y="0.5" width="%d" height="%d" rx="16" fill="%s" stroke="%s"/>'
                 % (WIDTH - 1, HEIGHT - 1, t["bg"], t["border"]))
    parts.append('<rect x="%d" y="26" width="3.5" height="17" rx="1.75" fill="%s"/>'
                 % (PAD, t["accent"]))
    parts.append('<text x="%d" y="40" class="title">语言分布</text>' % (PAD + 13))
    parts.append('<text x="%d" y="39" class="kicker">LANGUAGES</text>' % (PAD + 86))
    parts.append('<text x="%d" y="39" class="meta" text-anchor="end">%d 个仓库 · 共 %s</text>'
                 % (WIDTH - PAD, repos, theme.fmt_bytes(total)))
    parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s"/>'
                 % (PAD, DIVIDER_Y, WIDTH - PAD, DIVIDER_Y, t["divider"]))

    if not segs:
        parts.append('<text x="%d" y="150" class="note">暂无语言数据</text>' % PAD)
        return "\n".join(['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d"'
                          ' viewBox="0 0 %d %d" role="img" aria-label="语言分布：暂无数据">'
                          % (WIDTH, HEIGHT, WIDTH, HEIGHT),
                          "<defs><style>", "\n".join(css), "</style></defs>"] + parts + ["</svg>"]) + "\n"

    # ---- 左侧饼图 -------------------------------------------------
    parts.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s"/>'
                 % (PIE_CX, PIE_CY, PIE_R, t["bg"]))
    deg = 0.0
    for seg, span in zip(segs, spans):
        fill = t["faint"] if seg["other"] else _legible(seg["color"], name, t, t["faint"])
        parts.append('<path d="%s" fill="%s" stroke="%s" stroke-width="%.1f"'
                     ' stroke-linejoin="round"/>'
                     % (_arc_path(PIE_CX, PIE_CY, PIE_R_IN, deg, deg + span),
                        fill, t["bg"], SEG_STROKE_W))
        deg += span
    # 饼图下方标注主语言
    top = langs[0]
    parts.append('<text x="%.1f" y="%d" class="note" text-anchor="middle">%s %s</text>'
                 % (PIE_CX, PIE_CY + PIE_R + 22, esc(top.get("name") or "—"),
                    _fmt_percent(_percent_of(top))))

    # ---- 右上堆叠条 -----------------------------------------------
    total_pct = sum(s["percent"] for s in segs) or 1.0
    usable = RIGHT_W - BAR_GAP * (len(segs) - 1)
    x = RIGHT_X
    for i, seg in enumerate(segs):
        w = usable * seg["percent"] / total_pct
        if i == len(segs) - 1:
            w = RIGHT_X + RIGHT_W - x
        radius = min(7.0, w / 2.0) if i in (0, len(segs) - 1) else 2.5
        fill = t["faint"] if seg["other"] else _legible(seg["color"], name, t, t["faint"])
        parts.append('<rect x="%.2f" y="%.1f" width="%.2f" height="%.1f" rx="%.1f" fill="%s"/>'
                     % (x, BAR_Y, w, BAR_H, radius, fill))
        x += w + BAR_GAP

    # ---- 右下全语言图例（3 列）------------------------------------
    col_w = RIGHT_W / 3.0
    for i, lang in enumerate(langs):
        col, row = i % 3, i // 3
        gx = RIGHT_X + col * col_w
        gy = LEGEND_TOP + row * LEGEND_ROW_H
        color = _legible(lang.get("color"), name, t, t["faint"])
        parts.append('<circle cx="%.1f" cy="%.1f" r="3.8" fill="%s"/>' % (gx + 4, gy, color))
        parts.append('<text x="%.1f" y="%.1f" class="lname">%s</text>'
                     % (gx + 13, gy + 4, esc(lang.get("name") or "—")))
        parts.append('<text x="%.1f" y="%.1f" class="pct" text-anchor="end">%s</text>'
                     % (gx + col_w - 92, gy + 4, _fmt_percent(_percent_of(lang))))
        parts.append('<text x="%.1f" y="%.1f" class="vol" text-anchor="end">%s</text>'
                     % (gx + col_w - 6, gy + 4, theme.fmt_bytes(lang.get("bytes"))))

    parts.append('<text x="%d" y="%d" class="note">按各仓库语言字节数统计</text>'
                 % (PAD, HEIGHT - 14))

    return "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d"'
        ' viewBox="0 0 %d %d" role="img" lang="zh-CN"'
        ' aria-label="语言分布：%s 占 %s 为主，共 %d 个仓库">'
        '<title>语言分布</title>' % (WIDTH, HEIGHT, WIDTH, HEIGHT,
                                    esc(top.get("name") or "—"),
                                    _fmt_percent(_percent_of(top)), repos),
        "<defs><style>", "\n".join(css), "</style></defs>",
    ] + parts + ["</svg>"]) + "\n"


if __name__ == "__main__":
    import json
    import os

    data = json.load(open("build/data.json", encoding="utf-8"))
    os.makedirs("build", exist_ok=True)
    for theme_name in ("light", "dark"):
        svg = render(data, theme_name)
        suffix = "" if theme_name == "light" else "-dark"
        path = os.path.join("build", "langs" + suffix + ".svg")
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(svg)
        print("wrote %s (%d bytes)" % (path, len(svg)))
