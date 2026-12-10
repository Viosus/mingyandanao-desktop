"""2026-09-08 用户四条：读出来的数要走到表单里、要能核对、硬约束只留产品参数、
核对页也能补件。

用户原话与查明的根因
--------------------
① 「导出订单的时候有很多信息没有读出来，格式是 pdf，为什么 AI 没有读？」
   **大部分其实读出来了**，掉在两个环节：
   - 合同 PDF 读出的订货/交货时间只进了 `contracts`，`orders` 那两列一直空着，
     而表单的「签订日期 / 交期」取的是 `order.*` → 界面上永远「未提供」；
   - 提货方式、条款原文 `contracts` 表**根本没有列**，入库即丢；共库上 `erpf_app`
     只有 DML 没有 ALTER（当天 SHOW GRANTS 实查），加列会让所有客户端连不上库，
     所以改存 `files.parsed_json`。
② 「导出订单界面需要有一个可折叠的小扩展，核对从文件中读出的信息」→ ReadoutPanel。
③ 「导出订单的时候硬约束只有产品本身的参数，交期之类的无所谓的」→ 见 test_forms.py。
④ 「在核对界面做一个订单云文件夹的导入口」→ 核对页「订单云文件夹」。

本文件锁：解析原值一个字符不动地存下来、日期回填只补空格不覆盖、表单能引用
`contract.*`、面板把没解析的文件与原因也列出来。
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll import readout  # noqa: E402
from bll.store import db as db_mod, stores  # noqa: E402

SAMPLES = ROOT / "samples"
CONTRACT_PDF = SAMPLES / "26.8.17金昌达合同带料钢均质夹胶.pdf"


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


# ---------------------------------------------------------------- 日期回填

def test_insert_order_fills_dates_on_create(conn):
    oid = stores.insert_order(conn, customer="金昌达",
                              order_date="2026-08-17", delivery_date="2026-08-25")
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["order_date"] == "2026-08-17" and row["delivery_date"] == "2026-08-25"
    assert row["order_no"] == ""                  # 没有订单号就空着（2026-10-23 不再补 LS 临时号）


def test_backfill_order_only_fills_blanks(conn):
    """**只补空着的格**：人改过的、先导的单据填过的，不许被后导的一份覆盖。"""
    oid = stores.insert_order(conn, customer="金昌达", order_date="2026-08-17", project_name="")
    got = stores.backfill_order(conn, oid, customer="改成别的客户", order_date="2026-01-01",
                                project_name="一期")
    assert got == ["project_name"]
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["order_date"] == "2026-08-17"      # 已有的没被覆盖
    assert row["customer"] == "金昌达"             # 同上
    assert row["project_name"] == "一期"           # 空着的补上了


# ---------------------------------------------------------------- 快照

def test_snapshot_keeps_raw_values_and_marks_blanks(conn):
    from schemas.order import Contract

    c = Contract(customer="河北金昌达玻璃制品有限公司",
                 pickup_method="自提", total_amount=93395.15, project_name="")
    snap = readout.contract_snapshot(c, piece_lines=3)
    fields = snap["fields"]
    assert "contract_no" not in fields             # 合同上的合同号 2026-10-23 起不读
    # 原值一个字符不动；没读出来的是 None（**不是** 0、不是空串占位）
    assert fields["pickup_method"] == "自提"
    assert fields["total_amount"] == 93395.15
    assert fields["project_name"] is None
    assert fields["line_count"] == 3


def test_readout_lists_unparsed_files_with_the_reason(conn):
    """没解析的文件也要列出来，并说清**为什么**——这正是用户问的那句「为什么 AI 没有读」。"""
    oid = stores.insert_order(conn, customer="金昌达")
    conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind,"
                 " parse_status) VALUES(?,'a','D:/x/回传合同.pdf','pdf_scan','contract','registered')",
                 (oid,))
    conn.commit()
    entries = readout.order_readout(conn, oid)
    assert len(entries) == 1
    e = entries[0]
    assert e["name"] == "回传合同.pdf" and e["parsed"] is False
    # 2026-10-15：只说事实（不能自动入库），「识别结果不可靠（会认错公司名…）」那半句删了
    assert "扫描件" in e["reason"] and "不能自动入库" in e["reason"]
    assert "不可靠" not in e["reason"]
    assert e["fmt"] == "PDF（扫描件）"


def test_importer_and_panel_say_the_same_thing_about_skipping():
    """导入时的说辞与核对面板的说辞是同一份，不许两处各说各的。"""
    from bll.sources import importer

    src = inspect_source(importer._register_only)     # noqa: SLF001
    assert "readout.skip_reason" in src


def test_old_snapshots_hide_the_contract_number_and_show_order_numbers(conn):
    """老快照里存着的合同号不再摆；老的「任务单号」摆成订单号（去掉分单序、去重）。"""
    oid = stores.insert_order(conn, customer="金昌达")
    for name, snap in (("合同.pdf", {"kind": "contract", "fields": {"contract_no": "HT001", "supplier": "锦绣前程"}}),
                       ("任务单.pdf", {"kind": "task_sheet",
                                     "fields": {"task_nos": ["JX260801004.1", "JX260801004.2"]}})):
        conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, parse_status, parsed_json)"
                     " VALUES(?,?,?,'pdf_text','contract','parsed',?)",
                     (oid, name, f"D:/x/{name}", json.dumps(snap, ensure_ascii=False)))
    conn.commit()
    rows = [dict(e["rows"]) for e in readout.order_readout(conn, oid)]
    assert any(r.get("供方") == "锦绣前程" for r in rows)
    assert not any("合同号" in r for r in rows)
    assert any(r.get("订单号") == "JX260801004" for r in rows)
    assert not any("任务单号" in r for r in rows)


def inspect_source(fn) -> str:
    import inspect

    return inspect.getsource(fn)


# ---------------------------------------------------------------- 真实合同 PDF 端到端

@pytest.mark.skipif(not CONTRACT_PDF.exists(), reason="samples 是真实客户数据，不进 git")
def test_contract_pdf_reaches_the_form(conn, monkeypatch, tmp_path):
    """真实合同 PDF：读出来的日期与提货方式要一路走到合同表单里。

    这是用户报的那个现象的回归——修之前表单上只带得出 3 格（客户、合同编号、加工要求），
    签订日期 / 交期 / 交货方式全是「未提供」，而 PDF 里三项都写着。
    """
    from bll.forms import load_form_spec
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    res = importer.import_file(conn, CONTRACT_PDF)
    assert res.parsed and res.order_id is not None
    oid = res.order_id

    row = conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["order_date"] == "2026-08-17"          # 从合同回填到 orders
    assert row["delivery_date"] == "2026-08-25"

    spec = load_form_spec("contract", conn=conn, order_id=oid)
    values = {f.key: f.value for f in spec.all_fields()}
    assert values["sign_date"] == "2026-08-17"
    assert values["delivery_date"] == "2026-08-25"
    # contracts 表没有提货方式这一列，走 files.parsed_json 快照；
    # 合同上原词是「自提」，翻成表单选项「甲方自提」再预填（翻译表在 config/forms.yaml）——
    # 原词直接填会让 exports_contract 二选一时判错运输责任，见 test_exports_contract 那两条
    assert values["delivery_mode"] == "甲方自提"
    # 合同上印的合同号 2026-10-23 起不读：哪一格都不许出现它
    assert "20260818051-1" not in {str(v) for v in values.values()}
    # 合同上写 0 的定金按「不收定金」处理：留空，不填 0
    assert values["deposit_wan"] == ""
    # 合同上确实没有项目名称 → 如实空着，绝不编
    assert values["project_name"] == ""
    fld = next(f for f in spec.all_fields() if f.key == "project_name")
    assert fld.missing_reason and not fld.prefilled


@pytest.mark.skipif(not CONTRACT_PDF.exists(), reason="samples 是真实客户数据，不进 git")
def test_panel_shows_every_field_the_parser_read(conn, monkeypatch, tmp_path):
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    res = importer.import_file(conn, CONTRACT_PDF)
    entries = readout.order_readout(conn, res.order_id)
    assert len(entries) == 1 and entries[0]["parsed"]
    rows = dict(entries[0]["rows"])
    # 合同上印的合同号 2026-10-23 起不读、不摆
    assert "合同号" not in rows
    assert rows["提货方式"] == "自提"
    assert rows["合计金额（元）"] == "93395.15"
    assert rows["项目名称"] == "未读出"        # 没读出来的照样列，不藏起来
    assert "加工要求" in rows["加工要求（原文）"]


@pytest.mark.skipif(not CONTRACT_PDF.exists(), reason="samples 是真实客户数据，不进 git")
def test_snapshot_survives_a_reimport(conn, monkeypatch, tmp_path):
    """重导同一份文件不该把快照弄丢（register_file 幂等，快照要跟着刷新）。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    importer.import_file(conn, CONTRACT_PDF)
    res = importer.import_file(conn, CONTRACT_PDF)
    raw = conn.execute("SELECT parsed_json FROM files WHERE id = ?",
                       (res.file_id,)).fetchone()[0]
    assert json.loads(raw)["fields"]["pickup_method"] == "自提"


# ---------------------------------------------------------------- 面板（离屏）

def test_panel_is_collapsed_by_default_and_uses_words_not_icons():
    """默认收起；折叠指示器用「展开」「收起」文字，不用三角符号（铁律 5）。"""
    from PySide6.QtWidgets import QApplication

    from ui.widgets.chat_form import ReadoutPanel

    _app = QApplication.instance() or QApplication([])
    panel = ReadoutPanel([{"file_id": 1, "name": "合同.pdf", "kind": "加工承揽合同",
                           "fmt": "PDF（文字版）", "parsed": True, "reason": "",
                           "rows": [("供方", "锦绣前程"), ("项目名称", "未读出")]}])
    assert panel._body.isHidden()                  # noqa: SLF001
    assert panel._toggle.text() == "展开"           # noqa: SLF001
    panel._on_toggle()                             # noqa: SLF001
    assert not panel._body.isHidden()              # noqa: SLF001
    assert panel._toggle.text() == "收起"           # noqa: SLF001

    from PySide6.QtWidgets import QLabel

    text = " ".join(w.text() for w in panel.findChildren(QLabel) if w.text())
    assert "供方：锦绣前程" in text and "项目名称：未读出" in text


# ---------------------------------------------------------------- 提货方式的翻译（2026-09-08）

def _contract_with_pickup(conn, word: str) -> int:
    """造一单：合同表一行 + 快照里写着某个提货方式。"""
    oid = stores.insert_order(conn, customer="金昌达")
    fid = conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind,"
                       " parse_status, parsed_json) VALUES(?,?,?,'pdf_text','contract',"
                       "'parsed',?)",
                       (oid, f"p{word}", "D:/x/合同.pdf",
                        json.dumps({"kind": "contract", "fields": {"pickup_method": word}},
                                   ensure_ascii=False))).lastrowid
    conn.execute("INSERT INTO contracts(order_id, file_id) VALUES(?,?)", (oid, fid))
    conn.commit()
    return oid


@pytest.mark.parametrize("word,expect", [("自提", "甲方自提"), ("代办运输", "乙方送货"),
                                         ("送货", "乙方送货"), ("装柜", "工厂装柜")])
def test_pickup_method_is_translated_to_a_form_option(conn, word, expect):
    """合同上的原词要翻成表单认得的选项再预填。

    「代办运输」直接填进去会被 exports_contract 当成「不是乙方送货」→ 印成甲方自提，
    把运输责任印反（见 tests/test_exports_contract.py 那两条）。
    """
    oid = _contract_with_pickup(conn, word)
    assert readout.contract_values(conn, oid)["contract.pickup_method"] == expect


def test_unknown_pickup_wording_is_not_guessed_but_reported(conn):
    """词表里没有的写法**不预填**，但要把合同上的原词带给界面说清楚——
    合同上明明写着，只说「没读到」用户会以为系统瞎了。"""
    from bll.forms import load_form_spec

    oid = _contract_with_pickup(conn, "厂内交货")
    values = readout.contract_values(conn, oid)
    assert "contract.pickup_method" not in values      # 没猜
    assert values["_pickup_raw"] == "厂内交货"          # 但没藏

    spec = load_form_spec("contract", conn=conn, order_id=oid)
    fld = next(f for f in spec.all_fields() if f.key == "delivery_mode")
    assert fld.value == "" and not fld.prefilled
    assert "厂内交货" in fld.missing_reason and "对不上这里的选项" in fld.missing_reason
    # 2026-09-28 铁律 12：原先还接「没替你猜；请自己选一项（或在 config/forms.yaml …）」，
    # 那是下一步，删；原词与「对不上」这件事照钉
    assert "请" not in fld.missing_reason


def test_delivery_mode_table_lives_in_config_not_in_code():
    """词表禁硬编码（铁律 4）：改写法只改 config/forms.yaml，不改代码。"""
    from bll.config import load_forms_config

    table = (load_forms_config()["contract"] or {}).get("delivery_mode_from_contract")
    assert table and table["自提"] == "甲方自提" and table["代办运输"] == "乙方送货"
    # 翻出来的值必须真的是表单里那三个选项之一，否则等于翻了个寂寞
    options = next(f["options"] for g in load_forms_config()["contract"]["groups"]
                   for f in g["fields"] if f["key"] == "delivery_mode")
    assert set(table.values()) <= set(options), (set(table.values()), options)


# ------------------------------------------------- 合同落在哪一单要如实说（2026-09-08 审出）

@pytest.mark.skipif(not CONTRACT_PDF.exists(), reason="samples 是真实客户数据，不进 git")
def test_contract_goes_to_the_open_order_and_a_file_already_elsewhere_is_reported(conn, monkeypatch, tmp_path):
    """2026-10-23 起合同上的合同号不读：导进眼前打开的那一单。这份文件之前挂过别的单时照旧挂在那一单
    （重导幂等），这一点要如实说出来——原先汇总一律说「已归到 X 名下」，等于报了个假位置。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    oid = stores.insert_order(conn, customer="河北金昌达玻璃制品有限公司")
    conn.commit()
    res, said, parsed_any = importer.import_paths(
        conn, [str(CONTRACT_PDF)], customer="河北金昌达玻璃制品有限公司", order_id=oid)
    assert parsed_any and importer.landed_orders(res) == [oid]
    assert "落到了另外的单上" not in said, said

    other = stores.insert_order(conn, customer="别家")
    conn.commit()
    res2, said2, _ = importer.import_paths(conn, [str(CONTRACT_PDF)], order_id=other)
    assert importer.landed_orders(res2) == [oid]
    assert "落到了另外的单上" in said2, said2


# ------------------------------------- 无合同号的合同怎么挂单（2026-09-08 用户拍板）

def _no_number_contract(tmp_path, name="无号合同.xls"):
    """造一份「有价档、没有合同号」的合同：真实版式里没有「合同号」那格时就是这样。"""
    from schemas.order import Contract, ContractPriceRow

    src = tmp_path / name
    src.write_bytes(b"pretend-a-contract" * 8)
    c = Contract(customer="河北金昌达玻璃制品有限公司",
                 order_date="2026-08-17", delivery_date="2026-08-25",
                 price_rows=[ContractPriceRow(product_config="10mm钢化", area_m2=12.7,
                                              unit_price=610.0, amount=7737.97)])
    return src, c


def _counts(conn):
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in ("orders", "contracts", "files")}


def test_no_number_contract_reimport_is_idempotent(conn, monkeypatch, tmp_path):
    """同一份无号合同导三次 = 一张单、一行合同。

    修之前：3 张单、3 行合同、files 只有 1 行且卡在第 1 张单上——**最新那份合同数据
    落在一张没有任何文件的空壳单上**，带着文件的那张单挂的却是第一次导入的旧数据。
    根因两处：upsert_order 的「找已有单」被 `if contract_no:` 整段包住，无号直接 INSERT；
    save_contract 的去重也是 `if replace and c.contract_no:`，无号一行都不判重。
    （2026-10-23 起合同号一律不读，这条路就是唯一的路。）
    """
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    src, c = _no_number_contract(tmp_path)
    ids = [importer._import_contract(conn, src, "xls", None, contract=c).order_id
           for _ in range(3)]                                    # noqa: SLF001
    assert len(set(ids)) == 1, f"三次落到了不同的单：{ids}"
    assert _counts(conn) == {"orders": 1, "contracts": 1, "files": 1}


def test_no_number_contract_uses_the_locked_order(conn, monkeypatch, tmp_path):
    """用界面锁定的那一单，不另立门户（用户拍板「认文件 + 认当前单」）。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    oid = stores.insert_order(conn, customer="河北金昌达玻璃制品有限公司")
    conn.commit()
    src, c = _no_number_contract(tmp_path)
    res = importer._import_contract(conn, src, "xls", None, contract=c, order_id=oid)  # noqa: SLF001
    assert res.order_id == oid
    assert _counts(conn)["orders"] == 1
    # 日期也该落到这一单上（原先落在新建的空壳单上）
    row = conn.execute("SELECT order_date FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["order_date"] == "2026-08-17"


def test_no_number_and_no_locked_order_says_it_made_a_new_one(conn, monkeypatch, tmp_path):
    """没挂过、又没锁单时才新建，并**如实说**已另立一单（铁律 3，别让人以为归到某处了）。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    src, c = _no_number_contract(tmp_path)
    res = importer._import_contract(conn, src, "xls", None, contract=c)   # noqa: SLF001
    assert "另立一单" in res.message and "订单号未提供" in res.message
    assert conn.execute("SELECT order_no FROM orders WHERE id = ?", (res.order_id,)).fetchone()[0] == ""


def test_a_printed_contract_number_no_longer_moves_the_contract(conn, monkeypatch, tmp_path):
    """2026-10-23 用户「只用订单号」：合同上印着合同号也不读，跟着锁定的那一单走（原先的口径 5 作废）。"""
    from schemas.order import Contract, ContractPriceRow
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    oid = stores.insert_order(conn, customer="金昌达")
    conn.commit()
    src = tmp_path / "有号合同.xls"
    src.write_bytes(b"y" * 64)
    c = Contract(customer="河北金昌达玻璃制品有限公司",
                 price_rows=[ContractPriceRow(product_config="10mm钢化")])
    res = importer._import_contract(conn, src, "xls", None, contract=c, order_id=oid)  # noqa: SLF001
    assert res.order_id == oid
    assert _counts(conn)["orders"] == 1
    assert conn.execute("SELECT contract_no FROM contracts").fetchone()[0] == ""


def test_backfill_never_overwrites_what_a_person_changed(conn, monkeypatch, tmp_path):
    """复用已有单时**只补空格**：人在接单页改过的客户名 / 日期不许被合同冲掉。"""
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    oid = stores.insert_order(conn, customer="人改过的客户名", delivery_date="2026-12-31")
    conn.commit()
    src, c = _no_number_contract(tmp_path)
    importer._import_contract(conn, src, "xls", None, contract=c, order_id=oid)  # noqa: SLF001
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["customer"] == "人改过的客户名"        # 没被合同上的客户名覆盖
    assert row["delivery_date"] == "2026-12-31"      # 没被合同上的交货时间覆盖
    assert row["order_date"] == "2026-08-17"         # 空着的补上了
