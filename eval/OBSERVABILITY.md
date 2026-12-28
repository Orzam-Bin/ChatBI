# 可观测（Trace 汇总）结果（2026-12-28）

命令：

```bash
python -m src.trace_summary --last 105
```

这是默认配置（schema 进 prompt）3 次全量运行的 105 条 trace：30 数据题 × 3 + 5 越界题 × 3。

## 输出

```text
== Trace 汇总 ==
运行：105（其中有 LLM 调用 90）
状态：refused=15, success=90
步数：平均 3.06  P50 3.0  P95 5.0  最大 6.0
LLM 调用：344 次  延迟 P50 860.9ms  P95 1490.9ms
工具调用：275 次  失败率 0.00%  按工具 {'search_rules': 175, 'run_sql': 100}
工具延迟：P50 0.5ms  P95 2.3ms
Token：prompt 515831 + completion 47278 = 563109，平均每次运行 6256.8
缓存：命中 436836 / 未命中 78995，命中率 84.69%
修复轮：3 次；no_progress 事件：0 次
```

## 指标说明

- 状态分布：success / refused / max_repair / no_progress / max_steps / error
- 步数只统计有 LLM 调用的运行（拒答题 steps=0 不计入）；P50/P95 用最近秩
- LLM 延迟取每次 `llm_call` 的 `elapsed_ms`；工具延迟取每次 `tool_call`
- 工具失败率：`tool_call ok=false` 的比例（SQL 被护栏拦、参数错误都算）
- 缓存：取 DeepSeek usage 的 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`
- 平均 token 口径：这里按 90 次有 LLM 的运行算（6256.8）；评测脚本按 35 题算（5363.0），两者分母不同

## 结论

- **缓存命中率 84.69%**：schema 进 prompt 后静态前缀（system prompt + 工具定义）稳定命中上下文缓存，实际计费比 token 数更低
- **步数 P50 3 / P95 5，最大 6**：没有撞到 8 步上限，说明 max_steps 有余量
- **工具失败率 0%**：275 次工具调用没有失败；延迟几乎全在模型（P95 1.49s vs 工具 2.3ms）
- **修复轮 3 次 / 90 运行**：都是 Q26 类占比回答的百分比不在 SQL 结果里，3 轮内改回 success

## 实测细节

- 同一批运行里，no-rules 变体缓存命中率 75.58%（prompt 更短、前缀不同），说明命中率跟静态前缀设计直接相关
- 冒烟 2 题（4 条 trace）时命中率 83.20%，与全量 84.69% 接近
