"""知识库引导：一家厂该往知识库里放哪几类资料、各放哪儿、放进去有什么用，现在有了哪几类（2026-11-22）。

用户原话：「给知识库加一个引导。现在来看很多用户根本不知道要放什么文件和内容进什么库。需要有一个让明言助手对他们
进行输入引导的流程。至于输入什么文件为好，去做一个调查，参考市面上其他为工厂服务的RAG。」
调查在 `docs/知识库引导调研/reports/`；这里是引导要用的三样确定性的东西，明言AI 只管照它问、把文件交过来
（工具在 `bll/ai/kb_guide_tools.py`，工作模式「知识库引导」在 `bll/ai/work_modes.py`）：

1. **资料类目清单**（`catalog()`）：随程序发的 `config/knowledge_guide.example.yaml`——每一类叫什么、厂里通常叫它什么、
   放哪儿（公司知识 / 行业通识 / 内控标准，或者根本不放知识库而是 AI 规矩、归一词典、设备参数、价目表、资源页……）、
   放进去之后明言大脑拿它干什么、怎么问、没有成文的怎么办。清单是配置（铁律 4），数据盘上放一份 `knowledge_guide.yaml`
   可以按 key 改某一类、加一类、停一类（`disabled`）；模板垫底，新版本加的类目老机器上也在。
   清单里只写每家玻璃深加工厂都适用的（随包发的东西不写哪一家的名字）。
2. **现在有了哪几类**（`coverage()`）：零模型。一类算「已有」的凭据按先后——引导里放进这一类的页（`placed`，记在引导自己的
   那一行里）、放在这一类文件夹里的页、照清单 `detect` 认得出的页（行业通识标签、内控标准标签、页的类型、slug、标题里的词）；
   不存知识页的几类问各自的库（AI 规则几条、归一词典几条、设备参数填了几格、价目表几本、规则样本几份）。
   认页只凭标题与标签，**认不准只会多认或少认一类「已有」，不改任何数据**；厂里说「没有这类资料」「以后再说」记在同一行里。
3. **把东西放进一类**（`put_files()` / `put_text()`）：文件走拖进「公司知识」那一条（`doc_digest.import_all`，`heal=False`：
   认上已经导过的只报「已有」、一个字不写），按这一类定——存成行业通识、存成内控标准、只存全文不写要点（`carry: retrieve`，
   问到才检索；要点按「应带」整页带进每一次提示词，一次只带约 3000 字，放多了互相挤）、绑定客户（要点只在提到这家时带）、
   放进这一类的文件夹（文件夹不在、这个人又建不了就落「未分类」）。口述的记成一页待确认的知识（同 `kb_page_propose`：
   确认之前不发给 AI），`confirm=True`（确认卡点过了）才当场生效、还要「审核确认」权限。

引导自己的状态存 `form_drafts` 一行（`form_key = "kb-guide"`、`order_id` 空，零 DDL；公司共享——今天这个人答了几类，
明天另一个人接着答）：`{"marks": {类: {status, note, by, at}}, "placed": {类: [页编号…]}}`。读—改—写，后写的赢。

这里说出去的话（放没放成、记没记下）会印在对话的工具条上：只说结果与原因（铁律 12）。纯 bll、零 Qt。
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field

_LOG = logging.getLogger(__name__)

#: 引导自己的那一行（`form_drafts.form_key`）
FORM_KEY = "kb-guide"
FORM_TITLE = "知识库引导"

DEST_PAGES = "pages"
DEST_INDUSTRY = "industry"
DEST_INTERNAL = "internal"
#: 存成知识页的三种去处
PAGE_DESTS = (DEST_PAGES, DEST_INDUSTRY, DEST_INTERNAL)
#: 不存成知识页的去处 → 摆给人看的名字（清单里 `dest` 只认这几个与上面三个）
ELSEWHERE = {
    "rules": "AI 规矩",
    "normalize": "归一词典",
    "plant": "设备参数",
    "pricing": "价目表",
    "samples": "规则样本",
    "inbox": "审单检查项",
    "orders": "资源（订单文件夹）",
    "customers": "客户",
    "company": "本厂资料",
    "memory": "用户记忆",
}
DEST_ZH = {DEST_PAGES: "公司知识", DEST_INDUSTRY: "行业通识", DEST_INTERNAL: "公司知识（标成内控标准）", **ELSEWHERE}

#: 一类的页怎么带进回答：summary = 另写一页要点、每个功能都带；retrieve = 只存全文，问到才检索
CARRY_SUMMARY = "summary"
CARRY_RETRIEVE = "retrieve"
CARRY_ZH = {CARRY_SUMMARY: "另写一页要点，每次都带上", CARRY_RETRIEVE: "只存全文，问到才查"}

#: 一类现在的样子
HAVE = "have"
MISSING = "missing"
NONE = "none"            # 厂里说没有这类资料
LATER = "later"          # 以后再说
ELSE = "elsewhere"       # 不放知识库、也数不出来的那几类（只告诉人放哪儿）
UNKNOWN = "unknown"      # 读不出来
HIDDEN = "hidden"        # 这个岗位用不了那一段
MARKS = {NONE: "厂里说没有", LATER: "以后再说"}
#: 不存知识页、但数得出来的那几种去处（`_PROBES`）
COUNTED_ELSEWHERE = ("rules", "normalize", "plant", "pricing", "samples")

#: 口述记成的那一页，来历那一格
TEXT_REF = "知识库引导里记下的"
_SUMMARY_TAIL = "（要点）"
#: 口述那一页能用的类型（`model.KNOWLEDGE_KINDS` 里人写得出的三种）
_TEXT_KINDS = ("doc", "case", "profile")


@dataclass(frozen=True)
class Category:
    key: str
    name: str
    batch: int = 2
    #: 是什么、厂里通常叫它什么
    what: str = ""
    examples: tuple = ()
    dest: str = DEST_PAGES
    #: 存成知识页时放进哪个文件夹（「设备与工艺/作业指导书」）；空 = 未分类
    folder: str = ""
    carry: str = CARRY_RETRIEVE
    #: 口述记成一页时的类型与适用（doc / case / profile；any / quote …）
    kind: str = "doc"
    feature: str = "any"
    #: 放进去之后明言大脑拿它干什么
    use: str = ""
    #: 怎么问
    ask: str = ""
    #: 没有成文的怎么办
    no_file: str = ""
    #: 不存知识页的：放哪儿、怎么放
    where: str = ""
    #: 这一类是某一家客户的：放的时候要说是哪一家（要点只在提到这家时才带）
    needs_customer: bool = False
    detect: dict = field(default_factory=dict)

    @property
    def is_page(self) -> bool:
        return self.dest in PAGE_DESTS

    @property
    def section(self) -> str:
        """这一类的页在哪棵树上（`classify.SECTIONS`）。"""
        return "industry" if self.dest == DEST_INDUSTRY else "pages"

    @property
    def counted(self) -> bool:
        """算不算进「几类里有了几类」：存知识页的，和数得出来的那几种去处。"""
        return self.is_page or self.dest in COUNTED_ELSEWHERE


@dataclass
class Cover:
    """一类现在的样子。"""

    category: Category
    state: str = MISSING
    #: 已有的那几份（标题，去掉「（要点）」、去重，新的在前）
    titles: list = field(default_factory=list)
    #: 其中待确认的几份
    pending: int = 0
    #: 不存知识页的那几类数出来几条
    count: int | None = None
    #: 厂里的回答（`marks` 里那一格）
    mark: dict = field(default_factory=dict)
    #: 读不出来 / 用不了时那一句
    said: str = ""

    def text(self) -> str:
        """「现在」那一格：一句话。"""
        cat = self.category
        if self.state == HIDDEN:
            return self.said or "这个岗位用不了这一段"
        if self.state == UNKNOWN:
            return self.said or "读不出来"
        if self.state == ELSE:
            return f"不放知识库，放「{DEST_ZH.get(cat.dest, cat.dest)}」"
        if self.state == HAVE:
            if not cat.is_page:
                return f"已有 {self.count} {_UNIT.get(cat.dest, '条')}"
            shown = "、".join(f"「{t}」" for t in self.titles[:5])
            more = f"等 {len(self.titles)} 份" if len(self.titles) > 5 else f"{len(self.titles)} 份"
            tail = f"（其中 {self.pending} 份待确认）" if self.pending else ""
            return f"已有 {more}：{shown}{tail}"
        if self.state in MARKS:
            who = str(self.mark.get("by") or "")
            at = str(self.mark.get("at") or "")[:10]
            note = str(self.mark.get("note") or "")
            tail = "，".join(x for x in (who, at) if x)
            return MARKS[self.state] + (f"（{tail}）" if tail else "") + (f"：{note}" if note else "")
        return "还没有"


_UNIT = {"rules": "条本厂规则", "normalize": "条", "plant": "格", "pricing": "本", "samples": "份"}


# ---------------------------------------------------------------- 清单

def _text(v) -> str:
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


def _fold(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


def _strs(raw) -> tuple:
    if isinstance(raw, str):
        raw = re.split(r"[、,，;；\n]+", raw)
    return tuple(t for t in (_text(x) for x in (raw or ())) if t)


def _category(raw) -> Category | None:
    if not isinstance(raw, dict):
        return None
    key, name = _text(raw.get("key")), _text(raw.get("name"))
    if not key or not name:
        return None
    dest = _text(raw.get("dest")) or DEST_PAGES
    if dest not in DEST_ZH:
        _LOG.warning("知识库引导：类目「%s」的 dest「%s」不认得，这一类没有用上", key, dest)
        return None
    try:
        batch = 1 if int(raw.get("batch") or 2) <= 1 else 2
    except (TypeError, ValueError):
        batch = 2
    carry = _text(raw.get("carry")) or CARRY_RETRIEVE
    kind = _text(raw.get("kind")) or "doc"
    detect = raw.get("detect") if isinstance(raw.get("detect"), dict) else {}
    return Category(key=key, name=name, batch=batch, what=_text(raw.get("what")), examples=_strs(raw.get("examples")),
                    dest=dest, folder=_text(raw.get("folder")),
                    carry=carry if carry in CARRY_ZH else CARRY_RETRIEVE,
                    kind=kind if kind in _TEXT_KINDS else "doc", feature=_text(raw.get("feature")) or "any",
                    use=_text(raw.get("use")), ask=_text(raw.get("ask")), no_file=_text(raw.get("no_file")),
                    where=_text(raw.get("where")), needs_customer=raw.get("needs_customer") is True,
                    detect=dict(detect))


def _raw_config(cfg: dict | None) -> tuple[dict, dict]:
    """(随程序发的模板, 数据盘上那一份)。读不出的一边当空。"""
    from bll import config as _cfg

    try:
        template = _cfg.load_template_yaml("knowledge_guide")
    except Exception:  # noqa: BLE001 - 模板读坏不该让引导崩
        template = {}
    if cfg is None:
        try:
            cfg = _cfg.load_knowledge_guide_config()
        except Exception:  # noqa: BLE001
            cfg = {}
    return (template if isinstance(template, dict) else {}), (cfg if isinstance(cfg, dict) else {})


def catalog(cfg: dict | None = None) -> list[Category]:
    """资料类目清单：模板垫底，数据盘那一份按 key 盖上去（改一类、加一类），`disabled` 里的不要。
    先第一批、后第二批，同一批照清单里的先后。`cfg` 给了就拿它当数据盘那一份（测试用）。"""
    template, user = _raw_config(cfg)
    merged: dict[str, dict] = {}
    for source in (template, user):
        for raw in source.get("categories") or ():
            if isinstance(raw, dict) and _text(raw.get("key")):
                key = _text(raw.get("key"))
                merged[key] = {**merged.get(key, {}), **raw}
    off = set(_strs(user.get("disabled")))
    cats = [c for c in (_category(raw) for key, raw in merged.items() if key not in off) if c is not None]
    return sorted(cats, key=lambda c: c.batch)          # sorted 是稳定的：同一批照清单里的先后


def avoid_list(cfg: dict | None = None) -> list[str]:
    """别往知识库里放的那几样（清单里的 `avoid`，数据盘那一份写了就用它的）。"""
    template, user = _raw_config(cfg)
    return list(_strs(user.get("avoid") or template.get("avoid")))


def find(key, cats: list[Category] | None = None) -> Category | None:
    """按 key 或名字找一类（名字不分全角半角、空白、大小写）。

    模型常拿短名字来问（真跑时问的是「设备参数」「归一词典」，清单上的名字是「设备参数（每台设备能做多大、多厚）」、
    去处才叫归一词典）：逐字对不上时再认两样——名字去掉括号里那一截之后相等或以它开头的、去处的叫法正是它的；
    **恰好对上一类才算**，对上几类当没找到（不替人挑）。"""
    want = _fold(key)
    if not want:
        return None
    cats = catalog() if cats is None else cats
    for c in cats:
        if _fold(c.key) == want or _fold(c.name) == want:
            return c
    loose = [c for c in cats if _fold(_bare_name(c.name)) == want]
    if not loose:
        loose = [c for c in cats if len(want) >= 2 and _fold(c.name).startswith(want)]
    if not loose:
        loose = [c for c in cats if _fold(DEST_ZH.get(c.dest, "")) == want]
    return loose[0] if len(loose) == 1 else None


def _bare_name(name: str) -> str:
    """名字去掉括号里的那一截：「设备参数（每台设备能做多大、多厚）」→「设备参数」。"""
    import re

    return re.sub(r"[（(][^（）()]*[）)]", "", str(name or "")).strip()


# ---------------------------------------------------------------- 引导自己的那一行

def read_state(conn) -> dict:
    """引导的状态：{"marks": {...}, "placed": {...}}。没有、读坏了都当空的；库读不成照抛（调用方说原因）。"""
    row = conn.execute("SELECT values_json FROM form_drafts WHERE form_key = ? AND order_id IS NULL",
                       (FORM_KEY,)).fetchone()
    state: dict = {"marks": {}, "placed": {}}
    if row is None:
        return state
    try:
        raw = json.loads(row["values_json"] or "{}")
    except (TypeError, ValueError):
        return state
    if isinstance(raw, dict):
        if isinstance(raw.get("marks"), dict):
            state["marks"] = {str(k): dict(v) for k, v in raw["marks"].items() if isinstance(v, dict)}
        if isinstance(raw.get("placed"), dict):
            state["placed"] = {str(k): [int(i) for i in v if str(i).lstrip("-").isdigit()]
                               for k, v in raw["placed"].items() if isinstance(v, (list, tuple))}
    return state


def _save_state(conn, state: dict) -> None:
    from bll import clock

    payload = json.dumps(state, ensure_ascii=False)
    now = clock.now_str()
    row = conn.execute("SELECT id FROM form_drafts WHERE form_key = ? AND order_id IS NULL", (FORM_KEY,)).fetchone()
    if row is None:
        conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at) VALUES(?,?,?,?,?)",
                     (FORM_KEY, None, FORM_TITLE, payload, now))
    else:
        conn.execute("UPDATE form_drafts SET values_json = ?, updated_at = ? WHERE id = ?",
                     (payload, now, int(row["id"])))
    conn.commit()


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - 连接已断 / 测试替身没有这个方法
        pass


def note_placed(conn, key: str, page_ids) -> None:
    """引导里放进这一类的那几页记一笔（认「已有」的第一样凭据）；这一类原先记着「没有」「以后再说」的清掉。
    记不上只进运行记录——页已经存进去了，少记一笔最多是这一类靠标题再认一遍。"""
    ids = [int(i) for i in page_ids or () if i is not None]
    if not ids:
        return
    try:
        state = read_state(conn)
        kept = [i for i in state["placed"].get(key, []) if i not in ids]
        state["placed"][key] = (kept + ids)[-200:]
        state["marks"].pop(key, None)
        _save_state(conn, state)
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        _LOG.warning("知识库引导：放进「%s」的页没记上：%s: %s", key, type(exc).__name__, exc)


def mark(conn, cat: Category, status: str, *, note: str = "", by: str = "") -> tuple[bool, str]:
    """记厂里对这一类的回答：none 没有这类资料 / later 以后再说 / clear 清掉记号。回 (成没成, 那一句)。"""
    from bll import clock, errtext

    status = _text(status).lower()
    status = {"没有": NONE, "厂里没有": NONE, "以后再说": LATER, "先放着": LATER, "清掉": "clear", "取消": "clear"}.get(
        status, status)
    if status not in (NONE, LATER, "clear"):
        return False, "status 只认 none（厂里没有这类资料）/ later（以后再说）/ clear（清掉记号），没有记。"
    try:
        state = read_state(conn)
        if status == "clear":
            had = state["marks"].pop(cat.key, None)
            if had is None:
                return True, f"「{cat.name}」本来就没有记号。"
            _save_state(conn, state)
            return True, f"已清掉「{cat.name}」的记号。"
        state["marks"][cat.key] = {"status": status, "note": _text(note)[:200], "by": _text(by)[:60],
                                   "at": clock.now_str()}
        _save_state(conn, state)
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, f"「{cat.name}」没记上：{errtext.said(exc)}"
    if status == NONE:
        return True, f"已记下：「{cat.name}」厂里没有成文的资料。"
    return True, f"已记下：「{cat.name}」先放着。"


# ---------------------------------------------------------------- 现在有了哪几类

def _kb_pages(conn) -> tuple[list, str]:
    """厂里自己的公司共享知识页（库里的 + 数据盘上知识文件里的；关掉的、规则、用户记忆、规则样本不算）。
    回 (页, 读不出时那一句)。

    **随程序发的页不算**（来源 shipped）：那是每家厂装上就有的样例，算进来新厂一打开引导就看到「已有 1 类」，
    而他一份都还没放过（2026-11-22 真跑照出来的）。"""
    from bll.knowledge import store
    from bll.knowledge.model import MEMORY_KIND, RULE_KIND, SAMPLE_KIND
    from bll.knowledge.sources import load_shipped

    got, why = store.list_pages(conn, owner="", rules=False, limit=5000)
    pages = [p for p in got if not p.owner and p.status != "hidden" and _own(p)]
    keys = {(p.owner, p.slug) for p in got}
    try:
        files, _problems = load_shipped()
    except Exception:  # noqa: BLE001 - 文件读不出就只看库里的
        files = []
    for p in files:
        if p.kind in (RULE_KIND, MEMORY_KIND, SAMPLE_KIND) or p.owner or p.status == "hidden" or not _own(p):
            continue
        if (p.owner, p.slug) not in keys:
            pages.append(p)
    return pages, why


def _own(page) -> bool:
    """是不是厂里自己的页（不是随程序发的）。"""
    return str(getattr(page, "source", "") or "") != "shipped"


def _fits(cat: Category, page) -> bool:
    """这一页能不能算这一类的（去处对得上）：行业通识的页只算行业通识那几类，内控标准同理。"""
    from bll.knowledge.model import is_industry, is_internal_standard

    if cat.dest == DEST_INDUSTRY:
        return is_industry(page)
    if is_industry(page):
        return False
    if cat.dest == DEST_INTERNAL:
        return is_internal_standard(page)
    return not is_internal_standard(page)


def _base_title(page) -> str:
    title = _text(getattr(page, "title", ""))
    return title[:-len(_SUMMARY_TAIL)].rstrip() if title.endswith(_SUMMARY_TAIL) else title


def _detected(cat: Category, page) -> bool:
    """照清单的 `detect` 认这一页是不是这一类的（只凭标签、类型、slug、标题里的词）。"""
    d = cat.detect or {}
    if cat.dest in (DEST_INDUSTRY, DEST_INTERNAL):
        return True                                   # 这两类凭标签认（`_fits` 已经判过）
    kinds = _strs(d.get("kind"))
    if kinds and page.kind in kinds:
        return True
    feature = _text(d.get("feature"))
    if feature and page.feature == feature:
        return True
    slugs = {_fold(s) for s in _strs(d.get("slug_any"))}
    if slugs and _fold(page.slug) in slugs:
        return True
    title = _fold(_base_title(page))
    return any(_fold(w) in title for w in _strs(d.get("title_any")) if _fold(w))


def _probe_rules(conn) -> int:
    from bll.knowledge.model import is_hard_rule, is_inbox_page
    from bll.rules import store as rules_store

    rows, why = rules_store.list_entries(conn, owner="", status="confirmed", limit=2000)
    if why:
        raise RuntimeError(why)
    return sum(1 for p in rows if not p.owner and not is_inbox_page(p) and not is_hard_rule(p))


def _probe_normalize(conn) -> int:
    from bll.store import normalize_dict

    return len(normalize_dict.list_entries(conn))


def _probe_plant(conn) -> int:
    """设备参数填了几格：问卷记下的 ∪ 工艺审核从知识库里读出来存着的那一份（两边同一格只算一次）。"""
    from bll.inbox import plant_answers, process_review

    _page, answered = plant_answers.latest(conn)
    keys = set(answered)
    try:
        record = process_review.stored(conn)
    except Exception:  # noqa: BLE001 - 存着的那一份读不出就只数问卷
        _rollback(conn)
        record = None
    if isinstance(record, dict) and isinstance(record.get("values"), dict):
        keys |= set(record["values"])
    return len(keys)


def _probe_pricing(conn) -> int:
    from bll.pricing import books

    return len(books.list_books(conn, admin=False))


def _probe_samples(conn) -> int:
    from bll.rules import samples

    rows, why = samples.list_samples(conn)
    if why:
        raise RuntimeError(why)
    return len(rows)


_PROBES = {"rules": _probe_rules, "normalize": _probe_normalize, "plant": _probe_plant,
           "pricing": _probe_pricing, "samples": _probe_samples}


def coverage(conn, cats: list[Category] | None = None, *, hidden_sections=None) -> tuple[list[Cover], str]:
    """每一类现在的样子，照清单的先后。回 (每一类, 公司库读不出时那一句)。
    `hidden_sections`：{段: 那一句}——这个岗位用不了的那一段（公司知识 / 行业通识），那几类只说用不了、不列标题。"""
    from bll import errtext
    from bll.knowledge import classify

    cats = catalog() if cats is None else cats
    hidden_sections = dict(hidden_sections or {})
    pages, why = _kb_pages(conn)
    try:
        state = read_state(conn)
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        state = {"marks": {}, "placed": {}}
        why = why or f"引导的记录读不出来：{errtext.said(exc)}"
    by_id = {p.db_id: p for p in pages if p.db_id is not None}
    try:
        shelf = classify.load(conn)
    except Exception:  # noqa: BLE001 - 分类读不出就不按文件夹认
        shelf = None
    taken: set = set()                                 # 已经算进某一类的页（`id`）
    found: dict[str, list] = {c.key: [] for c in cats}

    def take(cat: Category, page) -> None:
        if page.id in taken or not _fits(cat, page):
            return
        taken.add(page.id)
        found[cat.key].append(page)

    page_cats = [c for c in cats if c.is_page and c.section not in hidden_sections]
    # ① 引导里放进这一类的；② 放在这一类文件夹里的；③ 照 detect 认的（一页只算进先认上它的那一类）
    for cat in page_cats:
        for pid in state["placed"].get(cat.key, []):
            page = by_id.get(pid)
            if page is not None:
                take(cat, page)
    if shelf is not None and getattr(shelf, "ok", False):
        for cat in page_cats:
            parts, bad = classify.split_path(cat.folder) if cat.folder else ((), "")
            fid = shelf.resolve_path(cat.section, parts) if parts and not bad else None
            if not fid:
                continue
            under = shelf.subtree(fid)
            for page in pages:
                if classify.section_of(page) == cat.section and shelf.folder_of(page) in under:
                    take(cat, page)
    for cat in page_cats:
        for page in pages:
            if page.id not in taken and _fits(cat, page) and _detected(cat, page):
                take(cat, page)

    out: list[Cover] = []
    for cat in cats:
        cover = Cover(category=cat, mark=dict(state["marks"].get(cat.key) or {}))
        marked = str(cover.mark.get("status") or "")
        if cat.is_page:
            if cat.section in hidden_sections:
                cover.state, cover.said = HIDDEN, hidden_sections[cat.section]
            else:
                rows = sorted(found[cat.key], key=lambda p: -(p.db_id or 0))
                titles: list[str] = []
                for p in rows:
                    t = _base_title(p)
                    if t and t not in titles:
                        titles.append(t)
                cover.titles = titles
                cover.pending = len({_base_title(p) for p in rows if p.status == "pending"})
                cover.state = HAVE if titles else (marked if marked in MARKS else MISSING)
        elif cat.dest in _PROBES:
            try:
                cover.count = int(_PROBES[cat.dest](conn))
                cover.state = HAVE if cover.count > 0 else (marked if marked in MARKS else MISSING)
            except Exception as exc:  # noqa: BLE001 - 一类数不出来不拦别的类
                _rollback(conn)
                cover.state, cover.said = UNKNOWN, f"读不出来：{errtext.said(exc)}"
        else:
            cover.state = ELSE
        out.append(cover)
    return out, why


def progress_text(covers: list[Cover]) -> str:
    """「12 类里已有 5 类，还没有 6 类，厂里说没有 1 类。」——只数算进度的那几类。"""
    counted = [c for c in covers if c.category.counted and c.state not in (HIDDEN, UNKNOWN)]
    n = {s: sum(1 for c in counted if c.state == s) for s in (HAVE, MISSING, NONE, LATER)}
    parts = [f"{len(counted)} 类里已有 {n[HAVE]} 类", f"还没有 {n[MISSING]} 类"]
    if n[NONE]:
        parts.append(f"厂里说没有 {n[NONE]} 类")
    if n[LATER]:
        parts.append(f"以后再说 {n[LATER]} 类")
    return "，".join(parts) + "。"


# ---------------------------------------------------------------- 把东西放进一类

def folder_for(conn, cat: Category, *, updated_by: str = "") -> int | None:
    """这一类的文件夹编号：有就用；没有而这个人建得了（「维护知识库」）就建；建不了回 None（新页落「未分类」）。"""
    from bll.knowledge import classify

    if not cat.folder or not cat.is_page:
        return None
    try:
        shelf = classify.load(conn)
        if not shelf.ok:
            return None
        parts, bad = classify.split_path(cat.folder)
        if bad or not parts:
            return None
        fid = shelf.resolve_path(cat.section, parts)
        if fid:
            return int(fid)
        if not classify.can_edit(cat.section):
            return None
        fid, _said = classify.ensure_path(conn, cat.section, parts, create=True, updated_by=updated_by, shelf=shelf)
        return int(fid) if fid else None
    except Exception as exc:  # noqa: BLE001 - 文件夹只是帮人归置，建不成不拦导入
        _rollback(conn)
        _LOG.warning("知识库引导：「%s」的文件夹没备好：%s: %s", cat.key, type(exc).__name__, exc)
        return None


def elsewhere_said(cat: Category) -> str:
    """不存知识页的那一类：只说结果——它归哪儿、这一次没有放（怎么放在 `kb_guide_status` 交给模型的「怎么放」那一格里，
    这一句印在工具条上，不带用法，铁律 12）。"""
    return f"「{cat.name}」不存成知识页，归「{DEST_ZH.get(cat.dest, cat.dest)}」，没有放。"


def put_refusal(cat: Category, *, customer: str = "", text: bool = False, terms=()) -> str:
    """放之前先看这一类的规矩过不过（确定性的，模型漏填就照这一句再问用户）；过了回空串。
    - 不存知识页的那一类：照实说它放哪儿；
    - 是某一家客户的那一类：要说是哪一家；
    - 口述的一页放进「问到才查」的那一类：要给命中词（或客户）——不给的话它确认之后每一次回答都带上，
      一次只带得下约三千字，放多了把别的页挤掉。"""
    if not cat.is_page:
        return elsewhere_said(cat)
    if cat.needs_customer and not _text(customer):
        return f"「{cat.name}」是按客户记的，没说是哪一家客户，没有放。"
    if text and cat.dest == DEST_INDUSTRY:
        return f"「{cat.name}」只收标准的原文，口述的没有记。"
    if text and cat.carry == CARRY_RETRIEVE and not _strs(terms) and not _text(customer):
        return f"「{cat.name}」的页只在提到相关的词时才带上，没给命中词，没有记。"
    return ""


def put_files(conn, cat: Category, items, *, updated_by: str = "", should_stop=None, customer: str = "",
              **kw) -> list:
    """把几份文件放进这一类（`doc_digest.Item`；看不看得见、取不取得到由调用方先过）。回每一份的 `Outcome`。
    只新增：认上已经导过的只报「已有」、一个字不写（`heal=False`）。"""
    from bll.knowledge import doc_digest

    outs = doc_digest.import_all(
        conn, list(items), owner="", updated_by=updated_by, should_stop=should_stop,
        industry=True if cat.dest == DEST_INDUSTRY else None,
        internal=True if cat.dest == DEST_INTERNAL else None,
        digest=cat.carry == CARRY_SUMMARY, customer=_text(customer),
        folder_id=folder_for(conn, cat, updated_by=updated_by), heal=False, **kw)
    note_placed(conn, cat.key, [i for o in outs for i in (o.page_ids or ())])
    return outs


def put_text(conn, cat: Category, title: str, body: str, *, customer: str = "", terms=(), confirm: bool = False,
             updated_by: str = "") -> tuple[bool, str]:
    """把口述的内容记成这一类的一页知识（公司共享）。缺省待确认（确认之前不发给 AI，同 `kb_page_propose`）；
    `confirm=True`（确认卡点过了）存成已确认——没有「审核确认」权限的照旧降成待确认（`store.add_page` 那道闸）。"""
    from bll.knowledge import classify, store
    from bll.knowledge.model import Page, is_inbox_page, slugify

    title, body = _text(title), str(body or "").strip()
    if not title or not body:
        return False, "标题或正文是空的，没有记。"
    why = put_refusal(cat, customer=customer, text=True, terms=terms)
    if why:
        return False, why
    customer = _text(customer)
    words = tuple(dict.fromkeys(t for t in (*_strs(terms), customer) if t))
    page = Page(slug=slugify(title), title=title, body=body, kind=cat.kind, feature=cat.feature or "any",
                customer=customer, match_terms=words, priority=2, owner="",
                status="confirmed" if confirm else "pending", source="db", source_ref=TEXT_REF)
    if is_inbox_page(page):
        return False, "收件核对的规则不从这里记，没有记。"
    ok, said = store.add_page(conn, page, updated_by=updated_by)
    if not ok:
        return False, said
    if page.db_id is not None:
        classify.label_new(conn, [page], folder_id=folder_for(conn, cat, updated_by=updated_by) or 0,
                           updated_by=updated_by)
        note_placed(conn, cat.key, [page.db_id])
    return True, said


__all__ = ["Category", "Cover", "catalog", "avoid_list", "find", "coverage", "progress_text", "mark", "note_placed",
           "read_state", "folder_for", "put_files", "put_text", "put_refusal", "elsewhere_said",
           "DEST_ZH", "CARRY_ZH", "PAGE_DESTS", "HAVE", "MISSING", "NONE", "LATER", "ELSE", "UNKNOWN", "HIDDEN"]
