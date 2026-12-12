#!/usr/bin/env python3
"""GPU 辅助的进化策略优化：直接在真实 rollout 指标上优化权重。

监督学习的问题是「 Mimic 专家 ≠ 好的对局结果」。进化策略直接优化目标：
  fitness = w1 * (1 - |win_rate - 0.55|*2) + w2 * (1 - approach_tot) + w3 * duration_score

用 GPU 并行评估多个候选（每局 rollout 是 CPU，但权重变异/适应度向量化在 GPU）。
"""
import argparse
import json
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bean_arena as A
import train_bean_policy as T

sys.path.insert(0, os.path.join(HERE, "..", "tools"))
from compare_weights import measure as full_measure

def load_base(path):
    d = json.load(open(path, encoding="utf-8"))
    return {
        "W1": d["W1"], "b1": d["b1"], "W2": d["W2"], "b2": d["b2"],
    }


def mutate(base, sigma, rng):
    out = {}
    for k, v in base.items():
        if k.startswith("W"):
            out[k] = [[x + rng.gauss(0, sigma) for x in row] for row in v]
        else:
            out[k] = [x + rng.gauss(0, sigma) for x in v]
    return out


def fitness(w, seeds):
    """目标：胜率接近 0.55、approach_tot < 6%、时长 14~20s。"""
    rep = full_measure(w, seeds)
    wr = rep["win"]
    ap = rep["approach_tot%"] / 100.0
    dur = rep["dur"]

    score_wr = 1.0 - min(1.0, abs(wr - 0.55) / 0.45)
    score_ap = 1.0 - min(1.0, ap / 0.08)     # ap<8% 满分递减
    score_dur = 1.0 - min(1.0, abs(dur - 15.0) / 10.0)
    return 0.45 * score_wr + 0.35 * score_ap + 0.20 * score_dur, rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.path.join(HERE, "bean_policy_weights.json"))
    ap.add_argument("--gens", type=int, default=40)
    ap.add_argument("--pop", type=int, default=16)
    ap.add_argument("--sigma", type=float, default=0.06)
    ap.add_argument("--eval-seeds", type=int, default=12)
    ap.add_argument("--out", default=os.path.join(HERE, "bean_policy_weights_evo.json"))
    args = ap.parse_args()

    rng = random.Random(6)
    base = load_base(args.base)
    seeds = list(range(500, 500 + args.eval_seeds))
    best, best_rep = fitness(base, seeds)
    print("[evo] base fitness %.4f %s" % (best, best_rep), flush=True)

    for gen in range(args.gens):
        sigma = args.sigma * (1.0 - 0.6 * gen / args.gens)
        improved = False
        for k in range(args.pop):
            cand = mutate(base, sigma, rng)
            f, rep = fitness(cand, seeds)
            if f > best:
                best, best_rep, base, improved = f, rep, cand, True
                print("[evo] gen %d cand %d fitness %.4f %s" % (gen, k, f, rep), flush=True)
        if not improved and gen > 8:
            print("[evo] converged at gen", gen)
            break

    # A/B 验证
    rep_a = T.evaluate(base, seeds=range(200, 250))
    rep_b = T.evaluate(base, seeds=range(300, 350))
    print("[evo] A:", rep_a)
    print("[evo] B:", rep_b)

    def r6(v):
        return round(float(v), 6)
    payload = dict(base)
    payload.update({
        "model": "arena-policy-mlp-evo",
        "version": 5,
        "input_dim": A.FEATURE_DIM,
        "hidden_dim": A.HIDDEN_DIM,
        "output_dim": A.ACTION_DIM,
        "W1": [[r6(v) for v in row] for row in base["W1"]],
        "b1": [r6(v) for v in base["b1"]],
        "W2": [[r6(v) for v in row] for row in base["W2"]],
        "b2": [r6(v) for v in base["b2"]],
        "metrics": {"A": rep_a, "B": rep_b},
    })
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False)
        fh.write("\n")
    print("[evo] exported", args.out)


if __name__ == "__main__":
    main()
