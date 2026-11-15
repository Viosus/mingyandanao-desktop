"""对话接上「读任意文件 / 转格式 / 核对」，产物摆进对话（2026-09-20 用户那一条）。

用户原话：「现在对话框的 qwen3.8 读文件读不了，也不能使用转格式和核对的功能，
但这些功能都在软件中存在。需要把它和这一切打通，并且可以在会话中给到用户加工好的文件」。

这份用例盯着四件事（前三件是「打通」，第四件是「真的交到手里」）：
1. `read_file` 认得 Excel 之外的格式，扫描件如实说读不出并指路，**不装作读出来了**；
2. `convert_file` 走的是格式页那几条出口，产物登记进档案并挂上 `ctx.outputs`；
3. `check_files` 出的是核对页那份报告（2026-09-20 起两节：要核实的 / 其他可关注的），
   一个数都不自己算；
4. 工具面里**仍然一个 `path` 参数都没有**（2026-09-15「本机盘接口全部弃用」的护栏，
   这一批新工具最容易把它破了）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import file_tools                                    # noqa: E402
from bll.ai.tools import TOOLS, ToolContext                      # noqa: E402
from bll.store import db                                         # noqa: E402


@pytest.fixture()
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _file(conn, path: str, *, doc_kind: str = "contract") -> int:
    cur = conn.execute(
        "INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES(?,?,?,?)",
        ("x" * 64, str(path), "file", doc_kind))
    conn.commit()
    return int(cur.lastrowid)


def _txt(tmp_path, name="下单资料.txt", body="客户：山东冠鲁\n合同号：20260814051-1\n") -> Path:
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return p


def _png(tmp_path, name="回传合同.png") -> Path:
    """一张真的 PNG（内容随便，但必须打得开——打不开走的是「读崩了」那条分支）。"""
    from PIL import Image

    p = tmp_path / name
    Image.new("RGB", (8, 8), (255, 255, 255)).save(str(p))
    return p


def _serve(monkeypatch, path) -> None:
    """让取件直接给出这条本机路径（云端那一段有它自己的用例，这里只管上层）。"""
    from bll.store import blobs

    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(path), ""))


# ---------------------------------------------------------------- 读文件

def test_read_file_reads_the_formats_excel_read_never_could(conn, tmp_path, monkeypatch):
    """一份 txt / Word / PDF 在此之前对话这一侧**一条工具都读不了**。"""
    src = _txt(tmp_path)
    _serve(monkeypatch, src)
    fid = _file(conn, src)

    raw = file_tools.read_file(conn, {"file_id": fid})

    assert "山东冠鲁" in raw and "20260814051-1" in raw


def test_read_file_relays_the_fetch_note_verbatim(conn, tmp_path, monkeypatch):
    """取件说明是实话（「还没上云，读的是本机那份」），必须原样回灌给模型。"""
    src = _txt(tmp_path)
    from bll.store import blobs

    monkeypatch.setattr(blobs, "materialize",
                        lambda c, row, **kw: (str(src), "这份还没上云，打开的是本机那份。"))
    raw = file_tools.read_file(conn, {"file_id": _file(conn, src)})

    assert "还没上云" in raw


def test_read_file_does_not_pretend_to_read_a_scan(conn, tmp_path, monkeypatch):
    """扫描件与照片没有电子文字：如实说读不出**并指出走哪条路**，绝不交一段空正文了事。"""
    img = _png(tmp_path)
    _serve(monkeypatch, img)

    raw = file_tools.read_file(conn, {"file_id": _file(conn, img)})

    assert "没有电子文字" in raw
    assert "convert_file" in raw and "text" in raw


def test_read_file_says_when_it_did_not_give_everything(conn, tmp_path, monkeypatch):
    """截断要说出来——「给了前 N 字」与「这份就这么多」在模型眼里长得一模一样。"""
    src = _txt(tmp_path, body="甲" * 5000)
    _serve(monkeypatch, src)

    raw = file_tools.read_file(conn, {"file_id": _file(conn, src), "max_chars": 100})

    assert "正文还没给完" in raw and "5000" in raw


def test_a_missing_file_id_points_at_the_tools_that_hand_out_ids(conn):
    raw = file_tools.read_file(conn, {})
    assert "order_files" in raw and "recent_files" in raw


# ---------------------------------------------------------------- 转格式

def test_convert_file_hands_the_product_to_the_conversation(conn, tmp_path, monkeypatch):
    """产物要挂上 ctx.outputs——对话页据此摆一张点得开的卡片，这就是「交到手里」。"""
    src = _txt(tmp_path)
    _serve(monkeypatch, src)
    out = tmp_path / "下单资料_文字.txt"
    out.write_text("抄出来的正文", encoding="utf-8")

    from bll.formats import any_export

    monkeypatch.setattr(any_export, "export_text_file",
                        lambda paths, **kw: (str(out), "已提取文字：12 字。"))
    ctx = ToolContext(session_id=1, mode="normal", source_ref="")
    said = file_tools.convert_file(
        conn, {"file_ids": [_file(conn, src)], "target": "text"}, ctx)

    assert len(ctx.outputs) == 1
    assert ctx.outputs[0]["name"] == out.name
    assert ctx.outputs[0]["path"] == str(out)
    # 结果印在确认卡上：只说放进对话了（结果），「用户点卡片上的「打开」就能看」那条下一步 2026-10-15 删了
    assert "已提取文字" in said and "放进对话里了" in said and "就能看" not in said


def test_convert_file_reports_the_file_id_only_when_it_really_got_one(conn, tmp_path,
                                                                     monkeypatch):
    """登记查不着时**一个字都不许提「文件 #N」**（铁律 3：没有的数不编）。"""
    src = _txt(tmp_path)
    _serve(monkeypatch, src)
    out = tmp_path / "没登记.txt"
    out.write_text("x", encoding="utf-8")
    from bll.formats import any_export

    monkeypatch.setattr(any_export, "export_text_file", lambda paths, **kw: (str(out), "好了。"))
    ctx = ToolContext(session_id=1, mode="normal", source_ref="")
    said = file_tools.convert_file(
        conn, {"file_ids": [_file(conn, src)], "target": "text"}, ctx)

    assert "文件 #" not in said
    assert ctx.outputs[0]["file_id"] is None


def test_convert_file_finds_the_id_the_exporter_registered(conn, tmp_path, monkeypatch):
    src = _txt(tmp_path)
    _serve(monkeypatch, src)
    out = tmp_path / "已登记.xlsx"
    out.write_text("x", encoding="utf-8")
    from bll.formats import any_export

    def _fake(paths, **kw):
        from bll.store.stores import register_export

        register_export(kw["conn"], out, doc_kind="converted")
        return str(out), "已整理成 Excel。"

    monkeypatch.setattr(any_export, "export_content_as", _fake)
    ctx = ToolContext(session_id=1, mode="normal", source_ref="")
    said = file_tools.convert_file(
        conn, {"file_ids": [_file(conn, src)], "target": "excel"}, ctx)

    assert ctx.outputs[0]["file_id"] is not None
    assert f"文件 #{ctx.outputs[0]['file_id']}" in said


def test_the_product_is_named_after_the_library_file_not_the_cache_path(conn, tmp_path,
                                                                        monkeypatch):
    """云端取回的缓存按 oss_key 落盘（ERPF 自己传的那批就叫 sha256）。照它命名，
    用户在对话里收到的文件会叫「841eccaf…._文字_….txt」——看不出是谁家哪一单的什么单据。"""
    cache = tmp_path / "841eccaf8737c1548a9ea7645fd0f03ce724eeacd07b640d654c91cb3c427ac2.pdf"
    cache.write_text("x", encoding="utf-8")
    _serve(monkeypatch, cache)
    fid = _file(conn, tmp_path / "26.8.17金昌达合同带料钢均质夹胶.pdf")
    seen: dict = {}
    from bll.formats import any_export

    def _fake(paths, **kw):
        seen["out"] = kw.get("out_path")
        return str(kw["out_path"]), "好了。"

    monkeypatch.setattr(any_export, "export_text_file", _fake)
    ctx = ToolContext(session_id=1, mode="normal", source_ref="")
    file_tools.convert_file(conn, {"file_ids": [fid], "target": "text"}, ctx)

    assert "金昌达" in Path(seen["out"]).name
    assert "841eccaf" not in Path(seen["out"]).name
    assert Path(seen["out"]).suffix == ".txt"


def test_read_file_says_the_library_name_not_the_cache_name(conn, tmp_path, monkeypatch):
    cache = tmp_path / "841eccaf8737c1548a9ea7645fd0f03ce724eeac.xls"
    cache.write_text("客户：山东冠鲁\n", encoding="utf-8")
    _serve(monkeypatch, cache)
    fid = _file(conn, tmp_path / "26.8.13山东冠鲁歇甲城料单带单价.xls")

    raw = file_tools.read_file(conn, {"file_id": fid})

    assert "山东冠鲁歇甲城料单带单价.xls" in raw
    assert "841eccaf" not in raw


def test_factory_layouts_only_come_out_as_excel(conn, tmp_path, monkeypatch):
    """合同 / 订单 / 对账单照的是厂里那份真模板，模板本身就是 xlsx——出不了 PDF，
    要当场说清，别静默换成通用摆表（那样出来的东西和厂里单据对不上）。"""
    src = _txt(tmp_path)
    _serve(monkeypatch, src)
    ctx = ToolContext(session_id=1, mode="normal", source_ref="")
    said = file_tools.convert_file(
        conn, {"file_ids": [_file(conn, src)], "target": "pdf", "layout": "contract"}, ctx)

    assert "出不了" in said and "excel" in said
    assert not ctx.outputs


def test_an_unknown_layout_lists_the_real_ones(conn, tmp_path, monkeypatch):
    src = _txt(tmp_path)
    _serve(monkeypatch, src)
    ctx = ToolContext(session_id=1, mode="normal", source_ref="")
    said = file_tools.convert_file(
        conn, {"file_ids": [_file(conn, src)], "target": "excel", "layout": "大合同"}, ctx)

    assert "contract" in said and "statement" in said


def test_dxf_is_refused_with_the_reason_not_silently_downgraded(conn, tmp_path, monkeypatch):
    """转 CAD 要先定比例，比例错了玻璃就切错——对话里没有那一步确认，就不做，并说清去哪做。"""
    src = _txt(tmp_path)
    _serve(monkeypatch, src)
    ctx = ToolContext(session_id=1, mode="normal", source_ref="")
    said = file_tools.convert_file(
        conn, {"file_ids": [_file(conn, src)], "target": "dxf"}, ctx)

    assert "比例" in said and "format" in said
    assert not ctx.outputs


def test_one_unfetchable_file_stops_the_whole_batch(conn, tmp_path, monkeypatch):
    """几份一起转时最凶的失败是「少了一份而没人发现」——一份取不到就整趟停下并点名。"""
    src = _txt(tmp_path)
    good, bad = _file(conn, src), _file(conn, tmp_path / "没上云.pdf")
    from bll.store import blobs

    monkeypatch.setattr(
        blobs, "materialize",
        lambda c, row, **kw: ((str(src), "") if int(row["id"]) == good
                              else ("", "这份本机没有、云端也没取回。")))
    ctx = ToolContext(session_id=1, mode="normal", source_ref="")
    said = file_tools.convert_file(
        conn, {"file_ids": [good, bad], "target": "text"}, ctx)

    assert "云端也没取回" in said
    assert not ctx.outputs


def test_the_service_turns_a_produced_file_into_an_event(conn, tmp_path, monkeypatch):
    """产物从 handler 到界面的那一段：ctx.outputs → file_ready 事件。

    这一段断了的表现是「模型说转好了，而对话里什么都没多出来」——最像成功的失败。
    顺带锁住工具条那条：原先 `_exec_tool` 拿着 on_event 却一次都不用，
    于是工具条永远停在「进行中」。
    """
    import json

    from bll.ai.chat_service import ChatService
    from bll.ai.llm_client import ToolCall

    src = _txt(tmp_path)
    _serve(monkeypatch, src)
    fid = _file(conn, src)
    conn.commit()
    out = tmp_path / "产物.txt"
    out.write_text("x", encoding="utf-8")
    from bll.formats import any_export

    monkeypatch.setattr(any_export, "export_text_file", lambda paths, **kw: (str(out), "好了。"))

    svc = ChatService.__new__(ChatService)
    svc._db_path = str(tmp_path / "t.db")                                  # noqa: SLF001
    svc._should_stop = None                                                # noqa: SLF001
    events: list[tuple[str, object]] = []
    svc._exec_tool(                                                        # noqa: SLF001
        ToolCall(call_id="1", name="convert_file",
                 arguments=json.dumps({"file_ids": [fid], "target": "text"})),
        lambda kind, payload: events.append((kind, payload)))

    kinds = [k for k, _p in events]
    assert "file_ready" in kinds and "tool_result" in kinds
    ready = next(p for k, p in events if k == "file_ready")
    assert ready["name"] == "产物.txt" and ready["path"] == str(out)


# ---------------------------------------------------------------- 核对

def test_check_files_returns_the_same_report_the_check_page_shows(conn, tmp_path, monkeypatch):
    """出的是核对页那份报告，不是另写一套说辞。

    2026-09-20 报告换了形状（两节），2026-11-04 再换（「发现 N 处问题 / 没发现问题」+「其余」），这条跟着改小标题
    ——要守的是「两处共用同一份 `report_text`」，不是那几个字本身。
    """
    from bll.check import from_files, orchestrate

    src = tmp_path / "料单.csv"
    src.write_text("编号,宽,高,数量\nBL-1,100,200,2\n", encoding="utf-8")
    _serve(monkeypatch, src)

    said = file_tools.check_files(conn, {"file_ids": [_file(conn, src)]})

    # 一个框里只有一张普通表格：没有能对的东西，报告照实说「这一次什么都没核成。」
    assert "这一次什么都没核成。" in said and "其余" in said
    run = orchestrate.run_boxes([("核对框 1", [str(src)])], use_ai=False)
    page = orchestrate.report_text([f.model_dump() for f in run.report.findings], rules=run.report.checked_rules,
                                   tallies=run.report.tallies, scope=from_files.describe_boxes(run.boxes))

    def body(text):          # 抬头与时间那两行不比（标题与时刻两边本来就可以不一样）
        return [ln for ln in text.split("\n这份报告")[0].splitlines()[2:] if ln.strip()]

    assert body(page) == body(said), "对话与核对页是同一份报告"
    assert "如实转述" in said


def test_check_files_says_so_when_nothing_could_be_read(conn, tmp_path, monkeypatch):
    """全是扫描件时不许出一份「跑完没问题」的报告——那是最像真话的假话。"""
    img = _png(tmp_path, "照片.png")
    _serve(monkeypatch, img)

    said = file_tools.check_files(conn, {"file_ids": [_file(conn, img)]})

    # 2026-11-04 起框的小结不再把没读出的扫描件数成「图纸 1 张（读不出文字）」，改说「1 份文件都没读出可核对的内容」
    assert "读不出" in said or "没读出" in said
    assert "对得上的" not in said


def test_check_files_writes_nothing_to_the_library(conn, tmp_path, monkeypatch):
    """按框核对只读（口径同核对页）：跑完库里不许多出一行 check_runs。"""
    src = tmp_path / "料单.csv"
    src.write_text("编号,宽,高,数量\nBL-1,100,200,2\n", encoding="utf-8")
    _serve(monkeypatch, src)
    before = conn.execute("SELECT COUNT(1) n FROM check_runs").fetchone()["n"]

    file_tools.check_files(conn, {"file_ids": [_file(conn, src)]})

    assert conn.execute("SELECT COUNT(1) n FROM check_runs").fetchone()["n"] == before


# ---------------------------------------------------------------- 护栏

def test_the_new_tools_still_take_no_local_path():
    """2026-09-15「所有链接本地盘的接口全都弃用」——这一批新工具最容易把它破了。"""
    offenders = [name for name, spec in TOOLS.items()
                 if "path" in (spec.parameters.get("properties") or {})]
    assert offenders == []


def test_converting_is_a_write_and_reading_is_not():
    """转格式落文件、登记档案、上云，还花模型的钱 → 必须过确认卡片（铁律 2）；
    读文件与核对不写业务库 → 当场执行，别拿确认卡片烦人。"""
    assert TOOLS["convert_file"].readonly is False
    assert TOOLS["convert_file"].needs_ctx is True          # 产物要挂到 ctx.outputs 上
    assert TOOLS["read_file"].readonly is True
    assert TOOLS["check_files"].readonly is True
    assert TOOLS["recent_files"].readonly is True


def test_the_confirm_card_names_every_file_being_converted(conn, tmp_path):
    """转格式的确认卡上原先只有 `file_ids: [1, 2]`——人看不出自己在确认什么，
    铁律 2 的「参数原值回显」就落空了。"""
    import json

    from bll.ai.chat_service import ChatService

    a = _file(conn, tmp_path / "山东冠鲁合同.xls", doc_kind="contract")
    b = _file(conn, tmp_path / "山东冠鲁料单.xls", doc_kind="material_list")
    conn.commit()                       # _file_arg_note 自己另开一条连接
    svc = ChatService.__new__(ChatService)
    svc._db_path = str(tmp_path / "t.db")                                  # noqa: SLF001

    note = svc._file_arg_note(json.dumps({"file_ids": [a, b],              # noqa: SLF001
                                          "target": "excel"}))

    assert "山东冠鲁合同.xls" in note and "山东冠鲁料单.xls" in note


def test_recent_files_gives_ids_without_needing_an_order_no(conn, tmp_path):
    """用户刚拖进对话的文件还没挂单，`order_files` 够不着它——这条就是为它加的。"""
    _file(conn, tmp_path / "刚拖进来的合同.pdf", doc_kind="contract")

    raw = file_tools.recent_files(conn, {})

    assert "刚拖进来的合同.pdf" in raw and "还没挂单" in raw


def test_the_prompt_teaches_the_three_new_routes():
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    for name in ("read_file", "convert_file", "check_files", "recent_files"):
        assert name in text, name
