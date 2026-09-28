"""转换规则跟着人走 + 导出导入（2026-09-20 用户：「把转换规则绑定用户，每个用户都有
自己的规则，且此规则可以导出给别的用户……所以只是本地保存规则不可取」）。

这份盯的是三条承重口径，别删：
- **一人一行**：换个账号读不到别人的；同一个人再存是更新不是新增；
- **`doc_rules` 不进 `verify_schema` 的必需名单**：共库上 `erpf_app` 没有建表权，
  加进去就是「管理员执行 DDL 之前谁都连不上库」；
- **表还没建时如实说、退回只存本机**，不假装同步过。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402


def _conn(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    path = str(tmp_path / "rules.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return real(path)


# ---------------------------------------------------------------- 一人一份

def test_each_account_gets_its_own_rules(tmp_path, monkeypatch) -> None:
    from bll.formats.rules_store import Owner, fetch, push

    conn = _conn(tmp_path, monkeypatch)
    try:
        push(conn, "## common\n一、张三的规矩\n", owner=Owner(username="zhangsan"))
        push(conn, "## common\n一、李四的规矩\n", owner=Owner(username="lisi"))
        assert "张三" in fetch(conn, Owner(username="zhangsan"))[0]
        assert "李四" in fetch(conn, Owner(username="lisi"))[0]
        # 没存过的人读到的是空，**不是别人那一份**
        assert fetch(conn, Owner(username="wangwu"))[0] == ""
    finally:
        conn.close()


def test_saving_again_updates_the_same_row(tmp_path, monkeypatch) -> None:
    """再存一次是**更新**不是新增——不然一个人存十次，下次读到的是哪一份就看运气。"""
    from bll.formats.rules_store import Owner, fetch, push

    conn = _conn(tmp_path, monkeypatch)
    who = Owner(username="zhangsan")
    try:
        for i in range(3):
            push(conn, f"## common\n一、第 {i} 版\n", owner=who)
        assert conn.execute("SELECT COUNT(*) FROM doc_rules").fetchone()[0] == 1
        assert "第 2 版" in fetch(conn, who)[0]
    finally:
        conn.close()


def test_pulling_brings_the_cloud_copy_to_this_machine(tmp_path, monkeypatch) -> None:
    """换台机器登同一个账号，规则跟过去 = 拉下来写进本机工作副本。"""
    from bll.config import load_prompt_text
    from bll.formats.rules_store import RULES_NAME, Owner, pull, push

    conn = _conn(tmp_path, monkeypatch)
    who = Owner(username="zhangsan")
    # 本机工作副本指到临时目录，别写进真数据盘
    monkeypatch.setattr("bll.config.user_config_dir", lambda: tmp_path / "cfg")
    try:
        push(conn, "## common\n一、云端那一份\n", owner=who)
        got = pull(conn, owner=who)
        assert got.ok and got.changed, got.said
        assert "云端那一份" in load_prompt_text(RULES_NAME)[0]
        # 再拉一次：已经一致，不该报「取回」
        again = pull(conn, owner=who)
        assert again.ok and not again.changed
        assert "一致" in again.said
    finally:
        conn.close()


def test_pulling_nothing_leaves_the_local_copy_alone(tmp_path, monkeypatch) -> None:
    """云端没有（第一次用）就**保持本机不动**，别反过来拿本机那份去覆盖云端
    ——那会在「换机器登录、本机还是出厂那份」时把人攒的规矩冲掉。"""
    from bll.formats.rules_store import Owner, pull

    conn = _conn(tmp_path, monkeypatch)
    try:
        got = pull(conn, owner=Owner(username="nobody"))
        assert got.ok and not got.changed
        assert "还没有你的规则" in got.said
    finally:
        conn.close()


# ---------------------------------------------------------------- 表还没建 / 连不上

def test_a_missing_table_degrades_to_local_and_says_the_exact_fix(tmp_path, monkeypatch) -> None:
    """**共库上 `erpf_app` 没有建表权**，所以这条路必须兜得住「表还没建」：
    如实说、退回只存本机、并给出管理员要执行的那一条。"""
    from bll.formats.rules_store import Owner, fetch, push

    conn = _conn(tmp_path, monkeypatch)
    try:
        conn.execute("DROP TABLE doc_rules")
        conn.commit()
        _body, _when, why = fetch(conn, Owner(username="zhangsan"))
        # 指路指的是**现场机器上真有的那份文档**，不是只在开发机上的脚本
        # （2026-09-23 放行前审：两份 iss 的 [Files] 只装 tools/first_run_setup.py，
        # 内勤照着 db_migrate_to_mysql.py 去工厂机器上找，找不到）
        assert "erpf_doc_rules" in why and "装机与部署" in why
        assert "db_migrate_to_mysql" not in why
        got = push(conn, "x", owner=Owner(username="zhangsan"))
        assert not got.ok
        assert "这台机器" in got.said and "erpf_doc_rules" in got.said
    finally:
        conn.close()


def test_no_database_is_not_an_error_just_local_only(tmp_path) -> None:
    """连不上库（没登录 / 网断 / 单机没配）**不是错误**——规则本来就有本机那一份可用。"""
    from bll.formats.rules_store import Owner, pull, push

    assert not pull(None, owner=Owner(username="zhangsan")).ok
    got = push(None, "x", owner=Owner(username="zhangsan"))
    assert not got.ok and "这台机器" in got.said


def test_the_rules_table_is_not_required_to_connect() -> None:
    """**这条是承重的**：`doc_rules` 进了 `verify_schema` 的必需名单，
    就等于「管理员执行 DDL 之前所有客户端都连不上公司库」——代价与
    CLAUDE.md 记的「往 `_ADDED_COLUMNS` 加列」那个坑一模一样。
    没有这张表只该少一个功能，不能变成谁都连不上库。
    """
    from bll.store import db

    assert "doc_rules" in db._OPTIONAL_TABLES          # noqa: SLF001
    assert "doc_rules" not in db._TABLES               # noqa: SLF001
    # 但建表语句与授权都要给到管理员，不然「表在那儿而应用读不到」比没建还难查
    names = [n for n, _ddl in db.mysql_schema()["tables"]]
    assert "doc_rules" in names


def test_the_admin_gets_both_the_ddl_and_the_grant() -> None:
    """实测 `erpf_app` 的授权是**逐表**的：只建表不授权 = 表在那儿而应用读不到，
    症状与「没建」一模一样却更难查。所以两条都要印出来。"""
    import io
    from contextlib import redirect_stdout

    from tools.db_migrate_to_mysql import print_ddl, print_grants

    out = io.StringIO()
    with redirect_stdout(out):
        print_ddl("erpf_")
    assert "erpf_doc_rules" in out.getvalue()
    out = io.StringIO()
    with redirect_stdout(out):
        print_grants("erpf_app", "%", "jxqchrm2026", "erpf_")
    said = out.getvalue()
    assert "erpf_doc_rules" in said and "GRANT SELECT, INSERT, UPDATE, DELETE" in said


# ---------------------------------------------------------------- 导出 / 导入

def test_export_keeps_the_body_verbatim_and_round_trips() -> None:
    """导出文件 = 一行来历注释 + **规则原文逐字**。别人直接当 md 打开也读得懂。"""
    from bll.formats.rules_store import Owner, export_text, parse_export

    text = "## common\n一、第一条\n\n## contract\n一、合同那条\n"
    raw = export_text(text, owner=Owner(username="zhangsan"))
    assert raw.startswith("<!-- erpf-rules ")
    body, meta = parse_export(raw)
    assert body == text, "正文一个字都不许动"
    assert meta["from"] == "zhangsan" and meta["name"] == "prompt_doc_format.md"


def test_importing_a_plain_markdown_file_is_accepted(tmp_path) -> None:
    """别人可能直接给一份 md（没有来历那一行）——**照收**，只是说清没写来历。"""
    from bll.formats.rules_store import import_from

    p = tmp_path / "别人的规矩.md"
    p.write_text("## common\n一、别人的规矩\n", encoding="utf-8")
    body, said = import_from(p)
    assert "别人的规矩" in body
    assert "没写来历" in said and "还没保存" in said


def test_importing_reports_an_empty_or_unreadable_file(tmp_path) -> None:
    from bll.formats.rules_store import import_from

    empty = tmp_path / "空的.md"
    empty.write_text("   \n", encoding="utf-8")
    body, said = import_from(empty)
    assert body == "" and "一个字都没有" in said

    body, said = import_from(tmp_path / "根本不存在.md")
    assert body == "" and "打不开" in said


def test_an_exported_file_can_be_imported_back(tmp_path) -> None:
    """整条链走一遍：导出 → 别人导入 → 拿到的是同一份规矩。"""
    from bll.formats.rules_store import EXPORT_SUFFIX, Owner, export_to, import_from

    text = "## common\n一、给同事的规矩\n"
    out = export_to(tmp_path / ("张三的转换规则" + EXPORT_SUFFIX), text,
                    owner=Owner(username="zhangsan"))
    body, said = import_from(out)
    assert body == text
    assert "zhangsan" in said


# ---------------------------------------------------------------- 窗上的那几句话

@pytest.mark.parametrize("owner_kw, want", [
    ({"username": "zhangsan"}, "存在本机与公司库"),
    ({"standalone": True}, "只存在本机"),
    ({"why_not": "令牌过期了"}, "只存在本机"),
])
def test_the_dialog_says_whose_rules_these_are(owner_kw, want, monkeypatch) -> None:
    """**别让人以为改的是全厂共用的那一份**；不跟着走的时候要说清为什么。"""
    from PySide6.QtWidgets import QApplication

    import bll.formats.rules_store as store
    from ui.widgets.rules_dialog import RulesDialog

    _app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(store, "current_owner", lambda: store.Owner(**owner_kw))
    # 打开窗时会去拉一次；这里不连库，走「连不上就用本机那份」那条
    monkeypatch.setattr(RulesDialog, "_with_conn", lambda self, fn: fn(None))
    dlg = RulesDialog()
    assert want in dlg._owner_line()                  # noqa: SLF001


class _BrokenConn:
    """一碰就抛的连接：`fetch` 那一句 SELECT 撞上什么错，由构造时给的那句话决定。"""

    def __init__(self, err: str) -> None:
        self._err = err

    def execute(self, *_a, **_k):
        raise RuntimeError(self._err)


def _open_dialog(monkeypatch, owner_kw: dict, conn=None):
    from PySide6.QtWidgets import QApplication

    import bll.formats.rules_store as store
    from ui.widgets.rules_dialog import RulesDialog

    _app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(store, "current_owner", lambda: store.Owner(**owner_kw))
    monkeypatch.setattr(RulesDialog, "_with_conn", lambda self, fn: fn(conn))
    return RulesDialog()


def test_the_missing_table_is_said_once_and_without_a_next_step(monkeypatch) -> None:
    """表还没建（共库上至今如此）：窗一打开那一行只说一遍事实，不接「请管理员照…」（2026-09-28 复核）。

    原先拉取那句话原样接在后面：「……公司库上那张表还没建好，暂时只存在这台机器上。　公司库里还没有
    存规则的那张表（erpf_doc_rules），所以规则现在只存在这台机器上。请管理员照《装机与部署》……」
    ——同一件事说两遍，人什么都没点，窗上就挂着一句给管理员的指路。
    """
    dlg = _open_dialog(monkeypatch, {"username": "zhangsan"},
                       _BrokenConn("no such table: doc_rules"))
    line = dlg._where.text()                                              # noqa: SLF001
    assert "还没建好" in line, line
    assert line.count("只存在这台机器上") == 1, line
    assert "请管理员" not in line and "装机与部署" not in line, line


def test_a_failed_pull_keeps_the_fact_and_drops_the_retry_tail(monkeypatch) -> None:
    dlg = _open_dialog(monkeypatch, {"username": "zhangsan"}, _BrokenConn("连接被重置"))
    line = dlg._where.text()                                              # noqa: SLF001
    assert "从公司库读规则没成，这一次只看本机那一份。" in line, line
    assert "稍后再" not in line and "试试" not in line, line


def test_the_standalone_line_does_not_repeat_itself(monkeypatch) -> None:
    """名字里已经写着「没有登录公司账号」，后面不再说一遍。"""
    dlg = _open_dialog(monkeypatch, {"standalone": True})
    line = dlg._owner_line()                                              # noqa: SLF001
    assert line.count("没有登录公司账号") == 1 and "只存在本机" in line, line


def test_only_the_facts_of_the_store_messages_reach_the_window() -> None:
    """`rules_store` 那边的话带着「下一步怎么做」的尾巴（那份文件不归这扇窗改），
    窗上只摆事实那几截；**留下来的字一个都不改**。"""
    from ui.widgets.rules_dialog import _facts_only

    cases = {
        "公司库里还没有你的规则，先用本机这一份；在这儿改完保存就会存上去。":
            "公司库里还没有你的规则，先用本机这一份。",
        "从公司库读规则没成，这一次只看本机那一份；稍后再点「与公司库同步」试试。":
            "从公司库读规则没成，这一次只看本机那一份。",
        "已存在这台机器上，但没能存进公司库：那张表还没建（erpf_doc_rules）。"
        "换一台机器登录就看不到这次的改动。请管理员照《装机与部署》里「公司库上要建的可选表」"
        "那一节做（要建表并且授权，缺一不可）。":
            "已存在这台机器上，但没能存进公司库：那张表还没建（erpf_doc_rules）。"
            "换一台机器登录就看不到这次的改动。",
        "这台机器没有登录公司账号，公司库里没有「这个人」的那一份，同步不了。登录之后再点。":
            "这台机器没有登录公司账号，公司库里没有「这个人」的那一份，同步不了。",
        "公司库里那一份（存于 2026-09-28 10:00:00）与这台机器上的不一样，已按公司库那一份为准"
        "换进来并存到本机；本机原来那一份备份在 D:/x/a.bak。要是本机这份才是你要的，"
        "改回去按「保存」就会推上去。":
            "公司库里那一份（存于 2026-09-28 10:00:00）与这台机器上的不一样，已按公司库那一份为准"
            "换进来并存到本机；本机原来那一份备份在 D:/x/a.bak。",
        "已读入「a.md」（来自 b，2026-09-28）。还没保存——看一眼没问题再按保存。":
            "已读入「a.md」（来自 b，2026-09-28）。还没保存。",
        "已存到公司库「zhangsan」名下，换台机器登录也是这一份。":
            "已存到公司库「zhangsan」名下，换台机器登录也是这一份。",
    }
    for raw, want in cases.items():
        assert _facts_only(raw) == want, raw


def test_a_machine_with_no_account_never_touches_the_database(monkeypatch) -> None:
    """单机 / 没登录时**连都不连**。

    省掉的不是零点几秒：`db.connect` 的 connect_timeout 是 8 秒，配了云库而网不通的
    机器上，每开一次这个窗就是 8 秒的「点了没反应」——而云端本来就没有「这个人」那一份，
    那一次连接从一开始就没有意义。
    """
    from PySide6.QtWidgets import QApplication

    import bll.formats.rules_store as store
    from ui.widgets.rules_dialog import RulesDialog

    _app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(store, "current_owner", lambda: store.Owner(standalone=True))
    touched = []
    monkeypatch.setattr(RulesDialog, "_with_conn",
                        lambda self, fn: touched.append(1) or fn(None))
    RulesDialog()
    assert touched == [], "单机模式下不该去连库"


def test_the_table_name_is_prefixed_on_mysql() -> None:
    """**这条是读代码读出来的，SQLite 用例一个都抓不到。**

    `connect_mysql` 拿一张表名名单去决定「SQL 里这个名字要不要加 erpf_ 前缀」。
    `doc_rules` 漏在名单外的话，`SELECT … FROM doc_rules` 不会被翻成 `erpf_doc_rules`，
    于是 1146 报的是 `doc_rules` ——看着正好像「表还没建」，
    管理员照着建了 `erpf_doc_rules` 也**永远好不了**。
    """
    from bll.store import db
    from bll.store.dbapi import translate_sql

    tables = tuple({**db._TABLES, **db._OPTIONAL_TABLES})   # noqa: SLF001
    got = translate_sql("SELECT body FROM doc_rules WHERE owner = ?",
                        prefix="erpf_", tables=tables)
    assert "erpf_doc_rules" in got, got


def _denied_rules_conn(select_denied: bool = False):
    import pymysql.err

    class _Denied:
        def execute(self, sql, *_a, **_k):
            verb = sql.lstrip().split(None, 1)[0].upper()
            if verb == "SELECT" and not select_denied:
                class _Cur:
                    def fetchone(self):
                        return None
                return _Cur()
            raise pymysql.err.OperationalError(
                1142, f"{verb} command denied to user 'app'@'10.0.0.1' for table 'erpf_doc_rules'")

        def commit(self):
            pass

    return _Denied()


def test_a_denied_table_is_told_apart_and_never_claims_the_table_exists() -> None:
    """0.9.0 放行审：1142 是「没有这张表的权限」——MySQL 先查权限再开表，表不在也回 1142，
    所以既不许说「表建了」，也不许把类名印出来（铁律 6）。"""
    from bll.formats.rules_store import Owner, fetch, push

    got = push(_denied_rules_conn(), "x", owner=Owner(username="zhangsan"))
    assert not got.ok and "这台机器" in got.said and "权限" in got.said and "装机与部署" in got.said
    assert "OperationalError" not in got.said and "建了，" not in got.said
    _body, _when, why = fetch(_denied_rules_conn(select_denied=True), Owner(username="zhangsan"))
    assert "权限" in why and "本机那一份" in why and "OperationalError" not in why


def test_other_db_errors_never_show_the_class_name_or_markdown() -> None:
    from bll.formats.rules_store import Owner, fetch, push

    class _Lost:
        def execute(self, *_a, **_k):
            raise ConnectionResetError("连接被重置")

        def commit(self):
            pass

    _b, _w, why = fetch(_Lost(), Owner(username="zhangsan"))
    got = push(_Lost(), "x", owner=Owner(username="zhangsan"))
    for said in (why, got.said):
        assert "ConnectionResetError" not in said and "**" not in said and "日志" not in said


def test_the_missing_table_sentence_has_no_literal_markdown(tmp_path, monkeypatch) -> None:
    """规则窗那一行是纯文字（铁律 5）：原先 fetch 那句带着字面的 **并且**。"""
    from bll.formats.rules_store import Owner, fetch

    conn = _conn(tmp_path, monkeypatch)
    try:
        conn.execute("DROP TABLE doc_rules")
        conn.commit()
        _body, _when, why = fetch(conn, Owner(username="zhangsan"))
        assert "erpf_doc_rules" in why and "**" not in why
    finally:
        conn.close()
