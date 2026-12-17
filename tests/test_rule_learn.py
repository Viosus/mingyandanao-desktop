# -*- coding: utf-8 -*-
"""「规则学习」的 bll 那几件（2026-10-16 用户「这些都做吧」）：

- `bll/rules/drafts.py`：草稿规则只在 `with drafted(...)` 里生效——替换、新加、关掉都套在合好的页上，
  装配读到的就是草稿；库里、快照里一个字节不动；试转不进回执（`转格式记录.log` 是规则效果账的真身）；
  `ContextVar` 不串到别的线程；随程序发的程序规则不许替换。
- `bll/rules/trial.py`：按草稿走整理页同一条路出单据，产物落 `cache/rule_trial/`、不登记；样本回归报新冒出来的与
  修好了的，照现有规则那一次规则没变就不重跑。
- `bll/rules/contract_diff.py`：两份合同逐格对照，差异摊成一行一处的话。
- `bll/rules/leak_check.py`：草稿里带着样本原话的点出来，现有规则里本来就有的写法不点。
- `bll/rules/samples.py`：样本存进公司知识那张表（kind=sample），挑规则、检索、知识库页签一律不收它。

模型全是假的（`ai_form._ask` 打桩），库是临时 SQLite，快照与数据盘是 conftest 的沙箱。
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

import pytest

from bll.knowledge.model import Page
from bll.rules import contract_diff, drafts, leak_check, samples, trial
from tests.every_row import every_row

SOURCE = ("下单资料\n需方：某某门窗\n加工要求：钢化白色釉料，精磨四边。\n"
          "A-01 8mm超白钢化 宽1200 高2400 数量2\nA-02 8mm超白钢化 宽1000 高2000 数量1\n")
DRAFT_WORDS = "试的写法：原件写了精磨就写成「磨边：精磨四边」"


def _items() -> list[dict]:
    return [{"product_config": "8mm超白钢化", "glass_no": "A-01", "width_mm": 1200, "height_mm": 2400, "qty": 2},
            {"product_config": "8mm超白钢化", "glass_no": "A-02", "width_mm": 1000, "height_mm": 2000, "qty": 1}]


@pytest.fixture
def fake_model(monkeypatch):
    """假模型：提示词里有草稿那句就多写一行磨边。记下每一次的提示词。"""
    from bll.formats import ai_form

    prompts: list[str] = []

    def ask(prompt, **_kw):
        prompts.append(prompt)
        req = "钢化：白色釉料；"
        if DRAFT_WORDS in prompt:
            req += "\n磨边：精磨四边；"
        return {"customer": "某某门窗", "requirements": req, "items": _items()}, ""

    monkeypatch.setattr(ai_form, "_ask", ask)
    return prompts


@pytest.fixture
def source(tmp_path) -> Path:
    p = tmp_path / "下单资料.txt"
    p.write_text(SOURCE, encoding="utf-8")
    return p


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(str(tmp_path / "learn.db"))
    yield c
    c.close()


def _rule(conn, body: str, *, title: str = "加工要求怎么写") -> int:
    from bll.knowledge.sources import refresh_snapshot
    from tests.rules_fixtures import insert_rule

    rid = insert_rule(conn, body, feature="format", layout="contract", title=title, slug=f"t-{title}")
    ok, said = refresh_snapshot(conn, "")
    assert ok, said
    return rid


def _human(tmp_path, source: Path, monkeypatch) -> Path:
    """员工开的那份：同一个原件、加工要求里有磨边那一行（拿出单那条路现出一份）。"""
    from bll.formats import ai_form

    reply = {"customer": "某某门窗", "requirements": "钢化：白色釉料；\n磨边：精磨四边；", "items": _items()}
    with monkeypatch.context() as m:
        m.setattr(ai_form, "_ask", lambda prompt, **_kw: (dict(reply), ""))
        made = trial.convert([source], "contract")
    assert made.ok, made.note
    target = tmp_path / "员工开的.xlsx"
    shutil.copy(made.path, target)
    return target


# ---------------------------------------------------------------- 草稿只在这一次里生效

def test_drafts_replace_add_and_close_only_inside_the_block() -> None:
    a = Page(slug="a", title="A", body="原来的 A", kind="rule", feature="format", status="confirmed")
    a.id = "rule:1"
    b = Page(slug="b", title="B", body="B", kind="rule", feature="format", status="confirmed")
    b.id = "rule:2"
    new_a = Page(slug="a", title="A", body="草稿 A", kind="rule", feature="format", status="confirmed")
    new_a.id = "rule:1"
    extra = Page(slug="c", title="C", body="新加的", kind="rule", feature="format", status="confirmed")
    extra.id = "draft:3"
    edits = [drafts.Edit(drafts.REPLACE, "rule:1", new_a), drafts.Edit(drafts.CLOSE, "rule:2"),
             drafts.Edit(drafts.ADD, "", extra)]
    assert drafts.apply([a, b]) == [a, b]
    assert not drafts.in_trial()
    with drafts.drafted(edits):
        assert drafts.in_trial()
        got = drafts.apply([a, b])
    assert [p.body for p in got] == ["草稿 A", "新加的"], "替换留在原位、关掉的不在、新加的在最后"
    assert drafts.apply([a, b]) == [a, b] and not drafts.in_trial()


def test_the_draft_does_not_leak_into_another_thread() -> None:
    seen: list = []
    with drafts.drafted([drafts.Edit(drafts.CLOSE, "rule:9")]):
        worker = threading.Thread(target=lambda: seen.append((drafts.active(), drafts.in_trial())))
        worker.start()
        worker.join()
    assert seen == [((), False)], "后台线程要自己进 drafted（trial 就是这么做的）"


def test_shipped_program_rules_cannot_be_replaced_or_closed(conn) -> None:
    edits, problems = drafts.build(conn, [{"rule_id": "shipped:fmt-x", "title": "t", "body": "b"},
                                          {"rule_id": "rule:999", "title": "t", "body": "b"},
                                          {"title": "", "body": ""}])
    assert edits == []
    assert len(problems) == 3 and "程序规则" in problems[0] and "rule:999" in problems[1], problems


def test_a_trial_follows_the_draft_and_writes_nothing_down(conn, source, fake_model, tmp_path) -> None:
    from bll.config import data_root
    from bll.knowledge import snapshot

    rid = _rule(conn, "加工要求照原件抄，原来的那句")
    before_rows = conn.execute("SELECT id, body FROM rule_versions ORDER BY id").fetchall()
    snap_before = snapshot.path().read_bytes()
    edits, problems = drafts.build(conn, [{"rule_id": f"rule:{rid}", "title": "加工要求怎么写", "body": DRAFT_WORDS}])
    assert problems == []

    made = trial.convert([source], "contract", edits)
    assert made.ok, made.note
    assert DRAFT_WORDS in fake_model[-1] and "原来的那句" not in fake_model[-1], "草稿替掉了那一条"
    assert "加工要求怎么写" in made.rules
    assert Path(made.path).parent == trial.out_dir() and Path(made.path).is_file()
    plain = trial.convert([source], "contract")
    assert "原来的那句" in fake_model[-1] and DRAFT_WORDS not in fake_model[-1], "出了 drafted 就照现有规则"
    assert plain.ok

    assert [tuple(r) for r in conn.execute("SELECT id, body FROM rule_versions ORDER BY id")] == \
        [tuple(r) for r in before_rows], "规则库一个字不动"
    assert snapshot.path().read_bytes() == snap_before, "本机快照一个字节不动"
    assert not (data_root() / "转格式记录.log").exists(), "试转不进回执（规则效果账）"
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0, "试转的产物不登记"


def test_a_new_draft_rule_and_closing_one_both_reach_the_prompt(conn, source, fake_model) -> None:
    rid = _rule(conn, "关掉之后就不该出现的那句")
    edits, problems = drafts.build(conn, [{"rule_id": f"rule:{rid}", "close": True},
                                          {"title": "新加一条", "body": DRAFT_WORDS, "feature": "format",
                                           "layout": "contract"}])
    assert problems == [] and [e.action for e in edits] == [drafts.CLOSE, drafts.ADD]
    made = trial.convert([source], "contract", edits)
    assert made.ok
    assert DRAFT_WORDS in fake_model[-1] and "关掉之后就不该出现的那句" not in fake_model[-1]


# ---------------------------------------------------------------- 对照

def test_contract_diff_lines_say_what_differs(source, fake_model, tmp_path, monkeypatch) -> None:
    human = _human(tmp_path, source, monkeypatch)
    made = trial.convert([source], "contract")
    result = contract_diff.diff_files(human, made.path)
    assert result["抬头不一样的"] == "没有"
    assert result["加工要求"]["只在人工那份"] == ["磨边：精磨四边；"], result["加工要求"]
    assert result["逐片"]["对得上的片数"] == 2
    lines = contract_diff.difference_lines(result)
    assert lines == ["加工要求只在人工那份：磨边：精磨四边；"], lines
    trial_names = trial.compare(str(human), made.path, names=("人工", "试转"))
    assert trial_names["加工要求"]["只在人工那份"] == ["磨边：精磨四边；"] and "试转" in trial_names


def test_line_keys_ignore_numbering_spaces_and_end_marks() -> None:
    assert contract_diff.line_key("1、信义原片;精磨四边。") == contract_diff.line_key("信义原片，精磨四边")
    best, score = contract_diff.nearest_in("膜面在室外看第四面", ["加工要求：镀膜在外视第4面。膜面在室外看第四面；"])
    assert score == 1.0 and best
    best, score = contract_diff.nearest_in("木箱包装，工厂装柜", ["铁架、裸片"])
    assert best == "" and score < 0.5


# ---------------------------------------------------------------- 样本回归

def test_regress_reports_fixed_and_new_and_reuses_the_baseline(conn, source, fake_model, tmp_path,
                                                               monkeypatch) -> None:
    human = _human(tmp_path, source, monkeypatch)
    trial.forget_baselines()
    case = trial.Case(key="7", title="#7「某某门窗」", layout="contract", originals=[str(source)], human=str(human))
    edits, _ = drafts.build(conn, [{"title": "磨边", "body": DRAFT_WORDS, "feature": "format", "layout": "contract"}])
    calls = len(fake_model)
    got = trial.regress([case], edits)
    assert len(fake_model) - calls == 2, "照现有规则一次、照草稿一次"
    assert got[0]["修好了的"] == ["加工要求只在人工那份：磨边：精磨四边；"], got
    assert got[0]["新冒出来的"] == "没有"
    calls = len(fake_model)
    again = trial.regress([case], edits)
    assert len(fake_model) - calls == 1, "规则没变，照现有规则那一次不重跑"
    assert again[0]["修好了的"] == got[0]["修好了的"] and "照现有规则那一次" in again[0]


def test_regress_runs_samples_side_by_side_each_with_its_own_draft(conn, source, fake_model, tmp_path,
                                                                    monkeypatch) -> None:
    human = _human(tmp_path, source, monkeypatch)
    trial.forget_baselines()
    cases = [trial.Case(key=str(i), title=f"#{i}", layout="contract", originals=[str(source)], human=str(human))
             for i in (1, 2, 3)]
    edits, _ = drafts.build(conn, [{"title": "磨边", "body": DRAFT_WORDS, "feature": "format", "layout": "contract"}])
    got = trial.regress(cases, edits)
    assert [g["修好了的"] for g in got] == [["加工要求只在人工那份：磨边：精磨四边；"]] * 3, got


# ---------------------------------------------------------------- 样本原话

def test_leak_check_points_at_sample_words_not_at_known_rules() -> None:
    sample = ["加工要求：信义原片；精磨四边。膜系QDE11-58(T)，项目名称：ALA；EN1863"]
    known = ["加工要求的写法：精磨四边", "钢化：打客户自带标"]
    draft = "原片只写品牌，例如信义原片；照原件写精磨四边；膜系照抄，例如膜系QDE11-58(T)；标准写 EN"
    bits = leak_check.specific_bits(draft, sample, known)
    assert "信义原片" in bits and "膜系QDE11-58" in bits, bits     # 括号是切段的标点
    assert not any("精磨四边" in b for b in bits), "现有规则里本来就有的写法不点"
    assert "EN" not in bits, "两个字母不算"
    assert leak_check.specific_bits(draft, [], known) == []


def test_check_drafts_does_not_count_the_rule_being_rewritten_as_known(conn, tmp_path) -> None:
    rid = _rule(conn, "原片写品牌，例如信义原片")
    sample = tmp_path / "员工那份.txt"
    sample.write_text("信义原片；精磨四边。", encoding="utf-8")
    draft = [("草稿", "原片写品牌，例如信义原片")]
    kept, _notes = leak_check.check_drafts(draft, [sample])
    assert kept == {}, "改的不是它时，它就是现有规则"
    found, _notes = leak_check.check_drafts(draft, [sample], exclude_ids=[f"rule:{rid}"])
    assert found == {"草稿": ["信义原片"]}, "改写的正是它：原来就带着的样本原话也要点出来"


# 2026-10-16 真千问跑「总结规则」：规则 9 一份草稿点出 24 段，大半是「这些细节不写」清单里的工艺词、
# 半截数字「=325」、现有老例子里的「12mm」，真该看的几段淹在里面，模型三次试转都没理

def test_leak_check_skips_the_dont_write_lists_but_not_the_examples() -> None:
    sample = ["钢化：表面应力24~52之间，调半径。包装：木箱高度2550以内，玻璃夹6mm软木垫，用木箱包装。"]
    draft = ("钢化：只写弯的方向和钢化标，表面应力、调半径这类细节一律不写。"
             "包装：只写一行关键词，如「木箱包装」；工艺细节不写进合同，包括木箱高度、软木垫。")
    known = ["钢化：打CCC+代码"]                       # 「钢化」这种词现有规则里本来就有
    assert leak_check.specific_bits(draft, sample, known) == ["木箱包装"]


def test_leak_check_does_not_cut_a_number_or_flag_a_bare_size() -> None:
    sample = ["正弯,U型槽,R=3256；总胶深26mm；12mm超白"]
    draft = "圆形玻璃写「飞边；圆D=3250」；厚度写成「12mm」"
    assert leak_check.specific_bits(draft, sample, []) == [], "「=325」是把两个数各切了一半，「12mm」只是一个量"


def test_check_drafts_counts_company_knowledge_as_known_words(conn, tmp_path) -> None:
    from bll.knowledge.sources import refresh_snapshot

    sample = tmp_path / "原件.txt"
    sample.write_text("钢化：表面应力24~52之间；原片：信义原片。", encoding="utf-8")
    draft = [("草稿", "钢化标的样式照原件写，例如表面应力也照写；原片写品牌，例如信义原片")]
    found, _notes = leak_check.check_drafts(draft, [sample])
    assert found == {"草稿": ["表面应力", "信义原片"]}, found
    conn.execute("INSERT INTO knowledge_pages(slug, owner, feature, kind, title, body, status)"
                 " VALUES('tempering', '', 'any', 'reference', '钢化作业指导书', '表面应力控制在 24～52 MPa', 'confirmed')")
    conn.commit()
    ok, said = refresh_snapshot(conn, "")
    assert ok, said
    found, _notes = leak_check.check_drafts(draft, [sample])
    assert found == {"草稿": ["信义原片"]}, "公司知识与参考资料里本来就有的词是这一行的说法"


# ---------------------------------------------------------------- 样本库

def test_samples_live_in_the_knowledge_table_but_never_reach_a_prompt(conn, tmp_path) -> None:
    from bll.knowledge import assemble, retrieve, sources, store

    fids = [int(conn.execute("INSERT INTO files(sha256, src_path) VALUES(?, ?)", (f"{i}" * 64, f"f{i}.xlsx")).lastrowid)
            for i in range(3)]
    conn.commit()
    ok, said, sid = samples.add(conn, originals=fids[:2], human=fids[2], layout="contract_flat", title="沐鑫 9.16")
    assert ok and sid, said
    bad = samples.add(conn, originals=[fids[0]], human=99999, layout="contract")
    assert bad[0] is False and "#99999" in bad[1]
    listed, why = samples.list_samples(conn, layout="contract")
    assert why == "" and [(s.id, s.originals, s.human, s.layout) for s in listed] == [(sid, fids[:2], fids[2], "contract_flat")]
    body = json.loads(conn.execute("SELECT body FROM knowledge_pages WHERE id = ?", (sid,)).fetchone()[0])
    assert body["originals"] == fids[:2]

    pages, _why = store.list_pages(conn, owner="")
    assert all(p.kind != "sample" for p in pages), "知识库页签不列样本"
    sources.refresh_snapshot(conn, "")
    loaded, _status = sources.load_pages(None, owner="")
    assert any(p.kind == "sample" for p in loaded)
    got = assemble.assemble(assemble.Context(feature="format", layout="contract", owner=""))
    assert "沐鑫 9.16" not in got.text and not any(p.kind == "sample" for p in got.pages)
    assert all(p.kind != "sample" for p in retrieve.searchable(loaded))

    said = samples.delete(conn, [sid, 4242])
    assert said.startswith("已删除 1 份样本") and "#4242" in said, said
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 3, "原件与员工那份文件不动"
    assert samples.list_samples(conn)[0] == []


# ---------------------------------------------------------------- 附加计费行、空着的日期、程序填的订货时间（2026-11-02 真模型跑组10）

def _contract(tmp_path, monkeypatch, name: str, extras: list, **more) -> Path:
    """假模型现出一份加工承揽合同（附加计费行照 `extras` 摆）。"""
    from bll.formats import ai_form

    src = tmp_path / "下单资料.txt"
    src.write_text(SOURCE + "粘附框45元/米，共36.313米\n", encoding="utf-8")
    reply = {"customer": "某某门窗", "requirements": "钢化：白色釉料；", "items": _items(), "extras": extras, **more}
    with monkeypatch.context() as m:
        m.setattr(ai_form, "_ask", lambda prompt, **_kw: (dict(reply), ""))
        made = trial.convert([src], "contract")
    assert made.ok, made.note
    target = tmp_path / name
    shutil.copy(made.path, target)
    return target


def test_extra_charge_rows_are_compared_even_without_a_price(tmp_path, monkeypatch) -> None:
    """试转多出几行没价的「副框共计8米」，合计因此空着：原先对照只说「合计金额空着」，模型猜成定金的事。"""
    from bll.formats import ai_form

    frame = {"name": "粘附框", "qty": 36.313, "unit": "米", "unit_price": 45}
    human = _contract(tmp_path, monkeypatch, "人工.xlsx", [frame], delivery_date="2026-11-15")
    # 这一份要摆出 1.10.0 那样没价的一行：转换那一侧从 2026-11-02 起不列这种行、原文里没写成「N 米」的米数也不采用
    # （`ai_form._vet_frame_extras`，`tests/test_compare_group10.py` 末节），这里绕过去，只验对照读得出、比得出
    monkeypatch.setattr(ai_form, "_vet_frame_extras", lambda *_a, **_k: None)
    made = _contract(tmp_path, monkeypatch, "转出.xlsx", [dict(frame, qty=30), {"name": "副框", "qty": 8, "unit": "米"}])
    doc = contract_diff.read_contract(made, all_fees=True)       # 对照（`diff_files`）这么读
    # 两行都照转出时记着的读法读（2026-12-16 第四笔 A），名目是「共计」前那几个字（同真模型读回时交的）；没价那一行原先是
    # `contract_diff` 自己从格子里补读的（整格），第四笔 B3 那一道删了、对照改成收全附加计费（`all_fees`）
    assert [e["name"] for e in doc.extras] == ["粘附框", "副框"], doc.extras
    assert doc.head["delivery_date"] == "", "模板上没填的「年 月 日 （自收到定金之日起）…」是空着，不是一个值"
    result = contract_diff.diff_files(human, made)
    lines = contract_diff.difference_lines(result)
    assert "附加计费「粘附框」的数量：人工 36.313，明言大脑 30" in lines, lines
    assert "附加计费只在明言大脑那份：副框（没有单价也没有金额）" in lines, lines
    assert "抬头「交货时间」：人工「2026-11-15」，明言大脑「（空着）」" in lines, lines
    same = contract_diff.diff_files(human, human)
    assert same["附加计费不一样的"] == "没有"


def _dated(tmp_path, day: str, *, made_on: str | None = None):
    import os
    from datetime import datetime

    from bll import clock

    path = tmp_path / f"转出_{day}.xlsx"
    path.write_bytes(b"")
    if made_on:
        stamp = datetime.strptime(made_on, "%Y-%m-%d").replace(hour=10, tzinfo=clock.FACTORY_TZ).timestamp()
        os.utime(path, (stamp, stamp))
    human = contract_diff.ContractDoc(path=str(tmp_path / "人工.xlsx"), name="人工.xlsx", ok=True,
                                      head={"order_date": "2026 年 10月 31日"})
    machine = contract_diff.ContractDoc(path=str(path), name=path.name, ok=True, head={"order_date": day})
    return human, machine


@every_row("day,made_on,program", [
    ("2026 年 11月 02日", None, True),              # 今天转的
    ("2026-10-27", "2026-10-27", True),              # 早先转出来的那一份：开单当天就是它写成那一天
    ("2026-10-29", "2026-10-27", False),             # 两天都不是：照差异报
])
def test_the_order_date_the_program_fills_is_not_a_difference(tmp_path, monkeypatch, day, made_on, program) -> None:
    """本厂资料配了「填开单当天」：转出来那份的订货时间是程序填的，和员工那份不一样只是开在不同的日子。
    原先照差异报，模型劝人「找管理员改本厂资料」。"""
    from datetime import datetime

    from bll import clock
    from bll.ai import rule_learn_tools
    from bll.formats import ai_form

    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 11, 2, 9, 0, tzinfo=clock.FACTORY_TZ))
    monkeypatch.setattr(ai_form, "_wording", lambda: {**ai_form._WORDING_DEFAULTS, "order_date_today": True})
    human, machine = _dated(tmp_path, day, made_on=made_on)
    result = contract_diff.diff(human, machine, names=("人工", "试转"))
    if program:
        assert result["抬头不一样的"] == "没有", result
        assert [r["格"] for r in result["程序照本厂资料填的（不算差异）"]] == ["订货时间"]
        assert contract_diff.difference_lines(result, names=("人工", "试转")) == []
        said = rule_learn_tools._compare_lines(result, contract_diff)            # noqa: SLF001
        assert said[0].startswith("和员工那份比：差 0 处"), said
        assert any("订货时间" in x and "本厂资料配了「填开单当天」" in x for x in said), said
    else:
        assert [r["格"] for r in result["抬头不一样的"]] == ["订货时间"], result
        assert "程序照本厂资料填的（不算差异）" not in result


def test_the_order_date_is_a_difference_when_the_factory_does_not_fill_the_issue_day(tmp_path, monkeypatch) -> None:
    from datetime import datetime

    from bll import clock
    from bll.formats import ai_form

    monkeypatch.setattr(clock, "now", lambda: datetime(2026, 11, 2, 9, 0, tzinfo=clock.FACTORY_TZ))
    monkeypatch.setattr(ai_form, "_wording", lambda: dict(ai_form._WORDING_DEFAULTS))     # 代码缺省：不开
    human, machine = _dated(tmp_path, "2026 年 11月 02日")
    result = contract_diff.diff(human, machine)
    assert [r["格"] for r in result["抬头不一样的"]] == ["订货时间"]
