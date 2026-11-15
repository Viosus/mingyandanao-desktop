# -*- coding: utf-8 -*-
"""客户双端同步（`bll/brain/sync_customers.py`；2026-09-27 单向，2026-10-03 改双向）。

全程不联网：手机端是一台内存里的假服务器（`FakeBrain`，照 `server/routers/customers.py` 的口径：
销售只看得见自己名下的、PATCH 只改带来的字段、联系人是全量清单——带 id 的就地改全部字段、不带 id 的新建、
缺席的删掉、`bank_info` 整格替换），经 `httpx.MockTransport` 接到真的 `BrainClient` 上；电脑端是临时 SQLite。

钉的口径：先读后算、人看过才写；对上哪一行（上次的对应关系 → 人认定的 → 同名 → ERP 编号 → 大小写）；
名字不完全一样的只摆出来问人、没定的两边都不动；只在一边的建到另一边（只在电脑端的只有管理员能建）；
一边空的补过去（同步之后被人清掉的不回填）；两边都有但不一样的不动、列出来、人选了才写；
没人碰过的镜像整行跟源头走；写之前每一格再核一次；手机端的联系人与开户行整格带全；两边都不删客户。
"""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.brain.client import BrainClient  # noqa: E402
from bll.brain.errors import BrainError  # noqa: E402


def _changed_side(conflict) -> str:
    """一格冲突看得出是哪边改过：local / server / both / 空串（不知道）——比的是上次同步时两边一致的那个值。
    （2026-11-15 从 `sync_customers.Conflict` 挪来：清单窗与写库都不看它，只有这里的用例拿它核判法。）"""
    from bll.brain.sync_customers import same_value

    if conflict.base is None:
        return ""
    lc = not same_value(conflict.col, conflict.local, conflict.base)
    sc = not same_value(conflict.col, conflict.server, conflict.base)
    if lc and not sc:
        return "local"
    if sc and not lc:
        return "server"
    return "both" if lc and sc else ""
from bll.brain.models import Customer  # noqa: E402
from bll.brain.settings import settings_from  # noqa: E402
from bll.brain.sync_customers import (  # noqa: E402
    HOW_DECIDED,
    HOW_ERP,
    HOW_LINKED,
    HOW_NAME,
    PICK_LOCAL,
    PICK_SERVER,
    SOURCE,
    Choices,
    apply_plan,
    build_plan,
    core_name,
    create_payload,
    erp_no_from_note,
    load_params,
    looks_like_junk,
    map_fields,
    norm_name,
    read_snapshot,
)
from bll.store import customers as store  # noqa: E402
from bll.store import db as db_mod  # noqa: E402

BASE = "http://106.15.230.133/sales"
TOKEN = "a" * 48

GUANLU = {
    "id": 1, "name": " 山东冠鲁 ", "short_name": "冠鲁", "company_type": "门窗厂",
    "tax_no": "91370104MAC3HJKW5N",
    "bank_info": {"bank": "潍坊农商银行", "account": "2390030334205000024051"},
    "address": "山东省潍坊市", "credit_note": "ERP编号 01862，月结 30 天",
    "owner_username": "sales01", "updated_at": "2026-09-23 10:40:00",
    "contacts": [{"id": 11, "name": "王总", "role": "总经理", "is_primary": True, "phone": "13800138000"},
                 {"id": 12, "name": "李工", "phone": "13900139000", "wechat": "ligong"}],
}
JCD = {"id": 2, "name": "金昌达", "owner_username": "sales02", "updated_at": "2026-09-01 09:00:00",
       "contacts": [{"id": 21, "name": "赵经理", "phone": "13700137000"}]}   # 没标主联系人


# ════════════════════════════════════════════════════════════════════ 假服务器

_CONTACT_KEYS = ("name", "role", "phone", "wechat", "note", "decision_role")


class FakeBrain:
    """内存里的明言大脑服务器（客户那几个接口 + /api/me）。"""

    def __init__(self, customers=(), *, admin: bool = True, username: str = "admin01") -> None:
        self.rows = {}
        self.admin = admin
        self.username = username
        #: 2026-10-08 服务器 `customers.share_with_company`：同公司的销售看得见全部客户（改仍只认归属人）
        self.share_reads = False
        self.calls = []
        self.fail = None            # callable(method, path) -> httpx.Response | Exception | None
        self._tick = 0
        self._contact_id = 1000
        for c in customers:
            row = copy.deepcopy(c)
            row.setdefault("contacts", [])
            for k in ("short_name", "tax_no", "address", "credit_note", "bank_info"):
                row.setdefault(k, None)
            self.rows[int(row["id"])] = row
        self._next = max(self.rows, default=0) + 100

    def stamp(self) -> str:
        self._tick += 1
        return f"2026-10-03 09:{self._tick // 60:02d}:{self._tick % 60:02d}"

    def visible(self, row, *, write: bool = False) -> bool:
        if not write and self.share_reads:
            return True
        return self.admin or row.get("owner_username") == self.username

    def handler(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path[len("/sales"):]
        body = json.loads(req.content) if req.content else None
        self.calls.append((req.method, path, body))
        if self.fail is not None:
            hit = self.fail(req.method, path)
            if isinstance(hit, Exception):
                raise hit
            if hit is not None:
                return hit
        if path == "/api/me":
            return httpx.Response(200, json={"username": self.username,
                                             "membership": "admin" if self.admin else "pro"})
        if path == "/api/customers" and req.method == "GET":
            params = dict(req.url.params)
            limit, offset = int(params.get("limit", 50)), int(params.get("offset", 0))
            q = params.get("q", "")
            rows = [r for r in self.rows.values() if self.visible(r) and not r.get("deleted")
                    and (not q or q in str(r.get("name") or ""))]
            return httpx.Response(200, json={"items": rows[offset:offset + limit], "total": len(rows)})
        if path == "/api/customers" and req.method == "POST":
            cid = self._next
            self._next += 1
            row = {"id": cid, "name": body["name"].strip(), "owner_username": body.get("owner_username")
                   or self.username, "updated_at": self.stamp(), "contacts": []}
            for k in ("short_name", "tax_no", "address", "credit_note", "bank_info"):
                row[k] = body.get(k)
            for c in body.get("contacts") or []:
                self._contact_id += 1
                row["contacts"].append(dict({k: c.get(k) for k in _CONTACT_KEYS}, id=self._contact_id,
                                            is_primary=bool(c.get("is_primary"))))
            self.rows[cid] = row
            return httpx.Response(200, json=row)
        m = re.match(r"^/api/customers/(\d+)$", path)
        if m:
            row = self.rows.get(int(m.group(1)))
            if row is None or row.get("deleted") or not self.visible(row, write=req.method != "GET"):
                return httpx.Response(404, json={"detail": "客户不存在或已删除"})
            if req.method == "GET":
                return httpx.Response(200, json=row)
            if req.method == "PATCH":
                for k in ("name", "short_name", "tax_no", "address", "credit_note", "bank_info"):
                    if k in body:
                        row[k] = body[k]
                if "contacts" in body:
                    have = {c["id"]: c for c in row["contacts"]}
                    out = []
                    for c in body["contacts"]:
                        if c.get("id") is not None:
                            if c["id"] not in have:
                                return httpx.Response(400, json={"detail": "联系人 id 不属于该客户，无法更新"})
                            out.append(dict({k: c.get(k) for k in _CONTACT_KEYS}, id=c["id"],
                                            is_primary=bool(c.get("is_primary"))))
                        else:
                            self._contact_id += 1
                            out.append(dict({k: c.get(k) for k in _CONTACT_KEYS}, id=self._contact_id,
                                            is_primary=bool(c.get("is_primary"))))
                    row["contacts"] = out
                row["updated_at"] = self.stamp()
                return httpx.Response(200, json=row)
        return httpx.Response(404, json={"detail": "没有这个接口"})

    def writes(self):
        return [(m, p, b) for m, p, b in self.calls if m in ("POST", "PATCH", "DELETE")]

    def by_name(self, name):
        return next(r for r in self.rows.values() if norm_name(r["name"]) == name)


def _client(fake: FakeBrain, page_size: int = 50) -> BrainClient:
    return BrainClient(BASE, TOKEN, settings_from({"customers": {"page_size": page_size}}),
                       username=fake.username, transport=httpx.MockTransport(fake.handler))


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "t.db")


@pytest.fixture
def conn(db_path):
    c = db_mod.connect(db_path)
    yield c
    c.close()


def _row(conn, name: str) -> dict:
    row = conn.execute("SELECT * FROM customers WHERE name = ?", (name,)).fetchone()
    assert row is not None, name
    return dict(row)


def _profile(row: dict) -> dict:
    return json.loads(row["profile_json"])


def _count(conn) -> int:
    return int(conn.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"])


def _raw_row(conn, name: str, **cols) -> int:
    """绕过 store 的归一，照合同导入那条路存一行没归一的名字。"""
    keys = ["name", *cols]
    conn.execute(f"INSERT INTO customers({', '.join(keys)}, updated_at) VALUES({', '.join('?' * len(keys))}, ?)",
                 [name, *cols.values(), "2026-09-01 08:00:00"])
    conn.commit()
    return int(conn.execute("SELECT id FROM customers WHERE name = ? ORDER BY id DESC", (name,)).fetchone()["id"])


def _sync(conn, client, *, same=(), not_same=(), ticks=None, picks=None, **kw):
    """读 → 算 → 照缺省（外加给的决定）写，一趟走完。"""
    snap = read_snapshot(conn, client)
    plan = build_plan(snap, same=same, not_same=not_same)
    res = apply_plan(conn, client, plan, Choices(ticks=dict(ticks or {}), picks=dict(picks or {}),
                                                  not_same=set(not_same)), **kw)
    return plan, res


# ════════════════════════════════════════════════════════════════════ 映射

def test_map_fields_maps_only_columns_the_local_table_has(conn) -> None:
    fields = map_fields(Customer.from_api(GUANLU))
    have = {r["name"] for r in conn.execute("PRAGMA table_info(customers)")}
    assert set(fields) <= have
    assert fields["name"] == "山东冠鲁"
    assert fields["short_name"] == "冠鲁" and fields["tax_no"] == "91370104MAC3HJKW5N"
    assert fields["bank"] == "潍坊农商银行" and fields["bank_account"] == "2390030334205000024051"
    assert fields["address"] == "山东省潍坊市"
    assert fields["contact"] == "王总" and fields["mobile"] == "13800138000"   # 主联系人
    assert fields["customer_no"] == "01862" and fields["salesman"] == "sales01"


def test_no_primary_contact_means_contact_and_mobile_stay_empty() -> None:
    fields = map_fields(Customer.from_api(JCD))
    assert fields["contact"] == "" and fields["mobile"] == ""     # 不替人挑一位当主联系人
    assert fields["customer_no"] == ""


@pytest.mark.parametrize(("note", "want"), [
    ("ERP编号 01862，月结 30 天", "01862"),
    ("月结 30 天；ERP 编号：A-12", "A-12"),
    ("月结 30 天", ""),
    (None, ""),
])
def test_erp_number_is_parsed_out_of_the_credit_note(note, want) -> None:
    assert erp_no_from_note(note) == want


def test_norm_name_collapses_inner_whitespace_like_the_store_does() -> None:
    assert norm_name("  山东　冠鲁 \n") == "山东 冠鲁"
    assert norm_name(None) == ""


@pytest.mark.parametrize(("name", "core"), [
    ("山东冠鲁百川幕墙有限公司", "冠鲁百川幕墙"),
    ("潍坊市冠鲁门窗有限公司", "冠鲁门窗"),
    ("信义玻璃（天津）有限公司", "信义玻璃"),
    ("宿州市张壮壮", "张壮壮"),
    ("北京赵瑞平", "赵瑞平"),
    ("山东金晶科技股份有限公司博山分公司", "金晶科技股份有限公司博山"),
    ("星城新能源玻璃厂", "星城新能源玻璃"),
])
def test_core_name_strips_regions_and_legal_words(name, core) -> None:
    assert core_name(name, load_params()) == core


@pytest.mark.parametrize(("name", "junk"), [
    ("000000", True), ("1", True), ("jxqc", True), ("测试", True), ("备片", True),
    ("【测试线索】锦绣前程-20260830202742", True), ("样品", True),
    ("山东冠鲁百川幕墙有限公司", False), ("北京赵瑞平", False),
])
def test_names_that_look_like_test_data_are_unticked_by_default(name, junk) -> None:
    assert looks_like_junk(name, load_params()) is junk


# ════════════════════════════════════════════════════════════════════ 读：一个字不写

def test_reading_writes_nothing_on_either_side(conn) -> None:
    store.create_customer(conn, "米兰之窗", {})
    fake = FakeBrain([GUANLU, JCD])
    snap = read_snapshot(conn, _client(fake))
    plan = build_plan(snap)
    assert fake.writes() == [] and _count(conn) == 1
    assert snap.runner == "admin01" and snap.admin is True
    assert [o.name for o in plan.server_only] == ["山东冠鲁", "金昌达"]
    assert [o.name for o in plan.local_only] == ["米兰之窗"]
    assert plan.has_work()


def test_pagination_walks_every_page_and_reports_progress(conn) -> None:
    fake = FakeBrain([dict(JCD, id=i, name=f"客户{i}") for i in range(1, 6)])
    seen = []
    snap = read_snapshot(conn, _client(fake), page_size=2, progress=lambda n, total: seen.append((n, total)))
    lists = [p for m, p, _b in fake.calls if m == "GET"]
    assert len(snap.server) == 5 and seen == [(2, 5), (4, 5), (5, 5)]
    assert lists.count("/api/customers") == 3


def test_cancel_while_reading_writes_nothing_and_says_so(conn) -> None:
    fake = FakeBrain([dict(JCD, id=i, name=f"客户{i}") for i in range(1, 6)])
    pages = []
    with pytest.raises(BrainError) as ei:
        read_snapshot(conn, _client(fake), page_size=2,
                      progress=lambda n, total: pages.append(n), cancel=lambda: len(pages) >= 1)
    assert ei.value.kind == "cancelled" and ei.value.message == "中途停下了：还没开始写，一个都没写。"
    assert fake.writes() == [] and _count(conn) == 0


def test_server_failure_while_reading_is_the_plain_error_and_nothing_is_written(conn) -> None:
    fake = FakeBrain([dict(JCD, id=i, name=f"客户{i}") for i in range(1, 6)])
    fake.fail = lambda m, p: httpx.Response(503, json={"detail": "服务器太忙"}) if p == "/api/customers" else None
    with pytest.raises(BrainError) as ei:
        read_snapshot(conn, _client(fake))
    assert "服务器太忙" in ei.value.message and _count(conn) == 0


def test_a_non_admin_reader_is_known_as_such(conn) -> None:
    fake = FakeBrain([dict(GUANLU, owner_username="sales01"), JCD], admin=False, username="sales01")
    snap = read_snapshot(conn, _client(fake))
    assert snap.admin is False and [c.id for c in snap.server] == [1]     # 只看得到自己名下的


# ════════════════════════════════════════════════════════════════════ 只在一边的

def test_server_only_customers_are_created_locally_with_provenance(conn) -> None:
    fake = FakeBrain([GUANLU, JCD])
    _plan, r = _sync(conn, _client(fake))
    assert r.local_created == 2 and _count(conn) == 2
    row = _row(conn, "山东冠鲁")
    assert row["source"] == SOURCE and row["contact"] == "王总" and row["customer_no"] == "01862"
    prof = _profile(row)
    assert prof["brain_id"] == 1 and prof["brain_updated_at"] == "2026-09-23 10:40:00"
    assert prof["sync_origin"] == "brain" and prof["sync_base"]["tax_no"] == "91370104MAC3HJKW5N"
    assert prof["brain_synced_at"] and row["updated_at"] == prof["brain_synced_at"]
    assert store.SOURCE_ZH[SOURCE] == "明言大脑"
    assert r.message.startswith("电脑端新建 2 家")


def test_local_only_customers_are_pushed_to_the_phone_by_an_admin(conn) -> None:
    cid = _raw_row(conn, "河北金昌达玻璃制品有限公司", short_name="金昌达", tax_no="91130000ABC",
                   bank="工行", bank_account="6222", address="河北沧州", contact="孙总", mobile="13512345678",
                   customer_no="02001", salesman="张三")
    fake = FakeBrain([])
    _plan, r = _sync(conn, _client(fake))
    assert r.server_created == 1
    posts = [b for m, p, b in fake.writes() if m == "POST"]
    assert posts == [{"name": "河北金昌达玻璃制品有限公司", "short_name": "金昌达", "tax_no": "91130000ABC",
                      "address": "河北沧州", "bank_info": {"bank": "工行", "account": "6222"},
                      "credit_note": "ERP编号 02001",
                      "contacts": [{"name": "孙总", "phone": "13512345678", "is_primary": True}]}]
    made = fake.by_name("河北金昌达玻璃制品有限公司")
    assert made["owner_username"] == "admin01"                    # 不带归属人：归在跑同步的账号名下
    prof = _profile(dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone()))
    assert prof["brain_id"] == made["id"] and prof["sync_origin"] == "local"
    # 第二趟：两边一样，一个字不写
    fake.calls.clear()
    plan2, r2 = _sync(conn, _client(fake))
    assert not plan2.has_work() and fake.writes() == [] and r2.server_created == 0


def test_a_non_admin_never_pushes_local_only_customers_and_is_told_why(conn) -> None:
    store.create_customer(conn, "米兰之窗", {})
    fake = FakeBrain([dict(GUANLU, owner_username="sales01")], admin=False, username="sales01")
    plan, r = _sync(conn, _client(fake))
    assert [o.default_on for o in plan.local_only] == [False]
    assert not [w for w in fake.writes() if w[0] == "POST"]
    assert r.not_admin_local_only == 1
    assert "电脑端独有的 1 家没建到手机端：这个账号只看得到自己名下的客户。" in r.message
    assert r.local_created == 1                                   # 手机端那家照样建到电脑端


def test_junk_is_unticked_by_default_and_an_untick_is_remembered(conn) -> None:
    junk = _raw_row(conn, "000000")
    keep = _raw_row(conn, "天津保建节能玻璃有限公司")
    fake = FakeBrain([])
    snap = read_snapshot(conn, _client(fake))
    plan = build_plan(snap)
    on = {o.name: o.default_on for o in plan.local_only}
    assert on == {"000000": False, "天津保建节能玻璃有限公司": True}
    apply_plan(conn, _client(fake), plan, Choices(ticks={f"L{keep}": False}, reviewed=True))   # 人把好的那家也去掉了勾
    assert fake.writes() == []
    for lid in (junk, keep):
        row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (lid,)).fetchone())
        assert _profile(row).get("brain_push_skip") is True
    plan2 = build_plan(read_snapshot(conn, _client(fake)))
    assert all(not o.default_on and o.skipped_before for o in plan2.local_only)
    assert not plan2.has_work()                                   # 只剩人没勾过的：不再弹清单


def test_an_existing_same_name_on_the_phone_at_write_time_is_linked_not_duplicated(conn) -> None:
    cid = _raw_row(conn, "米兰之窗")
    fake = FakeBrain([])
    snap = read_snapshot(conn, _client(fake))
    plan = build_plan(snap)
    fake.rows[50] = {"id": 50, "name": "米兰之窗", "owner_username": "sales03", "contacts": [],
                     "updated_at": "2026-10-03 08:00:00"}       # 看清单的这几分钟里手机端有人建了
    r = apply_plan(conn, _client(fake), plan, Choices())
    assert r.server_created == 0 and r.server_linked == 1
    assert not [w for w in fake.writes() if w[0] == "POST"]
    prof = _profile(dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone()))
    assert prof["brain_id"] == 50 and prof["sync_origin"] == "none"   # 不是从这边推过去的：不当镜像


def test_a_linked_customer_deleted_on_the_phone_is_not_recreated(conn) -> None:
    fake = FakeBrain([GUANLU])
    _sync(conn, _client(fake))
    fake.rows[1]["deleted"] = True
    fake.calls.clear()
    plan, r = _sync(conn, _client(fake))
    assert plan.linked_gone == 1 and plan.local_only == []
    assert fake.writes() == [] and _count(conn) == 1              # 电脑端那一行留着
    assert "1 家手机端已经没有了，电脑端那一行留着。" in r.message


def test_a_customer_without_a_name_is_skipped_and_said(conn) -> None:
    plan, r = _sync(conn, _client(FakeBrain([{"id": 5, "contacts": []}, JCD])))
    assert plan.no_name == 1 and r.local_created == 1 and _count(conn) == 1
    assert "手机端 1 家没有名称，跳过了。" in r.message


def test_same_name_twins_on_the_phone_make_one_local_row(conn) -> None:
    plan, r = _sync(conn, _client(FakeBrain([GUANLU, dict(GUANLU, id=9)])))
    assert r.local_created == 1 and _count(conn) == 1 and plan.same_name_server == 1
    assert "手机端有 1 家与别的客户同名，没建到电脑端。" in r.message


# ════════════════════════════════════════════════════════════════════ 对上的：逐格

def test_blank_cells_are_filled_both_ways_and_nothing_else_moves(conn) -> None:
    cid = _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000", address="", tax_no="",
                   bank="", bank_account="", short_name="", customer_no="")
    server = dict(GUANLU, tax_no=None, address=None)
    conn.execute("UPDATE customers SET tax_no = ? WHERE id = ?", ("TAX-LOCAL", cid))
    conn.commit()
    fake = FakeBrain([server])
    plan, r = _sync(conn, _client(fake))
    pair = plan.pairs[0]
    assert pair.how == HOW_NAME
    sides = {(c.col, c.side) for c in pair.changes}
    assert ("tax_no", "server") in sides and ("bank", "local") in sides and ("short_name", "local") in sides
    patches = [b for m, p, b in fake.writes() if m == "PATCH"]
    assert patches == [{"tax_no": "TAX-LOCAL"}]                   # 只发要补的那一格
    row = _row(conn, "山东冠鲁")
    assert row["bank"] == "潍坊农商银行" and row["short_name"] == "冠鲁" and row["customer_no"] == "01862"
    assert row["tax_no"] == "TAX-LOCAL" and fake.rows[1]["tax_no"] == "TAX-LOCAL"
    assert row["source"] == "" and _profile(row)["brain_id"] == 1
    assert r.local_rows == 1 and r.server_rows == 1


def test_different_values_on_both_sides_are_listed_and_left_alone(conn) -> None:
    _raw_row(conn, "山东冠鲁", address="山东省潍坊市奎文区", contact="王总", mobile="13800138000")
    fake = FakeBrain([GUANLU])
    plan, r = _sync(conn, _client(fake))
    cfs = plan.conflicts()
    assert [(c.col, c.local, c.server, c.base) for c in cfs] == [
        ("address", "山东省潍坊市奎文区", "山东省潍坊市", None)]
    assert r.conflicts_left == 1 and "两边不一样的 1 处没动。" in r.message
    assert _row(conn, "山东冠鲁")["address"] == "山东省潍坊市奎文区"
    assert not [b for m, p, b in fake.writes() if b and "address" in b]


@pytest.mark.parametrize(("pick", "local_after", "server_after"), [
    (PICK_LOCAL, "山东省潍坊市奎文区", "山东省潍坊市奎文区"),
    (PICK_SERVER, "山东省潍坊市", "山东省潍坊市"),
])
def test_a_picked_side_wins_that_one_cell(conn, pick, local_after, server_after) -> None:
    _raw_row(conn, "山东冠鲁", address="山东省潍坊市奎文区", contact="王总", mobile="13800138000")
    fake = FakeBrain([GUANLU])
    snap = read_snapshot(conn, _client(fake))
    plan = build_plan(snap)
    key = plan.conflicts()[0].key
    r = apply_plan(conn, _client(fake), plan, Choices(picks={key: pick}))
    assert r.conflicts_left == 0
    assert _row(conn, "山东冠鲁")["address"] == local_after and fake.rows[1]["address"] == server_after
    plan2 = build_plan(read_snapshot(conn, _client(fake)))
    assert plan2.conflicts() == []


def test_contact_name_clash_carries_the_phone_along(conn) -> None:
    _raw_row(conn, "山东冠鲁", contact="孙经理", mobile="")
    fake = FakeBrain([GUANLU])
    snap = read_snapshot(conn, _client(fake))
    plan = build_plan(snap)
    cf = plan.conflicts()
    assert [(c.col, c.local, c.server) for c in cf] == [("contact", "孙经理", "王总　13800138000")]
    assert not [c for c in plan.changes() if c.col == "mobile"]    # 别人的电话不挂到孙经理名下
    apply_plan(conn, _client(fake), plan, Choices(picks={cf[0].key: PICK_SERVER}))
    row = _row(conn, "山东冠鲁")
    assert (row["contact"], row["mobile"]) == ("王总", "13800138000")


def test_picking_the_computers_contact_adds_a_person_instead_of_renaming_one(conn) -> None:
    """主联系人换了个人：手机端那一位不改名（挂在他名下的会话记录不能变成别人的），另加一位标成主联系人。"""
    _raw_row(conn, "山东冠鲁", contact="孙经理", mobile="13512345678")
    fake = FakeBrain([GUANLU])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    cf = plan.conflicts()[0]
    apply_plan(conn, _client(fake), plan, Choices(picks={cf.key: PICK_LOCAL}))
    people = {c["name"]: c for c in fake.rows[1]["contacts"]}
    assert set(people) == {"王总", "李工", "孙经理"}
    assert people["王总"]["is_primary"] is False and people["王总"]["phone"] == "13800138000"
    assert people["孙经理"]["is_primary"] is True and people["孙经理"]["phone"] == "13512345678"
    assert people["王总"]["id"] == 11 and people["李工"]["wechat"] == "ligong"   # 别的人一个字段不丢
    plan2 = build_plan(read_snapshot(conn, _client(fake)))
    assert plan2.conflicts() == []


def test_phones_and_tax_numbers_compare_by_meaning(conn) -> None:
    _raw_row(conn, "山东冠鲁", contact="王总", mobile="138 0013 8000", tax_no="91370104mac3hjkw5n")
    plan = build_plan(read_snapshot(conn, _client(FakeBrain([GUANLU]))))
    assert plan.conflicts() == []
    assert not [c for c in plan.changes() if c.col in ("mobile", "tax_no")]


def test_server_patch_carries_every_contact_whole_and_merges_bank_info(conn) -> None:
    _raw_row(conn, "金昌达", contact="孙总", mobile="13512345678", bank_account="6222-LOCAL")
    server = dict(JCD, bank_info={"bank": "沧州银行", "account": None},
                  contacts=[{"id": 21, "name": "赵经理", "role": "采购", "phone": "13700137000",
                             "wechat": "zhao", "note": "只接上午电话", "decision_role": "采购负责人"}])
    fake = FakeBrain([server])
    _sync(conn, _client(fake))
    patch = [b for m, p, b in fake.writes() if m == "PATCH"][0]
    assert patch["bank_info"] == {"bank": "沧州银行", "account": "6222-LOCAL"}   # 没改的那一半照重取回来的
    assert patch["contacts"][0] == {"id": 21, "name": "赵经理", "role": "采购", "phone": "13700137000",
                                    "wechat": "zhao", "note": "只接上午电话", "decision_role": "采购负责人",
                                    "is_primary": False}             # 别的联系人一个字段都不丢
    assert patch["contacts"][1]["name"] == "孙总" and patch["contacts"][1]["is_primary"] is True
    assert "id" not in patch["contacts"][1]
    after = fake.rows[2]
    assert [c["name"] for c in after["contacts"]] == ["赵经理", "孙总"]
    assert after["contacts"][0]["wechat"] == "zhao"


def test_a_same_named_contact_is_marked_primary_instead_of_added_twice(conn) -> None:
    _raw_row(conn, "金昌达", contact="赵经理", mobile="")
    fake = FakeBrain([JCD])
    _sync(conn, _client(fake))
    contacts = fake.rows[2]["contacts"]
    assert len(contacts) == 1 and contacts[0]["is_primary"] is True and contacts[0]["id"] == 21
    # 他的电话这一趟清单上没有（读的时候手机端还没有主联系人），不顺手写；下一趟摆出来补
    assert _row(conn, "金昌达")["mobile"] == ""
    plan2, _r = _sync(conn, _client(fake))
    assert [(c.col, c.side, c.new) for c in plan2.changes()] == [("mobile", "local", "13700137000")]
    assert _row(conn, "金昌达")["mobile"] == "13700137000"


def test_a_phone_without_a_contact_name_is_not_pushed_and_is_said(conn) -> None:
    _raw_row(conn, "金昌达", mobile="13512345678")
    fake = FakeBrain([JCD])
    plan, r = _sync(conn, _client(fake))
    assert not [b for m, p, b in fake.writes() if m == "PATCH" and "contacts" in b]
    assert plan.no_contact_name == 1
    assert "1 家只有电话没有联系人姓名，电话没写到手机端。" in r.message


def test_the_erp_number_goes_into_the_credit_note_without_touching_the_rest(conn) -> None:
    _raw_row(conn, "金昌达", customer_no="02001")
    fake = FakeBrain([dict(JCD, credit_note="月结 30 天")])
    _sync(conn, _client(fake))
    assert fake.rows[2]["credit_note"] == "月结 30 天；ERP编号 02001"
    assert erp_no_from_note(fake.rows[2]["credit_note"]) == "02001"


def test_an_erp_number_owned_by_another_row_is_not_written(conn) -> None:
    other = _raw_row(conn, "别家玻璃", customer_no="01862")
    _raw_row(conn, "山东冠鲁")
    plan, r = _sync(conn, _client(FakeBrain([GUANLU])))
    assert plan.no_conflicts == 1 and _row(conn, "山东冠鲁")["customer_no"] == ""
    assert "1 格 ERP 编号在另一边属于别的客户，没写。" in r.message
    # 「别家玻璃」的 ERP 编号就是手机端那一家的：可能是同一家，摆出来问人，不建到手机端
    assert [(c.lid, c.sid, c.kind) for c in plan.candidates] == [(other, 1, "local_dup")]
    assert "ERP 编号相同" in plan.candidates[0].why and plan.local_only == []


def test_a_stored_name_with_odd_spacing_is_matched_not_duplicated(conn) -> None:
    cid = _raw_row(conn, "山东　冠鲁", contact="王总")
    _plan, r = _sync(conn, _client(FakeBrain([dict(GUANLU, name="山东　冠鲁")])))
    assert _count(conn) == 1 and r.local_created == 0
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone())
    assert row["tax_no"] == "91370104MAC3HJKW5N"


def test_case_only_differences_do_not_make_a_second_row(conn) -> None:
    _raw_row(conn, "abc幕墙")
    plan, r = _sync(conn, _client(FakeBrain([dict(JCD, name="ABC幕墙")])))
    assert _count(conn) == 1 and r.local_created == 0 and plan.pairs[0].how == HOW_NAME


def test_the_erp_number_is_a_matching_key(conn) -> None:
    cid = _raw_row(conn, "山东冠鲁玻璃有限公司", customer_no="01862", contact="王总")
    plan, r = _sync(conn, _client(FakeBrain([GUANLU])))
    assert _count(conn) == 1 and r.local_created == 0 and plan.pairs[0].how == HOW_ERP
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone())
    assert row["name"] == "山东冠鲁玻璃有限公司"                     # 名称不动


def test_the_recorded_link_wins_over_a_same_named_twin(conn) -> None:
    fake = FakeBrain([GUANLU])
    _sync(conn, _client(fake))                                    # 记下 brain_id = 1
    fake.rows[9] = dict(copy.deepcopy(GUANLU), id=9,
                        contacts=[{"id": 91, "name": "李总", "is_primary": True, "phone": "13900000000"}])
    fake.rows = {9: fake.rows[9], 1: fake.rows[1]}                 # 同名的那家排到了前面
    plan, _r = _sync(conn, _client(fake))
    assert plan.pairs[0].how == HOW_LINKED and plan.pairs[0].sid == 1
    assert _row(conn, "山东冠鲁")["contact"] == "王总"
    # 同名、同税号的那一家：问人是不是重复的一份，不建（电脑端一个名字也建不了第二行）
    assert [(c.sid, c.kind) for c in plan.candidates] == [(9, "server_dup")]
    assert plan.server_only == [] and _count(conn) == 1


# ════════════════════════════════════════════════════════════════════ 上次同步之后

def _ticking(monkeypatch, prefix="2026-10-03 10:00"):
    from bll import clock

    tick = {"n": 0}

    def now() -> str:                                             # 每次调都过一秒：不许靠同一秒蒙混
        tick["n"] += 1
        return f"{prefix}:{tick['n']:02d}"

    monkeypatch.setattr(clock, "now_str", now)


def test_running_twice_is_idempotent(conn, monkeypatch) -> None:
    _ticking(monkeypatch)
    _raw_row(conn, "米兰之窗", contact="钱总")
    fake = FakeBrain([GUANLU, JCD])
    _sync(conn, _client(fake))
    before = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM customers")}
    fake.calls.clear()
    plan, r = _sync(conn, _client(fake))
    assert not plan.has_work() and fake.writes() == []
    assert {r["id"]: dict(r) for r in conn.execute("SELECT * FROM customers")} == before
    assert (r.local_created, r.server_created, r.local_rows, r.server_rows) == (0, 0, 0, 0)


def test_a_brain_created_untouched_row_follows_the_phone(conn, monkeypatch) -> None:
    _ticking(monkeypatch)
    fake = FakeBrain([GUANLU])
    _sync(conn, _client(fake))
    fake.rows[1].update(short_name=None, tax_no="NEW-TAX", updated_at="2026-09-24 08:00:00",
                        contacts=[{"id": 11, "name": "王总2", "is_primary": True, "phone": "13811111111"}])
    plan, r = _sync(conn, _client(fake))
    assert plan.pairs[0].local_mirror and {c.kind for c in plan.changes()} == {"follow"}
    assert plan.conflicts() == []
    row = _row(conn, "山东冠鲁")
    assert row["contact"] == "王总2" and row["mobile"] == "13811111111" and row["tax_no"] == "NEW-TAX"
    assert row["short_name"] == ""                                # 手机端清空的这边也清空
    assert row["source"] == SOURCE and row["updated_at"] == _profile(row)["brain_synced_at"]


def test_a_locally_edited_brain_row_stops_following_and_lists_the_clash(conn, monkeypatch) -> None:
    _ticking(monkeypatch)
    fake = FakeBrain([GUANLU])
    _sync(conn, _client(fake))
    cid = _row(conn, "山东冠鲁")["id"]
    store.update_customer(conn, cid, {"address": "山东省潍坊市高新区"})   # 人在电脑端改了一格
    edited = _row(conn, "山东冠鲁")
    fake.rows[1].update(tax_no="NEW-TAX", updated_at="2026-09-24 08:00:00")
    plan, r = _sync(conn, _client(fake))
    assert not plan.pairs[0].local_mirror
    cf = {c.col: c for c in plan.conflicts()}
    assert set(cf) == {"address", "tax_no"}
    assert _changed_side(cf["address"]) == "local" and _changed_side(cf["tax_no"]) == "server"
    row = _row(conn, "山东冠鲁")
    assert row["address"] == "山东省潍坊市高新区" and row["tax_no"] == "91370104MAC3HJKW5N"
    assert row["updated_at"] == edited["updated_at"]               # 人改的时刻不被同步刷掉
    assert fake.rows[1]["address"] == "山东省潍坊市"                 # 也没推到手机端


def test_a_value_a_human_cleared_locally_is_not_refilled(conn, monkeypatch) -> None:
    _ticking(monkeypatch)
    fake = FakeBrain([GUANLU])
    _sync(conn, _client(fake))
    cid = _row(conn, "山东冠鲁")["id"]
    store.update_customer(conn, cid, {"short_name": ""})          # 人清掉了简称
    plan, _r = _sync(conn, _client(fake))
    assert _row(conn, "山东冠鲁")["short_name"] == ""
    assert [(c.col, c.local, c.server, _changed_side(c)) for c in plan.conflicts()] == [
        ("short_name", "", "冠鲁", "local")]


def test_a_value_cleared_on_the_phone_is_not_pushed_back(conn, monkeypatch) -> None:
    _ticking(monkeypatch)
    _raw_row(conn, "山东冠鲁", address="山东省潍坊市", contact="王总", mobile="13800138000")
    fake = FakeBrain([GUANLU])
    _sync(conn, _client(fake))                                    # 记下两边一致的那几格
    fake.rows[1]["address"] = None                                # 手机端有人清掉了地址
    fake.calls.clear()
    plan, _r = _sync(conn, _client(fake))
    assert [(c.col, _changed_side(c)) for c in plan.conflicts()] == [("address", "server")]
    assert fake.writes() == [] and fake.rows[1]["address"] is None


def test_a_customer_pushed_from_here_follows_later_local_edits(conn, monkeypatch) -> None:
    _ticking(monkeypatch)
    cid = _raw_row(conn, "米兰之窗", address="北京朝阳")
    fake = FakeBrain([])
    _sync(conn, _client(fake))                                    # 建到手机端：sync_origin = local
    store.update_customer(conn, cid, {"address": "北京海淀"})
    plan, r = _sync(conn, _client(fake))
    assert plan.pairs[0].server_mirror and [(c.col, c.side, c.kind) for c in plan.changes()] == [
        ("address", "server", "follow")]
    assert fake.by_name("米兰之窗")["address"] == "北京海淀"
    fake.by_name("米兰之窗")["tax_no"] = "PHONE-TAX"              # 手机端有人动过：不再跟着走
    fake.by_name("米兰之窗")["updated_at"] = "2026-10-03 23:00:00"
    store.update_customer(conn, cid, {"address": "北京丰台"})
    plan3 = build_plan(read_snapshot(conn, _client(fake)))
    assert not plan3.pairs[0].server_mirror
    assert [(c.col, _changed_side(c)) for c in plan3.conflicts()] == [("address", "local")]


# ════════════════════════════════════════════════════════════════════ 可能是同一家

def test_near_duplicate_names_are_asked_not_merged_and_held_back(conn) -> None:
    _raw_row(conn, "山东冠鲁百川幕墙有限公司")
    fake = FakeBrain([dict(GUANLU, name="冠鲁百川", short_name="冠鲁")])
    plan, r = _sync(conn, _client(fake))
    assert [(c.lf["name"], c.sf["name"]) for c in plan.candidates] == [("山东冠鲁百川幕墙有限公司", "冠鲁百川")]
    assert "一个名字包含另一个" in plan.candidates[0].why
    assert plan.server_only == [] and plan.local_only == []        # 没定的两边都不动
    assert fake.writes() == [] and _count(conn) == 1 and r.undecided == 1
    assert "可能是同一家、还没认定的 1 对没动。" in r.message


@pytest.mark.parametrize(("local", "server", "why"), [
    (dict(name="潍坊市冠鲁门窗"), dict(name="冠鲁门窗有限公司"), "去掉地名和公司字样后同名"),
    (dict(name="潍坊冠鲁门窗"), dict(name="冠鲁门窗有限公司"), "一个名字包含另一个"),
    (dict(name="甲玻璃", tax_no="91370104MAC3HJKW5N"), dict(name="乙门窗", tax_no="91370104MAC3HJKW5N"), "税号相同"),
    (dict(name="甲玻璃", mobile="13800138000"),
     dict(name="乙门窗", contacts=[{"id": 5, "name": "王总", "phone": "+86 138-0013-8000"}]), "电话相同"),
    (dict(name="天津南玻节能玻璃科技"), dict(name="天津南玻节能坡璃科技"), "名字很像"),
])
def test_each_kind_of_evidence_is_named(conn, local, server, why) -> None:
    _raw_row(conn, local.pop("name"), **local)
    plan = build_plan(read_snapshot(conn, _client(FakeBrain([dict({"id": 7, "contacts": []}, **server)]))))
    assert len(plan.candidates) == 1 and why in plan.candidates[0].why


def test_unrelated_names_are_not_asked(conn) -> None:
    _raw_row(conn, "天津南玻节能玻璃有限公司")
    plan = build_plan(read_snapshot(conn, _client(FakeBrain([dict(JCD, id=7, name="天津旗滨节能玻璃有限公司")]))))
    assert plan.candidates == [] and len(plan.local_only) == len(plan.server_only) == 1


def test_deciding_same_links_them_and_the_link_is_remembered(conn) -> None:
    lid = _raw_row(conn, "山东冠鲁百川幕墙有限公司", address="潍坊")
    fake = FakeBrain([dict(GUANLU, name="冠鲁百川", address=None)])
    plan, r = _sync(conn, _client(fake), same=[(lid, 1)])
    assert plan.candidates == [] and plan.pairs[0].how == HOW_DECIDED
    assert fake.rows[1]["address"] == "潍坊" and _count(conn) == 1
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (lid,)).fetchone())
    assert row["name"] == "山东冠鲁百川幕墙有限公司" and fake.rows[1]["name"] == "冠鲁百川"   # 名称各留各的
    plan2 = build_plan(read_snapshot(conn, _client(fake)))
    assert plan2.pairs[0].how == HOW_LINKED and not plan2.has_work()


def test_deciding_not_same_is_remembered_and_each_side_gets_the_other(conn) -> None:
    lid = _raw_row(conn, "山东冠鲁百川幕墙有限公司")
    fake = FakeBrain([dict(GUANLU, name="冠鲁百川")])
    snap = read_snapshot(conn, _client(fake))
    plan = build_plan(snap, not_same=[(lid, 1)])
    assert plan.candidates == []
    assert [o.name for o in plan.local_only] == ["山东冠鲁百川幕墙有限公司"]
    assert [o.name for o in plan.server_only] == ["冠鲁百川"]
    r = apply_plan(conn, _client(fake), plan, Choices(not_same={(lid, 1)}))
    assert r.not_same_saved == 1 and r.local_created == 1 and r.server_created == 1
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (lid,)).fetchone())
    assert _profile(row)["brain_not_same"] == [1]
    plan2 = build_plan(read_snapshot(conn, _client(fake)))
    assert plan2.candidates == []                                  # 认过「不是」的不再问


def test_cancelling_the_preview_forgets_the_decisions(conn) -> None:
    """人在清单上认了、最后没点「同步」：什么都不写，下次接着问。"""
    _raw_row(conn, "山东冠鲁百川幕墙有限公司")
    fake = FakeBrain([dict(GUANLU, name="冠鲁百川")])
    snap = read_snapshot(conn, _client(fake))
    build_plan(snap, not_same=[(1, 1)])                            # 只算、不写
    plan2 = build_plan(read_snapshot(conn, _client(fake)))
    assert len(plan2.candidates) == 1 and fake.writes() == []


# ════════════════════════════════════════════════════════════════════ 写之前再核一次 / 出错 / 停下

def test_a_cell_changed_after_the_preview_is_left_alone(conn) -> None:
    cid = _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000", tax_no="TAX-LOCAL")
    fake = FakeBrain([dict(GUANLU, tax_no=None)])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    store.update_customer(conn, cid, {"bank": "电脑端刚填的"})       # 看清单的时候电脑端有人填了开户行
    fake.rows[1]["tax_no"] = "手机端刚填的"                          # 手机端也有人填了税号
    r = apply_plan(conn, _client(fake), plan, Choices())
    assert r.changed_meanwhile == 2
    assert _row(conn, "山东冠鲁")["bank"] == "电脑端刚填的" and fake.rows[1]["tax_no"] == "手机端刚填的"
    assert "2 格在这期间被人改过，没动。" in r.message


def test_an_unticked_fill_is_not_written(conn) -> None:
    _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000")
    fake = FakeBrain([GUANLU])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    bank = next(c for c in plan.changes() if c.col == "bank")
    apply_plan(conn, _client(fake), plan, Choices(ticks={bank.key: False}))
    row = _row(conn, "山东冠鲁")
    assert row["bank"] == "" and row["tax_no"] == "91370104MAC3HJKW5N"


def test_a_server_outage_stops_the_phone_side_but_the_computer_side_goes_on(conn) -> None:
    _raw_row(conn, "米兰之窗")
    _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000", tax_no="TAX-LOCAL")
    fake = FakeBrain([dict(GUANLU, tax_no=None), JCD])
    plan = build_plan(read_snapshot(conn, _client(fake)))

    def down(method, path):
        if path != "/api/me":
            raise httpx.ConnectError("连不上", request=httpx.Request(method, BASE + path))
        return None

    fake.fail = down
    r = apply_plan(conn, _client(fake), plan, Choices())
    assert r.server_error and r.server_created == 0 and r.server_rows == 0
    assert r.local_created == 1 and _row(conn, "山东冠鲁")["bank"] == "潍坊农商银行"
    assert "手机端那边出错了：" in r.message and "手机端剩下的 1 项没做。" in r.message


def test_a_timed_out_create_is_reported_as_unsure(conn) -> None:
    _raw_row(conn, "米兰之窗")
    fake = FakeBrain([])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    fake.fail = lambda m, p: (httpx.ReadTimeout("慢", request=httpx.Request(m, BASE + p))
                              if m == "POST" else None)
    r = apply_plan(conn, _client(fake), plan, Choices())
    assert r.uncertain_created == 1 and r.server_created == 0
    assert "1 家建到手机端时没拿到回应，不确定建上没有。" in r.message
    row = _row(conn, "米兰之窗")
    assert "brain_id" not in _profile(row)                        # 下次按名字对上，不会多建一家


def test_a_refused_patch_skips_only_that_customer(conn) -> None:
    _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000", tax_no="TAX-1")
    _raw_row(conn, "金昌达", tax_no="TAX-2")
    fake = FakeBrain([dict(GUANLU, tax_no=None), JCD])
    fake.fail = lambda m, p: (httpx.Response(400, json={"detail": "税号格式不对"})
                              if m == "PATCH" and p.endswith("/1") else None)
    _plan, r = _sync(conn, _client(fake))
    assert r.server_refused == 1 and r.server_rows == 1 and fake.rows[2]["tax_no"] == "TAX-2"
    assert "手机端没收下 1 家的改动：税号格式不对" in r.message


def test_cancel_while_writing_keeps_what_was_done_and_says_so(conn, db_path) -> None:
    for i in range(1, 6):
        _raw_row(conn, f"本地{i}号玻璃")
    fake = FakeBrain([dict(JCD, id=50 + i, name=f"远方{i}号门窗") for i in range(1, 4)])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    done = []
    r = apply_plan(conn, _client(fake), plan, Choices(), progress=lambda d, t: done.append(d),
                   cancel=lambda: len(done) >= 2)
    assert r.cancelled and r.done == 2
    assert r.message.startswith(f"中途停下了：{r.total} 项做了 2 项，后面的没同步。")
    other = db_mod.connect(db_path)                               # 另一条连接看得到 = 真提交了
    try:
        assert _count(other) == 5 + 2
    finally:
        other.close()


def test_values_too_long_for_the_shared_db_are_skipped_not_truncated(conn) -> None:
    from bll.brain.sync_customers import column_limits

    limits = column_limits()
    assert limits.get("name") == 200 and limits.get("customer_no") == 32
    _raw_row(conn, "金昌达")
    long_no = dict(JCD, credit_note="ERP编号 " + "9" * 40)
    plan, r = _sync(conn, _client(FakeBrain([dict(GUANLU, name="冠" * 201), long_no])))
    assert plan.too_long == 1 and plan.trimmed == 1 and _count(conn) == 1
    assert _row(conn, "金昌达")["customer_no"] == ""
    assert "1 家名称超过共库那一列的长度" in r.message and "1 格太长没写" in r.message


def test_create_payload_carries_only_what_is_filled() -> None:
    body, counts = create_payload({"name": "米兰之窗", "short_name": "", "tax_no": "", "bank": "",
                                   "bank_account": "", "address": "", "contact": "", "mobile": "139",
                                   "customer_no": "", "salesman": "张三"})
    assert body == {"name": "米兰之窗"} and counts == {"no_contact_name": 1}


# ════════════════════════════════════════════════════════════════════ 2026-10-03 提交前复核逮到的

def test_review_picking_the_computer_contact_keeps_the_other_persons_phone(conn) -> None:
    """复核 HIGH：电脑端联系人「李工」没写电话、手机端主联系人是王总、另有一位李工 139…：选「用电脑端的」，
    手机端的李工标成主联系人，**他原有的电话不许被写成空**。"""
    _raw_row(conn, "山东冠鲁", contact="李工", mobile="")
    fake = FakeBrain([GUANLU])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    cf = plan.conflicts()[0]
    apply_plan(conn, _client(fake), plan, Choices(picks={cf.key: PICK_LOCAL}))
    people = {c["name"]: c for c in fake.rows[1]["contacts"]}
    assert people["李工"]["is_primary"] is True and people["李工"]["phone"] == "13900139000"
    assert people["王总"]["is_primary"] is False and people["王总"]["phone"] == "13800138000"


def test_review_no_local_write_transaction_spans_a_network_call(conn, db_path) -> None:
    """复核：20 行一提交、中间夹着 GET / PATCH，别的连接这期间写不进去（database is locked）。
    现在发请求之前先提交：每一次请求到达服务器时，另一条连接都写得进去。"""
    import sqlite3

    for i in range(3):
        _raw_row(conn, f"客户{i}号", contact="王总", mobile="13800138000", tax_no=f"TAX-{i}")
    fake = FakeBrain([dict(GUANLU, id=10 + i, name=f"客户{i}号", tax_no=None) for i in range(3)])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    blocked = []

    def probe(method, path):
        if method in ("GET", "PATCH") and path.startswith("/api/customers/"):
            other = sqlite3.connect(db_path, timeout=0.2)
            try:
                other.execute("UPDATE customers SET note = 'x' WHERE id = 1")
                other.commit()
            except sqlite3.OperationalError as exc:
                blocked.append(str(exc))
            finally:
                other.close()
        return None

    fake.fail = probe
    r = apply_plan(conn, _client(fake), plan, Choices())
    assert r.server_rows == 3 and blocked == []


def test_review_a_width_variant_of_an_existing_name_is_not_inserted(conn) -> None:
    """复核：共库的唯一索引全角半角不分。「米兰之窗（北京）」已经在电脑端，手机端冒出「米兰之窗(北京)」：
    不当只在手机端去插（插了共库回 1062，整趟写崩）。"""
    _raw_row(conn, "米兰之窗（北京）")
    plan, r = _sync(conn, _client(FakeBrain([dict(JCD, id=3, name="米兰之窗(北京)")])))
    assert plan.server_only == [] and _count(conn) == 1
    assert plan.pairs and plan.pairs[0].sid == 3                    # 名字键相同：直接对上


def test_review_a_unique_index_hit_at_insert_time_counts_and_goes_on(conn, monkeypatch) -> None:
    """插的时候撞上唯一索引（共库排序规则比我们认的宽）：算「已经有了」，后面的照写，不让整趟写崩。"""
    from bll.brain import sync_customers as sc

    fake = FakeBrain([dict(JCD, id=3, name="米兰之窗"), dict(JCD, id=4, name="金昌达")])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    _raw_row(conn, "米兰之窗")                                      # 读完之后有人建了同名的
    monkeypatch.setattr(sc, "name_key", lambda name: "never-" + str(name))   # 让事前那道查不出来
    r = apply_plan(conn, _client(fake), plan, Choices())
    assert r.local_existing == 1 and r.local_created == 1 and _count(conn) == 2


def test_review_siblings_of_a_decided_pair_stay_held_and_asked(conn) -> None:
    """复核：两行都像手机端同一家，认了其中一对「是同一家」，另一行原先被挤出来、缺省勾着建到了手机端。
    现在它仍然摆着问（它对上的那一家已经有主了，认「是」= 这一行是重复的那一份）。"""
    l1 = _raw_row(conn, "山东冠鲁百川幕墙有限公司")
    l2 = _raw_row(conn, "冠鲁百川幕墙")
    fake = FakeBrain([dict(GUANLU, name="冠鲁百川")])
    snap = read_snapshot(conn, _client(fake))
    plan = build_plan(snap, same=[(l1, 1)])
    assert [(c.lid, c.kind) for c in plan.candidates] == [(l2, "local_dup")]
    assert plan.local_only == []
    plan2 = build_plan(snap, same=[(l1, 1), (l2, 1)])
    assert plan2.candidates == [] and plan2.local_only == [] and plan2.new_same_as == {l2: 1}
    r = apply_plan(conn, _client(fake), plan2, Choices())
    assert r.dup_saved == 1 and r.server_created == 0
    plan3 = build_plan(read_snapshot(conn, _client(fake)))          # 记住了：不再问、也不建
    assert plan3.candidates == [] and plan3.local_only == []


def test_review_a_near_duplicate_of_a_linked_customer_is_asked_not_created(conn) -> None:
    """复核：手机端新冒出一家，税号电话都和电脑端早已对上的那一行一样——原先直接建到电脑端。"""
    lid = _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000")
    fake = FakeBrain([GUANLU])
    _sync(conn, _client(fake))
    fake.rows[30] = dict(copy.deepcopy(GUANLU), id=30, name="冠鲁门窗（新）")
    plan = build_plan(read_snapshot(conn, _client(fake)))
    assert [(c.lid, c.sid, c.kind) for c in plan.candidates] == [(lid, 30, "server_dup")]
    assert plan.server_only == []
    plan2 = build_plan(read_snapshot(conn, _client(fake)), same=[(lid, 30)])
    r = apply_plan(conn, _client(fake), plan2, Choices())
    assert r.dup_saved == 1 and r.local_created == 0
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (lid,)).fetchone())
    assert _profile(row)["brain_also"] == [30] and _profile(row)["brain_id"] == 1
    plan3 = build_plan(read_snapshot(conn, _client(fake)))
    assert plan3.candidates == [] and plan3.server_only == []


def test_review_relinking_forgets_the_old_mirror_state(conn, monkeypatch) -> None:
    """复核：推过去的那一家在手机端被删了、电脑端那一行按名字改对上另一家——原先留着 `sync_origin = local`，
    新对上的那一家下一趟就被当成我们推过去的镜像，电脑端一改就推过去。"""
    _ticking(monkeypatch)
    cid = _raw_row(conn, "米兰之窗", address="北京朝阳")
    fake = FakeBrain([])
    _sync(conn, _client(fake))
    pushed = fake.by_name("米兰之窗")
    pushed["deleted"] = True
    fake.rows[77] = {"id": 77, "name": "米兰之窗", "address": "北京朝阳", "owner_username": "sales09",
                     "contacts": [], "updated_at": "2026-10-03 12:00:00"}
    _sync(conn, _client(fake))                                    # 按名字重新对上 77
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone())
    assert _profile(row)["brain_id"] == 77 and _profile(row)["sync_origin"] == "none"
    store.update_customer(conn, cid, {"address": "北京海淀"})
    plan = build_plan(read_snapshot(conn, _client(fake)))
    assert not plan.pairs[0].server_mirror
    assert [(c.col, _changed_side(c)) for c in plan.conflicts()] == [("address", "local")]


def test_review_a_salesperson_never_moves_links_it_cannot_see(conn) -> None:
    """复核：销售来跑，电脑端那一行对上的是别人名下的客户——原先说「手机端已经没有了」，
    还按名字改对上销售自己名下的同名一份，把格子推了进去。"""
    lid = _raw_row(conn, "山东冠鲁", tax_no="TAX-A")
    admin = FakeBrain([dict(GUANLU, owner_username="sales02")])
    _sync(conn, _client(admin))                                   # 管理员对上了 1
    sales = FakeBrain([dict(GUANLU, id=9, owner_username="sales01", tax_no=None)], admin=False,
                      username="sales01")
    plan, r = _sync(conn, _client(sales))
    assert plan.unseen == 1 and plan.linked_gone == 0 and plan.pairs == []
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (lid,)).fetchone())
    assert _profile(row)["brain_id"] == 1                          # 对应关系一个字不动
    assert sales.writes() == []
    assert "1 家电脑端对上的手机端客户这个账号看不到，没动。" in r.message
    assert "手机端已经没有了" not in r.message


def test_review_a_salesperson_does_not_push_erp_numbers(conn) -> None:
    _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000", customer_no="01862")
    fake = FakeBrain([dict(GUANLU, credit_note="月结", owner_username="sales01")], admin=False,
                     username="sales01")
    plan, r = _sync(conn, _client(fake))
    assert not [c for c in plan.changes() if c.col == "customer_no"]
    assert fake.rows[1]["credit_note"] == "月结"
    assert "ERP 编号没写到手机端：这个账号看不到别人名下的客户，查不了重。" in r.message


def test_review_an_erp_number_owned_locally_is_dropped_from_a_whole_new_row(conn) -> None:
    """复核：ERP 编号查重只管补格子，整家新建两条路都没查。"""
    lid = _raw_row(conn, "山东冠鲁", customer_no="01862")          # 按名字对上手机端的 1
    fake = FakeBrain([GUANLU, dict(JCD, id=2, name="远方门窗", credit_note="ERP编号 01862")])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    assert [(c.lid, c.sid, c.kind) for c in plan.candidates] == [(lid, 2, "server_dup")]
    assert plan.candidates[0].why == ("ERP 编号相同",)
    snap = read_snapshot(conn, _client(fake))
    plan2 = build_plan(snap, not_same=[(lid, 2)])                   # 人说不是同一家：建到电脑端，编号不带
    r = apply_plan(conn, _client(fake), plan2, Choices(not_same={(lid, 2)}))
    assert r.local_created == 1 and _row(conn, "远方门窗")["customer_no"] == ""
    assert "ERP 编号在另一边属于别的客户" in r.message


def test_review_the_account_must_be_the_same_when_writing(conn) -> None:
    """复核：读的时候换了账号，原先照旧拿上一个账号的「是不是管理员」去建。"""
    store.create_customer(conn, "米兰之窗", {})
    fake = FakeBrain([])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    fake.admin, fake.username = False, "sales01"
    with pytest.raises(BrainError) as ei:
        apply_plan(conn, _client(fake), plan, Choices())
    assert ei.value.message.startswith("跑同步的账号和读清单时不是同一个了") and fake.writes() == []


def test_review_a_mirror_contact_rename_carries_the_phone(conn, monkeypatch) -> None:
    """复核：推过去的那一家，电脑端改了联系人（电话没变）——原先只把姓名推过去，手机端多出一位没电话的主联系人。"""
    _ticking(monkeypatch)
    cid = _raw_row(conn, "米兰之窗", contact="钱总", mobile="13600000000")
    fake = FakeBrain([])
    _sync(conn, _client(fake))
    store.update_customer(conn, cid, {"contact": "孙总"})
    _sync(conn, _client(fake))
    people = {c["name"]: c for c in fake.by_name("米兰之窗")["contacts"]}
    assert people["孙总"]["is_primary"] is True and people["孙总"]["phone"] == "13600000000"
    plan = build_plan(read_snapshot(conn, _client(fake)))
    assert plan.conflicts() == [] and plan.changes() == []


def test_review_a_nameless_local_phone_is_not_glued_to_the_phone_apps_contact(conn) -> None:
    """复核：电脑端只有电话没有姓名、手机端主联系人电话不一样——原先姓名补过来、电话留着，拼成了一个人。"""
    _raw_row(conn, "山东冠鲁", contact="", mobile="13512345678")
    plan, _r = _sync(conn, _client(FakeBrain([GUANLU])))
    assert [(c.col, c.local, c.server) for c in plan.conflicts()] == [("contact", "13512345678", "王总　13800138000")]
    assert _row(conn, "山东冠鲁")["contact"] == ""


def test_review_name_and_phone_are_checked_together_before_writing(conn) -> None:
    """复核：清单上是「孙总 + 电话」一件事，写之前手机端那位的电话被人改了：姓名也不写（原先电话落到了别人名下）。"""
    _raw_row(conn, "金昌达", contact="孙总", mobile="13512345678")
    fake = FakeBrain([JCD])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    assert {"contact", "mobile"} <= {c.col for c in plan.changes() if c.side == "server"}
    fake.rows[2]["contacts"] = [{"id": 21, "name": "赵经理", "phone": "13700137000", "is_primary": True}]
    r = apply_plan(conn, _client(fake), plan, Choices())
    assert r.changed_meanwhile == 2 and r.server_rows == 0
    assert [c["name"] for c in fake.rows[2]["contacts"]] == ["赵经理"]


def test_review_a_cleared_cell_is_not_refilled_even_if_the_other_side_changed(conn, monkeypatch) -> None:
    """复核：电脑端清掉了简称、手机端这期间改了简称——原先当补空格回填了。两边都动过：列出来让人定。"""
    _ticking(monkeypatch)
    fake = FakeBrain([GUANLU])
    _sync(conn, _client(fake))
    cid = _row(conn, "山东冠鲁")["id"]
    store.update_customer(conn, cid, {"short_name": ""})
    fake.rows[1]["short_name"] = "冠鲁门窗"
    plan, _r = _sync(conn, _client(fake))
    assert [(c.col, _changed_side(c)) for c in plan.conflicts()] == [("short_name", "both")]
    assert _row(conn, "山东冠鲁")["short_name"] == ""


def test_review_too_long_cells_are_dropped_from_a_whole_new_row(conn) -> None:
    plan, r = _sync(conn, _client(FakeBrain([dict(JCD, credit_note="ERP编号 " + "9" * 40)])))
    assert plan.trimmed == 1 and _row(conn, "金昌达")["customer_no"] == ""
    assert "1 格太长没写" in r.message


@pytest.mark.parametrize(("note", "want"), [
    ("ERP编号 KH.001，月结", "KH.001"), ("ERP编号 01862/1", "01862/1"), ("ERP编号 KH_001", "KH_001"),
    ("ERP编号 01862.", "01862"),
])
def test_review_erp_numbers_with_punctuation_survive(note, want) -> None:
    assert erp_no_from_note(note) == want


def test_review_an_erp_number_that_cannot_round_trip_is_not_pushed(conn) -> None:
    _raw_row(conn, "米兰之窗", customer_no="01862 A")
    fake = FakeBrain([])
    plan, r = _sync(conn, _client(fake))
    post = [b for m, p, b in fake.writes() if m == "POST"][0]
    assert "credit_note" not in post and plan.erp_unpushable == 1
    assert "1 个 ERP 编号写进手机端的备注里读不回原样，没写过去。" in r.message


def test_review_the_quiet_run_does_not_claim_both_sides_match_when_they_do_not(conn) -> None:
    """复核：没有要人看的那一趟原先一律说「两边已经一样了」，而手机端还摆着没勾的、销售那边还有没建的；
    还替没人看过的那几家记了「人没勾」。"""
    junk = _raw_row(conn, "000000")
    fake = FakeBrain([{"id": 5, "name": "测试客户", "contacts": []}])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    assert not plan.has_work()
    r = apply_plan(conn, _client(fake), plan, None)
    assert r.message.startswith("这一次没有写任何东西。")
    assert "手机端 1 家没勾，没建到电脑端。" in r.message and "电脑端 1 家没勾，没建到手机端。" in r.message
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (junk,)).fetchone())
    assert "brain_push_skip" not in _profile(row)
    empty = apply_plan(conn, _client(FakeBrain([])),
                       build_plan(read_snapshot(conn, _client(FakeBrain([])))), None)
    assert not empty.message.startswith("两边已经一样了")              # 电脑端那一行还没建过去


def test_review_paging_does_not_stop_early_when_a_proxy_shrinks_pages(conn) -> None:
    """复核：服务器给了总数时，一页回得比要的少不算到头（前面有一层代理把 limit 压小了也不会少翻）。"""
    rows = [dict(JCD, id=i, name=f"客户{i}") for i in range(1, 8)]
    fake = FakeBrain(rows)
    real = fake.handler

    def capped(req):
        if req.url.path.endswith("/api/customers") and req.method == "GET":
            params = dict(req.url.params)
            req = httpx.Request("GET", req.url.copy_merge_params({"limit": min(3, int(params["limit"]))}))
        return real(req)

    client = BrainClient(BASE, TOKEN, settings_from({}), username="admin01",
                         transport=httpx.MockTransport(capped))
    snap = read_snapshot(conn, client, page_size=5)
    assert len(snap.server) == 7


@pytest.mark.parametrize("ratio", [0.85, 0.6, 0.5, 0.4])
def test_review_candidate_search_by_index_matches_brute_force(ratio) -> None:
    """「像不像」先用索引挑、再逐对定——挑出来的要与两两全比逐对一样（一家都不许漏）。阈值是可配的（0～1），
    几档都钉住（第二轮复核 N1：原先只看两倍长以内的名字，阈值配到 0.5 以下就漏）。"""
    from bll.brain.sync_customers import _evidence, all_evidence, core_name

    names_l = ["山东冠鲁百川幕墙有限公司", "潍坊市冠鲁门窗", "天津南玻节能玻璃科技", "北京赵瑞平", "冠鲁",
               "信义玻璃（天津）有限公司", "甲玻璃", "示例幕墙工程", "华正盛泰(北京)科技有限公司"]
    names_s = ["冠鲁百川", "冠鲁门窗有限公司", "天津南玻节能坡璃科技", "赵瑞平", "冠鲁门窗", "信义玻璃",
               "乙门窗", "示例幕墙", "华正盛泰科技"]
    local = [{"id": i + 1, "name": n, "short_name": "冠鲁" if i == 4 else "", "tax_no": "T1234567" if i == 6 else "",
              "mobile": "13800138000" if i == 7 else "", "phone": "", "profile_json": "{}"}
             for i, n in enumerate(names_l)]
    server = [Customer.from_api({"id": 100 + i, "name": n, "tax_no": "T1234567" if i == 6 else None,
                                 "contacts": [{"id": 1, "name": "王总", "phone": "+86 138-0013-8000"}] if i == 7 else []})
              for i, n in enumerate(names_s)]
    from bll.brain.sync_customers import Snapshot, local_fields

    import dataclasses

    snap = Snapshot(server=server, local=local, admin=True)
    params = dataclasses.replace(load_params(), similar_ratio=ratio)
    fast = all_evidence(snap, params)
    brute = {}
    for row in local:
        lf = local_fields(row)
        for c in server:
            sf = map_fields(c)
            why, score = _evidence(lf, row, sf, c, params, (core_name(lf["name"], params), core_name(sf["name"], params)))
            if why:
                brute[(row["id"], c.id)] = (why, score)
    assert fast == brute and len(brute) >= 9


# ════════════════════════════════════════════════════════════════════ 第二轮复核（同一个代理改完再跑一遍）

def test_review2_an_unticked_phone_is_not_pushed_with_the_name(conn) -> None:
    """第二轮 N2：清单上姓名与电话是两行，人只勾了姓名：电话原先照样被塞回去写了。"""
    _raw_row(conn, "金昌达", contact="孙总", mobile="13512345678")
    fake = FakeBrain([JCD])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    phone = next(c for c in plan.changes() if c.col == "mobile" and c.side == "server")
    apply_plan(conn, _client(fake), plan, Choices(ticks={phone.key: False}))
    people = {c["name"]: c for c in fake.rows[2]["contacts"]}
    assert people["孙总"]["is_primary"] is True and people["孙总"]["phone"] is None


def test_review2_promoting_a_same_named_contact_keeps_his_phone(conn) -> None:
    """第二轮 N4：手机端没有主联系人、但有一位同名的赵经理（电话 137…）：清单上没摆电话（不一样），
    写的时候也不许把他的电话换成电脑端的；结果里说一句。下一趟两边电话不一样摆出来让人定。"""
    _raw_row(conn, "金昌达", contact="赵经理", mobile="13512345678")
    fake = FakeBrain([JCD])
    plan, r = _sync(conn, _client(fake))
    assert plan.phone_kept == 1 and not [c for c in plan.changes() if c.col == "mobile"]
    zhao = fake.rows[2]["contacts"][0]
    assert zhao["is_primary"] is True and zhao["phone"] == "13700137000"
    assert "1 处手机端那位联系人原有的电话与电脑端不一样，没动。" in r.message
    plan2 = build_plan(read_snapshot(conn, _client(fake)))
    assert [(c.col, c.local, c.server) for c in plan2.conflicts()] == [("mobile", "13512345678", "13700137000")]


def test_review2_an_unnamed_local_phone_never_lands_on_the_phone_apps_contact(conn) -> None:
    """第二轮 N8：电脑端只有一个不知道是谁的电话、手机端主联系人是王总：选「用电脑端的」原先把那个电话写到了
    王总头上。现在王总只是不再当主联系人（不删人、不动他的电话），谁的电话都不写。"""
    _raw_row(conn, "山东冠鲁", contact="", mobile="13512345678")
    fake = FakeBrain([GUANLU])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    cf = plan.conflicts()[0]
    apply_plan(conn, _client(fake), plan, Choices(picks={cf.key: PICK_LOCAL}))
    people = {c["name"]: c for c in fake.rows[1]["contacts"]}
    assert people["王总"]["phone"] == "13800138000" and people["王总"]["is_primary"] is False
    assert all(c["phone"] != "13512345678" for c in fake.rows[1]["contacts"])
    plan2, r2 = _sync(conn, _client(fake))
    assert plan2.no_contact_name == 1 and plan2.conflicts() == []


def test_review2_same_decisions_resolve_in_the_order_they_were_made(conn) -> None:
    """第二轮 N6：两行都认了是手机端同一家：先认的那一行对上，后认的那一行是重复的一份（与清单上那一格写的
    「已对上……」一致）；原先按编号排，结果反了。"""
    l1 = _raw_row(conn, "山东冠鲁百川幕墙有限公司")
    l2 = _raw_row(conn, "冠鲁百川幕墙", tax_no="91370104MAC3HJKW5N")
    snap = read_snapshot(conn, _client(FakeBrain([dict(GUANLU, name="冠鲁百川")])))
    plan = build_plan(snap, same=[(l2, 1), (l1, 1)])
    assert [(p.lid, p.sid) for p in plan.pairs] == [(l2, 1)] and plan.new_same_as == {l1: 1}
    plan2 = build_plan(snap, same=[(l1, 1), (l2, 1)])
    assert [(p.lid, p.sid) for p in plan2.pairs] == [(l1, 1)] and plan2.new_same_as == {l2: 1}


def test_review2_the_remembered_duplicate_takes_over_when_the_original_is_deleted(conn) -> None:
    """第二轮 N7：手机端那一份被认作重复（`brain_also`）之后，原来对上的那一家在手机端删了：
    原先电脑端那一行就此对不上任何一家；现在人认过是同一家的那一份接上。"""
    lid = _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000")
    fake = FakeBrain([GUANLU])
    _sync(conn, _client(fake))
    fake.rows[30] = dict(copy.deepcopy(GUANLU), id=30, name="冠鲁门窗（新）")
    _sync(conn, _client(fake), same=[(lid, 30)])                   # 30 是重复的那一份
    fake.rows[1]["deleted"] = True
    plan, r = _sync(conn, _client(fake))
    assert [(p.lid, p.sid, p.how) for p in plan.pairs] == [(lid, 30, HOW_DECIDED)]
    assert plan.linked_gone == 0 and "手机端已经没有了" not in r.message
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (lid,)).fetchone())
    assert _profile(row)["brain_id"] == 30


def test_review2_never_says_both_sides_match_while_something_was_left(conn) -> None:
    """第二轮：什么都没写、而后面还说着「看不到的」「同名没建的」时，原先开头照样是「两边已经一样了」。"""
    lid0 = _raw_row(conn, "米兰之窗（北京）")
    fake = FakeBrain([dict(JCD, id=1, name="米兰之窗(北京)"), dict(JCD, id=2, name="米兰之窗（北京）")])
    plan, r = _sync(conn, _client(fake))
    assert [(c.sid, c.kind) for c in plan.candidates] == [(1, "server_dup")]
    assert not r.message.startswith("两边已经一样了") and "还没认定的 1 对没动" in r.message
    plan, r = _sync(conn, _client(fake), not_same=[(lid0, 1)])      # 人说不是同一家：同名建不过去
    plan, r = _sync(conn, _client(fake))
    assert plan.same_name_server == 1
    assert not r.message.startswith("两边已经一样了") and "与别的客户同名" in r.message
    sales = FakeBrain([dict(JCD, id=5, name="远方门窗", owner_username="sales01")], admin=False,
                      username="sales01")
    lid = _raw_row(conn, "某客户")
    conn.execute("UPDATE customers SET profile_json = ? WHERE id = ?", (json.dumps({"brain_id": 99}), lid))
    conn.commit()
    plan2 = build_plan(read_snapshot(conn, _client(sales)))
    r2 = apply_plan(conn, _client(sales), plan2, Choices(ticks={"S5": False}))
    assert plan2.unseen == 2 and not r2.message.startswith("两边已经一样了")   # 米兰之窗与某客户都看不到


def test_bookkeeping_only_rows_fall_back_to_a_fresh_read_when_the_row_changed(conn) -> None:
    """只补记来历的那几行按读清单时那一份「有条件地改」（一次往返）；这期间有人动过这一行（比如再导了一次
    ERP 客户资料表），改不到就重读再写，人家写进去的东西一个不丢。"""
    lid = _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000", tax_no="91370104MAC3HJKW5N",
                   short_name="冠鲁", bank="潍坊农商银行", bank_account="2390030334205000024051",
                   address="山东省潍坊市", customer_no="01862", salesman="sales01")
    fake = FakeBrain([GUANLU])
    plan = build_plan(read_snapshot(conn, _client(fake)))
    assert plan.changes() == [] and plan.conflicts() == []          # 两边一样：只补记来历
    conn.execute("UPDATE customers SET profile_json = ? WHERE id = ?",
                 (json.dumps({"客户名称": "山东冠鲁"}, ensure_ascii=False), lid))
    conn.commit()
    apply_plan(conn, _client(fake), plan, Choices())
    prof = _profile(dict(conn.execute("SELECT * FROM customers WHERE id = ?", (lid,)).fetchone()))
    assert prof["brain_id"] == 1 and prof["客户名称"] == "山东冠鲁"


def test_a_salesperson_does_not_write_into_someone_elses_phone_customer(conn) -> None:
    """2026-10-08 服务器放开同公司都看得见全部客户（改仍只认归属人）：销售来跑，对上的那一家是别人名下的，
    手机端那一边一格不写（写了服务器也 404），电脑端照常补；结果里说清楚。"""
    cid = _raw_row(conn, "山东冠鲁", contact="王总", mobile="13800138000", address="", tax_no="",
                   bank="", bank_account="", short_name="", customer_no="")
    conn.execute("UPDATE customers SET tax_no = ? WHERE id = ?", ("TAX-LOCAL", cid))
    conn.commit()
    fake = FakeBrain([dict(GUANLU, tax_no=None, address=None, owner_username="mzy001")],
                     admin=False, username="czzhy")
    fake.share_reads = True
    plan, r = _sync(conn, _client(fake))
    assert not [c for c in plan.pairs[0].changes if c.side == "server"]
    assert plan.not_mine >= 1
    assert not [b for m, _p, b in fake.writes() if m == "PATCH"], "别人名下的客户一格都没往手机端写"
    assert _row(conn, "山东冠鲁")["bank"] == "潍坊农商银行", "电脑端那一边照常补"
    assert "看得见、改不了" in r.lead + "".join(r.notes)
