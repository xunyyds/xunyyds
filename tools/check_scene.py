#!/usr/bin/env python3
"""场景自检门禁：直接解析最终 SVG 的 @keyframes、按浏览器线性插值稠密重构位姿断言。

两层证据：
  模型层——轨道相邻性、dt 细扫（步长/朝向/间距/皇冠唯一存活/阵亡滑行）、
           真回退（BEAN_MODEL_ENABLED=False 时与独立复算基线逐位一致）、
           排名事件积分、蛇身规格、权重一致性。
  烘焙层——从渲染产物解析全部关键帧，dt=0.01s 稠密插值全程 34s（活态豆/皇冠
           叠加实际 hop 偏移函数，尸体不 hop）：
           play 段 bean pair≥16px、bean-head≥15px；ceremony 段 pair≥12px；
           死亡/皇冠 CSS 切换滞后 ≤0.05s；尸体可见期（deadop>0.35）与蛇头
           中心距 ≥14px（表面间隙>0）；皇冠贴合头部 ≤10px；蛇身尖点同步。
           必需关键帧块（headrun/bodyrun/hop/bean*/crown*/beanop*/deadop*）
           缺失即 FAIL（deadop 缺失默认 opacity=0，不得以缺失掩盖尸体可见性）。

阈值来源（队长 F5 裁决）：废除中心距代理标准（旧 24px），以烘焙稠密插值
交付物为准：play minHead≥15.0px、minPair≥16.0px，ceremony minPair≥12px。
`--mutations`：常驻变异验收（bean y+40 / 皇冠偏移 / death_pct 篡改），
全部须被检出且干净态通过才 exit 0。
"""

import argparse
import bisect
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import bean_model  # noqa: E402
import build as build_mod  # noqa: E402
import game_lite as G  # noqa: E402
import scene_v3 as S  # noqa: E402

# 模型层阈值
PAIR_MIN_PX = 16.0
HEAD_MIN_PX_MODEL = 15.0
ARC_PAIR_MIN = 1.8
ARC_HEAD_MIN = 2.3
ANGLE_RATE_MAX = 2500.0  # 度/秒（拐角平滑转向的角速度上限口径）
# 烘焙层阈值（队长 F5 裁决操作点）
BAKED_PLAY_PAIR_MIN = 16.0
BAKED_PLAY_HEAD_MIN = 15.0
BAKED_CEREMONY_PAIR_MIN = 12.0
BAKED_CEREMONY_HEAD_MIN = 10.0
CORPSE_SURFACE_MIN = 14.0   # deadop>0.35 时蛇头-尸体中心距下限（半径和≈14.9，间隙口径见报告）
EVENT_LAG_MAX = 0.05        # 死亡/皇冠切换滞后上限（秒）
CROWN_FOLLOW_MAX = 10.0     # 皇冠中心与豆头偏移点距离上限（px）


def _synthetic_data():
    weeks = [[{"count": (col + row) % 5} for row in range(G.ROWS)]
             for col in range(G.COLS)]
    return {"calendar": {"weeks": weeks}, "generated_at": "2026-01-01",
            "timezone": "UTC", "snake_color": "#3ddc84"}


def _load_data():
    path = os.path.join(ROOT, "build", "data.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        data.setdefault("snake_color", "#3ddc84")
        return data, "build/data.json"
    return _synthetic_data(), "synthetic"


# ---------------------------------------------------------------- 模型层
def _arc_delta(t, i):
    tc = G._clamp_t(t)
    idx0 = tc * G.SNAKE_SPEED_CELLS + G.slot_ahead(i)
    theta = G._smoothed_angle_rad(idx0)
    return G._model_residual(tc, i, theta, G.track_point(idx0)[0])[1]


def _expected_baseline_pose(t, i):
    """独立复算基线位姿（真回退等于此式的逐位核对）：轨道+车道场+摆动+迎面闪避+钳制。"""
    tc = G._clamp_t(t)
    progress = tc * G.SNAKE_SPEED_CELLS
    idx0 = progress + G.slot_ahead(i)
    x0, y0 = G.track_point(idx0 - 1.5)[:2]
    x1, y1 = G.track_point(idx0 + 1.5)[:2]
    theta = math.atan2(y1 - y0, x1 - x0)
    x_track = G.track_point(idx0)[0]
    lateral = min(max(G.baseline_lateral(tc, i, theta, x_track),
                      -G.LAT_SCALAR_CLIP), G.LAT_SCALAR_CLIP)
    x, y = G.track_point(idx0)[:2]
    lx, ly = G.lane_dir(theta)
    bx, by = G.head_pass_boost(tc, i)
    x = min(max(x + lx * lateral + bx, -0.5), G.COLS - 1 + 0.5)
    y = min(max(y + ly * lateral + by, -0.5), G.ROWS - 1 + 0.5)
    return x, y, math.degrees(theta)


# ---------------------------------------------------------------- 烘焙层解析
def _kf_block_span(svg, name):
    start = svg.index("@keyframes %s{" % name)
    depth = 0
    for j in range(start, len(svg)):
        if svg[j] == "{":
            depth += 1
        elif svg[j] == "}":
            depth -= 1
            if depth == 0:
                return start, j + 1
    raise ValueError("keyframes block not closed: %s" % name)


def _parse_keyframes(svg):
    out = {}
    for m in re.finditer(r"@keyframes\s+([\w-]+)\{", svg):
        name = m.group(1)
        start, end = _kf_block_span(svg, name)
        body = svg[start:end]
        steps = {}
        for sm in re.finditer(r"([^{}]+)\{([^{}]*)\}", body):
            sel, decls_text = sm.group(1), sm.group(2)
            decls = {}
            for part in decls_text.split(";"):
                if ":" in part:
                    k, v = part.split(":", 1)
                    decls[k.strip()] = v.strip()
            for piece in sel.split(","):
                piece = piece.strip()
                if piece.endswith("%"):
                    steps[float(piece[:-1])] = decls
        out[name] = sorted(steps.items())
    return out


_TRANS_RE = re.compile(r"(translate|rotate)\(([^)]*)\)")


def _parse_transform(value):
    tx = ty = rot = 0.0
    for fn, args in _TRANS_RE.findall(value or ""):
        nums = [float(v) for v in re.findall(r"-?[\d.]+", args)]
        if fn == "translate":
            tx = nums[0] if nums else 0.0
            ty = nums[1] if len(nums) > 1 else 0.0
        elif fn == "rotate":
            rot = nums[0] if nums else 0.0
    return (tx, ty, rot)


def _parse_d(value):
    nums = [float(v) for v in re.findall(r"-?[\d.]+(?:e-?\d+)?", value or "")]
    return list(zip(nums[0::2], nums[1::2]))


class _Sampler:
    """单条 @keyframes 的线性插值采样（浏览器 linear 口径）。"""

    def __init__(self, steps):
        self.pcts = [p for p, _ in steps]
        self.steps = steps

    def _decls_at(self, pct):
        if pct <= self.pcts[0]:
            return self.steps[0][1]
        if pct >= self.pcts[-1]:
            return self.steps[-1][1]
        j = bisect.bisect_right(self.pcts, pct) - 1
        p0, d0 = self.steps[j]
        p1, d1 = self.steps[j + 1]
        f = 0.0 if p1 == p0 else (pct - p0) / (p1 - p0)
        out = {}
        for key in set(d0) | set(d1):
            a, b = d0.get(key), d1.get(key)
            if key == "transform":
                ta, tb = _parse_transform(a), _parse_transform(b)
                if a and b and [m.group(1) for m in _TRANS_RE.finditer(a)] == \
                        [m.group(1) for m in _TRANS_RE.finditer(b)]:
                    out[key] = tuple(ta[k] + (tb[k] - ta[k]) * f for k in range(3))
                else:
                    out[key] = ta if f < 0.5 else tb
            elif key == "opacity":
                out[key] = float(a) + (float(b) - float(a)) * f if a and b else float(a or b)
            elif key == "d":
                pa, pb = _parse_d(a), _parse_d(b)
                if len(pa) == len(pb) and pa:
                    out[key] = [(pa[k][0] + (pb[k][0] - pa[k][0]) * f,
                                 pa[k][1] + (pb[k][1] - pa[k][1]) * f) for k in range(len(pa))]
                else:
                    out[key] = pa if f < 0.5 else pb
            else:
                out[key] = a if f < 0.5 else b
        return out

    def transform(self, pct):
        v = self._decls_at(pct).get("transform")
        if v is None:
            return (0.0, 0.0, 0.0)
        return _parse_transform(v) if isinstance(v, str) else v

    def opacity(self, pct):
        v = self._decls_at(pct).get("opacity")
        return 1.0 if v is None else float(v)

    def points(self, pct):
        v = self._decls_at(pct).get("d", [])
        return _parse_d(v) if isinstance(v, str) else v


def _kf_sampler(kfs, name):
    return _Sampler(kfs[name])


def _baked_scan(svg, failures, notes):
    kfs = _parse_keyframes(svg)
    required = (["headrun", "bodyrun", "hop"]
                + ["bean%d" % i for i in range(4)]
                + ["crown%d" % i for i in range(4)]
                + ["beanop%d" % i for i in (2, 3)]
                + ["deadop%d" % i for i in (2, 3)])
    missing = [name for name in required if name not in kfs]
    for need in missing:
        failures.append("烘焙产物缺必需 @keyframes %s" % need)
    if "headrun" in missing or "bodyrun" in missing:
        return kfs
    # hop 偏移函数（从产物解析 stops 与时长；ease-in-out 按段插值）
    hop_stops = []
    for _pct, _decls in kfs.get("hop", []):
        _m = re.search(r"translateY\((-?[\d.]+)px\)", _decls.get("transform", ""))
        hop_stops.append((_pct, float(_m.group(1)) if _m else 0.0))
    _hop_m = re.search(r"\.hop\{animation:hop ([\d.]+)s", svg)
    hop_dur = float(_hop_m.group(1)) if _hop_m else 1.1

    def _ease_in_out(u):
        lo, hi = 0.0, 1.0
        for _ in range(40):
            mid = (lo + hi) / 2
            x = 3 * (1 - mid) ** 2 * mid * 0.42 + 3 * (1 - mid) * mid * mid * 0.58 + mid ** 3
            if x < u:
                lo = mid
            else:
                hi = mid
        tt = (lo + hi) / 2
        return 3 * (1 - tt) * tt * tt + tt ** 3

    def _hop_y(t):
        if not hop_stops:
            return 0.0
        phase = (t % hop_dur) / hop_dur * 100.0
        for (p0, v0), (p1, v1) in zip(hop_stops, hop_stops[1:]):
            if p0 <= phase <= p1:
                u = 0.0 if p1 == p0 else (phase - p0) / (p1 - p0)
                return v0 + (v1 - v0) * _ease_in_out(u)
        return hop_stops[-1][1]

    hop_min = min((v for _p, v in hop_stops), default=0.0)
    hop_max = max((v for _p, v in hop_stops), default=0.0)
    head_s = _kf_sampler(kfs, "headrun")
    body_s = _kf_sampler(kfs, "bodyrun")
    bean_s = [_kf_sampler(kfs, "bean%d" % i) for i in range(4)]
    crown_s = [_kf_sampler(kfs, "crown%d" % i) for i in range(4)]
    beanop_s = [_kf_sampler(kfs, "beanop%d" % i) if "beanop%d" % i in kfs else None
                for i in range(4)]
    deadop_s = [_kf_sampler(kfs, "deadop%d" % i) if "deadop%d" % i in kfs else None
                for i in range(4)]

    total = G.TOTAL_SECONDS
    dt = 0.01
    steps_n = int(round(total / dt))
    play_pair = play_head = float("inf")
    cer_pair = cer_head = float("inf")
    corpse_min = float("inf")
    crown_follow_max = 0.0
    crown_follow_bad = 0
    step_limit = G.SNAKE_SPEED_CELLS * dt + 0.6
    max_step = 0.0
    prev_pos = prev_rot = None
    prev_hrot = None
    violations = {"play_pair": 0, "play_head": 0, "cer_pair": 0, "corpse": 0,
                  "step": 0, "angle": 0, "crown_multi": 0}
    angle_bad = []
    # 切换窗口（皇冠阶跃跳变 7ms 及其邻域）不计贴合：先粗扫持有者切换时刻
    switch_times = []
    _prev_h = None
    for _k in range(int(G.PLAY_SECONDS / 0.002) + 1):
        _pct = _k * 0.002 / total * 100.0
        _dists = [math.hypot(crown_s[i].transform(_pct)[0] + 40,
                             crown_s[i].transform(_pct)[1] + 40) for i in range(4)]
        _h = max(range(4), key=lambda i: _dists[i])
        if _dists[_h] <= 5.0:
            _h = -1
        if _prev_h is not None and _h != _prev_h and _h >= 0:
            switch_times.append(_k * 0.002)
        if _h >= 0:
            _prev_h = _h
    for k in range(steps_n + 1):
        t = k * dt
        pct = t / total * 100.0
        hx, hy, hrot = head_s.transform(pct)
        beans = [bean_s[i].transform(pct) for i in range(4)]
        # 活态豆与皇冠内层同相位 hop（±1.6px 共模）：间距/贴合按含 hop 位姿计，尸体不 hop 用原位姿
        hop_dy = _hop_y(t)
        beans_h = [(b[0], b[1] + hop_dy, b[2]) for b in beans]
        alive_op = [beanop_s[i].opacity(pct) if beanop_s[i] else 1.0 for i in range(4)]
        dead_op = [deadop_s[i].opacity(pct) if deadop_s[i] else 0.0 for i in range(4)]
        visible = [i for i in range(4) if max(alive_op[i], dead_op[i]) > 0.35]
        alive_visible = [i for i in range(4) if alive_op[i] > 0.35]
        if prev_hrot is not None:
            dha = abs((hrot - prev_hrot + 180) % 360 - 180)
            if dha > 95.0:  # 蛇头段朝向在转角处允许 ≤90° 阶跃，>95° 才是翻转
                violations["angle"] += 1
                if len(angle_bad) < 5:
                    angle_bad.append((round(t, 2), "head", round(dha, 1)))
        prev_hrot = hrot
        if prev_pos is not None:
            for i in alive_visible:
                d = math.hypot(beans_h[i][0] - prev_pos[i][0], beans_h[i][1] - prev_pos[i][1]) / G.CELL
                max_step = max(max_step, d)
                if d > step_limit:
                    violations["step"] += 1
                da = abs((beans_h[i][2] - prev_rot[i] + 180) % 360 - 180)
                if da > ANGLE_RATE_MAX * dt:
                    violations["angle"] += 1
                    if len(angle_bad) < 5:
                        angle_bad.append((round(t, 2), i, round(da, 1)))
        prev_pos, prev_rot = beans_h, [b[2] for b in beans_h]
        if t <= G.PLAY_SECONDS:
            for a_i in alive_visible:
                dh = math.hypot(beans_h[a_i][0] - hx, beans_h[a_i][1] - hy)
                play_head = min(play_head, dh)
                if dh < BAKED_PLAY_HEAD_MIN:
                    violations["play_head"] += 1
                for b_i in alive_visible:
                    if b_i > a_i:
                        dp = math.hypot(beans_h[a_i][0] - beans_h[b_i][0],
                                        beans_h[a_i][1] - beans_h[b_i][1])
                        play_pair = min(play_pair, dp)
                        if dp < BAKED_PLAY_PAIR_MIN:
                            violations["play_pair"] += 1
            # 皇冠贴合：恰一可见皇冠时与持有者豆头偏移点对齐
            crowns = [crown_s[i].transform(pct) for i in range(4)]
            vis = [i for i in range(4)
                   if math.hypot(crowns[i][0] + 40, crowns[i][1] + 40) > 5.0]
            full = [i for i in vis
                    if math.hypot(crowns[i][0] + 40, crowns[i][1] + 40) > 200.0]
            near_switch = any(abs(t - sw) <= 0.02 for sw in switch_times)
            if len(full) == 1 and not near_switch:
                i = full[0]
                off = math.hypot(crowns[i][0] - beans_h[i][0],
                                 crowns[i][1] + hop_dy - (beans_h[i][1] - S.BEAN_RY - 4.5))
                crown_follow_max = max(crown_follow_max, off)
                if off > CROWN_FOLLOW_MAX:
                    crown_follow_bad += 1
            # 尸体可见期与蛇头表面间隙
            for i in range(4):
                if dead_op[i] > 0.35:
                    dc = math.hypot(beans[i][0] - hx, beans[i][1] - hy)
                    corpse_min = min(corpse_min, dc)
                    if dc < CORPSE_SURFACE_MIN:
                        violations["corpse"] += 1
        else:
            for a_i in visible:
                dh = math.hypot(beans_h[a_i][0] - hx, beans_h[a_i][1] - hy)
                cer_head = min(cer_head, dh)
                for b_i in visible:
                    if b_i > a_i:
                        dp = math.hypot(beans_h[a_i][0] - beans_h[b_i][0],
                                        beans_h[a_i][1] - beans_h[b_i][1])
                        cer_pair = min(cer_pair, dp)
                        if dp < BAKED_CEREMONY_PAIR_MIN:
                            violations["cer_pair"] += 1
        if k % 10 == 0:
            pts = body_s.points(pct)
            if pts:
                if math.hypot(pts[-1][0] - hx, pts[-1][1] - hy) > 3.0:
                    violations["step"] += 1
    notes.append("baked(dt=0.01,含hop[%.1f,%.1f]px): playPair=%.1fpx playHead=%.1fpx cerPair=%.1fpx cerHead=%.1fpx "
                 "corpseHead=%.1fpx crownFollowMax=%.1fpx maxStep=%.3f格"
                 % (hop_min, hop_max, play_pair, play_head, cer_pair, cer_head, corpse_min,
                    crown_follow_max, max_step))
    if play_pair < BAKED_PLAY_PAIR_MIN:
        failures.append("烘焙 play 段 minPair %.1fpx < %.1f" % (play_pair, BAKED_PLAY_PAIR_MIN))
    if play_head < BAKED_PLAY_HEAD_MIN:
        failures.append("烘焙 play 段 minHead %.1fpx < %.1f" % (play_head, BAKED_PLAY_HEAD_MIN))
    if cer_pair < BAKED_CEREMONY_PAIR_MIN:
        failures.append("烘焙 ceremony 段 minPair %.1fpx < %.1f" % (cer_pair, BAKED_CEREMONY_PAIR_MIN))
    if cer_head < BAKED_CEREMONY_HEAD_MIN:
        failures.append("烘焙 ceremony 段 minHead %.1fpx < %.1f" % (cer_head, BAKED_CEREMONY_HEAD_MIN))
    if corpse_min < CORPSE_SURFACE_MIN:
        failures.append("尸体可见期蛇头中心距 %.1fpx < %.1f（表面重叠）"
                        % (corpse_min, CORPSE_SURFACE_MIN))
    if crown_follow_bad:
        failures.append("皇冠贴合偏移 >%.0fpx 共 %d 点（max %.1f）"
                        % (CROWN_FOLLOW_MAX, crown_follow_bad, crown_follow_max))
    for name, cnt in violations.items():
        if cnt and name not in ("play_pair", "play_head", "cer_pair", "corpse"):
            failures.append("烘焙 %s 违规 %d 点 首例=%s" % (name, cnt, angle_bad[:3]))

    # 事件滞后：死亡切换（beanop 过零，线性插值精确求交）与皇冠切换（烘焙持有者序列 vs 模型）
    death_lags = []
    for i, death in G.DEATH_TIMES.items():
        if beanop_s[i] is None:
            continue
        cross_t = None
        steps_n2 = 10000
        prev_pct, prev_op = 0.0, beanop_s[i].opacity(0.0)
        for k in range(1, steps_n2 + 1):
            pct = k * 100.0 / steps_n2
            op = beanop_s[i].opacity(pct)
            if op < 0.5:
                if prev_op > op:
                    frac = (prev_op - 0.5) / (prev_op - op) if prev_op != op else 0.0
                    cross_pct = prev_pct + (pct - prev_pct) * frac
                else:
                    cross_pct = pct
                cross_t = cross_pct / 100.0 * total
                break
            prev_pct, prev_op = pct, op
        if cross_t is None or abs(cross_t - death) > EVENT_LAG_MAX:
            failures.append("bean%d 死亡切换滞后: 烘焙≈%s 模型=%.2f（允许 ≤%.2fs）"
                            % (i, cross_t, death, EVENT_LAG_MAX))
        else:
            death_lags.append("bean%d=%.4fs" % (i, cross_t - death))
    if death_lags:
        notes.append("baked 死亡切换滞后(烘焙-模型): %s" % ", ".join(death_lags))
    dt2 = 0.002
    baked_switches = []
    prev_holder = None
    holder_series = []
    for k in range(int(G.PLAY_SECONDS / dt2) + 1):
        t = k * dt2
        pct = t / total * 100.0
        crowns = [crown_s[i].transform(pct) for i in range(4)]
        dists = [math.hypot(c[0] + 40, c[1] + 40) for c in crowns]
        holder = max(range(4), key=lambda i: dists[i])
        if dists[holder] <= 5.0:
            holder = -1
        holder_series.append(holder)
        if prev_holder is not None and holder != prev_holder and holder >= 0:
            baked_switches.append((t, holder))
        if holder >= 0:
            prev_holder = holder
    model_switches = []
    prev_m = G.crown_holder(0.0)
    for k in range(1, int(G.PLAY_SECONDS / dt2) + 1):
        t = k * dt2
        h = G.crown_holder(t)
        if h != prev_m:
            model_switches.append((t, h))
            prev_m = h
    lag_max = 0.0
    for (tm, hm) in model_switches:
        cand = [abs(tb - tm) for tb, hb in baked_switches if hb == hm]
        if not cand:
            failures.append("皇冠切换缺失: 模型 t=%.3f -> bean%d 烘焙未跟随" % (tm, hm))
        else:
            lag_max = max(lag_max, min(cand))
    if lag_max > EVENT_LAG_MAX:
        failures.append("皇冠切换最大滞后 %.3fs > %.2fs" % (lag_max, EVENT_LAG_MAX))
    notes.append("baked 事件: 皇冠切换 %d 次 最大滞后=%.3fs" % (len(model_switches), lag_max))

    # 终局位置（采样器口径）：蛇头 1 号台、皇冠随冠军豆
    hx, hy, _ = head_s.transform(100.0)
    if math.hypot(hx - S.WIDTH / 2, hy - (S.GRID_Y + 84 - 46 - 9)) > 1.0:
        failures.append("蛇头烘焙终点非 1 号台 (%.1f,%.1f)" % (hx, hy))
    return kfs


def _scan_model(failures, notes, label, dt):
    """模型层细扫（winner 路径或真基线，由 BEAN_MODEL_ENABLED 决定）。"""
    steps = int(round(G.PLAY_SECONDS / dt))
    prev = None
    min_pair = min_head = float("inf")
    min_arc_pair = min_arc_head = float("inf")
    max_step = 0.0
    crown_dead = 0
    violations = {"pair": 0, "head": 0, "bounds": 0, "hunter": 0}
    slid_pose = {}
    for i, death in G.DEATH_TIMES.items():
        slid_pose[i] = G.bean_state(death + G.CORPSE_SLIDE_SECONDS, i)
    for k in range(steps + 1):
        t = k * dt
        states = [G.bean_state(t, i) for i in range(len(G.BEANS))]
        hp = G.snake_head_point(t)
        alive = [i for i, s in enumerate(states) if s[4]]
        if sum(1 for s in states if s[3]) != 1:
            violations["hunter"] += 1
        holder = G.crown_holder(t)
        if holder < 0 or not states[holder][4]:
            crown_dead += 1
        for i, s in enumerate(states):
            if not (-0.5 - 1e-9 <= s[0] <= G.COLS - 1 + 0.5 + 1e-9
                    and -0.5 - 1e-9 <= s[1] <= G.ROWS - 1 + 0.5 + 1e-9):
                violations["bounds"] += 1
            death = G.DEATH_TIMES.get(i)
            if death is not None and t >= death + G.CORPSE_SLIDE_SECONDS:
                ref = slid_pose[i]
                if (abs(s[0] - ref[0]) > 1e-9 or abs(s[1] - ref[1]) > 1e-9
                        or s[4] or s[3]):
                    failures.append("[%s] bean%d 滑行后未冻结 t=%.2f" % (label, i, t))
                    return
        if prev is not None:
            for i in alive:
                d = math.hypot(states[i][0] - prev[i][0], states[i][1] - prev[i][1])
                max_step = max(max_step, d)
                da = abs((states[i][2] - prev[i][2] + 180) % 360 - 180)
                if da > max(25.0, ANGLE_RATE_MAX * dt):
                    failures.append("[%s] bean%d 朝向阶跃 %.1f° @t=%.2f" % (label, i, da, t))
                    return
        prev = states
        for i in alive:
            d = math.hypot(states[i][0] - hp[0], states[i][1] - hp[1]) * G.CELL
            min_head = min(min_head, d)
            if d < HEAD_MIN_PX_MODEL:
                violations["head"] += 1
            min_arc_head = min(min_arc_head, G.slot_ahead(i) + _arc_delta(t, i))
            for j in alive:
                if j > i:
                    d = math.hypot(states[i][0] - states[j][0],
                                   states[i][1] - states[j][1]) * G.CELL
                    min_pair = min(min_pair, d)
                    if d < PAIR_MIN_PX:
                        violations["pair"] += 1
                    arc = abs((G.slot_ahead(i) + _arc_delta(t, i))
                              - (G.slot_ahead(j) + _arc_delta(t, j)))
                    min_arc_pair = min(min_arc_pair, arc)
    notes.append("[%s] dt=%.2f maxStep=%.3f格 pairMin=%.1fpx headMin=%.1fpx "
                 "弧pairMin=%.2f格 headMin=%.2f格 死豆戴冠点=%d"
                 % (label, dt, max_step, min_pair, min_head,
                    min_arc_pair, min_arc_head, crown_dead))
    step_limit = G.SNAKE_SPEED_CELLS * dt + 0.45
    if max_step > step_limit:
        failures.append("[%s] 单步 %.3f 格 > %.2f" % (label, max_step, step_limit))
    if crown_dead:
        failures.append("[%s] 皇冠持有者阵亡/缺失 %d 点" % (label, crown_dead))
    if min_arc_pair < ARC_PAIR_MIN - 1e-9:
        failures.append("[%s] 弧长豆间距 %.2f < %.1f 格" % (label, min_arc_pair, ARC_PAIR_MIN))
    if min_arc_head < ARC_HEAD_MIN - 1e-9:
        failures.append("[%s] 弧长豆-头 %.2f < %.1f 格" % (label, min_arc_head, ARC_HEAD_MIN))
    for name, cnt in violations.items():
        if cnt:
            failures.append("[%s] %s 违规 %d 点" % (label, name, cnt))
    # 滑行位移量：死亡位姿到滑行终点 ≥1.5 格
    for i, death in G.DEATH_TIMES.items():
        a = G.bean_state(death, i)
        b = slid_pose[i]
        if math.hypot(a[0] - b[0], a[1] - b[1]) < 1.5:
            failures.append("[%s] bean%d 尸体滑行不足 1.5 格" % (label, i))


def _check_true_fallback(failures):
    """关开关后 bean_state 与独立复算基线逐位一致（F1/B1 真回退）。"""
    was = G.BEAN_MODEL_ENABLED
    try:
        G.BEAN_MODEL_ENABLED = False
        for t in (0.0, 0.37, 3.3, 7.77, 11.9, 15.9, 22.1, 29.3, 30.0):
            for i in range(len(G.BEANS)):
                if t >= G.DEATH_TIMES.get(i, float("inf")):
                    continue
                got = G.bean_state(t, i)
                exp = _expected_baseline_pose(t, i)
                if (abs(got[0] - exp[0]) > 1e-9 or abs(got[1] - exp[1]) > 1e-9
                        or abs(got[2] - exp[2]) > 1e-9):
                    failures.append("真回退不一致 t=%.2f bean%d got=%s exp=%s"
                                    % (t, i, tuple(round(v, 6) for v in got[:3]),
                                       tuple(round(v, 6) for v in exp)))
                    return
    finally:
        G.BEAN_MODEL_ENABLED = was


def run_checks(data, svg_override=None, compare_themes=True):
    failures, notes = [], []

    # 轨道：运动环全相邻成环、TRACK 为其前 371 格
    for idx, (a, b) in enumerate(zip(G.MOVEMENT_TRACK,
                                     G.MOVEMENT_TRACK[1:] + G.MOVEMENT_TRACK[:1])):
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
            failures.append("运动环 idx=%d 不相邻 %s->%s" % (idx, a, b))
            break
    if G.MOVEMENT_TRACK[:G.TRACK_LEN] != G.TRACK:
        failures.append("MOVEMENT_TRACK 前段与 TRACK 不一致")
    if G.snake_state(G.PLAY_SECONDS)[3] != G.TRACK_LEN:
        failures.append("t=PLAY 已吃格数应为 %d" % G.TRACK_LEN)
    if len(G.eaten_cells()) != G.TRACK_LEN or set(G.eaten_cells()) != set(G.TRACK):
        failures.append("eaten_cells 与 TRACK 不一致")
    for i in range(len(G.BEANS)):
        a, b = G.bean_state(G.PLAY_SECONDS - 0.01, i), G.bean_state(G.PLAY_SECONDS, i)
        if math.hypot(a[0] - b[0], a[1] - b[1]) > 0.3:
            failures.append("bean%d PLAY 交界跳变" % i)
    ha, hb = G.snake_head_point(G.PLAY_SECONDS - 0.01), G.snake_head_point(G.PLAY_SECONDS)
    if math.hypot(ha[0] - hb[0], ha[1] - hb[1]) > 0.3:
        failures.append("蛇头 PLAY 交界跳变")

    # 模型层双扫描：winner 路径 + 真基线（开关 False 走 _model_residual 零残差）
    was_enabled = G.BEAN_MODEL_ENABLED
    try:
        G.BEAN_MODEL_ENABLED = True
        _scan_model(failures, notes, "winner", 0.01)
        G.BEAN_MODEL_ENABLED = False
        _scan_model(failures, notes, "baseline-fallback", 0.05)
        _check_true_fallback(failures)
    finally:
        G.BEAN_MODEL_ENABLED = was_enabled

    # 排名：事件积分复算（解析分段 vs 数值积分）、顺序键、死豆殿后、seed 无关
    numeric = [0.0] * len(G.BEANS)
    dt_n = 0.002
    for k in range(int(G.PLAY_SECONDS / dt_n)):
        holder = G.crown_holder((k + 0.5) * dt_n)
        if holder >= 0:
            numeric[holder] += dt_n
    analytic = G._crown_seconds()
    for i in range(len(G.BEANS)):
        if abs(numeric[i] - analytic[i]) > 0.05:
            failures.append("bean%d 戴冠秒数数值%.3f≠解析%.3f" % (i, numeric[i], analytic[i]))
    entries = G.ranking()
    if sorted(e["place"] for e in entries) != list(range(1, len(G.BEANS) + 2)):
        failures.append("排名 place 非 1..5 排列")
    if entries[0]["kind"] != "snake" or entries[0]["place"] != 1:
        failures.append("place1 应为蛇（唯一冠军规格）")
    bean_entries = [e for e in entries if e["kind"] == "bean"]
    if not all(e["alive"] for e in bean_entries[:2]) or any(e["alive"] for e in bean_entries[2:]):
        failures.append("前三应为蛇+两存活豆、死豆殿后")
    for e in bean_entries:
        expect = analytic[e["index"]] * 10 + min(G.DEATH_TIMES.get(e["index"], G.PLAY_SECONDS), G.PLAY_SECONDS) \
            + (30 if e["index"] not in G.DEATH_TIMES else 0)
        if abs(e["score"] - expect) > 0.06:
            failures.append("bean%d 分数 %.2f≠事件积分 %.2f" % (e["index"], e["score"], expect))
        if abs(e["tags"] - round(analytic[e["index"]], 1)) > 0.05:
            failures.append("bean%d tags(戴冠秒) %.2f≠%.2f" % (e["index"], e["tags"], analytic[e["index"]]))
    if G.ranking(seed=1) != G.ranking(seed=999):
        failures.append("ranking 结果应与 seed 无关（事件积分规格）")
    notes.append("排名: %s" % [(e["place"], e["index"], round(e["score"], 1)) for e in entries])

    # 蛇身 sample 规格：点数恒定、PLAY 帧相邻点距、length 公式
    body_pairs = S.sample_snake_body()
    for pct, d in body_pairs:
        nums = [float(v) for v in d.replace("M", " ").replace("L", " ").split()]
        pts = list(zip(nums[0::2], nums[1::2]))
        if len(pts) != G.SNAKE_VISUAL_BODY:
            failures.append("蛇身帧点数 %d≠%d @%.2f%%" % (len(pts), G.SNAKE_VISUAL_BODY, pct))
            break
        if pct <= S.PLAY_PCT + 1e-9:
            for p, q in zip(pts, pts[1:]):
                if math.hypot(p[0] - q[0], p[1] - q[1]) / G.CELL > 1.05:
                    failures.append("蛇身 PLAY 帧相邻点距 >1.05 格 @%.2f%%" % pct)
                    break
    for t in (0.0, 0.5, 5.0, 29.9):
        prog, _head, length, _eaten = G.snake_state(t)
        if length != min(int(prog) + 1, G.SNAKE_VISUAL_BODY):
            failures.append("蛇身 length 规格不符 t=%s" % t)

    # SVG 产物与烘焙层
    def _render(theme):
        return svg_override if svg_override is not None else S.render(data, theme)

    light_svg = _render("light")
    dark_svg = _render("dark")
    svgs = [("light", light_svg)]
    if compare_themes and svg_override is None:
        svgs.append(("dark", dark_svg))
    kfs_by_theme = {}
    for theme, svg in svgs:
        try:
            root = ET.fromstring(svg)
        except ET.ParseError as exc:
            failures.append("%s SVG 解析失败: %s" % (theme, exc))
            continue
        kfs_by_theme[theme] = _parse_keyframes(svg)
        if root.get("viewBox") != "0 0 %d %d" % (S.WIDTH, S.HEIGHT):
            failures.append("%s viewBox 不符" % theme)
        if "<script" in svg:
            failures.append("%s SVG 含 script" % theme)
        if "var(" in svg:
            failures.append("%s SVG 仍含 var(" % theme)
        if svg_override is None and S.render(data, theme) != svg:
            failures.append("%s SVG 两次渲染不一致" % theme)
        notes.append("%s SVG %d bytes" % (theme, len(svg.encode("utf-8"))))
    if compare_themes and svg_override is None and "dark" in kfs_by_theme \
            and "light" in kfs_by_theme:
        for name in ("headrun", "bodyrun", "bean0", "bean1", "bean2", "bean3",
                     "crown0", "crown1", "crown2", "crown3"):
            if kfs_by_theme["light"].get(name) != kfs_by_theme["dark"].get(name):
                failures.append("双主题关键帧 %s 不一致（几何应同构）" % name)
    if "podium-in %.2fs" % G.TOTAL_SECONDS not in light_svg:
        failures.append("podium 动画时长未公式化为 TOTAL_SECONDS")
    _baked_scan(light_svg, failures, notes)

    # 守卫：非法主题/数据形状/颜色注入（render 与 build 双入口）
    def _expect_value_error(fn, label):
        try:
            fn()
        except ValueError:
            return
        except Exception as exc:  # noqa: BLE001
            failures.append("%s（抛 %s 而非 ValueError）" % (label, type(exc).__name__))
            return
        failures.append(label)

    bad_color = dict(data)
    bad_color["snake_color"] = "red;}</style><script>alert(1)</script>"
    bad_day = {"calendar": {"weeks": [[1, 2, 3]]}, "generated_at": "x", "timezone": "UTC",
               "snake_color": "#3ddc84"}
    _expect_value_error(lambda: S.render(data, "bogus"), "非法主题应抛 ValueError")
    _expect_value_error(lambda: S.render({}, "light"), "缺必填键应抛 ValueError")
    _expect_value_error(lambda: S.render(bad_color, "light"), "snake_color 注入应抛 ValueError")
    _expect_value_error(lambda: S.render(bad_day, "light"), "day 非 dict 应抛 ValueError")
    _expect_value_error(lambda: S.render(
        {**data, "calendar": {"weeks": [[]] * 54}}, "light"), "weeks>53 应抛 ValueError")
    _expect_value_error(lambda: build_mod.pick_snake_color("bad;color"), "build --color 非法应抛 ValueError")
    _old_env = os.environ.get("SNAKE_COLOR")
    try:
        os.environ["SNAKE_COLOR"] = "bad;color"
        _expect_value_error(lambda: build_mod.pick_snake_color(), "build 环境色非法应抛 ValueError")
    finally:
        if _old_env is None:
            os.environ.pop("SNAKE_COLOR", None)
        else:
            os.environ["SNAKE_COLOR"] = _old_env

    # 模型/权重一致性（胜者路径 vs 权重 enabled/activation/bytes）
    wpath = bean_model.WEIGHTS_PATH
    if not os.path.exists(wpath):
        failures.append("模型权重缺失: %s" % wpath)
    else:
        size = os.path.getsize(wpath)
        with open(wpath, encoding="utf-8") as fh:
            weights = json.load(fh)
        if size >= 20 * 1024:
            failures.append("权重体积 %d ≥20KB" % size)
        if weights.get("bytes") != size:
            failures.append("权重 bytes 元数据 %s ≠ 文件大小 %d" % (weights.get("bytes"), size))
        if weights.get("version") != 1 or weights.get("activation") != "mlp_residual":
            failures.append("权重 version/activation 不符")
        if weights.get("input_dim") != len(G.FEATURE_NAMES) \
                or weights.get("features") != G.FEATURE_NAMES:
            failures.append("权重维度/features 与 game_lite 不符")
        winner = (weights.get("gate") or {}).get("winner")
        if G.MODEL_PATH == "mlp":
            if not weights.get("enabled") or winner != "mlp":
                failures.append("MODEL_PATH=mlp 但权重未启用/胜者不符")
        elif G.MODEL_PATH == "analytic":
            if weights.get("enabled") or winner != "analytic":
                failures.append("MODEL_PATH=analytic 但权重状态/胜者不符（应留档禁用）")
        else:
            failures.append("未知 MODEL_PATH=%r" % G.MODEL_PATH)
        feats = G.bean_features(3.7, 1)
        p1 = bean_model.predict(feats, weights)
        p2 = bean_model.predict(feats, weights)
        if p1 is None or p1 != p2 or not all(math.isfinite(v) for v in p1):
            failures.append("模型推理不确定/非有限")
        # 开关真实性：开/关位姿须有差异（胜者路径确实在起作用）
        was = G.BEAN_MODEL_ENABLED
        try:
            G.BEAN_MODEL_ENABLED = True
            on = G.bean_state(5.3, 1)
            G.BEAN_MODEL_ENABLED = False
            off = G.bean_state(5.3, 1)
            if on == off:
                failures.append("开/关位姿相同：开关未生效或路径无作用")
        finally:
            G.BEAN_MODEL_ENABLED = was
        notes.append("权重 %d bytes enabled=%s MODEL_PATH=%s winner=%s"
                     % (size, weights.get("enabled"), G.MODEL_PATH, winner))
    return failures, notes


# ---------------------------------------------------------------- 变异模式
def _mutate_translate_y(svg, names, dy):
    out = svg
    for name in names:
        start, end = _kf_block_span(out, name)
        block = out[start:end]

        def repl(m):
            return "translate(%spx,%.1fpx)" % (m.group(1), float(m.group(2)) + dy)

        block2 = re.sub(r"translate\((-?[\d.]+)px,(-?[\d.]+)px\)", repl, block)
        out = out[:start] + block2 + out[end:]
    return out


def _run_mutations(data):
    ok = True
    clean_svgs = {}

    def report(label, failures):
        nonlocal ok
        detected = bool(failures)
        print("MUTATION %-16s %s (%d failures)" % (label, "DETECTED" if detected else "MISSED",
                                                  len(failures)))
        if failures:
            print("  first: %s" % failures[0][:140])
        if not detected:
            ok = False

    clean_failures, _ = run_checks(data)
    print("MUTATION %-16s %s (%d failures)" % ("clean", "PASS" if not clean_failures else "FAIL",
                                              len(clean_failures)))
    if clean_failures:
        ok = False
        return ok
    clean_svgs["light"] = S.render(data, "light")
    mut_y = _mutate_translate_y(clean_svgs["light"], ["bean0", "bean1", "bean2", "bean3"], 40.0)
    f, _ = run_checks(data, svg_override=mut_y, compare_themes=False)
    report("bean-y+40", f)
    mut_c = _mutate_translate_y(clean_svgs["light"], ["crown0", "crown1", "crown2", "crown3"], -24.0)
    f, _ = run_checks(data, svg_override=mut_c, compare_themes=False)
    report("crown-y-24", f)
    orig_deaths = dict(G.DEATH_TIMES)
    try:
        G.DEATH_TIMES[2] = 15.0
        mut_d = S.render(data, "light")
    finally:
        G.DEATH_TIMES.clear()
        G.DEATH_TIMES.update(orig_deaths)
    f, _ = run_checks(data, svg_override=mut_d, compare_themes=False)
    report("death_pct错位", f)
    mut_dead = clean_svgs["light"]
    for nm in ("deadop3", "deadop2"):
        a, b = _kf_block_span(mut_dead, nm)
        mut_dead = mut_dead[:a] + mut_dead[b:]
    f, _ = run_checks(data, svg_override=mut_dead, compare_themes=False)
    report("deadop块缺失", f)
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description="场景自检门禁（模型层+烘焙层）")
    ap.add_argument("--mutations", action="store_true", help="常驻变异验收模式")
    args = ap.parse_args(argv)
    data, source = _load_data()
    print("check_scene: 数据源=%s" % source)
    if args.mutations:
        ok = _run_mutations(data)
        print("MUTATIONS:", "PASS" if ok else "FAIL")
        return 0 if ok else 1
    failures, notes = run_checks(data)
    for line in notes:
        print("  " + line)
    if failures:
        print("FAIL (%d):" % len(failures))
        for line in failures:
            print("  - " + line)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())