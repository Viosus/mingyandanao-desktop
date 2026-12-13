# -*- coding: utf-8 -*-
"""网页版整理页（2026-10-27 网页版第 5 期）：放进框、两个框与闸门、确认转换的几种问法（方向、逐格核对、分开还是并成一份、
按图上的比例两步式）、队（一次一条、待补 N 格、停、拿掉）、转出来的文件（下载、存进本单、对照）、「转换规则」小窗。

钉的是：判据是电脑版同一份（`bll/formats/planner`），交出去的话与名字逐字是 bll 给的；服务器上的路径不上屏；
零联网零真模型（填单据那一步打桩）。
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

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, owner="jxqc|czzs", timeout=30.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        job = jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _wait_queue(client, seq, states=("done", "failed", "stopped", "awaiting"), timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        got = client.get("/api/format/queue").json()
        job = next((j for j in got["jobs"] if j["seq"] == seq), None)
        if job is not None and job["state"] in states:
            return got, job
        time.sleep(0.03)
    raise AssertionError("队里那一条没在时限里转完")


def _upload(client, h, name, data):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


def _add(client, h, app, srcs, **extra):
    got = client.post("/api/format/add", json={"sources": [{"src": s} for s in srcs], **extra}, headers=h).json()
    if "job_id" in got:
        job = _wait_job(app, got["job_id"])
        assert job.state == "done", job.error
        got = job.result
    return got


def _material_xlsx(issue: bool = False) -> bytes:
    import io

    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    for row in [["采购订单(玻璃)"], ["项目名称：测试工程"],
                ["序号", "玻璃编号", "玻璃配置", "宽度W", "高度H", "数量", "单件面积", "总面积", "单价"],
                ["", "", "", "宽度 W", "高度 H", "", "", "", ""],
                [1, "BL-1", "8超白", 1000, 2000, 2, 2.0, 4.0, 128],
                [2, "BL-2", "8超白", 1000, 500, 1, 0.5, 9.0 if issue else 0.5, 128]]:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pdf_bytes(pages: int = 2) -> bytes:
    import io

    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i in range(pages):
        c.drawString(100, 700, f"page {i + 1} 93395.15")
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture
def app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czls": testing.FakeUser("pw", name="李四")})
    got, _fake = testing.make_app(fake)
    return got


def _seed_order() -> int:
    from bll.store import db

    conn = db.connect()
    oid = conn.execute("INSERT INTO orders(order_no, customer, status, project_name) VALUES(?,?,?,?)",
                       ("JX261027001", "山东冠鲁玻璃", "complete", "冠鲁A地块")).lastrowid
    conn.commit()
    conn.close()
    return int(oid)


def test_meta_is_the_planner_and_text_module(app):
    from bll.formats import planner
    from bll.widgets import format_text as ft

    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/format/meta").json()
    assert [(t["value"], t["label"]) for t in got["targets"]] == list(planner.TARGETS)
    assert got["names"]["confirm"] == ft.CONFIRM and got["names"]["save_to_folder"] == ft.SAVE_TO_FOLDER
    # 「存进文件夹」那三项（2026-11-23 起整理页只有这一颗；同电脑版 `build_folder_menu`）
    assert [m["label"] for m in got["products_folder_menu"]] == ["存进本单", "存进已有文件夹", "新建文件夹"]
    assert got["product_columns"] == list(ft.PRODUCT_COLUMNS)


def test_add_sync_convert_raw_text_and_download_without_server_paths(app, tmp_path):
    from bll.formats import planner

    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, "说明.txt", "交期 9 月 30 日\n要精磨四边\n".encode("utf-8"))
        src = f"staged-{token}"
        got = _add(client, h, app, [src])
        assert got["entries"][0]["kind"] == "text"
        assert got["said"].startswith("说明.txt 是")
        body = {"sources": [{"src": src}], "target": "text", "option": ""}
        st = client.post("/api/format/sync", json=body, headers=h).json()
        assert [o["value"] for o in st["options"]] == [o[0] for o in planner.text_options("text")]
        assert st["blocked"] == "" and st["confirm"] == "确认转换"
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert "queued" in out, out
        q, job = _wait_queue(client, out["queued"])
        assert job["state"] == "done", job
        assert q["products"], q
        prod = q["products"][0]
        assert prod["src"].startswith("staged-")
        dl = client.get(f"/api/preview/src/{prod['src']}/content")
        assert dl.status_code == 200 and "交期" in dl.content.decode("utf-8")
        whole = str(q) + str(st) + str(got)
    assert str(tmp_path) not in whole and "\\web\\users\\" not in whole


def test_blocked_targets_say_the_planner_words(app):
    from bll.formats import planner

    client, h = _logged_in(app)
    with client:
        a = f"staged-{_upload(client, h, 'a.txt', b'x')}"
        b = f"staged-{_upload(client, h, 'b.txt', b'y')}"
        _add(client, h, app, [a, b])
        body = {"sources": [{"src": a}, {"src": b}], "target": "image"}
        st = client.post("/api/format/sync", json=body, headers=h).json()
        assert st["blocked"] == planner.one_at_a_time(2)
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert out["said"] == planner.one_at_a_time(2)
        empty = client.post("/api/format/sync", json={"sources": [], "target": "xlsx"}, headers=h).json()
        assert empty["blocked"] == planner.EMPTY_SAID


def test_excel_material_list_reads_as_a_table_and_review_gate_and_save_material(app):
    client, h = _logged_in(app)
    oid = _seed_order()
    with client:
        src = f"staged-{_upload(client, h, '料单.xlsx', _material_xlsx(issue=True))}"
        _add(client, h, app, [src])
        body = {"sources": [{"src": src}], "target": "xlsx", "option": ""}
        st = client.post("/api/format/sync", json=body, headers=h).json()
        assert st["table"] and st["table"]["count"] == 2 and st["save_material"]
        assert st["table_said"].startswith("料单.xlsx：")
        # 有问题的行：先弹逐格核对窗
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert out.get("ask") == "review", out
        tab = client.get("/api/format/table").json()
        assert [r["selected"] for r in tab["rows"]] == [True, False]
        bad = client.post("/api/format/table/cell", json={"row": 1, "checked": True}, headers=h).json()
        assert bad["said"].startswith("这一行还有问题没解决")
        fixed = client.post("/api/format/table/cell", json={"row": 1, "key": "total_area_m2", "value": "0.5"},
                            headers=h).json()
        assert not fixed["rows"][1]["issues"]
        client.post("/api/format/table/cell", json={"row": 1, "checked": True}, headers=h)
        client.post("/api/format/table/reviewed", headers=h)
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert "queued" in out, out
        _q, job = _wait_queue(client, out["queued"])
        assert job["state"] == "done", job
        none = client.post("/api/format/save_material", json={"sources": [{"src": src}]}, headers=h).json()
        assert none["said"] == "没有当前单，没有存。"
        saved = client.post("/api/format/save_material", json={"sources": [{"src": src}], "order_id": oid},
                            headers=h).json()
    assert "料单" in saved["said"], saved


def test_pdf_asks_for_rotation_first_and_maps_picked_pages(app):
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '合同.pdf', _pdf_bytes(3))}"
        got = _add(client, h, app, [src])
        assert got["entries"][0]["pages"] == 3
        body = {"sources": [{"src": src, "pages": [0, 2]}], "target": "text", "option": ""}
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert out["ask"] == "rotation"
        assert out["pdfs"][0]["pages"] == [0, 2] and out["pdfs"][0]["name"] == "合同.pdf"
        out = client.post("/api/format/convert", json={**body, "rotations": {src: {"2": 90}}}, headers=h).json()
        assert "queued" in out, out
        _q, job = _wait_queue(client, out["queued"])
    assert job["state"] == "done", job


def test_several_drawings_to_pdf_ask_split_or_merge(app, monkeypatch, tmp_path):
    import ezdxf

    from bll.formats import convert_jobs

    seen = {}

    def fake(src, *, merge=False, names=None, page_mode="auto", **kwargs):
        seen.update(merge=merge, names=list(names or []), page_mode=page_mode)
        out = tmp_path / "图纸.pdf"
        out.write_bytes(_pdf_bytes(1))
        return str(out), "已转成 PDF。"

    monkeypatch.setattr(convert_jobs, "drawings_pdf", fake)
    client, h = _logged_in(app)
    with client:
        srcs = []
        for name in ("加工图.dxf", "编号图.dxf"):
            doc = ezdxf.new()
            doc.modelspace().add_line((0, 0), (100, 100))
            p = tmp_path / name
            doc.saveas(p)
            srcs.append(f"staged-{_upload(client, h, name, p.read_bytes())}")
        _add(client, h, app, srcs)
        body = {"sources": [{"src": s} for s in srcs], "target": "pdf", "option": "auto"}
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert out["ask"] == "merge" and out["count"] == 2
        out = client.post("/api/format/convert", json={**body, "merge": "merge"}, headers=h).json()
        assert "queued" in out, out
        _q, job = _wait_queue(client, out["queued"])
    assert job["state"] == "done", job
    assert seen == {"merge": True, "names": ["加工图.dxf", "编号图.dxf"], "page_mode": "auto"}


def test_doc_plan_waits_for_answers_then_lands(app, monkeypatch, tmp_path):
    from bll.formats import any_export, convert_jobs
    from bll.formats.any_export import DocPlan
    from bll.widgets import format_text as ft

    plan = DocPlan(kind="layout", layout_key="contract", title="加工承揽合同", ok=True,
                   asks=[("order_date", "订货时间", ""), ("salesman", "业务经理", "张三")],
                   remembered={"salesman": "张三"}, rememberable=["salesman"])
    monkeypatch.setattr(convert_jobs, "plan_docs", lambda *a, **k: (plan, ""))
    landed = {}

    def fake_render(p, *, conn=None, filled=None):
        landed.update(filled or {})
        out = tmp_path / "合同.xlsx"
        out.write_bytes(b"PK")
        return str(out), "已出合同。"

    monkeypatch.setattr(any_export, "render_plan", fake_render)
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '下单资料.txt', '需方 冠鲁'.encode('utf-8'))}"
        _add(client, h, app, [src])
        body = {"sources": [{"src": src}], "target": "xlsx", "option": "contract"}
        out = client.post("/api/format/convert", json=body, headers=h).json()
        _q, job = _wait_queue(client, out["queued"])
        assert job["state"] == "awaiting" and job["state_text"] == "待补 2 格"
        asks = client.get(f"/api/format/queue/{job['seq']}/asks").json()
        page = asks["plans"][0]
        assert page["question"] == ft.missing_question("加工承揽合同", 2)
        rows = {r["key"]: r for r in page["rows"]}
        assert rows["salesman"]["label"] == "业务经理" + ft.FROM_MEMORY and rows["salesman"]["rememberable"]
        assert rows["order_date"]["date"] and rows["order_date"]["value"] == ""
        done = client.post(f"/api/format/queue/{job['seq']}/answers",
                           json={"answers": {"0": {"filled": {"order_date": "2026-10-27"}, "keep": {}}}},
                           headers=h).json()
    assert done["said"].startswith("已出合同"), done
    assert landed == {"order_date": "2026-10-27"}
    assert done["products"] and all("erp" not in p for p in done["products"])   # 「录入 ERP…」12-09 随插件删了


def test_scale_is_two_steps_and_echoes_on_the_button(app, monkeypatch):
    from bll.formats import convert_jobs, planner
    from bll.formats.sniff import Sniff
    from web.server import format_work

    class Found:
        found, mm_per_pt, note_text, say = True, 1.7639, "1:5", ""

    monkeypatch.setattr(convert_jobs, "find_scale", lambda path: Found())
    monkeypatch.setattr(format_work, "ECHO_GUARD_S", 0.0)
    import web.server.routers.format as fr

    monkeypatch.setattr(fr, "ECHO_GUARD_S", 0.0)
    monkeypatch.setattr(format_work.FormatSession, "can_convert_pdf", lambda self, path: (True, ""))
    ran = {}
    monkeypatch.setattr(convert_jobs, "dxf_pdf", lambda src, **k: (ran.update(k) or "", "没转成。"))
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '图纸.pdf', _pdf_bytes(1))}"
        _add(client, h, app, [src])
        sess = format_work.session_of(app.state.brain, type("U", (), {"key": "jxqc|czzs"})())
        sess.entries[src].sniff = Sniff(path=sess.entries[src].path, kind="pdf_vector")
        body = {"sources": [{"src": src}], "target": "dxf", "option": "pdf_scaled"}
        opts = client.post("/api/format/sync", json=body, headers=h).json()["options"]
        # 2026-12-10 起 PDF 图纸也摆「对内绘图」「对外绘图」两条（`planner.options_for` 的 dxf 一支，CLAUDE.md 那条拍板）；
        # 网页版的框不报这家公司配没配绘图标准，那两条恒灰着（硬交过来也只回一句「网页版还没有…」），按比例那两条照旧能选
        assert [o["value"] for o in opts] == [planner.REDRAW, planner.REDRAW_OUT, "pdf_scaled", "pdf_raw"]
        assert [o["ok"] for o in opts] == [False, False, True, True]
        out = client.post("/api/format/convert", json=body, headers=h).json()
        job = _wait_job(app, out["scale_job"])
        assert job.result == {"said": "比例 1:5", "confirm": "按 1:5 转换", "scale": "1:5"}
        st = client.post("/api/format/sync", json=body, headers=h).json()
        assert st["confirm"] == "按 1:5 转换"
        out = client.post("/api/format/convert", json={**body, "scale": "1:5"}, headers=h).json()
        assert "queued" in out, out
        _wait_queue(client, out["queued"])
    assert ran.get("mm_per_pt") == pytest.approx(1.7639)
    assert planner.route  # 判据就是 planner 那一份（导入在上面）


def test_rules_window_lists_the_carried_rules_or_says_why(app):
    from bll.formats import planner

    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '合同.pdf', _pdf_bytes(1))}"
        _add(client, h, app, [src])
        raw = client.post("/api/format/rules", json={"sources": [{"src": src}], "target": "text", "option": ""},
                          headers=h).json()
        assert raw["rules"] == [] and raw["said"] == planner.RAW_TEXT_SAID
        got = client.post("/api/format/rules", json={"sources": [{"src": src}], "target": "xlsx",
                                                     "option": "contract"}, headers=h).json()
    assert got["said"] == "" and got["title"].startswith("转 Excel")
    assert got["count"] == sum(1 for r in got["rules"] if r["carried"])


def test_one_user_cannot_see_another_users_queue_or_products(app):
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '说明.txt', b'x')}"
        _add(client, h, app, [src])
        out = client.post("/api/format/convert", json={"sources": [{"src": src}], "target": "text"}, headers=h).json()
        q, _job = _wait_queue(client, out["queued"])
        pid = q["products"][0]["id"]
    other, _h2 = _logged_in(app, "czls")
    with other:
        assert other.get("/api/format/queue").json()["jobs"] == []
        assert other.get(f"/api/preview/src/staged-{pid}/content").status_code in (400, 404), "别人转出来的文件下载不到"


def test_save_products_into_the_order_and_compare(app):
    client, h = _logged_in(app)
    oid = _seed_order()
    with client:
        src = f"staged-{_upload(client, h, '说明.txt', '交期 9 月 30 日'.encode('utf-8'))}"
        _add(client, h, app, [src])
        out = client.post("/api/format/convert", json={"sources": [{"src": src}], "target": "text"}, headers=h).json()
        q, job = _wait_queue(client, out["queued"])
        pid = q["products"][0]["id"]
        cmp = client.get("/api/format/compare", params={"job": job["seq"]}).json()
        assert cmp["originals"] == [{"src": src, "name": "说明.txt"}] and cmp["products"][0]["src"] == f"staged-{pid}"
        # 「存进文件夹」（2026-11-23：整理页只有这一颗，存的是页面上的全部；这里框里不交文件，只存转出来的那一份）
        none = client.post("/api/format/save_all", json={"sources": []}, headers=h).json()
        assert none == {"said": "没有选文件夹，没有放进去。", "ok": False}
        got = client.post("/api/format/save_all", json={"sources": [], "order_id": oid}, headers=h).json()
        assert got["said"] == "正在把 1 份文件存进文件夹……"
        done = _wait_job(app, got["job_id"])
        assert done.state == "done" and done.result["ok"] is True, done.result
        # 存进去之后对照读的是库里那一份
        assert client.get("/api/format/compare", params={"job": job["seq"]}).json()["products"][0]["src"].startswith("lib-")
        side = client.get("/api/format/compare/side", params={"src": cmp["originals"][0]["src"]}).json()
        assert side["kind"] == "text" and "交期" in side["text"]
    from bll.store import db

    conn = db.connect()
    try:
        rows = conn.execute("SELECT doc_kind FROM files WHERE order_id = ?", (oid,)).fetchall()
    finally:
        conn.close()
    assert [dict(r)["doc_kind"] for r in rows] == ["converted"]


def test_page_image_renders_the_pdf_in_the_box(app):
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '合同.pdf', _pdf_bytes(2))}"
        _add(client, h, app, [src])
        got = client.get("/api/format/page", params={"src": src, "n": 1, "px": 200})
        assert got.status_code == 200 and got.headers["content-type"] == "image/png"
        assert client.get("/api/format/page", params={"src": "staged-" + "0" * 24, "n": 0}).status_code == 404


def test_folders_for_the_home_cards_are_the_desktop_words(app):
    from bll.widgets import format_text as ft

    oid = _seed_order()
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/format/folders", params={"what": "导出合同", "current": oid}).json()
    assert got["title"] == ft.folder_pick_title("导出合同") and got["skip"] == ft.FOLDER_SKIP
    assert [r["id"] for r in got["rows"]] == [oid] and "JX261027001" in got["rows"][0]["label"]


def test_the_outsource_sheet_waits_for_the_confirmation_then_lands(app, monkeypatch):
    """整理页「转 Excel → 外协单」（2026-11-23）：照合同填好之后恒要人在确认窗里定——队里那一条写「待确认」，
    要补的那一扇带着能挑的行；交回人勾的才落文件，点了取消真的不出。"""
    from types import SimpleNamespace

    from bll.formats import convert_jobs
    from bll.formats.any_export import DocPlan
    from bll.inbox import outsource_doc as od

    def plan():
        form = SimpleNamespace(ok=True, flags=[], note="", values={}, data={
            "items": [{"glass_no": "A-1", "product_config": "10mm超白钢化", "height_mm": 800, "width_mm": 1200,
                       "qty": 2, "unit_price": 260},
                      {"glass_no": "B-1", "product_config": "8mm超白弯钢化", "height_mm": 3937, "width_mm": 1584,
                       "qty": 1, "unit_price": 900}],
            "requirements": "磨边：精磨四边；"})
        return DocPlan(kind="outsource", layout_key="outsource", title="外协单", form=form, ok=True)

    monkeypatch.setattr(convert_jobs, "plan_docs", lambda *a, **k: (plan(), ""))
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '下单资料.txt', '需方 冠鲁'.encode('utf-8'))}"
        _add(client, h, app, [src])
        body = {"sources": [{"src": src}], "target": "xlsx", "option": "outsource"}
        out = client.post("/api/format/convert", json=body, headers=h).json()
        _q, job = _wait_queue(client, out["queued"])
        assert job["state"] == "awaiting" and job["state_text"] == od.WAITING_TEXT
        page = client.get(f"/api/format/queue/{job['seq']}/asks").json()["plans"][0]
        assert page["rows"] == [] and page["outsource"]["title"] == od.CONFIRM_TITLE
        assert [r["key"] for r in page["outsource"]["rows"]] == ["c:A-1#0", "c:B-1#0"]
        assert "260" not in str(page["outsource"]) and "900" not in str(page["outsource"]), "卖给客户的价不交给确认窗"
        done = client.post(f"/api/format/queue/{job['seq']}/answers", headers=h, json={"answers": {"0": {
            "outsource": {"picked": ["c:B-1#0"], "defaults": [], "head": {"outsourcer": "某某玻璃科技有限公司"},
                          "prices": {"8mm超白弯钢化": "689"}}}}}).json()
        assert "外协单" in done["said"], done
        product = next(p for p in done["products"] if "外协单" in p["name"])
        assert product["name"].endswith("某某玻璃科技有限公司外协单.xlsx")
        # 再来一条：点了取消，不出文件
        out = client.post("/api/format/convert", json=body, headers=h).json()
        _q, job = _wait_queue(client, out["queued"])
        gone = client.post(f"/api/format/queue/{job['seq']}/answers", headers=h,
                           json={"answers": {"0": {"cancel": True}}}).json()
        assert gone["said"] == od.NOT_CONFIRMED_SAID
        assert len([p for p in gone["products"] if "外协单" in p["name"]]) == 1


@pytest.mark.parametrize("target,key,suffix", [("xlsx", "quote", ".xlsx"), ("docx", "quote_word", ".docx")])
def test_the_quote_sheet_asks_then_lands_in_both_formats(app, monkeypatch, target, key, suffix):
    """整理页「报价单」（2026-11-28 用户：「需要保证双端都能做」）：「转 Excel」「转 Word」下面都摆着；照合同填好之后
    缺漏确认窗问单价、联系人这些，交回答的才落成那一种文件，名字是「年月日 + 客户 + 报价单」。"""
    from bll import company
    from bll.formats import convert_jobs, planner
    from bll.formats.any_export import DocPlan
    from bll.formats.ai_form import FormResult

    monkeypatch.setattr(company, "load_company_config", lambda: {"name": "某某玻璃有限公司"})

    def plan(*_a, **kw):
        assert kw.get("layout_key") == key
        form = FormResult(ok=True, values={"customer": "甲玻璃科技有限公司"}, data={
            "items": [{"glass_no": "C-1", "product_config": "6mm超白钢化+12A+6mm超白钢化", "height_mm": 1500,
                       "width_mm": 1200, "qty": 4, "area_m2": 7.2, "unit_price": None}]})
        got = DocPlan(kind="quote", layout_key=key, title="报价单", form=form, ok=True)
        got.asks = [("quote_price:0", "单价（6mm超白钢化+12A+6mm超白钢化）", ""), ("salesman", "联系人", "")]
        got.quote_sources = {"quote_price:0": "6mm超白钢化+12A+6mm超白钢化"}
        return got, ""

    monkeypatch.setattr(convert_jobs, "plan_docs", plan)
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '下单资料.txt', '需方 甲玻璃科技有限公司'.encode('utf-8'))}"
        _add(client, h, app, [src])
        st = client.post("/api/format/sync", json={"sources": [{"src": src}], "target": target, "option": key},
                         headers=h).json()
        assert {"value": key, "label": planner.QUOTE_NAME, "ok": True} in st["options"]
        assert st["blocked"] == ""
        body = {"sources": [{"src": src}], "target": target, "option": key}
        out = client.post("/api/format/convert", json=body, headers=h).json()
        _q, job = _wait_queue(client, out["queued"])
        assert job["state"] == "awaiting", job
        page = client.get(f"/api/format/queue/{job['seq']}/asks").json()["plans"][0]
        assert [r["key"] for r in page["rows"]] == ["quote_price:0", "salesman"]
        done = client.post(f"/api/format/queue/{job['seq']}/answers", headers=h, json={"answers": {"0": {
            "filled": {"quote_price:0": "260", "salesman": "张三"}}}}).json()
        assert "报价单" in done["said"], done
        product = next(p for p in done["products"] if "报价单" in p["name"])
        assert product["name"].endswith("甲玻璃科技有限公司报价单" + suffix)
