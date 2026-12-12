#!/usr/bin/env python3
"""从 1(1).md 提取两个 python 代码块，落地到 web/make_page.py 和 scripts/scene_v3.py。

提取前备份当前文件到 .backup-before-visuals/。
"""
import pathlib
import shutil

ROOT = pathlib.Path(__file__).resolve().parent.parent
MD = pathlib.Path(r"D:\Users\ovo\Downloads\1(1).md")
BACKUP = ROOT / ".backup-before-visuals"

lines = MD.read_text(encoding="utf-8").splitlines()
blocks = []
cur = None
for line in lines:
    if line.strip() == "```python":
        cur = []
        continue
    if line.strip() == "```" and cur is not None:
        blocks.append("\n".join(cur))
        cur = None
        continue
    if cur is not None:
        cur.append(line)

print("extracted blocks:", [len(b) for b in blocks])
assert len(blocks) == 2, "expected 2 python blocks"

BACKUP.mkdir(exist_ok=True)
targets = [ROOT / "web" / "make_page.py", ROOT / "scripts" / "scene_v3.py"]
for target, block in zip(targets, blocks):
    if target.exists():
        shutil.copy2(target, BACKUP / target.name)
        print("backed up", target.name)
    target.write_text(block + "\n", encoding="utf-8", newline="\n")
    print("wrote", target, len(block), "chars")
