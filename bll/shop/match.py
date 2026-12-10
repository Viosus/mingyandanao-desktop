"""车间草稿本：图纸页对到任务单的每一行（2026-12-02）。纯函数：不碰库、不读文件、不调模型。

`match_order(这一单的各张任务单, 这一单各份图纸的页索引, 排单的人指定的那一份)` 交回每张任务单用到哪几页图纸、
每一行点得到哪几页。读图在 `drawing_index.py`，出页图在 `drawing_pages.py`，这里只管「对」。

判定表（用户拍板，别改松）
----
| 序 | 规则 | how | 给不给工人 |
|---|---|---|---|
| 0 | 排单的人手工指定（行级 / 整张任务单 / 「这张没有图」） | pin | 给 |
| 1 | 行上的图号 = 某张图纸页的图框图号，整词相等，全订单只对上**一张** | ref | 自动给 |
| 1' | 同上但对上好几张 | ref-many | 全列出，`pending=True`（等排单的人点过） |
| 2 | 楼层编号 = 图上玻璃编号：它的加工图号对上的图框；没有加工图号就给它所在的那张小图 | glass | pending |
| 3 | PDF 图纸：某一页的文字里整词出现这个图号（同一份 PDF 里超过 `match.pdf_token_max_pages` 页都有的不算，多半是目录） | pdf | pending |
| 3' | 扫描件 / 照片样的图纸：图签上认出来的图号（`scan_refs`，2026-12-07）整词相等 | scan | pending |
| 4 | 读不出的、都不中 | — | 留给人工 |

**同一个项目的另几单的图纸也拿来对**（2026-12-07 用户：「一个项目可以挂多个订单。一个文件属于一个项目」——
金晶四张订单共用一份 56 页的图纸，图只放在其中一单的文件夹里）：`borrowed`（文件编号 → 那一单的订单号）里的图纸页
照上表照样对，但除了排单的人指定的，**一律 pending**、也不进「整单全给」——别的订单的图对上了这一单，要排单的人看过才给。
哪几单算一个项目由 `sync._project_orders` 定。

另：排单的人点了「这一单的图纸全给每张任务单」（`pins["all"]`）时，这一单每张可用的图纸页都挂到每张任务单上
（how = all，不 pending）；他核过的页（`pins["checked"][任务单号]`）不再 pending。`pins` 的结构见 `store.load_pins`。

口径
----
- **「没有图纸」是常态**：样例 365 张任务单里约八成一行图号都没有（矩形片不需要图）。对不上不是错，`links` 空着就是空着。
- **一律整词相等，不做子串匹配**：BLJG-1 不对上 BLJG-10。图号的几种写法只认 `refs.candidates`
  （原样、去掉开头的汉字：「飞边FKJG-106J」对图框 FKJG-106J），先原样、对不上再试去掉汉字的。
- **一号多图如实摆**：真图 59 个图框只有 46 个不同图号（副框图沿用玻璃编号的图号），对上几张就列几张、都等人点。
- 一行的页照判定表的先后排、不重；同一页被几条规则命中，`how` 取最靠前的那一条；只要有一条是「给」的
  （指定、唯一图号、整单全给、核过），这一页就不 pending。
- 第 2 条按字面：这一片写了加工图号而哪个图框都没对上，就什么都不给——不退到它所在的立面图。
- 同一页图被几张任务单用到，各挂同一个页键（页图按内容寻址，不重复出）。同一份内容登记了两次（指纹相同）只算一份。
- 排单的人标了「这张没有图」的任务单什么都不挂（压过自动对上的与「整单全给」）。
- 指定的页现在不在这一单的图纸里了（图纸换了一份，页键跟着变）：不挂，记进 `stale_pins`。
- 楼层编号怎么比：关联匹配的口径 `norm_glass_no`（剥「；异形」这类修饰），再折全角、去空白、大写。
  任务单一侧的楼层编号不过「像不像玻璃编号」那道闸——那是读图一侧的判据。

纯 bll、零 Qt。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.shop import manifest as mf
from bll.shop import model, refs
from bll.shop.drawing_index import KIND_IMAGE, KIND_PDF

#: 判定表的先后（同一页被几条规则命中，how 取最靠前的）
_RANK = {mf.HOW_PIN: 0, mf.HOW_REF: 1, mf.HOW_REF_MANY: 2, mf.HOW_GLASS: 3, mf.HOW_PDF: 4, mf.HOW_SCAN: 5,
         mf.HOW_ALL: 6}


@dataclass
class Link:
    """一张任务单用到的一页图纸。"""

    page_key: str = ""
    file_id: int = 0
    file_sha: str = ""
    page_no: int = 0
    title: str = ""
    how: str = ""
    pending: bool = False
    #: 这一页是同一个项目里另一单的图纸：那一单的订单号（本单的是空串）
    from_order: str = ""


@dataclass
class TaskMatch:
    """一张任务单对图的结果。"""

    task_no: str = ""
    rows: dict = field(default_factory=dict)            # 行键 -> [页键…]（照判定表的先后，去重）
    links: list = field(default_factory=list)           # list[Link]：这张任务单用到的全部图纸页（页键唯一）
    no_drawing: bool = False                            # 排单的人标了「这张没有图」
    unmatched_refs: list = field(default_factory=list)  # 行上写了图号、哪儿都没对上的那些图号
    stale_pins: list = field(default_factory=list)      # 排单的人指定过、现在不在这一单图纸里的页键


def glass_key(text) -> str:
    """楼层编号 / 图上玻璃编号怎么比。"""
    from bll.check.rules import norm_glass_no

    return model.clean_no(norm_glass_no(str(text or "")))


class _Book:
    """这一单全部可用的图纸页，按页键、图框图号、玻璃编号、PDF 页上的词各查一份。"""

    def __init__(self, indexes, pdf_max_pages: int) -> None:
        self.pages: dict = {}       # 页键 -> (索引, 页)，照文件与页的先后
        self.by_ref: dict = {}      # 图框图号 -> [页键]
        self.by_token: dict = {}    # PDF 页上的词 -> [页键]
        self.by_scan: dict = {}     # 图片 / 扫描页图签上认出的图号 -> [页键]
        self.glass: dict = {}       # 玻璃编号 -> [(它的加工图号（可能几张，「/」接；没有是空串）, [它所在的页键])]，一份图纸一条
        seen_sha = set()
        for index in indexes or ():
            if not getattr(index, "ok", False) or index.sha in seen_sha:
                continue
            seen_sha.add(index.sha)
            self._add(index, pdf_max_pages)

    def _add(self, index, pdf_max_pages: int) -> None:
        glass_ref = {glass_key(g): str(r) for g, r in (index.glass_refs or {}).items() if glass_key(g) and r}
        glass_pages: dict = {}
        token_pages: dict = {}
        for page in index.pages:
            key = index.page_key(page.page_no)
            if key in self.pages:
                continue
            self.pages[key] = (index, page)
            if page.ref:
                self.by_ref.setdefault(refs.norm(page.ref), []).append(key)
            for g in page.glass_nos:
                g = glass_key(g)
                if g and key not in glass_pages.setdefault(g, []):
                    glass_pages[g].append(key)
            for g, r in (page.glass_refs or {}).items():
                if glass_key(g) and r:
                    glass_ref.setdefault(glass_key(g), str(r))
            if index.kind == KIND_IMAGE and getattr(page, "scan_ref", ""):
                self.by_scan.setdefault(refs.norm(page.scan_ref), []).append(key)
            if index.kind == KIND_PDF:
                for token in page.tokens:
                    if key not in token_pages.setdefault(str(token), []):
                        token_pages[str(token)].append(key)
        for g in list(glass_ref) + [g for g in glass_pages if g not in glass_ref]:
            self.glass.setdefault(g, []).append((glass_ref.get(g, ""), glass_pages.get(g, [])))
        for token, keys in token_pages.items():
            if len(keys) <= pdf_max_pages:      # 这份 PDF 里太多页都有它：多半是目录、页眉，不算
                self.by_token.setdefault(token, []).extend(keys)

    def _first(self, table: dict, ref) -> list:
        for cand in refs.candidates(ref):
            hits = table.get(cand)
            if hits:
                return list(hits)
        return []

    def frames(self, ref) -> list:
        """图框图号对上这个图号的页。"""
        return self._first(self.by_ref, ref)

    def pdf_pages(self, ref) -> list:
        """文字里整词出现这个图号的 PDF 页。"""
        return self._first(self.by_token, ref)

    def scan_pages(self, ref) -> list:
        """图签上认出的图号整词相等的图片 / 扫描页。"""
        return self._first(self.by_scan, ref)

    def by_glass(self, glass) -> list:
        """这个楼层编号经图上的玻璃编号对上的页：它的加工图号对上的图框；没有加工图号就是它所在的那几页。"""
        out: list = []
        glass = glass_key(glass)
        if not glass:
            return out
        for ref_text, sitting in self.glass.get(glass, ()):
            if ref_text:
                for part in ref_text.split("/"):
                    out.extend(k for k in self.frames(part) if k not in out)
            else:
                out.extend(k for k in sitting if k not in out)
        return out


def _by_task(section) -> dict:
    """pins 里按任务单号分的那几格：任务单号照 `model.clean_no` 比。"""
    return {model.clean_no(k): v for k, v in section.items()} if isinstance(section, dict) else {}


def _keys(value) -> list:
    out: list = []
    for key in value if isinstance(value, (list, tuple)) else ():
        key = str(key or "")
        if key and key not in out:
            out.append(key)
    return out


def _match_task(task, book: _Book, pins: dict, borrowed: dict) -> TaskMatch:
    no = model.clean_no(task.task_no)
    out = TaskMatch(task_no=str(task.task_no))
    row_keys = [str(r.row_key) for r in task.rows if str(r.row_key or "")]
    if no in {model.clean_no(t) for t in (pins.get("none") or ())}:
        out.no_drawing = True
        out.rows = {key: [] for key in row_keys}
        return out

    hits: dict = {}     # 页键 -> [how, pending]，照第一次命中的先后

    def lent(key: str) -> str:
        return str(borrowed.get(book.pages[key][0].file_id) or "")

    def add(key: str, how: str) -> None:
        pending = how not in mf.AUTO_RELEASE          # 给不给工人只看是怎么对上的（判定表）
        if how != mf.HOW_PIN and lent(key):          # 同项目另一单的图：要排单的人看过
            pending = True
        got = hits.get(key)
        if got is None:
            hits[key] = [how, pending]
            return
        if _RANK[how] < _RANK[got[0]]:
            got[0] = how
        got[1] = got[1] and pending

    def pinned(keys: list) -> list:
        good = [k for k in keys if k in book.pages]
        out.stale_pins.extend(k for k in keys if k not in book.pages and k not in out.stale_pins)
        for key in good:
            add(key, mf.HOW_PIN)
        return good

    pinned(_keys(_by_task(pins.get("sheets")).get(no)))
    row_pins = _by_task(pins.get("rows")).get(no)
    row_pins = row_pins if isinstance(row_pins, dict) else {}
    for row in task.rows:
        mine: list = pinned(_keys(row_pins.get(str(row.row_key))))
        loose: list = []                    # 图框没对上的图号，留给 PDF 那一条
        for ref in row.drawing_refs or ():
            frames = book.frames(ref)
            if not frames:
                loose.append(ref)
            many = len(frames) > 1
            for key in frames:
                add(key, mf.HOW_REF_MANY if many else mf.HOW_REF)
            mine.extend(frames)
        for key in book.by_glass(row.glass_no):
            add(key, mf.HOW_GLASS)
            mine.append(key)
        for ref in row.drawing_refs or ():
            found = book.pdf_pages(ref)
            for key in found:
                add(key, mf.HOW_PDF)
            scanned = book.scan_pages(ref)
            for key in scanned:
                add(key, mf.HOW_SCAN)
            mine.extend(found + scanned)
            found = found + scanned
            if ref in loose and not found and refs.norm(ref) not in out.unmatched_refs:
                out.unmatched_refs.append(refs.norm(ref))
        if str(row.row_key or ""):
            out.rows[str(row.row_key)] = list(dict.fromkeys(mine))

    if pins.get("all"):
        for key in book.pages:
            if not lent(key):
                add(key, mf.HOW_ALL)
    for key in _keys(_by_task(pins.get("checked")).get(no)):
        if key in hits:
            hits[key][1] = False
    for key, (how, pending) in hits.items():
        index, page = book.pages[key]
        out.links.append(Link(page_key=key, file_id=index.file_id, file_sha=index.sha, page_no=page.page_no,
                              title=page.title, how=how, pending=bool(pending), from_order=lent(key)))
    return out


def match_order(tasks, indexes, pins, *, conf=None, borrowed=None) -> dict:
    """这一单的图纸对到各张任务单：{任务单号: TaskMatch}。

    `tasks`：这一单的各张 `ShopTask`（行键已经算好）；`indexes`：这一单各份图纸的 `DrawingIndex`（读不出的那几份
    自己不算）；`pins`：`store.load_pins` 那一份（None 当空的）；`conf`：`config.settings()` 那一份，不给现读；
    `borrowed`：同一个项目另几单的图纸 {文件编号: 订单号}（这几份要排在 `indexes` 后面，同一份内容本单先占）。
    """
    if conf is None:
        from bll.shop.config import settings

        conf = settings()
    pins = pins if isinstance(pins, dict) else {}
    book = _Book(indexes, int(conf["match"]["pdf_token_max_pages"]))
    borrowed = {int(k): str(v) for k, v in (borrowed or {}).items() if v}
    return {str(task.task_no): _match_task(task, book, pins, borrowed) for task in tasks or ()}


def unused_pages(indexes, matches) -> list:
    """这一单里没有任何一张任务单用到的图纸页：[(DrawingIndex, DrawingPage)]，照文件与页的先后。给排单的人看——
    图纸在文件夹里、却一行都没对上，多半要他来指定。"""
    used = {link.page_key for m in (matches or {}).values() for link in m.links}
    out: list = []
    seen = set()
    for index in indexes or ():
        if not getattr(index, "ok", False):
            continue
        for page in index.pages:
            key = index.page_key(page.page_no)
            if key in used or key in seen:
                continue
            seen.add(key)
            out.append((index, page))
    return out
