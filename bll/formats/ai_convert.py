"""qwen 主线：把读出来的内容整理成目标结构（全文文字 / 一张表），外加防幻觉的数字回查。

定位（2026-09-16 用户拍板）：格式功能「必须是 AI（qwen）的工作为主线，其他都是辅助」。
上一层 `content.read_content` 已把文件读成文字 / 表 / 图（省 token 那一层），这一层让 qwen
干真正需要理解的活：把一篇合同、一页 txt、一张拍照单据**整理成一张表**，或把图片 / 扫描件
上的字**逐字抄下来**。两条辅助口径，都是「计算防幻觉」那一类：

- **本来就是表的，不叫模型**：Excel / CSV 逐格读出来就是表，让模型再抄一遍只会多花 token
  且多一个编数的机会；这种直接摆（`AiTable.method = "直接摆表"`）。
- **数字回查（`check_numbers`）**：文字来源（PDF 文字层 / Word / txt / 图纸文字）整理出的表里，
  每一个数字都回源文查一遍，源文里没有的逐条标出来——模型编数最常见的形态就是「凑一个
  看着合理的数」，源文回查是不需要懂业务也能抓住它的办法。图片来源没有源文可查，
  整表恒 `needs_review`（CLAUDE.md 2026-08-27 视觉实测口径不放宽）。

模型调用一律**流式**（同料单识别那条路：非流式会被 120 秒盖死）、JSON 模式、温度 0；
超时 / 拒答 / 返回不是 JSON 都如实回 note，不抛。所有上限在 `config/formats.yaml`。
"""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

from bll.config import load_formats_config
from bll.formats.content import Content

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")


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


@dataclass
class AiText:
    text: str = ""
    note: str = ""
    method: str = ""              # 直接抽文字 / qwen 看图抄录
    needs_review: bool = False
    ok: bool = False


def _cfg() -> dict:
    return load_formats_config() or {}


def _norm_num(s: str) -> str:
    return s.replace(",", "").replace("，", "")


def check_numbers(rows: list[list[str]], source_text: str) -> list[str]:
    """表里每个数字回源文查一遍。返回查不到的提示（每条一句），空列表 = 全查到。

    比的是「去掉千分位逗号之后的数字串」是否出现在源文里（源文也去逗号）。
    这是宽松匹配：源文里有 1626 就算过，哪怕它出现在别的行——目的是抓「源文里根本
    没有这个数」的编造，不是对账；对账是核对页的事。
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
            out.append(f"第 {i} 行的数字 {' / '.join(sorted(set(bad)))} 在原文里找不到——可能是模型算出来或编出来的，请对着原件核")
    return out


# ---------------------------------------------------------------- 提取文字

def extract_text(content: Content, *, cfg: dict | None = None,
                 progress: Callable[[int], None] | None = None) -> AiText:
    """全文文字。文字版直接给（零 token）；图片 / 扫描件让视觉模型逐字抄录。"""
    out = AiText()
    if not content.ok:
        out.note = content.note
        return out
    if content.text.strip():
        out.text = content.text
        out.method = content.method
        out.ok = True
        out.note = content.note + "。文字是从文件里直接抽出来的，没有经过模型。"
        if content.truncated:
            out.note += "文件超过上限，只取了前面一段。"
        return out
    if not content.images:
        out.note = content.note or "这份文件里既没有文字也没有图。"
        return out

    prompt = ("请把图上能看到的**全部文字**逐字抄录下来，按图上的阅读顺序、一行一行写；"
              "表格按行写、格与格之间用竖线「|」隔开；看不清的字写「？」，"
              "不要补全、不要翻译、不要解释、不要加任何图上没有的内容。"
              "只输出一个 JSON 对象：{\"text\": \"抄录的全文\"}"
              + ("。这是多页文件，按页顺序抄，每页开头写「【第 N 页】」。" if len(content.images) > 1 else ""))
    obj, err = _ask_vision(prompt, content.images, cfg=cfg, progress=progress)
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
    out.note = (f"{content.note}。文字是视觉模型抄的，**每个字都要人对着原图核**"
                "（2026-08-27 实测：视觉模型会认错、会编造）。")
    if content.truncated:
        out.note += "文件页数超过上限，后面的页没有抄。"
    return out


# ---------------------------------------------------------------- 整理成表

def to_table(content: Content, *, cfg: dict | None = None,
             progress: Callable[[int], None] | None = None) -> AiTable:
    """把内容整理成一张表。Excel / CSV 直接摆；文字与图片交给 qwen。"""
    out = AiTable()
    if not content.ok:
        out.note = content.note
        return out
    fcfg = cfg if cfg is not None else _cfg()
    tcfg = fcfg.get("table") or {}
    max_rows = int(tcfg.get("max_rows", 2000))
    max_cols = int(tcfg.get("max_cols", 60))

    if content.fmt == "sheet" and content.grids:
        # 本来就是表：直接摆（第一张表的第一行当表头），不叫模型、零 token、不可能编
        name, grid = content.grids[0]
        headers = [c or f"列{i + 1}" for i, c in enumerate(grid[0])] if grid else []
        rows = [list(r) for r in grid[1:]]
        _fit(out, headers, rows, max_rows, max_cols)
        out.method = "直接摆表"
        out.needs_review = False
        out.ok = bool(out.headers)
        out.note = (f"Excel / CSV 本来就是表，逐格照搬（工作表「{name}」），没有经过模型"
                    + (f"；另有 {len(content.grids) - 1} 张工作表没有一起摆" if len(content.grids) > 1 else ""))
        return out

    template = ('只输出一个 JSON 对象：{"headers": ["列名", ...], "rows": [["格", ...], ...], '
                '"note": "一句话说明这张表是什么"}。规则：1. 数字与文字逐字照抄原文，不换算、不补全；'
                '2. 原文里没有的格填 null，绝不编一个数；3. 每行的格数与表头一致；'
                '4. 若内容不是表，就按「项目 / 内容」两列整理成键值表。')
    if content.text.strip():
        prompt = ("下面是从一份文件里抽出来的文字，请把其中的内容整理成一张表。" + template
                  + "\n\n【原文开始】\n" + content.text + "\n【原文结束】")
        obj, err = _ask_text(prompt, cfg=cfg, progress=progress)
        method = "qwen 整理文字"
    elif content.images:
        prompt = "请把图上的内容整理成一张表。" + template + (
            "这是多页文件，各页的行按顺序接在同一张表里。" if len(content.images) > 1 else "")
        obj, err = _ask_vision(prompt, content.images, cfg=cfg, progress=progress)
        method = "qwen 看图整理"
    else:
        out.note = content.note or "这份文件里既没有文字也没有图。"
        return out
    if err:
        out.note = err
        return out

    headers = [str(h) if h is not None else "" for h in ((obj or {}).get("headers") or [])]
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
    said = str((obj or {}).get("note") or "").strip()
    if content.text.strip():
        out.flags.extend(check_numbers(out.rows, content.text))
        out.needs_review = bool(out.flags)
        out.note = (f"{content.note}。qwen 整理成 {len(out.rows)} 行 × {len(out.headers)} 列"
                    + (f"（模型说明：{said}）" if said else "")
                    + ("。数字回查：" + f"{len(out.flags)} 行有原文里找不到的数，已标出，请核对"
                       if out.flags else "。数字回查：表里每个数字都在原文里找得到"))
    else:
        out.needs_review = True
        out.note = (f"{content.note}。qwen 看图整理成 {len(out.rows)} 行 × {len(out.headers)} 列"
                    + (f"（模型说明：{said}）" if said else "")
                    + "。**图片没有原文可回查，每一格都要人对着原图核**")
    if content.truncated:
        out.flags.append("原文件超过上限，只整理了前面一段 / 前几页，后面的没有进这张表")
    return out


def _fit(out: AiTable, headers: list[str], rows: list[list[str]], max_rows: int, max_cols: int) -> None:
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

def _ask_text(prompt: str, *, cfg: dict | None, progress) -> tuple[dict | None, str]:
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    received: list[str] = []

    def _cb(piece: str) -> None:
        received.append(piece)
        if progress is not None:
            progress(sum(len(x) for x in received))

    # 2026-09-16 用户拍板文字整理走 flash：模型名来自 formats.yaml 的 model.text（铁律 4），
    # 留空就用 llm.yaml text 段那个；只换模型名，base_url / api_key 不动（同 bll/ai/router 口径）
    model = str((_cfg().get("model") or {}).get("text") or "").strip()
    try:
        result = chat([{"role": "user", "content": prompt}], cfg=cfg, json_mode=True,
                      temperature=0.0, stream_cb=_cb, model=model)
    except LlmError as exc:
        return None, str(exc)
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[ai_convert] 模型输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答，请再试一次。"
    return obj, ""


def _ask_vision(prompt: str, images: list[bytes], *, cfg: dict | None, progress) -> tuple[dict | None, str]:
    from bll.ai.llm_client import LlmError, attach_images, bytes_image_data_uri, chat, extract_json_object

    icfg = (_cfg().get("image") or {})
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
                      stream_cb=_cb)
    except LlmError as exc:
        return None, str(exc)
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict):
        print(f"[ai_convert] 视觉输出不是 JSON: {result.content[:300]!r}", file=sys.stderr, flush=True)
        return None, "模型这次没有按格式回答，请再试一次。"
    return obj, ""
