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
KEYS = 180
BEAN_RX, BEAN_RY = 5.6, 6.6


def cell_px(col, row):
    return (GRID_X + col * CELL + CELL / 2.0, GRID_Y + row * CELL + CELL / 2.0)


def lvl(count):
    return 0 if count <= 0 else 1 if count <= 2 else 2 if count <= 5 else 3 if count <= 9 else 4


def kf(name, pairs):
    """pairs = [(百分比, transform 值), ...]，直接按真实时间轴写关键帧。"""
    body = "".join("%.3f%%{transform:%s}" % (pct, val) for pct, val in pairs)
    return "@keyframes %s{%s}" % (name, body)


PLAY_PCT = 100.0 * G.PLAY_SECONDS / G.TOTAL_SECONDS


# ---- 造型 -------------------------------------------------------
def crown_keyframes(name, pairs):
    """皇冠专用关键帧：位置变化写在同一时刻的前后两帧，避免插值出"飞行残影"。"""
    parts = []
    prev = None
    for pct, val in pairs:
        if val != prev:
            if prev is not None:
                parts.append("%.3f%%{transform:%s}" % (max(pct - 0.02, 0.0), prev))
            parts.append("%.3f%%{transform:%s}" % (pct, val))
            prev = val
    return "@keyframes %s{%s}" % (name, "".join(parts))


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
def _play_times():
    """比赛阶段的采样时刻 → 百分比（均匀铺在 0~PLAY_PCT）。"""
    return [PLAY_PCT * i / float(KEYS - 1) for i in range(KEYS)]


def sample_snake_head():
    pairs = []
    last_x = last_y = 0.0
    for pct in _play_times():
        t = pct / PLAY_PCT * G.PLAY_SECONDS
        gx, gy, ang = G.snake_head_point(t)
        last_x, last_y = GRID_X + gx * CELL, GRID_Y + gy * CELL
        pairs.append((pct, "translate(%.1fpx,%.1fpx) rotate(%.1fdeg)"
                      % (last_x, last_y, ang)))
    # 颁奖阶段：蛇头走到 1 号台顶面上站好（台顶 y = 84+64-46 = 102，头底贴着台面）
    target_x, target_y = WIDTH / 2, GRID_Y + 84 - 46 - 9
    for s in range(1, 7):
        f = s / 6.0
        pairs.append((PLAY_PCT + (100 - PLAY_PCT) * f,
                      "translate(%.1fpx,%.1fpx) rotate(0deg)"
                      % (last_x + (target_x - last_x) * f,
                         last_y + (target_y - last_y) * f)))
    return pairs


def sample_snake_body():
    pairs = []
    # 身体保持紧凑的 14 节：蛇头沿轨道走，身后留下被吃空的格子作为轨迹。
    BODY = 14
    for pct in _play_times():
        t = pct / PLAY_PCT * G.PLAY_SECONDS
        progress, head, _, eaten = G.snake_state(t)
        idx = int(progress) % len(G.TRACK)
        # 用 max 钳制，不回绕到轨道末尾——否则蛇头在行首时身体会连到行末，
        # 画出一条横贯全屏的斜线。
        cells = [G.TRACK[max(idx - k, 0)] for k in range(BODY - 1, -1, -1)]
        pts = [cell_px(*c) for c in cells]
        pairs.append((pct, "M" + " L".join("%.1f %.1f" % p for p in pts)))
    # 颁奖阶段：身体彻底移出画布（留一小截会横在台面上）
    pairs.append((PLAY_PCT + 0.01, "M-60 -60 L-60 -60"))
    return pairs


def bean_podium_slot(entries, i):
    """这只豆应该站第几号台（1=中间最高）；没进前三就退到场边。"""
    rank = next((e for e in entries if e["kind"] == "bean" and e["index"] == i), None)
    place = rank["place"] if rank else 99
    base_y = GRID_Y + 84
    heights = {1: 46, 2: 34, 3: 26}
    slots = {1: WIDTH / 2, 2: WIDTH / 2 - 150, 3: WIDTH / 2 + 150}
    if place in slots:
        return slots[place], base_y - heights[place] - BEAN_RY
    # 没上台的在右侧场边排队
    return WIDTH - 120 - (place - 4) * 30, base_y - 6


def sample_bean(i, entries):
    pairs = []
    last_px = last_py = 0.0
    for pct in _play_times():
        t = pct / PLAY_PCT * G.PLAY_SECONDS
        x, y, ang, _, _ = G.bean_state(t, i)
        last_px, last_py = GRID_X + x * CELL, GRID_Y + y * CELL
        pairs.append((pct, "translate(%.1fpx,%.1fpx) rotate(%.1fdeg)"
                      % (last_px, last_py, ang)))
    tx, ty = bean_podium_slot(entries, i)
    # 从 play_pct 开始走向自己的位置，到 100% 站定
    for s in range(1, 9):
        f = s / 8.0
        pairs.append((PLAY_PCT + (100 - PLAY_PCT) * f,
                      "translate(%.1fpx,%.1fpx) rotate(0deg)"
                      % (last_px + (tx - last_px) * f, last_py + (ty - last_py) * f)))
    return pairs


def sample_crown(entries):
    """皇冠：比赛中跟着队尾那只；颁奖时戴在冠军头上，并跟着它走上台。"""
    per = [[] for _ in BEANS]
    last_poses = [None] * len(BEANS)
    for pct in _play_times():
        t = pct / PLAY_PCT * G.PLAY_SECONDS
        holder = G.crown_holder(t)
        for i in range(len(BEANS)):
            x, y, _, _, _ = G.bean_state(t, i)
            pose = (GRID_X + x * CELL, GRID_Y + y * CELL - BEAN_RY - 4.5)
            last_poses[i] = pose
            per[i].append((pct, "translate(%.1fpx,%.1fpx)" % pose
                           if i == holder else "translate(-40px,-40px)"))
    champ = next((e for e in entries if e["kind"] == "bean" and e["place"] == 1), None)
    for i in range(len(BEANS)):
        if champ and champ["index"] == i:
            tx, ty = bean_podium_slot(entries, i)
            ty -= BEAN_RY + 4.5
            sx, sy = last_poses[i]
            for s in range(1, 9):
                f = s / 8.0
                per[i].append((PLAY_PCT + (100 - PLAY_PCT) * f,
                               "translate(%.1fpx,%.1fpx)"
                               % (sx + (tx - sx) * f, sy + (ty - sy) * f)))
        else:
            for s in range(1, 9):
                per[i].append((PLAY_PCT + (100 - PLAY_PCT) * s / 8.0,
                               "translate(-40px,-40px)"))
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
    body_pairs = sample_snake_body()
    d_steps = "".join("%.3f%%{d:'%s'}" % (pct, d) for pct, d in body_pairs)
    css.append("@keyframes bodyrun{%s}" % d_steps)
    css.append(".snake-body{fill:none;stroke:var(--cs);stroke-width:9;stroke-linecap:round;"
               "stroke-linejoin:round;animation:bodyrun %.2fs steps(1,end) infinite}"
               % G.TOTAL_SECONDS)
    body.append('<path class="snake-body" d="%s"/>' % body_pairs[0][1])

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

    # 皇冠：显隐必须在同一时刻瞬间切换，否则 CSS 会把"隐藏位置"当前一帧插值，
    # 拖出一道划过画面的残影。
    for i, frames in enumerate(sample_crown(entries)):
        css.append(crown_keyframes("crown%d" % i, frames))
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
        # 角色本身由动画关键帧"走上台"（见 sample_bean / sample_snake_head），
        # 这里只画台子、名次、奖牌和名字，否则同一个角色会被重复画一遍。
        m = medals[place - 1]
        parts.append('<g transform="translate(%.1f,%.1f)">%s</g>'
                     % (x + 38, base - h - 14, medal(*m)))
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
