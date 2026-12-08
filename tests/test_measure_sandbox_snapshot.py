# -*- coding: utf-8 -*-
"""沙箱真跑带不带得上公司规则：`tools/measure_doc_fill._sandbox` 把规则快照放到沙箱里真正读的那一处。

由来（2026-11-16）：2026-11-15 起快照按库分开存（`<data_root>/knowledge/by_db/<库的短名>/pages.json`，
`bll.knowledge.snapshot.shared_dir`），沙箱还往老地方 `knowledge/pages.json` 复制——不报错，只是沙箱里一条公司规则
都带不上，比对组与评测基准量出来的就是「没有规则时」的样子。测试那把 key 恢复之后头一回真跑之前查出来的。

2026-11-17 用户：「所有的测试以锦绣前程这边的结果为准」——沙箱里的本厂资料与规则快照一律是测试那一家的
（`mdf.TEST_COMPANY`）：数据盘正配着它用数据盘上的并刷新留底，配着别家用留底，留底也没有就停（`_test_materials`）。
由来是 11-16 晚开发机登录到了测试版，数据盘上的 company.yaml 与规则快照换了家，比对组当场多出一批假差异。

不打网：模型配置是 mock；`_sandbox` 换掉的几样全局先用 monkeypatch 占住，收尾原样放回。
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bll.ai.llm_client as client  # noqa: E402
import bll.config as cfg_mod  # noqa: E402
from bll.knowledge import snapshot, sources  # noqa: E402
from bll.store import db  # noqa: E402
from tools import measure_doc_fill as mdf  # noqa: E402

RULE = {"id": "rule:999", "owner": "", "slug": "sandbox-probe", "title": "沙箱探针规则", "body": "正文",
        "kind": "rule", "feature": "format", "stage": "all", "layout": "any", "level": "should",
        "status": "confirmed", "source": "db", "updated_by": "", "updated_at": "", "match_terms": []}


@pytest.fixture
def real_disk(tmp_path, monkeypatch):
    """一块假的「真数据盘」：测试那把 key（mock）+ 一份快照；`_sandbox` 会换掉的全局先占住。"""
    disk = tmp_path / "disk"
    (disk / "config").mkdir(parents=True)
    yaml.safe_dump({"mock": True, "text": {"model": "qwen3.8-max"}},
                   open(disk / "config" / mdf.TEST_LLM_NAME, "w", encoding="utf-8"), allow_unicode=True)
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: disk)
    monkeypatch.setattr(cfg_mod, "user_config_dir", lambda: disk / "config")
    monkeypatch.setattr(db, "default_db_path", lambda: disk / "erpf.db")
    monkeypatch.setattr(db, "load_db_config", lambda: {"engine": "sqlite"})
    monkeypatch.setattr(client, "load_llm_config", client.load_llm_config)
    monkeypatch.setattr(mdf, "TAPE", None)
    monkeypatch.setattr(mdf, "MATERIALS", "")
    # 这块盘缺省「正登录着测试那一家」（老用例量的是数据盘上那一份怎么进沙箱）；留底指到临时目录，绝不碰仓库里真的那一份
    monkeypatch.setattr(cfg_mod, "logged_in_company", lambda: mdf.TEST_COMPANY)
    monkeypatch.setattr(mdf, "TEST_PROFILE_DIR", tmp_path / "pin")
    for mod, attr in (("bll.formats.contract_draft", "AUTO"), ("bll.onboarding.seen", "AUTO"),
                      ("bll.company", "FETCH_ENABLED"), ("bll.knowledge.profile", "AUTO"),
                      ("bll.knowledge.vectors", "AUTO_FILL"), ("bll.knowledge.vectors", "BACKGROUND")):
        m = __import__(mod, fromlist=["x"])
        if hasattr(m, attr):
            monkeypatch.setattr(m, attr, getattr(m, attr))
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    # conftest 每条用例把 snapshot.path 钉在一个固定的临时文件上；这里要量的正是「按库算出来的那一处」，
    # 所以换回真的那一个函数（另装一份模块取它，不自己抄一份判据）
    spec = importlib.util.find_spec("bll.knowledge.snapshot")
    fresh = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fresh)
    monkeypatch.setattr(snapshot, "path", fresh.path)
    yield disk
    if mdf.TAPE is not None:
        client.remove_usage_listener(mdf.TAPE)


def _write_snap(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"taken_at": "2026-11-08 18:42:04", "pages": [RULE]}, ensure_ascii=False),
                    encoding="utf-8")


def _sandbox_sees_the_rule() -> bool:
    pages, _status = sources.load_pages(owner="")
    return any(p.title == RULE["title"] for p in pages)


def test_a_legacy_snapshot_reaches_where_the_sandbox_reads(real_disk):
    _write_snap(real_disk / "knowledge" / snapshot.FILE_NAME)       # 只有 11-15 之前那份
    sb = mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001
    assert mdf.sandbox_snapshot_path().is_relative_to(sb)
    assert mdf.sandbox_snapshot_path().is_file()
    assert _sandbox_sees_the_rule()


def test_the_per_database_snapshot_wins_over_the_legacy_one(real_disk):
    _write_snap(snapshot.path())                                     # 真数据盘上按库分开存的那一份
    legacy = real_disk / "knowledge" / snapshot.FILE_NAME
    legacy.write_text(json.dumps({"pages": []}), encoding="utf-8")   # 老的那份是空的
    mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001
    assert _sandbox_sees_the_rule()


def test_no_snapshot_at_all_is_said_out_loud(real_disk, capsys):
    mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001
    assert "一条公司规则都没有" in capsys.readouterr().out
    assert not _sandbox_sees_the_rule()


# ---------------------------------------------------------------- 一律按测试那一家的算（2026-11-17）

def _write_company(path: Path, server_id: str, name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    yaml.safe_dump({"server_id": server_id, "name": name}, open(path, "w", encoding="utf-8"), allow_unicode=True)


def _sandbox_company(sb: Path) -> dict:
    p = sb / "config" / "company.yaml"
    return yaml.safe_load(open(p, encoding="utf-8")) if p.is_file() else {}


def test_logged_into_another_company_the_sandbox_still_gets_the_test_company(real_disk, monkeypatch, capsys):
    """数据盘上是别家的本厂资料与规则快照：沙箱里用的是留底那一份，别家的一个字不进来。"""
    monkeypatch.setattr(cfg_mod, "logged_in_company", lambda: "other")
    _write_company(real_disk / "config" / "company.yaml", "other", "别家")
    other = dict(RULE, title="别家的规则")
    snapshot.path().parent.mkdir(parents=True, exist_ok=True)
    snapshot.path().write_text(json.dumps({"pages": [other]}, ensure_ascii=False), encoding="utf-8")
    _write_company(mdf.TEST_PROFILE_DIR / "company.yaml", mdf.TEST_COMPANY, "测试那一家")
    _write_snap(mdf.TEST_PROFILE_DIR / snapshot.FILE_NAME)

    sb = mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001

    assert _sandbox_company(sb) == {"server_id": mdf.TEST_COMPANY, "name": "测试那一家"}
    assert _sandbox_sees_the_rule()
    pages, _status = sources.load_pages(owner="")
    assert not any(p.title == "别家的规则" for p in pages)
    assert mdf.MATERIALS == mdf.TEST_COMPANY
    said = capsys.readouterr().out
    assert "other" in said and "留底" in said and "2026-11-08 18:42:04" in said     # 说了现在配的是哪家、快照哪天刷的


@pytest.mark.parametrize("now", ["other", ""])
def test_without_the_kept_copy_it_stops_instead_of_borrowing_another_company(real_disk, monkeypatch, now):
    """配着别家（或单机）、留底又没有：停下说清放哪儿，不悄悄拿数据盘上那一家的顶上。"""
    monkeypatch.setattr(cfg_mod, "logged_in_company", lambda: now)
    _write_company(real_disk / "config" / "company.yaml", "other", "别家")
    _write_company(mdf.TEST_PROFILE_DIR / "company.yaml", mdf.TEST_COMPANY, "测试那一家")   # 只有一样，还缺规则快照
    with pytest.raises(SystemExit) as stop:
        mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001
    said = str(stop.value)
    assert str(mdf.TEST_PROFILE_DIR) in said and "--any-company" in said
    lacking = said.split("又没有")[1].split("；")[0]
    assert snapshot.FILE_NAME in lacking and "company.yaml" not in lacking          # 缺的点名，有的那一样不点名


def test_a_kept_copy_that_belongs_to_someone_else_is_refused(real_disk, monkeypatch):
    monkeypatch.setattr(cfg_mod, "logged_in_company", lambda: "other")
    _write_company(mdf.TEST_PROFILE_DIR / "company.yaml", "other", "放错了的")
    _write_snap(mdf.TEST_PROFILE_DIR / snapshot.FILE_NAME)
    with pytest.raises(SystemExit) as stop:
        mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001
    assert "other" in str(stop.value) and mdf.TEST_COMPANY in str(stop.value)


def test_on_the_test_company_the_live_copies_are_used_and_the_kept_copy_refreshed(real_disk):
    """数据盘正配着测试那一家：用数据盘上的；留底跟着刷新（原先留的是旧的），内容没变不重写。"""
    live_company = real_disk / "config" / "company.yaml"
    _write_company(live_company, mdf.TEST_COMPANY, "数据盘上新的")
    live_snap = snapshot.path()
    _write_snap(live_snap)
    _write_company(mdf.TEST_PROFILE_DIR / "company.yaml", mdf.TEST_COMPANY, "留底里旧的")
    _older_than(mdf.TEST_PROFILE_DIR / "company.yaml", live_company)   # 留底真是旧的（本厂资料按改动时间比新旧）

    sb = mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001

    assert _sandbox_company(sb)["name"] == "数据盘上新的"
    assert _sandbox_sees_the_rule()
    pin = mdf.TEST_PROFILE_DIR / "company.yaml"
    assert pin.read_bytes() == live_company.read_bytes()
    assert (mdf.TEST_PROFILE_DIR / snapshot.FILE_NAME).read_bytes() == live_snap.read_bytes()
    assert not list(mdf.TEST_PROFILE_DIR.glob("*.part"))
    stamp = pin.stat().st_mtime_ns
    mdf._keep_pin(live_company, "company.yaml")  # noqa: SLF001 - 内容没变
    assert pin.stat().st_mtime_ns == stamp


def _older_than(path: Path, other: Path, seconds: int = 86400) -> None:
    t = other.stat().st_mtime - seconds
    os.utime(path, (t, t))


def _write_stamped_snap(path: Path, taken_at: str, pages: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"taken_at": taken_at, "pages": pages}, ensure_ascii=False), encoding="utf-8")


def test_an_older_disk_snapshot_does_not_overwrite_a_newer_kept_copy(real_disk, capsys):
    """2026-12-08：仓库指着的那块数据盘登录过期了，快照停在 11-25；留底刚从线上库刷过、新。原先只比内容不比新旧，
    每一轮沙箱真跑都拿 11-25 那份把留底盖回去。现在用留底、不盖它——比的是 `taken_at`，不是文件改动时间
    （这里故意后写数据盘那一份，改动时间说它新）。"""
    pin = mdf.TEST_PROFILE_DIR / snapshot.FILE_NAME
    _write_stamped_snap(pin, "2026-12-08 22:30:00", [RULE])
    _write_stamped_snap(snapshot.path(), "2026-11-25 08:26:42", [])
    before = pin.read_bytes()

    mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001

    assert _sandbox_sees_the_rule()
    assert pin.read_bytes() == before
    assert "这一轮用留底" in capsys.readouterr().out


def test_a_newer_disk_snapshot_still_refreshes_the_kept_copy(real_disk):
    """反过来：数据盘上那一份是后刷的（`taken_at` 晚），照旧用它、留底刷成它（这里故意后写留底，改动时间说留底新）。"""
    live = snapshot.path()
    _write_stamped_snap(live, "2026-12-09 09:00:00", [RULE])
    pin = mdf.TEST_PROFILE_DIR / snapshot.FILE_NAME
    _write_stamped_snap(pin, "2026-11-25 08:26:42", [])

    mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001

    assert _sandbox_sees_the_rule()
    assert pin.read_bytes() == live.read_bytes()


def test_an_older_disk_company_file_does_not_overwrite_a_newer_kept_copy(real_disk):
    """本厂资料没有 `taken_at`，按文件改动时间比：留底的新就用留底、不盖它。"""
    live = real_disk / "config" / "company.yaml"
    _write_company(live, mdf.TEST_COMPANY, "数据盘上旧的")
    pin = mdf.TEST_PROFILE_DIR / "company.yaml"
    _write_company(pin, mdf.TEST_COMPANY, "留底里新的")
    _older_than(live, pin)

    sb = mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001

    assert _sandbox_company(sb)["name"] == "留底里新的"
    assert yaml.safe_load(open(pin, encoding="utf-8"))["name"] == "留底里新的"


def test_a_newer_kept_company_file_of_another_company_is_still_replaced(real_disk):
    """留底的本厂资料写着别家（放错了）：再新也不用它，照旧拿数据盘上测试那一家的盖掉。"""
    live = real_disk / "config" / "company.yaml"
    _write_company(live, mdf.TEST_COMPANY, "数据盘上的")
    pin = mdf.TEST_PROFILE_DIR / "company.yaml"
    _write_company(pin, "other", "放错了的")
    _older_than(live, pin)

    sb = mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001

    assert _sandbox_company(sb)["name"] == "数据盘上的"
    assert pin.read_bytes() == live.read_bytes()


def test_on_the_test_company_a_foreign_company_file_on_disk_is_not_used(real_disk):
    """登录着测试那一家、数据盘上那份本厂资料却写着别家（换公司之后没取回来）：不用它，用留底。"""
    _write_company(real_disk / "config" / "company.yaml", "other", "别家")
    _write_company(mdf.TEST_PROFILE_DIR / "company.yaml", mdf.TEST_COMPANY, "留底")
    sb = mdf._sandbox(source_first=False, twice_on=False)  # noqa: SLF001
    assert _sandbox_company(sb)["name"] == "留底"


def test_any_company_takes_whatever_the_disk_has_and_says_so(real_disk, monkeypatch, capsys):
    monkeypatch.setattr(cfg_mod, "logged_in_company", lambda: "other")
    _write_company(real_disk / "config" / "company.yaml", "other", "别家")
    _write_snap(snapshot.path())
    sb = mdf._sandbox(source_first=False, twice_on=False, any_company=True)  # noqa: SLF001
    assert _sandbox_company(sb)["name"] == "别家"
    assert _sandbox_sees_the_rule()
    assert mdf.MATERIALS == "other"
    assert "评测闸门不认" in capsys.readouterr().out


def test_the_gate_and_the_measuring_tool_name_the_same_company():
    from tools import eval_gate

    assert eval_gate.TEST_COMPANY == mdf.TEST_COMPANY
