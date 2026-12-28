"""从 BIRD dev 集里抽一个可复现的分层评测子集。

用法:
    python scripts/build_bird_subset.py                         # 默认：11 库，按难度配额 50/55/45 = 150 题
    python scripts/build_bird_subset.py --quota simple=30,moderate=30,challenging=20 --seed 7

规则:
- 过滤 gold SQL 执行失败、结果为空、结果超过 500 行的题
- 每个难度从各库轮流抽（打散到 11 个库），库内顺序用固定种子打乱
- 输出 eval/bird_subset.json（含 id、db_id、question、evidence、gold_sql、difficulty）
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEV_DIR = ROOT / "data" / "bird" / "extract" / "dev_20240627"
DEFAULT_DBS_DIR = ROOT / "data" / "bird" / "extract" / "dev_databases" / "dev_databases"
OUTPUT = ROOT / "eval" / "bird_subset.json"
DEFAULT_QUOTA = "simple=50,moderate=55,challenging=45"


def _gold_rows(db_path: Path, sql: str, timeout_s: float = 3.0) -> list | None:
    conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    deadline = time.monotonic() + timeout_s

    def _progress() -> int:
        return 1 if time.monotonic() > deadline else 0

    try:
        conn.set_progress_handler(_progress, 10000)
        rows = conn.execute(sql).fetchmany(501)
        return [list(row) for row in rows]
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _parse_quota(text: str) -> dict[str, int]:
    quota: dict[str, int] = {}
    for part in text.split(","):
        if not part.strip():
            continue
        key, value = part.split("=", 1)
        quota[key.strip()] = int(value)
    return quota


def _all_dbs(dbs_dir: Path) -> list[str]:
    return sorted(p.name for p in dbs_dir.iterdir() if p.is_dir() and (p / f"{p.name}.sqlite").exists())


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 BIRD dev 分层子集")
    parser.add_argument("--dev-dir", default=str(DEFAULT_DEV_DIR))
    parser.add_argument("--dbs-dir", default=str(DEFAULT_DBS_DIR))
    parser.add_argument("--dbs", default="all", help="all 或逗号分隔的 db_id")
    parser.add_argument("--quota", default=DEFAULT_QUOTA, help="按难度配额，如 simple=50,moderate=55,challenging=45")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", default=str(OUTPUT))
    args = parser.parse_args()

    dev_dir = Path(args.dev_dir)
    dbs_dir = Path(args.dbs_dir)
    dev = json.loads((dev_dir / "dev.json").read_text(encoding="utf-8"))
    db_ids = _all_dbs(dbs_dir) if args.dbs == "all" else [x.strip() for x in args.dbs.split(",") if x.strip()]
    quota = _parse_quota(args.quota)
    rng = random.Random(args.seed)

    # 过滤出 gold 可执行、非空、<=500 行的题，按难度 -> 库 分组
    pools: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for item in dev:
        db_id = item["db_id"]
        if db_id not in db_ids:
            continue
        difficulty = item.get("difficulty") or "unknown"
        if difficulty not in quota:
            continue
        db_path = dbs_dir / db_id / f"{db_id}.sqlite"
        gold = _gold_rows(db_path, item["SQL"])
        if gold is None or len(gold) == 0 or len(gold) > 500:
            continue
        pools[difficulty][db_id].append(item)

    chosen: list[dict] = []
    for difficulty, target in quota.items():
        by_db = pools.get(difficulty, {})
        for db_id in by_db:
            rng.shuffle(by_db[db_id])
        order = [db_id for db_id in db_ids if db_id in by_db]
        picked: list[dict] = []
        while len(picked) < target and order:
            progressed = False
            for db_id in list(order):
                queue = by_db[db_id]
                if not queue:
                    order.remove(db_id)
                    continue
                picked.append(queue.pop(0))
                progressed = True
                if len(picked) >= target:
                    break
            if not progressed:
                break
        print(f"{difficulty}: 目标 {target}，实际 {len(picked)}（池子 {sum(len(v) for v in by_db.values())}）")
        chosen.extend(picked)

    rng.shuffle(chosen)
    questions = []
    for i, item in enumerate(chosen, start=1):
        questions.append(
            {
                "id": f"B{i:03d}",
                "db_id": item["db_id"],
                "question": item["question"],
                "evidence": item.get("evidence") or "",
                "gold_sql": item["SQL"],
                "difficulty": item.get("difficulty"),
            }
        )
    payload = {
        "source": "BIRD dev (2024-06-27 release), https://bird-bench.github.io/, CC BY-SA 4.0",
        "seed": args.seed,
        "dbs": sorted({q["db_id"] for q in questions}),
        "quota": quota,
        "questions": questions,
    }
    out = Path(args.out)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    difficulty_count: dict[str, int] = defaultdict(int)
    for q in questions:
        difficulty_count[q["difficulty"]] += 1
    print(f"写入 {out}：{len(questions)} 题，{len(payload['dbs'])} 个库，难度 {dict(difficulty_count)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
