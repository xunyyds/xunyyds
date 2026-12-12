#!/usr/bin/env python3
"""DAgger v2：在模型实际访问的贴墙状态上补充玩家专家纠正数据。

解决 BC 训练后仍贴墙 76% 的问题：模型rollout时大量贴墙状态是训练数据没见过的，
在这些状态上问真实玩家策略该怎么做，追加到数据重训。
"""
import json
import math
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import bean_arena as A
sys.path.insert(0, HERE)
from record_player_games import STYLE, player_policy


def collect_corrections(weights, n_games=30):
    """用当前模型跑，在每个决策点问玩家专家，只保留贴墙/危险状态的纠正。"""
    records = []
    for game in range(n_games):
        rng = random.Random(9000 + game)
        style_name = ["cautious", "normal", "bold"][game % 3]
        style = STYLE[style_name]
        hunter_idx = game % 4
        slots = [(10.0, 3.0), (26.0, 1.0), (34.0, 5.0), (42.0, 2.5)]
        rng.shuffle(slots)
        beans = []
        for i in range(4):
            sx, sy = slots[i]
            beans.append({
                "i": i, "x": sx, "y": sy, "vx": 0.0, "vy": 0.0, "angle": 0.0,
                "alive": True, "is_hunter": i == hunter_idx,
                "stamina": 1.0 if i == hunter_idx else 0.0, "energy": 1.0,
                "boost_t": 0.0, "shield_t": 0.0, "stun_t": 0.0, "invuln_t": 0.0,
                "slow_t": 0.0, "ghost_t": 0.0,
            })
        items = []
        memory = {}
        t = 0.0
        next_spawn = 1.5
        while t < 30.0:
            active = [it for it in items if it["active"]]
            if t >= next_spawn and len(active) < 4:
                r = rng.random()
                kind = ("boost" if r < 0.30 else "shield" if r < 0.52 else
                        "trap" if r < 0.70 else "slow" if r < 0.86 else "ghost")
                items.append({"kind": kind, "x": 4 + rng.random() * (A.COLS - 9),
                              "y": 0.6 + rng.random() * (A.ROWS - 2.2),
                              "spawn_t": t, "despawn_t": t + 11.0, "active": True})
                next_spawn = t + 1.6 + rng.random() * 1.2
            for it in items:
                if it["active"] and t >= it["despawn_t"]:
                    it["active"] = False

            for b in beans:
                if not b["alive"]:
                    continue
                for k in ("boost_t", "shield_t", "stun_t", "invuln_t", "slow_t", "ghost_t"):
                    b[k] = max(0.0, b[k] - A.DT)
                feat = A.compute_features(t, b, beans, items)

                # 贴墙或危险状态 → 记录玩家专家纠正
                edge = min(b["x"] - A.MIN_X, A.MAX_X - b["x"],
                           b["y"] - A.MIN_Y, A.MAX_Y - b["y"])
                hunter = beans[hunter_idx]
                d_h = A._dist(b["x"], b["y"], hunter["x"], hunter["y"])
                if not b["is_hunter"] and (edge < 2.0 or d_h < 5.0):
                    sx, sy, dash = player_policy(t, b, beans, items, rng, style, memory)
                    records.append({"f": [round(v, 5) for v in feat],
                                    "a": [round(sx, 5), round(sy, 5), round(dash, 5)],
                                    "w": 3.0, "style": "dagger_" + style_name})

                # 模型继续跑（保持 rollout 分布）
                sx, sy, dash = A.net_forward(feat, weights)
                n = math.hypot(sx, sy) + 1e-9
                sx, sy = sx / n, sy / n
                if b["is_hunter"]:
                    b["stamina"] = max(0.0, b["stamina"] - A.STAMINA_DRAIN * A.DT)
                    spd = A.HUNTER_SPEED * (1.22 if dash > 0.6 else 1.0)
                else:
                    spd = A.RUNNER_SPEED * (1.28 if dash > 0.6 else 1.0)
                b["vx"] += (sx * spd - b["vx"]) * min(1.0, 9.0 * A.DT)
                b["vy"] += (sy * spd - b["vy"]) * min(1.0, 9.0 * A.DT)
                b["x"] = A._clamp(b["x"] + b["vx"] * A.DT, A.MIN_X, A.MAX_X)
                b["y"] = A._clamp(b["y"] + b["vy"] * A.DT, A.MIN_Y, A.MAX_Y)

            # 抓捕
            h = beans[hunter_idx]
            if h["alive"] and h["stun_t"] <= 0:
                for b in beans:
                    if b["is_hunter"] or not b["alive"] or b["invuln_t"] > 0 or b["ghost_t"] > 0:
                        continue
                    if A._dist(h["x"], h["y"], b["x"], b["y"]) <= A.CATCH_RADIUS:
                        b["alive"] = False
                        h["stamina"] = min(1.0, h["stamina"] + A.STAMINA_CATCH_GAIN)
            if h["stamina"] <= 0 or not any(b["alive"] for b in beans if not b["is_hunter"]):
                break
            t += A.DT
    return records


def main():
    SCRIPTS = os.path.join(HERE, "..", "scripts")
    w = json.load(open(os.path.join(SCRIPTS, "bean_policy_weights_player.json"), encoding="utf-8"))
    weights = {k: w[k] for k in ("W1", "b1", "W2", "b2")}
    corrections = collect_corrections(weights, n_games=40)
    print("collected", len(corrections), "correction records")

    base = json.load(open(os.path.join(SCRIPTS, "player_demo_data.json"), encoding="utf-8"))
    all_records = base["records"] + corrections
    out = dict(base)
    out["records"] = all_records
    out["count"] = len(all_records)
    with open(os.path.join(SCRIPTS, "player_demo_data_v2.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote player_demo_data_v2.json with", len(all_records), "steps")


if __name__ == "__main__":
    main()
