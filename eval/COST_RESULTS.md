# 成本优化实验：schema 进 system prompt（2026-12-28）

> 结果已被采纳：2026-12-28 起 `Agent(include_schema=True)` 为默认。
> 复现本实验（默认）：`python eval/run_eval.py --mode agent --runs 3`
> 原版对照（工具查表）：`python eval/run_eval.py --mode agent --no-schema-in-prompt --runs 3`

命令：

```bash
python eval/run_eval.py --mode agent --schema-in-prompt --runs 3
```

## 改动

- 新增 `schema_summary()`：一行一张表，列名 + 类型，`PK`=主键，`→`=外键目标；5 行共 469 字符
- `Agent(include_schema=True)`：system prompt 追加 schema 摘要（净增 443 字符），工具列表去掉 `list_tables` / `describe_table`，只剩 `search_rules` / `run_sql`
- `eval/run_eval.py --schema-in-prompt`：打开该变体的开关（默认关闭）

## 对比（同一批 30 题 + 5 越界题，3 次运行均值，temperature=0）

| 指标 | 原版 | schema 进 system prompt | 变化 |
|------|------|-------------------------|------|
| 执行准确率 | 100.00% | 100.00% | 持平 |
| SQL 有效率 | 100.00% | 100.00% | 持平 |
| 越界拒答率 | 100.00% | 100.00% | 持平 |
| 平均步数 | 6.38 | **3.00** | **-53.0%** |
| 平均 token | 7408.8 | **5217.8** | **-29.6%** |
| 平均工具调用/题（trace 统计） | 5.47 | 2.57 | -2.9 |

原版 3 次明细（tag v0.10.0）：步数 6.37 / 6.40 / 6.37，token 7369.4 / 7460.5 / 7396.6
新变体 3 次明细：步数 3.07 / 3.00 / 2.93，token 5310.8 / 5232.3 / 5110.2

工具调用构成（各 105 条 trace）：

| 工具 | 原版 | 新变体 |
|------|------|--------|
| list_tables | 90 | 0 |
| describe_table | 234 | 0 |
| search_rules | 155 | 172 |
| run_sql | 95 | 98 |

## 分析

- 步数：原版每题约 3.1 次 schema 工具调用（list_tables + describe_table），占一半以上；摘要进 prompt 后全部省掉
- token：每轮 system prompt 净增 443 字符，但少 2-3 轮对话（每轮都带工具结果）省得更多，净省 29.6%
- 静态前缀可缓存：system prompt + 工具定义每题、每轮、每次运行都相同，是稳定前缀，可命中 DeepSeek 上下文缓存（命中部分按更低价格计费）；trace 的 `prompt_tokens` 不区分命中/未命中，实际账单比 token 数字更低
- search_rules 略增（155 → 172）：模型不再花步数看表，更多直接查口径，属于预期内
- 风险：摘要不含 CHECK 约束（如 status 枚举）和默认值，本次 30 题未受影响；摘要每次从数据库现场生成，改表不会过期
- 边界：30 题、3 次运行、temperature=0，样本小；未在多轮评测和更口语化的问题上验证
