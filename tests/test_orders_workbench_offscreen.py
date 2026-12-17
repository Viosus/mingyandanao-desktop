"""接单页 = 客户工作台（activity/orders_activity.py）的离屏闭环测试。

2026-09-05 口径（用户 4 条）：
- 没有客户 / 单号选择器、没有概览卡片；检索栏是全局的，三页签同筛；
- 「当前单」= 单号框精确等于某 contract_no；「当前客户」= 客户框精确命中（或当前单的客户）；
  （2026-10-23 起一单只有订单号：「当前单」= 订单号框精确等于某一单的 order_no；任务单号那一格、
  单据号、LS 临时号都没了，新建一单时订单号可以空着、建成了就进它的文件夹。）
- 「导入资料」一个按钮两个选项；
- 选着客户 / 单号导入的文件挂到它们名下；「导出订单」出订单文书，没当前单退回台账；
- 删除入口齐全；PDF 在应用内预览。
- 2026-10-04 D2：建着不挂的任务单明细表与沟通记录表（连同「导入聊天记录」）删了。任务单张数看
  台账那句「共 N 张任务单」（`_sheets_listed`），筛出哪几张看「导出台账」用的同一份条件。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402
from tests.probes_pages import select_customer, select_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _use_temp_db(monkeypatch, tmp_path, name: str) -> str:
    from bll.store import db as db_mod

    db_path = str(tmp_path / name)
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    return db_path


def _seed(db_path: str) -> None:
    from bll.sources.store import upsert_customer
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    upsert_customer(conn, "山东冠鲁玻璃", aliases=["冠鲁玻璃"])
    conn.execute("INSERT INTO orders(order_no, customer, project_name)"
                 " VALUES('JX-1','山东冠鲁玻璃','歇甲庄')")
    for task_no, customer, grade in (("JX260801001.1", "山东冠鲁玻璃", "A"),
                                     ("JX260801002.1", "冠鲁玻璃", "B"),
                                     ("JX260801003.1", "别家", "A")):
        conn.execute("INSERT INTO task_sheets(task_no, customer, quality_grade, project_name,"
                     " order_date) VALUES(?,?,?,'歇甲庄','2026-08-01')",
                     (task_no, customer, grade))
    conn.commit()
    conn.close()


def _page(monkeypatch, tmp_path, name="wb.db"):
    db_path = _use_temp_db(monkeypatch, tmp_path, name)
    _seed(db_path)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001 - 离屏不能 exec 模态框 / 弹菜单
    page._confirm_dialogs = False     # noqa: SLF001 - 删除确认框同理
    page.refresh()
    return page, db_path


def _listed_sheets(page) -> set[str]:
    """检索栏现在这份条件筛出的任务单号（「导出台账」按的就是这一份；数目同 `_sheets_listed`）。"""
    from bll.store import db as db_mod
    from bll.store.order_filter import filter_task_sheets

    conn = db_mod.connect()
    try:
        nos = {r["task_no"] for r in filter_task_sheets(conn, **page._filters.sheet_kwargs())}  # noqa: SLF001
    finally:
        conn.close()
    assert len(nos) == page._sheets_listed, "台账那句的数与按同一份条件筛出来的不一致"   # noqa: SLF001
    return nos


def _minimal_pdf(path: Path) -> None:
    """手搓一份合法的单页 PDF（xref 偏移量算准，PDFium 不用重建）。"""
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<</Size {len(objs) + 1}/Root 1 0 R>>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


# ---------------------------------------------------------------- 结构

def test_intake_page_has_import_export_and_sections(monkeypatch, tmp_path):
    page, _ = _page(monkeypatch, tmp_path)
    # 2026-09-26 文字键换图标键：图标键上没有字，它原来那几个字在读屏名里
    texts = [b.text() or b.accessibleName() for b in page.findChildren(QPushButton)]
    # 2026-09-20 用户：两个键并成「导出订单/合同」（点它跳格式页挑这一单的文件）
    assert "导入资料" in texts and "导出订单/合同" in texts
    assert "导出合同" not in texts                            # 并进上面那一个了
    assert "从客户文件夹导入" not in texts                    # 合进「导入资料」里了
    assert "更多" in texts                                    # 2026-09-24：报价、交付、台账、范围视图收进「更多」
    # 2026-09-07 用户第 6 条：沟通记录下线，换成 订单概况 + 更改记录；
    # 2026-09-24 改版：四个页签变成「订单文件夹」列表 + 文件夹里的三个页签
    assert page.section_titles() == ["订单文件夹", "文件", "订单概况", "更改记录", "审单详情", "已制合同",
                                     "外协", "返利明细"]   # 外协、返利明细 2026-12-07
    assert page.current_section() == "orders"
    assert len(_listed_sheets(page)) == 3
    assert "导入聊天记录" not in texts                       # 2026-10-04 D2：连同那张沟通记录表删了
    # 客户补全器 = 档案 + 单据里出现过的名字
    assert page._customer_completer.model().rowCount() == 3   # noqa: SLF001
    assert not hasattr(page, "_customer_box") and not hasattr(page, "_card_values")


def test_import_button_offers_disk_and_customer_list_only(monkeypatch, tmp_path):
    """「从已链接的客户文件夹里选」2026-09-15 删（系统翻本机 / 共享盘目录树，用户「所有链接
    本地盘的接口全都弃用」）；当场选文件与导客户清单两条留着。"""
    page, _ = _page(monkeypatch, tmp_path)
    actions = page._import_menu_actions()                  # noqa: SLF001
    want = ["从电脑上选文件", "导入客户资料表"]              # 2026-09-28 铁律 12：名字不带括号说明
    assert [t for t, _h in actions] == want
    menu = page._show_import_menu()                        # noqa: SLF001 - _exec_dialogs=False 只建不弹
    assert [a.text() for a in menu.actions()] == want
    assert not hasattr(page, "_import_from_sources")


def test_delete_buttons_and_filter_layout_exist(monkeypatch, tmp_path):
    page, _ = _page(monkeypatch, tmp_path)
    # 2026-09-26 文字键换图标键：新建订单 / 删除文件 / 改单据类型 / 同步到云端 / 归到订单是
    # 图标键，字在读屏名里；删除订单 / 填订单号仍带字（2026-10-23「填单据号」随单据号弃用删了）
    texts = [b.text() or b.accessibleName() for b in page.findChildren(QPushButton)]
    for want in ("新建订单", "删除订单", "删除文件", "填订单号",
                 "改单据类型", "同步到云端"):
        assert want in texts, want
    for gone in ("新建合同号", "删除合同号", "填单据号", "换合同号", "归到合同号"):
        assert gone not in texts, gone
    assert "删除选中任务单" not in texts                  # 2026-09-08：任务单操作栏从订单页签摘掉
    # 2026-09-15 用户「所有链接本地盘的接口全都弃用」：两颗打开本机归档目录的按钮都删了
    for gone in ("打开所在文件夹", "打开所在订单文件夹", "打开订单文件夹"):
        assert gone not in texts, f"本机目录入口「{gone}」又长回来了"
    assert texts.count("归到订单") == 1                       # 沟通页签下线后只剩文件页签那颗
    # 检索栏字段可伸缩（不再固定宽度 → 窄窗口不遮挡）；2026-10-23「任务单号」那一格删了
    assert not hasattr(page, "_f_task_no")
    assert page._f_order_no.placeholderText() == "订单号"     # noqa: SLF001
    assert page._f_order_no.maximumWidth() > 1000           # noqa: SLF001
    assert page._f_order_no.minimumWidth() <= 80            # noqa: SLF001


# ---------------------------------------------------------------- 全局检索：客户 / 单号

def test_customer_field_exact_hit_locks_customer_and_filters_all_tabs(monkeypatch, tmp_path):
    page, _ = _page(monkeypatch, tmp_path)
    assert select_customer(page, "山东冠鲁玻璃")
    assert page.current_customer() == "山东冠鲁玻璃"
    assert _listed_sheets(page) == {"JX260801001.1", "JX260801002.1"}   # 别名「冠鲁玻璃」那张也在
    assert "当前客户「山东冠鲁玻璃」" in page._ledger_note.text()   # noqa: SLF001

    assert select_customer(page, "冠鲁玻璃")                  # 别名精确命中 → 标准名
    assert page.current_customer() == "山东冠鲁玻璃"

    page._f_customer.setText("山东冠")                       # noqa: SLF001 - 半截：只做包含匹配，不算锁定
    page.refresh()
    assert page.current_customer() == "" and _listed_sheets(page) == {"JX260801001.1"}
    # 2026-09-08 用户第 2 条：没锁定就**一个字都不说**（原先挂着「没有锁定客户或单号：…」）
    assert page._ledger_note.text() == ""                     # noqa: SLF001

    assert select_customer(page, "")
    assert len(_listed_sheets(page)) == 3


def test_order_no_field_exact_match_defines_current_order(monkeypatch, tmp_path):
    page, _ = _page(monkeypatch, tmp_path)
    assert select_order(page, "JX-1") and page.current_order_id() is not None
    assert page.current_order_no() == "JX-1" and page.current_customer() == "山东冠鲁玻璃"
    # 底栏不再每次刷新念数目（2026-09-08 用户第 2 条），锁定状态看 _ledger_note
    assert _listed_sheets(page) == set() and page._hint.text() == ""      # noqa: SLF001
    assert "当前订单号「JX-1」" in page._ledger_note.text()      # noqa: SLF001
    assert page._del_order_btn.isEnabled()                   # noqa: SLF001

    page._f_order_no.setText("JX-")                          # noqa: SLF001 - 半截：包含匹配、不算当前单
    page.refresh()
    assert page.current_order_id() is None and not page._del_order_btn.isEnabled()  # noqa: SLF001
    assert not select_order(page, "没有的订单号")
    # 筛过却没命中：表是空的，但「按…筛选」必须留着，否则和「订单丢了」长得一模一样
    assert _listed_sheets(page) == set() and page._hint.text() == ""      # noqa: SLF001
    assert "筛选" in page._orders_note.text()                 # noqa: SLF001
    assert select_order(page, "")
    assert len(_listed_sheets(page)) == 3


def test_global_search_filters_files_and_task_sheets(monkeypatch, tmp_path):
    """任务单条件同时筛任务单与文件（文件经任务单反查到来源文件）。沟通记录经任务单反查那一路
    由 `test_customer_overview` 锁着——资源页 2026-10-04 起不摆沟通记录。
    （2026-10-23 起「任务单号」那一格删了，这里拿同样只筛任务单的「业务员」测。）"""
    page, db_path = _page(monkeypatch, tmp_path)
    select_customer(page, "山东冠鲁玻璃")
    page.create_order_no(project_name="歇甲庄二期")
    oid = page.current_order_id()
    dxf = tmp_path / "立面图.dxf"
    dxf.write_text("0\nEOF\n", encoding="utf-8")
    page.import_paths([str(dxf)])
    fid = int(page._files[0]["id"])                          # noqa: SLF001
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    conn.execute("UPDATE task_sheets SET order_id = ?, file_id = ?, salesman = '张三'"
                 " WHERE task_no = 'JX260801001.1'", (oid, fid))
    conn.execute("UPDATE task_sheets SET salesman = '李四' WHERE task_no = 'JX260801003.1'")
    conn.commit()
    conn.close()

    page.leave_folder()
    page._clear_filters()
    combo = page._f_salesman                                 # noqa: SLF001 - 业务员条件也筛文件
    combo.setCurrentIndex(combo.findData("张三"))
    assert _listed_sheets(page) == {"JX260801001.1"}
    assert page._files_table.rowCount() == 1                 # noqa: SLF001 - 经任务单反查到来源文件
    combo.setCurrentIndex(combo.findData("李四"))            # 别家、没挂单
    assert _listed_sheets(page) == {"JX260801003.1"}
    assert page._files_table.rowCount() == 0                 # noqa: SLF001
    assert "按 业务员「李四」检索" in page._files_note.text()   # noqa: SLF001


def test_apply_params_customer_order_focus_keyword(monkeypatch, tmp_path):
    page, _ = _page(monkeypatch, tmp_path)
    said = page.apply_params({"customer": "山东冠鲁玻璃", "focus": "overview"})
    assert "已锁定客户「山东冠鲁玻璃」" in said and "订单概况" in said
    # 没有当前单：落在「当前范围」视图的「订单概况」页签（2026-09-24 改版）
    assert page.current_section() == "summary" and page.folder_key() == "scope"
    assert page._f_customer.text() == "山东冠鲁玻璃"          # noqa: SLF001
    said = page.apply_params({"focus": "chat"})
    assert "沟通记录页签已下线" in said                      # 2026-09-07 第 6 条
    said = page.apply_params({"order_no": "没有的"})
    assert "库里没有订单号「没有的」" in said

    page._clear_filters()
    said = page.on_enter({"keyword": "JX260801003.1"})
    # 2026-10-23 任务单号不当名字摆出来：说找到了几张、落在哪一单
    assert "含「JX260801003.1」的生产任务单有 1 张" in said and page.current_section() == "orders"
    assert "已定位到" not in said
    assert "这张任务单还没归到任何一单" in said           # 没挂单：留在列表层，如实说
    said = page.on_enter({"keyword": "歇甲庄"})             # 三张都在这个项目里
    assert "含「歇甲庄」的生产任务单有 3 张，按第一张定位" in said and "第一张还没归到任何一单" in said, said
    said = page.on_enter({"keyword": "查无此单"})
    assert "没找到" in said and "查无此单" in said

    said = page.on_enter({"focus": "import"})
    assert "导入资料" in said
    said = page.on_enter(None)
    assert "订单台账" in said                               # 无参数也有摘要（AI 要知道看到了什么）


# ---------------------------------------------------------------- 导入资料

def test_import_paths_tags_customer_and_shows_in_files_tab(monkeypatch, tmp_path):
    page, db_path = _page(monkeypatch, tmp_path)
    select_customer(page, "山东冠鲁玻璃")
    dwg = tmp_path / "立面图.dxf"
    dwg.write_text("0\nSECTION\n2\nHEADER\n0\nENDSEC\n0\nEOF\n", encoding="utf-8")

    said = page.import_paths([str(dwg)])
    assert "1 份文件" in said and "山东冠鲁玻璃" in said
    row = next(f for f in page._files if f["file_name"] == "立面图.dxf")  # noqa: SLF001
    assert row["preview_kind"] == "cad" and row["customer"] == "山东冠鲁玻璃"
    assert page._files_table.rowCount() == 1               # noqa: SLF001

    # 换到别的客户看不到它；没锁定客户时导入只登记、如实说
    select_customer(page, "别家")
    assert page._files_table.rowCount() == 0               # noqa: SLF001
    select_customer(page, "")
    said = page.import_paths([str(dwg)])
    assert "还没打开哪一单" in said

    # 2026-09-08 用户第 2 条：空库不再弹提示条（「导入资料」是常驻按钮，不必每次刷新再劝一遍）
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    conn.execute("DELETE FROM task_sheets")
    conn.commit()
    conn.close()
    page.refresh()
    assert page._bar.isHidden()                            # noqa: SLF001


# ---------------------------------------------------------------- 单号（用户第 3、4、5 条）

def test_order_no_flow_binds_filters_and_deletes(monkeypatch, tmp_path):
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    page, db_path = _page(monkeypatch, tmp_path)
    select_customer(page, "山东冠鲁玻璃")

    # 2026-10-23 只用订单号：建的时候给了 JX 号就用它（不再出 LS 临时号），建成了进它的文件夹
    said = page.create_order_no(project_name="歇甲庄二期", delivery_date="2026-09-30",
                                order_no="jx260930001")
    assert said.startswith("已新建一单") and "订单号「JX260930001」" in said
    no = page.current_order_no()
    assert no == "JX260930001" and page.current_order_id() is not None
    assert page.folder_key() == page.current_order_id()      # 新建的这一单就是当前单（进了它的文件夹）
    page.leave_folder()
    assert select_order(page, no)                            # 订单号框里填完整订单号 = 锁定
    assert _listed_sheets(page) == set() and page._hint.text() == ""     # noqa: SLF001

    # 锁着单号导入 → 文件挂在单号下
    dxf = tmp_path / "立面图.dxf"
    dxf.write_text("0\nEOF\n", encoding="utf-8")
    said = page.import_paths([str(dxf)])
    assert f"订单号「{no}」" in said
    assert page._files_table.rowCount() == 1                     # noqa: SLF001
    assert page._files_table.item(0, 4).text().startswith(no)    # noqa: SLF001 - 所属单号列

    # 清掉单号框文件仍在；取消归属后所属单号变「未归属」
    select_order(page, "")
    assert page._files_table.rowCount() == 1                     # noqa: SLF001
    fid = int(page._files[0]["id"])                              # noqa: SLF001
    assert "取消" in page.bind_files_to(None, [fid])
    assert page._files_table.item(0, 4).text() == "未归属"        # noqa: SLF001
    select_order(page, no)
    assert page._files_table.rowCount() == 0                     # noqa: SLF001 - 解绑后单号下没文件
    select_order(page, "")
    assert f"归到订单号「{no}」" in page.bind_files_to(page._order_index[no], [fid])  # noqa: SLF001
    select_order(page, no)
    assert page._files_table.rowCount() == 1                     # noqa: SLF001

    # 导出订单：锁着单号但没有料单明细 → 如实说，不出空文书（2026-09-05 第 2、3 条）
    select_order(page, no)
    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))
    said = page._export_doc("order")  # noqa: SLF001
    # 2026-09-06 起措辞带上合同：明细在合同模板里本来就有，两个来源都没有才算真的出不了
    assert "既没有料单明细，也没有合同价档" in said and "没有导出" in said and jumps == []
    # 2026-09-28 铁律 12：结果只说没导出、为什么；提示条上不再摆「导入资料」那条指路键
    assert page._bar.isHidden()                                  # noqa: SLF001

    # 删单号：只解绑，单号框清空
    said = page.delete_current_order()
    assert f"已删除订单号「{no}」" in said and page.current_order_id() is None
    assert page._f_order_no.text() == ""                         # noqa: SLF001
    assert page._files_table.rowCount() == 1                     # noqa: SLF001 - 文件还在
    assert page._files_table.item(0, 4).text() == "未归属"        # noqa: SLF001

    # 删文件（任务单与沟通记录的删除入口在那两张建着不挂的表上，2026-10-04 D2 随表删了；
    # 库层的删法由 test_deletes 锁着）
    page._files_table.selectRow(0)                               # noqa: SLF001
    said = page.delete_selected_files()
    assert "已删除 1 份文件" in said and page._files_table.rowCount() == 0   # noqa: SLF001
    assert not hasattr(page, "delete_selected_sheets") and not hasattr(page, "delete_selected_chat")


def test_export_order_without_order_offers_to_make_one(monkeypatch, tmp_path):
    """2026-09-06 用户拍板：单号在 ERP 录入前本来就是空的，不能拿它拦住导出——真机上直接弹建号框
    （离屏不弹）。2026-09-28 铁律 12：离屏这条路只说结果与原因，不教人「点顶栏的…再点…」，
    提示条上也不再摆「导出台账」那条退路键；台账这条出口仍在「更多」里，照样导得出来。"""
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    page, _ = _page(monkeypatch, tmp_path)
    said = page._export_doc("order")  # noqa: SLF001
    assert said.startswith("没有当前单，订单没有导出")
    assert page._last_export is None                             # noqa: SLF001 - 没有静默导出别的东西
    assert page._bar.isHidden()                                  # noqa: SLF001
    ledger = [h for text, h in (e for e in page._more_menu_actions() if e)   # noqa: SLF001
              if text == "导出台账"]
    assert ledger, "台账那条出口仍在「更多」里"
    ledger[0]()
    assert page._last_export is not None and page._last_export.is_file()   # noqa: SLF001


def test_rename_current_order_swaps_in_the_erp_number(monkeypatch, tmp_path):
    """号到了就填上（2026-10-23 只用订单号：没有号的单空着，ERP 开了单再填）；填错了改得了、清得掉；
    名下资料还在。键上的名字跟着变：没有号写「填订单号」、有号写「改订单号」。"""
    page, _ = _page(monkeypatch, tmp_path)
    assert "没有当前单" in page.rename_current_order("JX260801001")   # 没有当前单时如实说
    texts = [b.text() for b in page.findChildren(QPushButton)]
    assert "填订单号" in texts and "换合同号" not in texts

    select_customer(page, "山东冠鲁玻璃")
    page.create_order_no(project_name="一期")
    assert page.current_order_no() == ""                     # 没给号：空着，不出临时号
    assert page._rename_order_btn.text() == "填订单号"        # noqa: SLF001
    said = page.rename_current_order("JX260801001")
    assert "已填上「JX260801001」" in said and "一条都没动" in said
    assert page.current_order_no() == "JX260801001" and page.current_order_id() is not None
    assert page._rename_order_btn.text() == "改订单号"        # noqa: SLF001
    said = page.rename_current_order("JX260801009")
    assert "改成「JX260801009」" in said and "JX260801001" not in page._order_index   # noqa: SLF001
    assert "形态" in page.rename_current_order("LS260801001")  # 不是订单号的形态：拒收
    said = page.rename_current_order("")                     # 空串 = 清掉
    assert "已清掉" in said and page.current_order_no() == ""


def test_new_order_dialog_reports_whether_it_made_one(monkeypatch, tmp_path):
    """建号对话框要回报成没成——「导出订单」靠这个决定接不接着往下走。"""
    page, _ = _page(monkeypatch, tmp_path)
    assert page._new_order_dialog() is False                     # noqa: SLF001 - 离屏不弹框
    select_customer(page, "山东冠鲁玻璃")
    page.create_order_no(project_name="一期")
    assert page.current_order_id() is not None
    assert page._created_oid == page.current_order_id()          # noqa: SLF001 - 对话框据此回「建成了」


def _add_lines(db_path: str, order_id: int, *, priced: bool) -> None:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('m','料单.xls')").lastrowid
    ml = conn.execute("INSERT INTO material_lists(order_id, file_id) VALUES(?,?)", (order_id, fid)).lastrowid
    conn.execute("INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm,"
                 " height_mm, qty, total_area_m2, unit_price, amount) VALUES(?,1,'G1','6厚钢化',1000,2000,1,2.0,?,?)",
                 (ml, 100.0 if priced else None, 200.0 if priced else None))
    conn.commit()
    conn.close()


def test_export_order_detours_to_pricing_when_unpriced(monkeypatch, tmp_path):
    """原信息里不含报价 → 转报价页；有价 → 开对应的表单（2026-09-05 第 2、3 条）。

    2026-09-14 用户「导出订单和导出合同是两回事，应该有两个键」：两个按钮走同一条前置
    （`_export_doc`），只是最后开哪张表单不同，转报价页时也要带着「当初点的是哪一个」。
    """
    page, db_path = _page(monkeypatch, tmp_path)
    select_customer(page, "山东冠鲁玻璃")
    page.create_order_no(project_name="歇甲庄二期")
    no = page.current_order_no()
    oid = page.current_order_id()
    _add_lines(db_path, oid, priced=False)
    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))

    said = page._export_doc("order")  # noqa: SLF001
    assert "还没有价格" in said and "报价页" in said
    # 2026-09-14 起订单与合同是两个键：转报价页时把当初点的是哪一个带过去（doc），
    # 报完价才回得到**同一种**单据上
    assert jumps == [("pricing", {"order_id": oid, "focus": "quote",
                                  "return_to": "orders_export", "doc": "order"})]

    # 报价页跳回来（focus=export + doc）：有价了就开对应的表单
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    conn.execute("UPDATE material_lines SET unit_price = 100, amount = 200")
    conn.commit()
    conn.close()
    said = page.apply_params({"order_no": no, "focus": "export", "doc": "order"})
    assert "已打开订单表单" in said
    assert jumps[-1] == ("form", {"form": "order", "order_id": oid})

    said = page.export_contract()
    assert "已打开合同表单" in said
    assert jumps[-1] == ("form", {"form": "contract", "order_id": oid})
    said = page.apply_params({"order_no": no, "focus": "export", "doc": "contract"})
    assert jumps[-1] == ("form", {"form": "contract", "order_id": oid})


def test_customer_profile_button_and_save(monkeypatch, tmp_path):
    page, db_path = _page(monkeypatch, tmp_path)
    # 「客户资料」2026-09-26 起是人像图标键，字在读屏名里
    texts = [b.text() or b.accessibleName() for b in page.findChildren(QPushButton)]
    assert "客户资料" in texts
    select_customer(page, "")
    assert "没有当前客户" in page.customer_profile_dialog()   # 只说没打开、为什么（铁律 12，不教怎么填）
    select_customer(page, "山东冠鲁玻璃")
    assert "资料已打开" in page.customer_profile_dialog()      # _exec_dialogs=False：不弹框，只报状态
    said = page.save_customer_profile("山东冠鲁玻璃", {"contact": "王总", "mobile": "13800000000"},
                                      customer_id=1)
    assert "已更新客户「山东冠鲁玻璃」" in said
    assert "只能是数字" in page.save_customer_profile("山东冠鲁玻璃", {"phone": "汉字"}, customer_id=1)
    said = page.save_customer_profile("新客户乙", {"address": "廊坊"})
    assert "已新建客户" in said
    select_customer(page, "新客户乙")
    assert page.current_customer() == "新客户乙"
    assert "资料已打开" in page.customer_profile_dialog()


def test_new_order_requires_customer(monkeypatch, tmp_path):
    page, _ = _page(monkeypatch, tmp_path)
    select_customer(page, "")
    said = page.create_order_no(project_name="x")
    assert "客户名" in said
    assert "完整订单号" in page.delete_current_order()
    # 对话框里填的新客户名直接可用
    said = page.create_order_no(customer="新客户甲", project_name="x")
    assert said.startswith("已新建一单") and "订单号未提供" in said
    assert page.current_customer() == "新客户甲"
    # 订单号不是 JX 号的形态：拒收，不建（不再有 LS 临时号）
    assert "形态" in page.create_order_no(customer="新客户甲", order_no="LS260904001")


def test_export_ledger_writes_file_without_touching_deliver_stage(monkeypatch, tmp_path):
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    page, db_path = _page(monkeypatch, tmp_path)
    select_customer(page, "山东冠鲁玻璃")

    said = page.export_ledger()
    assert "已导出" in said and "山东冠鲁玻璃" in said
    out = page._last_export                                # noqa: SLF001
    assert out is not None and out.is_file() and out.suffix in (".xlsx", ".csv")

    from bll.store import db as db_mod
    from bll.workflow.stages import stage_states

    conn = db_mod.connect(db_path)
    row = conn.execute("SELECT doc_kind FROM files WHERE src_path = ?", (str(out),)).fetchone()
    assert row is not None and row["doc_kind"] == "ledger"
    deliver = next(s for s in stage_states(conn) if s.key == "deliver")
    assert deliver.state != "done", "导台账不是交付，交付阶段不能因此变成做完"
    conn.close()

    if out.suffix == ".xlsx":
        from openpyxl import load_workbook

        wb = load_workbook(out)
        assert "订单" in wb.sheetnames and "任务单" in wb.sheetnames
        head = [c.value for c in wb["任务单"][1]]
        assert "单价" not in head and "金额" not in head
        assert [c.value for c in wb["订单"][1]][0] == "订单号"


def test_export_ledger_queries_the_task_sheets_by_the_search_box(monkeypatch, tmp_path):
    """「导出台账」要导哪几张任务单按检索条件当场查（2026-09-25 起那张任务单明细表就不随 refresh
    填，2026-10-04 D2 整张删了）——照任何屏幕上的行缓存取，就是静默出一份零张任务单的台账。"""
    from bll import exports
    from bll.store import db as db_mod

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    db_path = _use_temp_db(monkeypatch, tmp_path, "ledger.db")
    conn = db_mod.connect(db_path)
    oid = conn.execute("INSERT INTO orders(order_no, customer, project_name)"
                       " VALUES('JX-L', '山东冠鲁玻璃', '歇甲庄')").lastrowid
    for task_no in ("JX-L.1", "JX-L.2"):
        conn.execute("INSERT INTO task_sheets(order_id, task_no, customer, project_name, order_date)"
                     " VALUES(?,?,'山东冠鲁玻璃','歇甲庄','2026-08-01')", (oid, task_no))
    conn.commit()
    conn.close()
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    page._confirm_dialogs = False                                  # noqa: SLF001
    page.refresh()
    assert page._sheets_listed == 2                                # noqa: SLF001

    said = page.export_ledger()
    assert "已导出" in said, said
    from openpyxl import load_workbook

    wb = load_workbook(page._last_export)                          # noqa: SLF001
    assert "任务单" in wb.sheetnames, wb.sheetnames
    body = [row for row in wb["任务单"].iter_rows(min_row=2, values_only=True)
            if any(v not in (None, "") for v in row)]
    assert len(body) == 2, body
    listed = {str(v) for row in body for v in row}
    # 2026-10-23 任务单号不当号用：两张任务单写成「订单号 + 分单序」
    assert {"JX-L", "1", "2"} <= listed, listed


def test_export_ledger_all_customers_and_empty(monkeypatch, tmp_path):
    from bll import exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    page, db_path = _page(monkeypatch, tmp_path)
    said = page.export_ledger()
    assert "全部客户" in said

    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    conn.execute("DELETE FROM task_sheets")
    conn.execute("DELETE FROM orders")
    conn.commit()
    conn.close()
    page.refresh()
    said = page.export_ledger()
    assert "没有可导出" in said


# ---------------------------------------------------------------- 沟通记录

def test_chat_records_are_not_on_this_page(monkeypatch, tmp_path):
    """2026-09-07 用户第 6 条沟通记录页签下线；2026-10-04 D2（用户「全部按建议删」）连那张建着不挂的
    沟通记录表与「导入聊天记录」一起删了——归属走 AI 的「归到合同号」。库里的记录不动；
    AI / 别的页带 focus=chat 过来照旧说清它不在这一页。"""
    from bll.store import db as db_mod

    page, db_path = _page(monkeypatch, tmp_path)
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO chat_messages(customer, sender, content, sent_at)"
                 " VALUES('山东冠鲁玻璃', '张三', '料单发你了', '2026-09-01 10:00')")
    conn.commit()
    conn.close()
    select_customer(page, "山东冠鲁玻璃")
    for gone in ("_chat_table", "_chat_page", "import_chat_path", "bind_chat_to", "_sheets_box",
                 "want_hidden_tables"):
        assert not hasattr(page, gone), gone
    texts = [b.text() or b.accessibleName() for b in page.findChildren(QPushButton)]
    assert "导入聊天记录" not in texts
    assert page._overview.get("chat") is None              # noqa: SLF001 - 刷新不取
    said = page.apply_params({"focus": "chat"})
    assert "沟通记录页签已下线" in said


# ---------------------------------------------------------------- 预览

def test_pdf_preview_dialog_opens_in_app(tmp_path):
    """带 QtPdf 时应用内预览；没有就必须给中文原因（Win7 版就是后者）。

    QtPdf 是 Qt6.4+ 才有的模块，Qt5 的 Python 绑定里根本没有，所以 Win7 版
    （PySide2/Qt5.15）恒走降级路径：`available()` 报 False + 中文原因，
    调用方退回系统程序打开（2026-09-09）。两条路都得是好的，测试都认。
    """
    # 2026-12-16 起进右半屏那扇不模态的预览窗（`activity/file_preview.show_pdf`），那扇最大化的 PdfPreviewDialog 删了
    from activity import file_preview
    from ui.widgets import half_preview
    from ui.widgets.pdf_viewer import available

    ok, why = available()
    if not ok:
        assert "PDF" in why and "系统程序" in why, why
        return
    pdf = tmp_path / "合同.pdf"
    _minimal_pdf(pdf)
    ok, said, _note = file_preview.show_pdf(None, pdf, exec_=False)
    win = half_preview.current()
    assert ok and said == "已预览 合同.pdf" and win.page_count() == 1 and win.current_page() == 1

    bad = tmp_path / "假的.pdf"
    bad.write_bytes(b"not a pdf")
    ok, why_not, _note = file_preview.show_pdf(None, bad, exec_=False)
    assert not ok and "读不出" in why_not
    half_preview.close_all()


def test_preview_file_dispatch(monkeypatch, tmp_path):
    page, _ = _page(monkeypatch, tmp_path)
    pdf = tmp_path / "合同.pdf"
    _minimal_pdf(pdf)
    said = page._preview_file({"src_path": str(pdf), "archive_path": "",   # noqa: SLF001
                               "preview_kind": "pdf", "id": 1})
    # 有 QtPdf 就应用内预览；没有（Win7 版的 Qt5）就退回系统程序，两种都算对，
    # 但都必须给人话交代做了什么——不许静默什么都不发生
    assert ("已预览" in said) or ("系统程序" in said and "PDF" in said), said

    from PySide6.QtGui import QImage

    img = tmp_path / "照片.png"
    QImage(4, 4, QImage.Format.Format_RGB32).save(str(img))
    said = page._preview_file({"src_path": str(img), "archive_path": "",   # noqa: SLF001
                               "preview_kind": "image", "id": 2})
    assert "已预览" in said

    said = page._preview_file({"src_path": str(tmp_path / "没有.pdf"), "archive_path": "",  # noqa: SLF001
                               "preview_kind": "pdf", "id": 3})
    # 取件口径 2026-09-12：既没上云、本机也没有，就把这两件事都说清，并点名记录里写的是哪条路径
    assert "还没上云" in said and "本机也找不到" in said and "没有.pdf" in said

    # Excel → 去编辑页（用户第 7 条：要能编辑 + AI 辅助）
    hops: list[tuple[str, object]] = []
    page.navigate.connect(lambda key, params: hops.append((key, params)))
    xlsx = tmp_path / "料单.xlsx"
    from openpyxl import Workbook

    Workbook().save(str(xlsx))
    said = page._preview_file({"src_path": str(xlsx), "archive_path": "",   # noqa: SLF001
                               "preview_kind": "excel", "id": 4})
    # file_id 要一起带过去：Excel 编辑页保存之后据它回传云端（2026-09-12）
    assert "Excel 编辑页" in said and hops == [("excel", {"path": str(xlsx), "file_id": 4})]

    # Word → 文字预览
    from docx import Document

    docx = tmp_path / "说明.docx"
    d = Document()
    d.add_paragraph("加工要求：精磨四边")
    d.save(str(docx))
    said = page._preview_file({"src_path": str(docx), "archive_path": "",   # noqa: SLF001
                               "preview_kind": "docx", "id": 5})
    assert "已预览" in said


def test_export_order_uses_contract_price_tiers_when_there_is_no_material_list(monkeypatch, tmp_path):
    """有合同、没料单也能出订单文书（2026-09-06 用户：明细在合同模板与大合同模板里本来就有）。

    真实签回的加工承揽合同表体就是「产品名称 + X 米以内具体尺寸见料单 + 面积/单价/金额」，
    与大合同产品表同一粒度。所以这里应当直接进合同表单，而不是拦成「先把料单导进来」。
    """
    import json
    import sqlite3

    page, db_path = _page(monkeypatch, tmp_path, name="contract_only.db")
    select_customer(page, "山东冠鲁玻璃")
    assert page.create_order_no(project_name="歇甲庄", delivery_date="2026-09-30").startswith("已新建一单")
    oid = page.current_order_id()

    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO contracts(order_id, price_rows_json, total_area_m2,"
                 " total_amount) VALUES(?,?,?,?)",
                 (oid,
                  json.dumps([{"product_config": "10mm超白双银Low-E钢化",
                               "size_tier": "6米以内具体尺寸见料单", "area_m2": 189.3,
                               "unit_price": 370.0, "amount": 70041.0}], ensure_ascii=False),
                  189.3, 70041.0))
    conn.commit()
    conn.close()

    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))
    said = page._export_doc("order")  # noqa: SLF001
    assert "表体取自合同里的价档（1 行）" in said
    assert jumps and jumps[-1][0] == "form" and jumps[-1][1]["form"] == "order", "该直接进订单表单"
    said = page.export_contract()
    assert jumps[-1][1]["form"] == "contract", "「导出合同」该进合同表单"


def test_preview_pulls_a_cloud_backed_file_when_the_local_copy_is_gone(monkeypatch, tmp_path):
    """文件上云后，本机没了（换机器/清缓存）仍能预览：_preview_file 走 blobs.materialize
    从 OSS 取回再打开（2026-09-06 与 f6 的 OSS 层接缝；2026-09-12 入口改名 materialize）。"""
    import bll.store.blobs as blobs_mod

    page, _ = _page(monkeypatch, tmp_path, name="oss_preview.db")

    pulled = tmp_path / "取回的料单.xlsx"
    calls: list[dict] = []

    def fake_materialize(conn, row, **kw):
        calls.append(row)
        pulled.write_bytes(b"PK\x03\x04fake xlsx")     # 只要文件存在即可
        return str(pulled), "已从云端取回 取回的料单.xlsx。"

    monkeypatch.setattr(blobs_mod, "materialize", fake_materialize)

    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))
    row = {"id": 1, "src_path": str(tmp_path / "早没了.xlsx"), "archive_path": "",
           "oss_key": "erpf/blobs/ab/abc.xlsx", "preview_kind": "excel",
           "order_id": None, "customer": "山东冠鲁玻璃"}
    said = page._preview_file(row)                       # noqa: SLF001

    assert calls, "本机没有、但有 oss_key，应当从云端取回"
    assert jumps and jumps[-1][0] == "excel", "取回后按 xlsx 进 Excel 编辑页"
    assert "取回的料单.xlsx" in said


def test_preview_without_oss_key_still_says_the_file_is_gone(monkeypatch, tmp_path):
    """没有 oss_key 的文件本机没了，如实说「还没上云、本机也找不到」，**不去碰云端**。

    闸门放在 `oss.load_client` 上而不是取件入口上：取件入口（materialize）本来就该走一遍，
    该验的是「它没有为了一份压根没上过云的文件去连 OSS」。
    """
    import bll.store.oss as oss_mod

    page, _ = _page(monkeypatch, tmp_path, name="no_oss.db")
    monkeypatch.setattr(oss_mod, "load_client",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该碰云端")))
    row = {"id": 1, "src_path": str(tmp_path / "没了.pdf"), "archive_path": "",
           "oss_key": "", "preview_kind": "pdf", "order_id": None, "customer": ""}
    said = page._preview_file(row)                       # noqa: SLF001
    assert "还没上云" in said and "本机也找不到" in said


# ------------------------------------------- 顶栏那两个键并成一个，跳格式页（2026-09-20）

def test_the_merged_button_jumps_to_the_format_page_with_this_order(monkeypatch, tmp_path):
    """用户：「两个按键并成『导出订单/合同』，点击就会跳转到格式页并且自动打开
    『从这一单的文件里选』功能」。"""
    page, _ = _page(monkeypatch, tmp_path)
    select_customer(page, "山东冠鲁玻璃")
    page.create_order_no(project_name="歇甲庄二期", order_no="JX260920001")
    no = page.current_order_no()
    assert no == "JX260920001"
    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))

    said = page.export_doc_via_format()
    # 2026-10-07：到了整理页缺省就是「转 Excel · 加工承揽合同」
    assert jumps == [("format", {"focus": "pick_order_file", "target": "xlsx", "option": "contract"})]
    assert no in said and "整理页" in said                  # 2026-09-24 改版：格式页改叫整理页
    # 顶栏那颗键连的就是它
    btn = next(b for b in page.findChildren(QPushButton) if b.text() == "导出订单/合同")
    btn.click()
    assert jumps[-1] == ("format", {"focus": "pick_order_file", "target": "xlsx", "option": "contract"})


def test_the_merged_button_does_not_mint_a_number_just_to_list_files(monkeypatch, tmp_path):
    """**这条路不建号**（和 `_export_doc` 那条不同）：给一张刚建号的空单列文件，
    列出来必然是空的，等于白弹一个对话框。没锁定就说清为什么没有当前单，且不跳页。"""
    page, _ = _page(monkeypatch, tmp_path)
    assert page.current_order_id() is None
    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))

    said = page.export_doc_via_format()
    assert jumps == [], "没锁定单就不该跳走"
    assert "没有当前单，没有跳到整理页" in said and "订单号" in said and "文件夹" in said
    assert "再点" not in said, "结果只说没跳、为什么，不接下一步"


def test_the_database_path_is_still_reachable_from_the_row_menu(monkeypatch, tmp_path):
    """**按库里这一单直接出单据那条没删**，挪到订单表右键。

    它读的是人核过的库内明细与报价、零模型（铁律 1），而且报价页
    「报价完成，回去出单」整条回程全靠它起头——没有起头的人，那条回程就是
    本仓反复记的「写好了没人调用 = 这个功能不存在」。
    """
    from PySide6.QtWidgets import QMenu

    page, db_path = _page(monkeypatch, tmp_path)
    select_customer(page, "山东冠鲁玻璃")
    page.create_order_no(project_name="歇甲庄二期")
    oid = page.current_order_id()
    _add_lines(db_path, oid, priced=True)
    rows = [o for o in page._order_rows if o.get("id") == oid]   # noqa: SLF001
    assert rows

    menu = QMenu()
    page._orders_menu_extra(menu, rows)                          # noqa: SLF001
    texts = [a.text() for a in menu.actions()]
    assert "按库里这一单出订单…" in texts and "按库里这一单出合同…" in texts

    jumps: list[tuple] = []
    page.navigate.connect(lambda p, q: jumps.append((p, q)))
    said = page._export_row_doc(rows, "contract")                # noqa: SLF001
    assert "已打开合同表单" in said
    assert jumps[-1] == ("form", {"form": "contract", "order_id": oid})
