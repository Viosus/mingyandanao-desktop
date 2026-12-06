"""`tools/terms_from_coating_table.py`：把知识库里的一页膜系参数表整理成归一词典的词条（2026-12-05）。

锁住三件事：只取表上并排印着的（号归哪一类照它那一行的「类别」，说明里夹着的字母数字不算）；缺省只列计划、
一个字不写；`--apply` 走 `normalize_dict.add` 那道闸，已有的不再加。表是合成的，不抄哪一家的真号。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import terms_from_coating_table as tool  # noqa: E402

TABLE = "\n".join([
    "【工作表 参数表】",
    "热工性能参数表\t\t\t",
    "类别\t玻璃品种\t基片颜色\t反射颜色",
    "第一类   单银LOW-E中空\t6ZZE01-40(T)+12A+6C超白\t超白\t银灰",
    "\t6ZZE11-50(T)+12A+6C\t普白\t蓝灰",
    "第三类   双银LOW-E单片\t6ZZD11-46\t普白\t银灰",
    "\tZZFD11-53Q+12A+6C\t普白\t蓝灰",
    "第四类阳光膜单片\t6ZZG11-08(T)\t普白\t银灰",
    "\t说明：\t\t",
    "\t1、表中数据由实验室提供的软件7.4计算，依据ASHRAE   NFRC2001标准外部条件。\t\t",
    "热反射\t3\t6CH   ZZTY0050-T\t超白",
    "双银\t9\t6CH   ZZ54173-00-T#2+12A+6CH\t超白",
])


def test_only_codes_printed_next_to_their_kind_are_taken() -> None:
    assert tool.entries_of(TABLE) == [
        ("ZZE01-40", "单银Low-E"), ("ZZE11-50", "单银Low-E"),
        ("ZZD11-46", "双银Low-E"), ("ZZFD11-53Q", "双银Low-E"),
        ("ZZG11-08", "阳光控制镀膜"),
        ("ZZTY0050", "阳光控制镀膜"), ("ZZ54173-00", "双银Low-E"),
    ]


def test_a_code_must_lead_its_cell() -> None:
    assert tool.code_of("6CH   XXTN0087-T#2+12A+6CH") == "XXTN0087"
    assert tool.code_of("依据ASHRAE   NFRC2001标准外部条件") == ""
    assert tool.code_of("6C超白") == ""
    assert tool.kind_of("第二类   单银LOW-E单片") == "单银Low-E" and tool.kind_of("基片颜色") == ""


def _seed_page(conn, title: str, body: str) -> None:
    from bll.knowledge import store
    from bll.knowledge.model import Page

    ok, said = store.add_page(conn, Page(slug="", title=title, body=body, kind="reference", doc_kind="参考资料"))
    assert ok, said


def test_plan_writes_nothing_and_apply_goes_through_the_dictionary_gate(tmp_path, monkeypatch, capsys) -> None:
    from bll.knowledge.sources import refresh_snapshot
    from bll.store import db

    path = str(tmp_path / "t.db")
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: real(path))     # 工具自己 `db.connect()` 连的也是这一份
    conn = db.connect()
    try:
        _seed_page(conn, "某厂性能参数报告", TABLE)
        conn.execute("UPDATE knowledge_pages SET status='confirmed'")
        conn.commit()
        ok, said = refresh_snapshot(conn)
        assert ok, said
        assert tool.main(["--title", "性能参数报告"]) == 0
        out = capsys.readouterr().out
        assert "读出 7 个膜系号" in out and "一个字没写" in out
        assert conn.execute("SELECT COUNT(*) FROM normalize_dict").fetchone()[0] == 0

        assert tool.main(["--title", "性能参数报告", "--apply"]) == 0
        rows = conn.execute("SELECT dict_type, variant, standard FROM normalize_dict ORDER BY id").fetchall()
        assert [tuple(r) for r in rows][:2] == [("is_a", "ZZE01-40", "单银Low-E"), ("is_a", "ZZE11-50", "单银Low-E")]
        assert len(rows) == 7
        capsys.readouterr()
        assert tool.main(["--title", "性能参数报告", "--apply"]) == 0
        assert "要加 0 个" in capsys.readouterr().out
        assert conn.execute("SELECT COUNT(*) FROM normalize_dict").fetchone()[0] == 7
        assert tool.main(["--title", "没有这一页"]) == 2
    finally:
        conn.close()
