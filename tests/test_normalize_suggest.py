"""归一词典「自动整理」（2026-10-08，`bll/store/normalize_suggest.py`）：程序找候选 + AI 判 + 记成待确认。

锁：
- 候选只来自库里真出现过的写法：只差空格 / 全半角 / 大小写 / 标点（品名再去掉 mm）的归一组；客户名去掉公司后缀后
  一个被另一个包住；客户资料里写明的简称；
- AI 回的标准写法与别写法必须逐字是组里的，挑出组外的字、或判「不是同一个」的整组不收；
- 模型没配齐：只记「只差写法」那一种，并说为什么；
- 一律记成待确认，不看权限；词典里已经有的别写法不再记；跑两遍不多记；
- 知识库「归一词典」页签的「自动整理」走这一条、记完重列。
"""

from __future__ import annotations

import os
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.store import db  # noqa: E402
from bll.store import normalize_suggest as ns  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "ns.db"))
    yield c
    c.close()


def _seed(conn) -> None:
    for cust in ("山东冠鲁玻璃有限公司", "山东冠鲁玻璃有限公司", "山东 冠鲁玻璃有限公司", "冠鲁玻璃", "米兰之窗"):
        conn.execute("INSERT INTO orders(contract_no, customer) VALUES('', ?)", (cust,))
    conn.execute("INSERT INTO customers(name, short_name) VALUES('米兰之窗门窗有限公司', '米兰之窗')")
    ml = conn.execute("INSERT INTO material_lists(file_id) VALUES(NULL)").lastrowid
    for cfg in ("6+12A+6", "6mm+12A+6mm", "6+12a+6", "8钢"):
        conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config) VALUES(?, 'G', ?)",
                     (ml, cfg))
    conn.commit()


def test_candidate_groups_come_from_real_spellings(conn) -> None:
    _seed(conn)
    names, shorts = ns.gather(conn)
    groups = ns.candidate_groups(names, shorts)
    sets = {(g.dict_type, frozenset(m for m, _n in g.members), g.certain) for g in groups}
    assert (ns.CUSTOMER, frozenset({"山东冠鲁玻璃有限公司", "山东 冠鲁玻璃有限公司"}), True) in sets
    assert (ns.PRODUCT, frozenset({"6+12A+6", "6mm+12A+6mm", "6+12a+6"}), True) in sets
    assert any(g.dict_type == ns.CUSTOMER and not g.certain and "冠鲁玻璃" in {m for m, _ in g.members}
               for g in groups), "简称被全称包住的要交给 AI 判"
    assert any({m for m, _ in g.members} == {"米兰之窗", "米兰之窗门窗有限公司"} for g in groups), "客户资料里写明的简称"
    certain = next(g for g in groups if g.certain and g.dict_type == ns.CUSTOMER)
    assert certain.standard == "山东冠鲁玻璃有限公司", "缺省标准写法取出现次数最多的"


def test_without_a_model_only_certain_groups_are_kept() -> None:
    groups = [ns.Group(ns.PRODUCT, [("6+12A+6", 3), ("6mm+12A+6mm", 1)], True, "6+12A+6"),
              ns.Group(ns.CUSTOMER, [("冠鲁玻璃", 1), ("山东冠鲁玻璃有限公司", 2)], False, "山东冠鲁玻璃有限公司")]
    pairs, why = ns.judge(groups)
    assert pairs == [(ns.PRODUCT, "6mm+12A+6mm", "6+12A+6")] and why


def test_the_model_may_only_pick_from_the_group(monkeypatch) -> None:
    from bll.ai import llm_client

    groups = [ns.Group(ns.CUSTOMER, [("冠鲁玻璃", 1), ("山东冠鲁玻璃有限公司", 2)], False, "山东冠鲁玻璃有限公司"),
              ns.Group(ns.CUSTOMER, [("米兰", 1), ("米兰之窗门窗有限公司", 1)], False, "米兰之窗门窗有限公司"),
              ns.Group(ns.PRODUCT, [("8钢", 1), ("8钢化", 1)], False, "8钢化"),
              ns.Group(ns.PRODUCT, [("6+12A+6", 3), ("6mm+12A+6mm", 1)], True, "6+12A+6")]

    class _R:
        content = ('{"groups": ['
                   '{"n": 1, "same": true, "standard": "山东冠鲁玻璃有限公司", "variants": ["冠鲁玻璃"]},'
                   '{"n": 2, "same": true, "standard": "米兰之窗有限公司", "variants": ["米兰"]},'
                   '{"n": 3, "same": false, "standard": "8钢化", "variants": ["8钢"]},'
                   '{"n": 4, "same": true, "standard": "6+12A+6", "variants": ["6mm+12A+6mm", "6+12A+6"]}]}')

    asked = []
    monkeypatch.setattr("bll.knowledge.rule_keys.model_ready", lambda cfg=None: (True, ""))
    monkeypatch.setattr(llm_client, "chat", lambda messages, **k: asked.append(messages) or _R())
    pairs, why = ns.judge(groups)
    assert why == ""
    # 只差 mm 的那一组由程序定、不交给模型（2026-10-14）；模型回的「第 4 组」已经出了范围，不认
    assert "6mm+12A+6mm" not in asked[0][0]["content"]
    assert pairs == [(ns.PRODUCT, "6mm+12A+6mm", "6+12A+6"), (ns.CUSTOMER, "冠鲁玻璃", "山东冠鲁玻璃有限公司")], \
        "标准写法不在组里（第 2 组）、判不是同一个（第 3 组）都整组不收"


def test_the_model_never_picks_the_standard_of_a_spelling_only_group(monkeypatch) -> None:
    """只差空格、大小写、mm 的一组由程序挑（最常见的那个），模型挑不了（2026-10-14 真跑：它挑了最少见的「12MM 超白钢化」）。"""
    from bll.ai import llm_client

    groups = [ns.Group(ns.PRODUCT, [("12mm超白钢化", 4), ("12超白钢化", 2), ("12MM 超白钢化", 1)], True, "12mm超白钢化")]
    monkeypatch.setattr("bll.knowledge.rule_keys.model_ready", lambda cfg=None: (True, ""))
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该问模型")))
    pairs, why = ns.judge(groups)
    assert why == "" and pairs == [(ns.PRODUCT, "12超白钢化", "12mm超白钢化"), (ns.PRODUCT, "12MM 超白钢化", "12mm超白钢化")]


def test_propose_is_pending_and_never_twice(conn) -> None:
    conn.execute("INSERT INTO normalize_dict(dict_type, variant, standard, status) VALUES('品名', '6+12a+6', '6+12A+6', 'confirmed')")
    conn.commit()
    pairs = [(ns.PRODUCT, "6+12a+6", "6+12A+6"), (ns.PRODUCT, "6mm+12A+6mm", "6+12A+6"),
             (ns.PRODUCT, "6mm+12A+6mm", "6+12A+6")]
    assert ns.propose(conn, pairs) == 1
    rows = conn.execute("SELECT variant, status FROM normalize_dict WHERE variant = '6mm+12A+6mm'").fetchall()
    assert [tuple(r) for r in rows] == [("6mm+12A+6mm", "pending")]
    assert ns.propose(conn, pairs) == 0


def test_tidy_twice_adds_nothing_new(conn) -> None:
    _seed(conn)
    first = ns.tidy(conn)
    # 2026-10-15 界面上不说 AI 怎么干的活：模型没配齐时只记程序那一半，结果那句不再接「没让 AI 判」
    assert "记成待确认" in first and "没让 AI 判" not in first and "AI" not in first
    n = conn.execute("SELECT COUNT(*) FROM normalize_dict").fetchone()[0]
    assert n >= 3
    assert all(r[0] == "pending" for r in conn.execute("SELECT status FROM normalize_dict"))
    ns.tidy(conn)
    assert conn.execute("SELECT COUNT(*) FROM normalize_dict").fetchone()[0] == n


def test_the_dict_tab_button_runs_it(monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.dict_activity import DictActivity

    path = tmp_path / "ui.db"
    real = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: real(str(path)))
    c = db.connect()
    _seed(c)
    c.close()
    page = DictActivity()
    try:
        said = page.auto_tidy()
        assert "记成待确认" in said and page._d_hint.text() == said            # noqa: SLF001
        assert page._d_table.rowCount() >= 3                                  # noqa: SLF001
        assert page._d_tidy_btn.isEnabled()                                   # noqa: SLF001
    finally:
        page.deleteLater()


def test_counter_type_is_what_gather_returns(conn) -> None:
    names, _ = ns.gather(conn)
    assert set(names) == {ns.CUSTOMER, ns.PRODUCT} and all(isinstance(c, Counter) for c in names.values())


def test_groups_judged_not_the_same_are_not_asked_again(conn, monkeypatch) -> None:
    """AI 判过「不是同一个」的那几组记在本机，写法没变就不再问（2026-10-14 真跑：每整理一次都把同几组再问一遍）。"""
    from bll.ai import llm_client

    _seed(conn)
    asked: list = []

    class _R:
        content = '{"groups": []}'

    monkeypatch.setattr("bll.knowledge.rule_keys.model_ready", lambda cfg=None: (True, ""))
    monkeypatch.setattr(llm_client, "chat", lambda messages, **k: asked.append(messages) or _R())
    ns.tidy(conn)
    assert len(asked) == 1
    said = ns.tidy(conn)
    assert len(asked) == 1, "判过不是同一个的组不再问"
    # 2026-10-15 界面上不说 AI 怎么干的活：结果那句不再接「其中 N 组以前判过不是同一个，这次没再问」
    assert "以前判过不是同一个" not in said and said.startswith("找出 ")
    conn.execute("INSERT INTO orders(contract_no, customer) VALUES('', '冠鲁玻璃厂')")   # 组里多了一种写法：再问
    conn.commit()
    ns.tidy(conn)
    assert len(asked) == 2
