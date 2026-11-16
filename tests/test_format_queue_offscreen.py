"""整理页的转换队列、分步进度、原件与产物对照（2026-10-21 用户拍板「可以全做」）。

锁的口径（逐条见 `activity/format_queue.py` 与 `activity/format_activity.py` 文件头 2026-10-21 那段）：
- 转着的时候再点「确认转换」不拦，排进队、前一条转完自动接着转；连点两下同一条不排两份；
- **排完换掉框里的文件、改掉临时信息，排着的那一条照排队那一刻的文件与字转**（这一笔最要紧的一条）；
- 缺漏确认窗：排着轮到的那一条停在「待补 N 格」、后面照转；人点那一条才弹；「先不出」= 这一条作废；
  只有一条、人就在这一页上时照原先当场弹；
- 「停止」只停在转的那一条，排着的照常往下转；右键「拿掉」排着的就不转了；
- 分步进度：经过模型的三步（读原件 / 填表 / 出文件）、别的两步；走过的画勾、当前的转圈；
- 转好了的点一下选中产物表里那一份；右键「对照」开窗：左原件、右产物（PDF 用文件查看器，xlsx 用只读表带合并格）；
- 退出：排着的说一句（`unsaved_reason`），等在转的那一条停，排着的不跑；
- 队里的字只有名字、数据、结果（铁律 12 运行时扫描）；自检菜单闸门有队列右键；Win7 那一关的对照窗入口真跑得通。
全程假出口 / 假填表，不调模型、不联网。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from activity import format_queue as fq  # noqa: E402
from tests.probes_pages import wait_compare  # noqa: E402

_app = QApplication.instance() or QApplication([])
_MADE: list = []


@pytest.fixture(autouse=True)
def _release_widgets():
    yield
    from PySide6.QtCore import QCoreApplication, QEvent, QThread

    for w in _MADE:
        try:
            for gate in getattr(w, "_test_gates", ()):
                gate.set()
            for t in w.findChildren(QThread):
                t.wait(30000)
            cmp = getattr(w, "last_compare", None)
            if cmp is not None:
                cmp.shutdown()
                cmp.deleteLater()
            w.deleteLater()
        except RuntimeError:
            pass
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _page():
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                                       # noqa: SLF001
    page._test_gates = []                                            # noqa: SLF001
    _MADE.append(page)
    return page


def _txt(path: Path, text: str = "宽 1000") -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def _drain(page, timeout: float = 20.0) -> None:
    """等队里没有在转、排着的（待补的不算——它在等人）。"""
    t0 = time.monotonic()
    while (any(j.state in (fq.QUEUED, fq.RUNNING) for j in page._jobs)     # noqa: SLF001
           and time.monotonic() - t0 < timeout):
        _app.processEvents()
        time.sleep(0.01)
    for _ in range(5):
        _app.processEvents()


def _until(pred, timeout: float = 10.0) -> bool:
    t0 = time.monotonic()
    while not pred() and time.monotonic() - t0 < timeout:
        _app.processEvents()
        time.sleep(0.01)
    return bool(pred())


def _gated_content(monkeypatch, tmp_path, page):
    """假的 `export_content_as`：先报一句读完原件，等闸门开了才出文件（中途看停止标志）。记下每一次拿到了什么。"""
    from bll.formats import any_export

    gate = threading.Event()
    page._test_gates.append(gate)                                    # noqa: SLF001
    calls: list = []

    def export_content_as(src, *, conn=None, progress=None, should_stop=None, fmt="xlsx",
                          layout_key="", notes=None, **kw):
        paths = list(src) if isinstance(src, (list, tuple)) else [src]
        calls.append({"src": [Path(p).name for p in paths], "fmt": fmt, "layout_key": layout_key,
                      "notes": notes, "thread": threading.get_ident()})
        if progress is not None:
            progress("已读出文件内容：测试")
        while not gate.is_set():
            if should_stop is not None and should_stop():
                return "", "已停下来了，这一次没有出文件。"
            time.sleep(0.01)
        out = tmp_path / f"产物{len(calls)}.{fmt}"
        out.write_text("x", encoding="utf-8")
        return str(out), f"已整理成 {out.name}。"

    monkeypatch.setattr(any_export, "export_content_as", export_content_as)
    return gate, calls


def _start_two(page, tmp_path):
    """放一份甲.txt，先「提取文字 · 整理成文字」开跑（停在闸门上），再「转 Excel · 不指定」排进队。"""
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("text", "ai_txt") == ""
    page._on_confirm()                                               # noqa: SLF001
    assert page.choose_target("xlsx", "") == ""
    page._on_confirm()                                               # noqa: SLF001


# ====================================================================== 1. 排队

def test_a_second_confirm_while_converting_is_queued_not_refused(monkeypatch, tmp_path):
    page = _page()
    page.resize(1000, 700)
    page.show()
    _app.processEvents()
    gate, calls = _gated_content(monkeypatch, tmp_path, page)
    _start_two(page, tmp_path)
    jobs = page._jobs                                                # noqa: SLF001
    assert [j.state for j in jobs] == [fq.RUNNING, fq.QUEUED], [j.state for j in jobs]
    assert page._export_worker is jobs[0].worker, "一次只转一条：第二条排着"    # noqa: SLF001
    assert page._convert_blocked("xlsx") == "", "转着的时候不拦（不再说「上一份还在转」）"  # noqa: SLF001
    assert page._confirm_btn.isEnabled(), "转着的时候确认键照样亮着"            # noqa: SLF001
    assert jobs[1].name.startswith("甲.txt · 转 Excel"), jobs[1].name
    assert page._queue.isVisibleTo(page) and len(page._queue._rows) == 2   # noqa: SLF001
    gate.set()
    _drain(page)
    assert [j.state for j in jobs] == [fq.DONE, fq.DONE]
    assert [c["fmt"] for c in calls] == ["txt", "xlsx"], "前一条转完自动接着转下一条"
    assert all(c["thread"] != threading.get_ident() for c in calls)
    assert len(page._product_rows) == 2                              # noqa: SLF001
    # 最新的排最上面（2026-11-14「输出一多，用户就不知道哪个文件是最新的」）
    assert [r["job"] for r in page._product_rows] == [jobs[1].seq, jobs[0].seq]   # noqa: SLF001


def test_the_queued_job_converts_what_was_in_the_box_when_it_was_queued(monkeypatch, tmp_path):
    """排完队换掉框里的文件、改掉临时信息：排着的那一条照排队那一刻的转（这一笔最要紧的一条）。"""
    page = _page()
    gate, calls = _gated_content(monkeypatch, tmp_path, page)
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    page._src_box.set_notes_text("交货 10 月 30 日")                  # noqa: SLF001
    assert page.choose_target("text", "ai_txt") == ""
    page._on_confirm()                                               # noqa: SLF001
    assert page.choose_target("xlsx", "") == ""
    page._on_confirm()                                               # noqa: SLF001
    assert page._jobs[1].state == fq.QUEUED                          # noqa: SLF001
    # 排完队：框里换成乙.txt，临时信息改掉，目标也换走
    page._src_box.clear_files()                                      # noqa: SLF001
    page.open_path(str(_txt(tmp_path / "乙.txt", "高 2000")))
    page._src_box.set_notes_text("别的字")                            # noqa: SLF001
    assert page.choose_target("docx", "") == ""
    gate.set()
    _drain(page)
    assert calls[1]["src"] == ["甲.txt"], calls[1]
    assert calls[1]["fmt"] == "xlsx" and calls[1]["notes"] == "交货 10 月 30 日", calls[1]
    assert page._jobs[1].sources[0][1] == "甲.txt", "对照窗左边摆的也是排队那一刻的原件"   # noqa: SLF001


def test_clicking_twice_does_not_queue_the_same_conversion_twice(monkeypatch, tmp_path):
    page = _page()
    gate, calls = _gated_content(monkeypatch, tmp_path, page)
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("text", "ai_txt") == ""
    page._on_confirm()                                               # noqa: SLF001
    page._on_confirm()                                               # noqa: SLF001
    assert len(page._jobs) == 1, "同一条还在转：连点两下只转一次"        # noqa: SLF001
    assert page._hint.text() == "这一条正在转。"                        # noqa: SLF001
    assert page.choose_target("xlsx", "") == ""
    page._on_confirm()                                               # noqa: SLF001
    page._on_confirm()                                               # noqa: SLF001
    assert len(page._jobs) == 2 and page._hint.text() == "这一条已经排着。"   # noqa: SLF001
    gate.set()
    _drain(page)
    assert len(calls) == 2
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    assert len(calls) == 3, "转完了再点同一条照转（只在还没完时不排第二份）"


def test_one_file_without_a_queue_behaves_as_before(monkeypatch, tmp_path):
    """一份文件、不排队：当场开跑、结果与产物照原先写（队里多一行「转好了」）。"""
    page = _page()
    gate, calls = _gated_content(monkeypatch, tmp_path, page)
    gate.set()
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("xlsx", "") == ""
    page._on_confirm()                                               # noqa: SLF001
    assert page._export_worker is not None, "队空着：当场开跑"         # noqa: SLF001
    _drain(page)
    assert page._hint.text() == "已整理成 产物1.xlsx。"                # noqa: SLF001
    assert page._products.rowCount() == 1                            # noqa: SLF001
    job = page._jobs[0]                                              # noqa: SLF001
    assert job.state == fq.DONE and job.products == [str(tmp_path / "产物1.xlsx")]
    assert page._queue._rows[job.seq][1].state_label.text() == "转好了"   # noqa: SLF001


# ====================================================================== 2. 分步进度

def test_model_jobs_have_three_steps_and_tick_them_off(monkeypatch, tmp_path):
    page = _page()
    page.resize(1000, 700)
    page.show()
    gate, _calls = _gated_content(monkeypatch, tmp_path, page)
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("xlsx", "") == ""
    page._on_confirm()                                               # noqa: SLF001
    job = page._jobs[0]                                              # noqa: SLF001
    assert job.steps == ("读原件", "填表", "出文件")
    assert _until(lambda: job.step == 1), "读完原件那一句进度把它推到「填表」"
    row = page._queue._rows[job.seq][1]                              # noqa: SLF001
    assert [s.name for s in row.steps] == ["读原件", "填表", "出文件"]
    assert row.steps[0].mark.done and not row.steps[0].spinner.is_spinning(), "走过的那一步画勾"
    assert row.steps[1].spinner.is_spinning() and row.steps[1].mark.isHidden(), "当前那一步转圈"
    assert not row.steps[2].mark.done
    assert row.state_label.text() == "在转"
    gate.set()
    _drain(page)
    assert all(s.mark.done for s in row.steps) and not any(s.spinner.is_spinning() for s in row.steps)


def test_jobs_that_skip_the_model_have_two_steps(monkeypatch, tmp_path):
    import bll.formats.exporters as ex

    out = tmp_path / "底.dxf"

    def underlay(img, conn=None, **kw):
        out.write_bytes(b"0")
        return str(out), "描图底已生成"

    monkeypatch.setattr(ex, "export_underlay_dxf", underlay)
    import bll.formats.any_export as ax

    monkeypatch.setattr(ax, "image_for_cad", lambda src: (str(src), ""))
    page = _page()
    from PIL import Image

    png = tmp_path / "图.png"
    Image.new("RGB", (16, 16), "white").save(png, format="PNG")
    page._source_path = str(png)                                     # noqa: SLF001
    page._export_underlay()                                          # noqa: SLF001 （测试里转 DXF 当场跑完）
    job = page._jobs[0]                                              # noqa: SLF001
    assert job.kind == "dxf" and job.steps == ("读原件", "出文件")
    assert job.state == fq.DONE and job.marks() == [("读原件", "done"), ("出文件", "done")]
    assert page._product_rows[0]["job"] == job.seq                 # noqa: SLF001
    assert fq.steps_for("plan") == fq.MODEL_STEPS
    assert fq.steps_for("sheet") == fq.steps_for("table") == fq.PLAIN_STEPS


# ====================================================================== 3. 缺漏确认窗

class _FakeMissing:
    """顶替缺漏确认窗：exec 不真弹，`accept` 定点「就这样出」还是「先不出」。"""

    accept = True
    made: list = []

    def __init__(self, title, asks, parent=None, **kw):
        type(self).made.append((title, len(asks)))

    def exec(self):                                                  # noqa: A003
        return QDialog.DialogCode.Accepted if type(self).accept else QDialog.DialogCode.Rejected

    def filled(self):
        return {}

    def to_remember(self):
        return {}


def _fake_plans(monkeypatch, tmp_path, page, *, asks: int = 2):
    """假的填单据（填好了、缺 `asks` 格）与假的落文件。"""
    from bll.formats import any_export
    from ui.widgets import missing_info_dialog

    gate = threading.Event()
    gate.set()
    page._test_gates.append(gate)                                    # noqa: SLF001

    def plan_docs_with_layout(src, *, layout_key, progress=None, should_stop=None, **kw):
        if progress is not None:
            progress("已读出文件内容：测试")
        gate.wait(10)
        return [any_export.DocPlan(layout_key=layout_key, title="加工承揽合同", ok=True,
                                   asks=[(f"k{i}", f"第 {i} 格：＿＿", "") for i in range(asks)])]

    rendered: list = []

    def render_plan(plan, conn=None, filled=None, **kw):
        out = tmp_path / f"合同{len(rendered) + 1}.xlsx"
        out.write_text("x", encoding="utf-8")
        rendered.append(out)
        return str(out), f"已出《{plan.title}》。"

    monkeypatch.setattr(any_export, "plan_docs_with_layout", plan_docs_with_layout)
    monkeypatch.setattr(any_export, "render_plan", render_plan)
    _FakeMissing.made = []
    _FakeMissing.accept = True
    monkeypatch.setattr(missing_info_dialog, "MissingInfoDialog", _FakeMissing)
    return gate, rendered


def test_a_queued_contract_with_gaps_waits_and_the_rest_carry_on(monkeypatch, tmp_path):
    page = _page()
    gate, calls = _gated_content(monkeypatch, tmp_path, page)
    _plan_gate, rendered = _fake_plans(monkeypatch, tmp_path, page)
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("text", "ai_txt") == ""
    page._on_confirm()                                               # noqa: SLF001 第一条：在转
    assert page.choose_target("xlsx", "contract") == ""
    page._on_confirm()                                               # noqa: SLF001 第二条：合同（会缺格子）
    assert page.choose_target("xlsx", "") == ""
    page._on_confirm()                                               # noqa: SLF001 第三条
    page._exec_dialogs = True                                        # noqa: SLF001 真弹窗的话会弹：看它弹没弹
    gate.set()
    _drain(page)
    first, contract, third = page._jobs                              # noqa: SLF001
    assert contract.state == fq.AWAITING and contract.state_text() == "待补 2 格"
    assert _FakeMissing.made == [], "排着轮到的那一条不当场弹在人正在做的事上面"
    assert third.state == fq.DONE, "一条等人，不卡住整个队"
    assert contract.marks() == [("读原件", "done"), ("填表", "done"), ("出文件", "todo")]
    assert page._queue._rows[contract.seq][1].state_label.property("class") == "warnText"   # noqa: SLF001
    assert page.unsaved_reason() == "整理页还有 1 条转换没做完"
    # 人点那一条才弹；「就这样出」= 落文件、摆进右栏
    page._on_queue_clicked(contract.seq)                             # noqa: SLF001
    assert _FakeMissing.made == [("加工承揽合同", 2)]
    assert contract.state == fq.DONE and contract.products == [str(rendered[0])]
    assert page._product_rows[0]["job"] == contract.seq             # noqa: SLF001
    assert page.unsaved_reason() == ""


def test_choosing_not_now_on_a_waiting_contract_voids_only_that_one(monkeypatch, tmp_path):
    page = _page()
    gate, _calls = _gated_content(monkeypatch, tmp_path, page)
    _plan_gate, rendered = _fake_plans(monkeypatch, tmp_path, page, asks=3)
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("text", "ai_txt") == ""
    page._on_confirm()                                               # noqa: SLF001
    assert page.choose_target("xlsx", "contract") == ""
    page._on_confirm()                                               # noqa: SLF001
    gate.set()
    _drain(page)
    contract = page._jobs[1]                                         # noqa: SLF001
    assert contract.state == fq.AWAITING
    page._exec_dialogs = True                                        # noqa: SLF001
    _FakeMissing.accept = False
    page._on_queue_clicked(contract.seq)                             # noqa: SLF001
    assert contract.state == fq.FAILED and not rendered, "「先不出」= 这一条作废，不出半份单据"
    assert contract.said == "这一次没有出文件：有 3 格没读出来。"
    row = page._queue._rows[contract.seq][1]                         # noqa: SLF001
    assert row.state_label.text() == "没转成" and row.state_label.toolTip() == contract.said
    assert row.state_label.property("tipKind") == "data", "没转成的悬停是原因（数据）"


def test_a_lone_contract_asks_at_once_only_when_the_person_is_on_this_page(monkeypatch, tmp_path):
    page = _page()
    _plan_gate, rendered = _fake_plans(monkeypatch, tmp_path, page)
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("xlsx", "contract") == ""
    page._exec_dialogs = True                                        # noqa: SLF001
    monkeypatch.setattr(page, "_in_view", lambda: True)
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    assert _FakeMissing.made == [("加工承揽合同", 2)], "只有一条、人就在这一页上：照原先当场弹"
    assert page._jobs[0].state == fq.DONE and len(rendered) == 1    # noqa: SLF001
    # 人走开了（不在这一页上）：同样只有一条，也停在待补
    monkeypatch.setattr(page, "_in_view", lambda: False)
    page._src_box.clear_files()                                      # noqa: SLF001
    page.open_path(str(_txt(tmp_path / "乙.txt")))
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    assert page._jobs[1].state == fq.AWAITING and len(_FakeMissing.made) == 1   # noqa: SLF001


def test_offscreen_lone_contract_lands_without_asking_as_before(monkeypatch, tmp_path):
    """离屏（不弹窗）、只有一条：照原先的样子当场落文件（老用例的路）。"""
    page = _page()
    _plan_gate, rendered = _fake_plans(monkeypatch, tmp_path, page)
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("xlsx", "contract") == ""
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    assert page._jobs[0].state == fq.DONE and len(rendered) == 1    # noqa: SLF001
    assert page._hint.text() == "已出《加工承揽合同》。"               # noqa: SLF001


# ====================================================================== 4. 停止 / 拿掉 / 退出

def test_stop_stops_only_the_running_one_and_the_queue_carries_on(monkeypatch, tmp_path):
    page = _page()
    gate, calls = _gated_content(monkeypatch, tmp_path, page)
    _start_two(page, tmp_path)
    first, second = page._jobs                                       # noqa: SLF001
    page._on_stop_clicked()                                          # noqa: SLF001
    assert _until(lambda: second.state == fq.RUNNING), [first.state, second.state]
    assert first.state == fq.STOPPED and not first.products
    assert page._queue._rows[first.seq][1].state_label.text() == "停下了"   # noqa: SLF001
    gate.set()
    _drain(page)
    assert second.state == fq.DONE and len(calls) == 2


def test_taking_a_queued_job_out_means_it_never_runs(monkeypatch, tmp_path):
    page = _page()
    gate, calls = _gated_content(monkeypatch, tmp_path, page)
    _start_two(page, tmp_path)
    first, second = page._jobs                                       # noqa: SLF001
    menu = page._queue_menu(first)                                   # noqa: SLF001
    acts = {a.text(): a for a in menu.actions() if a.text()}
    assert list(acts) == ["对照", "停止", "拿掉"]
    assert not acts["拿掉"].isEnabled() and acts["停止"].isEnabled(), "在转的那一条拿不掉，能停"
    menu.deleteLater()
    menu = page._queue_menu(second)                                  # noqa: SLF001
    acts = {a.text(): a for a in menu.actions() if a.text()}
    assert acts["拿掉"].isEnabled() and not acts["对照"].isEnabled()
    acts["拿掉"].trigger()
    menu.deleteLater()
    assert second not in page._jobs and second.seq not in page._queue._rows   # noqa: SLF001
    gate.set()
    _drain(page)
    assert len(calls) == 1, "拿掉的那一条不转"


def test_quitting_waits_for_the_running_one_and_starts_nothing_queued(monkeypatch, tmp_path):
    page = _page()
    gate, calls = _gated_content(monkeypatch, tmp_path, page)
    _start_two(page, tmp_path)
    first, second = page._jobs                                       # noqa: SLF001
    assert page.unsaved_reason() == "整理页还有 1 条转换没做完", "排着的：关窗那道问一句"
    assert page.workers_running()
    page.stop_workers()
    assert not page.workers_running(), "在转的那一条等它停"
    for _ in range(10):
        _app.processEvents()
    assert second.state == fq.QUEUED and len(calls) == 1, "排着的不跑"
    assert page._export_worker is None                               # noqa: SLF001
    assert page._products.rowCount() == 0, "正在退出：送到的结果不再登记产物"   # noqa: SLF001


def test_the_shell_asks_before_quitting_with_jobs_waiting() -> None:
    """壳层的退出确认接 `unsaved_reason`（同客户页的草稿）：排着的转换会出现在那一问里。"""
    import inspect

    from activity.main_window import MainWindow

    assert '"unsaved_reason"' in inspect.getsource(MainWindow._unsaved_reasons)


# ====================================================================== 5. 点一下 / 对照

def test_clicking_a_done_job_selects_its_product(monkeypatch, tmp_path):
    page = _page()
    gate, _calls = _gated_content(monkeypatch, tmp_path, page)
    gate.set()
    _start_two(page, tmp_path)
    _drain(page)
    first, second = page._jobs                                       # noqa: SLF001
    page._on_queue_clicked(first.seq)                                # noqa: SLF001
    assert page._products.selected_paths() == [first.products[0]]    # noqa: SLF001
    page._on_queue_clicked(second.seq)                               # noqa: SLF001
    assert page._products.selected_paths() == [second.products[0]]   # noqa: SLF001


def _pdf(path: Path) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.drawString(72, 720, "BL-503 1654 x 2200")
    c.showPage()
    c.drawString(72, 720, "BL-504")
    c.save()
    return path


def _xlsx(path: Path) -> Path:
    from openpyxl import Workbook

    book = Workbook()
    ws = book.active
    ws["A1"] = "加工承揽合同"
    ws.merge_cells("A1:C1")
    ws["A2"], ws["B2"], ws["C2"] = "编号", "宽", "高"
    ws["A3"], ws["B3"], ws["C3"] = "BL-503", 1654, 2200.0
    book.save(str(path))
    return path


def test_compare_shows_the_original_left_and_the_product_right(tmp_path):
    page = _page()
    pdf, out = _pdf(tmp_path / "原件.pdf"), _xlsx(tmp_path / "合同.xlsx")
    page._open_compare([(str(pdf), "金昌达合同.pdf")], [(str(out), out.name)], "", "金昌达合同.pdf")   # noqa: SLF001
    dlg = page.last_compare
    assert wait_compare(dlg, 15000)
    left, right = dlg.left, dlg.right
    assert left.kind == "pdf" and left.viewer.page_count() == 2
    assert left.name_label.text() == "金昌达合同.pdf"
    assert right.kind == "table" and right.name_label.text() == "合同.xlsx"
    t = right.table
    assert t.item(0, 0).text() == "加工承揽合同" and t.columnSpan(0, 0) == 3, "合并格摆在左上那一格"
    assert t.item(2, 0).text() == "BL-503" and t.item(2, 2).text() == "2200"
    assert t.editTriggers() == t.EditTrigger.NoEditTriggers, "只读表"
    assert dlg.windowTitle() == "对照：金昌达合同.pdf"


def test_compare_reads_text_word_notes_and_says_why_for_cad(tmp_path):
    from docx import Document

    page = _page()
    txt = _txt(tmp_path / "资料.txt", "宽 1000\n高 2000")
    doc = Document()
    doc.add_paragraph("精磨四边")
    word = tmp_path / "要求.docx"
    doc.save(str(word))
    dxf = tmp_path / "图.dxf"
    import ezdxf

    ezdxf.new().saveas(str(dxf))
    page._open_compare([(str(txt), txt.name), (str(word), word.name)], [(str(dxf), dxf.name)],   # noqa: SLF001
                       "交货 10 月 30 日")
    dlg = page.last_compare
    assert wait_compare(dlg, 15000)
    assert dlg.left.kind == "text" and "宽 1000" in dlg.left.text.toPlainText()
    assert dlg.left.text.isReadOnly()
    assert dlg.left.picker.isVisibleTo(dlg) and dlg.left.picker.count() == 3, "几份原件 + 临时信息：挑看哪一份"
    dlg.left.picker.setCurrentIndex(1)
    assert wait_compare(dlg.left, 15000) and "精磨四边" in dlg.left.text.toPlainText()
    dlg.left.picker.setCurrentIndex(2)
    assert dlg.left.kind == "text" and dlg.left.text.toPlainText() == "交货 10 月 30 日"
    assert dlg.right.kind == "none" and "摆不出来" in dlg.right.empty.text()


def test_compare_from_the_queue_and_from_the_product_table(monkeypatch, tmp_path):
    page = _page()
    gate, _calls = _gated_content(monkeypatch, tmp_path, page)
    gate.set()
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("xlsx", "") == ""
    page._on_confirm()                                               # noqa: SLF001
    _drain(page)
    job = page._jobs[0]                                              # noqa: SLF001
    menu = page._queue_menu(job)                                     # noqa: SLF001
    acts = {a.text(): a for a in menu.actions() if a.text()}
    assert acts["对照"].isEnabled() and not acts["停止"].isEnabled() and acts["拿掉"].isEnabled()
    acts["对照"].trigger()
    menu.deleteLater()
    dlg = page.last_compare
    assert dlg.left._files == [(str(Path(page._all_sources()[0])), "甲.txt")]   # noqa: SLF001
    assert dlg.right._files == [(job.products[0], Path(job.products[0]).name)]  # noqa: SLF001
    # 「转出来的文件」那一张表的右键里也有「对照」
    from PySide6.QtWidgets import QMenu

    pm = QMenu()
    pm.anchor_row = page._product_rows[0]                            # noqa: SLF001
    page._product_menu_extra(pm, [page._product_rows[0]])            # noqa: SLF001
    act = [a for a in pm.actions() if a.text() == "对照"][0]
    assert act.isEnabled()
    act.trigger()
    assert page.last_compare.right._files[0][0] == job.products[0]


# ====================================================================== 6. 护栏

def test_queue_rows_carry_no_hints(monkeypatch, tmp_path):
    """队里摆着转好了 / 没转成 / 待补 / 在转的几条：字只有名字、数据、结果（铁律 12 运行时扫描）。"""
    from tests.test_no_hints_ui import runtime_offenders

    page = _page()
    page.resize(1000, 700)
    page.show()
    gate, _calls = _gated_content(monkeypatch, tmp_path, page)
    _fake_plans(monkeypatch, tmp_path, page)
    page.open_path(str(_txt(tmp_path / "下单资料（第二版）.txt")))
    assert page.choose_target("text", "ai_txt") == ""
    page._on_confirm()                                               # noqa: SLF001
    assert page.choose_target("xlsx", "contract") == ""
    page._on_confirm()                                               # noqa: SLF001
    assert page.choose_target("xlsx", "") == ""
    page._on_confirm()                                               # noqa: SLF001
    _until(lambda: page._jobs[0].step == 1)                          # noqa: SLF001
    # 只扫队列那一栏（提示条上的进度与结果是这一页别处的事，`page_status_offenders` 管）
    offenders = runtime_offenders(page._queue, "整理页·队列（在转）")     # noqa: SLF001
    gate.set()
    _drain(page)
    offenders += runtime_offenders(page._queue, "整理页·队列（转完 / 待补）")   # noqa: SLF001
    assert len(page._queue._rows) == 3                               # noqa: SLF001
    assert not offenders, "\n".join(offenders)


def test_the_queue_menu_is_in_the_selftest_menu_gate_and_really_execs():
    import inspect

    import main
    from PySide6.QtCore import QTimer

    assert '"show_queue_menu"' in inspect.getsource(main.selftest_menu_targets)
    page = _page()
    closed: list = []

    def close_popup() -> None:
        w = QApplication.activePopupWidget()
        if w is not None:
            closed.append(True)
            w.close()

    for ms in (60, 200, 500):
        QTimer.singleShot(ms, close_popup)
    page.show_queue_menu()
    assert closed, "队列右键真 exec 过（队空着时几项全灰）"


def test_the_win7_dialog_sweep_compare_case_really_runs(tmp_path):
    from tools import win7_dialog_sweep as sweep

    page = _page()
    label, run = sweep.compare_window_case(page, tmp_path)
    assert "对照" in label
    run()
    assert page._exec_dialogs is False                               # noqa: SLF001 复位了


def test_the_win7_dialog_sweep_compare_case_fails_when_it_would_run_empty(monkeypatch, tmp_path):
    from tools import win7_dialog_sweep as sweep

    page = _page()
    monkeypatch.setattr(page, "_open_compare", lambda *a, **k: None)
    _label, run = sweep.compare_window_case(page, tmp_path)
    with pytest.raises(RuntimeError):
        run()


def test_job_model_finishes_into_the_right_state():
    job = fq.ConvertJob(seq=1, kind="export", name="甲 · 转 Excel", label="Excel", steps=fq.MODEL_STEPS)
    assert job.marks() == [] and job.state_text() == "排队中"
    job.start()
    assert not job.note_progress("正在照原样排第 1 / 3 页……") and job.step == 0
    assert job.note_progress("第 1 份 / 共 2 份（委外单 W1）：已读出文件内容：…") and job.step == 1
    job.got(False)
    job.finish([], "读不出")
    assert job.state == fq.FAILED and job.said == "读不出"
    assert job.marks() == [("读原件", "done"), ("填表", "todo"), ("出文件", "todo")], "没成的停在没成的那一步"
    stopped = fq.ConvertJob(seq=2, kind="export", name="", label="", steps=fq.PLAIN_STEPS)
    stopped.start()
    stopped.stop_requested = True
    stopped.finish([""], "已停下来了")
    assert stopped.state == fq.STOPPED and stopped.state_text() == "停下了"
    jobs = [fq.ConvertJob(seq=i, kind="table", name="", label="") for i in range(5)]
    for j in jobs[:4]:
        j.finish(["x"], "")
    gone = fq.prune_finished(jobs, keep=2)
    assert [j.seq for j in gone] == [0, 1] and [j.seq for j in jobs] == [2, 3, 4]
