"""卡顿与瘦身第五波（2026-10-04）删掉的死代码不许悄悄长回来。

这一波删的都是**生产代码一处都不调**的名字（逐个全仓搜过字面量、getattr 字符串、QSS、spec / iss、
自检与 Win7 排查脚本的名单）：有的从写下那天起就没人调（`extract_slots_llm`、`IconBadge`、
`placeholders_in`），有的是调用方先删了、它们被落下（`text_digest` 跟着 2026-09-06 的图纸页、
规则窗的编辑件跟着 2026-09-30 的规则窗、资源页那两张看不到的表跟着 2026-10-04 的 D2），
还有一批只剩用例在调的一行转调（用例改成直接调真干活的那一个）。
2026-10-05 收尾：各页主人交回来的那几样（资源页 `export_order`、会议页 `RERUN_QUIT_TEXT`、`build_overview` 的
`include_chat` 形参删掉之后没人读的 `chat_records` 读法、明言大脑那一片只剩测试在读的 24 样原句与九个一行取值、
会话记录卡片上抄着的第二份折行布局）同样登记在这里。

2026-10-05 D14（用户「旧规则迁移代码肯定是可以删了」，规则库的主人 erpf-24 点过头）：旧的转换规则迁移整条链
——`bll/knowledge/migrate_rules.py`、出厂指纹表 `legacy_rule_hashes.py` 与它的生成器、只剩迁移在用的
`bll/formats/rules_doc.py`、导入旧规则的预检窗 `ui/widgets/legacy_rules_dialog.py`、知识库「从文件导入」里认旧格式
那一支——整个删了，模块与名字登记在 `GONE_MODULES` / `GONE` 末尾。那不是没人调的死代码，是用户拍板撤掉的功能；
登记在这里是同一个理由：别有人「顺手」接回来。`bll/formats/rules_doc` 原先在 `GONE` 里钉着四个编辑件，
整个模块删了之后改由 `GONE_MODULES` 钉。

2026-10-14 若依弃用（用户「若依的工具全删」「若依相关的都可以删了」）：读若依 CRM 的三个 AI 工具、`bll/erp_link`
整个包、设置页「同步综合管理系统」、只为若依存在的几个名字，同样登记在这里——是用户拍板撤掉的功能，不是没人调的死代码。

为什么要钉：这些名字一旦有人「顺手」加回来，十有八九又是一个没人调、却被测试锁着的壳——
正是这一轮花了五波去清的那种东西。真要接回某一样，先把这里那一行删掉，并在模块文件头写明谁调它。
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

#: (模块, 类名或空串, 名字)
GONE = (
    # 2026-12-09 ERP 助手插件弃用：整理页给插件存待录入单那一路、Edge 带扩展启动、关于页那一行
    ("activity.format_activity", "FormatActivity", "push_product_to_erp"),
    ("activity.format_activity", "FormatActivity", "_erp_entry_for"),
    ("bll.erp_entry", "", "draft_from_form"),
    ("bll.erp_entry", "", "summary_lines"),
    ("bll.erp_entry", "", "layout_ok"),
    ("bll.erp_web", "", "managed_extension"),
    ("activity.about_activity", "AboutPanel", "_erp_extension_text"),
    # 从 v0.1.0 起就没人调的模型抽槽位
    ("bll.remarks.slots", "", "extract_slots_llm"),
    # 写下之后一次都没用过的图标圆底
    ("ui.widgets.line_icons", "", "IconBadge"),
    # 外壳里只剩用例在调 / 一处都不调的转调
    ("activity.main_window", "MainWindow", "_on_eye_clicked"),
    ("activity.main_window", "MainWindow", "_on_bubble_picked"),
    ("activity.main_window", "MainWindow", "_on_eye_menu"),
    ("activity.main_window", "MainWindow", "open_workbench"),
    ("activity.main_window", "MainWindow", "show_chat"),
    ("activity.main_window", "MainWindow", "move_tab"),
    ("activity.main_window", "MainWindow", "set_footer_stats"),
    ("ui.widgets.eye_assistant", "EyeAssistant", "look_at"),
    ("ui.widgets.eye_assistant", "EyeAssistant", "set_look"),
    ("ui.widgets.eye_paint", "", "eye_icon"),
    ("ui.widgets.chat_bubbles", "", "_selectable"),
    ("activity.home_actions", "", "register_handler"),
    ("ui.widgets.table_menu", "RowMenu", "cell_text"),
    ("ui.widgets.table_menu", "RowMenu", "row_text"),
    ("ui.widgets.table_menu", "_CardAdapter", "cell_text"),
    # bll 里没人调的函数
    ("bll.ai.llm_client", "", "image_data_uri"),
    ("bll.ai.chat_service", "", "build_system_prompt"),
    ("bll.company", "", "placeholders_in"),
    ("bll.config", "", "clear_config_cache"),
    ("bll.formats.pdf_rotate", "", "current_rotation"),
    ("bll.formats.any_export", "", "export_content_xlsx"),
    ("bll.store.blobs", "", "preview_url"),
    # D2（资源页两张看不到的表）之后只剩用例在调的库层函数
    ("bll.store.links", "", "orders_for_picker"),
    ("bll.store.chat_records", "", "import_chat_file"),
    ("bll.store.chat_records", "", "parse_chat_text"),
    ("bll.store.chat_records", "", "parse_chat_csv"),
    ("bll.store.chat_records", "", "MESSAGE_TYPE_ZH"),
    ("bll.store.deletes", "", "delete_task_sheets"),
    ("bll.store.deletes", "", "delete_chat_messages"),
    # 合并那一笔（各路交接）：只剩用例在调的转调 / 别名
    ("activity.check_activity", "CheckActivity", "order_file_rows"),
    ("activity.check_activity", "CheckActivity", "show_folder_menu"),
    ("bll.parsers.scan_selfcheck", "", "report_text"),
    ("bll.forms", "", "apply_draft"),
    ("bll.formats.ai_form", "", "_BODY_FIELDS"),
    ("ui.widgets.chat_side_panel", "", "MIN_CHAT_WIDTH"),
    # 一处都不调的
    ("activity.home_activity", "HomeActivity", "focus_prompt"),
    ("bll.widgets.cjk_font", "", "cjk_font"),
    ("bll.exports_contract", "", "_ITEM_ROWS_IN_TEMPLATE"),
    ("bll.parsers.scan_material", "", "IMAGE_SUFFIXES"),
    ("bll.parsers.scan_material", "", "_PDF_RENDER_DPI"),
    ("bll.parsers.pdf_task_sheet", "", "_INT_RE"),
    ("bll.workflow.stages", "", "STATES"),
    # 「导入聊天记录」删了之后只为模板那一格留着的读法（模板那一格同一笔删、墓碑在配置用例里）
    ("bll.store.chat_records", "", "type_markers"),
    ("bll.store.chat_records", "", "_DEFAULT_MARKERS"),
    # 收成一份之后不该再有的第二份
    ("bll.parsers.scan_selfcheck", "", "_readers_agree"),
    ("bll.dwg.sketch_vector", "", "_new_doc"),
    # ---- 2026-10-05 收尾：各页主人交回来的那几样 ----
    # 只剩用例在调的转调 / 常量（用例改调 `_export_doc("order")` / `rerun_quit_note(180)`）
    ("activity.orders_activity", "OrdersActivity", "export_order"),
    ("activity.meetings_activity", "", "RERUN_QUIT_TEXT"),
    # build_overview 的 include_chat 形参删了之后再没人读的沟通记录读法
    ("bll.store.chat_records", "", "list_messages"),
    ("bll.store.chat_records", "", "count_messages"),
    ("bll.store.chat_records", "", "_where"),
    # 明言大脑那一片：只剩测试在读的原句（2026-09-28 铁律 12 之后页面各自改摆只说事实的短句）
    ("bll.brain.present", "", "transcribing_note"),
    ("bll.brain.present", "", "recap_none_scanned_text"),
    ("bll.brain.present", "", "RECAP_NONE_SCANNED_ADMIN"),
    ("bll.brain.present", "", "recap_header"),
    ("bll.brain.present", "", "call_breaks_note"),
    ("bll.brain.present", "", "OPEN_QUESTIONS_NOTE"),
    ("bll.brain.present", "", "MINUTES_DECISIONS_TITLE"),
    ("bll.brain.present", "", "MINUTES_MISSING"),
    ("bll.brain.present", "", "HIGHLIGHTS_SUBTITLE"),
    ("bll.brain.present", "", "SIGNALS_SUBTITLE"),
    ("bll.brain.present", "", "TODOS_INTRO"),
    ("bll.brain.present", "", "ORDER_CHECK_SKIPPED_TITLE"),
    ("bll.brain.present", "", "SPEAKER_INFERRED_NOTE"),
    ("bll.brain.present", "", "MINUTES_COPIED"),
    ("bll.brain.present", "", "MINUTES_NOT_READY"),
    ("bll.brain.present", "", "DEBRIEF_MISSING_NOTE"),
    ("bll.brain.present", "", "FAILED_NO_REASON"),
    ("bll.brain.present", "", "TRANSCRIBING_NOTE"),
    ("bll.brain.present", "", "NOTE_TRANSCRIBING_NOTE"),
    ("bll.brain.present", "", "RECORDING_STUCK_NOTE"),
    ("bll.brain.present", "", "LOCAL_ONLY_NOTE"),
    ("bll.brain.present", "", "KIND_CHANGED_NOTE"),
    ("bll.brain.present", "", "SHARE_LOCAL_ACTION"),
    ("bll.brain.present", "", "SHARED_DONE"),
    # 一处都不调的一行取值
    ("ui.widgets.brain.customer_editor", "ContactRow", "role_chips"),
    ("ui.widgets.brain.customer_editor", "ContactRow", "primary_button"),
    ("ui.widgets.brain.customer_editor", "ContactRow", "delete_button"),
    ("ui.widgets.brain.customer_editor", "ContactRow", "phone_unchecked"),
    ("ui.widgets.brain.customer_editor", "CustomerEditor", "nature_chips"),
    ("ui.widgets.brain.customer_editor", "ClickRow", "is_clickable"),
    ("ui.widgets.brain.visit_detail", "VisitDetail", "tab_bar"),
    ("ui.widgets.brain.visit_detail", "VisitDetail", "order_check_open"),
    ("ui.widgets.tab_strip", "TabStrip", "backdrop"),
    # 收成一份（choice_chips.FlowLayout）之后不该再有的第二份
    ("ui.widgets.brain.visit_list", "", "_FlowLayout"),
    # ---- 2026-10-05 D14：旧的转换规则迁移整条链删了 ----
    # 知识库「从文件导入」认旧格式那一支：预检窗、等人点、后台查冲突、把结果填回窗里
    ("activity.knowledge_pages_panel", "PagesPanel", "_import_legacy"),
    ("activity.knowledge_pages_panel", "PagesPanel", "_ask_legacy"),
    ("activity.knowledge_pages_panel", "PagesPanel", "_start_legacy_check"),
    ("activity.knowledge_pages_panel", "PagesPanel", "_on_legacy_checked"),
    ("activity.knowledge_pages_panel", "PagesPanel", "legacy_hook"),
    # ---- 2026-10-08 话术库撤了（与 AI 规矩重合）：AI 工具、知识库页签、导入时的播种 ----
    ("bll.ai.tools", "", "_search_remarks"),
    ("bll.ai.tools", "", "_add_remark_template"),
    ("bll.ai.tools", "", "_confirm_remark_template"),
    ("bll.remarks.backfill", "", "seed_templates_from_db"),
    ("activity.dict_activity", "DictActivity", "refresh_remarks"),
    ("activity.dict_activity", "DictActivity", "_build_remarks_tab"),
    # ---- 2026-10-14 若依弃用：读若依 CRM 的三个 AI 工具删了（用户「若依的工具全删」）----
    ("bll.ai.tools", "", "_sync_crm"),
    ("bll.ai.tools", "", "_get_customer_finance"),
    ("bll.ai.tools", "", "_get_receivables"),
    ("bll.ai.tools", "", "_finance_allowed"),
    # ---- 2026-10-14 若依弃用第二步：剩下读若依的代码全删（用户「若依相关的都可以删了」）----
    # 设置页「同步综合管理系统」那颗键（`bll/erp_link` 整个包见 GONE_MODULES）
    ("activity.settings_activity", "SettingsActivity", "_do_sync_crm"),
    # 只为若依云端图纸登记网址行的那一个（唯一调用方是 erp_link/drawings）
    ("bll.store.stores", "", "register_url_file"),
    # db.yaml 主机白名单里过渡期若依自建库那一行（整份名单只装着它）
    ("bll.auth.db_provision", "", "_ALLOWED_HOSTS"),
    # 给若依表印只读 GRANT / 试读用的两份表名单（`--no-ruoyi` 留作照收、什么都不改的兼容参数）
    ("tools.db_migrate_to_mysql", "", "RUOYI_READ_TABLES"),
    ("tools.db_migrate_to_mysql", "", "RUOYI_FINANCE_TABLES"),
    # ---- 2026-10-23 只用订单号（用户「把现有结构里的合同号和任务单号都弃用，只用订单号」）----
    # 不再出 LS 临时号：出号、补号、发号锁整套删了（没有 JX 号的单空着、界面写「未提供」）
    ("bll.store.order_ops", "", "generate_order_no"),
    ("bll.store.order_ops", "", "assign_order_no"),
    ("bll.store.order_ops", "", "assign_missing_order_nos"),
    ("bll.store.order_ops", "", "_number_lock"),
    ("bll.store.order_ops", "", "_NUMBER_LOCK"),
    ("bll.store.order_ops", "", "order_no_rule"),
    # JX 号只核形态，不再要求本库里先有
    ("bll.store.order_ops", "", "is_external_order_no"),
    ("bll.store.order_ops", "", "external_order_exists"),
    # 换号与按号找单改名：set_order_no / find_visible_order
    ("bll.store.order_ops", "", "rename_order_no"),
    ("bll.store.order_ops", "", "find_order_by_any_no"),
    # 单据号一起弃用
    ("bll.store.order_ops", "", "set_doc_no"),
    ("bll.store.order_ops", "", "normalize_doc_no"),
    # 按合同号找已有单的 upsert 换成只插入的 insert_order（合同上的合同号不读了）
    ("bll.store.stores", "", "upsert_order"),
)

#: 整个模块 / 脚本删掉的（2026-10-05 D14）。`bll.formats.rules_doc` 原先在 `GONE` 里钉着四个编辑件，模块删了改钉这里
GONE_MODULES = (
    "bll.knowledge.migrate_rules",
    "bll.knowledge.legacy_rule_hashes",
    "bll.formats.rules_doc",
    "ui.widgets.legacy_rules_dialog",
    "bll.remarks.library",
    "bll.remarks.seed",
    "bll.erp_link.finance",
    # 2026-10-14 若依弃用第二步：整个包删了（按 JX 号采用订单的 `adopt_order` 只碰本库，挪进了
    # `bll/store/order_ops.py`；别的全是读若依表的）
    "bll.erp_link",
    "bll.erp_link.customers",
    "bll.erp_link.drawings",
    "bll.erp_link.follow_ups",
    "bll.erp_link.orders",
    "bll.erp_link.sync",
    # 2026-11-05 待办三端互通：会后待办改由 `GET /api/todos` 一次取全部（`bll/todos/server_todos`），
    # 逐家客户翻复盘那一份（最多 30 家、没关联客户的备忘取不到）删了
    "bll.todos.meeting_todos",
    # 2026-12-09 ERP 助手插件弃用（12-08 全部电脑卸载）：电脑版代为更新浏览器扩展那一路与它的发版工具
    "bll.update.erp_extension",
    "tools.publish_erp_extension",
)
GONE_FILES = (
    "bll/knowledge/migrate_rules.py",
    "bll/knowledge/legacy_rule_hashes.py",
    "bll/formats/rules_doc.py",
    "ui/widgets/legacy_rules_dialog.py",
    "tools/make_legacy_rule_hashes.py",
    "tools/seed_remarks.py",
    "bll/erp_link/finance.py",
    "tests/test_finance.py",
    "bll/erp_link/__init__.py",
    "bll/erp_link/customers.py",
    "bll/erp_link/drawings.py",
    "bll/erp_link/follow_ups.py",
    "bll/erp_link/orders.py",
    "bll/erp_link/sync.py",
    "tests/test_erp_link.py",
    "bll/todos/meeting_todos.py",
    "bll/update/erp_extension.py",
    "tools/publish_erp_extension.py",
    "tests/test_erp_extension_update.py",
    "tests/test_erp_extension_update_offscreen.py",
)


@pytest.mark.parametrize("module, owner, name", GONE,
                         ids=[f"{m}.{o + '.' if o else ''}{n}" for m, o, n in GONE])
def test_deleted_names_stay_deleted(module: str, owner: str, name: str) -> None:
    mod = importlib.import_module(module)
    holder = getattr(mod, owner) if owner else mod
    assert not hasattr(holder, name), f"{module}.{owner + '.' if owner else ''}{name} 又回来了"


def test_the_drawing_text_digest_module_is_gone() -> None:
    """「AI 整理图内文字」（bll/dwg/text_digest.py）：唯一的调用方是 2026-09-06 删掉的图纸页。"""
    assert importlib.util.find_spec("bll.dwg.text_digest") is None
    assert not (ROOT / "bll" / "dwg" / "text_digest.py").exists()


def _spec(module: str):
    """`find_spec("a.b.c")` 会先导入 `a.b`；整个包删了时它抛 ModuleNotFoundError——那也算「没了」。"""
    try:
        return importlib.util.find_spec(module)
    except ModuleNotFoundError:
        return None


@pytest.mark.parametrize("module", GONE_MODULES)
def test_deleted_modules_stay_deleted(module: str) -> None:
    assert _spec(module) is None, f"{module} 又回来了"


@pytest.mark.parametrize("rel", GONE_FILES)
def test_deleted_files_stay_deleted(rel: str) -> None:
    assert not (ROOT / rel).exists(), f"{rel} 又回来了"


def test_the_panel_no_longer_keeps_the_preview_window_state() -> None:
    """预检窗那几格实例状态（开着的那一扇、它摆的预检、AI 那一步的批次号、离屏用例看的那一扇）随 D14 一起删了：
    它们是 `__init__` 里赋的，`GONE` 那张按类查的名单逮不到，这里按源码查。"""
    import re

    src = (ROOT / "activity" / "knowledge_pages_panel.py").read_text(encoding="utf-8")
    for pattern in (r"self\._legacy_dialog", r"self\._legacy_preview", r"self\._legacy_key",
                    r"last_legacy_dialog", r"LegacyRulesDialog", r"import migrate_rules",
                    r"migrate_rules\.", r"\*\.erpfrules\.md"):
        assert not re.search(pattern, src), pattern
