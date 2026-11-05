# -*- coding: utf-8 -*-
"""网页版上外协人员只能看（2026-11-04 安全评估 B1 / B2）。

- **B2**：bll 里新建订单、导入、删除那几处本来就调 `limits.ensure_can_write`，可改单据类型、归单、存客户资料、
  存表单、补答、存 Excel 这些没调。`resources/files/doc_kind` 与 `resources/files/bind` 两条连岗位功能门都没挂，
  外协人员只有资源页也够得着。现在挂 `deps.require_writable`，一律 403、照实说一句。
- **B1**：没挂任何单的文件原先对受限账号「不算看不见」（那是本人刚放进对话的）。外协人员不能导入、没有明言AI，
  不会有自己的这种文件——按编号读一律 404，发给他的照常读。
零联网：假账号服务（`web.server.testing`）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"


def _client(app, username, password):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def _app():
    app, fake = testing.make_app()
    fake.users["wx"] = testing.FakeUser("pw4", membership="basic", name="外协王", caps=(),
                                        limits=("files.shared_only",), outsourcer=True)
    return app, fake


def _seed() -> dict:
    from bll.config import data_root
    from bll.store import db

    conn = db.connect()
    try:
        oid = int(conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                               ("JX260901001", "甲客户", "complete")).lastrowid)
        folder = data_root() / "exports"
        folder.mkdir(parents=True, exist_ok=True)
        ids = {"oid": oid}
        for key, name, order in (("loose", "别人放进对话的报价.pdf", None), ("filed", "合同.pdf", oid)):
            path = folder / name
            path.write_bytes(b"%PDF-1.4 " + key.encode())
            ids[key] = int(conn.execute(
                "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer, kind) VALUES(?,?,?,?,?,?)",
                (order, "ab" * 32, str(path), "contract", "甲客户", "pdf")).lastrowid)
        conn.commit()
        return ids
    finally:
        conn.close()


@pytest.mark.parametrize("url,body", [
    ("/api/resources/files/doc_kind", {"ids": [1], "kind": "contract"}),
    ("/api/resources/files/bind", {"ids": [1], "order_id": None}),
    ("/api/customer_profiles/save", {}),
])
def test_an_outsourcer_cannot_change_anything(url, body):
    from bll.auth import limits

    app, _fake = _app()
    _seed()
    out, csrf = _client(app, "wx", "pw4")
    with out:
        r = out.post(url, json=body, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 403, (url, r.status_code, r.text)
    assert r.json()["detail"] == limits.READ_ONLY_SAID + "。"


def test_an_ordinary_employee_is_not_stopped_by_the_write_gate():
    app, _fake = _app()
    ids = _seed()
    staff, csrf = _client(app, "czzs", "pw")
    with staff:
        r = staff.post("/api/resources/files/doc_kind", json={"ids": [ids["loose"]], "kind": "contract"},
                       headers={"X-CSRF-Token": csrf})
    assert r.status_code != 403, r.text


def test_an_outsourcer_cannot_read_an_unfiled_file_by_its_number():
    app, _fake = _app()
    ids = _seed()
    out, _csrf = _client(app, "wx", "pw4")
    with out:
        loose = out.get(f"/api/files/{ids['loose']}/content")
        filed = out.get(f"/api/files/{ids['filed']}/content")
    assert loose.status_code == 404, loose.text
    assert filed.status_code == 404, filed.text          # 也没发给他


def test_hidden_file_ids_keeps_the_old_rule_for_other_limited_accounts():
    """只看收集完全 / 有范围的员工：没挂任何单的文件照旧不算看不见（那是本人刚放进对话的）。"""
    from bll import context
    from bll.auth.service import Identity
    from bll.store import db
    from bll.store.customer_overview import hidden_file_ids

    ids = _seed()
    ident = Identity(username="czwds", membership="pro", via="cloud", server_id="jxqc",
                     limits=("orders.confirmed_only",))
    conn = db.connect()
    try:
        with context.bind(context.RequestContext(identity=ident)):
            assert ids["loose"] not in hidden_file_ids(conn, [ids["loose"]])
        out = Identity(username="wx", membership="basic", via="cloud", server_id="jxqc",
                       limits=("files.shared_only",), role="外协人员", features=("orders",))
        with context.bind(context.RequestContext(identity=out)):
            assert ids["loose"] in hidden_file_ids(conn, [ids["loose"]])
    finally:
        conn.close()
