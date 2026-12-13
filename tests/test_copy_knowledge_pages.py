# -*- coding: utf-8 -*-
"""一家公司知识库里点名的几页复制进另一家的库（`tools/copy_knowledge_pages.py`，2026-11-16 明之言对客演示准备）。

用户：「知识库可以从锦绣前程照搬」→ 看过清单后选「只拷公开与通用的」。钉住的口径：
- 只抄点名的、公司共享、已确认的参考资料 / 文档 / 案例；规则、客户档案、样例、个人记忆、绑客户的页不抄；
- 页里还写着源头那一家的名字 / 代号的不抄（不替人改字）；
- 目标库已有同名的：一字不差跳过，不一样的不动；
- 抄过去当场已确认、file_id 清空（源库原件的编号到目标库里指的是别的文件）、updated_by 记「从 X 复制」。
两个 SQLite 临时库代替两家的公司库（工具里读写的语句两边都认）。
"""

from __future__ import annotations

import pytest

from tools import copy_knowledge_pages as tool


@pytest.fixture
def two_dbs(tmp_path):
    from bll.store import db

    src, dst = db.connect(tmp_path / "jx.db"), db.connect(tmp_path / "mzy.db")
    yield src, dst
    src.close()
    dst.close()


def _page(conn, slug, title, body, *, kind="reference", owner="", status="confirmed", customer="", file_id=None,
          source_ref="") -> int:
    cur = conn.execute(
        "INSERT INTO knowledge_pages(slug, owner, feature, layout, stage, doc_kind, customer, match_terms, kind, title,"
        " body, priority, status, source_ref, heading_path, file_id, updated_at, updated_by)"
        " VALUES(?,?,'any','any','global','',?,'',?,?,?,2,?,?,'',?,'2026-11-01 10:00:00','张工')",
        (slug, owner, customer, kind, title, body, status, source_ref, file_id))
    conn.commit()
    return int(cur.lastrowid)


def test_only_named_shared_confirmed_knowledge_is_copied(two_dbs):
    src, dst = two_dbs
    gb = _page(src, "gb-11944", "GB/T 11944-2025 中空玻璃", "5.1 露点应低于 -40℃。", file_id=7, source_ref="GB-T 11944.pdf")
    doc = _page(src, "qc", "深加工质量控制点", "切割、磨边、钢化各工序的检查点。", kind="doc")
    rule = _page(src, "r1", "配置写全称", "玻璃配置写全称。", kind="rule")
    prof = _page(src, "p1", "某客户：红章字样", "全称见红章。", kind="profile")
    smp = _page(src, "s1", "比对组1", "手写纸板。", kind="sample")
    mem = _page(src, "m1", "使用画像", "常用功能。", kind="memory", owner="张三")
    pend = _page(src, "d2", "待确认的资料", "还没审。", kind="doc", status="pending")
    cust = _page(src, "d3", "只给某客户的资料", "专供。", kind="doc", customer="甲公司")
    unnamed = 999
    copies, same, held = tool.plan(src, dst, [gb, doc, rule, prof, smp, mem, pend, cust, unnamed])
    assert [r["slug"] for r in copies] == ["gb-11944", "qc"]
    assert same == []
    text = "\n".join(held)
    for why in ("「rule」", "「profile」", "「sample」", "个人的页", "还不是「已确认」", "绑在客户「甲公司」上", "没有编号 999"):
        assert why in text, why
    done = tool.apply(copies, dst, by="从锦绣前程复制（测试）")
    assert len(done) == 2
    rows = [dict(r) for r in dst.execute("SELECT * FROM knowledge_pages ORDER BY id").fetchall()]
    assert [(r["slug"], r["owner"], r["status"], r["kind"]) for r in rows] == [
        ("gb-11944", "", "confirmed", "reference"), ("qc", "", "confirmed", "doc")]
    assert rows[0]["file_id"] is None, "源库原件的编号不能带过去"
    assert rows[0]["body"] == "5.1 露点应低于 -40℃。" and rows[0]["source_ref"] == "GB-T 11944.pdf"
    assert rows[0]["updated_by"] == "从锦绣前程复制（测试）"


def test_keep_customer_copies_customer_bound_pages_with_the_same_binding(two_dbs):
    """2026-12-12：绑在客户上的页缺省不抄；明说 --keep-customer 才抄，客户名照旧带过去，别的闸门一道不松。"""
    src, dst = two_dbs
    bound = _page(src, "xy-coat", "某厂膜系热工参数表", "单银、双银各几种膜系的 U 值。", customer="甲公司")
    bound_digest = _page(src, "xy-coat-digest", "某厂膜系热工参数表（要点）", "要点。", kind="doc", customer="甲公司")
    rule = _page(src, "r2", "配置写全称", "玻璃配置写全称。", kind="rule", customer="甲公司")
    copies, _, held = tool.plan(src, dst, [bound, bound_digest, rule])
    assert copies == [] and any("绑在客户「甲公司」上" in h for h in held)
    copies, same, held = tool.plan(src, dst, [bound, bound_digest, rule], keep_customer=True)
    assert [r["slug"] for r in copies] == ["xy-coat", "xy-coat-digest"], "规则照旧不抄"
    assert any("「rule」" in h for h in held)
    tool.apply(copies, dst, by="")
    got = {r["slug"]: r["customer"] for r in dst.execute("SELECT slug, customer FROM knowledge_pages").fetchall()}
    assert got == {"xy-coat": "甲公司", "xy-coat-digest": "甲公司"}


def test_pages_still_naming_the_source_company_are_held(two_dbs):
    src, dst = two_dbs
    a = _page(src, "cut", "切割工艺作业指导书（锦绣前程）", "本厂切割。", kind="doc")
    b = _page(src, "rep", "性能参数报告", "检测单位：JXQC 实验室。", kind="doc")
    c = _page(src, "std", "内控质量标准", "执行标准。", kind="doc", source_ref="docs/青县/内控.docx")
    d = _page(src, "ok", "钢化玻璃常识", "钢化玻璃强度高。", kind="doc")
    copies, _same, held = tool.plan(src, dst, [a, b, c, d])
    assert [r["slug"] for r in copies] == ["ok"]
    text = "\n".join(held)
    assert "「锦绣」" in text and "「jxqc」" in text and "「青县」" in text
    copies, _same, held = tool.plan(src, dst, [a], names=("别的厂",))
    assert [r["slug"] for r in copies] == ["cut"], "--names 换了就按换的判"


def test_existing_pages_in_the_target_are_never_overwritten(two_dbs):
    src, dst = two_dbs
    same_src = _page(src, "gb-15763-2", "GB/T 15763.2-2025 钢化玻璃", "正文一样。")
    diff_src = _page(src, "qc", "深加工质量控制点", "源库的写法。", kind="doc")
    _page(dst, "gb-15763-2", "GB/T 15763.2-2025 钢化玻璃", "正文一样。")
    kept = _page(dst, "qc", "深加工质量控制点", "目标库自己改过的写法。", kind="doc")
    copies, same, held = tool.plan(src, dst, [same_src, diff_src])
    assert copies == []
    assert "一字不差" in same[0]
    assert "不替那一家决定" in held[0]
    assert dst.execute("SELECT body FROM knowledge_pages WHERE id = ?", (kept,)).fetchone()["body"] == "目标库自己改过的写法。"


def test_apply_rolls_back_the_whole_batch_on_error(two_dbs):
    src, dst = two_dbs
    a = _page(src, "a", "页甲", "甲。", kind="doc")
    copies, _same, _held = tool.plan(src, dst, [a])
    broken = dict(copies[0], priority="不是数字")
    with pytest.raises(ValueError):
        tool.apply(copies + [broken], dst, by="测试")
    assert dst.execute("SELECT COUNT(*) AS n FROM knowledge_pages").fetchone()["n"] == 0


def test_main_never_writes_the_source_company_into_updated_by(tmp_path, monkeypatch):
    """2026-11-16 真踩到：updated_by 写了「从锦绣前程复制」，它是界面出处里的「谁录的」，名字印到了另一家的 App 上。"""
    from bll.store import db

    paths = {"src": tmp_path / "jx.db", "dst": tmp_path / "mzy.db"}
    src = db.connect(paths["src"])
    pid = _page(src, "gb", "GB/T 11944-2025 中空玻璃", "露点低于 -40℃。")
    src.close()
    db.connect(paths["dst"]).close()
    monkeypatch.setattr(tool, "_load_cfg", lambda p: {"engine": "mysql", "host": p, "database": p})
    monkeypatch.setattr(tool, "_connect", lambda cfg: db.connect(paths[cfg["host"]]))

    def dst_rows(sql):
        c = db.connect(paths["dst"])
        try:
            return c.execute(sql).fetchall()
        finally:
            c.close()

    assert tool.main(["--from", "src", "--to", "dst", "--ids", str(pid), "--apply", "--by", "从锦绣前程复制"]) == 2
    assert dst_rows("SELECT COUNT(*) AS n FROM knowledge_pages")[0]["n"] == 0
    assert tool.main(["--from", "src", "--to", "dst", "--ids", str(pid), "--apply"]) == 0
    assert dst_rows("SELECT updated_by FROM knowledge_pages")[0]["updated_by"] == "", "缺省留空"
