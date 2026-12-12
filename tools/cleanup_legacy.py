#!/usr/bin/env python3
"""一次性清理：把旧引擎与失效工具移到 .legacy-backup/，并更新 .gitignore。

旧方案（蛇形轨道 + 模型残差驱动豆子）已被新方案取代：
  scripts/snk_solver.py（最优吃格寻路）+ scripts/bean_arena.py（独立 2D 鬼抓人）。
"""
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
LEGACY = ROOT / ".legacy-backup"

FILES = [
    "scripts/game_lite.py",
    "scripts/bean_model.py",
    "scripts/bean_model_weights.json",
    "scripts/train_bean_model.py",
    "bean_model_report.md",
    "tools/preview_frames.py",
    "tools/probe_head.py",
    "tools/patch_calls.py",
    "tools/clean_repo.py",
    "tools/test_web_perf.js",
    "tools/test_deaths.js",
    "tools/verify_web.py",
    "tools/preview.html",
]
DIRS = ["scripts/game"]


def main():
    LEGACY.mkdir(exist_ok=True)
    moved = 0
    for rel in FILES:
        src = ROOT / rel
        if src.exists():
            dst = LEGACY / pathlib.Path(rel).name
            shutil.move(str(src), str(dst))
            moved += 1
            print("moved", rel, "->", dst.name)
    for rel in DIRS:
        src = ROOT / rel
        if src.exists():
            dst = LEGACY / pathlib.Path(rel).name
            if dst.exists():
                shutil.rmtree(dst, ignore_errors=True)
            shutil.move(str(src), str(dst))
            moved += 1
            print("moved dir", rel, "->", dst.name)

    gi = ROOT / ".gitignore"
    text = gi.read_text(encoding="utf-8")
    add = []
    for pat in (".backup-before-rewrite/", ".legacy-backup/", "xunyyds-export.zip"):
        if pat not in text:
            add.append(pat)
    if add:
        text = text.rstrip("\n") + "\n\n# 本地备份/导出产物（不入库）\n" + "\n".join(add) + "\n"
        gi.write_text(text, encoding="utf-8", newline="\n")
        print("gitignore added:", add)
    print("moved", moved, "items")


if __name__ == "__main__":
    main()
