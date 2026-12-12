#!/usr/bin/env python3
"""打包「该入库的全部文件」为 zip（含 PROMPT.md），排除构建产物与临时目录。

入库文件 = git 已跟踪文件 + 本次新增且应入库的文件。
排除：build/、__pycache__/、*.pyc、.git/、.agent-teams/、.edge-profile*/
"""
import fnmatch
import pathlib
import subprocess
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "xunyyds-export.zip"

EXCLUDE_DIRS = {"build", "__pycache__", ".git", ".agent-teams",
                ".edge-profile", ".edge-profile2", ".edge-debug-profile"}
EXCLUDE_PATTERNS = ["*.pyc", "*.zip", ".DS_Store"]

# 本次新增、应入库的文件（未跟踪）
EXTRA = [
    "PROMPT.md",
    "TRAINING.md",
    "scripts/snk_solver.py",
    "scripts/bean_arena.py",
    "scripts/bean_policy_weights.json",
    "scripts/train_bean_policy.py",
    "scripts/train_bean_policy_gpu.py",
    "scripts/train_from_player_data.py",
    "scripts/player_demo_data.json",
    "scripts/train_grpo.py",
    "scripts/train_scaled.py",
    "scripts/use_weight.py",
    "scripts/evolve_bean_policy.py",
    "scripts/bean_policy_weights_grpo.json",
    "scripts/bean_policy_weights_h48.json",
    "scripts/bean_policy_weights_h64.json",
    "scripts/bean_policy_weights_h64_grpo.json",
    "web/make_page.py",
    "web/index.html",
    "tools/make_preview.py",
    "tools/tune_arena.py",
    "tools/tune_2d.py",
    "tools/tune_band.py",
    "tools/tune_runner.py",
    "tools/compare_weights.py",
    "tools/record_player_games.py",
    "tools/dagger_v2.py",
    "tools/diag_degenerate.py",
    "tools/diag_stuck.py",
    "tools/cleanup_legacy.py",
    "tools/final_cleanup.py",
    "tools/test_web.js",
    "tools/pack_export.py",
    "tools/verify_export.py",
]


def tracked():
    # core.quotepath=false：避免中文文件名被转义成 \346\217\220... 导致漏包
    r = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    return [line.strip() for line in r.stdout.splitlines() if line.strip()]


def should_skip(rel: str) -> bool:
    parts = pathlib.PurePosixPath(rel).parts
    if any(p in EXCLUDE_DIRS for p in parts):
        return True
    return any(fnmatch.fnmatch(parts[-1], pat) for pat in EXCLUDE_PATTERNS)


def main():
    files = set(tracked()) | set(EXTRA)
    kept = sorted(f for f in files if (ROOT / f).is_file() and not should_skip(f))
    skipped = sorted(f for f in files if (ROOT / f).is_file() and should_skip(f))

    if OUT.exists():
        OUT.unlink()
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel in kept:
            zf.write(ROOT / rel, rel)
        # 示例数据：build/ 被排除，但离线构建需要它；单独放一份便于对方直接跑通
        sample = ROOT / "build" / "data.json"
        if sample.is_file():
            zf.write(sample, "data.example.json")
            kept.append("data.example.json")

    size = OUT.stat().st_size
    print("packed %d files -> %s (%.1f KB)" % (len(kept), OUT.name, size / 1024))
    if skipped:
        print("skipped:", ", ".join(skipped))
    print("\n".join(kept))


if __name__ == "__main__":
    main()
