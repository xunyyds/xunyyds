#!/usr/bin/env python3
"""生成本地预览页 tools/preview.html（内联浅/深两版场景 SVG + 时间轴拖动）。"""
import json
import pathlib

root = pathlib.Path(__file__).resolve().parent.parent
# SVG 压成单行不便阅读/翻页，按标签断行（渲染不受影响）
def pretty_svg(text):
    return text.replace("><", ">\n<")

light = pretty_svg((root / "build/scene.svg").read_text(encoding="utf-8"))
dark = pretty_svg((root / "build/scene-dark.svg").read_text(encoding="utf-8"))

tpl = """<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<title>场景本地预览（贪吃蛇吃贡献 + 糖豆追逐层）</title>
<style>
  body { background:#0b1020; color:#e6edf3; font:14px/1.6 system-ui, sans-serif; margin:0; padding:18px; }
  h1 { font-size:16px; font-weight:600; margin:0 0 4px; }
  .note { color:#8b949e; margin-bottom:14px; max-width:900px; }
  .stage { background:#fff; border-radius:10px; padding:10px; display:inline-block; }
  .stage.darkbg { background:#0d1117; }
  .bar { margin:12px 0; display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
  button { background:#21262d; color:#e6edf3; border:1px solid #30363d; border-radius:6px; padding:5px 12px; cursor:pointer; }
  button:hover { background:#30363d; }
  input[type=range] { width:420px; }
  #t { font-variant-numeric:tabular-nums; min-width:64px; }
  .legend { color:#8b949e; font-size:12px; }
</style>
</head>
<body>
<h1>场景本地预览</h1>
<div class="note">底座：贪吃蛇沿贡献网格闭合轨道逐格吃格子；上层：四只糖豆在前方追逐（队尾戴皇冠），两只带阵亡事件，末段颁奖。拖动时间轴逐帧检查；URL 加 ?t=秒数 可直达某时刻。</div>
<div class="stage" id="stageLight"><div id="svgLight"></div></div>
<div class="stage darkbg" id="stageDark" style="display:none"><div id="svgDark"></div></div>
<div class="bar">
  <button id="play">播放</button>
  <input type="range" id="scrub" min="0" max="34000" step="10" value="0">
  <span id="t">0.00 s</span>
  <button id="theme">深色</button>
  <span class="legend">时长 34s（游玩 30s + 颁奖 4s）</span>
</div>
<script type="text/plain" id="lightSvg">
__LIGHT_BLOCK__
</script>
<script type="text/plain" id="darkSvg">
__DARK_BLOCK__
</script>
<script>
const light = document.getElementById('svgLight'), dark = document.getElementById('svgDark');
light.innerHTML = document.getElementById('lightSvg').textContent;
dark.innerHTML = document.getElementById('darkSvg').textContent;
const DUR = 34000;
let anims = [], playing = false, cur = 0;
function activeStage(){ return document.getElementById('stageDark').style.display==='none' ? light : dark; }
function collect(){ anims = Array.from(activeStage().ownerDocument.getAnimations()); }
function seek(t){ cur = t; document.getElementById('t').textContent = (t/1000).toFixed(2)+' s';
  anims.forEach(a => { a.pause(); try { a.currentTime = t; } catch(e){} }); }
document.getElementById('scrub').addEventListener('input', e => { playing=false; document.getElementById('play').textContent='播放'; seek(+e.target.value); });
document.getElementById('play').addEventListener('click', () => {
  if (playing) { playing=false; document.getElementById('play').textContent='播放'; anims.forEach(a=>a.pause()); return; }
  playing=true; document.getElementById('play').textContent='暂停';
  const t0 = performance.now(), start = cur;
  (function frame(now){ if(!playing) return; seek(Math.min(start + (now-t0), DUR)); if(cur>=DUR){playing=false;document.getElementById('play').textContent='播放';return;} requestAnimationFrame(frame); })(t0);
});
document.getElementById('theme').addEventListener('click', () => {
  const l=document.getElementById('stageLight'), d=document.getElementById('stageDark'), b=document.getElementById('theme');
  const darkNow = l.style.display==='none';
  l.style.display = darkNow?'block':'none'; d.style.display = darkNow?'none':'block';
  b.textContent = darkNow?'深色':'浅色';
  collect();
});
const q = new URLSearchParams(location.search).get('t');
collect(); seek(0);
if (q !== null) { seek(+q); document.getElementById('scrub').value = +q; }
</script>
</body>
</html>
"""

out = tpl.replace("__LIGHT_BLOCK__", light).replace("__DARK_BLOCK__", dark)
(root / "tools/preview.html").write_text(out, encoding="utf-8", newline="\n")
print("preview.html written:", len(out), "bytes")
