"""`where_text` 是忽略功能的持久化签名——**改它一个字符，现场已忽略的发现全部复活**。

为什么要有这个文件（2026-09-14）
--------------------------------
`check_dismissals` 存的签名是 `(rule_id, where_text)` 两列
（`bll/check/dismiss.py:36-39` 写、`:66-71` 套）。重跑核对会生成全新的 findings 行，
靠这个签名把它们重新标成已忽略。于是：

    改 `rules._ml_where` / `_ts_where` 的文案 → 新行的 where_text 对不上旧签名
    → 现场判过「不算事」的发现，下一次核对全部重新冒出来。

**而且是静默的**：不报错、不红任何测试、界面上也没有提示，只有运营发现
「我明明忽略过的东西怎么又回来了」。共库上又不能给 `check_dismissals` 加列
（`erpf_app` 无 ALTER），换稳定签名这条路走不通。

所以这里把基线字符串写死。2026-09-14 那次「位置列看不懂」的改造，解法是
**在显示层重排**（`bll/check/present.split_where`），这两句一个字没动——
`_ml_where` 里仍然塞完整绝对路径。看着像个待修的不一致（`cross_box` 那边已经
只取文件名），但那是显示口径，不是这里。要动，先改这个文件并想清楚迁移。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.check import dismiss  # noqa: E402
from bll.check.rules import _ml_where, _ts_where  # noqa: E402
from bll.store import db as db_mod, stores  # noqa: E402
from schemas.order import (  # noqa: E402
    CheckFinding,
    CheckReport,
    MaterialList,
    TaskSheet,
)


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def test_material_where_format_is_frozen() -> None:
    """料单出处的基线。**含完整路径**——这是签名的一半，不许「顺手缩成文件名」。"""
    ml = MaterialList(source_file=r"E:\单据\26.8.13山东冠鲁歇甲城料单带单价.xls")
    assert _ml_where(ml, "1-玻璃单", "BL-101", 1) == \
        r"料单「E:\单据\26.8.13山东冠鲁歇甲城料单带单价.xls」/1-玻璃单/玻璃编号 BL-101"
    # 没有玻璃编号时退回序号
    assert _ml_where(ml, "1-玻璃单", "", 7) == \
        r"料单「E:\单据\26.8.13山东冠鲁歇甲城料单带单价.xls」/1-玻璃单/第 7 行"
    # 连 source_file 都没有时退回项目名，再退回「料单」两个字
    assert _ml_where(MaterialList(project_name="歇甲城"), "表1", "A-1", None) == \
        "料单「歇甲城」/表1/玻璃编号 A-1"
    assert _ml_where(MaterialList(), "表1", "A-1", None) == "料单「料单」/表1/玻璃编号 A-1"


def test_task_sheet_where_format_is_frozen() -> None:
    """任务单出处的基线。**不写路径**。

    2026-10-23 换过一次（用户「合同号和任务单号都弃用，只用订单号」）：原先是「任务单 <任务单号>」，
    现在是「生产任务单 <订单号>（第 N 页）」——任务单号去掉分单序就是订单号，同一单几张分单靠页码分开，
    页码进出处之后双击直接停到那一页。老签名由 `dismiss.apply_dismissals` 认回来，
    见下面 `test_dismissals_made_on_the_old_task_where_survive_the_new_wording`。"""
    ts = TaskSheet(task_no="JX260802009.1", page_no=12,
                   source_file=r"D:\x\ReportServer.pdf")
    assert _ts_where(ts) == "生产任务单 JX260802009（第 12 页）"
    assert _ts_where(ts, "BL-101") == "生产任务单 JX260802009（第 12 页）/楼层编号 BL-101"
    assert _ts_where(ts, "", 3) == "生产任务单 JX260802009（第 12 页）/订序 3"
    # 没页码不编页码；认不出订单号的用文件名，任务单号本身不上屏
    assert _ts_where(TaskSheet(task_no="JX260802009.1")) == "生产任务单 JX260802009"
    assert _ts_where(TaskSheet(task_no="ABC-1", page_no=3, source_file=r"D:\x\R.pdf"), "A-1") == \
        "生产任务单「R.pdf」（第 3 页）/楼层编号 A-1"
    assert _ts_where(TaskSheet()) == "生产任务单"
    assert "D:" not in _ts_where(ts, "BL-101")


def test_dismiss_survives_a_rerun(conn) -> None:
    """忽略 → 重跑 → 仍然是已忽略。这是签名真正要保证的事。"""
    def _report():
        return CheckReport(findings=[
            CheckFinding(rule_id="flow-remark-consistency", severity="warning",
                         message="料单要求现场复尺后方可下单",
                         where=r"料单「E:\单据\a.xls」/1-玻璃单/表尾备注"),
            CheckFinding(rule_id="area-formula", severity="error",
                         message="单件面积与宽×高不符",
                         where=r"料单「E:\单据\a.xls」/1-玻璃单/玻璃编号 BL-101"),
        ], summary="", passed=False, checked_rules=["flow-remark-consistency", "area-formula"])

    run1 = stores.save_check_report(conn, _report(), order_id=None)
    rows = conn.execute("SELECT id FROM check_findings WHERE check_run_id = ?"
                        " AND rule_id = 'flow-remark-consistency'", (run1,)).fetchall()
    dismiss.dismiss_findings(conn, [int(rows[0]["id"])])

    run2 = stores.save_check_report(conn, _report(), order_id=None)
    dismiss.apply_dismissals(conn, run2)
    got = {r["rule_id"]: r["dismissed"] for r in conn.execute(
        "SELECT rule_id, dismissed FROM check_findings WHERE check_run_id = ?", (run2,))}
    assert got["flow-remark-consistency"] == 1, "忽略过的那条重跑后应当仍是已忽略"
    assert got["area-formula"] == 0, "没忽略过的那条不该被连累"


def test_dismissals_made_on_the_old_task_where_survive_the_new_wording(conn) -> None:
    """2026-10-23 任务单出处改了写法：老签名「任务单 JX….1/楼层编号 X」按订单号 + 后半截认回来，
    新的一次核对里同一处照旧是已忽略；取消忽略时新老两条签名一起撤，下一次不再被标回去。"""
    conn.execute("INSERT INTO check_dismissals(rule_id, where_text) VALUES(?, ?)",
                 ("area-formula", "任务单 JX260802009.1/楼层编号 BL-101"))
    conn.commit()

    def _report():
        return CheckReport(findings=[
            CheckFinding(rule_id="area-formula", severity="error", message="单件面积与宽×高不符",
                         where="生产任务单 JX260802009（第 12 页）/楼层编号 BL-101"),
            CheckFinding(rule_id="area-formula", severity="error", message="单件面积与宽×高不符",
                         where="生产任务单 JX260802009（第 12 页）/楼层编号 BL-102"),
            CheckFinding(rule_id="perimeter-formula", severity="error", message="周长不符",
                         where="生产任务单 JX260802009（第 12 页）/楼层编号 BL-101"),
        ], summary="", passed=False, checked_rules=["area-formula", "perimeter-formula"])

    run = stores.save_check_report(conn, _report(), order_id=None)
    assert dismiss.apply_dismissals(conn, run) == 1
    got = [(r["rule_id"], r["where_text"], r["dismissed"]) for r in conn.execute(
        "SELECT rule_id, where_text, dismissed FROM check_findings WHERE check_run_id = ? ORDER BY id", (run,))]
    assert [d for _r, _w, d in got] == [1, 0, 0], got

    hit = conn.execute("SELECT id FROM check_findings WHERE check_run_id = ? AND dismissed = 1",
                       (run,)).fetchone()["id"]
    dismiss.restore_findings(conn, [int(hit)])
    assert conn.execute("SELECT COUNT(*) FROM check_dismissals").fetchone()[0] == 0
    run2 = stores.save_check_report(conn, _report(), order_id=None)
    assert dismiss.apply_dismissals(conn, run2) == 0


def test_display_layer_never_feeds_back_into_where(conn) -> None:
    """显示层怎么重排都行，**但库里那一列必须一字不差**。"""
    from bll.check.present import split_where

    where = r"料单「E:\单据\a.xls」/1-玻璃单/玻璃编号 BL-101"
    report = CheckReport(findings=[
        CheckFinding(rule_id="area-formula", severity="error", message="x", where=where),
    ], summary="", passed=False, checked_rules=["area-formula"])
    run = stores.save_check_report(conn, report, order_id=None)

    stored = conn.execute("SELECT where_text FROM check_findings WHERE check_run_id = ?",
                          (run,)).fetchone()["where_text"]
    assert stored == where, "落库的 where_text 必须是原值"

    at_file, at = split_where(stored)
    assert at_file == "a.xls" and at == "1-玻璃单 · 玻璃编号 BL-101"
    assert stored == where, "split_where 是纯函数，不许回写"
