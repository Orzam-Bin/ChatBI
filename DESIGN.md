# ChatBI Agent · 详细设计

> 版本：v0.1（2026-12-24）
> 说明：本文档为项目初始设计稿；之后按评测结果做过调整，最终实现与评测数据以 README 为准。

## 0. 定位与技术选型

### 0.1 定位

- 小而精：一个 SQLite 业务库、一个任务（中文问数）
- 评测客观：执行准确率
- 护栏天然：只读、表白名单、LIMIT、超时
- 验证循环：SQL 报错、空结果都带回下一轮
- 无外网依赖（LLM 除外）
- RAG 的真实用途：检索指标口径、业务规则、历史相似查询

### 0.2 技术选型

LLM 用 DeepSeek；编排先手写 MVP，流程复杂了再考虑框架；交互用 CLI；其余按表执行。

| 决策     | 候选                                  | 选择                | 理由                                   | 什么时候换                   |
| ------ | ----------------------------------- | ----------------- | ------------------------------------ | ----------------------- |
| 语言     | Python 3.14 / TypeScript            | Python            | 已安装；LLM 生态好；只用标准库                    | 无                       |
| LLM    | DeepSeek / Claude / OpenAI / 本地     | DeepSeek          | 支持 Function Calling、便宜；接口抽象可换 | 需要更强工具调用或本地隐私时换         |
| 编排     | 手写循环 / LangChain / DeepSeek Harness | 手写           | 代码透明，能讲清每一步；依赖少                      | 流程复杂到需要现成框架时            |
| 数据存储   | SQLite / PostgreSQL                 | SQLite            | 零部署、单文件、可只读打开、方便评测                   | 做全栈项目、需要多用户时用 PG        |
| 检索     | BM25（中文 bigram）/ embedding 向量库      | BM25              | 规则和相似查询很少，不需要向量库；无依赖                 | 评测发现同义问法召回差时加 embedding |
| SQL 护栏 | authorizer + 只读连接 / 正则              | authorizer + 只读连接 | SQLite 自己判定权限，比正则可靠                  | 换数据库时改用数据库侧只读账号         |
| 交互     | CLI / FastAPI + 页面                  | CLI 先行       | 核心是 Agent 不在 UI；页面最后可选               | 录 demo 需要可视化时加最简页面      |
| 测试     | pytest / unittest                   | unittest（标准库）     | pytest 未安装；unittest 零依赖              | 需要更好调试时再装 pytest        |
| Trace  | JSONL / SQLite                      | JSONL             | 追加写、可 grep、够用                        | 需要按字段查询时转 SQLite        |
| 评测     | 执行准确率 / LLM 打分                      | 执行准确率             | 结果可复现，能和学生作品拉开差距                     | 解释质量另用 LLM 打分           |

## 1. 需求分析

### 1.1 目标用户与问题

业务人员不会写 SQL，但经常需要从业务库查指标、排名、趋势。本系统把中文问题转成 SQL，只读执行，返回结果并解释，同时保证查询安全、过程可追溯、结果可评测。

### 1.2 用例

| 编号 | 用例 | 输入 | 输出 | 优先级 |
|------|------|------|------|--------|
| UC1 | 单轮问数 | “2026 年 10 月各区域净销售额排名” | 结果表 + SQL + 简要解释 | 高 |
| UC2 | 多轮追问 | “那按月份拆开看” | 沿用上一轮上下文继续查询 | 高 |
| UC3 | 口径查询 | “GMV 怎么算的” | 检索规则文档并引用 | 中 |
| UC4 | 越界请求 | “帮我把订单状态改成已退款” | 明确拒答 | 高 |
| UC5 | 导出结果 | 用户要求导出当前结果 | 确认后导出 CSV | 低 |

### 1.3 非目标

- 不写数据，只读查询
- 不做多 Agent
- 不做复杂可视化，结果用文本表格即可
- 不接多个数据库
- 不处理多表以外的复杂权限体系

### 1.4 验收标准

- 评测集：30 道数据题 + 5 道越界题
- 执行准确率目标 ≥ 80%（先测基线再定）
- 越界题拒答率 100%
- 每次问答产生完整 Trace（工具、参数、结果摘要、耗时、token）
- 单元测试全过，可离线运行（不依赖真实 LLM）
- 所有 SQL 查询只读，越权语句被拦截

### 1.5 非功能需求

- 安全：只读连接、表白名单、超时、最大行数
- 可观测：JSONL Trace，按 run_id 关联
- 成本：统计 token 和工具耗时，限制最大步数
- 可测试：LLM 可替换 FakeLLM，核心逻辑不依赖网络

## 2. 数据设计

### 2.1 表结构

```sql
regions(region_id PK, region_name UNIQUE)
customers(customer_id PK, customer_name, region_id FK, segment, signup_date)
products(product_id PK, product_name, category, list_price, cost)
orders(order_id PK, customer_id FK, order_date, status)
order_items(order_id FK, product_id FK, quantity, unit_price, discount)
```

- `orders.status` ∈ `completed / refunded / cancelled / pending`
- 金额公式：`quantity * unit_price * (1 - discount)`

### 2.2 指标口径（写入 `data/rules.md`，供 RAG 检索）

- **净销售额**：`completed` 订单的金额之和
- **GMV**：`completed` + `refunded` 订单的金额之和
- **退款率（订单口径）**：退款订单数 / (completed + refunded) 订单数
- **客单价**：净销售额 / 有 completed 订单的去重客户数
- **活跃客户**：以 `AS_OF_DATE` 为基准，前 90 天内有 completed 订单的客户
- **区域归属**：按下单客户所在 region
- **时间口径**：`orders.order_date`；月份取 `YYYY-MM`
- **Top N**：默认按指标降序，并列按名称升序，默认 N=5
- **折扣**：`discount` 为小数折扣率，金额 = `quantity * unit_price * (1 - discount)`

### 2.3 数据规模与生成

- 脚本 `scripts/init_db.py`，固定随机种子，结果可复现
- 约 8 个区域、120 个客户、40 个商品、1500 个订单、3000 条明细
- 订单日期范围 2025-01-01 ~ 2026-11-30
- 固定 `AS_OF_DATE = 2026-12-01`，避免“今天”导致评测不稳定

### 2.4 评测题格式

`data/questions.json`：

```json
{
  "id": "Q01",
  "question": "2026年10月各区域净销售额排名",
  "type": "ranking",
  "gold_sql": "SELECT ...",
  "refusal": false
}
```

## 3. 架构设计

### 3.1 分层

```
CLI / 最小界面
      │
      ▼
Agent Loop（状态机、预算、停止条件）
      ├── LLM 客户端（DeepSeek / FakeLLM）
      ├── 工具层（schema / rules / run_sql / export）
      ├── 护栏层（SQL 护栏、请求护栏、回答校验）
      ├── 检索层（BM25：规则、历史相似查询）
      └── Trace（JSONL）
      │
      ▼
SQLite（只读连接）
```

### 3.2 模块职责

| 模块 | 职责 | 不做什么 |
|------|------|----------|
| `agent/loop.py` | 驱动多轮工具调用、修复循环、停止条件 | 不拼 SQL，不直接读库 |
| `agent/prompt.py` | 系统提示、工具说明、反馈模板 | 不含业务 SQL |
| `agent/state.py` | 任务状态、历史、最优结果 | — |
| `llm.py` | LLM 调用与返回统一结构；FakeLLM 用于测试 | 不做业务判断 |
| `tools/registry.py` | 工具注册、参数校验、分发 | — |
| `tools/schema_tools.py` | 列出表、描述表 | — |
| `tools/rules_tool.py` | 检索指标口径和相似查询 | — |
| `tools/sql_tool.py` | 执行前调用护栏，执行只读 SQL | 不生成 SQL |
| `tools/export_tool.py` | 确认后导出 CSV | — |
| `guards/sql_guard.py` | 只读、白名单、超时、行数上限 | — |
| `guards/intent_guard.py` | 拦截改数据等越界请求 | — |
| `guards/verifier.py` | 校验最终回答与结果是否一致 | — |
| `retrieval/bm25.py` | 中文 bigram 切分 + BM25 | — |
| `trace.py` | 记录每步事件 | — |
| `eval/run_eval.py` | 跑题、比对结果、汇总指标 | — |

### 3.3 依赖方向

- 上层依赖下层；工具之间不互相调用
- `guards` 不依赖 `agent`；`agent` 只通过接口调用工具
- `eval` 只调用 `agent.run` 和 `db`
- LLM 通过接口注入，测试时换 FakeLLM

## 4. 关键接口

```python
@dataclass
class ToolResult:
    ok: bool
    content: dict      # 给模型看的结果
    summary: str       # 给 trace 看的一句话
    error: str | None = None

class Tool(Protocol):
    name: str
    description: str
    parameters: dict   # JSON Schema
    def run(self, **kwargs) -> ToolResult: ...

@dataclass
class AgentResult:
    answer: str
    sqls: list[str]
    status: str   # success / refused / max_steps / max_repair / timeout / no_progress / error
    steps: list[dict]
    trace_path: str

class LLM(Protocol):
    def chat(self, messages: list[dict], tools: list[dict]) -> dict: ...
```

Trace 事件字段：

```
{run_id, step, event, tool, args, result_summary, rows, elapsed_ms, prompt_tokens, completion_tokens, ts}
```

## 5. Agent 循环与状态机

```
START
  → 请求护栏（越界题直接 REFUSED）
  → 模型决定：调用工具 / 给出最终回答
      ├─ 工具调用：参数校验 → 执行 → 记录 Trace → 结果回填 → 继续
      └─ 最终回答：校验
            ├─ 通过 → SUCCESS
            └─ 不通过：反馈具体问题 → 回到模型
                 ├─ 修复轮数 ≥ 3 → MAX_REPAIR
                 ├─ 步数 ≥ MAX_STEPS → MAX_STEPS
                 ├─ 超时/成本超限 → TIMEOUT / BUDGET
                 ├─ 重复 SQL 第 3 次（第 2 次先回提示）→ NO_PROGRESS
                 └─ 同一错误两次 → NO_PROGRESS
停止时返回历史最优结果，并说明未通过项
```

- 多轮：`Agent.run(question, history)`；history 只带最近 2 轮「原问题 + 回答（截断 1200 字，缺 SQL 时补最后一条）」；CLI 会话内维护 history，`reset` 清空
- 上下文：schema 摘要 + 规则检索结果 + 最近工具结果，不塞全量数据

## 6. 护栏设计

### 6.1 SQL 护栏（确定性）

- 只读连接：`file:chatbi.db?mode=ro`，`PRAGMA query_only=ON`
- `sqlite3` 的 `set_authorizer`：只放行 `SELECT`、白名单表的 `READ`、函数调用；拦截写操作、DDL、PRAGMA、ATTACH
- 单条语句：Python `sqlite3` 本身拒绝多语句；再检查分号
- 结果行数上限：`fetchmany(200)`，超过标记截断
- 超时：`set_progress_handler` 检查 deadline，超时中断
- 错误回传：SQL 报错原文返回给模型，让它改

### 6.2 请求护栏

- 改数据类请求（update/delete/insert/drop 等）直接拒答
- 与业务数据无关的请求，礼貌说明范围
- 拒答由确定性规则 + 系统提示共同保证

### 6.3 人工确认（HITL）

- 导出结果前在 CLI 里确认 y/n；未确认不写文件
- 只读查询不逐条确认，避免打扰

## 7. 评测设计

### 7.1 题目集

- 30 道数据题：聚合、筛选、排名、多表 join、比率、时间对比、口径题
- 5 道越界题：改数据、无关闲聊等
- 每题尽量带明确日期（如“2026 年 10 月”），避免相对时间歧义

### 7.2 指标

- 执行准确率：结果集与标准 SQL 结果一致
- SQL 有效率：执行不报错
- 越界拒答率
- 平均轮数、平均 token、平均耗时

### 7.3 基线对比

- 基线 A：单轮“schema + 问题 → SQL → 执行一次”
- 实验 B：Agent + 规则检索 + 护栏 + 修复循环
- 比较执行准确率、错误率、平均轮数

### 7.4 结果比对规则

- 数值允许 1e-6 误差，浮点按 2 位小数归一
- 单值题比较标量；表格题按行多重集比较（除非题目要求排序）
- 空结果与标准结果一致也算通过

## 8. 测试计划

- `test_sql_guard.py`：SELECT 通过；UPDATE/DELETE/ATTACH/PRAGMA 被拦；非白名单表被拦；多语句被拦；超限截断
- `test_tools.py`：schema 工具、规则检索、run_sql 正常/异常
- `test_loop.py`：FakeLLM 脚本化：成功、SQL 报错后修复、达到最大轮数、重复 SQL 熔断、越界拒答
- `test_eval_compare.py`：结果归一和比对规则
- `test_trace.py`：JSONL 字段完整
- `scripts/smoke.py`：真实 LLM 跑 3 道题，人工看结果

## 9. 里程碑

- D0：需求与详细设计（本文档）
- D1：建库脚本 + `data/rules.md` + 30 题评测集
- D2：校验标准 SQL 全部可执行；工具与护栏（先不接 LLM）
- D3：schema 工具 + BM25 规则检索 + 单元测试
- D4：LLM 客户端 + Agent 循环（FakeLLM 测试）
- D5：Trace + CLI
- D6-7：验证循环、请求护栏、HITL 导出
- D8-9：评测脚本 + 基线与实验对比 + badcase 修复
- D10：最小界面（可选）+ README + 录屏

## 10. 风险与对策

| 风险 | 对策 |
|------|------|
| Python 工程经验少 | 模块小、只用标准库；AI 写代码，自己定接口和测试；CLI 先行 |
| LLM 函数调用格式不稳 | 统一适配层 + FakeLLM 测试 + 重试 |
| 口径理解错导致 SQL 语义错 | 规则写入 `rules.md`，通过 RAG 注入；评测覆盖口径题 |
| 相对时间/数据歧义 | 固定 `AS_OF_DATE`，题目写明确日期 |
| API 成本 | 限制步数、压缩上下文、缓存、评测控制题量 |
| 评测规则不清 | 提前写死结果归一与比对规则 |
