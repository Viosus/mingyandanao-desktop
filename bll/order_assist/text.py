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

#: 阶段条上的六格（2026-12-12 用户第 3 条：程序定的先后 查缺补漏 → 定疑惑项 → 信息收集完全 → 出合同 → 已制合同 → 录进 ERP；
#: 原先五格，「信息收集完全」夹在「定疑惑项」与「出合同」中间）
STEPS = ("查缺补漏", "定疑惑项", "信息收集完全", "出合同", "已制合同", "录进 ERP")

#: 推荐那个选项旁边的小字
RECOMMENDED = "推荐"

#: 键上的名字
COPY_ASK = "复制追问"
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

#: 卡上一项没值时（铁律 3）
NOT_PROVIDED = "未提供"

# ---------------------------------------------------------------- 一次问一题（2026-12-12 用户第 3 条，`flow.py`）
#
# 问题的标题是一句问话（数据：问的是这一单的哪一项），选项上是值本身或动作的名字，下面一行灰字是出处（数据）；
# 不写怎么点、不写下一步（铁律 12），不说 AI 怎么干的活（2026-10-15）。

#: 卡上那几颗键的名字
ENTER = CARD_NAME                     # 不在这一单的订单助手对话里时：点了回到它
OTHER_OPTION = "其他"                 # 选项都不对，自己写
OK = "确定"
SKIP = "跳过"
SKIPPED = "跳过的 {n} 题"            # 跳过的那几题拿回来
EACH = "一项一项填"                   # 「要向客户要的」那一题：不复制追问，自己一项一项填
EXCUSE_OPTION = "这一单不算缺…"

#: 问题的标题（{label} 是这一项的名字，{value} 是推断出来的那个值，{n} 是几项）
Q_ASK = "要向客户要的 {n} 项"
Q_CONFLICT = "「{label}」按哪一种？"
Q_INFERRED = "「{label}」是「{value}」吗？"
Q_CHOICE = "「{label}」选哪一个？"
Q_TEXT = "「{label}」填什么？"
Q_FILE = "「{label}」还没收到"
Q_COMPLETE = "标「信息收集完全」？"
Q_CONTRACT = "填写合同？"
Q_ERP = "录进 ERP？"
#: 放进已制合同那一题，合同预览那一份叫不出名字时
PREVIEW_NAME = "合同预览"
#: 那一题后面那一行（数据）：第几步、还有几题
LEFT = "还有 {n} 题"
#: 「要向客户要的」那一题下面那一行里世上没有的玻璃（数据）
GLASS_COUNT = "世上没有的玻璃 {n} 种"
#: 人点了「这一单不算缺…」记进对话的那一句
EXCUSED_LINE = "这一单不算缺"


def blanks_line(names) -> str:
    """合同预览空着哪几格（数据）；一格都不空回「合同已填好」。"""
    names = [str(n) for n in (names or ()) if str(n or "").strip()]
    if not names:
        return NO_BLANKS
    shown = "、".join(names[:6]) + (" 等" if len(names) > 6 else "")
    return BLANKS.format(n=len(names), names=shown)
