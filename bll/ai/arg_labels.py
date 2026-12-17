"""明言AI 工具参数的中文名与值的人话化：确认卡、工具条「逐项『中文名：值』」那几行的通用渲染（2026-12-06）。

用户 2026-12-06：确认卡上那块英文键名的 JSON「让用户有了使用门槛」。每个写工具自己写的那一句与逐项行在
`ToolSpec.brief`（契约见 `bll/ai/tool_brief.py`）；这一份是**兜底与通用层**：工具没写 / 写的那一句出不来时，
参数照样摆成「中文名  值」，而不是 `{"file_id": 37}`（界面换上之后，只读工具的工具条「展开」里也用它）。

三张表，查的先后是「这个工具自己的 → 参数通用的 → 字段名的」：

- `TOOL_ARG_ZH[工具][参数]`：同名不同义的局部叫法（`title` 在记待办时是「内容」、存样本时是「样本名」）。
  嵌套的写 `上一层.这一格`（`changes.amount` = 新价）。
- `ARG_ZH`：参数专用的名字。
- `FIELD_ZH`：字段名 → 中文（CONVENTIONS.md 的叫法；原在 `bll/ai/evidence_table.py`，「依据」表的表头也用它，
  那边改成从这里 import）。

**每个工具的每个参数都要在这里有名字**（`tests/test_tool_brief.py` 盯着，同「每个工具都要有中文名」那条）：
新加一个参数没起名，测试当场红。名字要像个名字（12 字以内、不带句读）。

值怎么摆（`say`）：没给的不摆行；是 / 否；空串写「（空）」；码照已有的码表翻成中文（`CODE_ZH`：一律引用别处已有的表，
函数体里延迟取，不抄第二份；翻不出照原值摆——那是参数原值，铁律 2）；文件编号给了连接就写成
`《文件名》（料单，编号 37）`、订单 id 写成「订单号「JX…」」，看不见的不摆名字；别的编号写「编号 N」
（`rule:12` 这类内部写法不上屏）；一串值不超过 6 个用顿号连、再多写「N 项：前三个…」；长文本截到
`ROW_VALUE_LIMIT`、全文另给。对象摊平一层（每个子键一行）；一串对象行里只写「N 项」，每个元素一句由 `arg_lines` 交。

零 Qt；顶层不 import `bll/ai/tools.py`（它 import 得很重，而且会绕成环）。
"""

from __future__ import annotations

from typing import Callable, Dict, List, Tuple

from bll.ai.tool_brief import Row, file_said
from bll.store.order_ops import ORDER_FIELD_ZH
from bll.widgets.chat_text import ROW_FULL_LIMIT, ROW_VALUE_LIMIT

#: 字段名 → 中文（CONVENTIONS.md 的叫法）。翻不了照原名
FIELD_ZH = {
    "id": "编号", "file_id": "文件编号", "session_id": "对话编号", "key": "编号",
    # 2026-10-23 只用订单号：老结果里的 task_no / contract_no / doc_no（回放老对话）也一律叫订单号
    "task_no": "订单号", "contract_no": "订单号", "doc_no": "订单号", "order_no": "订单号", "order_id": "订单 id",
    "quality_grade": "质量等级", "salesman": "业务员",
    # 订单上能手改的那五格（状态、制单日期、交货日期、项目名称、客户名称）：名字只此一份，在 `bll/store/order_ops`
    # ——改订单那一句的结果与校验的原因也用它（bll/store 不能反过来 import 这里）
    **ORDER_FIELD_ZH,
    "supplier": "供方", "packaging": "包装方式",
    "product_name": "产品名称", "total_qty": "总数量", "total_area_m2": "总面积", "total_perimeter_m": "总周长",
    "page_no": "页码", "seq": "序号", "glass_no": "玻璃编号", "product_config": "玻璃配置",
    "width_mm": "宽", "height_mm": "高", "qty": "数量", "area_m2": "面积", "piece_area_m2": "单件面积",
    "perimeter_m": "周长", "process_req": "加工要求", "flow_card": "流程卡号", "sheet_name": "工作表",
    "drawing_no": "玻璃加工图编号", "frame_drawing_no": "副框加工图编号", "remark": "备注",
    "remark_raw": "备注原文", "requirements_text": "加工要求", "unit_price": "单价", "amount": "金额",
    "doc_kind": "单据类型", "source": "来源", "severity": "要紧程度", "rule_id": "规则",
    "where_text": "在哪儿", "message": "怎么回事", "expected": "应为", "actual": "实际",
    "created_at": "创建时间", "updated_at": "修改时间", "started_at": "开始时间", "summary": "摘要",
    "title": "标题", "name": "名称", "kind": "类型", "feature": "用在", "owner": "归属", "body": "正文",
    "level": "级别", "layout": "版式", "stage": "阶段", "count": "条数", "total_findings": "发现总数",
    "passed": "通过了没有", "note": "备注", "query": "查的是", "keyword": "关键词", "limit": "最多几条",
    "offset": "跳过几条", "top_k": "最多几段", "date_from": "起始日期", "date_to": "截止日期",
    "book_id": "价目表编号", "include_done": "连做完的", "drawing_nos": "图号",
    "material_lines": "料单行", "task_lines": "任务单行", "lines": "明细行",
    # 结果里那一串记录在哪一格（「说明」页的「哪一组」）
    "task_sheets": "任务单", "findings": "发现", "pages": "页", "rules": "规则", "hits": "条文",
    "links": "图号关联",
}

#: 参数专用的名字（压在 `FIELD_ZH` 上面：同一个词当参数时的叫法）
ARG_ZH = {
    # 提议启用助手（2026-12-14，`bll/ai/assistant_tools.py`）
    "assistant": "助手",
    # 文件与订单
    "file_id": "文件", "file_ids": "文件", "human_file_id": "员工开的那份", "machine_file_id": "转出的那份",
    "original_file_ids": "原件", "compare_with": "对着核的文件", "trial_file": "试转的那份",
    "order_id": "哪一单", "order_ids": "哪几单", "order_nos": "订单号", "new_no": "新订单号",
    "new_nos": "这一单的订单号",
    "ids": "编号", "keys": "编号", "session_ids": "对话", "customer_id": "客户", "meeting_id": "会话记录",
    "sample_ids": "样本", "book_id": "价目表",
    # 转格式与表格
    "target": "转成", "merge": "并成一份", "pages": "页码", "notes": "补充说明", "sheet": "工作表",
    "cells": "要改的格", "cell": "格", "value": "改成", "table": "哪张表",
    "max_chars": "最多几个字", "max_rows": "最多几行", "start_row": "从第几行",
    # 记录与待办
    "text": "内容", "content": "内容", "sender": "发送人", "sent_at": "时间", "remind_at": "提醒时间", "done": "做完了",
    # 订单与归属
    "field": "改哪一格", "fields": "要改的几格", "unbind": "取消归属", "with_price": "含单价",
    # 知识库
    "new_name": "新名字", "folder": "文件夹", "section": "页签", "action": "做什么", "add_tags": "加标签",
    "remove_tags": "去标签", "match_terms": "命中词", "terms": "命中词", "category": "哪一类", "tag": "标签",
    # 规矩
    "enforce": "怎么执行", "type": "类型", "params": "程序参数", "source_text": "用户原话", "mine": "只管自己",
    "confirm_now": "当场生效", "drafts": "草稿规则", "regress": "拿样本回归", "close": "这次不带",
    "rule_id": "改哪一条",
    # 归一词典与价目
    "dict_type": "类型", "variant": "别写法", "standard": "标准写法", "after_thickness": "跟在厚度后面",
    "scope": "范围", "changes": "要改的价", "delta": "涨跌", "valid_from": "生效日期", "glass": "玻璃",
    "thickness_mm": "厚度", "charge": "类别", "brands": "品牌", "profit": "利润系数",
    # 客户
    "address": "地址", "tax_no": "税号", "bank": "开户银行", "bank_account": "银行账号", "industry": "行业",
    "source_channel": "来源渠道", "credit_note": "账期/信用备注", "contact": "联系人", "phone": "电话",
    "role": "职务", "wechat": "微信", "contacts": "别的联系人", "add_contacts": "要加的联系人",
    "short_name": "简称", "force": "相近也照建",
    # 设备参数
    "answers": "回答", "path": "哪一格", "device": "设备", "batch": "第几批", "only_missing": "只列没填的",
    "days": "最近几天",
    # 核对、查找与界面
    "aspects": "只核哪几样", "skip": "不核哪几样", "items": "只核哪几片", "focus": "核对要求", "use_ai": "AI 核对",
    "entries": "备注条目", "process": "工序", "form": "表单", "groups": "工具组", "page": "页面", "tab": "页签",
    "question": "问题", "recency_days": "最近几天内",
}

#: 同名不同义的局部叫法：工具 → {参数: 名字}；嵌套的键写「上一层.这一格」
TOOL_ARG_ZH: Dict[str, Dict[str, str]] = {
    "memory_save": {"text": "要记的话", "scope": "用在哪", "layout": "哪种单据", "customer": "哪家客户"},
    "normalize_add": {"scope": "哪家的写法"},
    "todo_add": {"title": "内容"},
    "todo_update": {"title": "内容", "key": "哪一条"},
    "todo_delete": {"keys": "哪几条"},
    "kb_guide_mark": {"status": "记成"},
    "skill_get": {"id": "哪一条"},
    "skill_update": {"id": "哪一条", "severity": "级别"},
    "skill_propose": {"severity": "级别"},
    "kb_page_get": {"id": "哪一页"},
    "kb_page_update": {"id": "哪一页"},
    "kb_page_propose": {"kind": "类型"},
    "assign_to_order": {"kind": "归的是什么", "ids": "哪几样"},
    "rule_trial": {"notes": "临时信息", "layout": "转成哪种", "drafts.rule_id": "改哪一条"},
    "rule_sample_add": {"title": "样本名", "note": "特别之处", "notes": "临时信息", "layout": "哪种单据"},
    "rule_sample_list": {"layout": "哪种单据"},
    "quote_from_text": {"text": "规格"},
    "inbox_rule_draft": {"text": "原话"},
    # 同一客户几单的返利汇总（2026-12-13，`bll/ai/rebate_tools.py`）
    "rebate_summary": {"customer": "客户", "since": "下单日期从", "until": "下单日期到"},
    "rebate_summary_file": {"customer": "客户", "since": "下单日期从", "until": "下单日期到"},
    # 读公司 ERP（2026-12-14，`bll/ai/erp_tools.py`）：since / until 按 date_type 那一种日期
    **{name: {"customer": "客户", "since": "日期从", "until": "日期到", "date_type": "按哪种日期"}
       for name in ("erp_orders", "erp_rebate", "erp_rebate_file")},
    # ERP 中转库（2026-12-17，`bll/ai/relay_tools.py`）
    "relay_tables": {"tables": "表名"},
    "relay_query": {"sql": "查询语句", "max_rows": "最多几行"},
    "relay_export": {"sql": "查询语句", "title": "文件名"},
    # 录进 ERP 几份一起录（2026-12-14）：合成一张还是各录一张
    "erp_push": {"file_ids": "哪几份", "merge": "合成一张"},
    "inbox_answer": {"answers": "要记的几项", "answers.key": "哪一项", "answers.action": "怎么记",
                     "answers.value": "值", "answers.detail": "具体那一句"},
    "cost_cells": {"supplier": "厂家"},
    "cost_price_update": {"note": "来由", "changes.rule_id": "哪一行", "changes.amount": "新价",
                          "changes.supplier": "厂家", "changes.text": "通知原文"},
    # 价目表维护（2026-12-06，`bll/ai/price_tools.py`）
    "price_search": {"keyword": "找什么", "where": "搜哪一处"},
    "brand_table_edit": {"ops": "要改的几处", "ops.op": "做什么", "ops.category": "哪一类", "ops.brand": "品牌",
                         "ops.new_name": "新名字", "ops.amount": "价格", "ops.members": "包含的品牌",
                         "ops.kind": "种类", "ops.glass": "颜色", "ops.thickness_min": "厚度下限",
                         "ops.thickness_max": "厚度上限", "ops.brands": "带的品牌", "ops.delta": "挪几位"},
    "cost_cell_add": {"charge": "哪一类", "values": "这一格填的", "amount": "价格", "like_rule_id": "照哪一格填",
                      "note": "来由"},
    "agreed_price_save": {"book": "价目表", "new_book": "新建一张", "items": "单价", "fees": "另加的费用",
                          "items.id": "改哪一条", "items.config": "配置", "items.match": "配置怎么对",
                          "items.thickness_mm": "厚度", "items.unit_price": "单价",
                          "items.area_min_m2": "面积下限", "items.area_max_m2": "面积上限",
                          "items.min_charge_m2": "最小计费面积",
                          "fees.id": "改哪一条", "fees.name": "名字", "fees.kind": "怎么算", "fees.amount": "金额",
                          "fees.when": "什么时候加", "fees.words": "备注或配置里有", "fees.config_has": "配置里包含",
                          "fees.area_min_m2": "面积下限", "fees.area_max_m2": "面积上限",
                          "fees.length_min_m": "长边超过", "fees.length_max_m": "长边不超过",
                          "fees.width_min_m": "短边超过", "fees.width_max_m": "短边不超过"},
    "cost_params": {"keyword": "找哪一项"},
    "cost_params_update": {"changes": "要改的几项", "note": "来由"},
    # 联动调价台账（2026-12-10；2026-12-12 台账挪进各厂自己的公司库，`bll/pricing/price_adjust.py`）
    "price_lookup": {"order_date": "下单日期", "spec": "规格", "ledger": "哪一份台账"},
    "wl_price_draft": {"order_date": "下单日期", "b_per_crate": "原片价（元/重箱）", "ledger": "哪一份台账"},
    "price_adjust_add_version": {"ledger": "哪一份台账", "no": "第几版", "confirm_date": "确认日期",
                                 "effective_date": "生效日期", "b_per_crate": "原片价（元/重箱）",
                                 "b_per_ton": "原片价（元/吨）", "by_formula": "按公式调价", "formula": "公式参数",
                                 "formula.a_price_per_ton": "基准A（元/吨）", "formula.threshold_pct": "不调价的涨跌幅",
                                 "formula.kg_per_m2_per_ton": "折算系数", "formula.cut_rate": "取材率",
                                 "items": "单独定价", "items.spec": "规格", "items.price": "单价",
                                 "items.thickness_mm": "厚度", "items.note": "备注",
                                 "examples": "核对价", "examples.spec": "规格", "examples.price": "调整后单价",
                                 "note": "备注"},
    # 订单包（2026-12-10；2026-12-12 规则挪进各厂自己的公司库，`bll/parsers/wl_settle.py`）
    "wl_classify_package": {"takeoff_no": "提料单编号", "application": "应用部位", "dispatch": "发运地",
                            "remarks": "备注"},
    "wl_supplement_lookup": {"glass_nos": "玻璃编号"},
    "plant_answer": {"answers.value": "填成"},
    "compose_remark": {"entries.text": "内容"},
    "brain_customer_create": {"contacts.name": "姓名"},
    "brain_customer_update": {"add_contacts.name": "姓名"},
    # 助手（2026-12-15，`bll/ai/agent_tools.py`）
    "agent_save": {"name": "名字", "instructions": "做法", "groups": "一开始开着", "strong": "全程强模型",
                   "when": "什么时候用", "shared": "公司共享", "example_file_ids": "样本文件"},
    "agent_trigger_set": {"kind": "怎么跑", "at": "几点", "weekdays": "周几", "customer": "客户",
                          "doc_kind": "单据类型"},
    "ask_choices": {"question": "问的是", "options": "选项"},
    # 用一句话加工一份 Excel / Word（2026-12-16，`bll/ai/edit_tools.py`）；ops 里每一步的那几格
    "excel_process": {"file_id": "哪份表", "sheet": "工作表", "ops": "要做的几步", "name": "新文件名",
                      "ops.op": "做什么", "ops.sheet": "工作表", "ops.cells": "要改的格", "ops.column": "哪一列",
                      "ops.cell": "哪一格", "ops.expr": "式子", "ops.digits": "留几位小数", "ops.as_formula": "写成公式",
                      "ops.rows": "哪几行", "ops.at": "插在哪", "ops.count": "插几个", "ops.values": "填的字",
                      "ops.from_col": "从哪一列填", "ops.rule": "条件", "ops.value": "比的是", "ops.cols": "哪几列",
                      "ops.by": "按哪几列排", "ops.find": "要换掉的字", "ops.replace": "换成", "ops.whole_cell": "整格相同才换",
                      "ops.match_case": "分大小写", "ops.range": "哪一块", "ops.bold": "加粗", "ops.italic": "斜体",
                      "ops.underline": "下划线", "ops.font_size": "字号", "ops.font_name": "字体", "ops.font_color": "字的颜色",
                      "ops.fill_color": "底色", "ops.align": "左右对齐", "ops.valign": "上下对齐", "ops.wrap": "自动换行",
                      "ops.border": "边框", "ops.number_format": "数字格式", "ops.width": "列宽", "ops.height": "行高",
                      "ops.name": "工作表名", "ops.new_name": "新名字", "ops.copy_of": "照哪一张复制", "ops.to": "复制到",
                      "ops.to_sheet": "复制到哪张表"},
    "word_process": {"file_id": "哪份文件", "ops": "要做的几步", "name": "新文件名",
                     "ops.op": "做什么", "ops.find": "要换掉的字", "ops.replace": "换成", "ops.match_case": "分大小写",
                     "ops.index": "第几段", "ops.text": "改成的字", "ops.after": "在哪之后", "ops.before": "在哪之前",
                     "ops.style": "样式", "ops.indexes": "哪几段", "ops.bold": "加粗", "ops.italic": "斜体",
                     "ops.underline": "下划线", "ops.font_size": "字号", "ops.font_name": "字体", "ops.color": "字的颜色",
                     "ops.align": "对齐", "ops.table": "第几张表", "ops.row": "第几行", "ops.col": "第几格",
                     "ops.values": "新行的字", "ops.rows": "哪几行"},
    "word_read": {"file_id": "哪份文件", "start": "从第几块", "max_chars": "最多几个字"},
    "inbox_rule_save": {"kind": "种类", "item": "哪一项", "action": "怎么办", "customers": "哪几家客户",
                        "conds": "条件", "reason": "理由", "name": "名字", "options": "选项", "required": "必填",
                        "when": "什么时候", "hint": "说明", "ref": "哪一条", "also_waive": "同时不算缺",
                        "conds.item": "哪一项", "conds.value": "是"},
}

#: 值是文件编号的那几格
_FILE_KEYS = frozenset({"file_id", "file_ids", "human_file_id", "machine_file_id", "original_file_ids", "compare_with",
                        "example_file_ids"})
#: 值是订单 id 的那几格
_ORDER_KEYS = frozenset({"order_id", "order_ids"})
#: 值是别的编号的那几格（写「编号 N」；`rule:12` 这类内部写法不上屏）
_REF_KEYS = frozenset({"id", "ids", "rule_id", "sample_ids", "session_ids", "customer_id", "meeting_id", "book_id"})
#: 内部才认得的钥匙（待办的 key）：不上屏，只说是哪一条 / 几条
_OPAQUE = frozenset({("todo_update", "key"), ("todo_delete", "keys")})
#: 一串值在行里最多连着摆几个；再多只摆前几个
_LIST_JOIN, _LIST_HEAD = 6, 3
_CJK_FROM, _CJK_TO = chr(0x4E00), chr(0x9FFF)


# ---------------------------------------------------------------- 码 → 中文（引用已有的码表）

def _feature_zh(code: str) -> str:
    from bll.knowledge.model import FEATURE_ZH

    return FEATURE_ZH.get(code, "")


def _stage_zh(code: str) -> str:
    from bll.knowledge.model import STAGE_ZH

    return STAGE_ZH.get(code, "")


def _layout_zh(code: str) -> str:
    """规则的「版式」（都适用 / 各种单据 / 加工承揽合同、订单…，几种用逗号接的写成顿号连）。"""
    from bll.knowledge.model import layout_zh

    zh = layout_zh(code)
    return zh if zh and zh != code else ""


def _export_layout_zh(code: str) -> str:
    """转格式那边的版式键（附不附明细、大合同、本厂新建的格式各有名字）；认不出再照规则那边的叫法。"""
    from bll.formats.any_export import layout_title

    zh = layout_title(code)
    return zh if zh and zh != code else _layout_zh(code)


def _page_status_zh(code: str) -> str:
    from bll.knowledge.model import STATUS_ZH

    return STATUS_ZH.get(code, "")


def _page_kind_zh(code: str) -> str:
    from bll.knowledge.model import KIND_ZH

    return KIND_ZH.get(code, "")


def _severity_zh(code: str) -> str:
    """规矩的级别（must / should / hint）或核对发现的要紧程度（error / warning / info）。"""
    from bll.knowledge.model import PRIORITY_WORD, RULE_PRIORITY_ZH

    if code in ("must", "should", "hint"):
        return RULE_PRIORITY_ZH.get(PRIORITY_WORD[code], "")
    from bll.check.dismiss import _SEVERITY_ZH

    return _SEVERITY_ZH.get(code, "")


def _doc_kind_zh(code: str) -> str:
    from bll.store.customer_overview import doc_kind_zh

    return doc_kind_zh(code)


def _target_zh(code: str) -> str:
    from bll.ai.file_tools import TARGETS

    return TARGETS.get(code, "")


def _section_zh(code: str) -> str:
    from bll.knowledge.classify import SECTION_ZH

    return SECTION_ZH.get(code, "")


def _memory_scope_zh(code: str) -> str:
    from bll.knowledge.memory import FEATURE_ZH

    return FEATURE_ZH.get(code, "")


def _price_table_zh(code: str) -> str:
    from bll.ai.biz_tools import _PRICE_TABLES

    return _PRICE_TABLES.get(code, "")


def _brand_op_zh(code: str) -> str:
    from bll.pricing.brand_ops import TITLES

    return TITLES.get(code, "")


def _price_where_zh(code: str) -> str:
    from bll.ai.price_tools import WHERES

    return WHERES.get(code, "")


def _inbox_kind_zh(code: str) -> str:
    from bll.inbox.plain import KIND_ZH

    return KIND_ZH.get(code, "")


def _inbox_action_zh(code: str) -> str:
    from bll.inbox.plain import _ACTION_ZH

    return _ACTION_ZH.get(code, "")


def _rule_type_zh(code: str) -> str:
    from bll.rules.program import TYPES

    return TYPES.get(code, "")


def _excel_op_zh(code: str) -> str:
    from bll.docedit.excel_ops import OP_ZH

    return OP_ZH.get(code, "")


def _excel_rule_zh(code: str) -> str:
    from bll.docedit.excel_ops import RULE_ZH

    return RULE_ZH.get(code, "")


def _word_op_zh(code: str) -> str:
    from bll.docedit.word_ops import OP_ZH

    return OP_ZH.get(code, "")


def _group_zh(code: str) -> str:
    from bll.ai.tools import TOOL_GROUPS

    entry = TOOL_GROUPS.get(code)
    return entry[0] if entry else ""


def _table(pairs: dict) -> Callable[[str], str]:
    return lambda code: pairs.get(code, "")


# 项目文件夹（2026-12-13，`bll/ai/project_tools.py`）：十八个工具共用一份叫法（文件夹编号、批次、月份…）
_PROJECT_ARG_ZH: Dict[str, str] = {
    "project": "哪个项目", "order_id": "哪个文件夹", "order_ids": "哪几个文件夹", "batch": "哪一批",
    "version": "试算的一版", "b_per_crate": "原片价（元/重箱）", "effective_date": "生效日期",
    "month": "月份", "months": "哪几个月", "until": "截到", "prices": "新规格单价",
    "prices.spec": "规格", "prices.price": "单价", "glass_nos": "玻璃编号",
    "key": "项目编号", "name": "项目名", "customer": "需方", "project_name": "工程名称", "agreement_no": "合同号",
    "contract_amount": "合同额", "supplements": "补充协议", "supplements.name": "名字", "supplements.amount": "金额",
    "tax_rate": "税率", "ledger": "联动调价台账", "quantities": "各规格暂估量", "extras": "附加计费",
    "extras.name": "名字", "extras.unit": "单位", "extras.price": "单价", "extras.qty": "数量从哪来",
    "extras.when": "哪些行算", "takeoff_prefixes": "提料单编号前缀", "project_names": "项目名称写法",
    "lead_days": "几天到货", "pay_months": "账期几个月", "guarantee_pct": "保函百分比", "bill_spare": "备料算不算钱",
    "order_date": "下单日期", "category": "类别", "charge": "收不收钱", "delivered_on": "发货日期", "note": "发货备注",
    "separate": "单算的提料单", "all_lines": "整批每一行", "spec": "按哪个规格算", "skip": "不算钱",
    "title": "文件夹名", "order_no": "订单号",
}
for _tool in ("project_list", "project_overview", "project_batches", "project_batch_detail", "project_new_specs",
              "project_supplement_lookup", "project_price_impact", "project_statement", "project_supply_detail",
              "project_settlement_draft", "project_new_spec_draft", "project_create", "project_set", "project_link",
              "project_unlink", "project_batch_set", "project_line_set", "project_batch_new"):
    TOOL_ARG_ZH[_tool] = dict(_PROJECT_ARG_ZH)

#: 哪一格的值是码、怎么翻：(工具 或 "*", 参数) → fn(码) -> 中文（翻不出回空串）。**引用已有的码表，别在这里抄第二份**；
#: 别处没有表的几样（归的是什么、文件夹做什么、引导记成什么、怎么执行）才写在这里
CODE_ZH: Dict[Tuple[str, str], Callable[[str], str]] = {
    ("*", "feature"): _feature_zh,
    ("*", "stage"): _stage_zh,
    ("*", "layout"): _layout_zh,
    ("*", "status"): _page_status_zh,
    ("*", "severity"): _severity_zh,
    ("*", "doc_kind"): _doc_kind_zh,
    ("*", "section"): _section_zh,
    ("*", "enforce"): _table({"program": "由程序执行", "prompt": "交给模型照做"}),
    ("convert_file", "target"): _target_zh,
    ("inbox_answer", "action"): _table({"fill": "填写", "confirm": "确认", "waive": "这一单不算缺", "clear": "撤回"}),
    ("convert_file", "layout"): _export_layout_zh,
    ("rule_trial", "layout"): _export_layout_zh,
    ("rule_sample_add", "layout"): _export_layout_zh,
    ("rule_sample_list", "layout"): _export_layout_zh,
    ("memory_save", "scope"): _memory_scope_zh,
    ("price_rows_delete", "table"): _price_table_zh,
    ("brand_table_edit", "op"): _brand_op_zh,
    ("price_search", "where"): _price_where_zh,
    ("kb_page_propose", "kind"): _page_kind_zh,
    ("inbox_rule_save", "kind"): _inbox_kind_zh,
    ("inbox_rule_save", "action"): _inbox_action_zh,
    ("skill_propose", "type"): _rule_type_zh,
    ("skill_check", "type"): _rule_type_zh,
    ("rule_trial", "type"): _rule_type_zh,
    ("assign_to_order", "kind"): _table({"file": "文件", "task_sheet": "任务单", "chat_message": "沟通记录"}),
    ("kb_folder_edit", "action"): _table({"rename": "改名", "delete": "删除"}),
    ("kb_guide_mark", "status"): _table({"none": "厂里没有", "later": "以后再说", "clear": "清掉记号"}),
    ("agent_save", "groups"): _group_zh,
    # 加工 Excel / Word 每一步的码（2026-12-16；动作名与条件名的表在 `bll/docedit/`）
    ("excel_process", "op"): _excel_op_zh,
    ("excel_process", "rule"): _excel_rule_zh,
    ("excel_process", "align"): _table({"left": "靠左", "center": "居中", "right": "靠右"}),
    ("excel_process", "valign"): _table({"top": "靠上", "center": "居中", "bottom": "靠下"}),
    ("excel_process", "border"): _table({"thin": "细线", "medium": "中线", "thick": "粗线", "none": "不要框线"}),
    ("word_process", "op"): _word_op_zh,
    ("word_process", "align"): _table({"left": "靠左", "center": "居中", "right": "靠右", "justify": "两端对齐"}),
    ("agent_trigger_set", "kind"): _table({"daily": "每天", "weekly": "每周", "files": "有新文件进来",
                                           "off": "不再自己跑"}),
}


def _code_zh(tool: str, key: str, code: str) -> str:
    """这一格的码翻成中文；这一格没有码表、这个值翻不出、码表取不到，都回空串（调用方照原值摆）。"""
    fn = CODE_ZH.get((tool, key)) or CODE_ZH.get(("*", key))
    if fn is None:
        return ""
    try:
        return str(fn(code) or "")
    except Exception:  # noqa: BLE001 - 码表取不到就照原值摆
        return ""


# ---------------------------------------------------------------- 名字

def _has_cjk(text: str) -> bool:
    return any(_CJK_FROM <= ch <= _CJK_TO for ch in text)


def _dynamic_label(tool: str, parent: str, key: str) -> str:
    """键不写在工具定义里的那几种对象（客户资料要改的几格）：照那边的名册取中文名；取不到回空串。"""
    if (tool, parent) == ("update_customer_info", "fields"):
        from bll.store.customers import EDITABLE_FIELDS

        return dict(EDITABLE_FIELDS).get(key, "")
    return ""


def label(tool: str, key: str, parent: str = "") -> str:
    """这一格的中文名。`parent` = 它在哪个对象 / 哪一串对象里（嵌套的那一层）。都没有回 `key` 本身
    （模型自己写的中文键原样就是名字；英文键回原样会让测试红——该在上面三张表里起名）。"""
    tool, key, parent = str(tool or ""), str(key or ""), str(parent or "")
    own = TOOL_ARG_ZH.get(tool, {})
    if parent:
        # 嵌套的那一层只认「上一层.这一格」的局部叫法：顶层的局部叫法说的是另一格（试转的 layout 是「转成哪种」，
        # 草稿规则里的 layout 是那条规则的版式）
        return (own.get(f"{parent}.{key}") or _dynamic_label(tool, parent, key)
                or ARG_ZH.get(key) or FIELD_ZH.get(key) or key)
    return own.get(key) or ARG_ZH.get(key) or FIELD_ZH.get(key) or key


# ---------------------------------------------------------------- 值

def _is_int(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, str) and value.strip().isdigit()


def _ref_said(value) -> str:
    """别的编号：`12` / `rule:12` / `db:12` → 「编号 12」；等审的改法、随程序发的、本机文件里的各有说法；认不出照原样。"""
    text = str(value).strip()
    if _is_int(value):
        return f"编号 {int(text)}"
    head, _, tail = text.partition(":")
    if head in ("rule", "db") and tail.isdigit():
        return f"编号 {int(tail)}"
    if head == "ver" and tail.isdigit():
        return f"等审的改法（编号 {int(tail)}）"
    if head == "shipped" and tail:
        return "随程序发的"
    if head == "local" and tail:
        return "本机文件里的"
    return text


def _order_said(conn, value) -> str:
    """订单 id → 「订单号「JX…」」这类叫法；没有连接只写编号；找不到、这个账号看不见写没查到。"""
    if not _is_int(value):
        return str(value)
    oid = int(str(value).strip())
    if conn is None:
        return f"编号 {oid}"
    try:
        from bll.ai.tools import find_order_arg
        from bll.store.order_ops import order_said

        order, _why = find_order_arg(conn, {"order_id": oid})
    except Exception:  # noqa: BLE001 - 查不出照没查到写
        order = None
    return order_said(order) if order is not None else f"订单（编号 {oid}，没查到）"


def _number(value) -> str:
    if isinstance(value, int):
        return str(value)
    from bll.numfmt import fmt_num

    return fmt_num(value) or str(value)


def _scalar(tool: str, key: str, value, conn, args: dict) -> str:
    """一个值（不是列表、不是对象）读成的字。"""
    if isinstance(value, bool):
        return "是" if value else "否"
    if key in _FILE_KEYS and _is_int(value):
        return file_said(conn, value) if conn is not None else f"编号 {int(str(value).strip())}"
    if key in _ORDER_KEYS:
        return _order_said(conn, value)
    if key in _REF_KEYS:
        return _ref_said(value)
    if isinstance(value, (int, float)):
        return _number(value)
    text = str(value)
    if not text.strip():
        return "（空）"
    if tool == "update_order_field":
        if key == "field":
            return FIELD_ZH.get(text.strip(), text)
        if key == "value" and str(args.get("field") or "").strip() == "status":
            from bll.widgets.card_text import status_zh

            return status_zh(text.strip()) or text
    return _code_zh(tool, key, text.strip()) or text


def _compact(value) -> str:
    """摊不平的那一层（对象里的对象、对象里的一串）：写成「键 值；键 值」一段。"""
    if isinstance(value, dict):
        return "；".join(f"{k} {_compact(v)}" for k, v in value.items() if v is not None)
    if isinstance(value, (list, tuple)):
        return "、".join(_compact(v) for v in value)
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value)


def _cut(text: str) -> Tuple[str, str]:
    """（行里摆的, 全文或空）：换行收成空格，超过 `ROW_VALUE_LIMIT` 截短，全文最多给 `ROW_FULL_LIMIT`。"""
    whole = str(text).strip()
    flat = " ".join(whole.split())
    if len(flat) <= ROW_VALUE_LIMIT:
        return flat, ""
    return flat[:ROW_VALUE_LIMIT] + "…", whole[:ROW_FULL_LIMIT]


def say(tool: str, key: str, value, conn=None, args=None) -> Tuple[str, str]:
    """这一格的值读成（行里摆的, 截短时的全文或空串）。`args` = 整份参数（个别值要看旁边那一格才翻得出）。"""
    tool, key = str(tool or ""), str(key or "")
    args = args if isinstance(args, dict) else {}
    if (tool, key) in _OPAQUE:
        return ("这一条", "") if not isinstance(value, (list, tuple)) else (f"{len(value)} 条", "")
    if isinstance(value, dict):
        # 摊不成一格一行的对象（有的子键叫不出中文名）：写成一段，叫得出名字的照样用中文名
        parts = [f"{label(tool, str(k), parent=key)} {_compact(v)}" for k, v in value.items() if v is not None]
        return _cut("；".join(parts) or "（空）")
    if isinstance(value, (list, tuple)):
        if not value:
            return "（空）", ""
        if all(isinstance(v, dict) for v in value):
            return f"{len(value)} 项", ""
        said = [_scalar(tool, key, v, conn, args) if not isinstance(v, (dict, list, tuple)) else _compact(v)
                for v in value]
        if len(said) <= _LIST_JOIN:
            return _cut("、".join(said))
        return _cut(f"{len(said)} 项：" + "、".join(said[:_LIST_HEAD]) + "…")[0], "、".join(said)[:ROW_FULL_LIMIT]
    return _cut(_scalar(tool, key, value, conn, args))


def arg_rows(tool: str, args, conn=None, only=None, skip=()) -> List[Row]:
    """整份参数摆成逐项「中文名  值」的几行（通用渲染）。没给（None）的不摆；`only` 只摆这几格、`skip` 不摆这几格。

    对象那一格摊平一层：每个子键都叫得出中文名时一格一行，叫不出的整格写成一行。"""
    if not isinstance(args, dict):
        return []
    rows: List[Row] = []
    for key, value in args.items():
        key = str(key)
        if value is None or key in skip or (only is not None and key not in only):
            continue
        if isinstance(value, dict) and value:
            subs = [(str(k), v) for k, v in value.items() if v is not None]
            names = [label(tool, k, parent=key) for k, _ in subs]
            if subs and all(_has_cjk(n) for n in names):
                for (sub_key, sub_value), name in zip(subs, names):
                    shown, full = say(tool, sub_key, sub_value, conn, args)
                    rows.append(Row(name, shown, full))
                continue
        shown, full = say(tool, key, value, conn, args)
        rows.append(Row(label(tool, key), shown, full))
    return rows


def arg_lines(tool: str, args) -> List[str]:
    """参数里「一串对象」的那几格（要改的格、要改的价、联系人…）：每个元素一句，「名字 值，名字 值」。
    不止一格是一串对象时每句前面写是哪一格。没有这样的格回空列表。"""
    if not isinstance(args, dict):
        return []
    groups = [(str(k), v) for k, v in args.items()
              if isinstance(v, (list, tuple)) and v and all(isinstance(x, dict) for x in v)]
    lines: List[str] = []
    for key, items in groups:
        head = f"{label(tool, key)}：" if len(groups) > 1 else ""
        for item in items:
            parts = []
            for sub_key, sub_value in item.items():
                if sub_value is None:
                    continue
                shown, _full = say(tool, str(sub_key), sub_value, None, args)
                parts.append(f"{label(tool, str(sub_key), parent=key)} {shown}")
            if parts:
                lines.append(head + "，".join(parts))
    return lines
