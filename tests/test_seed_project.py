"""`tools/seed_project.py`（2026-12-13）：把一个项目文件夹写进一家厂的公司库。

缺省只列计划、一个字不写；`--apply` 写完读回来对；再跑一遍没有要写的；库里那一份改过的不动；种子说不通返回 2。
2026-12-14 起不写工作模式（用户：「中融接单」这个概念要抹除掉，接单是每家厂的固定工作回路，放文件、提需求就自动进），
写完库里一行 `chat-mode:` 都没有、那几个模式参数也不收了。临时 SQLite 库，零联网。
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
    assert "库里没有这个项目：写。" in out and "没有写" in out and "工作模式" not in out
    assert _count(dbfile, "SELECT COUNT(*) FROM form_drafts") == 0
    assert seed_project.main(["--db", str(dbfile), "--apply"]) == 0
    assert "读回来对过了" in capsys.readouterr().out
    c = db.connect(str(dbfile))
    try:
        p, _why = store.load_project(c, "zq")
        assert p is not None and p.ledger == "wl" and p.contract_amount == 14888710
    finally:
        c.close()
    assert _count(dbfile, f"SELECT COUNT(*) FROM form_drafts WHERE form_key LIKE '{work_modes.FORM_PREFIX}%'") == 0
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


def test_the_work_mode_options_are_gone(dbfile):
    for flag in ("--mode-file", "--mode-name", "--mode-groups", "--no-mode"):
        with pytest.raises(SystemExit):
            seed_project.main(["--db", str(dbfile), flag, "x"] if flag != "--no-mode" else ["--db", str(dbfile), flag])
    assert not hasattr(seed_project, "DEFAULT_MODE_FILE") and not hasattr(seed_project, "write_mode")
