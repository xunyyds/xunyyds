# 开发报告：逻辑修复 A1–A14 + 静态豆子模型 + 对抗返修 F1–F6/B1–B6（t2 / t9）

范围：`scripts/game_lite.py`、`scripts/scene_v3.py`、`scripts/build.py`（颜色校验/种子）、`tools/check_scene.py`（重写）、`scripts/train_bean_model.py`（离线训练/择优，原 `tools/` 已按任务范围迁入）、新增 `scripts/bean_model.py`、`scripts/bean_model_weights.json`。未碰 stats/lang/gh_data/theme 与 `tools/rasterize.py`/`svgshot.py`；工作区 `stats.md` 脏改动为既有、未触碰。

## 一、规格（写死于 game_lite 模块 docstring）

- 轨道：吃格轨 TRACK(371) + 回程腿 = 428 格真闭合环（相邻曼哈顿恒 1）；时间未回绕钳 [0,PLAY]，颁奖从 t=PLAY 位姿连续走。
- 豆子：固定槽位单列（bean i 超前量恒定）；皇冠是存活豆中轮转的独立令牌，戴冠者即抓人者。
- 阵亡：死亡起 0.22s 内离轨滑行 1.8 格（就近边缘侧）+沿轨后退 1.2 格后冻结，渲染层死态 0.6s 淡出；不戴冠、不上台前三。
- 排名：蛇唯一冠军；豆分 = 戴冠秒×10+存活秒+全程存活奖励30（事件解析积分）；存活豆优先、死豆殿后；同分按 index；tags = 戴冠秒数。
- 蛇身：互不相同点数 = min(已吃+1,14)，渲染以重复起点补齐到恒定 14 点（path 可线性插值；补齐重复点非独立身节）——A7 措辞已在 `snake_state`/`sample_snake_body` 两处对齐。

## 二、F1–F6 / B1–B6 返修处置（队长裁决后）

| 项 | 处置 | 证据 |
|---|---|---|
| F1/B1 回退开关 | `_model_residual` 为唯一门控（仅 `_bean_pose` 调用），先查 `BEAN_MODEL_ENABLED`；checker 关闭态与独立复算基线逐位核对（tol 1e-9）+ 双状态扫描 | winner(dt.01) pair18.0/head18.0；fallback(dt.05) pair19.9/head18.0；开关开/关位姿确有差异 |
| F2/B2/B3 烘焙门禁 | checker 直接解析最终 SVG `@keyframes` 按 CSS 线性插值稠密重构（dt=0.01 全 34s 含颁奖与死亡/皇冠 CSS 时序）；常驻变异 `--mutations` | 见第四节数值；变异三例全检出 |
| F3 事件滞后 | 事件停靠帧：转角格、迎面峰值、死亡/滑行终点、换冠/阵亡切换时刻（±7ms 跟随帧）全部入帧；皇冠连续段线性跟随、仅切换点阶跃 | 死亡切换滞后实测 **−0.0050s**（beanop 交叉淡化窗中点在死亡瞬间前 5ms，两豆一致，与 B 测 0.0051s 同口径）；皇冠切换最大滞后 **0.004s**（≤0.05） |
| F4 穿尸体 | 尸体离轨滑行（0.22s，横向 1.8+后退 1.2 格）+ 死态 0.6s 淡出后恒 0 | 烘焙尸体可见期（deadop>0.35）蛇头中心距 min **17.8px**（≥14，表面间隙>0） |
| F5 阈值（队长裁决） | 废 24px 代理标准，交付物烘焙稠密标准：play minHead≥15.0/minPair≥16.0、ceremony minPair≥12；条件走廊（TORCS 式）：迎面闪避 `head_pass_boost`（邻行同列 ±2 格纯函数条件）+ 车道场；转角增幅窗实测有害交付关闭（boost=0） | 烘焙实测（含 hop）playPair **16.3px**、playHead **17.8px**、cerPair **16.0px**、cerHead 38.4px——全达标；成本表见第三节 |
| F6/B4 颜色/守卫 | `build.validate_snake_color` 三路（--color/环境/数据文件）统一正则，非法即 `ValueError`；scene render 同校验；day 非 dict / count 不可转 int 抛 `ValueError` | checker 注入用例：`red;}</style><script>` 数据色、build 双路非法色、day=[1,2,3] 均 ValueError 检出 |
| B5 模型必要性 | 实现 B 的 4 常数解析调制路径，与 MLP 同专家/同指标/同 holdout + OOD 对跑，硬门禁（含 euclid/step）择优：**解析路径胜出上线**，MLP 留档禁用（权重 enabled=false，metrics 全保留）；一键开关对两路径均真实有效 | 第五节对跑表 |
| B6 trainer | `--eval-only` 只读复评（不改写文件，实测 hash+mtime 不变），`bytes` 定点迭代与文件实际字节一致，硬门禁含 euclid≥16/15px 与 step-p99≤1.15×专家 | eval-only exit 0（MLP-GATE PASS、bytes_ok=True） |
| F7/F8 低优 | 皇冠阶跃仅切换点（7ms）、朝向角连续展开消除 ±180 长转、步长/角速度门槛按采样率缩放、蛇身颁奖尾迹沿头路径跟随（尖点恒等于头位） | 烘焙 angle/step 违规 0；body-head 同步 ≤3px |

## 三、F5 放宽变体成本表（analytic 胜者路径，model dt=0.02 / baked dt=0.01）

| 变体 | model pair | model head | 离轨>0.5格 | baked pair | baked head | 结论 |
|---|---|---|---|---|---|---|
| **交付：lane1.0 boost0 hp0.55** | 18.0 | 18.1 | **8.1%** | **16.3** | **18.0** | 达标（≥16/≥15），离轨最低 |
| lane1.3 全局 | 17.1 | 18.1 | 19.4% | 18.3 | 18.0 | pair +2px 但离轨翻倍，不取 |
| lane1.6 全局 | 16.3 | 18.1 | 31.2% | 17.5 | 18.0 | 代价过大，不取 |
| 转角增幅 boost1.3 | 14.5 | 18.1 | 19.6% | 16.3 | 18.0 | model pair 跌破 16，不取 |
| 无迎面闪避 hp0 | 18.0 | 14.7 | 6.5% | 16.3 | **14.5（<15 不达标）** | 证明闪避必要 |

操作点选择支撑：交付点是唯一同时满足烘焙双阈值且离轨率最低的变体；lane1.3 的 pair 增益（18.3 vs 16.3）不被要求（门槛只需 ≥16 且已达），以 19.4% 离轨换之不值。注：上表 baked 值为变体测量时口径（未叠 hop）；最终 checker 叠加 hop 后交付点 baked head 为 17.8px、pair 16.3px（共模不变），仍达标。

## 四、检查器与验证输出（最终态）

`python tools/check_scene.py` → **PASS**：

- 模型层 winner：maxStep 0.232格、pairMin 18.0px、headMin 18.0px、弧 pair/head 2.60/2.58格、死豆戴冠 0；真基线(dt.05)：pairMin 19.9px、headMin 18.0px、弧 3.60/3.20格。
- 烘焙层(dt=0.01，含 hop∈[−1.6,0]px；活态豆同相位 hop 为共模，pair 不变、head 18.0→17.8px）：playPair 16.3px、playHead 17.8px、cerPair 16.0px、cerHead 38.4px、corpseHead 17.8px、crownFollowMax 1.5px、皇冠切换最大滞后 0.004s、死亡切换滞后 −0.0050s。
- 排名：[(1,蛇,792),(2,bean1,180.7),(3,bean0,174.0),(4,bean3,67.0),(5,bean2,33.4)]，解析积分与数值积分差 ≤0.05s。
- `python tools/check_scene.py --mutations` → **PASS**：clean 通过；bean y+40、crown y-24、death_pct 篡改(15.0 vs 模型 12.4)、删 deadop2/deadop3 块 四变异全检出（必需关键帧块缺失即 FAIL，含 headrun/bodyrun/hop/bean*/crown*/beanop*/deadop*）。
- 双主题离线构建两次逐字节一致（scene.svg sha256 `F83C9DDC…2CD9D`，159558 bytes）。
- 定帧（rasterize --at，light 12.5/31.5/33.9 + dark 31.5）：12.5s 死豆已滑离轨道、皇冠在豆3头顶；31.5s 颁奖三段路径在途、蛇身尾迹随头；33.9s 皇冠在冠军豆（bean1）头上立于 2 号台、蛇立 1 号台。注：Edge 浏览器后端在本沙箱被 mojo 拒绝，定帧由 resvg 后端烘焙路径产出（与浏览器 CSS 线性插值同口径，已由 checker 独立复算交叉验证）。

## 五、模型择优对跑（同专家、同指标；test n=14451 / OOD n=7616 / shipped n=952）

| 路径 | test 位置RMSE（比基线） | OOD | shipped 配置 | 硬门禁 |
|---|---|---|---|---|
| 解析基线 | 0.4020（1.000） | 0.3954 | 0.4237 | — |
| MLP（numpy 训练，权重 8152B 留档） | 0.1177（**0.293**） | 0.1979（0.500） | 0.1029（0.243） | PASS（ratio/弧/欧氏18.3/18.3/step 全过） |
| **解析调制 4 常数（胜者，`MODEL_PATH=analytic`）** | **0.0751（0.187）** | **0.1676（0.424）** | **0.0457（0.108）** | PASS（欧氏 18.0/18.3，横向 RMSE 0.0103 vs MLP 0.0866） |

胜者规则（trainer 写死）：硬门禁通过者中 test 比值最低，比值差 ≤0.02 时优先解析。解析路径无训练、无权重依赖（4 常数在 game_lite 代码内），MLP 权重 `enabled=false` 留档，`--eval-only` 仍可复评其指标（exit 0）。开关：`BEAN_MODEL_ENABLED=False` → 两路径皆零残差真基线（已逐位核对）。

局限：专家为合成规划器（函数族与解析路径同源——解析胜出部分来自与专家同构，此点 B5 已指出，holdout/OOD 隔离的是种子与参数范围而非函数族）；纯 Python 回退训练器（岭回归）比值不达标，shipped MLP 权重由 numpy 路径产出，`--eval-only` 为无 numpy 环境的复现路径。

## 六、残留风险

1. GitHub 真机浏览器渲染（CSS 多动画/事件帧在 GitHub 栈的实际表现、SMIL vs CSS 社区结论冲突）本地无法终验，列真机 A/B 必验项。
2. 颁奖蛇身终局为台面一线直线（头身同去向设计），美观请终审判断。
3. 训练脚本在 `scripts/`（按 t9 范围）但不被 `build.py` 导入，渲染路径零训练依赖；`tools/` 旧路径已迁走。
