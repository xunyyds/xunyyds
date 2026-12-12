#!/usr/bin/env python3
"""一条命令构建个人主页的全部产物。

    python scripts/build.py                # 联网采集 + 渲染
    python scripts/build.py --offline      # 用已有 build/data.json 渲染（本地预览）
    python tools/rasterize.py build/scene.svg build/qa/scene.png --at 12.5  # 定帧抽查

产物：
    build/scene.svg  build/scene-dark.svg        贡献格子动画
    build/stats.svg  build/stats-dark.svg        活跃度统计卡片
    build/langs.svg  build/langs-dark.svg        语言板块卡片
    build/data.json                              本次采集的原始数据
    stats.md                                     完整统计文档（回到仓库根目录）
"""

import argparse
import json
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

# 主色调色板。刻意避开绿色系：贡献格子本身就是一片绿，
# 蛇再用绿色就跟背景糊在一起了。默认按种子确定性挑选（见 pick_snake_color），
# 同一输入重复构建产物字节可复现；显式 --color / 环境变量优先。
PALETTE = [
    "#ef4444",
    "#f97316",
    "#eab308",
    "#f43f5e",
    "#3b82f6",
    "#8b5cf6",
    "#ec4899",
]

THEME_NAMES = ("light", "dark")


def log(message):
    print("[build] " + message, file=sys.stderr)


def validate_snake_color(value, source):
    """主色统一校验（#rrggbb）：任何来源不合法即拒绝，禁止注入 CSS/属性。"""
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("snake_color 不合法（来源=%s，须 #rrggbb）: %r" % (source, value))
    return value


def pick_snake_color(explicit=None, seed=20261202):
    """选一个主色：命令行 > 环境变量 SNAKE_COLOR > 种子确定性挑选（三路皆校验）。"""
    if explicit:
        return validate_snake_color(explicit, "--color")
    env = (os.environ.get("SNAKE_COLOR") or "").strip()
    if env:
        return validate_snake_color(env, "SNAKE_COLOR")
    return random.Random(seed).choice(PALETTE)


def load_data(path, offline, allow_stale=False):
    """采集数据；--offline 直接读盘，--allow-stale 才允许用旧数据顶替。"""
    import gh_data

    if offline:
        with open(path, encoding="utf-8") as fh:
            log("离线模式，复用 " + path)
            return json.load(fh)

    try:
        data = gh_data.collect()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        log("数据已更新：" + path)
        return data
    except Exception as exc:  # noqa: BLE001 - 采集失败要能降级
        if allow_stale and os.path.exists(path):
            log("采集失败，按 --allow-stale 沿用上次数据：%s" % exc)
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        # 默认不拿旧数据顶着发布：宁可这次任务红掉，也不要让页面挂着旧数字冒充新数据
        raise RuntimeError("数据采集失败，本次构建中止：%s" % exc) from exc


def write_svg(path, content):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description="构建个人主页全部产物")
    parser.add_argument("--offline", action="store_true", help="不联网，复用 build/data.json")
    parser.add_argument("--data", default=os.path.join(ROOT, "build", "data.json"))
    parser.add_argument("--out", default=os.path.join(ROOT, "build"))
    parser.add_argument("--stats-page", default=os.path.join(ROOT, "stats.md"))
    parser.add_argument("--color", default=None, help="指定贪吃蛇主色，例如 #3ddc84")
    parser.add_argument("--seed", type=int, default=20261202,
                        help="确定性种子（主色挑选与场景渲染共用，默认 20261202）")
    parser.add_argument("--no-page", action="store_true", help="不生成 stats.md")
    parser.add_argument(
        "--allow-stale",
        action="store_true",
        help="采集失败时允许沿用 build/data.json 里的旧数据",
    )
    args = parser.parse_args(argv)

    data = load_data(args.data, args.offline, args.allow_stale)
    if data.get("snake_color") is not None:
        validate_snake_color(data["snake_color"], "data.json")
    data["snake_color"] = pick_snake_color(args.color, seed=args.seed)
    log("贪吃蛇主色 " + data["snake_color"])

    import card_langs
    import card_stats
    import scene_v3

    cards = {
        "scene": {name: scene_v3.render(data, name, seed=args.seed) for name in THEME_NAMES},
        "stats": {name: card_stats.render(data, name) for name in THEME_NAMES},
        "langs": {name: card_langs.render(data, name) for name in THEME_NAMES},
    }

    written = []
    for key, themed in cards.items():
        for name in THEME_NAMES:
            suffix = "" if name == "light" else "-dark"
            written.append(write_svg(os.path.join(args.out, key + suffix + ".svg"), themed[name]))

    if not args.no_page:
        import stats_page

        page = stats_page.render(data)
        with open(args.stats_page, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(page)
        written.append(args.stats_page)

    for path in written:
        log("wrote %s (%d bytes)" % (os.path.relpath(path, ROOT), os.path.getsize(path)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
