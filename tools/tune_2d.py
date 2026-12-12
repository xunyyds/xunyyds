#!/usr/bin/env python3
"""二维扫描：逃速 × 切向权重 × 鬼速，目标 = 中远距离(d>5)主动靠近率低 + 鬼胜率 40~65% + 时长 12~20s。"""
import math
import sys

sys.path.insert(0, "scripts")
import bean_arena as A
from tune_runner import make_runner_policy


def metrics(seeds=range(16)):
    toward_far = far_total = 0
    wins = 0
    durs = []
    for s in seeds:
        sim = A.simulate_arena(seed=s, weights=None)
        if sim["winner"] == "hunter":
            wins += 1
        durs.append(sim["duration"])
        prev = {}
        for fr in sim["frames"]:
            h = next((b for b in fr["beans"] if b["is_hunter"]), None)
            if h is None:
                continue
            for b in fr["beans"]:
                if b["is_hunter"] or not b["alive"]:
                    continue
                p = prev.get(b["i"])
                if p is None:
                    prev[b["i"]] = (b["x"], b["y"])
                    continue
                vx, vy = b["x"] - p[0], b["y"] - p[1]
                prev[b["i"]] = (b["x"], b["y"])
                sp = math.hypot(vx, vy)
                if sp < 1e-6:
                    continue
                ax, ay = b["x"] - h["x"], b["y"] - h["y"]
                d = math.hypot(ax, ay)
                if d < 1e-6:
                    continue
                cos = (vx * ax + vy * ay) / (sp * d)
                if d > 5.0:
                    far_total += 1
                    if cos < -0.3:
                        toward_far += 1
    n = len(list(seeds))
    return (100.0 * toward_far / max(1, far_total),
            100.0 * wins / n,
            sum(durs) / n)


def main():
    orig_policy, orig_h, orig_r, orig_drain = (
        A.heuristic_policy, A.HUNTER_SPEED, A.RUNNER_SPEED, A.STAMINA_DRAIN)
    print("%-26s %10s %7s %7s" % ("hunter/runner/turn/drain", "far_toward%", "win%", "dur"))
    try:
        for hs in (6.4, 6.0):
            for rs in (7.0, 7.4, 7.8):
                for wn, wf in ((0.30, 0.60), (0.45, 0.70)):
                    for drain in (0.09, 0.11):
                        A.heuristic_policy = make_runner_policy(wn, wf, 1.0)
                        A.HUNTER_SPEED, A.RUNNER_SPEED, A.STAMINA_DRAIN = hs, rs, drain
                        tf, win, dur = metrics()
                        flag = ""
                        if 40 <= win <= 65 and 12 <= dur <= 20 and tf < 10:
                            flag = "  <<< 达标"
                        print("%-26s %9.1f%% %6.0f%% %6.1fs%s"
                              % ("%.1f/%.1f/%.2f/%.2f" % (hs, rs, wn, drain), tf, win, dur, flag))
    finally:
        A.heuristic_policy, A.HUNTER_SPEED, A.RUNNER_SPEED, A.STAMINA_DRAIN = (
            orig_policy, orig_h, orig_r, orig_drain)


if __name__ == "__main__":
    main()
