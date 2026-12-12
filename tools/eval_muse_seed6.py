#!/usr/bin/env python3
"""独立评估 muse 推荐的 seed=6 权重（A/B 双种子集）。"""
import json
import sys

sys.path.insert(0, "scripts")
import bean_arena as A
import train_bean_policy as T


def evaluate_on(seeds, label):
    w = json.load(open(".exp-muse/out/lot_e28_s6.json", encoding="utf-8"))
    return T.evaluate(w, seeds=seeds)


def main():
    a = evaluate_on(range(200, 250), "A")
    b = evaluate_on(range(300, 350), "B")
    print("seed6  A集(200-249):", a)
    print("seed6  B集(300-349):", b)
    # 对照当前上线权重
    cur = json.load(open("scripts/bean_policy_weights.json", encoding="utf-8"))
    wcur = {"W1": cur["W1"], "b1": cur["b1"], "W2": cur["W2"], "b2": cur["b2"]}
    print("current A集:", T.evaluate(wcur, seeds=range(200, 250)))
    print("current B集:", T.evaluate(wcur, seeds=range(300, 350)))


if __name__ == "__main__":
    main()
