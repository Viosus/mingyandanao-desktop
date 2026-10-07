"""按问题检索资料（第二期，词法）：把「参考资料」页（国标、作业指导书全文）切成条款，问什么找什么。

2026-09-30 用户：「首先要录入所有国标文档和深加工工艺」「既然还没上 RAG，那么现在的检索原理是什么？
RAG 的原理又是什么？」——同日真 qwen 量过（会话临时目录 `rag_proto.py`，没进仓库）：4 份 2025 版国标 +
2 份老版切成 511 段，二字词法检索，9 道题里 7 道的答案条款排进前 3；带检索原文回答数值全对、不在国标里的
老实说没有；不给原文直接问 3 道数值答错（外道密封胶深度、长宽偏差、落球判据是编的）、条号几乎全错。

**和规则那一层的分工**（`assemble.py`）：规则与知识页是「按类别全带」，一条不许漏；参考资料是「按问题
现找」，几万字一份，整页塞进提示词塞不下、塞下了模型也读不全。所以参考资料**永不按标签整页带**
（`assemble._visible` 跳过 `kind = reference`），只走这里。

**全部确定性**（铁律 1）：切法是固定的（`### ` 标题行 / 段落），打分是 BM25（中文按相邻两字切），
同一份输入两次排出同一个顺序。没有模型、没有向量（向量是第三期，按触发条件上）。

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

from bll.knowledge.model import Page, is_memory, is_rule

REFERENCE_KIND = "reference"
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


@dataclass
class Found:
    hits: list[Hit] = field(default_factory=list)
    query: str = ""
    pages: int = 0          # 检索范围里有几页
    chunks: int = 0
    note: str = ""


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


def chunks_of(page: Page, *, max_chars: int = 1500) -> list[Chunk]:
    """一页切成几段。有 `### ` 标题行的按标题切；没有的按空行分段、攒到 max_chars 一段。"""
    body = str(page.body or "")
    lines = body.replace("\r\n", "\n").split("\n")
    out: list[Chunk] = []
    cur_head = ""
    cur: list[str] = []
    head_seen = any(HEADING_RE.match(x) for x in lines)

    def flush() -> None:
        text = "\n".join(cur).strip()
        if not text:
            return
        # 一条太长就按长度再切（标题行带在每一截前面，单看一截也知道是哪一条）
        step = max(200, max_chars)
        pieces = [text] if len(text) <= step else [text[i:i + step] for i in range(0, len(text), step - 100)]
        for piece in pieces:
            out.append(Chunk(page_id=page.id, page_title=page.title, heading=cur_head, text=piece,
                             order=len(out), source_ref=page.source_ref))

    if head_seen:
        for line in lines:
            got = HEADING_RE.match(line)
            if got:
                flush()
                cur_head, cur = got.group(1), []
            else:
                cur.append(line)
        flush()
        return out
    para: list[str] = []
    size = 0
    for line in lines + [""]:
        if line.strip():
            para.append(line)
            continue
        if not para:
            continue
        block = "\n".join(para)
        para = []
        if cur and size + len(block) > max_chars:
            flush()
            cur, size = [], 0
        cur.append(block)
        size += len(block)
    flush()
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


def searchable(pages: list[Page]) -> list[Page]:
    """检索范围：已确认的参考资料与知识页（规则不在里面——规则一条不漏地全带，不靠检索）。"""
    return [p for p in pages if p.status == "confirmed" and not is_rule(p) and not is_memory(p)]


def index_for(pages: list[Page], cfg: dict | None = None) -> Index:
    conf = _settings(cfg)
    max_chars = int((conf.get("chunk_chars") or 1500))
    weight = float(conf.get("title_weight") or 3.0)
    key = (tuple((p.id, p.updated_at, len(p.body or "")) for p in pages), max_chars, weight)
    if _CACHE["key"] == key and _CACHE["index"] is not None:
        return _CACHE["index"]
    chunks: list[Chunk] = []
    for p in pages:
        chunks.extend(chunks_of(p, max_chars=max_chars))
    index = Index(chunks, title_weight=weight)
    _CACHE["key"], _CACHE["index"] = key, index
    return index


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
            out.append(Hit(chunk=c, score=round(hit.score * 0.9, 2), coverage=hit.coverage,
                           via=f"由{hit.chunk.cite}引到"))
            break
    return out


def search(query: str, pages: list[Page] | None = None, *, top_k: int | None = None,
           min_coverage: float | None = None, cfg: dict | None = None, conn=None) -> Found:
    """按问题找。`pages` 不给就现取（文件 + 公司库 / 快照）。永不抛。"""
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
    for s, cov, i in index.score(asked):
        if len(found.hits) >= k:
            break
        if cov < floor or i in taken:
            continue
        taken.add(i)
        found.hits.append(Hit(chunk=index.chunks[i], score=round(s, 2), coverage=round(cov, 2)))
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
             "不要凭记忆说标准里怎么规定——先用 search_reference 换个说法再查，查不到就直说资料库里没有。〕")


def auto_context(user_text: str, pages: list[Page] | None = None, *, cfg: dict | None = None,
                 conn=None) -> tuple[str, Found]:
    """对话每一轮自动查一次：分数够得上门槛才交（`search.auto_min_coverage`），否则返回空串。"""
    conf = _settings(cfg)
    if conf.get("auto") is False:
        return "", Found(query=user_text)
    floor = float(conf.get("auto_min_coverage") or 0.6)
    k = int(conf.get("auto_top_k") or 3)
    found = search(user_text, pages, top_k=k, min_coverage=floor, cfg=cfg, conn=conn)
    if not found.hits:
        return "", found
    return AUTO_HEAD + "\n" + render(found, cfg=cfg), found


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
