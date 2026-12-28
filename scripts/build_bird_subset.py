"""从 BIRD dev 集里抽一个可复现的评测子集。

用法:
    python scripts/build_bird_subset.py
    python scripts/build_bird_subset.py --per-db 20 --seed 42

输出: eval/bird_subset.json（含 id、db_id、question、evidence、gold_sql、difficulty）
"""
from __future__ import annotations

import argparse
import json
import random
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DEV_DIR = ROOT / "data" / "bird" / "extract" / "dev_20240627"
DEFAULT_DBS_DIR = ROOT / "data" / "bird" / "extract" / "dev_databases" / "dev_databases"
OUTPUT = ROOT / "eval" / "bird_subset.json"
DEFAULT_DBS = [
    "toxicology",
    "debit_card_specializing",
    "superhero",
    "student_club",
    "financial",
]


def _gold_rows(db_path: Path, sql: str) -> list | None:
    conn = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
    try:
        rows = conn.execute(sql).fetchmany(501)
        return [list(row) for row in rows]
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="构建 BIRD dev 子集")
    parser.add_argument("--dev-dir", default=str(DEFAULT_DEV_DIR))
    parser.add_argument("--dbs-dir", default=str(DEFAULT_DBS_DIR))
    parser.add_argument("--dbs", default=",".join(DEFAULT_DBS))
    parser.add_argument("--per-db", type=int, default=20)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", default=str(OUTPUT))
    args = parser.parse_args()

    dev_dir = Path(args.dev_dir)
    dbs_dir = Path(args.dbs_dir)
    dev = json.loads((dev_dir / "dev.json").read_text(encoding="utf-8"))
    by_db: dict[str, list[dict]] = {}
    for item in dev:
        by_db.setdefault(item["db_id"], []).append(item)

    rng = random.Random(args.seed)
    chosen: list[dict] = []
    for db_id in [x.strip() for x in args.dbs.split(",") if x.strip()]:
        db_path = dbs_dir / db_id / f"{db_id}.sqlite"
        if not db_path.exists():
            print(f"跳过 {db_id}：找不到 {db_path}")
            continue
        candidates = []
        for item in by_db.get(db_id, []):
            gold = _gold_rows(db_path, item["SQL"])
            if gold is None or len(gold) == 0 or len(gold) > 500:
                continue
            candidates.append({**item, "_gold_rows": len(gold)})
        rng.shuffle(candidates)
        picked = candidates[: args.per_db]
        print(f"{db_id}: 候选 {len(candidates)}，抽取 {len(picked)}")
        chosen.extend(picked)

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
        "dbs": [x.strip() for x in args.dbs.split(",") if x.strip()],
        "questions": questions,
    }
    out = Path(args.out)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"写入 {out}：{len(questions)} 题，{len(set(q['db_id'] for q in questions))} 个库")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
