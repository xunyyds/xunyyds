#!/usr/bin/env python3
"""诊断：当前模型是否贴墙/单向移动。

指标：
  wall_hug%  —— 豆子距边界 <2 格的帧占比
  dir_lock%  —— 连续 20 帧速度方向夹角 <15° 的占比（单向锁死）
  speed_var  —— 速度方向变化率
"""
import json
import math
import sys
from collections import defaultdict

sys.path.insert(0, "scripts")
import bean_arena as A


def diagnose(w, seeds=range(20)):
    wall = total = 0
    dir_lock = dir_total = 0
    speeds = []
    for s in seeds:
        sim = A.simulate_arena(seed=s, weights=w)
        frames = sim["frames"]
        hist = defaultdict(list)   # bean_i -> 最近方向列表
        for fr in frames:
            h = next((b for b in fr["beans"] if b["is_hunter"]), None)
            if h is None:
                continue
            for b in fr["beans"]:
                if b["is_hunter"] or not b["alive"]:
                    continue
                total += 1
                # 贴墙：距四边任一 <2 格
                edge = min(b["x"] - A.MIN_X, A.MAX_X - b["x"],
                           b["y"] - A.MIN_Y, A.MAX_Y - b["y"])
                if edge < 2.0:
                    wall += 1
                # 方向锁死：与 20 帧前的方向夹角
                hist[b["i"]].append((b["x"], b["y"]))
                if len(hist[b["i"]]) > 21:
                    hist[b["i"]].pop(0)
                if len(hist[b["i"]]) == 21:
                    x0, y0 = hist[b["i"]][0]
                    x1, y1 = hist[b["i"]][-1]
                    dx, dy = x1 - x0, y1 - y0
                    d = math.hypot(dx, dy)
                    if d > 1.0:
                        dir_total += 1
                        # 用当前位置/速度算方向变化（简化：位移方向 vs 到鬼方向）
                        ax, ay = b["x"] - h["x"], b["y"] - h["y"]
                        da = math.hypot(ax, ay)
                        if da > 1e-6:
                            cos = (dx * ax + dy * ay) / (d * da)
                            if cos > 0.94:   # 几乎同方向 = 一直远离（单向）
                                dir_lock += 1
    return {
        "wall_hug%": round(100.0 * wall / max(1, total), 2),
        "dir_lock%": round(100.0 * dir_lock / max(1, dir_total), 2),
        "frames": total,
    }


def main():
    d = json.load(open("scripts/bean_policy_weights.json", encoding="utf-8"))
    w = {"W1": d["W1"], "b1": d["b1"], "W2": d["W2"], "b2": d["b2"]}
    print("current model:", diagnose(w))
    print("expert (no model):", diagnose(None))


if __name__ == "__main__":
    main()
