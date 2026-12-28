# BIRD dev 分层子集评测结果（2026-12-28，v2）

公开 text-to-SQL 基准外部验证。数据来自 BIRD dev（2024-06-27 release，Li et al., 2023，https://bird-bench.github.io/ ，CC BY-SA 4.0）；原始文件在 `data/bird/`（不进 git），子集在 `eval/bird_subset.json`。

> v1 是 5 库 × 20 题 = 100 题（偏 simple）；v2 扩成 11 库 150 题分层抽样并跑 3 次，本篇为最新口径。

## 子集（v2）

```bash
python scripts/build_bird_subset.py   # seed 42；11 个库；难度配额 50/55/45
```

- 11 个 dev 库全用上；按难度配额抽样：simple 50、moderate 55、challenging 45（各库轮流抽）
- 过滤 gold SQL 执行失败（3s 超时）、结果为空、结果 >500 行的题
- 难度分布：simple 50 / moderate 55 / challenging 45（v1 是 71/25/4，v2 难得多）

## 评测设置

```bash
python eval/run_bird_eval.py --mode all --runs 3
```

- 每个库单独子进程 worker，用 `CHATBI_DB_PATH` / `CHATBI_ALLOWED_TABLES` 切换数据库与白名单
- **agent**（ChatBI 默认中文 prompt）：schema 进 system prompt、无业务规则检索、BIRD evidence 注入 `extra_context`；harness 全开
- **agent_generic**（通用英文 prompt）：把 ChatBI 专属输出规则换成通用 SQL 规则，其余 harness 相同
- **baseline**（单轮）：schema + evidence + 问题 → 一条 SQL，无工具调用
- 比对：严格比对（行数、列数一致，行多重集忽略顺序，数值保留 2 位）；temperature=0；3 次运行
- SQL 执行有 5s 超时（金标与预测都查）

## 结果（150 题，3 次运行）

| 条件 | 执行准确率 均值（最低–最高） | simple | moderate | challenging | 平均步数 | 平均 token/题 |
|------|------------------------------|--------|----------|-------------|----------|----------------|
| agent（默认 prompt） | 30.67%（30.67–30.67） | 35.33% | 36.36% | 18.52% | 1.68 | 4074.9 |
| **agent_generic（通用 prompt）** | **52.44%**（51.33–54.00） | **64.00%** | **58.79%** | 31.85% | 1.67 | 3256.2 |
| baseline（单轮） | 49.56%（48.00–51.33） | 59.33% | 53.94% | 33.33% | — | 542.0 |

每次准确率：

- agent：30.67% / 30.67% / 30.67%
- agent_generic：52.00% / 51.33% / 54.00%
- baseline：48.00% / 51.33% / 49.33%

## 怎么解读

- **通用 prompt 的 agent 略高于单轮基线**（+2.9pp，均值 52.44% vs 49.56%）：simple / moderate 分别 +4.7pp / +4.9pp，challenging 持平（31.85% vs 33.33%）；harness 在更难、更陌生的库上有小幅正收益，但要看多次运行区间（两者区间有重叠：51.33–54.00 vs 48.00–51.33）
- **默认 ChatBI prompt 只有 30.67%**：和 v1 的归因一致——ChatBI 专属输出规范（只回必要列、占比小数等）与 BIRD 的 gold 结果口径冲突；v1 的归因里 20 例失败有 14 例是「多列」
- v1（100 题偏 simple）上曾得到 baseline 60% / generic 59% / 默认 44%；换成更难的 150 题后整体准确率下降，但「generic ≈ baseline、默认 prompt 明显偏低」的结论不变
- 3 次运行里默认 prompt 三次完全一致，baseline/generic 有 ±2–3pp 波动（temperature=0 也不是逐 token 确定）

## 外部基准挖出的真实修复

- `schema_summary` / `describe_table` 里 `PRAGMA table_info(table)` 没转义标识符：BIRD `financial` 库有一张表就叫 `order`（SQL 保留字），直接报语法错误 → 加 `_quote_ident()` 用双引号并双写
- `MAX_ROWS=200`：B051 的 gold 是 366 行，pred 被截断必然判错（子集唯一一例 >200 行的题）
- 11 库大表上出现慢查询 → 子集构建和评测的 SQL 执行都加了 progress handler 超时

## 边界（不乱说）

- 150 题、11 库、3 次运行；过滤了 gold 失败/空结果/>500 行 → **不能和 BIRD 官方 leaderboard 比**
- BIRD 的 evidence 已注入；没有业务规则检索（rules.md 是 ChatBI 专用，不是 BIRD 的）
- 严格比对是自己实现的近似（忽略行顺序、数值 2 位小数），与官方 evaluator 可能有细微差异
- 在 BIRD 上调 prompt/SQL 会污染基准，未做；要正式对比应换 dev 其他题或 test

## 面试说法

- 自造 30 题 → 100% 说明内部一致；外部 BIRD 150 题零样本 50–52%（通用 prompt / 基线），默认 prompt 30.67% 说明 ChatBI 专属提示在通用场景会打架
- 价值在于：跑外部集挖出了两个真 bug（保留字表名、200 行截断）、一个真问题（prompt 过拟合自造题），以及 harness 的小幅正收益（generic > baseline）
- 诚实边界：子集小、过滤条件、自实现比对、不能对标榜单
