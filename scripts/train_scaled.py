#!/usr/bin/env python3
"""扩大模型容量实验：24→24→3 (675参数) vs 24→48→3 (1323参数)。

DeepSeek 的思路：模型容量是基础，GRPO 是放大器。
当前 675 参数在 A/B 集上稳定但提升有限（GRPO 12 轮只 +2%），
可能是容量瓶颈。本脚本：
  1) 用玩家数据 SFT 训练 48 隐层版本（GPU）
  2) 对比 24/48 两版在相同数据/相同指标下的表现
  3) 若 48 版更好，导出供后续 GRPO 继续放大

注意：改隐层维度需要同步 scene_v3/web 的 netForward（已用 hidden_dim 参数化，兼容）。
"""
import json
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bean_arena as A
import torch

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


def load_player_data(path):
    d = json.load(open(path, encoding="utf-8"))
    return [(r["f"], r["a"], r["w"]) for r in d["records"]]


def init_params(hidden, seed=6):
    g = torch.Generator(device=DEVICE).manual_seed(seed)
    return [
        (torch.randn(hidden, 24, device=DEVICE, generator=g) * math.sqrt(2.0 / 29)).requires_grad_(True),
        torch.zeros(hidden, device=DEVICE, requires_grad=True),
        (torch.randn(3, hidden, device=DEVICE, generator=g) * math.sqrt(2.0 / (hidden + 3))).requires_grad_(True),
        torch.zeros(3, device=DEVICE, requires_grad=True),
    ]


def forward(params, x):
    W1, b1, W2, b2 = params
    h = torch.tanh(x @ W1.T + b1)
    return torch.stack([
        torch.tanh(h @ W2[0] + b2[0]),
        torch.tanh(h @ W2[1] + b2[1]),
        torch.sigmoid(h @ W2[2] + b2[2]),
    ], dim=-1)


def train(params, pairs, epochs, lr, batch):
    x = torch.tensor([p[0] for p in pairs], dtype=torch.float32, device=DEVICE)
    y = torch.tensor([p[1] for p in pairs], dtype=torch.float32, device=DEVICE)
    w = torch.tensor([p[2] for p in pairs], dtype=torch.float32, device=DEVICE)
    gen = torch.Generator(device=DEVICE).manual_seed(42)
    for ep in range(epochs):
        perm = torch.randperm(x.shape[0], generator=gen, device=DEVICE)
        total = 0.0
        for start in range(0, x.shape[0], batch):
            idx = perm[start:start + batch]
            pred = forward(params, x[idx])
            loss = (w[idx, None] * (pred - y[idx]).pow(2)).mean()
            grads = torch.autograd.grad(loss, params)
            with torch.no_grad():
                for p, g in zip(params, grads):
                    p -= lr * g
            total += loss.item()
        if (ep + 1) % 50 == 0:
            print("  epoch %d/%d loss=%.4f" % (ep + 1, epochs, total / max(1, x.shape[0] // batch)), flush=True)


def evaluate(params):
    w = {k: p.detach().cpu().tolist() for k, p in zip(("W1", "b1", "W2", "b2"), params)}
    sys.path.insert(0, os.path.join(HERE, "..", "tools"))
    from compare_weights import measure
    from diag_stuck import diagnose
    return {
        "A": measure(w, range(200, 250)),
        "B": measure(w, range(300, 350)),
        "stuck": diagnose(w, seeds=range(8)),
    }


def main():
    print("[scale] device:", DEVICE, torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")
    pairs = load_player_data(os.path.join(HERE, "player_demo_data.json"))
    print("[scale] player steps:", len(pairs))

    for hidden in (24, 48, 64):
        n_params = hidden * 24 + hidden + 3 * hidden + 3
        print("\n[scale] training hidden=%d (%d params)..." % (hidden, n_params), flush=True)
        params = init_params(hidden)
        train(params, pairs, epochs=250, lr=0.0012, batch=512)
        rep = evaluate(params)
        print("[scale] hidden=%d result: A win=%s appr=%s | B win=%s appr=%s | stuck=%s%%" %
              (hidden, rep["A"]["win"], rep["A"]["approach_tot%"],
               rep["B"]["win"], rep["B"]["approach_tot%"], rep["stuck"]["stuck%"]), flush=True)

        def r6(v):
            return round(float(v), 6)
        w = {k: p.detach().cpu().tolist() for k, p in zip(("W1", "b1", "W2", "b2"), params)}
        payload = {
            "model": "arena-policy-mlp-scaled", "version": 8,
            "input_dim": 24, "hidden_dim": hidden, "output_dim": 3,
            "W1": [[r6(v) for v in row] for row in w["W1"]],
            "b1": [r6(v) for v in w["b1"]],
            "W2": [[r6(v) for v in row] for row in w["W2"]],
            "b2": [r6(v) for v in w["b2"]],
            "metrics": rep,
            "param_count": n_params,
        }
        out = os.path.join(HERE, "bean_policy_weights_h%d.json" % hidden)
        with open(out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False)
            fh.write("\n")
        print("[scale] exported", out, flush=True)


if __name__ == "__main__":
    main()
