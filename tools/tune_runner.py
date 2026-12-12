#!/usr/bin/env python3
"""扫描逃跑者策略参数：切向权重 / 近距离权重 / 边界滑行强度。

直接用 monkey-patch 替换 bean_arena.heuristic_policy 的逃跑者分支，
比较「朝鬼率」「近距离朝鬼率」「鬼胜率」「时长」。
"""
import json
import math
import random
import sys

sys.path.insert(0, "scripts")
import bean_arena as A


def make_runner_policy(w_near, w_far, wall_k, near_dist=5.0):
    """构造逃跑者策略（鬼分支复用原专家）。"""
    orig = A.heuristic_policy

    def policy(t, b, beans, items, rng=None):
        if b["is_hunter"]:
            return orig(t, b, beans, items, rng)
        hunter = next((x for x in beans if x["is_hunter"]), beans[0])
        dx = b["x"] - hunter["x"]
        dy = b["y"] - hunter["y"]
        d = math.hypot(dx, dy) + 1e-6
        sx, sy = dx / d, dy / d

        # 切向绕行：近距离用 w_near，远距离用 w_far
        w = w_near if d < near_dist else w_far
        tx, ty = -dy / d, dx / d
        if (b["x"] - A.COLS * 0.5) * (b["y"] - A.ROWS * 0.5) < 0:
            tx, ty = -tx, -ty
        sx += tx * w
        sy += ty * w

        # 贴墙滑行（朝远离鬼一侧，不推向鬼）
        margin = 2.0
        if b["x"] < A.MIN_X + margin:
            sx = max(sx, 0.25 * wall_k)
            sy += (1.0 if dy > 0 else -1.0) * wall_k
        elif b["x"] > A.MAX_X - margin:
            sx = min(sx, -0.25 * wall_k)
            sy += (1.0 if dy > 0 else -1.0) * wall_k
        if b["y"] < A.MIN_Y + margin:
            sy = max(sy, 0.25 * wall_k)
        elif b["y"] > A.MAX_Y - margin:
            sy = min(sy, -0.25 * wall_k)

        # 同伴排斥
        for o in beans:
            if o["i"] != b["i"] and o["alive"] and not o["is_hunter"]:
                od = A._dist(b["x"], b["y"], o["x"], o["y"])
                if 0.01 < od < 2.6:
                    sx += (b["x"] - o["x"]) / od * 0.7
                    sy += (b["y"] - o["y"]) / od * 0.7

        # 抢道具：只在明显更安全时
        good = [it for it in items if it["active"] and it["kind"] in ("boost", "shield")]
        if good:
            it = min(good, key=lambda o: A._dist(b["x"], b["y"], o["x"], o["y"]))
            idist = A._dist(b["x"], b["y"], it["x"], it["y"])
            it_h = A._dist(it["x"], it["y"], hunter["x"], hunter["y"])
            if idist < 8.0 and it_h > max(3.0, d * 0.95):
                sx += (it["x"] - b["x"]) / (idist + 0.2) * 0.85
                sy += (it["y"] - b["y"]) / (idist + 0.2) * 0.85

        if rng is not None:
            sx += rng.uniform(-0.12, 0.12)
            sy += rng.uniform(-0.12, 0.12)

        n = math.hypot(sx, sy) + 1e-6
        dash = 1.0 if (d < 6.0 and b["energy"] > 0.25) else 0.0
        return sx / n, sy / n, dash

    return policy


def metrics(seeds=range(20)):
    toward = near_toward = total = near_total = 0
    wins = 0
    durs = []
    for s in seeds:
        sim = A.simulate_arena(seed=s, weights=None)
        if sim["winner"] == "hunter":
            wins += 1
        durs.append(sim["duration"])
        prev = {}
        for fr in sim["frames"]:
            h = next((b for b in fr["beans"] if b["is_hunter"]), None)
            if h is None:
                continue
            for b in fr["beans"]:
                if b["is_hunter"] or not b["alive"]:
                    continue
                p = prev.get(b["i"])
                if p is None:
                    prev[b["i"]] = (b["x"], b["y"])
                    continue
                vx, vy = b["x"] - p[0], b["y"] - p[1]
                prev[b["i"]] = (b["x"], b["y"])
                sp = math.hypot(vx, vy)
                if sp < 1e-6:
                    continue
                ax, ay = b["x"] - h["x"], b["y"] - h["y"]
                d = math.hypot(ax, ay)
                if d < 1e-6:
                    continue
                cos = (vx * ax + vy * ay) / (sp * d)
                total += 1
                if d < 3:
                    near_total += 1
                    if cos < -0.3:
                        near_toward += 1
                if cos < -0.3:
                    toward += 1
    n = len(list(seeds))
    return {
        "toward": round(100.0 * toward / max(1, total), 1),
        "near_toward": round(100.0 * near_toward / max(1, near_total), 1),
        "win": round(100.0 * wins / n, 0),
        "dur": round(sum(durs) / n, 1),
    }


def main():
    orig = A.heuristic_policy
    print("%-22s %8s %12s %7s %7s" % ("w_near/w_far/wall", "toward%", "near_toward%", "win%", "dur"))
    for wn, wf, wk in [
        (0.00, 0.00, 1.0),   # 纯远离（当前）
        (0.30, 0.60, 1.0),
        (0.45, 0.60, 1.0),
        (0.60, 0.60, 1.0),   # 旧版（全程 0.6）
        (0.45, 0.75, 1.0),
        (0.30, 0.75, 0.6),
        (0.45, 0.60, 0.6),
        (0.60, 0.80, 1.0),
    ]:
        A.heuristic_policy = make_runner_policy(wn, wf, wk)
        m = metrics()
        print("%-22s %7.1f%% %11.1f%% %6.0f%% %6.1fs" % ("%.2f/%.2f/%.1f" % (wn, wf, wk),
                                                        m["toward"], m["near_toward"], m["win"], m["dur"]))
    A.heuristic_policy = orig


if __name__ == "__main__":
    main()
