"""按问题检索资料（第二期，词法）：把「参考资料」页（国标、作业指导书全文）切成条款，问什么找什么。

2026-09-30 用户：「首先要录入所有国标文档和深加工工艺」「既然还没上 RAG，那么现在的检索原理是什么？
RAG 的原理又是什么？」——同日真 qwen 量过（会话临时目录 `rag_proto.py`，没进仓库）：4 份 2025 版国标 +
2 份老版切成 511 段，二字词法检索，9 道题里 7 道的答案条款排进前 3；带检索原文回答数值全对、不在国标里的
老实说没有；不给原文直接问 3 道数值答错（外道密封胶深度、长宽偏差、落球判据是编的）、条号几乎全错。

**和规则那一层的分工**（`assemble.py`）：规则与知识页是「按类别全带」，一条不许漏；参考资料是「按问题
现找」，几万字一份，整页塞进提示词塞不下、塞下了模型也读不全。所以参考资料**永不按标签整页带**
（`assemble._visible` 跳过 `kind = reference`），只走这里。

**全部确定性**（铁律 1）：切法是固定的（`### ` 标题行 / 段落，`chunking.py`，一段约 1000 个估算 token），
打分是 BM25（中文按相邻两字切），同一份输入两次排出同一个顺序。

**2026-10-10 第三期接上：字面 + 语义两路合一**（用户「找一个中文的通用 embedding 模块去做」）。向量在 `vectors.py`
（百炼 text-embedding-v4、只存本机）。两路各排一个名次表，按 RRF（倒数名次融合，k = 60）合成一个顺序；
「找没找到」的闸门两条任一条过就算：字面覆盖率够 `min_coverage`，**或**余弦相似度够 `embedding.min_similarity`
（对话自动带用更严的 `auto_min_similarity`）。向量算不了（没开 / 模型没配 / 网断 / 段还没算）就退回纯字面，
`Found.vectors` 里说原因、`Hit.how` 写每一段是怎么找到的——不许让人以为语义那一半查过了。
同一份向量两次融合出同一个顺序（名次相同按段号）。

三条别退回去的：
1. **每一段带出处**（哪份资料、第几条）——引用时要写得出来，人要能回原文对；
2. **顺着「符合 X.Y 的规定」再取一跳**：同日量出来的短板——问「夹层玻璃落球怎么算合格」，排在前面的
   全是试验方法与判定规则，真正的合格条件在被引到的那一条里；
3. **找不到就说找不到**：分数够不着门槛的一段都不交（`min_coverage`），别把不相干的条款塞给模型，
   它会照着编。
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from bll.knowledge import chunking
from bll.knowledge.model import Page, is_memory, is_rule

REFERENCE_KIND = "reference"
#: 倒数名次融合（RRF）的常数与每一路最多拿几名进融合
RRF_K = 60
FUSE_CANDIDATES = 50
#: 参考资料正文里的条款标题行：`### 6 技术要求 > 6.3 露点`。`##` 开头的是页的分隔（pagefile），
#: 所以这里用三个井号——`pagefile._SECTION_RE` 认的是 `##` 后面紧跟空白，三个井号不会被它当成新的一页
HEADING_RE = re.compile(r"^###\s+(.+?)\s*$")
#: 条款号（标题行里最后一段的开头）：6.1.2 / A.3 / 附录 A
_CLAUSE_NO_RE = re.compile(r"((?:\d{1,2}|[A-H])(?:\.\d{1,2}){0,4})\s")
#: 正文里指向别的条款的说法
_XREF_RE = re.compile(r"(?:符合|按|见|依据|按照|满足)\s*((?:\d{1,2}|[A-H])(?:\.\d{1,2}){1,4})")
_TOKEN_RE = re.compile(r"[一-鿿]+|[a-z0-9]+(?:[.\-][a-z0-9]+)*")


def is_reference(page) -> bool:
    return str(getattr(page, "kind", "") or "") == REFERENCE_KIND


@dataclass
class Chunk:
    page_id: str
    page_title: str
    heading: str
    text: str
    order: int
    source_ref: str = ""

    @property
    def clause(self) -> str:
        """标题行里最后一段的条款号（「6 技术要求 > 6.3 露点」→「6.3」）；没有就空串。"""
        last = self.heading.split(">")[-1].strip() + " "
        got = _CLAUSE_NO_RE.match(last)
        return got.group(1) if got else ""

    @property
    def cite(self) -> str:
        """引用时写的出处：「GB/T 11944-2025 中空玻璃 第 6.3 条」/「切割工艺作业指导书 · 三、操作要求」。"""
        if self.clause:
            return f"{self.page_title} 第 {self.clause} 条"
        # 没有条款号的资料只写最后一级小标题：作业指导书的上级标题常常认错
        # （「二、适用范围 > 7、切割和掰片」——第 7 步并不在「适用范围」底下）
        last = self.heading.split(">")[-1].strip()
        return f"{self.page_title} · {last}" if last else self.page_title


@dataclass
class Hit:
    chunk: Chunk
    score: float
    coverage: float
    via: str = ""          # 空 = 直接找到的；「由 X 引到」= 顺着引用取来的
    similarity: float = 0.0   # 与问题的余弦相似度（0 = 这一段没有向量，或这一次没走语义）
    how: str = "字面"         # 这一段是怎么过闸门的：字面 / 语义 / 字面+语义


@dataclass
class Found:
    hits: list[Hit] = field(default_factory=list)
    query: str = ""
    pages: int = 0          # 检索范围里有几页
    chunks: int = 0
    note: str = ""
    vectors: str = ""       # 语义那一半的状态：「用了语义：N 段有向量」/「没用语义：原因」
    semantic: bool = False  # 这一次有没有真的用上向量


def fold(text) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).casefold()


#: 问句里的虚字：带它们的两字组不当检索词（「的露」「是多」「哪些」只会把不相干的段落抬上来）
_STOP_CHARS = set("的了吗呢吧啊么什怎哪是请问你我他她这那些个")


def tokens(text: str, *, query: bool = False) -> list[str]:
    """中文按相邻两字切（「中空玻璃」→ 中空 / 空玻 / 玻璃），字母数字按词。

    `query=True`：问句那一边再滤掉带虚字的两字组（资料那一边不滤，正文里的「的」照样在）。"""
    out: list[str] = []
    for run in _TOKEN_RE.findall(fold(text)):
        if "一" <= run[0] <= "鿿":
            grams = [run[i:i + 2] for i in range(len(run) - 1)] or [run]
            if query:
                grams = [g for g in grams if not (set(g) & _STOP_CHARS)]
            out += grams
        else:
            out.append(run)
    return out


def expand(query: str, synonyms: dict | None) -> str:
    """同义词扩一遍（`search.synonyms`，铁律 4）：问「氩气」，国标里写的是「惰性气体」。"""
    if not synonyms:
        return query
    folded = fold(query)
    extra = [str(v) for k, v in synonyms.items() if fold(k) in folded and str(v).strip()]
    return query + (" " + " ".join(extra) if extra else "")


def chunk_tokens(cfg: dict | None = None) -> int:
    """一段最多约多少 token（`search.chunk_tokens`，估法见 `chunking.approx_tokens`）。"""
    try:
        return max(50, int(_settings(cfg).get("chunk_tokens") or chunking.DEFAULT_MAX_TOKENS))
    except (TypeError, ValueError):
        return chunking.DEFAULT_MAX_TOKENS


def chunks_of(page: Page, *, max_tokens: int = chunking.DEFAULT_MAX_TOKENS) -> list[Chunk]:
    """一页切成几段（切法只此一处：`chunking.split_page`）。有 `### ` 标题行的按标题切，一条太长按句再切、
    每一截带着标题；没有标题行的按段落攒到上限一段。"""
    out: list[Chunk] = []
    for heading, text in chunking.split_page(str(page.body or ""), max_tokens):
        out.append(Chunk(page_id=page.id, page_title=page.title, heading=heading, text=text,
                         order=len(out), source_ref=page.source_ref))
    return out


class Index:
    """BM25 索引（k1 = 1.2，b = 0.75）。

    标题的分量：这一条自己的名字（「6.3 露点」）按 `title_weight` 倍计，上级路径（「6 技术要求」）按 2 倍，
    资料名按 1 倍。同日实测：资料名每段都按 3 倍计时，「中空玻璃的露点要求是多少」排第一的是防火玻璃
    那份的一条——上级标题里的「要求」与资料名在每一段里都被放大了。"""

    def __init__(self, chunks: list[Chunk], *, title_weight: float = 3.0) -> None:
        self.chunks = chunks
        self.docs: list[Counter] = []
        for c in chunks:
            bag = Counter(tokens(c.text))
            parts = [x.strip() for x in c.heading.split(">") if x.strip()]
            for t in tokens(parts[-1] if parts else ""):
                bag[t] += title_weight
            for t in tokens(" ".join(parts[:-1])):
                bag[t] += 2
            for t in tokens(c.page_title):
                bag[t] += 1
            self.docs.append(bag)
        self.lens = [sum(d.values()) for d in self.docs]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 1.0
        df: Counter = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        #: 资料里一次都没出现过的词：按最稀有算（它是问题里的信息，资料里没有——覆盖率要被它拉低）
        self.idf_absent = math.log(1 + (n + 0.5) / 0.5) if n else 1.0

    def score(self, query: str) -> list[tuple[float, float, int]]:
        """(分数, 覆盖率, 段号)。覆盖率 = 这一段命中的问题词的 idf 之和 / 问题里全部词的 idf 之和
        ——「问题里的信息有几成在这一段里」，用它判「找没找到」，比裸分数稳（分数随段长、库大小飘）。
        资料里根本没有的词按最稀有算进分母（同日实测：原先不算，「今天有哪些订单还没交付」覆盖率 1.00）。"""
        q = Counter(tokens(query, query=True))
        total = sum(self.idf.get(t, self.idf_absent) for t in q) or 1.0
        out = []
        for i, d in enumerate(self.docs):
            s = cov = 0.0
            for t in q:
                f = d.get(t)
                if f:
                    idf = self.idf[t]
                    s += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * self.lens[i] / self.avg))
                    cov += idf
            if s > 0:
                out.append((s, cov / total, i))
        out.sort(key=lambda t: (-t[0], t[2]))
        return out


_CACHE: dict = {"key": None, "index": None}


def _settings(cfg: dict | None) -> dict:
    from bll.knowledge.config import settings

    return settings(cfg).get("search") or {}


def _embedding(cfg: dict | None) -> dict:
    from bll.knowledge.config import embedding_settings

    return embedding_settings(cfg)


def searchable(pages: list[Page]) -> list[Page]:
    """检索范围：已确认的参考资料与知识页（规则不在里面——规则一条不漏地全带，不靠检索）。"""
    # 规则样本（2026-10-16，`bll/rules/samples.py`）是几个文件编号的 JSON，不是资料，也不进向量
    return [p for p in pages if p.status == "confirmed" and not is_rule(p) and not is_memory(p)
            and p.kind != "sample"]


def index_for(pages: list[Page], cfg: dict | None = None) -> Index:
    conf = _settings(cfg)
    max_tokens = chunk_tokens(cfg)
    weight = float(conf.get("title_weight") or 3.0)
    key = (tuple((p.id, p.updated_at, len(p.body or "")) for p in pages), max_tokens, weight)
    if _CACHE["key"] == key and _CACHE["index"] is not None:
        return _CACHE["index"]
    chunks: list[Chunk] = []
    for p in pages:
        chunks.extend(chunks_of(p, max_tokens=max_tokens))
    index = Index(chunks, title_weight=weight)
    _CACHE["key"], _CACHE["index"] = key, index
    _CACHE["matrix"] = None
    return index


def _semantic_scores(index: Index, query: str, cfg: dict | None):
    """语义那一路：每一段与问题的余弦相似度（numpy 向量；没有向量的段是 -1）。
    算不了返回 (None, 原因)。检索这一刻只读，缺的段交给后台补（`vectors.fill_in_background`）。"""
    from bll.knowledge import vectors

    if not index.chunks:
        return None, "没用语义：没有可检索的段"
    ok, why = vectors.usable(cfg)
    if not ok:
        return None, f"没用语义：{why}"
    cached = _CACHE.get("matrix")
    ver = vectors.version(cfg)
    if cached is not None and cached[0] == (id(index), ver):
        matrix, has = cached[1], cached[2]
    else:
        matrix, has = vectors.matrix_for(index.chunks, cfg=cfg)
        _CACHE["matrix"] = ((id(index), ver), matrix, has)
    n_has = sum(1 for h in has if h)
    missing = len(has) - n_has
    if missing:
        vectors.fill_in_background(index.chunks, cfg=cfg)
    if matrix is None:
        return None, f"没用语义：{len(has)} 段都还没算向量（后台补上之后下一次就能用）"
    q, why = vectors.query_vector(query, cfg=cfg)
    if q is None:
        return None, f"没用语义：{why}"
    note = f"用了语义：{n_has} 段有向量"
    if missing:
        note += f"，另有 {missing} 段还没算、只按字面找"
    return vectors.cosine(matrix, q, has), note


def _fuse(lexical: list[tuple[float, float, int]], sims) -> list[tuple[int, float, float, float]]:
    """两路合成一个顺序：(段号, 字面分, 覆盖率, 相似度)。只有字面那一路时就是字面的顺序。

    倒数名次融合：每一路取前 FUSE_CANDIDATES 名，第 r 名计 1 / (RRF_K + r)，两路相加；
    合计相同按字面分、再按段号——同一份输入两次同一个顺序。"""
    lex = {i: (s, cov) for s, cov, i in lexical}
    if sims is None:
        return [(i, s, cov, 0.0) for s, cov, i in lexical]
    fused: dict[int, float] = {}
    for r, (_s, _cov, i) in enumerate(lexical[:FUSE_CANDIDATES], start=1):
        fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + r)
    order = sorted((i for i in range(len(sims)) if float(sims[i]) > 0),
                   key=lambda i: (-float(sims[i]), i))
    for r, i in enumerate(order[:FUSE_CANDIDATES], start=1):
        fused[i] = fused.get(i, 0.0) + 1.0 / (RRF_K + r)
    ranked = sorted(fused, key=lambda i: (-fused[i], -lex.get(i, (0.0, 0.0))[0], i))
    return [(i, lex.get(i, (0.0, 0.0))[0], lex.get(i, (0.0, 0.0))[1], max(0.0, float(sims[i])))
            for i in ranked]


def _follow(index: Index, hit: Hit, taken: set[int], limit: int) -> list[Hit]:
    """这一段正文里写着「符合 X.Y 的规定」：同一份资料里第 X.Y 条也取来（一跳，最多 limit 段）。"""
    out: list[Hit] = []
    if hit.chunk.heading in ("", "前言"):
        return out          # 前言里的「见 4.1.1」是修订说明，不是这一条要求的出处
    for no in dict.fromkeys(_XREF_RE.findall(hit.chunk.text)):
        if len(out) >= limit:
            break
        for i, c in enumerate(index.chunks):
            if i in taken or c.page_id != hit.chunk.page_id or c.clause != no:
                continue
            taken.add(i)
            # 顺着引用取来的那一段没过任何闸门（它是被点名的），`how` 写「引用」、不冒充字面或语义找到的
            out.append(Hit(chunk=c, score=round(hit.score * 0.9, 2), coverage=hit.coverage,
                           via=f"由{hit.chunk.cite}引到", how="引用"))
            break
    return out


def search(query: str, pages: list[Page] | None = None, *, top_k: int | None = None,
           min_coverage: float | None = None, min_similarity: float | None = None,
           cfg: dict | None = None, conn=None) -> Found:
    """按问题找。`pages` 不给就现取（文件 + 公司库 / 快照）。永不抛。

    `min_similarity` 不给就用 `embedding.min_similarity`（工具查）；对话自动带那条路传更严的那一格。"""
    conf = _settings(cfg)
    found = Found(query=str(query or ""))
    if not found.query.strip():
        found.note = "没给要找什么"
        return found
    if pages is None:
        try:
            from bll.knowledge.sources import load_pages

            pages, status = load_pages(conn, cfg=cfg)
            found.note = status.get("db", "")
        except Exception as exc:  # noqa: BLE001 - 检索出错不该拦住对话
            found.note = f"资料没取到（{exc.__class__.__name__}）"
            return found
    pool = searchable(pages)
    found.pages = len(pool)
    if not pool:
        found.note = (found.note + " " if found.note else "") + "资料库里还没有可检索的内容"
        return found
    index = index_for(pool, cfg)
    found.chunks = len(index.chunks)
    k = int(top_k or conf.get("top_k") or 5)
    floor = float(conf.get("min_coverage") or 0.0) if min_coverage is None else float(min_coverage)
    taken: set[int] = set()
    asked = expand(found.query, conf.get("synonyms") if isinstance(conf.get("synonyms"), dict) else None)
    lexical = index.score(asked)
    # 语义那一路问的是用户原话（同义词是给字面那一路补的；向量本来就认得「氩气」与「惰性气体」是一回事）
    sims, found.vectors = _semantic_scores(index, found.query, cfg)
    found.semantic = sims is not None
    if min_similarity is None:
        try:
            min_sim = float(_embedding(cfg).get("min_similarity") or 0.5)
        except (TypeError, ValueError):
            min_sim = 0.5
    else:
        min_sim = float(min_similarity)
    for i, s, cov, sim in _fuse(lexical, sims):
        if len(found.hits) >= k:
            break
        if i in taken:
            continue
        by_text = s > 0 and cov >= floor
        by_meaning = found.semantic and sim >= min_sim
        if not (by_text or by_meaning):
            continue
        taken.add(i)
        how = "字面+语义" if (by_text and by_meaning) else ("语义" if by_meaning else "字面")
        found.hits.append(Hit(chunk=index.chunks[i], score=round(s, 2), coverage=round(cov, 2),
                              similarity=round(sim, 3), how=how))
    follow = int(conf.get("follow_refs") if conf.get("follow_refs") is not None else 2)
    if follow > 0:
        extra: list[Hit] = []
        for h in list(found.hits)[:3]:          # 只顺着排在最前的几段引；排在后面的多半不相干
            extra.extend(_follow(index, h, taken, follow))
        found.hits.extend(extra[:follow])
    return found


def render(found: Found, *, excerpt_chars: int | None = None, cfg: dict | None = None) -> str:
    """交给模型的那一段：每段前面写出处。"""
    conf = _settings(cfg)
    limit = int(excerpt_chars or conf.get("render_chars") or 1200)
    parts = []
    for n, h in enumerate(found.hits, start=1):
        text = h.chunk.text if len(h.chunk.text) <= limit else h.chunk.text[:limit] + "…"
        via = f"（{h.via}）" if h.via else ""
        parts.append(f"【资料{n}　{h.chunk.cite}{via}】\n{text}")
    return "\n\n".join(parts)


AUTO_HEAD = ("〔下面是按用户这句话从国标与工艺资料里检索出来的条文（程序按字面找的，未必都相关）。"
             "回答里用到哪一段，就写出它的出处（标准号 + 条号 / 资料名）；这几段里没有的，"
             "不要凭记忆说标准里怎么规定——先用 search_reference 换个说法再查，查不到就直说资料库里没有；"
             "资料库没有的标准可以用 web_search 联网查（回答里说明来自网上并带来源）。〕")
#: 用上了向量时的那一句（只换括号里那半句：说清是按字面与语义找的，别把语义那一半说成字面）
AUTO_HEAD_SEMANTIC = AUTO_HEAD.replace("程序按字面找的", "程序按字面与语义找的")


def auto_context(user_text: str, pages: list[Page] | None = None, *, cfg: dict | None = None,
                 conn=None) -> tuple[str, Found]:
    """对话每一轮自动查一次：分数够得上门槛才交（`search.auto_min_coverage` / `embedding.auto_min_similarity`），
    否则返回空串。"""
    conf = _settings(cfg)
    if conf.get("auto") is False:
        return "", Found(query=user_text)
    floor = float(conf.get("auto_min_coverage") or 0.6)
    k = int(conf.get("auto_top_k") or 3)
    try:
        sim_floor = float(_embedding(cfg).get("auto_min_similarity") or 0.6)
    except (TypeError, ValueError):
        sim_floor = 0.6
    found = search(user_text, pages, top_k=k, min_coverage=floor, min_similarity=sim_floor, cfg=cfg,
                   conn=conn)
    if not found.hits:
        return "", found
    head = AUTO_HEAD_SEMANTIC if found.semantic else AUTO_HEAD
    return head + "\n" + render(found, cfg=cfg), found


_STD_NO_RE = re.compile(r"GB(?:\s*/\s*T)?\s*\d{4,5}(?:\.\d{1,2})?", re.I)


def unseen_standards(answer: str, seen_text: str) -> list[str]:
    """回答里提到、而这一轮查到的资料里没有的标准号（「GB/T 11944」这样）。

    给人看的一道确定性提示：模型照记忆说「依据 GB/T 11944-2012 第 5.3.2 条」这种话，
    同日实测不给原文时条号版本几乎全错——提到的标准号不在这一轮查到的资料里，就说一句。"""
    def number(s: str) -> str:
        # 只比编号本身：「GB 15763.3」与「GB/T 15763.3」、「GB/T11944」与「GB/T 11944」都是同一份
        got = re.search(r"\d{4,5}(?:\.\d{1,2})?", s)
        return got.group(0) if got else s

    have = {number(m) for m in _STD_NO_RE.findall(fold(seen_text or ""))}
    out: list[str] = []
    for m in _STD_NO_RE.findall(answer or ""):
        shown = re.sub(r"\s+", " ", m.strip())
        if number(m) not in have and shown not in out:
            out.append(shown)
    return out
