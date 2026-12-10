"""订单助手卡上的字（2026-12-09）。

界面上只许名字、数据、结果（铁律 12）；不说 AI 怎么干的活（2026-10-15：推荐那一个标「推荐」，理由是 AI 说的话 = 数据，
不写「AI 推荐」「AI 看出来的」）；纯文字（铁律 5）。电脑版卡片与以后的网页版都读这一份。
"""

from __future__ import annotations

#: 卡片的名字（读屏名、设置页那一行、功能目录那一项）
CARD_NAME = "订单助手"

#: 四组的名字
GROUP_ASK = "要向客户要的"
GROUP_DECIDE = "要你定的"
GROUP_FILL = "可以补的"
GROUP_CHECK = "要核一下的"
GROUPS = (GROUP_ASK, GROUP_DECIDE, GROUP_FILL)

#: 阶段条上的五格
STEPS = ("查缺补漏", "定疑惑项", "出合同", "已制合同", "录进 ERP")

#: 推荐那个选项旁边的小字
RECOMMENDED = "推荐"

#: 键上的名字
FILL = "填写…"
EXCUSE = "不算缺…"
COPY_ASK = "复制追问"
ASK_AI = "问 AI"
MARK_COMPLETE = "信息收集完全"
FILL_CONTRACT = "填写合同"
REFILL_CONTRACT = "重新填写"
TO_FINAL = "放进已制合同"
PUSH_ERP = "录进 ERP"
FOLD = "订单助手"

#: 动作键 → 名字
ACTION_NAMES = {"complete": MARK_COMPLETE, "fill": FILL_CONTRACT, "refill": REFILL_CONTRACT,
                "final": TO_FINAL, "erp": PUSH_ERP, "copy_ask": COPY_ASK}

#: 阶段那一行（数据：这一单此刻的样子）
SETTLED = "资料齐了"
FILLING = "正在填合同"
FILL_FAILED = "合同没填成：{why}"
BLANKS = "合同预览空着 {n} 格：{names}"
NO_BLANKS = "合同已填好"
FINAL_HERE = "已制合同里有 {n} 份"
PUSHED = "已录进 ERP：{no}"
HAS_ORDER_NO = "订单号 {no}"

#: 放进已制合同（人点了才放）
FINAL_ASK = "把「{name}」放进已制合同？"
FINAL_DONE = "已放进已制合同：{name}。"
FINAL_FAILED = "没放进已制合同：{why}"
NO_PREVIEW = "合同预览还没填好，没有可放的。"
NOT_THIS_ORDER = "合同预览摆的不是这一单。"

#: 「问 AI」替人填进输入框的那一句（人可以改，不替人发）
ASK_AI_TEXT = "这一单的「{label}」怎么定？"

#: 卡上一项没值时（铁律 3）
NOT_PROVIDED = "未提供"


def blanks_line(names) -> str:
    """合同预览空着哪几格（数据）；一格都不空回「合同已填好」。"""
    names = [str(n) for n in (names or ()) if str(n or "").strip()]
    if not names:
        return NO_BLANKS
    shown = "、".join(names[:6]) + (" 等" if len(names) > 6 else "")
    return BLANKS.format(n=len(names), names=shown)
