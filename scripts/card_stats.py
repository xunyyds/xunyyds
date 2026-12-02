#!/usr/bin/env python3
"""活跃度统计卡片：880×300，头部（竖条 + 标题 + ACTIVITY + 更新时间 + 更多按钮），
中间今日 / 本周 / 累计三列表格，底部一条胶囊指标行。深浅两套主题共用一套几何。"""

import theme

# 画布与留白
W, H = 880, 300
PAD = 28                 # 左右内边距
CARD_R = 16              # 卡片圆角
LINE_1 = 56              # 头部与表格之间的分隔线
LINE_2 = 244             # 表格与底部胶囊之间的分隔线
CONTENT_R = W - PAD      # 内容右边界 852

# 四行指标的行心 y，行高 36（96→240），数字基线取行心 +7
ROW_CY = (114.0, 150.0, 186.0, 222.0)

NUM_SIZE = 20            # 数值字号
LABEL_SIZE = 13.5        # 中文指标名
CAPTION_SIZE = 8.4       # 英文小字

ROWS = (
    ("提交", "COMMITS", "totalCommitContributions"),
    ("PR", "PULL REQUESTS", "totalPullRequestContributions"),
    ("Issue", "ISSUES", "totalIssueContributions"),
    ("评审", "REVIEWS", "totalPullRequestReviewContributions"),
)

# 三列分别对应的数据时间窗：今日 / 本周 / 近一年（都是 GitHub 贡献窗口，不是全历史）
COLS = (
    ("today", "今日"),
    ("week", "本周"),
    ("year", "近一年"),
)

# 「更多」按钮：胶囊几何保持不动（78×24 @ 右上角 778,16），文案不变；
# 箭头不用字符「→」，改用手绘 SVG path——主干是一条带拐角的折线
# （先水平、再斜向右上），笔头两撇（笔尖处一横一竖），圆头线帽，
# 与卡片线条同风格；「文本 + 箭头」作为整体在胶囊内水平居中
MORE_URL = "https://github.com/xunyyds/xunyyds/blob/main/stats.md"
MORE_LABEL = "更多"
MORE_BTN_X = W - 24 - 78                           # 胶囊左缘 778
MORE_CX = MORE_BTN_X + 39                          # 胶囊中心 817
MORE_TEXT_W = theme.text_width(MORE_LABEL, 11.5)   # 「更多」宽度 ≈23
ARROW_SPAN = 12.3                                  # 箭头主干水平跨度
ARROW_RISE = 5.4                                   # 主干从水平段到笔尖的抬升量
ARROW_HEAD = 4.9                                   # 笔头两撇的长度
ARROW_STROKE = 1.6
ARROW_CAP = ARROW_STROKE / 2                       # 圆头线帽在笔端外多出的半径
MORE_GAP = 5.0                                     # 文本与箭头的间距
MORE_TEXT_X = MORE_CX - (MORE_TEXT_W + MORE_GAP + ARROW_SPAN + 2 * ARROW_CAP) / 2
ARROW_START_X = MORE_TEXT_X + MORE_TEXT_W + MORE_GAP + ARROW_CAP
ARROW_TIP_X = ARROW_START_X + ARROW_SPAN
ARROW_TIP_Y = 30.4 - ARROW_RISE
# 主干：水平段 → 拐角 → 斜向右上到笔尖
ARROW_SHAFT_D = "M%.1f 30.4L%.1f 30.4L%.1f %.1f" % (
    ARROW_START_X, ARROW_START_X + 5.2, ARROW_TIP_X, ARROW_TIP_Y
)
# 笔头两撇：笔尖处一横（向左收）一竖（向下落），与主干交汇成箭头
ARROW_HEAD_D = "M%.1f %.1fL%.1f %.1fM%.1f %.1fL%.1f %.1f" % (
    ARROW_TIP_X - ARROW_HEAD, ARROW_TIP_Y,
    ARROW_TIP_X, ARROW_TIP_Y,
    ARROW_TIP_X, ARROW_TIP_Y,
    ARROW_TIP_X, ARROW_TIP_Y + ARROW_HEAD,
)


def _num(value):
    """数值统一走千分位；缺失时显示 --。"""
    return theme.fmt_int(value)


def _window(data, key, field):
    windows = data.get("windows") or {}
    return (windows.get(key) or {}).get(field)


def _bottom_items(data):
    """底部胶囊指标 (标签, 数值文本)：仓库数、星标数、关注者与连续天数优先。"""
    totals = data.get("totals") or {}
    user = data.get("user") or {}
    streaks = data.get("streaks") or {}
    repos = data.get("repos") or []

    repo_count = len(repos) if repos else user.get("public_repos")

    items = [
        ("Stars", _num(totals.get("stars"))),
        ("Forks", _num(totals.get("forks"))),
        ("Followers", _num(user.get("followers"))),
        ("仓库", _num(repo_count)),
        ("连续", "%s 天" % _num(streaks.get("current"))),
        ("最长", "%s 天" % _num(streaks.get("longest"))),
    ]
    return items


def _fit_items(items, avail):
    """按优先级裁剪，保证 Stars / Followers / 仓库 / 连续 这几项一定保留。"""
    keep_required = {"Stars", "Followers", "仓库", "连续"}
    while len(items) > 4:
        total = sum(
            theme.text_width(label, 10.5) + 7 + theme.text_width(value, 12)
            for label, value in items
        )
        if total + 18 * (len(items) + 1) <= avail:
            break
        # 从后往前丢非必需项：优先「最长」，其次「Forks」
        dropped = False
        for name in ("最长", "Forks", "Stars"):
            if name in keep_required:
                continue
            for index in range(len(items) - 1, -1, -1):
                if items[index][0] == name:
                    items.pop(index)
                    dropped = True
                    break
            if dropped:
                break
        if not dropped:
            break
    return items


def _aria(data, items):
    """拼一句中文无障碍描述。"""
    bits = ["活跃度统计"]
    for key, label in COLS:
        bits.append("%s提交 %s 次" % (label, _num(_window(data, key, ROWS[0][2]))))
    extra = "，".join(
        "%s %s" % (label, value) for label, value in items if label in ("Stars", "Followers", "仓库")
    )
    if extra:
        bits.append(extra)
    current = (data.get("streaks") or {}).get("current")
    if current is not None:
        bits.append("连续 %s 天" % _num(current))
    return "；".join([bits[0], "，".join(bits[1:])])


def render(data, theme_name, more_url=MORE_URL):
    """渲染活跃度统计卡片，返回完整 SVG 字符串。

    more_url：「更多」按钮的独立链接，直接落在按钮自己的 SVG 原生 <a> 上；
    卡片其余区域不被任何链接包住。
    """
    t = theme.THEMES.get(theme_name) or theme.THEMES["light"]
    esc = theme.esc

    label_w = max(theme.text_width(name, LABEL_SIZE) for name, _, _ in ROWS)
    # 数值列宽按最长数字估算：等宽字每字符约 0.6em，右侧再留 26px 呼吸区
    num_w = NUM_SIZE * 0.6 * max(
        len(_num(_window(data, key, field))) for key, _ in COLS for _, _, field in ROWS
    )
    # 三列右边界自右向左排布：列距随最长数字加宽，避免大数字贴住左邻列
    gap = max(150.0, num_w + 56.0)
    # 左侧还要放得下「中文指标名 + 英文小字」，列距不能撑到贴住标签
    gap = min(gap, max(120.0, (CONTENT_R - (PAD + label_w + 48.0)) / 2.0))
    col_right = (CONTENT_R - 2 * gap, CONTENT_R - gap, CONTENT_R)

    rows = []
    for index, (name, caption, field) in enumerate(ROWS):
        cy = ROW_CY[index]
        cells = []
        for col_index, (key, _) in enumerate(COLS):
            value = _num(_window(data, key, field))
            color = (t["green"], t["purple"], t["text"])[col_index]
            cells.append(
                '<text class="num" x="%.1f" y="%.1f" font-size="%s" font-weight="700" '
                'fill="%s" text-anchor="end">%s</text>'
                % (col_right[col_index], cy + 7, NUM_SIZE, color, esc(value))
            )
        rows.append(
            '<g>'
            '<text x="%d" y="%.1f" font-size="%s" font-weight="600" fill="%s">%s</text>'
            '<text x="%d" y="%.1f" font-size="%s" fill="%s" letter-spacing="1.35">%s</text>'
            "%s"
            "</g>"
            % (
                PAD,
                cy + 1,
                LABEL_SIZE,
                t["text"],
                esc(name),
                PAD,
                cy + 12,
                CAPTION_SIZE,
                t["faint"],
                esc(caption),
                "".join(cells),
            )
        )

    # 底部胶囊指标行
    items = _fit_items(
        _bottom_items(data),
        CONTENT_R - PAD,
    )
    cap_y, cap_h = LINE_2 + 10, 26
    inner_x = PAD + 18.0
    inner_w = (CONTENT_R - PAD) - 36.0
    step = inner_w / len(items)
    chips, seps = [], []
    for index, (label, value) in enumerate(items):
        center = inner_x + step * (index + 0.5)
        pair_w = theme.text_width(label, 10.5) + 7 + theme.text_width(value, 12)
        start = center - pair_w / 2
        chips.append(
            '<text x="%.1f" y="%.1f" font-size="10.5" fill="%s">%s</text>'
            '<text class="num" x="%.1f" y="%.1f" font-size="12" font-weight="600" fill="%s">%s</text>'
            % (
                start,
                cap_y + cap_h / 2 + 4,
                t["muted"],
                esc(label),
                start + theme.text_width(label, 10.5) + 7,
                cap_y + cap_h / 2 + 4,
                t["text"],
                esc(value),
            )
        )
        if index:
            x = inner_x + step * index
            seps.append(
                '<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="%s" stroke-width="1"/>'
                % (x, cap_y + 7, x, cap_y + cap_h - 7, t["divider"])
            )

    updated = "更新于 %s · %s" % (
        data.get("generated_at") or "--",
        data.get("timezone") or "UTC+8",
    )

    head_labels = "".join(
        '<text x="%.1f" y="80" font-size="10.5" fill="%s" text-anchor="end" '
        'letter-spacing="0.6">%s</text>' % (col_right[index], t["muted"], esc(label))
        for index, (_, label) in enumerate(COLS)
    )

    style = (
        "<style>"
        "text{font-family:%s}"
        ".num{font-family:%s;font-variant-numeric:tabular-nums;"
        "font-feature-settings:'tnum' 1}"
        "</style>" % (theme.FONT.replace("<", ""), theme.MONO.replace("<", ""))
    )

    return "\n".join(
        [
            '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
            'viewBox="0 0 %d %d" role="img" aria-label="%s">'
            % (W, H, W, H, esc(_aria(data, items))),
            "<title>%s</title>" % esc("活跃度统计"),
            style,
            # 卡片底
            '<rect x="0.5" y="0.5" width="%d" height="%d" rx="%s" fill="%s" stroke="%s" '
            'stroke-width="1"/>' % (W - 1, H - 1, CARD_R - 0.5, t["bg"], t["border"]),
            # 头部：竖条 + 标题 + ACTIVITY
            '<rect x="%d" y="20" width="3.5" height="17" rx="1.75" fill="%s"/>'
            % (PAD, t["accent"]),
            '<text x="%.1f" y="34" font-size="15" font-weight="650" fill="%s" '
            'letter-spacing="0.2">%s</text>'
            % (PAD + 11.5, t["text"], esc("活跃度统计")),
            '<text x="%.1f" y="47" font-size="8.6" fill="%s" letter-spacing="1.7">%s</text>'
            % (PAD + 11.5, t["faint"], esc("ACTIVITY")),
            # 头部右侧：更新时间 + 更多按钮
            '<text x="%.1f" y="32" font-size="11" fill="%s" text-anchor="end">%s</text>'
            % (W - 24 - 78 - 14, t["muted"], esc(updated)),
            # 更多按钮：胶囊 + SVG 原生 <a> 独立承载链接（仅包住按钮，不碰卡片其他区域）
            '<a href="%s" target="_blank" rel="noopener noreferrer">'
            '<title>查看完整统计</title>'
            '<rect x="%d" y="16" width="78" height="24" rx="12" fill="%s" fill-opacity="0.12" '
            'stroke="%s" stroke-opacity="0.28" stroke-width="1"/>'
            '<text x="%.1f" y="32" font-size="11.5" font-weight="600" fill="%s" '
            'text-anchor="start">%s</text>'
            '<path d="%s" fill="none" stroke="%s" stroke-width="1.6" '
            'stroke-linecap="round" stroke-linejoin="round"/>'
            '<path d="%s" fill="none" stroke="%s" stroke-width="1.6" '
            'stroke-linecap="round" stroke-linejoin="round"/>'
            "</a>"
            % (
                esc(more_url),
                MORE_BTN_X, t["accent"], t["accent"],
                MORE_TEXT_X, t["accent"], esc(MORE_LABEL),
                ARROW_SHAFT_D, t["accent"],
                ARROW_HEAD_D, t["accent"],
            ),
            # 分隔线 1
            '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1"/>'
            % (PAD, LINE_1, CONTENT_R, LINE_1, t["divider"]),
            # 表头
            '<text x="%d" y="80" font-size="10.5" fill="%s" letter-spacing="0.6">%s</text>'
            % (PAD, t["muted"], esc("指标")),
            head_labels,
            # 四行指标
            "\n".join(rows),
            # 分隔线 2
            '<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1"/>'
            % (PAD, LINE_2, CONTENT_R, LINE_2, t["divider"]),
            # 底部胶囊指标行
            '<rect x="%d" y="%d" width="%d" height="%d" rx="%s" fill="%s" stroke="%s" '
            'stroke-width="1"/>'
            % (PAD, cap_y, CONTENT_R - PAD, cap_h, cap_h / 2, t["panel"], t["divider"]),
            "\n".join(seps),
            "\n".join(chips),
            "</svg>",
        ]
    )
