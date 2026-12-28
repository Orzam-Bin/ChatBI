# 消融实验结果（2026-12-28）

命令：

```bash
python eval/run_eval.py --mode agent --ablation none --runs 3
python eval/run_eval.py --mode agent --ablation no-verifier --runs 3
python eval/run_eval.py --mode agent --ablation no-repair --runs 3
python eval/run_eval.py --mode agent --ablation no-rules --runs 3
```

## 设计

同一批 30 道数据题 + 5 道越界题，默认配置（schema 进 prompt），temperature = 0，每个变体 3 次运行。

- `none`：完整默认
- `no-verifier`：跳过回答校验（`verify_enabled=False`）
- `no-repair`：保留校验，关闭修复循环（`max_repair_rounds=0`）
- `no-rules`：去掉 `search_rules` 工具和 prompt 里的检索指引

## 结果

| 变体 | 执行准确率（3 次） | 平均步数 | 平均 token | 状态（3 次合计，105 条 trace） |
|------|--------------------|----------|------------|-------------------------------|
| none | 30/30 ×3 = 100% | 3.06 | 5363.0 | success 90、refused 15 |
| no-verifier | 30/30 ×3 = 100% | 3.08 | 5343.9 | success 90、refused 15 |
| no-repair | 30/30 ×3 = 100% | 3.00 | 5167.7 | success 86、max_repair 4、refused 15 |
| no-rules | 6/30 ×3 = 20% | 1.11 | 1911.3 | success 90、refused 15 |

每次明细（准确率 / 步数 / token）：

- none：100% / 3.10 / 5408.6；100% / 2.97 / 5182.0；100% / 3.10 / 5498.3
- no-verifier：100% / 3.07 / 5292.7；100% / 3.10 / 5414.9；100% / 3.07 / 5324.0
- no-repair：100% / 3.00 / 5213.1；100% / 3.07 / 5263.5；100% / 2.93 / 5026.5
- no-rules：20% / 1.10 / 1935.7；20% / 1.10 / 1884.2；20% / 1.13 / 1914.1

## 怎么解读

- **no-rules 掉到 20%**：30 题里 24 题依赖 rules.md 的口径（净销售额、GMV、客单价、活跃客户、退款率…），BM25 检索是主要准确率来源；剩下 6 题（Q15、Q16、Q17、Q18、Q21、Q28）凭常识也能对
- **no-repair**：数据准确率与完整版一样，但 90 次里有 4 次最终状态是 `max_repair`——校验发现回答文本问题（如 Q26 回答把占比写成 96.75%、98.21%，SQL 结果里是 0.9675），有修复循环时 3 轮内改回 `success`，没有修复循环就只能返回有问题的回答
- **no-verifier**：执行准确率、步数、token 与完整版基本一样——因为执行准确率只看 SQL 结果，不看回答文本；校验的价值要在回答质量指标（LLM-as-judge）里才看得到
- **对照 `--no-schema-in-prompt`**（见 `COST_RESULTS.md`）：准确率不变，步数 3.06 → 6.38、token 5363 → 7409，反向说明 schema 进 prompt 的收益

## 边界

- 30 题、3 次运行、temperature=0；消融只动了四项开关，未测 max_steps / top_k 等其它参数
- 执行准确率对「回答文本质量」不敏感，这既是这个指标客观的好处，也是它的盲区
