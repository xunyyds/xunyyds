#!/usr/bin/env python3
"""DeepSeek 风格 GRPO 训练器（GPU）——用于豆子 24→24→3 策略模型。

映射：
  冷启动 SFT  = player_demo_data.json 的行为克隆（已有 scripts/bean_policy_weights_player.json）
  GRPO        = 对每个状态用带噪策略采样 G 个动作 → 完整 rollout → 可验证奖励 →
                组内优势 A_i = (R_i - mean) / (std + eps) → 优势加权 BC 更新
  可验证奖励  = 胜率 + 不卡死 + 速度正常 + 不主动靠近 + 道具利用（全是客观可算指标）
  拒绝采样    = 只保留达标局的轨迹做二次 SFT（迭代一轮）

与 PPO 区别（关键）：不需要 critic/value 网络，组均值就是 baseline——
对 675 参数小模型特别合适（省一半参数、无 value 拟合误差）。

用法：
  .venv\\Scripts\\python.exe scripts/train_grpo.py --rounds 3 --group 8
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
import torch

DEVICE = torch.device("cuda" if torch.cuda.is_available() else "cpu")


# ---------------------------------------------------------------- 权重工具
def weights_to_tensor(d):
    return [torch.tensor(d[k], dtype=torch.float32, device=DEVICE).requires_grad_(True)
            for k in ("W1", "b1", "W2", "b2")]


def weights_to_dict(params):
    return {k: p.detach().cpu().tolist() for k, p in zip(("W1", "b1", "W2", "b2"), params)}


def noisy_params(base_w, sigma, gen):
    """策略扰动：给权重加噪 → 一组不同行为的候选策略（dict → dict）。"""
    out = {}
    for k, v in base_w.items():
        t = torch.tensor(v, dtype=torch.float32, device=DEVICE)
        noise = torch.randn(t.shape, device=DEVICE, generator=gen) * sigma
        out[k] = (t + noise).cpu().tolist()
    return out


def forward(params, x):
    W1, b1, W2, b2 = params
    h = torch.tanh(x @ W1.T + b1)
    return torch.stack([
        torch.tanh(h @ W2[0] + b2[0]),
        torch.tanh(h @ W2[1] + b2[1]),
        torch.sigmoid(h @ W2[2] + b2[2]),
    ], dim=-1)


# ---------------------------------------------------------------- 可验证奖励
def verifiable_reward(sim, states):
    """客观可验证奖励（无需 learned reward model）：
      1. 胜负（hunter 胜 +1，runner 胜 +0.3）
      2. 不卡死（平均速度 ≥5 格/s 加分）
      3. 抓捕数（0~3 归一化）
      4. 时长适中（12~20s 加分）
      5. 不主动靠近（approach_tot <8% 加分）
    """
    if sim is None or not sim.get("frames"):
        return 0.0
    beans = sim["beans"]
    hunter = beans[sim["hunter_idx"]]
    win_bonus = 1.0 if sim["winner"] == "hunter" else 0.3
    dur = sim["duration"]
    dur_score = 1.0 - min(1.0, abs(dur - 16.0) / 12.0)
    cap_score = min(1.0, hunter["captures"] / 3.0)

    # 速度（从 frames 计算）
    speeds = []
    frames = sim["frames"]
    for k in range(1, len(frames)):
        for b in frames[k]["beans"]:
            if b["is_hunter"] or not b["alive"]:
                continue
            p = frames[k - 1]["beans"][b["i"]]
            speeds.append(math.hypot(b["x"] - p["x"], b["y"] - p["y"]) / A.DT)
    avg_speed = sum(speeds) / max(1, len(speeds))
    speed_score = min(1.0, max(0.0, (avg_speed - 3.0) / 4.0))

    # 主动靠近率
    appr = total = 0
    prev = {}
    for fr in frames:
        h = next((b for b in fr["beans"] if b["is_hunter"]), None)
        if h is None:
            continue
        for b in fr["beans"]:
            if b["is_hunter"] or not b["alive"]:
                continue
            d = math.hypot(b["x"] - h["x"], b["y"] - h["y"])
            p = prev.get(b["i"])
            if p is not None and p < 5.0 and d < p:
                appr += 1
            total += 1
            prev[b["i"]] = d
    appr_rate = appr / max(1, total)
    appr_score = 1.0 - min(1.0, appr_rate / 0.12)

    return (0.30 * win_bonus + 0.20 * dur_score + 0.15 * cap_score +
            0.20 * speed_score + 0.15 * appr_score)


# ---------------------------------------------------------------- GRPO 采样
def sample_group(base_w, group_size, sigma, seeds, gen):
    """采样 G 个带噪策略，各跑一局，收集 (状态特征, 动作, 奖励)。"""
    group = []
    for g in range(group_size):
        w = noisy_params(base_w, sigma, gen)
        sim = A.simulate_arena(seed=seeds[g], weights=w, collect_states=True)
        reward = verifiable_reward(sim, sim.get("states", []))
        # 取该策略实际访问的状态与它的动作（重跑一次推理得到动作）
        pairs = []
        for t, beans_snap, items_snap in sim.get("states", []):
            for b in beans_snap:
                if not b["alive"]:
                    continue
                feat = A.compute_features(t, b, beans_snap, items_snap)
                sx, sy, dash = A.net_forward(feat, w)
                pairs.append((feat, (sx, sy, dash)))
        group.append({"reward": reward, "pairs": pairs, "w": w, "sim": sim})
    return group


def grpo_update(base_params, group, lr, beta_kl, batch_size):
    """GRPO 更新：组内相对优势 → 加权 BC。
       A_i = (R_i - mean) / (std + eps)
       loss = -sum_i A_i * log π(action_i | state_i) + β * KL(π || π_ref)
    对确定性策略等价于：对优势高的 (state, action) 做加权回归。
    """
    rewards = torch.tensor([g["reward"] for g in group], device=DEVICE)
    advantages = (rewards - rewards.mean()) / (rewards.std() + 1e-6)

    flat_x, flat_y, flat_adv = [], [], []
    for gi, g in enumerate(group):
        adv = advantages[gi].item()
        if abs(adv) < 0.05:      # 零优势组跳过（Dr.GRPO 建议）
            continue
        for feat, action in g["pairs"][::3]:   # 每 3 步取 1，控制 batch
            flat_x.append(feat)
            flat_y.append(action)
            flat_adv.append(adv)

    if not flat_x:
        return 0.0
    x = torch.tensor(flat_x, dtype=torch.float32, device=DEVICE)
    y = torch.tensor(flat_y, dtype=torch.float32, device=DEVICE)
    adv = torch.tensor(flat_adv, dtype=torch.float32, device=DEVICE)

    # KL 惩罚：向参考策略（更新前）拉回
    with torch.no_grad():
        ref_out = forward(base_params, x)

    n = x.shape[0]
    gen = torch.Generator(device=DEVICE).manual_seed(7)
    perm = torch.randperm(n, generator=gen, device=DEVICE)
    total_loss = 0.0
    for start in range(0, n, batch_size):
        idx = perm[start:start + batch_size]
        xb, yb, ab = x[idx], y[idx], adv[idx]
        pred = forward(base_params, xb)
        # 优势加权 MSE（正优势 = 拉近；负优势 = 推开）
        diff2 = (pred - yb).pow(2)
        loss = (ab[:, None] * diff2).mean()
        # KL 近似（高斯）：||pred - ref||²
        kl = (pred - ref_out[idx]).pow(2).mean()
        loss = loss + beta_kl * kl
        grads = torch.autograd.grad(loss, base_params)
        with torch.no_grad():
            for p, g in zip(base_params, grads):
                p -= lr * g
        total_loss += loss.item()
    return total_loss / max(1, n // batch_size)


# ---------------------------------------------------------------- 拒绝采样
def rejection_sft(base_params, group, threshold, lr, batch_size, epochs=3):
    """拒绝采样：只保留奖励达标的策略轨迹，做 SFT（DeepSeek-R1 第 3 阶段）。"""
    good = [g for g in group if g["reward"] >= threshold]
    if len(good) < 2:
        print("  [reject] 达标策略不足 (%d/%d)，跳过" % (len(good), len(group)))
        return
    pairs = []
    for g in good:
        for feat, action in g["pairs"][::4]:
            pairs.append((feat, action))
    print("  [reject] 保留 %d 个达标策略，%d 条轨迹" % (len(good), len(pairs)))
    x = torch.tensor([p[0] for p in pairs], dtype=torch.float32, device=DEVICE)
    y = torch.tensor([p[1] for p in pairs], dtype=torch.float32, device=DEVICE)
    for ep in range(epochs):
        gen = torch.Generator(device=DEVICE).manual_seed(100 + ep)
        perm = torch.randperm(x.shape[0], generator=gen, device=DEVICE)
        for start in range(0, x.shape[0], batch_size):
            idx = perm[start:start + batch_size]
            pred = forward(base_params, x[idx])
            loss = (pred - y[idx]).pow(2).mean()
            grads = torch.autograd.grad(loss, base_params)
            with torch.no_grad():
                for p, g in zip(base_params, grads):
                    p -= lr * 0.5 * g


# ---------------------------------------------------------------- 评估
def evaluate(w):
    sys.path.insert(0, os.path.join(HERE, "..", "tools"))
    from compare_weights import measure
    from diag_stuck import diagnose
    return {
        "A": measure(w, range(200, 250)),
        "B": measure(w, range(300, 350)),
        "stuck": diagnose(w, seeds=range(8)),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", default=os.path.join(HERE, "bean_policy_weights.json"))
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--group", type=int, default=8)
    ap.add_argument("--sigma", type=float, default=0.03)
    ap.add_argument("--lr", type=float, default=0.0008)
    ap.add_argument("--beta-kl", type=float, default=0.05)
    ap.add_argument("--batch", type=int, default=512)
    ap.add_argument("--out", default=os.path.join(HERE, "bean_policy_weights_grpo.json"))
    args = ap.parse_args()

    print("[grpo] device:", DEVICE, torch.cuda.get_device_name(0) if torch.cuda.is_available() else "")
    d = json.load(open(args.init, encoding="utf-8"))
    params = weights_to_tensor(d)
    gen = torch.Generator(device=DEVICE).manual_seed(42)

    rep0 = evaluate(weights_to_dict(params))
    print("[grpo] baseline:", json.dumps(rep0, ensure_ascii=False), flush=True)

    for rnd in range(args.rounds):
        seeds = [10000 + rnd * 100 + g for g in range(args.group)]
        group = sample_group(weights_to_dict(params), args.group, args.sigma, seeds, gen)
        rewards = [round(g["reward"], 3) for g in group]
        print("[grpo] round %d rewards: %s mean=%.3f" %
              (rnd, rewards, sum(rewards) / len(rewards)), flush=True)

        loss = grpo_update(params, group, args.lr, args.beta_kl, args.batch)
        print("[grpo]   GRPO loss=%.4f" % loss, flush=True)

        if rnd % 2 == 1:
            rejection_sft(params, group, threshold=sum(rewards) / len(rewards),
                          lr=args.lr, batch_size=args.batch)

        rep = evaluate(weights_to_dict(params))
        print("[grpo]   eval: A win=%s dur=%s appr=%s | stuck=%s%%" %
              (rep["A"]["win"], rep["A"]["dur"], rep["A"]["approach_tot%"],
               rep["stuck"]["stuck%"]), flush=True)

    w = weights_to_dict(params)
    rep = evaluate(w)

    def r6(v):
        return round(float(v), 6)
    payload = {
        "model": "arena-policy-mlp-grpo",
        "version": 7,
        "input_dim": len(w["W1"][0]), "hidden_dim": len(w["W1"]),
        "output_dim": len(w["W2"]),
        "W1": [[r6(v) for v in row] for row in w["W1"]],
        "b1": [r6(v) for v in w["b1"]],
        "W2": [[r6(v) for v in row] for row in w["W2"]],
        "b2": [r6(v) for v in w["b2"]],
        "metrics": rep,
    }
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False)
        fh.write("\n")
    print("[grpo] exported", args.out)


if __name__ == "__main__":
    main()
