#!/usr/bin/env python3
"""验证导出 zip 自包含：解压到临时目录后能直接构建、自检、生成网页并通过 node 测试。"""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
ZIP = ROOT / "xunyyds-export.zip"


def run(cmd, cwd, label):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", shell=isinstance(cmd, str))
    ok = r.returncode == 0
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    tail = out[-300:] if out else ""
    print(("[OK]   " if ok else "[FAIL] ") + label + ("  " + tail.replace("\n", " | ") if not ok else ""))
    return ok


def main():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="export-check-"))
    try:
        with zipfile.ZipFile(ZIP) as zf:
            zf.extractall(tmp)

        results = []
        results.append(run("mkdir build 2>nul & copy data.example.json build\\data.json >nul",
                           tmp, "准备示例数据"))
        if not (tmp / "build" / "data.json").exists():
            shutil.copy(tmp / "data.example.json", tmp / "build" / "data.json")
            results[-1] = True
            print("[OK]   准备示例数据（python 兜底）")

        results.append(run([sys.executable, "scripts/build.py", "--offline", "--no-page"],
                           tmp, "离线构建 SVG"))
        results.append(run([sys.executable, "tools/check_scene.py"], tmp, "场景自检"))
        results.append(run([sys.executable, "web/make_page.py"], tmp, "生成网页版"))
        results.append(run(["node", "tools/test_web.js"], tmp, "网页脚本/模型/寻路/渲染验证"))
        results.append(run([sys.executable, "scripts/train_bean_policy.py", "--eval-only"],
                           tmp, "训练产物纯 Python 复算"))

        ok = all(results)
        print("\n" + ("PASS  zip 自包含可跑通" if ok else "FAIL  有步骤未通过"))
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
