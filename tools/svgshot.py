#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受限 SVG -> PNG 光栅化器（只依赖标准库 + Pillow），用于本地审查卡片布局。

仓库里的卡片 SVG 都是自己生成器产出的受限子集，这个脚本只实现那部分：

    <svg width height viewBox>、<defs><style>（CSS 类与 --变量）
    <rect x y width height rx fill style stroke>
    <ellipse cx cy rx ry fill>、<circle cx cy r fill>
    <path d="M... L... Z" fill stroke stroke-width>
    <line x1 y1 x2 y2 stroke>
    <text x y class text-anchor fill>中文</text>
    <g transform="translate(x y) rotate(deg)">（可嵌套，顺序叠加）
    <animateMotion>（忽略，静态版由生成器的 --at 定帧给出真实坐标）

用法：
    python tools/svgshot.py build/scene.svg build/qa/scene.png --scale 2
    python tools/svgshot.py build/scene.svg build/qa/scene.png --scale 2 --stats
    python tools/svgshot.py build/scene-dark.svg build/qa/scene-dark.png --bg dark

设计取舍：
  * 抗锯齿：内部按 --ss（默认 2）超采样绘制，再用 LANCZOS 缩到目标尺寸；
    因此 --scale 1 也有平滑边缘，--scale 2 相当于 4 倍画布。
  * 颜色解析不到（含 var() 查不到、非法值）一律用洋红 #ff00ff 顶上，
    并在 stderr 汇总列出，方便一眼发现渲染链路的漏洞。
  * 半透明（fill-opacity / stroke-opacity / opacity / <g opacity>）走离屏图层
    再 alpha 合成，避免直接写 RGBA 画布把底色冲掉。
"""

import argparse
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter

from PIL import Image, ImageChops, ImageDraw, ImageFont

# Windows 控制台默认是 GBK，这里统一按 UTF-8 输出，避免中文变成乱码
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass

MAGENTA = (255, 0, 255, 255)


# ------------------------------------------------------------------ 基础工具
_NUMERIC = re.compile(r"^[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$")
_UNIT = re.compile(
    r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*"
    r"(px|pt|pc|mm|cm|in|em|ex|%)?$"
)
# 1 单位等于多少 CSS px
_UNIT_PX = {
    None: 1.0,
    "px": 1.0,
    "pt": 96.0 / 72.0,
    "pc": 16.0,
    "mm": 96.0 / 25.4,
    "cm": 96.0 / 2.54,
    "in": 96.0,
}


def local(tag):
    """去掉 ElementTree 的 {namespace} 前缀。"""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def fnum(value, default=0.0):
    """宽松地读一个数字。"""
    if value is None:
        return default
    m = _UNIT.match(str(value).strip())
    if not m:
        return default
    try:
        return float(m.group(1))
    except ValueError:
        return default


def length(value, default=0.0, font_size=12.0, warn=None):
    """读长度，px/pt/pc/mm/cm/in/em/ex 换算成 px；% 不支持。"""
    if value is None:
        return default
    text = str(value).strip()
    if not text:
        return default
    m = _UNIT.match(text)
    if not m:
        if warn:
            warn("无法解析的长度 %r，按 %g 处理" % (text, default))
        return default
    number = float(m.group(1))
    unit = m.group(2)
    if unit == "%":
        if warn:
            warn("不支持百分比长度 %r，按 %g 处理" % (text, default))
        return default
    if unit in ("em", "ex"):
        return number * font_size * (1.0 if unit == "em" else 0.5)
    return number * _UNIT_PX[unit]


# ------------------------------------------------------------------ 颜色
NAMED_COLORS = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "red": (255, 0, 0),
    "green": (0, 128, 0),
    "lime": (0, 255, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "orange": (255, 165, 0),
    "purple": (128, 0, 128),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "silver": (192, 192, 192),
    "maroon": (128, 0, 0),
    "olive": (128, 128, 0),
    "teal": (0, 128, 128),
    "aqua": (0, 255, 255),
    "navy": (0, 0, 128),
    "fuchsia": (255, 0, 255),
    "magenta": (255, 0, 255),
    "pink": (255, 192, 203),
    "brown": (165, 42, 42),
    "darkgray": (169, 169, 169),
    "lightgray": (211, 211, 211),
}

_VAR_CALL = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*(?:\([^()]*\)[^()]*)*))?\)")


def subst_vars(value, variables, depth=0):
    """把 var(--x[, fallback]) 递归替换成真实值；查不到返回 None。"""
    if value is None:
        return None
    text = str(value).strip()
    if "var(" not in text:
        return text
    if depth > 12:
        return None

    def repl(match):
        name = match.group(1)
        if name in variables:
            got = subst_vars(variables[name], variables, depth + 1)
            if got is not None:
                return got
        fallback = match.group(2)
        if fallback is not None:
            got = subst_vars(fallback, variables, depth + 1)
            return got if got is not None else ""
        return "\0MISSING:" + name

    out = _VAR_CALL.sub(repl, text)
    if "\0MISSING" in out:
        return None
    return out


_HEX = re.compile(r"^#([0-9a-fA-F]{3,8})$")
_RGB = re.compile(r"^rgba?\(([^)]*)\)$", re.I)


def parse_color(value, variables, warn=None, current_color=(0, 0, 0)):
    """颜色字符串 -> (r,g,b,a)；'none' 返回 None（不绘制）；解析失败返回洋红。"""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    text = subst_vars(raw, variables)
    if text is None:
        if warn:
            warn("颜色里的变量无法解析：%s" % raw)
        return MAGENTA
    text = text.strip()
    low = text.lower()
    if low in ("none", ""):
        return None
    if low == "transparent":
        return (0, 0, 0, 0)
    if low == "currentcolor":
        return current_color + (255,)
    if low.startswith("url("):
        if warn:
            warn("不支持渐变/图案引用：%s" % raw)
        return MAGENTA

    m = _HEX.match(text)
    if m:
        digits = m.group(1)
        if len(digits) in (3, 4):
            digits = "".join(ch * 2 for ch in digits)
        try:
            if len(digits) == 6:
                return (
                    int(digits[0:2], 16),
                    int(digits[2:4], 16),
                    int(digits[4:6], 16),
                    255,
                )
            if len(digits) == 8:
                return (
                    int(digits[0:2], 16),
                    int(digits[2:4], 16),
                    int(digits[4:6], 16),
                    int(digits[6:8], 16),
                )
        except ValueError:
            pass
        if warn:
            warn("颜色格式不认识：%s" % raw)
        return MAGENTA

    m = _RGB.match(text)
    if m:
        bits = [b.strip() for b in m.group(1).replace("/", " ").split(",")]
        parts = []
        for bit in bits:
            if bit.endswith("%"):
                parts.append(float(bit[:-1]) / 100.0)
            else:
                parts.append(float(bit))
        try:
            if len(parts) == 3:
                r, g, b = [max(0, min(255, int(round(v)))) for v in parts]
                return (r, g, b, 255)
            if len(parts) == 4:
                r, g, b = [max(0, min(255, int(round(v)))) for v in parts[:3]]
                alpha = parts[3]
                if alpha <= 1.0:
                    alpha *= 255.0
                return (r, g, b, max(0, min(255, int(round(alpha)))))
        except ValueError:
            pass
        if warn:
            warn("颜色格式不认识：%s" % raw)
        return MAGENTA

    if low in NAMED_COLORS:
        return NAMED_COLORS[low] + (255,)

    if warn:
        warn("颜色无法解析：%s" % raw)
    return MAGENTA


# ------------------------------------------------------------------ CSS
def strip_comments(css):
    out = []
    i = 0
    n = len(css)
    while i < n:
        if css.startswith("/*", i):
            j = css.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(css[i])
            i += 1
    return "".join(out)


def parse_declarations(body):
    """`a:b;c:d` -> {'a': 'b', 'c': 'd'}；跳过引号里的分号。"""
    decls = {}
    chunks = []
    buf = []
    quote = None
    for ch in body:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in "\"'":
            quote = ch
            buf.append(ch)
            continue
        if ch == ";":
            chunks.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    chunks.append("".join(buf))
    for chunk in chunks:
        if ":" not in chunk:
            continue
        name, _, val = chunk.partition(":")
        name = name.strip().lower()
        val = val.strip()
        if name:
            decls[name] = val
    return decls


class Rule(object):
    __slots__ = ("selector", "parts", "decls", "order", "spec")

    def __init__(self, selector, parts, decls, order, spec):
        self.selector = selector
        self.parts = parts
        self.decls = decls
        self.order = order
        self.spec = spec


def parse_selector(selector):
    """支持 tag / .cls / #id / tag.cls / * / :root 与后代组合；其余返回 None。"""
    sel = selector.strip()
    if not sel:
        return None
    if sel in (":root", "html"):
        return [("root", frozenset(), frozenset())]
    if sel == "*":
        return [("*", frozenset(), frozenset())]
    chunks = [c for c in re.split(r"\s*>\s*|\s+", sel) if c]
    parts = []
    for chunk in chunks:
        if ":" in chunk or "[" in chunk:
            return None  # 伪类 / 属性选择器不在子集内
        m = re.match(r"^([A-Za-z][\w-]*|\*)?((?:[.#][\w-]+)*)$", chunk)
        if not m:
            return None
        tag = m.group(1)
        if tag == "*":
            tag = "*"
        rest = m.group(2) or ""
        ids = frozenset(re.findall(r"#([\w-]+)", rest))
        classes = frozenset(re.findall(r"\.([\w-]+)", rest))
        parts.append((tag, classes, ids))
    return parts or None


def selector_specificity(parts):
    spec = 0
    for tag, classes, ids in parts:
        spec += 100 * len(ids) + 10 * len(classes)
        if tag not in (None, "*", "root"):
            spec += 1
    return spec


def parse_stylesheet(css):
    """扫出所有规则；@keyframes / @media 整块丢弃。"""
    css = strip_comments(css)
    rules = []
    order = 0
    i = 0
    n = len(css)
    buf = []
    while i < n:
        ch = css[i]
        if ch == "{":
            selector = "".join(buf).strip()
            buf = []
            depth = 1
            j = i + 1
            start = j
            while j < n and depth:
                if css[j] == "{":
                    depth += 1
                elif css[j] == "}":
                    depth -= 1
                j += 1
            body = css[start : j - 1]
            if not selector.startswith("@"):
                decls = parse_declarations(body)
                for one in selector.split(","):
                    one = one.strip()
                    if not one:
                        continue
                    parts = parse_selector(one)
                    rules.append(Rule(one, parts, decls, order, 0))
                    if parts is not None:
                        rules[-1].spec = selector_specificity(parts)
                    order += 1
            i = j
        else:
            buf.append(ch)
            i += 1
    return rules


def node_matches(part, node):
    tag, classes, ids = part
    node_tag, node_classes, node_ids, is_root = node
    if tag == "root":
        return is_root
    if tag == "*":
        return True
    if tag is not None and tag != node_tag:
        return False
    if classes and not classes <= node_classes:
        return False
    if ids and not ids <= node_ids:
        return False
    return True


def selector_matches(parts, stack):
    """stack 是当前元素路径（含祖先，最后一个是当前元素）；组合符按后代近似。"""
    index = len(stack) - 1
    if not node_matches(parts[-1], stack[index]):
        return False
    index -= 1
    for part in reversed(parts[:-1]):
        while index >= 0 and not node_matches(part, stack[index]):
            index -= 1
        if index < 0:
            return False
        index -= 1
    return True


# ------------------------------------------------------------------ 变换矩阵
# (a, b, c, d, e, f)：x' = a*x + c*y + e，y' = b*x + d*y + f
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)

_TRANSFORM_CALL = re.compile(
    r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)", re.I
)


def mat_mul(m1, m2):
    """m1 ∘ m2：先应用 m2，再应用 m1。"""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def mat_apply(mat, x, y):
    a, b, c, d, e, f = mat
    return (a * x + c * y + e, b * x + d * y + f)


def mat_scale(mat):
    """矩阵里 1 个用户单位 => 多少设备像素（取两个方向的均值意义不大，用 x 轴长度）。"""
    return math.hypot(mat[0], mat[1]) or 1.0


def parse_transform(text):
    """按书写顺序叠加：translate 先、rotate 后 => M = T · R。"""
    if not text:
        return IDENTITY
    matrix = IDENTITY
    for name, raw_args in _TRANSFORM_CALL.findall(text):
        nums = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", raw_args)]
        key = name.lower()
        if key == "matrix" and len(nums) >= 6:
            step = tuple(nums[:6])
        elif key == "translate":
            tx = nums[0] if nums else 0.0
            ty = nums[1] if len(nums) > 1 else 0.0
            step = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif key == "scale":
            sx = nums[0] if nums else 1.0
            sy = nums[1] if len(nums) > 1 else sx
            step = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif key == "rotate":
            deg = nums[0] if nums else 0.0
            rad = math.radians(deg)
            cos_a, sin_a = math.cos(rad), math.sin(rad)
            step = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(nums) >= 3:
                cx, cy = nums[1], nums[2]
                step = mat_mul(
                    mat_mul((1.0, 0.0, 0.0, 1.0, cx, cy), step),
                    (1.0, 0.0, 0.0, 1.0, -cx, -cy),
                )
        elif key == "skewx":
            step = (1.0, 0.0, math.tan(math.radians(nums[0] if nums else 0.0)), 1.0, 0.0, 0.0)
        elif key == "skewy":
            step = (1.0, math.tan(math.radians(nums[0] if nums else 0.0)), 0.0, 1.0, 0.0, 0.0)
        else:
            continue
        matrix = mat_mul(matrix, step)
    return matrix


def is_axis_aligned(mat):
    return abs(mat[1]) < 1e-6 and abs(mat[2]) < 1e-6


def is_pure_scale_translate(mat):
    return is_axis_aligned(mat)


# ------------------------------------------------------------------ 路径
_CMD_LETTERS = set("MmZzLlHhVvCcSsQqTtAa")
_PATH_TOKEN = re.compile(
    r"[MmZzLlHhVvCcSsQqTtAa]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
)
_PATH_ARGC = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}


def _cubic_points(p0, p1, p2, p3, steps=16):
    out = []
    for k in range(1, steps + 1):
        t = k / float(steps)
        mt = 1.0 - t
        out.append(
            (
                mt ** 3 * p0[0] + 3 * mt * mt * t * p1[0] + 3 * mt * t * t * p2[0] + t ** 3 * p3[0],
                mt ** 3 * p0[1] + 3 * mt * mt * t * p1[1] + 3 * mt * t * t * p2[1] + t ** 3 * p3[1],
            )
        )
    return out


def _quad_points(p0, p1, p2, steps=12):
    out = []
    for k in range(1, steps + 1):
        t = k / float(steps)
        mt = 1.0 - t
        out.append(
            (
                mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0],
                mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1],
            )
        )
    return out


def parse_path(d, warn=None):
    """把 d 展平成若干子路径：[(points, closed), ...]。曲线按折线采样。"""
    tokens = _PATH_TOKEN.findall(d or "")
    subpaths = []
    current = []
    pos = (0.0, 0.0)
    start = (0.0, 0.0)
    last_ctrl = None
    cmd = None
    i = 0
    total = len(tokens)
    while i < total:
        token = tokens[i]
        if token in _CMD_LETTERS:
            cmd = token
            i += 1
            if cmd in "Zz":
                if current:
                    subpaths.append((current, True))
                    current = []
                pos = start
                last_ctrl = None
                cmd = None
                continue
            continue
        if cmd is None:
            i += 1
            continue
        if not _NUMERIC.match(token):
            i += 1
            continue
        key = cmd.upper()
        need = _PATH_ARGC[key]
        if i + need > total:
            break
        try:
            args = [float(v) for v in tokens[i : i + need]]
        except ValueError:
            break
        i += need
        rel = cmd.islower()
        dx, dy = (pos[0], pos[1]) if rel else (0.0, 0.0)

        if key == "M":
            pos = (args[0] + dx, args[1] + dy)
            if current:
                subpaths.append((current, False))
            current = [pos]
            start = pos
            last_ctrl = None
            cmd = "l" if rel else "L"  # 后续隐式重复变成直线
        elif key == "L":
            pos = (args[0] + dx, args[1] + dy)
            current.append(pos)
            last_ctrl = None
        elif key == "H":
            pos = (args[0] + dx, pos[1])
            current.append(pos)
            last_ctrl = None
        elif key == "V":
            pos = (pos[0], args[0] + dy)
            current.append(pos)
            last_ctrl = None
        elif key == "C":
            p1 = (args[0] + dx, args[1] + dy)
            p2 = (args[2] + dx, args[3] + dy)
            p3 = (args[4] + dx, args[5] + dy)
            current.extend(_cubic_points(pos, p1, p2, p3))
            pos, last_ctrl = p3, p2
        elif key == "S":
            p1 = (
                (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1])
                if last_ctrl
                else pos
            )
            p2 = (args[0] + dx, args[1] + dy)
            p3 = (args[2] + dx, args[3] + dy)
            current.extend(_cubic_points(pos, p1, p2, p3))
            pos, last_ctrl = p3, p2
        elif key == "Q":
            p1 = (args[0] + dx, args[1] + dy)
            p2 = (args[2] + dx, args[3] + dy)
            current.extend(_quad_points(pos, p1, p2))
            pos, last_ctrl = p2, p1
        elif key == "T":
            p1 = (
                (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1])
                if last_ctrl
                else pos
            )
            p2 = (args[0] + dx, args[1] + dy)
            current.extend(_quad_points(pos, p1, p2))
            pos, last_ctrl = p2, p1
        elif key == "A":
            # 弧线没有实现，用直线近似（会在 stderr 提示）
            if warn:
                warn("path 的 A（弧线）命令未实现，用直线近似")
            pos = (args[5] + dx, args[6] + dy)
            current.append(pos)
            last_ctrl = None
    if current:
        subpaths.append((current, False))
    return subpaths


def flatten_circle(cx, cy, rx, ry, steps=64):
    out = []
    for k in range(steps):
        ang = 2.0 * math.pi * k / steps
        out.append((cx + rx * math.cos(ang), cy + ry * math.sin(ang)))
    return out


def rounded_rect_outline(x, y, w, h, r, steps=6):
    """圆角矩形轮廓（顺时针，起点在左侧中点上方），用于变换后的多边形绘制。"""
    x1, y1 = x + w, y + h
    r = max(0.0, min(r, w / 2.0, h / 2.0))
    if r <= 1e-9:
        return [(x, y), (x1, y), (x1, y1), (x, y1)]
    pts = []
    # 左上角：180° -> 270°
    for k in range(steps + 1):
        ang = math.pi + 0.5 * math.pi * k / steps
        pts.append((x + r + r * math.cos(ang), y + r + r * math.sin(ang)))
    for k in range(steps + 1):
        ang = 1.5 * math.pi + 0.5 * math.pi * k / steps
        pts.append((x1 - r + r * math.cos(ang), y + r + r * math.sin(ang)))
    for k in range(steps + 1):
        ang = 0.5 * math.pi * k / steps
        pts.append((x1 - r + r * math.cos(ang), y1 - r + r * math.sin(ang)))
    for k in range(steps + 1):
        ang = 0.5 * math.pi + 0.5 * math.pi * k / steps
        pts.append((x + r + r * math.cos(ang), y1 - r + r * math.sin(ang)))
    return pts


def polyline_length(points, closed=False):
    total = 0.0
    pts = list(points)
    if closed and len(pts) > 1 and pts[0] != pts[-1]:
        pts = pts + [pts[0]]
    for i in range(len(pts) - 1):
        total += math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
    return total


def dash_segments(points, pattern, closed=False, offset=0.0):
    """按 stroke-dasharray 把折线切成若干段（pattern 与 offset 都已是同一单位）。"""
    pts = list(points)
    if closed and len(pts) > 1 and pts[0] != pts[-1]:
        pts = pts + [pts[0]]
    if len(pts) < 2 or not pattern:
        return [pts]
    total = sum(pattern)
    if total <= 0:
        return [pts]

    # dashoffset：正数表示图案整体前移，等价于从折线里先吃掉 offset 长度
    skip = offset % total if offset else 0.0
    index = 0
    while skip > 1e-9:
        if skip >= pattern[index]:
            skip -= pattern[index]
            index = (index + 1) % len(pattern)
        else:
            break
    remaining = pattern[index] - skip
    on = index % 2 == 0

    out = []
    current = [pts[0]] if on else []
    for i in range(len(pts) - 1):
        ax, ay = pts[i]
        bx, by = pts[i + 1]
        seg_len = math.hypot(bx - ax, by - ay)
        if seg_len <= 1e-9:
            continue
        pos = 0.0
        while pos < seg_len - 1e-9:
            step = min(remaining, seg_len - pos)
            pos += step
            remaining -= step
            t = pos / seg_len
            px = ax + (bx - ax) * t
            py = ay + (by - ay) * t
            if on:
                current.append((px, py))
            if remaining <= 1e-9:
                if on and len(current) > 1:
                    out.append(current)
                index = (index + 1) % len(pattern)
                on = index % 2 == 0
                remaining = pattern[index]
                current = [(px, py)] if on else []
    if on and len(current) > 1:
        out.append(current)
    return out


# ------------------------------------------------------------------ 字体
FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
# 常规 -> 粗体 的候选链；中文字形优先，缺字再回退
FONT_FILES_REGULAR = ["msyh.ttc", "segoeui.ttf", "simhei.ttf", "simsun.ttc", "arial.ttf"]
FONT_FILES_BOLD = ["msyhbd.ttc", "segoeuib.ttf", "simhei.ttf", "arialbd.ttf"]


class FontBook(object):
    """按 (粗体, 像素大小) 缓存字体；整条链都失败才退回 load_default()。"""

    def __init__(self, warn=None, verbose=False):
        self.warn = warn
        self.verbose = verbose
        self.cache = {}
        self.resolved = {}
        self.fallback_used = False

    def _candidates(self, bold):
        names = FONT_FILES_BOLD if bold else FONT_FILES_REGULAR
        paths = [os.path.join(FONT_DIR, name) for name in names]
        other = FONT_FILES_REGULAR if bold else FONT_FILES_BOLD
        paths += [os.path.join(FONT_DIR, name) for name in other]
        return paths

    def get(self, size, bold=False):
        px = max(1, int(round(size)))
        key = (bool(bold), px)
        if key in self.cache:
            return self.cache[key]
        font = None
        for path in self._candidates(bool(bold)):
            if not os.path.exists(path):
                continue
            try:
                font = ImageFont.truetype(path, px)
                self.resolved[key] = path
                break
            except (OSError, ValueError):
                continue
        if font is None:
            try:
                font = ImageFont.load_default(size=px)
            except TypeError:
                font = ImageFont.load_default()
            if not self.fallback_used:
                self.fallback_used = True
                if self.warn:
                    self.warn("找不到系统字体，已退回 ImageFont.load_default()（中文会变方块）")
        self.cache[key] = font
        return font


# ------------------------------------------------------------------ 渲染器
INHERITABLE = frozenset(
    [
        "fill",
        "fill-opacity",
        "fill-rule",
        "stroke",
        "stroke-width",
        "stroke-opacity",
        "stroke-linecap",
        "stroke-linejoin",
        "stroke-dasharray",
        "stroke-dashoffset",
        "font-size",
        "font-weight",
        "font-style",
        "font-family",
        "text-anchor",
        "letter-spacing",
        "color",
        "visibility",
        "white-space",
    ]
)
PRESENTATION_ATTRS = tuple(INHERITABLE) + ("opacity",)

# defs 里的东西由别处处理；动画节点在静态图里直接忽略
SKIP_TAGS = frozenset(
    [
        "defs",
        "style",
        "title",
        "desc",
        "metadata",
        "animate",
        "animatemotion",
        "animatetransform",
        "set",
        "mpath",
        "symbol",
        "clippath",
        "mask",
        "lineargradient",
        "radialgradient",
        "filter",
        "pattern",
        "marker",
    ]
)


class Renderer(object):
    def __init__(self, vb_width, vb_height, canvas_w, canvas_h, device_scale, ss):
        self.vb_width = vb_width
        self.vb_height = vb_height
        self.canvas_w = canvas_w
        self.canvas_h = canvas_h
        self.scale = device_scale
        self.ss = ss
        self.sup = device_scale * ss
        self.image = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.image)
        self.warnings = Counter()
        self.usage = Counter()
        self.rules = []
        self.fonts = FontBook(warn=self.warn, verbose=False)

    # ---------------------------------------------------------- 诊断
    def warn(self, message):
        self.warnings[message] += 1

    def report(self, stream=sys.stderr):
        if not self.warnings:
            return
        print("[svgshot] 渲染警告：", file=stream)
        for message, count in sorted(self.warnings.items(), key=lambda kv: -kv[1]):
            print("  - %s%s" % (message, (" ×%d" % count) if count > 1 else ""), file=stream)

    # ---------------------------------------------------------- 样式
    def collect_styles(self, root):
        css_chunks = []
        for node in root.iter():
            if local(node.tag) == "style":
                css_chunks.append(node.text or "")
        self.rules = parse_stylesheet("\n".join(css_chunks))
        for rule in self.rules:
            if rule.parts is None:
                self.warn("不支持的 CSS 选择器（已忽略）：%s" % rule.selector)

    def resolve_style(self, el, parent_style, parent_vars, stack):
        style = {k: v for k, v in parent_style.items() if k in INHERITABLE}
        variables = dict(parent_vars)
        for name in PRESENTATION_ATTRS:
            raw = el.get(name)
            if raw is not None:
                style[name] = raw
        matched = [
            rule
            for rule in self.rules
            if rule.parts is not None and selector_matches(rule.parts, stack)
        ]
        matched.sort(key=lambda r: (r.spec, r.order))
        for rule in matched:
            for name, value in rule.decls.items():
                if name.startswith("--"):
                    resolved = subst_vars(value, variables)
                    if resolved is not None:
                        variables[name] = resolved
                else:
                    style[name] = value
        for name, value in parse_declarations(el.get("style") or "").items():
            if name.startswith("--"):
                resolved = subst_vars(value, variables)
                if resolved is not None:
                    variables[name] = resolved
            else:
                style[name] = value
        return style, variables

    # ---------------------------------------------------------- 颜色/尺寸
    def current_color(self, style, variables):
        got = parse_color(style.get("color"), variables)
        return (got[0], got[1], got[2]) if got else (0, 0, 0)

    def paint(self, style, key, variables, default_none=True):
        raw = style.get(key)
        if raw is None:
            return None
        cur = self.current_color(style, variables)
        return parse_color(raw, variables, warn=self.warn, current_color=cur)

    def alpha_of(self, style, key, variables):
        raw = style.get(key)
        if raw is None:
            return 1.0
        text = subst_vars(raw, variables)
        if text is None:
            self.warn("%s 里的变量无法解析：%s" % (key, raw))
            return 1.0
        text = text.strip()
        try:
            if text.endswith("%"):
                return max(0.0, min(1.0, float(text[:-1]) / 100.0))
            return max(0.0, min(1.0, float(text)))
        except ValueError:
            self.warn("%s 无法解析：%s" % (key, raw))
            return 1.0

    def font_size(self, style):
        raw = style.get("font-size")
        if raw is None:
            return 12.0
        return length(raw, 12.0, 12.0, warn=self.warn)

    # ---------------------------------------------------------- 底层绘制
    def _composite_layer(self, painter, bbox, alpha=1.0):
        """在 bbox 范围内开一个离屏图层画东西，再 alpha 合成回主画布。"""
        x0 = max(0, int(math.floor(bbox[0])))
        y0 = max(0, int(math.floor(bbox[1])))
        x1 = min(self.image.width, int(math.ceil(bbox[2])))
        y1 = min(self.image.height, int(math.ceil(bbox[3])))
        if x1 <= x0 or y1 <= y0:
            return
        layer = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
        painter(ImageDraw.Draw(layer), -x0, -y0)
        if alpha < 1.0:
            alpha_channel = layer.getchannel("A").point(
                lambda v: int(v * alpha) if v else 0
            )
            layer.putalpha(alpha_channel)
        self.image.alpha_composite(layer, (x0, y0))

    def emit(self, fill, stroke, stroke_width_dev, axis_bbox, painter):
        """按填充/描边的透明度决定是直接画还是走离屏图层。"""
        fill_alpha = (fill[3] / 255.0) if fill else 0.0
        stroke_alpha = (stroke[3] / 255.0) if stroke else 0.0
        if fill and stroke and abs(fill_alpha - stroke_alpha) > 1e-6:
            self._paint_one(fill, None, 0, axis_bbox, painter)
            self._paint_one(None, stroke, stroke_width_dev, axis_bbox, painter)
            return
        alpha = fill_alpha if fill else stroke_alpha
        if fill is None and stroke is None:
            return
        self._paint_one(fill, stroke, stroke_width_dev, axis_bbox, painter, alpha)

    def _paint_one(self, fill, stroke, stroke_width_dev, axis_bbox, painter, alpha=None):
        if alpha is None:
            alpha = (fill[3] / 255.0) if fill else (stroke[3] / 255.0)

        def run(draw, ox, oy):
            painter(draw, ox, oy, fill, stroke, max(1, int(round(stroke_width_dev))) if stroke else 0)

        if alpha >= 0.999:
            run(self.draw, 0, 0)
        else:
            self._composite_layer(run, axis_bbox, alpha)

    # ---------------------------------------------------------- 入口
    def render(self, root):
        self.collect_styles(root)
        base = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        vb = (root.get("viewBox") or "").replace(",", " ").split()
        if len(vb) == 4:
            try:
                vbx, vby, vbw, vbh = [float(v) for v in vb]
            except ValueError:
                vbx, vby, vbw, vbh = 0.0, 0.0, self.vb_width, self.vb_height
        else:
            vbx, vby, vbw, vbh = 0.0, 0.0, self.vb_width, self.vb_height
        if vbw <= 0 or vbh <= 0:
            vbx, vby, vbw, vbh = 0.0, 0.0, self.vb_width, self.vb_height
        kx = self.canvas_w / vbw
        ky = self.canvas_h / vbh
        base = (kx, 0.0, 0.0, ky, -vbx * kx, -vby * ky)

        root_style, root_vars = self.resolve_style(
            root, {}, {}, [("svg", frozenset(), frozenset(), True)]
        )
        root_style = dict(root_style)
        for name in PRESENTATION_ATTRS + ("display",):
            root_style.pop(name, None)
        for child in root:
            if local(child.tag) == "defs":
                continue
            self.walk(child, base, root_style, root_vars, [("svg", frozenset(), frozenset(), True)])
        return self.image

    def walk(self, el, parent_mat, parent_style, parent_vars, stack):
        tag = local(el.tag)
        if tag in SKIP_TAGS:
            return
        classes = frozenset((el.get("class") or "").split())
        ids = frozenset([el.get("id")]) if el.get("id") else frozenset()
        node = (tag, classes, ids, False)
        stack = stack + [node]
        style, variables = self.resolve_style(el, parent_style, parent_vars, stack)

        if (style.get("display") or "").strip().lower() == "none":
            return
        if (style.get("visibility") or "").strip().lower() in ("hidden", "collapse"):
            return

        mat = mat_mul(parent_mat, parse_transform(el.get("transform")))
        opacity = self.alpha_of(style, "opacity", variables)

        if tag == "g":
            self.usage["g"] += 1
            if opacity < 0.999:
                saved_image, saved_draw = self.image, self.draw
                self.image = Image.new("RGBA", saved_image.size, (0, 0, 0, 0))
                self.draw = ImageDraw.Draw(self.image)
                try:
                    for child in el:
                        self.walk(child, mat, style, variables, stack)
                    layer = self.image
                finally:
                    self.image, self.draw = saved_image, saved_draw
                alpha_channel = layer.getchannel("A").point(
                    lambda v: int(v * opacity) if v else 0
                )
                layer.putalpha(alpha_channel)
                saved_image.alpha_composite(layer, (0, 0))
            else:
                for child in el:
                    self.walk(child, mat, style, variables, stack)
            return

        handler = {
            "rect": self.draw_rect,
            "ellipse": self.draw_ellipse,
            "circle": self.draw_ellipse,  # circle 与 ellipse 同一套绘制，靠 tag 分参数
            "line": self.draw_line,
            "path": self.draw_path,
            "polygon": self.draw_polygon,
            "polyline": self.draw_polygon,
            "text": self.draw_text,
        }.get(tag)
        if handler is None:
            self.warn("不支持的标签 <%s>（已跳过）" % tag)
            return
        self.usage[tag] += 1
        handler(el, tag, mat, style, variables)

    # ---------------------------------------------------------- 图形
    def shape_paints(self, el, tag, style, variables):
        """返回 (fill, stroke, stroke_width, stroke_cap, fill_opacity, stroke_opacity)。"""
        has_fill_attr = "fill" in (el.attrib if el is not None else {}) or "fill" in style
        default = None
        if tag in ("rect", "ellipse", "circle", "text", "polygon"):
            default = "black"  # SVG 默认填充黑
        elif not has_fill_attr and style.get("stroke"):
            default = None  # path/line 只描边时按不填充处理，更符合生成器意图
        else:
            default = "black"
        raw_fill = style.get("fill", default)
        fill = parse_color(raw_fill, variables, warn=self.warn) if raw_fill is not None else None
        stroke_raw = style.get("stroke")
        stroke = parse_color(stroke_raw, variables, warn=self.warn) if stroke_raw else None
        stroke_width = 1.0
        if stroke_raw:
            stroke_width = length(style.get("stroke-width"), 1.0, warn=self.warn)
        cap = (style.get("stroke-linecap") or "butt").strip().lower()
        fill_alpha = self.alpha_of(style, "fill-opacity", variables)
        stroke_alpha = self.alpha_of(style, "stroke-opacity", variables)
        if fill is not None:
            fill = (fill[0], fill[1], fill[2], int(round(fill[3] * fill_alpha)))
            if fill[3] <= 0:
                fill = None
        if stroke is not None:
            stroke = (stroke[0], stroke[1], stroke[2], int(round(stroke[3] * stroke_alpha)))
            if stroke[3] <= 0 or stroke_width <= 0:
                stroke = None
        return fill, stroke, stroke_width, cap

    def dash_of(self, el, style, variables, user_length=None):
        """读 stroke-dasharray / stroke-dashoffset，按 pathLength 归一化后返回（用户单位）。"""
        raw = style.get("stroke-dasharray")
        if raw is None:
            return None, 0.0
        text = subst_vars(raw, variables)
        if text is None:
            self.warn("stroke-dasharray 里的变量无法解析：%s" % raw)
            return None, 0.0
        text = text.strip().lower()
        if text in ("", "none"):
            return None, 0.0
        try:
            pattern = [float(v) for v in re.split(r"[\s,]+", text) if v]
        except ValueError:
            self.warn("stroke-dasharray 无法解析：%s" % raw)
            return None, 0.0
        if not pattern or any(v < 0 for v in pattern):
            return None, 0.0
        if not any(v > 0 for v in pattern):
            return None, 0.0
        if len(pattern) == 1:
            pattern = pattern * 2
        if len(pattern) % 2:  # 奇数个值按 SVG 规则重复一遍
            pattern = pattern + pattern

        ratio = 1.0
        declared = el.get("pathLength")
        if declared:
            try:
                declared_value = float(declared)
                if declared_value > 0 and user_length:
                    ratio = user_length / declared_value
            except ValueError:
                self.warn("pathLength 无法解析：%s" % declared)

        pattern = [v * ratio for v in pattern]
        offset = length(style.get("stroke-dashoffset"), 0.0, warn=self.warn) * ratio
        return pattern, offset

    def draw_rect(self, el, tag, mat, style, variables):
        x = length(el.get("x"), 0.0, warn=self.warn)
        y = length(el.get("y"), 0.0, warn=self.warn)
        w = length(el.get("width"), 0.0, warn=self.warn)
        h = length(el.get("height"), 0.0, warn=self.warn)
        if w <= 0 or h <= 0:
            self.warn("<rect> 没有可用的 width/height（CSS 里给尺寸的写法不支持），已跳过")
            return
        rx = el.get("rx")
        ry = el.get("ry")
        radius = length(rx if rx is not None else ry, 0.0, warn=self.warn)
        if ry is not None and rx is not None:
            radius = min(radius, length(ry, 0.0, warn=self.warn))
        radius = max(0.0, min(radius, w / 2.0, h / 2.0))
        fill, stroke, stroke_width, _cap = self.shape_paints(el, tag, style, variables)
        if fill is None and stroke is None:
            return
        scale = mat_scale(mat)
        sw_dev = stroke_width * scale

        if is_axis_aligned(mat) and abs(mat[0] - mat[3]) < 1e-9:
            p0 = mat_apply(mat, x, y)
            p1 = mat_apply(mat, x + w, y + h)
            x0, x1 = sorted((p0[0], p1[0]))
            y0, y1 = sorted((p0[1], p1[1]))
            pad = sw_dev + 2
            bbox = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)

            def painter(draw, ox, oy, fill_c, stroke_c, width):
                box = [x0 + ox, y0 + oy, x1 + ox, y1 + oy]
                if radius > 0:
                    draw.rounded_rectangle(
                        box,
                        radius=radius * scale,
                        fill=fill_c,
                        outline=stroke_c,
                        width=width,
                    )
                else:
                    draw.rectangle(box, fill=fill_c, outline=stroke_c, width=width)

            self.emit(fill, stroke, sw_dev, bbox, painter)
            return

        outline = [mat_apply(mat, px, py) for px, py in rounded_rect_outline(x, y, w, h, radius)]
        pad = sw_dev + 2
        xs = [p[0] for p in outline]
        ys = [p[1] for p in outline]
        bbox = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

        def painter_r(draw, ox, oy, fill_c, stroke_c, width):
            pts = [(px + ox, py + oy) for px, py in outline]
            if fill_c:
                draw.polygon(pts, fill=fill_c)
            if stroke_c:
                draw.line(pts + [pts[0]], fill=stroke_c, width=width, joint="curve")

        self.emit(fill, stroke, sw_dev, bbox, painter_r)

    def draw_ellipse(self, el, tag, mat, style, variables):
        if tag == "circle":
            cx = length(el.get("cx"), 0.0, warn=self.warn)
            cy = length(el.get("cy"), 0.0, warn=self.warn)
            r = length(el.get("r"), 0.0, warn=self.warn)
            rx = ry = r
        else:
            cx = length(el.get("cx"), 0.0, warn=self.warn)
            cy = length(el.get("cy"), 0.0, warn=self.warn)
            rx = length(el.get("rx"), 0.0, warn=self.warn)
            ry = length(el.get("ry"), 0.0, warn=self.warn)
        if rx <= 0 or ry <= 0:
            self.warn("<%s> 没有可用的半径（CSS 里给尺寸的写法不支持），已跳过" % tag)
            return
        fill, stroke, stroke_width, _cap = self.shape_paints(el, tag, style, variables)
        if fill is None and stroke is None:
            return
        scale = mat_scale(mat)
        sw_dev = stroke_width * scale

        if is_axis_aligned(mat):
            p0 = mat_apply(mat, cx - rx, cy - ry)
            p1 = mat_apply(mat, cx + rx, cy + ry)
            x0, x1 = sorted((p0[0], p1[0]))
            y0, y1 = sorted((p0[1], p1[1]))
            pad = sw_dev + 2
            bbox = (x0 - pad, y0 - pad, x1 + pad, y1 + pad)

            def painter(draw, ox, oy, fill_c, stroke_c, width):
                draw.ellipse(
                    [x0 + ox, y0 + oy, x1 + ox, y1 + oy],
                    fill=fill_c,
                    outline=stroke_c,
                    width=width,
                )

            self.emit(fill, stroke, sw_dev, bbox, painter)
            return

        outline = [mat_apply(mat, px, py) for px, py in flatten_circle(cx, cy, rx, ry)]
        pad = sw_dev + 2
        xs = [p[0] for p in outline]
        ys = [p[1] for p in outline]
        bbox = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

        def painter_r(draw, ox, oy, fill_c, stroke_c, width):
            pts = [(px + ox, py + oy) for px, py in outline]
            if fill_c:
                draw.polygon(pts, fill=fill_c)
            if stroke_c:
                draw.line(pts + [pts[0]], fill=stroke_c, width=width, joint="curve")

        self.emit(fill, stroke, sw_dev, bbox, painter_r)

    def draw_line(self, el, tag, mat, style, variables):
        x1 = length(el.get("x1"), 0.0, warn=self.warn)
        y1 = length(el.get("y1"), 0.0, warn=self.warn)
        x2 = length(el.get("x2"), 0.0, warn=self.warn)
        y2 = length(el.get("y2"), 0.0, warn=self.warn)
        stroke_raw = style.get("stroke")
        if not stroke_raw:
            if not el.get("stroke"):
                self.warn("<line> 没有 stroke，按不可见处理")
            return
        _fill, stroke, stroke_width, cap = self.shape_paints(el, tag, style, variables)
        if stroke is None:
            return
        scale = mat_scale(mat)
        sw_dev = stroke_width * scale
        p0 = mat_apply(mat, x1, y1)
        p1 = mat_apply(mat, x2, y2)
        user_len = math.hypot(x2 - x1, y2 - y1)
        pattern, offset = self.dash_of(el, style, variables, user_len)
        pad = sw_dev + 2
        bbox = (
            min(p0[0], p1[0]) - pad,
            min(p0[1], p1[1]) - pad,
            max(p0[0], p1[0]) + pad,
            max(p0[1], p1[1]) + pad,
        )

        def painter(draw, ox, oy, fill_c, stroke_c, width):
            a = (p0[0] + ox, p0[1] + oy)
            b = (p1[0] + ox, p1[1] + oy)
            pieces = (
                dash_segments([a, b], [v * scale for v in pattern], False, offset * scale)
                if pattern
                else [[a, b]]
            )
            for piece in pieces:
                if len(piece) >= 2:
                    draw.line(piece, fill=stroke_c, width=width)
                if cap == "round":
                    radius = width / 2.0
                    for point in (piece[0], piece[-1]):
                        draw.ellipse(
                            [
                                point[0] - radius,
                                point[1] - radius,
                                point[0] + radius,
                                point[1] + radius,
                            ],
                            fill=stroke_c,
                        )

        self.emit(None, stroke, sw_dev, bbox, painter)

    def draw_path(self, el, tag, mat, style, variables):
        subpaths = parse_path(el.get("d"), warn=self.warn)
        if not subpaths:
            return
        fill, stroke, stroke_width, cap = self.shape_paints(el, tag, style, variables)
        if fill is None and stroke is None:
            return
        scale = mat_scale(mat)
        sw_dev = stroke_width * scale
        user_length = sum(polyline_length(pts, closed) for pts, closed in subpaths)
        pattern, offset = self.dash_of(el, style, variables, user_length)
        transformed = [([mat_apply(mat, px, py) for px, py in pts], closed) for pts, closed in subpaths]
        pad = sw_dev + 2
        xs = [p[0] for pts, _ in transformed for p in pts]
        ys = [p[1] for pts, _ in transformed for p in pts]
        if not xs:
            return
        bbox = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

        def painter(draw, ox, oy, fill_c, stroke_c, width):
            if fill_c:
                for pts, _closed in transformed:
                    if len(pts) < 3:
                        continue
                    draw.polygon([(px + ox, py + oy) for px, py in pts], fill=fill_c)
            if stroke_c:
                for pts, closed in transformed:
                    if len(pts) < 2:
                        continue
                    loop = [(px + ox, py + oy) for px, py in pts]
                    if closed:
                        loop = loop + [loop[0]]
                    if pattern:
                        pieces = dash_segments(
                            loop, [v * scale for v in pattern], closed, offset * scale
                        )
                    else:
                        pieces = [loop]
                    for piece in pieces:
                        if len(piece) < 2:
                            continue
                        draw.line(piece, fill=stroke_c, width=width, joint="curve")
                        if cap == "round":
                            radius = width / 2.0
                            for point in (piece[0], piece[-1]):
                                draw.ellipse(
                                    [
                                        point[0] - radius,
                                        point[1] - radius,
                                        point[0] + radius,
                                        point[1] + radius,
                                    ],
                                    fill=stroke_c,
                                )

        self.emit(fill, stroke, sw_dev, bbox, painter)

    def draw_polygon(self, el, tag, mat, style, variables):
        """polygon / polyline：点列表直接画，polygon 自动闭合。"""
        numbers = [
            float(v)
            for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", el.get("points") or "")
        ]
        if len(numbers) < 4:
            self.warn("<%s> 的 points 不足两个点，已跳过" % tag)
            return
        local = [(numbers[i], numbers[i + 1]) for i in range(0, len(numbers) - 1, 2)]
        closed = tag == "polygon"
        fill, stroke, stroke_width, cap = self.shape_paints(el, tag, style, variables)
        if fill is None and stroke is None:
            return
        scale = mat_scale(mat)
        sw_dev = stroke_width * scale
        device = [mat_apply(mat, px, py) for px, py in local]
        pad = sw_dev + 2
        xs = [p[0] for p in device]
        ys = [p[1] for p in device]
        bbox = (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)

        def painter(draw, ox, oy, fill_c, stroke_c, width):
            pts = [(px + ox, py + oy) for px, py in device]
            if fill_c and len(pts) >= 3:
                draw.polygon(pts, fill=fill_c)
            if stroke_c and len(pts) >= 2:
                loop = pts + [pts[0]] if closed else pts
                draw.line(loop, fill=stroke_c, width=width, joint="curve")
                if cap == "round":
                    radius = width / 2.0
                    for point in (loop[0], loop[-1]):
                        draw.ellipse(
                            [
                                point[0] - radius,
                                point[1] - radius,
                                point[0] + radius,
                                point[1] + radius,
                            ],
                            fill=stroke_c,
                        )

        self.emit(fill, stroke, sw_dev, bbox, painter)

    # ---------------------------------------------------------- 文本
    def draw_text(self, el, tag, mat, style, variables):
        raw = "".join(el.itertext())
        text = raw.strip() if "\n" not in raw else "\n".join(part.strip() for part in raw.strip().splitlines())
        if not text:
            return
        fill = self.paint(style, "fill", variables)
        if fill is None:
            if style.get("fill") is None:
                fill = (0, 0, 0, 255)
            else:
                return
        alpha = self.alpha_of(style, "fill-opacity", variables)
        if alpha < 1.0:
            fill = (fill[0], fill[1], fill[2], int(round(fill[3] * alpha)))
        if fill[3] <= 0:
            return

        size = self.font_size(style)
        weight_raw = (style.get("font-weight") or "400").strip().lower()
        if weight_raw in ("bold", "bolder"):
            bold = True
        else:
            try:
                bold = float(weight_raw.rstrip("px")) >= 600
            except ValueError:
                bold = False
        scale = mat_scale(mat)
        size_dev = size * scale
        if size_dev < 1.0:
            return
        letter_spacing = 0.0
        if style.get("letter-spacing"):
            letter_spacing = length(style.get("letter-spacing"), 0.0, size, warn=self.warn)
        spacing_dev = letter_spacing * scale
        anchor = (style.get("text-anchor") or "start").strip().lower()
        if anchor not in ("start", "middle", "end"):
            anchor = "start"

        font = self.fonts.get(size_dev, bold)
        x = length(el.get("x"), 0.0, warn=self.warn)
        y = length(el.get("y"), 0.0, warn=self.warn)

        def advance(ch):
            try:
                return font.getlength(ch)
            except (AttributeError, OSError):
                return size_dev * (1.0 if ord(ch) > 0x2E80 else 0.6)

        advances = [advance(ch) for ch in text]
        total = sum(advances) + spacing_dev * len(text)
        origin = mat_apply(mat, x, y)

        rotated = not is_axis_aligned(mat)
        uniform = abs(mat[0] - mat[3]) < 1e-9 and abs(mat[0]) > 1e-9
        if rotated or not uniform:
            self._draw_text_transformed(
                text, font, advances, spacing_dev, origin, mat, fill, anchor, total, size_dev
            )
            return

        start_x = origin[0]
        if anchor == "middle":
            start_x -= total / 2.0
        elif anchor == "end":
            start_x -= total
        baseline = origin[1]
        ascent, descent = _font_metrics(font, size_dev)
        pad = 4 + spacing_dev
        bbox = (
            start_x - pad,
            baseline - ascent - pad,
            start_x + total + pad,
            baseline + descent + pad,
        )

        def painter(draw, ox, oy, fill_c, _stroke, _width):
            pen = start_x + ox
            for ch, adv in zip(text, advances):
                try:
                    draw.text((pen, baseline + oy), ch, font=font, fill=fill_c, anchor="ls")
                except (ValueError, TypeError):
                    draw.text((pen, baseline + oy - size_dev), ch, font=font, fill=fill_c)
                pen += adv + spacing_dev

        self.emit(fill, None, 0, bbox, painter)

    def _draw_text_transformed(
        self, text, font, advances, spacing_dev, origin, mat, fill, anchor, total, size_dev
    ):
        """带旋转/非等比缩放的文本：先画到临时图层，再整体旋转后贴回去。"""
        self.warn("文本带旋转或非等比缩放，按近似方式绘制（可能有几像素偏差）")
        ascent, descent = _font_metrics(font, size_dev)
        try:
            angle = math.degrees(math.atan2(mat[1], mat[0]))
        except ValueError:
            angle = 0.0
        start_local = 0.0
        if anchor == "middle":
            start_local = -total / 2.0
        elif anchor == "end":
            start_local = -total
        pad = 6
        width = int(math.ceil(total + 2 * pad))
        height = int(math.ceil(ascent + descent + 2 * pad))
        if width <= 0 or height <= 0:
            return
        layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        pen = pad + start_local
        baseline = pad + ascent
        for ch, adv in zip(text, advances):
            try:
                draw.text((pen, baseline), ch, font=font, fill=fill, anchor="ls")
            except (ValueError, TypeError):
                draw.text((pen, baseline - size_dev), ch, font=font, fill=fill)
            pen += adv + spacing_dev
        rotated = layer.rotate(-angle, resample=Image.BICUBIC, expand=True, fillcolor=(0, 0, 0, 0))
        # 旋转后把「基线起点 + pad」对准 origin
        anchor_x = pad + start_local
        anchor_y = baseline
        rad = math.radians(angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)
        dx = anchor_x - rotated.width / 2.0
        dy = anchor_y - rotated.height / 2.0
        rot_x = rotated.width / 2.0 + dx * cos_a - dy * sin_a
        rot_y = rotated.height / 2.0 + dx * sin_a + dy * cos_a
        paste_x = int(round(origin[0] - rot_x))
        paste_y = int(round(origin[1] - rot_y))
        self._composite_anywhere(rotated, paste_x, paste_y)

    def _composite_anywhere(self, layer, x, y):
        """支持负偏移的合成（裁掉越界部分）。"""
        src_x0 = max(0, -x)
        src_y0 = max(0, -y)
        dst_x0 = max(0, x)
        dst_y0 = max(0, y)
        w = min(layer.width - src_x0, self.image.width - dst_x0)
        h = min(layer.height - src_y0, self.image.height - dst_y0)
        if w <= 0 or h <= 0:
            return
        cropped = layer.crop((src_x0, src_y0, src_x0 + w, src_y0 + h))
        self.image.alpha_composite(cropped, (dst_x0, dst_y0))


def _font_metrics(font, size):
    """近似 ascent/descent（Pillow 各版本差异较大，兜底用字号比例）。"""
    ascent = descent = None
    try:
        ascent, descent = font.getmetrics()
    except (AttributeError, OSError):
        pass
    if ascent is None:
        ascent = int(size * 0.88)
        descent = int(size * 0.22)
    return ascent, descent


# ------------------------------------------------------------------ 背景与统计
BG_ALIASES = {
    "white": "#ffffff",
    "dark": "#0d1117",
    "black": "#000000",
    "gray": "#808080",
    "grey": "#808080",
}


def guess_background(root, variables):
    """从根 rect 的 fill 或 CSS 变量 --bg 猜卡片底色。"""
    try:
        vb = [float(v) for v in (root.get("viewBox") or "").replace(",", " ").split()]
    except ValueError:
        vb = None
    width = float(root.get("width") or (vb[2] if vb else 880))
    height = float(root.get("height") or (vb[3] if vb else 200))
    for node in root.iter():
        if local(node.tag) != "rect":
            continue
        try:
            x = float(node.get("x") or 0)
            y = float(node.get("y") or 0)
            w = float(node.get("width") or 0)
            h = float(node.get("height") or 0)
        except ValueError:
            continue
        if x <= 1.5 and y <= 1.5 and w >= width - 3 and h >= height - 3:
            fill = node.get("fill")
            if fill is None:
                style = parse_declarations(node.get("style") or "")
                fill = style.get("fill")
            got = parse_color(fill, variables) if fill else None
            if got:
                return got[:3]
    for name in ("--bg", "--background"):
        got = parse_color(variables.get(name), variables)
        if got:
            return got[:3]
    return (255, 255, 255)


def resolve_bg(spec, root, variables):
    """--bg 解析：(rgb, 是否不透明)；None 表示保留透明。"""
    key = (spec or "auto").strip().lower()
    if key in ("none", "transparent", "alpha"):
        return None
    if key == "auto":
        return guess_background(root, variables)
    if key in BG_ALIASES:
        key = BG_ALIASES[key]
    got = parse_color(key, variables)
    if got is None:
        return (255, 255, 255)
    return got[:3]


def image_stats(image, bg_rgb, label=""):
    """非背景像素占比 + 主要颜色分布 + 内容包围盒。"""
    rgb = image.convert("RGB")
    total = rgb.width * rgb.height
    if bg_rgb is None:
        alpha = image.getchannel("A")
        mask = alpha.point(lambda v: 255 if v > 6 else 0)
    else:
        diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg_rgb))
        mask = diff.convert("L").point(lambda v: 255 if v > 6 else 0)
    bbox = mask.getbbox()
    painted = mask.histogram()[255]
    colors = rgb.getcolors(maxcolors=1 << 24) or []
    colors.sort(key=lambda item: -item[0])
    lines = []
    if label:
        lines.append(label)
    lines.append(
        "尺寸 %d×%d；非背景像素 %d / %d = %.2f%%"
        % (rgb.width, rgb.height, painted, total, 100.0 * painted / total if total else 0.0)
    )
    if bbox:
        lines.append(
            "内容包围盒 x %d..%d, y %d..%d（宽 %d 高 %d）"
            % (bbox[0], bbox[2], bbox[1], bbox[3], bbox[2] - bbox[0], bbox[3] - bbox[1])
        )
    else:
        lines.append("内容包围盒：空（整张都是背景色）")
    lines.append("主要颜色（占比）：")
    for count, (r, g, b) in colors[:8]:
        share = 100.0 * count / total if total else 0.0
        if share < 0.15 and len(lines) > 4:
            break
        lines.append("  #%02x%02x%02x  %6.2f%%  (%d px)" % (r, g, b, share, count))
    return "\n".join(lines), painted, total, bbox, colors


# ------------------------------------------------------------------ 主流程
def rasterize(svg_path, png_path, scale=2.0, supersample=2.0, bg="auto", stats=False,
              verbose=True):
    with open(svg_path, "rb") as fh:
        data = fh.read()
    root = ET.fromstring(data)

    vb = (root.get("viewBox") or "").replace(",", " ").split()
    width = root.get("width")
    height = root.get("height")
    if width is None or height is None:
        if len(vb) == 4:
            width = vb[2]
            height = vb[3]
        else:
            raise SystemExit("SVG 缺少 width/height/viewBox，无法确定尺寸")
    width_px = length(width, 880.0)
    height_px = length(height, 200.0)
    if width_px <= 0 or height_px <= 0:
        raise SystemExit("SVG 尺寸非法：%s×%s" % (width, height))

    dev_w = max(1, int(round(width_px * scale)))
    dev_h = max(1, int(round(height_px * scale)))
    canvas_w = max(1, int(round(width_px * scale * supersample)))
    canvas_h = max(1, int(round(height_px * scale * supersample)))

    renderer = Renderer(width_px, height_px, canvas_w, canvas_h, scale, supersample)
    renderer.render(root)

    image = renderer.image
    if (canvas_w, canvas_h) != (dev_w, dev_h):
        image = image.resize((dev_w, dev_h), Image.LANCZOS)

    variables = {}
    for rule in renderer.rules:
        for name, value in rule.decls.items():
            if name.startswith("--"):
                resolved = subst_vars(value, {})
                variables[name] = resolved if resolved is not None else value
    bg_rgb = resolve_bg(bg, root, variables)

    if bg_rgb is None:
        final = image
    else:
        final = Image.new("RGBA", image.size, bg_rgb + (255,))
        final.alpha_composite(image)
        final = final.convert("RGB")

    out_dir = os.path.dirname(os.path.abspath(png_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    final.save(png_path)

    renderer.report()
    if verbose:
        counts = "，".join(
            "%s×%d" % (name, count)
            for name, count in sorted(renderer.usage.items(), key=lambda kv: -kv[1])
        )
        print(
            "[svgshot] %s → %s（%d×%d，逻辑 %.0f×%.0f，scale=%g，超采样=%g）"
            % (os.path.basename(svg_path), os.path.basename(png_path), dev_w, dev_h,
               width_px, height_px, scale, supersample)
        )
        if counts:
            print("[svgshot] 已绘制元素：" + counts)
        if renderer.fonts.resolved:
            used = sorted(set(os.path.basename(p) for p in renderer.fonts.resolved.values()))
            print("[svgshot] 字体：" + "、".join(used))
    if stats:
        text, _painted, _total, _bbox, _colors = image_stats(final, bg_rgb)
        print(text)
    return final, renderer


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="把仓库生成的受限 SVG 光栅化成 PNG，用于审查布局/重叠/配色。",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("svg", help="输入 SVG 路径")
    parser.add_argument("png", help="输出 PNG 路径")
    parser.add_argument("--scale", type=float, default=2.0, help="输出缩放倍数")
    parser.add_argument("--ss", type=float, default=2.0, dest="supersample",
                        help="内部超采样倍数（抗锯齿），1 表示关闭")
    parser.add_argument("--bg", default="auto",
                        help="底色：auto / white / dark / black / none / #rrggbb")
    parser.add_argument("--stats", action="store_true", help="打印像素统计")
    parser.add_argument("--quiet", action="store_true", help="少打印")
    args = parser.parse_args(argv)
    rasterize(
        args.svg,
        args.png,
        scale=args.scale,
        supersample=max(1.0, args.supersample),
        bg=args.bg,
        stats=args.stats,
        verbose=not args.quiet,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
