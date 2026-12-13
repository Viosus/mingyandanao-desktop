"""设置页「绘图标准」那一组（离屏）：`activity/drawing_standard_panel.py`，2026-12-02 手画图转绘 CAD；
2026-12-10 起顶上「哪一份」切换对内 / 对外两份标准。

钉的事：
- 设置页多一组「绘图标准」（价目表后面、关于前面），建页不读库，切到这一组才读；一份都没有摆「未提供」、编辑器不摆；
- 新建 → 改一格 → 示例图等一下重画；值不对不落、那一句写在设置页底下那一行，失焦时那一格摆回原来的值；
- 保存 = `company.save`：有「审核确认」当场生效，没有的停在待确认（多一行「待确认」）；
- 从文件导入（坏文件照实说、眼前这份不动）、导出、历史（列每一版）与回滚；
- 没保存的改动：换到别的组再回来还在，退出时设置页说一句；连的公司库换了就丢掉并说一句；
- 岗位用不了「绘图标准」、或者账号看不到 AI 规则的，这一组不摆；
- 界面上没有提示（铁律 12）：这一组与历史窗过一遍 `test_no_hints_ui` 的运行时扫描。

零联网；库是每条用例自己的临时 SQLite；后台活当场跑（`upload_tasks.SYNC`，conftest 钉的）；标准用自造的中性夹具。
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
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QLineEdit, QPlainTextEdit  # noqa: E402

import activity.drawing_standard_panel as panel_mod  # noqa: E402
from bll.auth import caps, features, limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.dwg.draw import company, examples, standard  # noqa: E402
from bll.dwg.draw import standard_form as form  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from tests import draw_fixtures as fx  # noqa: E402

_app = QApplication.instance() or QApplication([])

FIXTURE = fx.STANDARD_PATH
KEY = "drawing_standard"


def _settings():
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page._exec_dialogs = False                              # noqa: SLF001
    return page


def _open():
    """建设置页、切到「绘图标准」。返回 (设置页, 那一组的面板)。"""
    page = _settings()
    assert page.apply_params({"focus": KEY}) == "已打开设置页的「绘图标准」。"
    return page, page._drawing_std                          # noqa: SLF001


def _hint(page) -> str:
    return page._hint.text()                                # noqa: SLF001


def _type(panel, path: str, text: str) -> None:
    """照人敲字那样改一格（`textEdited` 只在人动手时发）。"""
    w = panel._widgets[path]                                # noqa: SLF001
    assert isinstance(w, QLineEdit), path
    w.setText(text)
    w.textEdited.emit(text)


def _state():
    conn = db_mod.connect()
    try:
        return company.state(conn)
    finally:
        conn.close()


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)
        for mod in (features, caps, limits):
            monkeypatch.setattr(mod, "_identity", lambda ident_=None, _i=ident: ident_ if ident_ is not None else _i)
    return use


@pytest.fixture
def no_review(monkeypatch):
    real = caps.has
    monkeypatch.setattr(caps, "has", lambda cap, ident=None: False if cap == caps.KB_REVIEW else real(cap, ident))


# ---------------------------------------------------------------- 这一组摆在哪、什么时候读

def test_settings_has_the_group_and_building_reads_nothing():
    page = _settings()
    keys = list(page._nav_buttons)                          # noqa: SLF001
    # 2026-12-03 起它后面紧跟「出单格式」（同一档：都是这家公司存在「AI 规矩」里的程序规则），再是「关于」
    # （2026-12-04「价目表」挪回报价页之后，它紧跟在「存储位置」后面）
    assert keys.index(KEY) == keys.index("advanced") + 1 == keys.index("doc_templates") - 1 == keys.index("about") - 2
    assert page._nav_buttons[KEY].text() == "绘图标准"       # noqa: SLF001
    panel = page._drawing_std                               # noqa: SLF001
    assert panel._state is None and panel._live_line.text() == ""          # noqa: SLF001 - 建页不读库
    assert features.label_of("settings.drawing_standard") == "绘图标准"
    # 这一组不把设置页的下限撑大：它自己要的最小宽高不超过别的组里最大的那一个（三栏的编辑器在面板里自己滚）
    others = [w.minimumSizeHint() for k, w in page._pages_by_key.items() if k != KEY]       # noqa: SLF001
    mine = panel.minimumSizeHint()
    assert mine.width() <= max(s.width() for s in others) and mine.height() <= max(s.height() for s in others)
    page.show_section(KEY)
    assert page.current_section() == KEY


def test_nothing_configured_says_so_and_shows_no_editor():
    page, panel = _open()
    assert panel._live_line.text() == company.NOT_SET       # noqa: SLF001
    assert panel._pending_line.isHidden() and panel._pending_label.isHidden()      # noqa: SLF001
    assert panel._editor.isHidden() and panel._draft is None                        # noqa: SLF001
    assert _hint(page) == "" and page.unsaved_reason() == ""
    # 手上一份都没有：存、导出只说一句
    panel.save()
    assert _hint(page) == panel_mod.NO_STANDARD
    assert panel.export_to(Path("不会写出来.json")) == panel_mod.NO_STANDARD
    panel.show_history()
    assert _hint(page) == panel_mod.NO_HISTORY


# ---------------------------------------------------------------- 新建、改一格、示例图

def test_new_then_edit_redraws_the_example():
    page, panel = _open()
    assert panel.new_standard() == form.NEW_MADE == _hint(page)
    assert not panel._editor.isHidden() and form.same(panel._draft, standard.BASELINE)     # noqa: SLF001
    assert page.unsaved_reason() == panel_mod.UNSAVED
    panel._redraw()                                         # noqa: SLF001
    assert panel._preview.has_picture()                     # noqa: SLF001
    box = panel._example_box                                # noqa: SLF001
    assert [box.itemText(i) for i in range(box.count())] == examples.names(standard.BASELINE)

    _type(panel, "dim.tick", "45")
    assert standard.get(panel._draft, "dim.tick") == 45.0   # noqa: SLF001
    assert _hint(page) == "" and panel._redraw_timer.isActive(), "改了一格：等一下重画"   # noqa: SLF001
    panel._preview.set_picture(None)                        # noqa: SLF001
    panel._redraw()                                         # noqa: SLF001
    assert panel._preview.has_picture() and not panel._redraw_timer.isActive()    # noqa: SLF001
    assert panel._preview_line.text() == ""                 # noqa: SLF001


def test_every_kind_of_control_writes_into_the_draft():
    page, panel = _open()
    panel.new_standard()
    w = panel._widgets                                      # noqa: SLF001
    kinds = {type(w[f.path]) for f in standard.FIELDS if f.kind != "hardware"}
    assert kinds == {QLineEdit, QComboBox, QCheckBox, QPlainTextEdit}
    # 下拉：线宽显示成毫米数
    lw = w["lines.glass.lw"]
    assert lw.currentText() == "0.40"
    i = lw.findData(50)
    lw.setCurrentIndex(i)
    lw.activated.emit(i)
    assert standard.get(panel._draft, "lines.glass.lw") == 50            # noqa: SLF001
    side = w["dim.overall_w"]
    assert [side.itemText(k) for k in range(side.count())] == ["下", "上"]
    k = side.findData("top")
    side.setCurrentIndex(k)
    side.activated.emit(k)
    assert standard.get(panel._draft, "dim.overall_w") == "top"          # noqa: SLF001
    # 勾选框
    flag = w["dim.diagonals"]
    assert flag.isChecked()
    flag.click()
    assert standard.get(panel._draft, "dim.diagonals") is False          # noqa: SLF001
    # 多行文字：一行一条，「/」分行
    w["notes.orientation"].setPlainText("甲面朝外\n乙面朝里 / （第二行）")
    assert standard.get(panel._draft, "notes.orientation") == ["甲面朝外", ["乙面朝里", "（第二行）"]]   # noqa: SLF001
    # 一行字
    _type(panel, "name", "某一份")
    assert standard.get(panel._draft, "name") == "某一份" and _hint(page) == ""      # noqa: SLF001
    assert standard.problems(panel._draft) == []                          # noqa: SLF001
    # 示例图上的朝向说明跟着标准走
    assert examples.spec(examples.HOLES, panel._draft).front.v == "甲面朝外"          # noqa: SLF001


def test_a_bad_value_does_not_land_and_the_cell_goes_back():
    page, panel = _open()
    panel.new_standard()
    before = standard.fingerprint(panel._draft)             # noqa: SLF001
    _type(panel, "dim.tick", "abc")
    assert _hint(page) == "起止符号大小要是一个数。"
    assert standard.fingerprint(panel._draft) == before     # noqa: SLF001
    _type(panel, "dim.tick", "9999")
    assert _hint(page) == "起止符号大小要在 0.1 到 300 之间。" and standard.fingerprint(panel._draft) == before   # noqa: SLF001
    w = panel._widgets["dim.tick"]                          # noqa: SLF001
    w.editingFinished.emit()
    assert w.text() == "30", "失焦：格子摆回眼前这份里的值"
    _type(panel, "dim.text_color", "0")
    assert "1 到 255" in _hint(page)
    # 多行文字那一格同理：一条分了五行，不落；失焦摆回眼前这份里的值
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QFocusEvent

    lines = panel._widgets["notes.orientation"]             # noqa: SLF001
    lines.setPlainText("一 / 二 / 三 / 四 / 五")
    assert "朝向说明的每一条" in _hint(page) and standard.fingerprint(panel._draft) == before   # noqa: SLF001
    QApplication.sendEvent(lines, QFocusEvent(QEvent.Type.FocusOut))
    assert lines.toPlainText() == ""
    # 接着敲对了：落下，那一句收掉
    _type(panel, "dim.tick", "33")
    assert _hint(page) == "" and standard.get(panel._draft, "dim.tick") == 33.0      # noqa: SLF001


# ---------------------------------------------------------------- 保存

def test_saving_goes_live_and_fills_the_rows():
    page, panel = _open()
    panel.import_from(FIXTURE)
    assert page.unsaved_reason() == panel_mod.UNSAVED
    panel.save()
    assert _hint(page) == company.SAVED_LIVE
    st = _state()
    assert st.live is not None and st.name == "测试用标准" and st.live_no == 1 and st.pending is None
    assert "从文件导入：" + FIXTURE.name in st.live_by
    line = panel._live_line.text()                          # noqa: SLF001
    assert "测试用标准" in line and "第 1 版" in line
    assert page.unsaved_reason() == "" and panel._pending_line.isHidden()           # noqa: SLF001
    assert company.active()["dim"]["tick"] == 24.0
    # 一字没改再存：照实说没有改动，不多出一版
    panel.save()
    assert _hint(page) == company.NO_CHANGE and _state().live_no == 1
    # 改一格再存：第 2 版
    _type(panel, "dim.tick", "26")
    panel.save()
    assert _hint(page) == company.SAVED_LIVE and _state().live_no == 2 and company.active()["dim"]["tick"] == 26.0
    assert "第 2 版" in panel._live_line.text() and "从文件导入" not in _state().live_by      # noqa: SLF001


def test_the_two_standards_are_edited_and_saved_independently():
    """2026-12-10 对内 / 对外两份：顶上「哪一份」切换，各自的草稿留着、各存各的那一条。"""
    page, panel = _open()
    box = panel._which_box                                     # noqa: SLF001
    assert [box.itemText(i) for i in range(box.count())] == ["对内标准", "对外标准"]
    panel.import_from(FIXTURE)
    panel.save()
    assert _hint(page) == company.SAVED_LIVE
    # 切到对外：一份都没有
    box.setCurrentIndex(1)
    box.activated.emit(1)
    assert panel._which == "out" and panel._live_line.text() == company.NOT_SET   # noqa: SLF001
    assert panel._draft is None and panel._editor.isHidden()                      # noqa: SLF001
    panel.new_standard()
    out = panel._draft                                                              # noqa: SLF001
    assert standard.get(out, "frame.on") is True and standard.get(out, "dim.arrow") == "closed", "对外从公共格式起"
    assert out["hardware"] == standard.merged(fx.standard())["hardware"], "带上对内那一份的五金预设"
    _type(panel, "name", "对外的一份")
    panel.save()
    assert _hint(page) == company.OUT_SAVED_LIVE
    conn = db_mod.connect()
    try:
        assert company.state(conn, which="in").live_no == 1          # 对内那一条照旧
        st_out = company.state(conn, which="out")
        assert st_out.live_no == 1 and st_out.name == "对外的一份"
    finally:
        conn.close()
    # 切来切去，各自的草稿都留着
    box.setCurrentIndex(0)
    box.activated.emit(0)
    assert form.same(panel._draft, fx.standard())                   # noqa: SLF001
    box.setCurrentIndex(1)
    box.activated.emit(1)
    assert standard.get(panel._draft, "name") == "对外的一份"        # noqa: SLF001
    # 对外那份一字没改再存：说没有改动，不多出一版
    panel.save()
    assert _hint(page) == company.OUT_NO_CHANGE


def test_without_review_rights_it_waits(no_review):
    page, panel = _open()
    panel.import_from(FIXTURE)
    panel.save()
    assert _hint(page) == company.SAVED_PENDING
    st = _state()
    assert st.live is None and st.pending is not None and company.active() is None
    assert panel._live_line.text() == company.NOT_SET       # noqa: SLF001
    assert not panel._pending_line.isHidden() and "测试用标准" in panel._pending_line.text()     # noqa: SLF001
    assert page.unsaved_reason() == ""
    # 再进这一组：摆的是等审的那一版
    other, again = _open()
    assert form.same(again._draft, fx.standard()) and other.unsaved_reason() == ""             # noqa: SLF001


def test_a_broken_draft_is_refused_by_the_save(monkeypatch):
    page, panel = _open()
    panel.new_standard()
    panel.show_group("五金预设")
    panel._add_preset()                                     # noqa: SLF001 - 新预设尺寸是空的
    assert "没填" in _hint(page)
    panel.save()
    assert _hint(page).startswith("绘图标准没存：") and "没填" in _hint(page)
    assert _state().live is None and page.unsaved_reason() == panel_mod.UNSAVED


# ---------------------------------------------------------------- 导入、导出

def test_import_takes_a_good_file_and_refuses_a_bad_one(tmp_path):
    page, panel = _open()
    said = panel.import_from(FIXTURE)
    assert said == form.IMPORTED.format(name=FIXTURE.name) == _hint(page)
    assert form.same(panel._draft, fx.standard()) and not panel._editor.isHidden()            # noqa: SLF001
    assert panel._widgets["name"].text() == "测试用标准"      # noqa: SLF001
    box = panel._example_box                                # noqa: SLF001
    panel._redraw()                                         # noqa: SLF001
    assert [box.itemText(i) for i in range(box.count())] == examples.names(fx.standard())
    bad = tmp_path / "坏的.json"
    bad.write_text('{"dim": {"tick": "x"}}', encoding="utf-8")
    assert "起止符号大小要是一个数" in panel.import_from(bad)
    assert form.same(panel._draft, fx.standard()), "坏文件一格都不收，眼前这份不动"          # noqa: SLF001
    assert panel.import_from(tmp_path / "不在的.json").startswith("这份文件读不出来：")


def test_export_writes_what_is_on_screen(tmp_path):
    page, panel = _open()
    panel.import_from(FIXTURE)
    _type(panel, "dim.tick", "27")                           # 没保存的改动也在导出的那一份里
    target = tmp_path / "导出.json"
    assert panel.export_to(target) == form.EXPORTED.format(path=target) == _hint(page)
    back, why = form.load_file(target)
    assert why == "" and back["dim"]["tick"] == 27.0 and back["name"] == "测试用标准"


# ---------------------------------------------------------------- 历史、回滚

def test_history_lists_every_version_and_rolls_back():
    page, panel = _open()
    panel.import_from(FIXTURE)
    panel.save()
    _type(panel, "dim.tick", "26")
    panel.save()
    assert _state().live_no == 2
    panel.show_history()
    dlg = panel._history_dialog                             # noqa: SLF001
    assert dlg is not None and dlg._table.rowCount() == 2   # noqa: SLF001
    heads = [dlg._table.horizontalHeaderItem(c).text() for c in range(dlg._table.columnCount())]   # noqa: SLF001
    assert tuple(heads) == form.HISTORY_COLUMNS
    assert dlg._table.item(0, 0).text() == "第 2 版" and dlg._table.item(0, 1).text() == form.LIVE_NOW   # noqa: SLF001
    # 现在生效的那一版不能回滚；生效过的那一版能
    dlg._table.selectRow(0)                                 # noqa: SLF001
    assert not dlg._back_btn.isEnabled()                    # noqa: SLF001
    dlg._table.selectRow(1)                                 # noqa: SLF001
    assert dlg._back_btn.isEnabled() and dlg.chosen() is None      # noqa: SLF001
    dlg._back_btn.click()                                   # noqa: SLF001
    first = dlg.chosen()
    assert first is not None and dlg.result() == 1
    panel.rollback_to(first)
    assert "已回滚到第 1 版" in _hint(page)
    assert company.active()["dim"]["tick"] == 24.0
    assert standard.get(panel._draft, "dim.tick") == 24.0, "眼前这份没改过：跟着换成回滚之后的那一版"   # noqa: SLF001
    assert panel._widgets["dim.tick"].text() == "24" and "第 1 版" in panel._live_line.text()            # noqa: SLF001
    dlg.deleteLater()


def test_rollback_needs_review_rights(monkeypatch):
    # 先用有审核权的身份存两版，再换成没有审核权的人来回滚
    page, panel = _open()
    panel.import_from(FIXTURE)
    panel.save()
    _type(panel, "dim.tick", "26")
    panel.save()
    real = caps.has
    monkeypatch.setattr(caps, "has", lambda cap, ident=None: False if cap == caps.KB_REVIEW else real(cap, ident))
    panel.show_history()
    dlg = panel._history_dialog                             # noqa: SLF001
    dlg._table.selectRow(1)                                 # noqa: SLF001
    assert not dlg._back_btn.isEnabled(), "没有审核确认：哪一版都不能回滚"          # noqa: SLF001
    conn = db_mod.connect()
    try:
        from bll.rules import store

        rule = store.find_slot(conn, "", company.SLUG)
        old = [v for v in store.versions_of(conn, rule.id) if v.no == 1][0].id
    finally:
        conn.close()
    panel.rollback_to(old)                                   # 硬调：写入口自己拦
    assert "没有回滚" in _hint(page) and _state().live_no == 2
    dlg.deleteLater()


# ---------------------------------------------------------------- 没保存的改动

def test_unsaved_edits_survive_leaving_the_group():
    page, panel = _open()
    panel.import_from(FIXTURE)
    panel.save()
    _type(panel, "dim.tick", "29")
    page.show_section("appearance")
    assert page.unsaved_reason() == panel_mod.UNSAVED
    page.show_section(KEY)                                   # 回来会重读库里的样子：眼前这份不许被换掉
    assert standard.get(panel._draft, "dim.tick") == 29.0 and page.unsaved_reason() == panel_mod.UNSAVED   # noqa: SLF001
    page.on_enter(None)
    assert standard.get(panel._draft, "dim.tick") == 29.0   # noqa: SLF001
    # 壳层的退出确认按名字问每一页
    assert callable(getattr(page, "unsaved_reason", None))


def test_another_companys_draft_is_dropped_when_the_library_changes(monkeypatch):
    page, panel = _open()
    panel.import_from(FIXTURE)
    assert page.unsaved_reason() == panel_mod.UNSAVED
    monkeypatch.setattr("bll.store.db_identity.db_key", lambda: "另一家的库")
    page.on_identity_changed()
    assert panel._draft is None and panel._editor.isHidden() and page.unsaved_reason() == ""     # noqa: SLF001
    assert _hint(page) == panel_mod.SWITCHED
    # 库没换（只是刷了令牌）：草稿照留
    page2, panel2 = _open()
    panel2.new_standard()
    page2.on_identity_changed()
    assert panel2._draft is not None and page2.unsaved_reason() == panel_mod.UNSAVED            # noqa: SLF001


# ---------------------------------------------------------------- 五金预设

def test_hardware_presets_can_be_added_filled_renamed_and_removed():
    page, panel = _open()
    panel.new_standard()
    panel.show_group("五金预设")
    assert panel._preset_box.count() == 0 and panel._preset_name.isHidden()        # noqa: SLF001
    panel._add_preset()                                     # noqa: SLF001
    assert panel._preset == "预设 1" and panel._preset_box.currentText() == "预设 1"            # noqa: SLF001
    assert not panel._preset_name.isHidden() and "没填" in _hint(page)                           # noqa: SLF001
    # 换成卡槽：尺寸那几行跟着换
    k = panel._family_box.findData("slot")                  # noqa: SLF001
    panel._family_box.setCurrentIndex(k)                    # noqa: SLF001
    panel._family_box.activated.emit(k)                     # noqa: SLF001
    assert list(panel._param_edits) == ["w", "depth"]       # noqa: SLF001
    for key, text in (("w", "120"), ("depth", "25")):
        box = panel._param_edits[key]                       # noqa: SLF001
        box.setText(text)
        box.textEdited.emit(text)
    assert _hint(page) == "" and standard.problems(panel._draft) == []            # noqa: SLF001
    # 尺寸不对的不落，失焦摆回去
    box = panel._param_edits["w"]                           # noqa: SLF001
    box.setText("-5")
    box.textEdited.emit("-5")
    assert "长要是大于 0 的数" in _hint(page)
    box.editingFinished.emit()
    assert box.text() == "120"
    # 填全了：示例图多出「边上的五金」那一张
    panel._redraw()                                         # noqa: SLF001
    names = [panel._example_box.itemText(i) for i in range(panel._example_box.count())]        # noqa: SLF001
    assert examples.EDGE_HW in names and examples.CORNER_HW not in names
    # 改名
    panel._preset_name.setText("卡槽甲")                     # noqa: SLF001
    panel._preset_name.editingFinished.emit()               # noqa: SLF001
    assert form.preset_names(panel._draft) == ["卡槽甲"] and panel._preset == "卡槽甲"          # noqa: SLF001
    panel._preset_name.setText("")                          # noqa: SLF001
    panel._preset_name.editingFinished.emit()               # noqa: SLF001
    assert "名字要是一行字" in _hint(page) and panel._preset_name.text() == "卡槽甲"            # noqa: SLF001
    # 删
    panel._remove_preset()                                  # noqa: SLF001
    assert form.preset_names(panel._draft) == [] and panel._preset_box.count() == 0             # noqa: SLF001
    panel._remove_preset()                                  # noqa: SLF001
    assert _hint(page) == panel_mod.NO_PRESET_PICKED


def test_picking_a_preset_shows_its_sizes():
    page, panel = _open()
    panel.import_from(FIXTURE)
    panel.show_group("五金预设")
    box = panel._preset_box                                 # noqa: SLF001
    assert [box.itemText(i) for i in range(box.count())] == ["样例夹", "样例锁", "样例蝶", "样例槽"]
    i = box.findData("样例蝶")
    box.setCurrentIndex(i)
    box.activated.emit(i)
    assert panel._preset_name.text() == "样例蝶" and panel._family_box.currentData() == "butterfly"   # noqa: SLF001
    assert panel._param_edits["pitch"].text() == "54"       # noqa: SLF001


# ---------------------------------------------------------------- 按岗位、按限制开门关门

def test_the_group_is_hidden_without_the_feature_or_the_rules(as_user):
    as_user(Identity("p", "pro", "cloud", "jxqc", caps=(), role="试岗", features=("orders.*", "settings.model")))
    page = _settings()
    assert page._nav_buttons[KEY].isHidden()                # noqa: SLF001
    assert page.apply_params({"focus": KEY}) == "这个岗位用不了「绘图标准」。"
    page.show_section(KEY)
    assert page.current_section() == "appearance"
    assert page._drawing_std._state is None, "这一组不摆：库也不读"            # noqa: SLF001

    as_user(Identity("r", "pro", "cloud", "jxqc", caps=(), limits=(limits.RULES_HIDDEN,)))
    page.on_identity_changed()
    assert page._nav_buttons[KEY].isHidden()                # noqa: SLF001
    assert page.apply_params({"focus": KEY}) == "这个账号看不到 AI 规则。"

    as_user(Identity("s", "pro", "cloud", "jxqc", caps=(), role="试岗",
                     features=("orders.*", "settings.drawing_standard")))
    page.on_identity_changed()
    assert not page._nav_buttons[KEY].isHidden()            # noqa: SLF001
    assert page.apply_params({"focus": KEY}) == "已打开设置页的「绘图标准」。"
    # 正停在这一组上、岗位换成用不了的：换到外观
    as_user(Identity("p", "pro", "cloud", "jxqc", caps=(), role="试岗", features=("orders.*",)))
    page.on_identity_changed()
    assert page.current_section() == "appearance"


# ---------------------------------------------------------------- 界面上没有提示（铁律 12）

def test_the_group_and_the_history_window_carry_no_hints():
    from tests.test_no_hints_ui import page_status_offenders, runtime_offenders

    page, panel = _open()
    page.resize(1200, 760)
    page.show()
    _app.processEvents()
    assert runtime_offenders(page, "绘图标准（空）") == [] and page_status_offenders(page, "绘图标准（空）") == []
    panel.import_from(FIXTURE)
    panel._redraw()                                         # noqa: SLF001
    page._hint.setText("")                                  # noqa: SLF001 - 结果行：这里看的是闲着的样子
    for group in form.groups():
        panel.show_group(group)
        _app.processEvents()
        assert runtime_offenders(page, f"绘图标准·{group}") == []
    panel.save()
    panel.show_history()
    dlg = panel._history_dialog                             # noqa: SLF001
    dlg.show()
    _app.processEvents()
    assert runtime_offenders(dlg, "绘图标准的历史") == []
    dlg.close()
    dlg.deleteLater()
    page.close()


def test_the_editor_lays_out_side_by_side_when_wide_and_stacked_when_narrow():
    from PySide6.QtWidgets import QBoxLayout

    page, panel = _open()
    panel.new_standard()
    page.resize(1280, 800)
    page.show()
    _app.processEvents()
    assert panel._split.direction() == QBoxLayout.Direction.LeftToRight      # noqa: SLF001
    assert panel._preview.width() >= 240 and panel._stack.width() >= 360       # noqa: SLF001
    page.resize(700, 800)
    _app.processEvents()
    assert panel._split.direction() == QBoxLayout.Direction.TopToBottom       # noqa: SLF001
    page.close()
