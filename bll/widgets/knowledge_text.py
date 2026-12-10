"""知识库「归一词典」「用户记忆」两个页签的列名、每一行摆什么、那一句数（2026-10-26 网页版第 1 期从
`activity/dict_activity.py` 与 `activity/memory_panel.py` 挪来）。

为什么挪：网页版的知识库要摆**同一张表、说同一句话**，而网页版服务端在 Linux 上没有 Qt，import 不了那两个页面；两边各抄一份
迟早一边改了另一边没改（同 `bll/widgets/folder_text.py` 那一笔）。纯 Python、零 Qt、零 IO：数据由调用方读好交进来，这里只排。
码一律翻成中文、翻不出说人话、不摆原码（铁律 6，2026-10-07 放行审）。
"""

from __future__ import annotations

#: 归一词典那张表的列（2026-12-05 起它是行业术语库：多一列「哪家的写法」，随程序发的那一批也摆在这张表里）
NORMALIZE_COLUMNS = ("编号", "类型", "哪家的写法", "变体", "标准名", "状态")
#: 归一词典「类型」下拉的几项（新增一条时选）。「上下位」= 变体是标准名的一种（存成 `is_a`，核对时算一边笼统一边具体）
DICT_TYPES = ("客户名", "品名", "工序名", "膜系", "玻璃颜色", "钢化程度", "胶片", "单位", "上下位", "其他")
#: 随程序发的那一批在「状态」那一列写什么
SHIPPED_STATUS = "随程序发"
#: 用户记忆那张表的列
MEMORY_COLUMNS = ("编号", "用在", "单据", "客户", "内容")


def normalize_values(row: dict) -> tuple:
    """归一词典一行的六格（`bll/terms/library.listing` 给的行）；状态没写的当生效（老行没有这一列时就是生效的）。
    随程序发的那一批没有编号，状态写「随程序发」。"""
    from bll.store.normalize_dict import STATUS_ZH

    code = str(row.get("status") or "confirmed")
    status = SHIPPED_STATUS if code == "shipped" else STATUS_ZH.get(code, "生效")
    rid = row.get("id") or ""
    return tuple(str(v) for v in (rid, row.get("kind") or "", row.get("scope") or "", row.get("term") or "",
                                  row.get("standard") or "", status))


def normalize_note(own: int, shipped: int = 0) -> str:
    """那张表下面那一句数：本厂几条、随程序发几条。"""
    return f"本厂 {own} 条，随程序发 {shipped} 条。"


#: 选中的全是随程序发的那一批时「确认选中」「删除选中」那一句（它们不存在公司库里，没有可确认、可删的）
NORMALIZE_SHIPPED_PICKED = "选中的是随程序发的词条，没有改。"


#: 归一词典「确认选中」「删除选中」一行没选时那一句（结果，2026-11-26：原先点了一个字都不写）
NORMALIZE_NOTHING_PICKED = "没有选中映射。"


def memory_values(page) -> tuple:
    """用户记忆一行的五格：编号、用在（对话 / 整理 / 都用）、单据、客户、内容（常用值那种摆「某一格：值」）。"""
    from bll.knowledge import memory

    return (str(page.db_id or ""), memory.FEATURE_ZH.get(page.feature, "都用"),
            memory.layout_label(page.layout), page.customer, memory.shown_text(page))


def memory_editable(page) -> str:
    """编辑框里摆什么：常用值那种只摆「值」（存的正文是 `格：salesman` / `值：张三`，格是英文模板键而且改不得，
    摆出来人看不懂、改了还存不进去，2026-10-07 放行审）；别的摆整条正文。"""
    from bll.knowledge import memory

    key, value = memory.value_of(page)
    return value if key else page.body


def memory_note(n: int) -> str:
    return f"共 {n} 条。"
