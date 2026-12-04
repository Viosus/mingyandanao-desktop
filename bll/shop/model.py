"""车间草稿本的数据模型：归一的任务单、单号怎么拆、行键与页键、内容指纹（2026-12-02）。

口径（拍板见 CLAUDE.md「车间草稿本」）
----
- **小序号**：`JX260801004.1` 是任务单号（一到两位的分单序），`JX260801004.001` 是流程卡号（三位起，任务单里某一行玻璃的卡）。
  `split_no` 一处拆；按流程卡号要能找到它所在的任务单与那一行。任务单号规范成「订单号.不带前导零的序」。
- **任务单的身份不只认号**：ERP 会把删掉的单号再发给别的新单，所以库里按 (任务单号, ERP 订单内码) 认（`store.py`）。
- **两个来源同一个类**：`ShopTask` 由 ERP 直读（`sources.from_erp`）或已导入的任务单 PDF（`sources.from_pdf`）填出来，
  下游（排版、对图、发布）不分来源。**类里没有任何价格字段**——下车间的东西一律不带单价金额。
- **行键**（勾挂在它上面）：有 ERP 行内码时 = 内码 + 宽高数量；没有时 = 编号 + 宽高数量 + 第几次出现
  （两行一模一样、编号空着的行靠出现序号分开）。尺寸或数量变了键就变，那一行原来的勾作废；流程卡号不进键。
- **内容指纹**只算归一的源数据（抬头、流程、各行），不含页图、版式版本、ERP 的进度——进度变了不出新版本。
- 缺值如实缺着：数字读不出是 None、字是空串，页上印「未提供」（铁律 3），这里一个数都不补。

纯 bll，只 import 标准库（Win7 那套 Python 3.8 同一份代码）。
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field

SOURCE_ERP = "erp"
SOURCE_PDF = "pdf"

#: 任务单在车间里的状态
DRAFT = "draft"            # 读进来了，还没下发
RELEASED = "released"      # 已下发，工人看得见
WITHDRAWN = "withdrawn"    # 排单的人撤回了
DONE = "done"              # ERP 里走完流程（或排单的人点了完工）
GONE = "gone"              # ERP 里没有这张任务单了（反审、被删）
STATES = (DRAFT, RELEASED, WITHDRAWN, DONE, GONE)

#: 完工是谁定的（`shop_sheets.extra_json` 的 `done_by`）：照 ERP 转的，ERP 又说没走完就退回；排单的人手工标的不照 ERP 翻
DONE_BY_ERP = "erp"
DONE_BY_PLANNER = "planner"
STATE_ZH = {DRAFT: "待下发", RELEASED: "已下发", WITHDRAWN: "已撤回", DONE: "完工", GONE: "ERP 里撤了"}

#: 流程卡号展开时一段范围最多多少张（「157-216」这种；写坏的范围不许撑爆内存）
_CARD_RANGE_MAX = 5000
#: 小序号几位起算流程卡号（一到两位是任务单的分单序）
_CARD_MIN_DIGITS = 3

_SUFFIX_RE = re.compile(r"^(.+?)\.(\d+)$")
#: 夹层 / 中空每片玻璃一张子卡（ERP 上写 `JX261113007.082P01`）；按流程卡号找时只认前面的三位序
_SUBCARD_RE = re.compile(r"^(.+?\.\d{3,})P\d+$")
_CARD_SPLIT_RE = re.compile(r"[,，、;；\s]+")
_CARD_RANGE_RE = re.compile(r"^(\d+)\s*[-~—–至到]\s*(\d+)$")
_SPACE_RE = re.compile(r"\s+")


def clean_no(text) -> str:
    """单号怎么比：全角折半角、去空白、大写。"""
    return _SPACE_RE.sub("", unicodedata.normalize("NFKC", str(text or ""))).upper()


def split_no(text) -> tuple:
    """一串号拆成 (订单号, 任务单号, 流程卡号)，认不出的那一格是空串。

    - `JX260801004`        → (`JX260801004`, ``, ``)
    - `JX260801004.1`      → (`JX260801004`, `JX260801004.1`, ``)   分单序一到两位，`.01` 与 `.1` 是同一张
    - `JX260801004.001`    → (`JX260801004`, ``, `001`)              三位起是流程卡号
    - `JX260801004.1.001`  → (`JX260801004`, `JX260801004.1`, `001`)
    - `JX260801004.082P01` → (`JX260801004`, ``, `082`)              子卡（一片玻璃一张）按它那一片的卡号找
    订单号长什么样这里不管（各家公司不一样，`order_ops.order_no_pattern`），只按小序号的位数拆。
    """
    no = clean_no(text)
    if not no:
        return "", "", ""
    sub = _SUBCARD_RE.match(no)
    if sub:
        no = sub.group(1)
    m = _SUFFIX_RE.match(no)
    if not m:
        return no, "", ""
    base, tail = m.group(1), m.group(2)
    if len(tail) >= _CARD_MIN_DIGITS:
        inner = _SUFFIX_RE.match(base)
        if inner and len(inner.group(2)) < _CARD_MIN_DIGITS and int(inner.group(2)) > 0:
            order = inner.group(1)
            return order, f"{order}.{int(inner.group(2))}", tail
        return base, "", tail
    seq = int(tail)
    if seq <= 0:
        return base, "", ""
    return base, f"{base}.{seq}", ""


def norm_task_no(text) -> str:
    """规范的任务单号（`订单号.序`）；不是任务单号回空串。"""
    return split_no(text)[1]


def task_seq(task_no) -> int:
    """任务单号后面那个分单序（排序用）；认不出回 0。"""
    tail = clean_no(task_no).rpartition(".")[2]
    return int(tail) if tail.isdigit() else 0


def parse_cards(text) -> list:
    """流程卡那一格 → 一张张卡号：「001」「001,002」「157-216」（范围展开、照原来的位数补零）。认不出的原样留着。"""
    out: list = []
    seen = set()
    for token in _CARD_SPLIT_RE.split(unicodedata.normalize("NFKC", str(text or "")).strip()):
        if not token:
            continue
        m = _CARD_RANGE_RE.match(token)
        cards = [token]
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a <= b and b - a <= _CARD_RANGE_MAX:
                width = max(len(m.group(1)), len(m.group(2)))
                cards = [str(n).zfill(width) for n in range(a, b + 1)]
        for card in cards:
            if card not in seen:
                seen.add(card)
                out.append(card)
    return out


def cards_said(cards) -> str:
    """一串卡号怎么印：连着的三张以上写成「157-216」，别的用逗号接。数据不动，只是显示。"""
    cards = [str(c) for c in (cards or ()) if str(c)]
    parts: list = []
    i = 0
    while i < len(cards):
        j = i
        while (j + 1 < len(cards) and cards[j].isdigit() and cards[j + 1].isdigit()
               and len(cards[j]) == len(cards[j + 1]) and int(cards[j + 1]) == int(cards[j]) + 1):
            j += 1
        if j - i >= 2:
            parts.append(f"{cards[i]}-{cards[j]}")
        else:
            parts.extend(cards[i:j + 1])
        i = j + 1
    return ",".join(parts)


def num_text(value) -> str:
    """一个数怎么写进指纹与页上：整数不拖 `.0`，小数最多三位、去掉尾零；None 是空串（缺就是缺）。"""
    if value is None or isinstance(value, bool):
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if number != number or number in (float("inf"), float("-inf")):
        return ""
    if number == int(number) and abs(number) < 1e15:
        return str(int(number))
    return f"{number:.3f}".rstrip("0").rstrip(".")


@dataclass
class TaskRow:
    """任务单上的一行玻璃。"""

    seq: int | None = None              # 订序
    glass_no: str = ""                  # 楼层编号（= 料单的玻璃编号）
    width_mm: float | None = None
    height_mm: float | None = None
    qty: int | None = None
    area_m2: float | None = None        # 这一行的面积合计（原值；未提供是 None）
    process_req: str = ""               # 这一行的加工要求（含「图号：XXX」）
    flow_card_text: str = ""            # 流程卡那一格的原文
    line_uid: str = ""                  # ERP 明细行的内码（PDF 那一路没有）
    row_key: str = ""                   # `assign_row_keys` 填
    drawing_refs: list = field(default_factory=list)   # 加工要求里读出的图号（`refs.refs_in`）

    def flow_cards(self) -> list:
        return parse_cards(self.flow_card_text)

    def to_dict(self) -> dict:
        return {"seq": self.seq, "glass_no": self.glass_no, "width_mm": self.width_mm, "height_mm": self.height_mm,
                "qty": self.qty, "area_m2": self.area_m2, "process_req": self.process_req,
                "flow_card_text": self.flow_card_text, "line_uid": self.line_uid, "row_key": self.row_key,
                "drawing_refs": list(self.drawing_refs)}

    @classmethod
    def from_dict(cls, d: dict) -> "TaskRow":
        d = d if isinstance(d, dict) else {}
        return cls(seq=d.get("seq"), glass_no=str(d.get("glass_no") or ""), width_mm=d.get("width_mm"),
                   height_mm=d.get("height_mm"), qty=d.get("qty"), area_m2=d.get("area_m2"),
                   process_req=str(d.get("process_req") or ""), flow_card_text=str(d.get("flow_card_text") or ""),
                   line_uid=str(d.get("line_uid") or ""), row_key=str(d.get("row_key") or ""),
                   drawing_refs=[str(x) for x in (d.get("drawing_refs") or [])])


@dataclass
class ShopTask:
    """一张生产任务单（归一之后；来源是 ERP 或已导入的 PDF）。"""

    task_no: str = ""
    order_no: str = ""
    order_uid: str = ""                 # ERP 订单内码；PDF 那一路是 `local:<orders.id>`
    erp_uid: str = ""                   # ERP 任务单内码（没有是空串）
    customer: str = ""
    project: str = ""
    product: str = ""
    flow: list = field(default_factory=list)            # 工艺流程，照先后：["切割", "磨边", "钢化", …]
    delivery_date: str = ""
    packaging: str = ""
    quality: str = ""
    remark: str = ""                    # 任务单的加工要求 / 备注块
    rows: list = field(default_factory=list)            # list[TaskRow]
    source: str = SOURCE_ERP
    #: ERP 里这张任务单走完流程没有；**None = 读不出**（PDF 那一路恒是 None，不许当成没走完）
    finished: bool | None = None
    #: ERP 报的各道工序进度（读得到才有）：{工序: {"done": 已做片数, "total": 总片数}}
    step_progress: dict = field(default_factory=dict)
    #: 没读到的格（页上印「未提供」）
    missing: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"task_no": self.task_no, "order_no": self.order_no, "order_uid": self.order_uid,
                "erp_uid": self.erp_uid, "customer": self.customer, "project": self.project,
                "product": self.product, "flow": list(self.flow), "delivery_date": self.delivery_date,
                "packaging": self.packaging, "quality": self.quality, "remark": self.remark,
                "rows": [r.to_dict() for r in self.rows], "source": self.source, "finished": self.finished,
                "step_progress": dict(self.step_progress), "missing": list(self.missing)}

    @classmethod
    def from_dict(cls, d: dict) -> "ShopTask":
        d = d if isinstance(d, dict) else {}
        finished = d.get("finished")
        return cls(task_no=str(d.get("task_no") or ""), order_no=str(d.get("order_no") or ""),
                   order_uid=str(d.get("order_uid") or ""), erp_uid=str(d.get("erp_uid") or ""),
                   customer=str(d.get("customer") or ""), project=str(d.get("project") or ""),
                   product=str(d.get("product") or ""), flow=[str(s) for s in (d.get("flow") or [])],
                   delivery_date=str(d.get("delivery_date") or ""), packaging=str(d.get("packaging") or ""),
                   quality=str(d.get("quality") or ""), remark=str(d.get("remark") or ""),
                   rows=[TaskRow.from_dict(r) for r in (d.get("rows") or [])],
                   source=str(d.get("source") or SOURCE_ERP),
                   finished=finished if isinstance(finished, bool) else None,
                   step_progress=dict(d.get("step_progress") or {}), missing=[str(m) for m in (d.get("missing") or [])])


def _glass_key(text) -> str:
    return clean_no(text)


def _row_base(row: TaskRow) -> str:
    size = f"{num_text(row.width_mm)}|{num_text(row.height_mm)}|{num_text(row.qty)}"
    if row.line_uid:
        return f"e|{row.line_uid}|{size}"
    return f"g|{_glass_key(row.glass_no)}|{size}"


def assign_row_keys(rows) -> None:
    """给每一行算行键（就地写 `row_key`）。没有 ERP 行内码的行，一模一样的几行按出现的先后分开。"""
    seen: dict = {}
    for row in rows or ():
        base = _row_base(row)
        if not row.line_uid:
            n = seen.get(base, 0)
            seen[base] = n + 1
            base = f"{base}|{n}"
        row.row_key = "r" + hashlib.sha1(base.encode("utf-8")).hexdigest()[:15]


def content_hash(task: ShopTask) -> str:
    """这张任务单内容的指纹：抬头、流程、各行的源数据。读取时间、ERP 进度、页图都不算。"""
    rows = [[num_text(r.seq), r.glass_no, num_text(r.width_mm), num_text(r.height_mm), num_text(r.qty),
             num_text(r.area_m2), r.process_req, r.flow_card_text, r.line_uid] for r in task.rows]
    body = {"task_no": task.task_no, "order_no": task.order_no, "order_uid": task.order_uid,
            "customer": task.customer, "project": task.project, "product": task.product,
            "flow": [str(s) for s in task.flow], "delivery_date": task.delivery_date,
            "packaging": task.packaging, "quality": task.quality, "remark": task.remark, "rows": rows}
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def sheet_page_key(geometry: dict) -> str:
    """任务单页的页键：版面几何的指纹（页尺寸、表头块高、各列、各行的键与位置），**不含文字**——
    文字变了而格子没动，页键不变，这一页上的手写就留着。几何里的数一律是排版算出来的整数（1/100 点），
    不是量出来的像素，字体不同的两台电脑出同一个键。"""
    text = json.dumps(geometry, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "s" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:23]


def drawing_page_key(file_sha256, page_no) -> str:
    """图纸页的页键：来源文件的指纹 + 第几页（从 1 数）。图纸换了一份，键就变，旧图上的手写留在旧版本里。"""
    sha = str(file_sha256 or "").lower()
    return f"d{sha[:20]}p{int(page_no)}"
