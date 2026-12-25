# 业务口径与规则

> 本文件是 Agent 的规则知识库，由 `search_rules` 工具检索。
> 说明：以下口径是本示例库采用的口径，不是行业唯一标准；真实业务中由业务方确认后替换本文件即可。
> 生效日期（AS_OF_DATE）：2026-12-01

## 1. 金额

订单明细金额 = `quantity * unit_price * (1 - discount)`。`discount` 是小数折扣率（0.1 表示减 10%）。

## 2. 销售额

“销售额”默认指**净销售额**：只统计 `status = 'completed'` 的订单。

## 3. GMV

GMV = `status` 为 `completed` 或 `refunded` 的订单金额之和（成交总额，包含已退款）。

## 4. 退款率

退款率（订单口径）= 退款订单数 / (completed 订单数 + refunded 订单数)。`cancelled` 和 `pending` 不计入分母。

## 5. 完成订单数

`status = 'completed'` 的订单数，按 `order_id` 去重（一个订单多个商品只算一单）。

## 6. 平均订单金额

平均订单金额 = 净销售额 / 完成订单数。

## 7. 客单价

客单价 = 净销售额 / 有 completed 订单的去重客户数。

## 8. 活跃客户

截至 AS_OF_DATE（2026-12-01）前 90 天内有 completed 订单的客户，即 `order_date >= 2026-09-02` 且 `order_date < 2026-12-01`。

## 9. 区域归属

按订单客户所在区域（`customers.region_id`）归属，表里没有收货地址。

## 10. 时间口径（月份 / 季度）

用 `orders.order_date`；月份取 `substr(order_date, 1, 7)`（如 2026-10）；季度按自然季度，输出为单列字符串 `YYYY-QN`（如 `2025-Q1`，用 `substr(order_date, 1, 4) || '-Q' || ((CAST(substr(order_date, 6, 2) AS INTEGER) - 1) / 3 + 1)` 生成），不要拆成 year 和 quarter 两列。

## 11. 销量

销量 = `SUM(order_items.quantity)`，只统计 completed 订单。

## 12. 商品成本与毛利率

商品成本 = `quantity * products.cost`。
毛利率 = (净销售额 - 商品成本) / 净销售额。按品类统计时先分别汇总再计算。

## 13. Top N

默认 N = 5；按指标降序，并列按名称升序。

## 14. 退款订单数

`status = 'refunded'` 的订单数，按 `order_id` 去重；按品类统计时，订单包含该品类商品就计入一次。

## 15. 增长率（必须由 SQL 计算）

增长率 = (本期 - 上期) / 上期 × 100%，环比增长了多少百分比也用这个公式。增长率必须由 SQL 计算并作为结果列返回（例如 `ROUND((本期 / 上期 - 1) * 100, 2) AS growth_pct`），不要只查两期原始数值后在文字中口算。

## 16. 占比（份额）

占比（份额）= 部分 / 整体，用小数表示（0~1），保留 4 位小数（如 0.6060 表示 60.60%）。占比必须由 SQL 计算并作为结果列返回，不要在文字中口算或换算成百分数。
