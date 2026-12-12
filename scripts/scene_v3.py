#!/usr/bin/env python3
"""贡献热力图动画 v4.1（GitHub README 兼容：纯 CSS @keyframes、零 JS、双主题、体积压缩）。

特点：
  1) 贪吃蛇采用 snk_solver 最优寻路吃贡献格算法（只吃有贡献的格子，吃完即胜）；
  2) 四只糖豆在独立 2D 平面进行鬼抓人（5 种道具 + 体力耗尽/全抓结束判定），与蛇完全解耦；
  3) 采用 Platane/snk 中点帧消除策略压缩冗余关键帧，大幅降低 SVG 体积；
  4) 零 <script>、零 var()、零 SMIL，完全符合 GitHub <img> CSP。
"""

import json
import math
import os
import re

import bean_arena as A
import snk_solver as S
import theme as theme_mod

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_WEIGHTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "bean_policy_weights.json")

WIDTH, HEIGHT = 880, 238
PAD_X = 24
CELL = A.CELL
COLS, ROWS = A.COLS, A.ROWS
GRID_W, GRID_H = COLS * CELL, ROWS * CELL
GRID_X = (WIDTH - GRID_W) // 2
GRID_Y = 64

BEANS = A.BEANS
LEVELS = {
    "light": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
    "dark": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
}
BEAN_RX, BEAN_RY = 6.2, 7.2


def _load_weights():
    try:
        with open(_WEIGHTS_PATH, encoding="utf-8") as fh:
            d = json.load(fh)
        if d.get("input_dim") == A.FEATURE_DIM:
            return {"W1": d["W1"], "b1": d["b1"], "W2": d["W2"], "b2": d["b2"]}
    except Exception:  # noqa: BLE001
        pass
    return None


def _unwrap_angles(items):
    """items = [(pct, x, y, ang), ...]，展开角度避免 ±180° 跨越整圈旋转。"""
    out = []
    prev_rot = None
    for pct, x, y, rot in items:
        if prev_rot is not None:
            while rot - prev_rot > 180.0:
                rot -= 360.0
            while rot - prev_rot <= -180.0:
                rot += 360.0
        prev_rot = rot
        out.append((pct, x, y, rot))
    return out


def _prune_transform_kfs(items, protected_pcts=(), pos_tol=0.18, ang_tol=1.0):
    """中点帧删除：删掉可由前后帧线性插值精确还原的冗余关键帧。"""
    items = _unwrap_angles(items)
    if len(items) <= 2:
        return items
    kept = [items[0]]
    n = len(items)
    i = 1
    while i < n - 1:
        p0, x0, y0, a0 = kept[-1]
        p2, x2, y2, a2 = items[i + 1]
        is_prot = any(abs(items[i][0] - pp) < 0.05 for pp in protected_pcts)
        if is_prot or abs(p2 - p0) < 1e-6:
            kept.append(items[i])
            i += 1
            continue
        f = (items[i][0] - p0) / (p2 - p0)
        ex = x0 + (x2 - x0) * f
        ey = y0 + (y2 - y0) * f
        ea = a0 + (a2 - a0) * f
        if (abs(items[i][1] - ex) <= pos_tol and abs(items[i][2] - ey) <= pos_tol
                and abs(items[i][3] - ea) <= ang_tol):
            # 跳过当前帧 i（同时为避免连续跳过造成累积偏差，下一轮仍用刚保留的 kept[-1] 或只单跳）
            kept.append(items[i + 1])
            i += 2
        else:
            kept.append(items[i])
            i += 1
    if kept[-1][0] != items[-1][0]:
        kept.append(items[-1])
    return kept


def _prune_path_kfs(items, protected_pcts=(), pos_tol=0.2):
    """items = [(pct, [(x,y), ...]), ...]，对直线巡航段的路径关键帧做中点压缩。"""
    if len(items) <= 2:
        return items
    kept = [items[0]]
    n = len(items)
    i = 1
    while i < n - 1:
        p0, pts0 = kept[-1]
        p1, pts1 = items[i]
        p2, pts2 = items[i + 1]
        is_prot = any(abs(p1 - pp) < 0.05 for pp in protected_pcts)
        if is_prot or abs(p2 - p0) < 1e-6 or len(pts0) != len(pts1) or len(pts1) != len(pts2):
            kept.append(items[i])
            i += 1
            continue
        f = (p1 - p0) / (p2 - p0)
        ok = True
        for (x0, y0), (x1, y1), (x2, y2) in zip(pts0, pts1, pts2):
            if abs(x1 - (x0 + (x2 - x0) * f)) > pos_tol or abs(y1 - (y0 + (y2 - y0) * f)) > pos_tol:
                ok = False
                break
        if ok:
            kept.append(items[i + 1])
            i += 2
        else:
            kept.append(items[i])
            i += 1
    if kept[-1][0] != items[-1][0]:
        kept.append(items[-1])
    return kept


def kf_transforms(name, items):
    body = "".join(
        "%.2f%%{transform:translate(%.1fpx,%.1fpx) rotate(%.1fdeg)}" % (pct, x, y, a)
        for pct, x, y, a in items
    )
    return "@keyframes %s{%s}" % (name, body)


def snake_art(t, color):
    return (
        '<ellipse cx="0.7" cy="2.2" rx="8.2" ry="7" fill="%s" opacity="0.16"/>'
        '<rect x="-6.0" y="-5.8" width="12.0" height="11.6" rx="4.4"'
        ' fill="%s" stroke="%s" stroke-width="1.4"/>'
        '<rect x="-3.5" y="-4.3" width="6.5" height="2.4" rx="1.2" fill="#fff" opacity="0.24"/>'
        '<circle cx="1.6" cy="-2.2" r="1.85" fill="%s"/>'
        '<circle cx="2.5" cy="-2.2" r="0.9" fill="%s"/>'
        '<circle cx="1.6" cy="2.4" r="1.85" fill="%s"/>'
        '<circle cx="2.5" cy="2.4" r="0.9" fill="%s"/>'
    ) % (t["shadow"], color, t["bg"], t["bg"], t["text"], t["bg"], t["text"])


def bean_art(color, bg, is_hunter=False, dead=False):
    if dead:
        return (
            '<ellipse rx="%.1f" ry="%.1f" fill="%s" stroke="#1f2328" stroke-width="1.1"/>'
            '<path d="M-3.0 -2.4 L-0.6 -0.2 M-0.6 -2.4 L-3.0 -0.2"'
            ' stroke="#2b2b2b" stroke-width="1.1" stroke-linecap="round"/>'
            '<path d="M0.8 -2.4 L3.2 -0.2 M3.2 -2.4 L0.8 -0.2"'
            ' stroke="#2b2b2b" stroke-width="1.1" stroke-linecap="round"/>'
        ) % (BEAN_RX, BEAN_RY, color)
    ring = (
        '<circle r="10.6" fill="none" stroke="#ef4444" stroke-width="1.2" opacity="0.6"'
        ' stroke-dasharray="3 2"/>'
    ) if is_hunter else ""
    crown = (
        '<path d="M-4.5 -7.5 L-4.5 -10.5 L-2 -8.8 L0 -11.5 L2 -8.8 L4.5 -10.5'
        ' L4.5 -7.5 Z" fill="#ffd54a" stroke="#c8a01e" stroke-width="0.8"/>'
    ) if is_hunter else ""
    return (
        ring
        + '<ellipse cx="0.5" cy="2.2" rx="5.8" ry="4.5" fill="#000" opacity="0.14"/>'
        + '<ellipse rx="%.1f" ry="%.1f" fill="%s" stroke="%s" stroke-width="1.15"/>'
        '<ellipse cx="-1.6" cy="-2.8" rx="2.5" ry="1.5" fill="#fff" opacity="0.32"/>'
        '<circle cx="1.7" cy="-2.0" r="1.65" fill="#fff"/>'
        '<circle cx="2.4" cy="-2.0" r="0.82" fill="#2b2b2b"/>'
        '<circle cx="1.7" cy="2.1" r="1.65" fill="#fff"/>'
        '<circle cx="2.4" cy="2.1" r="0.82" fill="#2b2b2b"/>'
        + crown
    ) % (BEAN_RX, BEAN_RY, color, bg)


def item_art(kind):
    if kind == "boost":
        return ('<circle r="5.5" fill="#fef08a" stroke="#eab308" stroke-width="1.1"/>'
                '<path d="M0.8 -3.5 L-2.0 0.3 L0.2 0.3 L-0.8 3.5 L2.2 -0.4 L0.0 -0.4 Z" fill="#b45309"/>')
    if kind == "shield":
        return ('<circle r="5.5" fill="#bae6fd" stroke="#0284c7" stroke-width="1.1"/>'
                '<path d="M0 -3.4 L3.0 -2.0 V0.4 C3.0 2.0 1.4 3.2 0 3.7 C-1.4 3.2 -3.0 2.0 -3.0 0.4 V-2.0 Z" fill="#0369a1"/>')
    if kind == "trap":
        return ('<circle r="5.5" fill="#fecaca" stroke="#dc2626" stroke-width="1.1"/>'
                '<path d="M-2.2 -2.2 L2.2 2.2 M2.2 -2.2 L-2.2 2.2" stroke="#991b1b" stroke-width="1.4" stroke-linecap="round"/>')
    if kind == "slow":
        return ('<circle r="5.5" fill="#cbd5e1" stroke="#64748b" stroke-width="1.1"/>'
                '<circle r="2.3" fill="none" stroke="#334155" stroke-width="1.2"/>')
    return ('<circle r="5.5" fill="#ddd6fe" stroke="#7c3aed" stroke-width="1.1" opacity="0.9"/>'
            '<circle r="1.8" fill="#5b21b6"/>')


def medal(face, rim):
    return (
        '<path d="M-4 -8 L0 -3 L4 -8" stroke="%s" stroke-width="2" fill="none"/>'
        '<circle r="6" fill="%s" stroke="%s" stroke-width="1.4"/>'
        '<path d="M0 -3 L1 -1 L3 -0.8 L1.5 0.7 L2 2.8 L0 1.7 L-2 2.8'
        ' L-1.5 0.7 L-3 -0.8 L-1 -1 Z" fill="#fff" opacity="0.85"/>'
    ) % (rim, face, rim)


def _validate_data(data):
    if not isinstance(data, dict):
        raise ValueError("data 应为 dict")
    for key in ("calendar", "generated_at", "timezone"):
        if key not in data:
            raise ValueError("data 缺少必填键: %s" % key)
    weeks = data["calendar"].get("weeks")
    if not isinstance(weeks, list) or len(weeks) > COLS:
        raise ValueError("calendar.weeks 不合法")
    return weeks


def _sample_indices(n, max_keys=140):
    if n <= max_keys:
        return list(range(n))
    out = [round(i * (n - 1) / float(max_keys - 1)) for i in range(max_keys)]
    return sorted(set(out))


def render(data, theme_name="light", seed=20261202):
    if theme_name not in theme_mod.THEMES or theme_name not in LEVELS:
        raise ValueError("未知主题: %r" % theme_name)
    t = theme_mod.THEMES[theme_name]
    levels = LEVELS[theme_name]
    esc = theme_mod.esc

    snake_color = (data.get("snake_color") if isinstance(data, dict) else None) or "#f97316"
    if not isinstance(snake_color, str) or not _COLOR_RE.match(snake_color):
        raise ValueError("snake_color 不合法: %r" % snake_color)

    weeks = _validate_data(data)
    grid = S.extract_grid(data)
    snk = S.solve_snk(grid)
    weights = _load_weights()
    arena = A.simulate_arena(seed=seed, weights=weights)

    n_snk = len(snk["path"])
    t_snake = max(10.0, min(22.0, n_snk * 0.075))
    t_arena = max(10.0, arena["duration"])
    play_sec = max(t_snake, t_arena)
    ceremony_sec = 4.2
    total_sec = play_sec + ceremony_sec
    play_pct = 100.0 * play_sec / total_sec

    css = [
        "text{font-family:%s}" % theme_mod.FONT,
        ".title{font-size:15px;font-weight:650;fill:%s;letter-spacing:.2px}" % t["text"],
        ".sub{font-size:8.6px;fill:%s;letter-spacing:1.7px}" % t["faint"],
        ".meta{font-size:11px;fill:%s}" % t["muted"],
        ".legend{font-size:11px;fill:%s}" % t["muted"],
        ".head,.bean{transform-box:view-box;transform-origin:0 0}",
        "@keyframes hop{0%,100%{transform:translateY(0)}40%{transform:translateY(-1.5px)}}",
        ".hop{animation:hop 1.0s ease-in-out infinite}",
        "@keyframes grid-out{0%%,%.2f%%{opacity:1}%.2f%%,100%%{opacity:0}}"
        % (play_pct, min(play_pct + 1.2, 99.5)),
        ".grid{animation:grid-out %.2fs linear infinite}" % total_sec,
    ]

    # 1) 贡献格子
    cells = []
    for col, week in enumerate(weeks):
        for row, day in enumerate(week or []):
            count = int((day or {}).get("count") or 0)
            x = GRID_X + col * CELL + 5
            y = GRID_Y + row * CELL + 5
            step = snk["eaten_at"].get((col, row))
            if count > 0 and step is not None:
                eat_t = (step / max(1, n_snk - 1)) * t_snake
                pct = 100.0 * eat_t / total_sec
                kname = "e%d_%d" % (col, row)
                css.append(
                    "@keyframes %s{0%%,%.2f%%{opacity:1}%.2f%%,100%%{opacity:0.06}}"
                    % (kname, max(pct - 0.15, 0.0), min(pct + 0.25, play_pct))
                )
                cells.append(
                    '<rect style="animation:%.2fs linear infinite %s" x="%d" y="%d"'
                    ' width="10" height="10" rx="2.4" fill="%s"/>'
                    % (total_sec, kname, x - 5, y - 5, levels[S.lvl(count)])
                )
            else:
                cells.append(
                    '<rect x="%d" y="%d" width="10" height="10" rx="2.4" fill="%s"/>'
                    % (x - 5, y - 5, levels[S.lvl(count)])
                )

    body_svg = ['<g class="grid">%s</g>' % "".join(cells)]

    # 2) 贪吃蛇关键帧 + 中点帧压缩
    fixed_len = snk["max_len"]
    snk_indices = _sample_indices(n_snk, max_keys=145)
    raw_body_kfs = []
    raw_head_kfs = []
    snk_end_pct = 100.0 * t_snake / total_sec

    def _pad_body(b_list):
        pts = list(reversed(b_list))
        while len(pts) < fixed_len:
            pts.insert(0, pts[0])
        return [(GRID_X + c * CELL + 5, GRID_Y + r * CELL + 5) for c, r in pts]

    last_pts, last_head, last_ang = None, None, 0.0
    for idx in snk_indices:
        pct = snk_end_pct * idx / max(1, n_snk - 1)
        pts = _pad_body(snk["bodies"][idx])
        hx, hy = pts[-1]
        if idx > 0:
            pc, pr = snk["path"][idx - 1]
            cc, cr = snk["path"][idx]
            last_ang = math.degrees(math.atan2(cr - pr, cc - pc))
        raw_body_kfs.append((pct, pts))
        raw_head_kfs.append((pct, hx, hy, last_ang))
        last_pts, last_head = pts, (hx, hy)

    if snk_end_pct < play_pct - 0.1:
        raw_body_kfs.append((play_pct, last_pts))
        raw_head_kfs.append((play_pct, last_head[0], last_head[1], last_ang))

    podium_y = GRID_Y + 88
    pod1_x, pod1_y = WIDTH / 2.0, podium_y - 46 - 9
    for frac in (0.35, 0.7, 1.0):
        pct = play_pct + (100.0 - play_pct) * frac
        nx = last_head[0] + (pod1_x - last_head[0]) * frac
        ny = last_head[1] + (pod1_y - last_head[1]) * frac
        ang = 0.0 if frac > 0.7 else math.degrees(math.atan2(pod1_y - last_head[1], pod1_x - last_head[0]))
        raw_head_kfs.append((pct, nx, ny, ang))
        p_pts = [
            (p[0] + (pod1_x - last_head[0]) * frac, p[1] + (pod1_y - last_head[1]) * frac)
            for p in last_pts[:-1]
        ] + [(nx, ny)]
        raw_body_kfs.append((pct, p_pts))

    body_kfs = _prune_path_kfs(raw_body_kfs, protected_pcts=(snk_end_pct, play_pct))
    head_kfs = _prune_transform_kfs(raw_head_kfs, protected_pcts=(snk_end_pct, play_pct))

    body_str = "".join("%.2f%%{d:'M%s'}" % (p, " L".join("%.1f %.1f" % pt for pt in pts)) for p, pts in body_kfs)
    css.append("@keyframes bodyrun{%s}" % body_str)
    css.append(
        ".snake-body{fill:none;stroke:%s;stroke-width:9.4;stroke-linecap:round;"
        "stroke-linejoin:round;animation:bodyrun %.2fs linear infinite}" % (snake_color, total_sec)
    )
    css.append(
        ".snake-inner{fill:none;stroke:#ffffff;stroke-opacity:0.28;stroke-width:3.4;"
        "stroke-linecap:round;stroke-linejoin:round;animation:bodyrun %.2fs linear infinite}" % total_sec
    )
    init_d = "M" + " L".join("%.1f %.1f" % pt for pt in body_kfs[0][1])
    body_svg.append('<path class="snake-body" d="%s"/>' % init_d)
    body_svg.append('<path class="snake-inner" d="%s"/>' % init_d)

    css.append(kf_transforms("headrun", head_kfs))
    css.append(".head{animation:headrun %.2fs linear infinite}" % total_sec)
    body_svg.append('<g class="head">%s</g>' % snake_art(t, snake_color))

    # 3) 场内道具
    for it in arena["items"]:
        sp = 100.0 * it["spawn_t"] / total_sec
        ep = 100.0 * min(it.get("picked_t", it["despawn_t"]), play_sec) / total_sec
        if ep <= sp + 0.2:
            continue
        iname = "it%d" % it["id"]
        css.append(
            "@keyframes %s{0%%,%.2f%%{opacity:0}%.2f%%,%.2f%%{opacity:1}%.2f%%,100%%{opacity:0}}"
            % (iname, max(0.0, sp - 0.1), sp + 0.1, max(sp + 0.1, ep - 0.1), min(ep + 0.1, 100.0))
        )
        ix = GRID_X + it["x"] * CELL + 5
        iy = GRID_Y + it["y"] * CELL + 5
        body_svg.append(
            '<g style="opacity:0;animation:%.2fs linear infinite %s" transform="translate(%.1f,%.1f)">%s</g>'
            % (total_sec, iname, ix, iy, item_art(it["kind"]))
        )

    # 4) 糖豆 2D 鬼抓人动画（中点帧压缩）
    bean_frames = arena["frames"]
    b_indices = _sample_indices(len(bean_frames), max_keys=130)

    def _rank_key(b):
        if arena["winner"] == "hunter":
            return (0 if b["is_hunter"] else 1, -b["captures"], -b["survive_t"], b["i"])
        return (0 if (not b["is_hunter"] and b["alive"]) else 1, -b["survive_t"], -b["items_picked"], b["i"])

    ranked_beans = sorted(arena["beans"], key=_rank_key)
    podium_slots = {
        ranked_beans[0]["i"]: (WIDTH / 2.0 - 150.0, podium_y - 34 - BEAN_RY),
        ranked_beans[1]["i"]: (WIDTH / 2.0 + 150.0, podium_y - 26 - BEAN_RY),
    }

    for i, spec in enumerate(BEANS):
        b_meta = arena["beans"][i]
        raw_b = []
        last_bx, last_by, last_bang = 0.0, 0.0, 0.0
        for idx in b_indices:
            fr = bean_frames[idx]
            pct = 100.0 * min(fr["t"], play_sec) / total_sec
            bs = fr["beans"][i]
            bx = GRID_X + bs["x"] * CELL + 5
            by = GRID_Y + bs["y"] * CELL + 5
            last_bx, last_by, last_bang = bx, by, bs["angle"]
            raw_b.append((pct, bx, by, last_bang))

        if t_arena < play_sec - 0.1:
            raw_b.append((play_pct, last_bx, last_by, last_bang))

        if i in podium_slots and b_meta["alive"]:
            tx, ty = podium_slots[i]
            for frac in (0.4, 0.8, 1.0):
                pct = play_pct + (100.0 - play_pct) * frac
                raw_b.append((pct, last_bx + (tx - last_bx) * frac, last_by + (ty - last_by) * frac, 0.0))
        else:
            raw_b.append((100.0, last_bx, last_by, last_bang))

        pruned_b = _prune_transform_kfs(raw_b, protected_pcts=(play_pct,))
        css.append(kf_transforms("bean%d" % i, pruned_b))
        css.append(".bean%d{animation:bean%d %.2fs linear infinite}" % (i, i, total_sec))
        art_alive = bean_art(spec["color"], t["bg"], is_hunter=b_meta["is_hunter"])

        if b_meta["death_t"] is None:
            body_svg.append('<g class="bean bean%d"><g class="hop">%s</g></g>' % (i, art_alive))
        else:
            dp = 100.0 * b_meta["death_t"] / total_sec
            fp = min(play_pct, 100.0 * (b_meta["death_t"] + 0.9) / total_sec)
            css.append("@keyframes beanop%d{0%%,%.2f%%{opacity:1}%.2f%%,100%%{opacity:0}}" % (i, max(0.0, dp - 0.05), dp))
            css.append("@keyframes deadop%d{0%%,%.2f%%{opacity:0}%.2f%%{opacity:1}%.2f%%,100%%{opacity:0}}" % (i, max(0.0, dp - 0.05), dp, fp))
            body_svg.append(
                '<g class="bean bean%d"><g style="animation:beanop%d %.2fs linear infinite"><g class="hop">%s</g></g></g>'
                % (i, i, total_sec, art_alive)
            )
            body_svg.append(
                '<g class="bean bean%d"><g style="opacity:0;animation:deadop%d %.2fs linear infinite">%s</g></g>'
                % (i, i, total_sec, bean_art(spec["color"], t["bg"], dead=True))
            )

    # 5) 颁奖台
    fade_start = max(0.0, play_pct - 100.0 * 0.4 / total_sec)
    css.append("@keyframes podium-in{0%%,%.2f%%{opacity:0}%.2f%%,100%%{opacity:1}}" % (fade_start, play_pct))
    css.append(".podium{opacity:0;animation:podium-in %.2fs linear infinite}" % total_sec)

    podium_items = [
        (1, WIDTH / 2.0, 46, "贪吃蛇 · 冠军" if snk["cleared"] else "贪吃蛇", ("#ffd54a", "#c8a01e")),
        (2, WIDTH / 2.0 - 150.0, 34, "%s · MVP" % BEANS[ranked_beans[0]["i"]]["name"], ("#dfe5ec", "#9aa4b0")),
        (3, WIDTH / 2.0 + 150.0, 26, BEANS[ranked_beans[1]["i"]]["name"], ("#e0955c", "#a56134")),
    ]
    pod_parts = ['<g class="podium">']
    for place, x, h, label, (mf, mr) in podium_items:
        pod_parts.append('<rect x="%.1f" y="%.1f" width="134" height="%d" rx="8" fill="%s" stroke="%s"/>'
                         % (x - 67, podium_y - h, h, t["panel"], t["border"]))
        pod_parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" class="legend">%d</text>'
                         % (x, podium_y - h + 16, place))
        pod_parts.append('<g transform="translate(%.1f,%.1f)">%s</g>' % (x + 42, podium_y - h - 14, medal(mf, mr)))
        pod_parts.append('<text x="%.1f" y="%.1f" class="legend" text-anchor="middle">%s</text>' % (x, podium_y + 18, esc(label)))
    pod_parts.append("</g>")
    body_svg.append("".join(pod_parts))

    # 6) 图例
    win_txt = "鬼抓完胜" if arena["winner"] == "hunter" else "鬼力竭·逃生胜"
    leg = []
    lx = PAD_X + 2
    for i, spec in enumerate(BEANS):
        tag = "(鬼)" if i == arena["hunter_idx"] else ""
        leg.append('<circle cx="%d" cy="212" r="3.6" fill="%s"/>' % (lx, spec["color"]))
        leg.append('<text x="%d" y="216" class="legend">%s%s</text>' % (lx + 9, esc(spec["name"]), tag))
        lx += 9 + 12.4 * (len(spec["name"]) + len(tag)) + 14
    leg.append('<text x="%d" y="216" class="meta" text-anchor="end">蛇吃格 %d/%d · 豆战局：%s</text>'
               % (WIDTH - PAD_X, len(snk["eaten_at"]), snk["total_targets"], win_txt))

    return "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d"'
        ' viewBox="0 0 %d %d" role="img" lang="zh-CN"'
        ' aria-label="贡献热力图：最优贪吃蛇清格，独立四只糖豆鬼抓人">'
        '<title>贡献热力图动画</title>' % (WIDTH, HEIGHT, WIDTH, HEIGHT),
        "<defs><style>", "\n".join(css), "</style></defs>",
        '<rect x="0.5" y="0.5" width="%d" height="%d" rx="16" fill="%s" stroke="%s"/>'
        % (WIDTH - 1, HEIGHT - 1, t["bg"], t["border"]),
        '<rect x="%d" y="25" width="3.5" height="17" rx="1.75" fill="%s"/>' % (PAD_X, snake_color),
        '<text x="%d" y="39" class="title">贡献热力图</text>' % (PAD_X + 12),
        '<text x="%d" y="38.5" class="sub">CONTRIBUTIONS · SNK &amp; AI ARENA</text>' % (PAD_X + 101),
        '<text x="%d" y="38.5" class="meta" text-anchor="end">更新于 %s · %s</text>'
        % (WIDTH - PAD_X, esc(data["generated_at"]), esc(data["timezone"])),
        '<line x1="%d" y1="52" x2="%d" y2="52" stroke="%s"/>' % (PAD_X, WIDTH - PAD_X, t["divider"]),
        "".join(body_svg),
        '<line x1="%d" y1="194" x2="%d" y2="194" stroke="%s"/>' % (PAD_X, WIDTH - PAD_X, t["divider"]),
        "".join(leg),
        "</svg>",
    ]) + "\n"
