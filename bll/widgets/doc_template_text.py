"""出单格式那几处界面上的字（2026-12-03，单据格式自助管理一期）：标记窗（设置页那一组、整理页「其他」那一项第 5 步接上时加在这里）。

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
