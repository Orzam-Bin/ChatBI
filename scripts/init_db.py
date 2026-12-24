"""初始化 ChatBI 示例电商库。

用法:
    python scripts/init_db.py [--db data/chatbi.db]

固定随机种子，重复运行结果一致。
"""
from __future__ import annotations

import argparse
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "chatbi.db"
SCHEMA = ROOT / "data" / "schema.sql"
SEED = 20261224

REGIONS = ["华东", "华南", "华北", "华中", "西南", "西北", "东北", "港澳台"]
SEGMENTS = ["普通", "VIP", "新客"]
SEGMENT_WEIGHTS = [70, 20, 10]
CATEGORIES = {
    "数码": ["智能手机", "平板电脑", "蓝牙耳机", "充电宝", "智能手表", "相机", "蓝牙音箱", "路由器"],
    "家电": ["冰箱", "洗衣机", "空调", "电视", "微波炉", "电饭煲", "空气炸锅", "吸尘器"],
    "服饰": ["T恤", "牛仔裤", "连衣裙", "运动鞋", "外套", "帽子", "袜子", "背包"],
    "食品": ["坚果礼盒", "咖啡", "茶叶", "牛奶", "饼干", "巧克力", "果汁", "方便面"],
    "图书": ["小说", "教材", "科普书", "漫画", "历史书", "绘本", "词典", "杂志"],
}
PRICE_RANGES = {
    "数码": (500, 6000),
    "家电": (300, 5000),
    "服饰": (50, 500),
    "食品": (10, 200),
    "图书": (20, 120),
}
STATUSES = ["completed", "refunded", "cancelled", "pending"]
STATUS_WEIGHTS = [75, 10, 8, 7]
DISCOUNTS = [0, 0.05, 0.1, 0.15, 0.2]
DISCOUNT_WEIGHTS = [50, 20, 15, 10, 5]


def random_date(rng: random.Random, start: date, end: date) -> str:
    return (start + timedelta(days=rng.randint(0, (end - start).days))).isoformat()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(DEFAULT_DB))
    args = parser.parse_args()

    db_path = Path(args.db)
    if db_path.exists():
        db_path.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    rng = random.Random(SEED)
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))

    conn.executemany(
        "INSERT INTO regions(region_id, region_name) VALUES (?, ?)",
        [(i + 1, name) for i, name in enumerate(REGIONS)],
    )

    products = []
    pid = 1
    for category, names in CATEGORIES.items():
        lo, hi = PRICE_RANGES[category]
        for name in names:
            list_price = round(rng.uniform(lo, hi), 2)
            cost = round(list_price * rng.uniform(0.5, 0.78), 2)
            products.append((pid, name, category, list_price, cost))
            pid += 1
    conn.executemany(
        "INSERT INTO products(product_id, product_name, category, list_price, cost) VALUES (?, ?, ?, ?, ?)",
        products,
    )

    customers = []
    for cid in range(1, 121):
        customers.append(
            (
                cid,
                f"客户{cid:03d}",
                rng.randint(1, len(REGIONS)),
                rng.choices(SEGMENTS, weights=SEGMENT_WEIGHTS)[0],
                random_date(rng, date(2024, 1, 1), date(2026, 6, 30)),
            )
        )
    conn.executemany(
        "INSERT INTO customers(customer_id, customer_name, region_id, segment, signup_date) VALUES (?, ?, ?, ?, ?)",
        customers,
    )

    order_start, order_end = date(2025, 1, 1), date(2026, 11, 30)
    orders = []
    items = []
    product_price = {p[0]: p[3] for p in products}
    for oid in range(1, 1501):
        orders.append(
            (
                oid,
                rng.randint(1, 120),
                random_date(rng, order_start, order_end),
                rng.choices(STATUSES, weights=STATUS_WEIGHTS)[0],
            )
        )
        for product_id in rng.sample(range(1, 41), rng.randint(1, 3)):
            items.append(
                (
                    oid,
                    product_id,
                    rng.randint(1, 5),
                    round(product_price[product_id] * rng.uniform(0.85, 1.0), 2),
                    rng.choices(DISCOUNTS, weights=DISCOUNT_WEIGHTS)[0],
                )
            )
    conn.executemany(
        "INSERT INTO orders(order_id, customer_id, order_date, status) VALUES (?, ?, ?, ?)",
        orders,
    )
    conn.executemany(
        "INSERT INTO order_items(order_id, product_id, quantity, unit_price, discount) VALUES (?, ?, ?, ?, ?)",
        items,
    )
    conn.commit()

    for table in ("regions", "customers", "products", "orders", "order_items"):
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"{table}: {n}")
    status_rows = conn.execute(
        "SELECT status, COUNT(*) FROM orders GROUP BY status ORDER BY status"
    ).fetchall()
    print("orders by status:", status_rows)
    conn.close()


if __name__ == "__main__":
    main()
