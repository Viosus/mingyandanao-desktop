# -*- coding: utf-8 -*-
"""明言AI「知识库引导」的三个工具（2026-11-22，工具组 `kb_guide`）。

用户：「给知识库加一个引导。现在来看很多用户根本不知道要放什么文件和内容进什么库。需要有一个让明言助手对他们进行输入引导的流程。」
清单、判法、放进去的那几道闸都在 `bll/knowledge/guide.py`；这里只是对话那一层：

- `kb_guide_status`（只读）：资料类目清单每一类现在的样子——已有哪几份 / 还没有 / 厂里说没有 / 以后再说，每一类是什么、
  厂里通常叫它什么、放哪儿、放进去有什么用、怎么问、没有成文的怎么办；外加哪几样不放知识库、放哪儿，和别往知识库里放的东西；
- `kb_guide_put`（写）：把文件放进一类（不传编号 = 用户最近放进对话的那几份），或把他口述的内容记成这一类的一页知识。
  文件只新增、直接做（同 `kb_file_import`：认上导过的只报「已有」）；口述的记成待确认、直接做（同 `kb_page_propose`），
  带 `confirm_now` 当场生效的弹确认卡（「让知识生效的照旧弹卡」，同 `skill_propose` 的 confirm_now）；
- `kb_guide_mark`（写）：记厂里对一类的回答——没有这类资料 / 以后再说 / 清掉记号。只是引导自己的进度，直接做。

「现在有了哪几类」由程序认（零模型），模型只问、转述、把文件与回答交过来。结果印在工具条上：只说结果与原因（铁律 12）。
"""

from __future__ import annotations

import json


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _hidden_sections() -> dict:
    """这个人用不了的那几段（公司知识 / 行业通识）→ 那一句。判据同别的知识库工具（`kb_tools._section_refusal`）。"""
    from bll.ai.kb_tools import _section_refusal

    return {sec: why for sec, why in ((s, _section_refusal(s)) for s in ("pages", "industry")) if why}


#: 「还没有的」细列前几类，后面的只列名字（要细看带 category）。一次只问一两类，细节够用就行——
#: 对话历史不带工具结果，每一轮都要再看一遍现状；十几类全细列一次约 1.3 万 token（2026-11-22 真跑量的）
DETAIL_ROWS = 4


def _brief(cover) -> dict:
    """一类只列名字与现在的样子（细节带 category 再看）。"""
    from bll.knowledge import guide

    c = cover.category
    row = {"key": c.key, "名字": c.name, "第几批": c.batch, "现在": cover.text(),
           "放哪儿": guide.DEST_ZH.get(c.dest, c.dest)}
    if not c.is_page and c.where:
        # 不存知识页的那几类，去处照这一句说——简列里不带它，模型就凭名字猜去处
        #（2026-11-22 真跑时它凭名字猜去处；2026-12-04 起价目表在报价页「价目表」那一段）
        row["怎么放"] = c.where
    return row


def _review_line() -> str:
    """口述的内容这个人能不能让它当场生效（给模型看：决定带不带 confirm_now、记完怎么说）。"""
    from bll.auth import caps

    if caps.has(caps.KB_REVIEW):
        return ("口述记下的页缺省是待确认，确认之前不会被带上。这个人有「审核确认」："
                "内容念给他听、他说对了，kb_guide_put 带 confirm_now=true（弹一张确认卡，点了当场生效）。")
    return ("口述记下的页是待确认，要有「审核确认」的人在知识库「公司知识」里确认之后才会被带上；"
            "这个人没有这项权限，记完照实说「已记下，等审核的人确认后生效」，别说成已经生效。")


def _row(cover, *, full: bool = False) -> dict:
    from bll.knowledge import guide

    c = cover.category
    row = {"key": c.key, "名字": c.name, "第几批": c.batch, "现在": cover.text(),
           "放哪儿": guide.DEST_ZH.get(c.dest, c.dest)}
    if c.is_page:
        row["怎么带"] = guide.CARRY_ZH.get(c.carry, c.carry)
        if c.folder:
            row["文件夹"] = c.folder
    else:
        row["怎么放"] = c.where
    if c.needs_customer:
        row["按客户记"] = "放的时候要填 customer（哪一家客户的）"
    row.update({"是什么": c.what, "常见叫法": list(c.examples), "有什么用": c.use, "怎么问": c.ask,
                "没有成文的": c.no_file})
    if full and cover.titles:
        row["已有的"] = list(cover.titles[:60])
    return {k: v for k, v in row.items() if v not in ("", [], None)}


def kb_guide_status(conn, args: dict) -> str:
    """资料类目清单与现在的样子（只读）。args：batch（1 / 2，缺省全部）、only_missing（缺省 true：细列接下来该问的
    `DETAIL_ROWS` 类、后面还没有的只列名字；false = 每一类都列、只列名字与现在的样子）、
    category（只看一类，key 或名字；这时细列，连已有的那几份一起）。"""
    from bll.knowledge import guide

    hidden = _hidden_sections()
    if len(hidden) == 2:
        return f"{hidden['pages']}，没有查。"
    cats = guide.catalog()
    if not cats:
        return "资料类目清单没读到（config/knowledge_guide.example.yaml），没法引导。"
    covers, why = guide.coverage(conn, cats, hidden_sections=hidden)
    one = str(args.get("category") or "").strip()
    if one:
        cat = guide.find(one, cats)
        if cat is None:
            return f"清单里没有「{one}」这一类。有的是：" + "、".join(c.name for c in cats) + "。"
        cover = next(c for c in covers if c.category.key == cat.key)
        return _dump({"类目": _row(cover, full=True), **({"公司库": why} if why else {})})
    batch = str(args.get("batch") or "").strip()
    only_missing = args.get("only_missing", True) not in (False, "false", "否", 0, "0")
    shown = [c for c in covers if batch not in ("1", "2") or str(c.category.batch) == batch]
    have = {c.category.name: c.text() for c in covers if c.state == guide.HAVE}
    answered = {c.category.name: c.text() for c in covers if c.state in guide.MARKS}
    out: dict = {"进度": guide.progress_text(covers)}
    if have:
        out["已有的"] = have
    if answered:
        out["厂里答过的"] = answered
    if only_missing:
        missing = [c for c in shown if c.state == guide.MISSING]
        out["还没有的"] = [_row(c) for c in missing[:DETAIL_ROWS]]
        if missing[DETAIL_ROWS:]:
            out["后面还没有的"] = [{k: v for k, v in _brief(c).items() if k != "现在"} for c in missing[DETAIL_ROWS:]]
    else:
        out["类目"] = [_brief(c) for c in shown if c.state != guide.ELSE]
    odd = {c.category.name: c.text() for c in covers if c.state in (guide.UNKNOWN, guide.HIDDEN)}
    if odd:
        out["看不出来的"] = odd
    out["不放知识库的"] = [{"key": c.category.key, "名字": c.category.name, "是什么": c.category.what,
                         "放哪儿": guide.DEST_ZH.get(c.category.dest, c.category.dest), "怎么放": c.category.where}
                        for c in covers if c.state == guide.ELSE]
    avoid = guide.avoid_list()
    if avoid:
        out["别往知识库里放"] = avoid
    out["说明"] = ("放文件、记口述的内容用 kb_guide_put（category 照 key 抄）；厂里没有这一类、或者以后再说，用 kb_guide_mark 记。"
                 "「现在」是程序照标题与标签认的，认得不对以用户说的为准。"
                 "「还没有的」只细列接下来该问的几类，后面的只列名字；哪一类要细看（是什么、有什么用、怎么问），带 category 再调一次。")
    out["口述的"] = _review_line()
    if why:
        out["公司库"] = why
    return _dump(out)


def _category(args: dict):
    """args 的 category → (类, 认不出时那一句)。"""
    from bll.knowledge import guide

    raw = str(args.get("category") or "").strip()
    if not raw:
        return None, "参数缺失：category（kb_guide_status 交回的 key）"
    cats = guide.catalog()
    cat = guide.find(raw, cats)
    if cat is None:
        return None, f"清单里没有「{raw}」这一类。有的是：" + "、".join(f"{c.key}（{c.name}）" for c in cats) + "。"
    return cat, ""


def _has_text(args: dict) -> bool:
    return bool(str(args.get("title") or "").strip() and str(args.get("body") or "").strip())


def kb_guide_put(conn, args: dict, ctx=None) -> str:
    """把文件放进一类，或把口述的内容记成这一类的一页（写）。args：category、file_ids（不传 = 最近放进对话的那几份）、
    customer（这份资料是哪家客户的，可空）、title + body（口述的；给了就不看文件）、terms（命中词）、confirm_now。"""
    from bll.ai.file_tools import context_ids
    from bll.ai.kb_tools import _file_rows_of, _given, _section_refusal, _who
    from bll.ai.library_tools import hidden_refusal, split_hidden
    from bll.ai.tools import name_of
    from bll.knowledge import doc_digest, guide
    from bll.knowledge.model import looks_like_standard

    cat, why = _category(args)
    if cat is None:
        return why
    customer = str(args.get("customer") or "").strip()
    why = guide.put_refusal(cat, customer=customer, text=_has_text(args), terms=args.get("terms") or ())
    if why:
        return why
    refusal = _section_refusal(cat.section)
    if refusal:
        return f"{refusal}，没有放。"
    if _has_text(args):
        _ok, said = guide.put_text(conn, cat, args.get("title"), args.get("body"), customer=customer,
                                   terms=args.get("terms") or (), confirm=bool(args.get("confirm_now")),
                                   updated_by=_who())
        return said
    if str(args.get("title") or "").strip() or str(args.get("body") or "").strip():
        return "口述的内容缺标题或正文，没有记。"
    raw = args.get("file_ids")
    if not _given(raw):
        raw = context_ids(ctx)
    visible, hidden = split_hidden(conn, raw)
    if not visible and not hidden:
        return "没有要放的文件：对话里最近没有放进文件，也没有给 file_ids。"
    said: list[str] = []
    if hidden:
        said.append(hidden_refusal(conn, hidden, "没有放"))
    rows = _file_rows_of(conn, visible)
    no_industry = _section_refusal("industry") if cat.section == "pages" else ""
    items = []
    for fid in visible:
        row = rows.get(fid)
        if row is None:
            said.append(f"库里没有编号为 {fid} 的文件。")
            continue
        name = name_of(row) or f"文件 #{fid}"
        if no_industry and looks_like_standard(doc_digest.title_of(name)):
            said.append(doc_digest.STANDARD_REFUSED_SAID.format(name=name, why=no_industry))
            continue
        items.append(doc_digest.Item(name=name, file_id=fid))
    if items:
        outs = guide.put_files(conn, cat, items, updated_by=_who(), should_stop=getattr(ctx, "should_stop", None),
                               customer=customer)
        said += [o.said for o in outs if o.said]
    return " ".join(s for s in said if s) or "没有放。"


def kb_guide_put_asks(conn, args: dict) -> bool:
    """弹不弹确认卡：口述的内容要当场生效（confirm_now）才弹；放文件、记成待确认只新增，直接做。"""
    return bool(args.get("confirm_now")) and _has_text(args)


def _category_said(args: dict) -> tuple:
    """(这一类, 句子里的叫法)：清单上有的写「名字」这一类；没给、清单上没有的照实写。"""
    raw = str(args.get("category") or "").strip()
    cat, _why = _category(args)
    if cat is not None:
        return cat, f"「{cat.name}」这一类"
    return None, ("（没给是哪一类）" if not raw else f"「{raw}」（清单里没有这一类）")


def _file_ids(raw) -> list:
    """文件编号那一格（一串或一个）→ 整数列表（去重、保序；认不出的丢掉）。"""
    out: list = []
    for x in raw if isinstance(raw, (list, tuple)) else [raw]:
        try:
            n = int(str(x).strip())
        except (TypeError, ValueError):
            continue
        if n not in out:
            out.append(n)
    return out


def brief_kb_guide_put(conn, args: dict, ctx=None):
    """「放进知识库」那一句（`ToolSpec.brief`，2026-12-06）：口述的——在哪一类里新记哪一页、当场生效还是待确认；
    放文件——把哪几份放进哪一类（不传编号 = 最近放进对话的那几份，同 handler）。这一类的规矩过不了（`guide.put_refusal`，
    handler 同一道）就照那一句说。"""
    from bll.ai.file_tools import context_ids
    from bll.ai.kb_tools import _given
    from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, Row, file_said, listed
    from bll.knowledge import guide

    cat, where = _category_said(args)
    customer = str(args.get("customer") or "").strip()
    terms = args.get("terms") if isinstance(args.get("terms"), (list, tuple)) else ()
    words = [str(t).strip() for t in terms if str(t or "").strip()]
    rows = [Row("哪一类", cat.name if cat is not None else where)]
    if customer:
        rows.append(Row("哪家客户", customer))
    if cat is not None:
        why = guide.put_refusal(cat, customer=customer, text=_has_text(args), terms=words)
        if why:
            return Brief(said=why, rows=tuple(rows))
    if _has_text(args):
        title = str(args.get("title")).strip()
        how = "存成待确认"
        if args.get("confirm_now"):
            from bll.auth import caps

            how = "当场生效" if caps.has(caps.KB_REVIEW) else "存成待确认（没有「审核确认」权限）"
        rows += [Row("标题", title), Row("正文", str(args.get("body")).strip())]
        if words:
            rows.append(Row("命中词", "、".join(words)))
        return Brief(said=f"在知识库{where}里新记一页「{title}」，{how}。", rows=tuple(rows), unit="页")
    raw = args.get("file_ids")
    files = [file_said(conn, i) for i in _file_ids(raw if _given(raw) else context_ids(ctx))]
    if not files:
        return Brief(said=f"把文件放进知识库{where}（没给是哪几份）。", rows=tuple(rows), unit="份")
    return Brief(said=f"把{listed(files, unit='份')}放进知识库{where}。", rows=tuple(rows),
                 lines=tuple(files) if len(files) > SHOWN_IN_SAID else (), unit="份")


def kb_guide_mark(conn, args: dict) -> str:
    """记厂里对一类的回答（写）。args：category、status（none 厂里没有这类资料 / later 以后再说 / clear 清掉记号）、note。"""
    from bll.ai.kb_tools import _section_refusal
    from bll.knowledge import guide
    from bll.knowledge.sources import current_proposer_label

    cat, why = _category(args)
    if cat is None:
        return why
    refusal = _section_refusal(cat.section if cat.is_page else "pages")
    if refusal:
        return f"{refusal}，没有记。"
    try:
        by = current_proposer_label()
    except Exception:  # noqa: BLE001
        by = ""
    _ok, said = guide.mark(conn, cat, str(args.get("status") or ""), note=str(args.get("note") or ""), by=by)
    return said


#: `kb_guide_mark` 的那一格（码或人话，认法同 `guide.mark`）→ 句子里的说法；空串 = 清掉记号
_MARK_SAID = {"none": "厂里没有", "没有": "厂里没有", "厂里没有": "厂里没有",
              "later": "以后再说", "以后再说": "以后再说", "先放着": "以后再说",
              "clear": "", "清掉": "", "取消": ""}


def brief_kb_guide_mark(conn, args: dict, ctx=None):
    """「记知识库引导的进度」那一句（`ToolSpec.brief`，2026-12-06）：把哪一类记成「厂里没有」/「以后再说」，或清掉记号。"""
    from bll.ai.tool_brief import Brief, Row

    cat, where = _category_said(args)
    status = str(args.get("status") or "").strip().lower()
    rows = [Row("哪一类", cat.name if cat is not None else where)]
    note = str(args.get("note") or "").strip()
    if status not in _MARK_SAID:
        return Brief(said=f"给知识库引导里{where}记进度（没说清记成什么）。", rows=tuple(rows))
    how = _MARK_SAID[status]
    rows.append(Row("记成", how or "清掉记号"))
    if note:
        rows.append(Row("备注", note))
    if not how:
        return Brief(said=f"清掉知识库引导里{where}的记号。", rows=tuple(rows))
    return Brief(said=f"把知识库引导里{where}记成「{how}」。", rows=tuple(rows))


__all__ = ["kb_guide_status", "kb_guide_put", "kb_guide_put_asks", "brief_kb_guide_put", "kb_guide_mark",
           "brief_kb_guide_mark"]
