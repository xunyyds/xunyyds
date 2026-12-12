#!/usr/bin/env python3
"""精确诊断：逃跑者的「主动靠近」= 速度方向与「远离鬼」方向夹角 < 90°。

指标：
  toward_pct   —— 速度朝鬼（cos>0.3）的帧占比：真正的主动靠近
  wander_pct   —— 在鬼 6 格内但速度近似切向（|cos|<0.3）的帧占比：徘徊
  flee_pct     —— 速度远离（cos<-0.3）的帧占比：正常逃跑
  分距离段统计（<3 / 3~6 / 6~12 / >12 格）
"""
import json
import math
import sys

sys.path.insert(0, "scripts")
import bean_arena as A


def load_weights(path="scripts/bean_policy_weights.json"):
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    return {"W1": d["W1"], "b1": d["b1"], "W2": d["W2"], "b2": d["b2"]}


def diagnose(weights, seeds=range(30), label="model"):
    toward = wander = flee = total = 0
    seg = {"<3": [0, 0], "3-6": [0, 0], "6-12": [0, 0], ">12": [0, 0]}  # [toward, total]
    for s in seeds:
        sim = A.simulate_arena(seed=s, weights=weights)
        frames = sim["frames"]
        prev = {}
        for fr in frames:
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
                speed = math.hypot(vx, vy)
                if speed < 1e-6:
                    continue
                ax, ay = b["x"] - h["x"], b["y"] - h["y"]   # 从鬼指向豆子 = 远离方向
                d = math.hypot(ax, ay)
                if d < 1e-6:
                    continue
                cos = (vx * ax + vy * ay) / (speed * d)
                total += 1
                key = "<3" if d < 3 else "3-6" if d < 6 else "6-12" if d < 12 else ">12"
                seg[key][1] += 1
                if cos < -0.3:
                    toward += 1        # 与远离方向反向 = 朝鬼移动
                    seg[key][0] += 1
                elif cos > 0.3:
                    flee += 1          # 与远离方向同向 = 正常逃跑
                else:
                    wander += 1
    n = len(list(seeds))
    out = {
        "label": label,
        "toward_pct": round(100.0 * toward / max(1, total), 2),
        "wander_pct": round(100.0 * wander / max(1, total), 2),
        "flee_pct": round(100.0 * flee / max(1, total), 2),
        "samples": total,
        "toward_by_dist": {k: (round(100.0 * v[0] / v[1], 2) if v[1] else None) for k, v in seg.items()},
    }
    return out


def main():
    w = load_weights()
    print(json.dumps(diagnose(w, label="trained-mlp"), ensure_ascii=False, indent=2))
    print("\n--- 对照：专家策略 ---")
    print(json.dumps(diagnose(None, label="expert-heuristic"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
