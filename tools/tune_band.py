#!/usr/bin/env python3
"""对比策略族：绕圈 vs 距离保持（safe-dist band）。

距离保持策略：
  d < safe*0.7  → 纯远离（全力逃）
  safe*0.7~safe → 远离 + 少量切向（缓冲）
  d > safe      → 切向游走（不主动靠近，等鬼来）
"""
import math
import sys

sys.path.insert(0, "scripts")
import bean_arena as A


def make_band_policy(safe=6.0, k_turn=0.55, wall_k=1.0):
    def policy(t, b, beans, items, rng=None):
        hunter = next((x for x in beans if x["is_hunter"]), beans[0])
        if b["is_hunter"]:
            # 复用原鬼策略
            runners = [o for o in beans if o["alive"] and not o["is_hunter"]]
            if not runners:
                return 0.0, 0.0, 0.0
            tgt = min(runners, key=lambda o: A._dist(b["x"], b["y"], o["x"], o["y"]))
            lead = 0.35
            tx_ = tgt["x"] + tgt["vx"] * lead
            ty_ = tgt["y"] + tgt["vy"] * lead
            ddx, ddy = tx_ - b["x"], ty_ - b["y"]
            dd = math.hypot(ddx, ddy) + 1e-6
            sx, sy = ddx / dd, ddy / dd
            for it in items:
                if it["active"] and it["kind"] == "trap":
                    td = A._dist(b["x"], b["y"], it["x"], it["y"])
                    if td < 2.2:
                        sx += (b["x"] - it["x"]) / (td + 0.2) * 1.4
                        sy += (b["y"] - it["y"]) / (td + 0.2) * 1.4
            for it in items:
                if it["active"] and it["kind"] == "boost":
                    bd = A._dist(b["x"], b["y"], it["x"], it["y"])
                    if bd < 5.5 and bd < dd * 0.7:
                        sx += (it["x"] - b["x"]) / (bd + 0.2) * 0.8
                        sy += (it["y"] - b["y"]) / (bd + 0.2) * 0.8
            n = math.hypot(sx, sy) + 1e-6
            dash = 1.0 if (dd < 6.5 and b["stamina"] > 0.32) else 0.0
            return sx / n, sy / n, dash

        dx = b["x"] - hunter["x"]
        dy = b["y"] - hunter["y"]
        d = math.hypot(dx, dy) + 1e-6
        ux, uy = dx / d, dy / d            # 远离单位向量
        tx, ty = -uy, ux                   # 切向
        if (b["x"] - A.COLS * 0.5) * (b["y"] - A.ROWS * 0.5) < 0:
            tx, ty = -tx, -ty

        if d < safe * 0.7:
            # 危险区：纯远离 + 一点点切向（避免直线被追）
            sx, sy = ux + tx * 0.18, uy + ty * 0.18
        elif d < safe:
            # 缓冲带：远离权重线性下降，切向上升
            u = (d - safe * 0.7) / (safe * 0.3)
            sx = ux * (1.0 - u) + tx * k_turn * u
            sy = uy * (1.0 - u) + ty * k_turn * u
        else:
            # 安全区：切向游走，不靠近
            sx, sy = tx * 0.85, ty * 0.85

        # 贴墙滑行（远离鬼一侧）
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
            if idist < 8.0 and it_h > max(3.0, d * 1.05):
                sx += (it["x"] - b["x"]) / (idist + 0.2) * 0.85
                sy += (it["y"] - b["y"]) / (idist + 0.2) * 0.85

        if rng is not None:
            sx += rng.uniform(-0.10, 0.10)
            sy += rng.uniform(-0.10, 0.10)

        n = math.hypot(sx, sy) + 1e-6
        dash = 1.0 if (d < 6.0 and b["energy"] > 0.25) else 0.0
        return sx / n, sy / n, dash

    return policy


def metrics(seeds=range(16)):
    toward_far = far_total = 0
    wins = 0
    durs = []
    caps = []
    for s in seeds:
        sim = A.simulate_arena(seed=s, weights=None)
        if sim["winner"] == "hunter":
            wins += 1
        durs.append(sim["duration"])
        caps.append(sim["beans"][sim["hunter_idx"]]["captures"])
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
                if d > 5.0:
                    far_total += 1
                    if cos < -0.3:
                        toward_far += 1
    n = len(list(seeds))
    return (100.0 * toward_far / max(1, far_total),
            100.0 * wins / n, sum(durs) / n, sum(caps) / n)


def main():
    orig = A.heuristic_policy
    print("%-28s %10s %7s %7s %7s" % ("safe/turn/wall/hs/rs", "far_toward%", "win%", "dur", "caps"))
    try:
        for safe in (5.0, 6.0, 7.5):
            for turn in (0.45, 0.65):
                for hs, rs in ((6.4, 7.0), (6.2, 7.2)):
                    A.heuristic_policy = make_band_policy(safe=safe, k_turn=turn)
                    A.HUNTER_SPEED, A.RUNNER_SPEED = hs, rs
                    tf, win, dur, cap = metrics()
                    flag = "  <<<" if (tf < 10 and 40 <= win <= 65 and 12 <= dur <= 20) else ""
                    print("%-28s %9.1f%% %6.0f%% %6.1fs %6.2f%s"
                          % ("%.1f/%.2f/1.0/%.1f/%.1f" % (safe, turn, hs, rs), tf, win, dur, cap, flag))
    finally:
        A.heuristic_policy = orig


if __name__ == "__main__":
    main()
