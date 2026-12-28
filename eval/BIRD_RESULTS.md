# BIRD dev 子集评测结果（2026-12-28）

公开 text-to-SQL 基准外部验证。数据来自 BIRD dev（2024-06-27 release，Li et al., 2023，https://bird-bench.github.io/ ，CC BY-SA 4.0）；原始文件在 `data/bird/`（不进 git），子集在 `eval/bird_subset.json`。

## 子集构建

```bash
python scripts/build_bird_subset.py   # seed 42；5 个库 × 20 题 = 100 题
```

- 取 5 个 schema 不算大的库：`toxicology`、`debit_card_specializing`、`superhero`、`student_club`、`financial`
- 只保留 gold SQL 可执行、结果非空且 ≤500 行的题（全库候选 136/63/129/157/101 → 各抽 20）
- 难度分布：simple 71、moderate 25、challenging 4

## 评测设置

```bash
python eval/run_bird_eval.py --mode agent
python eval/run_bird_eval.py --mode agent_generic
python eval/run_bird_eval.py --mode baseline
```

- 每个库单独起一个 worker 子进程，用 `CHATBI_DB_PATH` / `CHATBI_ALLOWED_TABLES` 切换数据库与白名单
- **agent**（ChatBI 默认中文 prompt）：schema 进 system prompt、无业务规则检索、BIRD evidence 注入 `extra_context`；harness 全开（护栏 / verifier / 修复 / trace）
- **agent_generic**（通用英文 prompt）：把 ChatBI 专属格式规则换成通用 SQL 规则，其余 harness 相同
- **baseline**（单轮）：schema + evidence + 问题 → 一条 SQL，无工具调用
- 比对：严格比对（行数、列数一致，行多重集忽略顺序，数值保留 2 位小数），比主评测的宽松规则更严；单次运行，temperature=0
- AI 回复语言允许不匹配：看的是 SQL 执行结果

## 结果

| 条件 | 执行准确率 | simple | moderate | challenging | 平均步数 | 平均 token/题 |
|------|-----------|--------|----------|-------------|----------|----------------|
| agent（ChatBI 默认 prompt） | 44/100 = 44% | 37/71 = 52.11% | 5/25 = 20.00% | 2/4 = 50.00% | 1.36 | 2693.2 |
| agent_generic（通用 prompt） | 59/100 = 59% | 46/71 = 64.79% | 10/25 = 40.00% | 3/4 = 75.00% | 1.45 | 2160.1 |
| baseline（单轮） | **60/100 = 60%** | 50/71 = 70.42% | 10/25 = 40.00% | 0/4 = 0% | — | 309.0 |

分库（正确 / 20）：

| 库 | agent | agent_generic | baseline |
|----|-------|---------------|----------|
| toxicology | 9 | 10 | 8 |
| debit_card_specializing | 6 | 11 | 13 |
| superhero | 14 | 16 | 18 |
| student_club | 7 | 10 | 11 |
| financial | 8 | 12 | 10 |

## 失败归因（baseline 对而 agent 错）

- **agent（默认 prompt）**：20 例 → 14 例是「多列」（比 gold 多返回了列），6 例是 SQL 语义/格式不同
  - 例：B029「哪个 segment 消费最少」gold 只返回 segment；agent 返回 segment + total_consumption
  - 例：B031「KAM 客户中用欧元的比例」gold 是百分数；agent 按 ChatBI 规则 9 返回小数（0.xxxx）
- **agent_generic**：8 例（多列 4、其他 4）；同时「基线错 agent 对」7 例 → 59 vs 60 基本持平
- **结论**：44% 的差距主要来自 ChatBI 专属系统提示规则（输出列要求、占比小数格式）与 BIRD 的 gold 结果口径冲突，不是 harness 本身；换成通用 prompt 后回到基线水平
- 其余差距看具体题：BIRD 的 gold SQL 有很强的写法约定（子查询/别名/拼字符串），模型零样本 SQL 语义和 gold 不同就是错

## 外部基准挖出的真实修复

- `schema_summary` / `describe_table` 里 `PRAGMA table_info(table)` 没转义标识符：BIRD `financial` 库有一张表就叫 `order`（SQL 保留字），直接报语法错误 → 加 `_quote_ident()` 用双引号并双写
- `MAX_ROWS=200`：B051 的 gold 是 366 行，pred 被截断必然判错（子集唯一一例 >200 行的题）
- 这两类边界是自造 30 题（5 张干净表、结果都很小）没覆盖到的

## 边界（不乱说）

- 100 题、5 库、单次运行；子集偏 simple（71/100）、过滤了空结果和大结果 → **不能和 BIRD 官方 leaderboard 比**
- BIRD 的 evidence 已注入；没有业务规则检索（rules.md 是 ChatBI 专用，不是 BIRD 的）
- 严格比对是自己实现的近似（忽略行顺序、数值 2 位小数），与官方 evaluator 可能有细微差异
- 在 BIRD 上调 prompt/SQL 会污染基准，未做；要正式对比应换 dev 其他题或 test

## 面试说法

- 自造 30 题 → 100% 说明内部一致；外部 BIRD 子集 → 零样本 60%（基线）/ 44%（默认 prompt）说明泛化远没到「解决」的程度
- 价值在于：跑外部集挖出了两个真 bug（保留字表名、200 行截断）和一个真问题（ChatBI 规则在通用基准上打架 → 用通用 prompt 对照验证）
- 诚实边界：子集小、偏简单、不能对标榜单
