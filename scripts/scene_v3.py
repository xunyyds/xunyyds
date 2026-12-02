#!/usr/bin/env python3
"""贡献热力图动画 v3：基于 game_lite 解析模型，轻量、平滑、可复现。

时间轴：0~30s 游戏（蛇吃满 371 格、四豆追逐换冠、意外触蛇阵亡），
        30~34s 颁奖台结算（清场、排名、金银铜奖牌），然后无缝循环。
所有元素由同一总时长的 CSS 关键帧驱动，只烘焙 ~120 帧。
"""

import math

import game_lite as G
import theme as theme_mod

WIDTH, HEIGHT = 880, 230
PAD_X = 24
CELL = G.CELL
COLS, ROWS = G.COLS, G.ROWS
GRID_W, GRID_H = COLS * CELL, ROWS * CELL
GRID_X = (WIDTH - GRID_W) // 2
GRID_Y = 64

BEANS = G.BEANS
LEVELS = {
    "light": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
    "dark": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
}
KEYS = 120
BEAN_RX, BEAN_RY = 5.6, 6.6


def cell_px(col, row):
    return (GRID_X + col * CELL + CELL / 2.0, GRID_Y + row * CELL + CELL / 2.0)


def lvl(count):
    return 0 if count <= 0 else 1 if count <= 2 else 2 if count <= 5 else 3 if count <= 9 else 4


def kf(name, samples):
    parts = []
    n = len(samples)
    for i in range(KEYS):
        val = samples[int(i * n / KEYS) % n]
        parts.append("%.3f%%{transform:%s}" % (100.0 * i / KEYS, val))
    parts.append("100%%{transform:%s}" % samples[0])
    return "@keyframes %s{%s}" % (name, "".join(parts))


# ---- 造型 -------------------------------------------------------
def snake_art(t):
    return (
        '<ellipse cx="0.6" cy="2" rx="8.2" ry="7" fill="%s" opacity="0.16"/>'
        '<rect x="-5.9" y="-5.9" width="11.8" height="11.8" rx="4.2"'
        ' style="fill:var(--cs)" stroke="%s" stroke-width="1.4"/>'
        '<circle cx="1.2" cy="-2.2" r="1.85" fill="%s"/>'
        '<circle cx="2.2" cy="-2.2" r="0.9" fill="%s"/>'
        '<circle cx="1.2" cy="2.6" r="1.85" fill="%s"/>'
        '<circle cx="2.2" cy="2.6" r="0.9" fill="%s"/>'
    ) % (t["shadow"], t["bg"], t["bg"], t["text"], t["bg"], t["text"])


def bean_art(color, bg, dead=False):
    if dead:
        return (
            '<ellipse rx="%.1f" ry="%.1f" fill="%s" stroke="%s" stroke-width="1.1"/>'
            '<path d="M-3.2 -2.6 L-0.6 -0.2 M-0.6 -2.6 L-3.2 -0.2"'
            ' stroke="#2b2b2b" stroke-width="1.1" stroke-linecap="round"/>'
            '<path d="M0.8 -2.6 L3.4 -0.2 M3.4 -2.6 L0.8 -0.2"'
            ' stroke="#2b2b2b" stroke-width="1.1" stroke-linecap="round"/>'
        ) % (BEAN_RX, BEAN_RY, color, "#1f2328")
    return (
        '<ellipse rx="%.1f" ry="%.1f" fill="%s" stroke="%s" stroke-width="1.1"/>'
        '<circle cx="1.4" cy="-1.8" r="1.42" fill="#fff"/>'
        '<circle cx="1.95" cy="-1.8" r="0.72" fill="#2b2b2b"/>'
        '<circle cx="1.4" cy="1.9" r="1.42" fill="#fff"/>'
        '<circle cx="1.95" cy="1.9" r="0.72" fill="#2b2b2b"/>'
    ) % (BEAN_RX, BEAN_RY, color, bg)


def crown_art():
    return (
        '<path d="M-5.5 2.2 L-5.5 -1.4 L-2.8 0.4 L0 -2.6 L2.8 0.4 L5.5 -1.4'
        ' L5.5 2.2 Z" fill="#ffd54a" stroke="#c8a01e" stroke-width="0.9"/>'
        '<rect x="-5.5" y="2.2" width="11" height="1.8" rx="0.9" fill="#c8a01e"/>'
    )


def medal(face, rim):
    return (
        '<path d="M-4 -8 L0 -3 L4 -8" stroke="%s" stroke-width="2" fill="none"/>'
        '<circle r="6" fill="%s" stroke="%s" stroke-width="1.4"/>'
        '<path d="M0 -3 L1 -1 L3 -0.8 L1.5 0.7 L2 2.8 L0 1.7 L-2 2.8'
        ' L-1.5 0.7 L-3 -0.8 L-1 -1 Z" fill="#fff" opacity="0.85"/>'
    ) % (rim, face, rim)


# ---- 采样 -------------------------------------------------------
def sample_snake_head():
    out = []
    for i in range(KEYS):
        t = i / float(KEYS) * G.PLAY_SECONDS
        _, head, _, _ = G.snake_state(t)
        x, y = cell_px(*head)
        nxt = G.TRACK[(G.TRACK.index(head) + 1) % len(G.TRACK)]
        nx, ny = cell_px(*nxt)
        ang = math.degrees(math.atan2(y - ny, x - nx))
        out.append("translate(%.1fpx,%.1fpx) rotate(%.1fdeg)" % (x, y, ang))
    out.append("translate(%.1fpx,%.1fpx) rotate(0deg)"
               % (WIDTH / 2 + 96, GRID_Y + 84 - 46 - 10))
    return out


def sample_snake_body():
    paths = []
    # 身体保持紧凑的 14 节：蛇头沿轨道走，身后留下被吃空的格子作为轨迹。
    # 若让身体长度等于已吃格数（371 节），整张图会被糊成一坨。
    BODY = 14
    for i in range(KEYS):
        t = i / float(KEYS) * G.PLAY_SECONDS
        progress, head, _, eaten = G.snake_state(t)
        idx = int(progress) % len(G.TRACK)
        cells = [G.TRACK[(idx - k) % len(G.TRACK)] for k in range(BODY - 1, -1, -1)]
        pts = [cell_px(*c) for c in cells]
        paths.append("M" + " L".join("%.1f %.1f" % p for p in pts))
    # 颁奖阶段：身体缩到 1 号台后方，别横在台面上
    tail = "M%.1f %.1f L%.1f %.1f" % (
        WIDTH / 2 + 96, GRID_Y + 84 - 46 - 10,
        WIDTH / 2 + 110, GRID_Y + 84 - 46 - 8,
    )
    paths.append(tail)
    return paths


def sample_bean(i, entries):
    out = []
    for k in range(KEYS):
        t = k / float(KEYS) * G.PLAY_SECONDS
        x, y, ang, _, _ = G.bean_state(t, i)
        px = GRID_X + x * CELL
        py = GRID_Y + y * CELL
        out.append("translate(%.1fpx,%.1fpx) rotate(%.1fdeg)" % (px, py, ang))
    rank = next((e for e in entries if e["kind"] == "bean" and e["index"] == i), None)
    place = rank["place"] - 1 if rank else 3
    base_y = GRID_Y + 84
    heights = {1: 46, 2: 34, 3: 26, 4: 18}
    slots = {0: WIDTH / 2, 1: WIDTH / 2 - 150, 2: WIDTH / 2 + 150, 3: WIDTH / 2 + 262}
    place = min(place, 3)
    out.append("translate(%.1fpx,%.1fpx) rotate(0deg)"
               % (slots[place], base_y - heights[place + 1] - BEAN_RY))
    return out


def sample_crown(entries):
    per = [[] for _ in BEANS]
    for k in range(KEYS):
        t = k / float(KEYS) * G.PLAY_SECONDS
        holder = G.crown_holder(t)
        for i in range(4):
            if i == holder:
                x, y, _, _, _ = G.bean_state(t, i)
                per[i].append("translate(%.1fpx,%.1fpx)"
                              % (GRID_X + x * CELL, GRID_Y + y * CELL - BEAN_RY - 4))
            else:
                per[i].append("translate(-30px,-30px)")
    champ = next((e for e in entries if e["kind"] == "bean" and e["place"] == 1), None)
    for i in range(4):
        if champ and champ["index"] == i:
            x, y, _, _, _ = G.bean_state(G.PLAY_SECONDS - 0.01, i)
            per[i].append("translate(%.1fpx,%.1fpx)"
                          % (GRID_X + x * CELL, GRID_Y + y * CELL - BEAN_RY - 4))
        else:
            per[i].append("translate(-30px,-30px)")
    return per


# ---- 渲染 -------------------------------------------------------
def render(data, theme_name="light", seed=20261202):
    t = theme_mod.THEMES.get(theme_name) or theme_mod.THEMES["light"]
    levels = LEVELS[theme_name]
    esc = theme_mod.esc
    entries = G.ranking(seed)
    eaten = G.eaten_cells()
    play_pct = 100.0 * G.PLAY_SECONDS / G.TOTAL_SECONDS

    css = [
        "text{font-family:%s}" % theme_mod.FONT,
        ".title{font-size:15px;font-weight:650;fill:%s;letter-spacing:.2px}" % t["text"],
        ".sub{font-size:8.6px;fill:%s;letter-spacing:1.7px}" % t["faint"],
        ".meta{font-size:11px;fill:%s}" % t["muted"],
        ".legend{font-size:11px;fill:%s}" % t["muted"],
        ".head,.bean,.crown{transform-box:view-box;transform-origin:0 0}",
        "@keyframes hop{0%,100%{transform:translateY(0)}40%{transform:translateY(-1.6px)}}",
        ".hop{animation:hop 1.1s ease-in-out infinite}",
        "@keyframes grid-out{0%%,%.3f%%{opacity:1}%.3f%%,100%%{opacity:0}}"
        % (play_pct, play_pct + 1.2),
        ".grid{animation:grid-out %.2fs linear infinite}" % G.TOTAL_SECONDS,
    ]

    # 网格：被吃格子淡出
    cells = []
    eat_css = []
    weeks = data["calendar"]["weeks"]
    for col, week in enumerate(weeks):
        for row, day in enumerate(week):
            count = int(day.get("count") or 0)
            x = GRID_X + col * CELL
            y = GRID_Y + row * CELL
            cell = (col, row)
            if count > 0 and cell in eaten:
                pct = 100.0 * min(eaten[cell], G.PLAY_SECONDS) / G.TOTAL_SECONDS
                name = "e%d_%d" % (col, row)
                eat_css.append(
                    "@keyframes %s{0%%,%.3f%%{opacity:1}%.3f%%,100%%{opacity:0.06}}"
                    % (name, max(pct - 0.2, 0), pct + 0.3))
                cells.append('<rect class="c" style="animation-name:%s" x="%d" y="%d"'
                             ' width="10" height="10" rx="2.4" fill="%s"/>'
                             % (name, x, y, levels[lvl(count)]))
            else:
                cells.append('<rect x="%d" y="%d" width="10" height="10" rx="2.4"'
                             ' fill="%s"/>' % (x, y, levels[lvl(count)]))
    css.extend(eat_css)

    body = ['<g class="grid">%s</g>' % "".join(cells)]

    # 蛇身
    body_samples = sample_snake_body()
    d_steps = "".join("%.3f%%{d:'%s'}" % (100.0 * i / KEYS, d)
                      for i, d in enumerate(body_samples))
    css.append("@keyframes bodyrun{%s}" % d_steps)
    css.append(".snake-body{fill:none;stroke:var(--cs);stroke-width:9;stroke-linecap:round;"
               "stroke-linejoin:round;animation:bodyrun %.2fs steps(1,end) infinite}"
               % G.TOTAL_SECONDS)
    body.append('<path class="snake-body" d="%s"/>' % body_samples[0])

    # 蛇头
    css.append(kf("headrun", sample_snake_head()))
    css.append(".head{animation:headrun %.2fs linear infinite}" % G.TOTAL_SECONDS)
    body.append('<g class="head">%s</g>' % snake_art(t))

    # 糖豆
    for i, spec in enumerate(BEANS):
        css.append(kf("bean%d" % i, sample_bean(i, entries)))
        css.append(".bean%d{animation:bean%d %.2fs linear infinite}"
                   % (i, i, G.TOTAL_SECONDS))
        body.append('<g class="bean bean%d"><g class="hop">%s</g></g>'
                    % (i, bean_art(spec["color"], t["bg"])))

    # 皇冠
    for i, frames in enumerate(sample_crown(entries)):
        css.append(kf("crown%d" % i, frames))
        css.append(".crown%d{animation:crown%d %.2fs linear infinite}"
                   % (i, i, G.TOTAL_SECONDS))
        body.append('<g class="crown crown%d">%s</g>' % (i, crown_art()))

    # 颁奖台
    podium, pod_css = _podium(entries, t, play_pct)
    css.extend(pod_css)
    body.append(podium)

    # 图例
    legend = _legend(t)

    return _doc(t, css, body, legend, data, levels, esc)


def _podium(entries, t, play_pct):
    esc = theme_mod.esc
    css = [
        "@keyframes podium-in{0%%,%.3f%%{opacity:0}%.3f%%,100%%{opacity:1}}"
        % (play_pct, play_pct + 1.5),
        ".podium{opacity:0;animation:podium-in 34s linear infinite}",
    ]
    parts = ['<g class="podium">']
    base = GRID_Y + 84
    heights = {1: 46, 2: 34, 3: 26, 4: 18}
    slots = {1: WIDTH / 2, 2: WIDTH / 2 - 150, 3: WIDTH / 2 + 150, 4: WIDTH / 2 + 262}
    medals = [("#ffd54a", "#c8a01e"), ("#dfe5ec", "#9aa4b0"), ("#e0955c", "#a56134")]
    for e in entries[:3]:
        place = e["place"]
        x = slots[place]
        h = heights[place]
        parts.append('<rect x="%.1f" y="%.1f" width="120" height="%d" rx="8"'
                     ' fill="%s" stroke="%s"/>'
                     % (x - 60, base - h, h, t["panel"], t["border"]))
        parts.append('<text x="%.1f" y="%.1f" text-anchor="middle" class="legend">%d</text>'
                     % (x, base - h + 16, place))
        # 角色站在台面上：脚下投影 + 冠军稍放大，像领奖的选手
        scale = 1.28 if place == 1 else 1.1
        parts.append('<ellipse cx="%.1f" cy="%.1f" rx="14" ry="3" fill="%s" opacity="0.18"/>'
                     % (x, base - h - 1, t["shadow"]))
        if e["kind"] == "snake":
            art = '<g transform="translate(%.1f,%.1f) scale(%.2f)">%s</g>' % (
                x, base - h - 17, scale, snake_art(t))
        else:
            art = '<g transform="translate(%.1f,%.1f) scale(%.2f)">%s</g>' % (
                x, base - h - BEAN_RY - 2, scale, bean_art(e["color"], t["bg"]))
        parts.append(art)
        if place <= 3:
            m = medals[place - 1]
            parts.append('<g transform="translate(%.1f,%.1f)">%s</g>'
                         % (x + 34, base - h - 34, medal(*m)))
        parts.append('<text x="%.1f" y="%.1f" class="legend" text-anchor="middle">%s</text>'
                     % (x, base + 18, esc(e["name"])))
    parts.append('</g>')
    return "".join(parts), css


def _legend(t):
    esc = theme_mod.esc
    parts = []
    x = PAD_X + 2
    for spec in BEANS:
        parts.append('<circle cx="%d" cy="204" r="3.6" fill="%s"/>' % (x, spec["color"]))
        parts.append('<text x="%d" y="208" class="legend">%s</text>'
                     % (x + 9, esc(spec["name"])))
        x += 9 + 12.4 * len(spec["name"]) + 18
    return "".join(parts)


def _doc(t, css, body, legend, data, levels, esc):
    return "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d"'
        ' viewBox="0 0 %d %d" role="img" lang="zh-CN"'
        ' aria-label="贡献热力图：贪吃蛇吃格子，四只糖豆鬼抓人，结束后颁奖">'
        '<title>贡献热力图动画</title>' % (WIDTH, HEIGHT, WIDTH, HEIGHT),
        "<defs><style>", "\n".join(css), "</style>",
        "<style>:root{--cs:%s;--c0:%s;--c1:%s;--c2:%s;--c3:%s;--c4:%s}</style>"
        % (data.get("snake_color") or "#ec4899", *levels),
        "</defs>",
        '<rect x="0.5" y="0.5" width="%d" height="%d" rx="16" fill="%s" stroke="%s"/>'
        % (WIDTH - 1, HEIGHT - 1, t["bg"], t["border"]),
        '<rect x="%d" y="25" width="3.5" height="17" rx="1.75" style="fill:var(--cs)"/>'
        % PAD_X,
        '<text x="%d" y="39" class="title">贡献热力图</text>' % (PAD_X + 12),
        '<text x="%d" y="38.5" class="sub">CONTRIBUTIONS</text>' % (PAD_X + 101),
        '<text x="%d" y="38.5" class="meta" text-anchor="end">更新于 %s · %s</text>'
        % (WIDTH - PAD_X, esc(data["generated_at"]), esc(data["timezone"])),
        '<line x1="%d" y1="52" x2="%d" y2="52" stroke="%s"/>'
        % (PAD_X, WIDTH - PAD_X, t["divider"]),
        "".join(body),
        '<line x1="%d" y1="188" x2="%d" y2="188" stroke="%s"/>'
        % (PAD_X, WIDTH - PAD_X, t["divider"]),
        legend,
        '<text x="%d" y="220" class="legend" text-anchor="end">贪吃蛇吃格子 · 糖豆鬼抓人</text>'
        % (WIDTH - PAD_X),
        "</svg>",
    ]) + "\n"


if __name__ == "__main__":
    import argparse
    import json
    import os

    p = argparse.ArgumentParser()
    p.add_argument("--data", default="build/data.json")
    p.add_argument("--out", default="build")
    p.add_argument("--color", default=None)
    p.add_argument("--seed", type=int, default=20261202)
    args = p.parse_args()

    data = json.load(open(args.data, encoding="utf-8"))
    if args.color:
        data["snake_color"] = args.color
    os.makedirs(args.out, exist_ok=True)
    for name in ("light", "dark"):
        svg = render(data, name, seed=args.seed)
        suffix = "" if name == "light" else "-dark"
        path = os.path.join(args.out, "scene" + suffix + ".svg")
        open(path, "w", encoding="utf-8", newline="\n").write(svg)
        print("wrote %s (%d bytes)" % (path, len(svg)))
