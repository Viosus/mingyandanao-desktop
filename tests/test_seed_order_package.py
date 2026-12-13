"""`tools/seed_order_package.py`：把联动调价台账与订单包规则写进一家厂的公司库（2026-12-12）。

用户拍板：写进中融的真库之前先把要写的列给用户看。锁的事：

- 缺省只列计划，一个字不写；计划里逐样摆种子里是什么（原合同单价表每个规格、每一版），给人对着盖章件核；
- `--apply` 才写，写完从库里读回来、和种子对过；再跑一遍两样都「一样，不用写」；
- 库里已经有这一份台账、和种子不一样的不动（可能已经在明言AI 里加过新的版本，整份换掉就丢了），只列哪儿不一样；
- 订单包规则不一样整份换掉；
- 种子说不通（不加引号的编号、台账校验过不了）一个字不写，返回 2；
- 连公司云库时照写主机与库名，口令一个字不印；不是 mysql 的 db.yaml 拒收。

全部在 tmp_path 的 SQLite 上，零联网（公司云库那一条把 `db._open_mysql` 换成本地库）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
import yaml  # noqa: E402

from bll.parsers import wl_settle  # noqa: E402
from bll.pricing import price_adjust  # noqa: E402
from bll.store import db  # noqa: E402
from tools import seed_order_package as seed  # noqa: E402

FIXTURE = ROOT / "tests" / "fixtures" / "price_adjust_ledger.yaml"
#: 通用的一份订单包规则（不是哪一个项目的编号）
RULES = {"prefixes": ["AB", "CD"], "supplement_nos": ["205"], "break_marks": ["破损"], "sample_nos": ["009"],
         "settlement_items": [{"name": "送货单", "keys": ["送货单"], "need": "原件"}], "basis": "合同里结算那一条"}


@pytest.fixture
def files(tmp_path):
    ledger = tmp_path / "台账.yaml"
    ledger.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    rules = tmp_path / "规则.yaml"
    rules.write_text(yaml.safe_dump(RULES, allow_unicode=True), encoding="utf-8")
    target = tmp_path / "target.db"
    db.connect(str(target)).close()
    return ledger, rules, target


def _run(capsys, *argv) -> tuple:
    code = seed.main([str(a) for a in argv])
    return code, capsys.readouterr().out


def _rows(path) -> list:
    """目标库里这两样的那几行（编号, 内容）。"""
    c = db.connect(str(path))
    try:
        rows = c.execute("SELECT form_key, values_json FROM form_drafts WHERE order_id IS NULL"
                         " ORDER BY form_key").fetchall()
    finally:
        c.close()
    return [(r["form_key"], r["values_json"]) for r in rows
            if r["form_key"].startswith(price_adjust.LEDGER_HEAD) or r["form_key"] == wl_settle.RULES_KEY]


def _seed_ledger():
    return price_adjust.parse_adjust_config(yaml.safe_load(FIXTURE.read_text(encoding="utf-8")))


def test_a_dry_run_lists_the_plan_and_writes_nothing(files, capsys):
    ledger, rules, target = files
    code, out = _run(capsys, "--db", target, "--ledger-file", ledger, "--rules-file", rules)
    assert code == 0
    assert "库里现在没有调价台账。" in out and "计划：新建这一份。" in out
    assert "10L+14A+8弯弧卡槽：328 元/㎡，厚度 18 mm" in out, "原合同单价表逐个规格摆出来，给人对着盖章件核"
    assert "第 7 版：" in out and "现在：库里没有订单包规则" in out and "计划：新建。" in out
    assert out.rstrip().endswith("（只列了计划，没有写；真写加 --apply）")
    assert _rows(target) == []


def test_apply_writes_both_reads_them_back_and_a_second_run_writes_nothing(files, capsys):
    ledger, rules, target = files
    code, out = _run(capsys, "--db", target, "--ledger-file", ledger, "--rules-file", rules, "--apply")
    assert code == 0 and out.rstrip().endswith("已写进目标库：调价台账、订单包规则，读回来对过了。")
    c = db.connect(str(target))
    try:
        got, why = price_adjust.load_ledger(c, "wl")
        assert why == "" and got == _seed_ledger()
        assert wl_settle.load_rules(c) == wl_settle.parse_rules(RULES)
    finally:
        c.close()
    before = _rows(target)
    code, out = _run(capsys, "--db", target, "--ledger-file", ledger, "--rules-file", rules, "--apply")
    assert code == 0 and out.count("和库里那一份一样，不用写。") == 2
    assert out.rstrip().endswith("没有要写的。") and _rows(target) == before


def test_a_ledger_that_grew_in_the_database_is_left_alone(files, capsys):
    """库里那一份在明言AI 里加过第 8 版：种子没有这一版，整份换掉就丢了——不动，只列哪儿不一样。"""
    ledger, rules, target = files
    c = db.connect(str(target))
    try:
        price_adjust.save_ledger(c, "wl", yaml.safe_load(FIXTURE.read_text(encoding="utf-8")))
        price_adjust.add_version(c, "wl", {"confirm_date": "2026-05-06", "effective_date": "2026-05-01",
                                           "b_per_crate": 74, "formula": True})
    finally:
        c.close()
    stored = [row for row in _rows(target) if row[0].startswith(price_adjust.LEDGER_HEAD)]
    code, out = _run(capsys, "--db", target, "--ledger-file", ledger, "--rules-file", rules, "--apply")
    assert code == 0
    assert "计划：不动——库里已经有这一份，和种子不一样" in out and "库里有、种子没有的版：第 8 版" in out
    assert out.rstrip().endswith("已写进目标库：订单包规则，读回来对过了。")
    assert [row for row in _rows(target) if row[0].startswith(price_adjust.LEDGER_HEAD)] == stored


def test_rules_that_differ_are_replaced(files, capsys):
    ledger, rules, target = files
    c = db.connect(str(target))
    try:
        wl_settle.save_rules(c, {"supplement_nos": ["111"]})
    finally:
        c.close()
    code, out = _run(capsys, "--db", target, "--ledger-file", ledger, "--rules-file", rules)
    assert code == 0 and "计划：整份换掉。" in out
    code, out = _run(capsys, "--db", target, "--ledger-file", ledger, "--rules-file", rules, "--apply")
    assert code == 0
    c = db.connect(str(target))
    try:
        assert wl_settle.load_rules(c) == wl_settle.parse_rules(RULES)
    finally:
        c.close()


def test_a_seed_that_does_not_parse_writes_nothing(files, capsys):
    ledger, rules, target = files
    rules.write_text("supplement_nos: [205]\n", encoding="utf-8")         # 不加引号：读成数字，拒收
    code, out = _run(capsys, "--db", target, "--ledger-file", ledger, "--rules-file", rules, "--apply")
    assert code == 2 and out.startswith("种子说不通，一个字没写：") and _rows(target) == []
    rules.write_text(yaml.safe_dump(RULES, allow_unicode=True), encoding="utf-8")
    broken = yaml.safe_load(FIXTURE.read_text(encoding="utf-8"))
    broken["wl_adjust"]["base_a_per_ton"] = "不是数"
    ledger.write_text(yaml.safe_dump(broken, allow_unicode=True), encoding="utf-8")
    code, out = _run(capsys, "--db", target, "--ledger-file", ledger, "--rules-file", rules, "--apply")
    assert code == 2 and _rows(target) == []


def test_a_company_db_yaml_shows_where_but_never_the_password(files, capsys, monkeypatch, tmp_path):
    ledger, rules, target = files
    cfg = tmp_path / "db.yaml"
    cfg.write_text("engine: mysql\nhost: db.example.com\ndatabase: some_erpf\nuser: app\n"
                   "password: Secr3t-Pa55\n", encoding="utf-8")
    seen = {}

    def fake_open(c):
        seen.update(c)
        return db.connect(str(target))

    monkeypatch.setattr(db, "_open_mysql", fake_open)
    code, out = _run(capsys, "--db", cfg, "--ledger-file", ledger, "--rules-file", rules)
    assert code == 0 and seen["password"] == "Secr3t-Pa55"
    assert "目标库：db.example.com / some_erpf" in out and "Secr3t-Pa55" not in out
    local = tmp_path / "local.yaml"
    local.write_text("engine: sqlite\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        seed.main(["--db", str(local), "--ledger-file", str(ledger), "--rules-file", str(rules)])
    with pytest.raises(SystemExit):
        seed.main(["--db", str(tmp_path / "没有这个库.db"), "--ledger-file", str(ledger), "--rules-file", str(rules)])


def test_the_default_seeds_are_that_project_s_and_they_parse(capsys, tmp_path):
    assert seed.DEFAULT_LEDGER_KEY == "wl"
    assert seed.DEFAULT_LEDGER_FILE.parent == seed.DEFAULT_RULES_FILE.parent == seed.SEED_DIR
    if not (seed.DEFAULT_LEDGER_FILE.is_file() and seed.DEFAULT_RULES_FILE.is_file()):
        pytest.skip("这台电脑上没有那一个项目的种子")
    target = tmp_path / "t.db"
    db.connect(str(target)).close()
    code, out = _run(capsys, "--db", target)
    assert code == 0 and "计划：新建这一份。" in out and "计划：新建。" in out and _rows(target) == []
