#!/usr/bin/env python3
"""验证新页面包含 3 个 bug 修复与关键新特性。"""
import pathlib

s = pathlib.Path("web/index.html").read_text(encoding="utf-8")
checks = {
    "画布几何修复 CELL=12/GRID_X=44": "CELL = 12, GAP = 3" in s and "GRID_X = 44" in s,
    "固定步长 FIXED_DT=0.05": "FIXED_DT = 0.05" in s,
    "JS逃跑者道具过滤对齐": 'it.kind === "boost" || it.kind === "shield" || it.kind === "ghost"' in s,
    "24神经元热力条": "neuronStrip" in s,
    "触控摇杆": "joyBase" in s and "pointerdown" in s,
    "错误横幅": "errBanner" in s,
    "prefers-reduced-motion": "prefers-reduced-motion" in s,
    "训练数据面板": "TRAIN_HISTORY" in s,
    "中点压缩注释(scene_v3)": "midpoint" in pathlib.Path("scripts/scene_v3.py").read_text(encoding="utf-8").lower()
    or "prun" in pathlib.Path("scripts/scene_v3.py").read_text(encoding="utf-8").lower(),
}
for k, v in checks.items():
    print(("PASS  " if v else "FAIL  ") + k)
print("all pass:", all(checks.values()))
