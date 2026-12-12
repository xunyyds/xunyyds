# 底层模型训练管线（DeepSeek 风格）

本项目把 DeepSeek-R1 的训练思路映射到了豆子策略小模型（24→24→3 MLP，675 参数）。

## 思路映射

| DeepSeek-R1 | 本项目 | 代码 |
|---|---|---|
| 冷启动 SFT | 录制 30 局「真实玩家」对局（17925 步），行为克隆 | `tools/record_player_games.py`、`scripts/train_from_player_data.py` |
| RLVR 可验证奖励 | 胜负/抓捕数/卡死率/速度/靠近率——全部客观可算，无 learned reward model | `scripts/train_grpo.py:verifiable_reward()` |
| GRPO（组相对策略优化） | 同一状态采样 G 个带噪策略 → 组均值当地基线 → `A_i=(R_i-mean)/std` → 优势加权 BC | `scripts/train_grpo.py:sample_group()/grpo_update()` |
| 拒绝采样 | 只保留奖励达标策略的轨迹做二次 SFT | `scripts/train_grpo.py:rejection_sft()` |
| DAgger | 在模型实际访问的贴墙/危险状态上问玩家专家 | `tools/dagger_v2.py` |
| Scaling（容量实验） | 24/48/64 隐层对比 | `scripts/train_scaled.py` |

**GRPO 与 PPO 的关键区别**：不需要 critic/value 网络，组均值就是 baseline——对 675~1795 参数的小模型省一半参数、无 value 拟合误差。

## 完整流程（GPU）

```bash
# 0) 环境：.venv (Python 3.12 + torch 2.9.1+cu128，RTX 5070)
# 1) 录制玩家数据
python tools/record_player_games.py                  # → scripts/player_demo_data.json
# 2) 冷启动 SFT（行为克隆）
.venv\Scripts\python.exe scripts/train_from_player_data.py --epochs 180
# 3) GRPO + 拒绝采样（默认从当前上线权重出发）
.venv\Scripts\python.exe scripts/train_grpo.py --rounds 12 --group 12
# 4) 容量实验（可选）
.venv\Scripts\python.exe scripts/train_scaled.py      # → h24/h48/h64 三个权重
# 5) 评估（A/B 双集，防种子过拟合）
python tools/compare_weights.py
python tools/diag_stuck.py
```

## 实验记录（A/B 各 50 局）

| 模型 | 参数 | 胜率 A/B | 靠近率 A/B | 卡死率 | 抓捕 |
|---|---|---|---|---|---|
| 玩家 BC（**当前上线**） | 675 | 0.52/0.44 | **10.5/11.8%** | 0.24% | 2.1/2.0 |
| 675 + GRPO | 675 | 0.54/0.44 | 10.8/12.8% | 0.21% | 2.2/2.1 |
| 24 从零 SFT | 675 | 0.22/0.30 | 17.1/14.3% | 0.28% | — |
| 48 从零 SFT | 1347 | 0.80/0.80 | 26.8/26.9% | 0.03% | — |
| 64 从零 SFT | 1795 | 0.70/0.66 | 14.4/15.6% | 0.0% | — |
| **64 + GRPO** | 1795 | **0.76/0.62** | 16.5/14.8% | **0.06%** | **2.76/2.54** |

## 取舍说明

- **当前上线**：玩家 BC（675 参数）—— 主动靠近率最低（10.5/11.8%），最贴合用户「豆子不要主动靠近鬼」的要求。
- **h64+GRPO（候选）**：胜率、抓捕数、流畅度全面更好，但靠近率高 4~6 个百分点（切向绕行造成的距离缩短，不是真的自杀）。
- 调用 `python scripts/use_weight.py <file>` 可切换上线权重（或直接改 `scripts/bean_policy_weights.json`）。

## 关键教训

1. **从零训练不如从平衡权重热启动**（24 从零 win 0.22 vs 热启动 0.52）——小模型+SFT 数据有限时，冷启动很关键
2. **GRPO 收益来自「可验证奖励」而非算法本身**——把"卡死率/速度/靠近率"写成客观函数后，小模型也能稳定改善
3. **DeepSeek 的拒绝采样在小模型上依然有效**——每 2 轮保留达标策略做 SFT，奖励方差明显收窄
4. **容量是天花板**：675 参数时 GRPO 12 轮只 +2%；扩到 1795 后胜率提升 20 个点——但靠近率权衡仍在
