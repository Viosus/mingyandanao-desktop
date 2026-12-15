"""铁律 5 护栏：界面上一律纯文字，禁 emoji、禁图形记号、禁 Markdown 记号。

这条护栏是 2026-08-28 补的——当天写设置页时，我自己在说明文案里写了
`系统**只读扫描**`，Markdown 星号原样显示在界面上。提示词里禁过、代码层给模型
输出加过净化闸门（bll/ai/sanitize.py），唯独**我们自己手写的界面文案**没人管。

做法：把每个页面建出来，遍历所有可见控件的文字（QLabel/QPushButton/QCheckBox 的
text、占位符、tooltip），逐字符查违禁区段。运行时扫比正则扫源码准——源码里
docstring、给模型的提示词、正则表达式里出现星号都是正常的。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QComboBox,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
)
from tests import probes_shell as ps
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

#: emoji 与图形记号的 Unicode 区段。
#: 中文标点、全角空格、书名号这些排版字符**不在其列**——它们是正常中文文案。
_PICTOGRAPH_RANGES = (
    (0x1F000, 0x1FAFF),   # emoji、麻将牌、扑克、各类象形符号
    (0x2190, 0x21FF),     # 箭头
    (0x2460, 0x24FF),     # 带圈数字与字母
    (0x2500, 0x257F),     # 制表符
    (0x25A0, 0x25FF),     # 几何图形（■▲●◆）
    (0x2600, 0x27BF),     # 杂项符号与装饰符号（☀★✓✗✦）
    (0x2B00, 0x2BFF),     # 杂项符号与箭头
    (0xFE0F, 0xFE0F),     # emoji 变体选择符
)

#: Markdown 记号：出现在界面文案里就是事故（Qt 不会把它渲染成格式）
_MARKDOWN_MARKERS = ("**", "##", "```", "|---", "- [ ]", "- [x]")

_PAGE_CLASSES = (
    # 首页 2026-09-24 明言大脑电脑版改版新加（启动就落在这一页）
    ("activity.home_activity", "HomeActivity"),
    ("activity.chat_activity", "ChatActivity"),
    ("activity.orders_activity", "OrdersActivity"),
    ("activity.check_activity", "CheckActivity"),
    ("activity.pricing_activity", "PricingActivity"),
    ("activity.deliver_activity", "DeliverActivity"),
    ("activity.dict_activity", "DictActivity"),
    ("activity.settings_activity", "SettingsActivity"),
    ("activity.about_activity", "AboutActivity"),
    # 客户与会话记录 2026-09-25 P8a（conftest 断网：建起来显示的是屏蔽原因那一态）
    ("activity.customers_activity", "CustomersActivity"),
    ("activity.meetings_activity", "MeetingsActivity"),
    # 整理页 2026-09-25 补进名单：那段「做订单和合同要哪种格式」的话从常显 QLabel 挪成了
    # 「要转的文件」框的悬停提示，悬停一样是人看得见的文字，得扫到
    ("activity.format_activity", "FormatActivity"),
    # 侧栏「待办」页 2026-10-12
    ("activity.todos_activity", "TodosActivity"),
    # 侧栏「车间」页 2026-12-02 车间草稿本
    ("activity.shop_activity", "ShopActivity"),
)


def _pictograph_in(text: str) -> str:
    for ch in text:
        code = ord(ch)
        if any(lo <= code <= hi for lo, hi in _PICTOGRAPH_RANGES):
            return ch
    return ""


def _visible_texts(root) -> list[tuple[str, str]]:
    """(来源描述, 文字) 列表。占位符与 tooltip 也算——用户一样看得见。"""
    out: list[tuple[str, str]] = []
    for kind, widgets in (
        ("文字", root.findChildren(QLabel)),
        ("按钮", root.findChildren(QPushButton)),
        ("勾选", root.findChildren(QCheckBox)),
    ):
        for w in widgets:
            if w.text():
                out.append((f"{kind}", w.text()))
    for w in root.findChildren(QLineEdit):
        if w.placeholderText():
            out.append(("占位符", w.placeholderText()))
    for w in root.findChildren(QPlainTextEdit):
        if w.placeholderText():
            out.append(("占位符", w.placeholderText()))
    for w in root.findChildren(QComboBox):
        for i in range(w.count()):
            out.append(("下拉项", w.itemText(i)))
    for w in root.findChildren(object):
        tip = getattr(w, "toolTip", None)
        if callable(tip):
            text = tip()
            if text:
                out.append(("悬停提示", text))
        # 读屏名也算：图标键上不写字，那两三个字全放在这里（2026-09-26 文字键换图标键那一轮
        # 放了四十来个），读屏读出来的就是它
        name = getattr(w, "accessibleName", None)
        if callable(name):
            text = name()
            if text:
                out.append(("读屏名", text))
    return out


def _offenders(pairs) -> list[str]:
    """(来源描述, 文字) 里违反铁律 5 的那几条，逐条说清是哪个字、哪个记号。"""
    out: list[str] = []
    for where, text in pairs:
        if not text:
            continue
        bad = _pictograph_in(text)
        if bad:
            out.append(f"{where}「{text[:40]}」含图形记号 {bad!r}")
        for marker in _MARKDOWN_MARKERS:
            if marker in text:
                out.append(f"{where}「{text[:40]}」含 Markdown 记号 {marker!r}")
    return out


@every_row(("module", "cls"), _PAGE_CLASSES)
def test_page_text_is_plain(module: str, cls: str) -> None:
    import importlib

    page = getattr(importlib.import_module(module), cls)()
    offenders = _offenders(_visible_texts(page))
    assert not offenders, f"{cls} 违反铁律 5：\n" + "\n".join(offenders)


def test_shell_text_is_plain(tmp_path) -> None:
    """壳层自己的文案：侧栏（导航项、阶段角标、头像块、两个菜单）、内容区顶栏、底部状态条。

    原先扫的是顶部阶段条 + 阶段底栏（`test_stage_bar_and_footer_text_is_plain`）。
    2026-09-24 改版阶段条退休，阶段状态挂到侧栏角标上、返回键进了内容区顶栏、时钟进了底部状态条，
    所以改成建一个**真的** MainWindow、扫它的壳层几件。阶段状态喂两种：空库与
    真库算出来的「卡在核对」（红角标）——角标上的字是 `bll.workflow.stages` 算出来的，
    只有喂进去才扫得到。2026-09-28 阶段底栏整条去掉、角标不再有悬停（铁律 12），
    卡住只剩侧栏展开时角标上那几个字。
    菜单项不是控件文字，`_visible_texts` 扫不到，单独取；头像块下面那行小字是画出来的，也单独取。
    """
    from activity.main_window import MainWindow
    from bll.store import db as db_mod
    from bll.workflow.stages import stage_states

    conn = db_mod.connect(":memory:")
    fresh = stage_states(conn)
    conn.close()

    conn = db_mod.connect(str(tmp_path / "t.db"))
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT1','冠鲁')")
    conn.execute("INSERT INTO contracts(order_id, contract_no) VALUES(1,'HT1')")
    conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(1,'歇甲庄')")
    rid = int(conn.execute(
        "INSERT INTO check_runs(order_id, passed, summary, checked_rules_json)"
        " VALUES(1, 0, '结论', '[]')").lastrowid)
    for _ in range(3):
        conn.execute(
            "INSERT INTO check_findings(check_run_id, severity, rule_id, message)"
            " VALUES(?, 'error', 'r', '对不上')", (rid,))
    conn.commit()
    blocked = stage_states(conn)
    conn.close()

    win = MainWindow()
    found: list[tuple[str, str]] = []

    def scan() -> None:
        sidebar = win._sidebar                                        # noqa: SLF001
        for part in (sidebar, win._content_header,                    # noqa: SLF001
                     win._footer, getattr(win._chat, "_header", None)):  # noqa: SLF001
            if part is not None:
                found.extend(_visible_texts(part))
        found.append(("头像", ps.account_text(sidebar)))
        found.append(("头像小字", ps.account_detail(sidebar)))
        menus = [sidebar._build_nav_menu(k) for k in sidebar.buttons]    # noqa: SLF001
        menus.append(sidebar._build_account_menu())                      # noqa: SLF001
        for menu in menus:
            for act in menu.actions():
                found.append(("菜单项", act.text()))
                found.append(("菜单悬停", act.toolTip()))

    try:
        # 阶段底栏 2026-09-28 整条去掉（铁律 12）；卡住只剩侧栏的红角标。展开侧栏，角标上的字才摆出来
        win._sidebar.set_collapsed(False)                                 # noqa: SLF001
        for states in (fresh, blocked):
            win._sidebar.set_states(states)                               # noqa: SLF001
            scan()
        assert any("错误" in text for _w, text in found), "卡住的角标没扫到"
        # 换个样子再扫一遍：侧栏收成图标轨（悬停是名字）、AI 栏开着、返回键能点
        win._sidebar.set_collapsed(True)                                  # noqa: SLF001
        win.open_ai_panel(focus=False)
        win._go("check")                                                  # noqa: SLF001
        scan()
    finally:
        win.close()

    offenders = _offenders(found)
    assert not offenders, "壳层违反铁律 5：\n" + "\n".join(offenders)


def test_the_guard_actually_catches_things() -> None:
    """守卫本身要能逮住东西，否则它是个摆设。"""
    assert _pictograph_in("已完成 ✅") == "✅"
    assert _pictograph_in("警告 ⚠️")
    assert _pictograph_in("→ 下一步")
    assert _pictograph_in("正常的中文，含「书名号」与全角空格　") == ""
    assert _pictograph_in("含 ASCII 星号 * 和括号（）") == ""


def test_the_scan_reads_accessible_names() -> None:
    """读屏名也在射程里：图标键上不写字，那几个字全在 accessibleName 里，漏扫等于没扫。"""
    from PySide6.QtWidgets import QPushButton, QWidget

    root = QWidget()
    btn = QPushButton("", root)
    btn.setAccessibleName("删除 ✗")
    assert any(where == "读屏名" and text == "删除 ✗" for where, text in _visible_texts(root))
    assert _offenders(_visible_texts(root))


# ---------------------------------------------------------------- 页面清单之外的几扇窗

def _pdf_rotate_dialog(tmp_path):
    from ui.widgets.pdf_rotate_dialog import PdfRotateDialog

    # 走「没有这份文件」那条路：预览渲不出来、窗上说为什么——那几句也是给人看的
    return PdfRotateDialog(tmp_path / "没有这一份.pdf")


def _image_viewer(_tmp_path):
    from ui.widgets.image_viewer import ImageViewer

    return ImageViewer()


def _quick_switcher(_tmp_path):
    from ui.widgets.quick_switcher import QuickSwitcher

    return QuickSwitcher(pages=[], run_search=False)


def _customer_sync_dialog(_tmp_path):
    from ui.widgets.brain.customer_sync_dialog import CustomerSyncDialog, demo_snapshot

    # 五个页签都有内容的那一份：勾选、下拉、表头、页签名、上下两行数据一并扫（2026-10-03 双端同步）
    return CustomerSyncDialog(None, demo_snapshot())


# 导入旧转换规则的预检窗（2026-10-04）2026-10-05 随旧规则迁移整条链删了（D14），这里的那一扇跟着拿掉


def _inbox_excuse_dialog(_tmp_path):
    from ui.widgets.inbox_excuse_dialog import InboxExcuseDialog, demo_kwargs

    # 资源页「AI收件箱」页签的「不算缺」小窗（2026-10-04）：示例数据（不连库、不调模型），「以后都不算缺」那一档摊开
    dlg = InboxExcuseDialog(None, **demo_kwargs())
    ps.pick_rule_mode(dlg)
    return dlg


def _inbox_items_dialog(_tmp_path):
    from ui.widgets.inbox_items_dialog import InboxItemsDialog, demo_kwargs

    # 资源页「AI收件箱」页签的「检查项」窗（2026-10-14 收件检查项）：示例数据（不连库、不调模型）
    return InboxItemsDialog(None, **demo_kwargs())


def _inbox_item_edit_dialog(_tmp_path):
    from ui.widgets.inbox_items_dialog import InboxItemEditDialog, demo_kwargs

    # 「检查项」窗里新加 / 改一项的那一扇：改的是示例里本厂加的那一项（单选、带怎么认），条件挑上一道单选题
    kw = demo_kwargs()
    row = kw["rows"][-1]
    dlg = InboxItemEditDialog(None, controls=[("transport", "运输方式", ("客户自提", "我司送货（附位置）"))],
                              item=row.item, own_key=row.key)
    dlg.when.setCurrentIndex(1)
    return dlg


def _work_mode_dialog(_tmp_path):
    from bll.ai.tools import TOOL_GROUPS
    from ui.widgets.work_mode_dialog import WorkModeDialog

    # 「改工作模式」那一扇（2026-10-16）：带着一份填好的，窗底那一行存不进去的原因也摆出来一起扫
    groups = [(key, entry[0]) for key, entry in TOOL_GROUPS.items()]
    dlg = WorkModeDialog(None, groups=groups, can_mine=True, can_share=True,
                         initial={"name": "出报价", "instructions": "先查价目表再算", "groups": ["pricing"],
                                  "strong": True, "shared": True},
                         on_save=lambda draft: (False, "已经有叫「出报价」的工作模式了，没存。"))
    dlg._save()                                                   # noqa: SLF001
    return dlg


def _kb_sort_dialog(_tmp_path):
    from activity.kb_sort_dialog import KbSortDialog
    from bll.knowledge import classify, sorting
    from bll.knowledge.model import Page

    # 知识库「整理分类」的审核窗（2026-11-08）：一棵有两个文件夹的树、两条建议（一条放进已有的、一条放进新建的），
    # 窗底下「应用选中」没成的那一句也摆出来一起扫
    shelf = classify.Shelf(ok=True, folders={
        1: classify.Folder(id=1, section="pages", parent_id=0, name="工艺", name_key="工艺"),
        2: classify.Folder(id=2, section="pages", parent_id=1, name="钢化", name_key="钢化")})
    a = Page(slug="a", title="钢化炉参数", body="正文。", id="db:1", db_id=1)
    b = Page(slug="b", title="木箱怎么钉", body="正文。", id="db:2", db_id=2)
    items = [sorting.Suggestion(page=a, ref=a.id, title=a.title, current_folder=0, current_path="未分类",
                                current_tags=(), folder=("工艺", "钢化"), folder_id=2, new=False, tags=("钢化",),
                                prefill=("钢化",), changed=True),
             sorting.Suggestion(page=b, ref=b.id, title=b.title, current_folder=0, current_path="未分类",
                                current_tags=(), folder=("包装",), folder_id=None, new=True, tags=("木箱",),
                                prefill=("木箱",), changed=True)]
    dlg = KbSortDialog(None, items, shelf=shelf, section="pages", new_paths=[("包装",)],
                       apply=lambda choices: (False, "公司库里还没有存知识库文件夹与标签的那两张表，存不进去。"))
    dlg.apply_btn.click()
    return dlg


def _shop_crew_dialog(_tmp_path):
    from ui.widgets.shop_crew_dialog import ShopCrewDialog

    # 车间名单窗（2026-12-02）：两个人、四道工序，窗底下保存的结果也摆出来一起扫
    dlg = ShopCrewDialog([{"username": "w1", "name": "王师傅", "role": "worker", "steps": ["钢化"], "active": True},
                          {"username": "p1", "name": "李排单", "role": "planner", "steps": [], "active": True}],
                         ["切割", "磨边", "钢化", "中空"], admin=False)
    dlg.show_results(["王师傅：钢化、中空。"])
    return dlg


def _shop_pin_dialog(_tmp_path):
    from ui.widgets.shop_pin_dialog import ShopPinDialog

    # 指定图纸窗（2026-12-02）：一张单两行、两页图纸（一页哪张任务单都没用上）
    return ShopPinDialog(task_no="JX260801004.1",
                         rows=[{"key": "r1", "seq": 1, "glass_no": "BL-01", "w": 1000, "h": 2000},
                               {"key": "r2", "seq": 2, "glass_no": "", "w": None, "h": 2000}],
                         pages=[{"key": "dp1", "file": "加工图.dwg", "page": 1, "title": "BLJG-201", "unused": False},
                                {"key": "dp2", "file": "加工图.dwg", "page": 2, "title": "", "unused": True}],
                         pins={"rows": {"JX260801004.1": {"r1": ["dp1"]}}, "sheets": {}, "none": [], "all": False})


def _template_mark_dialog(_tmp_path):
    from bll.formats import template_mark as tm
    from tests.test_template_mark import _blank
    from ui.widgets.template_mark_dialog import TemplateMarkDialog

    # 出单格式的标记窗（2026-12-03）：一张「别家样子」的空白订单，程序认过一遍、不交给模型
    wb = _blank()
    return TemplateMarkDialog(wb, tm.propose(wb), key="tpl-0000abcd", name="别家订单", base="order", ask_model=False)


_DIALOG_BUILDERS = (
    ("PdfRotateDialog", _pdf_rotate_dialog),
    ("TemplateMarkDialog", _template_mark_dialog),
    ("ShopCrewDialog", _shop_crew_dialog),
    ("ShopPinDialog", _shop_pin_dialog),
    ("ImageViewer", _image_viewer),
    ("QuickSwitcher", _quick_switcher),
    ("CustomerSyncDialog", _customer_sync_dialog),
    ("InboxExcuseDialog", _inbox_excuse_dialog),
    ("InboxItemsDialog", _inbox_items_dialog),
    ("InboxItemEditDialog", _inbox_item_edit_dialog),
    ("WorkModeDialog", _work_mode_dialog),
    ("KbSortDialog", _kb_sort_dialog),
)


@every_row(("name", "build"), _DIALOG_BUILDERS, ids=[n for n, _b in _DIALOG_BUILDERS])
def test_dialog_text_is_plain(name: str, build, tmp_path) -> None:
    """页面清单扫不到的几扇现建现弹的窗与查看器：文字、悬停、读屏名、窗口标题、列表项一并扫。
    2026-09-26 文字键换图标键那一轮把四十来个标签放进了读屏名，这几扇窗里就有一批。"""
    from PySide6.QtWidgets import QListWidget

    widget = build(tmp_path)
    try:
        found = _visible_texts(widget)
        found.append(("窗口标题", widget.windowTitle()))
        for lst in widget.findChildren(QListWidget):
            for i in range(lst.count()):
                found.append(("列表项", lst.item(i).text()))
        assert any(text for _where, text in found), f"{name} 一个字都没扫到，这条用例什么都证明不了"
        offenders = _offenders(found)
    finally:
        widget.close()
    assert not offenders, f"{name} 违反铁律 5：\n" + "\n".join(offenders)
