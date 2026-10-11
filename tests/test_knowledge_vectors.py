"""参考资料的向量检索与切段（2026-10-10）。

用户原话：「找一个中文的通用 embedding 模块去做，chunking 的话我预想的是 1000 token 左右的默认大小，现在看下来有点超了。
国标用条款切问题不大，但是以后有很多零碎的文档一个文档就写一个主题，可能语义去切会更好，要做好准备。」

锁的几件事：
① 段的大小按估算 token（汉字一字一个，故意估多）、超了按句切、下一截重复上一句；
② `llm_client.embed`：mock 回确定的假向量、真调时按 10 条一批、非 200 说人话；
③ 向量只存本机、按键存、同一段字不重算、模型断了算过的留着；
④ 字面 + 语义两路融合：字面找不到的靠语义找得到（`how` 写清）、没向量 / 关着就退回字面并说原因、同一份输入两次同一个顺序；
⑤ 对话自动带那条路用更严的门槛；
⑥ 按意思并段：相邻同主题的段并成一组、写回成 `### ` 标题行、检索照切；`import.strategy` 缺省 auto 不动正文；
⑦ 老模板里 `enabled: false + enable_over_pages` 那一段当没设过；
⑧ 启动时的 `warm` 把缺的向量补上。
零联网（conftest 把模型钉成 mock）；语义那一半用例自己换 `vectors.embed_texts`。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.knowledge import chunking, doc_import, retrieve, vectors  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402

_STD_LINES = [
    "GB/T 99999-2025 夹层玻璃；2025-12-02 发布，2026-07-01 实施。",
    "### 6 技术要求 > 6.3 露点", "露点温度应低于-40 ℃。",
    "### 6 技术要求 > 6.6 惰性气体初始含量", "充气中空玻璃的惰性气体初始含量应不小于85%。",
    "### 7 试验方法 > 7.5 落球冲击剥离性能", "钢球从规定高度自由落下冲击试样中心，试样不应被击穿且碎片不剥离。",
]


def _page(body: str, *, title="GB/T 99999-2025 夹层玻璃", pid="db:1", kind="reference") -> Page:
    p = Page(slug="gb-t-99999", title=title, body=body, kind=kind, status="confirmed",
             doc_kind=doc_import.REFERENCE_DOC_KIND)
    p.id = pid
    return p


def _std() -> Page:
    return _page("\n".join(_STD_LINES))


#: 开着向量、门槛按缺省的一份配置（用例不读数据盘上的 knowledge.yaml）
_CFG = {"embedding": {"enabled": True, "model": "fake-embed", "dimensions": 4,
                      "min_similarity": 0.45, "auto_min_similarity": 0.6}}
_OFF = {"embedding": {"enabled": False, "model": "fake-embed", "dimensions": 4}}


def _fake_embed(monkeypatch, table: dict[str, list[float]]):
    """按关键词给向量：段里 / 问题里出现 table 的键就用那个向量；都不出现给一个与谁都不像的向量。"""
    calls: list[list[str]] = []

    def embed(texts, *, cfg=None):
        calls.append(list(texts))
        out = []
        for t in texts:
            vec = next((v for k, v in table.items() if k in t), [0.0, 0.0, 0.0, 1.0])
            out.append(list(vec))
        return out

    monkeypatch.setattr(vectors, "embed_texts", embed)
    return calls


# ---------------------------------------------------------------- ① 切段

def test_tokens_are_estimated_on_the_high_side() -> None:
    assert chunking.approx_tokens("中空玻璃") == 4, "汉字一字一个"
    assert chunking.approx_tokens("GB/T 11944-2025") == 1 + 1 + 1 + 2 + 1 + 1, "英文数字四个字符一个、标点一个"
    assert chunking.approx_tokens("") == 0


def test_a_long_clause_is_cut_at_sentence_ends_and_overlaps_one_sentence() -> None:
    sents = [f"第{i}句写着这一条的要求，字数够长才能把一段撑过上限去{i}。" for i in range(40)]
    pieces = chunking.resplit("".join(sents), max_tokens=200)
    assert len(pieces) >= 4
    for p in pieces:
        assert chunking.approx_tokens(p) <= 200 + 40, "每一截都在上限附近（重叠的那一句算在内）"
        assert p.endswith("。"), "在句末切，不把一句话切成两半"
    for a, b in zip(pieces, pieces[1:]):
        last = chunking.sentences(a)[-1]
        assert b.startswith(last), "下一截开头重复上一截的最后一句"
    assert chunking.resplit("短短一句。", max_tokens=200) == ["短短一句。"]


def test_default_chunk_is_about_a_thousand_tokens_and_keeps_its_heading() -> None:
    body = "### 6 技术要求 > 6.1 尺寸\n" + "这一条很长。" * 800 + "\n### 6 技术要求 > 6.3 露点\n露点温度应低于-40 ℃。"
    chunks = retrieve.chunks_of(_page(body))
    assert chunking.DEFAULT_MAX_TOKENS == 1000 and retrieve.chunk_tokens({}) == 1000
    long_parts = [c for c in chunks if c.heading.endswith("尺寸")]
    assert len(long_parts) >= 5 and all(chunking.approx_tokens(c.text) <= 1000 for c in long_parts)
    assert all(c.cite.endswith("第 6.1 条") for c in long_parts), "每一截都带着这一条的标题"
    assert chunks[-1].heading.endswith("露点") and chunks[-1].text == "露点温度应低于-40 ℃。"


def test_pages_without_headings_are_split_by_paragraph_or_line() -> None:
    by_blank = chunking.paragraphs("第一段\n还是第一段\n\n第二段")
    assert by_blank == ["第一段\n还是第一段", "第二段"]
    by_line = chunking.paragraphs("一行一块\n第二块\n第三块")
    assert by_line == ["一行一块", "第二块", "第三块"], "通篇没有空行（Word 导入）就一行一段"
    got = chunking.split_paragraphs("甲" * 600 + "\n\n" + "乙" * 600 + "\n\n" + "丙" * 100, max_tokens=1000)
    assert [len(t) for _h, t in got] == [600, 701], "攒到上限一段，装不下的另起一段"


# ---------------------------------------------------------------- ② embed

def test_mock_embed_is_deterministic_unit_length_and_batched() -> None:
    from bll.ai import llm_client

    a = llm_client.embed(["中空玻璃露点"], cfg={"mock": True}, model="x", dimensions=16)
    b = llm_client.embed(["中空玻璃露点"], cfg={"mock": True}, model="x", dimensions=16)
    assert a == b and len(a[0]) == 16 and abs(sum(v * v for v in a[0]) - 1.0) < 1e-6
    assert llm_client.embed([], cfg={"mock": True}, model="x") == []


def test_real_embed_posts_in_batches_of_ten_and_speaks_plainly_on_errors(monkeypatch) -> None:
    from bll.ai import llm_client

    sent: list[dict] = []
    real_batch = llm_client._embed_batch                                  # noqa: SLF001

    def fake_batch(base_url, api_key, model, dims, texts, timeout_s):
        sent.append({"url": base_url, "model": model, "dims": dims, "n": len(texts)})
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(llm_client, "_embed_batch", fake_batch)
    cfg = {"text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "api_key": "sk-x",
                    "model": "qwen"}}
    out = llm_client.embed([f"段{i}" for i in range(23)], cfg=cfg, model="text-embedding-v4", dimensions=2)
    assert len(out) == 23 and [s["n"] for s in sent] == [10, 10, 3]
    assert sent[0]["model"] == "text-embedding-v4" and sent[0]["dims"] == 2
    with pytest.raises(llm_client.LlmError) as err:
        llm_client.embed(["x"], cfg={"text": {"base_url": "https://x", "api_key": "TODO(plant)", "model": "m"}},
                         model="text-embedding-v4")
    assert "API key" in str(err.value)

    class _Resp:
        status_code = 429
        text = '{"error": {"code": "RateLimit"}}'

        def json(self):
            return {}

    class _Client:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, *a, **k):
            return _Resp()

    monkeypatch.setattr(llm_client.httpx, "Client", _Client)
    with pytest.raises(llm_client.LlmError) as err2:
        real_batch("https://x", "sk", "m", 0, ["a"], 5.0)
    assert "繁忙" in str(err2.value) and err2.value.retryable


# ---------------------------------------------------------------- ③ 存

def test_vectors_are_stored_locally_by_key_and_not_recomputed(monkeypatch, tmp_path) -> None:
    calls = _fake_embed(monkeypatch, {"露点": [1.0, 0.0, 0.0, 0.0], "落球": [0.0, 1.0, 0.0, 0.0]})
    monkeypatch.setattr(vectors, "store_dir", lambda: tmp_path / "vec")
    vectors.forget()
    chunks = retrieve.chunks_of(_std())
    added, why = vectors.fill_missing(chunks, cfg=_CFG)
    assert (added, why) == (len(chunks), "") and len(calls) == 1
    again, why2 = vectors.fill_missing(chunks, cfg=_CFG)
    assert (again, why2) == (0, "") and len(calls) == 1, "同一段字不重算"
    assert (tmp_path / "vec" / "fake-embed_4.npy").is_file() and (tmp_path / "vec" / "fake-embed_4.json").is_file()
    vectors.forget()                                                     # 换个进程也读得回来
    matrix, has = vectors.matrix_for(chunks, cfg=_CFG)
    assert matrix is not None and all(has) and matrix.shape == (len(chunks), 4)
    assert vectors.fill_missing(chunks, cfg=_OFF)[1].startswith("语义检索没开")


def test_a_failing_model_keeps_what_was_already_computed(monkeypatch, tmp_path) -> None:
    from bll.ai.llm_client import LlmError

    monkeypatch.setattr(vectors, "store_dir", lambda: tmp_path / "vec")
    vectors.forget()
    n = {"calls": 0}

    def flaky(texts, *, cfg=None):
        n["calls"] += 1
        if n["calls"] == 2:
            raise LlmError("连不上模型服务")
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]

    monkeypatch.setattr(vectors, "embed_texts", flaky)
    body = "\n".join(f"### 第 {i} 条\n第 {i} 条的内容。" for i in range(25))
    chunks = retrieve.chunks_of(_page(body))
    added, why = vectors.fill_missing(chunks, cfg=_CFG)
    assert added == 10 and "连不上模型服务" in why and "还有 15 段没算" in why
    _m, has = vectors.matrix_for(chunks, cfg=_CFG)
    assert sum(has) == 10, "算过的那一批留着"


# ---------------------------------------------------------------- ④ 两路融合

def test_meaning_finds_what_the_words_cannot_and_says_so(monkeypatch, tmp_path) -> None:
    _fake_embed(monkeypatch, {"落球": [0.0, 1.0, 0.0, 0.0], "小球砸": [0.0, 1.0, 0.0, 0.0],
                              "露点": [1.0, 0.0, 0.0, 0.0]})
    monkeypatch.setattr(vectors, "store_dir", lambda: tmp_path / "vec")
    vectors.forget()
    page = _std()
    vectors.fill_missing(retrieve.chunks_of(page), cfg=_CFG)
    query = "小球砸下来试样算不算合格"            # 与「落球冲击剥离性能」一个字面二元组都不共
    plain = retrieve.search(query, [page], top_k=2, cfg=_OFF)
    assert not plain.hits and plain.vectors.startswith("没用语义") and plain.semantic is False
    found = retrieve.search(query, [page], top_k=2, cfg=_CFG)
    assert found.semantic and found.vectors.startswith("用了语义：")
    assert found.hits and found.hits[0].chunk.cite.endswith("第 7.5 条")
    assert found.hits[0].how == "语义" and found.hits[0].similarity >= 0.99 and found.hits[0].coverage < 0.2
    assert [h.chunk.cite for h in retrieve.search(query, [page], top_k=2, cfg=_CFG).hits] == \
        [h.chunk.cite for h in found.hits], "同一份输入两次同一个顺序"
    both = retrieve.search("露点温度要求", [page], top_k=1, cfg=_CFG)
    assert both.hits[0].how == "字面+语义" and both.hits[0].chunk.cite.endswith("第 6.3 条")


def test_without_vectors_search_falls_back_to_words_and_names_the_missing(monkeypatch, tmp_path) -> None:
    _fake_embed(monkeypatch, {})
    monkeypatch.setattr(vectors, "store_dir", lambda: tmp_path / "vec")
    vectors.forget()
    page = _std()
    found = retrieve.search("露点温度", [page], top_k=1, cfg=_CFG)
    assert found.hits and found.hits[0].how == "字面" and found.semantic is False
    assert "都还没算向量" in found.vectors
    kicked = vectors.fill_in_background(retrieve.chunks_of(page), cfg=_CFG)
    assert kicked is False, "测试里 AUTO_FILL 关着：检索时不自动补"


def test_auto_context_uses_the_stricter_threshold(monkeypatch, tmp_path) -> None:
    _fake_embed(monkeypatch, {"落球": [0.0, 1.0, 0.0, 0.0], "差不多": [0.0, 0.8, 0.6, 0.0]})
    monkeypatch.setattr(vectors, "store_dir", lambda: tmp_path / "vec")
    vectors.forget()
    page = _std()
    vectors.fill_missing(retrieve.chunks_of(page), cfg=_CFG)
    strict = dict(_CFG, search={"auto_min_coverage": 0.28, "auto_top_k": 3})
    strict["embedding"] = dict(_CFG["embedding"], auto_min_similarity=0.9)
    text, found = retrieve.auto_context("差不多的问题", [page], cfg=strict)
    assert text == "" and found.semantic, "相似度 0.8 过得了工具查的 0.45，过不了自动带的 0.9"
    loose = dict(strict)
    loose["embedding"] = dict(_CFG["embedding"], auto_min_similarity=0.7)
    text2, found2 = retrieve.auto_context("差不多的问题", [page], cfg=loose)
    assert text2.startswith(retrieve.AUTO_HEAD_SEMANTIC) and "第 7.5 条" in text2
    assert "按字面与语义找的" in text2 and found2.hits[0].how == "语义"


# ---------------------------------------------------------------- ⑥ 按意思并段

def test_semantic_groups_merge_neighbours_on_the_same_subject() -> None:
    a, b = [1.0, 0.0], [0.0, 1.0]
    groups = chunking.semantic_groups([10, 10, 10, 10], [a, a, b, b], max_tokens=100, threshold=0.6)
    assert groups == [[0, 1], [2, 3]]
    assert chunking.semantic_groups([80, 80, 80], [a, a, a], max_tokens=100, threshold=0.6) == [[0], [1], [2]], \
        "并进去超上限也断开"
    assert chunking.semantic_groups([], [], max_tokens=100) == []
    body = chunking.semantic_markup(["钢化炉长 22 米。", "炉宽 3.6 米。", "彩釉要先印后钢。", "釉料颜色按样板。"],
                                    [[0, 1], [2, 3]])
    assert body.startswith("### 第 1 段：钢化炉长 22 米\n钢化炉长 22 米。\n炉宽 3.6 米。\n### 第 2 段：彩釉要先印后钢")
    chunks = retrieve.chunks_of(_page(body, title="工艺备忘"))
    assert [c.cite for c in chunks] == ["工艺备忘 · 第 1 段：钢化炉长 22 米", "工艺备忘 · 第 2 段：彩釉要先印后钢"]


def test_word_without_headings_is_grouped_only_when_the_strategy_says_so(monkeypatch, tmp_path) -> None:
    docx = pytest.importorskip("docx")
    path = tmp_path / "备忘.docx"
    d = docx.Document()
    for line in ("钢化炉长 22 米。", "炉宽 3.6 米。", "彩釉要先印后钢。", "釉料颜色按样板。"):
        d.add_paragraph(line)
    d.save(str(path))
    _fake_embed(monkeypatch, {"钢化炉": [1.0, 0.0, 0.0, 0.0], "炉宽": [1.0, 0.0, 0.0, 0.0],
                              "彩釉": [0.0, 1.0, 0.0, 0.0], "釉料": [0.0, 1.0, 0.0, 0.0]})
    plain = doc_import.from_file(path, cfg={"import": {"strategy": "auto"}, **_CFG})
    assert plain.ok and "### " not in plain.page.body and "按段落存了" in plain.note
    grouped = doc_import.from_file(path, cfg={"import": {"strategy": "semantic", "semantic_threshold": 0.6}, **_CFG})
    assert grouped.ok and grouped.clauses == 2 and "按意思并成 2 段" in grouped.note
    assert grouped.page.body.count("### 第 ") == 2 and "炉宽 3.6 米。" in grouped.page.body
    off = doc_import.from_file(path, cfg={"import": {"strategy": "semantic"}, **_OFF})
    assert off.ok and "### " not in off.page.body and any("没有按意思并段" in w for w in off.warnings)


# ---------------------------------------------------------------- ⑦ 老模板

def test_the_old_placeholder_section_counts_as_unset() -> None:
    from bll.knowledge.config import embedding_settings, is_legacy_embedding_section

    old = {"enabled": False, "model": "text-embedding-v4", "enable_over_pages": 500}
    assert is_legacy_embedding_section(old)
    assert embedding_settings({"embedding": old})["enabled"] is True, "0.10～0.15 铺出来的那一段不是人关的"
    assert embedding_settings({"embedding": {"enabled": False, "dimensions": 1024}})["enabled"] is False, "人关的照关"
    assert embedding_settings({"embedding": {"enabled": False}})["enabled"] is False
    assert embedding_settings({})["model"] == "text-embedding-v4" and embedding_settings({})["dimensions"] == 1024


def test_template_defaults_match_the_code(monkeypatch) -> None:
    import yaml

    from bll.knowledge.config import DEFAULTS

    tpl = yaml.safe_load((ROOT / "config" / "knowledge.example.yaml").read_text(encoding="utf-8"))
    assert tpl["embedding"] == DEFAULTS["embedding"]
    assert tpl["import"] == DEFAULTS["import"]
    assert tpl["search"]["chunk_tokens"] == DEFAULTS["search"]["chunk_tokens"] == 1000
    assert "chunk_chars" not in tpl["search"]


# ---------------------------------------------------------------- ⑧ 启动补齐

def test_warm_fills_the_missing_vectors_after_refreshing_the_snapshot(monkeypatch, tmp_path) -> None:
    from bll.knowledge import sources, startup
    from bll.store import db

    db_path = tmp_path / "erpf.db"
    real_connect = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: real_connect(db_path))
    monkeypatch.setattr(sources, "refresh_snapshot", lambda conn, owner="": (True, ""))
    monkeypatch.setattr(sources, "load_pages", lambda conn=None, **k: ([_std()], {}))
    seen: list[int] = []
    monkeypatch.setattr(vectors, "fill_for_pages", lambda pages, **k: (seen.append(len(pages)) or (3, "")))
    startup.warm()
    assert seen == [1], "刷完快照接着把缺的向量补上（在同一条后台线程上）"
