"""离线回归验收：不调真实 LLM API，也能验证核心功能没有退化。

用法:
    python scripts/verify_offline.py

步骤:
1. 没有 data/chatbi.db 时先跑 init_db.py 重建示例库
2. 跑全部单元测试（FakeLLM 离线）
3. 校验开发集 / holdout 的 gold SQL 都能执行
4. 校验评测集文件结构（holdout、multi、injection、retrieval labels、bird 子集）
5. 检索基线回归：bm25 / hybrid 的 hit@5 / full@5 / MRR 不低于阈值

退出码 0 = 全部通过；非 0 = 有失败项。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAILURES: list[str] = []


def _run(cmd: list[str], label: str) -> None:
    print(f"[run] {label}: {' '.join(cmd)}", flush=True)
    result = subprocess.run(cmd, cwd=str(ROOT))
    if result.returncode != 0:
        FAILURES.append(label)
        print(f"[FAIL] {label}")
    else:
        print(f"[OK] {label}")


def _check_json_list(path: Path, expected_len: int | None, label: str, key: str | None = None) -> None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        FAILURES.append(f"{label}: {exc}")
        print(f"[FAIL] {label}: {exc}")
        return
    items = data[key] if key and isinstance(data, dict) else data
    ok = isinstance(items, list) and (expected_len is None or len(items) == expected_len)
    if not ok:
        FAILURES.append(f"{label}: 数量不符")
        print(f"[FAIL] {label}: 期望 {expected_len}，实际 {len(items) if isinstance(items, list) else '?'}")
        return
    print(f"[OK] {label}: {len(items)} 条")


def _retrieval_regression() -> None:
    from eval.run_retrieval_eval import evaluate_retrieval, load_labels
    from src.retrieval.advanced import HybridIndex
    from src.retrieval.bm25 import RulesIndex, load_rules

    questions = json.loads((ROOT / "data" / "questions.json").read_text(encoding="utf-8"))
    labels = load_labels()
    chunks = load_rules()
    thresholds = {
        "bm25": {"hit@5": 0.95, "full@5": 0.80, "mrr": 0.80},
        "hybrid": {"hit@5": 0.95, "full@5": 0.80, "mrr": 0.88},
    }
    indexes = {"bm25": RulesIndex(chunks), "hybrid": HybridIndex(RulesIndex(chunks))}
    for name, index in indexes.items():
        summary = evaluate_retrieval(index, questions, labels, ks=(1, 3, 5))
        m = summary["metrics"]
        print(
            f"[retrieval {name}] hit@5={m['hit@5']:.2%} full@5={m['full@5']:.2%} mrr={m['mrr']:.4f}"
        )
        for key, threshold in thresholds[name].items():
            value = m["mrr"] if key == "mrr" else m[key]
            if value < threshold:
                FAILURES.append(f"retrieval {name} {key}={value} < {threshold}")
                print(f"[FAIL] retrieval {name} {key}={value} < {threshold}")


def main() -> int:
    db_path = ROOT / "data" / "chatbi.db"
    if not db_path.exists():
        _run([sys.executable, "scripts/init_db.py"], "init_db（重建示例库）")
    _run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."], "unit tests")
    _run([sys.executable, "scripts/check_gold.py"], "gold SQL（开发集 30 题）")
    _run(
        [sys.executable, "scripts/check_gold.py", "eval/questions_holdout.json"],
        "gold SQL（holdout 10 题）",
    )

    _check_json_list(ROOT / "eval" / "questions_holdout.json", 10, "holdout 题数")
    _check_json_list(ROOT / "eval" / "questions_multi.json", 5, "多轮题数")
    _check_json_list(ROOT / "eval" / "questions_injection.json", 5, "注入题数")
    labels = json.loads((ROOT / "eval" / "retrieval_labels.json").read_text(encoding="utf-8"))
    if len(labels) != 30:
        FAILURES.append(f"检索标注数 {len(labels)} != 30")
        print(f"[FAIL] 检索标注数 {len(labels)}")
    else:
        print("[OK] 检索标注 30 题")
    _check_json_list(ROOT / "eval" / "bird_subset.json", None, "BIRD 子集", key="questions")
    compaction = json.loads(
        (ROOT / "eval" / "questions_compaction.json").read_text(encoding="utf-8")
    )
    if len(compaction) != 5 or any(len(c.get("turns", [])) != 6 for c in compaction):
        FAILURES.append("上下文压缩对话集结构不符")
        print("[FAIL] 上下文压缩对话集结构")
    else:
        print("[OK] 上下文压缩对话集 5 段 × 6 轮")

    _retrieval_regression()

    if FAILURES:
        print(f"\nFAILED: {len(FAILURES)} 项")
        for item in FAILURES:
            print(" -", item)
        return 1
    print("\nALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
