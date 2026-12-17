"""明言AI 工具的中文名：工具条、确认卡的标题、「依据」表的说明页都照这一份（2026-10-27 网页版第 4 期挪到 bll）。

原先是对话页工具条上的 `ToolStrip._NAME_ZH`（`ui/widgets/chat_bubbles.py`），bll 不许 import ui（铁律 9），
「依据」表要它时由界面层交进 `ChatService(tool_names=)`。网页版在服务器上没有 Qt，同一份名单不能抄两份，
所以挪到这里：电脑版 `ToolStrip._NAME_ZH` 就是它，网页版服务端照它交给浏览器。

**每个 AI 工具都要有中文名**（2026-09-28：确认卡上不再摆工具说明，标题就是这一格——缺了就只剩英文码，铁律 2 / 6），
`tests/test_chat_ui_offscreen.py` 盯着 `TOOLS` 里每一个都在这里。删掉的工具名字留着：重开老对话时工具条照旧摆中文。
"""

from __future__ import annotations

TOOL_NAME_ZH = {
    "excel_read": "读 Excel 表格", "excel_set_cells": "改 Excel 单元格",
    # 2026-12-16 用一句话加工一份 Excel / Word（另出一份，`bll/ai/edit_tools.py`）
    "excel_process": "加工 Excel", "word_read": "读 Word 段落与表格", "word_process": "加工 Word",
    "read_hint_propose": "记一条读图认知",
    "skill_propose": "提议一条规矩",
    "skill_check": "查一条规则的草稿",
    "skill_list": "查看规矩",
    "skill_confirm": "确认规矩",
    "skill_update": "修改规矩",
    "skill_delete": "删除规矩",
    "run_check": "重新核对",
    "open_page": "打开页面",
    "open_tools": "打开工具组",
    "memory_list": "查看用户记忆", "memory_save": "记进用户记忆", "memory_forget": "删掉记忆",
    "show_check_errors": "带你看核对问题",
    "open_order": "定位订单",
    "erp_push": "录进 ERP",
    "rebate_summary": "汇总返利", "rebate_summary_file": "出返利汇总表",
    # 读公司 ERP（2026-12-14，`bll/ai/erp_tools.py`）
    "erp_orders": "查 ERP 里的订单", "erp_order_lines": "读 ERP 订单明细",
    "erp_rebate": "照 ERP 汇总返利", "erp_rebate_file": "照 ERP 出返利审批表",
    # ERP 中转库（2026-12-17，`bll/ai/relay_tools.py`）
    "relay_tables": "查看中转库的表", "relay_query": "查 ERP 中转库", "relay_export": "中转库导出表格",
    "open_form": "打开表单",
    "focus_dict": "定位词典",
    "db_stats": "统计库存量", "query_task_sheets": "查任务单",
    "get_task_sheet": "取任务单详情", "search_material_lines": "查料单明细",
    "get_contract": "取合同信息", "get_check_report": "取核对结果",
    "search_remarks": "检索话术库", "compose_remark": "排版备注",
    # 常用功能那四个工具 2026-10-08 删了，名字留着：回放老对话时工具条不出英文
    "kb_search": "检索常用功能", "kb_add": "写入常用功能",
    "kb_update": "改常用功能", "kb_confirm": "确认常用功能",
    "kb_page_search": "查公司知识", "kb_page_propose": "提议公司知识",
    "search_reference": "查国标与工艺资料",
    "kb_page_update": "改公司知识", "kb_page_hide": "关掉公司知识", "kb_page_confirm": "确认公司知识",
    "add_remark_template": "话术入库", "confirm_remark_template": "确认话术",
    "update_order_field": "改订单字段", "export_task_sheets_csv": "导出任务单",
    "export_material_list": "导出料单", "read_drawing_text": "读图纸文字",
    "link_drawing_no": "查图号关联",
    "order_files": "列这一单的文件",
    "recent_files": "找最近放进来的文件",
    "read_file": "读文件内容",
    "convert_file": "转格式",
    "check_files": "拿文件互相核对",
    # 2026-09-28：确认卡上不再摆工具说明（铁律 12），标题就是这一格——缺了就只剩英文码
    # （铁律 2 / 6）。`tests/test_chat_ui_offscreen.py` 盯着 TOOLS 里每一个都得有中文名
    "db_status": "查连的是哪个库",
    "app_guide": "查功能用法",
    "assistant_offer": "提议启用助手",
    "screen_read": "看屏幕上的页面",
    "web_search": "联网查",
    "create_order": "新建订单",
    "get_order": "查一单",
    # 「填单据号」2026-10-23 随单据号弃用删了，名字留着：重开老对话时工具条照旧摆中文
    "set_doc_no": "填单据号",
    "assign_to_order": "归到某一单",
    "add_chat_note": "记一条沟通记录",
    "order_export_readiness": "出单前查缺项",
    "get_customer_info": "查客户资料",
    # 下面三个若依工具 2026-10-14 删了，名字留着：重开老对话时工具条照旧摆中文
    "get_customer_finance": "查客户回款与欠款",
    "get_receivables": "查全厂应收",
    "update_customer_info": "改客户资料",
    "sync_crm": "同步综合管理系统",
    # 2026-10-14：明言AI 接上应用里其余功能、删除放开
    "skill_get": "看一条规矩全文", "skill_reject": "驳回规矩", "skill_close": "关掉规矩",
    "skill_reopen": "重新打开规矩",
    "kb_page_get": "看公司知识全文", "kb_page_delete": "删除公司知识",
    # 2026-11-08：知识库的文件夹与标签、把文件存进知识库（`bll/ai/kb_tools.py`）
    "kb_folder_list": "看知识库文件夹", "kb_folder_create": "新建知识库文件夹", "kb_folder_edit": "改知识库文件夹",
    "kb_page_classify": "给知识页分类", "kb_file_import": "把文件存进知识库",
    "search_files": "在全库找文件", "file_delete": "删除文件", "file_set_kind": "改单据类型",
    "file_parse": "解析入库",
    "order_delete": "删除订单", "order_rename": "填改订单号",
    "sessions_list": "列对话", "chat_session_delete": "删除对话",
    "todo_list": "查看待办", "todo_add": "记一条待办", "todo_update": "改待办", "todo_delete": "删除待办",
    "inbox_status": "看收件箱结论",
    "inbox_answer": "补审单详情",
    "contract_fill": "填写合同",
    "contract_finalize": "放进已制合同",
    "inbox_rule_draft": "读一句收件规矩", "inbox_rule_save": "存一条收件规矩",
    "quote_preview": "试算报价", "quote_from_text": "照规格试算", "quote_save": "存一版报价",
    "price_books": "查看价目表", "price_rows_delete": "删除约定价条目",
    "cost_cells": "查看加工费", "cost_price_update": "改价", "brand_prices": "查看流动价格表",
    # 价目表维护（2026-12-06，`bll/ai/price_tools.py`）
    "price_search": "搜价目表", "brand_table_edit": "改流动价格表", "cost_cell_add": "加工费加一格",
    "agreed_price_save": "存约定价", "cost_params": "查看本厂参数", "cost_params_update": "改本厂参数",
    # 联动调价台账（2026-12-10；2026-12-12 台账挪进各厂自己的公司库，`bll/pricing/price_adjust.py`）
    "price_lookup": "查联动调价单价", "wl_price_draft": "出调价书草案",
    "price_adjust_add_version": "加一版联动调价",
    # 订单包（2026-12-10；2026-12-12 规则挪进各厂自己的公司库，`bll/parsers/wl_settle.py`）
    "wl_classify_package": "给提料单分类", "wl_supplement_lookup": "补单反查原单",
    "wl_settlement_check": "查结算缺什么",
    # 项目文件夹（2026-12-13，`bll/ai/project_tools.py`）
    "project_list": "列项目", "project_overview": "看项目总览", "project_batches": "看项目批次",
    "project_batch_detail": "看一批逐行", "project_new_specs": "看新规格", "project_supplement_lookup": "项目里查原单",
    "project_price_impact": "试算改价影响", "project_statement": "出对账单", "project_supply_detail": "出供货明细",
    "project_settlement_draft": "出结算审定单", "project_new_spec_draft": "出新规格草案", "project_create": "新建项目",
    "project_set": "改项目", "project_link": "挂进项目", "project_unlink": "移出项目", "project_batch_set": "改一批",
    "project_line_set": "改一批的行", "project_batch_new": "项目里新建一批",
    "normalize_list": "查归一词典", "normalize_add": "加一条归一词", "normalize_delete": "删除归一词",
    "normalize_confirm": "确认归一词",
    "brain_customers": "列手机端客户", "brain_customer": "看手机端客户",
    "brain_meetings": "列会话记录", "brain_meeting": "看一场会话记录",
    "brain_customer_delete": "删除手机端客户", "brain_meeting_delete": "删除会话记录",
    # 2026-11-05：明言AI 在客户页新建 / 改客户（与手机端同一份）
    "brain_customer_create": "新建客户", "brain_customer_update": "改客户信息",
    # 2026-10-16：规则学习（`bll/ai/rule_learn_tools.py`）
    "contract_diff": "对照两份合同", "rule_trial": "按草稿试转",
    "rule_sample_list": "查看规则样本", "rule_sample_add": "存一份规则样本", "rule_sample_delete": "删除规则样本",
    # 2026-11-15：填设备参数（`bll/ai/plant_tools.py`）
    "plant_params": "查设备参数", "plant_answer": "记设备参数", "plant_backtest": "拿完单回测设备参数",
    # 2026-11-22：知识库引导（`bll/ai/kb_guide_tools.py`）
    "kb_guide_status": "看知识库还缺什么", "kb_guide_put": "放进知识库", "kb_guide_mark": "记知识库引导的进度",
    # 2026-12-15：助手（`bll/ai/agent_tools.py`）
    "agent_catalog": "看能建什么样的助手", "agent_get": "看一个助手的做法", "agent_save": "存助手",
    "agent_delete": "删除助手", "agent_trigger_set": "设助手自己跑", "ask_choices": "摆几个选项",
}


def tool_name_zh(name: str) -> str:
    """工具的中文名；名单里没有的照工具码写（新加的工具忘了起名，至少认得出是哪个）。"""
    return TOOL_NAME_ZH.get(name, name)
