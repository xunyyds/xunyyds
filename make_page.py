#!/usr/bin/env python3
"""生成 web/index.html：GitHub Pages 静态部署就绪的精致小游戏单页应用。

特性：
  - GitHub Primer Dark / Light 双主题切换
  - 真实贡献热力图 + 多预设棋盘 + 鼠标悬停显示日期与贡献次数
  - Platane/snk 最优吃贡献格贪吃蛇（渐细高光蛇身、吐信、动感眼珠、吃格波纹粒子）
  - 独立 2D 糖豆鬼抓人（24→24→3 MLP 固定步长确定性推理 + 插值 60fps 渲染 + 5 种矢量道具）
  - 移动端自适应 + 触控虚拟摇杆/冲刺键 + 键盘 WASD/方向键接管
  - AI 思维透视 2.0（目标连线、决策矢量、24 隐层神经元激活热力条）+ 浏览器演化训练台
  - 支持 prefers-reduced-motion、标签页隐藏自动暂停、页面可见错误诊断栏
"""

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import bean_arena as A  # noqa: E402
import snk_solver as S  # noqa: E402

WEIGHTS = ROOT / "scripts" / "bean_policy_weights.json"
OUT = ROOT / "web" / "index.html"


def _load_data_json():
    for candidate in (ROOT / "build" / "data.json", ROOT / "data.example.json"):
        if candidate.is_file():
            return json.loads(candidate.read_text(encoding="utf-8"))
    weeks = [[{"date": "2026-01-01", "count": (c * 3 + r * 5) % 12 if (c + r) % 3 == 0 else 0}
              for r in range(7)] for c in range(53)]
    return {"user": {"login": "demo"}, "calendar": {"weeks": weeks}}


def _compact_calendar(data):
    weeks = ((data or {}).get("calendar") or {}).get("weeks") or []
    grid = []
    for c in range(S.COLS):
        col_cells = []
        w = weeks[c] if c < len(weeks) else []
        for r in range(S.ROWS):
            d = w[r] if r < len(w) else {}
            col_cells.append([int((d or {}).get("count") or 0), str((d or {}).get("date") or "")])
        grid.append(col_cells)
    return {
        "login": ((data or {}).get("user") or {}).get("login") or "xunyyds",
        "grid": grid,
    }


def main():
    w = json.loads(WEIGHTS.read_text(encoding="utf-8"))
    net = {
        "input_dim": w["input_dim"],
        "hidden_dim": w["hidden_dim"],
        "output_dim": w["output_dim"],
        "W1": w["W1"],
        "b1": w["b1"],
        "W2": w["W2"],
        "b2": w["b2"],
    }
    cal = _compact_calendar(_load_data_json())

    html = r"""<!doctype html>
<html lang="zh-CN" data-theme="dark">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>Contributions Arena · 最优吃格贪吃蛇 × 糖豆 AI 鬼抓人</title>
<style>
  :root[data-theme="dark"] {
    --bg: #0b0f16; --surface: #151b24; --surface-2: #1f2631; --border: #2e3746;
    --divider: #232b36; --text: #edf2f7; --muted: #8b97a8; --faint: #636e7e;
    --accent: #4493f8; --accent-soft: rgba(68,147,248,.16);
    --green: #3fb950; --danger: #f85149; --warn: #d29922; --purple: #bc8cff;
    --lv0: #1b222d; --lv1: #0e4429; --lv2: #006d32; --lv3: #26a641; --lv4: #39d353;
    --stage-bg: #10151d; --slot-border: rgba(255,255,255,.04);
    --shadow: 0 12px 32px rgba(0,0,0,.45);
  }
  :root[data-theme="light"] {
    --bg: #f3f6fa; --surface: #ffffff; --surface-2: #f1f4f8; --border: #d0d7de;
    --divider: #e4e9ef; --text: #1f2328; --muted: #59636e; --faint: #8c959f;
    --accent: #0969da; --accent-soft: rgba(9,105,218,.1);
    --green: #1a7f37; --danger: #cf222e; --warn: #9a6700; --purple: #8250df;
    --lv0: #ebedf0; --lv1: #9be9a8; --lv2: #40c463; --lv3: #30a14e; --lv4: #216e39;
    --stage-bg: #fafbfd; --slot-border: rgba(31,35,40,.06);
    --shadow: 0 8px 24px rgba(31,35,40,.08);
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 18px 14px 44px;
    background: var(--bg); color: var(--text);
    font: 14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans SC","PingFang SC",sans-serif;
    transition: background .2s, color .2s;
    -webkit-tap-highlight-color: transparent;
  }
  .app { max-width: 1040px; margin: 0 auto; display: flex; flex-direction: column; gap: 12px; }
  #errBanner {
    display: none; padding: 10px 14px; border-radius: 10px; font-size: 12.5px;
    background: rgba(248,81,73,.14); border: 1px solid rgba(248,81,73,.5); color: var(--danger);
  }

  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
    padding: 13px 15px; box-shadow: var(--shadow);
  }
  .topbar {
    display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;
  }
  .brand { display: flex; align-items: center; gap: 10px; }
  .brand-bar { width: 4px; height: 24px; border-radius: 2px; background: linear-gradient(180deg, var(--green), #f97316); }
  .brand h1 { font-size: 15.5px; margin: 0; font-weight: 700; letter-spacing: .2px; }
  .brand .sub { font-size: 11.5px; color: var(--muted); }
  .top-actions { display: flex; gap: 7px; flex-wrap: wrap; align-items: center; }

  select, button, input[type="number"] {
    background: var(--surface-2); color: var(--text); border: 1px solid var(--border);
    border-radius: 8px; padding: 6px 10px; font: inherit; font-size: 12.5px; cursor: pointer;
    min-height: 32px; transition: border-color .15s, background .15s, transform .08s;
  }
  button:hover, select:hover { border-color: var(--accent); }
  button:active { transform: translateY(1px); }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
  button.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); font-weight: 600; }
  button.danger-btn { border-color: rgba(248,81,73,.45); color: var(--danger); }

  /* 主舞台内的双轨紧凑 HUD */
  .stage-card { padding: 13px 15px; position: relative; }
  .hud-strip {
    display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 10px;
  }
  .hud-box {
    background: var(--surface-2); border: 1px solid var(--divider); border-radius: 10px; padding: 9px 12px;
  }
  .hud-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 5px; gap: 6px; }
  .hud-title { font-weight: 700; font-size: 13px; display: flex; align-items: center; gap: 6px; }
  .badge {
    font-size: 11px; padding: 1.5px 8px; border-radius: 999px; font-weight: 600; white-space: nowrap;
    background: var(--surface); color: var(--muted); border: 1px solid var(--border);
  }
  .badge.win { background: rgba(63,185,80,.16); color: var(--green); border-color: rgba(63,185,80,.45); }
  .badge.live { background: rgba(68,147,248,.16); color: var(--accent); border-color: rgba(68,147,248,.45); }
  .badge.dead { background: rgba(248,81,73,.16); color: var(--danger); border-color: rgba(248,81,73,.45); }

  .prog-track { height: 7px; border-radius: 999px; background: var(--surface); overflow: hidden; margin: 4px 0 6px; }
  .prog-fill { height: 100%; border-radius: 999px; transition: width .12s linear; }
  .hud-meta {
    display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap;
    font-size: 11.5px; color: var(--muted); font-variant-numeric: tabular-nums;
  }
  .pips { display: inline-flex; gap: 4px; align-items: center; }
  .pip { width: 8px; height: 8px; border-radius: 50%; display: inline-block; transition: opacity .2s, transform .2s; }
  .pip.out { opacity: .22; transform: scale(.75); }

  .stage-wrap {
    position: relative; border-radius: 11px; overflow: hidden;
    background: var(--stage-bg); border: 1px solid var(--divider);
  }
  canvas#cv { width: 100%; height: auto; display: block; cursor: crosshair; touch-action: none; }
  .tooltip {
    position: absolute; pointer-events: none; padding: 5px 9px; border-radius: 7px;
    background: var(--surface-2); border: 1px solid var(--border); color: var(--text);
    font-size: 11.5px; box-shadow: 0 4px 14px rgba(0,0,0,.35); display: none; z-index: 12;
  }
  .legend-strip {
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;
    margin-top: 8px; font-size: 11.5px; color: var(--muted);
  }
  .legend-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: center; }
  .dot { width: 8.5px; height: 8.5px; border-radius: 50%; display: inline-block; margin-right: 4px; }

  .ctrl-bar {
    display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between;
    margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--divider);
  }
  .ctrl-group { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
  .seed-chip {
    font-family: ui-monospace,monospace; font-size: 11.5px; padding: 4px 8px; border-radius: 7px;
    background: var(--surface-2); border: 1px solid var(--divider); color: var(--muted); cursor: pointer;
  }
  .seed-chip:hover { border-color: var(--accent); color: var(--text); }

  /* 移动端 / 玩家接管虚拟摇杆 */
  .touch-pad {
    display: none; margin-top: 10px; padding: 10px 14px; border-radius: 12px;
    background: var(--surface-2); border: 1px solid var(--border);
    align-items: center; justify-content: space-between; gap: 14px; user-select: none;
  }
  .touch-pad.show { display: flex; }
  .joy-base {
    position: relative; width: 96px; height: 96px; border-radius: 50%;
    background: var(--surface); border: 2px solid var(--border); touch-action: none;
  }
  .joy-knob {
    position: absolute; left: 50%; top: 50%; width: 38px; height: 38px;
    margin: -19px 0 0 -19px; border-radius: 50%;
    background: var(--accent); box-shadow: 0 4px 12px rgba(68,147,248,.4);
    pointer-events: none;
  }
  .dash-btn {
    height: 62px; min-width: 110px; border-radius: 14px; font-weight: 700; font-size: 14px;
    background: linear-gradient(135deg, #f97316, #ef4444); color: #fff; border: none;
    touch-action: none;
  }
  .dash-btn:active { transform: scale(.96); }

  /* 底部双栏与神经洞察 */
  .bottom-grid { display: grid; grid-template-columns: 1.15fr .85fr; gap: 12px; }
  .bean-rows { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .bean-pill {
    border: 1px solid var(--divider); background: var(--surface-2); border-radius: 10px;
    padding: 8px 10px; display: flex; flex-direction: column; gap: 4px; cursor: pointer;
    transition: border-color .15s, transform .1s;
  }
  .bean-pill:hover { border-color: var(--accent); }
  .bean-pill.focused { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent-soft); }
  .bean-pill.hunter { border-color: rgba(248,81,73,.55); }
  .bean-pill.dead { opacity: .5; }
  .bp-top { display: flex; align-items: center; justify-content: space-between; font-size: 12.5px; font-weight: 600; }
  .bp-sub { font-size: 11px; color: var(--muted); font-variant-numeric: tabular-nums; display: flex; justify-content: space-between; }

  .xray-inspector {
    margin-top: 9px; padding: 9px 11px; border-radius: 10px;
    background: var(--surface-2); border: 1px solid var(--divider);
  }
  .xi-head { display: flex; justify-content: space-between; font-size: 11.5px; color: var(--muted); margin-bottom: 6px; }
  .neuron-strip { display: grid; grid-template-columns: repeat(24, 1fr); gap: 2px; height: 14px; margin-bottom: 7px; }
  .n-cell { border-radius: 2px; transition: background .08s; }
  .xi-bars { display: grid; grid-template-columns: 1fr 1fr; gap: 6px 12px; font-size: 11px; color: var(--muted); }
  .xi-bar-row { display: flex; align-items: center; gap: 6px; }
  .xi-bar-track { flex: 1; height: 5px; background: var(--surface); border-radius: 99px; overflow: hidden; }
  .xi-bar-fill { height: 100%; border-radius: 99px; }

  .event-log {
    margin-top: 9px; max-height: 98px; overflow-y: auto; font-size: 11.5px; color: var(--muted);
    background: var(--surface-2); border: 1px solid var(--divider); border-radius: 9px;
    padding: 7px 10px; display: flex; flex-direction: column; gap: 3px;
  }

  .train-panel { display: flex; flex-direction: column; gap: 10px; }
  .stat-row { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
  .stat-box { background: var(--surface-2); border: 1px solid var(--divider); border-radius: 9px; padding: 7px 10px; }
  .stat-box .k { font-size: 11px; color: var(--muted); }
  .stat-box .v { font-size: 15px; font-weight: 700; font-variant-numeric: tabular-nums; margin-top: 1px; }
  canvas#chart { width: 100%; height: 84px; display: block; border-radius: 8px; background: var(--surface-2); border: 1px solid var(--divider); }

  .kbd {
    display: inline-block; padding: 1px 5px; font-size: 10.5px; border-radius: 4px;
    border: 1px solid var(--border); background: var(--surface-2); font-family: ui-monospace,monospace;
  }
  details summary { cursor: pointer; font-weight: 600; font-size: 13px; color: var(--text); }

  @media (max-width: 800px) {
    .hud-strip, .bottom-grid { grid-template-columns: 1fr; }
  }
  @media (max-width: 540px) {
    body { padding: 10px 8px 32px; }
    .bean-rows { grid-template-columns: 1fr; }
    .stat-row { grid-template-columns: 1fr 1fr; }
    select, button { min-height: 36px; font-size: 12px; }
    .ctrl-bar { gap: 10px; }
  }
</style>
</head>
<body>
<div class="app">
  <div id="errBanner" role="alert"></div>

  <header class="card topbar">
    <div class="brand">
      <div class="brand-bar"></div>
      <div>
        <h1>Contributions Arena · 最优吃格贪吃蛇 × 糖豆 AI 鬼抓人</h1>
        <div class="sub">蛇与豆完全独立：蛇寻路清空贡献格即胜 · 糖豆由 24→24→3 神经网络实时驱动</div>
      </div>
    </div>
    <div class="top-actions">
      <select id="boardPreset" title="切换贡献热力图">
        <option value="user">📊 真实贡献图 (@__LOGIN__)</option>
        <option value="sparse">🌱 稀疏热力图</option>
        <option value="dense">🔥 高活跃热力图</option>
        <option value="random">🎲 随机分布</option>
      </select>
      <select id="snakeColor" title="贪吃蛇主色">
        <option value="#f97316">🟠 活力橙蛇</option>
        <option value="#3b82f6">🔵 极光蓝蛇</option>
        <option value="#ec4899">🩷 霓虹粉蛇</option>
        <option value="#8b5cf6">🟣 星云紫蛇</option>
      </select>
      <button id="themeBtn">☀️ 浅色</button>
    </div>
  </header>

  <section class="card stage-card">
    <div class="hud-strip">
      <div class="hud-box">
        <div class="hud-head">
          <div class="hud-title">🐍 贪吃蛇 · 最优寻路</div>
          <span class="badge live" id="snkBadge">觅食中</span>
        </div>
        <div class="prog-track"><div class="prog-fill" id="snkBar" style="width:0%;background:var(--green)"></div></div>
        <div class="hud-meta">
          <span id="snkProgress">已吃 0 / 0 贡献格</span>
          <span id="snkSteps">步数 0 · 蛇长 4</span>
        </div>
      </div>

      <div class="hud-box">
        <div class="hud-head">
          <div class="hud-title">👻 糖豆鬼抓人 · 24→24→3 MLP</div>
          <span class="badge live" id="beanBadge">追逐中</span>
        </div>
        <div class="prog-track"><div class="prog-fill" id="hunterBar" style="width:100%;background:var(--danger)"></div></div>
        <div class="hud-meta">
          <span id="beanMeta">抓人者：-- · 体力 100%</span>
          <span id="runnerMeta">存活：<span class="pips" id="runnerPips"></span></span>
        </div>
      </div>
    </div>

    <div class="stage-wrap">
      <canvas id="cv" width="1760" height="384"></canvas>
      <div class="tooltip" id="tip"></div>
    </div>

    <div class="legend-strip">
      <div class="legend-row" id="legendRow"></div>
      <div class="legend-row">
        <span>⚡加速</span><span>🛡️护盾</span><span>☠️毒刺</span><span>🐌减速带</span><span>👻隐身</span>
      </div>
    </div>

    <div class="ctrl-bar">
      <div class="ctrl-group">
        <button class="primary" id="playPause">⏸ 暂停</button>
        <button id="restartAll">🔄 新开一局</button>
        <button id="restartSnk">🐍 重置蛇</button>
        <button id="restartArena">👻 重置豆局</button>
        <span class="seed-chip" id="seedTag" title="点击复播同一局种子">#20261202</span>
        <select id="speedSel" title="运行倍速">
          <option value="0.5">0.5×</option>
          <option value="1" selected>1×</option>
          <option value="2">2×</option>
          <option value="4">4×</option>
        </select>
      </div>
      <div class="ctrl-group">
        <button id="xrayBtn">🔍 AI 透视：开</button>
        <button id="motionBtn" title="切换动效强度">✨ 特效：开</button>
        <select id="playerSel" title="亲自操控一只豆子">
          <option value="-1">🤖 观战（全 AI）</option>
          <option value="0">🎮 操控：唐豆</option>
          <option value="1">🎮 操控：豆花</option>
          <option value="2">🎮 操控：豆沙</option>
          <option value="3">🎮 操控：豆芽</option>
        </select>
      </div>
    </div>

    <!-- 触控虚拟摇杆（选择操控豆子时自动显示，手机/平板可用） -->
    <div class="touch-pad" id="touchPad">
      <div style="display:flex;align-items:center;gap:12px">
        <div class="joy-base" id="joyBase"><div class="joy-knob" id="joyKnob"></div></div>
        <div style="font-size:12px;color:var(--muted)">
          <div><b>拖动摇杆</b>控制移动</div>
          <div>桌面端也支持 <span class="kbd">WASD</span> / <span class="kbd">方向键</span> + <span class="kbd">Space</span></div>
        </div>
      </div>
      <button class="dash-btn" id="dashBtn">⚡ 冲刺</button>
    </div>
  </section>

  <section class="bottom-grid">
    <div class="card">
      <div class="hud-head">
        <div class="hud-title">🧠 豆子实时神经推理（点击卡片切换观察）</div>
        <span class="badge" id="timeTag">0.00s</span>
      </div>
      <div class="bean-rows" id="beanCards"></div>

      <div class="xray-inspector" id="xrayPanel">
        <div class="xi-head">
          <span id="xiTitle">神经元激活（隐层 24 维 tanh）</span>
          <span id="xiAction">steer (0.00, 0.00) · dash 0%</span>
        </div>
        <div class="neuron-strip" id="neuronStrip"></div>
        <div class="xi-bars" id="xiBars"></div>
      </div>

      <div class="event-log" id="evLog"></div>
    </div>

    <div class="card train-panel">
      <div class="hud-head" style="margin-bottom:0">
        <div class="hud-title">🧬 浏览器在线演化训练</div>
        <div class="ctrl-group">
          <button id="trainBtn">▶ 开启演化</button>
          <button id="resetWeights" class="danger-btn">恢复预训练</button>
        </div>
      </div>
      <div class="stat-row">
        <div class="stat-box"><div class="k">演化代数</div><div class="v" id="genVal">0</div></div>
        <div class="stat-box"><div class="k">鬼胜率(近8局)</div><div class="v" id="winVal">--</div></div>
        <div class="stat-box"><div class="k">平均缠斗</div><div class="v" id="durVal">--</div></div>
      </div>
      <canvas id="chart" width="420" height="84"></canvas>
      <div style="font-size:11.5px;color:var(--muted);line-height:1.45">
        使用 <b>(1+4) 进化策略</b> 在本地对 <code>24→24→3</code> MLP 做轻量变异评估，优胜权重存至 <code>localStorage</code> 并即时驱动下一局。
      </div>
    </div>
  </section>

  <details class="card" id="trainDataCard">
    <summary>📊 离线训练基准与调参记录 · 当前上线权重 <span class="badge" id="modelVersion">v--</span></summary>
    <div class="stat-row" id="offlineMetrics" style="margin-top:10px"></div>
    <div style="overflow-x:auto;margin-top:10px">
      <table id="trainTable" style="width:100%;border-collapse:collapse;font-size:11.5px;font-variant-numeric:tabular-nums">
        <thead><tr style="color:var(--muted);text-align:left;border-bottom:1px solid var(--divider)">
          <th style="padding:5px 6px">实验</th><th style="padding:5px 6px">主动靠近%</th>
          <th style="padding:5px 6px">鬼胜率%</th><th style="padding:5px 6px">时长s</th><th style="padding:5px 6px">抓捕数</th>
        </tr></thead>
        <tbody></tbody>
      </table>
    </div>
    <div style="font-size:11px;color:var(--muted);margin-top:10px;line-height:1.6">
      「主动靠近%」= 逃跑者与鬼距离缩短的转移占比（越低越好）。当前上线 = <b>30 局真实玩家数据的
      行为克隆</b>（GPU 训练）。底层管线按 <b>DeepSeek-R1 思路</b> 实现：冷启动 SFT → <b>GRPO</b>
      （组相对策略优化，组均值当地基线、无需 critic）→ <b>可验证奖励</b>（胜负/抓捕/卡死率/速度/靠近率，全客观）→
      <b>拒绝采样</b>。64 隐层 + GRPO 的胜率与流畅度更高，但靠近率权衡更大（详见仓库 TRAINING.md）。
    </div>
  </details>
</div>

<script>
"use strict";

// ---------- 异常可见保护 ----------
function showError(msg) {
  const b = document.getElementById("errBanner");
  if (b) { b.style.display = "block"; b.textContent = "运行异常：" + msg; }
}
if (typeof window !== "undefined" && window.addEventListener) {
  window.addEventListener("error", e => showError(e.message || String(e)));
  window.addEventListener("unhandledrejection", e => showError(String(e.reason || e)));
}

const MODEL_META = __MODEL_META__;
const TRAIN_HISTORY = [
  { name: "进化权重(贴墙卡死)", toward: 4.02, win: 40, dur: 16.27, cap: 1.60, current: false },
  { name: "玩家BC (当前上线)",   toward: 10.5, win: 52, dur: 14.87, cap: 2.10, current: true  },
  { name: "玩家BC + GRPO(675)",  toward: 10.8, win: 54, dur: 15.33, cap: 2.20, current: false },
  { name: "64隐层SFT(1795)",    toward: 14.4, win: 70, dur: 13.50, cap: 2.50, current: false },
  { name: "64隐层+GRPO(1795)",  toward: 16.5, win: 76, dur: 14.39, cap: 2.76, current: false },
];

function renderTrainData() {
  const mv = document.getElementById("modelVersion");
  if (mv) mv.textContent = "v" + (MODEL_META.version || "?");
  const m = MODEL_META.metrics || {};
  const om = document.getElementById("offlineMetrics");
  if (om) {
    om.innerHTML = [
      ["主动靠近率", (m.approach_tot_pct ?? m.far_toward_pct ?? "--") + "%"],
      ["鬼胜率", ((m.hunter_win_rate ?? 0) * 100).toFixed(0) + "%"],
      ["平均时长", (m.avg_duration ?? "--") + "s"],
      ["平均抓捕", m.avg_captures ?? "--"],
      ["评估局数", m.episodes ?? "--"],
      ["网络结构", "24→24→3"],
    ].map(([k, v]) => `<div class="stat-box"><div class="k">${k}</div><div class="v" style="font-size:14px">${v}</div></div>`).join("");
  }
  const tbody = document.querySelector("#trainTable tbody");
  if (tbody) {
    tbody.innerHTML = TRAIN_HISTORY.map(r => {
      const st = r.current ? "background:var(--accent-soft);font-weight:600;color:var(--accent)" : "";
      return `<tr style="${st};border-bottom:1px solid var(--divider)">
        <td style="padding:5px 6px">${r.current ? "▶ " : ""}${r.name}</td>
        <td style="padding:5px 6px">${r.toward}%</td>
        <td style="padding:5px 6px">${r.win}%</td>
        <td style="padding:5px 6px">${r.dur}s</td>
        <td style="padding:5px 6px">${r.cap ?? "--"}</td>
      </tr>`;
    }).join("");
  }
}

// ---------- 物理与几何常量（居中对齐 880×192：53*15-3 = 792，两侧留白各 44px）----------
const COLS = 53, ROWS = 7, CELL = 12, GAP = 3, STEP = CELL + GAP;
const GRID_X = 44, GRID_Y = 36;
const LOGIC_W = 880, LOGIC_H = 192;
const MIN_X = -0.2, MAX_X = COLS - 1 + 0.2;
const MIN_Y = -0.2, MAX_Y = ROWS - 1 + 0.2;
const FIXED_DT = 0.05; // 与 Python bean_arena.DT 严格一致

const HUNTER_SPEED = __HUNTER_SPEED__, RUNNER_SPEED = __RUNNER_SPEED__;
const CATCH_R = 1.05, PICKUP_R = 0.98;
const STAMINA_DRAIN = __STAMINA_DRAIN__, STAMINA_GAIN = 0.34, TRAP_LOSS = 0.26;
const SLOW_FACTOR = __SLOW_FACTOR__, GHOST_SECONDS = __GHOST_SECONDS__;
const BEAN_META = [
  { name: "唐豆", color: "#ff8a5c", hi: "#ffb899" },
  { name: "豆花", color: "#ffd166", hi: "#ffe6a6" },
  { name: "豆沙", color: "#c084fc", hi: "#dfbaff" },
  { name: "豆芽", color: "#4ecdc4", hi: "#97e8e2" },
];

const USER_CALENDAR = __USER_CALENDAR__;
const BASE_NET = __NET__;

// ---------- 主题、偏好与安全工具 ----------
const cv = document.getElementById("cv"), ctx = cv ? cv.getContext("2d") : null;
const chartCv = document.getElementById("chart"), chartCtx = chartCv ? chartCv.getContext("2d") : null;
const tip = document.getElementById("tip");

let theme = "dark", showXray = true, speedMul = 1, paused = false, playerIdx = -1, focusBean = -1;
let reducedMotion = (typeof window !== "undefined" && typeof window.matchMedia === "function")
  ? window.matchMedia("(prefers-reduced-motion: reduce)").matches : false;
const keysDown = new Set();
let joyVec = { x: 0, y: 0, active: false }, touchDash = false;
let currentSeed = 20261202;

const THEME_FALLBACK = {
  "--lv0":"#1b222d","--lv1":"#0e4429","--lv2":"#006d32","--lv3":"#26a641","--lv4":"#39d353",
  "--surface":"#151b24","--surface-2":"#1f2631","--accent":"#4493f8","--green":"#3fb950",
  "--muted":"#8b97a8","--slot-border":"rgba(255,255,255,.04)"
};
function cssVar(name) {
  try {
    if (typeof getComputedStyle === "function" && document.documentElement) {
      const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      if (v) return v;
    }
  } catch (e) {}
  return THEME_FALLBACK[name] || "#888";
}

function rRect(c, x, y, w, h, r) {
  c.beginPath();
  if (typeof c.roundRect === "function") c.roundRect(x, y, w, h, r);
  else {
    const rr = Math.min(r, w / 2, h / 2);
    c.moveTo(x + rr, y);
    c.arcTo(x + w, y, x + w, y + h, rr);
    c.arcTo(x + w, y + h, x, y + h, rr);
    c.arcTo(x, y + h, x, y, rr);
    c.arcTo(x, y, x + w, y, rr);
    c.closePath();
  }
}
function safeEllipse(c, x, y, rx, ry, rot = 0) {
  c.beginPath();
  if (typeof c.ellipse === "function") c.ellipse(x, y, rx, ry, rot, 0, Math.PI * 2);
  else c.arc(x, y, (rx + ry) * 0.5, 0, Math.PI * 2);
}

// 绑定 UI 控件
(function bindUI() {
  const tb = document.getElementById("themeBtn");
  if (tb) tb.onclick = () => {
    theme = theme === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", theme);
    tb.textContent = theme === "dark" ? "☀️ 浅色" : "🌙 深色";
  };
  const xb = document.getElementById("xrayBtn");
  if (xb) {
    xb.classList.add("active");
    xb.onclick = () => {
      showXray = !showXray;
      xb.textContent = "🔍 AI 透视：" + (showXray ? "开" : "关");
      xb.classList.toggle("active", showXray);
    };
  }
  const mb = document.getElementById("motionBtn");
  const syncMotionBtn = () => {
    if (!mb) return;
    mb.textContent = reducedMotion ? "✨ 特效：简洁" : "✨ 特效：开";
    mb.classList.toggle("active", !reducedMotion);
  };
  syncMotionBtn();
  if (mb) mb.onclick = () => { reducedMotion = !reducedMotion; syncMotionBtn(); };

  const sp = document.getElementById("speedSel");
  if (sp) sp.onchange = e => { speedMul = parseFloat(e.target.value); };
  const ps = document.getElementById("playerSel");
  if (ps) ps.onchange = e => {
    playerIdx = parseInt(e.target.value, 10);
    if (playerIdx >= 0) focusBean = playerIdx;
    const tp = document.getElementById("touchPad");
    if (tp) tp.classList.toggle("show", playerIdx >= 0);
  };
  const pp = document.getElementById("playPause");
  if (pp) pp.onclick = () => {
    paused = !paused;
    pp.textContent = paused ? "▶ 继续" : "⏸ 暂停";
  };
  const st = document.getElementById("seedTag");
  if (st) st.onclick = () => { resetSnake(); resetArena(currentSeed); };

  if (typeof window !== "undefined" && window.addEventListener) {
    window.addEventListener("keydown", e => {
      if (["ArrowUp","ArrowDown","ArrowLeft","ArrowRight"," "].includes(e.key) && playerIdx >= 0) e.preventDefault();
      keysDown.add(e.key.toLowerCase());
    });
    window.addEventListener("keyup", e => keysDown.delete(e.key.toLowerCase()));
  }
  if (typeof document !== "undefined" && document.addEventListener) {
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) lastTs = null;
      else lastTs = null;
    });
  }

  // 虚拟摇杆事件（PointerEvent，触屏/鼠标通用）
  const jb = document.getElementById("joyBase"), jk = document.getElementById("joyKnob");
  if (jb && jk) {
    let pid = null;
    const updateJoy = e => {
      const r = jb.getBoundingClientRect();
      const dx = e.clientX - (r.left + r.width / 2);
      const dy = e.clientY - (r.top + r.height / 2);
      const maxR = r.width * 0.36;
      const d = Math.hypot(dx, dy);
      const s = d > maxR ? maxR / d : 1;
      const kx = dx * s, ky = dy * s;
      jk.style.transform = `translate(${kx}px, ${ky}px)`;
      joyVec = { x: kx / maxR, y: ky / maxR, active: d > 4 };
    };
    const endJoy = () => { pid = null; jk.style.transform = "translate(0px,0px)"; joyVec = { x: 0, y: 0, active: false }; };
    jb.addEventListener("pointerdown", e => { pid = e.pointerId; jb.setPointerCapture(pid); updateJoy(e); });
    jb.addEventListener("pointermove", e => { if (e.pointerId === pid) updateJoy(e); });
    jb.addEventListener("pointerup", e => { if (e.pointerId === pid) endJoy(); });
    jb.addEventListener("pointercancel", endJoy);
  }
  const db = document.getElementById("dashBtn");
  if (db) {
    db.addEventListener("pointerdown", e => { e.preventDefault(); touchDash = true; });
    db.addEventListener("pointerup", () => { touchDash = false; });
    db.addEventListener("pointercancel", () => { touchDash = false; });
  }
})();

// ---------- 模型权重与 24 维特征（与 bean_arena.py 严格一致）----------
function cloneNet(w) {
  return {
    input_dim: w.input_dim, hidden_dim: w.hidden_dim, output_dim: w.output_dim,
    W1: w.W1.map(r => r.slice()), b1: w.b1.slice(),
    W2: w.W2.map(r => r.slice()), b2: w.b2.slice(),
  };
}
let activeNet = (() => {
  try {
    if (typeof localStorage !== "undefined") {
      const saved = localStorage.getItem("arena_net_v2");
      if (saved) return JSON.parse(saved);
    }
  } catch (e) {}
  return cloneNet(BASE_NET);
})();

function clamp(v, lo, hi) { return v < lo ? lo : v > hi ? hi : v; }
function dist(ax, ay, bx, by) { return Math.hypot(ax - bx, ay - by); }

function netForward(x, net) {
  const hid = new Array(net.hidden_dim);
  for (let j = 0; j < net.hidden_dim; j++) {
    let s = net.b1[j];
    const row = net.W1[j];
    for (let i = 0; i < 24; i++) s += x[i] * row[i];
    hid[j] = Math.tanh(s);
  }
  const raw = [0, 0, 0];
  for (let o = 0; o < 3; o++) {
    let s = net.b2[o];
    const row = net.W2[o];
    for (let j = 0; j < net.hidden_dim; j++) s += hid[j] * row[j];
    raw[o] = s;
  }
  return {
    sx: Math.tanh(raw[0]),
    sy: Math.tanh(raw[1]),
    dash: 1 / (1 + Math.exp(-clamp(raw[2], -12, 12))),
    hid,
  };
}

function computeFeatures(t, b, beans, items) {
  const hunter = beans.find(x => x.is_hunter) || beans[0];
  const peers = beans.filter(o => o.i !== b.i && o.alive);
  let tdx = 0, tdy = 0, tvx = 0, tvy = 0;
  if (b.is_hunter) {
    const runners = peers.filter(o => !o.is_hunter);
    if (runners.length) {
      let tgt = runners[0], best = 1e9;
      for (const r of runners) { const d = dist(b.x, b.y, r.x, r.y); if (d < best) { best = d; tgt = r; } }
      tdx = tgt.x - b.x; tdy = tgt.y - b.y; tvx = tgt.vx / 10; tvy = tgt.vy / 10;
    }
  } else {
    tdx = hunter.x - b.x; tdy = hunter.y - b.y; tvx = hunter.vx / 10; tvy = hunter.vy / 10;
  }
  const tdist = Math.hypot(tdx, tdy);

  const otherPeers = peers.filter(o => (!b.is_hunter && !o.is_hunter) || b.is_hunter);
  let ndx = 0, ndy = 0;
  if (otherPeers.length) {
    let np = otherPeers[0], best = 1e9;
    for (const o of otherPeers) { const d = dist(b.x, b.y, o.x, o.y); if (d < best) { best = d; np = o; } }
    ndx = clamp((np.x - b.x) / 8, -1, 1); ndy = clamp((np.y - b.y) / 4, -1, 1);
  }

  let idx = 0, idy = 0, igood = 0;
  const candItems = b.is_hunter
    ? items.filter(it => it.active)
    : items.filter(it => it.active && (it.kind === "boost" || it.kind === "shield" || it.kind === "ghost"));
  if (candItems.length) {
    let it = candItems[0], best = 1e9;
    for (const c of candItems) { const d = dist(b.x, b.y, c.x, c.y); if (d < best) { best = d; it = c; } }
    idx = clamp((it.x - b.x) / 12, -1, 1); idy = clamp((it.y - b.y) / 4, -1, 1);
    igood = (it.kind === "trap" || it.kind === "slow") ? -1 : 1;
  }

  const aliveRunners = beans.filter(o => o.alive && !o.is_hunter).length;
  return [
    (b.x - MIN_X) / (MAX_X - MIN_X) * 2 - 1,
    (b.y - MIN_Y) / (MAX_Y - MIN_Y) * 2 - 1,
    clamp(b.vx / 10, -1, 1), clamp(b.vy / 10, -1, 1),
    clamp((b.x - MIN_X) / 5, 0, 1), clamp((MAX_X - b.x) / 5, 0, 1),
    clamp((b.y - MIN_Y) / 2.5, 0, 1), clamp((MAX_Y - b.y) / 2.5, 0, 1),
    clamp(tdx / 14, -1, 1), clamp(tdy / 4, -1, 1), clamp(tdist / 16, 0, 1),
    clamp(tvx, -1, 1), clamp(tvy, -1, 1),
    ndx, ndy, idx, idy, igood,
    b.is_hunter ? 1 : -1,
    clamp(hunter.stamina, 0, 1),
    b.shield_t > 0 ? 1 : clamp(b.energy, 0, 1),
    aliveRunners / 3,
    Math.sin(2 * Math.PI * 0.25 * t), Math.cos(2 * Math.PI * 0.25 * t),
  ];
}

// ---------- 棋盘与 Platane/snk 最优寻路 ----------
function lvl(count) { return count <= 0 ? 0 : count <= 2 ? 1 : count <= 5 ? 2 : count <= 9 ? 3 : 4; }

function buildGrid(preset) {
  const g = [];
  for (let c = 0; c < COLS; c++) {
    const col = [];
    for (let r = 0; r < ROWS; r++) {
      if (preset === "user") {
        col.push({ count: USER_CALENDAR.grid[c][r][0], date: USER_CALENDAR.grid[c][r][1] || "" });
      } else if (preset === "sparse") {
        const v = ((c * 7 + r * 11) % 13 === 0) ? ((c + r) % 4 + 1) * 2 : 0;
        col.push({ count: v, date: "稀疏示例" });
      } else if (preset === "dense") {
        const v = ((c * 3 + r * 5) % 5 !== 0) ? ((c * r + c + 1) % 12) : 0;
        col.push({ count: v, date: "高活跃示例" });
      } else {
        const v = Math.random() < 0.42 ? Math.floor(Math.random() * 14) + 1 : 0;
        col.push({ count: v, date: "随机分布" });
      }
    }
    g.push(col);
  }
  return g;
}

const DIRS = [[1,0],[-1,0],[0,1],[0,-1]];
function bfsGoals(head, blocked, goals) {
  const key = (x, y) => x + "," + y;
  if (goals.has(key(head[0], head[1]))) return [];
  const q = [head], parent = new Map([[key(head[0], head[1]), null]]);
  let qi = 0;
  while (qi < q.length) {
    const u = q[qi++];
    for (const [dx, dy] of DIRS) {
      const vx = u[0] + dx, vy = u[1] + dy;
      if (vx < 0 || vx >= COLS || vy < 0 || vy >= ROWS) continue;
      const vk = key(vx, vy);
      if (parent.has(vk) || blocked.has(vk)) continue;
      parent.set(vk, u);
      if (goals.has(vk)) {
        const path = [];
        let cur = [vx, vy];
        while (cur[0] !== head[0] || cur[1] !== head[1]) {
          path.push(cur);
          cur = parent.get(key(cur[0], cur[1]));
        }
        path.reverse();
        return path;
      }
      q.push([vx, vy]);
    }
  }
  return null;
}

function floodCount(start, blocked, limit = 50) {
  const key = (x, y) => x + "," + y;
  if (blocked.has(key(start[0], start[1]))) return 0;
  const q = [start], seen = new Set([key(start[0], start[1])]);
  let qi = 0;
  while (qi < q.length && seen.size < limit) {
    const u = q[qi++];
    for (const [dx, dy] of DIRS) {
      const vx = u[0] + dx, vy = u[1] + dy, vk = key(vx, vy);
      if (vx >= 0 && vx < COLS && vy >= 0 && vy < ROWS && !seen.has(vk) && !blocked.has(vk)) {
        seen.add(vk); q.push([vx, vy]);
      }
    }
  }
  return seen.size;
}

function solveSnkJS(grid) {
  const key = (x, y) => x + "," + y;
  const targets = new Map();
  for (let c = 0; c < COLS; c++) for (let r = 0; r < ROWS; r++) {
    const lv = lvl(grid[c][r].count);
    if (lv > 0) targets.set(key(c, r), lv);
  }
  const totalTargets = targets.size;
  if (totalTargets === 0) {
    const path = Array.from({length: 12}, (_, i) => [i, 0]);
    return { path, bodies: path.map((_, i) => [[i,0],[Math.max(0,i-1),0],[Math.max(0,i-2),0]]), eatenAt: new Map(), cleared: true, totalTargets: 0 };
  }

  for (const maxLen of [22, 16, 12, 8, 4]) {
    const rem = new Map(targets);
    let snake = [[0, 0]], cap = 4, steps = [[0, 0]], bodies = [[[0, 0]]], eatenAt = new Map();
    if (rem.has("0,0")) { rem.delete("0,0"); eatenAt.set("0,0", 0); cap = Math.min(maxLen, cap + 1); }
    let stagnant = 0;

    while (rem.size > 0 && steps.length < 3000) {
      const head = snake[0];
      const blocked = new Set(snake.slice(0, -1).map(p => key(p[0], p[1])));
      let minLv = 9;
      for (const lv of rem.values()) if (lv < minLv) minLv = lv;
      const lowGoals = new Set(), allGoals = new Set();
      for (const [k, lv] of rem.entries()) { allGoals.add(k); if (lv === minLv) lowGoals.add(k); }

      let chosen = null;
      for (const gset of [lowGoals, allGoals]) {
        const cand = bfsGoals(head, blocked, gset);
        if (cand) {
          let simS = snake.slice(), simCap = cap, simRem = new Map(rem);
          for (const [nx, ny] of cand) {
            const nk = key(nx, ny);
            if (simRem.has(nk)) { simRem.delete(nk); simCap = Math.min(maxLen, simCap + 1); }
            simS.unshift([nx, ny]);
            while (simS.length > simCap) simS.pop();
          }
          const simBlock = new Set(simS.slice(0, -1).map(p => key(p[0], p[1])));
          const tailOk = simRem.size === 0 || bfsGoals(simS[0], simBlock, new Set([key(simS[simS.length - 1][0], simS[simS.length - 1][1])])) !== null;
          const areaOk = tailOk || floodCount(simS[0], simBlock, simS.length + 12) >= simS.length + 6;
          if (stagnant > 85 || areaOk) { chosen = cand; break; }
        }
      }
      if (!chosen) {
        const tailP = snake.length > 2 ? bfsGoals(head, blocked, new Set([key(snake[snake.length - 1][0], snake[snake.length - 1][1])])) : null;
        if (tailP && tailP.length) chosen = [tailP[0]];
        else {
          let bestStep = null, bestScore = -1e9;
          for (const [dx, dy] of DIRS) {
            const nx = head[0] + dx, ny = head[1] + dy;
            if (nx < 0 || nx >= COLS || ny < 0 || ny >= ROWS || blocked.has(key(nx, ny))) continue;
            const sc = floodCount([nx, ny], blocked, maxLen + 14);
            if (sc > bestScore) { bestScore = sc; bestStep = [nx, ny]; }
          }
          if (!bestStep) break;
          chosen = [bestStep];
        }
      }
      let ateAny = false;
      for (const [nx, ny] of chosen) {
        const nk = key(nx, ny);
        if (rem.has(nk)) { rem.delete(nk); eatenAt.set(nk, steps.length); cap = Math.min(maxLen, cap + 1); ateAny = true; }
        snake.unshift([nx, ny]);
        while (snake.length > cap) snake.pop();
        steps.push([nx, ny]); bodies.push(snake.map(p => [p[0], p[1]]));
        if (steps.length >= 3000 || rem.size === 0) break;
      }
      stagnant = ateAny ? 0 : stagnant + chosen.length;
    }
    if (rem.size === 0) return { path: steps, bodies, eatenAt, cleared: true, totalTargets };
  }
  return { path: [[0,0]], bodies: [[[0,0]]], eatenAt: new Map(), cleared: false, totalTargets };
}

// ---------- 独立游戏状态 & 动效池 ----------
let grid = buildGrid("user");
let snkPlan = solveSnkJS(grid);
let snkState = null, arenaState = null;
let particles = [], floatTexts = [], ripples = [], shakeAmt = 0, visualClock = 0;

function resetSnake() {
  snkPlan = solveSnkJS(grid);
  const scEl = document.getElementById("snakeColor");
  snkState = {
    stepFloat: 0,
    eatenSet: new Set(),
    eatAnim: new Map(),
    won: snkPlan.totalTargets === 0,
    speed: 13.5,
    color: scEl ? scEl.value : "#f97316",
  };
}
const scEl = document.getElementById("snakeColor");
if (scEl) scEl.onchange = () => { if (snkState) snkState.color = scEl.value; };

function makeRng(seed) {
  let s = seed >>> 0;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
}

function resetArena(seed = (Date.now() ^ (Math.random() * 0xffffffff)) >>> 0) {
  currentSeed = seed >>> 0;
  const st = document.getElementById("seedTag");
  if (st) st.textContent = "#" + currentSeed;
  const rng = makeRng(currentSeed);
  const hunterIdx = Math.floor(rng() * 4);
  if (playerIdx < 0) focusBean = hunterIdx;
  const slots = [[10, 3], [26, 1], [34, 5], [42, 2.5]];
  for (let i = slots.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [slots[i], slots[j]] = [slots[j], slots[i]];
  }
  const beans = BEAN_META.map((m, i) => ({
    i, name: m.name, color: m.color, hi: m.hi,
    x: slots[i][0], y: slots[i][1], px: slots[i][0], py: slots[i][1],
    vx: 0, vy: 0, angle: slots[i][0] < 26 ? 0 : Math.PI, pAngle: slots[i][0] < 26 ? 0 : Math.PI,
    alive: true, deathAnim: 0, is_hunter: i === hunterIdx,
    stamina: i === hunterIdx ? 1.0 : 0.0, energy: 1.0,
    boost_t: 0, shield_t: 0, stun_t: 0, invuln_t: 0, slow_t: 0, ghost_t: 0,
    captures: 0, items_picked: 0, survive_t: 0, squash: 0,
    trail: [], lastFeat: new Array(24).fill(0), lastOut: { sx: 0, sy: 0, dash: 0, hid: new Array(24).fill(0) },
  }));
  arenaState = {
    t: 0, rng, hunterIdx, beans, items: [], nextSpawn: 1.5,
    winner: null, endOverlayAlpha: 0,
  };
  const ev = document.getElementById("evLog");
  if (ev) ev.innerHTML = "";
  pushLog("🎬 种子 #" + currentSeed + " 开局：" + BEAN_META[hunterIdx].name + " 担任抓人者（鬼）");
}

function pushLog(msg) {
  const el = document.getElementById("evLog");
  if (!el || typeof document.createElement !== "function") return;
  const row = document.createElement("div");
  row.textContent = msg;
  el.prepend(row);
  while (el.children.length > 24) el.removeChild(el.lastChild);
}

function spawnParticles(x, y, color, count = 10, speed = 55) {
  if (reducedMotion) return;
  for (let k = 0; k < count; k++) {
    const a = Math.random() * Math.PI * 2, sp = 14 + Math.random() * speed;
    particles.push({ x, y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life: 0.5, max: 0.5, color, r: 1.8 + Math.random() * 1.6 });
  }
}
function spawnRipple(x, y, color, maxR = 24) {
  if (reducedMotion) return;
  ripples.push({ x, y, color, maxR, life: 0.42, max: 0.42 });
}
function spawnText(x, y, text, color) {
  floatTexts.push({ x, y, text, color, life: 1.15, max: 1.15 });
}

function cellPx(cx, cy) { return [GRID_X + cx * STEP + CELL / 2, GRID_Y + cy * STEP + CELL / 2]; }

function stepSnake(dt) {
  if (!snkState || snkState.won) return;
  const prevStep = Math.floor(snkState.stepFloat);
  snkState.stepFloat += snkState.speed * dt;
  const maxStep = snkPlan.path.length - 1;
  const curStep = Math.min(Math.floor(snkState.stepFloat), maxStep);
  for (let s = prevStep; s <= curStep; s++) {
    const [cx, cy] = snkPlan.path[s];
    const k = cx + "," + cy;
    if (snkPlan.eatenAt.has(k) && !snkState.eatenSet.has(k) && snkPlan.eatenAt.get(k) <= s) {
      snkState.eatenSet.add(k);
      snkState.eatAnim.set(k, 1.0);
      const [px, py] = cellPx(cx, cy);
      spawnParticles(px, py, cssVar("--lv4"), 6, 38);
      spawnRipple(px, py, cssVar("--lv4"), 16);
    }
  }
  if (snkState.stepFloat >= maxStep) {
    snkState.stepFloat = maxStep;
    snkState.won = true;
    const [hx, hy] = snkPlan.path[maxStep];
    const [px, py] = cellPx(hx, hy);
    spawnParticles(px, py, cssVar("--green"), 22, 85);
    spawnRipple(px, py, cssVar("--green"), 34);
    spawnText(px, py - 14, "🐍 全清胜利!", cssVar("--green"));
    pushLog("🐍 贪吃蛇已清空全部 " + snkPlan.totalTargets + " 个贡献格，率先获胜！");
  }
}

function stepArena(dt, state = arenaState, net = activeNet, emitFx = true) {
  if (!state || state.winner) return;
  state.t += dt;
  const t = state.t, beans = state.beans, items = state.items;

  for (const b of beans) { b.px = b.x; b.py = b.y; b.pAngle = b.angle; }

  const activeCount = items.filter(it => it.active).length;
  if (t >= state.nextSpawn && activeCount < 4) {
    const r = state.rng();
    const kind = r < 0.30 ? "boost" : r < 0.52 ? "shield" : r < 0.70 ? "trap" : r < 0.86 ? "slow" : "ghost";
    items.push({
      kind,
      x: 4 + state.rng() * (COLS - 9),
      y: 0.6 + state.rng() * (ROWS - 2.2),
      spawn_t: t, despawn_t: t + 11.0, active: true,
    });
    state.nextSpawn = t + 1.6 + state.rng() * 1.2;
  }
  for (const it of items) if (it.active && t >= it.despawn_t) it.active = false;

  for (const b of beans) {
    if (!b.alive) continue;
    b.survive_t = t;
    b.boost_t = Math.max(0, b.boost_t - dt);
    b.shield_t = Math.max(0, b.shield_t - dt);
    b.stun_t = Math.max(0, b.stun_t - dt);
    b.invuln_t = Math.max(0, b.invuln_t - dt);
    b.slow_t = Math.max(0, b.slow_t - dt);
    b.ghost_t = Math.max(0, b.ghost_t - dt);

    if (b.stun_t > 0) {
      b.vx *= 0.82; b.vy *= 0.82;
      b.x = clamp(b.x + b.vx * dt, MIN_X, MAX_X);
      b.y = clamp(b.y + b.vy * dt, MIN_Y, MAX_Y);
      continue;
    }

    let sx = 0, sy = 0, dashP = 0;
    const feat = computeFeatures(t, b, beans, items);
    b.lastFeat = feat;
    if (emitFx && b.i === playerIdx) {
      if (keysDown.has("w") || keysDown.has("arrowup")) sy -= 1;
      if (keysDown.has("s") || keysDown.has("arrowdown")) sy += 1;
      if (keysDown.has("a") || keysDown.has("arrowleft")) sx -= 1;
      if (keysDown.has("d") || keysDown.has("arrowright")) sx += 1;
      if (joyVec.active) { sx += joyVec.x; sy += joyVec.y; }
      dashP = (keysDown.has(" ") || touchDash) ? 1 : 0;
      b.lastOut = { sx: clamp(sx, -1, 1), sy: clamp(sy, -1, 1), dash: dashP, hid: new Array(24).fill(0) };
    } else {
      const out = netForward(feat, net);
      sx = out.sx; sy = out.sy; dashP = out.dash;
      b.lastOut = out;
    }

    const n = Math.hypot(sx, sy);
    if (n > 1e-5) { sx /= n; sy /= n; }

    let dashing = false, spd = 0;
    if (b.is_hunter) {
      let drain = b.shield_t > 0 ? 0 : STAMINA_DRAIN;
      if (dashP > 0.6 && b.stamina > 0.25) { dashing = true; drain *= 1.55; }
      b.stamina = Math.max(0, b.stamina - drain * dt);
      spd = HUNTER_SPEED * (dashing ? 1.22 : 1) * (b.boost_t > 0 ? 1.35 : 1);
      if (b.slow_t > 0) spd *= SLOW_FACTOR;
    } else {
      if (dashP > 0.6 && b.energy > 0.15) { dashing = true; b.energy = Math.max(0, b.energy - 0.42 * dt); }
      else b.energy = Math.min(1, b.energy + 0.17 * dt);
      spd = RUNNER_SPEED * (dashing ? 1.28 : 1) * (b.boost_t > 0 ? 1.38 : 1) * (b.invuln_t > 0 ? 1.25 : 1);
    }

    const oldVx = b.vx, oldVy = b.vy;
    b.vx += (sx * spd - b.vx) * Math.min(1, 9 * dt);
    b.vy += (sy * spd - b.vy) * Math.min(1, 9 * dt);
    if (emitFx) b.squash = Math.min(0.26, Math.hypot(b.vx - oldVx, b.vy - oldVy) * 0.04 + (dashing ? 0.12 : 0));

    let nx = b.x + b.vx * dt, ny = b.y + b.vy * dt;
    if (nx < MIN_X || nx > MAX_X) { b.vx *= -0.5; nx = clamp(nx, MIN_X, MAX_X); }
    if (ny < MIN_Y || ny > MAX_Y) { b.vy *= -0.5; ny = clamp(ny, MIN_Y, MAX_Y); }
    b.x = nx; b.y = ny;
    if (Math.hypot(b.vx, b.vy) > 0.25) b.angle = Math.atan2(b.vy, b.vx);

    if (emitFx) {
      b.trail.push([b.x, b.y]);
      if (b.trail.length > 11) b.trail.shift();
    }
  }

  for (const it of items) {
    if (!it.active) continue;
    for (const b of beans) {
      if (!b.alive) continue;
      if (dist(b.x, b.y, it.x, it.y) <= PICKUP_R) {
        const [px, py] = cellPx(it.x, it.y);
        if (it.kind === "trap") {
          if (b.is_hunter && t - it.spawn_t >= 0.4) {
            it.active = false;
            b.stamina = Math.max(0, b.stamina - TRAP_LOSS);
            b.stun_t = 0.45;
            if (emitFx) {
              shakeAmt = Math.max(shakeAmt, 4.5);
              spawnParticles(px, py, "#ef4444", 14, 70);
              spawnRipple(px, py, "#ef4444", 28);
              spawnText(px, py - 10, "☠️ 踩雷 -26%体力", "#f85149");
              pushLog("☠️ " + t.toFixed(1) + "s " + b.name + "(鬼) 踩中毒刺陷阱，体力骤降！");
            }
            break;
          }
        } else if (it.kind === "boost") {
          it.active = false; b.boost_t = 3.2; b.items_picked++;
          if (emitFx) {
            spawnParticles(px, py, "#eab308", 10, 55);
            spawnRipple(px, py, "#eab308", 22);
            spawnText(px, py - 10, "⚡ 疾风加速", "#eab308");
            pushLog("⚡ " + t.toFixed(1) + "s " + b.name + " 拾取了疾风糖");
          }
          break;
        } else if (it.kind === "slow") {
          if (b.is_hunter && t - it.spawn_t >= 0.4) {
            it.active = false; b.slow_t = 2.8;
            if (emitFx) {
              spawnParticles(px, py, "#94a3b8", 12, 50);
              spawnRipple(px, py, "#94a3b8", 24);
              spawnText(px, py - 10, "🐌 减速 -45%", "#94a3b8");
              pushLog("🐌 " + t.toFixed(1) + "s " + b.name + "(鬼) 踩中减速带！");
            }
            break;
          }
        } else if (it.kind === "ghost") {
          if (!b.is_hunter) {
            it.active = false; b.ghost_t = GHOST_SECONDS; b.items_picked++;
            if (emitFx) {
              spawnParticles(px, py, "#a78bfa", 11, 55);
              spawnRipple(px, py, "#a78bfa", 22);
              spawnText(px, py - 10, "👻 隐身 " + GHOST_SECONDS + "s", "#a78bfa");
              pushLog("👻 " + t.toFixed(1) + "s " + b.name + " 隐身，暂时免疫抓捕！");
            }
            break;
          }
        } else {
          it.active = false; b.shield_t = 4.5; b.items_picked++;
          if (emitFx) {
            spawnParticles(px, py, "#38bdf8", 11, 55);
            spawnRipple(px, py, "#38bdf8", 22);
            spawnText(px, py - 10, b.is_hunter ? "🛡️ 锁定体力" : "🛡️ 防护泡", "#38bdf8");
            pushLog("🛡️ " + t.toFixed(1) + "s " + b.name + " 获得了防护泡");
          }
          break;
        }
      }
    }
  }

  const hunter = beans[state.hunterIdx];
  if (hunter.alive && hunter.stun_t <= 0) {
    for (const b of beans) {
      if (b.is_hunter || !b.alive || b.invuln_t > 0 || b.ghost_t > 0) continue;
      if (dist(hunter.x, hunter.y, b.x, b.y) <= CATCH_R) {
        const [px, py] = cellPx(b.x, b.y);
        if (b.shield_t > 0) {
          b.shield_t = 0; b.invuln_t = 0.9;
          const kx = b.x - hunter.x, ky = b.y - hunter.y, kd = Math.hypot(kx, ky) + 1e-6;
          hunter.vx = -(kx / kd) * 6.5; hunter.vy = -(ky / kd) * 6.5; hunter.stun_t = 0.6;
          if (emitFx) {
            shakeAmt = Math.max(shakeAmt, 3.8);
            spawnParticles(px, py, "#38bdf8", 16, 75);
            spawnRipple(px, py, "#38bdf8", 30);
            spawnText(px, py - 12, "🛡️ 护盾震退!", "#38bdf8");
            pushLog("🛡️ " + t.toFixed(1) + "s " + b.name + " 用护盾弹开了抓人者！");
          }
        } else {
          b.alive = false; b.deathAnim = 1.0;
          hunter.captures++;
          hunter.stamina = Math.min(1, hunter.stamina + STAMINA_GAIN);
          if (emitFx) {
            shakeAmt = Math.max(shakeAmt, 4.2);
            spawnParticles(px, py, b.color, 18, 75);
            spawnRipple(px, py, "#f85149", 28);
            spawnText(px, py - 12, "💀 被抓获!", "#f85149");
            pushLog("👻 " + t.toFixed(1) + "s " + hunter.name + " 抓住了 " + b.name + "（体力 +34%）");
          }
        }
      }
    }
  }

  const aliveRunners = beans.filter(b => b.alive && !b.is_hunter).length;
  if (aliveRunners === 0) {
    state.winner = "hunter";
    if (emitFx) {
      const [hx, hy] = cellPx(hunter.x, hunter.y);
      spawnParticles(hx, hy, "#ffd166", 24, 90);
      pushLog("🏆 " + t.toFixed(1) + "s 抓人者 " + hunter.name + " 抓完所有逃跑者，胜利结束！");
    }
  } else if (hunter.stamina <= 0) {
    hunter.alive = false; hunter.deathAnim = 1.0;
    state.winner = "runners";
    if (emitFx) {
      const [hx, hy] = cellPx(hunter.x, hunter.y);
      spawnParticles(hx, hy, "#3fb950", 24, 85);
      pushLog("🏆 " + t.toFixed(1) + "s 抓人者 " + hunter.name + " 体力耗尽死亡，逃跑者胜利！");
    }
  }
}

// ---------- 浏览器后台演化训练 ----------
let training = false, gen = 0, historyPts = [];
(function bindTrain() {
  const tb = document.getElementById("trainBtn");
  if (tb) tb.onclick = () => {
    training = !training;
    tb.textContent = training ? "⏸ 停止演化" : "▶ 开启演化";
    tb.classList.toggle("active", training);
  };
  const rw = document.getElementById("resetWeights");
  if (rw) rw.onclick = () => {
    activeNet = cloneNet(BASE_NET);
    try { if (typeof localStorage !== "undefined") localStorage.removeItem("arena_net_v2"); } catch (e) {}
    gen = 0; historyPts = [];
    document.getElementById("genVal").textContent = "0";
    document.getElementById("winVal").textContent = "--";
    document.getElementById("durVal").textContent = "--";
    drawChart();
    pushLog("♻️ 已恢复离线预训练权重");
  };
})();

function evalCandidate(net, seedBase) {
  let wins = 0, durSum = 0;
  const N = 8;
  for (let k = 0; k < N; k++) {
    const rng = makeRng(seedBase + k * 97);
    const hIdx = k % 4;
    const slots = [[10,3],[26,1],[34,5],[42,2.5]];
    const st = {
      t: 0, rng, hunterIdx: hIdx, items: [], nextSpawn: 1.5, winner: null,
      beans: BEAN_META.map((m, i) => ({
        i, name: m.name, color: m.color, hi: m.hi,
        x: slots[i][0], y: slots[i][1], px: slots[i][0], py: slots[i][1], vx: 0, vy: 0, angle: 0, pAngle: 0,
        alive: true, deathAnim: 0, is_hunter: i === hIdx, stamina: i === hIdx ? 1 : 0, energy: 1,
        boost_t: 0, shield_t: 0, stun_t: 0, invuln_t: 0, slow_t: 0, ghost_t: 0,
        captures: 0, items_picked: 0, survive_t: 0, squash: 0, trail: [],
        lastFeat: new Array(24).fill(0), lastOut: { sx: 0, sy: 0, dash: 0, hid: [] },
      })),
    };
    while (!st.winner && st.t < 32) stepArena(FIXED_DT, st, net, false);
    if (st.winner === "hunter") wins++;
    durSum += st.t;
  }
  const winRate = wins / N;
  const avgDur = durSum / N;
  const score = (1 - Math.abs(winRate - 0.50) * 2) * 10 + Math.min(avgDur, 22) * 0.35;
  return { score, winRate, avgDur };
}

function evolveStep() {
  if (!training) return;
  const seed = 5000 + gen * 31;
  let bestNet = activeNet, bestEval = evalCandidate(activeNet, seed);
  for (let c = 0; c < 4; c++) {
    const cand = cloneNet(activeNet);
    const sigma = 0.045;
    for (let j = 0; j < cand.hidden_dim; j++) {
      cand.b1[j] += (Math.random() * 2 - 1) * sigma;
      for (let i = 0; i < 24; i++) cand.W1[j][i] += (Math.random() * 2 - 1) * sigma;
    }
    for (let o = 0; o < 3; o++) {
      cand.b2[o] += (Math.random() * 2 - 1) * sigma;
      for (let j = 0; j < cand.hidden_dim; j++) cand.W2[o][j] += (Math.random() * 2 - 1) * sigma;
    }
    const ev = evalCandidate(cand, seed);
    if (ev.score > bestEval.score) { bestEval = ev; bestNet = cand; }
  }
  activeNet = bestNet;
  try { if (typeof localStorage !== "undefined") localStorage.setItem("arena_net_v2", JSON.stringify(activeNet)); } catch (e) {}
  gen++;
  historyPts.push({ win: bestEval.winRate, dur: bestEval.avgDur });
  if (historyPts.length > 40) historyPts.shift();
  document.getElementById("genVal").textContent = gen;
  document.getElementById("winVal").textContent = Math.round(bestEval.winRate * 100) + "%";
  document.getElementById("durVal").textContent = bestEval.avgDur.toFixed(1) + "s";
  drawChart();
}

function drawChart() {
  if (!chartCtx) return;
  const W = chartCv.width, H = chartCv.height;
  chartCtx.clearRect(0, 0, W, H);
  if (historyPts.length < 2) {
    chartCtx.fillStyle = cssVar("--muted");
    chartCtx.font = "11px sans-serif";
    chartCtx.fillText("开启演化后将实时绘制 鬼胜率(蓝) 与 缠斗时长(绿)", 14, 46);
    return;
  }
  chartCtx.strokeStyle = cssVar("--accent"); chartCtx.lineWidth = 2; chartCtx.beginPath();
  historyPts.forEach((p, idx) => {
    const x = 10 + (W - 20) * idx / (historyPts.length - 1);
    const y = H - 10 - (H - 20) * p.win;
    idx === 0 ? chartCtx.moveTo(x, y) : chartCtx.lineTo(x, y);
  });
  chartCtx.stroke();

  chartCtx.strokeStyle = cssVar("--green"); chartCtx.lineWidth = 1.6; chartCtx.beginPath();
  historyPts.forEach((p, idx) => {
    const x = 10 + (W - 20) * idx / (historyPts.length - 1);
    const y = H - 10 - (H - 20) * clamp(p.dur / 26, 0, 1);
    idx === 0 ? chartCtx.moveTo(x, y) : chartCtx.lineTo(x, y);
  });
  chartCtx.stroke();
}

// ---------- 矢量道具与皇冠绘制 ----------
function drawVectorItem(it, px, py) {
  const pulse = reducedMotion ? 1 : 1 + Math.sin(visualClock * 6) * 0.09;
  const lifeLeft = it.despawn_t - arenaState.t;
  if (lifeLeft < 2.4 && Math.floor(visualClock * 10) % 2 === 0) ctx.globalAlpha = 0.45;
  const bob = reducedMotion ? 0 : Math.sin(visualClock * 4.5 + it.x) * 1.4;

  ctx.save();
  ctx.translate(px, py + bob);
  ctx.scale(pulse, pulse);

  const glowMap = {
    boost: ["rgba(234,179,8,.28)", "#eab308", "#fef08a"],
    shield: ["rgba(56,189,248,.28)", "#0284c7", "#bae6fd"],
    trap: ["rgba(248,81,73,.28)", "#dc2626", "#fecaca"],
    slow: ["rgba(148,163,184,.28)", "#64748b", "#e2e8f0"],
    ghost: ["rgba(167,139,250,.28)", "#7c3aed", "#ddd6fe"],
  };
  const [glow, strokeC, fillC] = glowMap[it.kind] || glowMap.boost;

  // 外圈光晕
  ctx.fillStyle = glow;
  ctx.beginPath(); ctx.arc(0, 0, 10.5, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = fillC; ctx.strokeStyle = strokeC; ctx.lineWidth = 1.3;
  ctx.beginPath(); ctx.arc(0, 0, 6.8, 0, Math.PI * 2); ctx.fill(); ctx.stroke();

  if (it.kind === "boost") {
    ctx.fillStyle = "#b45309";
    ctx.beginPath();
    ctx.moveTo(1.1, -4.2); ctx.lineTo(-2.6, 0.4); ctx.lineTo(0.2, 0.4);
    ctx.lineTo(-1.1, 4.2); ctx.lineTo(2.6, -0.4); ctx.lineTo(-0.2, -0.4);
    ctx.closePath(); ctx.fill();
  } else if (it.kind === "shield") {
    ctx.fillStyle = "#0369a1";
    ctx.beginPath();
    ctx.moveTo(0, -4.0); ctx.lineTo(3.4, -2.3); ctx.lineTo(3.4, 0.6);
    ctx.quadraticCurveTo(3.4, 2.8, 0, 4.2); ctx.quadraticCurveTo(-3.4, 2.8, -3.4, 0.6);
    ctx.lineTo(-3.4, -2.3); ctx.closePath(); ctx.fill();
  } else if (it.kind === "trap") {
    ctx.strokeStyle = "#991b1b"; ctx.lineWidth = 1.6; ctx.lineCap = "round";
    ctx.beginPath(); ctx.moveTo(-2.8, -2.8); ctx.lineTo(2.8, 2.8);
    ctx.moveTo(2.8, -2.8); ctx.lineTo(-2.8, 2.8); ctx.stroke();
    if (typeof ctx.setLineDash === "function") ctx.setLineDash([2.5, 2.5]);
    ctx.strokeStyle = "rgba(239,68,68,.55)"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(0, 0, 9.5, 0, Math.PI * 2); ctx.stroke();
    if (typeof ctx.setLineDash === "function") ctx.setLineDash([]);
  } else if (it.kind === "slow") {
    ctx.strokeStyle = "#334155"; ctx.lineWidth = 1.4; ctx.lineCap = "round";
    ctx.beginPath(); ctx.arc(0, 0, 3.2, 0, Math.PI * 1.6); ctx.stroke();
    ctx.beginPath(); ctx.arc(0, 0, 1.3, 0, Math.PI * 2); ctx.stroke();
  } else {
    // ghost
    ctx.fillStyle = "#5b21b6";
    ctx.beginPath();
    ctx.arc(0, -0.8, 3.2, Math.PI, 0);
    ctx.lineTo(3.2, 3.3); ctx.lineTo(1.5, 2.1); ctx.lineTo(0, 3.3);
    ctx.lineTo(-1.5, 2.1); ctx.lineTo(-3.2, 3.3);
    ctx.closePath(); ctx.fill();
    ctx.fillStyle = "#fff";
    ctx.beginPath(); ctx.arc(-1.1, -0.8, 0.8, 0, 7); ctx.arc(1.1, -0.8, 0.8, 0, 7); ctx.fill();
  }
  ctx.restore();
  ctx.globalAlpha = 1;
}

function drawCrown(cx, cy) {
  ctx.save();
  ctx.translate(cx, cy);
  ctx.fillStyle = "#ffd54a"; ctx.strokeStyle = "#b45309"; ctx.lineWidth = 0.9;
  ctx.beginPath();
  ctx.moveTo(-5.2, 2.2); ctx.lineTo(-5.2, -1.6); ctx.lineTo(-2.5, 0.3);
  ctx.lineTo(0, -3.0); ctx.lineTo(2.5, 0.3); ctx.lineTo(5.2, -1.6);
  ctx.lineTo(5.2, 2.2); ctx.closePath(); ctx.fill(); ctx.stroke();
  ctx.fillStyle = "#f59e0b";
  ctx.fillRect(-5.2, 2.1, 10.4, 1.5);
  ctx.restore();
}

// ---------- 主舞台渲染（支持高清 DPR 自适应 + 平滑插值）----------
function syncCanvasDPR() {
  if (!cv || typeof window === "undefined") return;
  const cw = cv.clientWidth;
  if (!cw || cw <= 0) return;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const targetW = Math.round(cw * dpr);
  const targetH = Math.round((cw * LOGIC_H / LOGIC_W) * dpr);
  if (Math.abs(cv.width - targetW) > 4 || Math.abs(cv.height - targetH) > 4) {
    cv.width = targetW; cv.height = targetH;
  }
}

function renderStage(alpha, dtReal) {
  if (!ctx) return;
  syncCanvasDPR();
  const scale = cv.width / LOGIC_W;
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.clearRect(0, 0, LOGIC_W, LOGIC_H);

  // 微震屏偏移
  if (shakeAmt > 0.1 && !reducedMotion) {
    ctx.translate((Math.random() - 0.5) * shakeAmt, (Math.random() - 0.5) * shakeAmt);
    shakeAmt *= Math.pow(0.05, dtReal);
  } else {
    shakeAmt = 0;
  }

  const lvColors = [cssVar("--lv0"), cssVar("--lv1"), cssVar("--lv2"), cssVar("--lv3"), cssVar("--lv4")];
  const slotBorder = cssVar("--slot-border");

  // 1) 贡献格子（带凹槽质感 + 顶部高光 + 吞噬 Pop）
  for (let c = 0; c < COLS; c++) {
    for (let r = 0; r < ROWS; r++) {
      const cell = grid[c][r], lv = lvl(cell.count);
      const x = GRID_X + c * STEP, y = GRID_Y + r * STEP;
      const key = c + "," + r;
      const eaten = snkState.eatenSet.has(key);
      let anim = snkState.eatAnim.get(key) || 0;
      if (anim > 0) {
        anim = Math.max(0, anim - dtReal * 3.4);
        if (anim === 0) snkState.eatAnim.delete(key);
        else snkState.eatAnim.set(key, anim);
      }

      if (eaten && anim === 0) {
        ctx.globalAlpha = 0.24;
        ctx.fillStyle = lvColors[0];
        rRect(ctx, x, y, CELL, CELL, 3); ctx.fill();
        ctx.strokeStyle = slotBorder; ctx.lineWidth = 0.8; ctx.stroke();
      } else {
        const pop = anim > 0 ? 1 + Math.sin(anim * Math.PI) * 0.26 : 1;
        ctx.save();
        ctx.translate(x + CELL / 2, y + CELL / 2);
        ctx.scale(pop, pop);
        ctx.globalAlpha = anim > 0 ? anim : 1;
        ctx.fillStyle = lvColors[lv];
        rRect(ctx, -CELL / 2, -CELL / 2, CELL, CELL, 3);
        ctx.fill();
        if (lv > 0) {
          ctx.fillStyle = "rgba(255,255,255,0.14)";
          rRect(ctx, -CELL / 2 + 1, -CELL / 2 + 0.8, CELL - 2, 2.2, 1);
          ctx.fill();
        } else {
          ctx.strokeStyle = slotBorder; ctx.lineWidth = 0.8; ctx.stroke();
        }
        ctx.restore();
      }
    }
  }
  ctx.globalAlpha = 1;

  // 扩散波纹
  ripples = ripples.filter(rp => (rp.life -= dtReal) > 0);
  for (const rp of ripples) {
    const p = 1 - rp.life / rp.max;
    ctx.save();
    ctx.globalAlpha = (1 - p) * 0.55;
    ctx.strokeStyle = rp.color; ctx.lineWidth = 1.6;
    ctx.beginPath(); ctx.arc(rp.x, rp.y, 4 + rp.maxR * p, 0, Math.PI * 2); ctx.stroke();
    ctx.restore();
  }

  // 2) 贪吃蛇（投影 + 渐细关节 + 中心高光带 + 动感眼珠 + 吐信）
  const sIdx = Math.min(Math.floor(snkState.stepFloat), snkPlan.bodies.length - 1);
  const sNext = Math.min(sIdx + 1, snkPlan.bodies.length - 1);
  const rawFrac = snkState.stepFloat - sIdx;
  const frac = rawFrac * rawFrac * (3 - 2 * rawFrac);
  const b0 = snkPlan.bodies[sIdx], b1 = snkPlan.bodies[sNext];
  const interpPts = [];
  for (let k = 0; k < b0.length; k++) {
    const pA = b0[k], pB = b1[Math.min(k, b1.length - 1)];
    interpPts.push(cellPx(pA[0] + (pB[0] - pA[0]) * frac, pA[1] + (pB[1] - pA[1]) * frac));
  }

  // 地面软投影
  ctx.save();
  ctx.globalAlpha = 0.16; ctx.strokeStyle = "#000"; ctx.lineCap = "round"; ctx.lineJoin = "round";
  for (let k = interpPts.length - 1; k > 0; k--) {
    const ratio = 1 - k / Math.max(1, interpPts.length);
    ctx.lineWidth = (2.6 + ratio * 4.4) * 1.85;
    ctx.beginPath();
    ctx.moveTo(interpPts[k][0] + 0.8, interpPts[k][1] + 2.4);
    ctx.lineTo(interpPts[k - 1][0] + 0.8, interpPts[k - 1][1] + 2.4);
    ctx.stroke();
  }
  ctx.restore();

  // 蛇身渐细胶囊
  for (let k = interpPts.length - 1; k >= 0; k--) {
    const [px, py] = interpPts[k];
    const ratio = 1 - k / Math.max(1, interpPts.length);
    const rad = 2.6 + ratio * 4.3;
    ctx.fillStyle = snkState.color;
    ctx.beginPath(); ctx.arc(px, py, rad, 0, Math.PI * 2); ctx.fill();
    if (k < interpPts.length - 1) {
      const [nx, ny] = interpPts[k + 1];
      ctx.strokeStyle = snkState.color; ctx.lineWidth = rad * 1.88; ctx.lineCap = "round";
      ctx.beginPath(); ctx.moveTo(px, py); ctx.lineTo(nx, ny); ctx.stroke();
      ctx.strokeStyle = "rgba(255,255,255,0.22)"; ctx.lineWidth = rad * 0.65;
      ctx.beginPath(); ctx.moveTo(px, py - 0.8); ctx.lineTo(nx, ny - 0.8); ctx.stroke();
    }
  }
  if (interpPts.length) {
    const [hx, hy] = interpPts[0];
    let ang = 0;
    if (sNext > sIdx) ang = Math.atan2(b1[0][1] - b0[0][1], b1[0][0] - b0[0][0]);
    ctx.save(); ctx.translate(hx, hy); ctx.rotate(ang);
    // 周期性吐粉色小蛇信
    if (!snkState.won && !reducedMotion && Math.sin(visualClock * 3.5) > 0.72) {
      ctx.strokeStyle = "#fb7185"; ctx.lineWidth = 1.25; ctx.lineCap = "round";
      ctx.beginPath(); ctx.moveTo(6.5, 0); ctx.lineTo(10.5, 0);
      ctx.lineTo(12.2, -1.6); ctx.moveTo(10.5, 0); ctx.lineTo(12.2, 1.6); ctx.stroke();
    }
    ctx.fillStyle = snkState.color; ctx.strokeStyle = cssVar("--surface"); ctx.lineWidth = 1.5;
    rRect(ctx, -7.2, -6.8, 14.4, 13.6, 5); ctx.fill(); ctx.stroke();
    ctx.fillStyle = "rgba(255,255,255,0.22)";
    rRect(ctx, -4.5, -5.2, 8.5, 3.2, 1.5); ctx.fill();
    ctx.fillStyle = "#fff";
    ctx.beginPath(); ctx.arc(2.4, -2.6, 2.2, 0, 7); ctx.arc(2.4, 2.6, 2.2, 0, 7); ctx.fill();
    ctx.fillStyle = "#1f2328";
    ctx.beginPath(); ctx.arc(3.3, -2.6, 1.1, 0, 7); ctx.arc(3.3, 2.6, 1.1, 0, 7); ctx.fill();
    ctx.restore();
    if (snkState.won) drawCrown(hx, hy - 12);
  }

  // 3) 矢量道具
  for (const it of arenaState.items) {
    if (!it.active) continue;
    const [px, py] = cellPx(it.x, it.y);
    drawVectorItem(it, px, py);
  }

  // 4) 糖豆（平滑位置插值 + 果冻形变 + 完整状态特效 + AI X-Ray 连线）
  const hunter = arenaState.beans[arenaState.hunterIdx];
  const [hxPx, hyPx] = cellPx(
    hunter.px + (hunter.x - hunter.px) * alpha,
    hunter.py + (hunter.y - hunter.py) * alpha
  );

  // X-Ray 目标连线
  if (showXray && hunter.alive) {
    const aliveRunners = arenaState.beans.filter(b => b.alive && !b.is_hunter);
    if (aliveRunners.length) {
      let nearest = aliveRunners[0], bestD = 1e9;
      for (const r of aliveRunners) { const d = dist(hunter.x, hunter.y, r.x, r.y); if (d < bestD) { bestD = d; nearest = r; } }
      const [rxPx, ryPx] = cellPx(nearest.px + (nearest.x - nearest.px) * alpha, nearest.py + (nearest.y - nearest.py) * alpha);
      ctx.save();
      if (typeof ctx.setLineDash === "function") ctx.setLineDash([4, 4]);
      ctx.strokeStyle = "rgba(248,81,73,0.45)"; ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.moveTo(hxPx, hyPx); ctx.lineTo(rxPx, ryPx); ctx.stroke();
      if (typeof ctx.setLineDash === "function") ctx.setLineDash([]);
      ctx.fillStyle = "rgba(248,81,73,0.8)"; ctx.font = "10px ui-monospace,monospace"; ctx.textAlign = "center";
      ctx.fillText(bestD.toFixed(1) + "m", (hxPx + rxPx) / 2, (hyPx + ryPx) / 2 - 4);
      ctx.restore();
    }
  }

  for (const b of arenaState.beans) {
    if (!b.alive && b.deathAnim > 0) b.deathAnim = Math.max(0, b.deathAnim - dtReal * 1.5);
    if (b.squash > 0) b.squash = Math.max(0, b.squash - dtReal * 1.6);

    const ix = b.px + (b.x - b.px) * alpha;
    const iy = b.py + (b.y - b.py) * alpha;
    let da = b.angle - b.pAngle;
    while (da > Math.PI) da -= Math.PI * 2;
    while (da < -Math.PI) da += Math.PI * 2;
    const iAng = b.pAngle + da * alpha;
    const [bx, by] = cellPx(ix, iy);

    // 速度拖尾（加速时变金色）
    if (b.trail.length > 1 && b.alive) {
      ctx.save();
      ctx.strokeStyle = b.boost_t > 0 ? "#facc15" : b.color;
      ctx.globalAlpha = b.boost_t > 0 ? 0.38 : 0.18;
      ctx.lineWidth = b.boost_t > 0 ? 4.2 : 2.8; ctx.lineCap = "round";
      ctx.beginPath();
      b.trail.forEach((p, idx) => { const [tx, ty] = cellPx(p[0], p[1]); idx === 0 ? ctx.moveTo(tx, ty) : ctx.lineTo(tx, ty); });
      ctx.stroke();
      ctx.restore();
    }

    // X-Ray 期望矢量
    if (showXray && b.alive) {
      ctx.save();
      ctx.strokeStyle = b.is_hunter ? "#f85149" : b.color;
      ctx.globalAlpha = 0.78; ctx.lineWidth = 1.6;
      const vx = b.lastOut.sx * 22, vy = b.lastOut.sy * 22;
      ctx.beginPath(); ctx.moveTo(bx, by); ctx.lineTo(bx + vx, by + vy); ctx.stroke();
      ctx.fillStyle = ctx.strokeStyle;
      ctx.beginPath(); ctx.arc(bx + vx, by + vy, 2.3, 0, Math.PI * 2); ctx.fill();
      ctx.restore();
    }

    const hop = (b.alive && !reducedMotion) ? Math.abs(Math.sin(visualClock * 6.5 + b.i * 1.4)) * 1.9 : 0;
    const scaleDead = b.alive ? 1 : (0.55 + b.deathAnim * 0.45);
    const alphaDead = b.alive ? (b.ghost_t > 0 ? 0.42 + Math.sin(visualClock * 14) * 0.1 : 1.0) : (0.22 + b.deathAnim * 0.55);

    // 地面投影
    ctx.save();
    ctx.globalAlpha = 0.22 * alphaDead; ctx.fillStyle = "#000";
    safeEllipse(ctx, bx + 0.6, by + 6.8, (6.5 - hop * 0.6) * scaleDead, 2.4 * scaleDead);
    ctx.fill();
    ctx.restore();

    // 角色本体
    ctx.save();
    ctx.translate(bx, by - hop);
    ctx.globalAlpha = alphaDead;

    if (b.is_hunter && b.alive) {
      const lowStam = b.stamina < 0.25 && Math.floor(visualClock * 8) % 2 === 0;
      ctx.strokeStyle = lowStam ? "#fbbf24" : "#f85149";
      ctx.lineWidth = lowStam ? 2.1 : 1.5;
      if (typeof ctx.setLineDash === "function") ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.arc(0, 0, 13.5 + (reducedMotion ? 0 : Math.sin(visualClock * 8) * 1.4), 0, Math.PI * 2);
      ctx.stroke();
      if (typeof ctx.setLineDash === "function") ctx.setLineDash([]);
    }
    if (b.shield_t > 0 && b.alive) {
      ctx.strokeStyle = "#38bdf8"; ctx.lineWidth = 2;
      ctx.beginPath(); ctx.arc(0, 0, 12.2, visualClock * 2, visualClock * 2 + Math.PI * 1.55); ctx.stroke();
      ctx.beginPath(); ctx.arc(0, 0, 10.5, -visualClock * 2, -visualClock * 2 + Math.PI * 1.2); ctx.stroke();
    }
    if (b.slow_t > 0 && b.alive) {
      ctx.strokeStyle = "#94a3b8"; ctx.lineWidth = 1.8;
      ctx.beginPath(); ctx.arc(0, 0, 11.4, 0, Math.PI * 2); ctx.stroke();
    }

    const sxJ = (1 + b.squash * 0.7) * scaleDead;
    const syJ = (1 - b.squash * 0.5) * scaleDead;
    ctx.rotate(iAng);
    ctx.scale(sxJ, syJ);

    if (b.i === focusBean && b.alive) {
      ctx.strokeStyle = cssVar("--accent"); ctx.lineWidth = 1.6;
      safeEllipse(ctx, 0, 0, 9.6, 10.4); ctx.stroke();
    }

    // 主体填充 + 高光月牙
    ctx.fillStyle = b.color; ctx.strokeStyle = cssVar("--surface"); ctx.lineWidth = 1.5;
    safeEllipse(ctx, 0, 0, 7.6, 8.6); ctx.fill(); ctx.stroke();
    ctx.fillStyle = b.hi; ctx.globalAlpha = alphaDead * 0.45;
    safeEllipse(ctx, -1.8, -3.2, 3.2, 2.0, -0.4); ctx.fill();
    ctx.globalAlpha = alphaDead;

    if (b.alive) {
      ctx.fillStyle = "#fff";
      ctx.beginPath(); ctx.arc(2.3, -2.5, 2.1, 0, 7); ctx.arc(2.3, 2.5, 2.1, 0, 7); ctx.fill();
      ctx.fillStyle = "#1f2328";
      ctx.beginPath(); ctx.arc(3.1, -2.5, 1.05, 0, 7); ctx.arc(3.1, 2.5, 1.05, 0, 7); ctx.fill();
    } else {
      ctx.strokeStyle = "#1f2328"; ctx.lineWidth = 1.4; ctx.lineCap = "round";
      ctx.beginPath(); ctx.moveTo(-2.5, -3.2); ctx.lineTo(1.2, -0.4); ctx.moveTo(1.2, -3.2); ctx.lineTo(-2.5, -0.4); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(-2.5, 0.8); ctx.lineTo(1.2, 3.6); ctx.moveTo(1.2, 0.8); ctx.lineTo(-2.5, 3.6); ctx.stroke();
    }
    ctx.restore();

    // 头顶标识：鬼金皇冠 / 玩家 YOU / 逃跑者汗滴 / 眩晕星星
    if (b.is_hunter && b.alive) {
      drawCrown(bx, by - 12 - hop);
    } else if (b.i === playerIdx && b.alive) {
      ctx.font = "bold 9.5px sans-serif"; ctx.fillStyle = cssVar("--accent"); ctx.textAlign = "center";
      ctx.fillText("YOU", bx, by - 13 - hop);
    } else if (b.alive && !b.is_hunter && dist(b.x, b.y, hunter.x, hunter.y) < 4.5) {
      ctx.fillStyle = "#38bdf8";
      ctx.beginPath(); ctx.arc(bx + 7.5, by - 8 - hop, 2.1, 0, Math.PI * 2); ctx.fill();
    }
    if (b.stun_t > 0 && b.alive) {
      ctx.fillStyle = "#facc15";
      for (let s = 0; s < 2; s++) {
        const sa = visualClock * 9 + s * Math.PI;
        ctx.beginPath(); ctx.arc(bx + Math.cos(sa) * 8, by - 10 + Math.sin(sa) * 3, 1.8, 0, 7); ctx.fill();
      }
    }
  }

  // 5) 粒子与漂浮战报
  particles = particles.filter(p => (p.life -= dtReal) > 0);
  for (const p of particles) {
    p.x += p.vx * dtReal; p.y += p.vy * dtReal; p.vx *= 0.94; p.vy *= 0.94;
    ctx.globalAlpha = p.life / p.max;
    ctx.fillStyle = p.color;
    ctx.beginPath(); ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2); ctx.fill();
  }
  ctx.globalAlpha = 1;
  floatTexts = floatTexts.filter(f => (f.life -= dtReal) > 0);
  for (const f of floatTexts) {
    f.y -= 16 * dtReal;
    ctx.globalAlpha = Math.min(1, (f.life / f.max) * 1.5);
    ctx.font = "bold 11.5px sans-serif"; ctx.fillStyle = f.color; ctx.textAlign = "center";
    ctx.fillText(f.text, f.x, f.y);
  }
  ctx.globalAlpha = 1;

  // 6) 精致结束结算卡
  if (arenaState.winner) {
    arenaState.endOverlayAlpha = Math.min(1, (arenaState.endOverlayAlpha || 0) + dtReal * 3);
    ctx.save();
    ctx.globalAlpha = arenaState.endOverlayAlpha;
    ctx.fillStyle = theme === "dark" ? "rgba(13,17,23,0.84)" : "rgba(255,255,255,0.90)";
    rRect(ctx, LOGIC_W / 2 - 230, LOGIC_H - 42, 460, 34, 10); ctx.fill();
    ctx.strokeStyle = arenaState.winner === "hunter" ? "#f85149" : "#3fb950";
    ctx.lineWidth = 1.5; ctx.stroke();
    ctx.fillStyle = theme === "dark" ? "#f8fafc" : "#1f2328";
    ctx.font = "bold 12.5px sans-serif"; ctx.textAlign = "center";
    const msg = arenaState.winner === "hunter"
      ? "🏆 抓人者 " + hunter.name + " 全歼逃跑者！（用时 " + arenaState.t.toFixed(1) + "s）"
      : "🏆 抓人者力竭阵亡，存活逃跑者胜利！（用时 " + arenaState.t.toFixed(1) + "s）";
    ctx.fillText(msg, LOGIC_W / 2, LOGIC_H - 21);
    ctx.restore();
  }
}

function updateHUD() {
  const eaten = snkState.eatenSet.size, tot = snkPlan.totalTargets;
  const pct = tot > 0 ? Math.round((eaten / tot) * 100) : 100;
  const bar = document.getElementById("snkBar");
  if (bar) bar.style.width = pct + "%";
  const sp = document.getElementById("snkProgress");
  if (sp) sp.textContent = "已吃 " + eaten + " / " + tot + " 贡献格 (" + pct + "%)";
  const sIdx = Math.min(Math.floor(snkState.stepFloat), snkPlan.bodies.length - 1);
  const ss = document.getElementById("snkSteps");
  if (ss) ss.textContent = "步数 " + sIdx + " · 蛇长 " + snkPlan.bodies[sIdx].length;
  const sb = document.getElementById("snkBadge");
  if (sb) { sb.textContent = snkState.won ? "全清胜利" : "觅食中"; sb.className = "badge " + (snkState.won ? "win" : "live"); }

  const h = arenaState.beans[arenaState.hunterIdx];
  const runners = arenaState.beans.filter(b => !b.is_hunter);
  const hb = document.getElementById("hunterBar");
  if (hb) hb.style.width = Math.round(h.stamina * 100) + "%";
  const bm = document.getElementById("beanMeta");
  if (bm) bm.textContent = "抓人者：" + h.name + " · 体力 " + Math.round(h.stamina * 100) + "%";
  const rp = document.getElementById("runnerPips");
  if (rp) rp.innerHTML = runners.map(r => `<span class="pip ${r.alive ? "" : "out"}" style="background:${r.color}" title="${r.name}"></span>`).join("");

  const bb = document.getElementById("beanBadge");
  if (bb) {
    if (!arenaState.winner) { bb.textContent = "追逐中"; bb.className = "badge live"; }
    else if (arenaState.winner === "hunter") { bb.textContent = "鬼抓完胜"; bb.className = "badge dead"; }
    else { bb.textContent = "鬼亡·逃生胜"; bb.className = "badge win"; }
  }

  const tt = document.getElementById("timeTag");
  if (tt) tt.textContent = arenaState.t.toFixed(2) + "s";

  const bc = document.getElementById("beanCards");
  if (bc) {
    bc.innerHTML = arenaState.beans.map(b => {
      const role = b.is_hunter ? "👻 鬼" : "🏃 逃";
      const status = b.alive
        ? (b.ghost_t > 0 ? "👻 隐身" : b.shield_t > 0 ? "🛡️ 护盾"
           : b.boost_t > 0 ? "⚡ 加速" : b.slow_t > 0 ? "🐌 减速" : "存活")
        : "💀 淘汰";
      return `<div class="bean-pill ${b.is_hunter ? "hunter" : ""} ${b.alive ? "" : "dead"} ${b.i === focusBean ? "focused" : ""}" onclick="window.__focusBean(${b.i})">
        <div class="bp-top"><span><span class="dot" style="background:${b.color}"></span>${b.name} (${role})</span><span>${status}</span></div>
        <div class="bp-sub"><span>(${b.lastOut.sx.toFixed(2)}, ${b.lastOut.sy.toFixed(2)})</span><span>冲刺 ${(b.lastOut.dash * 100).toFixed(0)}%</span></div>
      </div>`;
    }).join("");
  }

  // 神经元激活与关键感知条
  const fb = arenaState.beans[focusBean >= 0 ? focusBean : arenaState.hunterIdx] || h;
  const xt = document.getElementById("xiTitle"), xa = document.getElementById("xiAction");
  const ns = document.getElementById("neuronStrip"), xb = document.getElementById("xiBars");
  if (xt && xa && ns && xb) {
    xt.textContent = "🧠 " + fb.name + " 隐层 24 维激活";
    xa.textContent = `steer (${fb.lastOut.sx.toFixed(2)}, ${fb.lastOut.sy.toFixed(2)}) · dash ${(fb.lastOut.dash * 100).toFixed(0)}%`;
    const hid = fb.lastOut.hid || [];
    ns.innerHTML = Array.from({length: 24}, (_, idx) => {
      const v = hid[idx] || 0;
      const bg = v >= 0 ? `rgba(63,185,80,${(0.15 + v * 0.85).toFixed(2)})` : `rgba(248,81,73,${(0.15 - v * 0.85).toFixed(2)})`;
      return `<div class="n-cell" style="background:${bg}" title="h${idx}=${v.toFixed(2)}"></div>`;
    }).join("");
    const f = fb.lastFeat || [];
    const threatPct = Math.round((1 - clamp(f[10] || 0, 0, 1)) * 100);
    const dashPct = Math.round((fb.lastOut.dash || 0) * 100);
    const itemPull = Math.round(Math.min(1, Math.hypot(f[15] || 0, f[16] || 0)) * 100);
    const stamPct = Math.round((fb.is_hunter ? fb.stamina : fb.energy) * 100);
    xb.innerHTML = [
      ["目标接近度", threatPct, "#f85149"],
      ["冲刺概率", dashPct, "#eab308"],
      ["道具吸引", itemPull, "#38bdf8"],
      [fb.is_hunter ? "猎杀体力" : "冲刺能量", stamPct, "#3fb950"],
    ].map(([k, p, col]) => `<div class="xi-bar-row"><span style="width:62px">${k}</span><div class="xi-bar-track"><div class="xi-bar-fill" style="width:${p}%;background:${col}"></div></div><span style="width:30px;text-align:right">${p}%</span></div>`).join("");
  }
}
if (typeof window !== "undefined") window.__focusBean = i => { focusBean = i; };

// ---------- Hover 查看贡献格日期 ----------
if (cv && tip) {
  cv.addEventListener("mousemove", e => {
    const rect = cv.getBoundingClientRect();
    const lx = (e.clientX - rect.left) / rect.width * LOGIC_W;
    const ly = (e.clientY - rect.top) / rect.height * LOGIC_H;
    const c = Math.floor((lx - GRID_X) / STEP);
    const r = Math.floor((ly - GRID_Y) / STEP);
    if (c >= 0 && c < COLS && r >= 0 && r < ROWS) {
      const cell = grid[c][r];
      tip.style.display = "block";
      tip.style.left = Math.min(rect.width - 130, e.offsetX + 12) + "px";
      tip.style.top = Math.max(4, e.offsetY - 24) + "px";
      tip.textContent = (cell.date ? cell.date + " · " : "") + cell.count + " 次贡献";
    } else {
      tip.style.display = "none";
    }
  });
  cv.addEventListener("mouseleave", () => { tip.style.display = "none"; });
}

// ---------- 主循环（固定物理步长 + 60fps 插值）----------
const lrEl = document.getElementById("legendRow");
if (lrEl) lrEl.innerHTML = BEAN_META.map(b => `<span><span class="dot" style="background:${b.color}"></span>${b.name}</span>`).join("");

const bpEl = document.getElementById("boardPreset");
if (bpEl) bpEl.onchange = e => { grid = buildGrid(e.target.value); resetSnake(); };
const raEl = document.getElementById("restartAll");
if (raEl) raEl.onclick = () => { resetSnake(); resetArena(); };
const rsEl = document.getElementById("restartSnk");
if (rsEl) rsEl.onclick = () => { resetSnake(); };
const rarEl = document.getElementById("restartArena");
if (rarEl) rarEl.onclick = () => { resetArena(); };

renderTrainData();
resetSnake();
resetArena(20261202);
drawChart();

let lastTs = null, physAcc = 0, evolveTick = 0;
function loop(ts) {
  if (lastTs === null) lastTs = ts;
  const dtReal = Math.min((ts - lastTs) / 1000, 0.05);
  lastTs = ts;
  if (!paused) {
    visualClock += dtReal;
    const simDt = dtReal * speedMul;
    stepSnake(simDt);
    physAcc += simDt;
    while (physAcc >= FIXED_DT) {
      stepArena(FIXED_DT);
      physAcc -= FIXED_DT;
    }
    evolveTick++;
    if (training && evolveTick % 6 === 0) evolveStep();
  }
  const alpha = arenaState.winner ? 1.0 : clamp(physAcc / FIXED_DT, 0, 1);
  renderStage(alpha, dtReal);
  updateHUD();
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(loop);
}
if (typeof requestAnimationFrame === "function") requestAnimationFrame(loop);
</script>
</body>
</html>
"""

    html = (
        html.replace("__USER_CALENDAR__", json.dumps(cal, ensure_ascii=False))
        .replace("__NET__", json.dumps(net))
        .replace("__MODEL_META__", json.dumps({"version": w.get("version"), "metrics": w.get("metrics")}, ensure_ascii=False))
        .replace("__LOGIN__", cal["login"])
        .replace("__HUNTER_SPEED__", repr(A.HUNTER_SPEED))
        .replace("__RUNNER_SPEED__", repr(A.RUNNER_SPEED))
        .replace("__STAMINA_DRAIN__", repr(A.STAMINA_DRAIN))
        .replace("__SLOW_FACTOR__", repr(A.SLOW_FACTOR))
        .replace("__GHOST_SECONDS__", repr(A.GHOST_SECONDS))
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(html, encoding="utf-8", newline="\n")
    print("written", OUT, len(html), "bytes")


if __name__ == "__main__":
    main()
