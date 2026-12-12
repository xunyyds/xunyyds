#!/usr/bin/env python3
"""场景自检门禁：校验最优吃格蛇路径、独立 2D 豆子竞技场与 SVG 双主题产物。"""

import json
import os
import re
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import bean_arena as A  # noqa: E402
import scene_v3 as S  # noqa: E402
import snk_solver as SNK  # noqa: E402


def _load_data():
    for rel in ("build/data.json", "data.example.json"):
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                d = json.load(fh)
            d.setdefault("snake_color", "#f97316")
            return d, rel
    raise FileNotFoundError("缺少 build/data.json 或 data.example.json")


def run_checks(data):
    failures = []
    grid = SNK.extract_grid(data)
    snk = SNK.solve_snk(grid)
    if not snk["cleared"]:
        failures.append("贪吃蛇未能清空所有贡献格")
    for a, b in zip(snk["path"], snk["path"][1:]):
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) != 1:
            failures.append("贪吃蛇路径非四邻接: %s -> %s" % (a, b))
            break

    w = S._load_weights()
    arena = A.simulate_arena(seed=20261202, weights=w)
    if arena["winner"] not in ("hunter", "runners"):
        failures.append("豆子局未分出胜负")
    if arena["winner"] == "hunter":
        if any(b["alive"] and not b["is_hunter"] for b in arena["beans"]):
            failures.append("鬼胜但仍有逃跑者存活")
    else:
        if arena["beans"][arena["hunter_idx"]]["alive"]:
            failures.append("逃跑者胜但抓人者未死亡")

    for theme in ("light", "dark"):
        svg = S.render(data, theme)
        try:
            root = ET.fromstring(svg)
        except ET.ParseError as exc:
            failures.append("%s SVG 解析失败: %s" % (theme, exc))
            continue
        if root.get("viewBox") != "0 0 %d %d" % (S.WIDTH, S.HEIGHT):
            failures.append("%s viewBox 不符" % theme)
        if "<script" in svg or "var(" in svg:
            failures.append("%s SVG 含非法 script 或 var(" % theme)
        for req in ("headrun", "bodyrun", "bean0", "bean1", "bean2", "bean3", "podium-in"):
            if "@keyframes " + req not in svg:
                failures.append("%s 缺 @keyframes %s" % (theme, req))
        if not re.search(r"更新于", svg):
            failures.append("%s 缺少更新时间" % theme)
    return failures, snk, arena


def main():
    data, src = _load_data()
    failures, snk, arena = run_checks(data)
    print("check_scene(%s): snk_steps=%d eaten=%d/%d | arena_winner=%s dur=%.2fs" % (
        src, len(snk["path"]), len(snk["eaten_at"]), snk["total_targets"],
        arena["winner"], arena["duration"]
    ))
    if failures:
        for f in failures:
            print("FAIL:", f)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
