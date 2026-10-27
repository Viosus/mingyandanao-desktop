# -*- coding: utf-8 -*-
"""网页版表单页（2026-10-26 网页版第 2 期）：照电脑版 `form_flow` + `FormCard`。

判据与那几句话是电脑版同一份（`bll/forms.py`、`bll/forms_render.py`、`bll/readout.py`），这里钉的是：
打开时预填与「带不出来」如实说、哪一格挂月历与电脑版同一个判据、草稿存得下载得回、按「生成」先自检必填、
确认窗原样回显终值（铁律 2）、确认之后在后台任务里出单据并登记、交得出文件编号；订单号那一格人改不了；
没有看价权限的账号出带价单据说原因；看不见的单照实说不在范围里。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from tests.test_web_deliver import _client, _seed, _wait  # noqa: E402
from web.server import testing  # noqa: E402


def _fields(payload) -> dict:
    return {f["key"]: f for g in payload["groups"] for f in g["fields"]}


def test_open_form_prefills_and_says_like_the_desktop():
    from bll.forms import load_form_spec, open_said
    from bll.store import db

    app, _fake = testing.make_app()
    ids = _seed()
    client, _csrf = _client(app)
    with client:
        got = client.get(f"/api/forms/contract?order_id={ids['A']}").json()
    assert got["title"] == "工程玻璃定作加工合同" and got["order_id"] == ids["A"]
    conn = db.connect()
    try:
        spec = load_form_spec("contract", conn=conn, order_id=ids["A"])
    finally:
        conn.close()
    assert got["opened"] == open_said(spec), "同电脑版那一句（只是不说「在工作区里」）"
    fields = _fields(got)
    assert fields["contract_no"]["editor"] == "readonly" and fields["contract_no"]["value"] == "JX260811001"
    assert fields["contract_no"]["label"] == "订单号"
    assert fields["customer"]["value"] == "山东冠鲁建设有限公司" and fields["customer"]["emphasis"] is True
    assert fields["sign_date"]["editor"] == "date", "kind: date 的只能点月历"
    assert fields["delivery_date"]["editor"] == "date_text", "名字像日期、又可能写约定的能手敲、框尾有月历"
    assert fields["doc_format"]["editor"] == "choice" and "两份都出" in fields["doc_format"]["options"]
    assert fields["customer_address"]["missing"] == "（这一项带不出来：客户资料里还没录这一项）"
    captions = [g["caption"] for g in got["groups"]]
    assert "下单信息" in captions, "分组标题去掉括号里那半句用法说明（bll/forms.group_caption）"
    assert got["readout"]["caption"].startswith("从文件读出来的信息（")
    assert got["draft"] == {"line": "", "values": {}}


def test_open_without_an_order_picks_the_newest_and_says_so():
    app, _fake = testing.make_app()
    ids = _seed()
    client, _csrf = _client(app)
    with client:
        got = client.get("/api/forms/order").json()
        assert got["order_id"] == ids["B"]
        assert "没有指定哪一单，按最新录入的那一单预填。" in got["opened"]
        assert client.get("/api/forms/nonesuch").json()["detail"] == "没有叫「nonesuch」的表单。"


def test_draft_saves_and_comes_back_without_the_order_number():
    app, _fake = testing.make_app()
    ids = _seed()
    client, csrf = _client(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        saved = client.post("/api/forms/contract/draft", json={
            "order_id": ids["A"], "values": {"customer": "  改过的客户  ", "contract_no": "别人敲的号"}}, headers=h)
        assert saved.json() == {"draft_line": "上次保存于 刚刚"}
        again = client.get(f"/api/forms/contract?order_id={ids['A']}").json()
    assert again["draft"]["line"].startswith("上次保存于 ")
    assert again["draft"]["values"]["customer"] == "改过的客户"
    assert "contract_no" not in again["draft"]["values"], "订单号那一格是程序填的，草稿里不载回来"


def test_confirm_checks_required_and_echoes_the_values():
    from bll.forms import confirm_lines, load_form_spec, values_from
    from bll.store import db

    app, _fake = testing.make_app()
    ids = _seed()
    client, csrf = _client(app)
    h = {"X-CSRF-Token": csrf}
    raw = {"customer": "山东冠鲁建设有限公司", "doc_format": "加工承揽合同（Excel，逐片明细）",
           "contract_no": "敲进来的号", "edge": "精磨"}
    with client:
        got = client.post("/api/forms/contract/confirm", json={"order_id": ids["A"], "values": raw}, headers=h).json()
    assert got["problem"] == ""
    assert got["title"] == "确认生成工程玻璃定作加工合同？"
    conn = db.connect()
    try:
        spec = load_form_spec("contract", conn=conn, order_id=ids["A"])
    finally:
        conn.close()
    assert got["lines"] == confirm_lines(spec, values_from(spec, raw)), "确认窗那几行与电脑版确认卡同一份"
    assert "订单号：JX260811001" in got["lines"], "订单号那一格照程序填的，敲进来的不算"
    assert got["lines"][-1].startswith("会生成：加工承揽合同（Excel）")
    assert "磨边：精磨" in got["lines"]


def test_required_problem_is_said_like_the_desktop():
    from bll.forms import FormField, FormGroup, FormSpec, required_problem

    spec = FormSpec(key="x", title="X", groups=[FormGroup(name="g", fields=[
        FormField(key="a", label="甲", required=True), FormField(key="b", label="乙", required=True),
        FormField(key="c", label="丙")])])
    assert required_problem(spec, {"a": "1"}) == "还有 1 项必填没写：乙，没生成。"
    assert required_problem(spec, {"a": "1", "b": "2"}) == ""


def test_generate_makes_both_contracts_in_a_job_and_hands_back_files():
    pytest.importorskip("docx")
    app, _fake = testing.make_app()
    ids = _seed()
    client, csrf = _client(app)
    h = {"X-CSRF-Token": csrf}
    values = {"customer": "山东冠鲁建设有限公司", "project_name": "一期幕墙", "doc_format": "两份都出",
              "detail_sheet": "不附（合同里直接逐片列）"}
    with client:
        resp = client.post("/api/forms/contract/generate", json={"order_id": ids["A"], "values": values}, headers=h)
        assert resp.status_code == 200, resp.text
        job = _wait(app, resp.json()["job_id"], timeout=60)
        assert job.state == "done", job.error
        result = job.result
        assert result["ok"] is True, result
        names = [f["name"] for f in result["files"]]
        assert [Path(n).suffix for n in names] == [".xlsx", ".docx"]
        assert result["said"].startswith("已生成：\n" + "\n".join(names) + "\n")
        assert "【加工承揽合同】" in result["said"] and "【大合同】" in result["said"]
        for f in result["files"]:
            assert isinstance(f["id"], int)
            got = client.get(f"/api/exports/files/{f['id']}/content")
            assert got.status_code == 200 and got.content[:2] == b"PK"
        history = client.get("/api/deliver").json()["rows"]
        assert {r["name"] for r in history} >= set(names), "表单出的单据也登记成导出记录"


def test_generate_without_price_permission_says_why():
    fake = testing.FakeGlassAuth(users={"czjc": testing.FakeUser("pw", membership="basic")})
    app, _ = testing.make_app(fake)
    ids = _seed()
    client, csrf = _client(app, "czjc")
    with client:
        resp = client.post("/api/forms/order/generate", json={"order_id": ids["A"], "values": {}},
                           headers={"X-CSRF-Token": csrf})
        job = _wait(app, resp.json()["job_id"], owner="jxqc|czjc", timeout=30)
    assert job.state == "done" and job.result["ok"] is False
    assert job.result["said"] and job.result["files"] == []
    assert "Permission" not in job.result["said"], "说人话，不摆异常类名（铁律 6）"


def test_hidden_orders_stay_hidden_on_the_form_page():
    fake = testing.FakeGlassAuth(users={"czwds": testing.FakeUser("pw", limits=("orders.confirmed_only",))})
    app, _ = testing.make_app(fake)
    ids = _seed()
    client, csrf = _client(app, "czwds")
    with client:
        got = client.get(f"/api/forms/contract?order_id={ids['B']}")
        assert got.status_code == 404 and "不在你能看的范围里" in got.json()["detail"]
        newest = client.get("/api/forms/contract").json()
        assert newest["order_id"] == ids["A"], "没点名时只从他看得见的单里挑"
        saved = client.post("/api/forms/contract/draft", json={"order_id": ids["B"], "values": {}},
                            headers={"X-CSRF-Token": csrf})
        assert saved.status_code == 404


def test_desktop_and_web_share_the_date_judgement():
    from bll.widgets import date_kind
    from ui.widgets import date_field

    assert date_field.looks_like_date is date_kind.looks_like_date
    assert date_field.DATE_WORDS is date_kind.DATE_WORDS


def test_desktop_form_card_uses_the_shared_helpers():
    from bll import forms, readout
    from ui.widgets import chat_form

    assert chat_form.group_caption is forms.group_caption
    assert chat_form.editor_kind is forms.editor_kind
    assert chat_form.readout_caption is readout.readout_caption


def test_desktop_form_flow_uses_the_shared_formats():
    from activity.form_flow import FormFlowMixin
    from bll.forms import CONTRACT_FORMATS

    assert FormFlowMixin._FORMATS is CONTRACT_FORMATS            # noqa: SLF001


def test_web_client_cannot_post_without_csrf():
    app, _fake = testing.make_app()
    ids = _seed()
    client = TestClient(app, base_url="https://testserver")
    assert testing.login(client).status_code == 200
    with client:
        resp = client.post("/api/forms/contract/draft", json={"order_id": ids["A"], "values": {}})
    assert resp.status_code == 403
