"""AI 收件箱：工厂能不能做由 AI 照知识库判（2026-10-15 用户「工厂能不能做是要看知识库中的内容的」→
「先用 AI 读知识库直接判的方法，这个方法比较耗 token，后续如果费用过高再想怎么改进」）。

钉住的口径（`bll/inbox/capability_ai.py` 文件头）：
- 程序整理产品（同名并一种）、最长边 / 最短边、加工要求；只挑公司共享、已确认的知识页（规则、国标全文、个人页不带）；
- 界面线程那条 evaluate 只查这一单存着的判断（一单一份）、不调模型、不读知识库；没判过的写「判断不了」（2026-10-15 起不带「（AI 还没按知识库判）」）；
- 闸门：产品认得、依据逐字在知识页里、数在知识页或这一单里，站不住的降成判断不了，漏判的补成判断不了；
- **判过的一单只在文件夹里出现它没见过的文件时重判**（2026-10-15 用户「每次重判token消耗感觉很严重」）：补答、
  知识库改页、AI 重读都不重判；新文件还没读完先不判；读完了交给模型的那一段一个字没变就不问模型；人点「让 AI 读一遍」整单重判；
- 一时没判成的不存、打 `|retry`。
全程假模型、临时库。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.ai import availability, llm_client  # noqa: E402
from bll.ai.llm_client import ChatResult, LlmError  # noqa: E402
from bll.inbox import capability_ai, policy, service  # noqa: E402
from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, new_db  # noqa: E402

_PLANT = ("尺寸单位毫米。\n- 平钢化炉：长 400～22000，宽不超过 3600。\n"
          "- 中空线：能做三玻两腔、能充氩气。\n- 厂里没有：水刀。没有自有镀膜线，要先钢化后镀膜的外协。")


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    yield
    policy.reset_cache()


def _pages(body=_PLANT, **kw):
    base = dict(slug="plant", title="设备与加工能力", body=body, id="db:1", kind="doc", feature="any",
                status="confirmed", owner="")
    base.update(kw)
    return [Page(**base)]


def _order(tmp_path, rows=(("6钢+12A+6钢", 2500, 4000), ("6钢+12A+6钢", 1200, 2400), ("8钢化", 900, 1500))):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="1、精磨四边")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, list(rows))
    return conn, oid


def _evaluate(conn, oid):
    return service.evaluate(conn, oid, model_evidence=[], plant={})


def _prep(conn, oid, pages=None, *, settings=None, model_evidence=()):
    """后台判之前那一步（`InboxWorker._capability` 同一条路）：交给模型的那一份（`Job`）与这一单的行。"""
    from bll.inbox import evidence

    settings = settings or inbox_settings()
    res = service.evaluate(conn, oid, model_evidence=None if model_evidence is None else list(model_evidence),
                           plant={}, settings=settings)
    data = evidence.load(conn, oid)
    job = capability_ai.prepare(data, res.items, res.products, settings, pages=pages, said=res.requirements)
    return job, data


def _job(conn, oid, pages=None, **kw):
    return _prep(conn, oid, pages, **kw)[0]


class _Fake:
    """判工厂能不能做的那一问回 `answer`（`prompts` 只记这一问）；读文件那一问回空（后台那一轮也会读文件）。"""

    def __init__(self, answer, error=None):
        self.answer = answer
        self.error = error
        self.prompts: list[str] = []

    def __call__(self, messages, **kw):
        text = messages[-1]["content"]
        if "【本厂资料】" not in text:
            return ChatResult(content=json.dumps({"items": []}), finish_reason="stop")
        if "【参数表" in text:
            # 工艺审核那一问（2026-10-19，`process_review.extract`：知识库每变一次读一次参数表）：这里只数判产品的那一问
            return ChatResult(content=json.dumps({"values": []}), finish_reason="stop")
        self.prompts.append(text)
        if self.error is not None:
            raise self.error
        return ChatResult(content=json.dumps(self.answer, ensure_ascii=False), finish_reason="stop")


def _install(monkeypatch, answer, error=None):
    fake = _Fake(answer, error)
    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return fake


_ANSWER = {"products": [
    {"product": "6钢+12A+6钢", "verdict": "外协",
     "reasons": [{"why": "最短边 2500 不超过 3600，但最长边 4000 也在 22000 以内", "quote": "宽不超过 3600"}]},
    {"product": "8钢化", "verdict": "能做", "reasons": [{"why": "尺寸在钢化炉范围内", "quote": "长 400～22000"}]}]}


# ======================================================================= 程序整理那一半

def test_no_products_or_no_knowledge_is_said_and_no_model_is_asked(tmp_path, monkeypatch):
    fake = _install(monkeypatch, _ANSWER)
    conn = new_db(tmp_path)
    oid = add_order(conn)
    res = _evaluate(conn, oid)
    assert res.capability.summary == "没有产品明细，判断不了" and not res.capability_pending
    assert _job(conn, oid, _pages()) is None
    conn2, oid2 = _order(tmp_path / "b")
    got = _board_round(conn2, oid2, monkeypatch, [])
    assert all(v.capability.summary == capability_ai.NO_KNOWLEDGE_SAID for k, v in got if k == "ev")
    assert _evaluate(conn2, oid2).capability.summary == capability_ai.NO_KNOWLEDGE_SAID     # 界面线程说的一样
    assert not fake.prompts
    # 知识库补上了：上一次「知识库里没有」的那一单照「没判过」判
    got = _board_round(conn2, oid2, monkeypatch, _pages())
    assert len(fake.prompts) == 1 and [v for k, v in got if k == "ev"][-1].capability.chip == "外协 1 种"


def test_pending_until_judged_and_the_payload_is_prepared_by_the_program(tmp_path):
    conn, oid = _order(tmp_path)
    res = _evaluate(conn, oid)
    assert res.capability.summary == capability_ai.NOT_YET and res.capability_pending
    job = _job(conn, oid, _pages())
    assert job.products == ["6钢+12A+6钢", "8钢化"] and job.lines == {"6钢+12A+6钢": 2, "8钢化": 1}
    assert "最长边 4000，最短边 1200，短边最大 2500" in job.payload
    assert "加工：" in job.payload and "精磨四边" in job.payload            # 加工要求的值与原文都在
    assert "宽不超过 3600" in job.knowledge
    assert res.chip()[0] != "需外协"                                        # 没判过不上卡片


def test_only_shared_confirmed_knowledge_pages_go_in(tmp_path):
    conn, oid = _order(tmp_path)
    pages = _pages() + [
        Page(slug="mine", title="我自己的", body="个人页内容甲", id="db:2", owner="czxx"),
        Page(slug="todo", title="待确认的", body="待确认内容乙", id="db:3", status="pending"),
        Page(slug="rule", title="一条规则", body="规则内容丙", id="db:4", kind="rule"),
        Page(slug="ref", title="国标", body="国标内容丁", id="db:5", kind="reference"),
    ]
    job = _job(conn, oid, pages)
    for word in ("个人页内容甲", "待确认内容乙", "规则内容丙", "国标内容丁"):
        assert word not in job.knowledge
    assert job.pages == ["设备与加工能力"]


def test_the_key_changes_only_when_what_the_model_sees_changes(tmp_path):
    conn, oid = _order(tmp_path)
    key = _job(conn, oid, _pages()).key
    assert _job(conn, oid, _pages()).key == key
    assert _job(conn, oid, _pages(body=_PLANT + "\n- 弯钢化炉：没有。")).key != key
    add_file(conn, oid, "补充.xls", doc_kind="material_list")
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm, qty)"
                 " VALUES(1, 'BL-9', '6钢+12A+6钢', 3000, 3000, 1)")
    conn.commit()
    assert _job(conn, oid, _pages()).key != key


# ======================================================================= 问模型与闸门

def test_judged_once_stored_and_shown(tmp_path, monkeypatch):
    fake = _install(monkeypatch, _ANSWER)
    conn, oid = _order(tmp_path)
    job, data = _prep(conn, oid, _pages())
    record, why, transient = capability_ai.judge(job, inbox_settings())
    assert not why and not transient and record["ok"]
    assert capability_ai.store(conn, oid, capability_ai.finish(record, job, data), inbox_settings())
    after = _evaluate(conn, oid)
    cap = after.capability
    assert not after.capability_pending and after.capability_ok
    assert cap.summary.startswith("部分外协（1 种产品）") and cap.chip == "外协 1 种"
    assert [(g.config, g.status, g.lines) for g in cap.groups] == [("6钢+12A+6钢", OUTSOURCE, 2), ("8钢化", OK, 1)]
    assert "（依据：宽不超过 3600）" in cap.groups[0].reasons[0]
    # 「工厂能不能做是 AI 按知识库判的，需人工核对；用到的公司知识：…」那一句 2026-10-15 删了（铁律 12 延伸），
    # 用到哪几页照存在记录里
    assert not any("AI" in n or "需人工核对" in n for n in after.notes), after.notes
    assert "设备与加工能力" in " ".join(str(x) for x in (after.capability_record or {}).get("pages") or [])
    assert "【本厂资料】" in fake.prompts[0] and "最长边" in fake.prompts[0]


def test_the_gate_drops_what_does_not_stand(tmp_path):
    conn, oid = _order(tmp_path)
    job = _job(conn, oid, _pages())
    kept, dropped = capability_ai.gate({"products": [
        {"product": "6钢+12A+6钢", "verdict": "外协",
         "reasons": [{"why": "钢化炉宽不超过 3800", "quote": "宽不超过 3600"},          # 3800 哪儿都没有
                     {"why": "超宽", "quote": "钢化炉最大 3000"}]},                   # 原文里找不到
        {"product": "别的玻璃", "verdict": "能做", "reasons": []},                     # 不是这一单的产品
    ]}, job)
    by = {k["product"]: k for k in kept}
    assert by["6钢+12A+6钢"]["verdict"] == UNKNOWN                 # 一条站得住的依据都没有：降成判断不了
    # 漏判的那一种：判断不了，理由格空着（2026-10-15 起不写「AI 没判这一种」）
    assert by["8钢化"]["verdict"] == UNKNOWN and by["8钢化"]["reasons"][0]["why"] == ""
    assert any("3800" in d for d in dropped) and any("找不到" in d for d in dropped)
    assert any("不是这一单的产品" in d for d in dropped)


def test_unknown_without_a_quote_is_kept_as_said(tmp_path):
    conn, oid = _order(tmp_path)
    job = _job(conn, oid, _pages())
    kept, dropped = capability_ai.gate({"products": [
        {"product": "8钢化", "verdict": "判断不了", "reasons": [{"why": "本厂资料里没写单片钢化的厚度范围", "quote": ""}]},
        {"product": "6钢+12A+6钢", "verdict": "要确认",
         "reasons": [{"why": "要跟车间确认", "quote": "平钢化炉：长 400～22000"}]}]}, job)
    by = {k["product"]: k for k in kept}
    assert by["8钢化"]["reasons"][0]["why"].startswith("本厂资料里没写") and by["6钢+12A+6钢"]["verdict"] == CONFIRM
    assert not dropped


def test_a_transient_failure_is_not_stored(tmp_path, monkeypatch):
    _install(monkeypatch, {}, error=LlmError("连不上模型服务"))
    conn, oid = _order(tmp_path)
    job = _job(conn, oid, _pages())
    record, why, transient = capability_ai.judge(job, inbox_settings())
    assert record is None and transient and "连不上" in why


def test_code_defaults_match_the_template():
    """升级机器读不到新增配置段那个坑：代码层缺省与模板同值。"""
    from bll.config import load_template_yaml
    from bll.inbox.config import INBOX_DEFAULTS

    assert capability_ai.DEFAULTS == INBOX_DEFAULTS["capability"] == load_template_yaml("inbox")["capability"]


def test_disabled_in_settings_judges_nothing(tmp_path):
    conn, oid = _order(tmp_path)
    settings = inbox_settings({"capability": {"enabled": False}})
    res = service.evaluate(conn, oid, model_evidence=[], plant={}, settings=settings)
    assert res.capability is None and res.capability_record is None and not res.capability_pending


# ======================================================================= 后台那一轮

def _board_round(conn, oid, monkeypatch, pages, *, read_again=False):
    """后台跑一单（SYNC），知识页照 `pages`（打桩 `_knowledge_pages`）。返回发出来的 (信号, 值)。
    `read_again`：人点了「让 AI 读一遍」（`include_old`）。"""
    from activity import inbox_board

    monkeypatch.setattr(inbox_board, "SYNC", True)
    monkeypatch.setattr(inbox_board.InboxWorker, "_knowledge_pages", lambda self, c: pages)
    w = inbox_board.InboxWorker([oid], known={}, force=[oid], include_old=[oid] if read_again else ())
    got: list = []
    w.evaluated.connect(lambda o, r: got.append(("ev", r)))
    w.ai_said.connect(lambda o, s: got.append(("said", s)))
    w.retried.connect(lambda o: got.append(("retry", o)))
    monkeypatch.setattr("bll.store.db.connect", lambda *a, **k: _NoClose(conn))
    w.start()
    return got


class _NoClose:
    def __init__(self, conn):
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    def close(self):
        pass


def test_the_background_round_judges_once_and_then_reuses(tmp_path, monkeypatch):
    fake = _install(monkeypatch, _ANSWER)
    conn, oid = _order(tmp_path)
    got = _board_round(conn, oid, monkeypatch, _pages())
    results = [v for k, v in got if k == "ev"]
    assert results[-1].capability.chip == "外协 1 种" and len(fake.prompts) == 1
    got = _board_round(conn, oid, monkeypatch, _pages())
    assert len(fake.prompts) == 1                                         # 判过了：不再问模型
    assert [v for k, v in got if k == "ev"][-1].capability.chip == "外协 1 种"


def test_a_transient_failure_in_the_round_marks_retry(tmp_path, monkeypatch):
    _install(monkeypatch, {}, error=LlmError("连不上模型服务"))
    conn, oid = _order(tmp_path)
    got = _board_round(conn, oid, monkeypatch, _pages())
    marks = [v.fingerprint for k, v in got if k == "ev"]
    assert marks[-1].endswith("|retry") and ("retry", oid) in got
    # 「工厂能不能做这次没判成：…」那一句 2026-10-15 删了（讲 AI 那一步的）；记号与冷却照旧
    assert not any(k == "said" and ("没判成" in v or "AI" in v) for k, v in got)


# ======================================================================= 加工要求原句（2026-10-15 真跑补的）

def test_requirement_sentences_from_the_read_must_be_verbatim():
    """读文件时模型另抄的加工要求原句：逐字在原文里、不长、不重复、不是占位话才收。"""
    from bll.inbox import ai_read

    src = "2、8钢化+1.52PVB+8钢化 异形，K1 1800×1200 3片，需水刀切割圆弧\n3、6Low-E钢化单片，先钢化后镀膜"
    kept, dropped = ai_read.gate_requirements(
        ["8钢化+1.52PVB+8钢化 异形，K1 1800×1200 3片，需水刀切割圆弧", "先钢化后镀膜", "先钢化后镀膜",
         "需要激光切割", "未提供", "备注：" + "边部倒角" * 30, 7], src + chr(10) + "备注：" + "边部倒角" * 30)
    assert kept == ["8钢化+1.52PVB+8钢化 异形，K1 1800×1200 3片，需水刀切割圆弧", "先钢化后镀膜"]
    assert any("找不到" in d for d in dropped) and any("太长" in d for d in dropped)
    assert ai_read.gate_requirements("不是列表", src) == ([], [])
    facts = ai_read.FileFacts(ok=True, requirements=kept)
    assert ai_read.FileFacts.from_dict(facts.to_dict()).requirements == kept
    assert "requirements" not in ai_read.FileFacts(ok=True).to_dict()       # 老记录的样子不变


def test_read_one_keeps_the_requirement_sentences(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from bll.inbox import ai_read, checklist

    text = "某幕墙公司\n2、8钢化+1.52PVB+8钢化 异形，需水刀切割圆弧\n包装：木箱"
    monkeypatch.setattr(ai_read, "_source_full", lambda *a, **k: (text, False, "", False, "", ""))

    def fake(messages, **kw):
        assert "requirements" in messages[-1]["content"]
        return ChatResult(content=json.dumps({"items": [{"key": "shape", "value": "是（附图纸）", "quote": "异形"}],
                                              "requirements": ["需水刀切割圆弧", "编出来的一句"]},
                                             ensure_ascii=False), finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    data = SimpleNamespace(files=[], contracts=[], lists=[], sheets=[], lines=[], task_lines=[])
    facts = ai_read.read_one(None, data, {"id": 1}, checklist.load_specs(inbox_settings()), inbox_settings())
    assert facts.ok and facts.requirements == ["需水刀切割圆弧"]
    assert any("编出来的一句" in d for d in facts.dropped)


def test_the_judge_sees_the_sentences_and_not_the_packaging(tmp_path):
    """2026-10-15 真跑：「需水刀切割圆弧」「先钢化后镀膜」只写在一份文字下单资料里，模型只看得到「是否异形：是」，判不出外协；
    包装（铁架）它又当成加工去对知识库，判成判断不了。"""
    from bll.inbox import ai_read, facts_store

    conn, oid = _order(tmp_path)
    fid = add_file(conn, oid, "下单资料.txt", kind="txt")
    row = conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone()
    facts = ai_read.FileFacts(items=[{"key": "shape", "value": "是（附图纸）", "quote": "8钢化 异形"},
                                     {"key": "packaging", "value": "铁架裸片", "quote": "包装：铁架、裸片"}],
                              ok=True, rev=ai_read.READER_REV, requirements=["需水刀切割圆弧", "先钢化后镀膜"])
    assert facts_store.put(conn, ai_read.fact_key(dict(row)), facts.to_dict(), model="test", spec_version=1)
    res = service.evaluate(conn, oid, plant={})
    assert res.requirements == ["需水刀切割圆弧", "先钢化后镀膜"]
    job = _job(conn, oid, _pages(), model_evidence=None)
    payload = job.payload
    assert "【文件里写这些加工要求的原句】" in payload
    assert "需水刀切割圆弧" in payload and "先钢化后镀膜" in payload and "8钢化 异形" in payload
    assert "铁架" not in payload and "包装" not in payload
    key = job.key
    facts.requirements = ["需水刀切割圆弧"]
    facts_store.put(conn, ai_read.fact_key(dict(row)), facts.to_dict(), model="test", spec_version=1)
    assert _job(conn, oid, _pages(), model_evidence=None).key != key


def test_a_reason_that_is_an_essay_is_not_a_reason(tmp_path):
    """2026-10-15 真跑：思考链关着时 flash 把两千多字的推理写进 why。"""
    conn, oid = _order(tmp_path)
    job = _job(conn, oid, _pages())
    kept, dropped = capability_ai.gate({"products": [
        {"product": "8钢化", "verdict": "能做",
         "reasons": [{"why": "重新审视：" + "长边在范围内。" * 40, "quote": "长 400～22000"}]}]}, job)
    assert kept[1]["verdict"] == UNKNOWN and any("太长" in d for d in dropped)


def test_a_long_verbatim_quote_up_to_the_cap_is_kept(tmp_path):
    """2026-10-15 真跑：模型抄一整句一百来字的本厂资料当依据，逐字对得上，原先 80 字一刀切丢了。"""
    body = _PLANT + "\n- 钢化参数：" + "，".join(f"{n}mm 加热 {n * 30}～{n * 35} 秒" for n in range(4, 13))
    conn, oid = _order(tmp_path)
    job = _job(conn, oid, _pages(body=body))
    quote = "钢化参数：" + "，".join(f"{n}mm 加热 {n * 30}～{n * 35} 秒" for n in range(4, 12))
    assert 80 < len(quote.replace(" ", "")) <= 150
    kept, dropped = capability_ai.gate({"products": [
        {"product": "8钢化", "verdict": "能做", "reasons": [{"why": "有 8mm 的钢化参数", "quote": quote}]}]}, job)
    assert kept[1]["verdict"] == OK and not dropped


def test_the_product_verdict_is_the_worst_reason_that_stands(tmp_path):
    """2026-10-15 真跑：flash 写了一条「先钢化后镀膜要外协」，这种产品的结论却交「要确认」。结论由程序按理由算。"""
    conn, oid = _order(tmp_path)
    job, data = _prep(conn, oid, _pages())
    kept, dropped = capability_ai.gate({"products": [
        {"product": "6钢+12A+6钢", "verdict": "要确认", "reasons": [
            {"verdict": "能做", "why": "尺寸在钢化炉范围内", "quote": "长 400～22000"},
            {"verdict": "外协", "why": "要先钢化后镀膜", "quote": "要先钢化后镀膜的外协"}]},
        {"product": "8钢化", "reasons": [
            {"verdict": "能做", "why": "尺寸在钢化炉范围内", "quote": "长 400～22000"},
            {"verdict": "外协", "why": "要水刀切割", "quote": "厂里有水刀"}]},          # 核不上
    ]}, job)
    by = {k["product"]: k for k in kept}
    assert by["6钢+12A+6钢"]["verdict"] == OUTSOURCE
    # 说得更重的那一条核不上：不许落到「能做」
    assert by["8钢化"]["verdict"] == UNKNOWN
    # 补的那一条「判断不了」理由格空着（2026-10-15 起不写「AI 给的依据核不上本厂资料」），为什么记在 dropped 里
    assert any(r["verdict"] == UNKNOWN and r["why"] == "" for r in by["8钢化"]["reasons"])
    assert any("找不到" in d for d in dropped) and any("最要紧的那一条" in d for d in dropped)
    record = {"ok": True, "products": kept, "dropped": dropped, "pages": job.pages}
    v = capability_ai.verdict_of(capability_ai.finish(record, job, data))
    first = next(g for g in v.groups if g.config == "6钢+12A+6钢")
    assert first.reasons == ["能做：尺寸在钢化炉范围内（依据：长 400～22000）",
                             "外协：要先钢化后镀膜（依据：要先钢化后镀膜的外协）"]
    assert v.chip == "外协 1 种"


def test_the_equipment_page_is_not_squeezed_out_by_matched_pages(tmp_path):
    """2026-10-15 真跑：对话那一档只有 3000 字，按命中词挑上的作业指导书排在「都适用」的页前面，
    「设备与加工能力」整页被挤掉，模型只能回「本厂资料里没写中空」。判工厂能不能做另给一档字数。"""
    conn, oid = _order(tmp_path)
    guides = [Page(slug=f"guide{i}", title=f"作业指导书{i}", body=f"钢化作业第 {i} 条：" + "注意事项。" * 180,
                   id=f"db:{i + 10}", kind="doc", feature="chat", status="confirmed", owner="",
                   match_terms=["钢"]) for i in range(3)]
    pages = guides + _pages()
    job = _job(conn, oid, pages)
    assert "设备与加工能力" in job.pages and not job.omitted
    small = inbox_settings({"capability": {"knowledge_chars": 1200}})
    omitted = _job(conn, oid, pages, settings=small).omitted
    assert omitted and all(t.startswith("作业指导书") or t == "设备与加工能力" for t in omitted)  # 说标题，不说编号


# ======================================================================= 一单存一份，只在有新文件时重判（2026-10-15 用户）

def _add_line(conn, oid, name, *, config="8钢化", w=1000, h=1500, created_at=None):
    """往这一单里放一份料单（一行）；`created_at` 给老日子 = 不在「近几天自动读」那个范围里（不用等 AI 读）。"""
    fid = add_file(conn, oid, name, doc_kind="material_list", created_at=created_at)
    add_material(conn, oid, fid, [(config, w, h)])
    return fid


def test_a_judged_order_is_not_judged_again_until_a_new_file_arrives(tmp_path, monkeypatch):
    """用户 2026-10-15「每次连库不要重新判……只有文件夹里新加了文件再重新判，已经判过的保存就行」。"""
    fake = _install(monkeypatch, _ANSWER)
    conn, oid = _order(tmp_path)
    _board_round(conn, oid, monkeypatch, _pages())
    assert len(fake.prompts) == 1
    # 又连了一次库、知识库改了一页：都不再问模型，照存着的那一份摆
    _board_round(conn, oid, monkeypatch, _pages())
    got = _board_round(conn, oid, monkeypatch, _pages(body=_PLANT + "\n- 弯钢化炉：没有。"))
    assert len(fake.prompts) == 1
    assert [v for k, v in got if k == "ev"][-1].capability.chip == "外协 1 种"
    res = _evaluate(conn, oid)
    assert not res.capability_pending and res.capability_ok
    assert not any("判的）" in n for n in res.notes)               # 2026-10-15 起什么时候判的不再说在说明里
    # 文件夹里新加了一份带新产品的料单：界面那条先照旧摆，后台重判一次
    fid = _add_line(conn, oid, "补充料单.xls", config="10钢化", created_at="2020-01-01 00:00:00")
    res = _evaluate(conn, oid)
    assert res.capability_pending and res.capability.chip == "外协 1 种"
    assert not any("判工厂能不能做之后才加的" in n for n in res.notes)   # 2026-10-15 起不说这一句
    _board_round(conn, oid, monkeypatch, _pages())
    assert len(fake.prompts) == 2 and "10钢化" in fake.prompts[-1]
    record = capability_ai.stored_for(conn, oid)
    assert fid in record["files"]
    # 假模型没判新的那一种（「10钢化」）：2026-10-22 起后台只拿这一种补问一次，补完不再问
    assert _evaluate(conn, oid).capability_pending
    _board_round(conn, oid, monkeypatch, _pages())
    part = fake.prompts[-1].split("【这一单的产品】", 1)[1].split("\n【", 1)[0]
    assert len(fake.prompts) == 3 and "10钢化" in part and "6钢+12A+6钢" not in part
    assert not _evaluate(conn, oid).capability_pending
    _board_round(conn, oid, monkeypatch, _pages())
    assert len(fake.prompts) == 3


def test_a_new_file_that_adds_nothing_costs_no_model_call(tmp_path, monkeypatch):
    """新文件读完了，交给模型的那一段一个字没变（同一种产品、尺寸没变长）：不问模型，只记下见过它。"""
    fake = _install(monkeypatch, _ANSWER)
    conn, oid = _order(tmp_path)
    _board_round(conn, oid, monkeypatch, _pages())
    before = capability_ai.stored_for(conn, oid)
    fid = add_file(conn, oid, "客户发的照片.jpg", kind="jpg", created_at="2020-01-01 00:00:00")
    assert _evaluate(conn, oid).capability_pending
    _board_round(conn, oid, monkeypatch, _pages())
    after = capability_ai.stored_for(conn, oid)
    assert len(fake.prompts) == 1                                       # 没问模型
    assert fid in after["files"] and after["judged_at"] == before["judged_at"]
    assert after["products"] == before["products"]
    assert not _evaluate(conn, oid).capability_pending


def test_a_new_file_still_being_read_is_waited_for(tmp_path, monkeypatch):
    """新文件还没读完（一时没读成、这一轮没轮到）：这一单判过的话先不判——判早了，读完那份就不会再判了。"""
    from activity import inbox_board
    from bll.inbox import evidence

    fake = _install(monkeypatch, _ANSWER)
    conn, oid = _order(tmp_path)
    _board_round(conn, oid, monkeypatch, _pages())
    fid = _add_line(conn, oid, "补充料单.xls", config="10钢化", created_at="2020-01-01 00:00:00")
    res = _evaluate(conn, oid)
    data = evidence.load(conn, oid)
    w = inbox_board.InboxWorker([oid], known={}, force=[oid])
    w._pages = _pages()                                              # noqa: SLF001 - 后台一轮读的那一份知识
    said = w._capability(conn, oid, data, res, inbox_settings(), {}, None, None, {}, True,  # noqa: SLF001
                         unsettled=(fid,))
    assert said == "" and len(fake.prompts) == 1
    assert fid not in capability_ai.stored_for(conn, oid)["files"]
    # 读完了（不再是 unsettled）：照新文件判
    w._capability(conn, oid, data, res, inbox_settings(), {}, None, None, {}, True)     # noqa: SLF001
    assert len(fake.prompts) == 2


def test_read_again_rejudges_the_whole_order(tmp_path, monkeypatch):
    """人点「让 AI 读一遍」（`include_old`）：没有新文件也整单重判（知识库改过之后要重判就点它）。"""
    fake = _install(monkeypatch, _ANSWER)
    conn, oid = _order(tmp_path)
    _board_round(conn, oid, monkeypatch, _pages())
    _board_round(conn, oid, monkeypatch, _pages(body=_PLANT + "\n- 弯钢化炉：没有。"), read_again=True)
    assert len(fake.prompts) == 2


def test_the_ui_thread_reads_one_stored_record_and_no_knowledge(tmp_path, monkeypatch):
    """界面线程那条 evaluate 只取这一单存着的那一份：不读知识库（原先每次 evaluate 都在界面线程上读本机快照、拼一遍提示词）。"""
    from bll.knowledge import sources

    conn, oid = _order(tmp_path)
    monkeypatch.setattr(sources, "load_pages", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该读知识库")))
    res = _evaluate(conn, oid)
    assert res.capability.summary == capability_ai.NOT_YET and res.capability_pending


def test_records_are_kept_apart_per_database(tmp_path, monkeypatch):
    """一单的判断按「哪个库 + 订单编号」存：换到别家库，同号订单不认别人那一份。"""
    from bll.store import db_identity

    monkeypatch.setattr(db_identity, "db_key", lambda: "aaaa")
    a = capability_ai.order_key(7)
    monkeypatch.setattr(db_identity, "db_key", lambda: "bbbb")
    assert capability_ai.order_key(7) != a and a.startswith(capability_ai.ORDER_PREFIX)

