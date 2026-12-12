#!/usr/bin/env python3
"""轻量解析模型：时间 t → 贪吃蛇与四只糖豆的状态（纯函数，无逐 tick 模拟）。

规格（写死，渲染层与检查器共同遵守）：

  轨道   吃格轨道 TRACK(371 格 boustrophedon) + 回程腿构成 428 格真闭合
         环 MOVEMENT_TRACK，相邻格曼哈顿距离恒为 1（修复旧版末格→首格
         的对角穿越）。蛇头在 PLAY 内走完 371 个吃格步（进度 0→371，
         落在回程腿上），颁奖起点取未回绕的 t=PLAY 位姿（修复旧版
         t=30≡0 的交界瞬移）。
  蛇身   视觉身长 = min(已吃格数+1, 14) 节（渲染层按此规格画连续轨迹点）；
         eaten 只统计吃格进度，与视觉身长相互独立。
  豆子   固定槽位单列跟随蛇头：bean i 的弧长超前量恒为
         slot_ahead(i) = BASE_GAP + (3-i)*SPACING（豆0 最前、豆3 最后）。
         皇冠是独立轮转令牌：每 SWAP_CELLS 格在当前存活豆中轮转一格，
         戴冠者即抓人者（is_hunter）——豆身位置不随轮转跳变（修复旧版
         换冠瞬移）。横向偏移 = baseline_lateral + 模型残差（如启用）。
  阵亡   DEATH_TIMES 的豆在阵亡时刻起离轨滑行（0.22s 横移 1.8 格后冻结，
         alive=False），不再入队、不戴冠、不进前三领奖台；渲染层在死亡后
         0.6s 内画死态并淡出（修复旧版阵亡全链路脱节与蛇头穿尸体）。
  排名   蛇是唯一冠军（place 1，通关分固定）；豆分由模型事件解析积分：
         戴冠秒数×10 + 存活秒数 + 全程存活奖励 30。存活豆按 (-score, index)
         排在死豆之前；死豆按 (-阵亡时刻, index) 排在其后。同分政策即
         此排序键（确定性，无并列名次）。ranking(seed) 的 seed 仅保留
         旧签名兼容，不再参与计分（结果与 seed 无关）。
  走廊   车道场含 TORCS 式条件增幅（转角交错窗 |xn|∈[0.7,1] 放大）与迎面
         闪避 head_pass_boost（豆/头邻行同列 ±2 格内条件推开），选边皆由
         弧相位解析导出；阵亡尸体 0.22s 内离轨滑行 1.8 格并在渲染层淡出。
  模型   两条候选路径经 train 脚本同专家/同指标/同 holdout(+OOD) 对跑择优：
         MLP 残差（scripts/bean_model.py，权重 JSON 入仓库）或 4 常数解析
         调制（analytic_residual，无训练）。胜者由 MODEL_PATH 定格，另一条
         留档禁用；_model_residual 是唯一门控，BEAN_MODEL_ENABLED=False
         时恒零残差（真基线）。

输出 f(t) 快照，渲染层只需烘焙 KEYS 帧关键帧（而不是逐 tick 全帧）。
"""

import math

try:
    import bean_model
except ImportError:  # 直接以脚本方式运行且同目录不可见时回退基线
    bean_model = None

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

# 豆子队列（固定槽位）：排在蛇头前方，超前量见 slot_ahead()
BEAN_BASE_GAP = 3.2       # 最后那只（豆3 槽位）离蛇头几格
BEAN_SPACING = 3.6        # 豆子槽位间距（格）
SWAP_CELLS = 26.0         # 皇冠令牌每走这么多格轮转一格

DEATH_TIMES = {2: 12.4, 3: 22.8}   # 哪只豆在第几秒不小心踩到蛇

SNAKE_VISUAL_BODY = 14      # 渲染身节数上限（语义见 snake_state/scene_v3 docstring）
BEAN_LANE = 0.5             # 车道场幅度（格），标量见 lane_field_scalar()
BEAN_WOBBLE_AMP = 0.08      # baseline 横向摆动幅度（格）
LANE_AMP = 1.0              # 车道场全局幅度倍数（变体成本测量的旋钮，交付恒 1.0）
CORRIDOR_BOOST = 0.0        # 转角增幅窗倍数：实测 0.65/1.3/2.0 使 pairMin 18→14.5px 且不抬 headMin，故交付关闭（见报告成本表）
HEADPASS_AMP = 0.55         # 迎面交错（与蛇头邻行同列）时的条件闪避幅（格）
HEADPASS_DX = 2.0           # 迎面闪避的横向作用窗（格）

CORPSE_SLIDE_CELLS = 1.8    # 阵亡后尸体离轨滑行距离（格）
CORPSE_SLIDE_SECONDS = 0.22 # 滑行时长（秒）：须在蛇头到达死亡格（最短 +0.26s，豆3 槽位）前离轨
DEATH_FADE_SECONDS = 0.6    # 死态可见时长：死亡后淡出时长（秒），之后不可见

# 静态模型输出钳制：残差/修正永不越界（硬约束由构造保证）
MODEL_LAT_RESID_CLIP = 0.45
MODEL_AHEAD_DELTA_CLIP = 0.9
LAT_SCALAR_CLIP = 0.95      # 横向标量（沿 lane_dir）总幅上限（格）
BEAN_MODEL_ENABLED = True   # 一键开关：False 时 _model_residual 恒零（真基线，逐位一致）
MODEL_PATH = "analytic"     # mlp | analytic —— train 对跑择优结果（0.187<0.293，见报告），mlp 留档禁用
# 解析调制路径（B 路线）：与专家同函数族的均值参数，无训练、无权重文件
ANALYTIC_PARAMS = {"a1": 0.31, "a2": 0.20, "b1": 0.50, "b2": 0.125}


def track_cells():
    """吃格轨道：逐行扫过整个网格的格子序列（boustrophedon，371 格）。"""
    cells = []
    for row in range(ROWS):
        cols = range(COLS) if row % 2 == 0 else range(COLS - 1, -1, -1)
        for col in cols:
            cells.append((col, row))
    return cells


def movement_cells():
    """真闭合运动环：吃格轨道 + 右侧回程腿（一行回程），428 格全相邻成环。"""
    cells = track_cells()
    for row in range(ROWS - 2, -1, -1):
        cells.append((COLS - 1, row))
    for col in range(COLS - 2, 0, -1):
        cells.append((col, 0))
    return cells


TRACK = track_cells()
TRACK_LEN = len(TRACK)                 # 371 格（吃格数）
MOVEMENT_TRACK = movement_cells()
MOVEMENT_LEN = len(MOVEMENT_TRACK)     # 428 格（运动环）
SNAKE_SPEED_CELLS = TRACK_LEN / PLAY_SECONDS   # 格/秒（吃格节奏）
SWAP_SECONDS = SWAP_CELLS / SNAKE_SPEED_CELLS  # 皇冠轮转周期（秒）


def _clamp_t(t):
    """PLAY 内时间为准、不回绕：t<0 钳 0，t>PLAY 钳 PLAY（颁奖从该位姿连续走）。"""
    return min(max(float(t), 0.0), PLAY_SECONDS)


def snake_state(t):
    """返回 (进度格数, 蛇头格坐标, 视觉身长, 已吃格数)。进度未回绕、钳 PLAY。

    视觉身长 = 互不相同轨迹点的个数 = min(已吃+1, SNAKE_VISUAL_BODY)；
    渲染层为恒定 path 结构会以重复起点补齐到 SNAKE_VISUAL_BODY 个点
    （scene_v3.sample_snake_body），补齐点不计入本返回值。
    """
    t = _clamp_t(t)
    progress = t * SNAKE_SPEED_CELLS
    head = MOVEMENT_TRACK[int(progress) % MOVEMENT_LEN]
    length = min(int(progress) + 1, SNAKE_VISUAL_BODY)
    eaten = min(int(progress), TRACK_LEN)
    return progress, head, length, eaten


def _track_point(index):
    """运动环上的连续下标 → (格x, 格y, 段朝向角)，相邻格线性插值，环上处处相邻。"""
    base = int(math.floor(index)) % MOVEMENT_LEN
    frac = index - math.floor(index)
    col0, row0 = MOVEMENT_TRACK[base]
    col1, row1 = MOVEMENT_TRACK[(base + 1) % MOVEMENT_LEN]
    x = col0 + (col1 - col0) * frac
    y = row0 + (row1 - row0) * frac
    angle = math.degrees(math.atan2(row1 - row0, col1 - col0))
    return float(x), float(y), angle


def _track_pos(index):
    x, y, _ = _track_point(index)
    return x, y


def track_point(index):
    """运动环连续下标 → (格x, 格y, 段朝向角)（公开版，供渲染层画蛇身连续点）。"""
    return _track_point(index)


def snake_head_point(t):
    """蛇头连续格坐标（亚格精度，未回绕），供渲染层取平滑位置。"""
    return _track_point(_clamp_t(t) * SNAKE_SPEED_CELLS)


def _smoothed_angle_rad(index):
    """±1.5 格弦向角（弧度）：拐角处平滑转向，避免横移方向在拐角阶跃。"""
    x0, y0 = _track_pos(index - 1.5)
    x1, y1 = _track_pos(index + 1.5)
    if x1 == x0 and y1 == y0:
        return math.radians(_track_point(index)[2])
    return math.atan2(y1 - y0, x1 - x0)


def lane_dir(theta_rad):
    """行进方向的车道侧向单位向量（屏幕坐标，y 向下）：东→北、西→南、南→东、北→西。"""
    return (math.sin(theta_rad), -math.cos(theta_rad))


def _smoothstep(x, a, b):
    if x <= a:
        return 0.0
    if x >= b:
        return 1.0
    u = (x - a) / (b - a)
    return u * u * (3 - 2 * u)


def lane_field_scalar(theta_rad, x_track):
    """条件走廊车道场标量（沿 lane_dir）：BEAN_LANE·LANE_AMP·xn·cos²θ·(1+增幅窗)。

    基础项在两个转角交错处符号使两豆互推（右角东行北偏/西行南偏，
    左角西行北偏/东行南偏）；增幅窗仅在 |xn|∈[0.7,1] 的转角交错区放大
    （迎面交错的 dx=0 时刻集中于此），行中段保持基础场。选边完全由弧相位
    (theta, x_track) 解析导出，无顺序状态。
    """
    xn = (x_track - (COLS - 1) / 2.0) / ((COLS - 1) / 2.0)
    c = math.cos(theta_rad)
    edge = _smoothstep(abs(xn), 0.70, 1.0)
    return BEAN_LANE * LANE_AMP * xn * c * c * (1.0 + CORRIDOR_BOOST * edge)


def head_pass_boost(t, i):
    """迎面交错条件闪避向量（格）：豆与蛇头在相邻行、同列 ±HEADPASS_DX 格内时，
    沿远离蛇头行方向（网格 y）推开，幅值随 dx 线性衰减、在窗边归零（连续）。

    触发条件只用基线槽位弧长（忽略模型弧长修正 ≤0.9 格的相位差），
    是 t 的纯函数；返回 (0, dy) 格向量，由 _bean_pose 与训练/检查器复算共用。
    """
    tc = _clamp_t(t)
    progress = tc * SNAKE_SPEED_CELLS
    hx, hy = _track_pos(progress)
    bx, by = _track_pos(progress + slot_ahead(i))
    dx = abs(bx - hx)
    dy = by - hy
    if dx >= HEADPASS_DX or not (0.55 <= abs(dy) <= 1.6):
        return (0.0, 0.0)
    sign = 1.0 if dy > 0 else -1.0
    amp = HEADPASS_AMP * (1.0 - dx / HEADPASS_DX) * _smoothstep(abs(dy), 0.55, 0.9)
    return (0.0, sign * amp)


def slot_ahead(i):
    """豆 i 的固定弧长超前量（格）：豆0 最前 14.0，豆3 最后 = BEAN_BASE_GAP。"""
    return BEAN_BASE_GAP + (len(BEANS) - 1 - i) * BEAN_SPACING


def baseline_lateral(t, i, theta_rad, x_track):
    """解析基线横向标量（格，沿 lane_dir）：车道场 + 小摆动。模型残差与此叠加。"""
    return (lane_field_scalar(theta_rad, x_track)
            + BEAN_WOBBLE_AMP * math.sin(2 * math.pi * 0.22 * t + i * 2.1))


def _alive_at(i, t, death_times):
    return t < death_times.get(i, float("inf"))


def crown_holder(t, death_times=None):
    """t 时刻皇冠持有者（只在存活豆中按 SWAP_CELLS 轮转）；无存活豆返回 -1。"""
    deaths = DEATH_TIMES if death_times is None else death_times
    tc = _clamp_t(t)
    alive = [i for i in range(len(BEANS)) if _alive_at(i, tc, deaths)]
    if not alive:
        return -1
    k = int(tc * SNAKE_SPEED_CELLS / SWAP_CELLS)
    return alive[k % len(alive)]


def _crown_seconds(death_times=None):
    """解析积分：皇冠在每个存活豆上停留的总秒数（分段恒定，断点=轮转+阵亡）。"""
    deaths = DEATH_TIMES if death_times is None else death_times
    points = {0.0, PLAY_SECONDS}
    k = 1
    while k * SWAP_SECONDS < PLAY_SECONDS:
        points.add(k * SWAP_SECONDS)
        k += 1
    for d in deaths.values():
        if 0.0 < d < PLAY_SECONDS:
            points.add(float(d))
    ordered = sorted(points)
    seconds = [0.0] * len(BEANS)
    for a, b in zip(ordered, ordered[1:]):
        holder = crown_holder((a + b) / 2.0, deaths)
        if 0 <= holder < len(BEANS):
            seconds[holder] += b - a
    return seconds


FEATURE_NAMES = [
    "sin_theta", "cos_theta", "abs_sin_theta",
    "sin_prog26", "cos_prog26", "sin_prog53", "cos_prog53",
    "sin_t022", "cos_t022", "sin_t037", "cos_t037",
    "slot_norm", "is_crown", "front_alive", "back_alive",
    "onehot0", "onehot1", "onehot2", "onehot3",
]


def bean_features(t, i, death_times=None):
    """模型输入特征（19 维，顺序见 FEATURE_NAMES）：全部由基线量确定性导出。"""
    deaths = DEATH_TIMES if death_times is None else death_times
    tc = _clamp_t(t)
    progress = tc * SNAKE_SPEED_CELLS
    ahead = slot_ahead(i)
    theta = _smoothed_angle_rad(progress + ahead)
    return [
        math.sin(theta), math.cos(theta), abs(math.sin(theta)),
        math.sin(2 * math.pi * progress / 26.0), math.cos(2 * math.pi * progress / 26.0),
        math.sin(2 * math.pi * progress / 53.0), math.cos(2 * math.pi * progress / 53.0),
        math.sin(2 * math.pi * 0.22 * tc), math.cos(2 * math.pi * 0.22 * tc),
        math.sin(2 * math.pi * 0.37 * tc), math.cos(2 * math.pi * 0.37 * tc),
        (ahead - BEAN_BASE_GAP) / (BEAN_SPACING * (len(BEANS) - 1)),
        1.0 if i == crown_holder(tc, deaths) else 0.0,
        1.0 if i == 0 or _alive_at(i - 1, tc, deaths) else 0.0,
        1.0 if i == len(BEANS) - 1 or _alive_at(i + 1, tc, deaths) else 0.0,
    ] + [1.0 if i == j else 0.0 for j in range(len(BEANS))]


def analytic_residual(t, i, theta_rad, x_track):
    """解析调制路径（4 常数均值参数，与专家同函数族）：返回未钳制的 (横向残差, 弧长修正)。"""
    p = ANALYTIC_PARAMS
    tc = _clamp_t(t)
    progress = tc * SNAKE_SPEED_CELLS
    s, c = math.sin(theta_rad), math.cos(theta_rad)
    mult = (1.0
            + p["a1"] * math.sin(2 * math.pi * progress / 26.0 + i * 1.7) * (0.35 + 0.65 * abs(s))
            + p["a2"] * math.sin(2 * math.pi * 0.37 * tc + i * 0.9) * (0.5 + 0.5 * c * c))
    mult = min(max(mult, 0.65), 1.85)
    wobble_e = 0.12 * math.sin(2 * math.pi * 0.31 * tc + i * 1.3) * (0.4 + 0.6 * abs(c))
    lat_resid = lane_field_scalar(theta_rad, x_track) * mult + wobble_e \
        - baseline_lateral(tc, i, theta_rad, x_track)
    delta = (p["b1"] * math.sin(2 * math.pi * progress / 53.0 + i * 2.3)
             + p["b2"] * math.sin(2 * math.pi * progress / 26.0 + i * 0.7))
    return lat_resid, delta


def _clip_residual(pred):
    return (min(max(pred[0], -MODEL_LAT_RESID_CLIP), MODEL_LAT_RESID_CLIP),
            min(max(pred[1], -MODEL_AHEAD_DELTA_CLIP), MODEL_AHEAD_DELTA_CLIP))


def _model_residual(tc, i, theta_rad, x_track):
    """唯一门控（仅 _bean_pose 调用）：开关关闭或胜者路径不可用时恒返回 (0,0) 真基线。"""
    if not BEAN_MODEL_ENABLED:
        return 0.0, 0.0
    if MODEL_PATH == "analytic":
        return _clip_residual(analytic_residual(tc, i, theta_rad, x_track))
    if MODEL_PATH == "mlp" and bean_model is not None:
        pred = bean_model.predict(bean_features(tc, i))
        if pred is not None:
            return _clip_residual(pred)
    return 0.0, 0.0


def model_active():
    """静态模型是否实际启用：开关开且 MODEL_PATH 的胜者路径可用。"""
    if not BEAN_MODEL_ENABLED:
        return False
    if MODEL_PATH == "analytic":
        return True
    return bean_model is not None and bean_model.load_weights() is not None


def _bean_pose(t, i):
    """未考虑阵亡冻结的活豆位姿 (x, y, 角_deg)：轨道点 + 车道侧向 + 模型修正。"""
    tc = _clamp_t(t)
    progress = tc * SNAKE_SPEED_CELLS
    ahead = slot_ahead(i)
    index0 = progress + ahead
    theta = _smoothed_angle_rad(index0)
    x_track, _y_track = _track_pos(index0)

    lateral = baseline_lateral(tc, i, theta, x_track)
    lat_resid, ahead_delta = _model_residual(tc, i, theta, x_track)
    lateral += lat_resid
    lateral = min(max(lateral, -LAT_SCALAR_CLIP), LAT_SCALAR_CLIP)

    index = index0 + ahead_delta
    x, y = _track_pos(index)
    lx, ly = lane_dir(theta)
    x += lx * lateral
    y += ly * lateral
    bx, by = head_pass_boost(tc, i)
    x += bx
    y += by
    # 钳在网格外扩半格内：车道偏移在顶/底行不跑出画布（边缘平台效应仅限边缘行）。
    x = min(max(x, -0.5), COLS - 1 + 0.5)
    y = min(max(y, -0.5), ROWS - 1 + 0.5)
    angle = math.degrees(_smoothed_angle_rad(index))
    return float(x), float(y), angle


def bean_state(t, i):
    """返回 (格x, 格y, 朝向角, 是否抓人者/戴冠者, 是否存活)。

    阵亡后返回阵亡时刻冻结位姿（alive=False, is_hunter=False）；
    t 未回绕、钳在 [0, PLAY]，故 PLAY 交界连续（修复 A2/A3/A4/A5）。
    """
    tc = _clamp_t(t)
    death = DEATH_TIMES.get(i, float("inf"))
    if tc >= death:
        x, y, angle = _bean_pose(death, i)
        # 尸体离轨滑行：沿 lane_dir 横移 CORPSE_SLIDE_CELLS（朝向就近的网格边缘侧），
        # 0.22s 内完成并冻结——在蛇头抵达该格（最短约晚 0.26s）前已离开中心线，
        # 配合渲染层 0.6s 淡出，稠密扫描保证无可见重叠。
        lx, ly = lane_dir(math.radians(angle))
        want_south = y > (ROWS - 1) / 2.0
        if (ly > 0) != want_south:
            lx, ly = -lx, -ly
        # 横向离轨为主、沿轨后退为辅（边缘行横向被钳制时仍有净位移）
        hx, hy = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        k = _smoothstep(tc - death, 0.0, CORPSE_SLIDE_SECONDS)
        x = min(max(x + (lx * CORPSE_SLIDE_CELLS - hx * 1.2) * k, -0.5), COLS - 1 + 0.5)
        y = min(max(y + (ly * CORPSE_SLIDE_CELLS - hy * 1.2) * k, -0.5), ROWS - 1 + 0.5)
        return x, y, angle, False, False
    x, y, angle = _bean_pose(tc, i)
    return x, y, angle, i == crown_holder(tc), True


def ranking(seed=20261202):
    """得分表（事件解析积分，见模块 docstring）：蛇 place 1 恒为冠军。

    seed 保留旧签名但不参与计分：同分政策 = 豆按 (-score, index)，
    死豆一律排在存活豆之后并按 (-阵亡时刻, index)；tags 为戴冠秒数。
    """
    crown_seconds = _crown_seconds()
    snake_score = 2 * TRACK_LEN + 50
    beans = []
    for i, spec in enumerate(BEANS):
        death = DEATH_TIMES.get(i, PLAY_SECONDS)
        survived_full = i not in DEATH_TIMES
        score = crown_seconds[i] * 10 + death + (30 if survived_full else 0)
        beans.append({
            "kind": "bean", "index": i, "name": spec["name"],
            "color": spec["color"], "score": score,
            "tags": round(crown_seconds[i], 1),
            "crown_seconds": crown_seconds[i],
            "alive": survived_full,
        })
    alive_beans = sorted((b for b in beans if b["alive"]),
                         key=lambda e: (-e["score"], e["index"]))
    dead_beans = sorted((b for b in beans if not b["alive"]),
                        key=lambda e: (-DEATH_TIMES[e["index"]], e["index"]))
    entries = [{
        "kind": "snake", "index": -1, "name": "贪吃蛇", "color": None,
        "score": snake_score, "tags": TRACK_LEN, "alive": True,
    }] + alive_beans + dead_beans
    for place, entry in enumerate(entries, 1):
        entry["place"] = place
    return entries


def eaten_cells():
    """每个网格格子被蛇吃掉的时刻（秒），解析计算。"""
    out = {}
    for index, cell in enumerate(TRACK):
        out[cell] = index / SNAKE_SPEED_CELLS
    return out


if __name__ == "__main__":
    print("轨道格数:", TRACK_LEN, "运动环:", MOVEMENT_LEN,
          "蛇速: %.2f 格/秒" % SNAKE_SPEED_CELLS)
    for t in (0, 5, 10, 15, 20, 25, 29.9, 30.0):
        prog, head, length, eaten = snake_state(t)
        print("t=%5.1f  蛇头=%-9s 身长=%2d 吃=%3d 皇冠=%s  豆: %s" % (
            t, str(head), length, eaten, BEANS[crown_holder(t)]["name"],
            " ".join("%s(%.1f,%.1f)%s%s" % (
                BEANS[i]["name"][0], bean_state(t, i)[0], bean_state(t, i)[1],
                "冠" if bean_state(t, i)[3] else "",
                "" if bean_state(t, i)[4] else "亡") for i in range(4))))
    print("排名:", [(e["place"], e["name"], round(e["score"], 1), e["tags"]) for e in ranking()])
    print("模型启用:", model_active())
