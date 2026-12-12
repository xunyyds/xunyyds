#!/usr/bin/env python3
"""切换上线权重：python scripts/use_weight.py <权重文件>。

自动校验维度与网络结构，备份当前权重后覆盖 scripts/bean_policy_weights.json。
"""
import json
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LIVE = ROOT / "scripts" / "bean_policy_weights.json"

# 候选权重目录（CLI 传文件名即可）
CANDIDATES = ROOT / "scripts"


def main():
    if len(sys.argv) < 2:
        print("用法: python scripts/use_weight.py <权重文件路径>")
        print("候选权重:", ", ".join(p.name for p in ROOT.glob("bean_policy_weights*.json")))
        return 1
    src = pathlib.Path(sys.argv[1])
    if not src.is_absolute():
        src = ROOT / src          # 相对仓库根目录
    if not src.is_file() and not sys.argv[1].startswith(("/", "\\")) and "/" not in sys.argv[1] and "\\" not in sys.argv[1]:
        src = CANDIDATES / sys.argv[1]   # 纯文件名 → scripts/ 下
    if not src.is_file():
        print("文件不存在:", src)
        return 1

    d = json.load(open(src, encoding="utf-8"))
    for key in ("input_dim", "hidden_dim", "output_dim", "W1", "b1", "W2", "b2"):
        if key not in d:
            print("权重缺少字段:", key)
            return 1
    hidden = d["hidden_dim"]
    if len(d["W1"]) != hidden or len(d["W1"][0]) != d["input_dim"]:
        print("W1 维度不符")
        return 1
    if len(d["W2"]) != d["output_dim"] or len(d["W2"][0]) != hidden:
        print("W2 维度不符")
        return 1

    if LIVE.exists():
        shutil.copy2(LIVE, LIVE.with_suffix(".json.bak"))
    shutil.copy2(src, LIVE)
    print("已上线:", src.name, "(hidden=%d, %d 参数)" %
          (hidden, hidden * 24 + hidden + 3 * hidden + 3))
    print("备份: bean_policy_weights.json.bak")
    return 0


if __name__ == "__main__":
    sys.exit(main())
