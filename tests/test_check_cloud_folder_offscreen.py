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


def _import_action(menu):
    return next(a for a in menu.actions() if a.text().startswith("导入文件到这一单"))


def test_import_lives_in_the_page_menu_not_a_button(monkeypatch, tmp_path):
    """2026-09-27 右上角只剩「增加核对框」：「订单云文件夹」那颗键没了，导入口收进「···」
    （`show_page_menu`），与「刷新库里的核对结果」「看已忽略的发现」同一个菜单。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    assert not hasattr(page, "_folder_btn")
    assert page._more_btn.accessibleName() == "这一页的其他操作"   # noqa: SLF001
    menu = page.show_page_menu()
    texts = [a.text() for a in menu.actions()]
    assert texts == ["导入文件到这一单…", "刷新库里的核对结果", "看已忽略的发现"], texts
    assert _import_action(menu).isEnabled()


def test_import_tooltip_describes_what_importing_does_now(monkeypatch, tmp_path):
    """悬停说明照现在的行为说（P9 文档审计查出）：原先写「归档到客户/项目/合同号 三层」，
    而本机 archive/ 目录 2026-09-15 已随「本机盘的接口全部弃用」删掉——导入不再往本机
    复制一份，记录里只有原件那一条路径。照旧那么写，人会去本机找一个不存在的目录。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    tip = _import_action(page.show_page_menu()).toolTip()
    assert "归档" not in tip and "三层" not in tip, tip
    assert "传上云" in tip and "本机不再另存一份" in tip, tip
    # 合同按自己写的合同号归单（口径 5），另落一单是常态——事前就要说
    assert "合同号归单" in tip, tip
    assert "重跑" in tip, tip


def test_no_order_locked_greys_the_import_and_says_why(monkeypatch, tmp_path):
    """没锁定单号时不猜是哪一单：导入那条**置灰并在悬停里说为什么**、指去资源页（原接单页）；
    菜单本身照样弹（另外两条与单号无关）。"""
    page = _page(monkeypatch, tmp_path, ctx={"order_id": None})
    menu = page.show_folder_menu()          # 老名字仍然是同一个菜单
    assert menu is not None
    act = _import_action(menu)
    assert not act.isEnabled()
    assert "还没锁定合同号" in act.toolTip() and "资源页" in act.toolTip(), act.toolTip()
    assert menu.toolTipsVisible(), "灰着的那条要能把原因悬停出来"
    others = [a for a in menu.actions() if a is not act]
    assert others and all(a.isEnabled() for a in others)


def test_menu_offers_only_the_import_route(monkeypatch, tmp_path):
    """2026-09-15「所有链接本地盘的接口全都弃用」：「从已链接的客户文件夹里选」（系统翻本机 /
    共享盘目录树）与「打开这一单的文件夹」（本机归档目录）都删了，只剩当场导入。"""
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    menu = page.show_folder_menu()
    assert menu is not None
    texts = [a.text() for a in menu.actions()]
    assert [t for t in texts if "导入" in t] == ["导入文件到这一单…"]
    assert not any("文件夹" in t or "已链接" in t for t in texts), texts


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
    """两页走同一条 `activity.upload_tasks.run_import`（`importer.import_paths` 在它里面）
    ——别在界面层各写一份导入循环。

    2026-09-27 #13b 之后两页都不再自己调 importer，所以这里改成打桩 `run_import`：
    两页给它的关键字形状一样（ctx 三个键 / label / on_done），源码里也不许再出现
    `import_paths as do_import` 或 `import_file(`（那就是又写了一份）。
    """
    import inspect

    from activity import upload_tasks
    from activity.check_activity import CheckActivity
    from activity.orders_activity import OrdersActivity

    calls: list = []

    def fake_run_import(page, paths, *, ctx, label, on_done):
        calls.append({"page": type(page).__name__, "paths": list(paths),
                      "ctx": dict(ctx or {}), "label": label})
        on_done([], "已处理 1 份文件。", False)

    monkeypatch.setattr(upload_tasks, "run_import", fake_run_import)

    check = _page(monkeypatch, tmp_path, ctx=_CTX)
    assert check.import_paths(["D:/x/料单.xls"]) == "已处理 1 份文件。"
    orders = OrdersActivity()
    orders._exec_dialogs = False                                  # noqa: SLF001
    orders._confirm_dialogs = False                               # noqa: SLF001
    assert orders.import_paths(["D:/x/料单.xls"]) == "已处理 1 份文件。"

    assert [c["page"] for c in calls] == ["CheckActivity", "OrdersActivity"], calls
    assert all(c["paths"] == ["D:/x/料单.xls"] for c in calls), calls
    assert all(set(c["ctx"]) == {"customer", "order_id", "order_no"} for c in calls), calls
    assert calls[0]["ctx"]["order_id"] == 1 and calls[0]["ctx"]["order_no"] == "JX-1"
    assert all(c["label"] == "正在导入" for c in calls), calls
    for cls in (CheckActivity, OrdersActivity):
        src = inspect.getsource(cls.import_paths)
        assert "run_import(" in src, cls.__name__
        assert "import_paths as do_import" not in src, f"{cls.__name__} 又自己调了一遍 importer"
        assert "import_file(" not in src, f"{cls.__name__} 又自己写了一遍导入循环"


def test_open_folder_route_is_gone(monkeypatch, tmp_path):
    """「打开这一单的文件夹」= 本机归档目录，2026-09-15 随「所有链接本地盘的接口」一起删。"""
    from bll import files_open

    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    assert not hasattr(page, "_open_order_folder")
    assert not hasattr(files_open, "open_order_folder")
    assert not hasattr(files_open, "order_folder_of")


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


# ---------------------------------------------------------------- 空库提示条的导入键（原「去导入单据」）

def test_empty_hint_points_at_the_resource_page_import(monkeypatch, tmp_path):
    """库里一次核对都没有时，提示条那颗键要去**资源页的「导入资料」**（P9 核实）。

    原先是 `page="chat", focus=import`：那是 P0 时代对话栏还兼着导入口的遗留。2026-09-24
    外壳改版之后 `_go("chat")` 打开的是占满工作区的明言AI 页，对话页 `apply_params` 回的那句
    「拖进对话就能导入」被 `_on_page_navigate` 丢掉——人点了「去导入单据」，落在一整页 AI 对话上，
    一个字的指引都没有；而同一页「还没锁定合同号」那条指的是资源页，同一件事两处指路不一。
    """
    page = _page(monkeypatch, tmp_path, ctx=_CTX)
    page.refresh()
    bar = page._bar                                      # noqa: SLF001
    assert not bar.isHidden()
    assert bar._target == ("orders", {"focus": "import"}), bar._target   # noqa: SLF001
    assert "资源页" in bar._text.text(), bar._text.text()               # noqa: SLF001
    assert "资源页" in bar._action.text(), bar._action.text()           # noqa: SLF001


def test_clicking_the_empty_hint_lands_on_the_resource_page_not_the_ai_page():
    """壳层里真点一次：落在资源页，不是明言AI 页（修前 is_chat_page() 为真、栈还停在核对页）。"""
    from activity.main_window import MainWindow

    win = MainWindow()
    win._go("check")                                     # noqa: SLF001
    bar = win._pages["check"]._bar                       # noqa: SLF001
    assert not bar.isHidden() and not bar._action.isHidden()   # noqa: SLF001
    bar._action.click()                                  # noqa: SLF001
    _app.processEvents()
    assert not win.is_chat_page(), "点提示条那颗导入键落到了明言AI 页"
    assert win.current_page_key() == "orders"
