"""语义比对：两个词意思一样不一样（2026-09-14 用户）。

用户原话：「这个核对是需要理解语义的，比如 low-e 玻璃是镀膜玻璃的一种，
但是镀膜玻璃不一定是 low-e，并非只是文字核对」。

本文件锁住三件事：
1. **方向性**——「镀膜 → Low-E」与「Low-E → 镀膜」不是同一回事，不许都报成「对不上」；
2. **长串里的一处差异**能打中（真实的玻璃配置是一长串，差别只在其中一段）；
3. **判定不叫模型**：词表来自库里 `normalize_dict` 且**只认人确认过的**，
   pending 的词条不参与判定（铁律 1 / 2）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.check.semantics import (  # noqa: E402
    BROADER,
    DIFFER,
    IS_A,
    NARROWER,
    SAME,
    Vocabulary,
)
from bll.store import db as db_mod  # noqa: E402

_CONFIG = "8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+18Ar+12钢化夹层双中空玻璃"


@pytest.fixture
def vocab():
    return Vocabulary(synonyms={"超白": "超白玻璃", "低辐射玻璃": "Low-E"},
                      is_a={"Low-E": "镀膜玻璃", "镀膜玻璃": "玻璃"})


# ---------------------------------------------------------------- 方向性

def test_the_users_example_both_ways(vocab) -> None:
    """Low-E 是镀膜的一种，镀膜不一定是 Low-E——两个方向结论不同。"""
    verdict, why = vocab.compare("镀膜玻璃", "Low-E")
    assert verdict == BROADER
    assert why == "「镀膜玻璃」比「Low-E」笼统"

    verdict, why = vocab.compare("Low-E", "镀膜玻璃")
    assert verdict == NARROWER
    assert why == "「Low-E」比「镀膜玻璃」具体"


def test_neither_direction_is_called_a_mismatch(vocab) -> None:
    """**上下位绝不能报成「对不上」**——那正是用户说的「并非只是文字核对」。"""
    for a, b in (("镀膜玻璃", "Low-E"), ("Low-E", "镀膜玻璃")):
        assert vocab.compare(a, b)[0] != DIFFER


def test_synonyms_fold_flat(vocab) -> None:
    assert vocab.compare("低辐射玻璃", "Low-E")[0] == SAME
    assert vocab.compare("超白", "超白玻璃")[0] == SAME


def test_is_a_is_transitive(vocab) -> None:
    """Low-E ⊂ 镀膜 ⊂ 玻璃，所以 Low-E ⊂ 玻璃。"""
    assert vocab.is_a("Low-E", "玻璃")
    assert not vocab.is_a("玻璃", "Low-E")


def test_unrelated_words_are_reported_as_unknown_not_as_equal(vocab) -> None:
    """查不到关系时说「对不上」，**绝不说「一样」**（铁律 3）。"""
    verdict, why = vocab.compare("钢化", "Low-E")
    assert verdict == DIFFER and why == "「钢化」对「Low-E」"


def test_case_and_spacing_do_not_matter(vocab) -> None:
    assert vocab.compare("low-e", "LOW-E")[0] == SAME
    assert vocab.compare(" Low-E ", "Low-E")[0] == SAME


def test_a_cycle_in_the_dictionary_does_not_hang() -> None:
    """词表写成环是人写错了。**少判一条，不能死循环。**"""
    v = Vocabulary(synonyms={"甲": "乙", "乙": "甲"}, is_a={"A": "B", "B": "A"})
    assert v.compare("甲", "乙")[0] in (SAME, DIFFER)      # 不挂住就算过
    assert v.compare("A", "B")[0] in (BROADER, NARROWER, DIFFER)


# ---------------------------------------------------------------- 长串里的一处

def test_one_difference_inside_a_long_config(vocab) -> None:
    """真实配置是一长串，差别只在其中一段——整格比必然对不上，得切开看。"""
    other = _CONFIG.replace("双银Low-E", "双银镀膜玻璃")
    verdict, why = vocab.compare(_CONFIG, other)
    assert verdict == NARROWER
    assert "只差一处" in why and "Low-E" in why and "镀膜玻璃" in why


def test_two_differences_are_not_explained_away(vocab) -> None:
    """差两处就老实说对不上——逐处判容易把两个真不同的配置说成「只是更笼统」。"""
    other = _CONFIG.replace("双银Low-E", "双银镀膜玻璃").replace("18Ar", "16Ar")
    verdict, why = vocab.compare(_CONFIG, other)
    assert verdict == DIFFER and why.startswith("差 ") and "处：「" in why


def test_one_difference_the_dictionary_does_not_know(vocab) -> None:
    """只差一处但词典查不到，仍然是「对不上」，并**点名差在哪一处**。"""
    other = _CONFIG.replace("8超白", "8白玻")
    verdict, why = vocab.compare(_CONFIG, other)
    assert verdict == DIFFER
    assert why.startswith("差 2 处：") and "8白玻" in why


def test_empty_side_is_not_a_semantic_match(vocab) -> None:
    assert vocab.compare("", "Low-E")[0] == DIFFER
    assert vocab.compare("", "")[0] == SAME


# ---------------------------------------------------------------- 词表来自库

def test_vocabulary_comes_from_the_dictionary_page(tmp_path) -> None:
    """词表 = 随程序发的行业术语 + 词典页那张 `normalize_dict`（2026-12-05 起由 `bll/terms/library.vocabulary` 合）
    ——**零 DDL**，上下位只是给 dict_type 一个取值。"""
    from bll.terms.library import vocabulary

    conn = db_mod.connect(str(tmp_path / "v.db"))
    try:
        conn.executemany(
            "INSERT INTO normalize_dict(dict_type, variant, standard, status)"
            " VALUES(?,?,?,?)",
            [("product_config", "防爆玻璃", "夹丝玻璃", "confirmed"),
             (IS_A, "夹丝玻璃", "特种玻璃", "confirmed")])
        conn.commit()
        v, note = vocabulary(conn)
    finally:
        conn.close()
    assert note == ""
    assert v.compare("防爆玻璃", "夹丝玻璃")[0] == SAME
    assert v.compare("特种玻璃", "夹丝玻璃")[0] == BROADER
    assert v.compare("特种玻璃", "防爆玻璃")[0] == BROADER, "同义与上下位要能接起来"


def test_pending_entries_do_not_decide_anything(tmp_path) -> None:
    """AI 只能**提议**词条（落成 pending），人在词典页点头才算数（铁律 1 / 2）。"""
    from bll.terms.library import vocabulary

    conn = db_mod.connect(str(tmp_path / "v.db"))
    try:
        conn.execute("INSERT INTO normalize_dict(dict_type, variant, standard, status)"
                     " VALUES(?,?,?,'pending')", (IS_A, "夹丝玻璃", "特种玻璃"))
        conn.commit()
        v, _note = vocabulary(conn)
    finally:
        conn.close()
    assert v.compare("特种玻璃", "夹丝玻璃")[0] == DIFFER, "没人确认过的词条不该左右判定"


def test_no_database_still_has_the_shipped_terms() -> None:
    """连不上公司库不崩（铁律 6）：本厂的词条没有，随程序发的行业术语照用（2026-12-05，原先退回纯字面比）。"""
    from bll.terms.library import vocabulary

    v, note = vocabulary(None)
    assert note == ""
    assert v.compare("Low-E", "Low-E")[0] == SAME
    assert v.compare("镀膜玻璃", "Low-E")[0] == BROADER       # 随程序发的：Low-E 是镀膜玻璃的一种
    assert v.compare("夹胶", "夹层")[0] == SAME
    assert v.compare("特种玻璃", "夹丝玻璃")[0] == DIFFER       # 术语库里没有的照旧认不出、不猜


def test_a_broken_dictionary_table_is_said_not_swallowed(tmp_path) -> None:
    """公司库那张表读不出：随程序发的照用，**并把原因交回去**（核对的结果句要说，不能像查过本厂的词典一样）。"""
    import sqlite3

    from bll.terms.library import VOCAB_MISSED, vocabulary

    conn = sqlite3.connect(str(tmp_path / "empty.db"))     # 没有 normalize_dict 这张表
    try:
        v, note = vocabulary(conn)
    finally:
        conn.close()
    assert note.startswith(VOCAB_MISSED) and len(note) > len(VOCAB_MISSED)
    assert v.compare("夹胶", "夹层")[0] == SAME


def test_semantics_never_calls_a_model() -> None:
    """判定是确定性的。核对是拦截性的，判错一次要么放错单、要么拦对单（铁律 1）。"""
    src = (ROOT / "bll" / "check" / "semantics.py").read_text(encoding="utf-8")
    for banned in ("llm_client", "bll.ai.", "qwen", "vision", "requests", "httpx"):
        assert banned not in src, f"semantics.py 里出现了模型调用：{banned}"


# ---------------------------------------------------------------- 配置那四个旋钮

def test_the_semantics_knobs_are_actually_read() -> None:
    """`config/check_rules.yaml` 的 semantics 段**真的管用**（2026-09-17 接上）。

    在此之前那四项一处也没人读：enabled 关不掉词典、compound 关不掉切段、
    severity_narrower 是空的（broader 与 narrower 共用 generic.severity_broader）。
    **旋钮转了没反应比没有旋钮糟**——配置要现读、改完即生效（铁律 4）。
    """
    from bll.check.semantics import load_params

    # 缺省 = 接上之前的行为；narrower 没写就跟 broader 同值
    assert load_params(None) == {"enabled": True, "compound": True,
                                 "severity_broader": "warning", "severity_narrower": "warning"}
    # 老配置里只有 generic.severity_broader 时仍按它走（不推翻现场 yaml）
    assert load_params(None, fallback_severity="error")["severity_narrower"] == "error"
    got = load_params({"semantics": {"enabled": False, "compound": False,
                                     "severity_broader": "info",
                                     "severity_narrower": "error"}})
    assert got == {"enabled": False, "compound": False,
                   "severity_broader": "info", "severity_narrower": "error"}


def test_turning_the_knobs_changes_what_the_vocabulary_says() -> None:
    """三个旋钮各自的效果，逐个验一遍——**只验行为，不验措辞以外的东西**。"""
    from bll.check.semantics import DIFFER, NARROWER, SAME, Vocabulary

    vocab = Vocabulary({"超白": "超白玻璃"}, {"low-e": ["镀膜玻璃"]})
    assert vocab.compare("双银Low-E", "双银镀膜玻璃")[0] == NARROWER

    no_compound = vocab.configured({"enabled": True, "compound": False})
    assert no_compound.compare("双银Low-E", "双银镀膜玻璃")[0] == DIFFER
    assert no_compound.compare("超白", "超白玻璃")[0] == SAME, "关的是切段，不是词典"

    off = vocab.configured({"enabled": False, "compound": True})
    verdict, why = off.compare("超白", "超白玻璃")
    assert verdict == DIFFER
    assert "没查语义词典" in why, "关了词典要说在明处，不许让人以为查过了"

    # **不许就地改调用方那一份**：同一份词表可能同时给几处用
    assert vocab.compare("超白", "超白玻璃")[0] == SAME


def test_broader_and_narrower_can_have_different_severities() -> None:
    """「这边写得更具体」是替对方定死了口径，本来就该比「更笼统」重。"""
    from bll.check.generic_diff import compare_tables
    from bll.check.semantics import Vocabulary
    from bll.check.table_read import GenericRow, GenericTable

    def table(config: str) -> GenericTable:
        return GenericTable(source="t.csv", headers=["编号", "配置"],
                            rows=[GenericRow(row_no=2, cells={"编号": "A1", "配置": config})])

    cfg = {"generic": {"enabled": True, "severity": "error"},
           "semantics": {"severity_broader": "info", "severity_narrower": "warning"}}
    vocab = Vocabulary({}, {"low-e": ["镀膜玻璃"]})
    got, _how = compare_tables(table("镀膜玻璃"), table("Low-E"), cfg=cfg,
                               left_label="框 1", right_label="框 2", vocab=vocab)
    sev = {f.severity for f in got if f.rule_id == "table-value-diff"}
    assert sev == {"info"}, "左边更笼统 = broader"
    got, _how = compare_tables(table("Low-E"), table("镀膜玻璃"), cfg=cfg,
                               left_label="框 1", right_label="框 2", vocab=vocab)
    sev = {f.severity for f in got if f.rule_id == "table-value-diff"}
    assert sev == {"warning"}, "左边更具体 = narrower，两个方向不许共用一个值"
