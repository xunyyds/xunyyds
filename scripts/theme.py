#!/usr/bin/env python3
"""个人主页所有 SVG 卡片共用的设计令牌与小工具（颜色 / 字体 / 文本度量）。"""

# 亮色 / 暗色两套主题，键名保持一致，渲染时直接按主题取色
THEMES = {
    "light": {
        "bg": "#ffffff",
        "panel": "#f6f8fa",
        "border": "#d1d9e0",
        "divider": "#e4e8ec",
        "text": "#1f2328",
        "muted": "#59636e",
        "faint": "#6a737d",
        "accent": "#2f81f7",
        "green": "#1a7f37",
        "purple": "#8250df",
        "pink": "#bf4b8a",
        "orange": "#bc4c00",
        "teal": "#0d9488",
        "track": "#eaeef2",
        "shadow": "#1f2328",
    },
    "dark": {
        "bg": "#0d1117",
        "panel": "#161b22",
        "border": "#30363d",
        "divider": "#242a31",
        "text": "#e6edf3",
        "muted": "#9198a1",
        "faint": "#7d8590",
        "accent": "#4493f8",
        "green": "#3fb950",
        "purple": "#ab7df8",
        "pink": "#f778ba",
        "orange": "#db6d28",
        "teal": "#2dd4bf",
        "track": "#21262d",
        "shadow": "#000000",
    },
}

FONT = (
    "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans SC',"
    "'PingFang SC','Hiragino Sans GB','Microsoft YaHei',sans-serif"
)

MONO = (
    "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,"
    "'Liberation Mono','Courier New',monospace"
)


def esc(value):
    """转义 XML 文本与属性。"""
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def text_width(text, size):
    """粗略估算文本宽度：中日韩字符按 1em，其余按 0.6em。"""
    total = 0.0
    for ch in str(text):
        total += size if ord(ch) > 0x2E80 else size * 0.6
    return total


def fmt_int(value):
    """千分位整数；None 显示为 --。"""
    if value is None:
        return "--"
    return "{:,}".format(int(value))


def fmt_short(value):
    """大数字缩写：12345 -> 12.3k，1200000 -> 1.2M。"""
    if value is None:
        return "--"
    number = float(value)
    for unit, scale in (("M", 1000000.0), ("k", 1000.0)):
        if abs(number) >= scale:
            text = "%.1f" % (number / scale)
            return text.rstrip("0").rstrip(".") + unit
    return "{:,}".format(int(number))


def fmt_bytes(value):
    """字节数转可读体积。"""
    if value is None:
        return "--"
    size = float(value)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return "%d B" % int(size)
            return "%.1f %s" % (size, unit)
        size /= 1024.0
    return "%.1f GB" % size


def root_style(theme, extra=""):
    """把主题变量写进 :root，供 CSS 里 var() 使用（避免属性里写 var）。"""
    return (
        ":root{--bg:%s;--panel:%s;--border:%s;--divider:%s;--text:%s;--muted:%s;"
        "--faint:%s;--accent:%s;--green:%s;--purple:%s;--pink:%s;--orange:%s;"
        "--teal:%s;--track:%s;--shadow:%s;%s}"
        % (
            theme["bg"],
            theme["panel"],
            theme["border"],
            theme["divider"],
            theme["text"],
            theme["muted"],
            theme["faint"],
            theme["accent"],
            theme["green"],
            theme["purple"],
            theme["pink"],
            theme["orange"],
            theme["teal"],
            theme["track"],
            theme["shadow"],
            extra,
        )
    )
