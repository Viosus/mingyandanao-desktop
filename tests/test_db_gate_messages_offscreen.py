"""公司库连不上（没登录）时，各页要说出真原因——不许「点了没反应」，也不许说成「没有文件 / 共 0 条」。

2026-09-15 起公司库要登录才连（`db.company_db_login_gate`，388d6f8），0.6.7 / 0.6.8 已带着它发到真机。
在此之前 `db.connect()` 只在磁盘坏掉时才抛，全仓 20 个文件里 `except OSError: return []` 那类分支
从没被走到过；现在「没登录」是最常见的情况。两轮扫描（71 处疑似）之后归我的这几处，每处一条：
把 `db.connect` 换成抛 DbUnavailable，断言用户 / 模型看到的那句话里带着原因。

覆盖：表格右键菜单的兜底、快速跳转（2026-09-24 接替索引栏）、记录库三个槽、表单流两处、交付页 apply_params、
词典页 apply_params 三个页签、格式页三条 DXF 出口的「没登记」提示
（读图纠错四个槽 + apply_params 那一条 2026-09-28 随那一页删掉）、
接单页 12 个裸 `db.connect()` 的槽 + 3 处「列不出却说没有」（erpf-44 2026-09-15 接手）。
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

from PySide6.QtWidgets import QApplication  # noqa: E402

REASON = "这台机器还没登录过公司账号。公司数据库要登录之后才能连。"


@pytest.fixture
def gate(monkeypatch):
    """把 db.connect 换成抛 DbUnavailable（原因 = 闸门那句）。"""
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    _app = QApplication.instance() or QApplication([])

    def refuse(*_a, **_k):
        raise DbUnavailable(REASON)

    monkeypatch.setattr(db, "connect", refuse)
    return _app


#: 这一模块造出来的页面，每条用例跑完当场收掉（见 `_release_pages`）
_MADE: list = []


def _made(page):
    _MADE.append(page)
    return page


@pytest.fixture(autouse=True)
def _release_pages():
    """用完的页面在 Qt 这边当场删干净：等名下的工作线程停下，deleteLater，再立刻处理 DeferredDelete。

    不删就留给 Python 的循环 GC，而 GC 哪一刻触发说不准——2026-09-28 复核实测它在后面别的模块
    某条用例的 showEvent 里触发，析构一张表时去调 RowMenu.eventFilter，那时 RowMenu 的
    __dict__ 已被 GC 清空，报 `'RowMenu' object has no attribute '_table'`。
    光 processEvents 不处理 DeferredDelete，要显式送一遍。
    """
    yield
    if not _MADE:
        return
    from PySide6.QtCore import QCoreApplication, QEvent, QThread

    for w in _MADE:
        try:
            for t in w.findChildren(QThread):
                t.wait(30000)
            w.deleteLater()
        except RuntimeError:
            pass            # 已经被 Qt 收掉了
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ---------------------------------------------------------------- 表格右键菜单的兜底

def test_row_menu_run_surfaces_db_reason_instead_of_generic_retry(gate) -> None:
    from PySide6.QtWidgets import QTableWidget
    from ui.widgets.table_menu import install_row_menu

    table = QTableWidget(1, 1)
    said = []
    menu = install_row_menu(table, kind="file", label="x", row_getter=lambda i: {"id": 1},
                            on_result=said.append)

    def handler(rows):
        from bll.store import db
        db.connect()

    menu._run(handler, [{"id": 1}])                                # noqa: SLF001
    assert said and REASON in said[-1], said
    assert "请重试" not in said[-1]                                 # 重试一百次也一样


# ---------------------------------------------------------------- 快速跳转（接替退休的索引栏）

def test_quick_switcher_says_why_instead_of_nothing_found(gate) -> None:
    """索引栏 2026-09-24 退休，它的「客户到合同」树与搜索框进了 Ctrl+K 快速跳转。原先锁的是
    「索引栏打不开库要说出原因」，搬过来锁同一件事：**列不出 ≠ 没有**——没登录时不许说
    「没有找到和某某相关的东西」，要说「列不出来：原因」。

    查询层 `search_local` 某一组查不出来的那条在 `tests/test_quick_search.py`；这里走的是
    **库压根连不上**那一支（工作线程 `db.connect()` 就抛），一路到对话框上那行字。
    """
    from ui.widgets.quick_switcher import QuickSwitcher, _LocalSearchWorker

    dlg = QuickSwitcher(run_search=False)
    dlg._input.setText("冠鲁")                                     # noqa: SLF001
    worker = _LocalSearchWorker(dlg._seq, "冠鲁", 6)               # noqa: SLF001
    got = []
    worker.done.connect(lambda seq, hits, problems: got.append(problems))
    worker.done.connect(dlg._on_done)                              # noqa: SLF001
    worker.run()                                                   # 直接跑线程体，不 start
    assert got and any(REASON in p and "列不出来" in p for p in got[-1]), got

    note = dlg._note                                               # noqa: SLF001
    assert not note.isHidden() and REASON in note.text() and "列不出来" in note.text()
    assert not any("没有找到" in t for t in dlg.all_texts()), dlg.all_texts()
    dlg.deleteLater()


# ---------------------------------------------------------------- 记录库

def test_kb_save_and_delete_say_why(gate, monkeypatch) -> None:
    from activity.kb_activity import KbActivity

    page = _made(KbActivity())
    page._exec_dialogs = False                                     # noqa: SLF001
    page._title.setText("t")                                       # noqa: SLF001
    page._body.setPlainText("b")                                   # noqa: SLF001
    page._save()                                                   # noqa: SLF001 - 原先这里直接抛
    assert REASON in page._hint.text()                             # noqa: SLF001
    said = page._menu_delete([{"id": 1}])                          # noqa: SLF001
    assert REASON in said


# ---------------------------------------------------------------- 交付页

def test_deliver_apply_params_does_not_claim_no_exports(gate) -> None:
    from activity.deliver_activity import DeliverActivity

    page = _made(DeliverActivity())
    page.refresh()
    said = page.apply_params({})
    assert REASON in said
    assert "还没有导出记录" not in said


# ---------------------------------------------------------------- 词典页三个页签的 apply_params

@pytest.mark.parametrize("tab,bad", [
    ("remarks", "没有匹配"),
    ("skills", "共 0 条"),
    ("normalize", "共 0 条"),
])
def test_dict_apply_params_says_why_per_tab(gate, tab, bad) -> None:
    from activity.dict_activity import DictActivity

    page = _made(DictActivity())
    page._exec_dialogs = False                                     # noqa: SLF001
    said = page.apply_params({"tab": tab, "keyword": "充氩气"})
    assert REASON in said, said
    assert bad not in said, said


# ---------------------------------------------------------------- 格式页

def test_format_dxf_exports_say_they_were_not_registered(gate, monkeypatch, tmp_path) -> None:
    """连不上库照样能导，但「没登记进档案」得说出来。"""
    from activity.format_activity import FormatActivity
    import bll.formats.exporters as ex

    out = tmp_path / "x.dxf"
    out.write_bytes(b"0")
    monkeypatch.setattr(ex, "export_underlay_dxf", lambda src, conn=None: (str(out), "描图底已生成"))
    page = _made(FormatActivity())
    page._exec_dialogs = False                                     # noqa: SLF001
    # 2026-09-16 起按内容判档（用户「不要让后缀影响功能」）：得是一张**真**图片，
    # 一个不存在的 a.png 现在会如实回「找不到文件」——那是对的，但不是这条用例要验的
    from PIL import Image

    png = tmp_path / "a.png"
    Image.new("RGB", (8, 8), "white").save(png, format="PNG")
    page._source_path = str(png)                                   # noqa: SLF001
    page._export_underlay()                                        # noqa: SLF001
    text = page._hint.text()                                       # noqa: SLF001
    assert "描图底已生成" in text and "没登记进档案" in text and REASON in text


def test_format_recognize_worker_reports_db_reason(gate, monkeypatch, tmp_path) -> None:
    """识别 worker：连不上库不再是「识别时出错了，请重试」。"""
    from activity import format_activity as fa

    # 按内容判档之后，b"x" 改名叫 .png 不再算图片（2026-09-16）——要一张真 PNG
    from PIL import Image

    img = tmp_path / "p.png"
    Image.new("RGB", (8, 8), "white").save(img, format="PNG")
    got = []
    w = fa._RecognizeWorker(str(img))                              # noqa: SLF001
    w.done.connect(lambda table, err: got.append((table, err)))
    w.run()                                                        # 直接跑线程体，不 start
    assert got and got[-1][0] is None
    assert REASON in got[-1][1] and "请重试" not in got[-1][1]


# ---------------------------------------------------------------- 表单流

def test_form_flow_generate_says_db_not_file(gate) -> None:
    """DbUnavailable 是 OSError 子类，原先落进「文件写不出去」——原因对、标签错。"""
    from activity.form_flow import FormFlowMixin

    class Card:
        def __init__(self): self.text = ""
        def set_result(self, t): self.text = t

    class Spec:
        key, order_id, title = "order", 7, "订单"

    class Host(FormFlowMixin):
        def __init__(self):
            self._form_cards = {"order": Card()}
            self._added = []
        def _add(self, w): self._added.append(w)

    h = Host()
    h._do_generate(Spec(), {}, True)                               # noqa: SLF001
    assert REASON in h._form_cards["order"].text                    # noqa: SLF001
    assert "文件写不出去" not in h._form_cards["order"].text         # noqa: SLF001


# ---------------------------------------------------------------- 对话页四个槽

def test_chat_page_buttons_say_why(gate, monkeypatch) -> None:
    """开始新会话 / 维护会话 / 重命名 / 删除：服务层 _connect() 抛 DbUnavailable 时按钮不能无声。"""
    from PySide6.QtWidgets import QInputDialog, QListWidgetItem
    from activity.chat_activity import ChatActivity
    from bll.store.dbapi import DbUnavailable

    page = _made(ChatActivity())
    page._exec_dialogs = False                                     # noqa: SLF001

    class Svc:
        def create_session(self, *a, **k): raise DbUnavailable(REASON)
        def rename_session(self, *a, **k): raise DbUnavailable(REASON)
        def load_history(self, *a, **k): raise DbUnavailable(REASON)
        def count_turns(self, *a, **k): raise DbUnavailable(REASON)
        def delete_session(self, *a, **k): raise DbUnavailable(REASON)

    page._service = Svc()                                          # noqa: SLF001
    page._hint.setText("")                                         # noqa: SLF001
    page._new_session()                                            # noqa: SLF001
    assert REASON in page._hint.text()                             # noqa: SLF001

    page._hint.setText("")                                         # noqa: SLF001
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("新名字", True)))
    item = QListWidgetItem("旧名字")
    page._rename_session(3, item)                                  # noqa: SLF001
    assert REASON in page._hint.text() and item.text() == "旧名字"  # noqa: SLF001

    page._hint.setText("")                                         # noqa: SLF001
    page._delete_session(3, item)                                  # noqa: SLF001 - count_turns 先抛，确认框都不弹
    assert REASON in page._hint.text()                             # noqa: SLF001

    page._hint.setText("")                                         # noqa: SLF001
    monkeypatch.setattr("bll.auth.maintenance.is_configured", lambda: True)
    monkeypatch.setattr("bll.auth.maintenance.verify_passphrase", lambda t: (True, ""))
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("口令", True)))
    page._new_maintenance_session()                                # noqa: SLF001
    assert REASON in page._hint.text()                             # noqa: SLF001


# ---------------------------------------------------------------- 设置页「模型」分组

def test_settings_model_group_mentions_the_gate(gate, monkeypatch) -> None:
    from activity.settings_activity import SettingsActivity
    from bll.store import db

    monkeypatch.setattr(db, "connection_status", lambda: {
        "engine": "mysql", "cloud": False,
        "reason": "配置指向公司云数据库，但还连不上：" + REASON})
    page = _made(SettingsActivity())
    page._exec_dialogs = False                                     # noqa: SLF001
    page._refresh_model()                                          # noqa: SLF001
    from PySide6.QtWidgets import QLabel

    grid = page._model_grid                                        # noqa: SLF001 - QGridLayout，格子是 QLabel
    texts = []
    for i in range(grid.count()):
        w = grid.itemAt(i).widget()
        if isinstance(w, QLabel):
            texts.append(w.text())
    joined = chr(10).join(texts)
    assert REASON in joined, joined
    assert "待上云数量读不出来" in joined


# ---------------------------------------------------------------- 接单页（erpf-44 接手的 15 处）

def _orders_page_under_gate():
    """接单页在闸门下：refresh 连不上，表全空、`_db_why` 记着原因；手工锁定一单（current_order_id 认点中的行）。"""
    from activity.orders_activity import OrdersActivity

    page = _made(OrdersActivity())
    page._exec_dialogs = False                                     # noqa: SLF001
    page._confirm_dialogs = False                                  # noqa: SLF001
    page.refresh()
    assert page._db_why == REASON                                  # noqa: SLF001 - refresh 记原因
    page._order_rows = [{"id": 1, "contract_no": "LS260915001"}]   # noqa: SLF001
    # 锁定一单：2026-09-28 起当前单 = 点进去的那个文件夹（`_folder_key`），单击选中不再算数
    page._folder_key = 1                                           # noqa: SLF001
    return page


def test_orders_page_lists_nothing_but_never_says_there_is_nothing(gate) -> None:
    """B 类三处：列不出 ≠ 没有。原先分别说「文件页签里没有文件」「库里还没有合同号，先点新建」
    「订单台账还是空的，库里没有单据」——最后一句回给 AI，模型会原样转述。"""
    page = _orders_page_under_gate()

    said = page.sync_files_to_cloud()
    assert REASON in said and "没有文件" not in said

    page._folder_key = None                                        # noqa: SLF001 - 没锁单才会去挑
    assert page._pick_target_order() == (None, False)              # noqa: SLF001
    assert REASON in page._hint.text() and "新建合同号" not in page._hint.text()   # noqa: SLF001

    said = page.apply_params({})
    assert REASON in said and "库里没有单据" not in said
    said = page.apply_params({"customer": "甲公司", "order_no": "JX-1"})
    assert REASON in said and "库里没有" not in said               # 「库里没有叫甲公司的客户」也是假话
    said = page.apply_params({"keyword": "JX-1"})
    assert REASON in said and "没找到" not in said
    # 列表那一遍连上了、按关键词定位那一下才断（`_locate_task_sheet` 自己那条路）：同样不说「没找到」
    page._folder_key = None                                        # noqa: SLF001
    page._db_why = ""                                              # noqa: SLF001
    said = page.apply_params({"keyword": "JX-1"})
    assert said.startswith("已打开资源页，没能按「JX-1」定位：") and REASON in said, said
    assert "没找到" not in said


@pytest.mark.parametrize("name, call", [
    ("sync_files_to_cloud", lambda p: (setattr(p, "_files", [{"id": 1, "file_name": "a.xls"}]),
                                       p.sync_files_to_cloud())[1]),
    ("_change_doc_kind", lambda p: p._change_doc_kind([{"id": 1}], "contract")),           # noqa: SLF001
    ("set_doc_no", lambda p: p.set_doc_no("S001")),
    ("delete_current_order", lambda p: p.delete_current_order()),
    ("_delete_order_rows", lambda p: p._delete_order_rows([{"id": 1}])),                  # noqa: SLF001
    ("bind_files_to", lambda p: p.bind_files_to(1, [1])),
    ("_delete_files", lambda p: p._delete_files([1])),                                     # noqa: SLF001
    # bind_chat_to / _delete_chat / _delete_rows 随那两张建着不挂的表 2026-10-04 D2 删了
])
def test_orders_page_slots_do_not_raise_and_say_why(gate, name, call) -> None:
    """A 类：这些槽原先 `db.connect()` 裸着，没登录时异常只进 stderr、按钮无声。现在不抛、原因上提示条，
    也进返回值（`_change_doc_kind` / `set_doc_no` 是 AI 也走的路，模型要拿到原因）。"""
    page = _orders_page_under_gate()
    said = call(page)
    assert isinstance(said, str) and REASON in said, (name, said)
    assert REASON in page._hint.text(), name                       # noqa: SLF001


def test_orders_page_catches_before_opening_a_dialog(gate) -> None:
    """「填单据号」是先查库再弹框：原先在弹出之前就抛，点了什么都不出现。
    要在 `_exec_dialogs=True` 下验——接在弹框之前，所以弹框根本到不了。
    （任务单表右键「移动」原先也在这里验，那张表 2026-10-04 D2 删了。）"""
    page = _orders_page_under_gate()
    page._exec_dialogs = True                                      # noqa: SLF001
    said = page.doc_no_dialog()
    assert REASON in said and "没有指定单据号" not in said
    assert REASON in page._hint.text()                             # noqa: SLF001


# ---------------------------------------------------------------- 主窗口：补传 worker 与阶段角标

def test_blob_sweep_reports_that_it_could_not_run(gate) -> None:
    """没登录时补传跑不起来，原先吞成 (0, 0, "")、底栏把红清掉——要说「没能补传上云：原因」。"""
    from types import SimpleNamespace

    from activity.main_window import MainWindow, _BlobSweepWorker

    got = []
    w = _BlobSweepWorker()
    w.done.connect(lambda ok, bad, said, failed: got.append((ok, bad, said, failed)))
    w.run()                                                        # 直接跑线程体
    assert got and got[-1][:2] == (0, 0) and REASON in got[-1][3]

    calls = []
    fake = SimpleNamespace(_footer=SimpleNamespace(set_alarm=lambda active, msg="": calls.append((active, msg))))
    MainWindow._on_blob_sweep_done(fake, *got[-1])                  # noqa: SLF001
    assert calls == [(True, got[-1][3])]
    # 没有待传的那种 (0, 0, 一句话, "") 仍然是「没有失败」，不许报警
    calls.clear()
    MainWindow._on_blob_sweep_done(fake, 0, 0, "没有待上传的文件，全都在云端了。", "")   # noqa: SLF001
    assert calls == [(False, "")]


def test_stage_refresh_says_why_the_badges_are_blank(gate) -> None:
    """没登录时阶段状态读不出来：底栏说一句为什么，**不拿空状态去刷**。

    2026-09-24 改版阶段条退休：阶段状态挂在侧栏导航项的角标上（`_sidebar.set_states`），
    读库失败时不许被刷成空。2026-09-28 阶段底栏整条去掉（铁律 12），只剩角标这一处。
    """
    from types import SimpleNamespace

    from activity.main_window import MainWindow

    notices = []
    fake = SimpleNamespace(_footer=SimpleNamespace(notice=lambda t, ms=0: notices.append(t)),
                           _sidebar=SimpleNamespace(set_states=lambda s: notices.append("SET")))
    MainWindow._refresh_stages(fake)                                # noqa: SLF001
    assert notices and REASON in notices[-1] and "SET" not in notices
