"""格式页「任意文件 → 文字 / Excel」两条出口，以及「图片 / 扫描件 → CAD」的取图辅助。

三层的最后一层（2026-09-16）：`content.read_content`（省 token）→ `ai_convert`（qwen 主线 +
数字回查）→ 这里落文件并登记档案。产物一律写进 `<data_root>/exports`，登记走
`stores.register_export`，`doc_kind='converted'` 而不是缺省的 `export`——交付阶段数的是后者，
转一份 PDF 就把交付判成 done（同 `drawing_sheets` 那条教训）。**不入业务库**：
这两条出的是给人看的文件，不是料单 / 合同数据。

产物里必须把「怎么来的」写在明处：文字是抽的还是模型抄的、表是直接摆的还是 qwen 整理的、
数字回查查了什么**又没查什么**、哪几页没进来——读者拿到一份 xlsx，不该猜它可不可信。
**这里生成的话会原样印进产物与提示条，一律纯文字**（铁律 5）。

2026-10-05「临时信息」：整理页那个小文本框里的字经 `notes=` 交进来（`export_content_as` /
`export_doc_with_layout` / `plan_doc_with_layout` / 「其他」那条），由 `read_contents` 并成最后一份；
`src` 可以是空的（只有那段字）。「来源」那一行写出它（`_src_label`），只有它时产物叫「临时信息_…」
（`_src_stem`，经 `export_doc` / `export_table` 的 `stem=` 交进去）。**`export_text_file`（原样纯文字）
不收它**：那一条是零模型把文件里的电子文字原样抽出来，人手写的字本来就是字、抽一遍什么都不多，
混进去还会让产物上那句「文字是从文件里直接抽出来的」变成假话——整理页对它说「临时信息这一次没用上」。
不给 `notes` 的调用方（AI 工具、用例）行为逐字不变。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from bll import clock, errtext
from bll.formats.ai_convert import AiDoc, AiTable, AiText, extract_text, to_document, to_table
from bll.formats.content import NOTES_NAME, Content, first_page_png, read_contents
from bll.formats.excel_layouts import ExcelLayout, load_layout

#: 这两条出口登记用的单据类型。别改成 export（交付阶段数的是那个码）
DOC_KIND = "converted"


def _register(conn: sqlite3.Connection | None, path: Path | str) -> None:
    if conn is None or not path:
        return
    from bll.store.stores import register_export

    register_export(conn, str(path), doc_kind=DOC_KIND)


#: 钱字样。带这些字的提示**必须排在最前面**：它们说的是「这一格为什么空着」，
#: 被省略号吃掉就等于活没干成而没人说得清哪儿没干成（2026-09-16 对抗式复核）。
_MONEY_WORDS = ("合计", "定金", "货款", "余款", "金额", "单价")


def _money_first(flags: list[str]) -> list[str]:
    """带钱字样的排前面，其余按原序跟在后面。只换顺序，一条不删、一个字不改。"""
    money = [f for f in flags if any(w in f for w in _MONEY_WORDS)]
    rest = [f for f in flags if f not in money]
    return money + rest


def _out_dir() -> Path:
    from bll.exports import export_root

    return export_root()


def _paths_of(src) -> list[Path]:
    """`src` 可以是一份，也可以是几份（2026-09-18 用户「那就改成接受多份转」）。

    三条出口的签名一直写的是 `src: str | Path`，外面传进来的也一直是一份。现在允许
    传一串，**判据是「是不是字符串 / Path」而不是「是不是列表」**——路径本身就是可迭代的，
    照 `isinstance(src, Iterable)` 判会把一条路径拆成一串单字符。
    """
    if isinstance(src, (str, Path)):
        return [Path(str(src))]
    return [Path(str(p)) for p in src]


def _has_notes(notes) -> bool:
    return bool(str(notes or "").strip())


def _src_label(src, notes=None) -> str:
    """产物里那句「来源：」。几份的时候**把每一份都列出来**。

    只写第一份的名字，就等于产物上说「来源：A.pdf」而里面其实并着 B 和 C 的内容
    ——那是一句假话，而且拿到产物的人没法回头核对（同本仓反复记的那类）。
    整理页那段「临时信息」也是一份来源（2026-10-05）：并进来了就写出来，只有它时来源就是它。
    """
    items = _paths_of(src)
    if not items:
        return NOTES_NAME if _has_notes(notes) else ""
    if len(items) == 1:
        label = items[0].name
    else:
        label = f"{len(items)} 份文件：" + "、".join(p.name for p in items)
    return f"{label}；另有{NOTES_NAME}" if _has_notes(notes) else label


def _src_stem(src, notes=None) -> str:
    """产物文件名用的那一截（几份时用第一份加份数，免得文件名长得没法看）。
    一份文件都没有、只有临时信息时就叫「临时信息」（2026-10-05）。"""
    items = _paths_of(src)
    if not items:
        return NOTES_NAME if _has_notes(notes) else "转换"
    return items[0].stem if len(items) == 1 else f"{items[0].stem}等{len(items)}份"


def _salvage_doc(content: Content, why: str) -> AiDoc | None:
    """模型那一步没成，但文件里**确实读出了东西**时，兜一份半成品出来。

    2026-09-18 用户：「转格式的时候信息不全也需要能出一张填了一点但是没填完的表，
    不要直接不出了。」在此之前这几条出口是**整趟作废**：模型没整理出表、没读出逐片明细，
    就一个文件都不出，人手里什么都没有——而 `content` 里明明躺着抽出来的全文和几张表。

    **这不违背铁律 3**：铁律 3 禁的是「编一个数填进去」，不是「少填几格」。
    空着的格子仍然空着，**这里一个字都不补**；把读到的原文原样摆进去，
    再把「哪一步没成、为什么」写进 `flags`，读的人一眼看得出这是半成品。

    真的一个字都没读出来时返回 None——那时出一份空表只会让人以为转成功了。
    """
    grids = [(name, rows) for name, rows in (content.grids or []) if rows]
    text = (content.text or "").strip()
    if not grids and not text:
        return None
    tables = [(name, [str(c) for c in rows[0]], [[str(c) for c in r] for r in rows[1:]])
              for name, rows in grids if len(rows) >= 2]
    texts = [("从文件里读到的原文", text)] if text else []
    return AiDoc(
        doc_type="没整理完的半成品",
        tables=tables, texts=texts,
        note="这一份没有整理完：" + why,
        method=content.method or "只抽了文字，没经过模型整理",
        needs_review=True,
        flags=[why,
               "这是半成品：模型那一步没成，下面摆的是从文件里原样读到的内容，"
               "没有按单据的格式整理过，也没有逐格核对。缺的格子就空着——一个数都没有补。",
               "想要整理好的版本：换一种转法（比如先「提取文字」），"
               "或者把原件补全了再转一次。"],
        ok=True,
    )


def export_text_file(src: str | Path, *, conn: sqlite3.Connection | None = None,
                     cfg: dict | None = None, out_path: str | Path | None = None,
                     progress: Callable[[str], None] | None = None,
                     should_stop=None, **_ignored) -> tuple[str, str]:
    """提取全部文字 → .txt（utf-8-sig，记事本直接打开不乱码）。返回 (路径, 中文说明)。"""
    content = read_contents(_paths_of(src))
    if progress is not None:
        progress("已读出文件内容：" + (content.note or "")
                 + ("；正在让视觉模型逐字抄录……" if content.is_visual else ""))
    text = extract_text(content, cfg=cfg, should_stop=should_stop,
                        progress=(lambda n: progress(f"模型正在抄录：已收到 {n} 字……"))
                        if progress is not None else None)
    if not text.ok:
        return "", text.note or "没读出文字。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    out = Path(out_path) if out_path else folder / f"{_src_stem(src)}_文字_{clock.stamp()}.txt"
    head = [f"来源：{_src_label(src)}", f"这份文件是：{content.zh}",
            f"读取方式：{text.method}", f"说明：{text.note}"]
    if text.needs_review:
        head.append("注意：以下文字里有模型认出来的部分，属于识别件，逐字核对后才能采信。")
    head.extend(f"要注意的：{f}" for f in text.flags)
    body = "\n".join(head) + "\n" + "-" * 40 + "\n" + text.text
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body, encoding="utf-8-sig")
    except OSError as exc:
        return "", f"文字写不进导出目录：{errtext.said(exc)}"
    _register(conn, out)
    return str(out), f"已提取文字：{len(text.text)} 字，出到 {out.name}。{text.note}"


#: 版式 key → 渲染那种单据的函数名（都在 bll/exports_*，与接单页「导出合同 / 导出订单」同一份代码）
_SHEET_RENDERERS = {
    "contract": ("bll.exports_contract_xls", "render_contract_with_detail_sheet"),
    "contract_flat": ("bll.exports_contract_xls", "render_contract_flat_sheet"),
    "order": ("bll.exports_order_xls", "render_order_sheet"),
    "statement": ("bll.exports_statement_xls", "render_statement_sheet"),
    "statement_plain": ("bll.exports_statement_xls", "render_statement_plain_sheet"),
}

#: 有独立文书渲染器的那几种版式 = **整份文书**（模板本身就是 xlsx，只出得了 Excel；
#: 走的是「qwen 填表单 → 套厂里那份真模板」那条路，不是通用摆表）。
#: 界面上有三处要按它分支，**判据只此一份**——各写一份的下场是加一种单据时
#: 修了一处、另外两处还错着（2026-09-17 加对账单时差点又这样）。
DOC_LAYOUTS = frozenset(_SHEET_RENDERERS)


#: 「其他」：人自己放一份空白表当版式（2026-09-20 用户）。不在 `DOC_LAYOUTS` 里
#: ——它没有固定模板、也没有独立渲染器，走 `bll/formats/custom_form` 那条逐格填的路。
CUSTOM_LAYOUT = "other"


@dataclass
class DocPlan:
    """**还没落文件**的一份单据：qwen 已经填完，等人确认缺漏（2026-09-20 用户第 1 条）。

    为什么要把「填」和「落文件」劈开：填要调模型，几十秒，必须在线程里；而「缺了哪几格，
    要不要就这样出」得问人，弹窗只能在 GUI 线程上。劈开之后线程只管填，主线程拿着
    `asks` 弹一次窗，把人补的值并回 `values` 再渲染——渲染是纯 openpyxl，快，
    接单页那条路本来就在主线程上做。

    `asks` = **模板上有这一格、而模型没填出来**的那些（key, 表上的标签, 现在的值）。
    判据是确定性的（扫模板的 `{{key}}`，减掉模块自己填的那几格），不是让模型自评缺不缺。
    """

    kind: str = "layout"          # layout = 厂里那几种版式；custom = 人放进来的空白表
    layout_key: str = ""
    title: str = ""
    form: object = None           # FormResult（layout）/ CustomFill（custom）
    blank: object = None          # custom 那条的 BlankForm
    asks: list = field(default_factory=list)      # [(key, label, value)]
    flags: list = field(default_factory=list)
    ok: bool = False
    note: str = ""
    #: 这一次按哪几条规则填的（标题）；AI 复查之后仍没守住、要人看一眼的那几处（2026-09-30）
    rule_titles: list = field(default_factory=list)
    review_open: list = field(default_factory=list)
    #: 「我的记忆」（2026-10-06）：按记忆预填的空格（格 → 值）、能勾「以后都这样」的格、这一单认出的需方
    remembered: dict = field(default_factory=dict)
    rememberable: list = field(default_factory=list)
    customer: str = ""
    #: 程序规则预填的本厂写法（2026-10-09）：格 → 值。确认窗里那一行名字后面标「（本厂缺省）」——
    #: 那是厂里定下的写法，不是猜的；人改了照人填的，清空了就不补
    factory: dict = field(default_factory=dict)


def _plan_asks(form, layout: ExcelLayout) -> list[tuple[str, str, str]]:
    """模板上有、模型没填出来的那几格，加上程序执行的规则要问人的那几项（加工要求里原件没写的工序，2026-10-09）。
    `_MODULE_FILLS` 已在 `template_blanks` 里剔掉。"""
    from bll.formats.ai_form import PROGRAM_ASK
    from bll.formats.excel_layouts import template_blanks

    values = getattr(form, "values", {}) or {}
    out: list[tuple[str, str, str]] = []
    for blank in template_blanks(layout):
        if str(values.get(blank.key) or "").strip():
            continue
        out.append((blank.key, blank.label or blank.key, ""))
    for ask in getattr(form, "program_asks", []) or []:
        out.append((PROGRAM_ASK + ask.name, ask.name, ask.prefill))
    return out


def plan_doc_with_layout(src: str | Path, *, layout_key: str,
                         template: str | Path | None = None,
                         cfg: dict | None = None,
                         progress: Callable[[str], None] | None = None,
                         should_stop=None, notes: str | None = None, reviewed=None,
                         **_ignored) -> DocPlan:
    """读文件 + 让 qwen 填表单，**到此为止不落文件**。慢的那一半都在这里，放线程里跑。

    `notes`：整理页那段「临时信息」（2026-10-05），并进原文当最后一份；不给 = 老行为。
    `reviewed`：人在逐格核对窗里核过的料单表（2026-10-06），逐片明细用它，见 `fill_doc_form`。"""
    if layout_key == CUSTOM_LAYOUT:
        return _plan_custom(src, template, cfg=cfg, progress=progress, should_stop=should_stop,
                            notes=notes)

    from bll.formats.ai_form import fill_doc_form

    plan = DocPlan(layout_key=layout_key, title=_LAYOUT_ZH.get(layout_key, layout_key))
    content = read_contents(_paths_of(src), notes=notes)
    if progress is not None:
        progress(f"已读出文件内容：{content.note or ''}；正在让 qwen 把它填成单据……")
    form = fill_doc_form(content, layout_key, cfg=cfg, should_stop=should_stop,
                         progress=(lambda n: progress(f"qwen 正在填表：已收到 {n} 字……"))
                         if progress is not None else None, say=progress, reviewed=reviewed)
    plan.form = form
    if not form.ok:
        plan.note = form.note or "没填出这份单据。"
        return plan
    plan.flags = list(form.flags)
    plan.rule_titles = list(getattr(form, "rule_titles", []) or [])
    from bll.formats.rule_review import open_items

    plan.review_open = open_items(getattr(form, "review", None))
    layout = load_layout(layout_key)
    if layout.ok:
        plan.asks = _plan_asks(form, layout)
    from bll.formats.ai_form import PROGRAM_ASK

    plan.factory = {k: v for k, _label, v in plan.asks if k.startswith(PROGRAM_ASK) and v}
    _apply_memory(plan, form, layout_key)
    plan.ok = True
    return plan


def _apply_memory(plan: DocPlan, form, layout_key: str) -> None:
    """「我的记忆」里的常用值预填空着的格、标出哪几格能勾「以后都这样」（2026-10-06）。

    用户拍板「临时信息 > 原件 > 记忆」：只填**空着的**格（`asks` 本来就只有模型没填出来的那几格），
    值是这个人自己以前确认过的，不是猜的。常用值从不发给模型。没登录 / 没有记忆一律不动。"""
    try:
        from bll.knowledge import memory

        owner = memory.who()
        if not owner:
            return
        plan.customer = str((getattr(form, "values", {}) or {}).get("customer") or "").strip()
        keys = [k for k, _label, _v in plan.asks]
        plan.rememberable = [k for k in keys if memory.rememberable(k, customer=plan.customer)]
        pages, _why = memory.load_mine(None)
        picked = memory.select(pages, owner=owner, feature="format", layout=layout_key,
                               customer=plan.customer)
        plan.remembered = {k: v for k, v in picked.values.items()
                           if k in keys and memory.rememberable(k, customer=plan.customer)}
        plan.asks = [(k, label, plan.remembered.get(k, value)) for k, label, value in plan.asks]
    except Exception as exc:  # noqa: BLE001 - 记忆取不到不该拦住出单
        import sys

        print(f"[memory] 预填常用值没成: {exc!r}", file=sys.stderr, flush=True)


def _plan_custom(src: str | Path, template: str | Path | None, *, cfg: dict | None,
                 progress: Callable[[str], None] | None, should_stop,
                 notes: str | None = None) -> DocPlan:
    """「其他」：人放进来的那张空白表当版式，让 qwen 逐格填。"""
    from bll.formats.custom_form import fill_blank_form, read_blank_form

    plan = DocPlan(kind="custom", layout_key=CUSTOM_LAYOUT, title="其他（自己放的版式）")
    if not template:
        plan.note = "选了「其他」，但还没把当版式的那份空白表放进框里。"
        return plan
    blank = read_blank_form(template)
    plan.blank = blank
    if not blank.ok:
        plan.note = blank.why
        return plan
    plan.title = f"其他（按「{blank.name}」）"
    content = read_contents(_paths_of(src), notes=notes)
    if progress is not None:
        progress(f"已读出文件内容：{content.note or ''}；正在让 qwen 按「{blank.name}」逐格填……")
    got = fill_blank_form(content, blank, cfg=cfg, should_stop=should_stop,
                          progress=(lambda n: progress(f"qwen 正在填表：已收到 {n} 字……"))
                          if progress is not None else None)
    plan.form = got
    plan.flags = list(got.flags)
    if blank.truncated:
        plan.flags.append(blank.truncated)
    if not got.ok:
        plan.note = got.note or "没按这张表填出任何一格。"
        return plan
    plan.ok = True
    return plan


def render_plan(plan: DocPlan, *, conn: sqlite3.Connection | None = None,
                out_path: str | Path | None = None,
                filled: dict | None = None) -> tuple[str, str]:
    """把 `plan_doc_with_layout` 的结果落成文件。`filled` 是人在确认窗里补的那几格。

    **人补的值优先**（铁律 2：数字不由 LLM 静默落地——人明确写进去的那一份才作数）。
    """
    if not plan.ok:
        return "", plan.note or "没填出这份单据。"
    if plan.kind == "custom":
        return _render_custom(plan, conn=conn, out_path=out_path, filled=filled)

    import importlib

    form = plan.form
    values = dict(getattr(form, "values", {}) or {})
    data = dict(getattr(form, "data", {}) or {})
    said_filled = ""
    answered: list[str] = []
    from bll.formats.ai_form import PROGRAM_ASK

    # 程序规则要问人、而这一次没人填的那几项（确认窗关着、或人清空了）：加工要求里空着，说一句（2026-10-09）
    unasked = [label for key, label, _v in plan.asks
               if key.startswith(PROGRAM_ASK) and not str((filled or {}).get(key) or "").strip()]
    if filled:
        got = {k: str(v).strip() for k, v in filled.items() if str(v or "").strip()}
        if got:
            # 并进来之后程序那几道确定性的处理再跑一遍（日期写法、中空默认交期，2026-10-06）
            from bll.formats.ai_form import apply_answers

            values, data, answered = apply_answers(values, data, got)
            # 哪几格来自「我的记忆」、哪几格是人这一次写的，分开说（2026-10-06）
            from_memory = [k for k, v in got.items() if plan.remembered.get(k) == v]
            # 程序规则预填的本厂写法、人没改就点了（2026-10-09）：不算「你手填的」，apply_answers 那一句已经点名补了什么
            from_factory = [k for k, v in got.items() if k not in from_memory and plan.factory.get(k) == v]
            typed = len(got) - len(from_memory) - len(from_factory)
            bits = []
            if typed:
                bits.append(f"其中 {typed} 格是你在确认窗里手填的")
            if from_memory:
                from bll.formats.ai_form import _short_label

                names = {k: label for k, label, _v in plan.asks}
                bits.append("这几格按你记下的填（原件上没有）："
                            + "、".join(_short_label(names.get(k, k)) or k for k in from_memory))
            said_filled = ("　" + "；".join(bits) + "。") if bits else ""

    where = _SHEET_RENDERERS.get(plan.layout_key)
    mod = importlib.import_module(where[0])
    render = getattr(mod, where[1])
    try:
        # `allow_empty=True`：格式页这条路是「从一份文件里读出多少算多少」，
        # 读不出逐片明细也要出一份表体空着的单据（2026-09-18 用户「不要直接不出了」）。
        # 接单页那条路不传它，没有明细照旧当场拦住。
        out, missing, note = render(data, values, out_path=out_path, allow_empty=True)
    except PermissionError as exc:
        return "", errtext.said(exc)
    except (ValueError, OSError) as exc:
        return "", errtext.said(exc)
    _register(conn, out)
    said = f"已按《{plan.title}》的版式出好：{note}{said_filled}"
    if plan.rule_titles:
        # 这次按哪几条规则填的（2026-09-30 用户「怎么查验 qwen 是否漏读？用户怎么知道？」）：
        # 规则发没发给它是程序的事、可以说死；守没守住看下面「要注意的」里 AI 复查那一句
        said += (f"　这次按 {len(plan.rule_titles)} 条规则填的："
                 + "、".join(f"【{t}】" for t in plan.rule_titles))
    flags = list(plan.flags) + list(answered) + list(missing)
    if unasked:
        flags.append("加工要求里这几项原件没写、也没人填，空着：" + "、".join(unasked))
    if flags:
        said += "　要注意的：" + "；".join(_money_first(flags))
    said += "　这份是模型从原文读出来再套版式的，签字盖章之前逐格核对"
    return str(out), said


def _render_custom(plan: DocPlan, *, conn, out_path, filled: dict | None) -> tuple[str, str]:
    """「其他」：把填好的格子写进那张空白表的副本。`filled` 的 key 就是格子号（A1 这样）。"""
    from bll.exports import export_root
    from bll.formats.custom_form import render_blank_form

    blank, got = plan.blank, plan.form
    cells = list(got.cells)
    said_filled = ""
    if filled:
        by_ref = {str(k).strip().upper(): str(v).strip() for k, v in filled.items()
                  if str(v or "").strip()}
        if by_ref:
            cells = [(ref, by_ref.pop(ref, value)) for ref, value in cells]
            cells.extend(by_ref.items())
            said_filled = f"　其中 {len(filled)} 格是你在确认窗里手填的。"
    if out_path is None:
        out_path = Path(export_root()) / f"{Path(blank.name).stem}-已填-{clock.stamp()}.xlsx"
    try:
        out, notes = render_blank_form(blank, cells, out_path)
    except (OSError, ValueError) as exc:
        return "", f"写不出这份表：{errtext.said(exc)}"
    _register(conn, out)
    said = f"已按你放进来的《{blank.name}》填好：{'；'.join(notes)}{said_filled}"
    flags = list(plan.flags)
    if flags:
        said += "　要注意的：" + "；".join(_money_first(flags))
    said += ("　这一条是模型照着你那张表逐格填的，我们只保证没覆盖表上原有的字、"
             "数字在原文里查得到——落在哪一格对不对，要你自己看一遍")
    return str(out), said


def export_doc_with_layout(src: str | Path, *, layout_key: str,
                           conn: sqlite3.Connection | None = None,
                           cfg: dict | None = None, out_path: str | Path | None = None,
                           progress: Callable[[str], None] | None = None,
                           should_stop=None, notes: str | None = None,
                           **_ignored) -> tuple[str, str]:
    """一份文件 → 厂里那种单据（**真模板，不是一张光秃秃的表**）。

    2026-09-16 用户：「转化出的 excel 的合同格式完全不对，导出这一步的填表你必须让 ai 来，
    模块理解不了内容。」在此之前选了版式也只是把模板的 7 个表头文字塞进提示词，
    落文件走的仍是通用两页工作簿——抬头、合同号、提货方式、加工要求、合计、条款、落款全没有，
    而且**选版式比不选还差**（钉死的 7 列里放不下玻璃配置，产品名称分组行被整段丢掉）。

    现在：qwen 把原文填成一份表单（`bll/formats/ai_form`），再交给接单页那条路**同一份**
    渲染代码（`render_contract_sheet` / `render_order_sheet`）。版式、算术、打勾、缺项如实报
    都归模块（铁律 1）。

    2026-09-20 起这个函数**只是把 `plan_doc_with_layout` + `render_plan` 串起来**
    （界面那条路要在两者中间弹一次确认窗，见 DocPlan）。**别再往这儿加逻辑**——
    加在这里界面那条路就读不到，两条路出来的单据会不一样，正是本仓反复记的
    「同一份文件两个答案」。不弹窗的调用方（用例、AI 工具）行为逐字不变。

    这条出口的提示**一句都不截**：产物是一份要签字盖章的文书，模板里没有「说明」页
    可以兜底，提示条是唯一的交代通道（2026-09-16 对抗式复核：最要紧的「合计金额对不上」
    正好被省略号吃掉，而合同上合计三格空着、没人说得清为什么）。
    """
    where = _SHEET_RENDERERS.get(layout_key)
    if where is None and layout_key != CUSTOM_LAYOUT:
        # 「订货明细」那种没有独立文书，仍走通用表
        return export_content_as(src, fmt="xlsx", conn=conn, cfg=cfg, out_path=out_path,
                                 layout_key=layout_key, progress=progress,
                                 should_stop=should_stop, notes=notes)
    plan = plan_doc_with_layout(src, layout_key=layout_key, cfg=cfg, progress=progress,
                                should_stop=should_stop, notes=notes, **_ignored)
    # 不弹确认窗的这条（对话、用例）：空着的格按「我的记忆」里的常用值补，结果里点名（2026-10-06）
    return render_plan(plan, conn=conn, out_path=out_path,
                       filled=dict(plan.remembered) or None)


#: 版式 key → 中文名（说话用）
_LAYOUT_ZH = {"contract": "加工承揽合同（附明细表）",
              "contract_flat": "加工承揽合同（不附明细）",
              "order": "订单", "detail": "订货明细",
              "statement": "对账单（带序号）", "statement_plain": "对账单（不带序号）"}


def export_content_as(src: str | Path, *, fmt: str = "xlsx",
                      conn: sqlite3.Connection | None = None,
                      cfg: dict | None = None, out_path: str | Path | None = None,
                      layout_key: str = "",
                      progress: Callable[[str], None] | None = None,
                      should_stop=None, notes: str | None = None,
                      **_ignored) -> tuple[str, str]:
    """把文件内容整理成一张表 → xlsx / pdf / docx。

    `layout_key`：用户在第二个下拉里选的厂里单据版式（空 = 不指定，qwen 自己看着整理）。
    2026-09-16 用户「excel 转 pdf 的时候也需要可以选择导出的格式」——所以版式对三种产物都管用，
    不只 Excel。

    **不指定那条走 `to_document`，不是平表**（2026-09-16 用户「这次是文字一点都没提取出来」）：
    平表 {headers, rows} 里没有加工要求、合同号、需方的位置，模型于是一个都不给。
    钉死了版式的那条仍走 `to_table`——那边列结构是版式说了算，不该由模型另开一套。

    `notes`：整理页那段「临时信息」（2026-10-05），并进原文当最后一份；`src` 可以是空的
    （只有临时信息），产物就叫「临时信息_整理_…」。不给 = 老行为，文件名与来源一个字不变。
    """
    label = _src_label(src, notes)
    # 文件名那一截只在有临时信息时另给（老行为是从「来源」那句里取，不动它）
    stem = _src_stem(src, notes) if _has_notes(notes) else ""
    if not layout_key:
        content = read_contents(_paths_of(src), notes=notes)
        if progress is not None:
            progress(f"已读出文件内容：{content.note or ''}；正在让 qwen 把有用的信息整理出来……")
        doc = to_document(content, cfg=cfg, should_stop=should_stop,
                          progress=(lambda n: progress(f"qwen 正在整理：已收到 {n} 字……"))
                          if progress is not None else None)
        if not doc.ok:
            # **整理没成也要出一份半成品**（2026-09-18 用户「不要直接不出了」）：
            # 文件里读到的原文与表原样摆进去，缺的格子空着，说明里写清是半成品。
            doc = _salvage_doc(content, doc.note or "模型没整理出内容。")
            if doc is None:
                return "", (content.note or "这份文件里一个字都没读出来，没东西可转。")
        return export_doc(doc, fmt=fmt, source_name=label, conn=conn,
                          out_path=out_path, content=content, stem=stem)
    content, table, err = _organize(src, cfg, layout_key, progress, "表", should_stop,
                                    notes=notes)
    if err:
        doc = _salvage_doc(content, err)
        if doc is None:
            return "", err
        return export_doc(doc, fmt=fmt, source_name=label, conn=conn,
                          out_path=out_path, content=content, stem=stem)
    return export_table(table, fmt=fmt, source_name=label, conn=conn,
                        out_path=out_path, content=content, stem=stem)


def _organize(src, cfg, layout_key: str, progress, doing: str, should_stop=None,
              notes: str | None = None):
    """三条「整理成一张表」的出口共用的前半段：读内容 → qwen 整理（可带版式）。

    返回 (content, table, 出错时的中文说明)。`notes` = 整理页那段临时信息（2026-10-05）。
    """
    content = read_contents(_paths_of(src), notes=notes)
    layout = load_layout(layout_key) if layout_key else None
    if progress is not None:
        which = f"，按《{layout.title}》的版式" if (layout is not None and layout.ok) else ""
        progress(f"已读出文件内容：{content.note or ''}；正在让 qwen 整理成{doing}{which}……")
    table = to_table(content, cfg=cfg, layout=layout, should_stop=should_stop,
                     progress=(lambda n: progress(f"qwen 正在整理：已收到 {n} 字……"))
                     if progress is not None else None)
    if not table.ok:
        return content, table, (table.note or "没整理出表。")
    return content, table, ""


def _note_lines(table: AiTable, content: Content, source_name: str) -> list[str]:
    """产物里那几句「怎么来的」。三种产物共用一份，免得三处说法不一致。"""
    lines = [f"来源：{source_name}", f"这份文件是：{content.zh}",
             f"整理方式：{table.method}", f"说明：{table.note}"]
    if table.needs_review:
        lines.append("这张表要人核对之后才能采信：数字回查只查了每个数字在不在原文里，"
                     "查不出它落在哪一列哪一行；行列对不对、有没有串行，要对着原件看一眼。")
    else:
        lines.append("这张表是逐格照搬原表摆出来的，没有经过模型。")
    lines.extend(table.flags)
    return lines


#: 三种产物的写法（转 Excel / 转 PDF / 转 Word 共用同一份表，只是落成不同文件）
TABLE_FORMATS = {"xlsx": "Excel", "pdf": "PDF", "docx": "Word"}


def export_table(table: AiTable, *, fmt: str, source_name: str,
                 conn: sqlite3.Connection | None = None,
                 out_path: str | Path | None = None,
                 content: Content | None = None,
                 extra_notes: list[str] | None = None,
                 stem: str = "") -> tuple[str, str]:
    """一张已经整理好的表 → xlsx / pdf / docx。三条出口共用，免得三处写法各走各的。

    `extra_notes`：接在说明后面逐条印的内容（PDF / Word 版的字段与成段文字走这里；
    Excel 版自己有「信息」「文字」两页，不走这条）。
    `stem`：产物文件名那一截。不给就照老样子从 `source_name` 里取（2026-10-05 起只有带着
    临时信息时调用方才给——「X；另有临时信息」这种来源取不出像样的文件名）。
    """
    if fmt not in TABLE_FORMATS:
        return "", f"还不会出「{fmt}」这种格式。"
    if not table.ok or not table.headers:
        return "", table.note or "没有可写的表。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    stem = stem or Path(source_name).stem or "转换"
    out = Path(out_path) if out_path else folder / f"{stem}_整理_{clock.stamp()}.{fmt}"
    notes = (_note_lines(table, content, source_name) if content is not None
             else [f"来源：{source_name}", f"整理方式：{table.method}", f"说明：{table.note}",
                   *table.flags])
    notes = list(notes) + list(extra_notes or [])
    if fmt == "xlsx":
        path = write_table_xlsx(table, out, source_name=source_name, content=content)
        if not path:
            return "", "表写不进导出目录。"
    elif fmt == "pdf":
        from bll.formats.pdf_cn import render_table_pdf

        path, said = render_table_pdf(out, title=f"{stem}（{table.method}）",
                                      headers=table.headers, rows=table.rows, footers=notes)
        if not path:
            return "", said
    else:
        try:
            from docx import Document
        except ImportError:
            return "", "没有安装 python-docx，出不了 Word；Excel / PDF / DXF 不受影响。"
        doc = Document()
        doc.add_heading(stem, level=1)
        t = doc.add_table(rows=1, cols=max(len(table.headers), 1))
        for i, head in enumerate(table.headers):
            t.rows[0].cells[i].text = head
        for row in table.rows:
            cells = t.add_row().cells
            for i, value in enumerate(row):
                cells[i].text = value
        for line in notes:
            doc.add_paragraph(line)
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            doc.save(str(out))
        except OSError as exc:
            return "", f"Word 写不出去：{errtext.said(exc)}"
        path = str(out)
    _register(conn, path)
    said = (f"已整理成 {TABLE_FORMATS[fmt]}：{len(table.rows)} 行 {len(table.headers)} 列，"
            f"出到 {Path(path).name}。{table.note}")
    if table.flags:
        shown = _money_first(table.flags)
        said += "　要注意的：" + "；".join(shown[:3]) + ("…" if len(shown) > 3 else "")
    return str(path), said


def export_doc(doc: AiDoc, *, fmt: str, source_name: str,
               conn: sqlite3.Connection | None = None,
               out_path: str | Path | None = None,
               content: Content | None = None,
               stem: str = "") -> tuple[str, str]:
    """`AiDoc`（字段 + 表 + 成段文字）→ xlsx / pdf / docx。

    Excel 版分页摆：信息 / 内容（行最多的那张表）/ 其余的表各一页 / 文字 / 说明。
    PDF 与 Word 只有一条正文，所以主表照摆、字段与成段文字接在表后面逐条印——
    **一条都不许省**（用户要的就是加工要求这类文字，掉在这一步等于没抽）。
    """
    if fmt != "txt" and fmt not in TABLE_FORMATS:
        return "", f"还不会出「{fmt}」这种格式。"
    if not doc.ok:
        return "", doc.note or "没读出内容。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    stem = stem or Path(source_name).stem or "转换"     # `stem` 的口径同 `export_table`
    out = Path(out_path) if out_path else folder / f"{stem}_整理_{clock.stamp()}.{fmt}"

    if fmt == "txt":
        # 「提取文字 → 整理成文字」（2026-09-22）：字段、每张表、成段文字全摆进一份 txt，
        # 表格用竖线排成行；末尾接「说明」（怎么来的、要不要核）。一条都不省。
        lines = [f"【{doc.doc_type or '整理结果'}】来源：{source_name}", ""]
        if doc.fields:
            lines.append("【信息】")
            lines.extend(f"{name}：{value}" for name, value in doc.fields)
            lines.append("")
        for title, heads, rows in doc.tables:
            lines.append(f"【表：{title}】（{len(rows)} 行）")
            lines.append(" | ".join(heads))
            lines.extend(" | ".join(str(c) for c in r) for r in rows)
            lines.append("")
        for title, body in doc.texts:
            lines.append(f"【{title}】")
            lines.append(body)
            lines.append("")
        lines.append("【说明】")
        lines.extend(_doc_note_lines(doc, content, source_name))
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")   # 记事本直接打开不乱码
        except OSError:
            return "", "文件写不进导出目录。"
        _register(conn, out)
        counted = sum(len(rows) for _t, _h, rows in doc.tables)
        said = (f"已整理成文字：{len(doc.fields)} 个字段、{len(doc.tables)} 张表（共 {counted} 行）、"
                f"{len(doc.texts)} 段文字，出到 {out.name}。{doc.note}")
        if doc.flags:
            shown = _money_first(doc.flags)
            said += "　要注意的：" + "；".join(shown[:3]) + ("…" if len(shown) > 3 else "")
        return str(out), said

    if fmt != "xlsx":
        main = doc.main_table
        if main is not None:
            _title, headers, rows = main
        else:
            # 一张表都没有（纯文字单据）：把字段摆成两列，正文接在后面
            headers, rows = ["项目", "内容"], [[k, v] for k, v in doc.fields]
        table = AiTable(headers=headers, rows=rows, ok=bool(headers and rows),
                        needs_review=doc.needs_review, method=doc.method,
                        note=doc.note, flags=list(doc.flags))
        if not table.ok:
            return "", doc.note or "没有可写的内容。"
        return export_table(table, fmt=fmt, source_name=source_name, conn=conn,
                            out_path=out_path, content=content,
                            extra_notes=_doc_body_lines(doc, skip_main=main is not None),
                            stem=stem)

    path = write_doc_xlsx(doc, out, source_name=source_name, content=content)
    if not path:
        return "", "文件写不进导出目录。"
    _register(conn, path)
    counted = sum(len(rows) for _t, _h, rows in doc.tables)
    said = (f"已整理成 Excel：{len(doc.fields)} 个字段、{len(doc.tables)} 张表（共 {counted} 行）、"
            f"{len(doc.texts)} 段文字，出到 {Path(path).name}。{doc.note}")
    if doc.flags:
        shown = _money_first(doc.flags)
        said += "　要注意的：" + "；".join(shown[:3]) + ("…" if len(shown) > 3 else "")
    return str(path), said


def _doc_body_lines(doc: AiDoc, *, skip_main: bool) -> list[str]:
    """PDF / Word 版里接在表后面的那几段：字段、其余的表、成段文字。"""
    lines: list[str] = []
    if doc.fields:
        lines.append("这份单据上的信息：")
        lines.extend(f"{name}：{value}" for name, value in doc.fields)
    main = doc.main_table
    for title, heads, rows in doc.tables:
        if skip_main and main is not None and (title, heads, rows) == main:
            continue
        lines.append(f"另一张表《{title}》：")
        lines.append(" | ".join(heads))
        lines.extend(" | ".join(r) for r in rows)
    for title, body in doc.texts:
        lines.append(f"{title}：")
        lines.append(body)
    return lines


def _doc_note_lines(doc: AiDoc, content: Content | None, source_name: str) -> list[str]:
    """产物「说明」页那几句「怎么来的」。口径与 `_note_lines` 一致。"""
    lines = [f"来源：{source_name}"]
    if content is not None:
        lines.append(f"这份文件是：{content.zh}")
    if doc.doc_type:
        lines.append(f"看着是：{doc.doc_type}")
    lines.append(f"整理方式：{doc.method}")
    lines.append(f"说明：{doc.note}")
    if doc.needs_review:
        lines.append("这份东西要人核对之后才能采信：数字回查只查了每个数字在不在原文里，"
                     "查不出它落在哪一列哪一行；字段与成段文字是模型从原文里挑出来的，"
                     "有没有漏、有没有挑错，要对着原件看一眼。")
    lines.extend(doc.flags)
    return lines


def write_doc_xlsx(doc: AiDoc, out: Path, *, source_name: str = "",
                   content: Content | None = None) -> str:
    """`AiDoc` → 分页的 xlsx：信息 / 内容 / 其余的表 / 文字 / 说明。

    **空的页不摆**——摆一页空白表比不摆更容易让人以为「这份单据上就是没有」。
    """
    from bll.exports import _write_tables

    sheets: list[tuple[str, tuple, list[dict]]] = []
    if doc.fields:
        sheets.append(("信息", (("k", "项目"), ("v", "内容")),
                       [{"k": name, "v": value} for name, value in doc.fields]))
    main_i = max(range(len(doc.tables)), key=lambda i: len(doc.tables[i][2]), default=-1)
    used: set[str] = set()
    for i, (title, heads, rows) in enumerate(doc.tables):
        keys = [f"c{j}" for j in range(len(heads))]
        columns = tuple(zip(keys, [h or f"列{j + 1}" for j, h in enumerate(heads)]))
        name = "内容" if i == main_i else (title or f"表{i + 1}")
        while name in used:                       # 同名两张表会被写成一页，宁可后缀编号
            name = f"{name}_{i + 1}"
        used.add(name)
        sheets.append((name, columns, [dict(zip(keys, row)) for row in rows]))
    if doc.texts:
        sheets.append(("文字", (("t", "这是什么"), ("b", "原文")),
                       [{"t": title, "b": body} for title, body in doc.texts]))
    notes = _doc_note_lines(doc, content, source_name)
    sheets.append(("说明", (("n", "序"), ("t", "说明")),
                   [{"n": str(i), "t": t} for i, t in enumerate(notes, start=1)]))
    try:
        written = _write_tables(sheets, out)
    except OSError:
        return ""
    return str(written)


def export_scan_table_as(src: str | Path = "", *, scan_table=None, fmt: str = "xlsx",
                         layout_key: str = "", source_name: str = "",
                         conn: sqlite3.Connection | None = None,
                         out_path: str | Path | None = None,
                         **_ignored) -> tuple[str, str]:
    """**已经核对勾选过的料单表** + 选定的厂里版式 → xlsx / pdf / docx，零模型调用。

    2026-09-16：选了版式而手上已经有料单表时走这条，不再去问 qwen——料单表里每一格
    都是人核过的原值，再抄一遍既慢又可能和核过的那份对不上（同一份文件两个答案最糟）。
    """
    from bll.formats.excel_layouts import load_layout, rows_from_scan

    if scan_table is None:
        return "", "没有料单表，出不了这一份。"
    source_name = source_name or _src_label(src)
    layout = load_layout(layout_key)
    if not layout.ok:
        return "", layout.why or f"版式「{layout_key}」用不了。"
    headers, rows, said = rows_from_scan(scan_table, layout)
    if not rows:
        return "", "一行都没勾上，没有可转的内容——有问题的行改好了才让勾。"
    table = AiTable(headers=headers, rows=rows, ok=True, needs_review=False,
                    layout=layout.key, flags=list(said),
                    method=f"按《{layout.title}》的版式逐格摆（没有经过模型）",
                    note=(f"料单表 {len(rows)} 行，按《{layout.title}》的表体版式摆。"
                          "值全是你核对勾选过的那一份，一个字没改"))
    return export_table(table, fmt=fmt, source_name=source_name, conn=conn, out_path=out_path)


def write_table_xlsx(table: AiTable, out: Path, *, source_name: str = "",
                     content: Content | None = None) -> str:
    """AiTable → xlsx：「内容」表按表头摆；「说明」表逐条印来源、方式、回查与截断提示。"""
    from bll.exports import _write_tables

    keys = [f"c{i}" for i in range(len(table.headers))]
    columns = tuple(zip(keys, [h or f"列{i + 1}" for i, h in enumerate(table.headers)]))
    items = [dict(zip(keys, row)) for row in table.rows]
    notes = (_note_lines(table, content, source_name) if content is not None
             else [f"来源：{source_name}", f"整理方式：{table.method}", f"说明：{table.note}",
                   *table.flags])
    note_items = [{"n": str(i), "t": t} for i, t in enumerate(notes, start=1)]
    try:
        written = _write_tables([("内容", columns, items),
                                 ("说明", (("n", "序"), ("t", "说明")), note_items)], out)
    except OSError:
        return ""
    return str(written)


def export_drawing_pdf(src: str | Path, *, conn: sqlite3.Connection | None = None,
                       out_path: str | Path | None = None, page_mode: str = "auto",
                       progress: Callable[[str], None] | None = None,
                       should_stop=None, **_ignored) -> tuple[str, str]:
    """CAD 图纸 → PDF（2026-09-17 用户「dwg 没法转 pdf 和图片」）。

    分页怎么定、为什么不装新依赖，全在 `bll/dwg/to_pdf.py` 的文件头。
    `should_stop` 一路交到排版那一层（2026-10-04：原先被 `**_ignored` 吞掉，按停止没用）；
    进度按页报（「正在排版：第 i / n 页」），不再先许一句「一两分钟」。
    """
    from bll.dwg.to_pdf import render_pdf

    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    stem = Path(str(src)).stem or "图纸"
    out = Path(out_path) if out_path else folder / f"{stem}_图纸_{clock.stamp()}.pdf"
    got = render_pdf(src, out, mode=page_mode, should_stop=should_stop, progress=progress)
    if not got.ok:
        return "", got.note or "这份图纸没转出来。"
    _register(conn, got.path)
    said = f"已转成 PDF：{got.note}，出到 {Path(got.path).name}。"
    if got.flags:
        said += "　要注意的：" + "；".join(got.flags[:3])
    return got.path, said


def _unique(path: Path) -> Path:
    """同一秒里出两份同名的（`A.dwg` 与 `A.dxf`）不许互相盖掉：撞名就在后面接 _2、_3……"""
    if not path.exists():
        return path
    for k in range(2, 1000):
        cand = path.with_name(f"{path.stem}_{k}{path.suffix}")
        if not cand.exists():
            return cand
    return path


def _flags_said(flags: list[str], limit: int) -> str:
    if not flags:
        return ""
    more = f"等 {len(flags)} 条" if len(flags) > limit else ""
    return "　要注意的：" + "；".join(flags[:limit]) + more


def export_drawings_pdf(paths, *, merge: bool, conn: sqlite3.Connection | None = None,
                        out_path: str | Path | None = None, should_stop=None,
                        progress: Callable[[str], None] | None = None,
                        names: list[str] | None = None, page_mode: str = "auto",
                        **_ignored) -> tuple[list[str], str]:
    """几份 CAD 图纸 → PDF：分开转（每份一份 PDF）或并成一份（2026-10-14 用户「放几份图纸转pdf的时候
    就问用户是分开转还是并成一份」）。返回 (产物路径列表, 一句话)；`merge=True` 时列表最多一份。

    - `page_mode`：分页办法（auto / sheet / layout / whole / tile），对每一份都管用（`bll/dwg/to_pdf`）；
    - `names`：产物命名与书签用的显示名（云端取回的件按内容寻址命名，路径的名字认不出是哪份）；没给按路径的名字；
    - `out_path`：并成一份时是那一份的路径；分开转时当**目录**用（给的是一个 .pdf 文件名就取它所在的目录）；
      都没给落导出目录；
    - 并成一份：一份画不出来就整份不出并点名（`to_pdf.render_pdfs`）；
    - 分开转：画不出来的那几份点名、其余照出；**按了停止就一份都不留**（已经出的也删掉，同图纸转图片那条：
      半套和整套从外观上分不出缺了哪几份），所以登记放在全部画完之后；
    - 登记照单份那一条（`doc_kind='converted'`）。
    """
    from bll.dwg.to_pdf import STOPPED_NOTE, render_pdf, render_pdfs

    items = _paths_of(paths) if paths else []
    if not items:
        return [], "没有要转的图纸。"
    given = list(names or [])
    shown = [str(given[i]) if i < len(given) and given[i] else p.name for i, p in enumerate(items)]
    try:
        folder = _out_dir()
    except OSError as exc:
        return [], f"导出目录建不出来：{errtext.said(exc)}"
    stamp = clock.stamp()

    if merge:
        first = Path(shown[0]).stem or "图纸"
        stem = first if len(items) == 1 else f"{first}等{len(items)}份"
        out = Path(out_path) if out_path else _unique(folder / f"{stem}_图纸_{stamp}.pdf")
        got = render_pdfs(items, out, mode=page_mode, names=shown, should_stop=should_stop,
                          progress=progress)
        if not got.ok:
            return [], got.note or "这几份图纸没并成一份。"
        _register(conn, got.path)
        said = (f"已把 {len(items)} 份图纸并成一份 PDF：共 {got.pages} 页，"
                f"出到 {Path(got.path).name}。") + _flags_said(got.flags, 4)
        return [got.path], said

    if out_path:
        dest = Path(out_path)
        dest = dest.parent if dest.suffix.lower() == ".pdf" else dest
    else:
        dest = folder
    made: list[str] = []
    lines: list[str] = []
    failed: list[str] = []
    flags: list[str] = []
    stopped = False
    for i, (p, name) in enumerate(zip(items, shown), start=1):
        if should_stop is not None and should_stop():
            stopped = True
            break
        prefix = f"第 {i} / {len(items)} 份「{name}」："
        say = (lambda text, _p=prefix: progress(_p + text)) if progress is not None else None
        target = _unique(dest / f"{Path(name).stem or '图纸'}_图纸_{stamp}.pdf")
        got = render_pdf(p, target, mode=page_mode, should_stop=should_stop, progress=say)
        if got.stopped:
            stopped = True
            break
        if not got.ok:
            failed.append(f"{name}：{(got.note or '没转出来。').rstrip('。')}")
            continue
        made.append(got.path)
        lines.append(f"{Path(got.path).name}（{got.note}）")
        flags += [f"{name}：{f}" for f in got.flags]
    if stopped:
        for one in made:
            try:
                Path(one).unlink()
            except OSError:
                pass
        return [], STOPPED_NOTE
    for one in made:
        _register(conn, one)
    bits = []
    if made:
        bits.append(f"已转成 {len(made)} 份 PDF：" + "、".join(lines) + "。")
    if failed:
        bits.append("没转出来的：" + "；".join(failed) + "。")
    return made, "".join(bits) + _flags_said(flags, 4)


def export_drawing_images(src: str | Path, *, conn: sqlite3.Connection | None = None,
                          page_mode: str = "auto", dpi: int = 150,
                          progress: Callable[[str], None] | None = None,
                          should_stop=None, **_ignored) -> tuple[str, str]:
    """CAD 图纸 → PNG（一页一张）。**登记的是第一张**，其余在同一个目录里。

    `should_stop` / 进度同 `export_drawing_pdf`（2026-10-04）。
    """
    from bll.dwg.to_pdf import render_images

    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    stem = Path(str(src)).stem or "图纸"
    got = render_images(src, folder, mode=page_mode, dpi=dpi, stem=f"{stem}_{clock.stamp()}",
                        should_stop=should_stop, progress=progress)
    if not got.ok:
        return "", got.note or "这份图纸没转出来。"
    for one in got.images:
        _register(conn, one)
    said = f"已转成图片：{got.note}，出到 {Path(got.images[0]).name} 那一批。"
    if got.flags:
        said += "　要注意的：" + "；".join(got.flags[:3])
    return got.images[0], said


def pdf_to_images(src: str | Path, *, conn: sqlite3.Connection | None = None,
                  dpi: int = 150, progress: Callable[[str], None] | None = None,
                  should_stop=None, **_ignored) -> tuple[str, str]:
    """PDF → PNG（一页一张）。**不经过模型**，就是把每一页渲出来。"""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return "", "这台机器缺少 pypdfium2，出不了图片。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    p = Path(str(src))
    stem = f"{p.stem}_{clock.stamp()}"
    made: list[str] = []
    stopped = False
    from bll import pdfium_guard

    try:
        # pdfium 不是线程安全的（bll/pdfium_guard）：开、每一页渲染、关各在锁里一段；
        # 停不停、报进度、存 PNG 都在段外
        with pdfium_guard.held():
            doc = pdfium.PdfDocument(str(p))
        try:
            with pdfium_guard.held():
                total = len(doc)
            for i in range(total):
                if should_stop is not None and should_stop():
                    stopped = True
                    break
                if progress is not None:
                    progress(f"正在渲第 {i + 1} / {total} 页……")
                with pdfium_guard.held():     # 开页一段、渲染一段
                    page = doc[i]
                with pdfium_guard.held():
                    try:
                        img = pdfium_guard.render_pil(page, scale=max(0.5, float(dpi)) / 72.0)
                    finally:
                        page.close()
                one = folder / (f"{stem}_第{i + 1}页.png" if total > 1 else f"{stem}.png")
                img.save(str(one))
                made.append(str(one))
        finally:
            with pdfium_guard.held():
                pdfium_guard.close_quietly(doc)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[any_export] PDF 渲图失败 {p}: {exc!r}", file=sys.stderr, flush=True)
        return "", "这份 PDF 渲不成图片（文件可能损坏或加了密）。"
    if stopped:
        # 停下来不留半套（同图纸转图片那条）：缺了后面几页的一批图片看不出缺了
        for one in made:
            try:
                Path(one).unlink()
            except OSError:
                pass
        return "", "已停下，这一次没有出文件。"
    if not made:
        return "", "这份 PDF 一页都没有。"
    for one in made:
        _register(conn, one)
    return made[0], (f"已转成图片：{len(made)} 张（{dpi} dpi），"
                     f"出到 {Path(made[0]).name} 那一批。")


def image_for_cad(src: str | Path) -> tuple[str, str]:
    """「图片转 CAD」那两条吃扫描件 PDF / gif / tif 时，先落一张 PNG 再交给原有出口。

    返回 (PNG 路径或原图路径, 错误说明)。**按内容判**（2026-09-16 用户「不要让后缀影响功能」）：
    原生就是 png / jpg 的原样返回，别的一律渲染 / 转码成 PNG。
    """
    from bll.formats.sniff import sniff

    p = Path(str(src))
    got = sniff(p)
    if not got.is_image_like:
        return "", (got.why or f"「{p.name}」是{got.zh}，不是图片也不是扫描件——"
                               "描图底与自动描线要的是一张图。")
    if got.kind == "image":
        try:
            head = p.open("rb").read(8)
        except OSError as exc:
            return "", f"这张图片读不了：{exc.strerror or '打不开'}"
        if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff"):
            return str(p), ""          # png / jpg 原有出口本来就认，不用转一道
    data, err = first_page_png(p)
    if err:
        return "", err
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    out = folder / f"{p.stem}_底图_{clock.stamp()}.png"
    try:
        out.write_bytes(data)
    except OSError as exc:
        return "", f"底图写不进导出目录：{errtext.said(exc)}"
    return str(out), ""


# 老名字 `export_content_xlsx`（转调 `export_content_as(fmt="xlsx")`）2026-10-04 卡顿与瘦身第五波删了：
# 它的注释说「AI 工具与已有用例还在用」，查实 AI 工具（bll/ai/file_tools）调的是 `export_content_as`，
# 只剩三条用例在用，用例改成直接调 `export_content_as(..., fmt="xlsx")`。

__all__ = ["AiDoc", "AiTable", "AiText", "Content", "DOC_KIND", "ExcelLayout", "TABLE_FORMATS",
           "export_content_as", "export_doc", "export_doc_with_layout", "export_drawings_pdf",
           "export_scan_table_as", "export_table", "export_text_file", "image_for_cad",
           "write_doc_xlsx", "write_table_xlsx"]
