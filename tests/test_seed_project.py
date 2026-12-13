"""`tools/seed_project.py`（2026-12-13）：把一个项目文件夹与接单工作模式写进一家厂的公司库。

缺省只列计划、一个字不写；`--apply` 写完读回来对；再跑一遍没有要写的；库里那一份改过的不动；种子说不通返回 2；
中融那份正本的指令在工作模式的字数上限里、工具组都认得。临时 SQLite 库，零联网。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import work_modes  # noqa: E402
from bll.projects import store  # noqa: E402
from bll.store import db  # noqa: E402
from tools import seed_project  # noqa: E402


@pytest.fixture
def dbfile(tmp_path):
    p = tmp_path / "zr.db"
    db.connect(str(p)).close()
    return p


def _count(dbfile, sql):
    c = db.connect(str(dbfile))
    try:
        return c.execute(sql).fetchone()[0]
    finally:
        c.close()


def test_plan_only_writes_nothing_and_apply_reads_back(dbfile, capsys):
    assert seed_project.main(["--db", str(dbfile)]) == 0
    out = capsys.readouterr().out
    assert "库里没有这个项目：写。" in out and "公司共享里没有这个名字：写。" in out and "没有写" in out
    assert _count(dbfile, "SELECT COUNT(*) FROM form_drafts") == 0
    assert seed_project.main(["--db", str(dbfile), "--apply"]) == 0
    assert "读回来对过了" in capsys.readouterr().out
    c = db.connect(str(dbfile))
    try:
        p, _why = store.load_project(c, "zq")
        assert p is not None and p.ledger == "wl" and p.contract_amount == 14888710
        modes, _ = work_modes.load_custom(c, "")
        [m] = [m for m in modes if m.name == "中融接单"]
        assert not m.owner and "project" in m.groups and "project_overview" in m.instructions
    finally:
        c.close()
    assert seed_project.main(["--db", str(dbfile), "--apply"]) == 0
    assert "没有要写的" in capsys.readouterr().out


def test_an_edited_project_is_left_alone(dbfile, capsys):
    seed_project.main(["--db", str(dbfile), "--apply"])
    c = db.connect(str(dbfile))
    raw = store.project_row(c, "zq")
    import json

    data = json.loads(raw["values_json"])
    data["contract_amount"] = 1
    store.save_project(c, "zq", data, title="正奇未来城", old=raw["values_json"])
    c.close()
    capsys.readouterr()
    assert seed_project.main(["--db", str(dbfile), "--apply"]) == 0
    assert "不一样（可能已经在明言AI 里改过）：不动" in capsys.readouterr().out
    assert _count(dbfile, "SELECT COUNT(*) FROM form_drafts WHERE form_key LIKE 'project:%'") == 1


def test_a_seed_that_does_not_parse_writes_nothing(dbfile, tmp_path, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text("key: zq\ntitle: x\nproject: {extras: [{name: a, price: 1, qty: 乱写}]}\n", encoding="utf-8")
    assert seed_project.main(["--db", str(dbfile), "--project-file", str(bad), "--apply"]) == 2
    assert _count(dbfile, "SELECT COUNT(*) FROM form_drafts") == 0
    assert seed_project.main(["--db", str(dbfile), "--mode-groups", "project,乱写", "--apply"]) == 2


def test_the_instructions_fit_the_work_mode_limits():
    text = seed_project.mode_text(seed_project.DEFAULT_MODE_FILE)
    conf = work_modes.settings()
    assert 0 < len(text) <= conf["instructions_max"] and not text.startswith("#")
    for name in ("project_overview", "project_batch_detail", "project_batch_set", "project_statement",
                 "project_price_impact", "price_adjust_add_version", "wl_settlement_check"):
        assert name in text, name
