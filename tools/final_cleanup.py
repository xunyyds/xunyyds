#!/usr/bin/env python3
"""收尾清理：删除 pip 临时目录、旧实验权重，更新 .gitignore。"""
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent

# 1) 删除 pip-unpack-* 临时目录（numpy 安装失败残留）
removed = 0
for p in ROOT.glob("pip-unpack-*"):
    if p.is_dir():
        shutil.rmtree(p, ignore_errors=True)
        removed += 1
print("removed pip-unpack dirs:", removed)

# 2) 删除未上线的实验权重（保留 scripts/bean_policy_weights.json）
for name in ("bean_policy_weights_evo.json", "bean_policy_weights_fast_evo.json",
             "bean_policy_weights_gpu1.json", "bean_policy_weights_gpu_fast.json"):
    p = ROOT / "scripts" / name
    if p.exists():
        p.unlink()
        print("removed", name)

# 3) .gitignore 补实验目录
gi = ROOT / ".gitignore"
text = gi.read_text(encoding="utf-8")
add = []
for pat in (".exp-muse/", ".venv/", "*.json.bak"):
    if pat not in text:
        add.append(pat)
if add:
    text = text.rstrip("\n") + "\n\n# 本地实验/虚拟环境（不入库）\n" + "\n".join(add) + "\n"
    gi.write_text(text, encoding="utf-8", newline="\n")
    print("gitignore added:", add)
