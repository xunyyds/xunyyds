#!/usr/bin/env python3
"""豆子移动残差模型：纯标准库推理（math.tanh），无 numpy/torch、无联网、无随机数。

结构：input_dim → hidden(tanh) → 2（横向残差格数, 弧长修正格数）。
权重由 scripts/train_bean_model.py 离线训练，存 scripts/bean_model_weights.json（6 位小数）。
本模块只做确定性纯函数推理；权重缺失/损坏/未启用时 predict() 返回 None，
调用方（game_lite）据此回退到解析基线，行为完全确定可复现。
"""

import json
import math
import os

WEIGHTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "bean_model_weights.json")

_cache = {"loaded": False, "weights": None}


def load_weights(path=None):
    """读取并缓存权重；失败返回 None（调用方回退解析基线）。结果确定。"""
    if path is None and _cache["loaded"]:
        return _cache["weights"]
    weights = None
    try:
        with open(path or WEIGHTS_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
        # 结构自检：版本/激活路径/维度全对齐才启用，不一致回退基线不崩渲染。
        if data.get("version") != 1 or data.get("activation") != "mlp_residual":
            raise ValueError("weights version/activation 不符")
        inp = data["input_dim"]
        hid = data["hidden_dim"]
        out = data["output_dim"]
        w1, b1, w2, b2 = data["W1"], data["b1"], data["W2"], data["b2"]
        assert len(w1) == inp and all(len(r) == hid for r in w1)
        assert len(b1) == hid and len(w2) == hid
        assert all(len(r) == out for r in w2) and len(b2) == out
        assert data.get("enabled", False) is True
        weights = data
    except Exception:  # noqa: BLE001 - 推理侧宁可回退基线，不崩构建
        weights = None
    if path is None:
        _cache["loaded"] = True
        _cache["weights"] = weights
    return weights


def predict(features, weights=None):
    """features → (横向残差, 弧长修正)；无可用模型时返回 None。纯函数。"""
    w = weights if weights is not None else load_weights()
    if w is None:
        return None
    if len(features) != w["input_dim"]:
        return None
    hidden = []
    for j in range(w["hidden_dim"]):
        s = w["b1"][j]
        for k, x in enumerate(features):
            s += x * w["W1"][k][j]
        hidden.append(math.tanh(s))
    out = []
    for j in range(w["output_dim"]):
        s = w["b2"][j]
        for k, h in enumerate(hidden):
            s += h * w["W2"][k][j]
        out.append(s)
    return out[0], out[1]
