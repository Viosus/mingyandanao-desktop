"""2026-09-23 用户报的第 1 条与第 6 条，一份用例钉住：

1. 「当 ai 会话窗使用核对和格式功能的时候，时常读错文件，引用错误的历史文件。如果一个两个
   或者三个文件被前后脚放进对话框，然后马上要求使用功能，那么默认只读这几个。」
   → 对话页记住本会话里拿到 file_id 的文件，每一轮随消息交给对话服务：模型面前多一条
   system 提示，`read_file` / `convert_file` / `check_files` 不传编号就默认用它们，
   `recent_files` 先列它们。
6. 「核对功能不应该受到文件本身的 tag 的影响，不管是图纸还是料单还是什么都不重要，不能因为
   给的是 pdf 或者 png 文件就不读其中文字了，而是什么格式都要读内容，至于是图还是文字，都要读。」
   → 核对框里的扫描件与图片先让视觉模型抄成文字（与格式页「提取文字」同一条路），像料单再
   按料单识别一遍读成料单行交给规则算；产物 `BoxFile.by_model` 标着。模型是假的（打桩），不联网。
   2026-10-15 用户「不要出现任何关于ai的工作状况的提醒文字」：框里那一行与框的小结不再说「视觉模型抄录、
   需人工核对」「这些数都是模型认的」，只说读出了什么——下面几条改成钉「不再出现」。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.check import from_files  # noqa: E402
from bll.check.from_files import Box, BoxFile, read_box  # noqa: E402


def _png(tmp_path, name="照片.png") -> Path:
    from PIL import Image

    p = tmp_path / name
    Image.new("RGB", (8, 8), (255, 255, 255)).save(str(p))
    return p


_LIST_TEXT = ("玻璃编号 | 宽 | 高 | 数量\n"
              "BL-101 | 1000 | 2000 | 2\n"
              "BL-102 | 1200 × 1800 | 1\n"
              "BL-103 | 900*1500 | 3\n")


# ---------------------------------------------------------------- 6. 扫描件与图片也读

def test_a_photo_is_transcribed_and_its_text_takes_part(tmp_path, monkeypatch) -> None:
    """照片不再只留预览：抄出来的字进 `box.texts`，文件标成「读出来了、模型认的」。"""
    monkeypatch.setattr(from_files, "_transcribe",
                        lambda path: ("合同号 20260814051-1\n项目：歇甲城", "假视觉模型", ""))
    monkeypatch.setattr(from_files, "_recognize_table",
                        lambda path: (_ for _ in ()).throw(AssertionError("这几行字不像料单，不该叫第二次")))
    box = read_box([str(_png(tmp_path))], label="核对框 1")
    got = box.files[0]
    assert got.read and got.by_model and got.doc_kind == "text"
    # 框里那一行只说读出了什么（数据）：几个字。谁认的、要不要人核一个字都不写（2026-10-15）
    assert got.note == f"图片：{len(got.text)} 字。", got.note
    for gone in ("视觉模型", "需人工核对", "对着原件", "假视觉模型"):
        assert gone not in got.note, gone
    assert box.texts == ["合同号 20260814051-1\n项目：歇甲城"]
    assert got.text == box.texts[0]
    assert box.has_content()
    assert "视觉模型" not in box.summary_text() and "需人工核" not in box.summary_text()


def test_a_scanned_piece_list_becomes_material_rows_for_the_rules(tmp_path, monkeypatch) -> None:
    """抄出来的表认得出编号、宽、高、数量 → 程序读成料单行，规则拿去算（2026-11-04：不再为它再问一次模型）。

    抄字时两格并成一格的那几行（「1200 × 1800 | 1」，格数与表头对不上）只留编号、宽高数量一概空着——
    照填就是把数量当高度（铁律 3）；这几行没读全在说明里照说。"""
    monkeypatch.setattr(from_files, "_transcribe", lambda path: (_LIST_TEXT, "假视觉模型", ""))
    monkeypatch.setattr(from_files, "_recognize_table",
                        lambda path: (_ for _ in ()).throw(AssertionError("程序认得出这张表，不该再问一次模型")))
    box = read_box([str(_png(tmp_path, "料单照片.png"))], label="核对框 1")
    got = box.files[0]
    assert got.read and got.by_model and got.doc_kind == "material_list"
    lines = box.material_lists[0].sheets[0].lines
    assert [ln.glass_no for ln in lines] == ["BL-101", "BL-102", "BL-103"]
    assert (lines[0].width_mm, lines[0].height_mm, lines[0].qty) == (1000, 2000, 2)
    assert all(ln.width_mm is None and ln.height_mm is None and ln.qty is None for ln in lines[1:])
    assert "料单 3 行（其中 2 行的宽高数量没读全）" in got.note
    assert got.grids and got.grids[0][1][0] == ["玻璃编号", "宽", "高", "数量"]
    assert "又按料单识别了一遍" not in got.note and "抄出来的字" not in got.note   # 过程说明 2026-10-15 删了
    assert "料单 1 份（3 行）" in box.summary_text()


def test_a_scanned_list_the_program_cannot_read_still_asks_the_model_once(tmp_path, monkeypatch) -> None:
    """抄出来的字像逐片明细、却认不出表头（手写清单、表头抄丢了）：照旧再按料单识别一遍。"""
    from schemas.order import MaterialLine, MaterialList, MaterialSheet

    text = "BL-101 1000×2000 2片\nBL-102 1200×1800 1片\nBL-103 900×1500 3片\n"
    monkeypatch.setattr(from_files, "_transcribe", lambda path: (text, "假视觉模型", ""))
    ml = MaterialList(source_file="x", sheets=[MaterialSheet(sheet_name="识别", lines=[
        MaterialLine(seq=1, glass_no="BL-101", width_mm=1000, height_mm=2000, qty=2)])])
    monkeypatch.setattr(from_files, "_recognize_table", lambda path: (ml, "料单 1 行（第 1 页）"))
    box = read_box([str(_png(tmp_path, "手写清单.png"))], label="核对框 1")
    got = box.files[0]
    assert got.doc_kind == "material_list" and box.material_lists[0] is not None
    assert "料单 1 行（第 1 页）" in got.note


def test_when_the_model_reads_nothing_the_file_is_honestly_unread(tmp_path, monkeypatch) -> None:
    """抄不出来就如实说没读，绝不假装读出了内容（铁律 3）。"""
    monkeypatch.setattr(from_files, "_transcribe", lambda path: ("", "", "连不上模型服务"))
    box = read_box([str(_png(tmp_path))], label="核对框 1")
    got = box.files[0]
    assert not got.read and not got.by_model
    # 这份整个没读成：原因照说（铁律 6，哪怕原因里有「模型」二字）；「让视觉模型抄录也没成」这层过程说法 2026-10-15 删了
    assert "连不上模型服务" in got.note and "没读出内容" in got.note
    assert "视觉模型抄录" not in got.note
    assert not box.texts and not box.has_content()


def test_mock_mode_transcribes_nothing_and_says_so(tmp_path) -> None:
    """不打桩、mock 模型：抄不出字（mock 回的不是 JSON），照旧如实说没读——测试里不会假成功。"""
    box = read_box([str(_png(tmp_path))], label="核对框 1")
    got = box.files[0]
    assert not got.read and "没读出内容" in got.note and "视觉模型抄录" not in got.note


def test_the_visual_switch_in_the_yaml_turns_it_off(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(from_files, "visual_params",
                        lambda cfg=None: {"enabled": False, "material_table": True, "min_piece_lines": 3})
    called = []
    monkeypatch.setattr(from_files, "_transcribe", lambda path: called.append(path) or ("字", "x", ""))
    box = read_box([str(_png(tmp_path))], label="核对框 1")
    assert called == [] and not box.files[0].read
    assert "visual 段关着" in box.files[0].note and "视觉模型" not in box.files[0].note


def test_visual_params_fall_back_to_code_defaults() -> None:
    """升级机器上 check_rules.yaml 没有 visual 段：按代码缺省开着，不许静默变成关。"""
    got = from_files.visual_params({})
    assert got == {"enabled": True, "material_table": True, "min_piece_lines": 3, "auto_orient": True}
    got = from_files.visual_params({"visual": {"min_piece_lines": "5", "material_table": False}})
    assert got == {"enabled": True, "material_table": False, "min_piece_lines": 5, "auto_orient": True}


def test_the_piece_list_gate_needs_several_size_pairs() -> None:
    assert from_files.looks_like_piece_list(_LIST_TEXT, 3)
    assert not from_files.looks_like_piece_list("合同号 20260814051-1\n金额 93395.15 元", 3)
    assert not from_files.looks_like_piece_list("BL-101 1000×2000", 3)
    assert from_files.looks_like_piece_list("BL-101 1000×2000", 1)


def test_the_ai_check_sees_the_transcribed_text(tmp_path) -> None:
    """AI 核对那一步看的是抄出来的字（此前扫描件对它是一片空白）。"""
    from bll.check import ai_review as ar

    box = Box(label="核对框 1", files=[BoxFile(path=str(tmp_path / "x.png"), fmt="image",
                                              read=True, by_model=True, text="项目：歇甲城",
                                              note="视觉模型抄的")])
    views = ar.render_boxes([box], {"ai_review": {}})
    # `note` 只进给模型的那段话（`render_prompt_text` 的「注意：」），告诉它这段字是从图上抄的
    assert views[0].text == "项目：歇甲城" and "从图上抄下来的" in views[0].note
    assert "要人核" not in views[0].note


def test_the_report_scope_no_longer_says_who_read_it(tmp_path, monkeypatch) -> None:
    """报告「比的是」那一行（`describe_boxes`）原先写「视觉模型抄录、需人工核对」，2026-10-15 删了：
    界面上不说 AI 怎么干的活。`by_model` 那面旗照旧标着。"""
    from bll.check.from_files import describe_boxes

    monkeypatch.setattr(from_files, "_transcribe", lambda path: ("项目：歇甲城", "假视觉模型", ""))
    box = read_box([str(_png(tmp_path))], label="核对框 1")
    said = describe_boxes([box])
    assert "视觉模型" not in said and "需人工核" not in said, said
    assert box.files[0].by_model


# ---------------------------------------------------------------- 1. 刚放进对话的那几份优先

@pytest.fixture()
def conn(tmp_path):
    from bll.store import db

    c = db.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _file(conn, path: Path, *, doc_kind: str = "contract") -> int:
    cur = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES(?,?,?,?)",
                       ("x" * 64, str(path), "file", doc_kind))
    conn.commit()
    return int(cur.lastrowid)


def _serve(monkeypatch) -> None:
    """取件直接按库里的 src_path 给（云端那一段有它自己的用例）。`_library_file` 只交 `{"id"}`。"""
    from bll.store import blobs

    def fake(c, row, **kw):
        got = c.execute("SELECT src_path FROM files WHERE id = ?", (int(row["id"]),)).fetchone()
        return (str(got["src_path"]), "") if got else ("", "库里没有这份文件")

    monkeypatch.setattr(blobs, "materialize", fake)


def test_the_note_before_the_user_message_names_the_files() -> None:
    from bll.ai.chat_service import context_files_note

    said = context_files_note([{"file_id": 38, "name": "料单.xls"}, {"file_id": 37, "name": "合同.pdf"}])
    assert said.startswith("【用户最近放进来的文件")
    assert "#38 料单.xls、#37 合同.pdf" in said
    assert "不传编号" in said and "默认用它们" in said and "recent_files" in said
    assert context_files_note([]) == ""
    assert context_files_note([{"file_id": "x"}]) == ""
    # 2026-10-14：带 batch 时分两组——最近那一批默认用，早先放的只在用户点名时用
    said = context_files_note([{"file_id": 40, "name": "新料单.xls", "batch": True},
                               {"file_id": 37, "name": "旧合同.pdf", "batch": False}])
    head, tail = said.split("【这个会话早先放进来的文件】")
    assert "#40 新料单.xls" in head and "#37" not in head
    assert "#37 旧合同.pdf" in tail and "点名" in tail


def test_run_turn_puts_the_note_right_before_the_user_line(tmp_path, monkeypatch) -> None:
    """提示摆在用户这句话前面、随本轮走，**不进历史**。"""
    from bll.ai import chat_service as cs

    svc = cs.ChatService.__new__(cs.ChatService)
    svc._db_path = str(tmp_path / "c.db")                                  # noqa: SLF001
    from bll.store import db

    conn = db.connect(svc._db_path)                                        # noqa: SLF001
    sid = int(conn.execute("INSERT INTO chat_sessions(title) VALUES('t')").lastrowid)
    conn.commit()
    conn.close()
    seen: dict = {}

    def fake_loop(state, on_event):
        seen["state"] = state
        return None

    monkeypatch.setattr(svc, "_loop", fake_loop)
    # 原先换的是只回二元组的 `build_system_prompt`，而 run_turn 调的一直是 `_ex`——换了等于没换；
    # 那个包装 2026-10-04 删了，这里换真被调的那个（第三格 None = 知识层没接上，run_turn 照常往下走）
    monkeypatch.setattr(cs, "build_system_prompt_ex",
                        lambda conn, stage, mode, **_kw: ("系统提示", False, None))
    svc.run_turn(sid, "把这两份核对一下", lambda k, p: None,
                 context_files=[{"file_id": 38, "name": "料单.xls"}, {"file_id": 37, "name": "合同.pdf"}])
    msgs = seen["state"].messages
    assert msgs[-1] == {"role": "user", "content": "把这两份核对一下"}
    assert msgs[-2]["role"] == "system" and "#38 料单.xls" in msgs[-2]["content"]
    assert seen["state"].context_files[0]["file_id"] == 38
    conn = db.connect(svc._db_path)                                        # noqa: SLF001
    saved = [r["content"] for r in conn.execute("SELECT content FROM chat_turns")]
    conn.close()
    assert saved == ["把这两份核对一下"], "那条提示不许进历史"


def test_check_and_read_default_to_the_files_just_dropped(conn, tmp_path, monkeypatch) -> None:
    from bll.ai import file_tools

    _serve(monkeypatch)
    old = tmp_path / "别人家的旧料单.csv"
    old.write_text("编号,宽,高,数量\nX-1,100,200,1\n", encoding="utf-8")
    new = tmp_path / "刚放进来的料单.csv"
    new.write_text("编号,宽,高,数量\nBL-1,100,200,2\n", encoding="utf-8")
    old_id = _file(conn, old, doc_kind="material_list")
    new_id = _file(conn, new, doc_kind="material_list")
    ctx = SimpleNamespace(context_files=[{"file_id": new_id, "name": new.name}],
                          outputs=[], should_stop=None)

    said = file_tools.check_files(conn, {}, ctx)
    assert f"#{new_id}" in said and f"#{old_id}" not in said, said
    assert "本会话刚放进来" in said and "核对框 1" in said

    raw = file_tools.read_file(conn, {}, ctx)
    assert "刚放进来的料单.csv" in raw and "BL-1" in raw

    listed = file_tools.recent_files(conn, {}, ctx)
    head, _rest = listed.split('"文件"', 1)
    assert "最近那一批" in head and "刚放进来的料单.csv" in head
    assert f'"file_id": {old_id}' in _rest and f'"file_id": {new_id}' not in _rest

    # 2026-10-14：会话里早先放的那份（batch 为假）不再被「这几份」带进去，只有最近那一批
    ctx2 = SimpleNamespace(context_files=[{"file_id": new_id, "name": new.name, "batch": True},
                                          {"file_id": old_id, "name": old.name, "batch": False}],
                           outputs=[], should_stop=None)
    said = file_tools.check_files(conn, {}, ctx2)
    assert f"#{new_id}" in said and f"#{old_id}" not in said, said
    listed = file_tools.recent_files(conn, {}, ctx2)
    assert "这个会话早先放进来的" in listed and "别人家的旧料单.csv" in listed

    # 没有上下文、也没传编号：照旧说参数缺失，不替人猜
    assert "参数缺失" in file_tools.check_files(conn, {}, SimpleNamespace(context_files=[]))
    assert "参数缺失" in file_tools.read_file(conn, {})


def test_the_tools_declare_the_default_and_take_the_context() -> None:
    from bll.ai.tools import TOOLS

    for name in ("read_file", "check_files", "recent_files", "convert_file"):
        assert TOOLS[name].needs_ctx is True, name
    assert "file_ids" not in TOOLS["check_files"].parameters["required"]
    assert "file_id" not in TOOLS["read_file"].parameters["required"]
    assert TOOLS["convert_file"].parameters["required"] == ["target"]
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    assert "最近放进对话的文件优先" in text


def test_the_chat_page_remembers_dropped_files_and_sends_them(tmp_path, monkeypatch) -> None:
    """拖进来 → 「让 AI 读」拿到编号 → 下一轮发消息时带着（新的在前）；换会话就换一份。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity import chat_activity
    from activity.chat_activity import ChatActivity
    from bll.sources.importer import ImportResult
    from bll.store import db

    db.connect(str(tmp_path / "c.db")).close()
    page = ChatActivity()
    page._session_id = 5                                                   # noqa: SLF001
    counter = iter([37, 38, 39])
    monkeypatch.setattr("bll.sources.importer.import_file",
                        lambda conn, path, **kw: ImportResult(True, next(counter), "登记了。"))
    a, b = str(tmp_path / "合同.pdf"), str(tmp_path / "料单.xls")
    Path(a).write_bytes(b"x")
    Path(b).write_bytes(b"x")
    page.offer_files([a, b])
    page._on_file_decided("register", a)                                   # noqa: SLF001
    page._on_file_decided("register", b)                                   # noqa: SLF001
    assert page.context_files() == [{"file_id": 38, "name": "料单.xls", "batch": True},
                                    {"file_id": 37, "name": "合同.pdf", "batch": True}]
    # 失败 / 取消的不记
    monkeypatch.setattr("bll.sources.importer.import_file",
                        lambda conn, path, **kw: ImportResult(False, None, "坏了。"))
    page.offer_files([a])
    page._on_file_decided("register", a)                                   # noqa: SLF001
    assert len(page.context_files()) == 2

    sent: dict = {}

    class FakeWorker:
        def __init__(self, service, sid, text, parent=None, *, context_files=None, env=None):
            sent["files"] = context_files
            self.finished = SimpleNamespace(connect=lambda *_: None)

        def start(self):
            pass

    monkeypatch.setattr(chat_activity, "ChatTurnWorker", FakeWorker)
    monkeypatch.setattr(page, "_wire_worker", lambda w: None)
    page._service = SimpleNamespace(rename_session=lambda *a, **k: None)  # noqa: SLF001
    page._session_titled = True                                            # noqa: SLF001
    page._input.setPlainText("核对这两份")                                  # noqa: SLF001
    page._send()                                                           # noqa: SLF001
    assert sent["files"] == [{"file_id": 38, "name": "料单.xls", "batch": True},
                             {"file_id": 37, "name": "合同.pdf", "batch": True}]
    page._session_id = 6                                                   # noqa: SLF001
    assert page.context_files() == []


def test_a_later_drop_is_the_new_batch_and_the_list_survives_a_restart(tmp_path, monkeypatch) -> None:
    """2026-10-14 用户「不错误读取会话历史中的文件，而是正确读取用户最近发的文件」：发过一句话之后再放进来的是新的一批，
    早先那几份标成不是这一批；名单存在本机，新开一个对话页（重开程序）照样拿得回来。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity import chat_activity
    from activity.chat_activity import ChatActivity
    from bll.sources.importer import ImportResult
    from bll.store import db

    db.connect(str(tmp_path / "c.db")).close()
    page = ChatActivity()
    page._session_id = 9                                                   # noqa: SLF001
    counter = iter([51, 52])
    monkeypatch.setattr("bll.sources.importer.import_file",
                        lambda conn, path, **kw: ImportResult(True, next(counter), "登记了。"))
    a, b = str(tmp_path / "旧合同.pdf"), str(tmp_path / "新料单.xls")
    Path(a).write_bytes(b"x")
    Path(b).write_bytes(b"x")

    class FakeWorker:
        def __init__(self, service, sid, text, parent=None, *, context_files=None, env=None):
            self.files = context_files
            self.finished = SimpleNamespace(connect=lambda *_: None)

        def start(self):
            pass

    monkeypatch.setattr(chat_activity, "ChatTurnWorker", FakeWorker)
    monkeypatch.setattr(page, "_wire_worker", lambda w: None)
    page._service = SimpleNamespace(rename_session=lambda *a, **k: None)  # noqa: SLF001
    page._session_titled = True                                            # noqa: SLF001

    # 第一句之前放了 A，卡片没点就发——程序替人点「让 AI 读」，A 跟着这一句走
    page.offer_files([a])
    page._input.setPlainText("看看这份")                                    # noqa: SLF001
    page._send()                                                           # noqa: SLF001
    assert page._worker.files == [{"file_id": 51, "name": "旧合同.pdf", "batch": True}]  # noqa: SLF001
    page._worker = None                                                    # noqa: SLF001

    # 说过一句之后再放 B：B 是最近那一批，A 不是
    page.offer_files([b])
    page._on_file_decided("register", b)                                   # noqa: SLF001
    assert page.context_files() == [{"file_id": 52, "name": "新料单.xls", "batch": True},
                                    {"file_id": 51, "name": "旧合同.pdf", "batch": False}]

    # 重开程序：新的对话页从本机那份读回同一份名单
    again = ChatActivity()
    again._session_id = 9                                                  # noqa: SLF001
    assert again.context_files() == page.context_files()


def test_sending_while_a_file_is_still_uploading_waits_for_it(tmp_path, monkeypatch) -> None:
    """发的时候还有文件在传：那一句先不发，传完再发，并且带上这份文件（2026-10-14）。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity import chat_activity, upload_tasks
    from activity.chat_activity import ChatActivity
    from bll.sources.importer import ImportResult
    from bll.store import db

    db.connect(str(tmp_path / "c.db")).close()
    page = ChatActivity()
    page._session_id = 11                                                  # noqa: SLF001
    pending: list = []

    def fake_run_task(parent, job, *, label="", on_done=None, **_kw):
        pending.append(lambda: on_done(ImportResult(True, 61, "登记了。"), "登记了。", False))

    monkeypatch.setattr(upload_tasks, "run_task", fake_run_task)
    sent: list = []

    class FakeWorker:
        def __init__(self, service, sid, text, parent=None, *, context_files=None, env=None):
            sent.append((text, context_files))
            self.finished = SimpleNamespace(connect=lambda *_: None)

        def start(self):
            pass

    monkeypatch.setattr(chat_activity, "ChatTurnWorker", FakeWorker)
    monkeypatch.setattr(page, "_wire_worker", lambda w: None)
    page._service = SimpleNamespace(rename_session=lambda *a, **k: None)  # noqa: SLF001
    page._session_titled = True                                            # noqa: SLF001
    f = str(tmp_path / "合同.pdf")
    Path(f).write_bytes(b"x")
    page.offer_files([f])
    page._input.setPlainText("核对一下")                                     # noqa: SLF001
    page._send()                                                           # noqa: SLF001
    assert sent == [], "文件还没传完，这一句不许先发"
    assert "传完就发" in page._busy_hint.text()                              # noqa: SLF001
    pending.pop()()                                                        # 传完了
    assert sent == [("核对一下", [{"file_id": 61, "name": "合同.pdf", "batch": True}])]
