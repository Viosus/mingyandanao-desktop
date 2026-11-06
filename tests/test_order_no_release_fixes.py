"""1.6.0 发版前放行审（2026-10-23）查出的订单号问题，逐条钉住。

两路审读（数据层 / 导入 / 迁移 / 新老并存；界面 / 明言AI / 导出）各自用探针复现过，修法与为什么写在
`bll/store/order_ops.py` 文件头「过渡期的两个例外」与各函数的文件串里。

- 过渡期还没升级的 1.5.0 电脑导入生产任务单只把 JX 号写进老的 `contract_no`：新版按 `order_no` 找不到，原先另立一单、
  文件夹重复——现在认领那一单（`find_order` → `_legacy_holder`，`adopt_order` / `fill_order_no` 把号填给它）；
  新版填号时也写进 `contract_no`，让老电脑认得出（`_mirror_contract_no`）。
- 整理页照资源页开着的那一单印合同号：别家的文件转出来的合同上印的是这一家的号——现在只认框里文件自己挂的那一单
  （`order_ops.order_no_of_files`，与明言AI 那条路同一份）。
- 几份委外单拆开出的合同同名，后一份盖掉前一份（`exports.fresh_path`）。
- 明言AI 的 `open_order` 只收关键词，没号的单点不中（多了 `order_id`）。
- 几处小件：查重提示说撞上的是哪家、新建一单不把「未提供」记进更改记录、改号 / 清号在更改记录里叫对、
  改号的确认卡先核形态、老归档目录只搬确实是这一单的、几百个号的结果句不全列。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.store import changelog, db, order_ops  # noqa: E402


def _old_client_order(conn, *, contract_no="", external="", customer="冠鲁", project="A地块"):
    """照 1.5.0 的写法建一单：号只写在老列里，`order_no` 留着缺省的空串。"""
    cur = conn.execute(
        "INSERT INTO orders(contract_no, external_order_no, customer, customer_raw, project_name, status)"
        " VALUES(?,?,?,?,?,'draft')", (contract_no, external, customer, customer, project))
    conn.commit()
    return int(cur.lastrowid)


def _row(conn, oid):
    return dict(conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone())


# ---------------------------------------------------------------- 过渡期：认领老客户端建的单

def test_adopting_a_sheet_claims_the_order_an_old_client_made_instead_of_a_duplicate():
    conn = db.connect(":memory:")
    old = _old_client_order(conn, contract_no="JX260801010")
    oid, created = order_ops.adopt_order(conn, "JX260801010.1", customer="冠鲁")
    conn.commit()
    assert (oid, created) == (old, False), "认领老客户端那一单，不另立"
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 1
    assert _row(conn, old)["order_no"] == "JX260801010"
    actions = [r["action"] for r in changelog.list_changes(conn, order_id=old)]
    assert "migrate_order_no" in actions


def test_the_erp_number_column_is_claimed_too_and_contract_no_wins():
    conn = db.connect(":memory:")
    by_ext = _old_client_order(conn, external="JX260801011", customer="甲")
    assert order_ops.find_order(conn, "JX260801011")["id"] == by_ext
    by_contract = _old_client_order(conn, contract_no="JX260801012", customer="乙")
    _old_client_order(conn, external="JX260801012", customer="丙")
    assert order_ops.find_order(conn, "JX260801012")["id"] == by_contract


def test_lookup_ignores_old_numbers_that_are_not_order_numbers():
    conn = db.connect(":memory:")
    _old_client_order(conn, contract_no="LS260924001")
    _old_client_order(conn, contract_no="20260814051-1")
    assert order_ops.find_order(conn, "LS260924001") is None
    assert order_ops.find_order(conn, "20260814051-1") is None


def test_a_number_held_in_an_old_column_cannot_be_given_to_another_order():
    conn = db.connect(":memory:")
    old = _old_client_order(conn, contract_no="JX260801013", customer="冠鲁", project="A地块")
    with pytest.raises(ValueError, match="已经有一单") as e:
        order_ops.create_order(conn, customer="乙", order_no="JX260801013")
    assert "冠鲁 · A地块" in str(e.value), "说清撞上的是哪家哪个项目"
    other, _ = order_ops.create_order(conn, customer="乙")
    with pytest.raises(ValueError, match="另一单"):
        order_ops.set_order_no(conn, other, "JX260801013")
    assert order_ops.fill_order_no(conn, other, "JX260801013") == ""
    # 老客户端那一单自己可以照常填上
    assert order_ops.fill_order_no(conn, old, "JX260801013") == "JX260801013"


def test_the_duplicate_message_no_longer_repeats_the_number():
    conn = db.connect(":memory:")
    order_ops.create_order(conn, customer="冠鲁", project_name="A地块", order_no="JX260801014")
    other, _ = order_ops.create_order(conn, customer="乙")
    with pytest.raises(ValueError) as e:
        order_ops.set_order_no(conn, other, "JX260801014")
    assert str(e.value).count("JX260801014") == 1 and "冠鲁 · A地块" in str(e.value)


# ---------------------------------------------------------------- 过渡期：号也写进老列

def test_new_numbers_are_mirrored_into_contract_no_for_old_clients():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲", order_no="JX260801020")
    assert _row(conn, oid)["contract_no"] == "JX260801020"
    order_ops.set_order_no(conn, oid, "JX260801021")
    assert _row(conn, oid)["contract_no"] == "JX260801021", "改号跟着改"
    order_ops.set_order_no(conn, oid, "")
    assert _row(conn, oid)["contract_no"] == "", "清号跟着清"
    adopted, created = order_ops.adopt_order(conn, "JX260801022", customer="乙")
    conn.commit()
    assert created and _row(conn, adopted)["contract_no"] == "JX260801022"


def test_mirroring_replaces_a_temporary_number_but_not_a_paper_contract_number():
    conn = db.connect(":memory:")
    ls = _old_client_order(conn, contract_no="LS260924001")
    order_ops.set_order_no(conn, ls, "JX260801030")
    assert _row(conn, ls)["contract_no"] == "JX260801030"
    paper = _old_client_order(conn, contract_no="20260814051-1")
    order_ops.set_order_no(conn, paper, "JX260801031")
    assert _row(conn, paper)["contract_no"] == "20260814051-1", "纸面合同号老客户端靠它认合同，不动"
    assert _row(conn, paper)["order_no"] == "JX260801031"


def test_mirroring_never_steals_a_contract_no_another_order_holds():
    conn = db.connect(":memory:")
    holder = _old_client_order(conn, contract_no="JX260801040")
    conn.execute("UPDATE orders SET order_no = 'JX260801099' WHERE id = ?", (holder,))   # 号对不上的老行
    conn.commit()
    oid, _ = order_ops.create_order(conn, customer="乙", order_no="JX260801040")
    assert _row(conn, oid)["contract_no"] == "", "老列里那个号别的单占着：不写"
    assert _row(conn, holder)["contract_no"] == "JX260801040"


# ---------------------------------------------------------------- 合同上印的是这些文件自己那一单的号

def _file(conn, order_id, name="a.xls"):
    cur = conn.execute("INSERT INTO files(src_path, order_id) VALUES(?,?)", (f"D:/x/{name}", order_id))
    conn.commit()
    return int(cur.lastrowid)


def test_order_number_for_a_batch_of_files_is_only_given_when_they_all_belong_to_one_numbered_order():
    conn = db.connect(":memory:")
    a, _ = order_ops.create_order(conn, customer="冠鲁", order_no="JX260801050")
    b, _ = order_ops.create_order(conn, customer="别家")
    fa1, fa2, fb = _file(conn, a, "1.xls"), _file(conn, a, "2.xls"), _file(conn, b, "3.xls")
    assert order_ops.order_no_of_files(conn, [fa1, fa2]) == "JX260801050"
    assert order_ops.order_no_of_files(conn, [fa1, None]) == "", "有一份是本机文件：空着"
    assert order_ops.order_no_of_files(conn, [fa1, fb]) == "", "挂在两单上：空着"
    assert order_ops.order_no_of_files(conn, [fb]) == "", "那一单没号：空着"
    assert order_ops.order_no_of_files(conn, []) == ""


def test_the_format_page_no_longer_prints_the_open_folder_on_unrelated_files():
    from activity import format_activity

    src = (ROOT / "activity" / "format_activity.py").read_text(encoding="utf-8")
    assert 'self.order_context().get("order_no")' not in src, "不再照资源页开着的那一单印号"
    assert format_activity._order_no_for_files([None]) == ""
    assert format_activity._order_no_for_files([]) == ""


def test_the_format_page_worker_reads_the_number_from_the_files(monkeypatch):
    from activity import format_activity

    conn = db.connect()
    oid, _ = order_ops.create_order(conn, customer="冠鲁", order_no="JX260801051")
    fid = _file(conn, oid, "合同.xls")
    conn.close()
    assert format_activity._order_no_for_files([fid]) == "JX260801051"


# ---------------------------------------------------------------- 缺省产物名撞上了不盖掉

def test_fresh_path_never_overwrites_an_existing_product(tmp_path):
    from bll import exports

    p = tmp_path / "加工承揽合同_甲_无订单号_20261024_105428.xlsx"
    assert exports.fresh_path(p) == p
    p.write_bytes(b"1")
    second = exports.fresh_path(p)
    assert second.name.endswith("_2.xlsx")
    second.write_bytes(b"2")
    assert exports.fresh_path(p).name.endswith("_3.xlsx")


def test_two_split_contracts_rendered_in_the_same_second_land_in_two_files(monkeypatch):
    from types import SimpleNamespace

    import openpyxl

    from bll import clock
    from bll.formats.any_export import DocPlan, render_plan

    monkeypatch.setattr(clock, "stamp", lambda: "20261024_105428")   # 同一秒
    conn = db.connect()
    outs = []
    for no, (glass, h, w) in (("WW-001", ("A1", 1000, 2000)), ("WW-002", ("B1", 1500, 2500))):
        items = [{"glass_no": glass, "product_config": "6mm钢化", "height_mm": h, "width_mm": w, "qty": 1,
                  "area_m2": h * w / 1e6, "unit_price": 100.0, "amount": round(h * w / 1e6 * 100, 2)}]
        data = {"customer": "广东新华强玻璃", "contract_no": "", "items": items, "order_date": "2026-10-20",
                "products": [{"product_config": "6mm钢化", "items": items}]}
        plan = DocPlan(layout_key="contract_flat", title="加工承揽合同（不附明细）")
        plan.ok = True
        plan.outsource_no = no
        plan.form = SimpleNamespace(values={}, data=data)
        outs.append(render_plan(plan, conn=conn)[0])
    assert outs[0] and outs[1] and outs[0] != outs[1]
    seen = []
    for p in outs:
        ws = openpyxl.load_workbook(p).active
        seen.append({c.value for row in ws.iter_rows() for c in row if c.value in ("A1", "B1")})
    assert seen == [{"A1"}, {"B1"}], "两份各是各的，前一份没被盖掉"


def test_every_default_export_name_goes_through_fresh_path():
    # 合同、订单、大合同 2026-11-05 起走 `exports.doc_file_name`（日期 + 客户 + 项目 + 单据），它里面照样过 `fresh_path`
    for rel in ("bll/exports_contract_xls.py", "bll/exports_order_xls.py", "bll/exports_contract.py",
                "bll/exports_big_contract.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "_exports.doc_file_name(" in src, rel
    assert "_exports.fresh_path(_exports.export_root() /" in (ROOT / "bll/exports_statement_xls.py").read_text(
        encoding="utf-8")
    exports_src = (ROOT / "bll/exports.py").read_text(encoding="utf-8")
    body = exports_src.split("def doc_file_name", 1)[1].split("\ndef ", 1)[0]
    assert "return fresh_path(" in body


# ---------------------------------------------------------------- 明言AI 能按编号打开没号的单

def test_open_order_takes_an_order_id():
    from activity import ui_actions
    from bll.ai import tools

    props = tools.TOOLS["open_order"].parameters["properties"]
    assert "order_id" in props and "keyword" in props
    assert ui_actions.resolve("open_order", {"order_id": 7}) == ("orders", {"order_id": 7}, "")
    assert ui_actions.resolve("open_order", {"keyword": "冠鲁"})[0] == "orders"
    assert ui_actions.resolve("open_order", {})[2], "什么都没给：说原因"
    assert ui_actions.resolve("open_order", {"order_id": "x"})[2]


def test_opening_a_folder_without_a_number_names_customer_and_project():
    src = (ROOT / "activity" / "orders_activity.py").read_text(encoding="utf-8")
    assert "正在打开这一单的文件夹（订单号未提供）" not in src
    assert "已打开这一单的文件夹（订单号未提供）" not in src


# ---------------------------------------------------------------- 小件

def test_changelog_reads_right_for_new_orders_and_number_changes():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲")
    order_ops.set_order_no(conn, oid, "JX260801060")
    order_ops.set_order_no(conn, oid, "JX260801061")
    order_ops.set_order_no(conn, oid, "")
    texts = [r["text"] for r in changelog.list_changes(conn, order_id=oid)]
    assert not any("未提供" in t for t in texts), texts
    assert any(t.startswith("新建订单") for t in texts)
    assert any(t.startswith("填订单号") for t in texts)
    assert any(t.startswith("改订单号") for t in texts)
    assert any(t.startswith("清订单号") for t in texts)


def test_rename_card_is_not_offered_for_a_number_that_cannot_be_used():
    from bll.ai import library_tools, tools

    assert tools.TOOLS["order_rename"].precheck is library_tools.precheck_order_rename
    assert "形态" in library_tools.precheck_order_rename(None, {"order_id": 1, "new_no": "LS1"})
    assert library_tools.precheck_order_rename(None, {"order_id": 1, "new_no": "JX260801070"}) == ""
    assert library_tools.precheck_order_rename(None, {"order_id": 1, "new_no": ""}) == ""


def test_old_archive_folder_of_another_order_is_not_moved(tmp_path, monkeypatch):
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path)
    conn = db.connect(":memory:")
    a, _ = order_ops.create_order(conn, customer="甲", project_name="P", order_no="JX260801080")
    old_dir = importer.archive_dir_for("甲", "P", "JX260801080")
    old_dir.mkdir(parents=True)
    kept = old_dir / "合同.xls"
    kept.write_bytes(b"x")
    conn.execute("INSERT INTO files(src_path, order_id, archive_path) VALUES(?,?,?)",
                 ("D:/x/合同.xls", a, str(kept)))
    conn.commit()
    order_ops.set_order_no(conn, a, "")                       # A 清掉这个号
    c, _ = order_ops.create_order(conn, customer="甲", project_name="P")
    order_ops.set_order_no(conn, c, "JX260801080")            # C 填上同一个号
    said = order_ops.set_order_no(conn, c, "JX260801081")     # 再改：老目录是 A 的，不搬
    assert "归档目录已改名" not in said
    assert kept.is_file()


def test_a_long_list_of_numbers_is_cut_short():
    from bll.sources.importer import _some_nos

    nos = [f"JX26080{i:04d}" for i in range(278)]
    said = _some_nos(nos)
    assert said.endswith("共 278 个") and len(said) < 60
    assert _some_nos(nos[:2]) == "、".join(nos[:2])


# ---------------------------------------------------------------- 复核（同日第二轮）：修补自己带进来的

def test_a_cleared_number_can_move_to_another_order_and_is_not_claimed_back():
    """1.5.0 采用的单两格老列都写着号：人清掉之后，号要能挪到别的单上，再导任务单也不认领回来。"""
    conn = db.connect(":memory:")
    a = _old_client_order(conn, contract_no="JX260801001", external="JX260801001", customer="客户JX", project="P1")
    order_ops.adopt_order(conn, "JX260801001", customer="客户JX")       # 认领上
    conn.commit()
    assert _row(conn, a)["order_no"] == "JX260801001"
    order_ops.set_order_no(conn, a, "")                                     # 人发现填错了，清掉
    assert _row(conn, a)["external_order_no"] == "" and _row(conn, a)["contract_no"] == ""
    b, _ = order_ops.create_order(conn, customer="客户JX", project_name="P2")
    assert "已填上" in order_ops.set_order_no(conn, b, "JX260801001")     # 挪到 B 上
    oid, created = order_ops.adopt_order(conn, "JX260801001.3", customer="客户JX")
    conn.commit()
    assert (oid, created) == (b, False)
    assert _row(conn, a)["order_no"] == "", "清掉的号没被认领回 A"


def test_claiming_folds_the_old_number_like_the_migration_does():
    conn = db.connect(":memory:")
    low = _old_client_order(conn, contract_no="jx260801201")
    split = _old_client_order(conn, contract_no="JX260801202.1")
    assert order_ops.find_order(conn, "JX260801201")["id"] == low
    assert order_ops.find_order(conn, "JX260801202")["id"] == split
    _old_client_order(conn, contract_no="JX2608012030")                  # 长一位的不算
    assert order_ops.find_order(conn, "JX260801203") is None


def test_the_migration_also_writes_the_number_where_old_clients_look():
    from bll.store import order_no_move

    conn = db.connect(":memory:")
    oid = _old_client_order(conn, contract_no="LS261024002", external="JX260801002")
    n = order_no_move.apply(conn, order_no_move.plan(conn))
    assert n == 1
    assert _row(conn, oid)["order_no"] == "JX260801002"
    assert _row(conn, oid)["contract_no"] == "JX260801002", "1.5.0 按 contract_no 认得出它"


def test_a_file_attached_through_its_task_sheet_belongs_to_that_order():
    conn = db.connect(":memory:")
    a, _ = order_ops.create_order(conn, customer="冠鲁", order_no="JX260801090")
    b, _ = order_ops.create_order(conn, customer="冠鲁", order_no="JX260801091")
    loose = _file(conn, None, "任务单.pdf")
    conn.execute("INSERT INTO task_sheets(task_no, file_id, order_id) VALUES(?,?,?)", ("JX260801090.1", loose, a))
    conn.commit()
    assert order_ops.order_no_of_files(conn, [loose]) == "JX260801090"
    conn.execute("INSERT INTO task_sheets(task_no, file_id, order_id) VALUES(?,?,?)", ("JX260801091.1", loose, b))
    conn.commit()
    assert order_ops.order_no_of_files(conn, [loose]) == "", "一份任务单挂进了两单：认不出"


def test_the_changelog_action_column_says_fill_change_or_clear():
    conn = db.connect(":memory:")
    oid, _ = order_ops.create_order(conn, customer="甲")
    for no in ("JX260801060", "JX260801061", ""):
        order_ops.set_order_no(conn, oid, no)
    acts = [r["action_zh"] for r in changelog.list_changes(conn, order_id=oid)]
    assert {"填订单号", "改订单号", "清订单号"} <= set(acts), acts


def test_the_summary_title_of_an_order_without_a_number_reads_once():
    # 那一句 2026-10-26 挪进 bll/widgets/folder_text.py（网页版资源页同一份），资源页转调
    src = (ROOT / "bll" / "widgets" / "folder_text.py").read_text(encoding="utf-8")
    assert '当前单「{who or \'这一单\'}」（订单号未提供）的概况' in src
    page = (ROOT / "activity" / "orders_activity.py").read_text(encoding="utf-8")
    assert "当前单{order_said(order)}的概况" not in src + page
