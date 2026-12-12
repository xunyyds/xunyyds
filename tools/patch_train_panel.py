#!/usr/bin/env python3
"""补丁：在 web/make_page.py 的 HTML 模板中插入「离线训练数据」面板 + JS 渲染逻辑。"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
P = ROOT / "web" / "make_page.py"
src = P.read_text(encoding="utf-8")

# 1) HTML：在 </section>\n</div>\n\n<script> 之前插入面板
html_block = r'''
   <section class="card" id="trainDataCard">
     <div class="hud-head">
       <div class="hud-title">📊 离线训练数据 · 当前上线权重</div>
       <span class="badge" id="modelVersion">v--</span>
     </div>
     <div class="stat-row" id="offlineMetrics"></div>
     <div style="font-size:11.5px;color:var(--muted);margin:10px 0 6px">训练调参对比（当前上线见高亮行）：</div>
     <div style="overflow-x:auto">
       <table id="trainTable" style="width:100%;border-collapse:collapse;font-size:11.5px;font-variant-numeric:tabular-nums">
         <thead><tr style="color:var(--muted);text-align:left;border-bottom:1px solid var(--divider)">
           <th style="padding:5px 6px">实验</th><th style="padding:5px 6px">主动靠近%</th>
           <th style="padding:5px 6px">鬼胜率%</th><th style="padding:5px 6px">时长s</th><th style="padding:5px 6px">抓捕数</th>
         </tr></thead>
         <tbody></tbody>
       </table>
     </div>
     <div style="font-size:11px;color:var(--muted);margin-top:8px;line-height:1.5">
       「主动靠近%」= 逃跑者与鬼距离 &gt;5 格时，速度方向仍朝向鬼的帧占比（越低越好，&lt;5% 达标）。
       当前上线模型由 <b>前瞻搜索专家</b>（枚举方向模拟 0.22 秒，最大化与鬼最小距离）+ 危险态增强训练得出。
     </div>
   </section>
'''
needle = "  </section>\n</div>\n\n<script>"
if needle not in src:
    raise SystemExit("HTML anchor not found")
src = src.replace(needle, "  </section>\n" + html_block + "</div>\n\n<script>", 1)

# 2) JS：在 "use strict"; 后插入数据常量与渲染函数
js_block = r'''
// ---------- 离线训练数据（来自 scripts/train_bean_policy.py 的真实实验）----------
const MODEL_META = __MODEL_META__;
const TRAIN_HISTORY = [
  { name: "原始专家+监督",   toward: 19.4, win: 55,  dur: 12.3, cap: 2.25, current: false },
  { name: "危险态+加权",     toward: 6.8,  win: 63,  dur: 10.7, cap: 2.10, current: false },
  { name: "前瞻专家 h=0.35", toward: 2.8,  win: 94,  dur: 9.7,  cap: null, current: false },
  { name: "前瞻 h=0.22",     toward: 6.5,  win: 20,  dur: 12.0, cap: 1.17, current: false },
  { name: "前瞻+前瞻鬼",     toward: 3.55, win: 13,  dur: 11.7, cap: 0.40, current: true  },
];
function renderTrainData() {
  document.getElementById("modelVersion").textContent = "v" + (MODEL_META.version || "?");
  const m = MODEL_META.metrics || {};
  document.getElementById("offlineMetrics").innerHTML = [
    ["主动靠近率", (m.far_toward_pct ?? "--") + "%"],
    ["鬼胜率", ((m.hunter_win_rate ?? 0) * 100).toFixed(0) + "%"],
    ["平均时长", (m.avg_duration ?? "--") + "s"],
    ["平均抓捕", m.avg_captures ?? "--"],
    ["评估局数", m.episodes ?? "--"],
    ["网络结构", "24→24→3"],
  ].map(([k, v]) => `<div class="stat-box"><div class="k">${k}</div><div class="v" style="font-size:14px">${v}</div></div>`).join("");
  const tbody = document.querySelector("#trainTable tbody");
  tbody.innerHTML = TRAIN_HISTORY.map(r => {
    const style = r.current
      ? 'background:var(--accent-soft);font-weight:600;color:var(--accent)'
      : '';
    return `<tr style="${style};border-bottom:1px solid var(--divider)">
      <td style="padding:5px 6px">${r.current ? "▶ " : ""}${r.name}</td>
      <td style="padding:5px 6px">${r.toward}%</td>
      <td style="padding:5px 6px">${r.win}%</td>
      <td style="padding:5px 6px">${r.dur}s</td>
      <td style="padding:5px 6px">${r.cap === null ? "--" : r.cap}</td>
    </tr>`;
  }).join("");
}
'''
needle2 = '"use strict";\nconst COLS = 53'
if needle2 not in src:
    raise SystemExit("JS anchor not found")
src = src.replace(needle2, '"use strict";\n' + js_block + 'const COLS = 53', 1)

# 3) 初始化调用：在 resetSnake(); 之前
needle3 = "resetSnake();\nresetArena(20261202);"
if needle3 not in src:
    raise SystemExit("init anchor not found")
src = src.replace(needle3, "renderTrainData();\nresetSnake();\nresetArena(20261202);", 1)

# 4) 占位符替换：在 replace 链里加 MODEL_META
needle4 = '.replace("__NET__", json.dumps(net))'
if needle4 not in src:
    raise SystemExit("replace anchor not found")
src = src.replace(
    needle4,
    '.replace("__NET__", json.dumps(net))\n        .replace("__MODEL_META__", json.dumps({"version": w.get("version"), "metrics": w.get("metrics")}, ensure_ascii=False))',
    1,
)

P.write_text(src, encoding="utf-8", newline="\n")
print("patched web/make_page.py, length:", len(src))
