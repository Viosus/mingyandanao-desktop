"""另一半写工具的「那一句人话」（`ToolSpec.brief`，2026-12-06）：待办、报价与约定价、改价、归一词典、
客户页与会话记录、规则学习、设备参数、知识库引导——18 个。

用户 2026-12-06：明言AI 问要不要执行某个指令时，「每次都不用自然语言告诉用户执行的指令和代码是什么意思」。
这一份钉这 18 个工具自己写的那一句（数据层与通用渲染在 `tests/test_tool_brief.py`）：

- 每一个都有自己的 `brief`，老的 `preview` 不留；
- 典型的、空的、类型全错的参数都出得来一句、不抛；典型参数下句号结尾、不超过 200 字；
- 句子、行名、逐件几行里没有英文参数名、工具英文名、内部写法（`rule:12`、待办的 key、`#12`）、箭头，
  也没有「下一步」「提醒」的记号（铁律 5、12 与 2026-10-15，判据直接取 `test_no_hints_ui` 的）；
- 句子与实际动作同源：改价一处出五行、几处出逐处几行、认不出的原因不丢；存样本的临时信息在行里；
- 价过同几道闸：没有看价 / 维护价格、岗位用不了时，句子里一个数都没有；存报价多一道弹卡前的检查。
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import biz_tools as bt  # noqa: E402
from bll.ai import brain_tools  # noqa: E402
from bll.ai import kb_guide_tools, plant_tools, rule_learn_tools, tool_brief, tools  # noqa: E402
from bll.ai.tool_brief import Brief  # noqa: E402
from bll.ai.tools import TOOLS  # noqa: E402
from bll.store import db  # noqa: E402
from tests import quote_mat  # noqa: E402
from tests.test_no_arrow_literals import _PICTO  # noqa: E402
from tests.test_no_hints_ui import _is_name, _reminder_marker, _tail_marker  # noqa: E402
from tests.every_row import every_row

TODAY = _dt.date(2026, 12, 2)
_CJK = re.compile("[一-鿿]")
#: 不许上屏的内部写法：规则 / 等审改法 / 随包 / 本机文件的引用、待办的 key、「#12」
_INTERNAL = re.compile(r"rule:\d|ver:\d|shipped:|local:|manual:|meeting:\d|#\d")

#: 这一份管的 18 个写工具（`normalize_add` 不在里面：它那一段在别的会话手里，还留着老的 `preview`）
MINE = (
    "todo_add", "todo_update", "todo_delete", "quote_save", "price_rows_delete", "cost_price_update",
    "normalize_delete", "normalize_confirm",
    "brain_customer_create", "brain_customer_update", "brain_customer_delete", "brain_meeting_delete",
    "rule_trial", "rule_sample_add", "rule_sample_delete",
    "plant_answer", "kb_guide_put", "kb_guide_mark",
)


def test_the_list_is_the_write_tools_this_file_owns():
    """待办 3、报价与价 3、归一词典 2、客户页与会话记录 4、规则学习 3、设备参数 1、知识库引导 2。"""
    assert len(set(MINE)) == len(MINE) == 18
    for name in MINE:
        assert name in TOOLS and TOOLS[name].readonly is False, name


# ---------------------------------------------------------------- 造一点数据

def _file(conn, name: str, kind: str) -> int:
    cur = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                       (f"{abs(hash(name)):064x}"[:64], f"D:/收件/{name}", kind))
    conn.commit()
    return int(cur.lastrowid)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """一个小库：一单带料单与约定价、流动价格表与一格加工费、两条归一词、两份文件、一条待办。"""
    import bll.auth.service as svc
    from bll.pricing import brand_table
    from bll.pricing import price_updates as pu
    from bll.todos import local_store

    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: True)
    monkeypatch.setattr(bt, "_today", lambda: TODAY)
    monkeypatch.setattr(brand_table, "_today", lambda: TODAY)
    conn = db.connect(str(tmp_path / "world.db"))
    oid = int(conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260001001','山东冠鲁')").lastrowid)
    ml = int(conn.execute("INSERT INTO material_lists(order_id, project_name) VALUES(?, '歇甲庄')", (oid,)).lastrowid)
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no, product_config, width_mm, height_mm,"
                 " qty, remark) VALUES(?, '1-1', '6厚钢化', 1000, 2000, 2, '')", (ml,))
    book = int(conn.execute("INSERT INTO price_books(name, enabled) VALUES('标准价目表', 1)").lastrowid)
    item = int(conn.execute("INSERT INTO price_items(price_book_id, product_config, unit_price)"
                            " VALUES(?, '6厚钢化', 128)", (book,)).lastrowid)
    extra = int(conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
                             " VALUES(?, '磨边', 'per_meter', 5, ?, 1, 1)",
                             (book, json.dumps({"remark_contains": ["异形"]}, ensure_ascii=False))).lastrowid)
    quote_mat.insert_into_db(conn, [
        {"charge": "raw_glass", "glass": "超白", "thickness_mm": 12, "amount": 1700, "unit": "per_ton"},
        {"charge": "raw_glass", "glass": "白玻", "thickness_mm": 8, "amount": 1300, "unit": "per_ton"}])
    fee = int(conn.execute(
        "INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq)"
        " VALUES(?, '打孔', 'per_hole', 3, ?, 1, 9)",
        (pu.cost_book_id(conn), json.dumps({"charge": "hole", "dia_max_mm": 20}, ensure_ascii=False))).lastrowid)
    pending = int(conn.execute("INSERT INTO normalize_dict(dict_type, variant, standard, status)"
                               " VALUES('品名','精磨','精磨边','pending')").lastrowid)
    live = int(conn.execute("INSERT INTO normalize_dict(dict_type, variant, standard, status)"
                            " VALUES('品名','粗磨','粗磨边','confirmed')").lastrowid)
    conn.commit()
    src = _file(conn, "下单资料.txt", "base_sheet")
    human = _file(conn, "员工开的合同.xlsx", "contract")
    local_store.add("催料单")
    key = local_store.load()[0].key
    typical = {
        "todo_add": {"title": "催款", "remind_at": "2099-01-02 09:30"},
        "todo_update": {"key": key, "title": "催合同", "done": True},
        "todo_delete": {"keys": [key, "manual:nope"]},
        "quote_save": {"order_no": "JX260001001"},
        "price_rows_delete": {"table": "price_items", "ids": [item, 999]},
        "cost_price_update": {"changes": [{"glass": "超白", "thickness_mm": 12, "amount": 1760,
                                           "valid_from": "2026-12-20"}], "note": "12 月调价通知"},
        "normalize_delete": {"ids": [pending, live]},
        "normalize_confirm": {"ids": [pending, live]},
        "brain_customer_create": {"name": "青岛沐鑫玻璃有限公司", "contact": "王总", "phone": "13900000001",
                                  "contacts": [{"name": "李工", "role": "采购"}]},
        "brain_customer_update": {"customer_id": 12, "phone": "13900000001"},
        "brain_customer_delete": {"customer_id": 12},
        "brain_meeting_delete": {"meeting_id": 30},
        "rule_trial": {"file_ids": [src], "human_file_id": human, "notes": "含税含运",
                       "drafts": [{"title": "磨边照原件写", "body": "原件写了磨边就照写。"}, {"rule_id": "rule:7"}]},
        "rule_sample_add": {"file_ids": [src], "human_file_id": human, "title": "某某 9.16", "notes": "含税含运"},
        "rule_sample_delete": {"ids": [3]},
        "plant_answer": {"answers": [{"path": "equipment.laminating.params.max_weight_kg", "value": "10吨"}]},
        "kb_guide_put": {"category": "sop", "file_ids": [src, human]},
        "kb_guide_mark": {"category": "sop", "status": "none", "note": "厂里口头教"},
    }
    yield SimpleNamespace(conn=conn, typical=typical, src=src, human=human, item=item, extra=extra, fee=fee,
                          pending=pending, live=live, key=key, book=book)
    conn.close()


def _conn_for(spec, world):
    return world.conn if spec.needs_db else None


def _wrong(spec) -> dict:
    """照参数表造一份类型全错的：字符串交成一串、编号交成字、布尔交成话、一串交成一个字、对象交成数。"""
    wrong = {"string": ["甲", 5], "integer": "abc", "number": "厚", "boolean": "也许", "array": "不是一串",
             "object": 7}
    props = (spec.parameters or {}).get("properties") or {}
    return {key: wrong.get(prop.get("type")) for key, prop in props.items()}


def _odd_lists(spec) -> dict:
    """一串的那几格里塞进空的、对象、字。"""
    props = (spec.parameters or {}).get("properties") or {}
    return {key: [None, {"x": 1}, "甲", 0, -3] for key, prop in props.items() if prop.get("type") == "array"}


def _keys(spec) -> set:
    out: set = set()
    for key, prop in ((spec.parameters or {}).get("properties") or {}).items():
        out.add(key)
        inner = prop if prop.get("type") == "object" else (prop.get("items") or {})
        out.update((inner.get("properties") or {}).keys())
    return out


def _texts(brief: Brief) -> list:
    return [brief.said, brief.title] + [r.name for r in brief.rows] + list(brief.lines)


# ---------------------------------------------------------------- 每一个都有自己的那一句

@every_row("tool", MINE)
def test_each_tool_has_its_own_brief_and_no_old_preview(tool):
    spec = TOOLS[tool]
    assert callable(spec.brief), f"{tool} 还没有自己的那一句"
    assert spec.preview is None, f"{tool} 老的确认卡预览还留着"


def test_only_normalize_add_still_carries_the_old_preview_in_these_modules():
    """这几个模块里老的 `preview_*` 只剩 `normalize_add` 那一个（它那一段在别的会话手里，落库再迁）。"""
    left = sorted(name for mod in (bt, brain_tools, rule_learn_tools, plant_tools, kb_guide_tools)
                  for name in vars(mod) if name.startswith("preview_"))
    assert left == ["preview_normalize_add"]


@pytest.mark.parametrize("tool", MINE)
def test_a_sentence_comes_out_whatever_the_arguments(tool, world):
    """空的、类型全错的、一串里塞了怪东西的：不抛，出得来一个 `Brief`；交给唯一出口也成形。"""
    spec = TOOLS[tool]
    conn = _conn_for(spec, world)
    for args in ({}, _wrong(spec), _odd_lists(spec), world.typical[tool]):
        got = spec.brief(conn, args, None)
        assert isinstance(got, Brief), (tool, args)
        assert got.said and got.said.endswith("。"), (tool, args, got.said)
        shaped = tool_brief.payload(got, tool, args, conn)
        assert shaped["said"] == " ".join(got.said.split()) and tool_brief.read(shaped) is not None, (tool, args)


@pytest.mark.parametrize("tool", MINE)
def test_the_typical_sentence_reads_as_plain_chinese(tool, world):
    spec = TOOLS[tool]
    got = spec.brief(_conn_for(spec, world), world.typical[tool], None)
    assert got.said.endswith("。") and len(got.said) <= 200, got.said
    assert _CJK.search(got.said)
    if got.title:
        assert _is_name(got.title) and _CJK.search(got.title), got.title
    for row in got.rows:
        assert _CJK.search(row.name) and _is_name(row.name), (tool, row)
        assert str(row.value).strip(), (tool, row)
    keys = _keys(spec)
    for text in _texts(got):
        for key in keys:
            assert not re.search(rf"(?<![A-Za-z_]){re.escape(key)}(?![A-Za-z_])", text), (tool, key, text)
        for name in TOOLS:
            assert not re.search(rf"(?<![A-Za-z_]){re.escape(name)}(?![A-Za-z_])", text), (tool, name, text)
        assert not _INTERNAL.search(text), (tool, text)
        assert not _PICTO.search(text), (tool, text)
        assert not _tail_marker(text) and not _reminder_marker(text), (tool, text)
        assert "AI" not in text and "请" not in text, (tool, text)


# ---------------------------------------------------------------- 待办

def test_todo_sentences(world):
    c = world.conn
    assert bt.brief_todo_add(c, world.typical["todo_add"]).said == "记一条待办「催款」，到 2099-01-02 09:30 提醒。"
    got = bt.brief_todo_update(c, world.typical["todo_update"])
    assert got.said == "改待办「催料单」：内容改成「催合同」，标成做完了。"
    assert [(r.name, r.value) for r in got.rows] == [("哪一条", "催料单"), ("内容", "催料单 改成 催合同"),
                                                      ("做完没有", "做完了")]
    gone = bt.brief_todo_delete(c, world.typical["todo_delete"])
    assert gone.said == "删除待办「催料单」。另有 1 条没查到或删不了。" and world.key not in gone.said


# ---------------------------------------------------------------- 报价与约定价

def test_quote_save_says_which_order_which_version_and_the_total(world):
    got = bt.brief_quote_save(world.conn, world.typical["quote_save"])
    assert got.said == "给订单号「JX260001001」存一版报价：第 1 版，按「标准价目表」算，共 1 行，合计金额 512 元。"
    assert [r.name for r in got.rows] == ["哪一单", "第几版", "价目表", "几行", "合计金额"]
    # 句子与实际动作同源：存了之后再问，是第 2 版
    assert "第 1 版" in bt.quote_save(world.conn, world.typical["quote_save"])
    assert "第 2 版" in bt.brief_quote_save(world.conn, world.typical["quote_save"]).said


def test_quote_save_without_price_permission_shows_no_money_and_asks_no_card(world, monkeypatch):
    import bll.auth.service as svc

    spec = TOOLS["quote_save"]
    assert spec.precheck is bt.precheck_quote_save
    assert spec.precheck(world.conn, world.typical["quote_save"]) == ""
    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: False)
    got = bt.brief_quote_save(world.conn, world.typical["quote_save"])
    assert got.said == "给订单号「JX260001001」存一版报价。"
    assert "512" not in "".join(_texts(got)) + "".join(r.value for r in got.rows) and "元" not in got.said
    # 确认了也一定被拒的卡不弹：弹卡之前那一句就是 handler 开头说的那一句
    held = spec.precheck(world.conn, world.typical["quote_save"])
    assert held and held == bt.quote_save(world.conn, world.typical["quote_save"]) and held.endswith("没有存报价。")


def test_quote_save_respects_the_role_gate_too(world, monkeypatch):
    from bll.ai import role_gate

    monkeypatch.setattr(role_gate, "deny", lambda key, tail="": f"这个岗位用不了「存报价」{tail}"
                        if key == "pricing.save" else "")
    assert bt.precheck_quote_save(world.conn, {}) == "这个岗位用不了「存报价」，没有存报价。"
    got = bt.brief_quote_save(world.conn, world.typical["quote_save"])
    assert got.said == "给订单号「JX260001001」存一版报价。"


def test_price_rows_delete_names_each_row_with_its_price(world):
    got = bt.brief_price_rows_delete(world.conn, world.typical["price_rows_delete"])
    assert got.said == f"删除约定价条目 2 条：「6厚钢化」（编号 {world.item}），单价 128 元/㎡；（编号 999，没查到）。"
    assert got.title == "删除约定价条目" and got.unit == "条"
    fee = bt.brief_price_rows_delete(world.conn, {"table": "price_rules", "ids": [world.extra]})
    assert fee.said == f"删除约定价条目 1 条：「磨边」（编号 {world.extra}），另加的费用 5 元/米。"
    assert [(r.name, r.value) for r in fee.rows] == [("哪一类", "另加的费用")]
    many = bt.brief_price_rows_delete(world.conn, {"table": "price_items", "ids": [world.item, 7, 8, 9]})
    assert "等 4 条" in many.said and len(many.lines) == 4


def test_price_rows_delete_shows_nothing_but_the_count_behind_a_closed_gate(world, monkeypatch):
    import bll.auth.service as svc

    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: False)
    got = bt.brief_price_rows_delete(world.conn, world.typical["price_rows_delete"])
    assert got.said == "删除约定价条目 2 条。" and not got.lines
    assert "128" not in "".join(_texts(got)) and "6厚钢化" not in got.said
    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: True)
    monkeypatch.setattr(bt, "_admin_ok", lambda: False)
    assert bt.brief_price_rows_delete(world.conn, world.typical["price_rows_delete"]).said == "删除约定价条目 2 条。"


# ---------------------------------------------------------------- 改价

def test_one_price_change_gives_the_sentence_and_the_five_rows(world):
    got = bt.brief_cost_price_update(world.conn, world.typical["cost_price_update"])
    assert got.said == "把流动价格表里「12超白 某厂」的价从 1700 改成 1760 元/吨，2026-12-20 起生效。"
    assert [(r.name, r.value) for r in got.rows] == [
        ("哪一行", "「12超白 某厂」（流动价格表）"), ("现在的价", "1700 元/吨"), ("改成", "1760 元/吨"),
        ("生效日期", "2026-12-20"), ("备注", "12 月调价通知")]
    assert got.unit == "处" and not got.lines
    now = bt.brief_cost_price_update(world.conn, {"changes": [{"glass": "超白", "thickness_mm": 12, "amount": 1760}]})
    assert now.said == "把流动价格表里「12超白 某厂」的价从 1700 改成 1760 元/吨。"
    assert dict((r.name, r.value) for r in now.rows)["备注"] == "调价通知"            # 没写来由：同 handler 的缺省
    fee = bt.brief_cost_price_update(world.conn, {"changes": [{"rule_id": world.fee, "amount": 4}]})
    assert fee.said.startswith("把加工费里「") and fee.said.endswith("」的价从 3 改成 4 元/个。")


def test_several_price_changes_give_one_line_each_and_keep_the_reasons(world):
    args = {"note": "12 月调价通知", "changes": [
        {"glass": "超白", "thickness_mm": 12, "amount": 1760},
        {"glass": "普白", "thickness_mm": 8, "delta": 50, "valid_from": "2026-12-20"},
        {"rule_id": world.fee, "amount": 4},
        {"rule_id": 987654, "amount": 9}]}
    got = bt.brief_cost_price_update(world.conn, args)
    assert got.said == "按「12 月调价通知」改 3 处价：流动价格表 2 行、加工费 1 格；另有 1 处改不了。"
    assert got.unit == "处" and len(got.lines) == 4
    assert got.lines[0] == "12超白 某厂：1700 改成 1760"
    assert got.lines[1].endswith("：1300 改成 1350（2026-12-20 起）")
    assert got.lines[3].endswith("：成本模型价表里没有编号 987654 那一格"), "改不了的那一处连原因一起摆"
    # 句子与实际动作同源：逐处那几行就是执行之后交回的那几行
    said = bt.cost_price_update(world.conn, args)
    assert said.splitlines()[-4:] == list(got.lines)


def test_an_unreadable_batch_says_why(world):
    got = bt.brief_cost_price_update(world.conn, {"changes": [{"glass": "超白", "thickness_mm": "厚"}]})
    assert got.said == "这一批改价认不出来：第 1 处的厚度不是数。"
    assert bt.brief_cost_price_update(world.conn, {"changes": ["一句话"]}).said == \
        "这一批改价认不出来：第 1 处认不出是哪一格。"
    assert bt.brief_cost_price_update(world.conn, {}).said == "这一批改价认不出来：没给要改哪几处。"
    one = bt.brief_cost_price_update(world.conn, {"changes": [{"rule_id": 987654, "amount": 9}]})
    assert one.said == "这一处价改不了：这一行：成本模型价表里没有编号 987654 那一格。"


def test_price_changes_show_no_number_without_the_right_to_maintain_prices(world, monkeypatch):
    from bll.ai import role_gate

    monkeypatch.setattr(bt, "_admin_ok", lambda: False)
    got = bt.brief_cost_price_update(world.conn, world.typical["cost_price_update"])
    assert got.said == "改 1 处价。" and not got.rows and not got.lines
    assert not re.search(r"1700|1760|12超白", "".join(_texts(got)))
    monkeypatch.setattr(bt, "_admin_ok", lambda: True)
    monkeypatch.setattr(role_gate, "deny", lambda key, tail="": f"这个岗位用不了「价目表」{tail}"
                        if key == "pricing.prices" else "")
    assert bt.brief_cost_price_update(world.conn, world.typical["cost_price_update"]).said == "改 1 处价。"
    assert bt.brief_price_rows_delete(world.conn, world.typical["price_rows_delete"]).said == "删除约定价条目 2 条。"


# ---------------------------------------------------------------- 归一词典

def test_normalize_sentences_name_the_entries(world):
    dele = bt.brief_normalize_delete(world.conn, world.typical["normalize_delete"])
    assert dele.said == (f"删除归一词条 2 条：「精磨」统一写成「精磨边」（品名，编号 {world.pending}）、"
                         f"「粗磨」统一写成「粗磨边」（品名，编号 {world.live}）。")
    conf = bt.brief_normalize_confirm(world.conn, world.typical["normalize_confirm"])
    assert conf.said == f"确认归一词条 1 条：「精磨」统一写成「精磨边」（品名，编号 {world.pending}）。另有 1 条本来就生效。"


def test_a_scoped_entry_is_said_the_way_the_dictionary_page_shows_it(world):
    """带「哪家的写法」的词条库里存成一格（`〈厚〉CH〔某某〕`）：句子里照词典页拆开说，不把那一格原样摆出来。
    那一格的写法归术语库（`bll/terms/library`，另一批改动）：它还没落库时这一条跳过，落库之后自然跑。"""
    library = pytest.importorskip("bll.terms.library")
    encode_variant = library.encode_variant

    rid = int(world.conn.execute(
        "INSERT INTO normalize_dict(dict_type, variant, standard, status) VALUES('玻璃颜色', ?, '超白', 'confirmed')",
        (encode_variant("CH", "某某公司", True),)).lastrowid)
    world.conn.commit()
    said = bt.brief_normalize_delete(world.conn, {"ids": [rid]}).said
    assert "某某公司的写法" in said and f"编号 {rid}" in said and "〔" not in said


# ---------------------------------------------------------------- 客户页与会话记录（不碰库；测试断着网）

def test_customer_and_meeting_sentences_come_out_offline(world):
    made = brain_tools.brief_brain_customer_create(None, world.typical["brain_customer_create"])
    assert made.said == "在客户页新建客户「青岛沐鑫玻璃有限公司」，主联系人 王总，电话 13900000001。"
    assert made.lines == ("李工，职务 采购",) and made.unit == "位"
    assert brain_tools.brief_brain_customer_update(None, {"customer_id": 12, "phone": "139"}).said == \
        "改客户（编号 12，没查到）的信息。"
    assert brain_tools.brief_brain_customer_delete(None, {"customer_id": 12}).said == "删除手机端客户（编号 12，没查到）。"
    assert brain_tools.brief_brain_meeting_delete(None, {"meeting_id": 30}).said == "删除会话记录（编号 30，没查到）。"


# ---------------------------------------------------------------- 规则学习

def test_rule_trial_says_what_is_converted_into_what(world):
    plain = rule_learn_tools.brief_rule_trial(world.conn, {"file_ids": [world.src]})
    assert plain.said == (f"照现有规则把《下单资料.txt》（底单，编号 {world.src}）转成加工承揽合同（附明细表），"
                          "转出来的文件不存进库。")
    got = rule_learn_tools.brief_rule_trial(world.conn, world.typical["rule_trial"])
    assert got.said.startswith("按 2 份草稿规则把《下单资料.txt》") and "草稿不进规则库、转出来的文件不存进库。" in got.said
    assert [r.name for r in got.rows] == ["原件", "转成哪种", "员工开的那份", "临时信息"]
    assert got.lines[0] == "新加「磨边照原件写」" and got.lines[1] == "改规则（编号 7，没查到）"
    assert got.lines[2].startswith("再拿样本库里最多 ") and "加工承揽合同" in got.lines[2]


def test_rule_trial_picks_the_same_files_as_the_handler_when_none_are_given(world):
    """没写原件：这段对话里刚放进来的那几份（去掉员工开的那份）——挑法与 handler 是同一个函数。"""
    ctx = tools.ToolContext(session_id=1, mode="normal", source_ref="",
                            context_files=[{"file_id": world.src, "name": "下单资料.txt"},
                                           {"file_id": world.human, "name": "员工开的合同.xlsx"}])
    got = rule_learn_tools.brief_rule_trial(world.conn, {"human_file_id": world.human}, ctx)
    assert "《下单资料.txt》" in got.said and "员工开的合同" not in got.said
    assert rule_learn_tools._trial_plan({"human_file_id": world.human}, ctx)[2] == [world.src]  # noqa: SLF001


def test_rule_sample_add_keeps_the_notes_row_and_still_asks_first(world):
    got = rule_learn_tools.brief_rule_sample_add(world.conn, world.typical["rule_sample_add"])
    assert got.said == (f"存一份规则样本「某某 9.16」：原件《下单资料.txt》（底单，编号 {world.src}），"
                        f"员工开的《员工开的合同.xlsx》（合同，编号 {world.human}），单据是加工承揽合同（附明细表）。")
    rows = [(r.name, r.value) for r in got.rows]
    assert ("临时信息", "含税含运") in rows and ("样本名", "某某 9.16") in rows
    spec = TOOLS["rule_sample_add"]
    assert tools.asks_card(spec, lambda: world.conn, world.typical["rule_sample_add"]) is True
    assert "不弹确认卡" not in spec.description and "需用户确认" in spec.description


def test_rule_sample_delete_names_the_sample(world):
    from bll.rules import samples

    ok, _said, sid = samples.add(world.conn, originals=[world.src], human=world.human, layout="contract",
                                 title="别的单")
    assert ok
    got = rule_learn_tools.brief_rule_sample_delete(world.conn, {"ids": [sid, 9999]})
    assert got.said == f"删规则样本「别的单」（编号 {sid}）、（编号 9999，没查到），原件与员工开的那份文件不动。"


# ---------------------------------------------------------------- 设备参数、知识库引导

def test_plant_answer_lists_each_cell(world):
    first = plant_tools.brief_plant_answer(world.conn, world.typical["plant_answer"])
    # 第一次答某台设备的参数，「有没有这台设备」那一格跟着记成有（`plant_answers.merge`，同 handler）：一共 2 格
    assert first.said == "往公司知识「本厂设备参数（问卷记下的）」里记 2 格。"
    assert "夹胶线夹胶整片最重：10000 公斤" in first.lines and len(first.lines) == 2 and first.unit == "格"
    plant_tools.plant_answer(world.conn, world.typical["plant_answer"])
    again = plant_tools.brief_plant_answer(world.conn, {"answers": [
        {"path": "equipment.laminating.params.max_weight_kg", "value": 8000}, {"path": "没有这一格", "value": 1}]})
    assert again.said == "往公司知识「本厂设备参数（问卷记下的）」里记 1 格。另有 1 项记不了。"
    assert again.lines == ("夹胶线夹胶整片最重：10000 公斤 改成 8000 公斤",)
    assert "没有这一格" not in "".join(_texts(again)), "记不了的那一项只报条数，不把交来的格子名原样摆出来"
    same = plant_tools.brief_plant_answer(world.conn, {"answers": [
        {"path": "equipment.laminating.params.max_weight_kg", "value": "10吨"}]})
    assert same.said == "往公司知识「本厂设备参数（问卷记下的）」里记设备参数：和已经记下的一样，没有要改的。"


def test_kb_guide_sentences(world):
    put = kb_guide_tools.brief_kb_guide_put(world.conn, world.typical["kb_guide_put"])
    assert put.said == (f"把《下单资料.txt》（底单，编号 {world.src}）、《员工开的合同.xlsx》（合同，编号 {world.human}）"
                        "放进知识库「各工序的作业指导书与工艺文件」这一类。")
    told = kb_guide_tools.brief_kb_guide_put(world.conn, {"category": "business", "title": "交期口径", "body": "七天",
                                                          "confirm_now": True})
    assert told.said == "在知识库「交期、包装运输、付款的本厂口径」这一类里新记一页「交期口径」，当场生效。"
    assert [r.name for r in told.rows] == ["哪一类", "标题", "正文"]
    # 这一类的规矩过不了（handler 同一道）：照那一句说
    refused = kb_guide_tools.brief_kb_guide_put(world.conn, {"category": "plant", "file_ids": [world.src]})
    assert refused.said == kb_guide_tools.kb_guide_put(world.conn, {"category": "plant", "file_ids": [world.src]})
    mark = kb_guide_tools.brief_kb_guide_mark(world.conn, world.typical["kb_guide_mark"])
    assert mark.said == "把知识库引导里「各工序的作业指导书与工艺文件」这一类记成「厂里没有」。"
    assert [(r.name, r.value) for r in mark.rows] == [("哪一类", "各工序的作业指导书与工艺文件"), ("记成", "厂里没有"),
                                                       ("备注", "厂里口头教")]
