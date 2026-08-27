"""记录库页 / 设置页 / 词典页的离屏读写闭环测试（零联网）。

页面直连 config 指向的库，故用 monkeypatch 把 db.connect 定向到临时库，
避免污染开发机的真实数据盘。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _use_temp_db(monkeypatch, tmp_path, name: str) -> str:
    """把 bll.store.db.connect 定向到临时库（页面内是 from bll.store import db 后调用）。"""
    from bll.store import db as db_mod

    db_path = str(tmp_path / name)
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    return db_path


def test_kb_page_crud(monkeypatch, tmp_path) -> None:
    from activity.kb_activity import KbActivity

    _use_temp_db(monkeypatch, tmp_path, "kb_ui.db")
    page = KbActivity()
    page.refresh()
    assert page._rows == []  # noqa: SLF001
    assert "记录库为空" in page._hint.text()  # noqa: SLF001

    # 新建
    page._title.setText("客户带料单怎么开")  # noqa: SLF001
    page._body.setPlainText("玻璃由客户提供时，工艺流程去掉切割，备注写明来料范围。")  # noqa: SLF001
    idx = page._kind.findData("note")  # noqa: SLF001
    page._kind.setCurrentIndex(idx)  # noqa: SLF001
    page._save()  # noqa: SLF001
    assert len(page._rows) == 1  # noqa: SLF001
    assert page._rows[0]["title"] == "客户带料单怎么开"  # noqa: SLF001
    assert page._editing_id is None  # 保存后回到新建态  # noqa: SLF001

    # 选中 → 编辑 → 保存（不新增行）
    page._table.selectRow(0)  # noqa: SLF001
    assert page._editing_id == page._rows[0]["id"]  # noqa: SLF001
    page._body.setPlainText("改后的正文")  # noqa: SLF001
    page._save()  # noqa: SLF001
    assert len(page._rows) == 1  # noqa: SLF001
    assert page._rows[0]["body"] == "改后的正文"  # noqa: SLF001

    # 检索：命中与不命中
    page._search.setText("带料")  # noqa: SLF001
    page.refresh()
    assert len(page._rows) == 1  # noqa: SLF001
    page._search.setText("不存在的词")  # noqa: SLF001
    page.refresh()
    assert page._rows == []  # noqa: SLF001


def test_kb_page_requires_both_fields(monkeypatch, tmp_path) -> None:
    from activity.kb_activity import KbActivity

    _use_temp_db(monkeypatch, tmp_path, "kb_ui2.db")
    page = KbActivity()
    page.refresh()
    page._title.setText("只有标题")  # noqa: SLF001
    page._save()  # noqa: SLF001
    assert "都要填" in page._hint.text()  # noqa: SLF001
    assert page._rows == []  # noqa: SLF001


def test_settings_page_reads_config() -> None:
    """设置页读配置并渲染；key 必须打码，绝不明文显示。"""
    from activity.settings_activity import SettingsActivity, _mask_key

    assert _mask_key("") == "未配置"
    assert _mask_key("TODO(plant)") == "未配置"
    masked = _mask_key("sk-1234567890abcd")
    assert "sk-1" in masked and "••••" in masked and "1234567890" not in masked

    page = SettingsActivity()
    page.refresh()
    # 四个面板都已填充（每个面板至少 3 行 × 2 列）
    for key in ("account", "data", "llm", "dwg"):
        assert page._panels[key].count() >= 6, key  # noqa: SLF001
    # 演示模式或真实模式都要如实标出，不能空着
    assert page._hint.text()  # noqa: SLF001


def test_settings_account_panel_states() -> None:
    """账号面板：单机模式如实标「全功能可用」；启用鉴权未登录时价格标不可看。"""
    from activity.settings_activity import SettingsActivity

    rows = dict(SettingsActivity._account_rows())  # noqa: SLF001
    # 开发机缺省是单机模式（config/auth.yaml 不存在 → 走 example 的 enabled:false）
    assert "单机模式" in rows["运行模式"] or "未登录" in rows["运行模式"]
    # 下车间口径必须始终写明，与账号权限无关
    assert "不含价格" in rows["下车间视图"]
    assert "与账号权限无关" in rows["下车间视图"]


def test_dict_page_normalize_dict_crud(monkeypatch, tmp_path) -> None:
    from activity.dict_activity import DictActivity

    _use_temp_db(monkeypatch, tmp_path, "dict_ui.db")
    page = DictActivity()
    page.refresh_dict()
    assert page._d_rows == []  # noqa: SLF001

    page._d_variant.setText("歇甲城")  # noqa: SLF001
    page._d_standard.setText("昌平区北七家镇歇甲庄村(A地块)")  # noqa: SLF001
    page._add_dict_entry()  # noqa: SLF001
    assert len(page._d_rows) == 1  # noqa: SLF001
    assert page._d_rows[0]["variant"] == "歇甲城"  # noqa: SLF001
    # 变体或标准名缺一不可
    page._d_variant.setText("只有变体")  # noqa: SLF001
    page._add_dict_entry()  # noqa: SLF001
    assert len(page._d_rows) == 1  # noqa: SLF001


def test_dict_page_remarks_tab_lists_templates(monkeypatch, tmp_path) -> None:
    from activity.dict_activity import DictActivity
    from bll.store import db as db_mod

    db_path = _use_temp_db(monkeypatch, tmp_path, "dict_remarks.db")
    conn = db_mod.connect()
    conn.execute(
        "INSERT INTO remark_templates(process, text, slots_json, status, seen_count, source_ref)"
        " VALUES('磨边','精磨四边；','{\"磨法\": \"精磨四边\"}','seed',210,'JX260801001.1')")
    conn.execute(
        "INSERT INTO remark_templates(process, text, slots_json, status, seen_count, source_ref)"
        " VALUES('中空','折弯铝条，黑色结构胶；','{}','pending',1,'')")
    conn.commit()
    conn.close()

    page = DictActivity()
    page.refresh_remarks()
    assert len(page._r_rows) == 2  # noqa: SLF001
    # 待确认排在前（refresh 的排序口径）
    assert page._r_rows[0]["status"] == "pending"  # noqa: SLF001

    # 选中带槽位的那条，槽位摘要应渲染出来
    seed_row = next(i for i, r in enumerate(page._r_rows) if r["status"] == "seed")
    page._r_table.selectRow(seed_row)  # noqa: SLF001
    assert "磨法" in page._r_slots.text()  # noqa: SLF001

    # 确认待确认条目 → 状态转正
    pending_row = next(i for i, r in enumerate(page._r_rows) if r["status"] == "pending")
    page._r_table.selectRow(pending_row)  # noqa: SLF001
    page._confirm_selected()  # noqa: SLF001
    assert all(r["status"] == "confirmed" or r["status"] == "seed" for r in page._r_rows)  # noqa: SLF001
