#!/usr/bin/env python3
"""轻量解析模型：时间 t → 贪吃蛇与四只糖豆的状态（纯函数，无逐 tick 模拟）。

设计：
  蛇   —— 沿覆盖整个网格的蛇形闭合轨道匀速爬行，蛇身长度 = 已吃格数，
          一圈吃完复位循环。位置/长度都是 t 的解析式。
  豆   —— 四只沿各自椭圆轨道跑，速度比蛇快；抓人者相位周期性追上目标 → 换人，
          皇冠移交；偶尔踩到蛇身 → 阵亡（解析求交点时刻）。
  结算 —— 最后 4 秒清场，豆按得分上台，蛇到观赛位。

输出 f(t) 快照，渲染层只需烘焙 ~120 帧关键帧（而不是 600~24000 帧）。
"""

import math

CELL = 12
COLS = 53
ROWS = 7
GRID_W = COLS * CELL
GRID_H = ROWS * CELL

BEANS = [
    {"name": "唐豆", "color": "#ff8a5c"},
    {"name": "豆花", "color": "#ffd166"},
    {"name": "豆沙", "color": "#c084fc"},
    {"name": "豆芽", "color": "#4ecdc4"},
]

# 时间轴
PLAY_SECONDS = 30.0
CEREMONY_SECONDS = 4.0
TOTAL_SECONDS = PLAY_SECONDS + CEREMONY_SECONDS

# 豆子队列：排在蛇头前方，队尾那只戴皇冠（离蛇最近，像在追前面几只）
BEAN_BASE_GAP = 3.2       # 队尾离蛇头几格
BEAN_SPACING = 3.6        # 豆子间距（格）
SWAP_CELLS = 26.0         # 每走这么多格，队首"被追到"轮转到队尾换人

BEAN_SPEED = 0.055        # 保留给旧调用方，新模型不再按速度积分
HUNTER_SPEED = 0.063
CROWN_PERIOD = 7.5
DEATH_TIMES = {2: 12.4, 3: 22.8}   # 哪只豆在第几秒不小心踩到蛇


def track_cells():
    """蛇形轨道：逐行扫过整个网格的格子序列（boustrophedon）。"""
    cells = []
    for row in range(ROWS):
        cols = range(COLS) if row % 2 == 0 else range(COLS - 1, -1, -1)
        for col in cols:
            cells.append((col, row))
    return cells


TRACK = track_cells()
TRACK_LEN = len(TRACK)           # 371 格
SNAKE_SPEED_CELLS = TRACK_LEN / PLAY_SECONDS   # 格/秒


def _wrap(t):
    return t % PLAY_SECONDS


def snake_state(t):
    """返回 (进度格数, 蛇头格坐标, 蛇身格数, 已吃格数)。"""
    t = _wrap(t)
    progress = t * SNAKE_SPEED_CELLS
    head_index = int(progress) % TRACK_LEN
    head = TRACK[head_index]
    length = min(3 + int(progress), TRACK_LEN)
    return progress, head, length, int(progress)


def _wobble(t, i):
    """平滑扰动：让豆子不像在跑机械直线。"""
    return 0.09 * math.sin(2 * math.pi * 0.13 * t + i * 1.7) + \
           0.04 * math.sin(2 * math.pi * 0.31 * t + i * 0.9)


def bean_order(progress):
    """按"离蛇头多远"从前往后排的豆子顺序；队尾那只戴皇冠（它离蛇最近、在追前面几只）。"""
    swaps = int(progress / SWAP_CELLS)
    shift = swaps % len(BEANS)
    base = list(range(len(BEANS)))
    return base[shift:] + base[:shift]


def _track_point(index):
    """轨道上的连续下标 → (格坐标 x, 格坐标 y, 朝向角)，相邻格之间做线性插值。"""
    base = int(math.floor(index)) % TRACK_LEN
    frac = index - math.floor(index)
    col0, row0 = TRACK[base]
    col1, row1 = TRACK[(base + 1) % TRACK_LEN]
    x = col0 + (col1 - col0) * frac
    y = row0 + (row1 - row0) * frac
    angle = math.degrees(math.atan2(row1 - row0, col1 - col0))
    return float(x), float(y), angle


def snake_head_point(t):
    """蛇头的连续格坐标（亚格精度），供渲染层取更平滑的位置。"""
    t = _wrap(t)
    return _track_point(t * SNAKE_SPEED_CELLS)


def bean_state(t, i):
    """返回 (格x, 格y, 朝向角, 是否抓人者, 是否存活)。

    豆子排在蛇头前方的一段轨道上，横向轻微摆动；队尾那只戴皇冠，
    离蛇最近、看起来在追前面三只。每 SWAP_CELLS 格换一次人（队首被"追到"后轮转到队尾）。
    """
    t = _wrap(t)
    progress = t * SNAKE_SPEED_CELLS
    order = bean_order(progress)
    rank = order.index(i)                 # 0 = 最前面
    ahead = BEAN_BASE_GAP + (len(BEANS) - 1 - rank) * BEAN_SPACING

    x, y, angle = _track_point(progress + ahead)

    # 横向摆动，让队形活一点
    y += math.sin(2 * math.pi * 0.22 * t + i * 2.1) * 0.42
    y = min(max(y, 0.4), ROWS - 1.4)

    is_hunter = rank == len(order) - 1
    alive = t < DEATH_TIMES.get(i, float("inf"))
    return x, y, angle, is_hunter, alive


def crown_holder(t):
    progress = _wrap(t) * SNAKE_SPEED_CELLS
    order = bean_order(progress)
    return order[-1]


def ranking(seed=20261202):
    """得分表：抓人次数来自种子，蛇通关稳拿高分；抓人王可能夺冠。"""
    import random
    rng = random.Random(seed)
    swaps = [rng.randint(2, 8) for _ in BEANS]
    snake_score = 2 * TRACK_LEN + 50
    entries = [{
        "kind": "snake", "index": -1, "name": "贪吃蛇", "color": None,
        "score": snake_score, "tags": TRACK_LEN,
    }]
    for i, spec in enumerate(BEANS):
        survived = DEATH_TIMES.get(i, PLAY_SECONDS)
        score = swaps[i] * 10 + survived * 2 + (30 if i not in DEATH_TIMES else 0)
        entries.append({
            "kind": "bean", "index": i, "name": spec["name"],
            "color": spec["color"], "score": score, "tags": swaps[i],
        })
    entries.sort(key=lambda e: -e["score"])
    for i, e in enumerate(entries, 1):
        e["place"] = i
    return entries


def eaten_cells():
    """每个网格格子被蛇吃掉的时刻（秒），解析计算。"""
    out = {}
    for index, cell in enumerate(TRACK):
        out[cell] = index / SNAKE_SPEED_CELLS
    return out


if __name__ == "__main__":
    print("轨道格数:", TRACK_LEN, "蛇速: %.2f 格/秒" % SNAKE_SPEED_CELLS)
    for t in (0, 5, 10, 15, 20, 25, 29.9):
        prog, head, length, eaten = snake_state(t)
        print("t=%5.1f  蛇头=%-9s 身长=%3d 吃=%3d 皇冠=%s  豆: %s" % (
            t, str(head), length, eaten, BEANS[crown_holder(t)]["name"],
            " ".join("%s(%.0f,%.0f)%s" % (
                BEANS[i]["name"][0], bean_state(t, i)[0], bean_state(t, i)[1],
                "冠" if bean_state(t, i)[3] else "") for i in range(4))))
    print("排名:", [(e["place"], e["name"], e["score"]) for e in ranking()])
