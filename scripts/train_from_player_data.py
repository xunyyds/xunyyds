#!/usr/bin/env python3
"""用真实玩家对局数据训练（GPU 行为克隆）。

输入 scripts/player_demo_data.json（30 局 17925 步的 (24维特征, 3维动作, 权重)）。
输出 scripts/bean_policy_weights.json（覆盖上线）。

关键点：
  - 从当前退化权重热启动会造成误导 → 从 muse seed6 平衡权重或随机初始化
  - 数据本身是"真实玩家"轨迹（贴墙 14%、朝鬼 20.8%），学到的是玩家行为
  - A/B 双集验证后再决定是否上线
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


def load_data(path):
    d = json.load(open(path, encoding="utf-8"))
    pairs = [(r["f"], r["a"], r["w"]) for r in d["records"]]
    return pairs, d["summary"]


def to_tensor(pairs):
    x = torch.tensor([p[0] for p in pairs], dtype=torch.float32, device=DEVICE)
    y = torch.tensor([p[1] for p in pairs], dtype=torch.float32, device=DEVICE)
    w = torch.tensor([p[2] for p in pairs], dtype=torch.float32, device=DEVICE)
    return x, y, w


def forward(params, x):
    W1, b1, W2, b2 = params
    h = torch.tanh(x @ W1.T + b1)
    return torch.stack([
        torch.tanh(h @ W2[0] + b2[0]),
        torch.tanh(h @ W2[1] + b2[1]),
        torch.sigmoid(h @ W2[2] + b2[2]),
    ], dim=-1)


def train(params, pairs, epochs, lr, batch):
    x, y, w = to_tensor(pairs)
    n = x.shape[0]
    gen = torch.Generator(device=DEVICE).manual_seed(42)
    for ep in range(epochs):
        perm = torch.randperm(n, generator=gen, device=DEVICE)
        total = 0.0
        for start in range(0, n, batch):
            idx = perm[start:start + batch]
            xb, yb, wb = x[idx], y[idx], w[idx]
            pred = forward(params, xb)
            loss = (wb[:, None] * (pred - yb).pow(2)).mean()
            grads = torch.autograd.grad(loss, params)
            with torch.no_grad():
                for p, g in zip(params, grads):
                    p -= lr * g
            total += loss.item()
        if (ep + 1) % 25 == 0:
            print("  epoch %d/%d loss=%.4f" % (ep + 1, epochs, total / max(1, n // batch)), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(HERE, "player_demo_data.json"))
    ap.add_argument("--init", choices=["muse", "random"], default="muse")
    ap.add_argument("--epochs", type=int, default=150)
    ap.add_argument("--lr", type=float, default=0.0015)
    ap.add_argument("--batch", type=int, default=512)
    ap.add_argument("--out", default=os.path.join(HERE, "bean_policy_weights.json"))
    args = ap.parse_args()

    print("[bc] device:", DEVICE, torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")
    pairs, summary = load_data(args.data)
    print("[bc] recorded games:", len(summary), "steps:", len(pairs))

    if args.init == "muse":
        base_path = os.path.join(HERE, "..", ".exp-muse", "out", "lot_e28_s6.json")
        d = json.load(open(base_path, encoding="utf-8"))
        params = [torch.tensor(d[k], dtype=torch.float32, device=DEVICE).requires_grad_(True)
                  for k in ("W1", "b1", "W2", "b2")]
    else:
        g = torch.Generator(device=DEVICE).manual_seed(6)
        params = [
            torch.randn(24, 24, device=DEVICE, generator=g).requires_grad_(True) * 0.12,
            torch.zeros(24, device=DEVICE, requires_grad=True),
            torch.randn(3, 24, device=DEVICE, generator=g).requires_grad_(True) * 0.12,
            torch.zeros(3, device=DEVICE, requires_grad=True),
        ]

    train(params, pairs, args.epochs, args.lr, args.batch)

    w = {k: p.detach().cpu().tolist() for k, p in zip(("W1", "b1", "W2", "b2"), params)}
    sys.path.insert(0, os.path.join(HERE, "..", "tools"))
    from compare_weights import measure
    rep_a = measure(w, range(200, 250))
    rep_b = measure(w, range(300, 350))
    print("[bc] A:", rep_a)
    print("[bc] B:", rep_b)
    from diag_degenerate import diagnose
    print("[bc] degenerate check:", diagnose(w, seeds=range(8)))

    def r6(v):
        return round(float(v), 6)
    payload = {
        "model": "arena-policy-mlp-player-bc",
        "version": 6,
        "input_dim": 24, "hidden_dim": 24, "output_dim": 3,
        "W1": [[r6(v) for v in row] for row in w["W1"]],
        "b1": [r6(v) for v in w["b1"]],
        "W2": [[r6(v) for v in row] for row in w["W2"]],
        "b2": [r6(v) for v in w["b2"]],
        "metrics": {"A": rep_a, "B": rep_b, "source": "30 recorded player games, 17925 steps"},
    }
    out = args.out
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False)
        fh.write("\n")
    print("[bc] exported", out)


if __name__ == "__main__":
    main()
