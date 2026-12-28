import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 默认是示例库；跑外部基准（如 BIRD）时用环境变量在进程启动前切换
DB_PATH = Path(os.environ.get("CHATBI_DB_PATH") or (ROOT / "data" / "chatbi.db"))
RULES_PATH = ROOT / "data" / "rules.md"
TRACE_DIR = ROOT / "traces"

DEFAULT_TABLES = ("regions", "customers", "products", "orders", "order_items")
_env_tables = [name.strip() for name in os.environ.get("CHATBI_ALLOWED_TABLES", "").split(",") if name.strip()]
ALLOWED_TABLES = tuple(_env_tables) if _env_tables else DEFAULT_TABLES
MAX_ROWS = 200
QUERY_TIMEOUT_S = 2.0
RULES_TOP_K = 5
HISTORY_MAX_TURNS = 2
HISTORY_MAX_ANSWER_CHARS = 1200
MEMORY_PATH = ROOT / "data" / "memory.jsonl"
MEMORY_TOP_K = 2
MEMORY_MAX_ENTRIES = 200
MEMORY_HALF_LIFE_DAYS = 30.0
