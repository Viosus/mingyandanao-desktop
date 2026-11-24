# -*- coding: utf-8 -*-
"""客户说某几块玻璃不做了：程序认出是哪几块，交回的逐片里拿掉、补行时不补回（2026-11-24）。

由来：用户「比对组3的识别不出正确玻璃片数的问题依然存在」。组3 = 聊天截图 + 西安miumiu 客供 PDF；PDF 第 3 页
「FX-40:439*3334*15mm=2件」下面紧接一行「926*3332*15mm=2件」（右下角 115×5 的缺口，读图那一步认成 L形），
聊天里客户说「这两块开缺口的，你们不要做了」，员工合同只列 FX-40 439×2，一共 5 片。存档的 14 次真跑里 2 次出了 7 片：
模型把 FX-40 两种尺寸一起丢了，`row_guard.restore_rows` 把程序自己整理的图纸清单当原件表、**只按编号**补行，
连客户说不做的那两块一起补了回去。删不删原先全靠模型照随包规则「不写入合同的玻璃」去删，时而删多、时而不删。

这一步是确定性的（铁律 1）：
- **只认散句**：`frame_text.plain_text_lines`（DWG / DXF 那几份与程序整理的图纸清单本来就不在里面），再去掉「|」表格行、
  「【」开头的标题行。一行按句读（，。；！？）切成小句，一句话要有**取消的说法**——前后紧挨着工序词的不算
  （「不用做均质」「均质不要做了」「这两块不要磨边」说的是不做那道工序，不是不做这块玻璃）。
- **指到哪几块**：取消的那一小句与它前面（同一句里）的两小句里找：编号、尺寸数（≥ 100 的数）、块数（「这两块」「2 片」）、
  特征词（缺口 / 缺角 → 异形里带缺口的那几种；异形；孔；门夹；弯 / 弧；圆；梯形 / 三角）。**一样都没有的不算**——
  「我厂里还有两块一起发广东的，我们自己做一下算了」只有块数，说的是客户自己那两块，不是这一单的。
- **对哪几块**：图上读出的那几片（`ai_form._figures_of`），同一编号同一尺寸算一组；没有图纸时拿交回的逐片当候选
  （只认编号与尺寸，特征没法核）。按编号、尺寸、特征筛：说了块数的，**恰好一组的数量等于块数**，或筛出来的几组加起来正好等于块数，
  才算；没说块数的，编号或尺寸点到的、或筛出来恰好一组的才算。**对不上一块都不去**（随包规则：对不上是哪几块的，一块都不删）。
- 拿掉（`drop`）：交回的逐片里编号对得上（或那一行没写编号）、长短边差得少的那几行；补行（`row_guard.restore_rows(skip=)`）时跳过。
  程序直接从 Excel 读的逐片（`sheet_facts`）同样拿掉——客户说不做的，哪种原件读出来的都不印。

说出去的话（`said`）只说结果：「原文里说不做了，没列：FX-40（926×3332，2 片）。」，与 row_guard 那一句同一个说法；
对不上的那一句只说事实（「原文说「…」，对不上是哪几块，没去掉。」）。词表在 `config/formats.yaml` 的 `cancelled_pieces` 段，
代码层 `DEFAULTS` 同值（升级上来的机器读不到新增的段）。纯函数，零 Qt、不读库。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

#: 词表与开关的缺省（`config/formats.yaml` 的 `cancelled_pieces` 段逐项同值，测试钉着）
DEFAULTS: dict = {
    "enabled": True,
    # 取消这几块的说法（长的排前面，正则按先后试）
    "cancel_words": ["不需要做", "不用加工", "不要加工", "不要做", "不用做", "不做了", "先不做", "暂不做", "别做",
                     "不要了", "不用了", "我们自己做", "我们自己来", "自己做", "取消", "作废", "撤掉", "去掉", "删掉",
                     "划掉", "不加工", "不做"],
    # 紧挨着取消说法的工序词：说的是不做那道工序，不是不做这块玻璃
    "process_words": ["均质", "钢化", "半钢", "磨边", "精磨", "粗磨", "倒角", "彩釉", "烤", "丝印", "喷砂", "打孔", "开孔", "钻孔",
                      "开夹", "门夹", "夹胶", "中空", "镀膜", "贴膜", "保护膜", "打标", "商标", "标", "包装", "木箱", "装箱",
                      "运", "送", "安装", "切", "边", "洗", "膜", "胶", "铝条", "氩", "充气", "飞边", "涂黑", "加工"],
    # 特征词 → 图上那一片要有的特征
    "notch_words": ["开缺口", "缺口", "缺角", "开口", "切角", "豁口", "挖缺", "凹口"],
    "irregular_words": ["异形"],
    "hole_words": ["打孔", "开孔", "带孔", "有孔", "孔"],
    "clamp_words": ["门夹", "开夹"],
    "curve_words": ["弯", "弧"],
    "round_words": ["圆形", "圆的"],
    # 尺寸与图上对得上的容差（毫米）
    "size_tol_mm": 2.0,
}

#: 小句之间的分隔（句读）与句子之间的分隔（只往同一句里找前面的小句）
_CLAUSE_SPLIT_RE = re.compile(r"[，,、；;]")
_SENTENCE_SPLIT_RE = re.compile(r"[。！!？?\n]")
_PIPE_RE = re.compile(r"[|｜]")
_COUNT_RE = re.compile(r"(\d+|[一二两三四五六七八九十]+)\s*(?:块|片|件|张|樘)")
_THIS_ONE_RE = re.compile(r"(?:这|那)(?:一)?(?:块|片|件|张)")
_NUM_RE = re.compile(r"(?<![\d.])(\d{3,5}(?:\.\d+)?)(?![\d.])")
_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
#: 认成「带缺口」的形状（`bll/dwg/shapes`）：L 形、切角矩形，或形状说明里写着缺角 / 切角的
_NOTCH_KINDS = ("L形", "切角矩形")


def _nfkc(text) -> str:
    return unicodedata.normalize("NFKC", str(text if text is not None else ""))


def _compact(text) -> str:
    return re.sub(r"\s+", "", _nfkc(text))


def settings(cfg: dict | None = None) -> dict:
    """`config/formats.yaml` 的 `cancelled_pieces` 段，现读现用；没这一段、写坏的那一格按 `DEFAULTS`。"""
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    raw = cfg
    if raw is None:
        try:
            from bll.config import load_formats_config

            raw = (load_formats_config() or {}).get("cancelled_pieces") or {}
        except Exception:  # noqa: BLE001 - 配置读不出就按缺省
            raw = {}
    if not isinstance(raw, dict):
        return out
    if isinstance(raw.get("enabled"), bool):
        out["enabled"] = raw.get("enabled")
    for key in ("cancel_words", "process_words", "notch_words", "irregular_words", "hole_words", "clamp_words",
                "curve_words", "round_words"):
        words = raw.get(key)
        if isinstance(words, (list, tuple)):
            got = [str(w).strip() for w in words if isinstance(w, (str, int, float)) and not isinstance(w, bool)]
            got = [w for w in got if w]
            if got or key not in ("cancel_words",):
                out[key] = list(dict.fromkeys(got))
    tol = raw.get("size_tol_mm")
    if isinstance(tol, (int, float)) and not isinstance(tol, bool) and 0 <= float(tol) <= 50:
        out["size_tol_mm"] = float(tol)
    return out


def norm_no(no) -> str:
    """比编号用的写法：同 `row_guard.norm_no`（「FX-40；异形」「FX-40\\nR1500」→「FX-40」，去空白、大写）。"""
    from bll.formats.row_guard import norm_no as _norm

    return _norm(no)


@dataclass
class Cancel:
    """认出来的一组「不做了」的玻璃。`no` 是比编号用的写法（空 = 没编号、只按尺寸认）；宽高 / 数量是图上（或交回的逐片里）那一组的。"""

    no: str = ""
    raw_no: str = ""
    w: float | None = None
    h: float | None = None
    qty: int | None = None
    said: str = ""                     # 原文那一句（数据）

    def label(self) -> str:
        size = f"{_fmt(self.w)}×{_fmt(self.h)}" if self.w and self.h else ""
        bits = [b for b in (size, f"{self.qty} 片" if self.qty else "") if b]
        head = self.raw_no or self.no or "没写编号的那一组"
        return f"{head}（{'，'.join(bits)}）" if bits else head


@dataclass
class Found:
    cancels: list[Cancel] = field(default_factory=list)
    #: 认出了「不做了」、却对不上是哪几块的那几句（原话）
    unresolved: list[str] = field(default_factory=list)

    def said(self) -> list[str]:
        out = []
        if self.cancels:
            out.append("原文里说不做了，没列：" + "、".join(c.label() for c in self.cancels) + "。")
        for s in self.unresolved:
            out.append(f"原文说「{s}」，对不上是哪几块，没去掉。")
        return out


def _fmt(v) -> str:
    from bll.numfmt import fmt_num

    return fmt_num(v) if v is not None else "-"


# ---------------------------------------------------------------- 认那一句

@dataclass
class _Ask:
    """一句「不做了」指到的东西。"""

    text: str
    nos: list[str] = field(default_factory=list)       # 句子里的原文片段（比编号用的写法在 `_match` 里算）
    sizes: list[float] = field(default_factory=list)
    count: int | None = None
    feats: set = field(default_factory=set)

    def pointed(self) -> bool:
        return bool(self.nos or self.sizes or self.feats)


def _cn_count(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    if token in _CN_DIGITS:
        return _CN_DIGITS[token]
    if len(token) == 2 and token[0] == "十" and token[1] in _CN_DIGITS:
        return 10 + _CN_DIGITS[token[1]]
    if len(token) == 2 and token[1] == "十" and token[0] in _CN_DIGITS:
        return _CN_DIGITS[token[0]] * 10
    return None


def _cancel_at(clause: str, prm: dict) -> bool:
    """这一小句里有没有「不做这块玻璃」的说法：取消的说法前后紧挨着工序词的不算。"""
    cw = sorted({str(w) for w in prm["cancel_words"] if str(w)}, key=len, reverse=True)
    pw = sorted({str(w) for w in prm["process_words"] if str(w)}, key=len, reverse=True)
    if not cw:
        return False
    for m in re.finditer("|".join(re.escape(w) for w in cw), clause):
        after = re.sub(r"^[了的这那个]+", "", clause[m.end():])
        before = clause[max(0, m.start() - 4):m.start()]
        before = re.sub(r"[的了个]+$", "", before)
        if any(after.startswith(w) for w in pw) or any(before.endswith(w) for w in pw):
            continue
        return True
    return False


def cancel_said(text, cfg: dict | None = None) -> bool:
    """这一句里有没有「这块不做了」的说法（工序那一种不算）。`row_guard` 判「原文说这个编号不做了」也用这一份。"""
    prm = settings(cfg)
    return any(_cancel_at(_compact(c), prm) for c in _CLAUSE_SPLIT_RE.split(_nfkc(text)) if c.strip())


def _paragraphs(lines) -> list[str]:
    """散句按段接起来：上一行没以句号问号叹号收尾的，与下一行用「，」接（截图抄字常把一条消息断成两行）；
    「|」表格行、「【」标题行、空行都断开。"""
    out: list[str] = []
    cur = ""
    for line in lines or []:
        s = str(line or "").strip()
        if not s or s.startswith("【") or len(_PIPE_RE.findall(s)) >= 2:
            if cur:
                out.append(cur)
            cur = ""
            continue
        cur = f"{cur}，{s}" if cur else s
        if re.search(r"[。！!？?]$", s):
            out.append(cur)
            cur = ""
    if cur:
        out.append(cur)
    return out


def _feats(text: str, prm: dict) -> set:
    found = set()
    for key, feat in (("notch_words", "notch"), ("irregular_words", "irregular"), ("hole_words", "hole"),
                      ("clamp_words", "clamp"), ("curve_words", "curve"), ("round_words", "round")):
        words = [str(w) for w in prm.get(key) or [] if str(w)]
        if any(w in text for w in words):
            found.add(feat)
    return found


def _asks_in(line: str, prm: dict, known_nos: list[str]) -> list[_Ask]:
    out: list[_Ask] = []
    for sentence in _SENTENCE_SPLIT_RE.split(_nfkc(line)):
        clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(sentence)]
        clauses = [c for c in clauses if c]
        for i, clause in enumerate(clauses):
            if not _cancel_at(_compact(clause), prm):
                continue
            scope = clauses[max(0, i - 2):i + 1]
            text = "，".join(scope)
            flat = _compact(text)
            ask = _Ask(text=text)
            upper = flat.upper()
            for raw in known_nos:
                n = norm_no(raw)
                if n and re.search(rf"(?<![0-9A-Z]){re.escape(n)}(?![0-9A-Z])", upper):
                    ask.nos.append(n)
            ask.nos = list(dict.fromkeys(ask.nos))
            nums = [float(x) for x in _NUM_RE.findall(flat)]
            # 编号里的数（FX-40 的 40、BL-503 的 503）不当尺寸
            no_digits = {float(d) for n in ask.nos for d in re.findall(r"\d+", n)}
            ask.sizes = [v for v in nums if v >= 100 and v not in no_digits]
            got = _COUNT_RE.search(flat)
            if got:
                ask.count = _cn_count(got.group(1))
            elif _THIS_ONE_RE.search(flat):
                ask.count = 1
            ask.feats = _feats(flat, prm)
            out.append(ask)
    return out


# ---------------------------------------------------------------- 对哪几块

@dataclass
class _Group:
    no: str
    raw_no: str
    w: float | None
    h: float | None
    qty: int | None
    feats: set


def _fig_feats(f) -> set:
    feats = set()
    shape = str(getattr(f, "shape", "") or "")
    kind = str(getattr(f, "kind", "") or "")
    text = str(getattr(f, "shape_text", "") or "")
    if shape == "异形":
        feats.add("irregular")
        if kind in _NOTCH_KINDS or "缺角" in text or "切角" in text or kind.endswith("边形"):
            feats.add("notch")
    if int(getattr(f, "clamps", 0) or 0) > 0:
        feats.update({"clamp", "notch"})
    if int(getattr(f, "holes", 0) or 0) > 0:
        feats.add("hole")
    if getattr(f, "curved", False) or getattr(f, "radius", None) or "弧" in kind or "拱" in kind or "扇" in kind:
        feats.add("curve")
    if "圆" in kind:
        feats.add("round")
    return feats


def _groups_from_figures(figures) -> list[_Group]:
    groups: dict = {}
    for f in figures or []:
        no = norm_no(getattr(f, "glass_no", "") or "")
        w, h = getattr(f, "width", None), getattr(f, "height", None)
        key = (no, round(float(w)) if w else None, round(float(h)) if h else None)
        q = getattr(f, "qty", None)
        if key in groups:
            g = groups[key]
            g.qty = (g.qty or 0) + q if (g.qty is not None and q is not None) else None
            g.feats |= _fig_feats(f)
            continue
        groups[key] = _Group(no, str(getattr(f, "glass_no", "") or ""), float(w) if w else None,
                             float(h) if h else None, int(q) if q is not None else None, _fig_feats(f))
    return list(groups.values())


def _groups_from_items(items) -> list[_Group]:
    from bll.numfmt import parse_num

    groups: dict = {}
    for it in items or []:
        if not isinstance(it, dict):
            continue
        raw_no = str(it.get("glass_no") or "").strip()
        no = norm_no(raw_no)
        h, w, q = parse_num(it.get("height_mm")), parse_num(it.get("width_mm")), parse_num(it.get("qty"))
        key = (no, round(w) if w else None, round(h) if h else None)
        if key in groups:
            g = groups[key]
            g.qty = (g.qty or 0) + int(q) if (g.qty is not None and q is not None) else None
            continue
        groups[key] = _Group(no, raw_no.partition("\n")[0], w, h, int(q) if q is not None else None, set())
    return list(groups.values())


def _size_hits(g: _Group, sizes: list[float], tol: float) -> bool:
    dims = [d for d in (g.w, g.h) if d]
    return all(any(abs(d - s) <= tol for d in dims) for s in sizes)


def _resolve(ask: _Ask, groups: list[_Group], prm: dict, *, has_feats: bool) -> list[_Group] | None:
    """这一句指到哪几组；对不上回 None。`has_feats`：候选里有没有特征可核（交回的逐片里没有形状）。"""
    if ask.feats and not has_feats:
        if not (ask.nos or ask.sizes):
            return None
    tol = float(prm["size_tol_mm"])
    hit = []
    for g in groups:
        if ask.nos and g.no not in ask.nos:
            continue
        if ask.sizes and not _size_hits(g, ask.sizes, tol):
            continue
        if ask.feats and has_feats and not ask.feats <= g.feats:
            continue
        hit.append(g)
    if not hit:
        return None
    if ask.count is not None:
        exact = [g for g in hit if g.qty == ask.count]
        if len(exact) == 1:
            return exact
        if len(hit) > 1 and all(g.qty is not None for g in hit) and sum(g.qty for g in hit) == ask.count:
            return hit
        if len(hit) == 1 and hit[0].qty is None:
            return hit
        return None
    if len(hit) == 1:
        return hit
    if ask.nos and all(g.no in ask.nos for g in hit):
        return hit                     # 「FX-40 不做了」：这个编号下的都不做
    return None


def find(content, figures=None, items=None, cfg: dict | None = None) -> Found:
    """原文里客户说不做了的那几块。`figures`：图上读出的每一片（`ai_form._figures_of`）；没有图纸时拿 `items`（交回的逐片）当候选。"""
    prm = settings(cfg)
    out = Found()
    if not prm.get("enabled"):
        return out
    from bll.formats.frame_text import plain_text_lines

    figures = list(figures or [])
    groups = _groups_from_figures(figures) if figures else _groups_from_items(items)
    if not groups:
        return out
    known = list(dict.fromkeys(g.raw_no for g in groups if g.raw_no))
    seen: set = set()
    for para in _paragraphs(plain_text_lines(content)):
        for ask in _asks_in(para, prm, known):
            if not ask.pointed():
                continue
            picked = _resolve(ask, groups, prm, has_feats=bool(figures))
            if picked is None:
                if ask.text not in out.unresolved:
                    out.unresolved.append(ask.text)
                continue
            for g in picked:
                key = (g.no, g.w, g.h)
                if key in seen:
                    continue
                seen.add(key)
                out.cancels.append(Cancel(no=g.no, raw_no=g.raw_no, w=g.w, h=g.h, qty=g.qty, said=ask.text))
    return out


def merge(*founds: Found) -> Found:
    """两遍抄字各认一回（图片、扫描件两遍抄出来的字可能不一样）：并起来，两遍都按同一份拿掉，比两遍时不多出不一样的行。"""
    out = Found()
    seen: set = set()
    for f in founds:
        if f is None:
            continue
        for c in f.cancels:
            key = (c.no, c.w, c.h)
            if key not in seen:
                seen.add(key)
                out.cancels.append(c)
        for s in f.unresolved:
            if s not in out.unresolved:
                out.unresolved.append(s)
    # 一遍认出了是哪几块、另一遍没对上的：以认出来的为准，不再说「对不上」
    if out.cancels:
        said = {c.said for c in out.cancels}
        out.unresolved = [s for s in out.unresolved if s not in said]
    return out


def matches(cancels, no, h, w, cfg: dict | None = None) -> bool:
    """这一片（编号、高、宽）是不是「不做了」的那几块里的：编号对得上（或这一片 / 那一组没写编号），长短边都差得少。"""
    from bll.numfmt import parse_num

    tol = float(settings(cfg)["size_tol_mm"])
    n = norm_no(no)
    hv, wv = parse_num(h), parse_num(w)
    for c in cancels or []:
        if c.no and n and c.no != n:
            continue
        if c.w and c.h:
            if hv is None or wv is None:
                continue
            if abs(max(hv, wv) - max(c.w, c.h)) > tol or abs(min(hv, wv) - min(c.w, c.h)) > tol:
                continue
        elif not (c.no and n):
            continue
        return True
    return False


def drop(obj, cancels, cfg: dict | None = None) -> int:
    """交回的逐片里拿掉「不做了」的那几行（就地改）。回拿掉了几行。"""
    items = obj.get("items") if isinstance(obj, dict) else None
    if not isinstance(items, list) or not cancels:
        return 0
    keep = [it for it in items if not (isinstance(it, dict)
                                       and matches(cancels, it.get("glass_no"), it.get("height_mm"), it.get("width_mm"), cfg))]
    n = len(items) - len(keep)
    if n:
        obj["items"] = keep
    return n
