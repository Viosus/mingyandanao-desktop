# -*- coding: utf-8 -*-
"""明言AI 的「规则学习」那一组工具（2026-10-16，`bll/ai/rule_learn_tools.py`）。

锁：
- 五个工具都在「规则学习」那一组；读的两个是只读，试转、存样本、删样本是写操作且确认卡上写着动的是什么；
- `contract_diff` 交回差异、程序本来就怎么做、本厂资料里配了什么，给了原件就给员工那几行找证据；
- `rule_trial`：草稿交不上就一次都不转；转出来的文件摆进对话、不登记；和员工那份对照；没有样本时照实说，
  存了样本就拿它回归；草稿里带着这一单原话的点出来；
- `skill_check` 拿这段对话里放进来的文件查草稿里的样本原话。
模型全是假的（`ai_form._ask` 打桩），取件直接给本机路径（`blobs.materialize` 打桩）。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from bll.ai import rule_learn_tools, tools
from bll.ai.tools import ToolContext
from bll.rules import trial

SOURCE = ("下单资料\n需方：某某门窗\n加工要求：钢化白色釉料，精磨四边。原片用信义原片\n"
          "A-01 8mm超白钢化 宽1200 高2400 数量2\n")
DRAFT_WORDS = "磨边照原件写：原件写了精磨就写成「磨边：精磨四边」"


def _items() -> list[dict]:
    return [{"product_config": "8mm超白钢化", "glass_no": "A-01", "width_mm": 1200, "height_mm": 2400, "qty": 2}]


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.store import blobs, db

    c = db.connect(str(tmp_path / "tools.db"))

    def serve(cc, row, **_kw):
        got = cc.execute("SELECT src_path FROM files WHERE id = ?", (int(row["id"]),)).fetchone()
        return (str(got[0]), "") if got else ("", "没有")

    monkeypatch.setattr(blobs, "materialize", serve)
    yield c
    c.close()


@pytest.fixture
def fake_model(monkeypatch):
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


def _file(conn, path: Path, kind: str = "contract") -> int:
    fid = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES(?,?,?,?)",
                       (f"{path.name}".ljust(64, "x")[:64], str(path), "file", kind)).lastrowid
    conn.commit()
    return int(fid)


def _source(tmp_path, name: str = "下单资料.txt", text: str = SOURCE) -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def _human(tmp_path, source: Path, monkeypatch, name: str = "员工开的.xlsx") -> Path:
    from bll.formats import ai_form

    reply = {"customer": "某某门窗", "requirements": "钢化：白色釉料；\n磨边：精磨四边；", "items": _items()}
    with monkeypatch.context() as m:
        m.setattr(ai_form, "_ask", lambda prompt, **_kw: (dict(reply), ""))
        made = trial.convert([source], "contract")
    assert made.ok, made.note
    target = tmp_path / name
    shutil.copy(made.path, target)
    return target


def _ctx(*fids) -> ToolContext:
    return ToolContext(session_id=1, mode="normal", source_ref="session:1/turn:1",
                       context_files=[{"file_id": f, "batch": True} for f in fids])


# ---------------------------------------------------------------- 登记

def test_the_five_tools_sit_in_one_group_with_the_right_kind() -> None:
    zh, _what, names = tools.TOOL_GROUPS["rule_learn"]
    assert zh == "规则学习"
    assert set(names) == {"contract_diff", "rule_trial", "rule_sample_list", "rule_sample_add", "rule_sample_delete"}
    assert tools.TOOLS["contract_diff"].readonly and tools.TOOLS["rule_sample_list"].readonly
    for name in ("rule_trial", "rule_sample_add", "rule_sample_delete"):
        spec = tools.TOOLS[name]
        assert spec.readonly is False and spec.brief is not None, name


def test_the_group_guide_teaches_the_four_kinds_and_placeholders() -> None:
    from bll.ai import chat_service as cs

    text = (Path(__file__).resolve().parents[1] / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    _head, guides = cs.split_tool_guides(text)
    guide = guides["rule_learn"]
    for bit in ("contract_diff", "rule_trial", "rule_sample_add", "〈原片品牌〉", "原件里没有、员工自己知道的",
                "程序或本厂资料管的", "要人拍板的", "标题里带「加工要求」"):
        assert bit in guide, bit


# ---------------------------------------------------------------- ① 对照

def test_contract_diff_tool_gives_facts_and_evidence_from_the_original(conn, tmp_path, fake_model,
                                                                       monkeypatch) -> None:
    source = _source(tmp_path)
    human = _human(tmp_path, source, monkeypatch)
    made = trial.convert([source], "contract")
    ids = [_file(conn, source, "base_sheet"), _file(conn, human), _file(conn, Path(made.path))]
    got = json.loads(tools.TOOLS["contract_diff"].handler(
        conn, {"human_file_id": ids[1], "machine_file_id": ids[2]}, _ctx(*ids)))
    assert got["加工要求"]["只在人工那份"] == ["磨边：精磨四边；"]
    assert "合同的订货时间" in got["程序本来就怎么做"] and "本厂资料里配了的" in got
    evidence = got["人工那几行在原件里"]
    assert evidence[0]["人工那一行"] == "磨边：精磨四边；" and evidence[0]["像几成"] > 0.5, evidence
    assert "参数缺失" in tools.TOOLS["contract_diff"].handler(conn, {"human_file_id": ids[1]}, _ctx())


# ---------------------------------------------------------------- ② 试转

def test_bad_drafts_stop_the_trial_before_any_model_call(conn, tmp_path, fake_model) -> None:
    fid = _file(conn, _source(tmp_path), "base_sheet")
    said = tools.TOOLS["rule_trial"].handler(
        conn, {"drafts": [{"rule_id": "shipped:fmt-x", "title": "t", "body": "b"}], "file_ids": [fid]}, _ctx())
    assert "草稿交不上" in said and fake_model == []


def test_a_trial_without_drafts_converts_with_the_rules_as_they_are(conn, tmp_path, fake_model) -> None:
    """2026-11-01「优化转换规则」：drafts 留空 = 照现有规则转一份（没有明言大脑转出的那份时先这样转），
    不回归、不查样本原话，转出来的文件不登记；确认卡上说照现有规则转。"""
    fid = _file(conn, _source(tmp_path), "base_sheet")
    ctx = _ctx()
    said = tools.TOOLS["rule_trial"].handler(conn, {"file_ids": [fid]}, ctx)
    lines = said.splitlines()
    assert lines[0].startswith("照现有规则转了一份《加工承揽合同") and lines[0].endswith("没存进库。"), said
    assert not any(x.startswith(("草稿：", "样本", "带着样本原话")) for x in lines), said
    assert len(fake_model) == 1 and ctx.outputs[0]["note"] == "照现有规则转的，没存进库"
    assert "_照现有规则_" in ctx.outputs[0]["name"]
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    told = tools.TOOLS["rule_trial"].brief(conn, {"file_ids": [fid]}, ctx)
    assert told.said == (f"照现有规则把《下单资料.txt》（底单，编号 {fid}）转成加工承揽合同（附明细表），"
                         "转出来的文件不存进库。")
    assert not told.lines and [r.name for r in told.rows] == ["原件", "转成哪种"]


def test_rule_trial_converts_compares_and_regresses_against_saved_samples(conn, tmp_path, fake_model,
                                                                         monkeypatch) -> None:
    trial.forget_baselines()
    source = _source(tmp_path)
    human = _human(tmp_path, source, monkeypatch)
    src_id, human_id = _file(conn, source, "base_sheet"), _file(conn, human)
    ctx = _ctx(src_id, human_id)
    draft = {"title": "磨边照原件写", "body": DRAFT_WORDS + "，例如信义原片", "feature": "format", "layout": "contract"}

    told = tools.TOOLS["rule_trial"].brief(conn, {"drafts": [draft], "human_file_id": human_id}, ctx)
    assert told.said.startswith("按 1 份草稿规则把《下单资料.txt》") and "草稿不进规则库" in told.said
    assert told.lines[0] == "新加「磨边照原件写」"
    # 原件不写就是这段对话里放进来的那几份（去掉员工开的那份），同 handler
    assert [r.name for r in told.rows] == ["原件", "转成哪种", "员工开的那份"] and "员工开的" in told.rows[2].value

    said = tools.TOOLS["rule_trial"].handler(conn, {"drafts": [draft], "human_file_id": human_id}, ctx)
    lines = said.splitlines()
    assert lines[0].startswith("按草稿试转了一份《加工承揽合同") and lines[0].endswith("没存进库。"), said
    assert lines[1] == "草稿：新加「磨边照原件写」。"
    assert "和员工那份比：差 0 处（逐片对上 1 片，加工要求一样的 2 行）。" in lines, "按草稿转出来的有了磨边那一行"
    assert "带着样本原话的（新加「磨边照原件写」）：信义原片。" in lines
    assert "样本库里还没有别的加工承揽合同样本，这一次没回归。" in lines
    for marker in ("复查", "请", "再试", "需人工", "模型认", "可能不准"):
        assert marker not in said, f"试转的结果印在确认卡上，只说结果：{marker}"
    assert len(ctx.outputs) == 1 and ctx.outputs[0]["file_id"] is None
    assert Path(ctx.outputs[0]["path"]).parent == trial.out_dir()
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 2, "试转的产物不登记"

    # 存一份别的单当样本，再试一次：拿它回归
    other = _source(tmp_path, "别的单.txt", SOURCE.replace("信义原片", "南玻原片"))
    other_human = _human(tmp_path, other, monkeypatch, "别的单员工开的.xlsx")
    o_src, o_human = _file(conn, other, "base_sheet"), _file(conn, other_human)
    add = tools.TOOLS["rule_sample_add"]
    told = add.brief(conn, {"file_ids": [o_src], "human_file_id": o_human, "title": "别的单", "notes": "含税含运"}, _ctx())
    assert told.said == (f"存一份规则样本「别的单」：原件《别的单.txt》（底单，编号 {o_src}），"
                         f"员工开的《别的单员工开的.xlsx》（合同，编号 {o_human}），单据是加工承揽合同（附明细表）。")
    assert ("临时信息", "含税含运") in [(r.name, r.value) for r in told.rows], "临时信息那一行不许丢"
    said = add.handler(conn, {"file_ids": [o_src], "human_file_id": o_human, "title": "别的单"}, _ctx())
    assert said.startswith("已记下「别的单」"), said
    listed = json.loads(tools.TOOLS["rule_sample_list"].handler(conn, {}))["样本"]
    assert len(listed) == 1 and listed[0]["原件"] == [f"#{o_src}「别的单.txt」"]

    said = tools.TOOLS["rule_trial"].handler(conn, {"drafts": [draft], "human_file_id": human_id}, ctx)
    lines = said.splitlines()
    at = next(i for i, x in enumerate(lines) if x.startswith("样本#"))
    assert lines[at].endswith("「别的单」：照现有规则和员工那份差 1 处，照草稿差 0 处；新冒出来 0 处，修好了 1 处："), said
    assert lines[at + 1] == "- 修好了：加工要求只在人工那份：磨边：精磨四边；"

    sid = listed[0]["编号"]
    assert tools.TOOLS["rule_sample_delete"].brief(conn, {"ids": [sid]}, None).said == \
        f"删规则样本「别的单」（编号 {sid}），原件与员工开的那份文件不动。"
    assert tools.TOOLS["rule_sample_delete"].handler(conn, {"ids": [sid]}).startswith("已删除 1 份样本")


def test_samples_of_the_same_order_are_not_used_to_regress_itself(conn, tmp_path, fake_model, monkeypatch) -> None:
    trial.forget_baselines()
    source = _source(tmp_path)
    human = _human(tmp_path, source, monkeypatch)
    src_id, human_id = _file(conn, source, "base_sheet"), _file(conn, human)
    rule_learn_tools.rule_sample_add(conn, {"file_ids": [src_id], "human_file_id": human_id, "title": "这一单"})
    said = tools.TOOLS["rule_trial"].handler(
        conn, {"drafts": [{"title": "t", "body": DRAFT_WORDS}], "file_ids": [src_id], "human_file_id": human_id},
        _ctx())
    assert "样本库里还没有别的加工承揽合同样本，这一次没回归。" in said.splitlines(), said


def test_a_sample_library_that_cannot_be_listed_says_so_instead_of_none(monkeypatch) -> None:
    """样本库整个列不出来时那一行原先照一份样本的样子拼，印成「样本：照现有规则和员工那份差 None 处……」。"""
    assert rule_learn_tools._regress_lines({"样本库": "从公司库读知识页没成。"}) == [   # noqa: SLF001
        "样本库读不出来：从公司库读知识页没成。"]


# ---------------------------------------------------------------- ④ skill_check 查样本原话

def test_skill_check_points_out_words_copied_from_the_files_in_this_chat(conn, tmp_path, monkeypatch) -> None:
    from bll.rules import audit

    monkeypatch.setattr(audit, "run", lambda *a, **k: audit.Audit(ok=False, note="假的体检没跑"))
    fid = _file(conn, _source(tmp_path), "base_sheet")
    got = json.loads(tools.TOOLS["skill_check"].handler(
        conn, {"title": "原片写法", "body": "原片只写品牌，例如信义原片", "feature": "format", "layout": "contract"},
        _ctx(fid)))
    assert got["带着样本原话的"] == ["信义原片"] and "〈原片品牌〉" in got["带着样本原话的·说明"]
    plain = json.loads(tools.TOOLS["skill_check"].handler(
        conn, {"title": "原片写法", "body": "原片只写品牌", "feature": "format", "layout": "contract"}, _ctx(fid)))
    assert "带着样本原话的" not in plain


def test_a_trial_says_when_a_draft_title_keeps_it_away_from_the_wording_step() -> None:
    """规则标题决定转换时交给哪一步：管加工要求那几行的草稿，标题里没有「加工要求」就只在填表那一步带，
    整理写法那一步看不到它，试转多少次那一处都不会变（2026-11-02 真模型跑组10，同一处试了四次）。"""
    from bll.knowledge.model import Page
    from bll.rules.drafts import Edit

    def edit(title: str, body: str, action: str = "add") -> Edit:
        return Edit(action=action, page=Page(slug="d", title=title, body=body, kind="rule", feature="format"),
                    label=f"新加『{title}』")

    wrong = edit("中空那一行胶深写「结构胶深〈N〉mm」", "加工要求里「中空：」那一行，胶深写成「结构胶深〈N〉mm」。")
    right = edit("加工要求：中空那一行胶深写法", "加工要求里「中空：」那一行，胶深写成「结构胶深〈N〉mm」。")
    config = edit("玻璃配置：中空层写法", "产品名称里中空层写「12Ar」。")
    other = edit("需方怎么认", "需方认开票资料上那一家。")
    said = rule_learn_tools._routing_notes("contract", [wrong, right, config, other])     # noqa: SLF001
    assert len(said) == 1 and "「中空那一行胶深写「结构胶深〈N〉mm」」" in said[0], said
    assert "那一步看不到这一条" in said[0]
    assert rule_learn_tools._routing_notes("detail", [wrong]) == [], "订货明细没有加工要求那一栏，不分这两步"  # noqa: SLF001
    assert rule_learn_tools._routing_notes("contract", [edit("x", "加工要求", action="close")]) == []  # noqa: SLF001
