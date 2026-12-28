from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = ROOT / "data" / "chatbi.db"
RULES_PATH = ROOT / "data" / "rules.md"
TRACE_DIR = ROOT / "traces"

ALLOWED_TABLES = ("regions", "customers", "products", "orders", "order_items")
MAX_ROWS = 200
QUERY_TIMEOUT_S = 2.0
RULES_TOP_K = 5
HISTORY_MAX_TURNS = 2
HISTORY_MAX_ANSWER_CHARS = 1200
MEMORY_PATH = ROOT / "data" / "memory.jsonl"
MEMORY_TOP_K = 2
MEMORY_MAX_ENTRIES = 200
MEMORY_HALF_LIFE_DAYS = 30.0
