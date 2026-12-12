#!/usr/bin/env node
/* 无浏览器验证 web/index.html：脚本执行、模型前向、寻路求解、竞技场推进、渲染不崩。 */
const fs = require("fs");
const path = require("path");

const html = fs.readFileSync(path.join(__dirname, "..", "web", "index.html"), "utf8");
const m = html.match(/<script>([\s\S]*?)<\/script>/);
if (!m) { console.error("FAIL: 未找到内联脚本"); process.exit(1); }
let code = m[1];
code += "\n;globalThis.__api = { netForward, computeFeatures, solveSnkJS, stepArena, stepSnake, renderStage, resetSnake, resetArena, buildGrid, lvl, getSnk: () => snkPlan, getSnkState: () => snkState, getArena: () => arenaState };";

// ---- DOM / Canvas stubs ----
const noop = () => {};
function makeCtx() {
  return new Proxy({}, {
    get: (t, k) => {
      if (k === "canvas") return { width: 1760, height: 360 };
      if (k === "measureText") return () => ({ width: 10 });
      if (typeof k === "string") return () => {};
      return undefined;
    },
    set: () => true,
  });
}
function makeEl() {
  const el = {
    style: {}, textContent: "", innerHTML: "", className: "", onclick: null,
    children: [], width: 1760, height: 360, value: "#f97316",
    getContext: () => makeCtx(),
    addEventListener: noop,
    prepend(child) { this.children.unshift(child); },
    removeChild(child) { this.children = this.children.filter(c => c !== child); },
    classList: { add: noop, remove: noop, toggle: noop },
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 880, height: 180 }),
  };
  return el;
}
const els = {};
globalThis.window = { addEventListener: noop };
globalThis.document = {
  getElementById(id) { return els[id] || (els[id] = makeEl()); },
  createElement() { return makeEl(); },
  querySelector(sel) {
    if (!els[sel]) els[sel] = makeEl();
    return els[sel];
  },
  documentElement: { getAttribute: () => "dark", setAttribute: noop },
};
globalThis.getComputedStyle = () => ({ getPropertyValue: () => "#39d353" });
globalThis.localStorage = {
  _d: {}, getItem(k) { return this._d[k] || null; },
  setItem(k, v) { this._d[k] = v; }, removeItem(k) { delete this._d[k]; },
};
globalThis.requestAnimationFrame = noop;
globalThis.performance = { now: () => Date.now() };

let failed = false;
try {
  new Function(code)();
} catch (e) {
  console.error("FAIL 脚本执行异常:", e.message);
  process.exit(1);
}

const api = globalThis.__api;

// 1) 模型前向
const out = api.netForward(new Array(24).fill(0.1), {
  hidden_dim: 24,
  W1: Array.from({length: 24}, () => new Array(24).fill(0.05)),
  b1: new Array(24).fill(0),
  W2: Array.from({length: 3}, () => new Array(24).fill(0.05)),
  b2: new Array(3).fill(0),
});
if (![out.sx, out.sy, out.dash].every(Number.isFinite)) {
  console.error("FAIL 模型输出非有限:", out); process.exit(1);
}
console.log("✓ 模型前向正常");

// 2) 寻路求解（真实贡献图）
const grid = api.buildGrid("user");
const targets = grid.flat().filter(c => api.lvl(c.count) > 0).length;
const plan = api.solveSnkJS(grid);
if (!plan.cleared) { console.error("FAIL 寻路未能清空:", plan.eatenAt.size, "/", targets); process.exit(1); }
const badHop = plan.path.slice(1).filter((p, i) => {
  const q = plan.path[i];
  return Math.abs(p[0] - q[0]) + Math.abs(p[1] - q[1]) !== 1;
}).length;
if (badHop) { console.error("FAIL 路径非四邻接:", badHop); process.exit(1); }
console.log("✓ 寻路清空 " + plan.eatenAt.size + "/" + targets + " 格，步数 " + plan.path.length);

// 3) 竞技场推进（模拟 40 秒）
api.resetArena(20261202);
const arena = api.getArena();
let steps = 0;
while (!arena.winner && steps < 900) { api.stepArena(0.05); steps++; }
if (!arena.winner) { console.error("FAIL 40 秒内未分出胜负"); process.exit(1); }
const aliveRunners = arena.beans.filter(b => b.alive && !b.is_hunter).length;
if (arena.winner === "hunter" && aliveRunners !== 0) { console.error("FAIL 鬼胜但仍有存活"); process.exit(1); }
if (arena.winner === "runners" && arena.beans[arena.hunterIdx].alive) { console.error("FAIL 逃生胜但鬼未死"); process.exit(1); }
console.log("✓ 竞技场收敛: " + arena.winner + " @ " + arena.t.toFixed(1) + "s");

// 4) 渲染不崩（含蛇/豆/道具/粒子/横幅）
try {
  for (let k = 0; k < 30; k++) { api.stepSnake(0.05); api.renderStage(0.05); }
  console.log("✓ 渲染 30 帧无异常");
} catch (e) {
  console.error("FAIL 渲染异常:", e.message); process.exit(1);
}
console.log("PASS");
