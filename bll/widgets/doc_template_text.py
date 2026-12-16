"""出单格式那几处界面上的字（2026-12-03，单据格式自助管理一期）：标记窗、设置页「出单格式」那一组、整理页「其他」那一项。

只有名字与一句话的结果（铁律 12）；网页版以后跟上时用同一份。纯 bll、零 Qt。
"""

from __future__ import annotations

#: 标记窗
MARK_TITLE = "出单格式"
NAME = "名字"
BASE = "照哪种单据填"
SHEET = "表"
SLOTS = "表头的格子"
COLUMNS = "表体的列"
SLOT_HEADERS = ("格子", "标签", "填什么")
COLUMN_HEADERS = ("列", "表头", "是什么")
PICKED = "选中的格子"
FILL = "填什么"
ASSIGN = "指派"
SET_TABLE = "设为表体"
TRY = "试填一份"
SAVE = "保存"
CANCEL = "取消"
NOT_FILLED = "不填"
TRY_TITLE = "试填一份"
#: 结果
NEED_NAME = "名字是空的。"
READING = "正在认标签"
PICK_A_CELL = "没有选中格子。"
NO_TABLE_HERE = "这一行上面认不出表头。"
TRY_FAILED = "试填没成："

#: 设置页那一组（键上的名字不带省略号：护栏把「…」当句读）
SECTION = "出单格式"
LIST_HEADERS = ("名字", "照哪种单据", "状态", "谁改的", "什么时候")
REPLACE = "换成本厂的文件"
NEW = "新建格式"
EDIT = "改标记"
DISABLE = "停用"
ENABLE = "启用"
RESTORE = "还原成随程序发的"
HISTORY = "历史版本"
SAVE_AS = "另存为"
HISTORY_TITLE = "出单格式的历史"
PICK_FILE = "挑一份空白单据"
PICK_FOLDER = "存到哪个文件夹"
FILE_FILTER = "Excel (*.xlsx *.xls)"
STATUS_BUILTIN = "随程序发"
STATUS_REPLACED = "本厂换过"
STATUS_NEW = "本厂新建"
STATUS_HIDDEN = "停用"
STATUS_PENDING = "待确认"
ASK_RESTORE = "还原成随程序发的「{name}」？"
#: 结果
NO_SELECTION = "没有选中哪一份格式。"
BUSY = "上一次还没做完。"
READ_FAILED = "读出单格式时出错了。"
READ_TROUBLE = "读不出出单格式：{why}"
SAVE_FAILED = "保存出单格式时出错了。"
OPEN_FAILED = "打不开「{name}」：{why}"
SAVED_TO = "已存到 {where}。"
NO_HISTORY = "还没有历史版本。"

#: 整理页「其他」转完那一行
SAVE_AS_FORMAT = "存成本厂格式"
NO_BLANK = "那张空白表已经不在了。"


def status_of(row) -> str:
    """设置页那一行的「状态」（数据）。`row` 是 `company_templates.Row`。"""
    parts = []
    rec = row.record
    if rec is None:
        parts.append(STATUS_BUILTIN if row.shipped else STATUS_HIDDEN)
    elif rec.hidden:
        parts.append(STATUS_HIDDEN)
    else:
        parts.append(STATUS_REPLACED if row.builtin else STATUS_NEW)
    if row.pending is not None:
        parts.append(STATUS_PENDING)
    return "、".join(parts)


def row_cells(row) -> tuple:
    """设置页那一张表的一行：名字 / 照哪种单据 / 状态 / 谁改的 / 什么时候（数据）。"""
    from bll.formats import company_templates as ct

    params = row.live or row.pending or {}
    base = ct.shipped_base(row.key) or str(params.get("base") or "")
    base_zh = ct.BASES.get(base) or ct.builtin_title(base) if base else ct.BASES.get("", "")
    by = row.pending_by if row.pending is not None else row.live_by
    at = row.pending_at if row.pending is not None else row.live_at
    return (row.title, str(base_zh or ""), status_of(row), str(by or ""), str(at or ""))
