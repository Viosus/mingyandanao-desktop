"""从库里重跑核对（第 9 条最要命的那一层）。

用户第 9 条抱怨「核对界面完全不知道是触发了什么规则」，规则中文名那一层已经做了。
但更根本的是：**界面上根本没有发起核对的入口**——`run_checks()` 写好了，
生产调用为 0，只有 CLI 在导入时顺手跑过一次，用户看到的永远是那一次的陈旧结果。

这份测试锁住三件事：
1. 从库里重建的核对输入**和当初导入时喂进去的是同一批东西**（不多不少）；
2. **如实交代这一次拿什么跑的**——尤其是「还有多少张任务单没归属、没参与核对」，
   因为「没查出问题」很可能只是材料根本没喂进去（铁律 3）；
3. 两个 2026-08-29 实测抓到的真缺陷不许回归：
   - 表尾备注存了却读不回来（当年表现为复尺闸门恒零命中；那条规则已删，备注仍要读回来）；
   - 带价料单与提料分单一起喂 → 每片玻璃查两遍。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.check import from_db  # noqa: E402
from bll.check.from_db import (  # noqa: E402
    dedupe_material_views,
    describe_inputs,
    pick_order_id,
    run_check_from_db,
)
from bll.store import db, stores  # noqa: E402
from schemas.order import (  # noqa: E402
    Contract,
    MaterialLine,
    MaterialList,
    MaterialSheet,
    TaskLine,
    TaskSheet,
)

_GATE = "备注：待现场复尺、尺寸无误后方可下单!"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def context_from_db(conn, order_id=None):
    """库里的单据还原成核对输入（同 `run_check_from_db` 里那两步）。"""
    return from_db._with_drawings(conn, order_id, from_db._load_documents(conn, order_id))  # noqa: SLF001


def _lines(nos: list[str]) -> list[MaterialLine]:
    return [MaterialLine(seq=i + 1, glass_no=no, product_config="8超白+12A+8超白",
                         width_mm=1200, height_mm=2400, qty=1,
                         piece_area_m2=2.88, total_area_m2=2.88, unit_price=128.0)
            for i, no in enumerate(nos)]


def _seed_order(conn, *, two_views: bool = True) -> int:
    conn.execute("INSERT INTO orders(order_no, customer, project_name)"
                 " VALUES('JX260814001','山东冠鲁','歇甲庄村A地块')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    stores.save_contract(conn, Contract(customer="山东冠鲁"),
                         order_id=oid)

    priced = MaterialList(has_price=True, project_name="歇甲庄村A地块", sheets=[
        MaterialSheet(sheet_name="1-玻璃单", notes=[_GATE], lines=_lines(["A-1", "A-2"]))])
    stores.save_material_list(conn, priced, order_id=oid, file_id=1)
    if two_views:
        # 提料分单 = 带价版删掉单价列，**同一批玻璃的另一种写法**
        plain = MaterialList(has_price=False, project_name="歇甲庄村A地块", sheets=[
            MaterialSheet(sheet_name="1-玻璃单", notes=[_GATE],
                          lines=_lines(["A-1", "A-2"]))])
        for sheet in plain.sheets:
            for line in sheet.lines:
                line.unit_price = None
        stores.save_material_list(conn, plain, order_id=oid, file_id=2)

    stores.save_task_sheet(conn, TaskSheet(
        task_no="JX260813001.1", customer="山东冠鲁", process_flow=["切割", "磨边", "中空"],
        lines=[TaskLine(seq=1, glass_no="A-1", width_mm=1200, height_mm=2400, qty=1)],
    ), order_id=oid)
    conn.commit()
    return oid


# ---------------------------------------------------------------- 表尾备注回读

def test_material_notes_round_trip(conn) -> None:
    """存了就要读得回来。这条不成立，靠备注的东西在库路径下全都落空。"""
    oid = _seed_order(conn, two_views=False)
    loaded = stores.load_material_lists(conn, order_id=oid)
    assert loaded, "料单没读回来"
    assert loaded[0].sheets[0].notes == [_GATE], "表尾备注丢了"


def test_footer_notes_survive_the_database_round_trip(conn) -> None:
    """料单表尾备注必须能从库里读回来。

    原先这条是 `test_rescale_gate_fires_from_the_database`，靠「复尺闸门查不查得出」
    间接验它。那条规则 2026-09-15 按用户要求删了，**但它守的那个 bug 是真的**
    （2026-08-29：`notes_json` 只写不读，从库里重建 CheckContext 时备注恒为空），
    所以改成直接验读回来这一步——备注现在仍由 `bll/exports.py` 在用。
    """
    _seed_order(conn, two_views=False)
    ctx, _inputs = context_from_db(conn)
    notes = [n for ml in ctx.material_lists for sh in ml.sheets for n in sh.notes]
    assert notes, "表尾备注一条都没读回来——存了读不回来等于没存"


# ---------------------------------------------------------------- 同批去重

def test_two_views_of_one_batch_are_deduped(conn) -> None:
    """带价料单与提料分单是同一批玻璃的两种写法，只能算一份。"""
    oid = _seed_order(conn, two_views=True)
    assert len(stores.load_material_lists(conn, order_id=oid)) == 2

    ctx, inputs = context_from_db(conn, oid)
    assert len(ctx.material_lists) == 1, "两个视图都喂进去了，每片玻璃会查两遍"
    assert inputs["material_views_dropped"] == 1
    assert ctx.material_lists[0].has_price, "该留带价版（分单是从它删列做出来的）"


def test_genuinely_different_lists_are_both_kept(conn) -> None:
    """编号不同 = 不同批次的料单，**必须都留下**，不许因为「有两份」就丢一份。"""
    a = MaterialList(has_price=True, sheets=[
        MaterialSheet(sheet_name="南楼", lines=_lines(["A-1", "A-2"]))])
    b = MaterialList(has_price=True, sheets=[
        MaterialSheet(sheet_name="北楼", lines=_lines(["B-1", "B-2"]))])
    kept, dropped = dedupe_material_views([a, b])
    assert len(kept) == 2 and dropped == 0


def test_lists_without_glass_numbers_are_kept(conn) -> None:
    """认不出编号的照单收——判不了就别擅自丢（铁律 3）。"""
    blank = MaterialList(has_price=False, sheets=[
        MaterialSheet(sheet_name="空", lines=[MaterialLine(seq=1, qty=1)])])
    kept, dropped = dedupe_material_views([blank, blank])
    assert len(kept) == 2 and dropped == 0


def test_same_numbers_with_different_sizes_are_two_batches_and_both_kept() -> None:
    """2026-09-16 用户报：两批玻璃编号一样、尺寸不同，第二批被当成「另一种写法」整份丢掉。

    「同一批玻璃的两种写法」要逐行（编号 + 宽 + 高 + 数量）都一样才算；
    只有编号一样的，是两批玻璃，两份都得留下。
    """
    first = [MaterialLine(seq=1, glass_no="A-1", width_mm=1200, height_mm=2400, qty=2),
             MaterialLine(seq=2, glass_no="A-2", width_mm=1200, height_mm=2400, qty=2)]
    second = [MaterialLine(seq=1, glass_no="A-1", width_mm=1000, height_mm=2000, qty=2),
              MaterialLine(seq=2, glass_no="A-2", width_mm=1000, height_mm=2000, qty=2)]
    a = MaterialList(has_price=True, sheets=[MaterialSheet(sheet_name="一批", lines=first)])
    b = MaterialList(has_price=False, sheets=[MaterialSheet(sheet_name="二批", lines=second)])
    kept, dropped = dedupe_material_views([a, b])
    assert len(kept) == 2 and dropped == 0


def test_the_priced_list_and_its_split_copy_still_collapse_to_one() -> None:
    """分单 = 带价版删掉单价列：编号、尺寸、数量逐行相同，单价一列没了——照旧只算一份。"""
    a = MaterialList(has_price=True, sheets=[
        MaterialSheet(sheet_name="1-玻璃单", lines=_lines(["A-1", "A-2"]))])
    b = MaterialList(has_price=False, sheets=[
        MaterialSheet(sheet_name="1-玻璃单", lines=[
            ln.model_copy(update={"unit_price": None}) for ln in _lines(["A-1", "A-2"])])])
    kept, dropped = dedupe_material_views([b, a])
    assert len(kept) == 1 and dropped == 1
    assert kept[0].has_price


# ---------------------------------------------------------------- 如实交代输入

def test_inputs_are_recorded_on_the_run(conn) -> None:
    """这一次拿什么跑的要写进库——只有配上输入清单才说得清「为什么没查出问题」。"""
    oid = _seed_order(conn)
    run_id, _said = run_check_from_db(conn, oid)
    raw = conn.execute("SELECT inputs_json FROM check_runs WHERE id = ?",
                       (run_id,)).fetchone()[0]
    inputs = json.loads(raw)
    assert inputs["order_id"] == oid
    assert inputs["has_contract"] is True
    assert inputs["material_lists"] == 1 and inputs["material_views_dropped"] == 1
    assert inputs["task_sheets"] == 1


def test_unassigned_task_sheets_are_called_out(conn) -> None:
    """没归属的任务单**没参与核对**，这件事必须说出来。"""
    oid = _seed_order(conn)
    for i in range(3):
        stores.save_task_sheet(conn, TaskSheet(task_no=f"JX-孤儿-{i}"))   # 不给 order_id
    conn.commit()

    _run_id, said = run_check_from_db(conn, oid, backfill=False)
    assert "3 张任务单还没归到任何订单" in said
    assert "没参与核对" in said
    # 2026-09-28 铁律 12：原先还要求带「请明言AI 把它们移动…」那条补救的下一步，删了；
    # 事实（几张没归单、这一次没参与）照钉
    assert "请" not in said and "再跑一次" not in said


def test_describe_inputs_says_what_is_missing(conn) -> None:
    """缺什么就说缺什么，不含糊（铁律 3）。"""
    said = describe_inputs({"has_contract": False, "material_lists": 0,
                            "task_sheets": 0, "task_sheets_unassigned": 0})
    assert "没有合同" in said and "没有料单" in said and "没有任务单" in said


def test_describe_inputs_is_plain_text() -> None:
    """这句话会直接显示在界面上，不许带 Markdown 记号（铁律 5）。"""
    said = describe_inputs({"has_contract": True, "material_lists": 2,
                            "material_lines": 150, "task_sheets": 15,
                            "task_lines": 75, "task_sheets_unassigned": 365,
                            "material_views_dropped": 1})
    for marker in ("**", "##", "`", "*", "_"):
        assert marker not in said, f"输入清单里出现了 Markdown 记号 {marker!r}：{said}"


# ---------------------------------------------------------------- 空库与边界

def test_empty_database_refuses_instead_of_saving_a_blank_run(conn) -> None:
    """库里没订单时**不落库**——存一次空核对没意义，还会把历史冲掉。"""
    run_id, said = run_check_from_db(conn)
    assert run_id is None
    assert "还没有订单" in said
    assert conn.execute("SELECT COUNT(*) FROM check_runs").fetchone()[0] == 0


def test_order_with_no_documents_is_reported(conn) -> None:
    conn.execute("INSERT INTO orders(customer) VALUES('空单')")
    conn.commit()
    run_id, said = run_check_from_db(conn)
    assert run_id is None and "一份单据都没有" in said
    # 2026-10-23：这一单按订单号叫，没号用客户认（不再说「编号 N」那个库里的 id）
    assert "「空单」这一单（订单号未提供）" in said and "编号" not in said, said


def test_pick_order_takes_the_latest(conn) -> None:
    conn.execute("INSERT INTO orders(customer) VALUES('旧')")
    conn.execute("INSERT INTO orders(customer) VALUES('新')")
    conn.commit()
    newest = conn.execute("SELECT id FROM orders ORDER BY id DESC LIMIT 1").fetchone()[0]
    assert pick_order_id(conn) == newest


def test_backfill_runs_before_the_check(conn) -> None:
    """先补归属再跑，否则任务单一张都取不到、发现数凭空少一大截。"""
    oid = _seed_order(conn, two_views=False)
    conn.execute("UPDATE task_sheets SET order_id = NULL")
    conn.commit()

    run_check_from_db(conn, oid, backfill=True)
    assigned = conn.execute(
        "SELECT COUNT(*) FROM task_sheets WHERE order_id IS NOT NULL").fetchone()[0]
    assert assigned == 1, "跑核对之前没有补任务单归属"


# ---------------------------------------------------------------- 界面与 AI 入口

def test_ai_tool_is_a_write_operation() -> None:
    """run_check 会往库里写一次 check_run → **必须过确认卡片**（铁律 2）。"""
    from bll.ai.tools import TOOLS

    spec = TOOLS["run_check"]
    assert spec.readonly is False, "run_check 被当成只读工具了，会绕过确认卡片"
    assert spec.surface == "data"


def test_ai_tool_and_page_share_one_code_path() -> None:
    """界面按钮与 AI 工具走同一个函数——两处各写一遍迟早口径分叉。"""
    tools_src = (ROOT / "bll" / "ai" / "tools.py").read_text(encoding="utf-8")
    page_src = (ROOT / "activity" / "check_activity.py").read_text(encoding="utf-8")
    orc_src = (ROOT / "bll" / "check" / "orchestrate.py").read_text(encoding="utf-8")
    assert "from bll.check.from_db import run_check_from_db" in tools_src
    # 2026-10-26 起页面经 orchestrate.run_check_now（网页版核对同一份）走到同一个函数
    assert "orchestrate.run_check_now" in page_src
    assert "from bll.check.from_db import run_check_from_db" in orc_src


def test_check_page_still_has_a_way_to_start_a_check() -> None:
    """界面上要真的有发起核对的入口——这是第 9 条最要命的那一层，**没有消失**。

    2026-09-11 用户拍板把「跑核对」按钮去掉，改成「文件拖进核对框就自动核对」，
    所以入口从一个按钮变成了两条路，两条都要在：
    - 按框核对：框里文件一变就自动跑（`run_box_check`）；
    - 按库里那一单核对：`run_check()` 留着，补件导入之后要重跑它，AI 工具也走这条。
    **这条用例不许退回成「有个按钮」**——否则等于把用户拍板的改动又测回去了。
    """
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from activity.check_activity import CheckActivity

    _app = QApplication.instance() or QApplication([])
    page = CheckActivity()
    assert not hasattr(page, "_run_btn"), "「跑核对」按钮应当已经去掉了（2026-09-11 用户）"
    assert callable(page.run_check), "按库里那一单核对这条路不能跟着按钮一起没了"
    assert callable(page.run_box_check), "按核对框自动核对这条路没有接上"
    assert len(page._boxes) >= 2, "开页至少摆两个核对框"       # noqa: SLF001


def test_run_check_does_not_block_the_gui() -> None:
    """380 张任务单跑十条规则要几秒，必须在工作线程里跑。"""
    src = (ROOT / "activity" / "check_activity.py").read_text(encoding="utf-8")
    assert "class _RunCheckWorker(QThread)" in src
    assert "本线程不碰任何 Qt 控件" in src


# ---------------------------------------------------------------- 结构化来源

def test_findings_carry_their_source_file(conn) -> None:
    """每条发现都要能指回**具体那一份**文件（第 4 条的底座）。

    2026-08-29 之前 `check_findings.file_id` 全库为空，右键「打开所属文件」
    对每一条都只能降级到订单级说「没记录具体是哪一份」。
    """
    conn.execute("INSERT INTO files(src_path, sha256, kind) VALUES(?,?,?)",
                 ("D:/单据/料单.xls", "m" * 8, "material_list"))
    mfid = conn.execute("SELECT id FROM files").fetchone()[0]
    conn.execute("INSERT INTO orders(customer) VALUES('甲')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]

    ml = MaterialList(has_price=True, sheets=[
        MaterialSheet(sheet_name="1-玻璃单", notes=[_GATE], lines=_lines(["A-1"]))])
    # 故意把单件面积写错，让 area-formula 在**料单侧**报一条 —— 这条测的是
    # 「发现能不能指回源文件」，得有一条来自料单的发现当载体。原先靠的是
    # rescale-gate（表尾备注那条），它 2026-09-15 按用户要求删了。
    ml.sheets[0].lines[0].piece_area_m2 = 9.99
    stores.save_material_list(conn, ml, order_id=oid, file_id=mfid)
    conn.commit()

    run_id, _said = run_check_from_db(conn, oid)
    rows = conn.execute(
        "SELECT file_id, source_kind, source_ref FROM check_findings"
        " WHERE check_run_id = ? AND source_kind = 'material_list'", (run_id,)).fetchall()
    assert rows, "料单侧一条发现都没有，这条测不到「指回源文件」"
    assert rows[0]["file_id"] == mfid, "发现没指回它来自的那份文件"
    assert rows[0]["source_kind"] == "material_list"
    assert rows[0]["source_ref"].endswith("料单.xls")


def test_right_click_opens_the_exact_file(conn) -> None:
    """端到端：从一条发现右键「打开所属文件」，要拿到**那一份**而不是订单级降级。"""
    from bll.store import links

    conn.execute("INSERT INTO files(src_path, sha256, kind) VALUES(?,?,?)",
                 ("D:/单据/料单.xls", "m" * 8, "material_list"))
    mfid = conn.execute("SELECT id FROM files").fetchone()[0]
    conn.execute("INSERT INTO orders(customer) VALUES('甲')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    ml = MaterialList(has_price=True, sheets=[
        MaterialSheet(sheet_name="1-玻璃单", notes=[_GATE], lines=_lines(["A-1"]))])
    ml.sheets[0].lines[0].piece_area_m2 = 9.99      # 同上：要一条料单侧的发现当载体
    stores.save_material_list(conn, ml, order_id=oid, file_id=mfid)
    conn.commit()

    run_id, _ = run_check_from_db(conn, oid)
    fid = conn.execute(
        "SELECT id FROM check_findings WHERE check_run_id = ? AND file_id IS NOT NULL"
        " LIMIT 1", (run_id,)).fetchone()
    assert fid, "没有一条发现带上文件"
    ref = links.resolve_file(conn, "check_finding", {"id": fid[0]})
    assert ref.ok and ref.src_path.endswith("料单.xls")


def test_source_is_not_parsed_out_of_the_where_string() -> None:
    """来源必须由规则直接带上，**不许解析 where 字符串反推**。

    任务单类的 where 只有单号没有路径（「生产任务单 JX260813001（第 3 页）/楼层编号 A-1」），
    解析出来的东西根本不是路径——那样只会得到一堆对不上的 file_id。
    """
    src = (ROOT / "bll" / "check" / "rules.py").read_text(encoding="utf-8")
    assert "def _source_of(" in src
    store_src = (ROOT / "bll" / "store" / "stores.py").read_text(encoding="utf-8")
    assert "_file_id_index" in store_src and "_norm_path" in store_src


def test_path_matching_survives_slash_and_case_differences() -> None:
    """契约里的路径原文与 files.src_path 可能斜杠/大小写不同，不归一就永远对不上。"""
    from bll.store.stores import _norm_path

    assert _norm_path("D:\单据\料单.XLS") == _norm_path("d:/单据/料单.xls")
    assert _norm_path("") == ""


def test_loaders_restore_source_file(conn) -> None:
    """三个 loader 都要把 source_file 读回来——不然发现指不回文件。"""
    conn.execute("INSERT INTO files(src_path, sha256, kind) VALUES(?,?,?)",
                 ("D:/单据/x.xls", "z" * 8, "x"))
    fid = conn.execute("SELECT id FROM files").fetchone()[0]
    conn.execute("INSERT INTO orders(customer) VALUES('甲')")
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]

    stores.save_contract(conn, Contract(), order_id=oid, file_id=fid)
    stores.save_material_list(conn, MaterialList(sheets=[
        MaterialSheet(sheet_name="s", lines=_lines(["A-1"]))]), order_id=oid, file_id=fid)
    stores.save_task_sheet(conn, TaskSheet(task_no="JX-1"), order_id=oid, file_id=fid)
    conn.commit()

    assert stores.load_contract(conn, order_id=oid).source_file.endswith("x.xls")
    assert stores.load_material_lists(conn, order_id=oid)[0].source_file.endswith("x.xls")
    assert stores.load_task_sheets(conn, order_id=oid)[0].source_file.endswith("x.xls")
