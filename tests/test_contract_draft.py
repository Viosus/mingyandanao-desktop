"""收件齐了，后台先转一份合同草稿（`bll/formats/contract_draft`，2026-10-21，用户拍板「做，草稿不登记」）。

锁的是意图：
- 只在必答项齐了（齐了 / 只缺可不填的）时才算够；
- 转出来的草稿落本机缓存、**库里一行都不写**（不登记、不上云）；
- 同样的原件（编号、sha256、大小 + 版式）不再转、不再花钱；原件变了才重转，旧的换掉；
- 只转最近几天来过资料的单；人在这些原件之后自己转过 / 放过已制合同就不转；模型用不上就不转（人点「重新转」照实说原因）；
- 没转成也记一笔（同样的原件不再每一轮花钱），「重新转」照转；
- 参数在 formats.yaml 的 contract_draft 段，代码层同缺省。
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import contract_draft as cd  # noqa: E402
from tests.inbox_builders import add_file, add_order  # noqa: E402


class _Plan:
    def __init__(self, ok=True, note="", asks=()):
        self.ok, self.note, self.asks = ok, note, list(asks)
        self.factory, self.remembered, self.title, self.outsource_no = {}, {}, "加工承揽合同", ""


def _order(conn, no: str = "", *, customer="山东冠鲁玻璃", project="冠鲁（A地块）", order_date="2026-08-14") -> int:
    """一单，订单号是 `no`（2026-10-23 只用订单号：`orders.order_no`；空串 = 还没有订单号）。"""
    cur = conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
                       (no, customer, project, order_date))
    conn.commit()
    return int(cur.lastrowid)


@pytest.fixture
def db(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    path = str(tmp_path / "drafts.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    conn = real(path)
    yield conn
    conn.close()


@pytest.fixture
def model(monkeypatch, tmp_path):
    """假模型那一路：模型用得上、取件给本机文件、填表与落文件记次数。"""
    from bll.ai import availability, file_tools
    from bll.formats import any_export

    calls = {"plan": 0, "render": 0, "plans": [_Plan(asks=[("customer_tel", "需方电话", "")])], "render_ok": True}
    src = tmp_path / "下单资料.xlsx"
    src.write_bytes(b"x")
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(file_tools, "_fetch",
                        lambda conn, ids, what="": (file_tools.Got([str(src)] * len(ids), ["资料"] * len(ids), []), ""))

    def plan(paths, *, layout_key, should_stop=None, **_k):
        calls["plan"] += 1
        calls["layout"] = layout_key
        calls["order_no"] = _k.get("order_no")
        return list(calls["plans"])

    def render(p, *, conn=None, out_path=None, filled=None):
        calls["render"] += 1
        calls["conn"] = conn
        if not calls["render_ok"]:
            return "", "写这份合同的时候出错了。"
        Path(out_path).write_bytes(b"xlsx")
        return str(out_path), "已出好"

    monkeypatch.setattr(any_export, "plan_docs_with_layout", plan)
    monkeypatch.setattr(any_export, "render_plan", render)
    return calls


def _now():
    return datetime(2026, 10, 21, 12, 0, 0)


def _files_rows(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM files").fetchone()[0])


def test_settings_and_ready_levels() -> None:
    assert cd.settings({}) == cd.DEFAULTS
    assert cd.settings({"contract_draft": {"enabled": False, "recent_days": "3", "layout": "order"}}) == \
        {"enabled": False, "layout": "order", "recent_days": 3, "retry_hours": cd.DEFAULTS["retry_hours"]}
    assert cd.settings({"contract_draft": {"recent_days": "乱写"}})["recent_days"] == cd.DEFAULTS["recent_days"]
    assert cd.ready("ok") and cd.ready("minor")
    for level in ("alarm", "error", "warn", "wait", "out", "busy", "done", ""):
        assert not cd.ready(level), level


def test_a_draft_lands_in_the_cache_and_writes_nothing_to_the_library(db, model) -> None:
    oid = _order(db, "JX-A")
    add_file(db, oid, "下单资料.xlsx", doc_kind="material_list", created_at="2026-10-20 09:00:00")
    before = _files_rows(db)
    made = cd.make(db, oid, now=_now())
    assert made.status == "ready" and model["plan"] == 1 and model["conn"] is None
    assert model["layout"] == "contract"
    # 草稿上「合同号」那一格印这一单的订单号（2026-10-23 只用订单号）
    assert model["order_no"] == "JX-A"
    f = made.meta["files"][0]
    assert f["name"] == "合同草稿_JX-A.xlsx" and Path(f["path"]).is_file()
    assert Path(f["path"]).parent == cd.draft_dir(oid)
    assert f["asks"] == ["需方电话"]
    assert _files_rows(db) == before                      # 不登记、不上云
    assert cd.read_meta(oid)["fp"] == made.meta["fp"]
    assert made.plans and made.plans[0].ok


def test_the_same_originals_are_not_converted_twice(db, model) -> None:
    oid = add_order(db)
    add_file(db, oid, "下单资料.xlsx", created_at="2026-10-20 09:00:00")
    cd.make(db, oid, now=_now())
    again = cd.make(db, oid, now=_now())
    assert again.status == "ready" and model["plan"] == 1          # 没再问模型
    add_file(db, oid, "补的聊天截图.png", kind="png", created_at="2026-10-21 08:00:00")
    third = cd.make(db, oid, now=_now())
    assert third.status == "ready" and model["plan"] == 2          # 原件变了才重转


def test_old_orders_and_orders_converted_by_hand_are_left_alone(db, model) -> None:
    old = _order(db, "JX-OLD")
    add_file(db, old, "老资料.xlsx", created_at="2026-08-01 09:00:00")
    assert cd.make(db, old, now=_now()).status == "skipped" and model["plan"] == 0
    hand = _order(db, "JX-HAND")
    add_file(db, hand, "资料.xlsx", created_at="2026-10-20 09:00:00")
    add_file(db, hand, "人转的合同.xlsx", doc_kind="converted", created_at="2026-10-20 10:00:00")
    assert cd.make(db, hand, now=_now()).status == "skipped" and model["plan"] == 0
    # 人点「重新转」：照转
    assert cd.make(db, hand, now=_now(), force=True).status == "ready" and model["plan"] == 1


def test_no_model_no_draft_but_a_forced_redo_says_why(db, model, monkeypatch) -> None:
    from bll.ai import availability

    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (False, "演示模式不调模型。"))
    oid = add_order(db)
    add_file(db, oid, "资料.xlsx", created_at="2026-10-20 09:00:00")
    assert cd.make(db, oid, now=_now()).status == "skipped"
    forced = cd.make(db, oid, now=_now(), force=True)
    assert forced.status == "failed" and forced.why == "演示模式不调模型。"
    assert model["plan"] == 0


def test_no_price_permission_no_model_call(db, model, monkeypatch) -> None:
    """合同带单价金额：没有看价权限的账号在调模型之前就拦下（不白花一次钱），「重新转」照实说原因。"""
    from bll import exports_contract

    def deny():
        raise PermissionError("当前账号没有看价权限，带单价和金额的订单文书不生成。")

    monkeypatch.setattr(exports_contract, "require_price_permission", deny)
    oid = add_order(db)
    add_file(db, oid, "资料.xlsx", created_at="2026-10-20 09:00:00")
    assert cd.make(db, oid, now=_now()).status == "skipped"
    forced = cd.make(db, oid, now=_now(), force=True)
    assert forced.status == "failed" and "看价权限" in forced.why
    assert model["plan"] == 0


def test_a_failed_draft_is_remembered_and_not_retried_until_the_originals_change(db, model) -> None:
    model["render_ok"] = False
    oid = add_order(db)
    add_file(db, oid, "资料.xlsx", created_at="2026-10-20 09:00:00")
    first = cd.make(db, oid, now=_now())
    assert first.status == "failed" and first.why == "写这份合同的时候出错了。"
    assert cd.read_meta(oid)["status"] == "failed"
    again = cd.make(db, oid, now=_now())
    assert again.status == "failed" and model["plan"] == 1          # 同样的原件不再花钱
    model["render_ok"] = True
    assert cd.make(db, oid, now=_now(), force=True).status == "ready"


def test_nothing_to_convert_and_switched_off(db, model) -> None:
    empty = _order(db, "JX-EMPTY")
    assert cd.make(db, empty, now=_now()).status == "skipped"
    oid = add_order(db)
    add_file(db, oid, "资料.xlsx", created_at="2026-10-20 09:00:00")
    assert cd.make(db, oid, now=_now(), cfg={"contract_draft": {"enabled": False}}).status == "skipped"
    assert model["plan"] == 0


def test_the_bubbles_pdf_follows_the_draft_name(db, model, monkeypatch) -> None:
    """原文带图纸时 `render_plan` 在临时名旁边放一份编号对照图（`bll/dwg/bubbles`）：草稿改名时它跟着改名、记进说明。"""
    from bll.dwg.bubbles import companion_path
    from bll.formats import any_export

    def render(p, *, conn=None, out_path=None, filled=None):
        Path(out_path).write_bytes(b"xlsx")
        companion_path(out_path).write_bytes(b"%PDF-1.4")
        return str(out_path), "已出好"

    monkeypatch.setattr(any_export, "render_plan", render)
    oid = _order(db, "JX-B")
    add_file(db, oid, "图纸.dwg", kind="dwg", created_at="2026-10-20 09:00:00")
    f = cd.make(db, oid, now=_now()).meta["files"][0]
    assert Path(f["bubbles"]) == companion_path(f["path"]) and Path(f["bubbles"]).is_file()
    assert cd.companion_of(f["path"]) == f["bubbles"]
    assert not list(cd.draft_dir(oid).glob("*.part*"))              # 临时名一个都没留


def test_an_order_without_a_number_gets_a_draft_named_so(db, model) -> None:
    """这一单还没有订单号：草稿照转，「合同号」那一格空着（不交订单号），文件名写「无订单号」。"""
    oid = _order(db, "")
    add_file(db, oid, "下单资料.xlsx", created_at="2026-10-20 09:00:00")
    made = cd.make(db, oid, now=_now())
    assert made.status == "ready" and model["order_no"] == ""
    assert made.meta["files"][0]["name"] == "合同草稿_无订单号.xlsx"


def test_forget_removes_the_draft(db, model) -> None:
    oid = add_order(db)
    add_file(db, oid, "资料.xlsx", created_at="2026-10-20 09:00:00")
    path = cd.make(db, oid, now=_now()).meta["files"][0]["path"]
    cd.forget(oid)
    assert not Path(path).exists() and cd.read_meta(oid) is None


def test_the_template_section_matches_the_code_defaults() -> None:
    import yaml

    data = yaml.safe_load((ROOT / "config" / "formats.example.yaml").read_text(encoding="utf-8"))
    assert data["contract_draft"] == cd.DEFAULTS


# ---------------------------------------------------------------- 合同预览直接填（2026-11-21）

def _with_final(model, data=None, values=None):
    """假落文件那一步把「真印出去的那一份数」挂回 plan（同 `any_export.render_plan`）。"""
    from bll.formats import any_export

    base = any_export.render_plan

    def render(p, *, conn=None, out_path=None, filled=None):
        got = base(p, conn=conn, out_path=out_path, filled=filled)
        p.final_data = dict(data or {"customer": "甲", "items": [{"glass_no": "A-1", "qty": 1}]})
        p.final_values = dict(values or {"customer": "甲"})
        return got

    return render


def test_the_fill_defaults_and_layouts_match_their_twins() -> None:
    import yaml

    from bll.inbox import doc_preview

    ui = yaml.safe_load((ROOT / "config" / "ui.example.yaml").read_text(encoding="utf-8"))
    assert ui["doc_preview"]["fill"] == cd.FILL_DEFAULT == cd.FILL_MANUAL
    assert cd.FILL_LAYOUTS == doc_preview.LAYOUTS
    assert {k for k, _n in cd.FILL_MODES} == {cd.FILL_AUTO, cd.FILL_MANUAL}


def test_fill_mode_reads_the_ui_setting(monkeypatch) -> None:
    import bll.config as cfg

    for raw, want in (({"doc_preview": {"fill": "manual"}}, cd.FILL_MANUAL), ({}, cd.FILL_MANUAL),
                      ({"doc_preview": {"fill": "乱写"}}, cd.FILL_MANUAL), ({"doc_preview": "坏了"}, cd.FILL_MANUAL),
                      # 2026-11-28：老文件里模板抄进来的 auto（没有 chosen）当没设过；设置页存的 auto 带 chosen 才算
                      ({"doc_preview": {"fill": "auto"}}, cd.FILL_MANUAL),
                      ({"doc_preview": {"fill": "auto", "chosen": "true"}}, cd.FILL_MANUAL),
                      ({"doc_preview": {"fill": "auto", "chosen": True}}, cd.FILL_AUTO),
                      ({"doc_preview": {"fill": "manual", "chosen": True}}, cd.FILL_MANUAL)):
        monkeypatch.setattr(cfg, "load_ui_config", lambda raw=raw: raw)
        assert cd.fill_mode() == want, raw
    monkeypatch.setattr(cfg, "load_ui_config", lambda: {"doc_preview": {"fill": "manual"}})
    assert not cd.auto_fill()
    monkeypatch.setattr(cfg, "load_ui_config", lambda: {"doc_preview": {"fill": "auto", "chosen": True}})
    assert cd.auto_fill()


def test_an_order_fill_lands_beside_the_contract_and_keeps_what_was_printed(db, model, monkeypatch) -> None:
    from bll.formats import any_export

    monkeypatch.setattr(any_export, "render_plan", _with_final(model))
    oid = _order(db, "JX-O")
    add_file(db, oid, "下单资料.xlsx", created_at="2026-10-20 09:00:00")
    made = cd.make(db, oid, now=_now(), layout="order", opened=True)
    assert made.status == "ready" and model["layout"] == "order"
    f = made.meta["files"][0]
    assert f["name"] == "订单草稿_JX-O.xlsx" and Path(f["path"]).parent.name == "order"
    assert cd.read_meta(oid) is None                                         # 合同那一份没碰
    base = cd.filled_base(oid, "order")
    assert base["values"] == {"customer": "甲"} and base["data"]["items"][0]["glass_no"] == "A-1"
    assert base["path"] == f["path"] and base["count"] == 1
    cd.forget(oid)                                                           # 合同那一层的 forget 不删别的版式
    assert cd.filled_base(oid, "order") is not None


def test_opened_ignores_the_recent_days_and_the_hand_made_check(db, model) -> None:
    oid = _order(db, "JX-B")
    add_file(db, oid, "老资料.xlsx", created_at="2026-01-01 09:00:00")
    assert cd.make(db, oid, now=_now()).status == "skipped" and model["plan"] == 0   # 后台那一路：太老不转
    assert cd.make(db, oid, now=_now(), opened=True).status == "ready"              # 人打开的那一单就是要看
    assert model["plan"] == 1
    assert cd.make(db, oid, now=_now(), opened=True).status == "ready" and model["plan"] == 1   # 指纹没变不再花钱


def test_filled_data_survives_odd_values(tmp_path) -> None:
    from decimal import Decimal

    class _P:
        final_data = {"items": [{"qty": Decimal("2"), "w": float("nan"), "tags": {"a"}}], "p": tmp_path}
        final_values = {"k": (1, 2)}

    out = tmp_path / "合同草稿_X.xlsx"
    got = cd._write_filled(out, _P())                                        # noqa: SLF001
    import json

    back = json.loads(Path(got).read_text(encoding="utf-8"))
    assert back["data"]["items"][0] == {"qty": 2.0, "w": None, "tags": ["a"]}
    assert back["values"] == {"k": [1, 2]} and back["data"]["p"] == str(tmp_path)
