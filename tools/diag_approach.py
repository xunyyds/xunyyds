#!/usr/bin/env python3
"""诊断：逃跑者是否主动靠近抓人者（自杀行为）。

指标：
  danger3   —— 逃跑者与鬼距离 < 3 格的帧占比（危险接近）
  approach  —— 距离缩短且当前距离 < 5 格的帧占比（主动靠近）
  minDist   —— 每局最小距离的均值
  avgDist   —— 平均距离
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
    danger = approach = total = 0
    mins, avgs = [], []
    for s in seeds:
        sim = A.simulate_arena(seed=s, weights=weights)
        frames = sim["frames"]
        per_min = 1e9
        per_sum = 0.0
        per_n = 0
        prev = {}   # bean_idx -> prev distance to hunter
        for fr in frames:
            h = next((b for b in fr["beans"] if b["is_hunter"]), None)
            if h is None:
                continue
            for b in fr["beans"]:
                if b["is_hunter"] or not b["alive"]:
                    continue
                d = math.hypot(b["x"] - h["x"], b["y"] - h["y"])
                total += 1
                per_n += 1
                per_sum += d
                per_min = min(per_min, d)
                if d < 3.0:
                    danger += 1
                p = prev.get(b["i"])
                if p is not None and d < p and d < 5.0:
                    approach += 1
                prev[b["i"]] = d
        mins.append(per_min if per_min < 1e9 else 0)
        avgs.append(per_sum / max(1, per_n))
    n = len(list(seeds))
    return {
        "label": label,
        "danger3_pct": round(100.0 * danger / max(1, total), 2),
        "approach_pct": round(100.0 * approach / max(1, total), 2),
        "min_dist_avg": round(sum(mins) / n, 2),
        "avg_dist": round(sum(avgs) / n, 2),
        "frames": total,
    }


def main():
    w = load_weights()
    print(json.dumps(diagnose(w, label="trained-mlp"), ensure_ascii=False, indent=2))
    print("\n--- 对照：专家策略（无模型）---")
    print(json.dumps(diagnose(None, label="expert-heuristic"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
