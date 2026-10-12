# -*- coding: utf-8 -*-
"""手写待办的文件存储（bll/todos/local_store.py，2026-09-27 S5 #5）：
加 / 读 / 勾 / 删、原子写、坏文件按空清单算并另存 .bak、隔离夹具让真数据盘一个字节不动。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.todos import local_store  # noqa: E402
from bll.todos.model import KIND_MANUAL, TodoItem  # noqa: E402


def _file() -> Path:
    return local_store.path()


def test_add_load_set_done_remove_round_trip() -> None:
    assert local_store.load() == [] and local_store.last_note() == ""      # 文件不在 = 空清单
    a = local_store.add("给冠鲁回电")
    b = local_store.add("  报价单发米兰之窗  ")
    assert a.kind == KIND_MANUAL and a.key.startswith("manual:") and len(a.key) == len("manual:") + 32
    assert a.key != b.key and b.title == "报价单发米兰之窗"          # 首尾空白剥掉、内容不动
    assert a.created_at and len(a.created_at) == 19                  # bll.clock.now_str 的样子
    assert local_store.last_note() == ""
    assert [t.title for t in local_store.load()] == ["给冠鲁回电", "报价单发米兰之窗"]

    assert local_store.set_done(a.key, True) is True
    assert [t.done for t in local_store.load()] == [True, False]
    assert local_store.set_done("manual:没有这一条", True) is False
    assert local_store.remove(a.key) is True
    assert [t.key for t in local_store.load()] == [b.key]
    assert local_store.remove(a.key) is False                        # 已经不在了
    data = json.loads(_file().read_text(encoding="utf-8"))
    assert data["version"] == 2 and data["items"][0]["title"] == "报价单发米兰之窗"   # 2026-10-12 加了提醒时间


def test_empty_title_is_refused_in_chinese_and_writes_nothing() -> None:
    for bad in ("", "   ", "\n\t", None):
        with pytest.raises(ValueError) as ei:
            local_store.add(bad)
        assert ei.value.args[0] == local_store.EMPTY_TITLE_MSG
        assert "ValueError" not in ei.value.args[0]
    assert not _file().exists()


def test_write_is_atomic_and_leaves_no_temp_file(monkeypatch) -> None:
    """先写 .tmp 再 os.replace：写完目录里只有正式文件；replace 失败时正式文件一个字节不变。"""
    local_store.add("第一条")
    before = _file().read_bytes()
    assert sorted(p.name for p in _file().parent.iterdir()) == [local_store.FILE_NAME]

    def boom(src, dst):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "replace", boom)
    item = local_store.add("第二条")
    assert item.title == "第二条"                                     # 条目照样返回
    note = local_store.last_note()
    assert "没存进" in note and "重启后会丢" in note and "磁盘满了" in note
    assert "OSError" not in note
    assert _file().read_bytes() == before                             # 正式文件没动
    assert sorted(p.name for p in _file().parent.iterdir()) == [local_store.FILE_NAME]  # .tmp 收掉了


def test_corrupt_file_is_treated_as_empty_and_kept_as_bak() -> None:
    _file().write_text("{这不是 JSON", encoding="utf-8")
    assert local_store.load() == []
    note = local_store.last_note()
    assert "读不出来" in note and "todos.json.bak" in note and "按空清单算" in note
    baks = list(_file().parent.glob("*.bak"))
    assert len(baks) == 1 and baks[0].read_text(encoding="utf-8") == "{这不是 JSON"   # 一个字不丢
    assert not _file().exists()                                       # 坏文件挪走了
    assert local_store.load() == [] and local_store.last_note() == ""  # 第二次读不再报
    local_store.add("新的一条")                                        # 之后照常能写
    assert [t.title for t in local_store.load()] == ["新的一条"]


@pytest.mark.parametrize("raw", [
    json.dumps({"version": 1, "items": [{"key": "manual:a", "title": "记事本按 ANSI 另存"}]},
               ensure_ascii=False).encode("gbk"),
    "{\"items\": []}".encode("utf-16"),                                  # 记事本「另存为 Unicode」
    b"\xff\xfe\x00\x81\x9f garbage",                                    # 盘上坏了几个字节
], ids=["gbk", "utf16", "garbage"])
def test_a_file_that_is_not_utf8_is_quarantined_not_raised(raw) -> None:
    """0.9.0 放行审：解码错不是 OSError，原先一路抛出去——坏文件不挪、之后每次加待办都失败。"""
    _file().write_bytes(raw)
    assert local_store.load() == []
    note = local_store.last_note()
    assert "不是 UTF-8" in note and "todos.json.bak" in note and "按空清单算" in note
    baks = list(_file().parent.glob("*.bak"))
    assert len(baks) == 1 and baks[0].read_bytes() == raw            # 原样留着，一个字节不丢
    assert not _file().exists()
    item = local_store.add("之后照常能加")                               # 不再永远失败
    assert [t.key for t in local_store.load()] == [item.key]


def test_wrong_shape_is_also_quarantined_and_a_second_bak_gets_a_stamp() -> None:
    _file().write_text('["顶层是列表"]', encoding="utf-8")
    assert local_store.load() == [] and "形状不对" in local_store.last_note()
    _file().write_text('{"items": "不是列表"}', encoding="utf-8")
    assert local_store.load() == []
    baks = sorted(p.name for p in _file().parent.glob("*.bak"))
    assert len(baks) == 2 and "todos.json.bak" in baks                # 第二份带时间戳另起名，不盖掉第一份


def test_unreadable_entries_are_skipped_and_counted() -> None:
    _file().write_text(json.dumps({"version": 1, "items": [
        {"key": "manual:ok", "title": "好的", "done": "yes"},        # done 不是布尔：当没勾
        "不是一条", {"title": "没有 key"}, {"key": "", "title": "空 key"}, None,
    ]}), encoding="utf-8")
    items = local_store.load()
    assert [(t.key, t.title, t.done) for t in items] == [("manual:ok", "好的", False)]
    assert "4 条认不出" in local_store.last_note()


def test_add_on_a_corrupt_file_keeps_both_notes() -> None:
    _file().write_text("坏", encoding="utf-8")
    item = local_store.add("加进去")
    assert "读不出来" in local_store.last_note()
    assert [t.key for t in local_store.load()] == [item.key]


def test_missing_data_dir_is_not_created(monkeypatch, tmp_path) -> None:
    """数据盘目录不在（换机换盘那条事故）：不替它 mkdir，说清楚存不进去。"""
    gone = tmp_path / "不存在的数据盘" / "todos.json"
    monkeypatch.setattr(local_store, "path", lambda: gone)
    item = local_store.add("一条")
    assert item.title == "一条"
    assert "数据盘目录不存在" in local_store.last_note()
    assert not gone.parent.exists()


def test_save_writes_the_whole_list() -> None:
    items = [TodoItem(kind=KIND_MANUAL, key="manual:a", title="甲", created_at="2026-09-27 10:00:00"),
             TodoItem(kind=KIND_MANUAL, key="manual:b", title="乙", done=True)]
    assert local_store.save(items) is True
    assert [(t.key, t.done) for t in local_store.load()] == [("manual:a", False), ("manual:b", True)]


def test_the_isolation_fixture_keeps_the_real_data_root_untouched() -> None:
    """conftest 的 autouse 夹具把 `path()` 指到临时目录：写多少条，真数据盘上都不会多出 todos.json。"""
    from bll.config import data_root

    real = data_root() / local_store.FILE_NAME
    assert _file() != real and data_root() not in _file().parents
    local_store.add("只写临时目录")
    assert _file().exists()
    # 只看不写：真数据盘上这份文件若本来就有，也不能是这次用例写的（内容里不该有上面那句）
    if real.exists():
        assert "只写临时目录" not in real.read_text(encoding="utf-8")


def test_a_bad_file_that_could_not_be_moved_is_never_overwritten(monkeypatch) -> None:
    """0.9.0 放行审（复核那一轮）：挪 .bak 失败时原先照写，一加待办就把读不出来的旧文件整份盖没，
    提示却还说「它还留在…」。现在挪不走就不许写它并说清为什么；人把它挪走之后照常能记。"""
    raw = json.dumps({"items": [{"key": "manual:old", "title": "另存成 ANSI 的旧待办"}]},
                     ensure_ascii=False).encode("gbk")
    _file().write_bytes(raw)
    real_replace = os.replace

    def no_bak(src, dst):
        if str(dst).endswith(".bak"):
            raise PermissionError("被杀毒软件占着")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", no_bak)
    assert local_store.load() == [] and "还留在" in local_store.last_note()
    local_store.add("新记的")
    assert _file().read_bytes() == raw                                 # 一个字节没被盖掉
    # 2026-09-28 铁律 12：只说没写进去、为什么、后果，不接「把那个文件挪走或删掉…」那条下一步
    assert "没写进去" in local_store.last_note() and "读不出来又没能另存" in local_store.last_note()
    assert "挪走或删掉" not in local_store.last_note()

    _file().unlink()                                                  # 人照提示把它挪走了
    item = local_store.add("挪走之后")
    assert [t.key for t in local_store.load()] == [item.key] and local_store.last_note() == ""
