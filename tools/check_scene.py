#!/usr/bin/env python3
"""场景几何自检：豆子间距、是否越界、豆子到蛇身/蛇头的最近距离。"""

import json
import math
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, "scripts")

import scene  # noqa: E402


def main():
    layout = scene.Layout()
    length = scene.path_length(layout.points)
    print("蛇头轨迹 %.1f px，速度 %.1f px/s（%.1f 格/秒）"
          % (length, length / scene.DURATION, length / scene.DURATION / scene.CELL))
    print("被唤醒的格子：%d / %d" % (len(layout.hits), scene.COLS * scene.ROWS))

    span = int(round(scene.SNAKE_BODY_PCT / 100.0 * layout.count))
    bean_min, head_min, body_min = 1e9, 1e9, 1e9
    outside = 0
    for i in range(scene.FRAMES):
        t = i / float(scene.FRAMES)
        pts = [(layout.bean_frames[k][i][0], layout.bean_frames[k][i][1])
               for k in range(len(scene.BEANS))]
        head = layout.head_frames[i][:2]
        idx = int((t % 1.0) * layout.count)
        body = [layout.points[(idx - k) % layout.count] for k in range(span + 1)]
        for a in range(len(pts)):
            for b in range(a + 1, len(pts)):
                bean_min = min(bean_min, math.hypot(pts[a][0] - pts[b][0],
                                                    pts[a][1] - pts[b][1]))
        for x, y in pts:
            head_min = min(head_min, math.hypot(x - head[0], y - head[1]))
            body_min = min(body_min, min(math.hypot(x - bx, y - by) for bx, by in body))
            if not (scene.GRID_X + 5 <= x <= scene.GRID_X + scene.GRID_W - 5
                    and scene.GRID_Y + 4 <= y <= scene.GRID_Y + scene.GRID_H - 4):
                outside += 1

    print("豆子之间最小距离 %.1f px（下限 %.1f）" % (bean_min, scene.BEAN_MIN_GAP - 2))
    print("豆子到蛇头最近 %.1f px，到蛇身最近 %.1f px" % (head_min, body_min))
    print("几乎贴边的采样点：%d 个" % outside)

    for k, bean in enumerate(scene.BEANS):
        speeds = []
        for i in range(scene.FRAMES):
            ax, ay = layout.bean_frames[k][i][:2]
            bx, by = layout.bean_frames[k][(i + 1) % scene.FRAMES][:2]
            speeds.append(math.hypot(bx - ax, by - ay) * scene.FRAMES / scene.DURATION)
        print("%s 路径 %.0f px，速度 %.1f~%.1f px/s（基准 %.1f）"
              % (bean["name"], scene.path_length(layout.beans[k]), min(speeds),
                 max(speeds), length / scene.DURATION))

    data = json.load(open("build/data.json", encoding="utf-8"))
    data["snake_color"] = "#3ddc84"
    for key, svg in scene.render(data).items():
        root = ET.fromstring(svg)
        print("%s: %d bytes, viewBox=%s" % (key, len(svg), root.get("viewBox")))
        if 'fill="var(' in svg or 'stroke="var(' in svg:
            print("  ❌ 属性里用了 var()")
        if "<script" in svg:
            print("  ❌ 存在 script")
    return 0


if __name__ == "__main__":
    sys.exit(main())
