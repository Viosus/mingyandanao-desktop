"""整理页「转 Excel」里的《价格确认书（联动调价）》（2026-12-15）。

由来：中融把转 Excel 里随程序发的那几种全停了，用户：「反而是erp模板和调价通知书还更需要一点」；问过放在哪儿，
用户：「转excel和ai里有就行」。明言AI 里早有 `wl_price_draft`（`bll/ai/biz_tools.py`），这里是整理页那一条。

做法：框里放的东西（原片价的截图、群里转来的调价通知、临时信息里写的一句「12 月 15 日下单，原片 72 元/重箱」，
什么都不放也行）交给模型读出两样——**下单日期**与**原片价 B**——程序核、算、出草案；算法与版式只在
`bll/pricing/wl_draft.py`（两条入口一份实现）。

口径：
- 只给公司库里有联动调价台账的厂摆（整理页问 `company_data` 的 `price_adjust`，同明言AI 那三个工具）；
- 闸门同 `wl_price_draft`：岗位（`pricing.prices`）→ 看价；过不了不读、不调模型；
- 模型只抄资料里写着的数，不估、不算；元/吨写的由程序 ÷ 20 换成元/重箱（台账的 B 一律元/重箱）。
  两种单位都写了而对不上（元/吨 ≠ 元/重箱 × 20）：确认窗里两边都摆、一个都不预选（2026-12-03「对不上就问人」）；
- 读不出的、读出来不是日子 / 不是大于 0 的数的，在缺漏确认窗里问（空着开）；公司库里有几份台账也在那儿问是哪一份；
- 出的文件**不登记进库**（同 `wl_price_draft`，2026-12-12 复核：草案上是原合同每个单价与双方代表的电话，
  登记了就是全公司都列得出、读得到的一份）。

计划（线程里）在 `plan`，落文件（界面线程，拿界面那条连接）在 `render`；`any_export` 只转一手。纯 bll、零 Qt。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field

# 第二个框里那一条的键与名字只在 planner 一份（planner 模块级只 import 标准库，导它不拖东西）
from bll.formats.planner import WL_PRICE as KEY
from bll.formats.planner import WL_PRICE_NAME as NAME

#: 岗位闸门（同明言AI 的 `wl_price_draft`）
FEATURE = "pricing.prices"

#: 缺漏确认窗里那几格
ASK_DATE = "order_date"
ASK_B = "b_per_crate"
ASK_LEDGER = "ledger"
LABELS = {ASK_DATE: "下单日期", ASK_B: "原片价 B（元/重箱）", ASK_LEDGER: "调价台账"}

#: 元/吨 = 元/重箱 × 20（台账与 `wl_draft.new_price_rows` 同一个换算）
CRATES_PER_TON = 20

NOT_A_DATE = "「{v}」不是一个日子。"
NOT_A_PRICE = "原片价 B 要是大于 0 的数，收到的是「{v}」。"
NO_DATE = "没有下单日期。"
NO_PRICE = "没有原片价 B。"
NO_LEDGER = "没有说是哪一份调价台账。"
NO_DB = "连不上公司库。"


@dataclass
class Reading:
    """读出来的那两样（字串，人补的照样是字串）与台账名单。"""

    order_date: str = ""
    b_per_crate: str = ""
    #: 元/重箱与元/吨两种写法对不上时两边（都换成元/重箱）
    b_choices: list = field(default_factory=list)
    #: 公司库里能用的台账 [(编号, 叫法)]，按存进去的先后
    ledgers: list = field(default_factory=list)


# ---------------------------------------------------------------- 闸门与台账

def gate() -> str:
    """岗位 → 看价。空串 = 放行。"""
    from bll.ai.role_gate import deny as role_deny

    held = role_deny(FEATURE, "，没有出价格确认书。")
    if held:
        return held
    from bll.ai.tools import price_allowed

    deny = price_allowed()
    return f"{deny}没有出价格确认书。" if deny else ""


def ledger_name(key: str, ledger) -> str:
    """说到一份台账时的叫法：合同名，没写合同名用编号。"""
    contract = str(getattr(ledger, "contract", "") or "").strip()
    return contract or str(key or "")


def ledgers(conn) -> list:
    """公司库里能用的台账 [(编号, 叫法)]（读不出的那几份不摆）。两份叫法一样的后面接编号，下拉里分得开。连不上库照常抛。"""
    from collections import Counter

    from bll.pricing.price_adjust import list_ledgers

    rows = [(key, ledger_name(key, ledger)) for key, ledger, _problem in list_ledgers(conn) if ledger is not None]
    seen = Counter(name for _key, name in rows)
    return [(key, f"{name}（{key}）" if seen[name] > 1 else name) for key, name in rows]


def _index_names(conn, keys) -> list:
    """几份台账联动的是哪个价（`index_name`，给模型认截图上哪一行）。读不出就少一条。"""
    from bll.pricing.price_adjust import load_ledger

    out = []
    for key in keys:
        try:
            ledger, _why = load_ledger(conn, key)
        except Exception:  # noqa: BLE001 - 少一条提示不碍事
            continue
        name = str(getattr(ledger, "index_name", "") or "").strip()
        if name and name not in out:
            out.append(name)
    return out


# ---------------------------------------------------------------- 读：模型只抄那两样

def _prompt(today: str, index_names) -> str:
    from bll.config import load_prompt_text

    head, _where = load_prompt_text("prompt_wl_price_read.md")
    if not head.strip():
        head = ("从资料里抄出下单日期与原片价 B，不估、不算。"
                '只输出 {"order_date": "", "b_per_crate": null, "b_per_ton": null}。')
    linked = "、".join(index_names) if index_names else "未提供"
    return f"{head.strip()}\n\n【今天】{today}\n【联动的价】{linked}\n"


def _has_content(content) -> bool:
    return content is not None and bool(
        str(getattr(content, "text", "") or "").strip() or getattr(content, "images", None)
        or getattr(content, "raw_pdf", None))


def _ask_model(content, prompt: str, *, cfg=None, should_stop=None) -> dict:
    """问一次模型。没成回空字典（原因只进 stderr：两样都会在确认窗里问，活照样做得下去）。"""
    from bll.ai.llm_client import LlmError, attach_images, attach_pdf, bytes_image_data_uri, chat, extract_json_object

    text = str(getattr(content, "text", "") or "")
    messages = [{"role": "user", "content": f"{prompt}\n【资料】\n{text}" if text.strip() else prompt}]
    images = list(getattr(content, "images", None) or [])
    raw_pdf = getattr(content, "raw_pdf", None)
    try:
        if images:
            uris = [bytes_image_data_uri(b, max_edge=2560, quality=90) for b in images]   # 截图上的字小（同 ai_convert 看图）
            result = chat(attach_images(messages, uris), cfg=cfg, use_vision=True, json_mode=True, temperature=0.0,
                          stream_cb=lambda _piece: None, should_stop=should_stop)
        else:
            if raw_pdf:
                messages = attach_pdf(messages, raw_pdf[0], raw_pdf[1])
            result = chat(messages, cfg=cfg, json_mode=True, temperature=0.0, should_stop=should_stop)
    except LlmError as exc:
        print(f"[wl_price_doc] 读原片价没成：{exc}", file=sys.stderr, flush=True)
        return {}
    if getattr(result, "stopped", False):
        return {}
    got = extract_json_object(getattr(result, "content", "") or "")
    return got if isinstance(got, dict) else {}


def _num(value):
    from bll.quote_core.num import D

    got = D(value)
    return got if got is not None and got > 0 else None


def _said(value) -> str:
    """一个数写成人看的样子（去掉尾零）。"""
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def reading_from(got: dict, ledger_rows: list) -> Reading:
    """模型交回的那一份 → `Reading`。程序核：日子认得出才收、价大于 0 才收、两种单位对不上两边都摆。"""
    from bll import dates

    got = got if isinstance(got, dict) else {}
    out = Reading(ledgers=list(ledger_rows))
    day = dates.parse(got.get("order_date"))
    out.order_date = dates.iso(day) if day is not None else ""
    crate = _num(got.get("b_per_crate"))
    ton = _num(got.get("b_per_ton"))
    from_ton = ton / CRATES_PER_TON if ton is not None else None
    if crate is not None and from_ton is not None and crate != from_ton:
        out.b_choices = [_said(crate), _said(from_ton)]
    elif crate is not None:
        out.b_per_crate = _said(crate)
    elif from_ton is not None:
        out.b_per_crate = _said(from_ton)
    return out


def plan(content, *, cfg=None, should_stop=None, conn_factory=None) -> tuple:
    """线程里那一半：(Reading | None, 做不了的原因)。闸门、台账名单（这条线程自己开一条连接）、读那两样。"""
    why = gate()
    if why:
        return None, why
    from bll import clock
    from bll.errtext import said

    if conn_factory is None:
        from bll.store import db

        conn_factory = db.connect
    try:
        conn = conn_factory()
    except OSError as exc:
        return None, said(exc)
    try:
        rows = ledgers(conn)
        names = _index_names(conn, [k for k, _n in rows]) if rows else []
    except Exception as exc:  # noqa: BLE001 - 读不出台账：照实说
        return None, said(exc)
    finally:
        conn.close()
    if not rows:
        from bll.pricing.price_adjust import NO_LEDGER_SAID

        return None, NO_LEDGER_SAID
    got = {}
    if _has_content(content):
        got = _ask_model(content, _prompt(clock.today_str(), names), cfg=cfg, should_stop=should_stop)
    return reading_from(got, rows), ""


def asks(reading: Reading) -> tuple:
    """缺漏确认窗里问什么：([(键, 名字, 现在的值)], {键: [两边]})。读出来了、核得上的不问。"""
    out, choices = [], {}
    if not reading.order_date:
        out.append((ASK_DATE, LABELS[ASK_DATE], ""))
    if reading.b_choices:
        out.append((ASK_B, LABELS[ASK_B], ""))
        choices[ASK_B] = list(reading.b_choices)
    elif not reading.b_per_crate:
        out.append((ASK_B, LABELS[ASK_B], ""))
    if len(reading.ledgers) > 1:
        out.append((ASK_LEDGER, LABELS[ASK_LEDGER], ""))
        choices[ASK_LEDGER] = [name for _key, name in reading.ledgers]
    return out, choices


# ---------------------------------------------------------------- 落文件（界面线程）

def _pick_ledger(reading: Reading, answer: str) -> str:
    """人挑的那一份（照叫法或编号认）→ 编号；只有一份时就是它；认不出回空串。"""
    if len(reading.ledgers) == 1 and not answer:
        return reading.ledgers[0][0]
    answer = str(answer or "").strip()
    for key, name in reading.ledgers:
        if answer and answer in (key, name):
            return key
    return ""


def render(reading: Reading, *, conn, out_path=None, filled: dict | None = None) -> tuple:
    """落草案：(路径, 那一句)；做不了路径是空串、那一句是原因。人补的优先。"""
    from bll import dates
    from bll.errtext import said

    got = {k: str(v).strip() for k, v in (filled or {}).items() if str(v or "").strip()}
    raw_date = got.get(ASK_DATE, reading.order_date)
    raw_b = got.get(ASK_B, reading.b_per_crate)
    if not raw_date:
        return "", NO_DATE
    day = dates.parse(raw_date)
    if day is None:
        return "", NOT_A_DATE.format(v=raw_date)
    if not raw_b:
        return "", NO_PRICE
    b = _num(raw_b)
    if b is None:
        return "", NOT_A_PRICE.format(v=raw_b)
    key = _pick_ledger(reading, got.get(ASK_LEDGER, ""))
    if not key:
        return "", NO_LEDGER
    if conn is None:
        return "", NO_DB
    from bll.pricing.price_adjust import load_ledger
    from bll.pricing.wl_draft import build_draft_xlsx, draft_xlsx_to_exports, new_price_rows, pct_said

    try:
        ledger, why = load_ledger(conn, key)
    except Exception as exc:  # noqa: BLE001
        return "", said(exc)
    if ledger is None:
        return "", why
    order_date = dates.iso(day)
    try:
        triggered, pct, b_per_ton, rows = new_price_rows(ledger, b, order_date)
        if out_path is None:
            path = draft_xlsx_to_exports(ledger, order_date, b, triggered=triggered, pct=pct,
                                         b_per_ton=b_per_ton, rows=rows)
        else:
            build_draft_xlsx(ledger, order_date, b, out_path, rows=rows, triggered=triggered, b_per_ton=b_per_ton)
            path = out_path
    except ValueError as exc:
        return "", f"算不出：{exc}"
    except OSError as exc:
        return "", f"价格确认书草案存不下：{said(exc)}"
    head = "超过阈值，按公式调价" if triggered else "没超过阈值，单价调回原合同价"
    return str(path), (f"下单日期 {order_date}，原片价 B {_said(b)} 元/重箱（{_said(b_per_ton)} 元/吨），"
                       f"涨跌 {pct_said(pct)}，{head}；{len(rows)} 个原合同规格的新单价算好了。")
