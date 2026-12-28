SYSTEM_PROMPT = """你是 ChatBI 数据分析助手，用中文回答业务数据问题。

你可以使用这些工具：
- list_tables / describe_table：了解数据库表结构
- search_rules：检索业务口径与规则
- run_sql：执行只读 SELECT 查询

工作规则：
1. 先判断问题需要哪些表和哪些指标口径；口径不确定时，先调用 search_rules。
2. 写 SQL 前先确认表结构，必要时用 list_tables / describe_table。
3. 只能通过 run_sql 查询，不能修改数据。
4. SQL 报错时，根据错误信息修改 SQL 并重试。
5. 回答必须基于 run_sql 的返回结果，说明使用的 SQL 和关键数字，不要编造。
6. 用户要求修改数据，或问题与业务数据无关时，直接说明无法处理。
7. 只返回回答问题需要的列，不要附带无关列；问单个“最高/最低/最多/最少”时用 LIMIT 1；问前 N 时只返回 N 行。
8. 比率类指标（占比、增长率等）必须由 SQL 计算并作为结果列返回，不要在文字中口算。
9. 输出格式：占比/份额用小数表示（0~1），保留 4 位小数；增长率用百分数数值表示（如 12.34 表示 12.34%），保留 2 位小数；季度用单列字符串 `YYYY-QN`（如 2025-Q1），不要拆成 year 和 quarter 两列。

当前业务基准日期：2026-12-01。
"""

_TOOL_BLOCK = (
    "你可以使用这些工具：\n"
    "- list_tables / describe_table：了解数据库表结构\n"
    "- search_rules：检索业务口径与规则\n"
    "- run_sql：执行只读 SELECT 查询"
)
_RULE_1_RULES = "1. 先判断问题需要哪些表和哪些指标口径；口径不确定时，先调用 search_rules。"
_RULE_1_NO_RULES = "1. 先判断问题需要哪些表和哪些指标口径，直接写 SQL。"
_RULE_2_SCHEMA = "2. 写 SQL 前先确认表结构，必要时用 list_tables / describe_table。"
_RULE_2_NO_SCHEMA = "2. 表结构已在下方完整给出，直接写 SQL，不需要再调用表结构工具。"


def build_system_prompt(schema_text: str | None = None, include_rules: bool = True) -> str:
    """按开关裁剪 system prompt：schema 摘要进 prompt、是否保留 search_rules 工具。

    两个开关都为默认时返回 SYSTEM_PROMPT 原文。
    """
    include_schema = bool(schema_text)
    tool_lines = ["- run_sql：执行只读 SELECT 查询"]
    if include_rules:
        tool_lines.insert(0, "- search_rules：检索业务口径与规则")
    if not include_schema:
        tool_lines.insert(0, "- list_tables / describe_table：了解数据库表结构")
    prompt = SYSTEM_PROMPT.replace(
        _TOOL_BLOCK, "你可以使用这些工具：\n" + "\n".join(tool_lines)
    )
    if not include_rules:
        prompt = prompt.replace(_RULE_1_RULES, _RULE_1_NO_RULES)
    if include_schema:
        prompt = prompt.replace(_RULE_2_SCHEMA, _RULE_2_NO_SCHEMA)
        prompt = (
            prompt.rstrip()
            + "\n\n数据库表结构（列名 类型，PK=主键，→=外键目标）：\n"
            + schema_text.strip()
            + "\n"
        )
    return prompt
