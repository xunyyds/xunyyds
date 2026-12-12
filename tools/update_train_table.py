#!/usr/bin/env python3
"""补丁：更新 web/make_page.py 里 TRAIN_HISTORY 表为统一口径的真实对比数据。"""
import pathlib

P = pathlib.Path(__file__).resolve().parent.parent / "web" / "make_page.py"
src = P.read_text(encoding="utf-8")

old = """const TRAIN_HISTORY = [
  { name: \"原始专家+监督\",   toward: 19.4, win: 55,  dur: 12.3, cap: 2.25, current: false },
  { name: \"危险态+加权\",     toward: 6.8,  win: 63,  dur: 10.7, cap: 2.10, current: false },
  { name: \"前瞻专家 h=0.35\", toward: 2.8,  win: 94,  dur: 9.7,  cap: null, current: false },
  { name: \"前瞻 h=0.22\",     toward: 6.5,  win: 20,  dur: 12.0, cap: 1.17, current: false },
  { name: \"前瞻+前瞻鬼\",     toward: 3.55, win: 13,  dur: 11.7, cap: 0.40, current: true  },
];"""

new = """const TRAIN_HISTORY = [
  { name: \"原始专家 seed42\",   toward: 7.55, win: 44,  dur: 11.89, cap: 1.86, current: false },
  { name: \"前瞻老师(h0.22)\",   toward: 6.48, win: 20,  dur: 12.03, cap: 1.17, current: false },
  { name: \"前瞻+前瞻鬼\",       toward: 3.55, win: 6,   dur: 11.09, cap: 0.20, current: false },
  { name: \"彩票 seed6 (当前)\", toward: 5.61, win: 54,  dur: 12.21, cap: 2.14, current: true  },
  { name: \"彩票 seed6 (B集)\",  toward: 5.85, win: 66,  dur: 12.01, cap: 2.44, current: false },
];"""

if old not in src:
    raise SystemExit("TRAIN_HISTORY block not found")
src = src.replace(old, new)
P.write_text(src, encoding="utf-8", newline="\n")
print("updated TRAIN_HISTORY in make_page.py")
