#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把本地 SVG 渲染成 PNG，供视觉检查（Windows）。

用法::

    python tools/rasterize.py in.svg out.png --width 880 --height 200 --scale 2
    python tools/rasterize.py in.svg out.png --at 12.5        # 定点截图
    python tools/rasterize.py in.svg out.png --fallback       # 强制 Pillow 子集
    python tools/rasterize.py in.svg out.png --backend resvg  # 指定后端

只用标准库（Pillow 仅 --fallback 时需要）。渲染后端按顺序尝试：

  1. Edge / Chrome / Brave ``--headless --screenshot``（最忠实，支持 SMIL）
  2. ``node`` + ``@resvg/resvg-js``（首次使用时装到 build/.raster）
  3. 系统已有的 CLI：resvg / rsvg-convert / inkscape / magick
  4. Pillow 子集光栅化器（--fallback）

``--at`` 的实现：本项目 SVG 用 CSS ``@keyframes`` 做动画（没有 SMIL），
所以这里在渲染前把动画在 t 时刻的状态“烘焙”成静态属性（transform / fill /
stroke-dashoffset 等），任何后端都能出同一帧；浏览器后端另外调用
``svg.pauseAnimations(); svg.setCurrentTime(t)`` 兜住 SMIL。
"""

from __future__ import annotations

import argparse
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BUILD = REPO / "build"
QA_DIR = BUILD / "qa"
EDGE_PROFILE = BUILD / "edge-profile"
RESVG_DIR = BUILD / ".raster"
NPM_CACHE = BUILD / ".npm-cache"

BROWSER_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files\Chromium\Application\chrome.exe",
]

# ---------------------------------------------------------------- 小工具


def log(msg: str) -> None:
    print(msg, flush=True)


def split_top(text: str, sep: str) -> list[str]:
    """按分隔符切分，忽略括号 / 引号内部。"""
    out, buf, depth, quote = [], [], 0, ""
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = ""
            continue
        if ch in "\"'":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == sep and depth == 0:
            out.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    out.append("".join(buf))
    return out


def parse_decls(text: str) -> dict:
    out = {}
    for part in split_top(text, ";"):
        if ":" not in part:
            continue
        key, val = part.split(":", 1)
        key = key.strip().lower()
        val = val.strip()
        if key and val:
            out[key] = val
    return out


# ---------------------------------------------------------------- CSS 变量

VAR_RE = re.compile(r"var\(\s*--([\w-]+)\s*(?:,\s*([^()]*))?\)")
ROOT_RE = re.compile(r":root\s*\{([^}]*)\}")


def flatten_css_vars(svg: str) -> str:
    """把 ``var(--x)`` 换成真实值。

    resvg / Pillow 这类静态渲染器不支持样式表里自定义属性的级联，
    展开后颜色才能正确落地（Chrome 得到的像素是一样的）。
    """
    values: dict[str, str] = {}
    for block in ROOT_RE.findall(svg):
        for key, val in parse_decls(block).items():
            values[key[2:] if key.startswith("--") else key] = val

    for _ in range(4):  # 变量可能互相引用，展开几轮
        changed = False

        def repl(m: re.Match) -> str:
            nonlocal changed
            name, fallback = m.group(1), (m.group(2) or "").strip()
            if name in values:
                changed = True
                return values[name]
            if fallback:
                changed = True
                return fallback
            return m.group(0)

        new = VAR_RE.sub(repl, svg)
        svg = new
        if not changed:
            break
    return svg


# ---------------------------------------------------------------- CSS 解析

KEYFRAMES_RE = re.compile(r"@keyframes\s+([\w-]+)\s*\{((?:[^{}]*\{[^{}]*\})*)\s*\}", re.S)
RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")
STEP_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def parse_css(css: str):
    """返回 (rules, keyframes)。

    rules: [(selector, {prop: value})]，按文档顺序
    keyframes: {name: [(percent, {prop: value}), ...]}
    """
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    keyframes: dict[str, list] = {}

    def take_keyframes(m: re.Match) -> str:
        name, body = m.group(1).strip(), m.group(2)
        steps: dict[float, dict] = {}
        for sm in STEP_RE.finditer(body):
            sel, decl = sm.group(1).strip(), sm.group(2)
            decls = parse_decls(decl)
            for part in sel.split(","):
                part = part.strip()
                if part in ("from", "0%"):
                    pct = 0.0
                elif part == "to":
                    pct = 100.0
                else:
                    mm = re.match(r"([\d.]+)%?$", part)
                    if not mm:
                        continue
                    pct = float(mm.group(1))
                steps.setdefault(pct, {}).update(decls)
        keyframes[name] = sorted(steps.items())
        return ""

    css = KEYFRAMES_RE.sub(take_keyframes, css)

    rules = []
    for m in RULE_RE.finditer(css):
        sel, body = m.group(1).strip(), m.group(2)
        if not sel or sel.startswith("@"):
            continue
        decls = parse_decls(body)
        if not decls:
            continue
        for one in sel.split(","):
            rules.append((one.strip(), decls))
    return rules, keyframes


def sel_matches(sel: str, tag: str, classes: set, eid: str) -> bool:
    if not sel or sel.startswith(":") or sel.startswith("@"):
        return False
    for comb in (">", "+", "~"):
        if comb in sel:
            sel = sel.split(comb)[-1]
    parts = sel.split()
    sel = parts[-1].strip() if parts else sel
    m = re.fullmatch(r"([a-zA-Z][\w-]*)?((?:[.#][\w-]+)*)", sel)
    if not m:
        return False
    want_tag, rest = m.group(1), m.group(2) or ""
    if want_tag and want_tag.lower() != tag.lower():
        return False
    for token in re.findall(r"[.#][\w-]+", rest):
        if token[0] == "." and token[1:] not in classes:
            return False
        if token[0] == "#" and token[1:] != eid:
            return False
    return True


def computed(rules, tag: str, classes: set, eid: str, inline: dict) -> dict:
    decls: dict = {}
    for sel, rule_decls in rules:
        if sel_matches(sel, tag, classes, eid):
            decls.update(rule_decls)
    decls.update(inline)
    return decls


# ---------------------------------------------------------------- 动画采样

EASINGS = {"linear", "ease", "ease-in", "ease-out", "ease-in-out", "step-start", "step-end"}
TIME_RE = re.compile(r"^(-?[\d.]+)(ms|s)$")
COLOR_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def to_ms(token: str | None):
    if not token:
        return None
    m = TIME_RE.match(token.strip())
    if not m:
        return None
    return float(m.group(1)) * (1000.0 if m.group(2) == "s" else 1.0)


def anim_config(decls: dict, keyframes: dict):
    """从声明里解析 (name, duration_ms, delay_ms, timing)。"""
    name = decls.get("animation-name")
    dur = to_ms(decls.get("animation-duration"))
    delay = to_ms(decls.get("animation-delay")) or 0.0
    timing = decls.get("animation-timing-function", "linear")
    shorthand = decls.get("animation")
    if shorthand:
        for tok in shorthand.split():
            t = to_ms(tok)
            if t is not None:
                if dur is None:
                    dur = t
            elif tok in EASINGS:
                timing = tok
            elif tok in keyframes and not name:
                name = tok
    if not name or name not in keyframes or not dur:
        return None
    return name, dur, delay, timing


def parse_color(value: str | None):
    if not value:
        return None
    value = value.strip().lower()
    m = COLOR_RE.match(value)
    if m:
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))
    if value.startswith("rgb"):
        nums = re.findall(r"[\d.]+", value)
        if len(nums) >= 3:
            return tuple(int(float(n)) for n in nums[:3])
    return None


def parse_transform_list(value: str):
    items = re.findall(r"([a-zA-Z]+)\(([^)]*)\)", value)
    if not items:
        return None
    out = []
    for fn, args in items:
        nums = [float(n) for n in re.findall(r"-?[\d.]+", args)]
        out.append((fn, nums))
    return out


def fmt_num(v: float) -> str:
    txt = f"{v:.3f}".rstrip("0").rstrip(".")
    return txt or "0"


def interp(a: str | None, b: str | None, f: float) -> str:
    if a is None:
        return b if b is not None else ""
    if b is None:
        return a
    if a == b:
        return a
    ca, cb = parse_color(a), parse_color(b)
    if ca and cb:
        return "#%02x%02x%02x" % tuple(int(round(x + (y - x) * f)) for x, y in zip(ca, cb))
    ta, tb = parse_transform_list(a), parse_transform_list(b)
    if ta and tb and [x[0] for x in ta] == [x[0] for x in tb] and [len(x[1]) for x in ta] == [len(x[1]) for x in tb]:
        parts = []
        for (fn, na), (_, nb) in zip(ta, tb):
            nums = [fmt_num(x + (y - x) * f) for x, y in zip(na, nb)]
            parts.append("%s(%s)" % (fn, ",".join(nums)))
        return " ".join(parts)
    na = re.findall(r"-?[\d.]+", a)
    nb = re.findall(r"-?[\d.]+", b)
    if na and nb and len(na) == len(nb):
        vals = [x + (y - x) * f for x, y in zip((float(n) for n in na), (float(n) for n in nb))]
        out, idx = [], 0
        for chunk in re.split(r"(-?[\d.]+)", a):
            if re.fullmatch(r"-?[\d.]+", chunk or ""):
                out.append(fmt_num(vals[idx]))
                idx += 1
            else:
                out.append(chunk)
        return "".join(out)
    return a if f < 0.5 else b


def ease(timing: str, f: float) -> float:
    if timing == "ease-in-out":
        return f * f * (3 - 2 * f)
    if timing == "ease-in":
        return f * f
    if timing == "ease-out":
        return 1 - (1 - f) ** 2
    if timing == "ease":
        return f * f * (3 - 2 * f)
    return f


def sample_steps(steps: list, t_ms: float, dur: float, timing: str) -> dict:
    pct = (t_ms % dur) / dur * 100.0
    if not steps:
        return {}
    prev_pct, prev_vals = steps[0]
    if pct <= prev_pct:
        return dict(prev_vals)
    for next_pct, next_vals in steps[1:]:
        if pct <= next_pct:
            span = next_pct - prev_pct
            f = 0.0 if span <= 0 else (pct - prev_pct) / span
            f = ease(timing, f)
            keys = set(prev_vals) | set(next_vals)
            out = {}
            for k in keys:
                a, b = prev_vals.get(k), next_vals.get(k)
                # d 是离散几何（path 数据），不做数值插值：就近取关键帧的值
                if k == "d":
                    out[k] = a if f < 0.5 else b
                else:
                    out[k] = interp(a, b, f)
            return out
        prev_pct, prev_vals = next_pct, next_vals
    return dict(prev_vals)


ATTR_PROPS = {
    "transform",
    "fill",
    "stroke",
    "opacity",
    "fill-opacity",
    "stroke-opacity",
    "stroke-dashoffset",
    "stroke-dasharray",
    "stroke-width",
    "r",
    "rx",
    "ry",
    "cx",
    "cy",
    "x",
    "y",
    "width",
    "height",
    "d",
}


def apply_animation_time(svg: str, at: float) -> tuple[str, int]:
    """把 CSS 动画烘焙到 at 秒的静态状态，返回 (新 SVG, 处理元素数)。"""
    styles = re.findall(r"<style[^>]*>(.*?)</style>", svg, flags=re.S)
    rules, keyframes = [], {}
    for block in styles:
        r, k = parse_css(block)
        rules.extend(r)
        keyframes.update(k)
    if not keyframes:
        return svg, 0

    # 遮住 <style> 内容，避免把 CSS 里的 '<' '>' 当标签
    masked = []
    holder = re.compile(r"(<style[^>]*>)(.*?)(</style>)", re.S)

    def hide(m: re.Match) -> str:
        masked.append(m.group(2))
        return m.group(1) + "@@STYLE%d@@" % (len(masked) - 1) + m.group(3)

    doc = holder.sub(hide, svg)

    tag_re = re.compile(r"<([a-zA-Z][\w:.-]*)((?:\s+[^<>]*?)?)(/?)>")
    patches: list[tuple[int, int, str, str]] = []  # (start, end, old, new)
    touched = 0

    for m in tag_re.finditer(doc):
        tag, attr_text = m.group(1), m.group(2) or ""
        attrs = {}
        for am in re.finditer(r"([\w:.-]+)\s*=\s*(\"([^\"]*)\"|'([^']*)')", attr_text):
            attrs[am.group(1)] = am.group(3) if am.group(3) is not None else am.group(4)
        classes = set((attrs.get("class") or "").split())
        eid = attrs.get("id") or ""
        inline = parse_decls(attrs.get("style") or "")

        decls = computed(rules, tag, classes, eid, inline)
        conf = anim_config(decls, keyframes)
        if not conf:
            continue
        name, dur, delay, timing = conf
        state = sample_steps(keyframes[name], at * 1000.0 + delay, dur, timing)
        if not state:
            continue

        new_attrs = dict(attrs)
        style = inline.copy()
        for prop, value in state.items():
            if not value:
                continue
            # CSS 里字符串值可以带引号（d:'...'），但 SVG 属性不接受，剥掉
            if prop == "d":
                value = value.strip("'\"")
            # 样式表里的 class 规则优先级高于 presentation attribute，
            # 所以除了写属性，还要写进内联 style 才压得住 .g0{fill:...}
            style[prop] = value
            if prop in ATTR_PROPS:
                new_attrs[prop] = value
        style["animation"] = "none"
        new_attrs["style"] = ";".join(f"{k}:{v}" for k, v in style.items())

        rebuilt = "<%s" % tag
        for key, val in new_attrs.items():
            rebuilt += ' %s="%s"' % (key, val)
        rebuilt += "/>" if m.group(3) else ">"
        patches.append((m.start(), m.end(), m.group(0), rebuilt))
        touched += 1

    for start, end, old, new in reversed(patches):
        doc = doc[:start] + new + doc[end:]

    def restore(m: re.Match) -> str:
        return m.group(1) + masked[int(m.group(2))] + m.group(3)

    doc = re.sub(r"(<style[^>]*>)@@STYLE(\d+)@@(</style>)", restore, doc, flags=re.S)
    return doc, touched


# ---------------------------------------------------------------- 后端：浏览器


def find_browsers() -> list[tuple[str, str]]:
    found = []
    for path in BROWSER_CANDIDATES:
        if Path(path).exists():
            found.append((Path(path).stem, path))
    for name in ("msedge", "chrome", "chromium", "brave"):
        exe = shutil.which(name)
        if exe and all(exe.lower() != p.lower() for _, p in found):
            found.append((name, exe))
    return found


def browser_flags(strategy: str) -> list[str]:
    flags = [
        "--no-sandbox",
        "--disable-gpu",
        "--disable-crash-reporter",
        "--disable-breakpad",
        "--disable-dev-shm-usage",
        "--disable-software-rasterizer",
        "--disable-features=NetworkServiceSandbox,RendererCodeIntegrity",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--hide-scrollbars",
        "--user-data-dir=%s" % EDGE_PROFILE,
    ]
    if strategy == "new":
        flags.insert(0, "--headless=new")
    else:
        flags.insert(0, "--headless=old")
    return flags


def write_html(svg: str, width: int, height: int, at: float | None) -> Path:
    at_js = "null" if at is None else repr(float(at))
    html = f"""<!doctype html>
<meta charset="utf-8">
<style>
  html,body{{margin:0;padding:0;background:#fff}}
  svg{{display:block;width:{width}px;height:{height}px}}
</style>
<div id="wrap">{svg}</div>
<script>
  const AT = {at_js};
  const svg = document.querySelector('#wrap > svg');
  if (svg) {{
    svg.setAttribute('width', '{width}');
    svg.setAttribute('height', '{height}');
    if (AT !== null) {{
      try {{ svg.pauseAnimations(); svg.setCurrentTime(AT); }} catch (e) {{}}
      const st = document.createElement('style');
      st.textContent = '*{{animation-play-state:paused !important;animation-delay:-' + AT + 's !important}}';
      document.head.appendChild(st);
    }}
  }}
</script>
"""
    QA_DIR.mkdir(parents=True, exist_ok=True)
    path = QA_DIR / "_raster_wrap.html"
    path.write_text(html, encoding="utf-8")
    return path


def run_browser(exe: str, strategy: str, url: str, out: Path, width: int, height: int, scale: float, timeout: float) -> tuple[bool, str]:
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    EDGE_PROFILE.mkdir(parents=True, exist_ok=True)
    cmd = [exe] + browser_flags(strategy) + [
        "--screenshot=%s" % out,
        "--window-size=%d,%d" % (width, height),
        "--force-device-scale-factor=%s" % scale,
        "--virtual-time-budget=4000",
        url,
    ]
    err_file = QA_DIR / "_raster_browser.err.txt"
    try:
        with open(err_file, "wb") as fh:
            proc = subprocess.run(cmd, stdout=fh, stderr=fh, timeout=timeout)
        code = proc.returncode
    except subprocess.TimeoutExpired:
        return False, "超时 %ss" % int(timeout)
    if out.exists() and out.stat().st_size > 0:
        return True, "ok"
    tail = ""
    if err_file.exists():
        text = err_file.read_text(encoding="utf-8", errors="replace")
        bad = [ln for ln in text.splitlines() if "FATAL" in ln] or [
            ln for ln in text.splitlines() if "ERROR" in ln
        ]
        tail = (bad[-1][:160] if bad else text.strip().splitlines()[-1][:160] if text.strip() else "")
    return False, "exit=%s %s" % (code, tail)


def probe_browser(exe: str, timeout: float) -> tuple[bool, str]:
    """``--dump-dom`` 不落盘地验证浏览器能否真正跑起来。"""
    try:
        proc = subprocess.run(
            [exe, "--headless=new", "--no-sandbox", "--disable-gpu",
             "--user-data-dir=%s" % EDGE_PROFILE, "--dump-dom", "about:blank"],
            capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, "dump-dom 超时"
    html = proc.stdout.decode("utf-8", errors="replace").strip()
    return (bool(html) and "<html" in html.lower()), "dump-dom 输出 %d 字节" % len(html)


# ---------------------------------------------------------------- 后端：resvg


RESVG_JS = r"""
const fs = require('fs');
const path = require('path');
const [input, output, width, height, scale] = process.argv.slice(2);
const mod = require(path.join(__dirname, 'node_modules', '@resvg', 'resvg-js'));
const svg = fs.readFileSync(input, 'utf8');
const zoom = parseFloat(scale || '1');
const opts = {
  fitTo: { mode: 'zoom', value: zoom },
  background: 'rgba(0,0,0,0)',
  font: { loadSystemFonts: true, defaultFontFamily: 'Microsoft YaHei' },
};
const resvg = new mod.Resvg(svg, opts);
const png = resvg.render().asPng();
fs.writeFileSync(output, png);
console.log(JSON.stringify({ width: resvg.width, height: resvg.height, bytes: png.length }));
"""


def ensure_resvg(verbose: bool) -> tuple[bool, str]:
    RESVG_DIR.mkdir(parents=True, exist_ok=True)
    script = RESVG_DIR / "render.js"
    script.write_text(RESVG_JS, encoding="utf-8")
    mod = RESVG_DIR / "node_modules" / "@resvg" / "resvg-js"
    if mod.exists():
        return True, ""
    node = shutil.which("node") or shutil.which("node.exe")
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not node or not npm:
        return False, "没有 node/npm"
    if verbose:
        log("  · 首次使用，安装 @resvg/resvg-js 到 build/.raster …")
    env = dict(**__import__("os").environ)
    env["npm_config_cache"] = str(NPM_CACHE)
    env["npm_config_update_notifier"] = "false"
    try:
        proc = subprocess.run(
            [npm, "install", "@resvg/resvg-js", "--no-audit", "--no-fund", "--loglevel=error"],
            cwd=str(RESVG_DIR), capture_output=True, timeout=180, env=env,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return False, "npm install 超时"
    if not mod.exists():
        msg = (proc.stderr or b"").decode("utf-8", errors="replace").strip().splitlines()
        return False, "npm install 失败: %s" % (msg[-1][:120] if msg else proc.returncode)
    return True, ""


def run_resvg(svg_path: Path, out: Path, width: int, height: int, scale: float, timeout: float) -> tuple[bool, str]:
    node = shutil.which("node") or shutil.which("node.exe")
    if not node:
        return False, "没有 node"
    script = RESVG_DIR / "render.js"
    try:
        proc = subprocess.run(
            [node, str(script), str(svg_path), str(out), str(width), str(height), str(scale)],
            capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return False, "resvg 超时"
    if out.exists() and out.stat().st_size > 0:
        return True, "ok"
    tail = (proc.stderr or b"").decode("utf-8", errors="replace").strip().splitlines()
    return False, (tail[-1][:160] if tail else "exit=%s" % proc.returncode)


# ---------------------------------------------------------------- 后端：CLI

CLI_BACKENDS = [
    ("resvg", lambda src, dst, w, h, s: ["resvg", "--zoom", str(s), "--width", str(w), str(src), str(dst)]),
    ("rsvg-convert", lambda src, dst, w, h, s: ["rsvg-convert", "-w", str(int(w * s)), "-h", str(int(h * s)), "-o", str(dst), str(src)]),
    ("inkscape", lambda src, dst, w, h, s: ["inkscape", str(src), "--export-type=png", "--export-filename=%s" % dst,
                                            "--export-width=%d" % int(w * s), "--export-height=%d" % int(h * s)]),
    ("magick", lambda src, dst, w, h, s: ["magick", "-background", "none", "-density", str(96 * s), str(src), str(dst)]),
]


def try_cli_backends(svg_path: Path, out: Path, width: int, height: int, scale: float, timeout: float):
    for name, build in CLI_BACKENDS:
        exe = shutil.which(name)
        if not exe:
            continue
        try:
            subprocess.run(build(svg_path, out, width, height, scale), capture_output=True, timeout=timeout)
        except Exception:
            continue
        if out.exists() and out.stat().st_size > 0:
            return True, name
    return False, ""


# ---------------------------------------------------------------- 后端：Pillow


def mul_mat(m1, m2):
    """仿射矩阵相乘（先 m2 后 m1）。"""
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


def parse_transform(value: str):
    mat = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)  # a,b,c,d,e,f

    for fn, args in re.findall(r"([a-zA-Z]+)\(([^)]*)\)", value or ""):
        nums = [float(n) for n in re.findall(r"-?[\d.]+", args)]
        fn = fn.lower()
        if fn == "translate":
            mat = mul_mat(mat, (1, 0, 0, 1, nums[0] if nums else 0, nums[1] if len(nums) > 1 else 0))
        elif fn == "scale":
            sx = nums[0] if nums else 1
            sy = nums[1] if len(nums) > 1 else sx
            mat = mul_mat(mat, (sx, 0, 0, sy, 0, 0))
        elif fn == "rotate":
            ang = math.radians(nums[0] if nums else 0)
            cx = nums[1] if len(nums) > 2 else 0
            cy = nums[2] if len(nums) > 2 else 0
            mat = mul_mat(mat, (1, 0, 0, 1, cx, cy))
            mat = mul_mat(mat, (math.cos(ang), math.sin(ang), -math.sin(ang), math.cos(ang), 0, 0))
            mat = mul_mat(mat, (1, 0, 0, 1, -cx, -cy))
        elif fn == "matrix" and len(nums) >= 6:
            mat = mul_mat(mat, tuple(nums[:6]))
    return mat


def apply_mat(mat, x, y):
    a, b, c, d, e, f = mat
    return (a * x + c * y + e, b * x + d * y + f)


def path_points(d: str, steps: int = 14) -> list[list[tuple[float, float]]]:
    """把 path 近似成折线（C/Q 采样，A 退化成直线）。"""
    tokens = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|-?[\d.]+(?:e-?\d+)?", d or "")
    subs: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    x = y = 0.0
    start = (0.0, 0.0)
    i = 0
    cmd = "M"

    def num():
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    while i < len(tokens):
        if re.fullmatch(r"[A-Za-z]", tokens[i]):
            cmd = tokens[i]
            i += 1
            if cmd in "Zz":
                if cur:
                    cur.append(start)
                    subs.append(cur)
                    cur = []
                x, y = start
                continue
        rel = cmd.islower()
        c = cmd.upper()
        if c == "M":
            nx, ny = num(), num()
            if rel:
                nx, ny = x + nx, y + ny
            if cur:
                subs.append(cur)
            cur = [(nx, ny)]
            x, y = nx, ny
            start = (x, y)
            cmd = "l" if rel else "L"
        elif c == "L":
            nx, ny = num(), num()
            if rel:
                nx, ny = x + nx, y + ny
            cur.append((nx, ny))
            x, y = nx, ny
        elif c == "H":
            nx = num()
            if rel:
                nx += x
            cur.append((nx, y))
            x = nx
        elif c == "V":
            ny = num()
            if rel:
                ny += y
            cur.append((x, ny))
            y = ny
        elif c in "CQ":
            n = 6 if c == "C" else 4
            pts = [num() for _ in range(n)]
            if rel:
                pts = [(pts[k] + (x if k % 2 == 0 else y)) for k in range(n)]
            x0, y0 = x, y
            if c == "C":
                p1 = (pts[0], pts[1])
                p2 = (pts[2], pts[3])
                p3 = (pts[4], pts[5])
            else:
                p1 = (pts[0], pts[1])
                p2 = p1
                p3 = (pts[2], pts[3])
            for s in range(1, steps + 1):
                t = s / steps
                mt = 1 - t
                bx = mt**3 * x0 + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
                by = mt**3 * y0 + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
                cur.append((bx, by))
            x, y = pts[-2], pts[-1]
        elif c == "A":
            for _ in range(5):
                num()
            nx, ny = num(), num()
            if rel:
                nx, ny = x + nx, y + ny
            cur.append((nx, ny))
            x, y = nx, ny
        else:
            break
    if cur:
        subs.append(cur)
    return subs


PIL_FONTS = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
]


def load_font(size: int):
    from PIL import ImageFont

    for path in PIL_FONTS:
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def render_pillow(svg: str, width: int, height: int, scale: float = 1.0, ss: int = 3):
    """SVG 子集光栅化：rect / circle / ellipse / line / poly* / path / text。"""
    from PIL import Image, ImageDraw
    import xml.etree.ElementTree as ET

    styles = re.findall(r"<style[^>]*>(.*?)</style>", svg, flags=re.S)
    rules, _ = [], {}
    for block in styles:
        r, k = parse_css(block)
        rules.extend(r)

    guarded = re.sub(r"(<style[^>]*>)(.*?)(</style>)", lambda m: m.group(1) + "@@S@@" + m.group(3), svg, flags=re.S)
    try:
        root = ET.fromstring(guarded)
    except ET.ParseError as exc:
        raise SystemExit("Pillow 后端解析 SVG 失败：%s" % exc)

    factor = ss * scale
    img = Image.new("RGBA", (max(1, int(width * factor)), max(1, int(height * factor))), (255, 255, 255, 0))
    draw = ImageDraw.Draw(img)

    def local(tag: str) -> str:
        return tag.split("}")[-1]

    def style_of(el, tag):
        raw = el.get("style") or ""
        inline = parse_decls(raw)
        decls = computed(rules, tag, set((el.get("class") or "").split()), el.get("id") or "", inline)
        merged = {}
        for key in ("fill", "stroke", "stroke-width", "opacity", "fill-opacity",
                    "stroke-opacity", "font-size", "font-family", "text-anchor", "rx", "ry"):
            if el.get(key) is not None:
                merged[key] = el.get(key)
        merged.update(decls)
        return merged

    def paint(props, default_fill=(0, 0, 0, 255)):
        fill = props.get("fill", "")
        stroke = props.get("stroke", "")
        fill_rgba = (0, 0, 0, 0) if fill in ("none", "transparent") else (parse_color(fill) or default_fill[:3]) + (255,)
        stroke_rgba = None
        if stroke and stroke not in ("none", "transparent"):
            stroke_rgba = (parse_color(stroke) or (0, 0, 0)) + (255,)
        width_px = float(re.findall(r"-?[\d.]+", props.get("stroke-width", "1"))[0] or 1)
        op = props.get("opacity")
        if op:
            try:
                alpha = float(op)
                fill_rgba = fill_rgba[:3] + (int(255 * alpha),)
                if stroke_rgba:
                    stroke_rgba = stroke_rgba[:3] + (int(255 * alpha),)
            except ValueError:
                pass
        return fill_rgba, stroke_rgba, max(1, int(round(width_px * factor)))

    def walk(el, mat):
        tag = local(el.tag)
        if el.get("transform"):
            mat = mul_mat(mat, parse_transform(el.get("transform")))

        def tf(pts):
            return [apply_mat(mat, x, y) for x, y in pts]

        props = style_of(el, tag)
        if tag in ("defs", "style", "title", "desc", "metadata", "script"):
            return
        if tag in ("svg", "g", "a", "switch", "symbol", "clipPath", "mask"):
            for child in el:
                walk(child, mat)
            return
        try:
            if tag == "rect":
                x, y = float(el.get("x", 0)), float(el.get("y", 0))
                w, h = float(el.get("width", 0)), float(el.get("height", 0))
                rx = float(el.get("rx") or props.get("rx") or 0)
                if w <= 0 or h <= 0:
                    return
                fill_rgba, stroke_rgba, sw = paint(props)
                if rx > 0:
                    box = tf([(x, y), (x + w, y + h)])
                    draw.rounded_rectangle([box[0][0], box[0][1], box[1][0], box[1][1]],
                                           radius=rx * factor,
                                           fill=fill_rgba, outline=stroke_rgba, width=sw)
                else:
                    draw.polygon(tf([(x, y), (x + w, y), (x + w, y + h), (x, y + h)]),
                                 fill=fill_rgba, outline=stroke_rgba)
                    if stroke_rgba and sw > 1:
                        draw.line(tf([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]),
                                  fill=stroke_rgba, width=sw)
            elif tag in ("circle", "ellipse"):
                cx, cy = float(el.get("cx", 0)), float(el.get("cy", 0))
                rx = float(el.get("r") or el.get("rx") or 0)
                ry = float(el.get("r") or el.get("ry") or rx)
                fill_rgba, stroke_rgba, sw = paint(props)
                c = tf([(cx, cy)])[0]
                draw.ellipse([c[0] - rx * factor, c[1] - ry * factor, c[0] + rx * factor, c[1] + ry * factor],
                             fill=fill_rgba, outline=stroke_rgba, width=sw)
            elif tag == "path":
                fill_rgba, stroke_rgba, sw = paint(props)
                for sub in path_points(el.get("d") or ""):
                    pts = tf(sub)
                    if len(pts) > 2 and fill_rgba[3] > 0:
                        draw.polygon(pts, fill=fill_rgba)
                    if stroke_rgba:
                        draw.line(pts, fill=stroke_rgba, width=sw, joint="curve")
            elif tag in ("polygon", "polyline"):
                nums = [float(n) for n in re.findall(r"-?[\d.]+", el.get("points") or "")]
                pts = tf(list(zip(nums[0::2], nums[1::2])))
                fill_rgba, stroke_rgba, sw = paint(props)
                if tag == "polygon" and fill_rgba[3] > 0:
                    draw.polygon(pts, fill=fill_rgba)
                if stroke_rgba:
                    draw.line(pts, fill=stroke_rgba, width=sw)
            elif tag == "line":
                fill_rgba, stroke_rgba, sw = paint(props)
                pts = tf([(float(el.get("x1", 0)), float(el.get("y1", 0))),
                          (float(el.get("x2", 0)), float(el.get("y2", 0)))])
                if stroke_rgba:
                    draw.line(pts, fill=stroke_rgba, width=sw)
            elif tag == "text":
                size = float(re.findall(r"-?[\d.]+", props.get("font-size", "16"))[0] or 16) * factor
                fill_rgba, _, _ = paint(props)
                content = "".join(el.itertext())
                if not content.strip():
                    return
                anchor = {"start": "ls", "middle": "ms", "end": "rs"}.get(
                    props.get("text-anchor", "start"), "ls")
                x, y = float(el.get("x", 0)), float(el.get("y", 0))
                pos = tf([(x, y)])[0]
                font = load_font(max(6, int(round(size))))
                draw.text((pos[0], pos[1]), content, font=font, fill=fill_rgba, anchor=anchor)
        except (ValueError, TypeError):
            return

    try:
        # 用户单位 -> 设备像素：整体乘一个缩放矩阵，几何和线宽一起放大
        walk(root, (factor, 0.0, 0.0, factor, 0.0, 0.0))
    except Exception as exc:  # 子集渲染器的兜底：画个红框提醒
        draw.rectangle([0, 0, img.width - 1, img.height - 1], outline=(255, 0, 0, 255), width=3)
        log("  · Pillow 子集渲染出错：%s" % exc)

    out_size = (max(1, int(width * scale)), max(1, int(height * scale)))
    if img.size != out_size:
        img = img.resize(out_size, Image.LANCZOS)
    return img


# ---------------------------------------------------------------- 主流程


def png_size(path: Path) -> tuple[int, int]:
    with open(path, "rb") as fh:
        head = fh.read(33)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return (0, 0)
    return (int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="SVG -> PNG（视觉检查用的稳重兜底光栅化）")
    ap.add_argument("input", help="输入 SVG")
    ap.add_argument("output", help="输出 PNG")
    ap.add_argument("--width", type=int, default=0, help="目标宽度（CSS px）")
    ap.add_argument("--height", type=int, default=0, help="目标高度（CSS px）")
    ap.add_argument("--scale", type=float, default=1.0, help="像素倍率，默认 1")
    ap.add_argument("--at", type=float, default=None, help="定点截图时间（秒），如 12.5")
    ap.add_argument("--backend", choices=["auto", "browser", "resvg", "pillow", "cli"], default="auto")
    ap.add_argument("--fallback", action="store_true", help="强制 Pillow 子集光栅化")
    ap.add_argument("--timeout", type=float, default=25.0, help="单次后端超时（秒）")
    ap.add_argument("--verbose", "-v", action="store_true")
    args = ap.parse_args(argv)

    src = Path(args.input).resolve()
    dst = Path(args.output).resolve()
    if not src.exists():
        log("找不到输入文件：%s" % src)
        return 2
    dst.parent.mkdir(parents=True, exist_ok=True)
    QA_DIR.mkdir(parents=True, exist_ok=True)
    BUILD.mkdir(parents=True, exist_ok=True)

    svg = src.read_text(encoding="utf-8")
    svg = flatten_css_vars(svg)

    if args.at is not None:
        svg, touched = apply_animation_time(svg, args.at)
        if args.verbose:
            log("· 定点 %.3fs：烘焙了 %d 个动画元素" % (args.at, touched))

    # 宽高：优先命令行，其次 SVG 自身
    m = re.search(r"<svg[^>]*\swidth=\"([\d.]+)", svg)
    width = args.width or (int(float(m.group(1))) if m else 880)
    m = re.search(r"<svg[^>]*\sheight=\"([\d.]+)", svg)
    height = args.height or (int(float(m.group(1))) if m else 200)
    svg = re.sub(r"(<svg[^>]*?\swidth=\")([\d.]+)(\")", r"\g<1>%d\g<3>" % width, svg, count=1)
    svg = re.sub(r"(<svg[^>]*?\sheight=\")([\d.]+)(\")", r"\g<1>%d\g<3>" % height, svg, count=1)

    tmp_svg = QA_DIR / ("_raster_%s.svg" % src.stem)
    tmp_svg.write_text(svg, encoding="utf-8")

    attempts: list[str] = []
    backend_used = ""

    want_pillow = args.fallback or args.backend == "pillow"
    if not want_pillow:
        # 1) 浏览器
        if args.backend in ("auto", "browser"):
            html = write_html(svg, width, height, args.at)
            url = "file:///" + html.as_posix()
            for name, exe in find_browsers():
                for strategy in ("new", "old"):
                    ok, detail = run_browser(exe, strategy, url, dst, width, height, args.scale, args.timeout)
                    attempts.append("browser:%s/%s %s" % (name, strategy, detail))
                    if ok:
                        backend_used = "browser:%s/headless=%s" % (name, strategy)
                        break
                if backend_used:
                    break
            if not backend_used and args.verbose:
                for name, exe in find_browsers()[:1]:
                    ok, detail = probe_browser(exe, args.timeout)
                    log("  · %s --dump-dom 探针：%s（%s）" % (name, "可启动" if ok else "不可用", detail))

        # 2) resvg
        if not backend_used and args.backend in ("auto", "resvg"):
            ready, why = ensure_resvg(args.verbose)
            if ready:
                ok, detail = run_resvg(tmp_svg, dst, width, height, args.scale, args.timeout)
                attempts.append("resvg %s" % detail)
                if ok:
                    backend_used = "resvg"
            else:
                attempts.append("resvg %s" % why)

        # 3) 系统 CLI
        if not backend_used and args.backend in ("auto", "cli"):
            ok, name = try_cli_backends(tmp_svg, dst, width, height, args.scale, args.timeout)
            attempts.append("cli %s" % (name or "无可用命令行光栅化器"))
            if ok:
                backend_used = "cli:%s" % name

    # 4) Pillow
    if not backend_used:
        img = render_pillow(svg, width, height, args.scale)
        img.save(dst)
        backend_used = "pillow"
        attempts.append("pillow 子集光栅化")

    if args.verbose or args.backend == "auto":
        for line in attempts:
            log("  · 尝试 %s" % line)

    if not dst.exists():
        log("所有后端都失败：")
        for line in attempts:
            log("  - " + line)
        return 1

    w, h = png_size(dst)
    size = dst.stat().st_size
    log("已生成 %s" % dst)
    log("  后端：%s" % backend_used)
    log("  尺寸：%d × %d px" % (w, h))
    log("  大小：%d 字节（%.1f KB）" % (size, size / 1024))
    if args.at is not None:
        log("  定点：%.3f s" % args.at)
    return 0


if __name__ == "__main__":
    sys.exit(main())
