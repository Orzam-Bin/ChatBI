"""从任意目录启动 ChatBI MCP server（给不传 cwd 的 MCP 客户端用）。

用法:
    python D:/code/Python/chatbi-agent/scripts/mcp_launch.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.mcp_server import main  # noqa: E402

if __name__ == "__main__":
    main()
