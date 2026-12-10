"""手画草图读成参数：视觉模型把图上的数逐个抄成一张表，程序只从那张表里取数（2026-12-02，手画图转绘 CAD 的「识别」那一段）。

在哪一段
--------
草图（照片 / 扫描件）→ **这里** `read_sketch` → `schemas.sketch.SketchSpec` → 确认窗（`bll/dwg/redraw_review`：
图上读来的数一律待核，人改过或勾过才清）→ 绘制引擎（`bll/dwg/draw`）。调用方 `bll/formats/redraw.plan_redraw`，在后台线程上。

分工（铁律 1、3）
-----------------
模型一次交回两样（提示词 `config/prompt_sketch_read.md`，对每家通用；尾部由 `_vocab_text` 现拼这家公司绘图标准里的词表）：
① **抄录表** `seen`：图上每个数、每句字逐个抄（编号、原样的字、是数还是字、在图上的位置、拿不拿得准）；
② **结构**：外形（矩形 / 四边形 / 多边形 / 圆弧玻璃）、孔、开口、圆角 / 切角、五金开口、彩釉带、两片、分面示意、朝向说明。
   结构里凡是数一律写抄录表的编号。

**程序只从抄录表取数**（`_Table.num`）：结构里的一格解成 `Num(v=那一条解析出的数, src="sketch", review=True, ref=编号)`，
那一条记成用过。结构里直接写了数、写了抄录表里没有的编号、那一条不是数——这一格就是「未提供」（`Num()`），原因进 `flags`；
字同理（`_Table.txt`）。没被引用的数留在 `spec.seen`（`used=False`），确认窗把它们列成「图上没用上的数」。
「φ12」「R80」「4-φ12」这类带记号、带个数的先剥掉前缀再读（`strip_prefix`），读数走 `bll.numfmt.parse_num`。
五金预设的名字、朝向说明只认这家标准词表里的，认不出的留空。朝向说明、「标」写在哪个角、分面示意这几样没有数可核，
所以要抄录表里真有那句字 / 那个字 / 至少一片的规格那行字才收（图上没写的东西不许凭空多出来）。

唯一不出自抄录表的数：异形的顶点正好贴在外接框那条边上时，模型写 `"dist": "edge"`（写成 0 也认），程序记成 0、照旧待核——
那是「贴边」这件事，不是图上写着的一个数；别处写 0 一律不认。

读两遍
------
`redraw.twice` 开着、`twice.second_models(vision=True)` 给了第二个模型，就用同一份提示词并着再读一遍（退路同
`ai_form._ask_second`：第二个模型没成照第一遍的模型再读）。两遍按同一格对齐（孔、开口这些按「从哪两条边定位 / 开在哪」配对，
不按先后）：值不一样的那一格**保留第一遍的值**、`Num.other` 记另一遍读作的数、照旧待核；另一遍没成只记 `flags`。
第一遍没成而另一遍成了，就用另一遍读的（`flags` 里记一句）。

弧边落在第几条边（唯一会改模型交回的结构的一处，只改序号、不改数）
---------------------------------------------------------------------
「第几条边」是模型数出来的，最容易数错。图上另写了弧长的，程序拿半径与弧长核：这条边对不上、恰好另一条还不是弧的边对得上，
就挪过去并记一笔（`_settle_arc_edges`）；对得上的不止一条或一条都没有，原样不动，确认窗里「哪一条边」那一格人能改。

确定性校验（只进 `flags`，不改数、不挡路）
-------------------------------------------
- 引擎解一遍（`draw.build`）：孔在不在轮廓里、开口压不压、形状拼不拼得成；
- 外形的宽高不在 `redraw.min_size`～`max_size` 里；
- 模型在 `chains` 里说的「某一侧一串分段尺寸 + 总尺寸」：分段加起来要等于总尺寸、矩形那一侧的总尺寸要等于宽 / 高
  （哪几个数是一串由模型说，都是抄录表的编号；加法与比较在这里做）。

读不出不挡路
------------
演示模式 / 没配视觉模型（一个字节不发）、图打不开、模型没回、输出被截断、回的不是 JSON、按了停止、外形一个数都没读出：
`ok=False`、`spec` 是一张空表（`redraw_review.blank()`）、`said` 一句原因（只说原因）。**永不抛**。
`flags` 只进日志与回执，不上屏；会上屏的只有 `said`。

这一期没做的：五金开口自己改的尺寸（`Hardware.over`）、弯的那一面朝哪边（`Bend.convex`）、开口各自的画法（`Cutout.draw_as`）、
另出哪几张视图（`Views`）——确认窗没有它们的行或本来就照标准走；拿不准的数「放大再问」。

零 Qt、不读库、不写文件。
"""

from __future__ import annotations

import functools
import io
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel

from bll.dwg.draw.resolve import EDGE_ZH, RECT_CORNERS, RECT_EDGES
from bll.numfmt import cell_text, clean_text, fmt_num, parse_num
from schemas.sketch import (
    Bend,
    Corner,
    Cutout,
    EdgeArc,
    Frit,
    Hardware,
    Hole,
    Lite,
    Num,
    Outline,
    Pair,
    Ref,
    Seen,
    SketchSpec,
    Txt,
    Vertex,
)

log = logging.getLogger(__name__)

#: `config/dwg.yaml` 的 `redraw` 段在代码层的缺省（与模板逐项相等，测试钉着：升级上来的机器那份 dwg.yaml 没有这一段）
DEFAULTS: dict = {
    # 读两遍：给了第二个模型就再读一遍，两遍不一样的那一格记下另一遍读作的数
    "twice": True,
    # 读图用哪个模型：留空 = llm.yaml 的 vision 段那个
    "model": "",
    # 外形的宽、高（毫米）不在这个范围里的记一笔
    "min_size": 50.0,
    "max_size": 20000.0,
    # 一串分段尺寸加起来与总尺寸差多少毫米以内算对得上
    "chain_tol": 0.5,
    # 抄录表最多收多少条
    "max_seen": 400,
    # 订单文件夹里自动认出要画的手画图（`bll/formats/redraw_detect.py`，2026-12-09）：开不开、一次最多新认几份、交给模型的图多大
    "detect": True,
    "detect_max_files": 20,
    "detect_edge": 1024,
}

PROMPT_FILE = "prompt_sketch_read.md"

#: 会上屏的那几句（`SketchRead.said`）：只说原因
SAID_NO_IMAGE = "没有图可读。"
SAID_BAD_IMAGE = "这张图打不开（格式损坏，或者根本不是图片）。"
SAID_STOPPED = "已停下来了，这一次没有读完。"
SAID_TRUNCATED = "这一次的输出被模型平台按长度截断了，交回来的内容是半截的。"
SAID_NOT_JSON = "模型这次没有按格式回答。"
SAID_NO_OUTLINE = "没从图上读出玻璃的外形尺寸。"
SAID_NO_CONFIG = "读不出模型配置。"
SAID_FAILED = "这张图没读成。"


@dataclass
class SketchRead:
    """读一张草图的结果。"""

    spec: SketchSpec                 # 读不出时是一张空表（`redraw_review.blank()`），绝不是 None
    ok: bool = False                 # 读出了外形（外形里至少有一个数出自图上）
    said: str = ""                   # 这一次没读成的原因（一句，只说原因；读成了是空串）
    flags: list[str] = field(default_factory=list)   # 要注意的（只进日志与回执，不上屏）
    stopped: bool = False


def load_params(overrides: dict | None = None) -> dict:
    from bll.dwg.geom import dwg_params

    return dwg_params("redraw", DEFAULTS, overrides)


# ---------------------------------------------------------------- 把抄下来的一条读成数

#: 数前面的记号：直径、半径的几种写法（这家标准自己的前缀另由 `_Vocab.prefixes` 给）
_SYMBOLS = ("直径", "半径", "孔径", "SR", "φ", "Φ", "ϕ", "Ø", "ø", "⌀", "∅", "R", "r", "D", "d")
_NUMBER = r"\d+(?:\.\d+)?"
_UNIT = r"(?:mm|MM|Mm|㎜|毫米|°|度)"
_BARE_UNIT_RE = re.compile(rf"^({_NUMBER})\s*{_UNIT}$")
#: 千分位写法（「1,200」「12，000」）：逗号前一两位、后面正好三位。「300,300」不算——玻璃没有三百米长的，
#: 那是两个数挤在了一条里
_GROUPED_RE = re.compile(r"(?<![\d,，])\d{1,2}[,，]\d{3}(?![\d,，])")


@functools.lru_cache(maxsize=16)
def _prefixed_re(extra: tuple = ()):
    """「个数 + 记号 + 数 + 单位」那种写法的正则：`4-φ12`、`R80`、`φ12mm`、`2×R50`、`R=80`、`φ12孔`。"""
    more = [str(s).strip() for s in extra if str(s).strip() and not str(s).strip()[-1].isdigit()]
    symbols = sorted({*_SYMBOLS, *more}, key=len, reverse=True)
    alt = "|".join(re.escape(s) for s in symbols)
    return re.compile(rf"^(?:\d{{1,3}}\s*(?:[-－—–xX×*]|个|孔)\s*)?(?:{alt})\s*[=＝:：]?\s*({_NUMBER})"
                      rf"\s*{_UNIT}?\s*(?:通孔|孔|通)?$")


def strip_prefix(text, extra: tuple = ()) -> str:
    """剥掉数前面的记号与个数、后面的单位，交回里面那个数的字：「φ12」「4-φ12」「R80」「1200mm」「90°」。
    个数只在后面跟着直径 / 半径记号时才剥（「4-12」不知道是不是个数，不动）；不是这类写法的原样交回（只去首尾空白）。
    `extra`：这家标准里直径、半径的前缀。千分位的逗号去掉（「1,200」）；别的逗号是两个数挤在了一条里，整条不动。"""
    raw = str(text if text is not None else "").strip()
    joined = _GROUPED_RE.sub(lambda m: re.sub("[,，]", "", m.group(0)), raw)
    if "," in joined or "，" in joined:
        return raw
    s = clean_text(joined)
    m = _prefixed_re(tuple(extra)).match(s) or _BARE_UNIT_RE.match(s)
    return m.group(1) if m else s


def seen_value(text, extra: tuple = ()) -> float | None:
    """抄录表的一条读成数；读不成回 None（不猜）。负数不是尺寸；「300,300」是两个数挤在一条里，不是一个数。"""
    s = strip_prefix(text, extra)
    if "," in s or "，" in s:
        return None
    v = parse_num(s)
    return v if v is not None and v >= 0 else None


# ---------------------------------------------------------------- 这家公司的词表、提示词

@dataclass
class _Vocab:
    """这家公司绘图标准里，模型只许在其中选的那几样。"""

    presets: dict = field(default_factory=dict)       # 五金预设的名字 → 族的键
    orientation: list = field(default_factory=list)   # 朝向说明（分几行写的用「/」接成一句，同 `SketchSpec.front`）
    label_a: str = ""
    label_b: str = ""
    mark_text: str = ""
    prefixes: tuple = ()                              # 直径、半径的前缀


def _vocab(std: dict | None) -> _Vocab:
    from bll.dwg.draw import standard

    d = standard.merged(std if isinstance(std, dict) else None)
    notes = d.get("notes") if isinstance(d.get("notes"), dict) else {}
    hardware = d.get("hardware") if isinstance(d.get("hardware"), dict) else {}
    leader = d.get("leader") if isinstance(d.get("leader"), dict) else {}
    lines: list[str] = []
    for item in notes.get("orientation") or []:
        text = "/".join(str(x) for x in item) if isinstance(item, (list, tuple)) else str(item)
        if text.strip():
            lines.append(text)
    return _Vocab(
        presets={str(name): str((row or {}).get("family") or "") for name, row in hardware.items()
                 if isinstance(row, dict) and str(name).strip()},
        orientation=lines,
        label_a=str(notes.get("label_a") or "").strip(),
        label_b=str(notes.get("label_b") or "").strip(),
        mark_text=str(notes.get("mark_text") or "").strip(),
        prefixes=tuple(str(leader.get(k) or "").strip() for k in ("dia_prefix", "radius_prefix")
                       if str(leader.get(k) or "").strip()),
    )


def _vocab_text(vocab: _Vocab) -> str:
    """提示词尾部：这家公司的词表（提示词文件本身对每家通用，一家的名字与句子只在这里现拼）。"""
    from bll.dwg.draw.hardware import FAMILIES

    lines = ["", "这家公司的词表（下面这几样只在这里面选、原样写，词表里没有的不要自己起）："]
    if vocab.presets:
        lines.append("五金预设（hardware 的 preset）：")
        for name, family in vocab.presets.items():
            fam = FAMILIES.get(family)
            if fam is None:
                lines.append(f"- {name}")
            else:
                lines.append(f"- {name}（{fam.zh}，开在{'角' if fam.where == 'corner' else '边'}上）")
    else:
        lines.append('五金预设：没有。图上画的五金开口 preset 一律写 ""。')
    if vocab.orientation:
        lines.append("朝向说明（front 的 pick 写第几句）：")
        lines += [f"{i}. {line.replace('/', '')}" for i, line in enumerate(vocab.orientation, start=1)]
    else:
        lines.append("朝向说明：没有。不要写 front。")
    if vocab.label_a or vocab.label_b:
        lines.append(f"两片的标签：第一片「{vocab.label_a}」，第二片「{vocab.label_b}」。"
                     "图上的标签和这两个是一个意思时，label_a、label_b 不用写。")
    if vocab.mark_text:
        lines.append(f"图上哪个角写着「{vocab.mark_text}」这个字，mark 就写那个角（BL 左下、BR 右下、TL 左上、TR 右上），"
                     "这个字照样抄进抄录表；没写这个字就不要写 mark。")
    return "\n".join(lines)


#: 提示词文件读不到时的兜底（同一份回答样子，说明短得多）
_FALLBACK_PROMPT = (
    "这是一张手画的玻璃加工草图。把图上每个数、每句字逐个抄进 seen（id、text 原样、kind 是 number 或 text、"
    "box 按比例写的位置、unsure 拿不拿得准），再写结构：outline、holes、cutouts、corners、hardware、frit、pair、lites、front。"
    "结构里凡是数只许写 seen 里的 id，不许直接写数；图上没标的数空着，不要算也不要估。只输出一个 JSON 对象："
    '{"seen": [{"id": "n1", "text": "", "kind": "number", "box": [], "unsure": false}], '
    '"outline": {"kind": "rect", "width": "n1", "height": "n2"}, '
    '"holes": [{"id": "h1", "shape": "round", "dia": "n3", "at": [{"to": "L", "dist": "n4"}, {"to": "B", "dist": "n5"}]}], '
    '"cutouts": [{"on": "B", "shape": "rect", "start": {"to": "L", "dist": "n6"}, "w": "n7", "d": "n8"}], '
    '"corners": [{"at": "TL", "kind": "fillet", "r": "n9"}], "none": ""}'
)


def _prompt(vocab: _Vocab) -> str:
    from bll.config import load_prompt_text

    rules, _where = load_prompt_text(PROMPT_FILE)
    if not rules.strip():
        rules = _FALLBACK_PROMPT
    return rules.strip() + "\n" + _vocab_text(vocab)


# ---------------------------------------------------------------- 图、模型

def _unready(cfg: dict) -> str:
    """视觉模型用不用得上：用得上回空串，用不上回原因（同 `pdf_excel_scan.vision_unready` 那几句；这里认调用方给的配置）。"""
    if cfg.get("mock"):
        return "现在是演示模式，不调视觉模型。"
    seg = cfg.get("vision") or {}
    if not str(seg.get("base_url") or "").strip() or not str(seg.get("model") or "").strip():
        return "视觉模型没有配置。"
    key = str(seg.get("api_key") or "")
    if not key or key.startswith("TODO"):
        return "视觉模型没有配密钥。"
    return ""


def _image_bytes(item) -> bytes:
    """一张图（本机路径或字节）→ 交给模型的字节：只收 JPEG / PNG（别的格式转成 PNG），照 EXIF 摆正。
    同 `content._read_image` 的做法；打不开就抛。"""
    if isinstance(item, (bytes, bytearray, memoryview)):
        data = bytes(item)
    else:
        data = Path(str(item)).read_bytes()
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as im:
        if im.format not in ("JPEG", "PNG"):
            buf = io.BytesIO()
            ImageOps.exif_transpose(im).convert("RGB").save(buf, format="PNG")
            data = buf.getvalue()
    from bll.formats.auto_orient import exif_upright

    return exif_upright(data)


def _image_limits() -> tuple[int, int]:
    """喂视觉模型前的最长边与 JPEG 质量：`formats.yaml` 的 `image` 段（同 `ai_convert._ask_vision_x`，缺省 2560 / 90）。"""
    try:
        from bll.config import load_formats_config

        icfg = (load_formats_config() or {}).get("image") or {}
        return int(icfg.get("max_edge", 2560)), int(icfg.get("jpeg_quality", 90))
    except Exception:  # noqa: BLE001 - 配置读不了照缺省
        return 2560, 90


def _ask(prompt: str, uris: list[str], *, cfg: dict, model: str = "", progress=None,
         should_stop=None) -> tuple[dict | None, str, bool]:
    """问一次视觉模型。回 (答的 JSON, 没成的原因, 是不是按了停止)。**会打网**——测试打桩的就是这一个。
    一律流式（非流式时超时盖住的是整次生成）；截断与「没按格式回答」分开说。"""
    from bll.ai.llm_client import LlmError, attach_images, chat, extract_json_object

    received = [0]

    def _cb(piece: str) -> None:
        received[0] += len(piece)
        if progress is not None:
            progress(received[0])

    try:
        messages = attach_images([{"role": "user", "content": prompt}], uris)
        result = chat(messages, cfg=cfg, use_vision=True, json_mode=True, temperature=0.0, stream_cb=_cb,
                      thinking=False, should_stop=should_stop, model=model)
    except LlmError as exc:
        return None, str(exc), False
    if result.stopped:
        return None, SAID_STOPPED, True
    if result.truncated:
        log.warning("sketch_read：输出被截断（%d 字）", len(result.content))
        return None, SAID_TRUNCATED, False
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        log.warning("sketch_read：输出不是 JSON：%r", result.content[:300])
        return None, SAID_NOT_JSON, False
    return obj, "", False


def _wants_stop(should_stop) -> bool:
    try:
        return bool(should_stop is not None and should_stop())
    except Exception:  # noqa: BLE001 - 回调坏了按不停算
        return False


def _ask_second(prompt: str, uris: list[str], *, cfg: dict, model: str, others: list[str],
                should_stop) -> tuple[dict | None, str]:
    """另一遍：按先后试第二个模型；都没成（不算按了停止）照第一遍的模型再读一遍（同 `ai_form._ask_second`）。
    模型服务说没开通 / 没有这个模型的记下来（`twice.mark_unavailable`）。回 (答的 JSON, 没成的原因——几个都写)。"""
    from bll.formats import twice

    whys: list[str] = []
    for name in others:
        obj, err, stopped = _ask(prompt, uris, cfg=cfg, model=name, should_stop=should_stop)
        if obj is not None or stopped or _wants_stop(should_stop):
            return obj, "；".join(whys)
        whys.append(f"{name}：{err}")
        twice.mark_unavailable(name, err)
        log.warning("sketch_read：另一遍 %s 没成：%s", name, err)
    obj, err, _stopped = _ask(prompt, uris, cfg=cfg, model=model, should_stop=should_stop)
    if obj is None and err:
        whys.append(err)
    return obj, "；".join(whys)


def _ask_both(prompt: str, uris: list[str], *, cfg: dict, model: str, others: list[str], progress,
              should_stop):
    """第一遍；`others` 非空时另起一遍并着读（墙上时间不变，同 `ai_form._ask_both`）。
    回 (第一遍的 (JSON, 原因, 停没停), 另一遍的 (JSON, 原因) 或 None)。进度只报第一遍的。"""
    if not others:
        return _ask(prompt, uris, cfg=cfg, model=model, progress=progress, should_stop=should_stop), None
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="sketch") as pool:
        later = pool.submit(_ask_second, prompt, uris, cfg=cfg, model=model, others=others, should_stop=should_stop)
        first = _ask(prompt, uris, cfg=cfg, model=model, progress=progress, should_stop=should_stop)
        try:
            second = later.result()
        except Exception:  # noqa: BLE001 - 另一遍出错只是没得比，不该让这一次读图失败
            log.exception("sketch_read：另一遍出错")
            second = (None, "另一遍出错了")
    return first, second


def _second_models(cfg: dict, params: dict, first_model: str) -> list[str]:
    """另一遍用哪几个模型（按先后试）；空 = 不读第二遍。"""
    if params["twice"] is not True:
        return []
    try:
        from bll.formats import twice

        own = first_model or str((cfg.get("vision") or {}).get("model") or "").strip()
        return [name for name in twice.second_models(cfg, vision=True) if name and name != own]
    except Exception:  # noqa: BLE001 - 读不出就只读一遍
        return []


# ---------------------------------------------------------------- 抄录表

def _box(raw) -> list[float]:
    """位置框只收 0～1 的比例、左上到右下；别的写法（像素、千分比）不猜，记成没有。"""
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return []
    try:
        x0, y0, x1, y1 = (float(v) for v in raw)
    except (TypeError, ValueError):
        return []
    if any(isinstance(v, bool) for v in raw) or not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        return []
    return [round(v, 4) for v in (x0, y0, x1, y1)]


class _Table:
    """抄录表：编号 → 那一条。结构里的数、字都从这里过（文件头「程序只从抄录表取数」）。"""

    def __init__(self, raw, prefixes: tuple, flags: list[str], limit: int) -> None:
        self.items: list[Seen] = []
        self._by_id: dict[str, Seen] = {}
        self._prefixes = prefixes
        self._flags = flags
        for k, row in enumerate(raw if isinstance(raw, list) else [], start=1):
            if not isinstance(row, dict) or isinstance(row.get("text"), bool):
                continue
            text = cell_text(row.get("text"))
            if not text:
                continue
            if len(self.items) >= limit:
                flags.append(f"抄录表超过 {limit} 条，后面的没有收")
                break
            sid = str(row.get("id") or "").strip()
            # 纯数字的编号不收：结构里的「12」就分不出是编号还是直接写的数
            if not sid or sid.lower() in self._by_id or parse_num(sid) is not None:
                new = f"s{k}"
                while new in self._by_id:
                    new += "a"
                if sid:
                    flags.append(f"抄录表里的编号「{sid}」重了或是纯数字，这一条另记成「{new}」")
                sid = new
            kind = str(row.get("kind") or "").strip().lower()
            if kind not in ("number", "text"):
                kind = "number" if seen_value(text, prefixes) is not None else "text"
            item = Seen(id=sid, text=text, kind=kind, box=_box(row.get("box")), unsure=row.get("unsure") is True)
            self.items.append(item)
            self._by_id[sid.lower()] = item

    def peek(self, token) -> Seen | None:
        """编号对应的那一条（不记成用过）；不是编号回 None。"""
        if isinstance(token, dict):
            token = token.get("ref")
        if not isinstance(token, str):
            return None
        return self._by_id.get(token.strip().lower())

    def value(self, token) -> float | None:
        item = self.peek(token)
        return seen_value(item.text, self._prefixes) if item is not None else None

    def num(self, token, what: str) -> Num:
        """结构里的一格 → 数。只认抄录表的编号；别的都是「未提供」，原因进 flags。"""
        if isinstance(token, dict):                      # {"ref": "n3"} 这种包了一层的也认
            token = token.get("ref")
        if token is None or isinstance(token, bool) or (isinstance(token, str) and not token.strip()):
            return Num()
        if isinstance(token, (int, float)):
            self._flags.append(f"{what}：结构里直接写了数 {fmt_num(token)}，没有采用")
            return Num()
        key = str(token).strip()
        item = self._by_id.get(key.lower())
        if item is None:
            if seen_value(key, self._prefixes) is not None:
                self._flags.append(f"{what}：结构里直接写了数 {key}，没有采用")
            else:
                self._flags.append(f"{what}：抄录表里没有「{key}」")
            return Num()
        v = seen_value(item.text, self._prefixes)
        if v is None:
            self._flags.append(f"{what}：抄录表里的「{item.id}」不是一个数（{item.text}）")
            return Num()
        item.used = True
        return Num(v=v, src="sketch", review=True, ref=item.id)

    def txt(self, token, what: str) -> Txt:
        """结构里的一句字 → 抄录表那一条的原文。只认编号。"""
        if isinstance(token, dict):
            token = token.get("ref")
        if token is None or isinstance(token, bool) or (isinstance(token, str) and not token.strip()):
            return Txt()
        item = self.peek(token)
        if item is None:
            self._flags.append(f"{what}：抄录表里没有「{token}」（结构里的字只认抄录表的编号）")
            return Txt()
        item.used = True
        return Txt(v=item.text, src="sketch", review=True, ref=item.id)


# ---------------------------------------------------------------- 边、角的叫法

_EDGE_WORDS = {"左": "L", "右": "R", "上": "T", "下": "B", "起点": "START", "终点": "END"}
_CORNER_WORDS = {"BL": "BL", "LB": "BL", "BR": "BR", "RB": "BR", "TR": "TR", "RT": "TR", "TL": "TL", "LT": "TL",
                 "左下": "BL", "右下": "BR", "右上": "TR", "左上": "TL"}
_DIRS = {"left": "left", "right": "right", "up": "up", "down": "down",
         "左": "left", "右": "right", "上": "up", "下": "down"}
_HOLE_SHAPES = ("round", "rect", "countersunk")
_SHAPE_ZH = {"rect": "矩形", "quad": "四边形", "points": "多边形"}
#: 圆弧玻璃弯的那几个量（确认窗「外形」那一组里各有一行）
_BEND_KEYS = (("radius", "半径"), ("arc_len", "弧长"), ("angle", "角度"), ("chord", "弦长"), ("rise", "拱高"),
              ("straight_a", "直段一"), ("straight_b", "直段二"), ("thickness", "厚度"))
_LITE_SIDES = {"inner": "inner", "outer": "outer", "室内": "inner", "室外": "outer"}
_MARK_CORNERS = ("BL", "BR", "TL", "TR")
_ID_RE = re.compile(r"[A-Za-z0-9_]{1,12}")
_PUNCT_RE = re.compile(r"[\s，。、：；,.;:!！?？()（）/\\\-—]+")


def _edge_token(raw) -> str:
    s = str(raw if raw is not None else "").strip()
    if s[-1:] in ("边", "端"):
        s = s[:-1]
    return _EDGE_WORDS.get(s, s.upper())


def _corner_token(raw) -> str:
    s = str(raw if raw is not None else "").strip()
    if s[-1:] == "角":
        s = s[:-1]
    return _CORNER_WORDS.get(s.upper(), s.upper())


def _same_words(a: str, b: str) -> bool:
    """两句字是不是同一句（不看空白与标点、不分大小写）。"""
    ka, kb = (_PUNCT_RE.sub("", str(x or "")).casefold() for x in (a, b))
    return bool(ka) and ka == kb


@dataclass
class _Shape:
    """这张图上能开口、能当基准的边与角（同确认窗 `redraw_review` 给人选的那几样，用例钉着两边相等）。"""

    rect: bool = True
    n: int = 4

    @classmethod
    def of(cls, outline: Outline) -> "_Shape":
        if outline.kind == "quad":
            return cls(False, 4)
        if outline.kind == "points":
            return cls(False, len(outline.points))
        return cls(True, 4)

    @property
    def own_edges(self) -> list[str]:
        """玻璃自己的边（开口、五金开在这上面）。"""
        return list(RECT_EDGES) if self.rect else [f"E{i}" for i in range(1, self.n + 1)]

    @property
    def ref_edges(self) -> list[str]:
        """能当孔的基准的边：矩形四条；异形是外接框的四条加每一条边。"""
        return list(RECT_EDGES) + ([] if self.rect else [f"E{i}" for i in range(1, self.n + 1)])

    @property
    def corners(self) -> list[str]:
        return list(RECT_CORNERS) if self.rect else [f"V{i}" for i in range(1, self.n + 1)]

    def ends(self, on: str) -> list[str]:
        """边上的开口从哪一头量起。"""
        if not self.rect:
            return ["START", "END"]
        if on in ("B", "T"):
            return ["L", "R"]
        if on in ("L", "R"):
            return ["B", "T"]
        return []


# ---------------------------------------------------------------- 结构 → 参数

def _rows(raw) -> list[dict]:
    return [x for x in (raw if isinstance(raw, list) else []) if isinstance(x, dict)]


def _given(token) -> bool:
    return token is not None and token != "" and token != {}


def _on_edge(token) -> bool:
    """顶点「贴在那条框边上」的写法：`edge`（写成 0 也认）。"""
    if isinstance(token, bool):
        return False
    if isinstance(token, (int, float)):
        return token == 0
    return isinstance(token, str) and token.strip().lower() in ("edge", "贴边", "0")


class _Reader:
    """把模型说的结构解成 `SketchSpec` 的各个部分。数只经 `_Table.num`，词只认 `_Vocab`。"""

    def __init__(self, table: _Table, vocab: _Vocab, flags: list[str]) -> None:
        self.t = table
        self.vocab = vocab
        self.flags = flags

    # ---- 外形

    def outline(self, raw) -> Outline:
        o = raw if isinstance(raw, dict) else {}
        kind = str(o.get("kind") or "rect").strip().lower()
        if kind not in ("rect", "points", "quad"):
            # 图型那个词认不出：照它给了什么认（给了顶点就是多边形、给了四条边长就是四边形），都没给按矩形读
            guess = "points" if _rows(o.get("points")) else "quad" if isinstance(o.get("sides"), list) and o["sides"] else "rect"
            self.flags.append(f"外形的图型「{kind}」认不出，按{_SHAPE_ZH[guess]}读")
            kind = guess
        t = self.t
        if kind == "quad":
            sides = o.get("sides") if isinstance(o.get("sides"), list) else []
            if len(sides) > 4:
                self.flags.append(f"四边形写了 {len(sides)} 条边长，只用前四条")
            names = ("下边长", "右边长", "上边长", "左边长")
            return Outline(kind="quad",
                           sides=[t.num(sides[i] if i < len(sides) else None, names[i]) for i in range(4)],
                           diag=t.num(o.get("diag"), "对角线（左下到右上）"),
                           diag2=t.num(o.get("diag2"), "对角线（右下到左上）"))
        out = Outline(kind=kind, width=t.num(o.get("width"), "宽"), height=t.num(o.get("height"), "高"))
        if kind != "points":
            return out
        for i, p in enumerate(_rows(o.get("points")), start=1):
            out.points.append(Vertex(x=self._vertex_ref(p.get("x"), ("L", "R"), f"顶点 {i} 的横向位置"),
                                     y=self._vertex_ref(p.get("y"), ("B", "T"), f"顶点 {i} 的竖向位置")))
        if len(out.points) < 3:
            self.flags.append(f"异形只写了 {len(out.points)} 个顶点")
        for a in _rows(o.get("arcs")):
            edge = a.get("edge")
            if isinstance(edge, str) and edge.strip().upper().startswith("E"):
                edge = edge.strip()[1:]
            index = parse_num(edge)
            if index is None or index != int(index) or not 1 <= int(index) <= len(out.points):
                self.flags.append(f"弧边写的是第几条边认不出（{a.get('edge')}），没有收")
                continue
            i = int(index)
            out.arcs.append(EdgeArc(edge=i, radius=t.num(a.get("radius"), f"第 {i} 条边的半径"),
                                    bulge="in" if str(a.get("bulge") or "").strip().lower() == "in" else "out",
                                    arc_len=t.num(a.get("arc_len"), f"第 {i} 条边的弧长")))
        return out

    def _vertex_ref(self, raw, allowed: tuple, what: str) -> Ref:
        d = raw if isinstance(raw, dict) else {}
        to = _edge_token(d.get("to"))
        if to not in allowed:
            # 从哪条边量的都认不出：数不放（放在猜的那条边下面就是另一个位置），基准先摆第一条等人定
            if _given(d.get("to")) or _given(d.get("dist")):
                self.flags.append(f"{what}：基准「{d.get('to')}」认不出，这一格空着")
            return Ref(to=allowed[0])
        if _on_edge(d.get("dist")):
            return Ref(to=to, dist=Num(v=0.0, src="sketch", review=True))
        return Ref(to=to, dist=self.t.num(d.get("dist"), what))

    # ---- 两片、彩釉带

    def pair(self, raw) -> Pair | None:
        if not isinstance(raw, dict) or not raw:
            return None
        kind = str(raw.get("kind") or "").strip().lower()
        if kind not in ("ab", "big_small"):
            self.flags.append(f"两片的画法「{kind}」认不出，没有收")
            return None
        pair = Pair(kind=kind)
        if kind == "ab":
            pair.label_a = self._label(raw.get("label_a"), self.vocab.label_a, "第一片的标签")
            pair.label_b = self._label(raw.get("label_b"), self.vocab.label_b, "第二片的标签")
        else:
            for key, zh in (("step_left", "左边"), ("step_right", "右边"), ("step_top", "上边"), ("step_bottom", "下边")):
                setattr(pair, key, self.t.num(raw.get(key), f"小片{zh}缩进"))
        return pair

    def _label(self, token, standard_label: str, what: str) -> Txt:
        txt = self.t.txt(token, what)
        # 图上写的就是标准里那个标签：空着 = 照标准（`Pair.label_a` 的口径）
        return Txt() if txt.v and _same_words(txt.v, standard_label) else txt

    def frit(self, raw, two: bool) -> Frit | None:
        keys = (("left", "左边"), ("right", "右边"), ("top", "上边"), ("bottom", "下边"))
        if not isinstance(raw, dict) or not any(_given(raw.get(k)) for k, _zh in keys):
            return None
        frit = Frit(panes=self._panes(raw.get("panes"), two))
        for key, zh in keys:
            setattr(frit, key, self.t.num(raw.get(key), f"彩釉带{zh}的宽"))
        return frit

    def bend(self, raw) -> Bend:
        """圆弧玻璃弯的那几个量：图上标了哪几样收哪几样，其余由引擎算（`draw.bent.solve`）。"""
        b = raw if isinstance(raw, dict) else {}
        bend = Bend()
        for key, zh in _BEND_KEYS:
            setattr(bend, key, self.t.num(b.get(key), f"弯的{zh}"))
        return bend

    def lites(self, raw) -> list[Lite]:
        """分面示意里的几片（从室内排到室外）。规格那行字只认抄录表的；一片的规格都没指到图上的字，整个不收。"""
        out: list[Lite] = []
        for k, row in enumerate(_rows(raw), start=1):
            side = _LITE_SIDES.get(str(row.get("side") or "").strip().lower(), "")
            out.append(Lite(side=side, text=self.t.txt(row.get("text"), f"分面示意第 {k} 片的规格")))
        if out and not any(lite.text.v for lite in out):
            self.flags.append("分面示意里没有一片的规格指到抄录表里的字，没有收")
            return []
        return out

    @staticmethod
    def _panes(raw, two: bool) -> str:
        s = str(raw if raw is not None else "").strip().upper()
        return s if two and s in ("A", "B") else ""

    # ---- 孔

    def holes(self, raw, shape: _Shape, two: bool) -> list[Hole]:
        rows = _rows(raw)
        # 每个孔一个不重样的名字。模型自己起的先占着（别的孔对它定位靠的就是这个名字），没起、起重了的另起
        taken: set[str] = set()
        ids: list[str] = []
        for h in rows:
            hid = str(h.get("id") or "").strip()
            mine = bool(_ID_RE.fullmatch(hid)) and hid.lower() not in taken
            ids.append(hid if mine else "")
            if mine:
                taken.add(hid.lower())
        for k, hid in enumerate(ids, start=1):
            if not hid:
                hid = f"h{k}"
                while hid.lower() in taken:
                    hid += "a"
                ids[k - 1] = hid
                taken.add(hid.lower())
        known = {x.lower(): x for x in ids}
        out: list[Hole] = []
        for k, (h, hid) in enumerate(zip(rows, ids), start=1):
            what = f"第 {k} 个孔"
            kind = str(h.get("shape") or "round").strip().lower()
            if kind not in _HOLE_SHAPES:
                self.flags.append(f"{what}的形状「{kind}」认不出，按圆孔读")
                kind = "round"
            hole = Hole(id=hid, shape=kind, panes=self._panes(h.get("panes"), two))
            if kind == "rect":
                hole.w, hole.h = self.t.num(h.get("w"), f"{what}的宽"), self.t.num(h.get("h"), f"{what}的高")
            else:
                hole.dia = self.t.num(h.get("dia"), f"{what}的孔径")
                if kind == "countersunk":
                    hole.dia_big = self.t.num(h.get("dia_big"), f"{what}大口的直径")
                if two:
                    hole.dia_b = self.t.num(h.get("dia_b"), f"{what}第二片的孔径")
            at = _rows(h.get("at"))
            if len(at) > 2:
                self.flags.append(f"{what}写了 {len(at)} 条定位，只用前两条")
            hole.at = [self._hole_ref(r, shape, known, hid, what) for r in at[:2]]
            # 不够两条的补上空着的基准：确认窗里才有那一行可填
            if not hole.at:
                hole.at = [Ref(to="L"), Ref(to="B")]
            elif len(hole.at) == 1:
                first = hole.at[0]
                across = first.to in ("L", "R") or first.dir in ("left", "right")
                along = first.to in ("B", "T") or first.dir in ("up", "down")
                hole.at.append(Ref(to="B" if across else "L" if along else ""))
            out.append(hole)
        return out

    def _hole_ref(self, r: dict, shape: _Shape, known: dict, own_id: str, what: str) -> Ref:
        raw_to = str(r.get("to") or "").strip()
        ref = Ref(dist=self.t.num(r.get("dist"), f"{what}的定位"))
        if raw_to.lower().startswith("hole:"):
            target = known.get(raw_to.split(":", 1)[1].strip().lower())
            way = _DIRS.get(str(r.get("dir") or "").strip().lower(), "")
            if target is None or target == own_id:
                self.flags.append(f"{what}对着定位的那个孔「{raw_to}」认不出，基准空着")
            elif not way:
                self.flags.append(f"{what}对另一个孔定位，没写在它的哪一边，基准空着")
            else:
                ref.to, ref.dir = f"hole:{target}", way
            return ref
        to = _edge_token(raw_to)
        if to in shape.ref_edges:
            ref.to = to
        else:
            self.flags.append(f"{what}的基准「{raw_to}」认不出，基准空着")
        return ref

    # ---- 开口、圆角、五金

    def _where(self, raw, shape: _Shape, what: str) -> str:
        """开在哪条边或哪个角；认不出回空串（确认窗里等人选）。"""
        corner, edge = _corner_token(raw), _edge_token(raw)
        if corner in shape.corners:
            return corner
        if edge in shape.own_edges:
            return edge
        self.flags.append(f"{what}开在「{raw}」认不出，位置空着")
        return ""

    def _start(self, raw, shape: _Shape, on: str, what: str) -> Ref:
        """边上的开口离哪一端多少。端认不出就空着（数留着）；模型没写这一条就摆第一端等人填（同确认窗「加开口」）。"""
        d = raw if isinstance(raw, dict) else {}
        ends = shape.ends(on)
        ref = Ref(dist=self.t.num(d.get("dist"), f"{what}离边端"))
        to = _edge_token(d.get("to"))
        if to in ends:
            ref.to = to
        elif _given(d.get("to")) or ref.dist.given:
            if ends:
                self.flags.append(f"{what}从哪一端量起认不出（{d.get('to') or '没写'}），基准空着")
        elif ends:
            ref.to = ends[0]
        return ref

    def cutouts(self, raw, shape: _Shape, two: bool) -> list[Cutout]:
        out: list[Cutout] = []
        for k, c in enumerate(_rows(raw), start=1):
            what = f"第 {k} 处开口"
            on = self._where(c.get("on"), shape, what)
            corner = on in shape.corners
            arc = not corner and str(c.get("shape") or "").strip().lower() == "arc"
            cut = Cutout(on=on, shape="arc" if arc else "rect", panes=self._panes(c.get("panes"), two),
                         w=self.t.num(c.get("w"), f"{what}的宽"), d=self.t.num(c.get("d"), f"{what}的深"))
            if not arc:
                cut.inner_r = self.t.num(c.get("inner_r"), f"{what}阴角的圆角半径")
            if not corner:
                cut.start = self._start(c.get("start"), shape, on, what)
            out.append(cut)
        return out

    def corners(self, raw, shape: _Shape, two: bool) -> list[Corner]:
        out: list[Corner] = []
        for k, c in enumerate(_rows(raw), start=1):
            what = f"第 {k} 处圆角"
            at = _corner_token(c.get("at"))
            if at not in shape.corners:
                self.flags.append(f"{what}在哪个角认不出（{c.get('at')}），位置空着")
                at = ""
            chamfer = str(c.get("kind") or "").strip().lower() == "chamfer"
            item = Corner(at=at, kind="chamfer" if chamfer else "fillet", panes=self._panes(c.get("panes"), two))
            if chamfer:
                item.a = self.t.num(c.get("a"), f"{what}沿水平边切")
                item.b = self.t.num(c.get("b"), f"{what}沿竖直边切")
            else:
                item.r = self.t.num(c.get("r"), f"{what}的半径")
            out.append(item)
        return out

    def _preset(self, name: str) -> str:
        if name in self.vocab.presets:
            return name
        return next((p for p in self.vocab.presets if _same_words(p, name)), "")

    def hardware(self, raw, shape: _Shape, two: bool) -> list[Hardware]:
        from bll.dwg.draw.hardware import FAMILIES

        out: list[Hardware] = []
        for k, h in enumerate(_rows(raw), start=1):
            what = f"第 {k} 处五金开口"
            name = str(h.get("preset") or "").strip()
            preset = self._preset(name)
            if not preset:
                self.flags.append(f"{what}：这家的五金预设里没有「{name}」，预设空着" if name
                                  else f"{what}没写用哪个预设，预设空着")
            fam = FAMILIES.get(self.vocab.presets.get(preset, ""))
            item = Hardware(preset=preset, panes=self._panes(h.get("panes"), two))
            on = self._where(h.get("on"), shape, what)
            if fam is not None and (on in shape.corners) != (fam.where == "corner") and on:
                self.flags.append(f"{what}：「{preset}」开在{'角' if fam.where == 'corner' else '边'}上，"
                                  f"图上读的是「{on}」，位置空着")
                on = ""
            item.on = on
            at_corner = fam.where == "corner" if fam is not None else on in shape.corners
            if at_corner:
                item.along = "v" if str(h.get("along") or "").strip().lower() == "v" else ""
            else:
                item.start = self._start(h.get("start"), shape, on, what)
            out.append(item)
        return out

    # ---- 图上的字

    def front(self, raw) -> Txt:
        """朝向说明：要指到图上抄下来的那句字（`ref`），并且只认这家词表里的一句
        （`pick` 第几句 / `say` 那一句 / 图上那句字本身就是词表里的）。没指到图上的字的不收——图上没写的说明不许凭空多出来。"""
        if not _given(raw):
            return Txt()
        d = raw if isinstance(raw, dict) else {"ref": raw}
        lines = self.vocab.orientation
        item = self.t.peek(d.get("ref"))
        if item is None:
            if _given(d.get("ref")) or _given(d.get("say")):
                self.flags.append("朝向说明没有指到抄录表里的哪一句字，空着")
            return Txt()
        line = ""
        pick = parse_num(d.get("pick"))
        if pick is not None and pick == int(pick) and 1 <= int(pick) <= len(lines):
            line = lines[int(pick) - 1]
        for candidate in (d.get("say"), item.text):
            if not line and candidate:
                line = next((x for x in lines if _same_words(x, str(candidate))), "")
        if not line:
            self.flags.append(f"图上的朝向说明「{item.text}」在这家的词表里没有对得上的一句，空着")
            return Txt()
        item.used = True
        return Txt(v=line, src="sketch", review=True, ref=item.id)

    def mark(self, raw) -> str:
        """「标」写在哪个角：抄录表里得真有那个字（这一格没有待核的状态，没凭据的不收）。"""
        word = self.vocab.mark_text
        if not _given(raw) or not word:
            return ""
        corner = _corner_token(raw)
        item = next((s for s in self.t.items if _same_words(s.text, word)), None)
        if corner not in _MARK_CORNERS or item is None:
            self.flags.append(f"「{word}」写在哪个角没有收（{raw}）：" + ("角认不出" if item is not None else "抄录表里没有这个字"))
            return ""
        item.used = True
        return corner


@dataclass
class _Draft:
    spec: SketchSpec
    table: _Table
    chains: list


def _build(obj: dict, vocab: _Vocab, params: dict, flags: list[str]) -> _Draft:
    """模型的一份回答 → 参数。结构可以平铺在顶层，也可以包在 `structure` / `spec` 里。"""
    body = next((obj[k] for k in ("structure", "spec") if isinstance(obj.get(k), dict)), obj)
    seen = obj.get("seen") if isinstance(obj.get("seen"), list) else body.get("seen")
    table = _Table(seen, vocab.prefixes, flags, int(params["max_seen"]))
    reader = _Reader(table, vocab, flags)
    spec = SketchSpec()
    raw_outline = body.get("outline") if isinstance(body.get("outline"), dict) else {}
    arc = str(raw_outline.get("kind") or "").strip().lower() == "arc"
    if arc:
        # 圆弧玻璃（直加弯）：立面是展开的矩形，宽由弯的那几个量算，这里只收高（同确认窗换成这种图型时的摆法）
        spec.kind = "arc_straight"
        spec.outline = Outline(kind="rect", height=table.num(raw_outline.get("height"), "高"))
        spec.bend = reader.bend(raw_outline.get("bend") if isinstance(raw_outline.get("bend"), dict)
                                else body.get("bend"))
    else:
        spec.outline = reader.outline(raw_outline)
        spec.kind = "rect" if spec.outline.kind == "rect" else "polygon"
    shape = _Shape.of(spec.outline)
    spec.pair = reader.pair(body.get("pair"))
    two = spec.pair is not None and spec.pair.kind == "ab"
    spec.holes = reader.holes(body.get("holes"), shape, two)
    spec.cutouts = reader.cutouts(body.get("cutouts"), shape, two)
    spec.corners = reader.corners(body.get("corners"), shape, two)
    spec.hardware = reader.hardware(body.get("hardware"), shape, two)
    spec.frit = reader.frit(body.get("frit"), two)
    spec.lites = reader.lites(body.get("lites"))
    if spec.lites:
        spec.cavity = body.get("cavity") is True
        if not arc and body.get("curved") is True:
            spec.bend = Bend()                                # 示意里画成弯的（确认窗「画成：弯的」那一格）
    spec.front = reader.front(body.get("front"))
    spec.mark = reader.mark(body.get("mark"))
    spec.seen = table.items
    none = str(body.get("none") or "").strip()
    if none:
        flags.append(f"图上的情况：{none[:120]}")
    chains = body.get("chains") if isinstance(body.get("chains"), list) else []
    return _Draft(spec, table, chains)


def _has_outline(spec: SketchSpec) -> bool:
    """外形里有没有出自图上的数（贴边的 0 不算）。"""
    o = spec.outline
    nums = [o.width, o.height, o.diag, o.diag2, *o.sides]
    nums += [r.dist for v in o.points for r in (v.x, v.y)]
    if spec.kind == "arc_straight" and spec.bend is not None:
        nums += [getattr(spec.bend, key) for key, _zh in _BEND_KEYS]
    return any(n.given and n.ref for n in nums)


# ---------------------------------------------------------------- 两遍对齐

def _ref_sig(ref: Ref) -> str:
    """一条定位说的是「离谁」：两遍给孔起的 id 可以不一样，对孔定位的只看方向。"""
    to = str(ref.to or "")
    return f"hole|{ref.dir}" if to.lower().startswith("hole:") else to.upper()


def _nums(obj, path: str = ""):
    """一样东西里的每个数与它的路径（同确认窗那张表的路径写法）。定位的那一格路径里带着基准、不带先后：
    两遍从不同的边量的不是同一格，同一个孔的两条定位谁先谁后也不算不一样。"""
    if isinstance(obj, Num):
        yield path, obj
    elif isinstance(obj, Ref):
        yield f"{path}@{_ref_sig(obj)}", obj.dist
    elif isinstance(obj, (list, tuple)):
        for i, x in enumerate(obj):
            yield from _nums(x, path if isinstance(x, Ref) else f"{path}[{i}]")
    elif isinstance(obj, dict):
        for key, x in obj.items():
            yield from _nums(x, f"{path}.{key}" if path else str(key))
    elif isinstance(obj, BaseModel):
        for name in type(obj).model_fields:
            if name != "seen":
                yield from _nums(getattr(obj, name), f"{path}.{name}" if path else name)


def _pair_up(mine: list, theirs: list, sig) -> list:
    """第一遍的每一样配上另一遍里签名相同的那一样（同签名的按先后配）；配不上的是 None。"""
    left = list(theirs)
    out = []
    for item in mine:
        j = next((k for k, other in enumerate(left) if other is not None and sig(other) == sig(item)), None)
        out.append(left[j] if j is not None else None)
        if j is not None:
            left[j] = None
    return out


#: 一样一样配对的几类：(字段, 名字, 签名)。孔按「从哪两条基准定位」认、开口按开在哪、圆角按哪个角、五金按预设与位置
_LISTS = (
    ("holes", "孔", lambda h: frozenset(_ref_sig(r) for r in h.at)),
    ("cutouts", "开口", lambda c: c.on),
    ("corners", "圆角", lambda c: c.at),
    ("hardware", "五金开口", lambda h: (h.preset, h.on)),
)


def _compare(first: SketchSpec, second: SketchSpec, flags: list[str]) -> None:
    """两遍对齐：值不一样的那一格保留第一遍的值，`other` 记另一遍读作的数（照旧待核）；别的出入只记 flags。"""
    diffs: list[str] = []

    def cells(a, b, base: str) -> None:
        theirs = dict(_nums(b))
        for path, num in _nums(a):
            other = theirs.get(path)
            if other is None or other.v is None:
                continue
            where = f"{base}.{path}" if base and path and not path.startswith("@") else f"{base}{path}"
            if num.v is None:
                num.other, num.review = fmt_num(other.v), True
                diffs.append(f"{where}：第一遍没读出，另一遍读作 {num.other}")
            elif abs(num.v - other.v) > 1e-6:
                num.other = fmt_num(other.v)
                diffs.append(f"{where}：{fmt_num(num.v)} 对 {num.other}")

    if first.outline.kind != second.outline.kind:
        flags.append(f"另一遍把外形读成了另一种图型（{first.outline.kind} 对 {second.outline.kind}），外形没有比")
    else:
        if len(first.outline.points) != len(second.outline.points):
            flags.append(f"两遍读出的顶点数不一样（{len(first.outline.points)} 对 {len(second.outline.points)}）")
        cells(first.outline, second.outline, "outline")
    for name, zh, sig in _LISTS:
        mine, theirs = getattr(first, name), getattr(second, name)
        paired = _pair_up(mine, theirs, sig)
        for i, (a, b) in enumerate(zip(mine, paired)):
            if b is not None:
                cells(a, b, f"{name}[{i}]")
        matched = sum(1 for b in paired if b is not None)
        if matched != len(mine) or matched != len(theirs):
            flags.append(f"{zh}：第一遍 {len(mine)} 处、另一遍 {len(theirs)} 处，对得上 {matched} 处")
    for name, zh in (("frit", "彩釉带"), ("pair", "两片"), ("bend", "弯的那几个量")):
        a, b = getattr(first, name), getattr(second, name)
        if a is not None and b is not None:
            cells(a, b, name)
        elif (a is None) != (b is None):
            flags.append(f"{zh}：只有{'第一遍' if a is not None else '另一遍'}读出来了")
    if first.kind != second.kind and first.outline.kind == second.outline.kind:
        flags.append(f"另一遍把图型读成了另一种（{first.kind} 对 {second.kind}）")
    if [x.text.v for x in first.lites] != [x.text.v for x in second.lites]:
        flags.append(f"分面示意两遍读得不一样（{len(first.lites)} 片对 {len(second.lites)} 片，或者规格那行字不一样）")
    if first.front.v != second.front.v:
        flags.append(f"朝向说明两遍读得不一样（「{first.front.v}」对「{second.front.v}」）")
    if first.mark != second.mark:
        flags.append(f"写在哪个角两遍读得不一样（{first.mark or '没写'} 对 {second.mark or '没写'}）")
    if diffs:
        flags.append(f"两遍有 {len(diffs)} 格读得不一样：" + "；".join(diffs))


# ---------------------------------------------------------------- 确定性校验

def _arc_len_on(a, b, radius: float) -> float | None:
    """从 a 到 b、这个半径的劣弧有多长；弦比直径还长回 None。"""
    import math

    chord = math.hypot(b[0] - a[0], b[1] - a[1])
    if radius <= 0 or chord <= 0 or chord > 2.0 * radius:
        return None
    return 2.0 * radius * math.asin(min(1.0, chord / (2.0 * radius)))


def _settle_arc_edges(spec: SketchSpec, flags: list[str]) -> None:
    """弧边落在第几条边：图上另写了弧长的，拿弧长核一遍（2026-12-02 真跑照出来的：模型把弧放到了旁边那条边上）。

    「第几条边」是模型数出来的序号，最容易数错；半径与弧长是图上写着的数。这条边照半径算出来的弧长与图上写的对不上、
    而**恰好另一条**还不是弧的边对得上——就把弧挪到那一条上，记一笔。对得上的不止一条、或者一条都没有，原样不动
    （确认窗里「哪一条边」那一格人能改）。只挪序号，不改任何数。"""
    o = spec.outline
    if not o.arcs:
        return
    try:
        from bll.dwg.draw.resolve import base_vertices

        verts = base_vertices(spec)
    except Exception:  # noqa: BLE001 - 外形还拼不成：没得核
        return
    n = len(verts)
    taken = {int(a.edge or 0) for a in o.arcs}
    for arc in o.arcs:
        r, want = arc.radius.v, arc.arc_len.v
        if r is None or want is None:
            continue
        tol = max(2.0, float(want) * 0.002)

        def fits(i: int) -> bool:
            got = _arc_len_on(verts[i - 1], verts[i % n], float(r))
            return got is not None and abs(got - float(want)) <= tol

        here = int(arc.edge or 0)
        if 1 <= here <= n and fits(here):
            continue
        others = [i for i in range(1, n + 1) if i != here and i not in taken and fits(i)]
        if len(others) == 1:
            flags.append(f"弧边：模型写的是第 {here} 条边，照半径 {fmt_num(r)} 与弧长 {fmt_num(want)} 核是第 {others[0]} 条边，"
                         "已照弧长改")
            taken.discard(here)
            arc.edge = others[0]
            taken.add(others[0])


def _check(draft: _Draft, std: dict | None, params: dict, flags: list[str]) -> None:
    """只进 flags：不改数、不挡路（图上读来的数本来就一律待核，这里是给日志与回执留的线索）。"""
    spec = draft.spec
    # ① 引擎解一遍：孔在不在轮廓里、开口压不压、形状拼不拼得成、标准里缺不缺
    try:
        from bll.dwg import draw

        built = draw.build(spec, std)
        flags.extend(f"照读出来的参数画不了：{p}" for p in built.problems)
        flags.extend(built.notes)
    except Exception:  # noqa: BLE001 - 引擎解不了只少一条线索
        log.exception("sketch_read：引擎解读出来的参数出错")
    # ② 外形的边长离谱（把孔径读成了宽这一类）
    lo, hi = float(params["min_size"]), float(params["max_size"])
    o = spec.outline
    named = [("宽", o.width), ("高", o.height)] + list(zip(("下边长", "右边长", "上边长", "左边长"), o.sides))
    for name, num in named:
        if num.v is not None and not lo <= num.v <= hi:
            flags.append(f"{name}读作 {fmt_num(num.v)}，不在 {fmt_num(lo)}～{fmt_num(hi)} 之间")
    # ③ 一侧的一串分段尺寸加起来要等于那一侧的总尺寸。哪几个数是一串、哪个是总尺寸由模型在 chains 里说
    #    （都是抄录表的编号），这里只做加法与比较。加得平不证明每一段都读对了（两段错成互补的数照样平），
    #    加不平则至少有一个数读错了、或者图上自己就标错了。
    tol = float(params["chain_tol"])
    for row in _rows(draft.chains):
        tokens = row.get("parts") if isinstance(row.get("parts"), list) else []
        parts = [draft.table.value(t) for t in tokens]
        total = draft.table.value(row.get("total"))
        if len(parts) < 2 or total is None or any(p is None for p in parts):
            continue
        side = _edge_token(row.get("side"))
        zh = EDGE_ZH.get(side, "有一侧")
        added = sum(parts)
        if abs(added - total) > tol:
            flags.append(f"{zh}那一串分段尺寸 {' + '.join(fmt_num(p) for p in parts)} 加起来是 {fmt_num(added)}，"
                         f"图上的总尺寸写的是 {fmt_num(total)}")
        # 矩形：下边 / 上边那一道总尺寸就是宽，左边 / 右边那一道就是高
        whole = {"B": o.width, "T": o.width, "L": o.height, "R": o.height}.get(side) if o.kind == "rect" else None
        if whole is not None and whole.v is not None and abs(whole.v - total) > tol:
            flags.append(f"{zh}的总尺寸写的是 {fmt_num(total)}，{'宽' if side in ('B', 'T') else '高'}读的是 {fmt_num(whole.v)}")


# ---------------------------------------------------------------- 入口

def _sentence(text: str) -> str:
    text = str(text or "").strip()
    if not text:
        return SAID_FAILED
    return text if text[-1] in "。！？.!?）)" else text + "。"


def _read(images, std: dict | None, cfg: dict | None, should_stop, progress) -> SketchRead:
    from bll.dwg import redraw_review

    blank = redraw_review.blank
    params = load_params()
    if cfg is None:
        try:
            from bll.ai import llm_client

            cfg = llm_client.load_llm_config() or {}
        except Exception:  # noqa: BLE001 - 读不出配置就是用不上
            log.exception("sketch_read：读不出模型配置")
            return SketchRead(blank(), said=SAID_NO_CONFIG)
    why = _unready(cfg)
    if why:
        return SketchRead(blank(), said=why)

    if isinstance(images, (bytes, bytearray, memoryview, str, Path)):
        images = [images]
    try:
        datas = [_image_bytes(item) for item in images or []]
    except Exception:  # noqa: BLE001 - 打不开的图：细节进日志
        log.exception("sketch_read：图打不开")
        return SketchRead(blank(), said=SAID_BAD_IMAGE)
    if not datas:
        return SketchRead(blank(), said=SAID_NO_IMAGE)
    from bll.ai.llm_client import LlmError, bytes_image_data_uri

    edge, quality = _image_limits()
    try:
        uris = [bytes_image_data_uri(data, max_edge=edge, quality=quality) for data in datas]
    except LlmError as exc:
        return SketchRead(blank(), said=_sentence(str(exc)))

    vocab = _vocab(std)
    prompt = _prompt(vocab)
    model = str(params["model"] or "").strip()
    others = _second_models(cfg, params, model)
    (obj, err, stopped), second = _ask_both(prompt, uris, cfg=cfg, model=model, others=others,
                                            progress=progress, should_stop=should_stop)
    if stopped or _wants_stop(should_stop):
        return SketchRead(blank(), said=SAID_STOPPED, stopped=True)

    flags: list[str] = []
    obj2, why2 = second if second is not None else (None, "")
    if second is not None and why2:
        flags.append(f"另一遍没读成：{why2}" if obj2 is None else f"第二个模型没成（{why2}），另一遍用的是第一遍的模型")
    if obj is None:
        if obj2 is None:
            return SketchRead(blank(), said=_sentence(err), flags=flags)
        flags.append(f"第一遍没读成（{err}），用的是另一遍读的")
        obj, obj2 = obj2, None

    draft = _build(obj, vocab, params, flags)
    _settle_arc_edges(draft.spec, flags)
    if obj2 is not None:
        other = _build(obj2, vocab, params, [])
        _settle_arc_edges(other.spec, [])
        _compare(draft.spec, other.spec, flags)
    _check(draft, std, params, flags)
    if not _has_outline(draft.spec):
        return SketchRead(blank(), said=SAID_NO_OUTLINE, flags=flags)
    return SketchRead(draft.spec, ok=True, flags=flags)


def read_sketch(images, std: dict | None, *, cfg: dict | None = None, should_stop=None,
                progress=None) -> SketchRead:
    """读一张（或几张）手画草图。`images`：本机路径或图的字节；`std`：这家公司的绘图标准（词表从它来）。
    `cfg`：模型配置（不给就读 llm.yaml）；`progress(已收到的字数)`：第一遍回传途中调。
    **永不抛**：任何错都收成 `said`（细节进日志），`spec` 恒是一张表。会打网，只在后台线程里调。"""
    try:
        return _read(images, std, cfg, should_stop, progress)
    except Exception:  # noqa: BLE001 - 读图这一步自己出错：照实说没读成
        log.exception("sketch_read：读草图出错")
        from bll.dwg import redraw_review

        return SketchRead(redraw_review.blank(), said=SAID_FAILED)
