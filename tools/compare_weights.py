#!/usr/bin/env python3
"""统一口径对比：当前权重 vs muse seed6（A/B 各 50 局）。

四种指标：
  close3       —— d<3 帧占比
  approach_tot —— (d_next < d_prev 且 d_prev<5) / 全部转移  [muse 主口径]
  toward@5     —— d<5 时「动作向量朝鬼分量 >0.3」的占比  [muse 辅助口径]
  far_toward   —— d>5 时位移朝鬼(cos<-0.3)的占比  [我之前的口径]
外加平衡：鬼胜率/时长/抓捕数。
"""
import json
import math
import sys

sys.path.insert(0, "scripts")
import bean_arena as A


def measure(w, seeds):
    close3 = approach = total_trans = 0
    toward5 = n5 = 0
    far_toward = nfar = 0
    wins = 0
    durs = []
    caps = []
    for s in seeds:
        sim = A.simulate_arena(seed=s, weights=w)
        if sim["winner"] == "hunter":
            wins += 1
        durs.append(sim["duration"])
        caps.append(sim["beans"][sim["hunter_idx"]]["captures"])

        prev_d = {}
        frames = sim["frames"]
        for k, fr in enumerate(frames):
            h = next((b for b in fr["beans"] if b["is_hunter"]), None)
            if h is None:
                continue
            for b in fr["beans"]:
                if b["is_hunter"] or not b["alive"]:
                    continue
                d = math.hypot(b["x"] - h["x"], b["y"] - h["y"])
                if d < 3.0:
                    close3 += 1
                total_trans += 1
                prev = prev_d.get(b["i"])
                if prev is not None and prev < 5.0 and d < prev:
                    approach += 1
                prev_d[b["i"]] = d

                # 位移方向（下一帧 - 当前帧）
                if k + 1 < len(frames):
                    nx = frames[k + 1]["beans"][b["i"]]
                    vx, vy = nx["x"] - b["x"], nx["y"] - b["y"]
                    sp = math.hypot(vx, vy)
                    if sp > 1e-6 and d > 1e-6:
                        ax, ay = b["x"] - h["x"], b["y"] - h["y"]  # 远离方向
                        cos = (vx * ax + vy * ay) / (sp * d)
                        if d < 5.0:
                            n5 += 1
                            if cos < -0.3:
                                toward5 += 1
                        else:
                            nfar += 1
                            if cos < -0.3:
                                far_toward += 1
    n = len(list(seeds))
    return {
        "win": round(wins / n, 2),
        "dur": round(sum(durs) / n, 2),
        "cap": round(sum(caps) / n, 2),
        "close3%": round(100.0 * close3 / max(1, total_trans), 2),
        "approach_tot%": round(100.0 * approach / max(1, total_trans), 2),
        "toward@5%": round(100.0 * toward5 / max(1, n5), 2),
        "far_toward%": round(100.0 * far_toward / max(1, nfar), 2),
    }


def main():
    cur = json.load(open("scripts/bean_policy_weights.json", encoding="utf-8"))
    wcur = {"W1": cur["W1"], "b1": cur["b1"], "W2": cur["W2"], "b2": cur["b2"]}
    muse = json.load(open(".exp-muse/out/lot_e28_s6.json", encoding="utf-8"))
    for name, w in (("current(lookahead)", wcur), ("muse seed6", muse)):
        print("==", name)
        for tag, seeds in (("A", range(200, 250)), ("B", range(300, 350))):
            print("  ", tag, measure(w, seeds))


if __name__ == "__main__":
    main()
