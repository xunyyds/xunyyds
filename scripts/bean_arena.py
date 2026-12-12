#!/usr/bin/env python3
"""独立 2D 糖豆鬼抓人物理引擎 + 策略特征与推理（完全与贪吃蛇解耦）。

规则：
  - 4 只糖豆在 53x7 的 2D 平面追逐：1 名抓人者（鬼） vs 3 名逃跑者；
  - 抓人者拥有猎杀体力（持续消耗），抓到逃跑者回复体力，踩中陷阱会扣体力+眩晕；
  - 场内定时刷新 3 种道具：boost(加速)、shield(护盾/阻断抓捕)、trap(仅伤鬼的毒刺陷阱)；
  - 结束条件（严格独立）：抓完所有逃跑者，或抓人者体力耗尽死亡，本局才结束。
"""

import math
import random

COLS = 53
ROWS = 7
CELL = 12

MIN_X, MAX_X = -0.2, COLS - 1 + 0.2
MIN_Y, MAX_Y = -0.2, ROWS - 1 + 0.2

BEANS = [
    {"name": "唐豆", "color": "#ff8a5c"},
    {"name": "豆花", "color": "#ffd166"},
    {"name": "豆沙", "color": "#c084fc"},
    {"name": "豆芽", "color": "#4ecdc4"},
]

DT = 0.05
MAX_SIM_SECONDS = 42.0

HUNTER_SPEED = 7.0
RUNNER_SPEED = 6.5
CATCH_RADIUS = 1.05
PICKUP_RADIUS = 0.98

STAMINA_DRAIN = 0.072      # 抓人者基础体力衰减 / 秒（鬼天生快，靠体力限制）
STAMINA_CATCH_GAIN = 0.34   # 抓到 1 人回复体力
TRAP_STAMINA_LOSS = 0.26    # 鬼踩中陷阱扣除体力

# 道具反制设计：鬼天生快 → 逃跑者靠道具周旋
ITEM_KINDS = ["boost", "shield", "trap", "slow", "ghost"]
ITEM_WEIGHTS = [0.30, 0.22, 0.18, 0.16, 0.14]
MAX_ACTIVE_ITEMS = 4          # 原 3 → 4，反制手段更充足
ITEM_SPAWN_MIN = 1.5          # 首次刷新更早
ITEM_SPAWN_GAP = (1.6, 2.8)   # 刷新间隔更短（原 2.6~4.0）
SLOW_FACTOR = 0.55            # slow 减速带：鬼踩到后移速×0.55
GHOST_SECONDS = 2.2           # 隐身时长：期间鬼看不见该豆（不影响物理抓捕）

FEATURE_DIM = 24
HIDDEN_DIM = 24
ACTION_DIM = 3


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _dist(ax, ay, bx, by):
    return math.hypot(ax - bx, ay - by)


def compute_features(t, b, beans, items):
    """严格 24 维归一化特征向量（Python 训练/SVG 渲染 与 JS 网页端逐维完全一致）。"""
    hunter = next((x for x in beans if x["is_hunter"]), beans[0])
    peers = [o for o in beans if o["i"] != b["i"] and o["alive"]]

    # 主目标/威胁
    if b["is_hunter"]:
        runners = [o for o in peers if not o["is_hunter"]]
        if runners:
            tgt = min(runners, key=lambda o: _dist(b["x"], b["y"], o["x"], o["y"]))
            tdx, tdy = tgt["x"] - b["x"], tgt["y"] - b["y"]
            tvx, tvy = tgt["vx"] / 10.0, tgt["vy"] / 10.0
        else:
            tdx = tdy = tvx = tvy = 0.0
    else:
        tdx, tdy = hunter["x"] - b["x"], hunter["y"] - b["y"]
        tvx, tvy = hunter["vx"] / 10.0, hunter["vy"] / 10.0
    tdist = math.hypot(tdx, tdy)

    # 最近同伴
    other_peers = [o for o in peers if (not b["is_hunter"] and not o["is_hunter"]) or b["is_hunter"]]
    if other_peers:
        np_ = min(other_peers, key=lambda o: _dist(b["x"], b["y"], o["x"], o["y"]))
        ndx = _clamp((np_["x"] - b["x"]) / 8.0, -1.0, 1.0)
        ndy = _clamp((np_["y"] - b["y"]) / 4.0, -1.0, 1.0)
    else:
        ndx = ndy = 0.0

    # 最近关注道具
    cand_items = [it for it in items if it["active"]]
    if cand_items:
        if b["is_hunter"]:
            # 鬼优先关注 boost，遇到 trap/slow 给出负信号避让
            it = min(cand_items, key=lambda o: _dist(b["x"], b["y"], o["x"], o["y"]))
            idx = _clamp((it["x"] - b["x"]) / 12.0, -1.0, 1.0)
            idy = _clamp((it["y"] - b["y"]) / 4.0, -1.0, 1.0)
            igood = -1.0 if it["kind"] in ("trap", "slow") else 1.0
        else:
            good_items = [it for it in cand_items if it["kind"] in ("boost", "shield", "ghost")]
            if good_items:
                it = min(good_items, key=lambda o: _dist(b["x"], b["y"], o["x"], o["y"]))
                idx = _clamp((it["x"] - b["x"]) / 12.0, -1.0, 1.0)
                idy = _clamp((it["y"] - b["y"]) / 4.0, -1.0, 1.0)
                igood = 1.0
            else:
                idx = idy = igood = 0.0
    else:
        idx = idy = igood = 0.0

    alive_runners = sum(1 for o in beans if o["alive"] and not o["is_hunter"])
    return [
        (b["x"] - MIN_X) / (MAX_X - MIN_X) * 2.0 - 1.0,             # 0
        (b["y"] - MIN_Y) / (MAX_Y - MIN_Y) * 2.0 - 1.0,             # 1
        _clamp(b["vx"] / 10.0, -1.0, 1.0),                          # 2
        _clamp(b["vy"] / 10.0, -1.0, 1.0),                          # 3
        _clamp((b["x"] - MIN_X) / 5.0, 0.0, 1.0),                   # 4 wall_left
        _clamp((MAX_X - b["x"]) / 5.0, 0.0, 1.0),                   # 5 wall_right
        _clamp((b["y"] - MIN_Y) / 2.5, 0.0, 1.0),                   # 6 wall_top
        _clamp((MAX_Y - b["y"]) / 2.5, 0.0, 1.0),                   # 7 wall_bot
        _clamp(tdx / 14.0, -1.0, 1.0),                              # 8
        _clamp(tdy / 4.0, -1.0, 1.0),                               # 9
        _clamp(tdist / 16.0, 0.0, 1.0),                             # 10
        _clamp(tvx, -1.0, 1.0),                                     # 11
        _clamp(tvy, -1.0, 1.0),                                     # 12
        ndx,                                                        # 13
        ndy,                                                        # 14
        idx,                                                        # 15
        idy,                                                        # 16
        igood,                                                      # 17
        1.0 if b["is_hunter"] else -1.0,                            # 18
        _clamp(hunter["stamina"], 0.0, 1.0),                        # 19
        1.0 if b["shield_t"] > 0 else _clamp(b["energy"], 0.0, 1.0),  # 20
        alive_runners / 3.0,                                        # 21
        math.sin(2.0 * math.pi * 0.25 * t),                         # 22
        math.cos(2.0 * math.pi * 0.25 * t),                         # 23
    ]


def net_forward(x, weights):
    """weights = {"W1": [hid][24], "b1": [hid], "W2": [3][hid], "b2": [3]}"""
    w1, b1, w2, b2 = weights["W1"], weights["b1"], weights["W2"], weights["b2"]
    hid = []
    for row, bias in zip(w1, b1):
        s = bias
        for xi, wi in zip(x, row):
            s += xi * wi
        hid.append(math.tanh(s))
    raw = []
    for row, bias in zip(w2, b2):
        s = bias
        for hi, wi in zip(hid, row):
            s += hi * wi
        raw.append(s)
    sx = math.tanh(raw[0])
    sy = math.tanh(raw[1])
    dash = 1.0 / (1.0 + math.exp(-_clamp(raw[2], -12.0, 12.0)))
    return sx, sy, dash


def lookahead_hunter_action(b, beans, items, horizon=0.35, n_dirs=12):
    """抓人者前瞻：枚举方向，最小化到最近逃跑者的距离（含预测）。"""
    runners = [x for x in beans if x["alive"] and not x["is_hunter"]]
    if not runners:
        return 0.0, 0.0, 0.0
    steps = max(1, int(horizon / DT))
    best = (0.0, 0.0)
    best_score = -1e18
    for k in range(n_dirs):
        ang = 2.0 * math.pi * k / n_dirs
        dx, dy = math.cos(ang), math.sin(ang)
        x, y, vx, vy = b["x"], b["y"], b["vx"], b["vy"]
        final_sum = 0.0
        for _ in range(steps):
            vx += (dx * HUNTER_SPEED - vx) * min(1.0, 9.0 * DT)
            vy += (dy * HUNTER_SPEED - vy) * min(1.0, 9.0 * DT)
            x = _clamp(x + vx * DT, MIN_X, MAX_X)
            y = _clamp(y + vy * DT, MIN_Y, MAX_Y)
            final_sum += min(_dist(x, y, r["x"], r["y"]) for r in runners)
        avg_d = final_sum / steps
        if -avg_d > best_score:
            best_score = -avg_d
            best = (dx, dy)
    sx, sy = best
    dmin = min(_dist(b["x"], b["y"], r["x"], r["y"]) for r in runners)
    dash = 1.0 if (dmin < 6.5 and b["stamina"] > 0.32) else 0.0
    return sx, sy, dash


def lookahead_runner_action(b, beans, items, horizon=0.35, n_dirs=12):
    """逃跑者前瞻专家：枚举方向，模拟 horizon 秒，选「最小距离最大」的方向。

    比手写启发式更可靠——手写策略在近距离仍会 30%+ 的帧朝鬼移动，
    而前瞻搜索直接优化「与鬼的最近距离」，是训练数据的更好来源。
    """
    hunter = next((x for x in beans if x["is_hunter"]), None)
    if hunter is None:
        return 0.0, 0.0, 0.0
    steps = max(1, int(horizon / DT))
    spd = RUNNER_SPEED
    best_score = -1e18
    best = (0.0, 0.0)
    hx, hy = hunter["x"], hunter["y"]
    hvx, hvy = hunter["vx"], hunter["vy"]
    for k in range(n_dirs):
        ang = 2.0 * math.pi * k / n_dirs
        dx, dy = math.cos(ang), math.sin(ang)
        x, y = b["x"], b["y"]
        vx, vy = b["vx"], b["vy"]
        ghx, ghy = hx, hy
        min_d = 1e18
        for _ in range(steps):
            vx += (dx * spd - vx) * min(1.0, 9.0 * DT)
            vy += (dy * spd - vy) * min(1.0, 9.0 * DT)
            x = _clamp(x + vx * DT, MIN_X, MAX_X)
            y = _clamp(y + vy * DT, MIN_Y, MAX_Y)
            ghx = _clamp(ghx + hvx * DT, MIN_X, MAX_X)
            ghy = _clamp(ghy + hvy * DT, MIN_Y, MAX_Y)
            min_d = min(min_d, math.hypot(x - ghx, y - ghy))
        # 主目标：保持距离（最小距离最大化）；次目标：终点距离
        final_d = math.hypot(x - ghx, y - ghy)
        score = min_d * 1.6 + final_d * 0.4
        if score > best_score:
            best_score = score
            best = (dx, dy)
    sx, sy = best
    d_now = math.hypot(b["x"] - hx, b["y"] - hy)
    dash = 1.0 if (d_now < 6.0 and b["energy"] > 0.25) else 0.0
    return sx, sy, dash


def heuristic_policy(t, b, beans, items, rng=None):
    """专家策略：用于生成训练轨迹与无权重兜底。"""
    hunter = next((x for x in beans if x["is_hunter"]), beans[0])
    if b["is_hunter"]:
        runners = [o for o in beans if o["alive"] and not o["is_hunter"]]
        if not runners:
            return 0.0, 0.0, 0.0
        tgt = min(runners, key=lambda o: _dist(b["x"], b["y"], o["x"], o["y"]))
        lead = 0.35
        tx = tgt["x"] + tgt["vx"] * lead
        ty = tgt["y"] + tgt["vy"] * lead
        dx, dy = tx - b["x"], ty - b["y"]
        d = math.hypot(dx, dy) + 1e-6
        sx, sy = dx / d, dy / d
        # 避让陷阱
        for it in items:
            if it["active"] and it["kind"] == "trap":
                td = _dist(b["x"], b["y"], it["x"], it["y"])
                if td < 2.2:
                    sx += (b["x"] - it["x"]) / (td + 0.2) * 1.4
                    sy += (b["y"] - it["y"]) / (td + 0.2) * 1.4
        # 顺路抢加速糖
        for it in items:
            if it["active"] and it["kind"] == "boost":
                bd = _dist(b["x"], b["y"], it["x"], it["y"])
                if bd < 5.5 and bd < d * 0.7:
                    sx += (it["x"] - b["x"]) / (bd + 0.2) * 0.8
                    sy += (it["y"] - b["y"]) / (bd + 0.2) * 0.8
        n = math.hypot(sx, sy) + 1e-6
        dash = 1.0 if (d < 6.5 and b["stamina"] > 0.32) else 0.0
        return sx / n, sy / n, dash

    # 逃跑者策略：近距离纯远离（禁止绕圈靠近）+ 安全距离才切向绕行 + 沿墙滑行
    dx = b["x"] - hunter["x"]
    dy = b["y"] - hunter["y"]
    d = math.hypot(dx, dy) + 1e-6
    sx, sy = dx / d, dy / d

    # 切向绕行只在安全距离（>5 格）启用，且随距离渐变；
    # 近距离（<5 格）纯远离——避免绕圈把自己绕到鬼身边
    if d > 5.0:
        tx, ty = -dy / d, dx / d
        if (b["x"] - COLS * 0.5) * (b["y"] - ROWS * 0.5) < 0:
            tx, ty = -tx, -ty
        w = 0.60 * min(1.0, (d - 5.0) / 4.0)
        sx += tx * w
        sy += ty * w

    # 贴墙：只沿墙滑行（朝远离鬼的一侧），绝不把豆子推向鬼
    margin = 2.0
    if b["x"] < MIN_X + margin:
        sx = max(sx, 0.25)
        sy += 1.0 if dy > 0 else -1.0
    elif b["x"] > MAX_X - margin:
        sx = min(sx, -0.25)
        sy += 1.0 if dy > 0 else -1.0
    if b["y"] < MIN_Y + margin:
        sy = max(sy, 0.25)
    elif b["y"] > MAX_Y - margin:
        sy = min(sy, -0.25)

    # 同伴排斥
    for o in beans:
        if o["i"] != b["i"] and o["alive"] and not o["is_hunter"]:
            od = _dist(b["x"], b["y"], o["x"], o["y"])
            if 0.01 < od < 2.6:
                sx += (b["x"] - o["x"]) / od * 0.7
                sy += (b["y"] - o["y"]) / od * 0.7

    # 抢道具：只在道具明显比当前位置更安全时才绕去（避免为捡糖冲向鬼）
    good = [it for it in items if it["active"] and it["kind"] in ("boost", "shield")]
    if good:
        it = min(good, key=lambda o: _dist(b["x"], b["y"], o["x"], o["y"]))
        idist = _dist(b["x"], b["y"], it["x"], it["y"])
        it_hunter = _dist(it["x"], it["y"], hunter["x"], hunter["y"])
        if idist < 8.0 and it_hunter > max(3.0, d * 0.95):
            sx += (it["x"] - b["x"]) / (idist + 0.2) * 0.85
            sy += (it["y"] - b["y"]) / (idist + 0.2) * 0.85

    if rng is not None:
        sx += rng.uniform(-0.12, 0.12)
        sy += rng.uniform(-0.12, 0.12)

    n = math.hypot(sx, sy) + 1e-6
    dash = 1.0 if (d < 6.0 and b["energy"] > 0.25) else 0.0
    return sx / n, sy / n, dash


def simulate_arena(seed=20261202, weights=None, hunter_idx=None, collect_states=False):
    """完整跑一局 2D 鬼抓人，返回轨迹 frames、道具事件、死亡事件与胜负。

    collect_states=True 时额外返回 states：[(t, beans快照, items快照), ...]，
    供 DAgger 在「模型实际访问到的状态」上查询专家动作。
    """
    rng = random.Random(seed)
    if hunter_idx is None:
        hunter_idx = rng.randrange(len(BEANS))

    # 初始站位：抓人者在左偏中，逃跑者分散右侧与上下区，保证开局戏剧性与公平距离
    base_slots = [(10.0, 3.0), (26.0, 1.0), (34.0, 5.0), (42.0, 2.5)]
    rng.shuffle(base_slots)
    beans = []
    for i in range(len(BEANS)):
        sx, sy = base_slots[i]
        is_h = i == hunter_idx
        beans.append({
            "i": i,
            "x": sx,
            "y": sy,
            "vx": 0.0,
            "vy": 0.0,
            "angle": 0.0 if sx < 26 else 180.0,
            "alive": True,
            "is_hunter": is_h,
            "stamina": 1.0 if is_h else 0.0,
            "energy": 1.0,
            "boost_t": 0.0,
            "shield_t": 0.0,
            "stun_t": 0.0,
            "invuln_t": 0.0,
            "slow_t": 0.0,
            "ghost_t": 0.0,
            "death_t": None,
            "captures": 0,
            "items_picked": 0,
            "survive_t": 0.0,
        })

    items = []
    item_history = []
    events = []
    frames = []
    states = []
    next_item_id = 0
    next_spawn_t = ITEM_SPAWN_MIN

    t = 0.0
    winner = None

    while t <= MAX_SIM_SECONDS:
        # 1) 生成场内道具
        active_items = [it for it in items if it["active"]]
        if t >= next_spawn_t and len(active_items) < MAX_ACTIVE_ITEMS:
            kind = rng.choices(ITEM_KINDS, weights=ITEM_WEIGHTS, k=1)[0]
            ix = round(rng.uniform(4.0, COLS - 5.0), 2)
            iy = round(rng.uniform(0.6, ROWS - 1.6), 2)
            it = {
                "id": next_item_id,
                "kind": kind,
                "x": ix,
                "y": iy,
                "spawn_t": round(t, 2),
                "despawn_t": round(t + 11.0, 2),
                "active": True,
            }
            next_item_id += 1
            items.append(it)
            item_history.append(it)
            next_spawn_t = t + rng.uniform(*ITEM_SPAWN_GAP)

        for it in items:
            if it["active"] and t >= it["despawn_t"]:
                it["active"] = False
                it["picked_t"] = round(t, 2)

        # 2) 记录当前帧
        frames.append({
            "t": round(t, 3),
            "beans": [{
                "i": b["i"], "x": round(b["x"], 3), "y": round(b["y"], 3),
                "angle": round(b["angle"], 1), "alive": b["alive"],
                "is_hunter": b["is_hunter"], "stamina": round(b["stamina"], 3),
                "shield": b["shield_t"] > 0, "boost": b["boost_t"] > 0,
            } for b in beans],
        })

        if winner is not None:
            break

        if collect_states:
            # 记录完整状态快照（DAgger 用）：浅拷贝每个豆的标量字段 + 道具状态
            states.append((
                t,
                [dict(b) for b in beans],
                [dict(it) for it in items],
            ))

        # 3) 决策与运动更新
        for b in beans:
            if not b["alive"]:
                continue
            b["survive_t"] = t
            b["boost_t"] = max(0.0, b["boost_t"] - DT)
            b["shield_t"] = max(0.0, b["shield_t"] - DT)
            b["stun_t"] = max(0.0, b["stun_t"] - DT)
            b["invuln_t"] = max(0.0, b["invuln_t"] - DT)
            b["slow_t"] = max(0.0, b["slow_t"] - DT)
            b["ghost_t"] = max(0.0, b["ghost_t"] - DT)

            if b["stun_t"] > 0:
                b["vx"] *= 0.82
                b["vy"] *= 0.82
                b["x"] = _clamp(b["x"] + b["vx"] * DT, MIN_X, MAX_X)
                b["y"] = _clamp(b["y"] + b["vy"] * DT, MIN_Y, MAX_Y)
                continue

            if weights is not None:
                sx, sy, dash_p = net_forward(compute_features(t, b, beans, items), weights)
            else:
                sx, sy, dash_p = heuristic_policy(t, b, beans, items, rng)

            norm = math.hypot(sx, sy)
            if norm > 1e-6:
                sx, sy = sx / norm, sy / norm

            dashing = False
            if b["is_hunter"]:
                drain = STAMINA_DRAIN * (0.0 if b["shield_t"] > 0 else 1.0)
                if dash_p > 0.6 and b["stamina"] > 0.25:
                    dashing = True
                    drain *= 1.55
                b["stamina"] = max(0.0, b["stamina"] - drain * DT)
                spd = HUNTER_SPEED * (1.22 if dashing else 1.0) * (1.35 if b["boost_t"] > 0 else 1.0)
                if b["slow_t"] > 0:
                    spd *= SLOW_FACTOR
            else:
                if dash_p > 0.6 and b["energy"] > 0.15:
                    dashing = True
                    b["energy"] = max(0.0, b["energy"] - 0.42 * DT)
                else:
                    b["energy"] = min(1.0, b["energy"] + 0.17 * DT)
                spd = RUNNER_SPEED * (1.28 if dashing else 1.0) * (1.38 if b["boost_t"] > 0 else 1.0) * (1.25 if b["invuln_t"] > 0 else 1.0)

            tvx, tvy = sx * spd, sy * spd
            b["vx"] += (tvx - b["vx"]) * min(1.0, 9.0 * DT)
            b["vy"] += (tvy - b["vy"]) * min(1.0, 9.0 * DT)
            nx = b["x"] + b["vx"] * DT
            ny = b["y"] + b["vy"] * DT
            if nx < MIN_X or nx > MAX_X:
                b["vx"] = -b["vx"] * 0.5
                nx = _clamp(nx, MIN_X, MAX_X)
            if ny < MIN_Y or ny > MAX_Y:
                b["vy"] = -b["vy"] * 0.5
                ny = _clamp(ny, MIN_Y, MAX_Y)
            b["x"], b["y"] = nx, ny
            if math.hypot(b["vx"], b["vy"]) > 0.3:
                b["angle"] = math.degrees(math.atan2(b["vy"], b["vx"]))

        # 4) 道具拾取 / 陷阱触发
        for it in items:
            if not it["active"]:
                continue
            for b in beans:
                if not b["alive"]:
                    continue
                if _dist(b["x"], b["y"], it["x"], it["y"]) <= PICKUP_RADIUS:
                    if it["kind"] == "trap":
                        if b["is_hunter"] and t - it["spawn_t"] >= 0.4:
                            it["active"] = False
                            it["picked_t"] = round(t, 2)
                            b["stamina"] = max(0.0, b["stamina"] - TRAP_STAMINA_LOSS)
                            b["stun_t"] = 0.45
                            events.append({"t": round(t, 2), "kind": "trap_hit", "bean": b["i"]})
                            break
                    elif it["kind"] == "boost":
                        it["active"] = False
                        it["picked_t"] = round(t, 2)
                        b["boost_t"] = 3.2
                        b["items_picked"] += 1
                        events.append({"t": round(t, 2), "kind": "boost", "bean": b["i"]})
                        break
                    elif it["kind"] == "shield":
                        it["active"] = False
                        it["picked_t"] = round(t, 2)
                        b["shield_t"] = 4.5
                        b["items_picked"] += 1
                        events.append({"t": round(t, 2), "kind": "shield", "bean": b["i"]})
                        break
                    elif it["kind"] == "slow":
                        # 减速带：只被鬼踩到才生效（逃跑者无视）
                        if b["is_hunter"] and t - it["spawn_t"] >= 0.4:
                            it["active"] = False
                            it["picked_t"] = round(t, 2)
                            b["slow_t"] = 2.8
                            events.append({"t": round(t, 2), "kind": "slow_hit", "bean": b["i"]})
                            break
                    elif it["kind"] == "ghost":
                        # 隐身：只给逃跑者（鬼看见的是目标位置偏移）
                        if not b["is_hunter"]:
                            it["active"] = False
                            it["picked_t"] = round(t, 2)
                            b["ghost_t"] = GHOST_SECONDS
                            b["items_picked"] += 1
                            events.append({"t": round(t, 2), "kind": "ghost", "bean": b["i"]})
                            break

        # 5) 抓捕判定与胜负检查
        hunter = beans[hunter_idx]
        if hunter["alive"] and hunter["stun_t"] <= 0:
            for b in beans:
                if b["is_hunter"] or not b["alive"] or b["invuln_t"] > 0 or b["ghost_t"] > 0:
                    continue
                if _dist(hunter["x"], hunter["y"], b["x"], b["y"]) <= CATCH_RADIUS:
                    if b["shield_t"] > 0:
                        b["shield_t"] = 0.0
                        b["invuln_t"] = 0.9
                        kx = b["x"] - hunter["x"]
                        ky = b["y"] - hunter["y"]
                        kd = math.hypot(kx, ky) + 1e-6
                        hunter["vx"] = -(kx / kd) * 6.0
                        hunter["vy"] = -(ky / kd) * 6.0
                        hunter["stun_t"] = 0.6
                        events.append({"t": round(t, 2), "kind": "shield_block", "bean": b["i"]})
                    else:
                        b["alive"] = False
                        b["death_t"] = round(t, 2)
                        b["survive_t"] = round(t, 2)
                        hunter["captures"] += 1
                        hunter["stamina"] = min(1.0, hunter["stamina"] + STAMINA_CATCH_GAIN)
                        events.append({"t": round(t, 2), "kind": "capture", "bean": b["i"], "hunter": hunter["i"]})

        alive_runners = sum(1 for b in beans if b["alive"] and not b["is_hunter"])
        if alive_runners == 0:
            winner = "hunter"
        elif hunter["stamina"] <= 0:
            hunter["alive"] = False
            hunter["death_t"] = round(t, 2)
            hunter["survive_t"] = round(t, 2)
            winner = "runners"
            events.append({"t": round(t, 2), "kind": "hunter_dead", "bean": hunter["i"]})

        t += DT

    if winner is None:
        winner = "runners" if any(b["alive"] and not b["is_hunter"] for b in beans) else "hunter"

    for b in beans:
        if b["alive"]:
            b["survive_t"] = round(t, 2)

    return {
        "frames": frames,
        "beans": beans,
        "items": item_history,
        "events": events,
        "winner": winner,
        "hunter_idx": hunter_idx,
        "duration": round(t, 2),
        "states": states,
    }
