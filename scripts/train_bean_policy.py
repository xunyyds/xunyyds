#!/usr/bin/env python3
"""离线训练 2D 豆子鬼抓人策略网络（24 → 24(tanh) → 3），纯标准库可跑。

流程：
  1) 用 2D 专家策略跑多局对局采样 (24 维特征 → 3 维动作)；
  2) 用 Adam 优化器训练轻量级 MLP；
  3) 在独立测试种子集上跑闭环 rollout，验证胜负平衡与无异常行为；
  4) 导出 scripts/bean_policy_weights.json，供 web/make_page.py 与 scene_v3.py 共用。

用法：
  python scripts/train_bean_policy.py
  python scripts/train_bean_policy.py --eval-only
"""

import argparse
import json
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bean_arena as A  # noqa: E402


def collect_expert_dataset(seeds):
    pairs = []
    for seed in seeds:
        rng = random.Random(seed)
        hunter_idx = seed % len(A.BEANS)
        base_slots = [(10.0, 3.0), (26.0, 1.0), (34.0, 5.0), (42.0, 2.5)]
        rng.shuffle(base_slots)
        beans = []
        for i in range(len(A.BEANS)):
            sx, sy = base_slots[i]
            is_h = i == hunter_idx
            beans.append({
                "i": i, "x": sx, "y": sy, "vx": 0.0, "vy": 0.0, "angle": 0.0,
                "alive": True, "is_hunter": is_h,
                "stamina": 1.0 if is_h else 0.0, "energy": 1.0,
                "boost_t": 0.0, "shield_t": 0.0, "stun_t": 0.0, "invuln_t": 0.0,
            })
        items = []
        t = 0.0
        next_spawn = 1.6
        while t <= 26.0:
            if t >= next_spawn and len([it for it in items if it["active"]]) < 3:
                items.append({
                    "kind": rng.choices(A.ITEM_KINDS, weights=A.ITEM_WEIGHTS)[0],
                    "x": rng.uniform(4.0, A.COLS - 5.0),
                    "y": rng.uniform(0.6, A.ROWS - 1.6),
                    "spawn_t": t, "despawn_t": t + 11.0, "active": True,
                })
                next_spawn = t + rng.uniform(2.5, 4.0)
            for it in items:
                if it["active"] and t >= it["despawn_t"]:
                    it["active"] = False

            for b in beans:
                if not b["alive"]:
                    continue
                b["boost_t"] = max(0.0, b["boost_t"] - A.DT)
                b["shield_t"] = max(0.0, b["shield_t"] - A.DT)
                b["stun_t"] = max(0.0, b["stun_t"] - A.DT)
                b["invuln_t"] = max(0.0, b["invuln_t"] - A.DT)
                feat = A.compute_features(t, b, beans, items)
                sx, sy, dash = A.heuristic_policy(t, b, beans, items, rng)
                if rng.random() < 0.45:
                    pairs.append((feat, (sx, sy, dash)))
                spd = (A.HUNTER_SPEED if b["is_hunter"] else A.RUNNER_SPEED) * (1.2 if dash > 0.5 else 1.0)
                b["vx"] += (sx * spd - b["vx"]) * min(1.0, 9.0 * A.DT)
                b["vy"] += (sy * spd - b["vy"]) * min(1.0, 9.0 * A.DT)
                b["x"] = A._clamp(b["x"] + b["vx"] * A.DT, A.MIN_X, A.MAX_X)
                b["y"] = A._clamp(b["y"] + b["vy"] * A.DT, A.MIN_Y, A.MAX_Y)
                if b["is_hunter"]:
                    b["stamina"] = max(0.0, b["stamina"] - A.STAMINA_DRAIN * A.DT)

            hunter = beans[hunter_idx]
            for b in beans:
                if not b["is_hunter"] and b["alive"] and A._dist(hunter["x"], hunter["y"], b["x"], b["y"]) <= A.CATCH_RADIUS:
                    b["alive"] = False
                    hunter["stamina"] = min(1.0, hunter["stamina"] + A.STAMINA_CATCH_GAIN)
            if hunter["stamina"] <= 0 or all(not o["alive"] for o in beans if not o["is_hunter"]):
                break
            t += A.DT
    return pairs


def train_mlp(pairs, epochs=28, lr=0.004, seed=6):
    rng = random.Random(seed)
    inp, hid, out = A.FEATURE_DIM, A.HIDDEN_DIM, A.ACTION_DIM
    s1 = math.sqrt(2.0 / (inp + hid))
    s2 = math.sqrt(2.0 / (hid + out))
    W1 = [[rng.gauss(0.0, s1) for _ in range(inp)] for _ in range(hid)]
    b1 = [0.0] * hid
    W2 = [[rng.gauss(0.0, s2) for _ in range(hid)] for _ in range(out)]
    b2 = [0.0] * out

    mW1 = [[0.0] * inp for _ in range(hid)]
    vW1 = [[0.0] * inp for _ in range(hid)]
    mb1 = [0.0] * hid
    vb1 = [0.0] * hid
    mW2 = [[0.0] * hid for _ in range(out)]
    vW2 = [[0.0] * hid for _ in range(out)]
    mb2 = [0.0] * out
    vb2 = [0.0] * out

    step = 0
    order = list(range(len(pairs)))
    bs = 64
    last_loss = 0.0

    for ep in range(epochs):
        rng.shuffle(order)
        total_loss = 0.0
        for start in range(0, len(order), bs):
            batch = order[start:start + bs]
            n = len(batch)
            gW1 = [[0.0] * inp for _ in range(hid)]
            gb1 = [0.0] * hid
            gW2 = [[0.0] * hid for _ in range(out)]
            gb2 = [0.0] * out

            for idx in batch:
                x, (tx, ty, td) = pairs[idx]
                h = [math.tanh(sum(x[i] * W1[j][i] for i in range(inp)) + b1[j]) for j in range(hid)]
                r = [sum(h[j] * W2[o][j] for j in range(hid)) + b2[o] for o in range(out)]
                px = math.tanh(r[0])
                py = math.tanh(r[1])
                pd = 1.0 / (1.0 + math.exp(-A._clamp(r[2], -12.0, 12.0)))

                ex, ey, ed = px - tx, py - ty, pd - td
                total_loss += 0.5 * (ex * ex + ey * ey + ed * ed)

                dr = [
                    ex * (1.0 - px * px),
                    ey * (1.0 - py * py),
                    ed * pd * (1.0 - pd),
                ]
                for o in range(out):
                    gb2[o] += dr[o]
                    for j in range(hid):
                        gW2[o][j] += dr[o] * h[j]
                for j in range(hid):
                    dh = sum(dr[o] * W2[o][j] for o in range(out)) * (1.0 - h[j] * h[j])
                    gb1[j] += dh
                    for i in range(inp):
                        gW1[j][i] += dh * x[i]

            step += 1
            bc1 = 1.0 - 0.9 ** step
            bc2 = 1.0 - 0.999 ** step
            for j in range(hid):
                mb1[j] = 0.9 * mb1[j] + 0.1 * (gb1[j] / n)
                vb1[j] = 0.999 * vb1[j] + 0.001 * ((gb1[j] / n) ** 2)
                b1[j] -= lr * (mb1[j] / bc1) / (math.sqrt(vb1[j] / bc2) + 1e-8)
                for i in range(inp):
                    g = gW1[j][i] / n
                    mW1[j][i] = 0.9 * mW1[j][i] + 0.1 * g
                    vW1[j][i] = 0.999 * vW1[j][i] + 0.001 * g * g
                    W1[j][i] -= lr * (mW1[j][i] / bc1) / (math.sqrt(vW1[j][i] / bc2) + 1e-8)
            for o in range(out):
                mb2[o] = 0.9 * mb2[o] + 0.1 * (gb2[o] / n)
                vb2[o] = 0.999 * vb2[o] + 0.001 * ((gb2[o] / n) ** 2)
                b2[o] -= lr * (mb2[o] / bc1) / (math.sqrt(vb2[o] / bc2) + 1e-8)
                for j in range(hid):
                    g = gW2[o][j] / n
                    mW2[o][j] = 0.9 * mW2[o][j] + 0.1 * g
                    vW2[o][j] = 0.999 * vW2[o][j] + 0.001 * g * g
                    W2[o][j] -= lr * (mW2[o][j] / bc1) / (math.sqrt(vW2[o][j] / bc2) + 1e-8)

        last_loss = total_loss / max(1, len(pairs))
    return {"W1": W1, "b1": b1, "W2": W2, "b2": b2}, last_loss


def evaluate(weights, seeds=range(100, 120)):
    hunter_wins = 0
    durations = []
    captures = []
    for s in seeds:
        sim = A.simulate_arena(seed=s, weights=weights)
        if sim["winner"] == "hunter":
            hunter_wins += 1
        durations.append(sim["duration"])
        captures.append(sum(1 for b in sim["beans"] if not b["is_hunter"] and not b["alive"]))
    n = len(list(seeds))
    return {
        "episodes": n,
        "hunter_win_rate": round(hunter_wins / max(1, n), 3),
        "avg_duration": round(sum(durations) / max(1, n), 2),
        "avg_captures": round(sum(captures) / max(1, n), 2),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "bean_policy_weights.json"))
    ap.add_argument("--eval-only", action="store_true")
    args = ap.parse_args()

    if args.eval_only:
        with open(args.out, encoding="utf-8") as fh:
            data = json.load(fh)
        rep = evaluate({"W1": data["W1"], "b1": data["b1"], "W2": data["W2"], "b2": data["b2"]})
        print("[eval]", rep)
        return 0

    print("[train] 采集 2D 鬼抓人专家样本...")
    pairs = collect_expert_dataset(range(1, 26))
    print("[train] 样本数:", len(pairs), "开始训练 [24 -> 24 -> 3]...")
    weights, loss = train_mlp(pairs)
    rep = evaluate(weights)
    print("[train] final loss=%.4f eval=%s" % (loss, rep))

    def r6(v):
        return round(float(v), 6)

    payload = {
        "model": "arena-policy-mlp",
        "version": 2,
        "input_dim": A.FEATURE_DIM,
        "hidden_dim": A.HIDDEN_DIM,
        "output_dim": A.ACTION_DIM,
        "W1": [[r6(v) for v in row] for row in weights["W1"]],
        "b1": [r6(v) for v in weights["b1"]],
        "W2": [[r6(v) for v in row] for row in weights["W2"]],
        "b2": [r6(v) for v in weights["b2"]],
        "metrics": rep,
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False)
        fh.write("\n")
    print("[train] 已写入", args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
