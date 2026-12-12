#!/usr/bin/env python3
"""贡献热力图动画 v3：基于 game_lite 解析模型，轻量、平滑、可复现。

时间轴：0~30s 游戏（蛇吃满 371 格、四豆追逐换冠、意外触蛇阵亡），
        30~34s 颁奖结算（蛇戴金牌立于 1 号台、皇冠归最高名次的存活豆），循环。
所有元素由同一总时长的 CSS 关键帧驱动，只烘焙 KEYS(180) 帧。
蛇身规格 = game_lite.SNAKE_VISUAL_BODY 节连续轨迹点，与蛇头同步线性插值。
"""

import math
import re

import game_lite as G
import theme as theme_mod

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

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


def lvl(count):
    return 0 if count <= 0 else 1 if count <= 2 else 2 if count <= 5 else 3 if count <= 9 else 4


def kf(name, pairs):
    """pairs = [(百分比, transform 值), ...]，直接按真实时间轴写关键帧。

    rotate 角做连续展开（相邻帧差归一到 (-180,180]）：CSS 对 rotate 数值
    线性插值，未展开时 ±180° 附近会整圈长转。
    """
    out = []
    prev_rot = None
    for pct, val in pairs:
        m = re.search(r"rotate\((-?[\d.]+)deg\)", val)
        if m:
            rot = float(m.group(1))
            if prev_rot is not None:
                while rot - prev_rot > 180.0:
                    rot -= 360.0
                while rot - prev_rot <= -180.0:
                    rot += 360.0
            prev_rot = rot
            val = val[:m.start(1)] + "%.1f" % rot + val[m.end(1):]
        out.append((pct, val))
    body = "".join("%.3f%%{transform:%s}" % (pct, val) for pct, val in out)
    return "@keyframes %s{%s}" % (name, body)


PLAY_PCT = 100.0 * G.PLAY_SECONDS / G.TOTAL_SECONDS


# ---- 造型 -------------------------------------------------------
def snake_art(t, color):
    return (
        '<ellipse cx="0.6" cy="2" rx="8.2" ry="7" fill="%s" opacity="0.16"/>'
        '<rect x="-5.9" y="-5.9" width="11.8" height="11.8" rx="4.2"'
        ' fill="%s" stroke="%s" stroke-width="1.4"/>'
        '<circle cx="1.2" cy="-2.2" r="1.85" fill="%s"/>'
        '<circle cx="2.2" cy="-2.2" r="0.9" fill="%s"/>'
        '<circle cx="1.2" cy="2.6" r="1.85" fill="%s"/>'
        '<circle cx="2.2" cy="2.6" r="0.9" fill="%s"/>'
    ) % (t["shadow"], color, t["bg"], t["bg"], t["text"], t["bg"], t["text"])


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


def _t_to_pct(t):
    return PLAY_PCT * t / G.PLAY_SECONDS


def _direction_change_indices():
    """运动环上方向改变的格下标（转角格）：到此下标的帧可消除拐角切角误差。"""
    out = []
    track = G.MOVEMENT_TRACK
    n = len(track)
    for j in range(n):
        x0, y0 = track[j - 1]
        x1, y1 = track[j]
        x2, y2 = track[(j + 1) % n]
        if (x1 - x0, y1 - y0) != (x2 - x1, y2 - y1):
            out.append(j)
    return out


_DIR_CHANGES = _direction_change_indices()


def _frame_pcts(extra_times=()):
    """均匀帧 + 事件帧（合并去重、升序）：事件帧距既有帧 <0.01% 时跳过。"""
    pcts = list(_play_times())
    for t in extra_times:
        if not (0.0 < t < G.PLAY_SECONDS):
            continue
        p = _t_to_pct(t)
        if all(abs(p - q) > 0.01 for q in pcts):
            pcts.append(p)
    return sorted(pcts)


def _corner_times(ahead):
    """基线弧长超前量 ahead 的豆/头在转角格的时刻。"""
    return [(j - ahead) / G.SNAKE_SPEED_CELLS for j in _DIR_CHANGES]


def _head_pass_times(i):
    """迎面交错峰值时刻（基线几何扫描）：豆与头邻行同列的 dx 局部极小时间。"""
    ahead = G.slot_ahead(i)
    times = []
    prev_dx = None
    steps = int(G.PLAY_SECONDS / 0.005)
    vals = []
    for k in range(steps + 1):
        t = k * 0.005
        prog = t * G.SNAKE_SPEED_CELLS
        hx, hy = G.track_point(prog)[:2]
        bx, by = G.track_point(prog + ahead)[:2]
        vals.append((abs(bx - hx), abs(by - hy)))
    for k in range(1, steps):
        dx, dy = vals[k]
        if (dx <= vals[k - 1][0] and dx <= vals[k + 1][0] and dx < G.HEADPASS_DX
                and 0.55 <= dy <= 1.6 and (prev_dx is None or dx < prev_dx - 0.05)):
            times.append(k * 0.005)
            prev_dx = dx
        elif dx >= G.HEADPASS_DX:
            prev_dx = None
    return times


def _bean_event_times(i):
    times = list(_corner_times(G.slot_ahead(i))) + _head_pass_times(i)
    death = G.DEATH_TIMES.get(i)
    if death is not None:
        times += [death, death + G.CORPSE_SLIDE_SECONDS, death + G.DEATH_FADE_SECONDS]
    return times


def _crown_event_times():
    times = [k * G.SWAP_SECONDS for k in range(1, int(G.PLAY_SECONDS / G.SWAP_SECONDS) + 1)]
    times += list(G.DEATH_TIMES.values())
    # 每次切换前 7ms 的跟随帧：阶跃保持帧取到切换前位姿，避免皇冠提前一帧停滞
    times += [t - 0.007 for t in list(times) if t > 0.01]
    return times


def _ceremony_fracs():
    return [s / 12.0 for s in range(1, 13)]


def _bean_ceremony_xy(i, sx, sy, tx, ty, f):
    """颁奖三段路径（纵→横→纵，途经本豆专属车行道）：车道间距 16px 互不相交。"""
    lane_y = 56.0 + i * 16.0
    if f < 0.30:
        u = f / 0.30
        return (sx, sy + (lane_y - sy) * u), (90.0 if lane_y >= sy else -90.0)
    if f < 0.65:
        u = (f - 0.30) / 0.35
        return (sx + (tx - sx) * u, lane_y), (0.0 if tx >= sx else 180.0)
    u = (f - 0.65) / 0.35
    return (tx, lane_y + (ty - lane_y) * u), (90.0 if ty >= lane_y else -90.0)


def _snake_ceremony_xy(sx, sy, tx, ty, f):
    """蛇头颁奖两段路径（先纵对齐台面高、再横入位）：返回 ((x,y), 朝向角)。"""
    if f < 0.35:
        u = f / 0.35
        return (sx, sy + (ty - sy) * u), (90.0 if ty >= sy else -90.0)
    if f < 0.80:
        u = (f - 0.35) / 0.45
        return (sx + (tx - sx) * u, ty), (0.0 if tx >= sx else 180.0)
    return (tx, ty), 0.0


def sample_snake_head():
    pairs = []
    last_x = last_y = 0.0
    for pct in _frame_pcts(_corner_times(0.0)):
        t = pct / PLAY_PCT * G.PLAY_SECONDS
        gx, gy, ang = G.snake_head_point(t)
        last_x, last_y = GRID_X + gx * CELL, GRID_Y + gy * CELL
        pairs.append((pct, "translate(%.1fpx,%.1fpx) rotate(%.1fdeg)"
                      % (last_x, last_y, ang)))
    target_x, target_y = WIDTH / 2, GRID_Y + 84 - 46 - 9
    for f in _ceremony_fracs():
        (x, y), ang = _snake_ceremony_xy(last_x, last_y, target_x, target_y, f)
        pairs.append((PLAY_PCT + (100 - PLAY_PCT) * f,
                      "translate(%.1fpx,%.1fpx) rotate(%.1fdeg)" % (x, y, ang)))
    return pairs


def sample_snake_body():
    """蛇身：恒定 SNAKE_VISUAL_BODY 个连续轨迹点（进度−k），与蛇头同帧同步。

    互不相同点数 = min(已吃+1, BODY)（见 game_lite.snake_state）；早期不足
    的点以起点重复补齐到 BODY 个，使 path 结构恒定可线性插值（补齐重复点
    不是独立身节）。颁奖阶段各点收束到台顶头身一线（头身同去向）。
    """
    pairs = []
    BODY = G.SNAKE_VISUAL_BODY
    play_pts = None
    for pct in _frame_pcts(_corner_times(0.0)):
        t = pct / PLAY_PCT * G.PLAY_SECONDS
        progress = G.snake_state(t)[0]
        pts = []
        for k in range(BODY - 1, -1, -1):
            gx, gy, _ = G.track_point(max(progress - k, 0.0))
            pts.append((GRID_X + gx * CELL, GRID_Y + gy * CELL))
        pairs.append((pct, "M" + " L".join("%.1f %.1f" % p for p in pts)))
        play_pts = pts
    target_x, target_y = WIDTH / 2, GRID_Y + 84 - 46 - 9
    head_x, head_y = play_pts[-1]
    for f in _ceremony_fracs():
        # 身节沿蛇头颁奖路径延迟跟随（尖点恒等于头位）；整体由 PLAY 姿势渐入尾迹
        w = min(f / 0.5, 1.0)
        w = w * w * (3 - 2 * w)
        pts = []
        for j in range(BODY):
            lag = (BODY - 1 - j) * 0.045
            (tx_, ty_), _ang = _snake_ceremony_xy(
                head_x, head_y, target_x, target_y, max(f - lag, 0.0))
            if j == BODY - 1:
                pts.append((tx_, ty_))
            else:
                pts.append((play_pts[j][0] + (tx_ - play_pts[j][0]) * w,
                            play_pts[j][1] + (ty_ - play_pts[j][1]) * w))
        pairs.append((PLAY_PCT + (100 - PLAY_PCT) * f,
                      "M" + " L".join("%.1f %.1f" % p for p in pts)))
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
    last_ang = 0.0
    for pct in _frame_pcts(_bean_event_times(i)):
        t = pct / PLAY_PCT * G.PLAY_SECONDS
        x, y, ang, _, _ = G.bean_state(t, i)  # 阵亡后含离轨滑行位姿
        last_px, last_py = GRID_X + x * CELL, GRID_Y + y * CELL
        last_ang = ang
        pairs.append((pct, "translate(%.1fpx,%.1fpx) rotate(%.1fdeg)"
                      % (last_px, last_py, ang)))
    if i in G.DEATH_TIMES:
        # 死豆不上台：颁奖全程保持滑行后的冻结位姿（渲染层已淡出）
        for f in _ceremony_fracs():
            pairs.append((PLAY_PCT + (100 - PLAY_PCT) * f,
                          "translate(%.1fpx,%.1fpx) rotate(%.1fdeg)"
                          % (last_px, last_py, last_ang)))
        return pairs
    tx, ty = bean_podium_slot(entries, i)
    for f in _ceremony_fracs():
        (x, y), ang = _bean_ceremony_xy(i, last_px, last_py, tx, ty, f)
        pairs.append((PLAY_PCT + (100 - PLAY_PCT) * f,
                      "translate(%.1fpx,%.1fpx) rotate(%.1fdeg)" % (x, y, ang)))
    return pairs


def sample_crown(entries):
    """皇冠：比赛中跟着当前持有者（存活豆轮转，事件对齐帧）；颁奖时归最高
    名次的存活豆（蛇是唯一冠军，皇冠规格 = 豆方冠军 place 2），随其三段路径上台。"""
    per = [[] for _ in BEANS]
    last_poses = [None] * len(BEANS)
    for i in range(len(BEANS)):
        # 每只豆的皇冠帧含其自身事件帧（转角/迎面峰值/死亡），跟随不丢拐角
        for pct in _frame_pcts(_crown_event_times() + _bean_event_times(i)):
            t = pct / PLAY_PCT * G.PLAY_SECONDS
            # 边界事件帧经百分比往返后浮点可落回上一持有者，+1e-4s 扰动对齐真时刻
            holder = G.crown_holder(min(t + 1e-4, G.PLAY_SECONDS))
            x, y, _, _, _ = G.bean_state(t, i)
            pose = (GRID_X + x * CELL, GRID_Y + y * CELL - BEAN_RY - 4.5)
            last_poses[i] = pose
            per[i].append((pct, "translate(%.1fpx,%.1fpx)" % pose
                           if i == holder else "translate(-40px,-40px)"))
    champ = next((e for e in entries if e["kind"] == "bean" and e.get("alive")), None)
    # 颁奖起点帧：冠军在 PLAY_PCT 处的皇冠位姿（与上一持有者阶跃切换的锚点）
    if champ is not None:
        ci = champ["index"]
        per[ci].append((PLAY_PCT, "translate(%.1fpx,%.1fpx)" % last_poses[ci]))
    for i in range(len(BEANS)):
        if champ and champ["index"] == i:
            tx, ty = bean_podium_slot(entries, i)
            sx, sy = last_poses[i]
            for f in _ceremony_fracs():
                (x, y), _ang = _bean_ceremony_xy(i, sx, sy + BEAN_RY + 4.5, tx, ty, f)
                y -= BEAN_RY + 4.5
                per[i].append((PLAY_PCT + (100 - PLAY_PCT) * f,
                               "translate(%.1fpx,%.1fpx)" % (x, y)))
        else:
            for f in _ceremony_fracs():
                per[i].append((PLAY_PCT + (100 - PLAY_PCT) * f,
                               "translate(-40px,-40px)"))
    # 连续段线性跟随（与豆身同插值）；仅显隐切换处插入阶跃保持帧（防飞行残影）
    return [_crown_switch_steps(frames) for frames in per]


def _is_hidden(val):
    return val == "translate(-40px,-40px)"


def _crown_switch_steps(pairs):
    out = []
    for pct, val in pairs:
        if out and val == out[-1][1]:
            continue  # 合并同值帧（Platane/snk 思路）：恒定段只留首帧
        if out and _is_hidden(out[-1][1]) != _is_hidden(val):
            if pct - out[-1][0] > 0.02:
                out.append((pct - 0.02, out[-1][1]))
            else:  # 同 pct 锚点（PLAY 交界）：前帧回退 0.02% 形成阶跃
                out[-1] = (pct - 0.02, out[-1][1])
        out.append((pct, val))
    return out


def _validate_data(data):
    """数据形状守卫：必填键与 53×7 上限，违规明示抛错而非静默错位。"""
    if not isinstance(data, dict):
        raise ValueError("data 应为 dict，实际 %s" % type(data).__name__)
    for key in ("calendar", "generated_at", "timezone"):
        if key not in data:
            raise ValueError("data 缺少必填键: %s" % key)
    weeks = data["calendar"].get("weeks") if isinstance(data["calendar"], dict) else None
    if not isinstance(weeks, list):
        raise ValueError("data['calendar']['weeks'] 应为 list")
    if len(weeks) > COLS:
        raise ValueError("weeks 共 %d 周，超过网格 %d 列" % (len(weeks), COLS))
    for idx, week in enumerate(weeks):
        if not isinstance(week, list) or len(week) > ROWS:
            raise ValueError("第 %d 周的天数不合法（应为 ≤%d 的 list）" % (idx, ROWS))
        for day in week:
            if not isinstance(day, dict):
                raise ValueError("第 %d 周存在非 dict 的 day: %r" % (idx, day))
            count = day.get("count")
            if count is not None:
                try:
                    int(count)
                except (TypeError, ValueError):
                    raise ValueError("第 %d 周 day.count 不可转 int: %r" % (idx, count))
    return weeks


# ---- 渲染 -------------------------------------------------------
def render(data, theme_name="light", seed=20261202):
    if theme_name not in theme_mod.THEMES or theme_name not in LEVELS:
        raise ValueError("未知主题 %r（可选: %s）" % (theme_name, ", ".join(sorted(LEVELS))))
    t = theme_mod.THEMES[theme_name]
    levels = LEVELS[theme_name]
    esc = theme_mod.esc
    snake_color = data.get("snake_color") if isinstance(data, dict) else None
    snake_color = snake_color or "#ec4899"
    if not isinstance(snake_color, str) or not _COLOR_RE.match(snake_color):
        raise ValueError("snake_color 不合法（须 #rrggbb）: %r" % (snake_color,))
    weeks = _validate_data(data)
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
    css.append(".snake-body{fill:none;stroke:%s;stroke-width:9;stroke-linecap:round;"
               "stroke-linejoin:round;animation:bodyrun %.2fs linear infinite}"
               % (snake_color, G.TOTAL_SECONDS))
    body.append('<path class="snake-body" d="%s"/>' % body_pairs[0][1])

    # 蛇头
    css.append(kf("headrun", sample_snake_head()))
    css.append(".head{animation:headrun %.2fs linear infinite}" % G.TOTAL_SECONDS)
    body.append('<g class="head">%s</g>' % snake_art(t, snake_color))

    # 糖豆
    for i, spec in enumerate(BEANS):
        css.append(kf("bean%d" % i, sample_bean(i, entries)))
        css.append(".bean%d{animation:bean%d %.2fs linear infinite}"
                   % (i, i, G.TOTAL_SECONDS))
        alive_art = bean_art(spec["color"], t["bg"])
        death = G.DEATH_TIMES.get(i)
        if death is None:
            body.append('<g class="bean bean%d"><g class="hop">%s</g></g>'
                        % (i, alive_art))
        else:
            # 活态/死态双层同位姿同变换，靠不透明度在死亡时刻切换（死态不 hop）
            death_pct = 100.0 * death / G.TOTAL_SECONDS
            css.append("@keyframes beanop%d{0%%,%.3f%%{opacity:1}%.3f%%,100%%{opacity:0}}"
                       % (i, max(death_pct - 0.03, 0.0), death_pct))
            fade_pct = 100.0 * (death + G.DEATH_FADE_SECONDS) / G.TOTAL_SECONDS
            css.append("@keyframes deadop%d{0%%,%.3f%%{opacity:0}%.3f%%{opacity:1}%.3f%%,100%%{opacity:0}}"
                       % (i, max(death_pct - 0.03, 0.0), death_pct, fade_pct))
            css.append(".beanop%d{animation:beanop%d %.2fs linear infinite}"
                       % (i, i, G.TOTAL_SECONDS))
            css.append(".deadop%d{animation:deadop%d %.2fs linear infinite}"
                       % (i, i, G.TOTAL_SECONDS))
            body.append('<g class="bean bean%d"><g class="beanop%d"><g class="hop">%s</g></g></g>'
                        % (i, i, alive_art))
            body.append('<g class="bean bean%d"><g class="deadop%d">%s</g></g>'
                        % (i, i, bean_art(spec["color"], t["bg"], dead=True)))

    # 皇冠：显隐必须在同一时刻瞬间切换，否则 CSS 会把"隐藏位置"当前一帧插值，
    # 拖出一道划过画面的残影。
    for i, frames in enumerate(sample_crown(entries)):
        css.append(kf("crown%d" % i, frames))
        css.append(".crown%d{animation:crown%d %.2fs linear infinite}"
                   % (i, i, G.TOTAL_SECONDS))
        body.append('<g class="crown crown%d"><g class="hop">%s</g></g>' % (i, crown_art()))

    # 颁奖台
    podium, pod_css = _podium(entries, t, play_pct)
    css.extend(pod_css)
    body.append(podium)

    # 图例
    legend = _legend(t)

    return _doc(t, css, body, legend, data, levels, esc, snake_color)


def _podium(entries, t, play_pct):
    esc = theme_mod.esc
    # 颁奖台在 PLAY 结束前 0.5s 已淡入就位，角色起步时台面可见、时序对齐
    fade_start = play_pct - 100.0 * 0.5 / G.TOTAL_SECONDS
    css = [
        "@keyframes podium-in{0%%,%.3f%%{opacity:0}%.3f%%,100%%{opacity:1}}"
        % (max(fade_start, 0.0), play_pct),
        ".podium{opacity:0;animation:podium-in %.2fs linear infinite}" % G.TOTAL_SECONDS,
    ]
    parts = ['<g class="podium">']
    base = GRID_Y + 84
    heights = {1: 46, 2: 34, 3: 26}
    slots = {1: WIDTH / 2, 2: WIDTH / 2 - 150, 3: WIDTH / 2 + 150}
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


def _doc(t, css, body, legend, data, levels, esc, snake_color):
    return "\n".join([
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d"'
        ' viewBox="0 0 %d %d" role="img" lang="zh-CN"'
        ' aria-label="贡献热力图：贪吃蛇吃格子，四只糖豆鬼抓人，结束后颁奖">'
        '<title>贡献热力图动画</title>' % (WIDTH, HEIGHT, WIDTH, HEIGHT),
        "<defs><style>", "\n".join(css), "</style>",
        "</defs>",
        '<rect x="0.5" y="0.5" width="%d" height="%d" rx="16" fill="%s" stroke="%s"/>'
        % (WIDTH - 1, HEIGHT - 1, t["bg"], t["border"]),
        '<rect x="%d" y="25" width="3.5" height="17" rx="1.75" fill="%s"/>'
        % (PAD_X, snake_color),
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
