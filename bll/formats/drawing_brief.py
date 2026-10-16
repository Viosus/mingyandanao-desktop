"""图纸单独过一层 prompt（2026-09-23 用户拍板）。

用户原话：「现在转格式功能聚焦在图纸信息读取，给图纸一个专门的规则区，只要是 CAD 格式的都要走
图纸规则，包括如果和料单一起出合同的时候，图纸要额外过一层 prompt。」

三件事，这个模块管后两件：

1. **专门的规则区**：AI 规则里「版式：图纸」的那一族（随程序发的几条在
   `config/prompt_knowledge_rules.md`，厂里在知识库「AI 规矩」里加改）。2026-09-30 之前它是
   `prompt_doc_format.md` 的 `## drawing` 一节，随「个人转换规则」一起并进了规则库。
2. **只要是 CAD 格式的都走图纸规则**：原文来自 DWG / DXF 的转换（填单据 `ai_form.fill_doc_form`、
   不指定版式 `ai_convert.to_document`）一律带上图纸那一族规则（`assemble` 的 `drawing=True`）——
   不管人选的是合同、订单还是「整理成 Excel」。
3. **图纸和别的文件一起转时，图纸额外过一层**（`prepare_mixed`）：先只拿图纸那几份、只带图纸规矩
   问一次模型，整理成一份「图纸信息」（`DrawingBrief`：逐片 / 加工要求 / 项目 / 要注意的）；
   再把这份信息**替掉**图纸的散文字，和料单、合同那几份一起进第二层。
   为什么要分两层：图纸的正文是「模块整理的清单 + 几百条散着的标注」，和一份料单摆在同一段
   原文里，模型会拿图上的散句去凑单据、拿图上的尺寸顶掉料单的尺寸（2026-09-22 真跑时
   「自提」就是从散文字里凑出来的）。图纸先单独整理成几行结构化的东西，第二层看到的是
   「料单 + 一小段图纸信息」，谁是明细、谁是补充一目了然。

**三条护栏，别退回去**：
- **数字回原文查**：图纸信息里的每一片，编号要在图上的文字里逐字找得到，宽 / 高 / 数量的数字
  也要在原文里找得到，找不到整片丢掉并在说明里点名丢了几片（同 `ai_convert.check_numbers`
  的口径：回查只证明「数在原文里」，证明不了它落在对的格，所以产物照旧恒 needs_review）。
- **这一层没成就退回老路**：模型没配、回的不是 JSON、一片都没整理出来，图纸照旧和别的文件
  一起交给第二层，「图纸那一层没成」写进日志（2026-10-15 起不再写进说明——用户：界面上不说 AI 怎么干的活、
  不留提醒（铁律 12 延伸），这一层成了也不再说「图纸先单独过了一层…这些都是模型认的，要人核」）。
- **第二层不再看图纸的散文字**：替掉的那一段是「图上的文字」（几百条散句），
  模块整理的玻璃清单骨架照旧带着（那是确定性读出来的，不是模型认的），第二层的
  数字回查还要靠它。

开关 `config/formats.yaml` 的 `drawing.two_pass`（代码层缺省开——升级机器读不到新增段那个坑）。
纯 bll、零 Qt；只在几份文件里**同时有图纸与非图纸**时才多调一次模型，图纸单独转不多花一分钱。
"""

from __future__ import annotations

import copy
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from bll.config import load_formats_config
from bll.formats.ai_convert import _ask_text as _ask
from bll.formats.content import Content

#: 模块整理的玻璃清单在图纸正文里的标题（`content._read_drawing` 写的）
from bll.formats.drawing_sheets import LIST_TITLE  # noqa: E402  （标题只此一份）
#: 散文字那一段的标题
TEXTS_TITLE = "【图上的文字"

#: 第二层原文里「图纸信息」那一段的标题。`ai_form._from_drawing` / `ai_convert.from_drawing`
#: 认的是清单标题，不认这个——第二层**不按图纸那套规矩**走，走「几份文件怎么合」那套。
BRIEF_TITLE = "【图纸信息（图纸已先按图纸规矩单独整理，来自"


@dataclass
class DrawingBrief:
    """图纸那一层整理出来的东西。全部是模型认的，恒需人工核对。"""

    ok: bool = False
    note: str = ""
    #: 逐片：{glass_no, qty, width_mm, height_mm, product_config, drawing_no, note}
    items: list[dict] = field(default_factory=list)
    #: 加工要求 / 技术要求，一条一行
    requirements: list[str] = field(default_factory=list)
    project_name: str = ""
    customer: str = ""
    #: 图签上的图号
    drawing_nos: list[str] = field(default_factory=list)
    #: 图上写着的玻璃配置（可能不止一种）
    configs: list[str] = field(default_factory=list)
    #: 要注意的（两套矛盾的说明、同一编号两种尺寸这类）
    notes: list[str] = field(default_factory=list)
    #: 这一层的如实交代
    flags: list[str] = field(default_factory=list)
    #: 来自哪几份图纸
    files: list[str] = field(default_factory=list)
    #: 回原文查不到、被丢掉的片数
    dropped: int = 0
    raw: dict = field(default_factory=dict)


# ---------------------------------------------------------------- 判据

def is_drawing_part(part: Content) -> bool:
    """这一份是不是 CAD 图纸（DWG / DXF）。判的是读法，不是后缀。"""
    return str(getattr(part, "fmt", "") or "") == "drawing" or \
        str(getattr(part, "kind", "") or "") == "drawing"


def split_parts(content: Content) -> tuple[list[Content], list[Content]]:
    """几份并起来的内容拆回「图纸的几份」与「别的几份」。单份内容按它自己算。"""
    parts = list(getattr(content, "parts", None) or [])
    if not parts:
        return ([content], []) if is_drawing_part(content) else ([], [content])
    drawings = [p for p in parts if is_drawing_part(p)]
    others = [p for p in parts if not is_drawing_part(p)]
    return drawings, others


def _formats_cfg() -> dict:
    try:
        return load_formats_config() or {}
    except Exception:  # noqa: BLE001 - 配置读不到按缺省走
        return {}


def two_pass_enabled() -> bool:
    """`drawing.two_pass`；没这一格按开（升级机器上 formats.yaml 是装机那天铺的）。"""
    section = _formats_cfg().get("drawing") or {}
    if not isinstance(section, dict) or "two_pass" not in section:
        return True
    return bool(section.get("two_pass"))


# ---------------------------------------------------------------- 第一层：只看图纸

_BRIEF_TEMPLATE = (
    "只输出一个 JSON 对象：\n{\n"
    '  "items": [{"glass_no": "玻璃编号", "qty": 数量或null, "width_mm": 宽或null, '
    '"height_mm": 高或null, "product_config": "玻璃配置或null", "drawing_no": "加工图号或null", '
    '"note": "备注或null"}],\n'
    '  "requirements": ["加工要求 / 技术要求，一条一项，逐字照抄"],\n'
    '  "project_name": "图签上的项目名称或null",\n'
    '  "customer": "只在图签明确写着单位名称时填，否则null",\n'
    '  "drawing_nos": ["图签上的图号"],\n'
    '  "configs": ["图上写着的玻璃配置，几种就列几种"],\n'
    '  "notes": ["要注意的：两套矛盾的说明、同一编号两种尺寸、读不清的地方"]\n'
    "}\n"
    "规则：\n"
    "1. 每一格逐字照抄图上的文字，不换算、不补全、不猜；图上没有的填 null；\n"
    "2. 逐片（items）优先从「模块从图上读出的玻璃清单」那几行取，写着「-」的格子就是没有；\n"
    "3. 图上的数字一个都不许算、不许编：宽高数量只能是图上写着的数；\n"
    "4. 合同号、单价、金额、定金、提货方式图纸上本来就没有，不要出现在任何一格里。\n"
)


#: 程序已经从料单读出逐片时，items 那一格的问法（2026-10-14 真跑：73 行清单让模型逐行抄了 95 秒、5.7k 输出 token，
#: 而第二层的逐片用的是程序读的料单，图上的清单程序也会原样摆给第二层）
_ITEMS_LINE = ('  "items": [{"glass_no": "玻璃编号", "qty": 数量或null, "width_mm": 宽或null, '
               '"height_mm": 高或null, "product_config": "玻璃配置或null", "drawing_no": "加工图号或null", '
               '"note": "备注或null"}],\n')
_ITEMS_SKIPPED = '  "items": [] （留空：这一单的逐片明细程序已经从料单里读了，图上的玻璃清单程序也会原样带上）,\n'
_ITEMS_RULE = "2. 逐片（items）优先从「模块从图上读出的玻璃清单」那几行取，写着「-」的格子就是没有；\n"


def drawing_prompt(text: str, files: list[str], rules: str, knowledge: str = "", *,
                   with_items: bool = True) -> str:
    """第一层的问法：只有图纸、只带图纸规则（`rules` 是规则库里挑中的图纸那一族规则，
    `knowledge` 是公司知识层挑出来的图纸相关页，都可空）。`with_items=False`：逐片明细不让模型抄（见 `_ITEMS_SKIPPED`）。"""
    where = "、".join(files) if files else "图纸"
    template = _BRIEF_TEMPLATE
    if not with_items:
        template = template.replace(_ITEMS_LINE, _ITEMS_SKIPPED, 1).replace(_ITEMS_RULE, "", 1)
    return (
        f"下面是从 CAD 图纸（{where}）里读出来的全部内容：开头是程序整理的玻璃清单与每张小图，"
        "后面是图上散着的文字。请只按图纸来，把它整理成一份「图纸信息」。\n"
        + template
        + (("\n" + rules.strip() + "\n") if rules.strip() else "")
        + (("\n" + knowledge.strip() + "\n") if knowledge.strip() else "")
        + "\n【原文开始】\n" + text + "\n【原文结束】"
    )


def _merged_text(parts: list[Content]) -> str:
    chunks = []
    for i, p in enumerate(parts, start=1):
        name = Path(p.path).name if p.path else f"图纸 {i}"
        chunks.append(f"【图纸 {i} / 共 {len(parts)} 份：{name}】\n{p.text}")
    return "\n\n".join(chunks)


def _s(value) -> str:
    """模型回的一格。「未提供」「无」「-」这类占位话当没有（2026-10-14 真跑：图纸信息回了 `drawing_nos: ["未提供"]`，
    第二层提示词里就出现一句「图号：未提供」——当成真值传下去了）。"""
    from bll.formats.ai_convert import is_placeholder

    text = "" if value is None else str(value).strip()
    return "" if is_placeholder(text) else text


_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _numbers_of(value) -> list[str]:
    return _NUM_RE.findall(_s(value))


def _num_in_text(num: str, text: str) -> bool:
    """「1000」在原文里找得到吗。**判据只此一处**——2026-09-23 收口到
    `ai_convert.num_in_text`（`check_numbers` 的老家），`form_check` 用的也是那一份。"""
    from bll.formats.ai_convert import num_in_text

    return num_in_text(num, text)


def _verify_items(raw_items, text: str) -> tuple[list[dict], int]:
    """逐片回原文查：编号要逐字在，宽 / 高 / 数量的数字要在。查不到的整片丢。"""
    kept: list[dict] = []
    dropped = 0
    for raw in raw_items or []:
        if not isinstance(raw, dict):
            continue
        no = _s(raw.get("glass_no"))
        if not no or no not in text:
            dropped += 1
            continue
        good = True
        for key in ("qty", "width_mm", "height_mm"):
            for num in _numbers_of(raw.get(key)):
                if not _num_in_text(num, text):
                    good = False
        if not good:
            dropped += 1
            continue
        kept.append({
            "glass_no": no,
            "qty": _s(raw.get("qty")) or None,
            "width_mm": _s(raw.get("width_mm")) or None,
            "height_mm": _s(raw.get("height_mm")) or None,
            "product_config": _s(raw.get("product_config")) or None,
            "drawing_no": _s(raw.get("drawing_no")) or None,
            "note": _s(raw.get("note")) or None,
        })
    return kept, dropped


def _strs(value) -> list[str]:
    if isinstance(value, list):
        return [_s(v) for v in value if _s(v)]
    return [_s(value)] if _s(value) else []


#: 图纸先整理那一遍也要看得到人手写的更正（2026-10-06）：原先这一遍只拿图纸，临时信息里写的
#: 「C1 宽改 1200」改不动图纸信息，第二层拿到的图纸信息里还是老的数
NOTES_FOR_DRAWING_HEAD = ("\n【用户手写的临时信息（更正或补充）：与图纸对不上时以它为准，"
                          "它没提到的照图纸整理】\n")


def brief_drawings(parts: list[Content], *, cfg: dict | None = None,
                   progress: Callable[[int], None] | None = None,
                   should_stop=None, notes: str = "", with_items: bool = True) -> DrawingBrief:
    """让模型只看图纸、只按图纸规则整理一份「图纸信息」。永不抛。

    `notes`（2026-10-06）：整理页的临时信息。给了才在提示词后面接一段（不给时提示词逐字节不变），
    回查编号与尺寸时也把它算进原文（按临时信息改的那几片不会被当成「图上找不到」丢掉）。"""
    out = DrawingBrief(files=[Path(p.path).name for p in parts if p.path])
    text = _merged_text(parts)
    if not text.strip():
        out.note = "图纸上没读出文字。"
        return out
    notes = str(notes or "").strip()
    # 规则与公司知识（2026-09-26 知识层，2026-09-30 规则并进来）：图纸那一族与「都适用」的规则和页
    from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

    knowledge = _assemble_knowledge(_KnowledgeContext(feature="format", layout="drawing",
                                                      drawing=True,
                                                      text_probe=(notes + "\n\n" + text) if notes else text))
    # 2026-10-15：「规则库里没有图纸那一族的规则」与知识层那句（讲给 AI 带了什么）只进日志，不再说给人听
    if not knowledge.rules:
        print("[drawing_brief] 规则库里没有图纸那一族的规则，这一次图纸只按程序里的通用规矩整理",
              file=sys.stderr, flush=True)
    if knowledge.note:
        print(f"[drawing_brief] {knowledge.note}", file=sys.stderr, flush=True)
    prompt = drawing_prompt(text, out.files, knowledge.rules_text, knowledge.knowledge_text, with_items=with_items)
    if notes:
        prompt += NOTES_FOR_DRAWING_HEAD + notes + "\n"
    obj, err = _ask(prompt, cfg=cfg, progress=progress, should_stop=should_stop)
    if err:
        out.note = err
        return out
    if not isinstance(obj, dict):
        out.note = "模型回的不是一份图纸信息。"
        return out
    out.raw = obj
    out.items, out.dropped = _verify_items(obj.get("items"), (text + "\n" + notes) if notes else text)
    out.requirements = _strs(obj.get("requirements"))
    out.project_name = _s(obj.get("project_name"))
    out.customer = _s(obj.get("customer"))
    out.drawing_nos = _strs(obj.get("drawing_nos"))
    out.configs = _strs(obj.get("configs"))
    out.notes = _strs(obj.get("notes"))
    if out.dropped:
        out.flags.append(f"图纸信息里有 {out.dropped} 片的编号或尺寸在图上的文字里找不到，已丢掉")
    if not (out.items or out.requirements or out.project_name or out.configs or out.notes):
        out.note = "模型没从图纸里整理出任何东西。"
        return out
    out.ok = True
    # 2026-10-15：成了不说话——原先那句「图纸先单独过了一层图纸规矩：N 片…——这些都是模型认的，要人核」
    # 讲的是 AI 怎么干的活（用户：这类提醒系统性全删）
    return out


def brief_block(brief: DrawingBrief) -> str:
    """第二层原文里那一段「图纸信息」。一片一行、加工要求一条一行，都是抄回来的原字。"""
    lines = [f"{BRIEF_TITLE} {len(brief.files)} 份图纸：{'、'.join(brief.files) or '图纸'}）】"]
    if brief.project_name:
        lines.append(f"项目名称：{brief.project_name}")
    if brief.customer:
        lines.append(f"图签上的单位：{brief.customer}")
    if brief.drawing_nos:
        lines.append("图号：" + "、".join(brief.drawing_nos))
    if brief.configs:
        lines.append("图上写着的玻璃配置：" + "；".join(brief.configs))
    if brief.items:
        lines.append("逐片（玻璃编号 | 数量 | 宽 | 高 | 玻璃配置 | 加工图号 | 备注）：")
        for it in brief.items:
            lines.append(" | ".join(_s(it.get(k)) or "-" for k in (
                "glass_no", "qty", "width_mm", "height_mm", "product_config", "drawing_no", "note")))
    if brief.requirements:
        lines.append("加工要求 / 技术要求：")
        lines.extend(f"- {r}" for r in brief.requirements)
    if brief.notes:
        lines.append("要注意的：")
        lines.extend(f"- {n}" for n in brief.notes)
    lines.append("【图纸信息到此为止】")
    return "\n".join(lines)


def _skeleton_of(part: Content) -> str:
    """图纸正文里**模块整理的那一段**（清单 + 每张小图），不含散文字。

    第二层还带着它：它是确定性读出来的，不是模型认的，第二层的数字回查靠它。
    """
    text = part.text or ""
    at = text.find(TEXTS_TITLE)
    return text if at < 0 else text[:at].rstrip()


# ---------------------------------------------------------------- 入口

def prepare_mixed(content: Content, *, cfg: dict | None = None,
                  progress: Callable[[int], None] | None = None,
                  should_stop=None, with_items: bool = True) -> tuple[Content, DrawingBrief | None, list[str]]:
    """几份文件里同时有图纸与非图纸时，图纸先单独过一层。

    返回 (给第二层的内容, 图纸信息 | None, 要写进说明的几句)。
    不是混合的、或者关掉了两层，原样返回；图纸那一层没成也原样返回（原因进日志）。
    第三格 2026-10-15 起只剩数据那一类（图纸信息里丢掉了几片）：「关掉了两层」「这一层没成，一起交给模型」
    讲的是 AI 怎么干的活，不再说给人听。
    """
    drawings, others = split_parts(content)
    if not drawings or not others:
        return content, None, []
    if not two_pass_enabled():
        return content, None, []
    from bll.formats.content import NOTES_METHOD as _NOTES_METHOD

    said_notes = "\n".join((p.text or "").strip() for p in others
                           if getattr(p, "method", "") == _NOTES_METHOD and (p.text or "").strip())
    brief = brief_drawings(drawings, cfg=cfg, progress=progress, should_stop=should_stop,
                           notes=said_notes, with_items=with_items)
    if not brief.ok:
        print(f"[drawing_brief] 图纸那 {len(drawings)} 份单独过一层没成（{brief.note}），"
              "这次图纸和别的文件一起交给模型", file=sys.stderr, flush=True)
        return content, brief, []
    total = len(drawings) + len(others)
    from bll.formats.content import NOTES_METHOD, NOTES_NAME

    # 临时信息那一份**恒放最后**（在图纸那几段之后，2026-10-06）：「临时信息永远是最后一段」是全链路的口径，
    # 复查截原文、程序比「哪几格按临时信息填的」都靠它；原先它排在图纸清单与图纸信息前面。
    files = [p for p in others if getattr(p, "method", "") != NOTES_METHOD]
    notes = [p for p in others if getattr(p, "method", "") == NOTES_METHOD]
    chunks: list[str] = []
    for i, p in enumerate(files, start=1):
        if not (p.text or "").strip():
            # 一个字都没有的那一份（只有图、而图没抄成）不摆空标题：一行孤零零的标题会让模型以为那份是空的
            continue
        name = Path(p.path).name if p.path else f"文件 {i}"
        chunks.append(f"【第 {i} 份 / 共 {total} 份：{name}】\n{p.text}")
    skeletons = [s for s in (_skeleton_of(p) for p in drawings) if s.strip()]
    if skeletons:
        chunks.append("【图纸上由程序整理的清单（确定性读出）】\n" + "\n\n".join(skeletons))
    chunks.append(brief_block(brief))
    for p in notes:
        if (p.text or "").strip():
            chunks.append(f"【第 {total} 份 / 共 {total} 份：{NOTES_NAME}】\n{p.text}")
    out = copy.copy(content)
    out.text = "\n\n".join(chunks)
    out.flags = list(content.flags) + list(brief.flags)
    out.parts = list(getattr(content, "parts", None) or [])
    return out, brief, list(brief.flags)
