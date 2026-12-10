"""这一格算不算日期（2026-10-26 网页版第 2 期从 `ui/widgets/date_field.py` 挪来）。

为什么挪：网页版的表单页、收件箱补答也要按**同一个判据**决定哪一格挂月历；网页版服务端在 Linux 上没有 Qt，
import 不了 `ui/widgets/date_field.py`。两边各写一份，迟早一边改了另一边没改，所以收进这里，电脑版那个控件转引。

判据（2026-10-25 用户「在所有的有日期填写 / 筛选的界面都加上日历表点选填写」）：键里带 date，或名字里带
「日期 / 交期 / 时间」。判错一格的代价只是多一枚月历图标，所以宁可宽一点。只用来决定挂不挂月历，不改值、不校验格式。

纯 Python、零 Qt、零 IO。
"""

from __future__ import annotations

#: 名字里带这几个词的格子算日期（「签订日期」「交期」「订货时间」）；键里带 date 的也算（order_date / sign_date）
DATE_WORDS = ("日期", "交期", "时间")


def looks_like_date(key: str = "", label: str = "") -> bool:
    """这一格像不像一个日期：键里带 date，或名字里带 `DATE_WORDS` 里的词。只用来决定挂不挂月历图标。"""
    if "date" in str(key or "").lower():
        return True
    name = str(label or "")
    return any(word in name for word in DATE_WORDS)
