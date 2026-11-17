# -*- coding: utf-8 -*-
"""沙箱真跑带不带得上公司规则：`tools/measure_doc_fill._sandbox` 把规则快照放到沙箱里真正读的那一处。

由来（2026-11-16）：2026-11-15 起快照按库分开存（`<data_root>/knowledge/by_db/<库的短名>/pages.json`，
`bll.knowledge.snapshot.shared_dir`），沙箱还往老地方 `knowledge/pages.json` 复制——不报错，只是沙箱里一条公司规则
都带不上，比对组与评测基准量出来的就是「没有规则时」的样子。测试那把 key 恢复之后头一回真跑之前查出来的。

不打网：模型配置是 mock；`_sandbox` 换掉的几样全局先用 monkeypatch 占住，收尾原样放回。
"""

from __future__ import annotations

import importlib.util
import json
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
