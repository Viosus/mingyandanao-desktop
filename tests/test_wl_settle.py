"""订单包规则：提料单分补单 / 送检 / 常规、结算要附的资料（2026-12-10 起；2026-12-12 改成按公司配）。

判据原先写死在 `bll/parsers/wl_settle.py` 里（一个项目的编号系列、送检单号、「破损」「送检」两个记号、合同上那一条要附的
四样资料），现在存进公司库一行（`form_drafts`，`form_key = "order-package"`）。这里钉住：
- 用中融那一份种子（`docs/案例1-五局-正奇未来城/中融知识库种子/订单包规则.yaml`）判出来的结果与原先写死的一个不差；
- 没配就不分、不查（不拿哪一家的约定顶上）；写的时候说不通的配置拒收、说清哪一项；读的时候认不得的项跳过；
- 种子工具缺省只列计划、一个字不写。

夹具全部内联、零联网；库是每条用例自己的临时 SQLite。links.py 未改动（「补片」关联留待 DDL 窗口，
见 bll/parsers/wl_settle.py 模块底部注释），所以这里没有 links 语义锁定用例。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
import yaml
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bll.parsers import wl_settle  # noqa: E402
from bll.parsers.wl_settle import (  # noqa: E402
    RULES_KEY,
    classify_takeoff,
    has_rules,
    load_rules,
    parse_rules,
    save_rules,
    settlement_checklist,
)
from tests.every_row import every_row

SEED_DIR = ROOT / "docs" / "案例1-五局-正奇未来城" / "中融知识库种子"
SEED = SEED_DIR / "订单包规则.yaml"


@pytest.fixture(scope="module")
def seed_cfg() -> dict:
    assert SEED.is_file(), "种子没在仓库里（docs/案例1-五局-正奇未来城/中融知识库种子/订单包规则.yaml）"
    return yaml.safe_load(SEED.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def rules(seed_cfg):
    return parse_rules(seed_cfg)


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(tmp_path / "t.db")
    yield c
    c.close()


# ---------- 分类：补单 / 送检 / 常规（种子规则与原先写死的一个不差） ----------

@pytest.mark.parametrize("no,app,disp,remark,want", [
    ("ZQWL-BLT-221", "", "", "", "补单"),           # 2A 系列
    ("BLT222", "", "", "", "补单"),                 # 编号写法不带连字符
    ("ZQWL-BLT-321", "", "", "", "补单"),           # 2B 系列
    ("ZQWL-BLT-326", "", "", "", "补单"),
    ("ZQWL-BLT-421", "", "", "", "补单"),           # 2C 系列
    ("ZQWL-BLT-422", "", "", "", "补单"),
    ("ZQWL-BLT-551", "1A#塔楼破损", "", "", "补单"),  # 1A 破损
    ("ZQWL-BLT-423", "2C#破损玻璃", "AZ", "", "补单"),  # 编号不在系列，靠应用部位
    ("ZQWL-BLT-424", "2C#工厂窗玻璃", "GC", "", "常规"),  # 工厂窗玻璃不是补单
    ("ZQWL-BLT-101", "1A#1F~6F", "AZ", "玻璃需均质处理", "常规"),
    ("ZQWL-BLT-202a", "2A#塔吊、人货梯", "AZ", "", "常规"),  # 202a 不是补单系列
    ("ZQWL-BLT-YT-003", "1A#塔楼阳台栏杆", "KF", "", "常规"),  # 阳台栏杆不是送检
    ("ZQWL-BLT003", "", "", "", "送检"),             # 送检样片
    ("ZQWL-BLT-003", "送检样片", "", "", "送检"),
    ("ZQWL-BLT902", "2B#破损玻璃", "AZ", "", "补单"),  # 原件抄错编号，靠应用部位
    ("", "", "送检", "", "送检"),                    # 发运地格写送检
    ("", "", "", "送检", "送检"),                    # 送检写在备注列
    ("", "", "", "", "常规"),                        # 什么都没有
    ("ＺＱＷＬ－ＢＬＴ－２２１", "", "", "", "补单"),     # 全角写的编号照认
])
def test_classify_takeoff(rules, no, app, disp, remark, want):
    assert classify_takeoff(rules, no, app, disp, remark) == want


def test_classify_supplement_before_sample(rules):
    """补单在前（锁顺序；同一单不会两个都中）。"""
    assert classify_takeoff(rules, "ZQWL-BLT-221", "", "", "送检") == "补单"


def test_classify_accepts_lists(rules):
    """dispatch / remarks 传多行列表时拼起来判（逐行收集后整单判）。"""
    assert classify_takeoff(rules, "ZQWL-BLT003", "", ["", "送检"], ["", ""]) == "送检"
    assert classify_takeoff(rules, "ZQWL-BLT-101", "", ["AZ", "AZ"], ["", "玻璃需均质处理"]) == "常规"


def test_classify_broken_app_wins_over_normal_no(rules):
    """应用部位写破损但编号不认识 → 补单（不瞎连到系列，但分类进补单）。"""
    assert classify_takeoff(rules, "ZQWL-BLT-999", "3A#破损玻璃", "AZ", "") == "补单"


def test_without_rules_nothing_is_classified():
    """没配规则就不分：回空串，不拿哪一家的约定顶上（铁律 3）。"""
    assert classify_takeoff(None, "ZQWL-BLT-221", "2C#破损玻璃", "", "送检") == ""


def test_classify_takes_a_config_dict_and_other_projects_numbering():
    """别的项目照自己的编号写：前缀、补单编号、送检编号都是配置，编号照写的样子归一再比。"""
    cfg = {"prefixes": ["XM-"], "supplement_nos": ["XM-B07"], "sample_nos": ["S1"], "sample_marks": ["抽检"]}
    assert classify_takeoff(cfg, "xm b07", "", "", "") == "补单"
    assert classify_takeoff(cfg, "XM-S1", "", "", "") == "送检"
    assert classify_takeoff(cfg, "XM-A01", "", "", "抽检") == "送检"
    assert classify_takeoff(cfg, "XM-A01", "2C#破损玻璃", "", "") == "常规"     # 没配补单记号就不认「破损」


# ---------- 结算清单 ----------

def test_checklist_all_present(rules):
    names = ["正奇未来城项目材料采购合同（复印件）.pdf", "补充协议01（复印件）.pdf",
             "送货单20260413.pdf", "供货明细表202604.xlsx"]
    out = settlement_checklist(rules, names)
    assert out["configured"] is True
    assert out["missing"] == []
    assert all(out["present"].values())
    assert "原件" in out["note"] and "复印件" in out["note"] and "合同 6.2 条" in out["note"]
    assert out["need"] == {"材料合同": "复印件", "增补协议": "复印件", "送货单": "原件", "供货明细表": "原件"}
    assert out["basis"] == "合同 6.2 条"


def test_checklist_nothing(rules):
    out = settlement_checklist(rules, ["玻璃提料单.xls", "plot.log"])
    assert out["missing"] == ["材料合同", "增补协议", "送货单", "供货明细表"]
    assert not any(out["present"].values())


def test_checklist_partial_and_matched(rules):
    out = settlement_checklist(rules, ["材料采购合同.pdf", "送货单原件.pdf", "别的.txt"])
    assert out["present"] == {"材料合同": True, "增补协议": False, "送货单": True, "供货明细表": False}
    assert out["missing"] == ["增补协议", "供货明细表"]
    assert out["matched"]["材料合同"] == ["材料采购合同.pdf"]
    assert out["matched"]["送货单"] == ["送货单原件.pdf"]


def test_checklist_keyword_variants(rules):
    """增补协议 / 供货明细 两种写法都认；「原件」字样只算说明、不算判据。"""
    out = settlement_checklist(rules, ["增补协议(01).pdf", "供货明细202604.xlsx", "合同复印件.pdf"])
    assert out["present"]["增补协议"] and out["present"]["供货明细表"] and out["present"]["材料合同"]
    assert out["missing"] == ["送货单"]


def test_checklist_without_rules_checks_nothing():
    out = settlement_checklist(None, ["送货单.pdf"])
    assert out["configured"] is False
    assert out["present"] == {} and out["missing"] == []
    assert out["note"] == "没配结算要附的资料。"


def test_checklist_note_without_needs_or_basis():
    out = settlement_checklist({"settlement_items": ["对账单"]}, ["三月对账单.xlsx"])
    assert out["present"] == {"对账单": True}
    assert out["note"] == "只按文件名查了在不在。"


# ---------- 规则的写法：写的时候说不通就拒收 ----------

@every_row("cfg,said", [
    ("不是字典", "「项: 值」"),
    ({"supplement_nos": ["221"], "colour": "红"}, "认不得的项：colour"),
    ({"supplement_nos": [221]}, "不是文字"),                          # YAML 里不加引号的编号
    ({"sample_nos": [3]}, "前面的 0 会丢"),
    ({}, "一样都没写"),
    ({"prefixes": ["ZQWL"], "supplement_nos": ["ZQWL-"]}, "去掉前缀和符号之后什么都不剩"),
    ({"prefixes": ["--"], "supplement_nos": ["221"]}, "去掉符号之后什么都不剩"),
    ({"supplement_nos": ["221"], "sample_nos": ["BLT221"], "prefixes": ["BLT"]}, "既写在补单编号里"),
    ({"settlement_items": [{"name": "送货单", "need": "原件啊"}]}, "只认「原件」「复印件」"),
    ({"settlement_items": [{"name": "送货单"}, {"name": "送货单", "keys": ["送货"]}]}, "写了两遍"),
    ({"settlement_items": [{"keys": ["送货"]}]}, "没写名字"),
    ({"settlement_items": [{"name": "送货单", "copies": 2}]}, "认不得的项：copies"),
    ({"settlement_items": "送货单"}, "不是一串"),
    ({"supplement_nos": ["221"], "basis": 62}, "「依据」写的不是一句话"),
])
def test_parse_rules_rejects(cfg, said):
    with pytest.raises(ValueError) as err:
        parse_rules(cfg)
    assert said in str(err.value)


def test_parse_rules_round_trips(rules, seed_cfg):
    assert parse_rules(rules.to_dict()) == rules
    assert json.loads(json.dumps(rules.to_dict(), ensure_ascii=False)) == rules.to_dict()
    # 编号照写的样子留着（归一只在比的时候做）：「BLT221」这种写法存回去还是它
    odd = parse_rules({"prefixes": ["ZQWL", "BLT"], "supplement_nos": ["BLT221", "ZQWL-BLT-BLT5"]})
    assert odd.supplement_nos == ("BLT221", "ZQWL-BLT-BLT5")
    assert parse_rules(odd.to_dict()) == odd
    assert classify_takeoff(odd, "ZQWL-BLT-BLT5", "", "", "") == "补单"


def test_reading_skips_unknown_keys(seed_cfg):
    """新版本多写了一项，老版本照旧读得出（读的时候认不得的跳过；写的时候拒收）。"""
    newer = dict(seed_cfg, colour="红")
    newer["settlement_items"] = [dict(seed_cfg["settlement_items"][0], copies=2)]
    got = parse_rules(newer, strict=False)
    assert got.settlement_items[0].name == "材料合同"


# ---------- 存在公司库一行 ----------

def test_save_load_has(conn, seed_cfg, rules):
    assert load_rules(conn) is None and has_rules(conn) is False
    save_rules(conn, seed_cfg)
    assert has_rules(conn) is True
    assert load_rules(conn) == rules
    row = conn.execute("SELECT order_id, title, values_json FROM form_drafts WHERE form_key = ?",
                       (RULES_KEY,)).fetchone()
    assert row["order_id"] is None and row["title"] == "订单包规则"
    assert json.loads(row["values_json"]) == rules.to_dict()
    save_rules(conn, {"supplement_nos": ["7"]})                    # 整份换掉，还是一行
    assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE form_key = ?", (RULES_KEY,)).fetchone()[0] == 1
    assert load_rules(conn).supplement_nos == ("7",)


def test_save_rejects_without_writing(conn):
    with pytest.raises(ValueError):
        save_rules(conn, {"supplement_nos": [221]})
    assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE form_key = ?", (RULES_KEY,)).fetchone()[0] == 0


def test_a_broken_row_reads_as_not_configured(conn):
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 (RULES_KEY, None, "订单包规则", "{不是 json"))
    conn.commit()
    assert load_rules(conn) is None and has_rules(conn) is False


def test_an_order_draft_with_the_same_key_is_not_the_company_row(conn):
    """公司那一行 order_id 空着；挂在某一单上的同名草稿不算（不会被当成规则）。"""
    conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
                 (RULES_KEY, 7, "x", json.dumps({"supplement_nos": ["1"]})))
    conn.commit()
    assert load_rules(conn) is None


# ---------- 种子工具：缺省只列计划 ----------

def test_seed_tool_lists_then_writes(tmp_path, capsys):
    from bll.store import db
    from tools import seed_order_package_rules as tool

    target = tmp_path / "target.db"
    db.connect(str(target)).close()
    assert tool.main(["--file", str(SEED), "--db", str(target)]) == 0
    out = capsys.readouterr().out
    assert "库里没有订单包规则" in out and "补单编号：221、222" in out and "只列了计划，没有写" in out
    assert f"目标库：{target}" in out
    c = db.connect(str(target))
    try:
        assert has_rules(c) is False
    finally:
        c.close()
    assert tool.main(["--file", str(SEED), "--db", str(target), "--apply"]) == 0
    assert "已写进目标库：订单包规则，读回来对过了。" in capsys.readouterr().out
    c = db.connect(str(target))
    try:
        assert load_rules(c) == parse_rules(yaml.safe_load(SEED.read_text(encoding="utf-8")))
    finally:
        c.close()
    assert tool.main(["--file", str(SEED), "--db", str(target), "--apply"]) == 0
    assert "一样，不用写" in capsys.readouterr().out


def test_seed_tool_refuses_a_bad_file(tmp_path, capsys):
    from bll.store import db
    from tools import seed_order_package_rules as tool

    target = tmp_path / "target.db"
    db.connect(str(target)).close()
    bad = tmp_path / "坏的.yaml"
    bad.write_text("supplement_nos: [221]\n", encoding="utf-8")
    assert tool.main(["--file", str(bad), "--db", str(target), "--apply"]) == 2
    assert "没写" in capsys.readouterr().out


def test_seed_tool_never_writes_into_whatever_database_this_computer_is_on(tmp_path, capsys, monkeypatch):
    """2026-12-12 复核：原先不给 --db 就写进这台电脑现在连着的库（开发机上多半是另一家厂的），一家的项目编号进了别家的公司库。
    现在 --db 必给，不给当场停、一个字不写，连库都不连。"""
    from bll.store import db
    from tools import seed_order_package_rules as tool

    def no_default(*_a, **_k):
        raise AssertionError("不给 --db 不许连这台电脑现在连着的库")

    monkeypatch.setattr(db, "connect", no_default)
    with pytest.raises(SystemExit):
        tool.main(["--file", str(SEED), "--apply"])
    capsys.readouterr()


def test_nothing_of_one_project_is_left_in_the_code():
    """那个项目的编号、记号、合同条款号不许再写死在代码里（只在种子与说明文字里）。
    「补单」「送检」「常规」三个分类名是这份规则交回的结果，照留。"""
    import ast

    src = (ROOT / "bll" / "parsers" / "wl_settle.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
            and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    strings = [n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]
    for word in ("ZQWL", "BLT", "221", "003", "破损", "6.2", "送货单", "供货明细"):
        assert not any(word in s for s in strings), word
    assert not hasattr(wl_settle, "replace_tracking")


# ---------- 出单模板种子：月份对账单样例 xlsx 读回 ----------

SAMPLE_XLSX = SEED_DIR / "出单模板" / "月份对账单样例.xlsx"


def test_sample_statement_xlsx_reads_back():
    """openpyxl 读回样例：表头三样、29 行玻璃明细、合计 605 块 / 1563.28㎡、示例单价标注。"""
    assert SAMPLE_XLSX.is_file(), "样例 xlsx 没生成（docs/案例1-五局-正奇未来城/中融知识库种子/出单模板/）"
    wb = load_workbook(str(SAMPLE_XLSX), data_only=True)
    ws = wb["月份对账单"]
    # 表头：项目 / 供货单位 / 结算月
    assert "项目" in str(ws["A2"].value)
    assert "供货单位" in str(ws["C2"].value)
    assert "结算月" in str(ws["E2"].value)
    # 明细表头
    assert ws["A4"].value == "提料单编号"
    assert ws["F4"].value == "金额（元）"
    # 29 行玻璃明细（BLT-101 真值：32 行里序号 26~28 是空行，对账单只列 29 行玻璃）
    n = sum(1 for r in range(5, 34) if ws.cell(r, 1).value)
    assert n == 29
    # 首行真值：BL01 80 块、面积 161.295408、示例单价 120（6L+16A+6 卡槽原合同价）
    assert ws.cell(5, 1).value == "ZQWL-BLT-101"
    assert ws.cell(5, 3).value == 80
    assert ws.cell(5, 4).value == pytest.approx(161.295408)
    assert ws.cell(5, 5).value == 120
    # 合计：605 块、1563.28㎡
    assert ws.cell(34, 1).value == "合计"
    assert ws.cell(34, 3).value == 605
    assert ws.cell(34, 4).value == pytest.approx(1563.28, abs=0.01)
    # 说明区：示例单价待台账确认、发运 AZ
    notes = "".join(str(ws.cell(r, 1).value) for r in range(35, 40))
    assert "示例单价待台账确认" in notes
    assert "AZ" in notes
