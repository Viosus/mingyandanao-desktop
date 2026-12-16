"""出单格式按公司存：规则中心一条程序规则 + 文件桶里按内容存的模板（2026-12-03，单据格式自助管理一期第 1 步）。

零联网；库是每条用例自己的临时 SQLite；文件桶是一个装在字典里的假桶。
"""

from __future__ import annotations

import hashlib

import pytest

from bll.formats import company_templates as ct
from bll.store import oss
from tests.every_row import every_row


class FakeOss:
    """只认 object_exists / put_object / get_object 的假桶；`cfg` 同真的那一份（前缀、桶名）。"""

    def __init__(self, bucket="bucket-a"):
        self.cfg = oss.OssConfig.from_dict({"bucket": bucket, "key_prefix": "erpf/blobs/"})
        self.objects: dict = {}
        self.gets = 0

    def object_exists(self, key):
        return key in self.objects

    def put_object(self, key, data, **_kw):
        self.objects[key] = bytes(data)

    def get_object(self, key, **_kw):
        self.gets += 1
        if key not in self.objects:
            raise OSError("NoSuchKey")
        return self.objects[key]


def _ref(data=b"PK\x03\x04 template", ext=".xlsx", name="合同.xlsx") -> ct.FileRef:
    return ct.FileRef(sha=hashlib.sha256(data).hexdigest(), ext=ext, size=len(data), name=name)


def _params(**over) -> dict:
    p = ct.make_params(key="contract", name="加工承揽合同（本厂）", file=_ref())
    p.update(over)
    return p


# ---------------------------------------------------------------- 参数

def test_the_rule_type_is_registered_and_checked_here():
    from bll.rules import program

    assert program.TYPES[ct.TYPE_CODE] == "出单格式"
    assert program.validate(ct.TYPE_CODE, _params()) == []
    title, body = program.render(ct.TYPE_CODE, _params())
    assert title == "出单格式：加工承揽合同（本厂）" and ct.fingerprint(_params()) in body
    # 换一份文件，正文就不一样（规则换没换版只看标题与正文）
    assert program.render(ct.TYPE_CODE, _params(file=_ref(b"other").to_dict()))[1] != body
    assert "照加工承揽合同填" in program.summary(ct.TYPE_CODE, _params())


@every_row("params, word", [
    ({"key": "nope"}, "键不对"),
    ({"key": "tpl-0123abcd", "base": "contract", "file": _ref().to_dict()}, "要有名字"),
    ({"key": "tpl-0123abcd", "name": "x", "base": "盘子", "file": _ref().to_dict()}, "照哪种单据"),
    ({"key": "tpl-0123abcd", "name": "x", "base": "contract"}, "模板文件没有"),
    ({"key": "contract", "name": "x"}, "模板文件没有"),
    ({"key": "contract", "base": "order", "file": _ref().to_dict()}, "改不了"),
    ({"key": "contract", "file": _ref(ext=".xls").to_dict()}, "只能是 .xlsx"),
    ({"key": "contract", "file": {"sha": "abc", "ext": ".xlsx", "size": 3}}, "内容指纹不对"),
    ({"key": "contract", "file": _ref().to_dict(), "original": _ref(ext=".pdf").to_dict()}, "原件只能是"),
    ({"key": "contract", "name": "字" * 31, "file": _ref().to_dict()}, "最多 30 个字"),
])
def test_broken_params_are_refused_with_the_reason(params, word):
    bad = ct.validate_params(params)
    assert bad and any(word in b for b in bad), bad


def test_a_builtin_can_be_turned_off_without_a_file_and_a_new_one_needs_everything():
    assert ct.validate_params({"key": "contract_flat", "hidden": True}) == []
    assert ct.validate_params(ct.make_params(key="tpl-0123abcd", name="简版合同", base="contract", file=_ref())) == []
    # 新建的停用也得留着文件（重新启用时还要用）
    assert ct.validate_params({"key": "tpl-0123abcd", "name": "x", "base": "", "hidden": True})
    assert ct.is_new_key(ct.new_key()) and not ct.is_new_key("tpl-XYZ")


def test_names_come_from_one_place():
    assert ct.builtin_title("contract") == "加工承揽合同（附明细表）"
    assert ct.builtin_title("outsource") == "外协单"
    assert ct.display_name("order") == "订单"


def test_detail_and_quote_are_not_replaceable_in_phase_one():
    # 订货明细是模型整理成一张表、报价单一种产品一行（规格一串字、还有 Word）：通用填写器的逐片表体套不进去（2026-12-03 接线时定）
    for key in ("quote", "quote_word", "big_contract"):
        assert not ct.is_builtin(key)
        assert "格式的键不对" in ct.validate_params(ct.make_params(key=key, file=_ref()))
    # 订货明细只能停用（2026-12-15），换文件照旧不行
    assert not ct.is_builtin("detail") and ct.is_hide_only("detail")
    assert any("换不了文件" in b for b in ct.validate_params(ct.make_params(key="detail", hidden=True, file=_ref())))
    for base in ("detail", "outsource", "quote"):
        new = ct.make_params(key="tpl-0123abcd", name="x", base=base, file=_ref())
        assert any("照哪种单据" in b for b in ct.validate_params(new))


def test_detail_can_only_be_turned_off():
    # 2026-12-15 中融：转 Excel 里锦绣前程那几种全停，订货明细没有模板可换，只给停用 / 启用
    assert ct.validate_params({"key": "detail", "hidden": True}) == []
    assert any("只能停用" in b for b in ct.validate_params({"key": "detail"}))
    assert any("改不了" in b for b in ct.validate_params({"key": "detail", "base": "order", "hidden": True}))
    assert ct.display_name("detail") == "订货明细"
    rec = ct.active(pages=[_page({"key": "detail", "hidden": True})])["detail"]
    assert rec.hidden and not rec.replaced and rec.title == "订货明细"


# ---------------------------------------------------------------- 只读快照

def _page(params, status="confirmed", owner="", slug=None):
    from bll.knowledge.model import Page

    return Page(slug=slug or ct.slug_of(params.get("key")), title="t", body="b", kind="rule", owner=owner,
                status=status, source="db", extra={"enforce": "program", "type_code": ct.TYPE_CODE, "params": params})


def test_only_confirmed_company_wide_rules_count():
    assert set(ct.active(pages=[_page(_params())])) == {"contract"}
    assert ct.active(pages=[_page(_params(), status="pending")]) == {}
    assert ct.active(pages=[_page(_params(), owner="某人")]) == {}
    assert ct.active(pages=[_page({"key": "contract"})]) == {}                       # 坏参数不算
    assert ct.active(pages=[_page(_params(), slug=ct.slug_of("order"))]) == {}       # 位置与键对不上不算
    rec = ct.active(pages=[_page(_params())])["contract"]
    assert rec.replaced and rec.base == "contract" and rec.title == "加工承揽合同（本厂）"
    off = ct.active(pages=[_page({"key": "contract_flat", "hidden": True})])["contract_flat"]
    assert off.hidden and not off.replaced and off.title == "加工承揽合同（不附，全写在第一页）"


# ---------------------------------------------------------------- 文件：留底、传、取

def test_files_go_up_once_and_come_back_checked(tmp_path):
    client = FakeOss()
    data = b"PK\x03\x04 real template bytes"
    ref = ct.keep_local(data, ".xlsx", name="合同.xlsx")
    assert ref.size == len(data) and ct.local_path(ref.sha, ref.ext).read_bytes() == data
    assert ct.put(ref, client=client) == (True, "")
    key = ct.object_key(ref.sha, ".xlsx", client.cfg)
    assert key.startswith("erpf/blobs/tpl/") and key.endswith(".xlsx")
    assert ct.put(ref, client=client) == (True, "")                                # 桶里有了不再传

    # 别的电脑：本机没有留底，从桶里取回来、落按桶分开的缓存
    ct.local_path(ref.sha, ref.ext).unlink()
    path, said = ct.fetch(ref, client=client)
    assert said == "" and path.read_bytes() == data and "bucket-a" in str(path)
    gets = client.gets
    assert ct.fetch(ref, client=client)[0] == path and client.gets == gets         # 第二次走缓存

    # 桶里的字节被换过：不要
    other = ct.FileRef(sha=hashlib.sha256(b"x").hexdigest(), ext=".xlsx", size=1)
    client.objects[ct.object_key(other.sha, ".xlsx", client.cfg)] = b"y"
    assert ct.fetch(other, client=client) == (None, ct.BAD_BYTES)


def test_no_cloud_is_not_an_error_but_says_so():
    ref = ct.keep_local(b"seed only", ".xlsx")
    assert ct.put(ref, client=None) in ((False, ct.NO_CLOUD), (True, ""))
    assert ct.upload(ref) == []                                                   # 单机：本机有就不算没传上


def test_a_replaced_format_whose_file_is_gone_stops_and_never_falls_back(monkeypatch):
    rec = ct.record_from_params(_params())
    monkeypatch.setattr(ct, "active", lambda **_k: {"contract": rec})
    got = ct.resolve("contract", client=FakeOss())
    assert got.path is None and got.company and "取不回来" in got.said and "加工承揽合同（本厂）" in got.said
    # 没换过的：path 是 None、没有原因——调用方照原样用随程序发的
    plain = ct.resolve("order")
    assert plain.path is None and plain.record is None and plain.said == ""


# ---------------------------------------------------------------- 交一版（要连库）

def test_saving_makes_it_live_and_the_snapshot_carries_it():
    from bll.rules import store
    from bll.store import db

    conn = db.connect()
    try:
        assert ct.state(conn).row("contract").live is None and ct.active() == {}
        ok, said = ct.save(conn, _params(), note="标记窗：合同.xls")
        assert ok and said == "「加工承揽合同（本厂）」已生效。"              # 单机：审核确认在手上，当场生效
        row = ct.state(conn).row("contract")
        assert row.live is not None and "标记窗：合同.xls" in row.live_by and row.record.replaced
        assert ct.replaced("contract") and ct.active()["contract"].file.sha == _ref().sha

        assert ct.save(conn, _params())[1].endswith(ct.NO_CHANGE)

        new = ct.make_params(key="tpl-0123abcd", name="简版合同", base="contract", file=_ref(b"two"))
        assert ct.save(conn, new)[0]
        st = ct.state(conn)
        assert [r.key for r in st.rows][:len(ct.BUILTIN)] == list(ct.BUILTIN)    # 原有格式一份不少、先后照旧
        assert st.rows[-1].key == "tpl-0123abcd" and st.rows[-1].title == "简版合同"
        assert [r.key for r in ct.new_formats()] == ["tpl-0123abcd"]

        # 还原成随程序发的 = 关掉这一条；历史留着，能回滚
        said = ct.restore(conn, "contract")
        assert "已关掉 1 条" in said and not ct.replaced("contract")
        rule = store.find_slot(conn, "", ct.slug_of("contract"))
        assert rule.closed and len(ct.history(conn, "contract")) == 1
        assert "本来就是随程序发的" in ct.restore(conn, "order")
    finally:
        conn.close()


def test_submit_keeps_both_files_and_hiding_goes_through_the_same_record():
    from bll.store import db

    conn = db.connect()
    try:
        marked, original = b"PK\x03\x04 marked", b"\xd0\xcf\x11\xe0 original xls"
        ok, said = ct.submit(conn, key="tpl-0000abcd", name="别家订单", base="order", marked=marked,
                             original=original, original_name="空白订单.xls", note="标记窗：空白订单.xls")
        assert ok and said.startswith("「别家订单」已生效")
        rec = ct.active()["tpl-0000abcd"]
        assert rec.base == "order" and rec.file.size == len(marked) and rec.original.ext == ".xls"
        assert ct.local_path(rec.file.sha, ".xlsx").read_bytes() == marked
        assert ct.local_path(rec.original.sha, ".xls").read_bytes() == original

        current = ct.state(conn).row("tpl-0000abcd").live
        assert ct.set_hidden(conn, "tpl-0000abcd", True, current=current)[0]
        assert "tpl-0000abcd" in ct.hidden_keys() and ct.new_formats() == []

        # 原有格式：停用不用文件；再启用、又没换过文件 = 还原成随程序发的
        assert ct.set_hidden(conn, "order", True)[0] and "order" in ct.hidden_keys()
        ok, said = ct.set_hidden(conn, "order", False, current={"key": "order", "hidden": True})
        assert ok and "order" not in ct.hidden_keys() and not ct.replaced("order")
    finally:
        conn.close()


def test_detail_sits_after_the_builtins_and_only_turns_off_and_on():
    from bll.formats import excel_layouts
    from bll.widgets import doc_template_text as tx
    from bll.store import db

    conn = db.connect()
    try:
        st = ct.state(conn)
        keys = [r.key for r in st.rows]
        assert keys[:len(ct.BUILTIN) + 1] == [*ct.BUILTIN, "detail"]
        row = st.row("detail")
        assert row.title == "订货明细" and ct.row_actions(row) == {"disable"}
        assert tx.status_of(row) == tx.STATUS_BUILTIN and tx.row_cells(row)[1] == "订货明细"
        assert "detail" in excel_layouts.layout_titles()

        assert ct.set_hidden(conn, "detail", True)[0] and "detail" in ct.hidden_keys()
        assert "detail" not in excel_layouts.layout_titles()                  # 整理页「转 Excel」那一排不摆
        assert "已经停用" in excel_layouts.load_layout("detail").why
        row = ct.state(conn).row("detail")
        assert ct.row_actions(row) == {"enable", "history"} and tx.status_of(row) == tx.STATUS_HIDDEN

        ok, _said = ct.set_hidden(conn, "detail", False, current=dict(row.live))   # 启用 = 关掉这一条
        assert ok and "detail" not in ct.hidden_keys() and "detail" in excel_layouts.layout_titles()
    finally:
        conn.close()


def test_without_review_rights_it_waits(monkeypatch):
    from bll.auth import caps
    from bll.store import db

    real = caps.has
    monkeypatch.setattr(caps, "has", lambda cap, ident=None: False if cap == caps.KB_REVIEW else real(cap, ident))
    conn = db.connect()
    try:
        ok, said = ct.save(conn, _params())
        assert ok and said.endswith(ct.SAVED_PENDING)
        row = ct.state(conn).row("contract")
        assert row.live is None and row.pending is not None and not ct.replaced("contract")
    finally:
        conn.close()


# ---------------------------------------------------------------- 单列一类、不进体检、不抄给别家

def test_it_stays_out_of_the_audit_the_assistant_and_other_categories():
    from bll.knowledge import listing
    from bll.knowledge.model import Page
    from bll.rules import assistant, audit

    page = Page(slug=ct.slug_of("contract"), title="出单格式：X", body="b", kind="rule", feature="format",
                layout="any", status="confirmed", source="db",
                extra={"enforce": "program", "type_code": ct.TYPE_CODE, "params": _params()})
    assert audit.ai_batch([page]) == []
    assert ct.TYPE_CODE not in assistant.catalog()["type"]
    assert (ct.FILTER_KEY, "出单格式") in listing.feature_choices(True)
    assert (ct.FILTER_KEY, "出单格式") not in listing.feature_choices(False)
    assert listing.feature_hit(page, ct.FILTER_KEY) and not listing.feature_hit(page, "format")
    assert listing.row_values(page, True)[1] == "出单格式"


def test_the_copy_tool_never_carries_one_companys_formats_to_another():
    import sqlite3

    from tools import copy_company_rules as tool

    dst = sqlite3.connect(":memory:")
    dst.row_factory = sqlite3.Row
    dst.execute("CREATE TABLE rules(id INTEGER PRIMARY KEY, owner TEXT, slug TEXT, live_version_id INTEGER)")
    src = [{"id": 1, "slug": ct.slug_of("contract"), "title": "出单格式：X", "body": "b", "type_code": ct.TYPE_CODE,
            "feature": "format"},
           {"id": 2, "slug": "别的", "title": "别的规则", "body": "b", "type_code": "", "feature": "format"}]
    copy, _same, held = tool.plan(src, dst)
    assert [r["slug"] for r in copy] == ["别的"]
    assert held == ["「出单格式：X」是那一家自己的出单格式，不抄"]
