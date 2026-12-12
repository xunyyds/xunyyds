#!/usr/bin/env python3
"""参数扫描：找鬼抓人的平衡点（鬼胜率 40~60%、平均时长 15~25s）。"""
import sys
sys.path.insert(0, "scripts")
import bean_arena as A


def trial(hs, rs, drain, seeds=24):
    A.HUNTER_SPEED, A.RUNNER_SPEED, A.STAMINA_DRAIN = hs, rs, drain
    wins = 0
    durs = []
    caps = []
    for s in range(seeds):
        sim = A.simulate_arena(seed=s * 17 + 1, weights=None)
        if sim["winner"] == "hunter":
            wins += 1
        durs.append(sim["duration"])
        caps.append(sim["beans"][sim["hunter_idx"]]["captures"])
    return wins / seeds, sum(durs) / len(durs), sum(caps) / len(caps)


print("%-28s %8s %8s %8s" % ("hunter/runner/drain", "winRate", "avgDur", "avgCap"))
for hs, rs, dr in [
    (7.4, 6.5, 0.072),   # 原版
    (6.8, 6.8, 0.072),
    (6.6, 7.0, 0.072),
    (6.6, 7.0, 0.090),
    (6.2, 7.0, 0.090),
    (6.2, 7.2, 0.100),
    (5.8, 7.2, 0.100),
    (5.8, 7.4, 0.110),
    (6.0, 7.0, 0.080),
]:
    wr, dur, cap = trial(hs, rs, dr)
    print("%-28s %7.0f%% %7.1fs %7.2f" % ("%.1f/%.1f/%.3f" % (hs, rs, dr), wr * 100, dur, cap))
