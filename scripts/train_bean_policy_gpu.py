#!/usr/bin/env python3
"""GPU 加速训练豆子鬼抓人策略（RTX 5070 / torch cu128）。

与 CPU 版 train_bean_policy.py 的区别：
  1) 用 torch 做前向/反向（GPU 并行 batch），不再是纯 Python 逐样本循环；
  2) 大数据采集（更多种子、更多局数）用 bean_arena 的纯 Python 引擎（CPU）——
     但训练本身（矩阵乘法）全在 GPU；
  3) 目标：解决「逃跑者主动靠近鬼」，同时保持鬼胜率 40~65%。

数据源策略（可切换）：
  --expert lookahead : 前瞻搜索专家（方向永远远离，主动靠近 ~3%）
  --expert heuristic : 原手写专家（主动靠近 ~20%，但平衡更好）
  --expert mix       : 混合（按豆子 id 分配）
  --init muse        : 用 muse seed6 权重热启动（平衡好）
  --init current     : 用当前权重热启动（不靠近但鬼太弱）

用法：
  .venv\\Scripts\\python.exe scripts/train_bean_policy_gpu.py --expert mix --epochs 200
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

import torch

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def pairs_to_tensors(pairs):
    """pairs = [(feat, (sx,sy,dash), weight)] → GPU tensors."""
    x = torch.tensor([p[0] for p in pairs], dtype=torch.float32, device=DEVICE)
    y = torch.tensor([p[1] for p in pairs], dtype=torch.float32, device=DEVICE)
    w = torch.tensor([p[2] for p in pairs], dtype=torch.float32, device=DEVICE)
    return x, y, w


def load_init(init_name):
    if init_name == "muse":
        d = json.load(open(os.path.join(HERE, "..", ".exp-muse", "out", "lot_e28_s6.json"),
                           encoding="utf-8"))
    else:
        d = json.load(open(os.path.join(HERE, "bean_policy_weights.json"), encoding="utf-8"))
    W1 = torch.tensor(d["W1"], dtype=torch.float32, device=DEVICE)
    b1 = torch.tensor(d["b1"], dtype=torch.float32, device=DEVICE)
    W2 = torch.tensor(d["W2"], dtype=torch.float32, device=DEVICE)
    b2 = torch.tensor(d["b2"], dtype=torch.float32, device=DEVICE)
    return [W1, b1, W2, b2]


def forward(params, x):
    W1, b1, W2, b2 = params
    h = torch.tanh(x @ W1.T + b1)
    sx, sy = torch.tanh(h @ W2[0] + b2[0]), torch.tanh(h @ W2[1] + b2[1])
    dash = torch.sigmoid(h @ W2[2] + b2[2])
    return torch.stack([sx, sy, dash], dim=-1)


def train(params, pairs, epochs, lr, batch_size, toward_penalty):
    """GPU 监督训练 + 可选的「朝鬼惩罚」。

    toward_penalty>0 时，对逃跑者样本额外惩罚「朝鬼动作」：
        loss += λ * max(0, -(action · away_direction) - margin)²
    away_direction 由特征 8/9 (tdx,tdy) 归一化得到（逃跑者=远离鬼方向）。
    """
    x, y, w = pairs_to_tensors(pairs)
    # 逃跑者特征 18 = -1（b.is_hunter ? 1 : -1）
    runner_all = (x[:, 18] < 0)

    n = x.shape[0]
    gen = torch.Generator(device=DEVICE)
    gen.manual_seed(42)
    for ep in range(epochs):
        perm = torch.randperm(n, generator=gen, device=DEVICE)
        total = 0.0
        for start in range(0, n, batch_size):
            idx = perm[start:start + batch_size]
            xb, yb, wb = x[idx], y[idx], w[idx]
            pred = forward(params, xb)
            diff = pred - yb
            loss = (wb[:, None] * diff.pow(2)).mean()

            if toward_penalty > 0:
                r = runner_all[idx]
                if r.any():
                    act = pred[r, :2]
                    aw = torch.stack([xb[r, 8], xb[r, 9]], dim=-1)
                    anorm = aw.norm(dim=-1, keepdim=True).clamp(min=1e-6)
                    aw = aw / anorm
                    cos = (act * aw).sum(-1)     # <0 = 朝鬼
                    bad = torch.relu(-cos - 0.1)  # 只罚明显朝鬼
                    loss = loss + toward_penalty * bad.pow(2).mean()

            grads = torch.autograd.grad(loss, params, retain_graph=False)
            with torch.no_grad():
                for p, g in zip(params, grads):
                    p -= lr * g
            total += loss.item()
        if (ep + 1) % 20 == 0:
            print("  epoch %d/%d loss=%.4f" % (ep + 1, epochs, total / max(1, n // batch_size)), flush=True)
    return params


def _expert(t, b, beans, items, rng, mode):
    """自包含专家：根据 mode 选策略。"""
    if mode == "lookahead":
        if b["is_hunter"]:
            return A.heuristic_policy(t, b, beans, items, rng)
        return A.lookahead_runner_action(b, beans, items, horizon=0.30, n_dirs=12)
    if mode == "muse_hunter":
        if b["is_hunter"]:
            return A.lookahead_hunter_action(b, beans, items)
        return A.lookahead_runner_action(b, beans, items, horizon=0.30, n_dirs=12)
    if mode == "mix":
        # 一半豆用前瞻（不靠近），一半用启发式（可被抓）→ 戏剧性
        if b["is_hunter"] or b["i"] % 2 == 1:
            return A.heuristic_policy(t, b, beans, items, rng)
        return A.lookahead_runner_action(b, beans, items, horizon=0.30, n_dirs=12)
    return A.heuristic_policy(t, b, beans, items, rng)


def collect_gpu_pairs(expert, seeds=range(1, 60)):
    """自包含数据采集：专家对局 + 危险态增强。GPU 只负责训练矩阵。"""
    pairs = []
    for seed in seeds:
        rng = random.Random(seed)
        hunter_idx = seed % len(A.BEANS)
        slots = [(10.0, 3.0), (26.0, 1.0), (34.0, 5.0), (42.0, 2.5)]
        rng.shuffle(slots)
        beans = []
        for i in range(len(A.BEANS)):
            sx, sy = slots[i]
            is_h = i == hunter_idx
            beans.append({
                "i": i, "x": sx, "y": sy, "vx": 0.0, "vy": 0.0, "angle": 0.0,
                "alive": True, "is_hunter": is_h,
                "stamina": 1.0 if is_h else 0.0, "energy": 1.0,
                "boost_t": 0.0, "shield_t": 0.0, "stun_t": 0.0, "invuln_t": 0.0,
                "slow_t": 0.0, "ghost_t": 0.0,
            })
        items = []
        t = 0.0
        next_spawn = A.ITEM_SPAWN_MIN
        while t <= 26.0:
            if t >= next_spawn and len([it for it in items if it["active"]]) < A.MAX_ACTIVE_ITEMS:
                items.append({
                    "kind": rng.choices(A.ITEM_KINDS, weights=A.ITEM_WEIGHTS)[0],
                    "x": rng.uniform(4.0, A.COLS - 5.0),
                    "y": rng.uniform(0.6, A.ROWS - 1.6),
                    "spawn_t": t, "despawn_t": t + 11.0, "active": True,
                })
                next_spawn = t + rng.uniform(*A.ITEM_SPAWN_GAP)
            for it in items:
                if it["active"] and t >= it["despawn_t"]:
                    it["active"] = False

            for b in beans:
                if not b["alive"]:
                    continue
                for k in ("boost_t", "shield_t", "stun_t", "invuln_t", "slow_t", "ghost_t"):
                    b[k] = max(0.0, b[k] - A.DT)
                feat = A.compute_features(t, b, beans, items)
                sx, sy, dash = _expert(t, b, beans, items, rng, expert)
                d_h = min((A._dist(b["x"], b["y"], o["x"], o["y"])
                           for o in beans if o["alive"] and not b["is_hunter"]), default=99.0) \
                      if b["is_hunter"] else A._dist(
                          b["x"], b["y"],
                          next((o["x"] for o in beans if o["is_hunter"]), b["x"]),
                          next((o["y"] for o in beans if o["is_hunter"]), b["y"]))
                w = 3.0 if (not b["is_hunter"] and d_h < 4.0) else 1.5 if (not b["is_hunter"] and d_h < 7.0) else 1.0
                if rng.random() < 0.45:
                    pairs.append((feat, (sx, sy, dash), w))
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

    # 危险态增强：近距离随机状态问专家
    rng = random.Random(7)
    for _ in range(6000):
        hx = rng.uniform(A.MIN_X + 0.5, A.MAX_X - 0.5)
        hy = rng.uniform(A.MIN_Y + 0.5, A.MAX_Y - 0.5)
        ang = rng.uniform(0, 2 * math.pi)
        d = rng.uniform(0.5, 7.0)
        bx = A._clamp(hx + math.cos(ang) * d, A.MIN_X, A.MAX_X)
        by = A._clamp(hy + math.sin(ang) * d, A.MIN_Y, A.MAX_Y)
        beans = [
            {"i": 0, "x": hx, "y": hy, "vx": 0.0, "vy": 0.0, "angle": 0.0,
             "alive": True, "is_hunter": True, "stamina": rng.uniform(0.2, 1.0),
             "energy": 0.0, "boost_t": 0.0, "shield_t": 0.0, "stun_t": 0.0,
             "invuln_t": 0.0, "slow_t": 0.0, "ghost_t": 0.0},
            {"i": 1, "x": bx, "y": by, "vx": 0.0, "vy": 0.0, "angle": 0.0,
             "alive": True, "is_hunter": False, "stamina": 0.0,
             "energy": rng.uniform(0.0, 1.0), "boost_t": 0.0, "shield_t": 0.0,
             "stun_t": 0.0, "invuln_t": 0.0, "slow_t": 0.0, "ghost_t": 0.0},
        ]
        runner = beans[1]
        feat = A.compute_features(0.0, runner, beans, [])
        sx, sy, dash = _expert(0.0, runner, beans, [], None, expert)
        pairs.append((feat, (sx, sy, dash), 3.0 if d < 4.0 else 1.5))
    return pairs


def export(params, path, metrics):
    def r6(t):
        return round(float(t), 6)
    payload = {
        "model": "arena-policy-mlp-gpu",
        "version": 4,
        "input_dim": A.FEATURE_DIM,
        "hidden_dim": A.HIDDEN_DIM,
        "output_dim": A.ACTION_DIM,
        "W1": [[round(float(v), 6) for v in row] for row in params[0].detach().cpu().tolist()],
        "b1": [round(float(v), 6) for v in params[1].detach().cpu().tolist()],
        "W2": [[round(float(v), 6) for v in row] for row in params[2].detach().cpu().tolist()],
        "b2": [round(float(v), 6) for v in params[3].detach().cpu().tolist()],
        "metrics": metrics,
    }
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False)
        fh.write("\n")
    print("[gpu] exported", path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--expert", choices=["lookahead", "heuristic", "mix", "muse_hunter"], default="mix")
    ap.add_argument("--init", choices=["muse", "current", "random"], default="muse")
    ap.add_argument("--epochs", type=int, default=120)
    ap.add_argument("--lr", type=float, default=0.002)
    ap.add_argument("--batch", type=int, default=512)
    ap.add_argument("--toward-penalty", type=float, default=0.0)
    ap.add_argument("--seeds", type=int, default=50)
    ap.add_argument("--out", default=os.path.join(HERE, "bean_policy_weights_gpu.json"))
    args = ap.parse_args()

    print("[gpu] device:", DEVICE, torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")
    if args.init == "random":
        g = torch.Generator(device=DEVICE).manual_seed(6)
        params = [
            torch.randn(24, 24, device=DEVICE, generator=g) * 0.15,
            torch.zeros(24, device=DEVICE),
            torch.randn(3, 24, device=DEVICE, generator=g) * 0.15,
            torch.zeros(3, device=DEVICE),
        ]
    else:
        params = [p.detach().clone() for p in load_init(args.init)]
    params = [p.requires_grad_(True) for p in params]

    print("[gpu] collecting pairs (expert=%s, seeds=%d)..." % (args.expert, args.seeds))
    pairs = collect_gpu_pairs(args.expert, range(1, 1 + args.seeds))
    print("[gpu] pairs:", len(pairs))

    print("[gpu] training on GPU...")
    train(params, pairs, args.epochs, args.lr, args.batch, args.toward_penalty)

    # 评估（A/B 双集）
    def wdict():
        return {
            "W1": [[float(v) for v in row] for row in params[0].detach().cpu().tolist()],
            "b1": [float(v) for v in params[1].detach().cpu().tolist()],
            "W2": [[float(v) for v in row] for row in params[2].detach().cpu().tolist()],
            "b2": [float(v) for v in params[3].detach().cpu().tolist()],
        }
    w = wdict()
    rep_a = T.evaluate(w, seeds=range(200, 250))
    rep_b = T.evaluate(w, seeds=range(300, 350))
    print("[gpu] A:", rep_a)
    print("[gpu] B:", rep_b)
    export(params, args.out, {"A": rep_a, "B": rep_b})


if __name__ == "__main__":
    main()
