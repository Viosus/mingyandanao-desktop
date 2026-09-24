"""厂里的时间走北京时间（2026-09-11 用户：「走北京时间就行，但是我不会去动本机时间」）。

锁三件事：① `clock.now()` 与机器时区无关；② 业务代码不再直接用 `datetime.now()`；
③ SQL 里那个「现在」两个引擎上都是北京时间。
"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import clock  # noqa: E402


def test_now_is_beijing_no_matter_the_machine_timezone() -> None:
    """本机在哪个时区都返回北京时间——这台开发机就在美东（-04:00），差 12 小时。"""
    utc = datetime.now(timezone.utc)
    want = (utc + timedelta(hours=clock.FACTORY_OFFSET_HOURS)).replace(tzinfo=None)
    got = clock.now()
    assert abs((got - want).total_seconds()) < 5
    assert got.tzinfo is None, "存库与显示用的是朴素时间文本，别带 tzinfo"
    assert clock.today_str() == got.strftime("%Y-%m-%d")
    assert clock.now_str().startswith(clock.today_str())
    assert re.fullmatch(r"\d{8}_\d{6}", clock.stamp())


def test_offset_matches_the_shared_database() -> None:
    """口径是「跟共库对齐」：RDS 会话时区实查是 +08:00，所以这里也必须是 8。"""
    assert clock.FACTORY_OFFSET_HOURS == 8
    assert clock.SQL_NOW == "datetime('now', '+8 hours')"


def test_sql_now_becomes_mysql_now() -> None:
    """SQLite 侧靠 +8 小时（'now' 是 UTC），MySQL 侧整体翻成 NOW()（库端已是 +08:00）。"""
    from bll.store import dbapi

    out = dbapi.translate_sql(f"UPDATE orders SET updated_at = {clock.SQL_NOW} WHERE id = 1",
                              prefix="erpf_", tables=("orders",))
    assert "NOW()" in out and "datetime(" not in out
    # 老写法也得认：漏改或回滚一处不能让 datetime('now','localtime') 原样发给 MySQL
    old = dbapi.translate_sql("UPDATE orders SET updated_at = datetime('now','localtime')",
                              prefix="erpf_", tables=("orders",))
    assert "NOW()" in old and "datetime(" not in old


def test_sqlite_default_really_writes_beijing_time(tmp_path) -> None:
    """建库落地验一次：SQLite 的默认值算出来就是北京时间，不是本机时间。"""
    from bll.store import db

    conn = db.connect(str(tmp_path / "clock.db"))
    try:
        conn.execute("INSERT INTO orders(contract_no, customer) VALUES('CLK-1','甲')")
        conn.commit()
        got = str(conn.execute("SELECT created_at FROM orders WHERE contract_no='CLK-1'")
                  .fetchone()[0])
    finally:
        conn.close()
    delta = abs((datetime.strptime(got, "%Y-%m-%d %H:%M:%S") - clock.now()).total_seconds())
    assert delta < 120, f"库里写的是 {got}，厂里时间是 {clock.now_str()}"


#: 这些地方比的是**本机**时间（token 过期、凭据缓存 TTL、备份文件名），不该跟着走北京时间
_LOCAL_CLOCK_OK = ("bll/auth/",)


def test_business_code_does_not_read_the_machine_clock() -> None:
    """业务时间一律走 clock.*：直接 `datetime.now()` 会让不同时区的客户端写出不同的时间戳。"""
    pat = re.compile(r"\bdatetime\.now\(\)|\bdate\.today\(\)")
    offenders = []
    for folder in ("bll", "activity", "ui"):
        for p in (ROOT / folder).rglob("*.py"):
            rel = p.relative_to(ROOT).as_posix()
            if rel == "bll/clock.py" or rel.startswith(_LOCAL_CLOCK_OK):
                continue
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
                if line.lstrip().startswith("#") or line.lstrip().startswith("- "):
                    continue          # 注释与文件头留档里提到它是可以的
                if pat.search(line):
                    offenders.append(f"{rel}:{i}: {line.strip()}")
    assert not offenders, "业务时间要用 bll/clock.py：\n" + "\n".join(offenders)


def test_no_localtime_left_in_sql() -> None:
    """全仓不该再有 `datetime('now','localtime')`——它跟机器时区走，与共库对不上。"""
    pat = re.compile(r"datetime\(\s*'now'\s*,\s*'localtime'\s*\)")
    hits = []
    for folder in ("bll", "activity", "ui", "tools"):
        for p in (ROOT / folder).rglob("*.py"):
            rel = p.relative_to(ROOT).as_posix()
            if rel == "bll/store/dbapi.py":     # 翻译规则的注释里提到旧写法，是有意的
                continue
            if pat.search(p.read_text(encoding="utf-8")):
                hits.append(rel)
    assert not hits, f"这些文件里还有 localtime：{hits}"


def test_footer_clock_shows_factory_time(monkeypatch) -> None:
    """界面上那只钟给人看的也是厂里的时间——否则业务员对着一个和单据差半天的钟干活。

    2026-09-24 改版顶栏退休，钟**搬到底部状态条**（`FooterBar._clock`），不是删掉。
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.footer_bar import FooterBar

    bar = FooterBar()
    bar._tick()                                   # noqa: SLF001
    assert bar._clock.text().startswith(clock.now().strftime("%Y/%m/%d"))  # noqa: SLF001

    # 钉死一个时刻再走一次：钟读的是 clock.now()，不是本机时间（本机在美东，差 12 小时）
    monkeypatch.setattr(clock, "now", lambda: datetime(2031, 1, 2, 3, 4, 5))
    bar._tick()                                   # noqa: SLF001
    assert bar._clock.text() == "2031/01/02 03:04"  # noqa: SLF001
    bar.deleteLater()
