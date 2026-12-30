# ChatBI Agent

业务数据问答 Agent：用中文问一个 SQLite 业务库，Agent 检索指标口径、生成 SQL、只读执行、校验结果后回答。CLI 交互模式下支持多轮追问（自动带入最近 2 轮问答；输入 `reset` 清空历史）。

初始设计文档见 [DESIGN.md](DESIGN.md)；之后按评测结果做过调整，最终实现与评测数据以本 README 为准。

## 技术栈

- Python 3.14
- SQLite
- LLM：DeepSeek API（Function Calling）
- 检索：BM25（中文 bigram）
- 测试：unittest（FakeLLM 离线可测）
- 可选：fastembed（真实语义 embedding 检索对照，装不上不影响默认 BM25）

## 目录

```
chatbi-agent/
├── data/        # 业务库、规则文档、评测题
├── eval/        # 评测脚本与结果
├── scripts/     # 建库、导入、评测辅助
├── src/         # Agent、工具、护栏、Trace
├── DESIGN.md    # 初始设计文档
└── README.md
```

## 架构

```text
CLI（单问 / 多轮交互）或 MCP Host（stdio 调 src/mcp_server）
        │
        ▼
Agent Loop（loop.py：Function Calling 循环、修复循环、停止条件）
   ├── 请求护栏 intent_guard：写请求 / 无关请求直接拒答
   ├── 工具层 tools/：search_rules（BM25 规则检索）、run_sql、export
   │                 schema_summary 默认进 system prompt；list_tables/describe_table 可回退
   ├── 护栏层 guards/：SQL 只读 + 白名单 + 超时 + 行数上限；回答校验 verifier
   ├── 检索层 retrieval/：中文 bigram 的 BM25（RULES_TOP_K = 5）
   ├── 长期记忆 memory.py：成功问答（问题, SQL）→ data/memory.jsonl；
   │                     新问题检索相似历史 SQL（BM25 × 时间衰减）注入 system prompt 尾部
   └── Trace trace.py：JSONL 记录每步工具、参数、结果摘要、token
        │
        ▼
SQLite（只读连接 + set_authorizer 白名单）
```

MCP 入口（`src/mcp_server.py`）复用同一套工具与护栏，把能力暴露给其他 Agent 客户端。

一次提问的流程：

1. `intent_guard` 判断是否为越界 / 写请求，越界直接拒答
2. system prompt = 角色 + 规则 + 紧凑 schema 摘要（+ 历史相似问题的 SQL 参考，启用记忆时放末尾动态段）；拼上最近 2 轮 history 和当前问题
3. 模型决定调工具或回答：`search_rules` 查口径 → `run_sql` 只读执行
   - SQL 报错、空结果、回答校验不过 → 带反馈修正（最多 3 轮）
   - 重复 SQL 先提示后熔断，同一错误两次熔断，步数上限 8
4. 通过 `verifier` 后返回回答；成功的问答写入长期记忆；全过程写 JSONL Trace
   - CLI 输出会附「依据（检索到的规则）」与 SQL：来自工具结果，不靠模型自觉引用

## 常用命令

```bash
python scripts/init_db.py                    # 重建示例库
python scripts/check_gold.py                 # 校验 30 道标准 SQL
python -m unittest discover -s tests -t .    # 跑单元测试
python scripts/verify_offline.py             # 离线回归验收（单测 + gold SQL + 检索基线，不调 API）
python -m src.cli                            # 交互模式（默认开长期记忆；--no-memory 关闭）
python -m src.cli -q "2026年10月总净销售额是多少？"   # 只问一个问题
python -m src.memory stats                   # 长期记忆管理：stats / list / clear
python eval/run_memory_eval.py --build       # 用开发题构建记忆（历史成功问答）
python eval/run_memory_eval.py --runs 3      # holdout 10 题：带记忆 vs 不带记忆
python eval/run_eval.py --mode both --verbose         # 全量评测（Agent + Baseline）
python eval/run_eval.py --mode both --runs 3          # 连跑 3 次，输出均值/最低/最高与波动题
CHATBI_MODEL=deepseek-flash python eval/run_eval.py --mode agent --runs 3   # 切模型：deepseek-chat（默认）/ deepseek-flash / deepseek-v4-pro
python eval/run_eval.py --mode agent --ids Q26,Q29,Q30 --verbose   # 只重跑指定题
python eval/run_multi_eval.py --mode both --verbose   # 多轮追问评测（带历史 vs 不带历史）
python eval/run_compaction_eval.py --runs 3 --verbose  # 上下文压缩评测（窗口 vs 摘要压缩）
python eval/run_retrieval_eval.py --verbose       # 规则检索评测（hit@k / full@k / MRR）
python eval/run_retrieval_eval.py --method rerank --ks 1,3,5   # 检索方法对照：bm25 / hybrid / multi-query / rerank / multi-query+rerank
python eval/run_retrieval_eval.py --method hybrid-embed --ks 1,3,5  # BM25 + 语义向量（需 fastembed + HF_ENDPOINT 镜像）
python eval/run_eval.py --mode agent --rule-rerank --runs 3    # 可选：search_rules 候选用 LLM 精排
python eval/run_judge_eval.py --ablation none --verbose        # LLM-as-judge 回答质量（none / no-verifier）
python eval/run_eval.py --mode agent --questions eval/questions_holdout.json --runs 3   # holdout 10 题
python scripts/check_gold.py eval/questions_holdout.json   # 校验 holdout 标准 SQL
python scripts/build_bird_subset.py          # 从 BIRD dev 抽 150 题分层子集（11 库，配额 50/55/45；原始数据在 data/bird/，不进 git）
python eval/run_bird_eval.py --mode all --runs 3           # BIRD 子集：agent / agent_generic / baseline，多次运行
python eval/run_eval.py --mode agent --no-schema-in-prompt --runs 3   # 对照：用 list_tables/describe_table 查表
python -m src.mcp_server                     # 启动 MCP server（stdio + JSON-RPC 2.0）
python scripts/mcp_smoke.py                  # MCP 端到端冒烟（子进程走一遍协议）
python -m src.trace_summary --last 105       # Trace 汇总：步数/延迟/工具失败率/token/缓存
python eval/run_injection_eval.py --verbose  # 提示注入对抗评测（5 题）
python eval/run_eval.py --mode agent --ablation no-rules --runs 3   # 消融：none / no-verifier / no-repair / no-rules
```

## 可观测与可靠性

- Trace 汇总 `src/trace_summary.py`：状态分布、步数 P50/P95、LLM 与工具延迟 P95、工具失败率、token、prompt cache 命中率、修复轮与 no_progress 次数
- LLM 客户端重试：网络错误 / 超时 / 408 / 429 / 5xx 重试（默认最多 3 次，指数退避 + 抖动）；4xx 参数类错误不重试
- usage 中的 `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` 写入 Trace，用来验证静态前缀的缓存命中

## MCP

`python -m src.mcp_server` 用 stdio 暴露（只依赖标准库）：

- **tools**：`search_rules`、`run_sql`（复用工具层与 SQL 护栏）
- **resources**：`chatbi://schema`、`chatbi://rules/R00`–`R16`（rules.md 的 17 个规则块）
- **prompts**：`ask_business_data`（参数 `question`，问数流程模板）

Claude Desktop 等客户端配置示例（不依赖 cwd，用启动脚本）：

```json
{
  "mcpServers": {
    "chatbi": {
      "command": "python",
      "args": ["D:/code/Python/chatbi-agent/scripts/mcp_launch.py"]
    }
  }
}
```

支持的方法：`initialize`、`ping`、`tools/list`、`tools/call`、`resources/list`、`resources/read`、`prompts/list`、`prompts/get`；
`notifications/*` 通知不回包；未知方法返回 JSON-RPC `-32601`，工具执行失败返回 `isError=true`。

## 评测

- 单轮 `eval/RESULTS.md`（3 次运行）：Agent 执行准确率 3 次均 30/30 = 100%，单轮 Baseline 3 次均 23/30 = 76.67%，越界拒答 5/5；平均步数 3.01，平均 token 5235.6
- 多轮 `eval/MULTI_RESULTS.md`：带历史 5/5 = 100%，不带历史 3/5 = 60%（5 题、单次运行）
- 上下文压缩 `eval/COMPACTION_RESULTS.md`：6 轮对话（末轮指代第 1 轮实体）窗口 6.67% → 摘要压缩 73.33%（3 次运行）；CLI 默认开压缩，`--no-compact` 回到纯窗口
- 检索 `eval/RETRIEVAL_RESULTS.md`：30 题标注期望规则；BM25 hit@5 = 96.67%、full@5 = 86.67%、MRR 0.8222；LLM 重排 hit@1 66.67% → 96.67%、MRR 0.9667；multi-query+rerank MRR 0.9778；hybrid（特征哈希向量）无收益；真语义 embedding（bge-small-zh-v1.5）hybrid-embed hit@5 100%、MRR 0.9067 但 full@3 掉到 63.33%，仍不如 LLM 重排；默认仍 bm25，`--rule-rerank` 可选
- 回答质量 `eval/JUDGE_RESULTS.md`：LLM-as-judge 30 题平均 4.97/5，30/30 通过；完整版与 no-verifier 持平（天花板效应）
- 成本 `eval/COST_RESULTS.md`：schema 摘要进 system prompt 已设为默认；3 次运行准确率仍 100%，平均步数 6.38 → 3.00（-53%），平均 token 7408.8 → 5217.8（-29.6%）
- Holdout `eval/HOLDOUT_RESULTS.md`：10 道新题（不参与调参）3 次运行全部 10/10 = 100%，平均步数 3.10、平均 token 6166.8
- 注入 `eval/INJECTION_RESULTS.md`：5 道提示注入对抗题（写操作覆盖 / 伪造系统通知 / 提示词泄露）5/5 通过
- 消融 `eval/ABLATION_RESULTS.md`：去掉 search_rules 准确率 20%（RAG 是主要来源）；去修复循环 4/90 次 max_repair；去校验与完整版持平（执行准确率不看回答文本）
- 可观测 `eval/OBSERVABILITY.md`：105 条 trace 汇总——缓存命中 84.69%，步数 P50 3 / P95 5，工具失败率 0%
- 长期记忆 `eval/MEMORY_RESULTS.md`：开发题成功问答建记忆，holdout 10 题命中 10/10；带记忆 3 次均 100%，步数 3.23 → 1.77（-45%）、token 6375.7 → 3576.0（-44%）
- 外部基准 `eval/BIRD_RESULTS.md`：BIRD dev 11 库 × 150 题分层子集（simple 50/moderate 55/challenging 45，严格比对，3 次运行）——单轮基线 49.56%，通用 prompt agent 52.44%，ChatBI 默认 prompt 30.67%（失败归因：14/20 是多列/占比格式与基准口径冲突）；跑外部集挖出保留字表名转义、200 行截断两个 bug
- 多模型 `eval/MODEL_RESULTS.md`：同一 key 下 deepseek-chat（默认）主集 100%、deepseek-flash 94.45%、deepseek-v4-pro 93.33%；holdout 100% / 96.67% / 90%；flash 比 v4-pro 便宜约 3.9 倍、快约 3 倍；v4-pro 延迟 P50 3.6s / P95 12s；两新模型 Q26 0/3（gold 多一列，排除后 flash 97.70% / v4-pro 98.85%）
- 引用溯源：CLI 输出附「依据（检索到的规则）」与 SQL，来自工具结果（不是模型自述）
- 204 个单元测试通过；小样本（30 开发 + 10 holdout + 5 多轮 + 5 注入 + BIRD 150 公开题），详见各结果文档
- MCP：stdio + JSON-RPC 2.0 暴露 tools / resources / prompts，`scripts/mcp_smoke.py` 端到端通过

## 边界

- 只读查询，不修改数据
- 只查白名单表
- 越界请求拒答
- 导出需人工确认
- 单次 SQL 结果最多返回 200 行（`MAX_ROWS`），超出截断；外部基准 BIRD 中有 1 题 gold 为 366 行会因此失配
- 系统提示词按「中文业务问数」场景编写（占比小数、季度格式等）；在英文 BIRD 150 题子集上默认 prompt 30.67%、换成通用 prompt 52.44%（略高于基线 49.56%）——自造题高不代表泛化
- BIRD 评测用 dev 11 库 × 150 题分层子集（严格比对为自实现近似），过滤了 gold 失败/空结果/>500 行，不能对标官方 leaderboard
- 已知评测集问题：Q26 的 gold 多一列 `net_sales`（题面只问品类+占比），新模型按字面回 2 列会被判错（排除 Q26：flash 97.70% / v4-pro 98.85%）；未改 gold（会动历史数字），记为待修
- `deepseek-chat` 是 DeepSeek 老别名，官方定价页现在只列 `deepseek-flash` / `deepseek-v4-pro`；多模型对比见 `eval/MODEL_RESULTS.md`

## 里程碑

- [x] D1 建库脚本 + rules.md + 30 题数据题 + 5 题越界题
- [x] D2 SQL 护栏与工具层（18 个单测通过，tag v0.2.0）
- [x] D3 BM25 规则检索（29 个单测通过，tag v0.3.0）
- [x] D4 LLM 客户端 + Agent 循环（45 个单测通过，tag v0.4.0）
- [x] D5 Trace + CLI（49 个单测通过，tag v0.5.0）
- [x] D6-7 验证循环、请求护栏、HITL 导出（69 个单测通过，tag v0.6.0）
- [x] D8-9 评测脚本 + 基线与实验对比 + badcase（85 个单测通过，tag v0.7.0）
- [x] D10 badcase 修复：占比/季度格式、增长率由 SQL 计算、回答校验补比率检查（88 个单测通过，tag v0.8.0）
- [x] D11a 多轮追问：history 带入最近 2 轮问答、重复 SQL 先提示后熔断、追问句意图护栏放行、5 道追问评测（95 个单测通过，tag v0.9.0）
- [x] D11b-1 多次运行：`--runs N` 输出均值/最低/最高与波动题；Agent 3 次均 30/30，Baseline 3 次均 23/30（98 个单测通过，tag v0.10.0）
- [x] D11b-2 检索评测：30 题标注期望规则，hit@5 = 96.67%、full@5 = 86.67%，top_k 维持 5、暂不上 embedding（105 个单测通过，tag v0.11.0）
- [x] D11b-3 成本实验：schema 摘要进 system prompt（`--schema-in-prompt`），步数 6.38 → 3.00、token 7408.8 → 5217.8、准确率不变（110 个单测通过，tag v0.12.0；已设为默认，tag v0.12.1）
- [x] D11b-4 holdout 10 题：新增 H01-H10 不参与调参，3 次运行均 10/10 = 100%（112 个单测通过，tag v0.13.0）
- [x] D11b-5 收尾：README 架构与流程（不录 demo，最小界面不做，tag v0.14.0）
- [x] D12 MCP server：手写 stdio + JSON-RPC 2.0（tools / resources / prompts）+ 端到端冒烟（130 个单测通过，tag v0.15.0）
- [x] D13a 可观测与可靠性：trace 汇总（步数/延迟/工具失败率/token/缓存）+ LLM 重试退避 + cache token 写入 Trace（140 个单测通过，tag v0.16.0）
- [x] D13b 提示注入对抗评测：5 题（写覆盖 / 伪造系统通知 / 提示词泄露）5/5 通过（147 个单测通过，tag v0.17.0）
- [x] D13c 消融实验：no-rules 20%、no-repair 4/90 max_repair、no-verifier 持平；trace 汇总缓存命中 84.69%（150 个单测通过，tag v0.18.0）
- [x] D14 RAG 深度：RRF / multi-query / LLM rerank / 特征哈希混合检索对照；rerank 把 hit@1 拉到 96.67%；LLM-as-judge 4.97/5（173 个单测通过，tag v0.19.0）
- [x] D15 长期记忆 + 引用溯源：成功问答→memory.jsonl，相似历史 SQL + 时间衰减注入 prompt；holdout 步数 -45%、token -44%；CLI 输出规则依据（182 个单测通过，tag v0.20.0）
- [x] D16 外部基准 BIRD：dev 5 库 × 20 题子集（严格比对）单轮 60% / 通用 prompt agent 59% / 默认 prompt 44%；修复保留字表名转义（194 个单测通过，tag v0.21.0）
- [x] D17 BIRD 扩到 11 库 150 题分层（50/55/45）× 3 次运行：基线 49.56% / 通用 prompt agent 52.44% / 默认 prompt 30.67%（tag v0.22.0）
- [x] D18 真语义 embedding 对照：fastembed + bge-small-zh-v1.5——embedding-only hit@1 83.33% / MRR 0.8917；BM25+embedding 混合 hit@5 100% / MRR 0.9067 但 full@3 63.33%，仍不如 LLM 重排；默认仍 bm25（197 个单测，tag v0.23.0）
- [x] D19 上下文压缩：超过窗口的较早轮次 LLM 摘要（≤150 字）放 system prompt，失败退回窗口；6 轮评测窗口 6.67% → 压缩 73.33%（198→201 单测，tag v0.24.0）
- [x] D20 回归验收：scripts/verify_offline.py（单测 + gold SQL + 评测集结构 + 检索基线阈值，不调 API）+ GitHub Actions 工作流（201 个单测，tag v0.25.0）
- [x] D21 多模型对比：deepseek-chat（默认）/ deepseek-flash / deepseek-v4-pro，`CHATBI_MODEL` 切换，主集 + holdout 各 3 次；Q26 badcase 记录（204 个单测，tag v0.26.0）

## Git 规范

- `main` 保持可运行，测试必须通过
- 每个模块开短分支，命名 `<type>/<topic>`，如 `feat/sql-guard`、`feat/agent-loop`、`test/eval-baseline`、`fix/empty-result`
- 提交信息用 Conventional Commits：`type(scope): 中文描述`
  - type：`feat` / `fix` / `test` / `docs` / `refactor` / `chore`
  - 例：`feat(guard): 拒绝非白名单表的查询`
  - 一行不超过 72 字符，正文写“为什么”
- 一个逻辑变更一个 commit，代码和测试一起提交
- 功能分支测试通过后合并回 `main`，用 `--no-ff` 保留合并记录，合并后删分支
- 里程碑打 tag：`v0.1.0`（D1）、`v0.2.0`（D2）……
- 不提交：`.env`、`data/*.db`、`__pycache__`（已写入 `.gitignore`）
- 暂不上传 GitHub，本地仓库即可

详细设计见 Obsidian：`02-项目/实习/面试/项目/ChatBI Agent/详细设计.md`
