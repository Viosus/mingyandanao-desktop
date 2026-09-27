# -*- coding: utf-8 -*-
"""明言大脑的客户同步进本机 `customers` 表（`bll/brain/sync_customers.py`，2026-09-27）。

全程不联网：服务器是 `httpx.MockTransport`（同 test_brain_client），本机库是临时 SQLite
（`db.connect(临时路径)`）。钉的是合并口径：按名对上、新建带来历、已有只补空格、人改过的不覆盖、
同步建的没人碰过的整行跟服务器、翻页、中途取消 / 中途失败都把已应用的提交并说清、跑两遍幂等。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.brain.client import BrainClient  # noqa: E402
from bll.brain.errors import BrainError  # noqa: E402
from bll.brain.models import Customer  # noqa: E402
from bll.brain.settings import settings_from  # noqa: E402
from bll.brain.sync_customers import (  # noqa: E402
    SOURCE,
    erp_no_from_note,
    map_fields,
    norm_name,
    sync_into_local,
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
                 {"id": 12, "name": "李工", "phone": "13900139000"}],
}
JCD = {"id": 2, "name": "金昌达", "owner_username": "sales02", "updated_at": "2026-09-01 09:00:00",
       "contacts": [{"id": 21, "name": "赵经理", "phone": "13700137000"}]}   # 没标主联系人


def _server(rows, *, calls=None, fail_from_offset=None):
    """`GET /api/customers?limit=&offset=` 的假服务器：按 offset 切页、给 total。"""

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/sales/api/customers"
        params = dict(req.url.params)
        limit, offset = int(params["limit"]), int(params.get("offset", 0))
        if calls is not None:
            calls.append((limit, offset))
        if fail_from_offset is not None and offset >= fail_from_offset:
            return httpx.Response(503, json={"detail": "busy"})
        return httpx.Response(200, json={"items": rows[offset:offset + limit], "total": len(rows)})

    return handler


def _client(handler, page_size: int = 50) -> BrainClient:
    return BrainClient(BASE, TOKEN, settings_from({"customers": {"page_size": page_size}}),
                       username="张三", transport=httpx.MockTransport(handler))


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


# ── 映射 ─────────────────────────────────────────────────────────────────────

def test_map_fields_maps_only_columns_the_local_table_has(conn) -> None:
    fields = map_fields(Customer.from_api(GUANLU))
    have = {r["name"] for r in conn.execute("PRAGMA table_info(customers)")}
    assert set(fields) <= have                                   # 映射的每一列本机表都真有
    assert fields["name"] == "山东冠鲁"                           # 首尾空白去掉
    assert fields["short_name"] == "冠鲁" and fields["tax_no"] == "91370104MAC3HJKW5N"
    assert fields["bank"] == "潍坊农商银行" and fields["bank_account"] == "2390030334205000024051"
    assert fields["address"] == "山东省潍坊市"
    assert fields["contact"] == "王总" and fields["mobile"] == "13800138000"   # 主联系人
    assert fields["customer_no"] == "01862" and fields["salesman"] == "sales01"


def test_no_primary_contact_means_contact_and_mobile_stay_empty() -> None:
    fields = map_fields(Customer.from_api(JCD))
    assert fields["contact"] == "" and fields["mobile"] == ""     # 不替人挑一位当主联系人
    assert fields["customer_no"] == ""                            # 没写 ERP 编号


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


# ── 新建 ─────────────────────────────────────────────────────────────────────

def test_creates_rows_with_source_brain_and_provenance(conn) -> None:
    c = _client(_server([GUANLU, JCD]))
    r = sync_into_local(conn, c)
    assert (r.total, r.created, r.updated, r.kept_local, r.unchanged) == (2, 2, 0, 0, 0)
    assert r.message == "明言大脑：共 2 个客户，新建档 2，补齐/更新 0，本机改过没动 0，其余一致。"
    row = _row(conn, "山东冠鲁")
    assert row["source"] == SOURCE and row["contact"] == "王总" and row["customer_no"] == "01862"
    prof = _profile(row)
    assert prof["brain_id"] == 1 and prof["brain_updated_at"] == "2026-09-23 10:40:00"
    assert prof["brain_synced_at"] and row["updated_at"] == prof["brain_synced_at"]
    assert store.SOURCE_ZH[SOURCE] == "明言大脑"                  # 资料来源不摆英文码


# ── 已有行 ───────────────────────────────────────────────────────────────────

def test_fills_only_empty_columns_on_an_existing_row(conn) -> None:
    cid, _ = store.create_customer(conn, "山东冠鲁", {"contact": "赵经理", "mobile": "13000000000"})
    before = _row(conn, "山东冠鲁")
    r = sync_into_local(conn, _client(_server([GUANLU])))
    assert (r.created, r.updated, r.kept_local, r.unchanged) == (0, 1, 0, 0)
    row = _row(conn, "山东冠鲁")
    assert row["id"] == cid and _count(conn) == 1                 # 没另立一行
    assert row["contact"] == "赵经理" and row["mobile"] == "13000000000"   # 非空的一字不动
    assert row["tax_no"] == "91370104MAC3HJKW5N" and row["bank"] == "潍坊农商银行"   # 空的补上
    assert row["customer_no"] == "01862" and row["salesman"] == "sales01"
    assert row["source"] == "manual" and before["source"] == "manual"      # 已有行的来源不改
    assert _profile(row)["brain_id"] == 1


def test_a_locally_edited_value_is_never_overwritten(conn, monkeypatch) -> None:
    from bll import clock

    monkeypatch.setattr(clock, "now_str", lambda: "2026-09-27 10:00:00")   # 冻住：同一秒里同步完又改一格
    sync_into_local(conn, _client(_server([GUANLU])))
    cid = _row(conn, "山东冠鲁")["id"]
    store.update_customer(conn, cid, {"contact": "赵经理"})       # 人在本机改了一格
    edited = _row(conn, "山东冠鲁")
    changed = dict(GUANLU, tax_no="NEW-TAX", updated_at="2026-09-24 08:00:00",
                   contacts=[{"id": 11, "name": "王总2", "is_primary": True, "phone": "13800138000"}])
    r = sync_into_local(conn, _client(_server([changed])))
    assert (r.created, r.updated, r.kept_local, r.unchanged) == (0, 0, 1, 0)
    row = _row(conn, "山东冠鲁")
    assert row["contact"] == "赵经理"                             # 人改的那格没动
    assert row["tax_no"] == "91370104MAC3HJKW5N"                  # 人碰过这一行：别的格也只补空、不覆盖
    assert row["updated_at"] == edited["updated_at"]              # 人改的时刻不被同步刷掉
    assert _profile(row)["brain_updated_at"] == "2026-09-24 08:00:00"   # 来历照记


def test_a_brain_created_untouched_row_follows_the_server(conn, monkeypatch) -> None:
    from bll import clock

    tick = {"n": 0}

    def ticking() -> str:                                         # 每次调都过一秒：不许靠同一秒蒙混
        tick["n"] += 1
        return f"2026-09-27 10:00:{tick['n']:02d}"

    monkeypatch.setattr(clock, "now_str", ticking)
    sync_into_local(conn, _client(_server([GUANLU])))
    changed = dict(GUANLU, short_name=None, tax_no="NEW-TAX", updated_at="2026-09-24 08:00:00",
                   contacts=[{"id": 11, "name": "王总2", "is_primary": True, "phone": "13811111111"}])
    r = sync_into_local(conn, _client(_server([changed])))
    assert (r.created, r.updated, r.kept_local, r.unchanged) == (0, 1, 0, 0)
    row = _row(conn, "山东冠鲁")
    assert row["contact"] == "王总2" and row["mobile"] == "13811111111" and row["tax_no"] == "NEW-TAX"
    assert row["short_name"] == ""                                # 服务器清空的本机也清空
    assert row["source"] == SOURCE and row["updated_at"] == _profile(row)["brain_synced_at"]


def test_running_twice_is_idempotent(conn) -> None:
    c = _client(_server([GUANLU, JCD]))
    sync_into_local(conn, c)
    r = sync_into_local(conn, c)
    assert _count(conn) == 2
    assert (r.total, r.created, r.updated, r.kept_local, r.unchanged) == (2, 0, 0, 0, 2)
    assert r.message == "明言大脑：共 2 个客户，新建档 0，补齐/更新 0，本机改过没动 0，其余一致。"


def test_the_same_name_twice_in_one_run_is_counted_once(conn) -> None:
    """服务器按最近联系倒序排，翻页之间有人录了一场，下一页会重现上一页的某家。"""
    r = sync_into_local(conn, _client(_server([GUANLU, dict(GUANLU, id=9)])))
    assert r.total == 1 and r.created == 1 and _count(conn) == 1


def test_a_customer_without_a_name_is_skipped_and_said(conn) -> None:
    r = sync_into_local(conn, _client(_server([{"id": 5, "contacts": []}, JCD])))
    assert r.total == 1 and r.skipped == 1 and _count(conn) == 1
    assert "1 个没有名称" in r.message


# ── 翻页、取消、失败 ─────────────────────────────────────────────────────────

def test_pagination_walks_every_page_and_reports_progress(conn) -> None:
    rows = [dict(JCD, id=i, name=f"客户{i}") for i in range(5)]
    calls, seen = [], []
    r = sync_into_local(conn, _client(_server(rows, calls=calls), page_size=2),
                        progress=lambda done, total: seen.append((done, total)))
    assert calls == [(2, 0), (2, 2), (2, 4)]
    assert r.total == r.created == 5 and _count(conn) == 5
    assert seen == [(2, 5), (4, 5), (5, 5)]


def test_cancel_while_fetching_writes_nothing_and_says_so(conn, db_path) -> None:
    """先把服务器整份翻完再写库（复核 F4）：翻页阶段停下 = 一个都没写，网络那一段不碰库。"""
    rows = [dict(JCD, id=i, name=f"客户{i}") for i in range(5)]
    calls = []
    r = sync_into_local(conn, _client(_server(rows, calls=calls), page_size=2),
                        cancel=lambda: len(calls) >= 1)         # 第一页翻完就喊停
    assert r.cancelled and r.total == 0 and r.written == 0 and calls == [(2, 0)]
    assert r.message == "中途停下了：还没开始写本机表，一个都没写。"
    assert _count(conn) == 0


def test_cancel_while_writing_keeps_the_committed_batches_and_says_so(conn, db_path) -> None:
    rows = [dict(JCD, id=i, name=f"客户{i}") for i in range(5)]
    stop = {"now": False}

    def progress(done, total):
        stop["now"] = True                                        # 第一批写完就喊停

    r = sync_into_local(conn, _client(_server(rows), page_size=2),
                        progress=progress, cancel=lambda: stop["now"])
    assert r.cancelled and r.written == 2 and r.total == 2
    assert r.message.startswith("中途停下了：已经写进本机 2 个，后面的没同步。")
    other = db_mod.connect(db_path)                               # 另一条连接看得到 = 真提交了
    try:
        assert _count(other) == 2
    finally:
        other.close()


def test_server_failure_midway_writes_nothing_and_is_the_plain_error(conn, db_path) -> None:
    rows = [dict(JCD, id=i, name=f"客户{i}") for i in range(5)]
    with pytest.raises(BrainError) as ei:
        sync_into_local(conn, _client(_server(rows, fail_from_offset=2), page_size=2))
    assert not ei.value.message.startswith("前 ")
    other = db_mod.connect(db_path)
    try:
        assert _count(other) == 0
    finally:
        other.close()


def test_each_batch_is_committed_before_the_next(conn, db_path) -> None:
    """一批一提交（复核 F4：原先一条事务横跨整趟，别的连接全是 database is locked）。"""
    rows = [dict(JCD, id=i, name=f"客户{i}") for i in range(5)]
    other = db_mod.connect(db_path)
    seen = []
    try:
        sync_into_local(conn, _client(_server(rows), page_size=2),
                        progress=lambda done, total: seen.append((done, _count(other))))
    finally:
        other.close()
    assert seen == [(2, 2), (4, 4), (5, 5)]


def test_server_failure_on_the_first_page_is_the_plain_error(conn) -> None:
    with pytest.raises(BrainError) as ei:
        sync_into_local(conn, _client(_server([JCD], fail_from_offset=0)))
    assert not ei.value.message.startswith("前 ") and _count(conn) == 0


# ── 提交前复核（2026-09-27）抓到的：对上哪一行、清空不回填、同名、太长 ────────────

def _raw_row(conn, name: str, **cols) -> int:
    """绕过 store 的归一，照合同导入那条路存一行没归一的名字。"""
    keys = ["name", *cols]
    conn.execute(f"INSERT INTO customers({', '.join(keys)}, updated_at) VALUES({', '.join('?' * len(keys))}, ?)",
                 [name, *cols.values(), "2026-09-01 08:00:00"])
    conn.commit()
    return int(conn.execute("SELECT id FROM customers WHERE name = ?", (name,)).fetchone()["id"])


def test_a_stored_name_with_odd_spacing_is_matched_not_duplicated(conn) -> None:
    """复核 F1：合同导进来的客户名带全角空格没归一，原先按归一后的名字 `WHERE name = ?` 对不上，另立一行。"""
    cid = _raw_row(conn, "山东　冠鲁", contact="赵经理")
    r = sync_into_local(conn, _client(_server([dict(GUANLU, name="山东　冠鲁")])))
    assert _count(conn) == 1 and r.created == 0
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone())
    assert row["contact"] == "赵经理" and row["tax_no"] == "91370104MAC3HJKW5N"


def test_case_only_differences_do_not_make_a_second_row(conn) -> None:
    _raw_row(conn, "abc幕墙")
    r = sync_into_local(conn, _client(_server([dict(JCD, name="ABC幕墙")])))
    assert _count(conn) == 1 and r.created == 0


def test_the_erp_number_is_the_second_key(conn) -> None:
    """复核 F2：ERP 清单导入的那一行名字是全称、编号 01862；服务器上叫简称——按编号对上，不另立。"""
    cid = _raw_row(conn, "山东冠鲁玻璃有限公司", customer_no="01862", contact="赵经理")
    r = sync_into_local(conn, _client(_server([GUANLU])))
    assert _count(conn) == 1 and r.created == 0
    row = dict(conn.execute("SELECT * FROM customers WHERE id = ?", (cid,)).fetchone())
    assert row["contact"] == "赵经理" and row["name"] == "山东冠鲁玻璃有限公司"


def test_an_erp_number_owned_by_another_row_is_not_written(conn) -> None:
    _raw_row(conn, "别家玻璃", customer_no="01862")
    _raw_row(conn, "山东冠鲁")
    r = sync_into_local(conn, _client(_server([GUANLU])))
    assert _count(conn) == 2 and r.no_conflicts == 1
    assert _row(conn, "山东冠鲁")["customer_no"] == ""
    assert "ERP 编号在本机属于另一档" in r.message


def test_a_value_a_human_cleared_is_not_refilled(conn, monkeypatch) -> None:
    """复核 F3：人特意清掉的电话（store 文件头明写这是正当改动）下一次同步不许回填。"""
    from bll import clock

    tick = {"n": 0}

    def ticking() -> str:
        tick["n"] += 1
        return f"2026-09-27 11:00:{tick['n']:02d}"

    monkeypatch.setattr(clock, "now_str", ticking)
    sync_into_local(conn, _client(_server([GUANLU])))
    cid = _row(conn, "山东冠鲁")["id"]
    store.update_customer(conn, cid, {"mobile": ""})              # 人清掉了电话
    r = sync_into_local(conn, _client(_server([GUANLU])))
    assert _row(conn, "山东冠鲁")["mobile"] == ""
    assert r.kept_local == 1 and r.updated == 0


def test_same_name_customers_on_the_server_keep_following_the_recorded_one(conn) -> None:
    """复核 F5：管理员看全员的客户会有同名；服务器排序一变，本机那一行不许在两家之间来回翻。"""
    sync_into_local(conn, _client(_server([GUANLU])))               # 记下 brain_id = 1
    twin = dict(GUANLU, id=9, contacts=[{"id": 91, "name": "李总", "is_primary": True, "phone": "13900000000"}])
    r = sync_into_local(conn, _client(_server([twin, GUANLU])))     # 同名的那家排到了前面
    assert _count(conn) == 1 and r.same_name == 1
    assert _row(conn, "山东冠鲁")["contact"] == "王总"
    assert "1 个同名客户只对上了其中一个" in r.message


def test_values_too_long_for_the_shared_db_are_skipped_or_emptied_not_truncated(conn) -> None:
    """复核 F7：共库上 name VARCHAR(200)、customer_no VARCHAR(32)，SQLite 不拦、到共库就 1406。"""
    from bll.brain.sync_customers import column_limits

    limits = column_limits()
    assert limits.get("name") == 200 and limits.get("customer_no") == 32
    long_name = "冠" * 201
    long_no = dict(JCD, credit_note="ERP编号 " + "9" * 40)
    r = sync_into_local(conn, _client(_server([dict(GUANLU, name=long_name), long_no])))
    assert r.too_long == 1 and r.trimmed == 1 and _count(conn) == 1
    assert _row(conn, "金昌达")["customer_no"] == ""
    assert "1 个客户名超过" in r.message and "1 格太长没写" in r.message
