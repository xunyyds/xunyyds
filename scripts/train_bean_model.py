#!/usr/bin/env python3
"""离线训练/择优豆子移动模型（候选路径：MLP 残差 vs 4 常数解析调制，基线对照）。

只在训练期存在、不进渲染路径。专家轨迹由带约束的合成规划器生成（无外部
数据）：横向车道场标量与弧长修正是轨道相位/朝向/时间相位/豆身份的平滑
函数，逐轨迹种子随机抽专家参数、阵亡时刻与受害者；按轨迹种子切分
train/val/test，另设 OOD 种子集（更宽参数范围）专测泛化。

门禁（每条路径对 test holdout，全部硬条件才过）：位置 RMSE ≤0.70×基线、
弧长 pair≥1.8格/head≥2.3格、欧氏 pair≥16px/head≥15px（模型层 dt=0.1采样）、
step-p99 ≤1.15×专家。胜者 = 硬门禁通过者中 test 比值最低（比值差 ≤0.02 时
优先解析路径）；胜者写入 game_lite.MODEL_PATH（开发定格），MLP 权重
enabled 仅胜者为 mlp 时为真。--eval-only 只读复评、永不改写权重。

用法：
    python scripts/train_bean_model.py            # 训练 MLP 并三路径对跑择优
    python scripts/train_bean_model.py --eval-only  # 只复评已存权重（三路径同跑）
"""

import argparse
import json
import math
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import bean_model  # noqa: E402
import game_lite as G  # noqa: E402

HIDDEN = 24
SAMPLE_DT = 0.1
TRAIN_SEEDS = list(range(1000, 1048))
VAL_SEEDS = list(range(2000, 2012))
TEST_SEEDS = list(range(3000, 3016))
OOD_SEEDS = list(range(4000, 4008))
SHIPPED_EVAL_SEED = 9999
GATE_RATIO = 0.70


# ------------------------------------------------------------- 专家规划器
def expert_params(seed):
    """逐轨迹种子抽专家参数与阵亡配置（阵亡：2 只、时刻递增、间隔≥3s）。"""
    rng = random.Random(seed)
    victims = rng.sample(range(len(G.BEANS)), 2)
    t1 = round(rng.uniform(9.0, 17.0), 2)
    t2 = round(min(t1 + rng.uniform(3.0, 10.0), 26.5), 2)
    return {
        "a1": rng.uniform(0.22, 0.40), "a2": rng.uniform(0.12, 0.28),
        "b1": rng.uniform(0.35, 0.65), "b2": rng.uniform(0.0, 0.25),
        "deaths": {victims[0]: t1, victims[1]: t2},
    }


def expert_params_ood(seed):
    """OOD 专家：更宽参数范围 + 更极端阵亡时刻，测路径泛化（不参与训练/选参）。"""
    rng = random.Random(seed + 777000)
    victims = rng.sample(range(len(G.BEANS)), 2)
    t1 = round(rng.uniform(6.0, 20.0), 2)
    t2 = round(min(t1 + rng.uniform(2.0, 12.0), 27.5), 2)
    return {
        "a1": rng.uniform(0.08, 0.55), "a2": rng.uniform(0.05, 0.40),
        "b1": rng.uniform(0.20, 0.80), "b2": rng.uniform(0.0, 0.40),
        "deaths": {victims[0]: t1, victims[1]: t2},
    }


def expert_lat_delta(t, i, theta, x_track, params):
    """专家 (横向标量, 弧长修正)：车道场标量 × 朝向/相位调制 + 专家摆动，有界平滑。"""
    prog = t * G.SNAKE_SPEED_CELLS
    s, c = math.sin(theta), math.cos(theta)
    mult = (1.0
            + params["a1"] * math.sin(2 * math.pi * prog / 26.0 + i * 1.7) * (0.35 + 0.65 * abs(s))
            + params["a2"] * math.sin(2 * math.pi * 0.37 * t + i * 0.9) * (0.5 + 0.5 * c * c))
    mult = min(max(mult, 0.65), 1.85)
    wobble = 0.12 * math.sin(2 * math.pi * 0.31 * t + i * 1.3) * (0.4 + 0.6 * abs(c))
    lat = G.lane_field_scalar(theta, x_track) * mult + wobble
    lat = min(max(lat, -G.LAT_SCALAR_CLIP), G.LAT_SCALAR_CLIP)
    delta = (params["b1"] * math.sin(2 * math.pi * prog / 53.0 + i * 2.3)
             + params["b2"] * math.sin(2 * math.pi * prog / 26.0 + i * 0.7))
    return lat, delta


def smoothed_theta(index):
    x0, y0 = G.track_point(index - 1.5)[:2]
    x1, y1 = G.track_point(index + 1.5)[:2]
    return math.atan2(y1 - y0, x1 - x0)


def pos_from(t, i, deaths, lat_scalar, delta):
    """与 game_lite._bean_pose 同构的构图（走廊闪避+钳制一致），供三方位置 RMSE 对比。"""
    prog = t * G.SNAKE_SPEED_CELLS
    idx0 = prog + G.slot_ahead(i)
    theta = smoothed_theta(idx0)
    x, y = G.track_point(idx0 + delta)[:2]
    lx, ly = G.lane_dir(theta)
    lat_scalar = min(max(lat_scalar, -G.LAT_SCALAR_CLIP), G.LAT_SCALAR_CLIP)
    bx, by = G.head_pass_boost(t, i)
    x = min(max(x + lx * lat_scalar + bx, -0.5), G.COLS - 1 + 0.5)
    y = min(max(y + ly * lat_scalar + by, -0.5), G.ROWS - 1 + 0.5)
    return x, y


def build_records(seeds, deaths_override=None, params_fn=None, params_seed=None):
    """生成样本：features 全部取基线量（与 shipped 推理同构），目标取专家残差。"""
    records = []
    for seed in seeds:
        if params_fn is not None:
            params = params_fn(seed)
        elif params_seed is not None:
            params = expert_params(params_seed)
        else:
            params = expert_params(seed)
        deaths = params["deaths"] if deaths_override is None else deaths_override
        steps = int(G.PLAY_SECONDS / SAMPLE_DT)
        for k in range(steps):
            t = round(k * SAMPLE_DT, 6)
            for i in range(len(G.BEANS)):
                if t >= deaths.get(i, float("inf")):
                    continue
                idx0 = t * G.SNAKE_SPEED_CELLS + G.slot_ahead(i)
                theta = smoothed_theta(idx0)
                x_track = G.track_point(idx0)[0]
                lat_e, delta_e = expert_lat_delta(t, i, theta, x_track, params)
                lat_b = G.baseline_lateral(t, i, theta, x_track)
                records.append({
                    "seed": seed, "t": t, "i": i, "theta": theta, "x_track": x_track,
                    "features": G.bean_features(t, i, deaths),
                    "target_resid": lat_e - lat_b, "target_delta": delta_e,
                    "expert_lat": lat_e, "expert_delta": delta_e,
                    "baseline_lat": lat_b, "deaths": deaths,
                })
    return records


# ------------------------------------------------------------- 训练
def train_numpy(xtr, ytr, xval, yval):
    import numpy as np

    rng = np.random.RandomState(12345)
    inp, hid, out = xtr.shape[1], HIDDEN, ytr.shape[1]
    W1 = rng.randn(inp, hid) * math.sqrt(2.0 / (inp + hid)); b1 = np.zeros(hid)
    W2 = rng.randn(hid, out) * math.sqrt(2.0 / (hid + out)); b2 = np.zeros(out)
    params = [W1, b1, W2, b2]
    m = [np.zeros_like(p) for p in params]; v = [np.zeros_like(p) for p in params]
    lr, epochs = 0.008, 400
    best = (float("inf"), [p.copy() for p in params])
    for epoch in range(1, epochs + 1):
        H = np.tanh(xtr @ W1 + b1)
        O = H @ W2 + b2
        D = (O - ytr) * (2.0 / O.size)
        gW2 = H.T @ D; gb2 = D.sum(axis=0)
        dH = (D @ W2.T) * (1 - H * H)
        gW1 = xtr.T @ dH; gb1 = dH.sum(axis=0)
        grads = [gW1, gb1, gW2, gb2]
        for j in range(4):
            m[j] = 0.9 * m[j] + 0.1 * grads[j]
            v[j] = 0.999 * v[j] + 0.001 * grads[j] ** 2
            mh = m[j] / (1 - 0.9 ** epoch); vh = v[j] / (1 - 0.999 ** epoch)
            params[j] -= lr * mh / (np.sqrt(vh) + 1e-8)
        W1, b1, W2, b2 = params
        if epoch % 20 == 0 or epoch == epochs:
            ov = np.tanh(xval @ W1 + b1) @ W2 + b2
            rmse = float(np.sqrt(np.mean((ov - yval) ** 2)))
            if rmse < best[0]:
                best = (rmse, [p.copy() for p in params])
    W1, b1, W2, b2 = best[1]
    return {"W1": W1.tolist(), "b1": b1.tolist(), "W2": W2.tolist(), "b2": b2.tolist(),
            "input_dim": inp, "hidden_dim": hid, "output_dim": out,
            "trainer": "numpy-adam", "epochs": epochs, "best_val_rmse": best[0]}


def train_pure(records):
    """无 numpy 回退：固定随机投影 tanh 特征 + 岭回归解输出层（纯标准库）。"""
    rng = random.Random(12345)
    inp = len(records[0]["features"]); hid = HIDDEN; out = 2
    scale = math.sqrt(2.0 / (inp + hid))
    W1 = [[rng.gauss(0, scale) for _ in range(hid)] for _ in range(inp)]
    b1 = [0.0] * hid
    A, Y = [], []
    for r in records:
        h = []
        for j in range(hid):
            s = b1[j] + sum(r["features"][k] * W1[k][j] for k in range(inp))
            h.append(math.tanh(s))
        A.append(h + [1.0]); Y.append([r["target_resid"], r["target_delta"]])
    dim = hid + 1
    lam = 1.0
    M = [[0.0] * dim for _ in range(dim)]; B = [[0.0] * out for _ in range(dim)]
    for h, y in zip(A, Y):
        for a in range(dim):
            for b in range(dim):
                M[a][b] += h[a] * h[b]
            for o in range(out):
                B[a][o] += h[a] * y[o]
    for a in range(dim):
        M[a][a] += lam
    aug = [M[r] + B[r] for r in range(dim)]
    for col in range(dim):
        piv = max(range(col, dim), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        pv = aug[col][col]
        for r in range(dim):
            if r != col and aug[r][col] != 0.0:
                f = aug[r][col] / pv
                for cc in range(col, dim + out):
                    aug[r][cc] -= f * aug[col][cc]
    W2 = [[aug[r][dim + o] / aug[r][r] for o in range(out)] for r in range(hid)]
    b2 = [aug[hid][dim + o] / aug[hid][hid] for o in range(out)]
    return {"W1": W1, "b1": b1, "W2": W2, "b2": b2,
            "input_dim": inp, "hidden_dim": hid, "output_dim": out,
            "trainer": "pure-python-ridge", "epochs": 0, "best_val_rmse": None}


# ------------------------------------------------------------- 评估
def evaluate_full(records, predictor):
    """评估一条路径：predictor(record)->(resid,delta) 未钳制输出；钳制口径同 shipped。"""
    sq_base = sq_model = 0.0; cnt = 0
    lat_sq = {"base": 0.0, "model": 0.0}; del_sq = {"base": 0.0, "model": 0.0}
    steps = {"base": [], "model": [], "expert": []}
    prev = {}
    arc_min_pair = arc_min_head = euclid_min_pair = euclid_min_head = float("inf")
    by_time = {}
    for r in records:
        t, i, deaths = r["t"], r["i"], r["deaths"]
        pred = predictor(r) or (0.0, 0.0)
        resid_c = min(max(pred[0], -G.MODEL_LAT_RESID_CLIP), G.MODEL_LAT_RESID_CLIP)
        del_m = min(max(pred[1], -G.MODEL_AHEAD_DELTA_CLIP), G.MODEL_AHEAD_DELTA_CLIP)
        lat_m = r["baseline_lat"] + resid_c
        p_base = pos_from(t, i, deaths, r["baseline_lat"], 0.0)
        p_model = pos_from(t, i, deaths, lat_m, del_m)
        p_exp = pos_from(t, i, deaths, r["expert_lat"], r["expert_delta"])
        sq_base += (p_base[0] - p_exp[0]) ** 2 + (p_base[1] - p_exp[1]) ** 2
        sq_model += (p_model[0] - p_exp[0]) ** 2 + (p_model[1] - p_exp[1]) ** 2
        lat_sq["base"] += r["target_resid"] ** 2
        lat_sq["model"] += (resid_c - r["target_resid"]) ** 2
        del_sq["base"] += r["target_delta"] ** 2
        del_sq["model"] += (del_m - r["target_delta"]) ** 2
        for name, pos in (("base", p_base), ("model", p_model), ("expert", p_exp)):
            key = (r["seed"], i, name)
            if key in prev:
                steps[name].append(math.hypot(pos[0] - prev[key][0], pos[1] - prev[key][1]))
            prev[key] = pos
        by_time.setdefault((r["seed"], t), {})[i] = (p_model, del_m)
        cnt += 1
    for (seed, t), beans in by_time.items():
        prog = t * G.SNAKE_SPEED_CELLS
        hx, hy = G.track_point(prog)[:2]
        items = sorted(beans.items())
        for i, (pos, d) in items:
            arc_min_head = min(arc_min_head, G.slot_ahead(i) + d)
            euclid_min_head = min(euclid_min_head,
                                  math.hypot((pos[0] - hx) * G.CELL, (pos[1] - hy) * G.CELL))
        for a in range(len(items)):
            for b in range(a + 1, len(items)):
                (ia, pa), (ib, pb) = items[a], items[b]
                arc_min_pair = min(arc_min_pair,
                                   abs((G.slot_ahead(ia) + beans[ia][1])
                                       - (G.slot_ahead(ib) + beans[ib][1])))
                euclid_min_pair = min(euclid_min_pair,
                                      math.hypot((pa[0][0] - pb[0][0]) * G.CELL,
                                                 (pa[0][1] - pb[0][1]) * G.CELL))

    def pct(vals, q):
        if not vals:
            return float("nan")
        s = sorted(vals)
        return s[min(len(s) - 1, int(q * len(s)))]

    n = max(cnt, 1)
    return {
        "n": cnt,
        "pos_rmse_base": math.sqrt(sq_base / n),
        "pos_rmse_model": math.sqrt(sq_model / n),
        "lat_rmse_base": math.sqrt(lat_sq["base"] / n),
        "lat_rmse_model": math.sqrt(lat_sq["model"] / n),
        "ahead_rmse_base": math.sqrt(del_sq["base"] / n),
        "ahead_rmse_model": math.sqrt(del_sq["model"] / n),
        "step_p99_base": pct(steps["base"], 0.99),
        "step_p99_model": pct(steps["model"], 0.99),
        "step_p99_expert": pct(steps["expert"], 0.99),
        "arc_min_pair_cells": arc_min_pair,
        "arc_min_head_cells": arc_min_head,
        "euclid_min_pair_px": euclid_min_pair,
        "euclid_min_head_px": euclid_min_head,
    }


def hard_gate(metrics):
    """硬门禁全项（test 口径）：比值+弧长+欧氏+步长，缺一不启用该路径。"""
    ratio = metrics["pos_rmse_model"] / metrics["pos_rmse_base"] if metrics["pos_rmse_base"] else 9e9
    checks = {
        "ratio_le_0.70": ratio <= GATE_RATIO,
        "arc_pair_ge_1.8": metrics["arc_min_pair_cells"] >= 1.8,
        "arc_head_ge_2.3": metrics["arc_min_head_cells"] >= 2.3,
        "euclid_pair_ge_16px": metrics["euclid_min_pair_px"] >= 16.0,
        "euclid_head_ge_15px": metrics["euclid_min_head_px"] >= 15.0,
        "step_p99_le_1.15x_expert": metrics["step_p99_model"] <= 1.15 * metrics["step_p99_expert"],
    }
    return all(checks.values()), ratio, checks


def rounded(weights):
    def r6(x):
        return round(float(x), 6)
    return {
        "W1": [[r6(v) for v in row] for row in weights["W1"]],
        "b1": [r6(v) for v in weights["b1"]],
        "W2": [[r6(v) for v in row] for row in weights["W2"]],
        "b2": [r6(v) for v in weights["b2"]],
        "input_dim": weights["input_dim"], "hidden_dim": weights["hidden_dim"],
        "output_dim": weights["output_dim"],
    }


def _fmt_metrics(label, m):
    return ("%s n=%d posRMSE base=%.4f model=%.4f ratio=%.3f | lat %.4f/%.4f ahead %.4f/%.4f"
            " | stepP99 base=%.3f model=%.3f expert=%.3f | arcPairMin=%.2f arcHeadMin=%.2f"
            " euclidPairMin=%.1fpx euclidHeadMin=%.1fpx"
            % (label, m["n"], m["pos_rmse_base"], m["pos_rmse_model"],
               m["pos_rmse_model"] / m["pos_rmse_base"],
               m["lat_rmse_base"], m["lat_rmse_model"], m["ahead_rmse_base"],
               m["ahead_rmse_model"], m["step_p99_base"], m["step_p99_model"],
               m["step_p99_expert"], m["arc_min_pair_cells"], m["arc_min_head_cells"],
               m["euclid_min_pair_px"], m["euclid_min_head_px"]))


def main(argv=None):
    ap = argparse.ArgumentParser(description="离线训练/择优豆子残差模型（MLP vs 解析调制）")
    ap.add_argument("--out", default=bean_model.WEIGHTS_PATH)
    ap.add_argument("--eval-only", action="store_true",
                    help="只复评已存权重：不改写文件，校验 bytes 元数据")
    args = ap.parse_args(argv)

    test_records = build_records(TEST_SEEDS)
    ood_records = build_records(OOD_SEEDS, params_fn=expert_params_ood)
    shipped_records = build_records([SHIPPED_EVAL_SEED],
                                    deaths_override=dict(G.DEATH_TIMES),
                                    params_seed=SHIPPED_EVAL_SEED)
    if args.eval_only:
        with open(args.out, "rb") as fh:
            raw = fh.read()
        weights = json.loads(raw.decode("utf-8"))
        trainer_note = "eval-only（已存权重 train=%s）" % weights.get("trainer")
        stored_bytes = weights.get("bytes")
        if stored_bytes != len(raw):
            print("BYTES-MISMATCH: 元数据 bytes=%s 实际文件 %d 字节" % (stored_bytes, len(raw)))
            bytes_ok = False
        else:
            bytes_ok = True
    else:
        bytes_ok = True
        train_records = build_records(TRAIN_SEEDS)
        val_records = build_records(VAL_SEEDS)
        try:
            import numpy as np
            xtr = np.array([r["features"] for r in train_records], dtype=np.float64)
            ytr = np.array([[r["target_resid"], r["target_delta"]] for r in train_records])
            xval = np.array([r["features"] for r in val_records], dtype=np.float64)
            yval = np.array([[r["target_resid"], r["target_delta"]] for r in val_records])
            weights = train_numpy(xtr, ytr, xval, yval)
        except ImportError:
            weights = train_pure(train_records)
        trainer_note = weights["trainer"]
    weights = rounded(weights)

    def pred_mlp(r):
        return bean_model.predict(r["features"], weights)

    def pred_analytic(r):
        return G.analytic_residual(r["t"], r["i"], r["theta"], r["x_track"])

    predictors = {"mlp": pred_mlp, "analytic": pred_analytic}
    results = {}
    for path, pred in predictors.items():
        results[path] = {
            "test": evaluate_full(test_records, pred),
            "ood": evaluate_full(ood_records, pred),
            "shipped_config": evaluate_full(shipped_records, pred),
        }
        for split in ("test", "ood", "shipped_config"):
            print(_fmt_metrics("[%s/%s]" % (path, split), results[path][split]))
    if args.eval_only:
        passed, ratio, checks = hard_gate(results["mlp"]["test"])
        print("trainer:", trainer_note, "| bytes_ok:", bytes_ok)
        print("MLP-GATE:", "PASS" if (passed and bytes_ok) else "FAIL", "ratio=%.3f" % ratio, checks)
        return 0 if (passed and bytes_ok) else 3

    gates = {}
    for path in predictors:
        ok, ratio, checks = hard_gate(results[path]["test"])
        gates[path] = {"passed": ok, "ratio": ratio, "checks": checks}
    candidates = [p for p in predictors if gates[p]["passed"]]
    winner = None
    if candidates:
        candidates.sort(key=lambda p: gates[p]["ratio"])
        winner = candidates[0]
        # 比值接近时优先解析路径（更简单、无训练依赖、OOD 更稳健）
        if (len(candidates) > 1 and "analytic" in candidates
                and gates["analytic"]["ratio"] - gates[winner]["ratio"] <= 0.02):
            winner = "analytic"
    payload = dict(weights)
    payload.update({
        "version": 1, "activation": "mlp_residual",
        "enabled": winner == "mlp",
        "features": G.FEATURE_NAMES,
        "clip": {"lat_resid": G.MODEL_LAT_RESID_CLIP, "ahead_delta": G.MODEL_AHEAD_DELTA_CLIP,
                 "lateral_scalar": G.LAT_SCALAR_CLIP},
        "trainer": trainer_note,
        "gate": {"threshold_ratio": GATE_RATIO, "winner": winner,
                 "paths": {p: {"passed": gates[p]["passed"], "ratio": round(gates[p]["ratio"], 4),
                               "checks": gates[p]["checks"]} for p in predictors}},
        "metrics": {p: {split: {k: (round(v, 4) if isinstance(v, float) else v)
                                for k, v in results[p][split].items()}
                        for split in results[p]} for p in predictors},
    })
    # bytes 定点：先写估值再迭代到与文件实际字节（含尾换行）一致
    payload["bytes"] = 0
    for _ in range(6):
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        actual = len(text.encode("utf-8"))
        if payload["bytes"] == actual:
            break
        payload["bytes"] = actual
    if payload["bytes"] >= 20 * 1024:
        payload["enabled"] = False
        payload["gate"]["winner"] = None
        payload["gate"]["size_ok"] = False
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        payload["bytes"] = len(text.encode("utf-8"))
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print("trainer:", trainer_note)
    print("权重: %s (%d bytes, enabled=%s, winner=%s)"
          % (args.out, payload["bytes"], payload["enabled"], winner))
    print("GATE:", gates)
    return 0 if winner else 3


if __name__ == "__main__":
    sys.exit(main())
