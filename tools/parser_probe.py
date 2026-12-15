"""程序这一侧读产品名称的几处，换个写法、换个先后还读不读得懂；不是玻璃的东西会不会被当成玻璃（零模型、零联网）。

由来（2026-12-07）：用户「我担心的是现在的工作流弱化了大模型语义理解的能力……有些低级的错误，比如不是玻璃的识别成玻璃，
产品名称换个顺序就读不懂了」。这里量的是程序那一半：把真实产品名称照真实工厂会写的样子改写（意思不变），喂给程序里每一处
读产品名称的函数，结构化结果和原写法的比；再造一批玻璃厂单子上常见的非玻璃条目，看哪几处把它们当成了玻璃。

一、换写法（`probe_names`）
- 真实产品名称取自比对组标准（员工合同上的写法）、samples / docs/比对组 / docs/大公司 里程序读得出的料单配置、几条代码文件头里记过的真实写法。
- 每条名称先由这里自己的小分词拆成层（玻璃 / 胶片 / 中空层），再照「变换表」生成变体，每种变换写明是哪一类、真实不真实。
  这份分词只用来造变体，不当标准答案：标准答案是**程序自己读原写法**的结果（读原写法就读不出的另记一笔）。
- 读法：glass_spec.read（审单、工艺审核、术语核对）、parse_layers（报价）、厚度指纹 same_product（报价按价目表配）、
  sheet_facts.canonical_config / unreadable_layers / glass_layers / structure_label / heat_soak_text / lowe_face / has_gap_layer、
  req_assemble.kind_label、glass_exists.check_config、ai_form._is_insulated、evidence.config_evidence（审单那几项）、
  capability.judge_line（工艺审核逐片）、以及模型把原写法改写成标准写法时那道闸 `apply_config_names`。

二、非玻璃（`probe_non_glass`）
- 文字读法：上面那几处直接喂「3mm铝单板」「副框」「木箱」这类条目；镜子、调光玻璃、防火玻璃当对照组。
- 料单：造一份混着非玻璃行的 xlsx，走 `column_map.read_material`（只照固定版式与记下的表头读，不问模型）、报价 items_from_sources、工艺审核 judge。
- 粘贴的规格：报价 parse_pasted。
- 图纸：造一份 DXF（矩形 + 编号 + 材料字），走 open_drawing_full，看 pieces / features 把哪几块当成了玻璃。

用法
    .venv\\Scripts\\python.exe -X utf8 tools\\parser_probe.py            # 全跑，输出 build/parser_probe/
    .venv\\Scripts\\python.exe -X utf8 tools\\parser_probe.py --quick    # 名称只取前 30 条

输出：build/parser_probe/结果.json（逐条）与 报告数据.md（自动汇总的表）。不改生产代码、不写库、不联网。
"""

from __future__ import annotations

import argparse
import itertools
import json
import re
import sys
import time
import traceback
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "build" / "parser_probe"


def _isolate() -> None:
    """数据盘根指到沙箱、断网（同自检）。读法里有几处会读本机规则快照 / 术语快照，沙箱里没有就照随包的读，结果稳定。"""
    import main

    main._isolate_db_for_selftest()  # noqa: SLF001


# ============================================================== 一、收真实产品名称

#: 代码文件头与 CLAUDE.md 里记过的真实写法（客户原件上的样子，不是员工改写后的）
DOC_SAMPLES = [
    "6钢+12A+6钢",
    "6+12A+6",
    "12+12AR+12超白钢化中空玻璃",
    "15+pvb+15双超白钢化夹胶",
    "8+pvb+8+16A黑铝+12全超白钢化夹胶中空",
    "8low*e+8夹胶-12Ar-12钢化夹胶中空",
    "12+12Ar+12L0W-E+12Ar+12L0W-E(暖边)",
    "HS8+1.9pvb+HS8高透（Low-E双银）+16A+TP15mm厚中空夹层超白玻璃",
    "12mm超白(平钢.均质)/3.04PVB/12mm超白(平钢.均质)",
    "10mm超白半弯钢化/3.04mm透明/10mm超白半弯钢化镀膜(BJ42N9/TB)#2+12mm暖边条氩气(国产结构胶)+10mm超白弯钢化",
    "6钢化＋12A＋6钢化",
    "19超白钢+15A+19超白钢",
    "8超白+1.9PVB+8超白（双银Low-E）+18Ar+8超白",
    "15+瓷白+15双白玻夹胶",
    "6Low-E+12A+6",
    "5G+24A+6G",
]


def _walk_products(obj, out: list) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("产品", "产品名称", "product_config") and isinstance(v, str):
                out.append(v)
            else:
                _walk_products(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_products(v, out)


def names_from_standards() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for f in sorted((ROOT / "docs" / "比对组" / "标准").glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        got: list[str] = []
        _walk_products(data, got)
        out += [(n, f"标准 {f.stem}") for n in got if n and "*" not in n]
    return out


def names_from_sheets(limit_files: int = 80) -> list[tuple[str, str]]:
    from bll.formats import column_map

    roots = [ROOT / "samples", ROOT / "docs" / "比对组", ROOT / "docs" / "大公司"]
    files: list[Path] = []
    for r in roots:
        if r.is_dir():
            files += [p for p in r.rglob("*") if p.suffix.lower() in (".xls", ".xlsx") and p.stat().st_size < 6_000_000
                      and "回放" not in p.parts and not p.name.startswith("~$")]
    out: list[tuple[str, str]] = []
    for p in files[:limit_files]:
        with column_map.without_model():                 # 零联网：客户的表头没记过的这里读不出，跳过
            ml = column_map.read_material(p).ml
        if ml is None:
            continue
        for sh in ml.sheets:
            for ln in sh.lines:
                c = str(ln.product_config or "").strip()
                if c:
                    out.append((c, f"料单 {p.name}"))
    return out


def collect_names(quick: bool) -> list[tuple[str, str]]:
    raw = names_from_standards() + [(n, "代码留档") for n in DOC_SAMPLES] + names_from_sheets()
    seen: dict[str, str] = {}
    for n, src in raw:
        n = re.sub(r"\s+", " ", n.replace("\n", " ")).strip()
        if n and n not in seen and len(n) <= 140:
            seen[n] = src
    items = list(seen.items())
    return items[:30] if quick else items


# ============================================================== 二、造变体用的小分词（只用来改写，不当标准答案）

_PAREN = r"[(（][^()（）]*[)）]"
_SPACER_SEG = re.compile(r"^(\d+(?:\.\d+)?)(\s*(?:mm|MM)?\s*)(Ar|AR|ar|A|a)(?![A-Za-z])(.*)$")
_FILM_SEG = re.compile(r"^(\d+(?:\.\d+)?)(\s*(?:mm|MM)?\s*)(PVB|SGP|pvb|sgp|EVA|eva)(.*)$")
_PANE_SEG = re.compile(r"^(\d+(?:\.\d+)?)(\s*(?:mm|MM|厘|毫米)?)(.*)$")

_VOCAB = [
    ("coat", r"(?:双银|单银|三银|无银)?\s*(?:Low-E|LOW-E|low-e|Low-e|LowE|LOWE|L0W-E)(?:双银|单银|三银)?|双银|单银|三银|镀膜"),
    ("temper", r"半弯钢化|弯半钢化|半钢化|弯钢化|全钢化|钢化|半钢|弯钢|钢"),
    ("color", r"超白|白玻|普白|浮法白|浮法"),
    ("treat", r"均质|热浸"),
    ("glassword", r"玻璃"),
    ("paren", _PAREN),
    ("space", r"\s+"),
]
_VOCAB_RE = [(cat, re.compile(pat)) for cat, pat in _VOCAB]


@dataclass
class Seg:
    kind: str                 # pane / film / spacer / other
    text: str
    thick: str = ""
    unit: str = ""
    toks: list = field(default_factory=list)   # pane：[(cat, text)]；film / spacer：[(name, rest)]
    opaque: bool = False


def _split_top(text: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch in "(（":
            depth += 1
        elif ch in ")）":
            depth = max(0, depth - 1)
        if ch in "+＋" and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return [s.strip() for s in out]


def tokenize(name: str) -> list[Seg] | None:
    """拆成层；拆不成（有一层不以数字开头之类）回 None——这条名称只做整串的机械变换。"""
    segs = []
    for s in _split_top(name):
        if not s:
            return None
        m = _SPACER_SEG.match(s)
        if m:
            segs.append(Seg("spacer", s, m.group(1), m.group(2), [(m.group(3), m.group(4))]))
            continue
        m = _FILM_SEG.match(s)
        if m:
            segs.append(Seg("film", s, m.group(1), m.group(2), [(m.group(3), m.group(4))]))
            continue
        m = _PANE_SEG.match(s)
        if not m:
            return None
        rest, toks, opaque = m.group(3), [], False
        while rest:
            for cat, rx in _VOCAB_RE:
                mm = rx.match(rest)
                if mm and mm.group(0):
                    toks.append((cat, mm.group(0)))
                    rest = rest[mm.end():]
                    break
            else:
                opaque = True
                toks.append(("other", rest))
                rest = ""
        segs.append(Seg("pane", s, m.group(1), m.group(2), toks, opaque))
    return segs


def render(segs: list[Seg], sep: str = "+") -> str:
    return sep.join(s.text for s in segs)


def _pane(seg: Seg, toks=None, thick=None, unit=None) -> Seg:
    toks = seg.toks if toks is None else toks
    thick = seg.thick if thick is None else thick
    unit = seg.unit if unit is None else unit
    return Seg("pane", f"{thick}{unit}" + "".join(t for _c, t in toks), thick, unit, list(toks), seg.opaque)


def _pane_text_head(head: list, seg: Seg, rest: list) -> Seg:
    """把 head 那几个词摆到厚度前面。"""
    text = "".join(t for _c, t in head) + f"{seg.thick}{seg.unit}" + "".join(t for _c, t in rest)
    return Seg("pane", text, seg.thick, seg.unit, list(head) + list(rest), seg.opaque)


# ============================================================== 三、变换表：(id, 类, 真实程度, 函数)

def _map_panes(segs, fn):
    """每一片玻璃都照 fn 改；fn 回 None = 这一片不适用。至少一片改了才算变体。"""
    out, changed = [], False
    for s in segs:
        if s.kind == "pane" and not s.opaque:
            n = fn(s)
            if n is not None and n.text != s.text:
                out.append(n)
                changed = True
                continue
        out.append(s)
    return out if changed else None


def _cats(seg):
    return [c for c, _t in seg.toks]


def t_color_first(segs):
    def fn(s):
        cs = _cats(s)
        if "color" not in cs:
            return None
        i = cs.index("color")
        return _pane_text_head([s.toks[i]], s, s.toks[:i] + s.toks[i + 1:])
    return _map_panes(segs, fn)


def t_temper_first(segs):
    def fn(s):
        cs = _cats(s)
        if "temper" not in cs:
            return None
        i = cs.index("temper")
        return _pane_text_head([s.toks[i]], s, s.toks[:i] + s.toks[i + 1:])
    return _map_panes(segs, fn)


def t_color_temper_first(segs):
    def fn(s):
        cs = _cats(s)
        if "temper" not in cs or "color" not in cs:
            return None
        ic, it = cs.index("color"), cs.index("temper")
        head = [s.toks[ic], s.toks[it]]
        rest = [t for k, t in enumerate(s.toks) if k not in (ic, it)]
        return _pane_text_head(head, s, rest)
    return _map_panes(segs, fn)


def t_temper_before_color(segs):
    def fn(s):
        cs = _cats(s)
        if "temper" not in cs or "color" not in cs:
            return None
        ic, it = cs.index("color"), cs.index("temper")
        if it < ic:
            return None
        toks = list(s.toks)
        toks[ic], toks[it] = toks[it], toks[ic]
        return _pane(s, toks)
    return _map_panes(segs, fn)


def _insert_before_tail(toks: list, tok) -> list:
    """把 tok 插到这一片末尾那几个括号说明（「(暖边)」）前面。"""
    i = len(toks)
    while i > 0 and toks[i - 1][0] in ("paren", "space"):
        i -= 1
    return toks[:i] + [tok] + toks[i:]


def t_coat_last(segs):
    def fn(s):
        cs = _cats(s)
        if "coat" not in cs:
            return None
        i = cs.index("coat")
        toks = _insert_before_tail(s.toks[:i] + s.toks[i + 1:], s.toks[i])
        return _pane(s, toks) if toks != s.toks else None
    return _map_panes(segs, fn)


def t_coat_after_thick(segs):
    def fn(s):
        cs = _cats(s)
        if "coat" not in cs or cs.index("coat") == 0:
            return None
        i = cs.index("coat")
        return _pane(s, [s.toks[i]] + s.toks[:i] + s.toks[i + 1:])
    return _map_panes(segs, fn)


def t_coat_first(segs):
    def fn(s):
        cs = _cats(s)
        if "coat" not in cs:
            return None
        i = cs.index("coat")
        return _pane_text_head([s.toks[i]], s, s.toks[:i] + s.toks[i + 1:])
    return _map_panes(segs, fn)


def t_lowe_silver_swap(segs):
    """「双银Low-E」写成「Low-E双银」"""
    def fn(s):
        toks = []
        hit = False
        for c, t in s.toks:
            m = re.fullmatch(r"(双银|单银|三银)\s*(Low-E|LOW-E|low-e|Low-e)", t)
            if c == "coat" and m:
                toks.append((c, m.group(2) + m.group(1)))
                hit = True
            else:
                toks.append((c, t))
        return _pane(s, toks) if hit else None
    return _map_panes(segs, fn)


def t_short_temper(segs):
    """「12mm超白钢化」写成「12超白钢」（厚度不写单位、钢化只写一个字）"""
    def fn(s):
        cs = _cats(s)
        if "temper" not in cs:
            return None
        toks = [(c, ("钢" if (c == "temper" and t == "钢化") else t)) for c, t in s.toks]
        if toks == s.toks:
            return None
        return _pane(s, toks, unit="")
    return _map_panes(segs, fn)


def t_full_temper(segs):
    def fn(s):
        toks = [(c, ("全钢化" if (c == "temper" and t == "钢化") else t)) for c, t in s.toks]
        return _pane(s, toks) if toks != s.toks else None
    return _map_panes(segs, fn)


def _unit_to(new):
    def t(segs):
        def fn(s):
            if s.unit.strip() == new.strip():
                return None
            return _pane(s, unit=new)
        return _map_panes(segs, fn)
    return t


def t_glass_suffix(segs):
    def fn(s):
        if "glassword" in _cats(s):
            return None
        return _pane(s, _insert_before_tail(list(s.toks), ("glassword", "玻璃")))
    return _map_panes(segs, fn)


def t_space_after_thick(segs):
    def fn(s):
        if not s.toks:
            return None
        return Seg("pane", f"{s.thick}{s.unit} " + "".join(t for _c, t in s.toks), s.thick, s.unit, s.toks, s.opaque)
    return _map_panes(segs, fn)


def _sep(new):
    def t(segs):
        if len(segs) < 2:
            return None
        return render(segs, new)
    return t


def _map_kind(segs, kind, fn):
    out, changed = [], False
    for s in segs:
        if s.kind == kind:
            n = fn(s)
            if n is not None and n != s.text:
                out.append(Seg(kind, n, s.thick, s.unit, s.toks))
                changed = True
                continue
        out.append(s)
    return out if changed else None


def t_ar_upper(segs):
    return _map_kind(segs, "spacer", lambda s: f"{s.thick}{s.unit}AR{s.toks[0][1]}" if s.toks[0][0] == "Ar" else None)


def t_ar_lower(segs):
    return _map_kind(segs, "spacer", lambda s: f"{s.thick}{s.unit}ar{s.toks[0][1]}" if s.toks[0][0] in ("Ar", "AR") else None)


def t_argon_word(segs):
    """「12Ar」写成「12A充氩」"""
    return _map_kind(segs, "spacer",
                     lambda s: f"{s.thick}{s.unit}A充氩{s.toks[0][1]}" if s.toks[0][0] in ("Ar", "AR", "ar") else None)


def t_argon_word2(segs):
    """「12Ar」写成「12mm氩气」"""
    return _map_kind(segs, "spacer",
                     lambda s: f"{s.thick}mm氩气{s.toks[0][1]}" if s.toks[0][0] in ("Ar", "AR", "ar") else None)


def t_air_word(segs):
    """「12A」写成「12mm空气层」"""
    return _map_kind(segs, "spacer", lambda s: f"{s.thick}mm空气层{s.toks[0][1]}" if s.toks[0][0] in ("A", "a") else None)


def t_spacer_mm(segs):
    """「12A」写成「12mmA」"""
    return _map_kind(segs, "spacer", lambda s: f"{s.thick}mm{s.toks[0][0]}{s.toks[0][1]}" if not s.unit.strip() else None)


def t_struct_word(segs):
    return _map_kind(segs, "spacer", lambda s: s.text.replace("(结)", "(结构胶)").replace("（结）", "（结构胶）")
                     if "结)" in s.text or "结）" in s.text else None)


def t_warm_word(segs):
    return _map_kind(segs, "spacer", lambda s: s.text.replace("暖边", "暖边条") if "暖边" in s.text and "暖边条" not in s.text else None)


def t_film_name_first(segs):
    """「1.52PVB」写成「PVB1.52」"""
    return _map_kind(segs, "film", lambda s: f"{s.toks[0][0]}{s.thick}{s.toks[0][1]}")


def t_film_mm(segs):
    return _map_kind(segs, "film", lambda s: f"{s.thick}mm{s.toks[0][0]}{s.toks[0][1]}" if not s.unit.strip() else None)


def t_film_word(segs):
    """「1.52PVB」写成「1.52胶片」"""
    return _map_kind(segs, "film", lambda s: f"{s.thick}{s.unit}胶片{s.toks[0][1]}" if s.toks[0][0].upper() == "PVB" else None)


def t_film_lower(segs):
    return _map_kind(segs, "film", lambda s: f"{s.thick}{s.unit}{s.toks[0][0].lower()}{s.toks[0][1]}"
                     if s.toks[0][0].isupper() else None)


def _lowe_case(new):
    def t(segs):
        text = render(segs)
        out = re.sub(r"Low-E|LOW-E|low-e|Low-e", new, text)
        return out if out != text else None
    return t


def t_paren_full(segs):
    text = render(segs)
    out = text.replace("(", "（").replace(")", "）")
    return out if out != text else None


def _structure(segs):
    has_film = any(s.kind == "film" for s in segs)
    has_gap = any(s.kind == "spacer" for s in segs)
    return has_film, has_gap


def _category(segs):
    film, gap = _structure(segs)
    if film and gap:
        return "夹层中空玻璃"
    if gap:
        return "中空玻璃"
    if film:
        return "夹胶玻璃"
    return ""


def t_cat_prefix(segs):
    cat = _category(segs)
    text = render(segs)
    if not cat or re.search(r"中空|夹胶|夹层", text):
        return None
    return f"{cat}：{text}"


def t_cat_prefix_space(segs):
    cat = _category(segs)
    text = render(segs)
    if not cat or re.search(r"中空|夹胶|夹层", text):
        return None
    return f"{cat} {text}"


def t_cat_suffix(segs):
    cat = _category(segs)
    text = render(segs)
    if not cat or re.search(r"中空|夹胶|夹层", text):
        return None
    return f"{text}{cat}"


def t_temper_to_tail(segs):
    """每一片都写着「钢化」的，钢化挪到末尾：「…钢化中空玻璃」"""
    cat = _category(segs)
    panes = [s for s in segs if s.kind == "pane"]
    if not cat or not panes or any(s.opaque for s in panes):
        return None
    if not all([t for c, t in s.toks if c == "temper"] == ["钢化"] for s in panes):
        return None
    text = render(segs)
    if re.search(r"中空|夹胶|夹层", text):
        return None
    out = [_pane(s, [(c, t) for c, t in s.toks if c != "temper"]) if s.kind == "pane" else s for s in segs]
    return render(out) + "钢化" + cat


def t_color_to_tail(segs):
    """每一片都写着「超白」的，挪到末尾「（全超白）」"""
    panes = [s for s in segs if s.kind == "pane"]
    if len(panes) < 2 or any(s.opaque for s in panes):
        return None
    if not all([t for c, t in s.toks if c == "color"] == ["超白"] for s in panes):
        return None
    out = [_pane(s, [(c, t) for c, t in s.toks if c != "color"]) if s.kind == "pane" else s for s in segs]
    return render(out) + "（全超白）"


#: (id, 类, 真实程度, 说明, 函数)。真实程度：常见 / 有 / 少见
TRANSFORMS = [
    ("color_first", "一片玻璃内部换先后", "有", "颜色挪到厚度前：「超白12mm钢化」", t_color_first),
    ("temper_first", "一片玻璃内部换先后", "有", "钢化挪到厚度前：「钢化12mm超白」", t_temper_first),
    ("color_temper_first", "一片玻璃内部换先后", "有", "颜色钢化都在厚度前：「超白钢化12mm」", t_color_temper_first),
    ("temper_before_color", "一片玻璃内部换先后", "常见", "钢化写在颜色前：「12mm钢化超白」", t_temper_before_color),
    ("coat_last", "镀膜位置", "常见", "Low-E 挪到这一片最后：「12mm超白钢化Low-E」", t_coat_last),
    ("coat_after_thick", "镀膜位置", "常见", "Low-E 紧跟厚度：「6Low-E超白钢化」", t_coat_after_thick),
    ("coat_first", "镀膜位置", "少见", "Low-E 写在厚度前：「Low-E6mm超白钢化」", t_coat_first),
    ("lowe_silver_swap", "镀膜位置", "有", "「双银Low-E」写成「Low-E双银」", t_lowe_silver_swap),
    ("short_temper", "简写", "常见", "「12mm超白钢化」写成「12超白钢」", t_short_temper),
    ("full_temper", "简写", "有", "「钢化」写成「全钢化」", t_full_temper),
    ("unit_none", "厚度单位", "常见", "不写 mm", _unit_to("")),
    ("unit_li", "厚度单位", "常见", "mm 写成「厘」", _unit_to("厘")),
    ("unit_MM", "厚度单位", "有", "mm 写成「MM」", _unit_to("MM")),
    ("unit_haomi", "厚度单位", "少见", "mm 写成「毫米」", _unit_to("毫米")),
    ("glass_suffix", "简写", "有", "每一片后面带「玻璃」：「12mm超白钢化玻璃」", t_glass_suffix),
    ("space_after_thick", "空格", "有", "厚度后面空一格：「12mm 超白钢化」", t_space_after_thick),
    ("sep_fullplus", "层间分隔", "常见", "「+」写成全角「＋」", _sep("＋")),
    ("sep_slash", "层间分隔", "常见", "「+」写成「/」", _sep("/")),
    ("sep_dash", "层间分隔", "有", "「+」写成「-」", _sep("-")),
    ("sep_spaced_plus", "层间分隔", "常见", "「+」两边带空格", _sep(" + ")),
    ("sep_space", "层间分隔", "少见", "层之间只空一格", _sep(" ")),
    ("sep_star", "层间分隔", "少见", "「+」写成「*」", _sep("*")),
    ("ar_upper", "中空层写法", "常见", "「12Ar」写成「12AR」", t_ar_upper),
    ("ar_lower", "中空层写法", "有", "「12Ar」写成「12ar」", t_ar_lower),
    ("argon_word", "中空层写法", "有", "「12Ar」写成「12A充氩」", t_argon_word),
    ("argon_word2", "中空层写法", "有", "「12Ar」写成「12mm氩气」", t_argon_word2),
    ("air_word", "中空层写法", "少见", "「12A」写成「12mm空气层」", t_air_word),
    ("spacer_mm", "中空层写法", "有", "「12A」写成「12mmA」", t_spacer_mm),
    ("struct_word", "中空层写法", "有", "「(结)」写成「(结构胶)」", t_struct_word),
    ("warm_word", "中空层写法", "有", "「暖边」写成「暖边条」", t_warm_word),
    ("film_name_first", "胶片写法", "常见", "「1.52PVB」写成「PVB1.52」", t_film_name_first),
    ("film_mm", "胶片写法", "常见", "「1.52PVB」写成「1.52mmPVB」", t_film_mm),
    ("film_word", "胶片写法", "有", "「1.52PVB」写成「1.52胶片」", t_film_word),
    ("film_lower", "胶片写法", "常见", "「PVB」写成小写「pvb」", t_film_lower),
    ("lowe_upper", "大小写", "常见", "「Low-E」写成「LOW-E」", _lowe_case("LOW-E")),
    ("lowe_lower", "大小写", "常见", "「Low-E」写成「low-e」", _lowe_case("low-e")),
    ("lowe_nodash", "大小写", "常见", "「Low-E」写成「LowE」", _lowe_case("LowE")),
    ("lowe_zero", "大小写", "有", "「Low-E」写成「L0W-E」（零）", _lowe_case("L0W-E")),
    ("paren_full", "全角半角", "常见", "半角括号写成全角", t_paren_full),
    ("cat_prefix", "品种字样位置", "常见", "前面加「中空玻璃：」这类", t_cat_prefix),
    ("cat_prefix_space", "品种字样位置", "常见", "前面加「中空玻璃 」这类", t_cat_prefix_space),
    ("cat_suffix", "品种字样位置", "常见", "后面加「中空玻璃」这类", t_cat_suffix),
    ("temper_to_tail", "品种字样位置", "常见", "每片的钢化挪到末尾「…钢化中空玻璃」", t_temper_to_tail),
    ("color_to_tail", "品种字样位置", "有", "每片的超白挪到末尾「（全超白）」", t_color_to_tail),
]


def variants(name: str) -> list[tuple[str, str]]:
    """(变换 id, 变体)。拆不成层的名称只做整串的机械变换。"""
    segs = tokenize(name)
    out: list[tuple[str, str]] = []
    for tid, _cat, _real, _desc, fn in TRANSFORMS:
        if segs is None:
            if tid in ("lowe_upper", "lowe_lower", "lowe_nodash", "lowe_zero", "paren_full"):
                text = name
                if tid == "paren_full":
                    v = text.replace("(", "（").replace(")", "）")
                else:
                    v = re.sub(r"Low-E|LOW-E|low-e|Low-e", {"lowe_upper": "LOW-E", "lowe_lower": "low-e",
                                                          "lowe_nodash": "LowE", "lowe_zero": "L0W-E"}[tid], text)
                if v != name:
                    out.append((tid, v))
            continue
        try:
            got = fn(segs)
        except Exception:  # noqa: BLE001
            got = None
        if got is None:
            continue
        v = got if isinstance(got, str) else render(got)
        if v and v != name:
            out.append((tid, v))
    return out


# ============================================================== 四、读法：每一处都交一个「结构签名」，None = 这一处读不出

_PLANT: dict | None = None


def plant() -> dict:
    global _PLANT
    if _PLANT is None:
        import yaml

        raw = yaml.safe_load((ROOT / "config" / "plant.example.yaml").read_text(encoding="utf-8")) or {}
        _PLANT = _fill_plant(raw)
    return _PLANT


#: 设备参数没填的格按宽松的数填满（差别只来自读配置；不当真厂的能力）。confirm_* 是可选的、照旧不填
_FILL = {"max_long": 30000, "max_short": 5000, "min_long": 100, "min_short": 100, "thickness_min": 3,
         "thickness_max": 25, "thin_below_mm": 4, "thin_max_long": 3000, "thin_max_short": 2000,
         "coated_max_long": 30000, "coated_max_short": 5000, "radius_min": 500, "radius_max": 100000,
         "hole_min": 4, "autoclave_long": 30000, "autoclave_short": 5000, "max_plies": 6, "max_total_mm": 150,
         "max_weight_kg": 5000, "unit_max_mm": 200}


def _fill_plant(o, key: str = ""):
    if isinstance(o, dict):
        if "value" in o and str(o.get("value")).startswith("TODO"):
            if key.startswith("confirm_"):
                return o
            o = dict(o)
            o["value"] = _FILL.get(key, True) if (o.get("unit") or "") else True
            return o
        return {k: _fill_plant(v, str(k)) for k, v in o.items()}
    if isinstance(o, str) and o.startswith("TODO") and key in ("present", "has", "own"):
        return True
    return o


def _r(x):
    return round(float(x), 3) if x is not None else None


def sig_glass_spec(c):
    from bll.inbox import glass_spec

    s = glass_spec.read(c)
    if s.unreadable or not s.panes:
        return None
    return (s.process,
            tuple((_r(p.thickness_mm), p.glass, p.coat, p.temper, p.homogenized, p.bend) for p in s.panes),
            tuple((_r(f.thickness_mm), f.kind) for f in s.films),
            tuple((_r(x.mm), x.argon) for x in s.spacers))


def sig_parse_layers(c):
    from bll.quote_core.layers import parse_layers

    L = parse_layers(c)
    if not L.panes:
        return None
    return (tuple((_r(p.thickness_mm), p.glass, p.coat, p.homogenized, p.bend) for p in L.panes),
            tuple((_r(f.thickness_mm), f.kind) for f in L.films),
            tuple((_r(s.mm), s.gas, s.kind) for s in L.spacers))


def sig_quote_problems(c):
    """报价拆层报的毛病条数（读不出某一段厚度、读不出任何一片）：变体多报 = 报价那一行算不出 / 说不清"""
    from bll.quote_core.layers import parse_layers

    L = parse_layers(c)
    if not L.panes:
        return None
    return tuple(sorted(p.split("「")[0] for p in L.problems))


def sig_thickness_seq(c):
    from bll.quote_core.layers import thickness_sequence

    t = thickness_sequence(c)
    return t or None


def sig_canonical(c):
    """程序写好的产品名称：认得出几层、几片，每片补没补上 mm。"""
    from bll.formats import sheet_facts as sf

    if sf.unreadable_layers(c):
        return None
    canon, _n = sf.canonical_config(c)
    got = sf.split_panes(canon)
    if got is None:
        return None
    raw, panes = got
    mm_ok = all(re.match(r"^\s*\d+(?:\.\d+)?mm", raw[i]) for i in panes)
    return (len(raw), len(panes), mm_ok)


def sig_glass_layers(c):
    from bll.formats import sheet_facts as sf

    canon, _n = sf.canonical_config(c)
    g = sf.glass_layers(canon)
    if g is None:
        return None
    return tuple((x["thick"], x["soaked"], x["temper"], x["coated"]) for x in g)


def sig_structure_label(c):
    from bll.formats import sheet_facts as sf

    canon, _n = sf.canonical_config(c)
    return sf.structure_label(canon) or None


def sig_kind_label(c):
    from bll.formats import req_assemble, sheet_facts as sf

    canon, _n = sf.canonical_config(c)
    return req_assemble.kind_label(canon) or None


def sig_heat_soak(c):
    from bll.formats import sheet_facts as sf

    canon, _n = sf.canonical_config(c)
    return sf.heat_soak_text([canon]) or None


def sig_lowe_face(c):
    from bll.formats import sheet_facts as sf

    canon, _n = sf.canonical_config(c)
    return sf.lowe_face(canon)


def sig_has_gap(c):
    from bll.formats import sheet_facts as sf

    return sf.has_gap_layer(c)


def sig_is_insulated(c):
    from bll.formats import ai_form

    return ai_form._is_insulated([{"product_config": c}])  # noqa: SLF001


def sig_glass_exists(c):
    from bll.inbox import glass_exists

    layers, _why = glass_exists.check_config(c)
    return tuple(layers)


def sig_evidence(c):
    from bll.inbox import evidence

    ev = evidence.config_evidence(c, 1, {})
    if any(getattr(e, "blank", False) and e.key == "process" for e in ev):
        return None
    return tuple(sorted((e.key, str(e.value), getattr(e, "aspect", "") or "") for e in ev))


def sig_judge_line(c):
    from bll.inbox import capability, glass_spec

    spec = glass_spec.read(c)
    if spec.unreadable:
        return None
    res = capability.judge_line(spec, 2000, 1000, plant())
    return (res.status, tuple(sorted(res.reasons)))


#: (id, 是哪一处, 读不出 / 读错时下游怎么样, 签名函数, 比法)
#: 比法：eq = 签名要一样；noalarm = 原写法没报的变体也不许报（报了就是假警报）
READERS = [
    ("glass_spec", "bll/inbox/glass_spec.read（审单、工艺审核、核对逐片配置）",
     "审单：加工 / 夹层 / 中空 / 钢化读不出或读错（报缺、报冲突）；工艺审核：判断不了", sig_glass_spec, "eq"),
    ("evidence", "bll/inbox/evidence.config_evidence（审单那几项）",
     "审单页签上「加工 / 钢化 / 中空 / 胶片…」那几项变成「读不出」或换了值", sig_evidence, "eq"),
    ("judge_line", "bll/inbox/capability.judge_line（工艺审核逐片）",
     "工艺审核结论变了（多半变成「判断不了：玻璃配置读不出」）", sig_judge_line, "eq"),
    ("glass_exists", "bll/inbox/glass_exists.check_config（世上有没有这种玻璃）",
     "审单报「不存在的玻璃」（红字）", sig_glass_exists, "noalarm"),
    ("parse_layers", "bll/quote_core/layers.parse_layers（报价拆层）",
     "报价：成本模型按错的层算价，或整行算不出", sig_parse_layers, "eq"),
    ("quote_problems", "parse_layers.problems（报价拆层报的毛病）",
     "报价那一行多出「读不出某段厚度」，那一段不算钱", sig_quote_problems, "eq"),
    ("thickness_seq", "bll/quote_core/layers.thickness_sequence（报价按价目表配、历史报价）",
     "按价目表 / 历史报价配不上同一种玻璃", sig_thickness_seq, "eq"),
    ("canonical", "bll/formats/sheet_facts.canonical_config + unreadable_layers（转合同时程序写产品名称）",
     "产品名称原样印（不补 mm、不写颜色钢化缺省），缺漏确认窗多问一格「产品名称」", sig_canonical, "eq"),
    ("glass_layers", "sheet_facts.glass_layers（ERP 工序、钢化说法比对 temper_said）",
     "录 ERP 插工序、两处钢化说法比对都跳过这一种", sig_glass_layers, "eq"),
    ("structure_label", "sheet_facts.structure_label（「三玻两腔」）", "均质那一行写不成「三玻两腔的玻璃均质处理」",
     sig_structure_label, "eq"),
    ("kind_label", "bll/formats/req_assemble.kind_label（几种玻璃时加工要求写是哪一种）",
     "几种玻璃的加工要求认不出是哪一种（写成产品名称本身或挪错）", sig_kind_label, "eq"),
    ("heat_soak", "sheet_facts.heat_soak_text（均质那一行）", "均质那一行由程序写不出、照模型的", sig_heat_soak, "eq"),
    ("lowe_face", "sheet_facts.lowe_face（膜面补一句）", "膜面那一句补错或不补", sig_lowe_face, "eq"),
    ("has_gap", "sheet_facts.has_gap_layer", "判不出中空", sig_has_gap, "eq"),
    ("is_insulated", "ai_form._is_insulated（中空的铝条 / 结构胶缺省补不补）",
     "中空玻璃没被认出来：本厂缺省的折弯铝条、黑色结构胶不补；(结) 不写", sig_is_insulated, "eq"),
]


def _safe(fn, c):
    try:
        return ("ok", fn(c))
    except Exception as exc:  # noqa: BLE001 - 读法自己抛也算一种失败
        return ("err", f"{type(exc).__name__}: {exc}")


def gate_accepts(src: str, dst: str) -> tuple[bool, str, str]:
    """模型把原写法 src 照规则写成标准写法 dst 时，`apply_config_names` 那道闸收不收。回 (收没收, 印出来的, 闸门说的)。"""
    from bll.formats import sheet_facts as sf

    rows = [{"product_config": src}]
    try:
        used, said = sf.apply_config_names(rows, [{"原文": src, "写成": dst}], context=src, defaults={})
    except Exception as exc:  # noqa: BLE001
        return False, "", f"抛了 {type(exc).__name__}: {exc}"
    return bool(used), str(rows[0].get("product_config") or ""), "；".join(said)


def probe_names(names: list[tuple[str, str]]) -> dict:
    rows = []
    base_unreadable: dict[str, list] = defaultdict(list)
    t0 = time.time()
    base_vs_ref: list[dict] = []
    for name, src in names:
        segs = tokenize(name)
        ref = render(segs) if segs else name
        bases = {rid: _safe(fn, ref) for rid, _w, _c, fn, _m in READERS}
        if ref != name:
            for rid, _w, _c, fn, _m in READERS:
                got = _safe(fn, name)
                if got != bases[rid]:
                    base_vs_ref.append({"名称": name, "参照": ref, "读法": rid, "原": got[1], "参照读": bases[rid][1]})
        for rid, (st, val) in bases.items():
            if st == "err" or (val is None and rid not in ("lowe_face", "glass_exists")):
                base_unreadable[rid].append({"名称": name, "来源": src, "说": val if st == "err" else ""})
        for tid, v in variants(name):
            rec = {"名称": name, "来源": src, "变换": tid, "变体": v, "不一样": {}}
            for rid, _where, _cons, fn, mode in READERS:
                bst, bval = bases[rid]
                if bst == "err":
                    continue
                vst, vval = _safe(fn, v)
                if mode == "noalarm":
                    if not bval and vst == "ok" and vval:
                        rec["不一样"][rid] = {"原": bval, "变体": vval}
                    elif vst == "err":
                        rec["不一样"][rid] = {"原": bval, "变体": vval}
                    continue
                if bval is None and rid not in ("lowe_face",):
                    continue                        # 原写法就读不出，另记在 base_unreadable
                if vst == "err" or vval != bval:
                    rec["不一样"][rid] = {"原": bval, "变体": vval}
            # 模型照规则把变体写回原写法（标准写法）时闸门收不收：只对来自员工合同的那批（它们就是标准写法）
            if src.startswith("标准"):
                ok, printed, said = gate_accepts(v, ref)
                rec["闸门"] = {"收": ok, "印": printed, "说": said}
            rows.append(rec)
    return {"rows": rows, "base_unreadable": base_unreadable, "base_vs_ref": base_vs_ref,
            "秒": round(time.time() - t0, 1)}


# ============================================================== 五、非玻璃

NON_GLASS = [
    # (条目, 类, 是不是玻璃)
    ("3mm铝单板", "铝板", False), ("1.5mm铝单板", "铝板", False), ("2.5mm铝单板", "铝板", False),
    ("4mm铝塑板", "铝板", False), ("20mm蜂窝铝板", "铝板", False), ("3mm氟碳铝单板", "铝板", False),
    ("副框", "副框", False), ("6063铝合金副框", "副框", False), ("附框 40*20", "副框", False),
    ("6063-T5铝型材", "型材", False), ("1.4mm不锈钢板", "金属", False), ("2mm镀锌钢板", "金属", False),
    ("不锈钢驳接爪", "五金", False), ("玻璃夹", "五金", False), ("门夹", "五金", False), ("地弹簧", "五金", False),
    ("合页", "五金", False), ("304不锈钢拉手", "五金", False), ("12mm玻璃门夹", "五金", False),
    ("三元乙丙胶条", "辅材", False), ("结构胶", "辅材", False), ("耐候胶", "辅材", False), ("泡沫棒", "辅材", False),
    ("12A铝条", "辅材", False), ("木箱", "包装运输", False), ("运费", "包装运输", False), ("安装费", "费用", False),
    ("打孔费", "费用", False), ("20mm石材", "石材", False), ("30mm花岗岩", "石材", False), ("25mm大理石", "石材", False),
    ("5mm亚克力", "塑料板", False), ("8mm PC耐力板", "塑料板", False), ("10mm阳光板", "塑料板", False),
    ("百叶", "其他", False), ("铝合金窗框", "其他", False), ("12mm防火板", "其他", False), ("18mm木工板", "其他", False),
    ("50mm岩棉板", "其他", False),
    # 对照组：本来就是玻璃
    ("5mm银镜", "镜子（对照）", True), ("6mm镜子", "镜子（对照）", True),
    ("6+1.52PVB调光膜+6", "调光玻璃（对照）", True), ("19mm单片防火玻璃", "防火玻璃（对照）", True),
    ("6mm超白钢化", "普通玻璃（对照）", True), ("8mm磨砂玻璃", "普通玻璃（对照）", True),
]


def _glass_view(c):
    from bll.inbox import glass_spec

    s = glass_spec.read(c)
    if s.unreadable:
        return f"读不出（{s.unreadable}）"
    return (f"{len(s.panes)} 片玻璃 " + "+".join(f"{s.panes[i].thickness_mm:g}mm{s.panes[i].glass}" for i in range(len(s.panes)))
            + (f"，加工「{s.process}」" if s.process else ""))


def probe_non_glass_text() -> list[dict]:
    from bll.formats import sheet_facts as sf
    from bll.inbox import capability, evidence, glass_exists, glass_spec
    from bll.quote_core.layers import parse_layers

    out = []
    for item, cat, is_glass in NON_GLASS:
        rec = {"条目": item, "类": cat, "是玻璃": is_glass}
        rec["审单 glass_spec"] = _glass_view(item)
        L = parse_layers(item)
        rec["报价 parse_layers"] = (f"{len(L.panes)} 片玻璃 " + "+".join(f"{p.thickness_mm:g}mm{p.glass}" for p in L.panes)
                                    + ("，毛病：" + "；".join(L.problems[:2]) if L.problems else "，不报任何毛病")
                                    if L.panes else "读不出：" + "；".join(L.problems[:2]))
        layers, _why = glass_exists.check_config(item)
        rec["世上有没有"] = ("报「不存在的玻璃」：" + "、".join(layers)) if layers else "不报"
        ev = evidence.config_evidence(item, 1, {})
        rec["审单那几项"] = "；".join(f"{e.key}={e.value}" + ("（没收齐）" if getattr(e, "blank", False) else "")
                                    for e in ev) or "（一项都不出）"
        spec = glass_spec.read(item)
        res = capability.judge_line(spec, 2400, 1200, plant())
        rec["工艺审核"] = f"{capability.STATUS_ZH.get(res.status, res.status)}：" + "；".join(res.reasons[:3])
        canon, _n = sf.canonical_config(item)
        rec["转合同产品名称"] = canon
        rec["中空缺省会不会补"] = "会（当成中空）" if sf.has_gap_layer(item) else "不会"
        out.append(rec)
    return out


def _make_sheet(path: Path) -> list[tuple[str, bool]]:
    """一份客户料单的样子：编号 | 玻璃配置 | 宽 | 高 | 数量 | 备注，玻璃行里混着非玻璃行。回 [(配置, 是玻璃)]。"""
    import openpyxl

    rows = [
        ("BL-01", "6mm超白钢化+12A+6mm超白钢化", 1200, 2400, 4, "", True),
        ("BL-02", "8mm超白钢化+1.52PVB+8mm超白钢化", 1500, 2000, 2, "", True),
        ("LB-01", "3mm铝单板", 1200, 2400, 5, "氟碳喷涂", False),
        ("LB-02", "2.5mm铝单板", 600, 2400, 8, "", False),
        ("FK-01", "副框", 1200, 2400, 4, "6063", False),
        ("SC-01", "30mm花岗岩", 600, 1200, 10, "", False),
        ("YK-01", "5mm亚克力", 800, 1200, 3, "", False),
        ("MX-01", "木箱", 1300, 2500, 1, "", False),
        ("BL-03", "10mm超白钢化", 900, 2100, 6, "", True),
    ]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "料单"
    ws.append(["序号", "玻璃编号", "玻璃配置", "宽度(mm)", "高度(mm)", "数量", "备注"])
    for i, r in enumerate(rows, 1):
        ws.append([i, r[0], r[1], r[2], r[3], r[4], r[5]])
    wb.save(path)
    return [(r[1], r[6]) for r in rows]


def probe_non_glass_sheet(work: Path) -> dict:
    from bll.formats import column_map
    from bll.inbox import capability
    from bll.quote import inputs

    path = work / "混着非玻璃的料单.xlsx"
    truth = dict(_make_sheet(path))
    out: dict = {"文件": str(path)}
    with column_map.without_model():
        ml = column_map.read_material(path).ml
    lines = [ln for sh in (ml.sheets if ml is not None else []) for ln in sh.lines]
    out["料单读法"] = [{"编号": ln.glass_no, "配置": ln.product_config, "宽": ln.width_mm, "高": ln.height_mm,
                    "数量": ln.qty, "是玻璃": truth.get(ln.product_config)} for ln in lines]
    try:
        from bll.formats import content as content_mod, sheet_facts

        with column_map.without_model():         # 零联网（整理那条读法也经 column_map）
            facts = sheet_facts.collect(content_mod.read_content(path))
        out["转合同时程序直接读的逐片"] = [{"编号": r.get("glass_no"), "配置": r.get("product_config"),
                                    "是玻璃": truth.get(r.get("product_config"))} for r in (facts.rows or [])]
    except Exception as exc:  # noqa: BLE001
        out["转合同时程序直接读的逐片"] = f"抛了 {type(exc).__name__}: {exc}"
    with column_map.without_model():
        items, said = inputs.items_from_sources([str(path)])
    out["报价条目"] = [{"配置": it.config, "宽": str(it.width_mm), "高": str(it.height_mm), "数量": it.qty,
                    "是玻璃": truth.get(it.config)} for it in items]
    out["报价说"] = said[:6]
    v = capability.judge([{"product_config": ln.product_config, "width_mm": ln.width_mm, "height_mm": ln.height_mm}
                          for ln in lines], plant())
    out["工艺审核"] = {"结论": v.summary, "各组": [{"配置": g.config, "判": capability.STATUS_ZH.get(g.status, g.status),
                                               "行": g.lines, "理由": g.reasons[:2]} for g in v.groups]}
    return out


def probe_non_glass_paste() -> list[dict]:
    from bll.quote import inputs

    lines = ["3mm铝单板 1200*2400 5块", "20mm石材 600*1200 10块", "副框 1200*2400 4套",
             "6mm超白钢化 1200*2400 4块", "5mm亚克力 800*1200 3块", "木箱 1个"]
    out = []
    for ln in lines:
        items, said = inputs.parse_pasted(ln)
        out.append({"粘贴": ln, "条目": [{"配置": it.config, "宽": str(it.width_mm), "高": str(it.height_mm),
                                       "数量": it.qty, "状态": dict(it.status or {})} for it in items],
                    "说": said[:3]})
    return out


def _make_dxf(path: Path) -> list[tuple[str, str, bool]]:
    """矩形 + 里面写编号 + 写材料的样子。回 [(编号, 材料, 是玻璃)]。"""
    import ezdxf

    doc = ezdxf.new(dxfversion="R2010", setup=False)
    msp = doc.modelspace()
    panels = [("BL-01", "6+12A+6钢化中空", True), ("BL-02", "8超白钢化", True),
              ("LB-01", "3mm铝单板", False), ("AL-101", "2.5mm氟碳铝单板", False),
              ("SC-01", "30mm花岗岩", False), ("FK-01", "铝合金副框", False), ("YB-001", "50mm岩棉保温板", False)]
    x = 0.0
    for no, mat, _g in panels:
        w, h = 1200.0, 2400.0
        msp.add_lwpolyline([(x, 0), (x + w, 0), (x + w, h), (x, h)], close=True)
        msp.add_text(no, height=80).set_placement((x + w / 2, h / 2 + 100))
        msp.add_text(mat, height=60).set_placement((x + w / 2, h / 2 - 100))
        x += w + 600
    doc.saveas(path)
    return panels


def probe_non_glass_drawing(work: Path) -> dict:
    from bll.dwg import service

    path = work / "幕墙立面_玻璃铝板石材.dxf"
    panels = _make_dxf(path)
    truth = {no: g for no, _m, g in panels}
    got = service.open_drawing_full(str(path))
    out: dict = {"文件": str(path), "why": got.why}
    px = got.pieces
    if px is not None:
        out["当成玻璃的"] = [{"编号": p.glass_no, "宽": p.width, "高": p.height, "配置": p.config,
                          "是玻璃": truth.get(p.glass_no)} for p in px.pieces]
        out["只有编号的"] = [p.glass_no for p in px.labels_only]
        out["其他构件"] = [p.glass_no for p in px.others]
    fx = got.features
    if fx is not None:
        figs = getattr(fx, "figures", None) or []
        out["孔与门夹那一路"] = [{"编号": getattr(f, "label", "") or getattr(f, "glass_no", ""),
                            "宽": getattr(f, "width", None), "高": getattr(f, "height", None)} for f in figs]
    try:
        from bll.formats import content

        c = content.read_content(path, automatic=True)
        from bll.inbox import ai_read

        items = ai_read.drawing_items(c.text)
        out["审单从图纸读到的尺寸"] = [{"编号": it.get("no"), "值": it.get("value"), "名": it.get("name")} for it in items
                                    if it.get("key") in ("sizes", "尺寸")][:20]
        out["审单从图纸读到的（全部键）"] = sorted({str(it.get("key")) for it in items})
    except Exception as exc:  # noqa: BLE001
        out["审单那一路"] = f"抛了 {type(exc).__name__}: {exc}"
    return out


# ============================================================== 六、汇总

def summarize(names_res: dict, n_names: int) -> str:
    rows = names_res["rows"]
    tmeta = {t[0]: t for t in TRANSFORMS}
    rmeta = {r[0]: r for r in READERS}
    lines = [f"# 解析器换写法探针（自动汇总）", "",
             f"真实名称 {n_names} 条，变体 {len(rows)} 条，用时 {names_res['秒']} 秒。", ""]
    # 每个读法：变体总数（原写法读得出的）、失败数
    lines += ["## 每一处读法：原写法读得出、换了写法读得不一样的比例", "",
              "| 读法 | 比过的变体 | 不一样 | 比例 | 下游后果 |", "|---|---|---|---|---|"]
    for rid, where, cons, _fn, mode in READERS:
        tried = fails = 0
        for r in rows:
            if rid in r["不一样"]:
                fails += 1
                tried += 1
            else:
                tried += 1
        bu = len(names_res["base_unreadable"].get(rid, []))
        lines.append(f"| {where} | {tried} | {fails} | {fails / max(tried, 1):.0%} | {cons}（原写法就读不出 {bu} 条） |")
    lines.append("")
    real = [r for r in rows if tmeta[r["变换"]][2] in ("常见", "有")]
    lines += ["## 只看真实工厂常写的变体（真实程度「常见」「有」）", "",
              f"这一档变体 {len(real)} 条。", "",
              "| 读法 | 不一样 | 比例 |", "|---|---|---|"]
    for rid, where, cons, _fn, mode in READERS:
        f = sum(1 for r in real if rid in r["不一样"])
        lines.append(f"| {where} | {f} | {f / max(len(real), 1):.0%} |")
    lines.append("")
    # 每类变换 × 读法
    lines += ["## 每种变换在哪几处失败（失败数 / 这种变换的变体数）", "",
              "| 变换 | 类 | 真实 | 变体数 | " + " | ".join(r[0] for r in READERS) + " |",
              "|" + "---|" * (4 + len(READERS))]
    by_t = defaultdict(list)
    for r in rows:
        by_t[r["变换"]].append(r)
    for tid, _cat, real, desc, _fn in TRANSFORMS:
        rs = by_t.get(tid, [])
        if not rs:
            continue
        cells = []
        for rid, *_ in READERS:
            f = sum(1 for r in rs if rid in r["不一样"])
            cells.append(f"{f}" if f else "")
        lines.append(f"| {tid}：{desc} | {tmeta[tid][1]} | {real} | {len(rs)} | " + " | ".join(cells) + " |")
    lines.append("")
    # 闸门
    g = [r for r in rows if "闸门" in r]
    if g:
        rej = [r for r in g if not r["闸门"]["收"]]
        lines += [f"## 模型把变体写回员工的标准写法，apply_config_names 那道闸收不收", "",
                  f"比了 {len(g)} 条，拒了 {len(rej)} 条（{len(rej) / max(len(g), 1):.0%}）。", "",
                  "| 变换 | 拒 / 比 |", "|---|---|"]
        cnt = Counter(r["变换"] for r in g)
        rcnt = Counter(r["变换"] for r in rej)
        for tid, n in cnt.most_common():
            lines.append(f"| {tid} | {rcnt.get(tid, 0)} / {n} |")
        lines.append("")
        lines += ["拒掉的例子（前 15 条）：", ""]
        for r in rej[:15]:
            lines.append(f"- 「{r['变体']}」写成「{r['名称']}」：印「{r['闸门']['印']}」；{r['闸门']['说'][:160]}")
        lines.append("")
    # 例子
    lines += ["## 每处读法的最小例子（每种变换取最短的一条）", ""]
    for rid, where, *_ in READERS:
        ex = {}
        for r in rows:
            if rid in r["不一样"]:
                cur = ex.get(r["变换"])
                if cur is None or len(r["名称"]) < len(cur["名称"]):
                    ex[r["变换"]] = r
        if not ex:
            continue
        lines.append(f"### {where}")
        for tid, r in list(ex.items())[:12]:
            d = r["不一样"][rid]
            lines.append(f"- {tid}：「{r['名称']}」→「{r['变体']}」　原 `{d['原']}`　变体 `{d['变体']}`")
        lines.append("")
    lines += ["## 原写法就读不出的真实名称（每处前 8 条）", ""]
    for rid, items in names_res["base_unreadable"].items():
        lines.append(f"- {rmeta[rid][1]}：{len(items)} 条，例：" + "；".join(f"「{x['名称']}」" for x in items[:8]))
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args(argv)
    _isolate()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    work = OUT_DIR / "造的文件"
    work.mkdir(exist_ok=True)
    result: dict = {}
    names = collect_names(args.quick)
    result["名称"] = [{"名称": n, "来源": s} for n, s in names]
    print(f"真实名称 {len(names)} 条")
    nres = probe_names(names)
    result["换写法"] = nres
    print(f"变体 {len(nres['rows'])} 条，{nres['秒']} 秒")
    for key, fn in (("非玻璃·文字", probe_non_glass_text), ("非玻璃·粘贴", probe_non_glass_paste)):
        try:
            result[key] = fn()
        except Exception:  # noqa: BLE001
            result[key] = {"崩了": traceback.format_exc()}
    for key, fn in (("非玻璃·料单", probe_non_glass_sheet), ("非玻璃·图纸", probe_non_glass_drawing)):
        try:
            result[key] = fn(work)
        except Exception:  # noqa: BLE001
            result[key] = {"崩了": traceback.format_exc()}
    (OUT_DIR / "结果.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    (OUT_DIR / "报告数据.md").write_text(summarize(nres, len(names)), encoding="utf-8")
    print(f"写好：{OUT_DIR / '结果.json'}、{OUT_DIR / '报告数据.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
