"""报价用的公司知识（2026-10-22 用户：「当报价功能出现的时候，公司知识需要有配套的改进，有些文档会标记成适用于报价功能，
然后被调用」；追问「怎么调用」选了「报价页上摆出来」与「明言AI 报价时带上」，没选「读成计算参数」）。

**它不进算钱那一步**（铁律 1 / 3）：报价照旧全由程序按价目表、成本模型、本厂资料算；这里挑出来的页只做两件事——
- 报价页中间「相关知识」那一页摆给人看（`pick` 全摆、不裁）；
- 明言AI 的报价工具（`quote_preview`）把它接在结果后面交给模型，模型照着说口径（起步价、运费、付款这些），
  **钱照工具算出来的说**（`for_model`，按 `knowledge.yaml` 的 `budget_chars.quote` 整页取，装不下的点名略去）。

挑哪几页（判据只此一处）：
- 公司共享或自己的、**已确认**的公司知识页（客户档案 / 案例 / 制度文档 / 参考资料；规则、记忆、样本不算），
  「适用」是报价的、或「都适用 + 报价阶段」的（`model.is_quote_page`，后一种是老版编辑器强转过的样子）；
- **都适用的普通页不收**：设备与加工能力那些在对话、转格式里本来就带着，摆在报价页上是噪音；
- 写了客户 / 命中词的页只在这一份报价单的客户、或条目配置、标题里对得上时才收（判据同装配，`assemble.customer_hit`）。
- 参考资料（整份全文）报价页上照摆、能翻着看；交给模型时不整页带（几万字一份），对话里照旧按问题检索。

读页走 `sources.load_pages`（公司库读一次、顺手刷本机快照；连不上库按快照、再不行只有本机文件页），永不抛。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field

from bll.knowledge.model import QUOTE_FEATURE, QUOTE_STAGE, Page, is_quote_page

#: 交给模型那一段的抬头（只给模型看）
MODEL_HEAD = ("〔公司知识 · 报价：本厂标了用在报价上的几页，说起步价、运费、付款这些口径时照着说；"
              "钱照上面算出来的说，这里写的数不拿去改报价〕")


def _log(msg: str) -> None:
    print(f"[quote.knowledge] {msg}", file=sys.stderr, flush=True)


@dataclass
class QuoteKnowledge:
    """一份报价单用得上的知识页。`pages` 已排好（这家客户专用的在前）；`why` 是读不全时的原因（给人看的一句）。"""

    pages: list[Page] = field(default_factory=list)
    why: str = ""


def is_customer_page(page: Page) -> bool:
    """写了客户或命中词的页（只在对得上的报价单上出现，排在前面，报价页上标「这家客户」）。"""
    return bool(page.customer or page.match_terms)


def pick(pages, *, customer: str = "", probe: str = "", owner: str | None = None,
         cfg: dict | None = None) -> list[Page]:
    """从合好的页里挑这一份报价单用得上的（见文件头）。这家客户专用的排前，其余按级别、再按原来的先后。"""
    from bll.knowledge.assemble import customer_hit

    name = str(customer or "").strip()
    text = " ".join(t for t in (name, str(probe or "")) if t)
    chosen: list[tuple[tuple, Page]] = []
    for order, page in enumerate(pages or ()):
        if not is_quote_page(page) or page.status != "confirmed":
            continue
        if owner is not None and page.owner and page.owner != owner:
            continue
        if not customer_hit(page, customers=(name,) if name else (), probe=text, cfg=cfg):
            continue
        chosen.append(((0 if is_customer_page(page) else 1, -int(page.priority or 0), order), page))
    chosen.sort(key=lambda t: t[0])
    return [p for _k, p in chosen]


def load(conn, *, customer: str = "", probe: str = "", cfg: dict | None = None) -> QuoteKnowledge:
    """读页、挑页。永不抛：读不出来回空，`why` 里一句原因。"""
    try:
        from bll.knowledge.sources import load_pages

        pages, status = load_pages(conn, cfg=cfg)
    except Exception as exc:  # noqa: BLE001 - 知识层出任何错都不该拦住报价
        _log(f"读公司知识失败：{exc!r}")
        return QuoteKnowledge(why="公司知识这一次没读出来。")
    return QuoteKnowledge(pages=pick(pages, customer=customer, probe=probe, cfg=cfg),
                          why=str(status.get("db") or ""))


def for_model(knowledge: QuoteKnowledge, *, customer: str = "", probe: str = "",
              cfg: dict | None = None) -> str:
    """交给模型的那一段（没有可带的页回空串）。参考资料不整页带；预算按 `budget_chars.quote` 整页取，
    装不下的点名略去（同装配：级别「必带」的不裁）。"""
    from bll.knowledge.assemble import HEAD, Context, assemble

    pages = [p for p in knowledge.pages if p.kind != "reference"]
    if not pages:
        return ""
    name = str(customer or "").strip()
    ctx = Context(feature=QUOTE_FEATURE, stage=QUOTE_STAGE, customers=(name,) if name else (),
                  text_probe=" ".join(t for t in (name, str(probe or "")) if t))
    # owner 留 None：页在 `load` 时已按登录的人挑过（自己的个人页在里面），这里不再按人筛
    asm = assemble(ctx, cfg=cfg, pages=pages)
    if not asm.knowledge_text:
        return ""
    text = asm.knowledge_text.replace(HEAD, MODEL_HEAD, 1)
    if asm.omitted:
        titles = [p.title for p in pages if p.id in set(asm.omitted)]
        text += "\n（为省篇幅没带上的几页：" + "、".join(titles) + "）"
    return text
