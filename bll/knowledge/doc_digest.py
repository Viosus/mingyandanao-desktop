"""拖进「公司知识」的文件：读出全文、让 AI 写一页要点、全文另存一页参考资料（2026-10-13）。

用户原话：「加一个功能：让用户可以直接把文件拖进知识库里的公司知识，拖进之后默认全阶段和版式和应带级别。
只要弹窗出一个确认导入就行。ai就可以开始整理进入的文档了。」
同日用户拍板两问：
- 「要点一页 + 全文检索」：AI 把文件整理成一页要点（几百到一千多字，数字照原文、程序回查），全阶段 / 都适用 / 应带；
  原文另存一页「参考资料」，问到时按问题检索出原段落（`retrieve.py`）。长文件也不丢内容。
- 「照现在的权限」：有「审核确认」的人导入就直接生效；没有的交成待确认，等有权限的人确认。

分工（铁律 1）：
- **读全文是程序**：文字版 PDF 与 Word 走 `doc_import`（国标按条款、Word 按标题切，零模型，同「从文件导入」）；
  别的格式走整理页那一份读法（`content.read_content` + `ai_convert.extract_text`：文字版零模型，图片与扫描件
  让视觉模型逐字抄）。
- **要点是模型写的**：只交原文；模型回 `{"summary": "…", "points": ["…"]}`。程序收：每一条里的数字要在原文里
  找得到（`ai_convert.check_numbers`，整理页那一道），找不到那一条丢掉、报数；去掉 emoji 与 Markdown；
  超过 `digest.summary_chars` 从最后一条往前去掉、报数。**标题不问模型**：用文件自己的名字（认出封面的国标用
  标准号与名称），人和模型都靠标题认这一页。
- **存是 `store.add_page`**：新增两页——「新增」人人可交，有「审核确认」直接生效、没有降成待确认（`add_page` 那道闸，
  即用户说的「照现在的权限」）。归属一律公司共享（这是「公司知识」）。

几条口径（别改松）：
① **字是模型认的（图片、扫描件）两页一律存成待确认**，不管谁导：抄错的字程序核不出来（2026-08-27 视觉实测：
   会认错、会编造），要人对着原件看过再确认。这一条压过「照现在的权限」。
② **同一份文件（按内容）导过就不再导**：来历里记着内容指纹（`source_ref_of`），两页各自认——要点那一页已经有了就
   不再问模型（省钱），全文那一页已经有了就不再存。人删掉过的那一页再拖一次会补回来。
③ **要点没写成**（模型没配、没按格式回答、每一条都有原文里找不到的数）照样存全文那一页并说原因——全文照样能按问题
   检索；**全文读不出就两页都不存**。
④ **停下来**（关程序）：正在整理的那一份一页都不存，后面的不碰——不存半截。
⑤ 原文超过 `digest.source_chars` 只拿前面那一截写要点（说一句），全文那一页照存读出来的全文。
⑥ **库那边出错（表没建、没权限、断了）就停下**，后面的不再读、不再问模型——存不进去还花钱读，是白花。

要点那一页按标签带进每个功能的提示词（全阶段 / 都适用 / 应带），挤公司知识的预算：一次只带约 3000 字
（`knowledge.yaml` 的 `budget_chars`，识图 800），装不下的整页略去并在回执里点名（`assemble`）。所以要点限在
`summary_chars`（缺省 1000）以内。全文那一页是参考资料，永不整页进提示词，只按问题检索。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——要点页开头不再写「AI 按《X》整理的要点……
细节以原文为准」（改成「《X》要点：」）；结果那一句不再说「字是视觉模型认的」「确认之前不会发给 AI」，丢了几条、
去掉几条、只按前 N 字写这几句「报数」也不接了，要点没写成只说「要点没写成」（原因留在 `Digest.note`）。判法一条没动。

**行业通识（2026-10-26）**：认出封面标准号的国标（`doc_import` 打的标签）、Word 标题开头像标准编号的，以及拖进「行业通识」
页签的（`industry=True`），全文那一页存成行业通识（`model.tag_industry`，公司共享）、**不写要点**——行业通识只按问题检索，
一份国标的要点按「应带」整页带进每一次提示词，是把行业资料混进了公司知识（用户「要和公司内容分开管理」）。

**内控标准（2026-11-08）**：标题像厂里自己的内控标准的（「（青县）内控质量标准」，`model.looks_like_internal`），全文那一页存成
内控标准（`model.tag_internal`，公司共享、留在公司知识页签）、**不写要点**——它只给收件箱比客户加工要求（`bll/inbox/internal_std`）、
给对话按问题检索。

**原件与文件夹（2026-11-08，计划第四节）**：
- 整份内容的 sha256 只算一遍（来历里的指纹是它的前 12 位）；读全文之前先走 `originals.match_existing` 的认法 ①②③
  （内容指纹——换了名字的同一份也认；分类行里的原件指纹；来历「从文件导入：名」），读完全文再走 ④（同 slug、没原件、全文逐字相同）。
  认上了：缺原件的补上（③ 要「维护知识库」）、④ 缺要点的照补；`heal=False`（AI 那条路）只报「已有「T」（编号 N）」、一个字不写。
  都没认上照原来那样存两页。①② 是合起来算的（2026-11-08 复核）：只凭 ① 认出一页要点就停的话，全文那一页（记在 ② 里）
  会被当成不在、再存一份。
- **先存页、后登记原件**：页存成了才 `originals.register` + `store.set_file`（只改 file_id）+ `classify.label_new`（文件夹、原件指纹，
  不要权限、表没建不说话）；原件没存成，页照在、结果说「原件没存上：原因」/「原件还没上云：原因」/「原件超过 N MB，没有存。」。
- 资源页拖来的库里的文件先过 `hidden_file_ids`：看不见回「这份文件不在你能看的范围里。」、不取件；取得到的照旧 materialize 业务那一行，
  再拷一份进知识分区另登记一行（名字取资源页那一行的名字），新页挂这一行；业务那一行一个字不动。
- `folder_id`：新存的页放进这个文件夹；认出是标准、自动进了行业通识的那一页，和公司知识的文件夹不在一棵树上，落「未分类」。

纯 bll、零 Qt。写库只经 `store`（页）、`originals`（原件）、`classify`（分类）。
"""

from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll.knowledge import store
from bll.knowledge.doc_import import REFERENCE_DOC_KIND, REFERENCE_KIND
from bll.knowledge.model import (INDUSTRY_DOC_KIND, INTERNAL_DOC_KIND, STATUS_ZH, Page, is_industry,
                                 is_internal_standard, looks_like_internal, looks_like_standard, slugify, tag_industry,
                                 tag_internal)
from bll.knowledge.rule_keys import model_ready

#: 代码层缺省（升级上来的机器上 knowledge.yaml 没有 `digest` 这一段；覆盖安装不合并配置）
DEFAULTS: dict = {
    "summary_chars": 1000,    # 要点那一页最多多少字（含开头那一句）
    "source_chars": 30000,    # 写要点时最多交给模型多少字原文
    "max_points": 15,         # 要点最多几条
    "model": "",              # 留空 = llm.yaml 的 text 段
}

#: 来历那一格的开头：「拖进来的文件：报价说明.pdf（内容指纹 1a2b3c4d5e6f）」。按内容指纹认这份文件导没导过（口径 ②；
#: 2026-11-08 起换了名字的同一份内容也认，`originals.match_existing` 认法 ①）
REF_HEAD = "拖进来的文件："
#: 资源页拖来的库里的文件，这个人看不见（2026-11-08，`hidden_file_ids`）
HIDDEN_SAID = "这份文件不在你能看的范围里。"
#: 认出是标准、要进「行业通识」而岗位用不了那一段（2026-11-08 终审；明言AI `kb_file_import` 按文件名先拦的那一句同一个样子）
STANDARD_REFUSED_SAID = "「{name}」：{why}，这份标准没有导入。"
#: 要点那一页的类型（制度文档，`model.KIND_ZH`）
SUMMARY_KIND = "doc"

_PROMPT = """你在给一家玻璃深加工厂整理公司知识：把下面这份文件整理成一页要点。以后 AI 回答问题、填单据、核对时
都会带上这一页；原文另外存着，问到细节时能查。只输出一个 JSON 对象，不要别的字：
{{"summary": "这份文件是什么、管什么（一句话）", "points": ["要点", "要点"]}}

要求：
1. 只写原文里有的内容，不补充、不推测、不评价；原文里没有的数不要写。
2. 数字、型号、规格、日期、金额照原文逐字写，不换算、不四舍五入、不自己算。
3. 每条要点一句话，写清对象和要求（什么东西、怎么做、多少）；挑以后办事最用得上的：规格参数、做法与要求、
   禁止的事、价格与条件、适用范围。
4. 最多 {max_points} 条，合起来不超过 {chars} 字；原文内容少就少写。
5. 不要标题、序号、Markdown、表情符号。

文件：{name}
原文：
{text}
"""

#: 模型在条目前面自己加的序号 / 条目符号（提示词说了不要，它偶尔照样加）
_LEAD_RE = re.compile(r"^(?:[-•·*]\s*|[（(]?\d{1,2}[.、．)）]\s*)")
#: 别处的说明里带着的异常类名（「这份 Word 打不开（PackageNotFoundError）。」）：类名只进日志（铁律 6）
_EXC_RE = re.compile(r"（[A-Za-z][A-Za-z0-9_.]*）")


def settings(cfg: dict | None = None) -> dict:
    """`knowledge.yaml` 的 `digest` 段，逐项盖在代码缺省上；数字越界夹回去。"""
    out = dict(DEFAULTS)
    try:
        from bll.knowledge.config import settings as _knowledge_settings

        got = (_knowledge_settings(cfg) or {}).get("digest") or {}
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        got = {}
    if isinstance(got, dict):
        for key in DEFAULTS:
            if key in got and got[key] is not None:
                out[key] = got[key]
    for key, lo, hi in (("summary_chars", 300, 3000), ("source_chars", 2000, 200000), ("max_points", 3, 40)):
        try:
            value = float(out[key])
            if value != value:      # NaN
                raise ValueError
            out[key] = int(min(max(value, lo), hi))
        except (TypeError, ValueError, OverflowError):
            out[key] = DEFAULTS[key]
    out["model"] = str(out.get("model") or "").strip()
    return out


# ---------------------------------------------------------------- 一份文件

@dataclass
class Item:
    """一份要导进来的文件：本机文件给 `path`；资源页拖 / 复制过来的库里的文件给 `file_id`（取件走 `blobs.materialize`）。"""

    name: str
    path: str = ""
    file_id: int | None = None


@dataclass
class Outcome:
    """一份文件导完的结果。`said` 是说给人听的那一句。"""

    name: str
    said: str = ""
    #: 存进了至少一页（或者两页早就在）
    ok: bool = False
    page_ids: list[int] = field(default_factory=list)
    #: 这一回新存进了几页（导过的不算）
    saved: int = 0
    stopped: bool = False
    #: 库那边出错（口径 ⑥）：后面的不再碰
    db_failed: bool = False
    #: 这一回新存进库的那几页（`page_ids` 里还有早就在的；2026-11-08，界面选中、网页版交回用）
    new_ids: list[int] = field(default_factory=list)
    #: 这一份的原件（`files` 那一行，知识库原件；没存成是 None，2026-11-08）
    original_id: int | None = None


@dataclass
class Full:
    """一份文件的全文。"""

    title: str = ""
    #: 全文那一页的正文（文字版 PDF / Word 带条款标题行，`retrieve` 照它切段）
    body: str = ""
    ok: bool = False
    #: 字是模型认的（图片、扫描件，口径 ①）
    by_model: bool = False
    #: 读不出时的原因
    note: str = ""
    #: 全文只读到前面一截（整理页那份读法的上限 `formats.yaml` 的 `text.max_chars`）
    clipped: bool = False
    stopped: bool = False
    #: 认出是一份标准（国标封面、标题开头像标准编号）：存成行业通识（2026-10-26）
    industry: bool = False
    #: `doc_import` 给这一份起的 slug（认出封面的国标按标准号起，「从文件导入」存的就是它；别的同 `slugify(标题)`）。
    #: 2026-11-08 复核：认法 ④ 要拿它去找「从文件导入」的老页——那一页的 slug 不是照标题起的。空串 = 没有另起
    slug: str = ""
    #: 读成了、但有一截没进来的事实（PowerPoint 页上的图这一次没认字，2026-12-02）：接在结果那句后面
    gaps: list[str] = field(default_factory=list)


@dataclass
class Digest:
    """模型写的要点（过了程序那一道）。"""

    body: str = ""
    ok: bool = False
    #: 没写成的原因，或者收的时候去掉了几条
    note: str = ""
    stopped: bool = False


def title_of(name: str) -> str:
    """文件名 → 标题：去掉后缀与开头的「1. 」这种序号。"""
    stem = Path(str(name or "")).stem.strip()
    stem = re.sub(r"^\d+[.、．]\s*", "", stem).strip()
    return stem or Path(str(name or "")).stem.strip() or "资料"


def fingerprint(path: str | Path) -> str:
    """文件内容的指纹（sha256 前 12 位）。同一份文件换个名字、换个地方放，指纹都一样。"""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def source_ref_of(name: str, digest: str) -> str:
    return f"{REF_HEAD}{name}（内容指纹 {digest}）"


def industry_refusal() -> str:
    """这个人的岗位用不用得了「行业通识」：用不了回那一句（外协、看不到公司知识库、岗位没有 `kb.industry`，判据只在
    `classify._base_refusal`）；用得了回空串。判不出当用不了（往紧的方向错：少导一份，不往他看不见的页签里塞东西）。"""
    from bll.knowledge import classify

    try:
        return classify._base_refusal("industry")                    # noqa: SLF001 - 同一道闸，不抄第二份
    except Exception as exc:  # noqa: BLE001
        print(f"[kb-digest] 判不出能不能用行业通识: {exc!r}", file=sys.stderr, flush=True)
        return "判不出这个账号能不能用「行业通识」"


def _settle(conn) -> None:
    """读完收一下事务：后面要读文件、问模型，一等几十秒，别让一个只读事务挂着（共库上它攥着元数据锁）。"""
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - 收不了也不该把导入拖黄
        pass


def _local_path(conn, item: Item) -> tuple[str, str]:
    """这一份在本机的路径；拿不到回 ("", 为什么)。库里的文件按编号取回（只在云上的先下载）。"""
    if item.path:
        p = Path(item.path)
        if p.is_dir():
            return "", "这是一个文件夹。"
        if not p.is_file():
            return "", "找不到这份文件。"
        return str(p), ""
    if item.file_id is None:
        return "", "这条记录没有带库里的编号。"
    from bll.store import blobs
    from bll.store.customer_overview import hidden_file_ids

    try:
        # 按编号读的闸（2026-11-08）：看不见的一份都不取件——原先按编号就能把看不到的订单文件夹里的文件读进知识库
        hidden = hidden_file_ids(conn, [int(item.file_id)])
    except Exception as exc:  # noqa: BLE001 - 判不出就不取（往紧的方向错）
        print(f"[kb-digest] 判不出看不看得见 {item.file_id}: {exc!r}", file=sys.stderr, flush=True)
        hidden = {int(item.file_id)}
    if hidden:
        _settle(conn)
        return "", HIDDEN_SAID
    try:
        path, note = blobs.materialize(conn, {"id": int(item.file_id), "name": item.name})
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        print(f"[kb-digest] 取件出错 {item.file_id}: {exc!r}", file=sys.stderr, flush=True)
        path, note = "", "取不回这份文件。"
    _settle(conn)
    if not path:
        return "", str(note or "取不回这份文件。")
    return str(path), ""


# ---------------------------------------------------------------- 读全文

def read_full(path: str | Path, name: str = "", *, should_stop=None, cfg: dict | None = None,
              llm_cfg: dict | None = None) -> Full:
    """读出一份文件的全文（文件头「分工」第一条）。永不抛。`name` 是人看到的文件名（库里取回的文件本机叫哈希名）。"""
    p = Path(str(path))
    title = title_of(name or p.name)
    try:
        from bll.formats.sniff import sniff

        got = sniff(p)
    except Exception as exc:  # noqa: BLE001
        print(f"[kb-digest] 判档出错 {p}: {exc!r}", file=sys.stderr, flush=True)
        return Full(note="读不出这份文件。")
    from bll.knowledge import doc_import

    if got.kind in ("docx", "doc"):
        imp = doc_import.from_word(p, title=title, cfg=cfg)     # 老版 .doc 2026-10-25 起同一条路
        if imp.ok and imp.page is not None:
            return Full(title=title, body=imp.page.body, ok=True, industry=looks_like_standard(title),
                        slug=imp.page.slug)
        return Full(note=_EXC_RE.sub("", imp.note or "这份 Word 读不出来。"))
    if got.kind == "pptx":
        return _read_pptx_full(p, title, should_stop=should_stop, llm_cfg=llm_cfg)
    if got.kind == "pdf_text":
        imp = doc_import.from_standard_pdf(p, cfg=cfg)
        if imp.ok and imp.page is not None:
            # 认出封面的国标用「标准号 名称」；别的 PDF doc_import 用的是本机文件名（库里取回的那份叫哈希名）
            own = imp.page.title != p.stem
            shown = imp.page.title if own else title
            return Full(title=shown, body=imp.page.body, ok=True,
                        industry=is_industry(imp.page) or looks_like_standard(shown),
                        slug=imp.page.slug if own else "")
        # 文字层太少（doc_import 当扫描件不收）：交给整理页那份读法（扫描件整份交给模型认）
    from bll.formats import ai_convert
    from bll.formats import content as content_mod

    if got.kind not in content_mod.READABLE_KINDS:
        return Full(note=got.why or f"{got.zh}读不了。")
    content = content_mod.read_content(p, known=got)
    if not content.ok:
        return Full(note=content.note or "读不出这份文件。")
    if content.raw_pdf is not None or ai_convert.needs_transcribe(content):
        # 字在图上（图片、扫描件）：要让模型认。模型没配好（演示模式回的是一句演示样例）就不认——
        # 把演示样例当全文存进公司知识，比不存糟
        ready, why = model_ready(llm_cfg)
        if not ready:
            return Full(note=f"这份文件的字在图上，{why}")
    stop = should_stop or (lambda: False)
    text = ai_convert.extract_text(content, should_stop=stop)
    if stop():
        return Full(stopped=True)
    if not text.ok or not text.text.strip():
        return Full(note=text.note or "这份文件里没读出字。")
    # Windows 上的文本文件多是 CRLF：存进库里一律换成 LF（切段、显示都按 LF 走）
    body = text.text.replace("\r\n", "\n").replace("\r", "\n").strip()
    return Full(title=title, body=body, ok=True, by_model=bool(text.needs_review), clipped=bool(content.truncated),
                industry=looks_like_standard(title))


def _read_pptx_full(p: Path, title: str, *, should_stop=None, llm_cfg: dict | None = None) -> Full:
    """PowerPoint（2026-12-02）：每页的文字与表照 `doc_import.from_pptx` 一页一节存（不调模型）；页上贴的图
    （讲义里的价格表常是截图）模型配好了就抄字接在后面一节、这一页按「字是模型认的」待确认，没配好就只存文字、说一句。
    只有图、模型又没配好的一份不导。"""
    from bll.formats import ai_convert
    from bll.formats import content as content_mod
    from bll.knowledge import doc_import

    stop = should_stop or (lambda: False)
    imp = doc_import.from_pptx(p, title=title)
    body = imp.page.body if imp.ok and imp.page is not None else ""
    pics = content_mod.read_content(p)
    images = list(pics.images) if pics.ok else []
    gaps: list[str] = []
    by_model = False
    if images:
        ready, why = model_ready(llm_cfg)
        if ready:
            only = content_mod.Content(path=str(p), kind="image", fmt="image", images=images, ok=True,
                                       method="PowerPoint 页上贴的图")
            text = ai_convert.extract_text(only, should_stop=stop)
            if stop():
                return Full(stopped=True)
            picked = text.text.replace("\r\n", "\n").strip() if text.ok else ""
            if picked:
                body = (body + "\n" if body else "") + "### 页上图片里的字\n" + picked
                by_model = True
            else:
                gaps.append(f"页上 {len(images)} 张图片里的字没认出来")
        elif body:
            gaps.append(f"页上 {len(images)} 张图片里的字没有进来：{why.rstrip('。')}")
        else:
            return Full(note=f"这份 PowerPoint 只有图片，{why}")
    gaps.extend(w for w in imp.warnings if not images)
    if not body.strip():
        return Full(note=imp.note or "这份 PowerPoint 里没读出字。")
    return Full(title=title, body=body.strip(), ok=True, by_model=by_model, industry=looks_like_standard(title),
                gaps=gaps)


# ---------------------------------------------------------------- 要点

def head_line(title: str) -> str:
    """要点那一页的开头一句（模型也看得到：这是哪份文件的要点）。

    2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——原先写「AI 按《X》整理的要点（原文存在参考资料
    「X」里，细节以原文为准）：」，新生成的改成这一句；库里已经存着的老要点页不迁移（没有代码按开头认要点页）。"""
    return f"《{title}》要点："


#: 原件里小数点后面断了一个空格（「< 2. 5m」，Word 排版常见）：回查时另备一份接起来的，不然模型写的「2.5」
#: 会被当成原文没有的数丢掉（2026-10-14 真跑：磨边那份最要紧的进料速度就这么没了）
_SPLIT_DECIMAL_RE = re.compile(r"(?<=\d)\.\s+(?=\d)")
#: 模型照提示词的格式说明把「一句话：」抄进了概述（2026-10-14 真跑两份都是）
_SUMMARY_LEAD_RE = re.compile(r"^(?:一句话|概述|摘要)\s*[：:]\s*")


def _numbers_ok(text: str, source: str) -> bool:
    from bll.formats.ai_convert import check_numbers

    joined = _SPLIT_DECIMAL_RE.sub(".", source)
    return not check_numbers([[text]], source if joined == source else source + "\n" + joined)


def _clean(text) -> str:
    from bll.ai.sanitize import sanitize_reply

    return " ".join(sanitize_reply(str(text or "")).split())


def build_body(obj: dict, source: str, title: str, conf: dict) -> tuple[str, int, int]:
    """模型回的那份 JSON → 要点正文。返回 (正文, 数字没过回查丢了几条, 超长去掉了几条)。正文空 = 没写成。"""
    dropped = cut = 0
    each = max(60, min(300, conf["summary_chars"] // 3))
    summary = _SUMMARY_LEAD_RE.sub("", _clean((obj or {}).get("summary")))[:200]
    if summary and not _numbers_ok(summary, source):
        summary, dropped = "", dropped + 1
    points: list[str] = []
    raw = (obj or {}).get("points")
    for item in raw if isinstance(raw, list) else []:
        text = _LEAD_RE.sub("", _clean(item)).strip()[:each]
        if not text or text in points:
            continue
        if not _numbers_ok(text, source):
            dropped += 1
            continue
        points.append(text)
    if len(points) > conf["max_points"]:
        cut += len(points) - conf["max_points"]
        points = points[:conf["max_points"]]
    if not points:
        return "", dropped, cut

    def render() -> str:
        return "\n".join([head_line(title), *([summary] if summary else []), *(f"- {p}" for p in points)])

    body = render()
    while len(body) > conf["summary_chars"] and len(points) > 1:
        points.pop()
        cut += 1
        body = render()
    if len(body) > conf["summary_chars"] and summary:
        summary = ""
        body = render()
    return body, dropped, cut


def _reason(exc: Exception) -> str:
    """模型那头的错说成一句人话：`LlmError` 本身就是中文原因；别的只进日志。"""
    from bll.ai.llm_client import LlmError

    if isinstance(exc, LlmError):
        lines = str(exc).strip().splitlines()
        return (lines[0] if lines else "连不上模型服务").rstrip("。")
    print(f"[kb-digest] 问模型出错: {exc!r}", file=sys.stderr, flush=True)
    return "问模型时出错了"


def summarize(text: str, *, title: str, name: str = "", conf: dict | None = None, llm_cfg: dict | None = None,
              chat_fn=None, should_stop=None) -> Digest:
    """让模型写要点，过程序那一道。**会打网**，只在后台线程里调。永不抛。
    `chat_fn` 给测试用（不给 = `llm_client.chat`，这时先看模型配齐了没有）。"""
    conf = conf or settings()
    source = str(text or "").strip()
    if not source:
        return Digest(note="原文是空的")
    fn = chat_fn
    if fn is None:
        ready, why = model_ready(llm_cfg)
        if not ready:
            return Digest(note=why)
        from bll.ai.llm_client import chat as fn
    prompt = _PROMPT.format(max_points=conf["max_points"], chars=int(conf["summary_chars"] * 0.85),
                            name=name or title, text=source[:conf["source_chars"]])
    stop = should_stop or (lambda: False)
    try:
        # 流式：非流式时请求超时管的是整次生成（120 秒），长文件写要点会被它盖死（同看图那一条）
        result = fn([{"role": "user", "content": prompt}], cfg=llm_cfg, temperature=0.0, model=conf["model"],
                    thinking=False, should_stop=stop, stream_cb=lambda _piece: None)
    except Exception as exc:  # noqa: BLE001 - 模型那头的错只说原因
        return Digest(note=f"没问成模型（{_reason(exc)}）")
    if getattr(result, "stopped", False) or stop():
        return Digest(stopped=True)
    if getattr(result, "truncated", False):
        return Digest(note="模型写的要点被截断了")
    from bll.ai.llm_client import extract_json_object

    obj = extract_json_object(str(getattr(result, "content", "") or ""))
    if not isinstance(obj, dict):
        return Digest(note="模型这次没有按格式回答")
    body, dropped, cut = build_body(obj, source, title, conf)
    notes = []
    if dropped:
        notes.append(f"{dropped} 条要点里有原文里找不到的数字，没收")
    if cut:
        notes.append(f"要点超过 {conf['summary_chars']} 字，后面 {cut} 条没收")
    if len(source) > conf["source_chars"]:
        notes.append(f"原文 {len(source)} 字，要点只按前 {conf['source_chars']} 字写")
    if not body:
        return Digest(note="；".join(notes) or "模型没写出要点")
    return Digest(body=body, ok=True, note="；".join(notes))


# ---------------------------------------------------------------- 导一份 / 一批

def _status_said(pages: list[Page], by_model: bool) -> str:
    states = {p.status for p in pages}
    if states == {"confirmed"}:
        return "已生效"
    if by_model or states == {"pending"}:
        # 2026-10-15：「字是视觉模型认的」「确认之前不会发给 AI」都删了（铁律 12 延伸）；没有权限是原因，照说
        return "都是待确认" if by_model else "没有「审核确认」权限，都是待确认"
    return "、".join(f"「{p.title}」{STATUS_ZH.get(p.status, p.status)}" for p in pages)


def _named_page(page) -> str:
    return f"「{page.title}」（编号 {page.db_id}）"


def _known_said(out: Outcome, match, *, healed: bool = False, note: str = "", heal: bool = True) -> Outcome:
    """认上了已有的页、这一回一页都不另存：「「X」：已有「T」（编号 N），补上了原件，没有再导。」；
    AI 那条路（`heal=False`）只说「「X」：已有「T」（编号 N）。」，一个字不写。"""
    shown = match.page
    out.ok = True
    out.page_ids = [p.db_id for p in match.pages if p.db_id is not None]
    if not heal:
        out.said = f"「{out.name}」：已有{_named_page(shown)}。"
        return out
    out.said = f"「{out.name}」：已有{_named_page(shown)}，{'补上了原件，' if healed else ''}没有再导。" + note
    return out


def _known(conn, owner: str, sha: str, name: str):
    """认法 ①②③（读全文之前就认得出的那三条，`originals.match_existing`）。返回 (认上的那一份或 None, 读库出错时那一句)。"""
    from bll.knowledge import originals

    return originals.match_existing(conn, owner=owner, sha=sha, name=name,
                                    steps=(originals.FINGERPRINT, originals.ORIGINAL, originals.FILENAME))


def _same_text(conn, out: Outcome, match, path: str, *, sha: str, ref: str, full: "Full", owner: str,
               updated_by: str, conf: dict, llm_cfg, chat_fn, stop, folder_id, digest: bool = True,
               customer: str = "") -> Outcome:
    """认法 ④（同 slug 的参考资料页、没原件、全文逐字相同）：补上原件；它还没有要点的照补一页要点
    （`digest=False`——知识库引导里「只存全文」的那几类——不补）。"""
    from bll.knowledge import classify, originals

    page = match.page
    healed, note, fid = originals.heal(conn, match, path, name=out.name, sha=sha, updated_by=updated_by)
    parts = [f"已有{_named_page(page)}"]
    if healed:
        parts.append("补上了原件")
    summary = None
    if digest and not (is_industry(page) or is_internal_standard(page)):
        have, why = store.find_by_slug(conn, owner, slugify(f"{page.title}-要点"))
        _settle(conn)
        if not why and have is None and not stop():
            got = summarize(full.body, title=page.title, name=out.name, conf=conf, llm_cfg=llm_cfg,
                            chat_fn=chat_fn, should_stop=stop)
            if got.stopped or stop():
                out.stopped = True
            elif got.ok:
                status = "pending" if full.by_model else "confirmed"
                summary = Page(slug=slugify(f"{page.title}-要点"), title=f"{page.title}（要点）", body=got.body,
                               kind=SUMMARY_KIND, feature="any", layout="any", stage="global", priority=2,
                               owner=owner, status=status, source_ref=ref, file_id=fid,
                               customer=str(customer or "").strip())
                ok, _said = store.add_page(conn, summary, updated_by=updated_by)
                if not ok:
                    summary = None
    out.ok = True
    out.page_ids = [p.db_id for p in match.pages if p.db_id is not None]
    if summary is not None:
        shelf = classify.load(conn)
        target = folder_id if folder_id else (shelf.folder_of(page) if shelf.ok else 0)
        classify.label_new(conn, [summary], folder_id=target, orig_sha256=sha if fid is not None else "",
                           orig_name=out.name if fid is not None else "", updated_by=updated_by)
        out.saved, out.new_ids = 1, [summary.db_id]
        out.page_ids.insert(0, summary.db_id)
        out.original_id = fid
        parts.append(f"记下了要点{_named_page(summary)}")
    else:
        out.original_id = fid
        parts.append("没有再导")
    out.said = f"「{out.name}」：" + "，".join(parts) + "。" + note
    return out


def _import_archive(conn, path: str, name: str, **kw) -> Outcome:
    """一个压缩包：拆开（`bll.archive.expand_paths`），里面每一份照 `import_item` 导，几份的结果并成一条。
    解不开的说为什么；包里套得太深、解不开的那几个不导（原因在头一句里）。"""
    from bll import archive

    exp = archive.expand_paths([path], names={path: name})
    out = Outcome(name=name)
    if not exp.unpacked:
        out.said = exp.said or f"「{name}」是压缩包，没解开。"
        return out
    saids = [exp.said]
    stop = kw.get("should_stop") or (lambda: False)
    for member in exp.files:
        if member in exp.failed or archive.kind_of(member):
            continue
        if stop():
            out.stopped = True
            saids.append(f"「{name}」里后面的停下了，没有存。")
            break
        got = import_item(conn, Item(name=Path(member).name, path=member), **kw)
        saids.append(got.said)
        out.ok = out.ok or got.ok
        out.page_ids += got.page_ids
        out.new_ids += got.new_ids
        out.saved += got.saved
        if out.original_id is None:
            out.original_id = got.original_id
        if got.stopped or got.db_failed:
            out.stopped, out.db_failed = got.stopped, got.db_failed
            break
    out.said = " ".join(s for s in saids if s)
    return out


def import_item(conn, item: Item, *, owner: str = "", updated_by: str = "", conf: dict | None = None,
                llm_cfg: dict | None = None, chat_fn=None, should_stop=None, cfg: dict | None = None,
                industry: bool | None = None, folder_id: int | None = None, heal: bool = True,
                internal: bool | None = None, digest: bool = True, customer: str = "") -> Outcome:
    """导一份：取到本机 → 认导没导过 → 读全文 → 写要点 → 存两页 → 登记原件、放进文件夹（文件头口径 ①～⑥）。永不抛。
    `industry`：True = 拖进「行业通识」页签的，一律存成行业通识、不写要点；None = 认出是标准的才算（见文件头）。
    `folder_id`（2026-11-08）：新存的页放进这个文件夹（树上选中的那一格；不给 = 未分类；和页不在一棵树上的也是未分类）。
    `heal`（2026-11-08）：认上了已有的页（`originals.match_existing` 那四条）就补上它缺的原件 / 要点；AI 那条路传 False——
    认上了只报「已有「T」（编号 N）」、一个字不写（补原件、补要点是改已有的，留给人再拖一次或在编辑小窗里补）。
    下面三格是知识库引导（2026-11-22，`bll/knowledge/guide.py`）按资料的类目给的，不给 = 原来的行为：
    `internal`：True = 这一类就是厂里的内控标准，不看标题一律存成内控标准（不写要点）；None = 标题像才算。
    `digest`：False = 只存全文那一页、不写要点（作业指导书、检测报告这类问到才查的——要点按「应带」整页带进每一次提示词，
    一次只带约 3000 字，放多了互相挤）。`customer`：这一份是某一家客户的，两页都记上这家——要点只在提到这家时才带。"""
    from bll.knowledge import classify, originals

    name = item.name or Path(item.path).name or "文件"
    out = Outcome(name=name)
    stop = should_stop or (lambda: False)
    conf = conf or settings(cfg)

    def stopped() -> Outcome:
        out.stopped, out.said = True, f"「{name}」停下了，没有存。"
        return out

    path, why = _local_path(conn, item)
    if not path:
        out.said = f"「{name}」没导入：{why}"
        return out
    from bll import archive

    if archive.kind_of(path):
        # 压缩包（2026-11-18）：拆开，里面每一份各导一份，结果并成这一条（取件只取这一次）
        return _import_archive(conn, path, name, owner=owner, updated_by=updated_by, conf=conf, llm_cfg=llm_cfg,
                               chat_fn=chat_fn, should_stop=stop, cfg=cfg, industry=industry, folder_id=folder_id,
                               heal=heal, internal=internal, digest=digest, customer=customer)
    customer = str(customer or "").strip()
    try:
        sha = originals.content_sha(path)          # 整份内容只算一遍：指纹是它的前 12 位
    except OSError as exc:
        print(f"[kb-digest] 读不出 {path}: {exc!r}", file=sys.stderr, flush=True)
        out.said = f"「{name}」没导入：读不出这份文件。"
        return out
    ref = source_ref_of(name, sha[:12])
    match, why = _known(conn, owner, sha, name)
    _settle(conn)
    if why:
        out.said, out.db_failed = f"「{name}」没导入：{why}", True
        return out
    if match is not None and match.how == originals.FILENAME:
        # ③ 只凭来历里的文件名认上：只补原件、不另存、不写要点（要「维护知识库」，自己的页不要；没有就只说已有）
        healed, note, fid = originals.heal(conn, match, path, name=name, sha=sha, updated_by=updated_by) \
            if heal else (False, "", None)
        out.original_id = fid
        return _known_said(out, match, healed=healed, note=note, heal=heal)
    found = list(match.pages) if match is not None else []
    have_summary = next((p for p in found if p.kind == SUMMARY_KIND), None)
    have_full = next((p for p in found if p.kind == REFERENCE_KIND), None)
    complete = (have_full is not None and (is_industry(have_full) or is_internal_standard(have_full))) or \
        (have_summary is not None and have_full is not None)
    if found and (complete or not heal):
        if not heal:
            return _known_said(out, match, heal=False)
        healed, note, fid = originals.heal(conn, match, path, name=name, sha=sha, updated_by=updated_by)
        out.ok, out.original_id = True, fid
        mended = "补上了原件，" if healed else ""
        if have_full is not None and (is_industry(have_full) or is_internal_standard(have_full)):
            # 早就存成了行业通识 / 内控标准（拖进行业通识、或认出是标准）：这两种不写要点，全文那一页在就算导过
            out.page_ids = [have_full.db_id]
            word = INDUSTRY_DOC_KIND if is_industry(have_full) else INTERNAL_DOC_KIND
            out.said = f"「{name}」导入过了（编号 {have_full.db_id}，{word}），{mended}没有再导。" + note
        else:
            out.page_ids = [have_summary.db_id, have_full.db_id]
            out.said = f"「{name}」导入过了（编号 {have_summary.db_id}、{have_full.db_id}），{mended}没有再导。" + note
        return out
    if stop():
        return stopped()
    full = read_full(path, name, should_stop=stop, cfg=cfg, llm_cfg=llm_cfg)
    if full.stopped or stop():
        return stopped()
    if not full.ok:
        out.said = f"「{name}」没导入：{full.note}"
        return out
    if not found:
        # ④ 认这一份要存成新页时真会用的 slug（照标题起的），也认 `doc_import` 另起的那一个（「从文件导入」的老国标页按标准号起）
        same, why = originals.match_existing(conn, owner=owner, sha=sha, name=name, title=full.title, body=full.body,
                                             steps=(originals.SAME_TEXT,), slugs=(slugify(full.title), full.slug))
        _settle(conn)
        if why:
            out.said, out.db_failed = f"「{name}」没导入：{why}", True
            return out
        if same is not None:
            if not heal:
                return _known_said(out, same, heal=False)
            return _same_text(conn, out, same, path, sha=sha, ref=ref, full=full, owner=owner, updated_by=updated_by,
                              conf=conf, llm_cfg=llm_cfg, chat_fn=chat_fn, stop=stop, folder_id=folder_id,
                              digest=digest, customer=customer)
    # 全文那一页早就在、存的是公司知识：这一回不另存一份行业通识（要放过去，在列表上右键挪）
    as_industry = have_full is None and (bool(industry) or (industry is None and full.industry))
    if as_industry:
        # 认出是标准、要存进「行业通识」，而这个人的岗位用不了那一段（2026-11-08 终审）：不导，说一句。原先照存——
        # 只用得了「公司知识」的人往公司知识拖一份封面认得出的国标，它就悄悄落进了他看不见、改不了的那一页签
        refused = industry_refusal()
        if refused:
            out.said = STANDARD_REFUSED_SAID.format(name=name, why=refused)
            return out
    # 标题像厂里的内控标准（2026-11-08，`model.looks_like_internal`）：存成内控标准、公司共享、**不写要点**——它只给收件箱
    # 比客户加工要求、给对话按问题检索；写一页「应带」的要点会把检验指标整页带进每一次转合同的提示词
    as_internal = (have_full is None and not as_industry and not industry
                   and (bool(internal) or (internal is None and looks_like_internal(full.title))))
    digest_got = None
    if digest and have_summary is None and not as_industry and not as_internal:
        digest_got = summarize(full.body, title=full.title, name=name, conf=conf, llm_cfg=llm_cfg,
                               chat_fn=chat_fn, should_stop=stop)
        if digest_got.stopped or stop():
            return stopped()

    status = "pending" if full.by_model else "confirmed"
    saved: list[tuple[str, Page]] = []
    if have_full is None:
        page = Page(slug=slugify(full.title), title=full.title, body=full.body, kind=REFERENCE_KIND,
                    feature="any", layout="any", stage="global", doc_kind=REFERENCE_DOC_KIND, priority=2,
                    owner=owner, status=status, source_ref=ref, file_id=item.file_id, customer=customer)
        if as_industry:
            tag_industry(page)
        elif as_internal:
            tag_internal(page)
        ok, said = store.add_page(conn, page, updated_by=updated_by)
        if not ok:
            out.said, out.db_failed = f"「{name}」没导入：{said}", True
            return out
        saved.append((INDUSTRY_DOC_KIND if as_industry else (INTERNAL_DOC_KIND if as_internal else "参考资料"), page))
    summary_said = ""
    if digest_got is not None and digest_got.ok:
        page = Page(slug=slugify(f"{full.title}-要点"), title=f"{full.title}（要点）", body=digest_got.body,
                    kind=SUMMARY_KIND, feature="any", layout="any", stage="global", priority=2,
                    owner=owner, status=status, source_ref=ref, file_id=item.file_id, customer=customer)
        ok, said = store.add_page(conn, page, updated_by=updated_by)
        if ok:
            saved.insert(0, ("要点", page))
        else:
            summary_said = f"要点没存进去：{said.rstrip('。')}"
    elif digest_got is not None:
        summary_said = "要点没写成"          # 没写成的原因只记在 note 里（2026-10-15：讲 AI 那一步的话不上屏）

    # 先存页、后登记原件（计划第二节）：页存成了才登记，页存不进去就不留孤儿行；原件没存成，页照在、说一句
    new_pages = [p for _w, p in saved if p.db_id is not None]
    mend = [p for p in (match.missing if match is not None else []) if p.db_id is not None]
    orig_note = ""
    fid = None
    if new_pages or mend:
        fid, orig_note = originals.register(conn, path, name=name, sha=sha)
    attached = False
    if fid is not None:
        if new_pages:
            n, _said = store.set_file(conn, [p.db_id for p in new_pages], fid, gate=False)
            attached = n > 0
        if mend:
            originals.attach(conn, mend, fid, sha256=sha, name=name, gate=False, updated_by=updated_by)
    if new_pages:
        classify.label_new(conn, new_pages, folder_id=folder_id or 0, orig_sha256=sha if attached else "",
                           orig_name=name if attached else "", updated_by=updated_by)
    out.original_id = fid
    out.ok, out.saved = bool(saved), len(saved)
    out.page_ids = [p.db_id for _w, p in saved if p.db_id is not None]
    out.new_ids = list(out.page_ids)
    parts = [f"{word}「{p.title}」（编号 {p.db_id}）" for word, p in saved]
    tail: list[str] = []
    if have_full is not None:
        tail.append(f"参考资料早就在（编号 {have_full.db_id}）")
    if have_summary is not None:
        tail.append(f"要点早就在（编号 {have_summary.db_id}）")
    if summary_said:
        tail.append(summary_said)
    # 写成了的要点另带的那几句（几条数字没过回查、超长去掉几条、只按前 N 字写）2026-10-15 起不接（讲 AI 怎么写的）
    if full.clipped:
        tail.append("全文只读到了前面一截")
    tail.extend(g.rstrip("。") for g in full.gaps)
    if orig_note:
        tail.append(orig_note.rstrip("。"))
    head = f"「{name}」：记下了{'与'.join(parts)}，{_status_said([p for _w, p in saved], full.by_model)}" if parts \
        else f"「{name}」：没有新记下的页"
    out.said = head + ("；" + "；".join(tail) if tail else "") + "。"
    return out


def import_all(conn, items: list[Item], *, owner: str = "", updated_by: str = "", viewer: str | None = None,
               progress=None, should_stop=None, llm_cfg: dict | None = None, chat_fn=None,
               cfg: dict | None = None, industry: bool | None = None, folder_id: int | None = None,
               heal: bool = True, internal: bool | None = None, digest: bool = True,
               customer: str = "") -> list[Outcome]:
    """一批文件挨个导。`progress(第几份, 共几份, 文件名)` 在开始导每一份之前调。停下来（口径 ④）或库那边出错
    （口径 ⑥）就不再往后，剩下几份说一句。存进了页就把本机快照刷成库里现在的样子（转格式与核对只读快照）；
    `viewer` 是快照按谁取（他自己的个人页也在快照里），不给 = 现在登录的人。`folder_id` / `heal` 原样交给每一份
    （`import_item`）。永不抛。"""
    conf = settings(cfg)
    stop = should_stop or (lambda: False)
    outs: list[Outcome] = []
    for i, item in enumerate(items, start=1):
        if stop():
            break
        if progress is not None:
            progress(i, len(items), item.name)
        got = import_item(conn, item, owner=owner, updated_by=updated_by, conf=conf, llm_cfg=llm_cfg,
                          chat_fn=chat_fn, should_stop=stop, cfg=cfg, industry=industry, folder_id=folder_id,
                          heal=heal, internal=internal, digest=digest, customer=customer)
        outs.append(got)
        if got.stopped or got.db_failed:
            break
    left = len(items) - len(outs)
    if left:
        outs.append(Outcome(name="", said=(f"后面 {left} 份没有整理。" if outs else f"{left} 份文件没有整理。")))
    if any(o.saved for o in outs):
        from bll.knowledge.sources import current_owner_name, refresh_snapshot

        try:
            ok, said = refresh_snapshot(conn, current_owner_name() if viewer is None else viewer)
        except Exception as exc:  # noqa: BLE001 - 快照没刷成不该把导入的结果吞掉
            print(f"[kb-digest] 刷快照出错: {exc!r}", file=sys.stderr, flush=True)
            ok, said = False, "本机快照没刷成。"
        if not ok and said:
            outs.append(Outcome(name="", said=said))
    return outs
