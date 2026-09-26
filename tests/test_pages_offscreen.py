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


def test_mask_key_never_leaks() -> None:
    """key 必须打码，绝不明文显示（这三条原样保留，是安全护栏）。"""
    from activity.settings_activity import _mask_key

    assert _mask_key("") == "未配置"
    assert _mask_key("TODO(plant)") == "未配置"
    masked = _mask_key("sk-1234567890abcd")
    assert "sk-1" in masked and "••••" in masked and "1234567890" not in masked


def test_settings_page_only_has_adjustable_groups() -> None:
    """用户反馈第 11 条：设置页只放能调的东西，五组齐全且可切换。"""
    from activity.settings_activity import _SECTIONS, SettingsActivity

    # sources（链接本机 / 共享盘目录让系统扫）2026-09-15 整组摘掉：用户「所有链接本地盘的接口全都弃用」
    assert [k for k, _ in _SECTIONS] == [
        "appearance", "account", "model", "cad", "advanced"]   # cad：2026-09-08 通道设置

    page = SettingsActivity()
    page.refresh()
    for key, _label in _SECTIONS:
        page.show_section(key)
        assert page._stack.currentWidget() is page._pages_by_key[key]  # noqa: SLF001
        assert page._nav_buttons[key].isChecked()                      # noqa: SLF001


def test_settings_appearance_controls_exist() -> None:
    """外观三项（主题/字号/字体）都在，且从配置回填。"""
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    assert page._theme_box.count() == 2                # noqa: SLF001 - 深色/浅色
    assert page._scale_box.count() >= 3                # noqa: SLF001
    assert page._font_box.count() >= 2                 # noqa: SLF001
    assert page._theme_box.currentData() in ("dark", "light")   # noqa: SLF001


def test_settings_apply_params_locates_group() -> None:
    """AI 与提示条可以直接跳到某一组（如「去设置页链接文件夹」）。"""
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    said = page.apply_params({"focus": "account"})
    assert "账号" in said
    assert page._stack.currentWidget() is page._pages_by_key["account"]  # noqa: SLF001
    # 「数据源」那组 2026-09-15 摘掉了：跳过去要如实说没有这组
    assert "没有" in page.apply_params({"focus": "sources"})

    said = page.apply_params({"focus": "根本没有这组"})
    assert "没有" in said and "外观" in said            # 如实说，并列出有哪些


def test_about_page_keeps_data_policy_visible() -> None:
    """从设置页挪过来的数据口径声明必须在关于页一直看得见（公司留档惯例）。"""
    from PySide6.QtWidgets import QLabel

    from activity.about_activity import AboutActivity

    page = AboutActivity()
    page.refresh()
    texts = " ".join(
        w.text() for w in page.findChildren(QLabel) if w.text())
    assert "2026-08-26" in texts and "拍板授权" in texts
    assert "dashscope" in texts and "DeepSeek" in texts
    assert "不入库" in texts and "不进安装包" in texts
    # 视觉识别与价格口径也要在
    assert "人工逐项核对" in texts
    assert "不含单价" in texts
    # CAD 通道状态从设置页挪过来了
    assert "ODA" in texts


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


def test_settings_has_no_sources_panel_any_more() -> None:
    """「数据源」组（链接本机 / 共享盘目录、立即扫描）2026-09-15 整组摘掉——
    用户「所有链接本地盘的接口全都弃用」。表与 bll/sources/store.py 留着（共库不能 DROP），
    只是界面上没有入口。
    """
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    for name in ("_refresh_sources", "_source_list", "_add_source", "_scan_selected",
                 "_toggle_selected", "_unlink_selected", "_build_sources"):
        assert not hasattr(page, name), f"数据源那一组的 {name} 又长回来了"


def test_settings_never_offers_to_edit_keys() -> None:
    """安全护栏：界面里不许出现能编辑 API key 的输入框。"""
    from PySide6.QtWidgets import QLineEdit

    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page.refresh()
    for edit in page.findChildren(QLineEdit):
        hint = (edit.placeholderText() or "") + (edit.toolTip() or "")
        assert "key" not in hint.lower() and "密钥" not in hint


# ---------------------------------------------------------------- 2026-09-25 P10：常驻的备注全砍

def test_kb_hint_starts_empty_and_only_reports_emptiness_after_refresh(monkeypatch, tmp_path) -> None:
    """「记录库为空」是 refresh() 查完库之后的**结果**，不是开页就摆着的一句说明。"""
    from activity.kb_activity import KbActivity

    _use_temp_db(monkeypatch, tmp_path, "kb_hint.db")
    page = KbActivity()
    assert page._hint.text() == ""  # noqa: SLF001
    page.refresh()
    assert "记录库为空" in page._hint.text()  # noqa: SLF001


def test_deliver_and_orders_start_with_empty_hints_and_a_table_tooltip(monkeypatch, tmp_path) -> None:
    """交付页的「导出历史（登记在文件档案里的交付产物）」只剩「导出历史」，括号里那半句与
    「双击一条记录直接打开」进表的 tooltip；资源页那两句「尚未加载…」开页不再摆着。"""
    from PySide6.QtWidgets import QLabel

    from activity.deliver_activity import DeliverActivity
    from activity.orders_activity import OrdersActivity

    _use_temp_db(monkeypatch, tmp_path, "hints.db")
    deliver = DeliverActivity()
    texts = [w.text() for w in deliver.findChildren(QLabel)]
    assert "导出历史" in texts
    assert not any("登记在文件档案里" in t or "双击一条记录" in t for t in texts), texts
    assert "登记在文件档案里" in deliver._table.toolTip()      # noqa: SLF001
    assert "双击一条记录" in deliver._table.toolTip()          # noqa: SLF001
    assert deliver._hint.text() == ""                          # noqa: SLF001

    orders = OrdersActivity()
    texts = [w.text() for w in orders.findChildren(QLabel)]
    assert not any("尚未加载" in t for t in texts), texts
