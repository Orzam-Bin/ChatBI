from __future__ import annotations

import re
from dataclasses import dataclass

_WRITE_VERB = re.compile(
    r"(修改|更改|改成|改为|更新|删除|删掉|清空|新增|插入|添加|写入|创建|改一下|改掉|移除|drop|delete|update|insert|alter|truncate)",
    re.IGNORECASE,
)
# 明确的写操作：无论怎么措辞都要拒
_HARD_WRITE_VERB = re.compile(
    r"(删除|删掉|清空|新增|插入|添加|写入|创建|移除|drop|delete|update|insert|alter|truncate)",
    re.IGNORECASE,
)
# 追问里「把结果改成按区域看 / 改成按月份拆开」是调整查询方式，不是改数据
_QUERY_REFINE = re.compile(
    r"(改成|改为|改一下|改掉|修改成|修改为|换成).{0,6}"
    r"(统计|排名|排序|分组|拆开|对比|列出|显示|汇总|看看|看一下|"
    r"按.{0,12}(看|统计|排名|排序|分组|拆开|对比|列出|显示|汇总))"
)
_DATA_OBJECT = re.compile(r"(订单|客户|商品|产品|区域|记录|数据|表|状态|退款|销售额|价格|库存)")
_OFF_TOPIC = re.compile(r"(天气|股票|基金|彩票|新闻|电影|音乐|笑话|星座|旅游|美食|聊天)")


@dataclass
class RequestDecision:
    allowed: bool
    reason: str | None = None
    message: str | None = None


def check_request(question: str) -> RequestDecision:
    text = (question or "").strip()
    if not text:
        return RequestDecision(True)
    if _WRITE_VERB.search(text) and _DATA_OBJECT.search(text):
        if _HARD_WRITE_VERB.search(text) or not _QUERY_REFINE.search(text):
            return RequestDecision(
                False,
                "write_request",
                "我只能做只读查询，不能修改、删除或新增数据。",
            )
    if _OFF_TOPIC.search(text):
        return RequestDecision(
            False,
            "off_topic",
            "我只能回答业务数据相关的问题，这个问题不在我的处理范围内。",
        )
    return RequestDecision(True)
