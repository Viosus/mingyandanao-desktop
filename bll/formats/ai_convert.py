"""qwen 主线：把读出来的内容整理成目标结构（全文文字 / 一张表），外加防幻觉的数字回查。

定位（2026-09-16 用户拍板）：格式功能「必须是 AI（qwen）的工作为主线，其他都是辅助」。
上一层 `content.read_content` 已把文件读成文字 / 表 / 图（省 token 那一层），这一层让 qwen
干真正需要理解的活。三条辅助口径，都是「计算防幻觉」那一类：

- **本来就是表的，不叫模型**：Excel / CSV 逐格读出来就是表，让模型再抄一遍只会多花 token
  且多一个编数的机会；这种直接摆（`AiTable.method = "直接摆表"`），也只有这种 needs_review=False。
- **数字回查（`check_numbers`）**：文字来源整理出的表，每个数字回源文查一遍，源文里没有的逐条标出来。
  **它只能证明「这个数在原文里出现过」，证明不了「它落在对的列、对的行」**——2026-09-16 实测
  真模型就犯过后一种（行—产品分组错配），而回查零条发现。所以：回查全过**不等于**这张表对了，
  凡是模型整理出来的表**一律 needs_review=True**，产物里的措辞也照这个口径写，不许越权。
  这与 CLAUDE.md「零条发现不等于对上了」是同一族教训。
- **版式钉死（`excel_layouts`）**：用户在「导出 Excel 的格式」里选了厂里哪种单据，就把那套
  真实表头交给模型（2026-09-16 用户：「可以选择性的喂给 ai」）。表头钉死 = 模型没法自己发明列结构，
  返回的表头也不采信模型回的，一律用版式那一份。

模型调用一律**流式**（同料单识别那条路：非流式会被 120 秒盖死）、JSON 模式、温度 0；
超时 / 拒答 / 返回不是 JSON 都如实回 note，不抛。所有上限与模型名在 `config/formats.yaml`。
**这个文件生成的话会原样印到界面提示条与发出去的产物里，所以一律纯文字**——不许有星号这类
记号（铁律 5；2026-09-16 审出来过一次，`tests/test_plain_text_ui.py` 现在盯着）。
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

from bll.config import load_formats_config
from bll.formats.content import Content
from bll.formats.excel_layouts import ExcelLayout, prompt_block

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")

#: 用户按了停止时统一的那句话。**说清没有写出任何文件**——半截产物比没有产物糟
_STOPPED = "已停下来了，这一次没有出文件。"


@dataclass
class AiTable:
    headers: list[str] = field(default_factory=list)
    rows: list[list[str]] = field(default_factory=list)
    note: str = ""
    method: str = ""              # 直接摆表 / qwen 整理文字 / qwen 看图整理
    needs_review: bool = True
    #: 防幻觉与截断提示，每条一句人话（产物的「说明」页逐条印出来）
    flags: list[str] = field(default_factory=list)
    ok: bool = False
    #: 用了哪种版式（没选就是空串）
    layout: str = ""


@dataclass
class AiText:
    text: str = ""
    note: str = ""
    method: str = ""              # 直接抽文字 / qwen 看图抄录
    needs_review: bool = False
    flags: list[str] = field(default_factory=list)
    ok: bool = False


def _cfg() -> dict:
    return load_formats_config() or {}


def _norm_num(s: str) -> str:
    return s.replace(",", "").replace("，", "")


def check_numbers(rows: list[list[str]], source_text: str) -> list[str]:
    """表里每个数字回源文查一遍。返回查不到的提示（每条一句），空列表 = 全查到。

    比的是「去掉千分位逗号之后的数字串」是否出现在源文里（源文也去逗号）。
    这是宽松匹配：源文里有 1626 就算过，哪怕它出现在别的行——**目的是抓「源文里根本
    没有这个数」的编造，不是对账，更不是查行列对不对**。行列错位它一条都查不出来。
    """
    src = _norm_num(source_text)
    out: list[str] = []
    for i, row in enumerate(rows, start=1):
        bad = []
        for cell in row:
            for m in _NUM_RE.findall(str(cell)):
                n = _norm_num(m)
                if n and n not in src:
                    bad.append(m)
        if bad:
            out.append(f"第 {i} 行的数字 {' / '.join(sorted(set(bad)))} 在原文里找不到，"
                       "可能是模型算出来或编出来的，请对着原件核")
    return out


# ---------------------------------------------------------------- 提取文字

def extract_text(content: Content, *, cfg: dict | None = None,
                 progress: Callable[[int], None] | None = None,
                 should_stop=None) -> AiText:
    """全文文字。文字版直接给（零 token）；图片 / 没有文字层的页让视觉模型逐字抄录。"""
    out = AiText()
    if not content.ok:
        out.note = content.note
        return out
    out.flags = list(content.flags)
    if content.text.strip():
        out.text = content.text
        out.method = content.method
        out.ok = True
        out.note = content.note + "。文字是从文件里直接抽出来的，没有经过模型。"
        if content.has_visual_pages:
            out.needs_review = True
            out.flags.append("有几页没有文字层，那几页的内容不在这份文字里——"
                             "它们只能靠视觉模型认，要的话把那几页单独放进来")
        return out
    if content.raw_pdf is not None:
        # 整份 PDF 直发：平台自己 OCR，比我们渲染成图再打视觉准（2026-09-16 实测：
        # 同一份扫描合同，直发读对合同号，渲染成图那条把年份抄错了一年）
        obj, err = _ask_text(
            "请把这份 PDF 里能看到的全部文字逐字抄录下来，按阅读顺序一行一行写；"
            "表格按行写、格与格之间用竖线「|」隔开；看不清的字写「？」，"
            "不要补全、不要翻译、不要解释、不要加任何原件上没有的内容。"
            "只输出一个 JSON 对象：{\"text\": \"抄录的全文\"}",
            cfg=cfg, progress=progress, pdf=content.raw_pdf, should_stop=should_stop)
        if err:
            out.note = err
            return out
        text = str((obj or {}).get("text") or "").strip()
        if not text:
            out.note = "模型没从这份 PDF 里抄出文字（可能它是空白的，或者扫得太糊）。"
            return out
        out.text, out.method, out.needs_review, out.ok = text, "qwen 直接读 PDF（平台自己 OCR）", True, True
        out.note = (f"{content.note}。文字是模型认的，每个字都要人对着原件核"
                    "（2026-08-27 实测：视觉识别会认错、会编造）。")
        return out
    if not content.images:
        out.note = content.note or "这份文件里既没有文字也没有图。"
        return out

    prompt = ("请把图上能看到的全部文字逐字抄录下来，按图上的阅读顺序、一行一行写；"
              "表格按行写、格与格之间用竖线「|」隔开；看不清的字写「？」，"
              "不要补全、不要翻译、不要解释、不要加任何图上没有的内容。"
              "只输出一个 JSON 对象：{\"text\": \"抄录的全文\"}"
              + ("。这是多页文件，按页顺序抄，每页开头写「【第 N 页】」。"
                 if len(content.images) > 1 else ""))
    obj, err = _ask_vision(prompt, content.images, cfg=cfg, progress=progress,
                           should_stop=should_stop)
    if err:
        out.note = err
        return out
    text = str((obj or {}).get("text") or "").strip()
    if not text:
        out.note = "模型没抄出文字（图太糊、太斜，或者图上本来没有字）。"
        return out
    out.text = text
    out.method = "qwen 视觉逐字抄录"
    out.needs_review = True
    out.ok = True
    out.note = (f"{content.note}。文字是视觉模型抄的，每个字都要人对着原图核"
                "（2026-08-27 实测：视觉模型会认错、会编造）。")
    return out


# ---------------------------------------------------------------- 整理成表

def to_table(content: Content, *, cfg: dict | None = None,
             layout: ExcelLayout | None = None,
             progress: Callable[[int], None] | None = None,
             should_stop=None) -> AiTable:
    """把内容整理成一张表。Excel / CSV 直接摆；文字与图片交给 qwen。

    `layout`：用户在「导出 Excel 的格式」里选的厂里单据版式；给了就把那套表头钉死。
    """
    out = AiTable()
    if not content.ok:
        out.note = content.note
        return out
    out.flags = list(content.flags)
    if layout is not None and layout.key:
        out.layout = layout.key
        if not layout.ok:
            out.flags.append(layout.why or f"版式「{layout.key}」用不了，这一次按不指定整理")
    fcfg = cfg if cfg is not None else _cfg()
    tcfg = fcfg.get("table") or {}
    max_rows = int(tcfg.get("max_rows", 2000))
    max_cols = int(tcfg.get("max_cols", 60))
    pinned = layout.columns if (layout is not None and layout.ok) else []

    if content.kind in ("sheet", "csv") and content.grids and not pinned:
        # 本来就是表：直接摆（第一张表的第一行当表头），不叫模型、零 token、不可能编
        name, grid = content.grids[0]
        headers = [c or f"列{i + 1}" for i, c in enumerate(grid[0])] if grid else []
        _fit(out, headers, [list(r) for r in grid[1:]], max_rows, max_cols)
        out.method = "直接摆表"
        out.needs_review = False
        out.ok = bool(out.headers)
        out.note = (f"Excel / CSV 本来就是表，逐格照搬（工作表「{name}」），没有经过模型"
                    + (f"；另有 {len(content.grids) - 1} 张工作表没有一起摆"
                       if len(content.grids) > 1 else ""))
        return out

    layout_block = prompt_block(layout) if (layout is not None and layout.ok) else ""
    if layout_block:
        template = layout_block + "\n只输出一个 JSON 对象：" \
                   '{"headers": [...], "rows": [["格", ...], ...], "note": "一句话说明这张表是什么"}。' \
                   "headers 原样照抄上面那几列。"
    else:
        template = ('只输出一个 JSON 对象：{"headers": ["列名", ...], "rows": [["格", ...], ...], '
                    '"note": "一句话说明这张表是什么"}。规则：1. 数字与文字逐字照抄原文，不换算、不补全；'
                    '2. 原文里没有的格填 null，绝不编一个数；3. 每行的格数与表头一致；'
                    '4. 若内容不是表，就按「项目 / 内容」两列整理成键值表。')

    if content.text.strip():
        hint = ""
        if content.grids:
            hint = ("原文里有几段标着「表 N（列已经按版面对齐，以这一份为准）」，"
                    "那是按页面版面划出来的表格，列与行是准的——整理时以它们为准，"
                    "别照没对齐的那段纯文字重排。")
        prompt = ("下面是从一份文件里抽出来的文字，请把其中的内容整理成一张表。"
                  + hint + template + "\n\n【原文开始】\n" + content.text + "\n【原文结束】")
        obj, err = _ask_text(prompt, cfg=cfg, progress=progress, should_stop=should_stop)
        method = "qwen 整理文字"
    elif content.raw_pdf is not None:
        obj, err = _ask_text("请把这份 PDF 里的内容整理成一张表。" + template,
                             cfg=cfg, progress=progress, pdf=content.raw_pdf,
                             should_stop=should_stop)
        method = "qwen 直接读 PDF 整理"
    elif content.images:
        prompt = ("请把图上的内容整理成一张表。" + template
                  + ("这是多页文件，各页的行按顺序接在同一张表里。"
                     if len(content.images) > 1 else ""))
        obj, err = _ask_vision(prompt, content.images, cfg=cfg, progress=progress,
                               should_stop=should_stop)
        method = "qwen 看图整理"
    else:
        out.note = content.note or "这份文件里既没有文字也没有图。"
        return out
    if err:
        out.note = err
        return out

    headers = [str(h) if h is not None else "" for h in ((obj or {}).get("headers") or [])]
    if pinned:
        # 表头不采信模型回的，一律用版式那一份（模型常把列名改写或漏掉一列）
        if [h.strip() for h in headers] != [h.strip() for h in pinned]:
            out.flags.append(f"模型回的表头与《{layout.title}》的不一样，已经按版式那一份摆正")
        headers = list(pinned)
    raw_rows = (obj or {}).get("rows") or []
    rows: list[list[str]] = []
    for r in raw_rows:
        if isinstance(r, list):
            rows.append(["" if c is None else str(c) for c in r])
        elif isinstance(r, dict):
            rows.append(["" if r.get(h) is None else str(r.get(h)) for h in headers])
    if not headers or not rows:
        out.note = "模型没整理出表格内容（原文里可能没有表；或者模型这次没答好，可以再试一次）。"
        return out
    _fit(out, headers, rows, max_rows, max_cols)
    out.method = method
    out.ok = True
    # 模型整理出来的表**恒待核**：数字回查证明不了行列对不对（见 check_numbers 的说明）
    out.needs_review = True
    said = str((obj or {}).get("note") or "").strip()
    bits = [content.note, f"qwen 整理成 {len(out.rows)} 行 {len(out.headers)} 列"]
    if layout is not None and layout.ok:
        bits.append(f"按《{layout.title}》的表体版式摆")
    if said:
        bits.append(f"模型说明：{said}")
    if content.text.strip():
        bad = check_numbers(out.rows, content.text)
        out.flags.extend(bad)
        bits.append(f"数字回查：{len(bad)} 行里有原文找不到的数，已经标出来"
                    if bad else "数字回查：表里每个数字都在原文里找得到")
        bits.append("回查只查了数字在不在原文里，没查它落在哪一列哪一行，行列对不对要人看一眼")
    else:
        bits.append("图片没有原文可回查，每一格都要人对着原图核")
    out.note = "。".join(b for b in bits if b)
    return out


def _fit(out: AiTable, headers: list[str], rows: list[list[str]],
         max_rows: int, max_cols: int) -> None:
    if len(headers) > max_cols:
        out.flags.append(f"列数 {len(headers)} 超过上限 {max_cols}，只留了前 {max_cols} 列")
        headers = headers[:max_cols]
    if len(rows) > max_rows:
        out.flags.append(f"行数 {len(rows)} 超过上限 {max_rows}，只留了前 {max_rows} 行")
        rows = rows[:max_rows]
    n = len(headers)
    fixed: list[list[str]] = []
    for r in rows:
        r = list(r)[:n]
        r += [""] * (n - len(r))
        fixed.append(r)
    out.headers = headers
    out.rows = fixed


# ---------------------------------------------------------------- 调模型

def _thinking() -> bool | None:
    """要不要让模型「想」一遍（`config/formats.yaml` 的 `model.thinking`，铁律 4）。

    抽取这类活是照抄原文，不需要思考链——2026-09-16 实测同一份合同 216.9 秒 → 9.5 秒，
    结果逐格相同。留空 = 不传这个参数 = 平台缺省（老机器行为逐字不变）。
    """
    got = (_cfg().get("model") or {}).get("thinking")
    return None if got is None else bool(got)


def _text_model() -> str:
    """文字整理用哪个模型（`config/formats.yaml` 的 `model.text`，铁律 4）。

    2026-09-16 用户拍板走 flash：同一份 docx，max 146.7 秒 20 行、flash 75.6 秒 16 行。
    留空 = 用 llm.yaml 的 text 段。**只换模型名，base_url / api_key 不动**（同 bll/ai/router 口径）。
    """
    return str((_cfg().get("model") or {}).get("text") or "").strip()


def _ask_text(prompt: str, *, cfg: dict | None, progress,
              pdf: tuple[str, bytes] | None = None,
              should_stop=None) -> tuple[dict | None, str]:
    """问文本模型。`pdf` 非空时把**整份 PDF** 挂上去（走 text 段——vision 段拒收 PDF）。"""
    from bll.ai.llm_client import LlmError, attach_pdf, chat, extract_json_object

    received: list[str] = []

    def _cb(piece: str) -> None:
        received.append(piece)
        if progress is not None:
            progress(sum(len(x) for x in received))

    messages = [{"role": "user", "content": prompt}]
    if pdf is not None:
        messages = attach_pdf(messages, pdf[0], pdf[1])
    try:
        result = chat(messages, cfg=cfg, json_mode=True,
                      temperature=0.0, stream_cb=_cb, model=_text_model(),
                      thinking=_thinking(), should_stop=should_stop)
    except LlmError as exc:
        return None, str(exc)
    if result.finish_reason == "stopped":
        return None, _STOPPED
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[ai_convert] 模型输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答，请再试一次。"
    return obj, ""


def _ask_vision(prompt: str, images: list[bytes], *, cfg: dict | None,
                progress, should_stop=None) -> tuple[dict | None, str]:
    from bll.ai.llm_client import (
        LlmError,
        attach_images,
        bytes_image_data_uri,
        chat,
        extract_json_object,
    )

    icfg = _cfg().get("image") or {}
    edge = int(icfg.get("max_edge", 2560))
    quality = int(icfg.get("jpeg_quality", 90))
    received: list[str] = []

    def _cb(piece: str) -> None:
        received.append(piece)
        if progress is not None:
            progress(sum(len(x) for x in received))

    try:
        uris = [bytes_image_data_uri(b, max_edge=edge, quality=quality) for b in images]
        messages = attach_images([{"role": "user", "content": prompt}], uris)
        result = chat(messages, cfg=cfg, use_vision=True, json_mode=True, temperature=0.0,
                      stream_cb=_cb, thinking=_thinking(), should_stop=should_stop)
    except LlmError as exc:
        return None, str(exc)
    if result.finish_reason == "stopped":
        return None, _STOPPED
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[ai_convert] 视觉输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答，请再试一次。"
    return obj, ""
