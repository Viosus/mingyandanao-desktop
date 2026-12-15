"""`tests/every_row.py`：整张表合成一条用例逐行跑（2026-12-14 用例瘦身）。

钉住的几样：没过的每一行都列出来、不在第一处就停；每一行新的 tmp_path 子目录与新的 monkeypatch；
全部跳过才算跳过；叠几层是笛卡尔积；pytest 看到的参数里没有表里的名字（不会去找同名夹具）。
"""

from __future__ import annotations

import inspect
import types

import pytest

from tests.every_row import every_row


def test_every_failing_row_is_listed_not_just_the_first():
    seen = []

    @every_row("n", [1, 2, 3, 4], ids=["一", "二", "三", "四"])
    def check(n):
        seen.append(n)
        assert n % 2 == 1, f"{n} 是双数"

    with pytest.raises(AssertionError) as caught:
        check()
    said = str(caught.value)
    assert seen == [1, 2, 3, 4]
    assert said.startswith("2 / 4 行没过")
    assert "[二]" in said and "[四]" in said and "[一]" not in said
    assert isinstance(caught.value.__cause__, AssertionError)          # 第一处的堆栈接在后面


def test_each_row_gets_its_own_tmp_path_and_monkeypatch(tmp_path):
    target = types.SimpleNamespace(value="原样")
    dirs = []

    @every_row("word", ["甲", "乙"])
    def check(word, tmp_path, monkeypatch):
        assert target.value == "原样"                                  # 上一行换的已经撤了
        assert list(tmp_path.iterdir()) == []                           # 上一行写的文件不在这儿
        monkeypatch.setattr(target, "value", word)
        (tmp_path / "f.txt").write_text(word, encoding="utf-8")
        dirs.append(tmp_path)

    check(tmp_path=tmp_path, monkeypatch=None)
    assert target.value == "原样"
    assert len(set(dirs)) == 2 and all(d.parent == tmp_path for d in dirs)


def test_stacked_tables_are_a_product_and_hidden_from_pytest():
    got = []

    @every_row("a", [1, 2])
    @every_row("b, c", [(3, 4), pytest.param(5, 6, id="五六")])
    def check(a, b, c, capsys):
        got.append((a, b, c))

    assert list(inspect.signature(check).parameters) == ["capsys"]
    check(capsys=None)
    assert sorted(got) == [(1, 3, 4), (1, 5, 6), (2, 3, 4), (2, 5, 6)]


def test_only_all_rows_skipped_is_a_skip():
    @every_row("n", [1, 2])
    def some(n):
        if n == 1:
            pytest.skip("这一行没样本")

    some()                                                              # 一行跳过、一行过 = 过

    @every_row("n", [1, 2])
    def every(n):
        pytest.skip("没样本")

    with pytest.raises(pytest.skip.Exception):
        every()


def test_pytest_fail_in_a_row_is_a_failed_row_and_ids_can_be_a_function():
    @every_row("n", [10, 20], ids=lambda v: f"第{v}")
    def check(n):
        if n == 20:
            pytest.fail("不对")

    with pytest.raises(AssertionError) as caught:
        check()
    assert "[第20]" in str(caught.value) and "1 / 2 行没过" in str(caught.value)


def test_a_param_with_marks_is_refused():
    @every_row("n", [pytest.param(1, marks=pytest.mark.skip)])
    def check(n):
        pass

    with pytest.raises(TypeError):
        check()


@every_row("word", ["甲", "乙"])
def test_pytest_hands_the_fixtures_to_a_table(word, tmp_path, monkeypatch):
    assert tmp_path.name.startswith("row") and list(tmp_path.iterdir()) == []
    monkeypatch.setenv("EVERY_ROW_PROBE", word)
