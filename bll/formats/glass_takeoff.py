"""幕墙立面图 → 玻璃尺寸统计 Excel：程序读数、qwen 看语义（2026-09-29）。

用户原话：「现在重点改进『整理』中的 CAD 信息读取功能。现在在 docs 里面有一份 s1 配置平立面图和一份
s1 配置楼的玻璃尺寸统计，尺寸统计是给 claude 平立面图做的，现在要让 qwen 也能实现一样的功能。」
Claude 那份的做法是九步（转 DXF → 递归抽实体 → 看图 → 图例填充对照 → 尺寸分链 → 问人取哪一排 →
逐行录入 → 出 Excel → 回复）。qwen 在应用里跑不了脚本、也看不见填充，所以分成两半：

- **读数全在程序**（`bll/dwg/elevation.py`）：图例对照、分立面、分链、按规则取排、跨柱、拆门、待确认。
  **宽、高只写图上标注的数，没有标注写「缺数据」**（2026-09-30 用户：「claude 出的结果里面有几片玻璃
  其实是缺失了数据，但是依旧伪造数据标上去了……没有数据可以提醒数据缺失」）。量得的数单列一栏
  「图上量得（仅供参考）」，不进面积、不进汇总。
- **qwen 只做语义那一半**（本模块 `review_with_ai`）：给每一行起部位名（栏板玻璃 / 主幕墙 / 门扇 /
  亮子 / 窗…）、把不像一块玻璃的行挪去待确认、给没有图名的立面起名、写「需要人工核实」的几条。
  **它碰不到数字**：部位名里不许有数字；挪行的理由、立面名、核实的话里出现的数字必须在给它看的
  摘要里逐字找得到，找不到那一条整条丢掉（同 `ai_convert.check_numbers` 的口径，铁律 1 / 2；
  2026-10-15 起丢了几条不再写进说明页）。qwen 没配、没回 JSON、被停下，**表照出**（原因只进日志）。

出的表照 Claude 那份的四张（用户要的就是那个样子）：
1. **玻璃明细**：序号、图号、立面、部位、玻璃配置、宽、高、数量、单块面积（公式）、小计面积（公式）、
   尺寸来源、图上量得（仅供参考）、打孔、飞边、飞边涂黑、挖缺、备注。**配置和尺寸在同一行**。
   缺数据的宽 / 高格子写「缺数据」标红、面积留空；有备注的格子填黄。打孔 / 飞边 / 涂黑 / 挖缺立面图上
   本来就没有，写「未标注」（铁律 3，不编）。
2. **按配置尺寸汇总**：只汇宽高齐全的行，数量用 SUMIFS 从明细取；缺宽或高的块数单独一行；
   最后一行「汇总合计减明细里宽高齐全的块数」应为 0。
3. **未计入_待确认**：有玻璃填充、没有分块尺寸的区（不编分块），qwen 挪过来的行也在这里。
4. **说明**：结果一句话、各配置用在哪、取值规则、配置怎么判的、待核实的几条。

产物恒 needs_review，不落库、不进报价与导出；登记成 `converted`（转格式产物），不把交付判成 done。
纯 bll、零 Qt。

编号对照图（2026-10-21，`bll/dwg/bubbles.py`）：表旁边另出一份《表名_编号对照.pdf》，玻璃明细每一行的每一块玻璃、
待确认的每一处在立面图上画一个编号圈；明细最后一列「图上编号」就是圈里的号（= 那一行的序号），待确认那张表是「待1」…。
**图真画成了才写那一列**；画不出来照旧只出表，原因接在结果句后面。读图时解析好的文档接着画，不再解析第二遍。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——说明页「部位名称…是 qwen 看过的；
qwen 没有改过一个数…丢掉了几条」「这一次没有请 qwen 看」、待核实那一节标题里的「（qwen 看出来的）」、
待确认原因前的「qwen 挪过来的：」、立面名后面的「qwen 起的名」、「正在请 qwen 看…」「qwen 已回 N 字」这两句进度都删了；
闸门照旧（丢掉、剔掉的照样丢、照样剔，只是不说）。
"""

from __future__ import annotations

import logging
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext
from bll.dwg.elevation import MISSING, ElevationRead, PendingZone, TakeoffRow, _fmt

log = logging.getLogger(__name__)

#: 立面图上本来就没有的四样（Claude 那份的四列），一律写这个，不编
NOT_MARKED = "未标注"

_DETAIL_COLS = ("序号", "图号", "立面", "部位", "玻璃配置", "宽 W(mm)", "高 H(mm)", "数量(块)",
                "单块面积(㎡)", "小计面积(㎡)", "尺寸来源", "图上量得（仅供参考）",
                "打孔", "飞边", "飞边涂黑", "挖缺", "备注")
_SUM_COLS = ("玻璃配置", "宽 W(mm)", "高 H(mm)", "数量(块)", "小计面积(㎡)")
_PEND_COLS = ("图号", "立面", "区域", "玻璃配置", "原因")
#: 编号对照图画成了才有的那一列（明细与待确认两张表的最后一列）
BUBBLE_COL = "图上编号"

_YELLOW = "FFFFF2CC"        # 8 位色值（铁律 8）
_RED = "FFFFC7CE"           # 缺数据的格子
_HEAD = "FFD9E1F2"


@dataclass
class AiReview:
    """qwen 看过之后的决定。全部是「怎么叫、挪不挪」，没有一个数。"""

    ran: bool = False
    note: str = ""                                   # 这一次看没看、为什么没看（只是记录，2026-10-15 起不上说明页）
    parts: dict[str, str] = field(default_factory=dict)          # 行号 → 部位名
    moves: dict[str, str] = field(default_factory=dict)          # 行号 → 为什么挪去待确认
    elevations: dict[int, str] = field(default_factory=dict)     # 立面序号 → 新名字
    checks: list[str] = field(default_factory=list)              # 需要人工核实的
    dropped: int = 0                                             # 数字查不到、整条丢掉的条数
    #: 核实里叫人「按比例 / 反推 / 按周边分格」去算尺寸的条数（整条丢掉：算出来的就是编的）
    guessing: int = 0
    #: 核实里引用了、但那一行并不属于它说的那一类的行号个数（剔掉）
    refs_removed: int = 0


# ── 读图 ──────────────────────────────────────────────────────────────────
def read_drawing(path: str | Path, *, progress=None, should_stop=None
                 ) -> tuple[ElevationRead | None, str, list[str]]:
    """一份 DWG / DXF → (读出来的东西, 读不了的中文原因, 转换时的说明)。不抛。"""
    read, why, notes, _doc = _read_drawing_doc(path, progress=progress, should_stop=should_stop)
    return read, why, notes


def _read_drawing_doc(path: str | Path, *, progress=None, should_stop=None):
    """同 `read_drawing`，外加解析好的 ezdxf 文档（编号对照图接着画，不再解析第二遍；读不了是 None）。"""
    from bll.dwg import elevation, service

    say = progress or (lambda _m: None)
    say("正在把图纸转成 DXF")
    dxf, why = service.resolve_dxf_path(path)
    if dxf is None:
        return None, why, [], None
    notes = service.conversion_notes(dxf) if str(dxf) != str(path) else []
    say("正在打开图纸")
    try:
        import ezdxf

        doc = ezdxf.readfile(str(dxf))
    except Exception:  # noqa: BLE001 - 坏文件说人话，不吐堆栈（铁律 6）
        log.exception("读 DXF 失败：%s", dxf)
        return None, "这份图纸打不开（文件可能损坏，或者是这个版本还读不了）。", notes, None
    if should_stop is not None and should_stop():
        return None, "", notes, None
    read = elevation.read_elevations(doc, path=str(path), progress=say, should_stop=should_stop)
    return read, "", notes, doc


# ── qwen 复核 ─────────────────────────────────────────────────────────────
_PROMPT = """你在帮玻璃深加工厂整理一份幕墙立面图读出来的玻璃清单。
下面的清单是程序从 CAD 图上算出来的：配置按图例里的填充对照、宽度按尺寸标注、高度按竖向标注。
**所有数字都是程序算的，你一个都不许改、不许添、不许重算。**
宽或高写着「缺数据」的，是图上没有标注：**不要替它补数，也不要把括号里量得的参考数当成尺寸**，
在第 4 条里提醒哪几行缺尺寸、要去哪里补（门窗深化图、加工图、下单表）。

你只做四件事：
1. 部位：给每一行起一个部位名，比如 栏板玻璃、主幕墙、门扇玻璃、门上亮子、窗、雨棚玻璃、采光顶、嵌入玻璃。
   参考这一行的玻璃配置、程序给的缺省名、备注、所在立面、立面里的文字。部位名里不要写数字。
   程序的缺省名是对的就照抄。
2. 挪去待确认：只挪**明显不是一块玻璃**的行（比如按部位看是百叶、格栅、装饰条，或者宽度窄得不像玻璃）。
   备注里写着「跨柱」「横跨几块填充」「上排为……」的行**不要挪**——那是按规则选定的那一排，
   冲突已经标在备注里，照规则出表、把冲突写进第 4 条就行。拿不准就不挪。
3. 立面名：名字是「立面N」这种编号的立面，看它「立面正下方的文字」（图名一般写在那儿，越靠前越近）
   和「立面里的文字」，能看出是哪个立面就给一个名字，照图上写的抄；看不出就不给。
4. 需要人工核实：写三到六条最要紧的，每条一句话，可以写行号（比如 R12），不要写新的数字。
   - **只说去哪份图纸找**（门窗深化图、玻璃加工图、下单表、节点大样），**不要建议按比例、反推、
     按周边分格或设计意图去算尺寸**——立面图上没有的数，算出来的就是编的。
   - 行号区间（R6-R9）只用在**连着的每一行都属于你说的那一类**的时候；拿不准就一行一行写。
   打孔、飞边、涂黑、挖缺立面图上本来就没有，这一条已经由程序写了，不用再写。

只输出一个 JSON，不要别的文字：
{"parts": {"R1": "栏板玻璃"}, "move": [{"row": "R5", "why": "……"}],
 "elevations": {"7": "……立面"}, "checks": ["……"]}

"""


def digest(read: ElevationRead) -> str:
    """给 qwen 看的摘要：图例、立面、明细、待确认。**只有程序读出来的东西**。"""
    lines = ["【图例（填充 → 材料）】"]
    for e in read.legend:
        lines.append(f"- {e.pattern} → {e.material}{'（玻璃）' if e.is_glass else ''}")
    lines.append("")
    lines.append("【立面】")
    for e in read.elevations:
        how = {"标题": "图上的标题", "图块名": "图块名", "轴号": "按轴号",
               "编号": "没读出图名"}.get(e.name_how, e.name_how)
        txt = "；立面里的文字：" + "、".join(e.texts[:20]) if e.texts else ""
        below = "；立面正下方的文字（由近到远）：" + "、".join(e.below) if e.below else ""
        lines.append(f"- 立面{e.idx}：{e.name}（{how}；图号 {e.sheet_no or '未读出'}）{below}{txt}")
    lines.append("")
    lines.append("【明细（行号｜立面｜缺省部位｜玻璃配置｜宽×高｜块数｜尺寸来源｜备注）】")
    for r in read.rows:
        lines.append(f"{r.rid}｜{r.elevation}｜{r.part}｜{r.config}｜{size_text(r)}｜{r.qty}｜"
                     f"{r.source}｜{'；'.join(r.notes) or '—'}")
    lines.append("")
    lines.append("【待确认（程序已经放进去的）】")
    for p in read.pending:
        lines.append(f"- {p.elevation}｜{p.region}｜{p.config}｜{p.reason}")
    return "\n".join(lines)


def size_text(r: TakeoffRow) -> str:
    """宽×高；缺数据的那一边写「缺数据（量得约 X，仅参考）」。"""
    def one(v, ref) -> str:
        if v is not None:
            return _fmt(v)
        return f"{MISSING}（量得约 {_fmt(ref)}，仅参考）" if ref else MISSING
    return f"{one(r.w, r.w_ref)}×{one(r.h, r.h_ref)}"


_DIGITS = re.compile(r"\d+(?:\.\d+)?")


def _numbers_ok(text: str, source: str) -> bool:
    """这句话里的每一个数都在 source 里逐字找得到（行号 R12 里的 12 也算，它就在摘要里）。"""
    return all(n in source for n in _DIGITS.findall(str(text or "")))


def _clean(text, limit: int) -> str:
    from bll.ai.sanitize import sanitize_reply as sanitize

    s = sanitize(str(text or "")).strip()
    s = re.sub(r"\s+", " ", s)
    return s[:limit]


def validate_review(obj: dict, read: ElevationRead, source: str) -> AiReview:
    """qwen 回的 JSON → AiReview。**过闸门**：行号要存在、部位名不许带数字、
    别的话里的数必须在摘要里找得到，过不了整条丢掉并记数（铁律 1 / 2）。"""
    out = AiReview(ran=True)
    rids = {r.rid for r in read.rows}
    parts = obj.get("parts") if isinstance(obj, dict) else None
    for rid, name in (parts.items() if isinstance(parts, dict) else []):
        rid = str(rid).strip()
        name = _clean(name, 16)
        if rid not in rids or not name:
            continue
        if _DIGITS.search(name):
            out.dropped += 1
            continue
        out.parts[rid] = name
    moves = obj.get("move") if isinstance(obj, dict) else None
    for m in (moves if isinstance(moves, list) else []):
        if not isinstance(m, dict):
            continue
        rid = str(m.get("row") or "").strip()
        why = _clean(m.get("why"), 80)
        if rid not in rids:
            continue
        if not _numbers_ok(why, source):
            out.dropped += 1
            continue
        out.moves[rid] = why or "不像一块玻璃"
    names = obj.get("elevations") if isinstance(obj, dict) else None
    renamable = {e.idx: e for e in read.elevations if e.name_how in ("编号", "轴号")}
    for k, v in (names.items() if isinstance(names, dict) else []):
        try:
            idx = int(str(k).strip())
        except ValueError:
            continue
        name = _clean(v, 20)
        if idx not in renamable or not name or name == renamable[idx].name:
            continue
        if not _numbers_ok(name, source):
            out.dropped += 1
            continue
        out.elevations[idx] = name
    checks = obj.get("checks") if isinstance(obj, dict) else None
    guess_words = _guess_words()
    rows = {r.rid: r for r in read.rows}
    for c in (checks if isinstance(checks, list) else [])[:8]:
        c = _clean(c, 400)          # 一条核实常先列一串行号再说事，120 字会把后半句切掉（实跑踩到）
        if not c:
            continue
        if not _numbers_ok(c, source):
            out.dropped += 1
            continue
        # 叫人去「推算」尺寸的整条丢掉（2026-09-30 评测：flash 8 遍里 3 次建议「按立面整体比例、
        # 周边分格、设计意图拆分计算」——立面图上没有的数，算出来的就是编的，和「不编数」正相反）
        if any(w in c for w in guess_words):
            out.guessing += 1
            continue
        c, removed, kept = _keep_matching_refs(c, rows)
        out.refs_removed += removed
        if removed and not kept:
            continue                # 它点名的行一个都不属于它说的那一类：这条话整条不成立
        out.checks.append(c)
    return out


def _guess_words() -> list[str]:
    from bll.dwg.elevation import load_params

    return list(load_params()["ai_guess_words"])


_RID_TOKEN = re.compile(r"R(\d+)(?:\s*([-~～至到])\s*R?(\d+))?")

#: 核实里说的是哪一类事 → 一行属于这一类的判据。**只用来剔掉明显不属于的行号**：一条话提到几类时，
#: 一行属于其中任一类就留（「门扇及门上亮子」「跨柱或含饰面」都是这种写法）。说不出是哪一类的，一行不剔。
_CHECK_KINDS: list[tuple[tuple[str, ...], object]] = [
    (("缺数据", "缺高", "缺宽", "缺失", "没有标注", "未标注", "无标注", "高度缺", "宽度缺", "宽高均缺",
      "宽高都缺", "仅参考", "量得", "参考值"), lambda r: not r.complete),
    (("跨柱", "饰面", "铝板", "石材", "不锈钢", "非玻璃"), lambda r: any("跨柱" in n for n in r.notes)),
    (("横跨", "不止一块", "多块填充"), lambda r: any("横跨" in n for n in r.notes)),
    (("上排", "下排", "区外"), lambda r: any(re.search(r"(上排|下排|区外.{0,4}一排)为", n) for n in r.notes)),
    (("无分块", "没有分块", "待确认", "无明确分块"), lambda r: any("没有分块" in n for n in r.notes)),
    (("亮子",), lambda r: "亮子" in r.part),
    (("门扇",), lambda r: "门扇" in r.part),
    (("栏板",), lambda r: "栏板" in r.part),
    (("跟随", "跟着"), lambda r: any("跟着" in n for n in r.notes)),
]


def _kinds_in(text: str) -> list:
    tests = [test for words, test in _CHECK_KINDS if any(w in text for w in words)]
    if re.search(r"(?<!门)窗", text):        # 「门窗深化图」里的「窗」不算在说窗
        tests.append(lambda r: "窗" in r.part)
    return tests


def _keep_matching_refs(text: str, rows: dict) -> tuple[str, int, int]:
    """把一条核实里**不属于它说的那一类**的行号剔掉（2026-09-30 评测：qwen 写「R6-R11 缺数据」，
    其中 R10 是有标注的；写「R66至R72 门扇及亮子缺高」，扫进了两行主幕墙）。返回 (改过的话, 剔掉几个, 留下几个)。"""
    tests = _kinds_in(text)
    if not tests:
        refs = sum(1 for _ in _RID_TOKEN.finditer(text))
        return text, 0, refs
    removed = kept = 0

    def _ok(rid: str) -> bool:
        r = rows.get(rid)
        return r is None or any(t(r) for t in tests)    # 不存在的行号留给 renumber 原样处理

    def _one(m: re.Match) -> str:
        nonlocal removed, kept
        a = int(m.group(1))
        b = int(m.group(3)) if m.group(3) else a
        if b < a or b - a > 200:
            return m.group(0)
        ids = list(range(a, b + 1))
        good = [i for i in ids if _ok(f"R{i}")]
        removed += len(ids) - len(good)
        kept += len(good)
        if len(good) == len(ids):
            return m.group(0)
        runs: list[list[int]] = []
        for i in good:
            if runs and i == runs[-1][-1] + 1:
                runs[-1].append(i)
            else:
                runs.append([i])
        dash = m.group(2) or "-"
        return "、".join(f"R{r[0]}{dash}R{r[-1]}" if len(r) > 1 else f"R{r[0]}" for r in runs)

    out = _RID_TOKEN.sub(_one, text)
    # 剔掉之后留下的空分隔（「R6、、R12」「：」前面拖着的逗号）收拾干净
    out = re.sub(r"(?:[、,，]\s*){2,}", "、", out)
    out = re.sub(r"^[、,，\s]+", "", out)
    out = re.sub(r"[、,，\s]+(?=[：:等])", "", out)
    return out, removed, kept


def review_with_ai(read: ElevationRead, *, cfg: dict | None = None, progress=None,
                   should_stop=None) -> AiReview:
    """请 qwen 看一遍。**不抛**：没配模型 / 没回 JSON / 被停下都返回 ran=False 并说清为什么。"""
    from bll.formats import ai_convert

    if not read.rows:
        return AiReview(note="明细是空的，没有请 qwen 看。")
    source = digest(read)
    prompt = _PROMPT + source
    # 2026-10-15：「正在请 qwen 看部位与待确认」「qwen 已回 N 字」两句进度删了（整理页有转圈与停止键）
    try:
        obj, err = ai_convert._ask_text(prompt, cfg=cfg, progress=None, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 模型那一步坏了，表照出
        print(f"[glass_takeoff] qwen 复核异常: {exc!r}", file=sys.stderr, flush=True)
        return AiReview(note="这一次 qwen 没有看（调用出错了）。")
    if obj is None:
        print(f"[glass_takeoff] qwen 没有看：{err or '没有回答'}", file=sys.stderr, flush=True)
        return AiReview(note=f"这一次 qwen 没有看：{err or '没有回答'}")
    return validate_review(obj, read, source)


def apply_review(read: ElevationRead, review: AiReview) -> None:
    """把 qwen 的决定落到读出来的结果上（改名、挪行）。**数一个不动**。"""
    if not review.ran:
        return
    for e in read.elevations:
        if e.idx in review.elevations:
            e.name = review.elevations[e.idx]
            e.name_how = "起的名"
    name_of = {e.idx: e.name for e in read.elevations}
    kept: list[TakeoffRow] = []
    for r in read.rows:
        r.elevation = name_of.get(r.elev, r.elevation)
        if r.rid in review.parts:
            r.part = review.parts[r.rid]
        if r.rid in review.moves:
            read.pending.append(PendingZone(
                r.elev, r.sheet_no, r.elevation, f"{r.part} {size_text(r)}（{r.qty} 块，原 {r.rid}）",
                r.config, review.moves[r.rid], r.w or 0, r.h or 0, marks=list(r.marks), src=r.src))
            continue
        kept.append(r)
    for p in read.pending:
        p.elevation = name_of.get(p.elev, p.elevation)
    read.rows = kept


# ── 出表 ──────────────────────────────────────────────────────────────────
def _key(r: TakeoffRow) -> tuple:
    return (r.sheet_no, r.elevation, r.part, r.config, r.w, r.h, r.w_ref, r.h_ref,
            r.w_ref_how, r.h_ref_how, tuple(r.notes))


def _merged(rows: list[TakeoffRow]) -> list[TakeoffRow]:
    """qwen 改名之后，配置、宽、高、量得的参考、备注都相同的再并一次。"""
    out: dict[tuple, TakeoffRow] = {}
    order: list[tuple] = []
    for r in rows:
        key = _key(r)
        if key in out:
            out[key].qty += r.qty
            out[key].marks += r.marks
        else:
            out[key] = TakeoffRow(**{**r.__dict__, "notes": list(r.notes), "marks": list(r.marks)})
            order.append(key)
    return [out[k] for k in order]


def _merged_with_serials(rows: list[TakeoffRow]) -> tuple[list[TakeoffRow], dict[str, int]]:
    """并完之后的行 + 原行号 → 表上序号（并进同一行的几个原行号指向同一个序号）。"""
    merged = _merged(rows)
    serial_of: dict[str, int] = {}
    index = {_key(r): n for n, r in enumerate(merged, start=1)}
    for r in rows:
        k = _key(r)
        if k in index:
            serial_of[r.rid] = index[k]
    return merged, serial_of


def by_config(rows: list[TakeoffRow]) -> dict[str, dict]:
    """各配置：块数、面积、用在哪几个立面的哪几个部位。说明页与回复用。"""
    info: dict[str, dict] = defaultdict(lambda: {"pieces": 0, "missing": 0, "area": 0.0, "where": Counter()})
    for r in rows:
        d = info[r.config]
        d["pieces"] += r.qty
        if r.complete:
            d["area"] += r.w * r.h * r.qty / 1e6
        else:
            d["missing"] += r.qty
        d["where"][f"{r.elevation}{r.part}"] += r.qty
    return info


def missing_lines(rows: list[TakeoffRow]) -> list[str]:
    """缺数据按立面、部位、缺什么归拢：北立面门扇玻璃 缺高 13 块。"""
    c: Counter = Counter()
    for r in rows:
        if not r.complete:
            what = "宽和高" if (r.w is None and r.h is None) else ("宽" if r.w is None else "高")
            c[(r.elevation, r.part, what)] += r.qty
    return [f"{el}{part} 缺{what} {n} 块" for (el, part, what), n in c.items()]


def _explain_lines(read: ElevationRead, review: AiReview, files: list[str], conv_notes: list[str]) -> list[str]:
    lines = [result_sentence(read, prefix="结果：") + "。"]
    if read.missing_pieces:
        lines.append(f"缺数据：{read.missing_pieces} 块玻璃的宽或高图上没有标注，表上写「{MISSING}」并标红，"
                     "没有编数、没有拿别处的标注去套；图上量得的数单列在「图上量得（仅供参考）」一栏，"
                     "不进面积、不进汇总。要补这些尺寸，得看门窗深化图、玻璃加工图或下单表。")
        lines += [f"- {x}" for x in missing_lines(read.rows)]
    # 2026-10-15：「部位名称…是 qwen 看过的…丢掉了几条」「这一次没有请 qwen 看」两句删了（不讲 AI 怎么干的活）
    lines.append("图纸来源：" + "、".join(files) + "（产物由程序从图上读出，未经核对）。")
    sheets = sorted({(e.sheet_no, e.sheet_title) for e in read.elevations if e.sheet_no})
    if sheets:
        lines.append("图号：" + "；".join(f"{no} {title}".strip() for no, title in sheets) + "。")
    lines.append("立面：" + "；".join(
        f"{e.name}（{'图上的标题' if e.name_how == '标题' else e.name_how}）" for e in read.elevations) + "。")
    lines.append("玻璃配置：按立面上每格玻璃的填充图案，与图例里各配置的填充一一对照得出（"
                 + "，".join(f"{e.pattern}={e.material}" for e in read.legend if e.is_glass) + "）。")
    if read.legend_note:
        lines.append(read.legend_note)
    lines.append(f"玻璃宽度：{read.rule}；别的几排怎么写、所选那一排跨没跨柱，逐行写在「备注」里。")
    lines.append("玻璃高度：只取图上的竖向标注；没有标注的写「缺数据」。填充范围、玻璃竖线量得的数"
                 "（栏板填充常被雨棚或饰面挡住一截）只写进「图上量得」那一栏当参考。")
    lines.append("门：嵌在玻璃区里的另一种玻璃填充单独成行（门扇、门上亮子），门扇按门洞整体尺寸，"
                 "单扇尺寸待门窗深化。")
    lines.append("没有分块尺寸的玻璃区不编分块，放进「未计入_待确认」，写明配置与填充范围的尺寸。")
    lines.append(f"打孔、飞边、飞边涂黑、挖缺：立面图上没有这些信息，统一写「{NOT_MARKED}」；"
                 "它们一般在玻璃加工图或下单表里。")
    lines.append("注意：分格尺寸不等于玻璃尺寸（没扣胶缝、没扣框）；下单前请逐行核实。")
    for c in read.caveats + conv_notes:
        lines.append("读图时：" + c)
    info = by_config(read.rows)
    lines.append("各配置用在哪里：")
    for cfg_name, d in sorted(info.items(), key=lambda kv: -kv[1]["pieces"]):
        where = "、".join(f"{k} {v} 块" for k, v in d["where"].most_common())
        gap = f"，其中 {d['missing']} 块缺宽或高、面积没算进来" if d["missing"] else ""
        lines.append(f"- {cfg_name}：{d['pieces']} 块、宽高齐全的约 {d['area']:.2f}㎡{gap}（{where}）")
    if review.checks:
        lines.append("待核实：")
        lines += [f"- {c}" for c in review.checks]
    return lines


_RID = re.compile(r"R(\d+)(?:\s*[-~～至到]\s*R?(\d+))?")


def renumber(text: str, serial_of: dict[str, int], moved: set[str]) -> str:
    """qwen 写的行号（R12、R71-75）→ 表上的序号（第 12 行、第 60～64 行）。
    挪去待确认的写成「（已挪去待确认）」；找不到的原样留着——它就是摘要里的行号，不是编的。"""
    def _one(m: re.Match) -> str:
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if b < a or b - a > 200:
            return m.group(0)
        serials = sorted({serial_of[f"R{i}"] for i in range(a, b + 1) if f"R{i}" in serial_of})
        gone = [f"R{i}" for i in range(a, b + 1) if f"R{i}" in moved]
        if not serials and not gone:
            return m.group(0)
        parts: list[str] = []
        if serials:
            runs: list[list[int]] = []
            for n in serials:
                if runs and n == runs[-1][-1] + 1:
                    runs[-1].append(n)
                else:
                    runs.append([n])
            parts.append("第 " + "、".join(f"{r[0]}～{r[-1]}" if len(r) > 1 else f"{r[0]}" for r in runs) + " 行")
        if gone:
            parts.append("（" + "、".join(gone) + " 已挪去待确认）")
        return "".join(parts)
    return _RID.sub(_one, text)


def write_xlsx(read: ElevationRead, review: AiReview, out: Path, *, files: list[str],
               conv_notes: list[str] | None = None, merged=None, marks=None) -> Path:
    """四张表写进 out。面积用公式、合计用 SUM、汇总用 SUMIFS、最后一行核对。

    `merged` = `_merged_with_serials(read.rows)` 已经算好的那一份（编号对照图按它编号，表按同一份写）；
    `marks` = 画成了的编号对照图那份 `bubbles.Plan`：明细与待确认两张表最后多一列「图上编号」。
    """
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    yellow = PatternFill("solid", fgColor=_YELLOW)
    red = PatternFill("solid", fgColor=_RED)
    head_fill = PatternFill("solid", fgColor=_HEAD)
    bold = Font(bold=True)
    wrap = Alignment(wrap_text=True, vertical="top")

    rows, serial_of = merged if merged is not None else _merged_with_serials(read.rows)
    moved = set(review.moves)
    review_checks = [renumber(c, serial_of, moved) for c in review.checks]
    wb = Workbook()
    ws = wb.active
    ws.title = "玻璃明细"
    # 「图上编号」放在最后一列：前面那几列被面积公式与汇总表的 SUMIFS 按列号引用着，不挪
    ws.append(list(_DETAIL_COLS) + ([BUBBLE_COL] if marks is not None else []))
    for n, r in enumerate(rows, start=1):
        i = n + 1
        # 缺数据的格子写「缺数据」，面积那两格用 IF 留空——**不拿量得的数去凑**
        ws.append([n, r.sheet_no or NOT_MARKED, r.elevation, r.part, r.config,
                   r.w if r.w is not None else MISSING, r.h if r.h is not None else MISSING, r.qty,
                   f'=IF(AND(ISNUMBER(F{i}),ISNUMBER(G{i})),F{i}*G{i}/1000000,"")',
                   f'=IF(ISNUMBER(I{i}),I{i}*H{i},"")', r.source, r.ref_text,
                   NOT_MARKED, NOT_MARKED, NOT_MARKED, NOT_MARKED, "；".join(r.notes)]
                  + ([marks.label_of(r)] if marks is not None else []))
        for c, v in ((6, r.w), (7, r.h)):
            if v is None:
                ws.cell(i, c).fill = red
        if not r.complete:
            ws.cell(i, 11).fill = red
            ws.cell(i, 12).alignment = wrap
        if r.notes:
            ws.cell(i, 17).fill = yellow
        ws.cell(i, 17).alignment = wrap
    last = len(rows) + 1
    total_row = last + 1
    missing = sum(r.qty for r in rows if not r.complete)
    ws.append(["", "", "", "合计", "", "", "", f"=SUM(H2:H{last})", "", f"=SUM(J2:J{last})",
               "", "", "", "", "", "",
               (f"面积合计只含宽高齐全的行；另有 {missing} 块缺宽或高，面积没算进来" if missing else "")])
    for c in range(1, len(_DETAIL_COLS) + (2 if marks is not None else 1)):
        ws.cell(1, c).font = bold
        ws.cell(1, c).fill = head_fill
        ws.cell(total_row, c).font = bold
    for c in (9, 10):
        for i in range(2, total_row + 1):
            ws.cell(i, c).number_format = "0.000"
    widths = (6, 8, 16, 14, 44, 10, 10, 9, 12, 12, 14, 30, 8, 8, 10, 8, 60) + ((10,) if marks is not None else ())
    for c, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.freeze_panes = "A2"

    ws2 = wb.create_sheet("按配置尺寸汇总")
    ws2.append(list(_SUM_COLS))
    keys = sorted({(r.config, r.w, r.h) for r in rows if r.complete},
                  key=lambda k: (k[0], -k[1], -k[2]))
    for n, (cfg_name, w, h) in enumerate(keys, start=2):
        ws2.append([cfg_name, w, h,
                    (f"=SUMIFS(玻璃明细!$H$2:$H${last},玻璃明细!$E$2:$E${last},A{n},"
                     f"玻璃明细!$F$2:$F${last},B{n},玻璃明细!$G$2:$G${last},C{n})"),
                    f"=B{n}*C{n}/1000000*D{n}"])
        ws2.cell(n, 5).number_format = "0.000"
    s_last = len(keys) + 1
    ws2.append(["合计（宽高齐全的）", "", "", f"=SUM(D2:D{s_last})", f"=SUM(E2:E{s_last})"])
    # 核对：汇总的块数 = 明细里宽和高都是数的那几行的块数（缺数据那几行在下一行单列）
    ws2.append(["核对：与明细里宽高齐全的块数之差（应为0）", "", "",
                (f'=D{s_last + 1}-SUMIFS(玻璃明细!$H$2:$H${last},玻璃明细!$F$2:$F${last},">0",'
                 f'玻璃明细!$G$2:$G${last},">0")'),
                f"=E{s_last + 1}-玻璃明细!J{total_row}"])
    ws2.append(["缺宽或高、没进本表（明细里标红的行）", "", "",
                f'=SUMIFS(玻璃明细!$H$2:$H${last},玻璃明细!$K$2:$K${last},"*缺数据")', ""])
    ws2.cell(s_last + 1, 5).number_format = "0.000"
    ws2.cell(s_last + 2, 5).number_format = "0.000"
    for c in range(1, len(_SUM_COLS) + 1):
        ws2.cell(1, c).font = bold
        ws2.cell(1, c).fill = head_fill
        for extra in (1, 2, 3):
            ws2.cell(s_last + extra, c).font = bold
    ws2.cell(s_last + 3, 1).fill = red
    for c, w in enumerate((52, 10, 10, 10, 12), start=1):
        ws2.column_dimensions[get_column_letter(c)].width = w
    ws2.freeze_panes = "A2"

    ws3 = wb.create_sheet("未计入_待确认")
    ws3.append(list(_PEND_COLS) + ([BUBBLE_COL] if marks is not None else []))
    for p in read.pending:
        ws3.append([p.sheet_no or NOT_MARKED, p.elevation, p.region, p.config, p.reason]
                   + ([marks.label_of(p)] if marks is not None else []))
        ws3.cell(ws3.max_row, 5).alignment = wrap
    for c in range(1, len(_PEND_COLS) + (2 if marks is not None else 1)):
        ws3.cell(1, c).font = bold
        ws3.cell(1, c).fill = head_fill
    for c, w in enumerate((8, 16, 40, 44, 80) + ((10,) if marks is not None else ()), start=1):
        ws3.column_dimensions[get_column_letter(c)].width = w
    ws3.freeze_panes = "A2"

    ws4 = wb.create_sheet("说明")
    shown = AiReview(**{**review.__dict__, "checks": review_checks})
    lines = _explain_lines(read, shown, files, conv_notes or [])
    if marks is not None:
        from bll.dwg.bubbles import companion_path

        at = next((i + 1 for i, x in enumerate(lines) if x.startswith("图纸来源：")), len(lines))
        lines.insert(at, f"图上编号：对应《{companion_path(out).name}》上的编号圈（玻璃明细是那一行的序号，待确认是「待1」…）。")
    for line in lines:
        ws4.append([line])
        ws4.cell(ws4.max_row, 1).alignment = wrap
    ws4.column_dimensions["A"].width = 120

    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(out))
    return out


# ── 主入口 ────────────────────────────────────────────────────────────────
STOPPED = "已停下来了，这一次没有出文件。"


def export_takeoff_xlsx(path, *, conn=None, out_path: str | Path | None = None,
                        order_id: int | None = None, use_ai: bool = True, cfg: dict | None = None,
                        progress=None, should_stop=None) -> tuple[str, str]:
    """一份立面图 → 玻璃尺寸统计 xlsx。返回 (产物路径或空串, 一句结果)。不抛（铁律 6）。

    `path` 可以是一串（几份立面图一起统计）。停下来不写半截文件。
    """
    from bll import clock
    from bll.exports import export_root

    paths = [Path(str(p)) for p in (path if isinstance(path, (list, tuple)) else [path]) if str(p).strip()]
    if not paths:
        return "", "没有选中任何图纸文件。"
    stop = should_stop or (lambda: False)
    combined = ElevationRead()
    conv_notes: list[str] = []
    whys: list[str] = []
    docs: dict[str, object] = {}
    for p in paths:
        read, why, notes, doc = _read_drawing_doc(p, progress=progress, should_stop=stop)
        if stop():
            return "", STOPPED
        if read is None:
            whys.append(f"{p.name}：{why}")
            continue
        docs[str(p)] = doc
        conv_notes += notes
        _absorb(combined, read, p.name if len(paths) > 1 else "")
    if stop():
        return "", STOPPED
    if not combined.ok:
        why = "；".join(whys) or combined.note or "图上没读出带填充的玻璃。"
        return "", why
    review = review_with_ai(combined, cfg=cfg, progress=progress, should_stop=stop) if use_ai \
        else AiReview(note="这一次没有调用模型。")
    if stop():
        return "", STOPPED
    apply_review(combined, review)
    stem = paths[0].stem if len(paths) == 1 else f"{paths[0].stem}等{len(paths)}份"
    out = Path(out_path) if out_path else export_root() / f"玻璃尺寸统计_{stem}_{clock.stamp()}.xlsx"
    # 编号对照图：按表上那几行（并完之后的、序号就是它们的先后）编号，先画到临时文件，画成了表上才写那一列
    from bll.dwg import bubbles

    merged = _merged_with_serials(combined.rows)
    srcs = [str(p) for p in paths]
    plan = bubbles.for_takeoff(merged[0], combined.pending, srcs, combined.elevations)
    tmp, why_not = bubbles.make(srcs, plan, docs=[docs.get(s) for s in srcs], names=[p.name for p in paths],
                                should_stop=stop, progress=progress)
    docs.clear()                         # 文档用完就放
    if stop():
        if tmp:
            try:
                Path(tmp).unlink()
            except OSError:
                pass
        return "", STOPPED
    try:
        written = write_xlsx(combined, review, out, files=[p.name for p in paths], conv_notes=conv_notes,
                             merged=merged, marks=plan if tmp else None)
    except OSError as exc:
        if tmp:
            try:
                Path(tmp).unlink()
            except OSError:
                pass
        return "", f"表写不出去（{errtext.said(exc)}）。"
    if conn is not None:
        try:
            from bll.store.stores import register_export

            register_export(conn, written, order_id=order_id, doc_kind="converted")
        except Exception:  # noqa: BLE001 - 登记失败不动摇导出本身
            log.exception("登记玻璃尺寸统计失败：%s", written)
    said = result_sentence(combined)
    if whys:
        said += "；没读成的：" + "；".join(whys)
    tail = bubbles.attach(tmp, why_not, written, conn=conn, order_id=order_id)
    if not tail:
        return str(written), said
    # 没读成的那一截可能自己就以句号收尾：别接出「。。」（2026-10-21 复核）
    return str(written), said.rstrip("。") + "。" + tail


def result_sentence(read: ElevationRead, prefix: str = "") -> str:
    """一句结果：共 N 块（其中 M 块缺宽或高），宽高齐全的约 X㎡（E 个立面），待确认 P 处。"""
    said = f"{prefix}共 {read.total_pieces} 块"
    if read.missing_pieces:
        said += f"（其中 {read.missing_pieces} 块缺宽或高，没算面积）"
    said += f"，宽高齐全的约 {read.total_area:.2f}㎡（{len(read.elevations)} 个立面）"
    if read.pending:
        said += f"，待确认 {len(read.pending)} 处"
    return said


def _absorb(into: ElevationRead, read: ElevationRead, prefix: str) -> None:
    """几份图并成一份：立面序号接着往下编，行号重排，立面名前面带上文件名（只有一份时不带）。"""
    base = len(into.elevations)
    for e in read.elevations:
        e.idx += base
        if prefix:
            e.name = f"{prefix}·{e.name}"
        into.elevations.append(e)
    name_of = {e.idx: e.name for e in read.elevations}
    for r in read.rows:
        r.elev += base
        r.elevation = name_of.get(r.elev, r.elevation)
        into.rows.append(r)
    for p in read.pending:
        p.elev += base
        p.elevation = name_of.get(p.elev, p.elevation)
        into.pending.append(p)
    for n, r in enumerate(into.rows, start=1):
        r.rid = f"R{n}"
    have = {(e.key, e.material) for e in into.legend}
    into.legend += [e for e in read.legend if (e.key, e.material) not in have]
    into.legend_note = into.legend_note or read.legend_note
    into.caveats += read.caveats
    into.rule = into.rule or read.rule
    into.note = into.note or read.note
