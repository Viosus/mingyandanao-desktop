# -*- coding: utf-8 -*-
"""核对要求：这一次只核哪几样、哪几片（2026-11-04 立）。

由来
----
用户原话：「现在核对不能要求只核对几个项，需要能手动提要求，提要求的方法最好包括打字、进入文件选中需要核查的项目。
这一点需要在ai会话窗里面也能做到。」在此之前一趟核对恒定是「全部规则、全部编号」，人只想看那十片玻璃的尺寸，
也得在一整份报告里自己找。

两种提法，一个结果（`CheckFocus`）
---------------------------------
- **打字**：核对页「核对要求」那一格、网页版同一格、明言AI 对话里 `check_files` 的 `focus`。`parse` 按词表认：
  尺寸 / 数量 / 单价 / 面积 / 配置 / 合计 / 抬头 / 图号 / 文字 / 工序 / 编号这几样（`ASPECTS`），框里真有的编号
  （「BL-501」「BL-501 到 BL-510」「BL-501~510」）与工作表名（「南立面那张」），「除了 / 不用 / 不核」那一句里的
  当作不核。**词表在 `config/check_rules.yaml` 的 `focus` 段**（铁律 4），代码层 `DEFAULTS` 同值。
  一个字都认不出、而模型用得上时，`translate` 问一次模型（**模型只翻译、程序认**：样子只能从交给它的那几样里挑，
  编号只能是框里真读出来的，认不出回 unclear）；都认不出就照全部核，并说一句「没认出要核哪几项」。
  「图纸上有的那几片」里的「图纸上」说的是那几片在哪儿、不是「只核图号」（`place_words`）；交给模型的清单里按框另列
  图纸上读出的编号，模型才分得出哪几片在图纸上（2026-11-09 第二轮）。
- **进入文件选中**：核对框里每份读得出逐片明细或表格的文件，文件名下面多一格「核对项：全部」，点开是那份文件读出来的
  一行一行（编号、宽、高、数量、单价、配置），勾要核的那几行、上面勾要核的那几样（`FileCatalog`）。
  明言AI 对话里文件卡片上同一格（勾的记在那一份文件上）。
- 两种并起来（`merge`）：编号、样子各取并集；打字里的「不核」只从打字来。

怎么生效（判据只在这里）
-----------------------
1. **规则照全跑，报告只摆要求里的那几条**（`apply`）。不在要求里的问题不摆、只说一句「另有 N 处不在这次要求里」
   ——那是这份报告的内容事实，不是提示。没核成的那几条（缺任务单、没得比）不按编号筛：它们说的是这一次哪几样核不了，
   按编号筛掉就成了「这几片都对」的假话（2026-09-15「零条发现不等于对上了」那一族）。
2. **只核几个编号时把「最多列几条」的上限放开**（`cfg_for`）：跨框逐片、配置、图号与通用表格那几条一次最多列 60 条、
   一边多出来的编号超过上限就收成一条「有 708 个编号找不到（例如…）」——上限先截掉、再按编号筛，选中那几片的差异
   可能正好落在被截掉的那一截里，报告就会说「没发现问题」（假话）。放开之后逐条出、再筛。
3. **只核几个编号时「对上了」那一行不按规则计数说**：计数是全部编号的（「比了 73 个编号」），拿它说选中的 10 片就是编数；
   改说这几片在哪几个框里有、哪几个框里没有、比了哪几样（`coverage`，从框里读出来的直接数）。跨框逐片那一条另按这几片
   自己数一遍（`_item_tallies`，口径同 `cross_box._piece_diff`），这几片都比过、都对上时开头写「没发现问题」——
   原先一条计数都不留，开头落到「这一次什么都没核成。」，说的正好相反（2026-11-09 复核 critic-4）。
   这几片在哪几个框里有按跨框比对那一份读法认（`Catalog.piece_index`，图纸上读出的玻璃也算）。
   一边只写了宽或只写了高的，写着的那一格照比（`cross_box._written_off`），coverage 说「只比了写着的那一格」，
   不说成「尺寸没比」（2026-11-09 第三轮）。
4. 按样子筛：每条发现属于哪几样，规则自己知道的（跨框、通用表格、AI 那几条，`CheckFinding.aspects`）用它；没写的按规则
   一份表（`RULE_ASPECTS`）。属于哪一片：`CheckFinding.item`，没写的按出处里的「玻璃编号 X / 楼层编号 X / （键=值）」认。

纯 bll、零 Qt、不连库（铁律 9）。模型只在 `translate` 里调一次（测试把它钉掉）。
"""

from __future__ import annotations

import copy
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------- 样子（要核的那几样）

#: (键, 名字)。**名字就是界面上那一格勾选框的名字**，也是报告里「只核：」后面写的字
ASPECTS: tuple[tuple[str, str], ...] = (
    ("pieces", "编号"),          # 有没有这一片、写没写重
    ("size", "尺寸"),
    ("qty", "数量"),
    ("area", "面积"),
    ("price", "单价金额"),
    ("config", "配置"),
    ("total", "合计"),
    ("head", "抬头"),        # 客户、项目、供方
    ("drawing", "图号"),
    ("text", "文字"),        # 加工要求、备注、文字文件
    ("process", "工序"),
)
ASPECT_ZH = dict(ASPECTS)
ASPECT_KEYS = tuple(k for k, _ in ASPECTS)

#: 代码层缺省（`config/check_rules.yaml` 的 `focus` 段逐项同值；升级上来的机器读不到新增段，靠这一份）
DEFAULTS: dict = {
    "words": {
        # 「编号」不在里面：人说「编号 BL-501 到 BL-510」是在点名哪几片，不是只核有没有这一片
        "pieces": ["缺片", "少片", "多片", "重复", "写重", "缺没缺", "齐不齐"],
        "size": ["尺寸", "宽度", "高度", "长度", "宽高", "宽和高", "高和宽", "长宽", "宽×高", "半径"],   # 半径：弯钢半径随尺寸比（2026-11-09）
        # 「那几片」「几块」说的是哪几片，不在里面
        "qty": ["数量", "片数", "块数", "件数", "多少片"],
        "area": ["面积", "平方", "平米", "㎡"],
        "price": ["单价", "价格", "价钱", "金额", "价档"],
        # 「钢化」「中空」这类工艺词不在里面：「钢化的那几片」说的是哪几片，不是只核配置（交给模型翻）
        "config": ["配置", "产品名称", "规格", "品种", "厚度", "型号"],
        "total": ["合计", "总计", "总数", "总价", "总金额", "总面积", "定金", "余款", "一共"],
        "head": ["客户", "需方", "甲方", "乙方", "供方", "项目名", "抬头", "工程名"],
        "drawing": ["图号", "图纸", "加工图"],
        "text": ["加工要求", "备注", "文字", "说明", "条款", "聊天"],
        "process": ["工序", "流程", "工艺", "包装", "来料"],
    },
    #: 这一句里有它们 = 这一句里说到的样子不核、编号不核
    "negations": ["除了", "不用", "不要", "不核", "别核", "不看", "跳过", "不管", "不需要", "排除"],
    #: 否定词后面只剩这些字（「单价不用核」）= 否定的是它前面那一截
    "fillers": ["核对", "一下", "核", "看", "查", "管", "对", "比", "了", "的", "啦", "啊", "吧", "都", "也", "再"],
    #: 两个编号之间是它们 = 一段编号（「BL-501 到 BL-510」）
    "range_words": ["到", "至", "~", "～", "—", "－"],
    #: 有这些字、却一个编号都没认出来（「钢化的那几片」）= 在点名哪几片，词表认不了，问一次模型（用得上时）
    "item_hints": ["那几片", "这几片", "哪几片", "那几块", "这几块", "那些", "这些", "的玻璃"],
    #: 「图纸上有的那几片」里的「图纸上」说的是那几片在哪儿，不是「只核图号」：一句里有点名哪几片的字（`item_hints`）、
    #: 却一个编号都没认出来时，先把这几个字拿掉再认样子（2026-11-09 第二轮：原先读成「只核图号」、什么都没核成）
    "place_words": ["图纸上", "图纸里", "图纸中", "加工图上", "加工图里", "图上", "图里"],
    #: 只核几个编号时，把这几条规则「最多列几条」的上限放到这么多（见文件头第 2 条）
    "lift_max_report": 100000,
}

#: 规则 → 属于哪几样（规则没在发现上写 `aspects` 时用）。认不出的规则不属于任何一样：按样子筛时不摆
RULE_ASPECTS: dict[str, tuple[str, ...]] = {
    "area-formula": ("area",),
    "material-dup": ("pieces",),
    "perimeter-formula": ("size",),
    "contract-vs-material": ("price", "area", "total"),
    "flow-remark-consistency": ("process",),
    "config-flow-consistency": ("config", "process"),
    "packaging-consistency": ("process",),
    "incoming-material": ("process",),
    "drawing-ref": ("drawing",),
    "drawing-crossref": ("drawing",),
    "qty-reconcile": ("qty", "total"),
    "box-piece-diff": ("pieces", "size", "qty"),
    "box-total-diff": ("total", "qty", "area"),
    "box-head-diff": ("head",),
    "box-drawing-diff": ("drawing",),
    "box-config-diff": ("config",),
    "box-glass-diff": ("config",),
    "box-text-diff": ("text",),
    "box-money-diff": ("price", "total"),
    "box-picture-diff": ("drawing",),
    "box-nothing-to-compare": (),
    "table-row-missing": ("pieces",),
    "table-key-dup": ("pieces",),
    "table-column-diff": (),
    "table-value-diff": (),
    "ai-semantic": ("text",),
    "ai-mapping": (),
}

#: 说的是「一片一片的」那几样：只核几个编号时，「没核成」的那几条只留这几样的（「加工要求这些文字没比」与这几片无关）
ITEM_ASPECTS = frozenset(("pieces", "size", "qty", "area", "price", "config", "drawing", "process"))
#: 「图纸没参与逐片比对」那几条提醒的规则 id（`cross_box.NOCOMPARE_ID`；它们不带 `item`，只核几个编号时也照摆，见 `in_focus`）
_LEFT_OUT_RULE = "box-nothing-to-compare"

#: 只核几个编号时要放开上限的那几格：(配置里的段, 规则 id 或 None, 键)
_LIFT_KEYS = (("rules", "box-piece-diff", "max_report"), ("rules", "box-config-diff", "max_report"),
              ("rules", "box-glass-diff", "max_report"),
              ("rules", "box-drawing-diff", "max_report"), ("generic", None, "max_report"))


def params(cfg: dict | None) -> dict:
    """`focus` 段：配置里写了的逐项覆盖缺省（词表按样子逐个覆盖）。"""
    got = (cfg or {}).get("focus") or {}
    out = copy.deepcopy(DEFAULTS)
    if not isinstance(got, dict):
        return out
    words = got.get("words")
    if isinstance(words, dict):
        for key, vals in words.items():
            if key in ASPECT_ZH and isinstance(vals, list):
                out["words"][key] = [str(v) for v in vals if str(v).strip()]
    for key in ("negations", "fillers", "range_words", "item_hints", "place_words"):
        vals = got.get(key)
        if isinstance(vals, list) and vals:
            out[key] = [str(v) for v in vals if str(v)]
    lift = got.get("lift_max_report")
    if isinstance(lift, int) and not isinstance(lift, bool) and lift > 0:
        out["lift_max_report"] = lift
    return out


def fold(text) -> str:
    """比字用：NFKC + 小写 + 去掉空白（全角半角、大小写、空格一律不算不一样）。"""
    return "".join(unicodedata.normalize("NFKC", str(text or "")).casefold().split())


# ---------------------------------------------------------------- 框里读出了什么（给「核对项」那扇窗与认编号用）

@dataclass
class CatalogRow:
    """一行：编号（键）+ 在哪张表 + 几格给人看的值（数据，不参与判定）。"""

    key: str
    sheet: str = ""
    cells: dict = field(default_factory=dict)      # 名字 → 原值（字）


@dataclass
class FileCatalog:
    """一份文件读出来的、可以挑的东西。`kind`：pieces（逐片明细）/ table（普通表格）/ text（只有文字）/ ""（没得挑）。"""

    path: str
    name: str = ""
    box: str = ""
    kind: str = ""
    key_header: str = "编号"
    rows: list[CatalogRow] = field(default_factory=list)
    #: 这份文件里有的样子（键，`ASPECTS` 顺序）
    aspects: list[str] = field(default_factory=list)
    #: 普通表格的列名（按列核时用）
    columns: list[str] = field(default_factory=list)
    #: 表格里每一行摆哪几格（「核对项」那扇窗的表头）
    show: list[str] = field(default_factory=list)

    def keys(self) -> list[str]:
        seen: list[str] = []
        for r in self.rows:
            if r.key and r.key not in seen:
                seen.append(r.key)
        return seen


@dataclass
class Catalog:
    files: list[FileCatalog] = field(default_factory=list)
    #: 每个框按跨框逐片比对那一份读法收的编号（框名 → `cross_box.BoxIndex`，按框的先后；2026-11-09 复核 critic-4）。
    #: 图纸上读出的玻璃只在这里（图纸不摆「核对项」，`files` 里没有它们的行）——只核几个编号时，这几片在哪几个框里有、
    #: 比了哪几样照它说，打的字里认编号也认它们
    piece_index: dict = field(default_factory=dict)

    def file(self, path: str) -> FileCatalog | None:
        want = _path_key(path)
        return next((f for f in self.files if _path_key(f.path) == want), None)

    def keys(self) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for f in self.files:
            for k in f.keys():
                if fold(k) not in seen:
                    seen.add(fold(k))
                    out.append(k)
        for idx in self.piece_index.values():
            for k in getattr(idx, "pieces", None) or {}:
                if fold(k) not in seen:
                    seen.add(fold(k))
                    out.append(k)
        return out

    def _box_rank(self, label: str) -> int:
        order = list(self.piece_index)
        return order.index(label) if label in order else len(order)

    def sheets(self) -> dict[str, list[str]]:
        """工作表名 → 这张表上的编号（只认逐片明细与表格）。"""
        out: dict[str, list[str]] = {}
        for f in self.files:
            for r in f.rows:
                if r.sheet:
                    out.setdefault(r.sheet, [])
                    if r.key not in out[r.sheet]:
                        out[r.sheet].append(r.key)
        return out

    def columns(self) -> list[str]:
        out: list[str] = []
        for f in self.files:
            for c in f.columns:
                if c not in out:
                    out.append(c)
        return out

    def boxes_having(self, key: str) -> list[str]:
        k = fold(key)
        out: list[str] = []
        for f in self.files:
            if f.box and f.box not in out and any(fold(r.key) == k for r in f.rows):
                out.append(f.box)
        for label, idx in self.piece_index.items():
            if label and label not in out and any(fold(x) == k for x in (getattr(idx, "pieces", None) or {})):
                out.append(label)
        return sorted(out, key=self._box_rank)

    def piece_boxes(self) -> list[str]:
        """有逐片明细或表格的框（按出现先后；图纸上读出玻璃的框也算，2026-11-09 复核 critic-4）。"""
        out: list[str] = []
        for f in self.files:
            if f.kind in ("pieces", "table") and f.rows and f.box not in out:
                out.append(f.box)
        for label, idx in self.piece_index.items():
            if label and label not in out and getattr(idx, "pieces", None):
                out.append(label)
        return sorted(out, key=self._box_rank)


def _path_key(path) -> str:
    return str(path or "").replace("\\", "/").casefold()


def _num_text(v) -> str:
    if v is None:
        return ""
    from bll.numfmt import fmt_num

    try:
        return fmt_num(v, 3) or ""
    except Exception:       # noqa: BLE001 - 给人看的一格，写不出就空着
        return str(v)


def catalog_of(boxes, *, key_column: str = "") -> Catalog:
    """各框读出来的东西收成可以挑的清单（只读、只归一编号，不补值）。"""
    from bll.check.rules import norm_glass_no

    files: list[FileCatalog] = []
    by_path: dict[str, FileCatalog] = {}

    def _get(box, path: str, kind: str) -> FileCatalog:
        k = _path_key(path)
        fc = by_path.get(k)
        if fc is None:
            name = ""
            for bf in getattr(box, "files", None) or []:
                if _path_key(getattr(bf, "path", "")) == k:
                    name = getattr(bf, "name", "") or ""
            fc = FileCatalog(path=str(path), name=name or Path(str(path)).name, box=getattr(box, "label", "") or "",
                             kind=kind)
            by_path[k] = fc
            files.append(fc)
        elif not fc.kind or (fc.kind == "text" and kind != "text"):
            fc.kind = kind
        return fc

    for box in boxes or []:
        for ml in getattr(box, "material_lists", None) or []:
            fc = _get(box, str(ml.source_file or ""), "pieces")
            fc.show = ["编号", "工作表", "宽", "高", "数量", "单价", "配置"]
            present = {"pieces"}
            for sheet in ml.sheets:
                for ln in sheet.lines:
                    key = norm_glass_no(ln.glass_no)
                    if not key:
                        continue
                    if ln.width_mm is not None or ln.height_mm is not None:
                        present.add("size")
                    if ln.qty is not None:
                        present.add("qty")
                    if ln.piece_area_m2 is not None or ln.total_area_m2 is not None:
                        present.add("area")
                    if ln.unit_price is not None or getattr(ln, "amount", None) is not None:
                        present.add("price")
                    if str(ln.product_config or "").strip():
                        present.add("config")
                    if str(ln.drawing_no or "").strip():
                        present.add("drawing")
                    fc.rows.append(CatalogRow(key=key, sheet=str(sheet.sheet_name or ""), cells={
                        "编号": key, "工作表": str(sheet.sheet_name or ""), "宽": _num_text(ln.width_mm),
                        "高": _num_text(ln.height_mm), "数量": _num_text(ln.qty),
                        "单价": _num_text(ln.unit_price), "配置": str(ln.product_config or "")}))
            fc.aspects = _ordered(set(fc.aspects) | present | {"total"})
        for ts in getattr(box, "task_sheets", None) or []:
            fc = _get(box, str(ts.source_file or ""), "pieces")
            fc.show = ["编号", "工作表", "宽", "高", "数量", "单价", "配置"]
            from bll.check.rules import task_sheet_label

            label = task_sheet_label(ts)
            for ln in ts.lines:
                key = norm_glass_no(ln.glass_no)
                if not key:
                    continue
                fc.rows.append(CatalogRow(key=key, sheet=label, cells={
                    "编号": key, "工作表": label, "宽": _num_text(ln.width_mm), "高": _num_text(ln.height_mm),
                    "数量": _num_text(ln.qty), "单价": "", "配置": str(ts.product_name or "")}))
            fc.aspects = _ordered(set(fc.aspects) | {"pieces", "size", "qty", "area", "config", "process", "drawing"})
        for c in getattr(box, "contracts", None) or []:
            fc = _get(box, str(c.source_file or ""), "")
            fc.aspects = _ordered(set(fc.aspects) | {"head", "price", "area", "total", "text"})
        for t in (getattr(box, "tables", None) or []):
            if not getattr(t, "ok", False):
                continue
            fc = _get(box, str(t.source or ""), "table")
            key = _table_key(boxes, t, key_column)
            fc.key_header = key or (t.headers[0] if t.headers else "")
            fc.columns = [h for h in t.headers if h]
            fc.show = [fc.key_header] + [h for h in fc.columns if h != fc.key_header][:6]
            for row in t.rows:
                kv = str(row.get(fc.key_header) or "").strip()
                if not kv:
                    continue
                fc.rows.append(CatalogRow(key=kv, sheet=str(t.sheet_name or ""),
                                          cells={h: str(row.get(h) or "") for h in fc.show}))
            fc.aspects = _ordered(set(fc.aspects) | {"pieces"} | {a for h in fc.columns for a in column_aspects(h)})
        for d in getattr(box, "documents", None) or []:
            fc = _get(box, str(getattr(d, "path", "") or ""), "text")
            fc.aspects = _ordered(set(fc.aspects) | {"text"})
        for dr in getattr(box, "drawings", None) or []:
            fc = _get(box, str(getattr(dr, "path", "") or ""), "")
            fc.aspects = _ordered(set(fc.aspects) | {"drawing"})
    return Catalog(files=[f for f in files if f.path], piece_index=_piece_index(boxes))


def _piece_index(boxes) -> dict:
    """每个有文件的框按跨框逐片比对那一份读法收一遍（`cross_box.index_box`，判据只此一份）。收不成就空着（照旧只看 `files`）。"""
    out: dict = {}
    try:
        from bll.check.cross_box import index_box

        for box in boxes or []:
            if getattr(box, "files", None) and hasattr(box, "material_lists"):
                out[getattr(box, "label", "") or ""] = index_box(box)
    except Exception as exc:    # noqa: BLE001 - 收不成只是少一样说法，核对照常
        print(f"[check.focus] 收逐片索引没成: {exc!r}", file=sys.stderr, flush=True)
    return out


def _table_key(boxes, table, key_column: str) -> str:
    """普通表格按哪一列当编号：同 `generic_diff` 对齐用的那一列（选过就是选的，没选就照它猜）。"""
    if key_column and key_column in (table.headers or []):
        return key_column
    others = [t for b in boxes or [] for t in (getattr(b, "tables", None) or [])
              if getattr(t, "ok", False) and t is not table]
    if others:
        try:
            from bll.check.generic_diff import guess_key_column

            left, _right, _why = guess_key_column(table, others[0])
            if left:
                return left
        except Exception:   # noqa: BLE001 - 猜不出就用第一列
            pass
    return table.headers[0] if table.headers else ""


def _ordered(keys) -> list[str]:
    want = set(keys)                # 先收成集合：传进来的常是生成器，只能走一遍
    return [k for k in ASPECT_KEYS if k in want]


def aspects_in(text: str, cfg: dict | None = None) -> set[str]:
    """一段字里说到了哪几样（按词表，NFKC + 小写比）。"""
    t = fold(text)
    out: set[str] = set()
    for key, words in params(cfg)["words"].items():
        if any(fold(w) and fold(w) in t for w in words):
            out.add(key)
    return out


#: 表头只剩一个字的那几种（「宽」「高（mm）」「W」）：词表里不放单字（「高」会认进「高透」），表头上它们就是那一样
_ONE_CHAR_COLUMNS = {"宽": "size", "高": "size", "长": "size", "w": "size", "h": "size", "数": "qty", "价": "price"}


def column_aspects(header: str, cfg: dict | None = None) -> set[str]:
    """一列的表头属于哪几样：词表认，再认表头只剩一个字的「宽 / 高 / 长」。"""
    got = aspects_in(header, cfg)
    core = re.sub(r"[\s（）()\[\]【】0-9/_\-.:：]|mm|㎜", "", fold(header))
    one = _ONE_CHAR_COLUMNS.get(core)
    if one:
        got.add(one)
    return got


# ---------------------------------------------------------------- 核对要求

@dataclass
class CheckFocus:
    """这一次核对的要求。全空 = 照全部核。"""

    text: str = ""                                    # 打的那句话（原话）
    aspects: list[str] = field(default_factory=list)  # 只核这几样（键）
    skip: list[str] = field(default_factory=list)     # 不核这几样
    items: list[str] = field(default_factory=list)    # 只核这几个编号
    skip_items: list[str] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)  # 普通表格只核这几列
    #: 打的字里像编号、框里却一个都没有的（「BL-999」）——报告里照实说
    missing: list[str] = field(default_factory=list)
    #: 打了字、一样都没认出来（照全部核）
    unread: bool = False
    #: 是不是模型翻出来的（只给日志与测试看）
    by_model: bool = False

    @property
    def active(self) -> bool:
        return bool(self.aspects or self.skip or self.items or self.skip_items or self.columns or self.missing)

    def to_dict(self) -> dict:
        return {"text": self.text, "aspects": list(self.aspects), "skip": list(self.skip), "items": list(self.items),
                "skip_items": list(self.skip_items), "columns": list(self.columns), "missing": list(self.missing),
                "unread": self.unread}

    @classmethod
    def from_dict(cls, d) -> "CheckFocus":
        d = d if isinstance(d, dict) else {}

        def _ls(name, allowed=None):
            vals = d.get(name)
            if not isinstance(vals, (list, tuple)):
                return []
            out = [str(v).strip() for v in vals if str(v).strip()]
            return [v for v in out if v in allowed] if allowed is not None else out

        return cls(text=str(d.get("text") or ""), aspects=_ls("aspects", ASPECT_ZH), skip=_ls("skip", ASPECT_ZH),
                   items=_ls("items"), skip_items=_ls("skip_items"), columns=_ls("columns"),
                   missing=_ls("missing"), unread=bool(d.get("unread")))


#: 像编号的一串（字母开头带数字，或带短横的数字）：打的字里认编号、认不出时报「框里没有」用
_CODE_RE = re.compile(r"[a-z]{1,6}[-_]?\d+[a-z0-9\-_]*|\d+-\d+[a-z0-9\-]*")
_CLAUSE_RE = re.compile(r"[，,。；;！!？?\n]")


def _find_keys(text_f: str, keys: list[str]) -> list[tuple[int, int, str]]:
    """折叠过的字里出现了哪几个编号：(起, 止, 编号)。编号前后不许贴着字母数字（「BL-50」不认进「BL-503」里）。"""
    out: list[tuple[int, int, str]] = []
    for key in sorted(keys, key=lambda k: -len(fold(k))):
        kf = fold(key)
        if len(kf) < 2:
            continue                    # 「1」「2」这种编号在字里认不准，只在「核对项」那扇窗里勾
        start = 0
        while True:
            i = text_f.find(kf, start)
            if i < 0:
                break
            j = i + len(kf)
            before = text_f[i - 1] if i > 0 else ""
            after = text_f[j] if j < len(text_f) else ""
            taken = any(a <= i < b or a < j <= b for a, b, _k in out)
            if not taken and not (before.isalnum() and before.isascii()) and not (after.isalnum() and after.isascii()):
                out.append((i, j, key))
            start = j
    return sorted(out)


def _tail_num(key: str) -> tuple[str, int] | None:
    m = re.match(r"^(.*?)(\d+)$", fold(key))
    return (m.group(1), int(m.group(2))) if m else None


def _expand_ranges(text_f: str, hits: list[tuple[int, int, str]], keys: list[str],
                   range_words: list[str], ends: list[str] | None = None) -> list[str]:
    """「BL-501 到 BL-510」「BL-501~510」：两头之间的编号（同前缀、尾数在两头之间，按框里读出来的认）。"""
    out: list[str] = []
    ends = ends if ends is not None else []   # 认成一段的另一头（框里没有它也不算「框里没有这个编号」）
    marks = [fold(w) for w in range_words if fold(w)]
    for n, (i, j, key) in enumerate(hits):
        rest = text_f[j:]
        mark = next((m for m in marks if rest.startswith(m)), "")
        if not mark:
            continue
        head = _tail_num(key)
        if head is None:
            continue
        prefix, lo = head
        after = rest[len(mark):]
        nxt = hits[n + 1] if n + 1 < len(hits) else None
        hi = None
        if nxt is not None and nxt[0] == j + len(mark):
            other = _tail_num(nxt[2])
            if other and other[0] == prefix:
                hi = other[1]
        if hi is None:
            m = re.match(r"([a-z0-9\-_]*?)(\d+)(?!\d)", after)
            if m and (not m.group(1) or m.group(1) == prefix):
                hi = int(m.group(2))
                ends.append(fold(m.group(0)))
        if hi is None:
            continue
        lo, hi = min(lo, hi), max(lo, hi)
        for k in keys:
            t = _tail_num(k)
            if t and t[0] == prefix and lo <= t[1] <= hi and k not in out:
                out.append(k)
    return out


def _sheet_cores(sheets) -> dict[str, str]:
    """工作表名 → 认它用的那一截（去掉开头的序号与结尾的「玻璃」「玻璃单」「单」「表」，至少两个字才认）。"""
    out: dict[str, str] = {}
    for name in sheets:
        core = fold(name)
        core = re.sub(r"^[0-9]+[-_.、 ]*", "", core)
        core = re.sub(r"(玻璃单|玻璃|料单|明细|单|表)$", "", core)
        if len(core) >= 2:
            out[name] = core
    return out


def _segments(raw: str, p: dict) -> list[tuple[str, bool]]:
    """一句话切成几段 (折叠过的字, 是不是「不核」的那一段)。

    先按标点切句；一句里再按否定词切：否定词**后面**有东西（「只核尺寸不核单价」「除了单价都核」）否定的是后面那一截；
    后面只剩「核 / 看 / 了」这类字（「单价不用核」）否定的是前面那一截。"""
    negs = sorted({fold(w) for w in p["negations"] if fold(w)}, key=len, reverse=True)
    fillers = sorted({fold(w) for w in p["fillers"] if fold(w)}, key=len, reverse=True)
    out: list[tuple[str, bool]] = []
    for clause in _CLAUSE_RE.split(raw):
        cf = fold(clause)
        if not cf:
            continue
        if not negs:
            out.append((cf, False))
            continue
        pieces = re.split("(" + "|".join(re.escape(w) for w in negs) + ")", cf)
        segs: list[list] = [[pieces[0], False]]
        for i in range(1, len(pieces), 2):
            after = pieces[i + 1] if i + 1 < len(pieces) else ""
            bare = after
            for w in fillers:
                bare = bare.replace(w, "")
            if bare.strip():
                segs.append([after, True])
            elif segs:
                segs[-1][1] = True          # 「单价不用核」：否定的是前面那一截
        out.extend((t, n) for t, n in segs if t)
    return out


def parse(text: str, catalog: Catalog | None = None, cfg: dict | None = None) -> CheckFocus:
    """打的一句话 → 核对要求（按词表，零模型）。认不出的样子、编号不猜。"""
    raw = str(text or "").strip()
    focus = CheckFocus(text=raw)
    if not raw:
        return focus
    p = params(cfg)
    catalog = catalog or Catalog()
    keys = catalog.keys()
    sheets = catalog.sheets()
    cores = _sheet_cores(sheets)
    columns = [c for c in catalog.columns() if len(fold(c)) >= 2]
    hints = [fold(w) for w in p["item_hints"] if fold(w)]
    places = sorted({fold(w) for w in p["place_words"] if fold(w)}, key=len, reverse=True)
    for cf, neg in _segments(raw, p):
        hits = _find_keys(cf, keys)
        ends: list[str] = []
        items = [k for _i, _j, k in hits] + _expand_ranges(cf, hits, keys, p["range_words"], ends)
        for name, core in cores.items():
            if core in cf:
                items.extend(k for k in sheets[name])
        found = aspects_in(_without_places(cf, places) if (not items and any(h in cf for h in hints)) else cf, cfg)
        # 「只核加工图上的弯钢半径」「不核图纸上的尺寸」：「加工图上」说的是在哪儿。拿掉说在哪儿的字之后还认得出别的样子，
        # 就按拿掉之后的认（原先读成「尺寸 + 图号」，否定时连图号核对一起跳过；2026-11-09）
        if "drawing" in found and any(w in cf for w in places):
            bare = aspects_in(_without_places(cf, places), cfg)
            if bare and "drawing" not in bare:
                found = bare
        # 列名本身就是一样（「数量」「宽」）且这一句已经认出那一样时不另记一列，不然「只核数量、《数量》」说两遍
        cols = [c for c in columns if fold(c) in cf and not (aspects_in(c, cfg) and aspects_in(c, cfg) <= found)]
        # 像编号、框里却没有的（「BL-999」）。只认这一句里没被认成编号的那几串
        taken = {fold(k) for k in items}
        strays = [m.group(0) for m in _CODE_RE.finditer(cf)
                  if m.group(0) not in taken and m.group(0) not in ends
                  and not any(m.group(0) in fold(k) for k in items)]
        if neg:
            focus.skip.extend(a for a in found if a not in focus.skip)
            focus.skip_items.extend(k for k in items if k not in focus.skip_items)
        else:
            focus.aspects.extend(a for a in found if a not in focus.aspects)
            focus.items.extend(k for k in items if k not in focus.items)
            focus.columns.extend(c for c in cols if c not in focus.columns)
            focus.missing.extend(s.upper() for s in strays if s.upper() not in focus.missing)
    focus.aspects = _ordered(focus.aspects)
    focus.skip = _ordered(a for a in focus.skip if a not in focus.aspects)
    focus.unread = not focus.active
    return focus


def _without_places(text_f: str, places: list[str]) -> str:
    """把「图纸上」「图上」这类说在哪儿的字拿掉（`parse` 认样子之前，见 `DEFAULTS["place_words"]`）。"""
    for w in places:
        text_f = text_f.replace(w, " ")
    return text_f


def merge(typed: CheckFocus | None, picks) -> CheckFocus:
    """打的字 + 在文件里勾的（`picks` = {路径: {"items": [...], "aspects": [...], "columns": [...]}}）并成一份。"""
    out = copy.deepcopy(typed) if typed is not None else CheckFocus()
    for pick in (picks or {}).values():
        if not isinstance(pick, dict):
            continue
        for name in ("items", "aspects", "columns"):
            vals = pick.get(name)
            if not isinstance(vals, (list, tuple)):
                continue
            cur = getattr(out, name)
            for v in vals:
                v = str(v).strip()
                if v and v not in cur and (name != "aspects" or v in ASPECT_ZH):
                    cur.append(v)
    out.aspects = _ordered(out.aspects)
    if out.active:
        out.unread = False
    return out


def from_args(args: dict, catalog: Catalog | None = None, cfg: dict | None = None) -> CheckFocus:
    """明言AI `check_files` 的参数：`focus`（用户原话，按词表认）+ `aspects` / `items` / `skip`（模型自己填的，程序再核一遍）。"""
    args = args if isinstance(args, dict) else {}
    typed = parse(str(args.get("focus") or ""), catalog, cfg)
    keys = {fold(k): k for k in (catalog.keys() if catalog else [])}

    def _vals(name):
        v = args.get(name)
        if isinstance(v, str):
            v = [x for x in re.split(r"[、,，\s]+", v) if x]
        return [str(x).strip() for x in v] if isinstance(v, (list, tuple)) else []

    for a in _vals("aspects"):
        a = _aspect_key(a)
        if a and a not in typed.aspects and a not in typed.skip:
            typed.aspects.append(a)
    for a in _vals("skip"):
        a = _aspect_key(a)
        if a and a not in typed.skip:
            typed.skip.append(a)
    for it in _vals("items"):
        got = keys.get(fold(it))
        if got:
            if got not in typed.items:
                typed.items.append(got)
        elif it.upper() not in typed.missing:
            typed.missing.append(it.upper())
    typed.aspects = _ordered(typed.aspects)
    typed.skip = _ordered(a for a in typed.skip if a not in typed.aspects)
    typed.unread = bool(typed.text) and not typed.active
    return typed


def _aspect_key(word: str) -> str:
    """样子的键或名字都认（「size」「尺寸」）。"""
    w = str(word or "").strip()
    if w in ASPECT_ZH:
        return w
    for k, name in ASPECTS:
        if fold(name) == fold(w):
            return k
    got = aspects_in(w)
    return sorted(got, key=ASPECT_KEYS.index)[0] if len(got) == 1 else ""


# ---------------------------------------------------------------- 模型翻译（打的字按词表一样都认不出时）

def wants_model(focus: CheckFocus | None, text: str, cfg: dict | None = None) -> bool:
    """这句话要不要问一次模型：打了字、词表一样都没认出来；或者说的是「那几片」「这些」却一个编号都没认出来。"""
    if focus is None or not str(text or "").strip():
        return False
    if not focus.active:
        return True
    if focus.items or focus.missing or focus.skip_items:
        return False
    t = fold(text)
    return any(fold(w) and fold(w) in t for w in params(cfg)["item_hints"])


def translate(text: str, catalog: Catalog | None = None, *, cfg: dict | None = None, llm_cfg: dict | None = None,
              chat_fn=None, should_stop=None) -> CheckFocus:
    """问一次模型把这句话翻成样子 / 编号 / 工作表，**程序再认一遍**（只认交给它的那几样、框里真有的编号）；
    词表已经认出的那几样照留，模型认出的并进去。

    模型用不上、没按格式回、翻出来的一样都认不得：回 `parse` 那一份（一样都没认出时 `unread=True`，照全部核）。"""
    base = parse(text, catalog, cfg)
    if not wants_model(base, text, cfg):
        return base
    catalog = catalog or Catalog()
    try:
        from bll.ai import llm_client

        llm_cfg = llm_cfg if llm_cfg is not None else llm_client.load_llm_config()
        if not chat_fn and (llm_cfg or {}).get("mock"):
            return base
        fn = chat_fn or llm_client.chat
        result = fn([{"role": "user", "content": _prompt(text, catalog)}], cfg=llm_cfg, temperature=0.0,
                    thinking=False, json_mode=True, should_stop=should_stop, stream_cb=lambda _piece: None)
        raw = llm_client.extract_json_object(str(getattr(result, "content", "") or ""))
    except Exception as exc:    # noqa: BLE001 - 翻不成就照全部核，原因进日志
        print(f"[check.focus] 翻译核对要求没成: {exc!r}", file=sys.stderr, flush=True)
        return base
    if not isinstance(raw, dict) or str(raw.get("unclear") or "").strip() and not any(
            raw.get(k) for k in ("aspects", "skip", "items", "sheets")):
        return base
    keys = {fold(k): k for k in catalog.keys()}
    sheets = catalog.sheets()
    out = copy.deepcopy(base)
    out.by_model = True
    before = (list(out.aspects), list(out.skip), list(out.items))
    for name, target in (("aspects", out.aspects), ("skip", out.skip)):
        for a in raw.get(name) or []:
            a = _aspect_key(a)
            if a and a not in target:
                target.append(a)
    for it in raw.get("items") or []:
        got = keys.get(fold(it))
        if got and got not in out.items:
            out.items.append(got)
    for sh in raw.get("sheets") or []:
        for name, its in sheets.items():
            if fold(name) == fold(sh):
                out.items.extend(k for k in its if k not in out.items)
    out.aspects = _ordered(out.aspects)
    out.skip = _ordered(a for a in out.skip if a not in out.aspects)
    out.unread = not out.active
    if (list(out.aspects), list(out.skip), list(out.items)) == before:
        return base                 # 模型没认出比词表多的东西
    return out


#: 交给模型的清单最多几行、图纸上的编号最多列几个（只给模型看的话术参数，同 `cross_box._SAMPLE_N` 的性质）
_PROMPT_ROWS = 300


def _drawing_codes(catalog: Catalog) -> dict[str, list[str]]:
    """每个框里**只从图纸上读出来**的编号（框名 → 编号，按框的先后；`Catalog.piece_index`，判据同 `BoxIndex.from_drawing`）。"""
    out: dict[str, list[str]] = {}
    for label, idx in (catalog.piece_index or {}).items():
        pieces = getattr(idx, "pieces", None) or {}
        nos = [no for no in pieces if pieces[no] and all(getattr(p, "src_kind", "") == "drawing" for p in pieces[no])]
        if nos:
            out[label] = nos
    return out


def _prompt(text: str, catalog: Catalog) -> str:
    """交给模型的那一段（只给模型看）。编号最多交 300 个，带配置与在哪个框，给「钢化的那几片」这类说法一个依据。

    图纸上读出的编号按框另列一段（2026-11-09 第二轮：原先只列表格里的行，图纸不摆「核对项」、`files` 里没有它们的行，
    「只核对图纸上有的那几片」模型分不出哪几片在图纸上）。"""
    names = "、".join(f"{k}（{n}）" for k, n in ASPECTS)
    rows = []
    for f in catalog.files:
        for r in f.rows:
            cfg_text = str(r.cells.get("配置") or "")
            rows.append(f"{r.key}｜{r.sheet}｜{cfg_text}｜{f.box}")
            if len(rows) >= _PROMPT_ROWS:
                break
        if len(rows) >= _PROMPT_ROWS:
            break
    lines, left = [], _PROMPT_ROWS
    for label, nos in _drawing_codes(catalog).items():
        shown = nos[:max(0, left)]
        left -= len(shown)
        lines.append(f"「{label}」图纸上读出的 {len(nos)} 个编号：{'、'.join(shown)}" + (" 等" if len(shown) < len(nos) else ""))
    drawn = ("用户说「图纸上有的那几片」「图上那几片」，说的就是下面这些（按框列，只从图纸上读出来的）：\n"
             + "\n".join(lines) + "\n") if lines else ""
    sheet_names = "、".join(catalog.sheets()) or "（没有）"
    return (
        "你在帮核对功能读懂用户这一次的核对要求。只输出一个 JSON 对象，不要别的字。\n"
        "格式：{\"aspects\": [要核的样子的键], \"skip\": [不核的样子的键], \"items\": [只核的编号], "
        "\"sheets\": [只核的工作表名], \"unclear\": \"看不懂时写一句为什么，看得懂写空串\"}\n"
        f"样子只能从这几个键里挑：{names}。\n"
        f"工作表名只能从这里挑：{sheet_names}。\n"
        "编号只能从下面的清单里挑（编号｜工作表｜配置｜在哪个框），清单里没有的不要写：\n"
        + "\n".join(rows) + "\n"
        + drawn
        + "看不出用户要核哪几样、哪几片，就把前四格写空，unclear 写原因。不要猜一个相近的。\n"
        f"用户的核对要求：{json.dumps(str(text), ensure_ascii=False)}")


# ---------------------------------------------------------------- 生效

def wants_items(focus: CheckFocus | None, text: str = "") -> bool:
    """这一趟要不要放开上限（见文件头第 2 条）：要求里有编号，或打的字里有像编号的一串。"""
    if focus is not None and (focus.items or focus.skip_items):
        return True
    return bool(_CODE_RE.search(fold(text)))


def cfg_for(cfg: dict | None, focus: CheckFocus | None, text: str = "") -> dict:
    """只核几个编号时把那几条规则「最多列几条」的上限放开（复制一份，不改调用方的）。"""
    cfg = cfg or {}
    if not wants_items(focus, text):
        return cfg
    lift = params(cfg)["lift_max_report"]
    out = copy.deepcopy(cfg)
    for section, rule_id, key in _LIFT_KEYS:
        sec = out.setdefault(section, {})
        if not isinstance(sec, dict):
            continue
        target = sec
        if rule_id is not None:
            target = sec.setdefault(rule_id, {})
            if not isinstance(target, dict):
                continue
        try:
            current = int(target.get(key) or 0)
        except (TypeError, ValueError):
            current = 0
        target[key] = max(current, lift)
    return out


def _get(f, name: str):
    return f.get(name) if isinstance(f, dict) else getattr(f, name, None)


def aspects_of(f) -> set[str]:
    """这一条发现属于哪几样：规则自己写了就用它写的，没写按 `RULE_ASPECTS`。"""
    got = _get(f, "aspects")
    if isinstance(got, (list, tuple)) and got:
        return {str(a) for a in got if str(a) in ASPECT_ZH}
    return set(RULE_ASPECTS.get(str(_get(f, "rule_id") or ""), ()))


_WHERE_ITEM_RE = re.compile(r"(?:玻璃编号|楼层编号)\s*([^/　（）]+)")
_MSG_ITEM_RE = re.compile(r"(?:玻璃编号|编号|楼层编号)「([^」]+)」")
_KEY_RE = re.compile(r"（[^=（）]+=([^（）]+)）")
_TABLE_MSG_RE = re.compile(r"《[^》]+》「([^」]+)」")


def items_of(f) -> set[str]:
    """这一条发现说的是哪几片（折叠过的编号）：规则写了 `item` 就用它，没写按出处与正文里的结构认。"""
    from bll.check.rules import norm_glass_no

    out: set[str] = set()
    own = str(_get(f, "item") or "").strip()
    if own:
        out.add(fold(norm_glass_no(own)))
    for name in ("where", "where_text", "at_where"):
        text = str(_get(f, name) or "")
        for m in _WHERE_ITEM_RE.finditer(text):
            out.add(fold(norm_glass_no(m.group(1).strip())))
        for m in _KEY_RE.finditer(text):
            out.add(fold(m.group(1).strip()))
    msg = str(_get(f, "message") or "")
    for rx in (_MSG_ITEM_RE, _TABLE_MSG_RE):
        for m in rx.finditer(msg):
            out.add(fold(norm_glass_no(m.group(1).strip())))
    out.discard("")
    return out


def columns_of(f) -> set[str]:
    """普通表格那几条说的是哪几列（折叠过的列名）：规则写了 `column` 就用它，没写认正文里《列名》那几处
    （2026-11-04 起逐格差异那一句不再套《》，靠 `column`；库里存着的老发现与「多了几列」那几句照旧认《》）。"""
    own = str(_get(f, "column") or "").strip()
    if own:
        return {fold(own)}
    msg = str(_get(f, "message") or "")
    return {fold(m) for m in re.findall(r"《([^》]+)》", msg)}


def _cannot(f, cfg) -> bool:
    from bll.check.present import bucket_of

    return bucket_of(str(_get(f, "severity") or ""), cfg=cfg, rule_id=str(_get(f, "rule_id") or "")) == "cannot_check"


def in_focus(f, focus: CheckFocus, cfg: dict | None = None) -> bool:
    """这一条摆不摆（见文件头「怎么生效」）。"""
    if not focus.active:
        return True
    asp = aspects_of(f)
    if not asp and _cannot(f, cfg):
        return True                 # 说的不是哪一样的「没核成」（「框与框之间没得比」）：恒摆，不然「没发现问题」是假话
    cols = columns_of(f)
    want_cols = {fold(c) for c in focus.columns}
    if focus.aspects or focus.columns:
        hit = bool(asp & set(focus.aspects)) or bool(cols & want_cols)
        if not hit:
            return False
    if focus.skip and asp and asp <= set(focus.skip):
        return False
    if _cannot(f, cfg):
        # 没核成的不按编号筛（见文件头第 1 条）；只核几个编号时，说的不是一片一片那几样的不摆
        if (focus.items or focus.missing) and asp and not asp & ITEM_ASPECTS:
            return False
        return True
    its = items_of(f)
    if (focus.items or focus.missing) and not its and str(_get(f, "rule_id") or "") == _LEFT_OUT_RULE:
        # 「图纸没读出来 / 没参与逐片比对」那几条提醒说的是这一趟哪几份没参与比，点名的那几片多半就在那几份上，
        # 不按编号筛（第二轮：原先筛掉了，报告写「另有 1 处问题不在这次要求里」，为什么没比成一个字都看不到）
        return True
    if focus.items or focus.missing:
        # 点名的编号框里一个都没有（只写了「BL-999」）：要处理的一条都不摆，别把整份报告当成它的答案
        if not its & {fold(k) for k in focus.items}:
            return False
    if focus.skip_items and its and its <= {fold(k) for k in focus.skip_items}:
        return False
    return True


@dataclass
class Focused:
    """按要求筛过的一份。`hidden`：要处理的里不在要求里、没摆出来的条数。
    `focus`：按的是哪一份要求（`checked_rules` 照它筛「这一次跑过的规则」）。"""

    findings: list = field(default_factory=list)
    tallies: list = field(default_factory=list)
    hidden: int = 0
    lines: list = field(default_factory=list)       # 报告抬头下面那几行（「只核：…」「…框里没有」）
    focus: CheckFocus | None = None


def apply(findings, tallies, focus: CheckFocus | None, catalog: Catalog | None = None,
          cfg: dict | None = None) -> Focused:
    """按要求筛一份核对结果（规则照全跑过了，这里只挑摆哪几条）。"""
    findings = list(findings or [])
    tallies = list(tallies or [])
    if focus is None or not focus.active:
        lines = [unread_said(focus.text)] if (focus is not None and focus.unread and focus.text) else []
        return Focused(findings=findings, tallies=tallies, lines=lines)
    kept, hidden = [], 0
    for f in findings:
        if in_focus(f, focus, cfg):
            kept.append(f)
        elif not _cannot(f, cfg):
            hidden += 1
    if focus.items or focus.missing:
        # 计数是全部编号的，拿它说选中那几片就是编数（文件头第 3 条）；跨框逐片那一条另按这几片自己数一遍
        # （2026-11-09 复核 critic-4：原先一条不留，这几片明明都比过、都对上了，开头却写「这一次什么都没核成。」）
        kept_tallies = _item_tallies(focus, catalog, tallies)
    elif focus.aspects or focus.skip or focus.columns:
        kept_tallies = [t for t in tallies if _rule_in(str(_get(t, "rule_id") or ""), focus)]
    else:
        kept_tallies = tallies
    lines = [said(focus)]
    lines.extend(coverage(focus, catalog))
    if hidden:
        lines.append(f"另有 {hidden} 处问题不在这次要求里。")
    return Focused(findings=kept, tallies=kept_tallies, hidden=hidden, lines=[x for x in lines if x], focus=focus)


def _rule_in(rule_id: str, focus: CheckFocus) -> bool:
    asp = set(RULE_ASPECTS.get(rule_id, ()))
    if focus.aspects or focus.columns:
        if not asp & set(focus.aspects):
            return False
    if focus.skip and asp and asp <= set(focus.skip):
        return False
    return True


#: 只核几个编号时另按这几片数一遍的那一条（跨框逐片：尺寸、数量、弯钢半径）
_ITEM_RULE = "box-piece-diff"


def _item_counts(focus: CheckFocus, catalog: Catalog | None):
    """点名的那几片在各框之间比了哪几样（`cross_box.item_counts`，口径同跨框逐片那一条）。"""
    from bll.check.cross_box import item_counts

    idxs = list((catalog.piece_index if catalog is not None else {}).values())
    return item_counts(idxs, [fold(k) for k in focus.items], fold)


def _item_tallies(focus: CheckFocus, catalog: Catalog | None, tallies) -> list:
    """只核几个编号时跨框逐片那一条只算这几片的计数（2026-11-09 复核 critic-4）：两边都写了宽高、比过尺寸的才算
    （同 `cross_box._piece_diff`）。**一片尺寸都没比成、只比了数量**（按样子只核数量，或点名的几片两边都没写宽高——S 弧）
    记成「逐片数量 N 个」（`cross_box.QTY_ONLY_UNIT`，第二轮：原先只核数量也叫「逐片尺寸数量」，只核几片 S 弧时开头写
    「这一次什么都没核成」，而 coverage 那一行写着「比了数量」，两句打架）。那一条这一趟没跑、或按样子筛掉了，一条不留。"""
    if not focus.items or not _rule_in(_ITEM_RULE, focus):
        return []
    if not any(str(_get(t, "rule_id") or "") == _ITEM_RULE for t in tallies or []):
        return []
    from bll.check.cross_box import PIECE_UNIT, PRESENT_UNIT, QTY_ONLY_UNIT
    from schemas.order import CheckTally

    got = _item_counts(focus, catalog)
    unit = PIECE_UNIT
    if focus.aspects and "size" not in focus.aspects:
        done, unit = (got.qty, QTY_ONLY_UNIT) if "qty" in focus.aspects else (got.in_all, PRESENT_UNIT)
    elif got.sized:
        done = got.sized
    elif not focus.aspects or "qty" in focus.aspects:
        done, unit = got.qty, QTY_ONLY_UNIT
    else:
        done = []                     # 只核尺寸、点名的几片尺寸一片都没比成：要求里的那一样一项都没比

    skipped = len(got.in_all) - len(done)
    return [CheckTally(rule_id=_ITEM_RULE, compared=len(done), skipped=max(0, skipped), unit=unit,
                       note=f"只算这一次点名的 {len(focus.items)} 个编号里{''.join(f'「{b}」' for b in got.boxes)}"
                            f"都有的 {len(got.in_all)} 个")]


def checked_rules(focused: "Focused", checked) -> list[str]:
    """报告用的「这一次跑过的规则」：按样子筛时只留属于这几样的；**只核几个编号时只留另按这几片数过的那一条**
    （跨框逐片，`_item_tallies`）——别的规则跑的是全部编号，拿它说「这几片没报问题」就是编（这几片在哪几个框里有由 `coverage` 说）。"""
    checked = list(checked or [])
    focus = focused.focus
    if focus is None or not focus.active:
        return checked
    if focus.items or focus.missing:
        have = {str(_get(t, "rule_id") or "") for t in focused.tallies or []}
        return [r for r in checked if r in have]
    return [r for r in checked if _rule_in(r, focus)]


def said(focus: CheckFocus | None) -> str:
    """报告抬头下面那一句：这一次只核什么（数据：人提的要求，程序读成的样子）。"""
    if focus is None or not focus.active:
        return ""
    names = "、".join([ASPECT_ZH[a] for a in focus.aspects] + [f"《{c}》" for c in focus.columns])
    bits = []
    if focus.items and names:
        bits.append(f"只核{_items_said(focus.items)}的{names}")
    elif focus.items:
        bits.append(f"只核{_items_said(focus.items)}")
    elif names:
        bits.append(f"只核{names}")
    if focus.skip:
        bits.append("不核" + "、".join(ASPECT_ZH[a] for a in focus.skip))
    if focus.skip_items:
        bits.append("不核" + _items_said(focus.skip_items))
    if not bits:
        return ""
    return "这一次" + "，".join(bits) + "。"


def _items_said(items) -> str:
    items = list(items)
    if len(items) <= 6:
        return "编号 " + "、".join(items)
    return f"编号 {'、'.join(items[:5])} 等 {len(items)} 个"


def coverage(focus: CheckFocus, catalog: Catalog | None) -> list[str]:
    """只核几个编号时：这几个在哪几个框里有、哪几个框里没有（直接数框里读出来的，铁律 3）。"""
    out: list[str] = []
    if focus.missing:
        out.append(f"框里没有这几个编号：{'、'.join(focus.missing[:8])}"
                   + (f" 等 {len(focus.missing)} 个" if len(focus.missing) > 8 else "") + "。")
    if not focus.items or catalog is None:
        return out
    boxes = catalog.piece_boxes()
    if len(boxes) < 2:
        return out
    lacking: dict[str, list[str]] = {}
    for key in focus.items:
        have = catalog.boxes_having(key)
        for b in boxes:
            if b not in have:
                lacking.setdefault(b, []).append(key)
    for b in boxes:
        miss = lacking.get(b) or []
        if miss:
            out.append(f"「{b}」里没有：{'、'.join(miss[:8])}" + (f" 等 {len(miss)} 个" if len(miss) > 8 else "") + "。")
    said = _compared_said(focus, catalog)
    if said:
        out.append(said)
    return out


def _compared_said(focus: CheckFocus, catalog: Catalog) -> str:
    """这几片比了哪几样（数据：直接数框里读出来的，2026-11-09 复核 critic-4）。几个框里都有的一个都没有就不说。

    不是每一片都比过的那一样写成「N 片的…」（第二轮：39 片里只有几片是弯的，原先写「比了尺寸、数量、弯钢半径」，
    读着像 39 片都比了半径）。"""
    got = _item_counts(focus, catalog)
    if not got.in_all:
        return ""
    n = len(got.in_all)
    what = [name if len(nos) == n else f"{len(nos)} 片的{name}"
            for name, key, nos in (("尺寸", "size", got.sized), ("数量", "qty", got.qty),
                                   ("弯钢半径", "size", got.radius))
            if nos and (not focus.aspects or key in focus.aspects)]
    boxes = "".join(f"「{b}」" for b in got.boxes)
    line = f"这 {n} 个编号{boxes}里都有，" + (f"比了{'、'.join(what)}" if what else "一样都没比成")
    half = len(got.half)
    blank = n - len(got.sized) - half
    if (blank or half) and (not focus.aspects or "size" in focus.aspects):
        # 一片尺寸都没比成（点名的是 S 弧这类）也说一句为什么，不然「比了数量」读着像尺寸没在要求里
        # 「没有宽高」不说「没写」：图纸那一边没读出来的也在里面（`cross_box.BoxIndex.read_not_written`）。
        # 只写了宽或只写了高的那一格照比（2026-11-09 第三轮，`cross_box._written_off`），不说成「尺寸没比」
        some = bool(got.sized) or (blank and half)
        bits = []
        if half:
            bits.append((f"其中 {half} 个" if some else "") + "有一边只写了宽或高，只比了写着的那一格")
        if blank:
            bits.append((f"其中 {blank} 个" if some else "") + "有一边没有宽高，尺寸没比")
        line += "（" + "；".join(bits) + "）"
    return line + "。"


def unread_said(text: str) -> str:
    return f"「{str(text).strip()[:40]}」没认出要核什么，照全部核。"


def picks_said(pick: dict | None, catalog_file: FileCatalog | None = None) -> str:
    """核对框里那一格上写的字（数据：这份文件勾了哪几片、哪几样）。没勾过写「核对项：全部」。"""
    pick = pick if isinstance(pick, dict) else {}
    items = [str(x) for x in pick.get("items") or []]
    aspects = [a for a in pick.get("aspects") or [] if a in ASPECT_ZH]
    columns = [str(c) for c in pick.get("columns") or []]
    if not items and not aspects and not columns:
        return PICKS_ALL
    bits = []
    if items:
        n_all = len(catalog_file.keys()) if catalog_file else 0
        bits.append(PICKS_ITEMS.format(n=len(items)) + (PICKS_OF.format(total=n_all) if n_all else ""))
    names = [ASPECT_ZH[a] for a in aspects] + [f"《{c}》" for c in columns]
    if names:
        bits.append("、".join(names))
    return PICKS_PREFIX + PICKS_SEP.join(bits)


# ---------------------------------------------------------------- 名字（核对页、网页版「核对项」那一扇与「核对要求」那一格同一份）

#: 「核对要求」那一格的名字（占位与读屏名都是它）
FOCUS_NAME = "核对要求"
ITEMS_TITLE = "核对项"
SEARCH = "搜索"
ALL_ON = "全选"
ALL_OFF = "全不选"
OK = "确定"
CANCEL = "取消"
#: 「核对项」那一格上的字（`picks_said` 拼它们；网页版照这几句填空，同一份）
PICKS_PREFIX = "核对项："
PICKS_ALL = "核对项：全部"
PICKS_ITEMS = "{n} 个编号"
PICKS_OF = "（共 {total} 个）"
PICKS_SEP = " · "
