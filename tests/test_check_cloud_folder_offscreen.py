"""核对页的「订单云文件夹」导入口（离屏）。2026-09-08 用户第 4 条。

用户原话：「顺便在核对界面做一个订单云文件夹的导入口」。
在核对页看见「合同少一项 / 料单没这行」，补件却要退回接单页去导——所以这里也开一个口。

锁四条：
- 归到的是**壳层给的当前单**，核对页不自己另存一份单号状态（两处状态早晚打架）；
- 没锁定单号时**不猜**是哪一单：如实说并指去接单页（铁律 3）；
- 导入走的是接单页那条路（`bll.sources.importer.import_paths`），一份口径两处用；
- 导完**自动重跑核对**——补了件不重跑，界面上还是补件之前的发现，人会以为没修好。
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

_app = QApplication.instance() or QApplication([])


def _page(monkeypatch, tmp_path, *, ctx: dict | None = None):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "check_folder.db")
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO orders(contract_no, customer, project_name)"
                 " VALUES('JX-1','河北金昌达玻璃制品有限公司','一期')")
    conn.commit()
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.check_activity import CheckActivity

    page = CheckActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page.context_provider = (lambda: ctx) if ctx is not None else None
    return page


_CTX = {"order_id": 1, "order_no": "JX-1", "doc_no": "",
        "customer": "河北金昌达玻璃制品有限公司", "project": "一期"}


def test_button_exists_on_the_check_page(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    assert page._folder_btn.text() == "订单云文件夹"      # noqa: SLF001


def test_no_order_locked_says_so_and_points_the_way(monkeypatch, tmp_path):
    """没锁定单号时不弹菜单、不猜是哪一单，如实说并给去接单页的入口。"""
    page = _page(monkeypatch, tmp_path, ctx={"order_id": None})
    assert page.show_folder_menu() is None
    said = page._hint.text()                             # noqa: SLF001
    assert "还没锁定合同号" in said and "接单页" in said


def test_menu_offers_the_two_import_routes_and_the_folder(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    menu = page.show_folder_menu()
    assert menu is not None
    texts = [a.text() for a in menu.actions()]
    assert texts == ["导入文件到这一单", "从已链接的客户文件夹里选", "打开这一单的文件夹"]


def test_import_goes_to_the_current_order_and_reruns_check(monkeypatch, tmp_path):
    """导进来的文件归当前单；解析出东西了就自动重跑核对。"""
    from bll.sources import importer

    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    seen: dict = {}

    def fake_import(conn, paths, *, customer="", order_id=None, order_no=""):
        seen.update(paths=list(paths), customer=customer, order_id=order_id,
                    order_no=order_no)
        return [], f"已处理 {len(paths)} 份文件，已归到合同号「{order_no}」名下。", True

    monkeypatch.setattr(importer, "import_paths", fake_import)
    reran: list = []
    monkeypatch.setattr(page, "run_check", lambda oid=None: reran.append(oid) or "已开始重新核对。")

    said = page.import_paths(["D:/x/料单.xls"])
    assert seen["order_id"] == 1 and seen["order_no"] == "JX-1"
    assert seen["customer"] == "河北金昌达玻璃制品有限公司"
    assert reran == [1]                     # 只重跑这一单，不是全库
    assert "已开始重新核对" in said


def test_import_without_a_locked_order_is_refused(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path, ctx={"order_id": None})
    said = page.import_paths(["D:/x/料单.xls"])
    assert "还没锁定合同号" in said


def test_nothing_parsed_says_so_instead_of_rerunning(monkeypatch, tmp_path):
    """只登记了档案（扫描件/图纸）就不重跑核对，如实说没有可核对的内容。"""
    from bll.sources import importer

    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    monkeypatch.setattr(importer, "import_paths",
                        lambda conn, paths, **kw: ([], "已处理 1 份文件。", False))
    reran: list = []
    monkeypatch.setattr(page, "run_check", lambda oid=None: reran.append(oid) or "")

    page.import_paths(["D:/x/扫描件.pdf"])
    assert reran == []


def test_orders_page_and_check_page_share_one_import_path(monkeypatch, tmp_path):
    """两页走同一个 `importer.import_paths`——别在界面层各写一份导入循环。"""
    import inspect

    from activity.check_activity import CheckActivity
    from activity.orders_activity import OrdersActivity

    for cls in (CheckActivity, OrdersActivity):
        src = inspect.getsource(cls.import_paths)
        assert "import_paths as do_import" in src, cls.__name__
        assert "import_file(" not in src, f"{cls.__name__} 又自己写了一遍导入循环"


@pytest.mark.parametrize("row", [{"order_id": 1}])
def test_open_folder_reports_in_chinese(monkeypatch, tmp_path, row):
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    from bll import files_open

    monkeypatch.setattr(files_open, "open_order_folder",
                        lambda r: (True, f"已打开订单文件夹（{r['order_id']}）"))
    said = page._open_order_folder()                     # noqa: SLF001
    assert "已打开订单文件夹" in said and said == page._hint.text()   # noqa: SLF001


def test_rerun_targets_the_order_the_files_actually_landed_on(monkeypatch, tmp_path):
    """合同按合同号另落一单时，重跑核对要跑**它落到的那一单**。

    照着当前单号盲目重跑，等于对一张什么都没收到的单跑核对，还报「补件成功」
    （2026-09-08 审出来的）。
    """
    from bll.sources import importer

    page = _page(monkeypatch, tmp_path, ctx=_CTX)

    class _Res:
        def __init__(self, oid):
            self.order_id = oid

    monkeypatch.setattr(importer, "import_paths",
                        lambda conn, paths, **kw: ([_Res(7)], "已处理 1 份文件。", True))
    reran: list = []
    monkeypatch.setattr(page, "run_check", lambda oid=None: reran.append(oid) or "已开始重新核对。")

    page.import_paths(["D:/x/合同.pdf"])
    assert reran == [7], "应当跑合同真正落到的那一单（7），不是当前锁定的 1"


def test_rerun_prefers_the_current_order_when_it_did_receive_something(monkeypatch, tmp_path):
    from bll.sources import importer

    page = _page(monkeypatch, tmp_path, ctx=_CTX)

    class _Res:
        def __init__(self, oid):
            self.order_id = oid

    monkeypatch.setattr(importer, "import_paths",
                        lambda conn, paths, **kw: ([_Res(1), _Res(7)], "已处理 2 份文件。", True))
    reran: list = []
    monkeypatch.setattr(page, "run_check", lambda oid=None: reran.append(oid) or "")

    page.import_paths(["D:/x/料单.xls", "D:/x/合同.pdf"])
    assert reran == [1]
