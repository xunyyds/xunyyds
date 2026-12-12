#!/usr/bin/env python3
"""记录「真实玩家玩几局」的完整轨迹数据，用于行为克隆训练。

真实玩家模型（比纯反应式专家更像人）：
  - 玩家会观察局势：危险时全力逃 + 找道具；安全时游走、拉开距离
  - 有反应延迟（0.1~0.2s）和个性差异（激进/保守）
  - 偶尔失误（贪道具、走位失误）
  - 轨迹记录：每步 (24维特征, 3维动作, 权重, 来源标记)

产出 scripts/player_demo_data.json（可复现的固定种子）。
"""
import json
import math
import random
import sys

sys.path.insert(0, "scripts")
import bean_arena as A

STYLE = {
    "cautious": {"safe": 6.5, "turn": 0.75, "greed": 0.20, "noise": 0.10, "react": 0.10},
    "normal":   {"safe": 5.5, "turn": 0.60, "greed": 0.30, "noise": 0.16, "react": 0.15},
    "bold":     {"safe": 4.5, "turn": 0.45, "greed": 0.40, "noise": 0.22, "react": 0.20},
}


def player_policy(t, b, beans, items, rng, style, memory):
    """真实玩家决策：状态机 + 个性 + 反应延迟 + 贪道具。"""
    hunter = next((x for x in beans if x["is_hunter"]), None)
    if hunter is None or not b["alive"]:
        return 0.0, 0.0, 0.0

    if b["is_hunter"]:
        # 玩家扮演鬼：预测追击 + 贪加速 + 避陷阱
        runners = [o for o in beans if o["alive"] and not o["is_hunter"]]
        if not runners:
            return 0.0, 0.0, 0.0
        tgt = min(runners, key=lambda o: A._dist(b["x"], b["y"], o["x"], o["y"]))
        lead = 0.30
        tx, ty = tgt["x"] + tgt["vx"] * lead, tgt["y"] + tgt["vy"] * lead
        dx, dy = tx - b["x"], ty - b["y"]
        d = math.hypot(dx, dy) + 1e-6
        sx, sy = dx / d, dy / d
        for it in items:
            if it["active"] and it["kind"] in ("trap", "slow"):
                td = A._dist(b["x"], b["y"], it["x"], it["y"])
                if td < 2.4:
                    sx += (b["x"] - it["x"]) / (td + 0.2) * 1.5
                    sy += (b["y"] - it["y"]) / (td + 0.2) * 1.5
        dash = 1.0 if (d < 6.5 and b["stamina"] > 0.32) else 0.0
        n = math.hypot(sx, sy) + 1e-9
        return sx / n, sy / n, dash

    # 逃跑玩家：危险带全力远离、安全带切向游走、贪道具、个性噪声
    dx = b["x"] - hunter["x"]
    dy = b["y"] - hunter["y"]
    d = math.hypot(dx, dy) + 1e-6
    ux, uy = dx / d, dy / d
    tx, ty = -uy, ux
    if (b["x"] - A.COLS * 0.5) * (b["y"] - A.ROWS * 0.5) < 0:
        tx, ty = -tx, -ty

    safe = style["safe"]
    if d < safe * 0.75:
        sx, sy = ux + tx * 0.22, uy + ty * 0.22
    elif d < safe:
        u = (d - safe * 0.75) / (safe * 0.25)
        sx = ux * (1 - u) + tx * style["turn"] * u
        sy = uy * (1 - u) + ty * style["turn"] * u
    else:
        sx, sy = tx * 0.9, ty * 0.9

    # 离墙：从边界往内推（不是贴着走）
    margin = 2.5
    if b["x"] < A.MIN_X + margin:
        sx += (margin - (b["x"] - A.MIN_X)) / margin * 1.5
    elif b["x"] > A.MAX_X - margin:
        sx -= (margin - (A.MAX_X - b["x"])) / margin * 1.5
    if b["y"] < A.MIN_Y + margin:
        sy += (margin - (b["y"] - A.MIN_Y)) / margin * 1.6
    elif b["y"] > A.MAX_Y - margin:
        sy -= (margin - (A.MAX_Y - b["y"])) / margin * 1.6

    # 贪道具（个性权重）
    good = [it for it in items if it["active"] and it["kind"] in ("boost", "shield", "ghost")]
    if good and rng.random() < style["greed"]:
        it = min(good, key=lambda o: A._dist(b["x"], b["y"], o["x"], o["y"]))
        idist = A._dist(b["x"], b["y"], it["x"], it["y"])
        it_h = A._dist(it["x"], it["y"], hunter["x"], hunter["y"])
        if idist < 9.0 and it_h > max(4.5, d * 1.15):
            sx += (it["x"] - b["x"]) / (idist + 0.2) * 0.9
            sy += (it["y"] - b["y"]) / (idist + 0.2) * 0.9

    # 同伴分散
    for o in beans:
        if o["i"] != b["i"] and o["alive"] and not o["is_hunter"]:
            od = A._dist(b["x"], b["y"], o["x"], o["y"])
            if 0.01 < od < 2.8:
                sx += (b["x"] - o["x"]) / od * 0.6
                sy += (b["y"] - o["y"]) / od * 0.6

    # 反应延迟：沿用上一步方向（模拟人类 0.15s 反应时间）
    key = (b["i"], int(t / max(0.01, style["react"])))
    if key in memory:
        sx = sx * 0.65 + memory[key][0] * 0.35
        sy = sy * 0.65 + memory[key][1] * 0.35
    memory[key] = (sx, sy)

    # 个性噪声（失误）
    sx += rng.uniform(-style["noise"], style["noise"])
    sy += rng.uniform(-style["noise"], style["noise"])

    n = math.hypot(sx, sy) + 1e-9
    sx, sy = sx / n, sy / n
    dash = 1.0 if (d < 6.0 and b["energy"] > 0.25 and rng.random() < 0.7) else 0.0
    return sx, sy, dash


def record_game(seed, style_name, hunter_idx=None):
    """用真实玩家策略跑一局，记录每一步的 (特征, 动作, 权重, 风格)。"""
    style = STYLE[style_name]
    rng = random.Random(seed)
    if hunter_idx is None:
        hunter_idx = rng.randrange(4)
    slots = [(10.0, 3.0), (26.0, 1.0), (34.0, 5.0), (42.0, 2.5)]
    rng.shuffle(slots)
    beans = []
    for i in range(4):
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
    records = []
    memory = {}
    t = 0.0
    next_spawn = 1.5
    winner = None
    while t <= 42.0:
        active = [it for it in items if it["active"]]
        if t >= next_spawn and len(active) < 4:
            r = rng.random()
            kind = ("boost" if r < 0.30 else "shield" if r < 0.52 else
                    "trap" if r < 0.70 else "slow" if r < 0.86 else "ghost")
            items.append({
                "kind": kind, "x": 4 + rng.random() * (A.COLS - 9),
                "y": 0.6 + rng.random() * (A.ROWS - 2.2),
                "spawn_t": t, "despawn_t": t + 11.0, "active": True,
            })
            next_spawn = t + 1.6 + rng.random() * 1.2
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
            b["slow_t"] = max(0.0, b["slow_t"] - A.DT)
            b["ghost_t"] = max(0.0, b["ghost_t"] - A.DT)

            feat = A.compute_features(t, b, beans, items)
            sx, sy, dash = player_policy(t, b, beans, items, rng, style, memory)
            # 危险状态加权（近距离最重要）
            hunter = beans[hunter_idx]
            d = A._dist(b["x"], b["y"], hunter["x"], hunter["y"])
            w = 3.0 if (not b["is_hunter"] and d < 4) else 1.5 if (not b["is_hunter"] and d < 7) else 1.0
            records.append({"f": [round(v, 5) for v in feat],
                            "a": [round(sx, 5), round(sy, 5), round(dash, 5)],
                            "w": w, "style": style_name})

            # 运动
            n = math.hypot(sx, sy) + 1e-9
            sx, sy = sx / n, sy / n
            if b["is_hunter"]:
                drain = A.STAMINA_DRAIN * (0.0 if b["shield_t"] > 0 else 1.0)
                if dash > 0.6 and b["stamina"] > 0.25:
                    drain *= 1.55
                b["stamina"] = max(0.0, b["stamina"] - drain * A.DT)
                spd = A.HUNTER_SPEED * (1.22 if dash > 0.6 else 1.0) * (1.35 if b["boost_t"] > 0 else 1.0)
                if b["slow_t"] > 0:
                    spd *= A.SLOW_FACTOR
            else:
                if dash > 0.6 and b["energy"] > 0.15:
                    b["energy"] = max(0.0, b["energy"] - 0.42 * A.DT)
                else:
                    b["energy"] = min(1.0, b["energy"] + 0.17 * A.DT)
                spd = A.RUNNER_SPEED * (1.28 if dash > 0.6 else 1.0) * (1.38 if b["boost_t"] > 0 else 1.0)
            b["vx"] += (sx * spd - b["vx"]) * min(1.0, 9.0 * A.DT)
            b["vy"] += (sy * spd - b["vy"]) * min(1.0, 9.0 * A.DT)
            b["x"] = A._clamp(b["x"] + b["vx"] * A.DT, A.MIN_X, A.MAX_X)
            b["y"] = A._clamp(b["y"] + b["vy"] * A.DT, A.MIN_Y, A.MAX_Y)
            if math.hypot(b["vx"], b["vy"]) > 0.3:
                b["angle"] = math.degrees(math.atan2(b["vy"], b["vx"]))

        # 道具拾取
        for it in items:
            if not it["active"]:
                continue
            for b in beans:
                if not b["alive"] or A._dist(b["x"], b["y"], it["x"], it["y"]) > A.PICKUP_RADIUS:
                    continue
                if it["kind"] == "boost":
                    it["active"] = False; b["boost_t"] = 3.2; break
                if it["kind"] == "shield":
                    it["active"] = False; b["shield_t"] = 4.5; break
                if it["kind"] == "ghost" and not b["is_hunter"]:
                    it["active"] = False; b["ghost_t"] = A.GHOST_SECONDS; break
                if it["kind"] in ("trap", "slow") and b["is_hunter"] and t - it["spawn_t"] >= 0.4:
                    it["active"] = False
                    if it["kind"] == "trap":
                        b["stamina"] = max(0.0, b["stamina"] - A.TRAP_STAMINA_LOSS)
                        b["stun_t"] = 0.45
                    else:
                        b["slow_t"] = 2.8
                    break

        # 抓捕
        hunter = beans[hunter_idx]
        if hunter["alive"] and hunter["stun_t"] <= 0:
            for b in beans:
                if b["is_hunter"] or not b["alive"] or b["invuln_t"] > 0 or b["ghost_t"] > 0:
                    continue
                if A._dist(hunter["x"], hunter["y"], b["x"], b["y"]) <= A.CATCH_RADIUS:
                    if b["shield_t"] > 0:
                        b["shield_t"] = 0.0; b["invuln_t"] = 0.9; hunter["stun_t"] = 0.6
                    else:
                        b["alive"] = False
                        hunter["stamina"] = min(1.0, hunter["stamina"] + A.STAMINA_CATCH_GAIN)
        alive_runners = sum(1 for b in beans if b["alive"] and not b["is_hunter"])
        if alive_runners == 0:
            winner = "hunter"
        elif hunter["stamina"] <= 0:
            winner = "runners"
        if winner:
            break
        t += A.DT
    return {"records": records, "winner": winner, "duration": round(t, 2), "style": style_name}


def main():
    all_records = []
    summary = []
    # 记录 30 局：10 保守 + 10 普通 + 10 激进，每局不同种子/鬼身份
    for i in range(30):
        style = ["cautious", "normal", "bold"][i % 3]
        g = record_game(seed=7000 + i * 37, style_name=style, hunter_idx=i % 4)
        all_records.extend(g["records"])
        summary.append({"seed": 7000 + i * 37, "style": style, "winner": g["winner"],
                        "duration": g["duration"], "steps": len(g["records"])})
        print("game %2d style=%-8s winner=%-7s dur=%5.1fs steps=%d" %
              (i, style, g["winner"], g["duration"], len(g["records"])))

    out = {"version": 1, "source": "recorded human-like player games",
           "count": len(all_records), "summary": summary, "records": all_records}
    with open("scripts/player_demo_data.json", "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, separators=(",", ":"))
    print("\nrecorded %d steps from 30 games -> scripts/player_demo_data.json" % len(all_records))


if __name__ == "__main__":
    main()
