"""云数据库的可见性：连的是哪个库要问得出来，连不上要说人话（2026-09-11）。

事故复盘
--------
用户报「内置 AI 无法查看云数据库」。真因不在 AI，在配置层的**静默降级**：
`config/app.yaml` 的 `data_root` 还指着搬走之前的 D 盘路径，那个目录已经不存在，
于是 `<data_root>/config/db.yaml` 找不到 → `load_db_config` 的 auto 判成 sqlite →
`connect()` 把那个不存在的目录 `mkdir` 出来、开了个空库。界面和 AI 都只看得到空库，
**全程没有一句话说过「这不是公司云库」**，AI 只能照着空库如实回答「库里没有」，
看起来就像它读不了云数据库。

所以这里锁三条：
一、`connection_status` 必须把「不是云库」和**为什么**说清楚，data_root 不存在要点名；
二、AI 手里得有 `db_status` 能自查，且它是只读工具（不必弹确认卡片）；
三、连不上库时，中文原因不许被兜底文案盖掉——工具层回灌给模型，轮次层交给界面。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.chat_service as cs
from bll.ai.llm_client import ToolCall
from bll.ai.tools import TOOLS
from bll.store import db
from bll.store.dbapi import DbUnavailable


# ---------------------------------------------------------------- 现在连的是哪个库

def test_status_says_plainly_that_sqlite_is_not_the_cloud() -> None:
    st = db.connection_status()          # conftest 把引擎钉成 sqlite
    assert st["engine"] == "sqlite" and st["cloud"] is False
    assert "不是公司云数据库" in st["reason"]


def test_status_names_a_missing_data_root(monkeypatch) -> None:
    """当天那口锅：data_root 指着一个不存在的目录。必须点名，别让人再查一遍。"""
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "_data_root", lambda: Path("D:/根本没有这个目录/数据盘"))
    st = db.connection_status()
    assert st["data_root_exists"] is False
    assert "数据根目录" in st["reason"] and "data_root" in st["reason"]


def test_status_prefers_the_live_connection(tmp_path) -> None:
    """传了活连接就以它为准（配置改过但还没重连时，不许照配置说错）。"""
    conn = db.connect(str(tmp_path / "x.db"))
    try:
        assert db.connection_status(conn)["cloud"] is False
    finally:
        conn.close()


# ---------------------------------------------------------------- AI 自查工具

def test_db_status_tool_is_readonly_and_needs_no_confirmation() -> None:
    spec = TOOLS["db_status"]
    assert spec.readonly is True and spec.surface == "data"
    assert not spec.requires_mode, "自查连的哪个库是人人都该能问的"


def test_db_status_tool_reports_engine_and_cloud_tables(tmp_path) -> None:
    conn = db.connect(str(tmp_path / "y.db"))
    try:
        said = TOOLS["db_status"].handler(conn, {})
    finally:
        conn.close()
    assert "本机 SQLite" in said
    assert "不是公司云数据库" in said
    # 原先这里还要求它报若依那几张表读不读得到（`tb_hrmcrm_customer`）。2026-10-14 用户「若依相关的都可以删了」：
    # 程序里读若依表的代码删了，这条断言跟着去掉；`bll/ai/tools._db_status` 那段试读归主会话删
    # （删之前它照旧如实说「读不到」，删之后不再提若依——两种这条用例都不拦）。
    assert "tb_hrmcrm_customer 读得到" not in said


def test_db_status_counts_erpf_tables(tmp_path) -> None:
    path = str(tmp_path / "z.db")
    conn = db.connect(path)
    conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260001001','测试客户')")
    conn.commit()
    try:
        said = TOOLS["db_status"].handler(conn, {})
    finally:
        conn.close()
    assert "订单 1" in said


# ---------------------------------------------------------------- 连不上就说连不上

def test_tool_layer_hands_the_chinese_reason_back_to_the_model(tmp_path, monkeypatch) -> None:
    """工具连不上库：把中文原因回灌给模型，并明令它别改口成「库里没有」。

    原先 `_exec_tool` 把 `self._connect()` 开在 try 外面，这个异常会穿透整个工具循环、
    把一轮对话整个打断，用户只看到「对话处理出错了」。
    """
    svc = cs.ChatService(db_path=str(tmp_path / "a.db"))
    db.connect(str(tmp_path / "a.db")).close()
    state = cs.TurnState(session_id=1, messages=[])
    monkeypatch.setattr(svc, "_connect",
                        lambda: (_ for _ in ()).throw(DbUnavailable("连不上公司数据库（主机 rm-xxx），请检查网络后重试。")))

    said = svc._exec_tool(ToolCall("c1", "db_stats", "{}"), lambda k, p: None, state)  # noqa: SLF001
    assert "连不上公司数据库" in said
    assert "不要拿「库里没有」当答案" in said


def test_turn_level_error_keeps_the_real_reason(tmp_path, monkeypatch) -> None:
    """一轮开头就连不上：界面收到的是真原因，不是「对话处理出错了」。"""
    svc = cs.ChatService(db_path=str(tmp_path / "b.db"))
    monkeypatch.setattr(svc, "_connect",
                        lambda: (_ for _ in ()).throw(DbUnavailable("连不上公司数据库（主机 rm-xxx），请检查网络后重试。")))

    seen: list = []
    assert svc.run_turn(1, "查一下订单", lambda k, p: seen.append((k, p))) is None
    kinds = [k for k, _ in seen]
    assert kinds == ["error"]
    assert "连不上公司数据库" in seen[0][1]


def test_worker_does_not_swallow_db_unavailable() -> None:
    """工作线程的兜底 except 前面必须先接住 DbUnavailable（否则又被盖回「对话处理出错了」）。"""
    text = (ROOT / "bll" / "ai" / "stream.py").read_text(encoding="utf-8")
    assert "except DbUnavailable" in text
    assert text.index("except DbUnavailable") < text.index("对话处理出错了")


# ---------------------------------------------------------------- 提示词那一条

def test_prompt_tells_the_model_to_check_before_saying_nothing() -> None:
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    assert "db_status" in text
    assert "先确认自己连的是哪个库" in text
