# -*- coding: utf-8 -*-
"""一家公司的 AI 规则复制进另一家的库（`tools/copy_company_rules.py`，2026-11-15）。

用户：「明之言的ai规则需要从锦绣前程这边复制」「ai规则也是必须分家的」。钉住的口径：
- 只抄公司共享、正在生效的那一版；个人规则、等审的、关掉的不抄；
- 抄过去当场生效，正文、用在哪、程序规则的参数逐字照抄，审计记「从 X 复制」；
- 目标库里已有同名的：一样的跳过，不一样的不动（不替那一家决定）；
- 收件检查项的键 `c<编号>` 换成目标库里的新编号。
两个 SQLite 临时库代替两家的公司库（工具里读写的语句两边都认）。
"""

from __future__ import annotations

import pytest

from tests.rules_fixtures import insert_rule
from tools import copy_company_rules as tool


@pytest.fixture
def two_dbs(tmp_path):
    from bll.store import db

    src, dst = db.connect(tmp_path / "jx.db"), db.connect(tmp_path / "mzy.db")
    yield src, dst
    src.close()
    dst.close()


def _titles(conn) -> list[tuple]:
    rows = conn.execute("SELECT r.slug, r.owner, r.status, v.title, v.body, v.params_json FROM rules r"
                        " JOIN rule_versions v ON v.id = r.live_version_id ORDER BY r.id").fetchall()
    return [tuple(r) for r in rows]


def test_only_live_company_rules_are_copied_and_go_live(two_dbs):
    src, dst = two_dbs
    insert_rule(src, "配置写全称", feature="format", title="配置写全称", slug="fmt-a")
    insert_rule(src, "原件没写磨边就补", feature="format", title="补磨边", slug="grind", enforce="program",
                type_code="when_missing", params_json='{"process": "磨边"}')
    insert_rule(src, "张三自己的", feature="format", title="个人", slug="mine", owner="张三")
    insert_rule(src, "等审的", feature="format", title="等审", slug="pend", status="pending")
    insert_rule(src, "关掉的", feature="format", title="关掉", slug="off", status="hidden")
    copies, same, held = tool.plan(tool._live_rules(src), dst)
    assert [r["slug"] for r in copies] == ["fmt-a", "grind"]
    assert same == [] and held == []
    done = tool.apply(copies, dst, by="测试", src_name="锦绣前程")
    assert len(done) == 2
    rows = _titles(dst)
    assert [(r[0], r[1], r[2], r[3]) for r in rows] == [("fmt-a", "", "confirmed", "配置写全称"),
                                                         ("grind", "", "confirmed", "补磨边")]
    assert rows[1][5] == '{"process": "磨边"}', "程序规则的参数逐字照抄"
    note = dst.execute("SELECT note FROM rule_events WHERE action = 'confirm' ORDER BY id").fetchone()["note"]
    assert "从锦绣前程复制" in note


def test_existing_rules_in_the_target_are_never_overwritten(two_dbs):
    src, dst = two_dbs
    insert_rule(src, "正文甲", feature="format", title="规则甲", slug="a")
    insert_rule(src, "正文乙", feature="format", title="规则乙", slug="b")
    insert_rule(dst, "正文甲", feature="format", title="规则甲", slug="a")
    insert_rule(dst, "明之言自己改过的", feature="format", title="规则乙", slug="b")
    copies, same, held = tool.plan(tool._live_rules(src), dst)
    assert copies == []
    assert len(same) == 1 and "已经一样" in same[0]
    assert len(held) == 1 and "不动" in held[0]


def test_inbox_item_keys_follow_the_new_numbers(two_dbs):
    src, dst = two_dbs
    insert_rule(dst, "占位", feature="format", title="先占掉几个编号", slug="x1")
    insert_rule(dst, "占位", feature="format", title="先占掉几个编号", slug="x2")
    item = insert_rule(src, "收件规则·检查项（填空）\n名字：封边颜色", title="检查项：封边颜色", slug="item-edge")
    insert_rule(src, f"收件规则·调整（c{item}）\n级别：重要", title=f"检查项级别：封边颜色（c{item}）",
                slug="lvl-edge")
    copies, _same, _held = tool.plan(tool._live_rules(src), dst)
    tool.apply(copies, dst, by="测试", src_name="锦绣前程")
    new_item = dst.execute("SELECT id FROM rules WHERE slug = 'item-edge'").fetchone()["id"]
    assert new_item != item
    body = dst.execute("SELECT v.body FROM rules r JOIN rule_versions v ON v.id = r.live_version_id"
                       " WHERE r.slug = 'lvl-edge'").fetchone()["body"]
    assert f"（c{new_item}）" in body and f"（c{item}）" not in body
