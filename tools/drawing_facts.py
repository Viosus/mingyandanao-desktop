"""图纸组的硬数据：一张图读出来、图纸清单里该有的那几样，怎么取、怎么和这张图的标准比。纯函数，零模型、不连库。

由来（2026-11-28）
------------------
用户报「261128高铁沿线的 dwg 做不出图纸清单」，随后问「为什么每次出现新的 dwg 都很有可能读不出来」。拿本机 37 张不同的真图纸
普查下来：约一半出得了玻璃清单，没出的多半是**图上有、我们的认法不认**（图签 tag 带冒号、编号写法不在正则里、编号写在块属性里…）。
读图那几个识别器各自只照一家绘图室写，一张图失败就加一条特例，**没有回归网**——命中率没人量过，修一处会不会坏另一处也只能临时去比。
用户拍板按「回归网 → 编号认法收成一份并放宽 → 按结构 / 按值认 → 认不出时让模型读约定」一步步做，这是第一步。

这里把「读对没读对」落成机器判得了的东西（照 `tools/compare_facts.py` 的样子）：
- **硬数据**（`facts_of`）：小图几张、每张的图号、每张的玻璃配置（图上原文）、玻璃清单里每个编号的宽 / 高 / 数量。
  就是 `bll.formats.drawing_sheets` 出图纸清单时摆进「每张小图」「玻璃清单」的那几样，取法与它同一份（`_read_all` / `_glass_rows`）。
- **标准**（每张图一份 `docs/图纸组/<图>/标准.json`，跟着图走、不进 git）：哪一项写着就核哪一项，没写的不核。
  标准照**员工照这张图开的合同 / 料单**与图上本来写着的东西定，不照程序今天读出来的定（照输出认标准，等于把今天的毛病认成对的）。
  `玻璃完整: true` 的图，程序多认出来的编号也算错（编号认法放宽时，多认就是这么量出来的）。
- **判**（`check` → `verdict`）：`对` / `已知`（不对的只有标准里写明「已知不稳」的那几项：量过、记在案、还没由程序兜住）/ `错`。
  回归网要拦的是没记在案的「错」；「已知」照样一条条印出来，等哪一步把它兜住了，从标准里拿掉。

用它的地方：`tools/run_drawing_corpus.py`（逐张跑、打命中率）、`tests/test_drawing_corpus*.py`（零模型进全套测试，本机没有图纸组就跳过）。
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

OK, KNOWN, WRONG = "对", "已知", "错"
#: 标准里一张图的这一项：哪几项（`check` 交回的「项」）是记在案的不稳
KNOWN_KEY = "已知不稳"
#: 尺寸容差（毫米）：员工开单常把图上的小数取整（1654.33 写 1654）
SIZE_TOL = 1.0
#: 标准里写它 = 这一项就该是空的（比如参数化加工图上本来就没有玻璃编号）
NONE_WORD = "无"

STANDARD_NAME = "标准.json"
DRAWING_NAME = "图纸.dxf"

_MARK_SPLIT = re.compile(r"[；;]")


def fold(text) -> str:
    """比字用：全角半角归一、去掉所有空白、不分大小写；编号后面「；异形」这类记号不算编号本身。"""
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()
    return _MARK_SPLIT.split(s)[0] if s else ""


def _num(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    if f != f:
        return None
    return int(round(f)) if abs(f - round(f)) < 1e-9 else round(f, 3)


# ---------------------------------------------------------------- 硬数据

def facts_of_ones(ones) -> dict:
    """`drawing_sheets._read_all` 交回的那几份 → 硬数据（几份并在一起，同图纸清单）。"""
    from bll.dwg.pieces import load_params
    from bll.formats import drawing_sheets as ds

    readable = [o for o in ones if o.read.doc is not None]
    sheets: list[dict] = []
    prefixes = list(load_params()["config_hint_prefixes"])
    for o in readable:
        idx = o.read.sheets
        for s in (idx.sheets if idx is not None else []):
            cfg = list(dict.fromkeys(ds._config_lines(s, prefixes) + ds._form_configs(o, s.title)))
            sheets.append({"图号": s.fields.get("图号", ""), "图名": s.fields.get("图名", ""), "配置": cfg})
    glass: dict[str, list[dict]] = {}
    shown: dict[str, str] = {}
    for row in ds._glass_rows(readable):
        key = fold(row.get("glass_no"))
        if not key:
            continue
        shown.setdefault(key, str(row.get("glass_no")))
        glass.setdefault(key, []).append({"宽": _num(row.get("width")), "高": _num(row.get("height")),
                                          "数量": _num(row.get("qty"))})
    # 「孔与门夹」那张表里认出的轮廓（没写编号的玻璃只能在这里核：宽、高、孔、门夹）
    from bll.dwg.bubbles import worth_marking

    outlines: list[dict] = []
    for o in readable:
        fx = getattr(o.read, "features", None)
        for f in (fx.figures if fx is not None else []):
            if worth_marking(f):
                outlines.append({"编号": str(f.glass_no or ""), "宽": _num(f.width), "高": _num(f.height),
                                 "孔": int(f.holes or 0), "门夹": int(f.clamps or 0)})
    return {
        "读得了": bool(readable),
        "为什么读不了": "；".join(o.read.why for o in ones if o.read.why),
        "小图": len(sheets),
        "小图明细": sheets,
        "玻璃": glass,
        "玻璃原文": shown,
        "轮廓": outlines,
    }


def read_facts(path: Path) -> dict:
    """读一张图（DXF 直接读；DWG 走转换），交回硬数据。读完把解析好的文档放掉（大图纸几百 MB）。"""
    from bll.formats import drawing_sheets as ds

    ones = ds._read_all([Path(path)])
    try:
        return facts_of_ones(ones)
    finally:
        for o in ones:
            o.read.ezdoc = None


# ---------------------------------------------------------------- 标准

def load_standard(folder: Path) -> dict | None:
    p = Path(folder) / STANDARD_NAME
    if not p.is_file():
        return None
    return json.loads(p.read_text(encoding="utf-8-sig"))


def corpus_root() -> Path:
    return Path(__file__).resolve().parents[1] / "docs" / "图纸组"


def corpus_items(root: Path | None = None) -> list[Path]:
    """图纸组里有标准、有图的那几张（按文件夹名排）。"""
    root = root or corpus_root()
    if not root.is_dir():
        return []
    return [d for d in sorted(root.iterdir())
            if d.is_dir() and (d / STANDARD_NAME).is_file() and (d / DRAWING_NAME).is_file()]


# ---------------------------------------------------------------- 判

@dataclass
class Item:
    key: str            # 项：小图 / 图号 / 配置 / 轮廓 / 玻璃编号 / 多认 / 尺寸 / 数量
    verdict: str
    detail: str = ""
    bad: list[str] = field(default_factory=list)   # 这一项里没对上的编号（全量，说明里只摆前几个）


def _size_ok(want, got) -> bool:
    w = _num(want)
    if w is None:
        return True
    g = _num(got)
    return g is not None and abs(float(g) - float(w)) <= SIZE_TOL


def _entries(spec) -> list[dict]:
    """标准里一个编号的写法：一个 {宽, 高, 数量}，或几个（同一编号几种尺寸）。"""
    if spec is None:
        return [{}]
    if isinstance(spec, list):
        return [e if isinstance(e, dict) else {} for e in spec] or [{}]
    return [spec] if isinstance(spec, dict) else [{}]


def check(facts: dict, std: dict) -> list[Item]:
    """一张图的硬数据对一份标准 → 逐项的判。标准里没写的项不核。

    「已知不稳」里写项名（「尺寸」）是整项记在案；写「项:编号」（「尺寸:BL-07」）只记那一片——
    整项豁免会把同一项里别的编号后来出的错一起盖住，能落到编号上就落到编号上。
    """
    known = set(std.get(KNOWN_KEY) or [])
    items: list[Item] = []

    def add(key: str, ok: bool, detail: str = "", bad: list[str] | None = None) -> None:
        if ok:
            items.append(Item(key, OK, detail))
            return
        whole = key in known
        each = bool(bad) and all(f"{key}:{b}" in known for b in bad)
        items.append(Item(key, KNOWN if (whole or each) else WRONG, detail, list(bad or [])))

    if not facts.get("读得了"):
        add("读得了", False, facts.get("为什么读不了") or "读不了")
        return items

    if std.get("小图") is not None:
        want = int(std["小图"])
        add("小图", facts["小图"] == want, f"应 {want} 张，读出 {facts['小图']} 张")

    if std.get("图号") is not None:
        want_nos = [fold(x) for x in std["图号"]]
        got_nos = [fold(s["图号"]) for s in facts["小图明细"]]
        lost = [x for x in std["图号"] if fold(x) not in got_nos]
        # 图号空着的小图不算「多出」（图签本来就没填）；读错了的（把「设 计」当图号）才算
        extra = [s["图号"] for s in facts["小图明细"] if fold(s["图号"]) and fold(s["图号"]) not in want_nos]
        add("图号", not lost and not extra,
            "；".join(p for p in (("没认出：" + "、".join(lost)) if lost else "",
                                   ("多出：" + "、".join(extra[:10])) if extra else "") if p) or "都对")

    if std.get("配置"):
        bad: list[str] = []
        by_no: dict[str, list[str]] = {}
        for s in facts["小图明细"]:
            by_no.setdefault(fold(s["图号"]), []).extend(s["配置"])
        for no, want in std["配置"].items():
            got = " ".join(by_no.get(fold(no), []))
            wants = want if isinstance(want, list) else [want]
            if not all(fold(w) in fold(got) for w in wants):
                bad.append(f"{no}：应含「{'」「'.join(wants)}」，读出「{got or '空'}」")
        add("配置", not bad, "；".join(bad[:6]) or "都对")

    if std.get("轮廓"):
        pool = list(facts.get("轮廓") or [])
        miss: list[str] = []
        for i, want in enumerate(std["轮廓"], 1):
            hit = None
            for j, f in enumerate(pool):
                if not (_size_ok(want.get("宽"), f["宽"]) and _size_ok(want.get("高"), f["高"])):
                    continue
                if want.get("孔") is not None and f["孔"] != int(want["孔"]):
                    continue
                if want.get("门夹") is not None and f["门夹"] != int(want["门夹"]):
                    continue
                hit = j
                break
            if hit is None:
                miss.append(f"第 {i} 片 {want.get('宽')}×{want.get('高')}"
                            + (f"、{want['孔']} 孔" if want.get("孔") is not None else ""))
            else:
                pool.pop(hit)
        n = len(std["轮廓"])
        add("轮廓", not miss, f"对上 {n - len(miss)} / {n}" + (("；没对上：" + "；".join(miss[:6])) if miss else ""))

    glass_std = std.get("玻璃")
    if glass_std is not None:
        got = facts["玻璃"]
        if glass_std == NONE_WORD:
            glass_std = {}
        want_keys = {fold(k): k for k in glass_std}
        lost = [orig for k, orig in want_keys.items() if k not in got]
        add("玻璃编号", not lost,
            f"认出 {len(want_keys) - len(lost)} / {len(want_keys)}"
            + (("；没认出：" + "、".join(lost[:12]) + ("…" if len(lost) > 12 else "")) if lost else ""), lost)
        if std.get("玻璃完整"):
            extra = [facts["玻璃原文"].get(k, k) for k in got if k not in want_keys]
            add("多认", not extra, ("多认出：" + "、".join(extra[:12]) + ("…" if len(extra) > 12 else ""))
                if extra else "没有多认", extra)
        size_bad: list[str] = []
        qty_bad: list[str] = []
        size_nos: list[str] = []
        qty_nos: list[str] = []
        size_n = qty_n = 0
        for k, orig in want_keys.items():
            if k not in got:
                continue
            rows = got[k]
            for e in _entries(glass_std[orig]):
                if e.get("宽") is not None or e.get("高") is not None:
                    size_n += 1
                    if not any(_size_ok(e.get("宽"), r["宽"]) and _size_ok(e.get("高"), r["高"]) for r in rows):
                        size_bad.append(f"{orig} 应 {e.get('宽')}×{e.get('高')}，读出 "
                                        + "、".join(f"{r['宽']}×{r['高']}" for r in rows))
                        size_nos.append(orig)
                if e.get("数量") is not None:
                    qty_n += 1
                    total = sum(int(r["数量"] or 0) for r in rows) if len(_entries(glass_std[orig])) == 1 else None
                    hit = (total == int(e["数量"])) if total is not None else any(
                        r["数量"] == int(e["数量"]) for r in rows)
                    if not hit:
                        qty_bad.append(f"{orig} 应 {e['数量']} 片，读出 " + "、".join(str(r["数量"]) for r in rows))
                        qty_nos.append(orig)
        if size_n:
            add("尺寸", not size_bad, f"对 {size_n - len(size_bad)} / {size_n}"
                + (("；" + "；".join(size_bad[:6]) + ("…" if len(size_bad) > 6 else "")) if size_bad else ""), size_nos)
        if qty_n:
            add("数量", not qty_bad, f"对 {qty_n - len(qty_bad)} / {qty_n}"
                + (("；" + "；".join(qty_bad[:6]) + ("…" if len(qty_bad) > 6 else "")) if qty_bad else ""), qty_nos)
    return items


def verdict(items: list[Item]) -> str:
    vs = {i.verdict for i in items}
    return WRONG if WRONG in vs else (KNOWN if KNOWN in vs else OK)


def stale_known(items: list[Item], std: dict) -> list[str]:
    """标准里写着「已知不稳」、这一次却对了的项：说明哪一步已经把它兜住了，该从标准里拿掉。"""
    known = set(std.get(KNOWN_KEY) or [])
    checked = {i.key for i in items}
    bad_of = {i.key: set(i.bad) for i in items if i.verdict != OK}
    out = []
    for k in known:
        key, _, no = k.partition(":")
        if key not in checked:
            continue
        if key not in bad_of or (no and no not in bad_of[key]):
            out.append(k)
    return sorted(out)
