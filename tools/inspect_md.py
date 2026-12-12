#!/usr/bin/env python3
"""查看 1(1).md 里的代码块结构。"""
import pathlib

s = pathlib.Path(r"D:\Users\ovo\Downloads\1(1).md").read_text(encoding="utf-8")
print("total lines:", len(s.splitlines()))
fence = "```"
print("python blocks:", s.count(fence + "python"))
print("all fences:", s.count(fence))
lines = s.splitlines()
for i, line in enumerate(lines):
    if line.strip() == fence + "python":
        ctx = [x for x in lines[max(0, i - 10):i] if x.strip().startswith("#")]
        print("block at line", i + 1, "->", ctx[-1] if ctx else "(none)")
