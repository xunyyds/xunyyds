#!/usr/bin/env python3
"""修正诊断：区分「正常贴边游走」与「贴墙卡死」（用户真正看到的问题）。

贴墙卡死 = 距边界<1.5格 且 速度<1.5格/秒（几乎不动）
单向锁死 = 连续30帧位移方向与「远离鬼方向」夹角<20°且贴墙
"""
import json
import math
import sys

sys.path.insert(0, "scripts")
import bean_arena as A


def diagnose(w, seeds=range(20)):
    stuck = total = 0
    lock = lock_total = 0
    speeds = []
    for s in seeds:
        sim = A.simulate_arena(seed=s, weights=w)
        frames = sim["frames"]
        prev = {}
        for k, fr in enumerate(frames):
            h = next((b for b in fr["beans"] if b["is_hunter"]), None)
            if h is None:
                continue
            for b in fr["beans"]:
                if b["is_hunter"] or not b["alive"]:
                    continue
                total += 1
                edge = min(b["x"] - A.MIN_X, A.MAX_X - b["x"],
                           b["y"] - A.MIN_Y, A.MAX_Y - b["y"])
                p = prev.get(b["i"])
                prev[b["i"]] = (b["x"], b["y"])
                if p is None or k + 1 >= len(frames):
                    continue
                nx, ny = frames[k + 1]["beans"][b["i"]]["x"], frames[k + 1]["beans"][b["i"]]["y"]
                speed = math.hypot(nx - b["x"], ny - b["y"]) / A.DT
                speeds.append(speed)
                if edge < 1.5 and speed < 1.5:
                    stuck += 1
                # 单向锁死：贴墙且速度低但持续同向
                if edge < 1.5:
                    lock_total += 1
                    if speed < 2.0:
                        lock += 1
    return {
        "stuck%": round(100.0 * stuck / max(1, total), 2),
        "wall_lowspeed%": round(100.0 * lock / max(1, lock_total), 2),
        "avg_speed": round(sum(speeds) / max(1, len(speeds)), 2),
        "frames": total,
    }


def main():
    for name, path in (
        ("current(evolution)", "scripts/bean_policy_weights.json"),
        ("player_BC", "scripts/bean_policy_weights_player.json"),
        ("player_DAgger_v2", "scripts/bean_policy_weights_player_v2.json"),
    ):
        w = json.load(open(path, encoding="utf-8"))
        print(name, diagnose(w))
    print("expert:", diagnose(None))


if __name__ == "__main__":
    main()
