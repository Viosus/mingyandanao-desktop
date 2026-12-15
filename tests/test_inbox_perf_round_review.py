"""AI 收件箱后台一轮：2026-10-04 复核捞出的三处（`tests/test_inbox_perf_round.py` 的补充）。

- 读文件那段时间人在页签上填了一项（`answers.fill` 不叫 recheck）：后台读完交的结论必须带着它，
  不许拿读之前那份答案把它盖回「缺」——读后存下了东西（再算一遍）与只打 `|retry` 记号两条路都锁；
- `CustomerNames` 作废之后重读时抛了：不许留着「已经换过代」的旧写法表，下一次用时照样重读；
- 判模型能不能用时抛了：不读、不抛（2026-10-15 起「AI 这次没读：原因」那一句不说了，界面上不说 AI 怎么干的活）。

库是临时 SQLite（`tests/inbox_builders`），模型全是假的，一次网络都不连。
"""

from __future__ import annotations

import json

import pytest

from bll.ai import availability
from bll.inbox import ai_read, answers, evidence, service
from bll.inbox.checklist import MANUAL, MISSING
from tests.test_inbox_perf_round import _round, _seven
from tests.every_row import every_row


def _missing_key(conn, oid) -> str:
    res = service.evaluate(conn, oid)
    keys = [r.spec.key for r in res.items if r.status == MISSING]
    assert keys, "造的这一单得有一项是缺的"
    return keys[0]


def _status(res, key):
    return next(r.status for r in res.items if r.spec.key == key)


@every_row("stored", [True, False], ids=["读后存下了东西", "一时没成只打记号"])
def test_an_answer_typed_during_the_read_survives_the_rounds_last_result(tmp_path, monkeypatch, stored):
    conn, oid, _loose = _seven(tmp_path)
    key = _missing_key(conn, oid)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    typed: list = []

    def read_one(*a, **k):
        if not typed:                                   # 人在读的这段时间里填了一格
            answers.fill(conn, oid, key, "人工填的")
            typed.append(1)
        if stored:
            return ai_read.FileFacts(ok=False, note="没按格式回答")
        return ai_read.FileFacts(ok=False, note="连不上", retry=True)

    monkeypatch.setattr(ai_read, "read_one", read_one)
    evs = [v for k, v in _round(conn, oid) if k == "ev"]
    assert typed and len(evs) == 2
    assert _status(evs[0], key) == MISSING              # 读之前那一份
    assert _status(evs[-1], key) == MANUAL              # 最后交出去的那一份带着人刚填的
    assert _status(evs[-1], key) == _status(service.evaluate(conn, oid), key)
    if not stored:
        assert evs[-1].fingerprint == evs[0].fingerprint + "|retry"   # 记号照旧


def test_nothing_typed_during_a_transient_read_still_reuses_the_first_result(tmp_path, monkeypatch):
    conn, oid, _loose = _seven(tmp_path)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(ai_read, "read_one", lambda *a, **k: ai_read.FileFacts(ok=False, note="连不上", retry=True))
    evs = [v for k, v in _round(conn, oid) if k == "ev"]
    assert len(evs) == 2 and evs[1].items is evs[0].items    # 草稿没变：不再算，只换记号


def test_refresh_drafts_says_whether_anything_moved(tmp_path):
    conn, oid, _loose = _seven(tmp_path)
    data = evidence.load(conn, oid)
    assert evidence.refresh_drafts(conn, data) is False
    answers.fill(conn, oid, "salesman", "王五")
    assert evidence.refresh_drafts(conn, data) is True
    assert data.answers == answers.load(conn, oid)
    assert evidence.refresh_drafts(conn, data) is False


def test_refresh_drafts_keeps_what_it_has_when_the_read_fails(tmp_path, monkeypatch):
    conn, oid, _loose = _seven(tmp_path)
    answers.fill(conn, oid, "salesman", "王五")
    data = evidence.load(conn, oid)
    before = dict(data.answers)

    def broken(*a, **k):
        raise RuntimeError("库断了")
    monkeypatch.setattr(evidence, "_drafts", broken)
    assert evidence.refresh_drafts(conn, data) is False
    assert data.answers == before


def test_customer_names_retry_after_a_failed_reload(tmp_path, monkeypatch):
    from bll.store import customer_overview

    conn, _oid, _loose = _seven(tmp_path)
    names = evidence.CustomerNames(conn)
    assert names.match("鲁冠") == ["鲁冠"]
    conn.execute("UPDATE customers SET aliases_json = ? WHERE name = '山东冠鲁玻璃有限公司'",
                 (json.dumps(["山东冠鲁玻璃", "鲁冠"], ensure_ascii=False),))
    conn.commit()
    evidence.forget_customer_names()
    real = customer_overview._customer_variants          # noqa: SLF001
    fails = [1]

    def flaky(c):
        if fails:
            fails.pop()
            raise RuntimeError("一时读不出")
        return real(c)
    monkeypatch.setattr(customer_overview, "_customer_variants", flaky)
    with pytest.raises(RuntimeError):
        names.match("鲁冠")
    assert "山东冠鲁玻璃有限公司" in names.match("鲁冠")     # 没拿旧表顶着：下一次用时重读到了新别名


def test_llm_check_that_raises_skips_reading_without_a_word(tmp_path, monkeypatch):
    conn, oid, _loose = _seven(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("配置坏了")
    monkeypatch.setattr(availability, "llm_available", boom)
    monkeypatch.setattr(ai_read, "read_order", lambda *a, **k: pytest.fail("判不出能不能用就不读"))
    got = _round(conn, oid)
    said = [v for k, v in got if k == "said"]
    assert said == [""]                                       # 上一回挂着的那句清掉，这一回什么都不说
