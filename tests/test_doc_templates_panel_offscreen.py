"""设置页「出单格式」那一组（离屏，2026-12-03，单据格式自助管理一期第 5 步）：`activity/doc_templates_panel.py`。

钉的事：
- 设置页多一组「出单格式」（绘图标准后面、关于前面），建页不读库，切到这一组才读；原有格式一份不少、一份都没换过写「随程序发」；
- 新建格式：挑一份空白单据 → 程序认一遍 → 标记窗（这里不弹，直接交标好的字节）→ 交一版，有「审核确认」当场生效、没有的待确认；
- 换成本厂的文件、改标记（取回现有那一份、读回对照表）、停用 / 启用、还原成随程序发的、历史与回滚、另存为；
- 亮哪几颗键只问 `company_templates.row_actions`；岗位用不了、看不到 AI 规则的这一组不摆；
- 整理页「其他」转完的那一份右键「存成本厂格式」：带着那张空白表去设置页那一组新建；
- 界面上没有提示（铁律 12）。

零联网；库是每条用例自己的临时 SQLite；后台活当场跑（`upload_tasks.SYNC`）；没配云存储（模板只留在本机）。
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
from openpyxl import load_workbook  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import caps, features, limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.formats import company_templates as ct  # noqa: E402
from bll.formats import template_mark as tm  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from bll.widgets import doc_template_text as tx  # noqa: E402
from tests.test_template_mark import _blank  # noqa: E402

_app = QApplication.instance() or QApplication([])

KEY = "doc_templates"


def _settings():
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page._exec_dialogs = False                              # noqa: SLF001
    return page


def _open():
    page = _settings()
    assert page.apply_params({"focus": KEY}) == "已打开设置页的「出单格式」。"
    return page, page._doc_templates                        # noqa: SLF001


def _blank_file(tmp_path, name="别家订单.xlsx") -> Path:
    path = tmp_path / name
    _blank().save(str(path))
    return path


def _marked(dlg) -> bytes:
    """标记窗里点「保存」那一下交回的字节（这里不弹窗，照它的写法当场写一份）。"""
    for s in list(dlg.mapping().unresolved):
        tm.set_key(dlg.mapping(), s, "")
    return dlg._marked_now()                                # noqa: SLF001


def _save_from_dialog(panel, *, name="", base=""):
    dlg = panel._last_dialog                                # noqa: SLF001
    assert dlg is not None
    params = dict(key=dlg._key, name=name or dlg.name(), base=base or dlg.base(), marked=_marked(dlg))  # noqa: SLF001
    return params


def _state():
    conn = db_mod.connect()
    try:
        return ct.state(conn)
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


def _cells(panel, key):
    rows = panel._state.rows                                # noqa: SLF001
    i = next(i for i, r in enumerate(rows) if r.key == key)
    return [panel._table.item(i, c).text() for c in range(panel._table.columnCount())]  # noqa: SLF001


# ---------------------------------------------------------------- 摆在哪、什么时候读

def test_settings_has_the_group_and_reading_waits_until_it_shows():
    page = _settings()
    keys = list(page._nav_buttons)                          # noqa: SLF001
    assert keys.index(KEY) == keys.index("drawing_standard") + 1 == keys.index("about") - 1
    assert page._nav_buttons[KEY].text() == "出单格式"       # noqa: SLF001
    assert page._doc_templates._state is None               # noqa: SLF001 - 建页不读库
    assert features.label_of("settings.doc_templates") == "出单格式"
    page.show_section(KEY)
    panel = page._doc_templates                             # noqa: SLF001
    assert [r.key for r in panel._state.rows] == [*ct.BUILTIN, *ct.HIDE_ONLY]   # noqa: SLF001
    assert _cells(panel, "order")[:3] == ["订单", "订单", tx.STATUS_BUILTIN]
    assert _cells(panel, "detail")[:3] == ["订货明细", "订货明细", tx.STATUS_BUILTIN]   # 只能停用的接在后面（2026-12-15）


def test_new_format_is_marked_and_goes_live_with_review_rights(tmp_path):
    page, panel = _open()
    path = _blank_file(tmp_path)
    panel.new_format(str(path))
    dlg = panel._last_dialog                                # noqa: SLF001
    assert dlg is not None and dlg.name() == "别家订单" and dlg.base() == "contract"
    params = _save_from_dialog(panel, base="order")
    panel.submit(original=path.read_bytes(), original_name=path.name, note="标记窗：别家订单.xlsx", **params)
    assert page._hint.text().startswith("「别家订单」已生效"), page._hint.text()      # noqa: SLF001
    row = _state().row(params["key"])
    assert row.record.base == "order" and row.record.original.ext == ".xlsx"
    assert _cells(panel, params["key"])[:3] == ["别家订单", "订单", tx.STATUS_NEW]
    assert panel._table.currentRow() == len(panel._state.rows) - 1     # noqa: SLF001 - 选中刚交的那一行
    assert ct.replaced(params["key"])                       # 快照刷过：转格式那边看得见


def test_without_review_rights_it_waits(tmp_path, no_review):
    page, panel = _open()
    path = _blank_file(tmp_path)
    panel.new_format(str(path))
    params = _save_from_dialog(panel)
    panel.submit(**params)
    assert page._hint.text().endswith(ct.SAVED_PENDING)     # noqa: SLF001
    assert tx.STATUS_PENDING in _cells(panel, params["key"])[2]


def test_replace_edit_disable_enable_restore_history_and_save_as(tmp_path):
    page, panel = _open()
    panel.select_key("order")
    assert panel._buttons["replace"].isEnabled() and not panel._buttons["edit"].isEnabled()   # noqa: SLF001
    assert not panel._buttons["restore"].isEnabled()        # noqa: SLF001 - 没换过：没得还原
    path = _blank_file(tmp_path, "本厂订单.xls.xlsx")
    panel.replace_file(str(path))
    dlg = panel._last_dialog                                # noqa: SLF001
    assert not dlg._base.isEnabled()                        # noqa: SLF001 - 原有格式照哪种填改不了
    panel.submit(**_save_from_dialog(panel, name="本厂订单"))
    assert ct.replaced("order") and _cells(panel, "order")[0] == "本厂订单"
    panel.select_key("order")
    assert panel._buttons["edit"].isEnabled() and panel._buttons["restore"].isEnabled()       # noqa: SLF001

    # 改标记：取回现有那一份、读回对照表，标记窗里打开的是带占位的那一份
    panel._last_dialog = None                               # noqa: SLF001
    panel.edit_marks()
    dlg = panel._last_dialog                                # noqa: SLF001
    assert dlg is not None and dlg.mapping().table is not None and dlg.name() == "本厂订单"

    # 停用 → 启用
    panel.disable()
    assert "order" in ct.hidden_keys() and tx.STATUS_HIDDEN in _cells(panel, "order")[2]
    panel.select_key("order")
    assert panel._buttons["enable"].isEnabled() and not panel._buttons["disable"].isEnabled()  # noqa: SLF001
    panel.enable()
    assert "order" not in ct.hidden_keys() and ct.replaced("order")

    # 历史：两三版；回滚到最早那一版
    panel.select_key("order")
    panel.show_history()
    hist = panel._last_dialog                               # noqa: SLF001
    assert hist is not None and hist.windowTitle() == tx.HISTORY_TITLE and len(hist._rows) >= 3  # noqa: SLF001

    # 另存为：模板与原件（这一份换的时候没交原件，只有模板）
    out = tmp_path / "存这里"
    out.mkdir()
    panel.select_key("order")
    panel.save_as(str(out))
    saved = list(out.iterdir())
    assert [p.name for p in saved] == ["本厂订单.xlsx"] and page._hint.text() == tx.SAVED_TO.format(where=str(out))  # noqa: SLF001
    assert "{{" in "".join(str(c.value) for row in load_workbook(saved[0]).active.iter_rows() for c in row)

    # 还原成随程序发的
    panel.select_key("order")
    panel.restore()
    assert not ct.replaced("order") and _cells(panel, "order")[0] == "订单"


def test_a_broken_original_says_why_and_opens_nothing(tmp_path):
    page, panel = _open()
    bad = tmp_path / "坏的.xlsx"
    bad.write_bytes(b"not a workbook")
    panel.new_format(str(bad))
    assert panel._last_dialog is None and "坏的.xlsx" in page._hint.text()      # noqa: SLF001


def test_buttons_follow_row_actions():
    page, panel = _open()
    for row in panel._state.rows:                            # noqa: SLF001
        panel.select_key(row.key)
        allowed = ct.row_actions(row)
        for action, btn in panel._buttons.items():           # noqa: SLF001
            assert btn.isEnabled() == (action == "new" or action in allowed), (row.key, action)


def test_the_group_is_hidden_without_the_feature_or_the_rules(as_user):
    as_user(Identity("p", "pro", "cloud", "jxqc", caps=(), role="试岗", features=("orders.*", "settings.model")))
    page = _settings()
    assert page._nav_buttons[KEY].isHidden()                # noqa: SLF001
    assert page.apply_params({"focus": KEY}) == "这个岗位用不了「出单格式」。"
    as_user(Identity("r", "pro", "cloud", "jxqc", caps=(), limits=(limits.RULES_HIDDEN,)))
    page.on_identity_changed()
    assert page.apply_params({"focus": KEY}) == "这个账号看不到 AI 规则。"
    as_user(Identity("s", "pro", "cloud", "jxqc", caps=(), role="试岗",
                     features=("orders.*", "settings.doc_templates")))
    page.on_identity_changed()
    assert not page._nav_buttons[KEY].isHidden()            # noqa: SLF001


def test_format_page_other_product_offers_save_as_company_format(tmp_path, monkeypatch):
    from activity.format_activity import FormatActivity

    page = FormatActivity()
    page._exec_dialogs = False                              # noqa: SLF001
    blank = _blank_file(tmp_path, "空白.xlsx")
    went = []
    page.go = lambda key, params=None: went.append((key, dict(params or {}))) or "已打开设置页的「出单格式」。"
    assert page.save_blank_as_format({"blank": str(blank)}).startswith("已打开")
    assert went == [("settings", {"focus": KEY, "new_from": str(blank)})]
    assert page.save_blank_as_format({"blank": str(tmp_path / "不在.xlsx")}) == tx.NO_BLANK

    settings = _settings()
    called = []
    monkeypatch.setattr(settings._doc_templates, "new_format", lambda p: called.append(p))   # noqa: SLF001
    settings.apply_params({"focus": KEY, "new_from": str(blank)})
    QApplication.processEvents()
    assert called == [str(blank)]                            # 排到下一轮才开标记窗


def test_the_group_carries_no_hints(tmp_path):
    from tests.test_no_hints_ui import page_status_offenders, runtime_offenders

    page, panel = _open()
    page.resize(1200, 760)
    page.show()
    _app.processEvents()
    assert runtime_offenders(page, "出单格式") == [] and page_status_offenders(page, "出单格式") == []
    page.close()
