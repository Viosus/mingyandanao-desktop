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


def test_mask_key_never_leaks() -> None:
    """key 必须打码，绝不明文显示（这三条原样保留，是安全护栏）。"""
    from bll.widgets.model_text import mask_key

    assert mask_key("") == "未配置"
    assert mask_key("TODO(plant)") == "未配置"
    masked = mask_key("sk-1234567890abcd")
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


def test_about_page_lists_facts_not_the_data_policy() -> None:
    """关于页只摆事实：版本、CAD 通道现状、库、文档。

    原先这里锁的是「数据口径声明必须一直看得见（公司留档惯例）」——2026-09-28 铁律 12 用户拍板
    「不管有没有用，全部都删掉」推翻了：那几句是口径说明、不是这台机器的状态。口径本身仍在
    CLAUDE.md「数据口径」与 config/llm.example.yaml 头部，这里只锁界面上不再摆。"""
    from PySide6.QtWidgets import QLabel

    from activity.about_activity import AboutActivity
    from bll.version import VERSION

    page = AboutActivity()
    page.refresh()
    texts = " ".join(
        w.text() for w in page.findChildren(QLabel) if w.text())
    for gone in ("数据口径", "拍板授权", "dashscope", "不进安装包", "人工逐项核对", "不含单价",
                 "钢化玻璃厂运营部门"):
        assert gone not in texts, f"关于页还摆着说明「{gone}」"
    # 事实都在：版本、CAD 通道状态、库
    assert VERSION in texts
    assert "ODA" in texts
    assert "数据库" in texts


def test_settings_account_panel_states() -> None:
    """账号面板：单机模式如实标「全功能可用」；启用鉴权未登录时价格标不可看。

    原先还锁着一行「下车间视图：提料分单等下车间单据一律不含价格……」——那是口径说明，不是这个账号
    的状态，2026-09-28 铁律 12 删了（口径与代码闸门都没动，只是界面上不再摆这句）。"""
    from activity.settings_activity import SettingsActivity

    rows = dict(SettingsActivity._account_rows())  # noqa: SLF001
    # 开发机缺省是单机模式（config/auth.yaml 不存在 → 走 example 的 enabled:false）
    assert "单机模式" in rows["运行模式"] or "未登录" in rows["运行模式"]
    assert "单价与金额" in rows
    assert "下车间视图" not in rows


def test_dict_page_normalize_dict_crud(monkeypatch, tmp_path) -> None:
    from activity.dict_activity import DictActivity

    _use_temp_db(monkeypatch, tmp_path, "dict_ui.db")
    def own():
        # 2026-12-05 起这张表上还摆着随程序发的行业术语（没有编号、状态「随程序发」）；本厂的词条在前
        return [r for r in page._d_rows if r.get("source") == "company"]  # noqa: SLF001

    page = DictActivity()
    page.refresh_dict()
    assert own() == []
    assert page._d_rows and all(r["status"] == "shipped" and not r["id"] for r in page._d_rows)  # noqa: SLF001

    page._d_variant.setText("歇甲城")  # noqa: SLF001
    page._d_standard.setText("昌平区北七家镇歇甲庄村(A地块)")  # noqa: SLF001
    page._add_dict_entry()  # noqa: SLF001
    assert len(own()) == 1
    assert own()[0]["term"] == "歇甲城" and page._d_rows[0] is own()[0]  # noqa: SLF001
    # 变体或标准名缺一不可
    page._d_variant.setText("只有变体")  # noqa: SLF001
    page._add_dict_entry()  # noqa: SLF001
    assert len(own()) == 1
    # 哪家的写法：写进原词那一格（零 DDL），表上单列一格
    page._d_scope.setText("信义")  # noqa: SLF001
    page._d_variant.setText("Y0")  # noqa: SLF001
    page._d_standard.setText("优质浮法")  # noqa: SLF001
    page._add_dict_entry()  # noqa: SLF001
    scoped = [r for r in own() if r["scope"] == "信义"]
    assert len(scoped) == 1 and scoped[0]["term"] == "Y0"
    col = [page._d_table.horizontalHeaderItem(c).text() for c in range(page._d_table.columnCount())]  # noqa: SLF001
    assert col == ["编号", "类型", "哪家的写法", "变体", "标准名", "状态"]
    # 选中的全是随程序发的：删不了，说一句
    page._d_table.clearSelection()  # noqa: SLF001
    page._d_table.selectRow(len(own()))  # noqa: SLF001
    page._delete_dict_selected()  # noqa: SLF001
    assert page._d_hint.text() == "选中的是随程序发的词条，没有改。"  # noqa: SLF001
    assert len(own()) == 2


def test_settings_has_no_sources_panel_any_more() -> None:
    """「数据源」组（链接本机 / 共享盘目录、立即扫描）2026-09-15 整组摘掉——
    用户「所有链接本地盘的接口全都弃用」。data_sources 表 2026-10-05 退役（程序不读不建不核对，表等用户自己删），
    界面上没有入口；
    bll/sources/store.py 里资料源那一半 2026-10-04 随 D6 删了，只剩客户档案那几个函数。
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

def test_deliver_and_orders_start_with_empty_hints_and_no_explanations(monkeypatch, tmp_path) -> None:
    """交付页的「导出历史（登记在文件档案里的交付产物）」只剩「导出历史」；括号里那半句与
    「双击一条记录直接打开」2026-09-25 挪进表的 tooltip，2026-09-28 铁律 12 连 tooltip 也删了。
    资源页那两句「尚未加载…」开页不再摆着。交付页空着只说事实，不再说「上面四枚按钮就是出口」。"""
    from PySide6.QtWidgets import QLabel, QPushButton

    from activity.deliver_activity import DeliverActivity
    from activity.orders_activity import OrdersActivity

    _use_temp_db(monkeypatch, tmp_path, "hints.db")
    deliver = DeliverActivity()
    texts = [w.text() for w in deliver.findChildren(QLabel)]
    assert "导出历史" in texts
    assert not any("登记在文件档案里" in t or "双击一条记录" in t for t in texts), texts
    assert deliver._table.toolTip() == ""                      # noqa: SLF001
    assert not any(b.toolTip() for b in deliver.findChildren(QPushButton))
    assert "看导出落点" not in [b.text() for b in deliver.findChildren(QPushButton)], \
        "只为指路的键（跳设置页「高级」）删掉了"
    assert deliver._hint.text() == ""                          # noqa: SLF001
    monkeypatch.setattr("bll.exports.export_root", lambda: tmp_path)
    deliver.refresh()
    assert deliver._hint.text() == "没有导出记录。"             # noqa: SLF001

    orders = OrdersActivity()
    texts = [w.text() for w in orders.findChildren(QLabel)]
    assert not any("尚未加载" in t for t in texts), texts


def test_knowledge_and_settings_pages_open_without_explanations(monkeypatch, tmp_path) -> None:
    """2026-09-28 铁律 12：记录库、词典四个页签、设置、Excel 编辑页开页时一句说明都不摆——
    提示行空着、占位只是字段名（不举例、不带标点）、图标键的悬停就是它的名字、带字的键不挂悬停。"""
    from PySide6.QtWidgets import QLabel, QLineEdit, QPlainTextEdit, QPushButton

    from activity.dict_activity import DictActivity
    from activity.excel_activity import ExcelActivity
    from activity.settings_activity import SettingsActivity
    from ui.widgets.line_icons import IconButton

    _use_temp_db(monkeypatch, tmp_path, "no_hints.db")
    # 记录库（常用功能，kb 页）2026-10-08 删了
    dct, st, xl = DictActivity(), SettingsActivity(), ExcelActivity()
    for hint in (dct._rules.hint, dct._pages.hint, dct._d_hint,   # noqa: SLF001
                 st._hint, st._provision_hint, xl._hint):  # noqa: SLF001
        assert hint.text() == "", hint.text()
    for page in (dct, st, xl):
        for edit in page.findChildren(QLineEdit) + page.findChildren(QPlainTextEdit):
            ph = edit.placeholderText()
            assert len(ph) <= 8 and not any(m in ph for m in "，。；：,.;:（）()…"), ph
        for btn in page.findChildren(QPushButton):
            if isinstance(btn, IconButton):
                assert btn.toolTip() == btn.accessibleName() and "：" not in btn.toolTip(), btn.toolTip()
            else:
                assert btn.toolTip() == "", (btn.text(), btn.toolTip())
        for lab in page.findChildren(QLabel):
            assert "点「" not in lab.text() and "请" not in lab.text(), lab.text()


# ---------------------------------------------------------------- 2026-09-28 复核：空着的那句事实不许过期

def test_deliver_names_an_export_the_way_the_resources_page_does(monkeypatch, tmp_path) -> None:
    """导出记录那一栏的文件名与资源页、AI 同一个取法（`bll.ai.tools.name_of`，2026-10-04 第五波合并）：
    原先只看 src_path，只有云端对象键的那一行名字一栏是空的。"""
    from activity.deliver_activity import DeliverActivity
    from bll.store import db as db_mod

    db_path = _use_temp_db(monkeypatch, tmp_path, "deliver_names.db")
    monkeypatch.setattr("bll.exports.export_root", lambda: tmp_path)
    conn = db_mod.connect(db_path)
    try:
        conn.execute("INSERT INTO files(sha256, src_path, oss_key, kind, doc_kind) VALUES(?,?,?,?,?)",
                     ("e1", "", "erpf/exports/2026/对账单.xlsx", "export_xlsx", "export"))
        conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES(?,?,?,?)",
                     ("e2", str(tmp_path / "提料分单.xlsx"), "export_xlsx", "export"))
        conn.commit()
    finally:
        conn.close()
    page = DeliverActivity()
    page.refresh()
    names = [page._table.item(i, 2).text() for i in range(page._table.rowCount())]   # noqa: SLF001
    assert names == ["提料分单.xlsx", "对账单.xlsx"], names


def test_deliver_empty_fact_goes_away_once_an_export_is_listed(monkeypatch, tmp_path) -> None:
    """「没有导出记录」只在真没有时挂着：有了一条导出记录，下一回刷新就收回（原先只写不收，
    表里一行、底下还写着「没有导出记录」）。开库失败那句在库好了之后同样收回；
    那一行上是动作的结果时不碰它（同报价页 `_NO_ORDERS`）。"""
    from activity.deliver_activity import _NO_EXPORTS, DeliverActivity
    from bll.store import db as db_mod
    from bll.store.dbapi import DbUnavailable

    db_path = _use_temp_db(monkeypatch, tmp_path, "deliver_stale.db")
    monkeypatch.setattr("bll.exports.export_root", lambda: tmp_path)
    page = DeliverActivity()
    page.refresh()
    assert page._table.rowCount() == 0 and page._hint.text() == _NO_EXPORTS     # noqa: SLF001

    conn = db_mod.connect(db_path)
    try:
        conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES(?,?,?,?)",
                     ("e1", str(tmp_path / "提料分单.xlsx"), "export_xlsx", "export"))
        conn.commit()
    finally:
        conn.close()
    page.refresh()
    assert page._table.rowCount() == 1 and page._hint.text() == ""              # noqa: SLF001

    reason = "这台机器还没登录过公司账号。"
    good = db_mod.connect
    state = {"down": True}

    def connect(p=None):
        if state["down"]:
            raise DbUnavailable(reason)
        return good(p)

    monkeypatch.setattr(db_mod, "connect", connect)
    page.refresh()
    assert reason in page._hint.text()                                           # noqa: SLF001
    state["down"] = False
    page.refresh()
    assert page._table.rowCount() == 1 and page._hint.text() == ""              # noqa: SLF001

    page._hint.setText("已导出生产任务单:x.xlsx")                                  # noqa: SLF001
    page.refresh()
    assert page._hint.text() == "已导出生产任务单:x.xlsx"                          # noqa: SLF001
