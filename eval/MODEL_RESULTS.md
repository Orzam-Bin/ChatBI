# 多模型对比评测结果（2026-12-28）

同一个 DeepSeek key 下对比三个模型名：`deepseek-chat`（老别名，项目默认）、`deepseek-flash`（DeepSeek-V4.1-Flash-1214）、`deepseek-v4-pro`（DeepSeek-V4-Pro-0813）。
用 `CHATBI_MODEL` 环境变量切换模型（默认 `deepseek-chat`）；temperature=0；新模型是默认 thinking 模式（usage 的 completion 含推理 token）。

## 命令

```bash
python eval/run_eval.py --mode agent --runs 3                                  # deepseek-chat（历史同批数据）
CHATBI_MODEL=deepseek-flash   python eval/run_eval.py --mode agent --runs 3
CHATBI_MODEL=deepseek-v4-pro  python eval/run_eval.py --mode agent --runs 3
CHATBI_MODEL=deepseek-flash   python eval/run_eval.py --mode agent --runs 3 --questions eval/questions_holdout.json
CHATBI_MODEL=deepseek-v4-pro  python eval/run_eval.py --mode agent --runs 3 --questions eval/questions_holdout.json
python -m src.trace_summary --last 105    # 每组主集跑完后的延迟/缓存/工具指标
```

## 主评测（30 数据题 + 5 越界题，3 次运行）

| 模型 | 执行准确率 均值（最低–最高） | 越界拒答 | 平均步数 | 平均 token/题 | 每次失败题 |
|------|------------------------------|----------|----------|----------------|------------|
| deepseek-chat（默认） | **100.00%**（100–100） | 5/5 | 3.01 | 5235.6 | 无 |
| deepseek-flash | 94.45%（90.00–96.67） | 5/5 | 3.41 | 5753.3 | Q26；Q26；Q08/Q19/Q26 |
| deepseek-v4-pro | 93.33%（90.00–96.67） | 5/5 | 2.71 | 5719.5 | Q07/Q08/Q26；Q19/Q26；Q26 |

## Holdout（10 题，3 次运行）

| 模型 | 执行准确率 均值（最低–最高） | 平均步数 | 平均 token/题 | 每次失败题 |
|------|------------------------------|----------|----------------|------------|
| deepseek-chat（默认） | **100.00%**（100–100） | 3.10 | 6166.8 | 无 |
| deepseek-flash | 96.67%（90.00–100） | 3.70 | 7352.1 | 无；H09；无 |
| deepseek-v4-pro | 90.00%（80.00–100） | 2.67 | 7236.3 | H02/H04；无；H09 |

## 过程指标（主集 3 次运行的 trace，各 105 条）

| 指标 | deepseek-chat | deepseek-flash | deepseek-v4-pro |
|------|---------------|----------------|-----------------|
| LLM 延迟 P50 / P95 | 861ms / 1491ms | 1111ms / 1803ms | **3593ms / 11981ms** |
| 工具失败率 | 0% | 0% | 0.41%（1 次 run_sql） |
| prompt cache 命中率 | 84.69% | 75.85% | 84.30% |
| prompt / completion tokens（3 次合计） | 515831 / 47278 | 547432 / 56666 | 524006 / 76543 |
| 修复轮 | 3 | 5 | 3 |

## 成本估算（官方定价页 2026-12-28 抓取；off-peak 时段，人民币/美元按美元计）

| 项目（每 1M token） | deepseek-flash | deepseek-v4-pro |
|---------------------|----------------|-----------------|
| 输入 缓存命中（off-peak / peak） | $0.003 / $0.006 | $0.022 / $0.044 |
| 输入 缓存未命中（off-peak / peak） | $0.15 / $0.30 | $0.66 / $1.32 |
| 输出（off-peak / peak） | $0.60 / $1.20 | $1.98 / $3.96 |
| 主集 3 次运行估算（off-peak） | **$0.055**（≈ $0.018/次） | **$0.216**（≈ $0.072/次） |

- 官方定价页现在只列 `deepseek-flash` 和 `deepseek-v4-pro`，`deepseek-chat` 是兼容老别名，未单独列价（估算按 n/a）
- 本次运行在本地 22:00 后（UTC 14:00，off-peak）；peak 时段（UTC 周一至周五 01–04、06–10）单价翻倍
- 同一批主集，v4-pro 成本约为 flash 的 3.9 倍

## 发现

1. **新模型不等于更好**：在这套 30 / 10 题上，老 `deepseek-chat` 两次都是 100%，flash 94.45% / 96.67%，v4-pro 93.33% / 90%；temperature=0 下 chat 一次没翻车，新模型各错 1–3 题
2. **v4-pro 步数最少（2.71）但最慢最贵**：延迟 P50 3.6s / P95 12s，约 flash 的 3 倍、chat 的 4–8 倍；成本 3.9 倍于 flash；没有换来准确率
3. **Q26 两个新模型都 0/3 —— 是评测集的问题**：Q26 题面只问「占比最高的前 3 个品类及其占比」，gold 却返回 3 列（category, net_sales, share），新模型按字面返回 2 列（category, share），被 `results_match` 的「预测列数必须 ≥ gold 列数」判错；旧模型凑巧多带了 net_sales。**排除 Q26 后：flash 97.70%、v4-pro 98.85%**
   - 这是跨模型对比顺带挖出的评测集 badcase；不改评分规则（会动所有历史数字），记为待修项（题面或 gold 对齐后需重跑历史）
4. **新模型默认 thinking 模式**：completion token 含推理 token（chat 15.8k/次 → flash 18.9k → v4-pro 25.5k）；返回 `reasoning_content` 字段，当前 loop 不把它回传（按 DeepSeek 文档不回传）
5. **flash 的失败点**：主集 Q08（退款率）/Q19（平均订单金额）各 2/3，holdout H09 2/3；v4-pro 主集还多错 Q07，holdout 多错 H02/H04
6. **缓存命中率**：chat 84.69%、v4-pro 84.30%、flash 75.85%（静态前缀设计三模型都吃到了）

## 结论与默认选择

- **默认仍用 `deepseek-chat`**：本项目所有历史数字基于它（100%），且最快最省；新模型在 temperature=0 下不够稳
- 要压成本/换新模型时选 **deepseek-flash**：比 v4-pro 便宜 3.9 倍、快 3 倍，准确率还略高（94.45% vs 93.33%）
- **v4-pro 在本任务上不划算**：更慢、更贵、无准确率收益；如果做复杂推理/长链路可再评估

## 边界

- 每模型主集 3 次、holdout 3 次；样本小（30 + 10），±3% 波动属正常；不能外推到 BIRD 或线上
- 新模型任务描述里的 thinking 模式默认开启；未测非 thinking 模式（可能有更低成本、不同准确率）
- 成本估算基于官方页面 2026-12-28 的单价和本次实测 token 数，价格随时可变
