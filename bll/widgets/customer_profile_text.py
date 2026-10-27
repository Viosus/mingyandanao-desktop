# -*- coding: utf-8 -*-
"""「客户资料」那扇窗（本机 `customers` 表：合同落款、报价、AI 用的那一份）的字与几样判据
（2026-10-26 网页版第 2 期从电脑版挪进 bll）。

用它的三处说同一套、判同一套，改一句两边一起变：
- 电脑版对话框 `ui/widgets/customer_dialog.CustomerDialog`（只摆控件）；
- 电脑版资源页 `activity/orders_activity.customer_profile_dialog / save_customer_profile / _customer_for_rows`
  （「更多 → 客户资料…」、订单右键「客户资料…」、订单概况那颗人像键）与「导入客户资料表」那一项；
- 网页版 `web/server/routers/customer_profiles.py` + `web/client/src/components/CustomerProfileDialog.vue`。

字段名册与校验仍在 `bll/store/customers.py`（`EDITABLE_FIELDS` / `READONLY_FIELDS` / `validate_field`），这里不另抄；
这里放的是窗上的名字、几句结果、「打开时是哪一家」「改了哪几格」「存之前查什么」「存」——原先写在对话框与资源页里。

口径（照电脑版，别改松）：
- 打开：名字先认标准名、再认简称 / 别名（`customers.get_customer`，只认精确相等）；认出来就是改那一家（名字只读），
  认不出就是新建（名字照填进来的、能改）。名字空着不开窗，说 `NO_CURRENT`。
- 存：名字空着、哪一格过不了校验（电话里有汉字、邮箱没有 @……）都不存，窗不关、说那一句；
  改已有的那一家**只写打开之后改过的格子**（没动的不写，免得把别处刚同步过来的值盖掉）——比的是打开那一刻的样子，
  不是存之前现读的；一格没改也照常调 `update_customer`，它说「没有要改的内容。」。
- 这扇窗不删客户（`customers` 模块只增改不删）；存不记更改记录（电脑版从来不记，网页版同一份）。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from bll import errtext
from bll.store.customers import EDITABLE_FIELDS, READONLY_FIELDS, SOURCE_ZH, validate_field

#: 窗的标题：改已有的 / 新建
TITLE_EDIT = "客户资料"
TITLE_NEW = "新建客户"
#: 名字那一格的名字（只读或可填）
NAME_LABEL = "客户名称"
SAVE_TEXT = "保存"
CANCEL_TEXT = "取消"
#: 只读那几格空着、可填那几格的占位（缺值如实说，铁律 3）
MISSING = "未提供"
#: 「更多」菜单与订单右键里那一项；订单概况那颗人像键的名字
MENU_TEXT = "客户资料…"
BUTTON_TEXT = "客户资料"

#: 窗里存之前：名字空着
NAME_EMPTY = "客户名称不能为空。"
#: 没有当前客户（检索栏客户框没精确命中、也没打开哪一单）：窗不开
NO_CURRENT = "没有当前客户，客户资料没打开。"
#: 订单右键「客户资料」，那一单没有客户名：不退回「当前客户」（那是别的单的客户，打开它就是打错了人）
ROW_NO_CUSTOMER = "这一单没有客户名。"
#: 窗关了、没点「保存」
UNCHANGED = "没有改动客户资料。"
#: 打开 / 存的时候连不上本机库（后面接原因）
DB_FAILED = "打不开数据库："

#: 「导入资料」菜单里那一项、选文件那扇窗的标题与筛选名、没选文件时那一句、底栏那枚环的动词
IMPORT_MENU = "导入客户资料表"
IMPORT_PICK_TITLE = "选择 ERP 导出的客户资料表"
IMPORT_FILTER_NAME = "客户资料表"
IMPORT_SUFFIX = ".xlsx"
NO_FILE_PICKED = "没有选择文件。"
IMPORTING = "正在导入"


def dialog_name(text: Any) -> str:
    """名字那一格里的字：去首尾、内部连续空白收成一个（与 `customers.create_customer` 同口径）。"""
    return " ".join(str(text or "").split())


def opened_text(row: Optional[Dict[str, Any]], name: str) -> str:
    """不弹窗时（电脑版测试与排查）那一句：这一家的资料打开了 / 这个名字还没有档案。"""
    if row:
        return f"客户「{row['name']}」的资料已打开。"
    return f"「{name}」还没有档案。"


def readonly_cells(row: Dict[str, Any]) -> List[Tuple[str, str, str]]:
    """改已有的那一家时，名字下面那几行只读的来源事实：(列名, 名字, 值)；值空着写「未提供」，资料来源翻成中文。"""
    out: List[Tuple[str, str, str]] = []
    for key, label in READONLY_FIELDS:
        value = str(row.get(key) or "").strip()
        if key == "source":
            value = SOURCE_ZH.get(value, value)
        out.append((key, label, value or MISSING))
    return out


def editor_values(row: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """打开时每一格里填着的字（新建时全空）。照库里原样（不去首尾），与电脑版编辑框一样。"""
    row = dict(row or {})
    return {key: str(row.get(key) or "") for key, _label in EDITABLE_FIELDS}


def clean_values(values: Dict[str, Any]) -> Dict[str, str]:
    """窗里交上来的那几格：只认名册里的列、按名册的先后、一律当文字去首尾（电脑版 `values()`）。"""
    src = dict(values or {})
    out: Dict[str, str] = {}
    for key, _label in EDITABLE_FIELDS:
        value = src.get(key, "")
        out[key] = (value if isinstance(value, str) else ("" if value is None else str(value))).strip()
    return out


def changed_values(row: Optional[Dict[str, Any]], values: Dict[str, str]) -> Dict[str, str]:
    """只回与打开时不同的那几格（没动的不写库，免得把别处刚同步的值覆盖掉）。`row` 是打开那一刻的那一行。"""
    base = dict(row or {})
    return {key: value for key, value in values.items() if value != str(base.get(key) or "").strip()}


def problem(name: str, values: Dict[str, str]) -> str:
    """存之前查什么：名字空着、哪一格过不了校验——回第一处的那一句；都过了回空串。"""
    if not name:
        return NAME_EMPTY
    for _key, value in values.items():
        _text, err = validate_field(_key, value)
        if err:
            return err
    return ""


def save_profile(conn: Any, name: str, fields: Dict[str, Any], *, customer_id: Optional[int] = None) -> str:
    """写客户资料（新建或修改），回中文结果。校验不过（`ValueError`）说那一句人话；库出错照常往上抛。"""
    from bll.store.customers import create_customer, update_customer

    try:
        if customer_id is None:
            _cid, said = create_customer(conn, name, fields)
        else:
            said = update_customer(conn, customer_id, fields)
    except ValueError as exc:
        said = errtext.said(exc)
    return said
