"""AI 收件箱页签上摆的字与判据（2026-10-27 网页版第 7 期从 `ui/widgets/inbox_panel.py` 挪过来，电脑版与网页版同一份）。

页签只摆一份 `bll/inbox/service.InboxResult`，业务一件不做；这里是「摆成什么样」的那一半：每一行的名字、值、从哪来、
悬停全文、哪几行能补答、「值」那一格摆不摆下拉、下拉里摆着哪一个、右键菜单有哪几项、产品明细与尺寸展开的那几行、
工艺审核 / 工厂能不能做 / 客户标准对国标那几组怎么分、合同草稿那一行的字、复制追问清单那一句、右键「问 AI」那一句
（`ask_about`，2026-11-01：网页版有，电脑版这一页签的右键还没有这一项）。
电脑版 `InboxPanel`（Qt 树）与网页版 `web/server/routers/inbox.py`（交给浏览器的 JSON，`payload`）都只调这里——
**改页签上的字或判据改这一份**，两边一起变。界面上的字只许是名字、数据、结果（铁律 12）；纯文字（铁律 5）。

下拉那一格（2026-10-21 / 10-22 用户：「更改为可直接勾选的是/否」「做成下拉式列表，如果核查出来了是选项中的某一项，
直接显示此选项」）：单选题没着落（没收到 / 没收齐 / 有冲突 / 可推断 / 人工填的 / 已确认）那一行摆下拉，列这一项的全部选项；
推断出来的、人定的正好是一个选项时下拉直接摆着它；没收到的摆灰色「未提供」；没收齐、有冲突的不摆选项。
选一个不用再写什么、后面也不跟着问的选项当场记下（可推断的、选的正好是推断的那一个 = 确认推断）；要写具体的、
后面跟着要问几项的弹小窗（`choose_plan`）。

有冲突的那一行（2026-12-12 用户：「审单查出几份文件说法不一样时，人要能在审单里挑对的那一个」）：下拉里先摆几份资料各写的
那几种、每一种后面写是哪份资料说的（`said_values` / `cell_entries`，`ItemResult.said` 一份判据——页签、网页版、订单助手卡、
问人的那一句都照它摆）；单选题再接上清单上其余的选项，填空题接「其他…」（自己写，弹补答小窗）。人在这一行上填过
（含 2026-12-07 之前没记 `seen` 的老格子）的，下拉上摆着他填的那一个，冲突照旧标红。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

#: 能补答的状态
ASKABLE = ("missing", "partial", "conflict", "inferred", "manual", "confirmed")
#: 「值」那一格摆下拉的状态（2026-10-21）：同能补答的
INLINE = ASKABLE
#: 下拉直接摆着核查出来的那个选项的状态（2026-10-22）：推断出来的、人定的。没收齐、有冲突的不摆
SHOWS_PICK = ("inferred", "manual", "confirmed")
#: 页签上那棵树的三列
COLUMNS = ("项", "值", "从哪来")
#: 下拉上的名字去掉问卷上那半句（「是（附图纸）」→「是」，「我司送货（附位置）」→「我司送货」）
_OPTION_NOTE_RE = re.compile(r"（(?:附|提供|需提供)[^）]*）$")
#: 没收到时值那一格（铁律 3）
NOT_PROVIDED = "未提供"
#: 说明那一组的名字
NOTES_GROUP = "说明"


def option_name(option: str) -> str:
    """一个选项在键上叫什么。"""
    return _OPTION_NOTE_RE.sub("", str(option or "")).strip() or str(option or "")


def group_key(text: str) -> str:
    """分组的名字（去掉后面的条数与结论），重摆时按它记住哪几组展开着。"""
    return re.split("[（：]", str(text or ""), maxsplit=1)[0]


def inline(res) -> bool:
    """这一行在「值」那一格摆下拉直接选吗：单选题、有选项、状态没着落或是人答的；填空题有冲突时也摆
    （2026-12-12：几份资料各写的那几种挑一个，或「其他…」自己写，`cell_entries`）。附件类不摆。"""
    spec = res.spec
    if spec.kind == "choice":
        return bool(spec.options) and res.status in INLINE
    return spec.kind != "file" and res.status == "conflict" and bool(said_values(res))


def sources(evidences) -> str:
    """「从哪来」那一格：几份资料的名字。"""
    return "；".join(dict.fromkeys(str(e.source) for e in evidences if str(e.source or "")))


def tooltip(res) -> str:
    """一行的悬停全文（数据）：状态、说明、每一份证据、依据或原文、收件规则与人工判断那几句。"""
    from bll.inbox.checklist import STATUS_ZH

    level = "（重要）" if getattr(res.spec, "important", False) else ""
    lines = [f"{res.spec.label}{level}：{STATUS_ZH.get(res.status, res.status)}"]
    if res.note:
        lines.append(res.note)
    for e in res.evidences:
        bit = f"{e.source}：{e.value}" if e.source else str(e.value)
        if e.lines and e.scope:
            bit += f"（{e.scope}，{e.lines} 行）"
        if e.partial:
            bit += f"；{e.partial}"
        lines.append(bit)
        if e.rule:
            lines.append(f"  依据：{e.rule}")
        elif e.quote and e.quote != e.value:
            lines.append(f"  原文：{e.quote}")
    # 收件规则与这一单的人工判断（按哪条规则、谁几号确认、理由、待审核、要等哪一项……都是数据，`policy.apply` 拼好的）
    lines += [str(x) for x in (getattr(res, "rule_notes", ()) or ()) if str(x)]
    return "\n".join(lines)


def quote_of(e) -> str:
    """打开出处文件时要停到的那一句：证据的原文片段，没有就用读到的值（2026-10-21，见 `bll/inbox/source_locate`）。"""
    if e is None:
        return ""
    return str(getattr(e, "quote", "") or getattr(e, "value", "") or "").strip()


def piece_quote(p) -> str:
    """产品明细 / 尺寸展开的那一行停到哪一句：原文片段，没有就用产品名（同上）。"""
    return str(getattr(p, "quote", "") or getattr(p, "name", "") or "").strip()


def draft_state_text(state: dict) -> str:
    """草稿那一行的字：排着 / 正在转 / 几点转好的 / 没转成的原因（数据与结果）。"""
    status = str(state.get("status") or "")
    if status == "queued":
        return "排队中"
    if status == "running":
        return "正在转"
    if status == "failed":
        why = str(state.get("why") or "").strip()
        return f"没转成：{why}" if why else "没转成"
    made = str(state.get("made_at") or "").strip()
    # 「2026-10-21 14:30:05」只摆月日时分
    short = made[5:16] if len(made) >= 16 and made[4] == "-" else made
    n = len(state.get("files") or [])
    said = (f"{short} 转好" if short else "转好了") + (f"，{n} 份" if n > 1 else "")
    # 填完之后审单详情里人答的又改过（2026-12-12，`contract_draft.answers_stale`）：同预览那一格的「审单详情改过」
    return (said + ("，原件变了" if state.get("stale") else "")
            + ("，审单详情改过" if state.get("answers_stale") else ""))


def rule_ref(res) -> int | None:
    """「看规则」跳到哪一条：定了这一项的规则 > 待审核的 > 在等控制项定下来的。没有回 None。"""
    for got in ((getattr(res, "rule_ids", ()) or ()),
                tuple(x[0] for x in (getattr(res, "pending_rules", ()) or ()) if x),
                tuple(x[0] for x in (getattr(res, "waiting_rules", ()) or ()) if x)):
        for rid in got:
            if rid is not None and int(rid) > 0:
                return int(rid)
    return None


def row_label(res) -> str:
    """「项」那一格：「3. 钢化」（问卷上有题号的带题号）。"""
    return f"{res.spec.no}. {res.spec.label}" if res.spec.no else res.spec.label


def row_value(res) -> str:
    """「值」那一格的字：读到的值；待定 / 不用问的写那一句说明；没值的写「未提供」（铁律 3）。"""
    value = res.value
    if not value:
        value = res.note if res.status in ("pending", "not_needed") else NOT_PROVIDED
    return value


def row_where(res) -> str:
    """「从哪来」那一格：被放过的写按哪条规则 / 哪个人（2026-10-04）；别的写出处那几份资料（原文在悬停里）。"""
    excused_kind = str(getattr(res, "excused_kind", "") or "")
    where = str(getattr(res, "excused_by", "") or "") if excused_kind else ""
    return where or sources(res.evidences)


def important_missing(res) -> bool:
    """重要的项没收到（2026-10-14）：这一行的名字与值标红，同卡片上那枚状态片。2026-11-17 起另加粗（标红的不止它了）。"""
    return bool(getattr(res.spec, "important", False) and res.counts_as_missing)


# ---------------------------------------------------------------- 标红（2026-11-17）
#
# 用户：「在 ai 审单的详情界面里面加入标红的功能，以提醒用户哪些地方有问题，这样比较直观。」有问题 = 要人去补、去问、去定的：
# 算缺的项（没收到、没收齐，含必答与重要）、有冲突的项、世上没有的玻璃、工艺审核与工厂判断里外协 / 要确认的、
# 客户标准 / 客户要求与国标 / 内控标准不同的那几条、尺寸展开里没写宽高或数量的那几行。这几样所在的组，组名也标红
# （组收着也看得见）。可推断、判断不了（多半是设备参数没填，不是这一单的问题）、已收到、不用问的不标。
# 颜色是界面元素（铁律 5 / 12 都不在射程里）；电脑版画 `state.error`，网页版 `--state-error`，判据只此一份。

#: 组名标红的那几组（`InboxResult.groups` 的组名）
PROBLEM_GROUPS = ("没收到", "有冲突")


def row_problem(res) -> bool:
    """这一项有问题吗：算缺（没收到、没收齐）或有冲突。"""
    return res.status == "conflict" or bool(getattr(res, "counts_as_missing", False))


def group_problem(name: str) -> bool:
    return str(name or "") in PROBLEM_GROUPS


def status_problem(status: str) -> bool:
    """工艺审核 / 工厂能不能做的结论码有问题吗：外协、要确认。判断不了不算（多半是设备参数还没填）。"""
    from bll.inbox.capability import CONFIRM, OUTSOURCE

    return status in (OUTSOURCE, CONFIRM)


def piece_problem(key: str, piece) -> bool:
    """尺寸展开的那一行有问题吗：逐片的一行没写宽高或没写数量（同 `evidence.rows_evidence` 判没收齐的口径）。"""
    from bll.inbox import products as pm

    if key != pm.SIZES_KEY or not getattr(piece, "row", False):
        return False
    return not piece.has_size or not str(getattr(piece, "qty", "") or "").strip()


#: 按产品判那一段并进逐片时理由前面接的那一截（`process_review.review`）；格子里不摆
_BY_PRODUCT = "按产品判："
#: AI 照知识库判的理由末尾带的原文（`capability_ai._reason_text`）；格子里不摆、悬停照摆
_BASIS = "（依据："


def short_reason(text, status_zh: str = "") -> str:
    """一条理由在格子里的样子（2026-12-02 用户「工艺审核太过于啰嗦，语言越简洁越好」）：去掉「按产品判：」、
    末尾「（依据：知识库原文）」（原文在悬停里），以及与这一组结论相同的「外协：」「要确认：」开头（组名已经说了）。
    只有原文、没写理由的那条留原文。"""
    t = str(text or "").strip()
    if t.startswith(_BY_PRODUCT):
        t = t[len(_BY_PRODUCT):]
    head, sep, basis = t.partition(_BASIS)
    if sep:
        t = head.strip() or (basis[:-1] if basis.endswith("）") else basis).strip()
    if status_zh and t.startswith(status_zh + "："):
        t = t[len(status_zh) + 1:]
    return t.strip()


def _unfilled(reasons) -> list:
    return [x for x in reasons if x.endswith("还没填")]


def short_reasons(reasons, status_zh: str = "") -> str:
    """工艺审核那一格的理由（2026-11-17 用户「字太多」）：「某设备：某参数还没填」那一串（参数表没读全时每一片都列十来条、
    一模一样）收成一句「设备参数缺 N 项」；别的每条照 `short_reason` 收短、一样的只留一条；全文在悬停里。"""
    reasons = [str(x) for x in (reasons or ()) if str(x)]
    unfilled = _unfilled(reasons)
    rest = list(dict.fromkeys(s for s in (short_reason(x, status_zh) for x in reasons if x not in unfilled) if s))
    if unfilled:
        rest.append(f"设备参数缺 {len(unfilled)} 项")
    return "；".join(rest)


def reasons_tip(reasons) -> list:
    """悬停里的理由：每条全文（带依据），「还没填」的那一串只说一句「设备参数缺 N 项」（缺哪几项在「缺的设备参数」那一组）。"""
    reasons = [str(x) for x in (reasons or ()) if str(x)]
    unfilled = _unfilled(reasons)
    out = [x[len(_BY_PRODUCT):] if x.startswith(_BY_PRODUCT) else x for x in reasons if x not in unfilled]
    if unfilled:
        out.append(f"设备参数缺 {len(unfilled)} 项")
    return out


def first_source(res):
    """出处里第一份带文件编号的证据（双击 / 右键「打开出处文件」打开它、停在它那一句上）；没有回 None。"""
    return next((e for e in res.evidences if e.file_id), None)


def row_data(res, *, read_only: bool = False, loose: bool = False) -> dict:
    """一行背后记着的那几样（双击、右键、补答小窗按它办）。`read_only`：只许打开出处文件（补答、确认、不算缺、看规则都不摆）。
    `loose`：散件审单「审几个文件」那一页（2026-11-08，`bll/inbox/loose.py`；2026-12-12 起能答）——几份还没放进文件夹的文件
    只有填写、确认、撤回（`bll/inbox/loose_answers`），「不算缺」「还是要问」「看规则」是这一单的事，不摆。"""
    first = first_source(res)
    d = {"key": res.spec.key, "status": res.status, "file_id": first.file_id if first is not None else None,
         "quote": quote_of(first),
         "shown": res.value, "label": res.spec.label, "kind": res.spec.kind,
         "options": list(res.spec.options),
         "excusable": bool(getattr(res, "excusable", False)) and not read_only and not loose,
         "excused_kind": str(getattr(res, "excused_kind", "") or ""),
         "waived": bool(getattr(res, "waived_by", "")),
         "asked": bool(getattr(res, "asked_by", "")),
         "rule_ref": rule_ref(res),
         # 有冲突时几份资料各写的那几种（2026-12-12）：补答小窗里摆成能挑能改的下拉，一格不预填（铁律 3）
         "said": [s.value for s in said_values(res)] if res.status == "conflict" else []}
    if read_only:
        d["read_only"] = True
    elif loose:
        d["loose"] = True
    return d


# ---------------------------------------------------------------- 「值」那一格的下拉

#: 下拉里「其他…」那一项的值（2026-12-12）：选了它弹补答小窗自己写，不当场记任何东西
OTHER = "__other__"
#: 「其他…」那一项的名字
OTHER_NAME = "其他…"


@dataclass(frozen=True)
class Said:
    """一份资料上写着的一种说法（`ItemResult.said` 的一条）。`value` 是选了写进去的值（单选题是选项原文），
    `label` 是摆出来的字，`source` 是出处（几份并在一起，数据），`quote` 是原文片段，`norm` 是归一值。"""

    value: str
    label: str
    source: str = ""
    quote: str = ""
    norm: str = ""


def _plain(value) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).casefold()


def _option_of(spec, value: str) -> str:
    """一句值是不是清单上的一个选项（原文、去掉半句的名字都认）；不是回空串。"""
    if value in spec.options:
        return value
    k = _plain(value)
    return next((o for o in spec.options if k and (_plain(o) == k or _plain(option_name(o)) == k)), "")


def said_values(row) -> list:
    """这一行几份资料各写的什么（人工那一条不算，一种说法只摆一次、出处并在一起）——页签下拉、网页版、订单助手卡、
    问人的那一句都照它摆（2026-12-12，判据只此一份）。照 `ItemResult.said`；那一格是空的（手搭的结论、老结论）就照证据现算：
    单选题认得出选项的写选项原文，认不出的照原文写。"""
    spec = row.spec
    choice = spec.kind == "choice"
    got = list(getattr(row, "said", ()) or ())
    if got:
        out = []
        for n, text, src, quote in got:
            text = str(text or "")
            out.append(Said(value=text, label=option_name(text) if (choice and text in spec.options) else text,
                            source=str(src or ""), quote=str(quote or ""), norm=str(n or "")))
        return out
    from bll.inbox.checklist import INFERRED, MANUAL

    seen: dict = {}
    for e in getattr(row, "evidences", None) or ():
        raw = str(e.value or "").strip()
        if not raw or e.kind == MANUAL or getattr(e, "blank", False):
            continue
        value = (_option_of(spec, str(e.norm or "")) or _option_of(spec, raw) or raw) if choice else raw
        k = _plain(e.norm or value)
        src = f"按{e.rule}" if (e.kind == INFERRED and e.rule) else str(e.source or "")
        got_one = seen.get(k)
        if got_one is None:
            seen[k] = Said(value=value, label=option_name(value) if (choice and value in spec.options) else value,
                           source=src, quote=str(e.quote or "").strip(), norm=k)
        elif src and src not in got_one.source.split("；"):
            seen[k] = Said(value=got_one.value, label=got_one.label,
                           source=f"{got_one.source}；{src}" if got_one.source else src,
                           quote=got_one.quote, norm=got_one.norm)
    return list(seen.values())


def manual_value(row) -> str:
    """这一行上人填过的那一个（填写的原值；单选题认得出选项的写选项原文）；没填过回空串。"""
    from bll.inbox.checklist import MANUAL

    e = next((x for x in (getattr(row, "evidences", None) or ()) if x.kind == MANUAL and str(x.value or "").strip()),
             None)
    if e is None:
        return ""
    raw = str(e.value).strip()
    if row.spec.kind == "choice":
        return _option_of(row.spec, str(e.norm or "")) or _option_of(row.spec, raw)
    return raw


def cell_entries(res) -> list:
    """「值」那一格下拉里摆哪几项、按什么先后：[{value, label, note, said}]（`note` 是出处，数据）。

    - 单选题：清单上的全部选项；有冲突时几份资料说到的那几个排在前面、后面写是哪份资料说的；
    - 填空题有冲突：几份资料各写的那几种（带出处）、人填过的那一个（出处写人工）、最后「其他…」（`OTHER`）。"""
    spec = res.spec
    if spec.kind == "choice":
        notes: dict = {}
        if res.status == "conflict":
            for s in said_values(res):
                if s.value in spec.options and s.value not in notes:
                    notes[s.value] = s.source
        ordered = [o for o in notes] + [o for o in spec.options if o not in notes]
        return [{"value": o, "label": option_name(o), "note": notes.get(o, ""), "said": o in notes} for o in ordered]
    out, have = [], set()
    for s in said_values(res):
        if s.value and _plain(s.value) not in have:
            have.add(_plain(s.value))
            out.append({"value": s.value, "label": s.label, "note": s.source, "said": True})
    mine = manual_value(res)
    if mine and _plain(mine) not in have:
        from bll.inbox.checklist import MANUAL

        src = next((str(e.source or "") for e in res.evidences if e.kind == MANUAL), "")
        out.append({"value": mine, "label": mine, "note": src, "said": False})
    out.append({"value": OTHER, "label": OTHER_NAME, "note": "", "said": False})
    return out


def choice_values(res) -> tuple:
    """下拉一开始摆着哪一个（`cell_entries` 里的值）：推断出来的、人定的正好是一个选项时就是它；有冲突而人在这一行上
    填过的（2026-12-07 之前没记 `seen` 的老格子，或填了之后又来了新说法）摆他填的那一个（2026-12-12：原先什么都不摆，
    看着就是没选上；冲突照旧标红）；别的空着。"""
    if res.spec.kind != "choice":
        mine = manual_value(res) if res.status == "conflict" else ""
        return (mine,) if mine else ()
    options = list(res.spec.options)
    if res.status == "conflict":
        mine = manual_value(res)
        return (mine,) if mine in options else ()
    values = tuple(res.values or ()) if res.status in SHOWS_PICK else ()
    return (values[0],) if len(values) == 1 and values[0] in options else ()


def choice_shown(res) -> str:
    """下拉后面原来那句值（没收到的不写，下拉里已经是灰色「未提供」）。"""
    return "" if res.status == "missing" else str(res.value or "")


def cell_rest(shown: str, picked_name: str) -> str:
    """这一行原来的值里，下拉上摆着的那个选项之外还要写的那一截（「全钢（4 行）」的「（4 行）」、「其他：倒棱」的「倒棱」）。
    没摆选项就是整句。"""
    shown = str(shown or "").strip()
    name = str(picked_name or "")
    if not shown or shown == name:
        return ""
    if name and shown.startswith(name):
        return shown[len(name):].lstrip("：:").strip()
    return shown


def choose_plan(result, key: str, option: str) -> dict | None:
    """「值」那一格的下拉里选了 `option`（选项原文）之后怎么办。不在页签上 / 不是这一项的选项回 None。

    - {"do": "confirm", "value": 这一行原来的值}：可推断、选的正好是推断的那一个 = 确认推断；
    - {"do": "fill", "value": 选项}：不用再写什么、后面也不跟着问——当场记下；
    - {"do": "dialog", "spec", "choices", "follow", "preset"}：要写具体的、或后面跟着要问几项（小窗里一格都不预填，铁律 3）；
    - {"do": "other"}：选了「其他…」（`OTHER`）——弹补答小窗自己写（2026-12-12）。
    填空题有冲突那一行（2026-12-12）：选的是下拉里摆着的那几种之一（`cell_entries`）就是 {"do": "fill", "value": 那一种}。
    """
    from bll.inbox import checklist

    row = next((r for r in (result.items if result is not None else []) if r.spec.key == key), None)
    if row is None:
        return None
    spec = row.spec
    if option == OTHER:
        return {"do": "other"} if (spec.kind != "file" and inline(row)) else None
    if spec.kind != "choice":
        if not inline(row):
            return None
        hit = next((e["value"] for e in cell_entries(row) if e["value"] != OTHER and e["value"] == option), "")
        return {"do": "fill", "value": hit} if hit else None
    choices = tuple(c for c in (option,) if c in spec.options)
    if not choices:
        return None
    settled = {r.spec.key for r in result.items if r.status in checklist.SETTLED}
    specs = [r.spec for r in result.items]
    follow = {c: [f for f in checklist.follow_ups(specs, key, c) if f.key not in settled] for c in choices}
    if len(choices) == 1 and choices[0] not in spec.detail and not follow[choices[0]]:
        value = choices[0]
        if row.status == "inferred" and tuple(row.values or ()) == (value,):
            return {"do": "confirm", "value": row.value}
        return {"do": "fill", "value": value}
    current = tuple(row.values or ())
    preset = current[0] if len(current) == 1 and current[0] in choices else ""
    return {"do": "dialog", "spec": spec, "choices": choices, "follow": follow, "preset": preset}


def pick_dialog(plan: dict) -> dict:
    """`choose_plan` 回的 dialog 那一种 → 交给浏览器摆那扇小窗的那一份（网页版资源页「审单详情」与 AI审单页「审几个文件」
    同一份，2026-12-12 从 `web/server/routers/inbox.py` 挪来）：标题、几个选项、哪几个要写具体的、选了之后跟着问哪几项
    （每一项的名字、选项、要不要挂月历）。一格都不预填（铁律 3），`preset` 只是这一行原来那一个选项。"""
    from bll.widgets.date_kind import looks_like_date

    spec = plan["spec"]

    def field(child) -> dict:
        return {"key": child.key, "label": child.label, "kind": child.kind,
                "options": [{"value": o, "label": option_name(o)} for o in child.options],
                "date": looks_like_date(child.key, child.label)}

    seen: set = set()
    fields = []
    for c in plan["choices"]:
        for child in plan["follow"].get(c, []):
            if child.key not in seen:
                seen.add(child.key)
                fields.append(field(child))
    return {"key": spec.key, "title": f"填写：{spec.label}", "label": spec.label,
            "choices": [{"value": c, "label": option_name(c)} for c in plan["choices"]],
            "detail": [c for c in plan["choices"] if c in spec.detail],
            "follow": {c: [f.key for f in plan["follow"].get(c, [])] for c in plan["choices"]},
            "fields": fields, "preset": plan["preset"]}


# ---------------------------------------------------------------- 右键菜单

#: 菜单项的键 → 名字（只摆名字，铁律 12）
MENU_ZH = {"fill": "填写…", "confirm": "确认", "clear": "撤回", "excuse": "不算缺…", "unexcuse": "撤回不算缺",
           "ask": "这一单还是要问", "unask": "撤回要问", "rules": "看规则", "open": "打开出处文件",
           "temper": "逐片…"}


def menu_keys(d: dict) -> list:
    """这一行（`row_data` / 产品明细那一行）的右键菜单有哪几项，按这个先后摆。

    2026-10-04 按行多几项：不算缺…（现在算缺、判得）/ 撤回不算缺（这一单那一格还在，含被证据盖过去的）/
    这一单还是要问（按收件规则放过的）/ 撤回要问 / 看规则（有规则编号或待审核规则）。可推断行不变。"""
    if not isinstance(d, dict):
        return []
    if d.get("piece") or d.get("read_only"):
        # 产品明细那一行；散件审单的每一行（2026-11-08）：只许打开出处文件
        return ["open"] if d.get("file_id") else []
    keys = []
    if d["status"] in ASKABLE:
        keys.append("fill")
    if d["status"] == "inferred":
        keys.append("confirm")
    if d["status"] in ("manual", "confirmed"):
        keys.append("clear")
    if d.get("excusable"):
        keys.append("excuse")
    if d.get("waived"):
        keys.append("unexcuse")
    if d.get("excused_kind") == "rule" and not d.get("asked"):
        keys.append("ask")
    if d.get("asked"):
        keys.append("unask")
    if d.get("rule_ref"):
        keys.append("rules")
    if d.get("temper_pick"):
        keys.append("temper")           # 「钢化」那一行：逐片、逐层选（2026-12-07，`temper_pickable`）
    if d.get("file_id"):
        keys.append("open")
    if d.get("loose"):
        # 散件审单（2026-12-12）：只有填写、确认、撤回与打开出处文件（`row_data` 的 `loose`）
        keys = [k for k in keys if k in LOOSE_MENU]
    return keys


#: 散件审单那一页的右键里能有哪几项（2026-12-12）
LOOSE_MENU = ("fill", "confirm", "clear", "open")


def can_clear(d: dict) -> bool:
    """补答小窗里摆不摆「撤回」：人填过 / 确认过的，这一单「不算缺」「还是要问」那两种格也认（2026-10-04）。"""
    return d.get("status") in ("manual", "confirmed") or bool(d.get("waived")) or bool(d.get("asked"))


def double_click(d: dict) -> str:
    """双击这一行做什么：open（打开出处那份文件）/ answer（补答小窗）/ 空串。"""
    if not isinstance(d, dict):
        return ""
    if d.get("piece") or d.get("read_only"):
        return "open" if d.get("file_id") else ""
    if d["status"] in ("received",) and d.get("file_id"):
        return "open"
    if d["status"] in ASKABLE:
        return "answer"
    return ""


def followup(result) -> tuple[str, str]:
    """复制追问清单：(要复制的那一段, 说给人听的那一句)。没东西可复制时第一格是空串。"""
    text = result.followup_text() if result is not None else ""
    if result is None or not result.items:
        return "", "没有核对结果，没有追问清单"     # 清单没读到时别说「不缺什么」——那是一句假的「齐了」
    if not text:
        return "", "这一单不缺什么，没有要追问的"
    return text, "追问清单已复制"


# ---------------------------------------------------------------- 产品明细 / 尺寸展开的那几行

def piece_fold_key(res) -> str:
    """「产品明细」「尺寸」那一行展开 / 收着按什么记：这一行的名字去掉后面的条数（「3. 尺寸」）。
    电脑版那棵树重摆时就是按 `group_key(那一行第一格的字)` 记的（`InboxPanel._product_rows`），网页版同一个键。"""
    return group_key(row_label(res))


def piece_rows(key: str, pieces) -> list:
    """「产品明细」下面一种产品一行、「尺寸」下面一行尺寸一行（2026-10-14）。回 [(三格, 文件编号, 停到哪一句, 有没有问题)]；
    别的项回空列表。字与排法全在 `bll/inbox/products`。

    2026-11-17（用户「字太多」）：「从哪来」那一格和上一行是同一份就空着（一份料单几十行，原先每一行都写一遍
    「料单《…xls》」）；没写宽高或数量的那一行标红（`piece_problem`）。"""
    from bll.inbox import products as pm

    if key == pm.PRODUCT_KEY:
        rows = [(pm.product_cells(p), p.file_id, piece_quote(p), False) for p in pm.products(pieces)]
    elif key == pm.SIZES_KEY:
        sized = pm.sized(pieces)
        rows = [(pm.size_cells(i, p), p.file_id, piece_quote(p), piece_problem(key, p))
                for i, p in enumerate(sized[:pm.MAX_SIZE_ROWS], 1)]
        if len(sized) > pm.MAX_SIZE_ROWS:
            rows.append(((f"还有 {len(sized) - pm.MAX_SIZE_ROWS} 行", "", ""), None, "", False))
    else:
        return []
    out, last = [], None
    for cells, fid, quote, bad in rows:
        src = cells[2]
        if src and src == last:
            cells = (cells[0], cells[1], "")
        else:
            last = src
        out.append((cells, fid, quote, bad))
    return out


# ---------------------------------------------------------------- 工艺审核 / 工厂能不能做 / 客户标准对国标

def exists_title(found) -> str:
    """「不存在的玻璃（N 种）」那一组的名字（2026-11-17，`bll/inbox/glass_exists`）。"""
    from bll.inbox.glass_exists import GROUP

    return f"{GROUP}（{len(list(found or ()))} 种）"


def exists_cells(f) -> tuple[tuple, str]:
    """一种世上没有的玻璃：((配置, 哪几层, 从哪来), 悬停全文：每一层为什么算没有、标准里有哪几种)。"""
    lines = [f.config] + [f"{layer}：{why}" for layer, why in zip(f.layers, f.why)]
    if f.lines:
        lines.append(f"{f.lines} 行")
    return (f.config, f.layer_text, f.source), "\n".join(lines)


def review_title(rv) -> str:
    return f"工艺审核：{rv.summary or '没得判'}"


def review_common(rows) -> str:
    """一组里每片的理由都一样（参数表没读全时判断不了的那几十片，每片都是「设备参数缺 12 项」）：那一句只在组名后面说一次、
    格子里空着（2026-12-02 用户「越简洁越好」）。不到两片、各片不一样、理由是空的回空串。"""
    texts = {short_reasons(r.reasons, r.status_zh) for r in rows}
    return next(iter(texts)) if len(rows) >= 2 and len(texts) == 1 else ""


def review_groups(rv) -> list:
    """工艺审核按结论分组（2026-10-20）：[(组名「外协（2 片）」, 组名本身, 那几片, 缺省展开不展开)]。
    外协与要确认缺省展开，判断不了与能做缺省收着；认不得的结论码照原样另摆一组，不丢。
    每片理由都一样的那一组组名后面接那一句（`review_common`）。"""
    from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN

    def title(zh: str, rows: list) -> str:
        common = review_common(rows)
        return f"{zh}（{len(rows)} 片）" + (f"：{common}" if common else "")

    by_status: dict = {}
    for r in rv.rows:
        by_status.setdefault(r.status, []).append(r)
    out = []
    for status in (OUTSOURCE, CONFIRM, UNKNOWN, OK):
        rows = by_status.pop(status, [])
        if rows:
            zh = rows[0].status_zh
            out.append((title(zh, rows), zh, rows, status in (OUTSOURCE, CONFIRM)))
    for rows in by_status.values():
        zh = rows[0].status_zh
        out.append((title(zh, rows), zh, rows, True))
    return out


def review_has_problem(rv) -> bool:
    """工艺审核这一组里有外协 / 要确认的片吗（组名标红）。"""
    return any(status_problem(r.status) for r in (getattr(rv, "rows", None) or ()))


def review_cells(r, common: str = "") -> tuple[tuple, str]:
    """工艺审核下面一片一行：((编号, 尺寸 × 数量与配置, 理由), 悬停全文)。`common`：这一组共同的那句理由
    （`review_common`，已经写在组名后面），给了就空着理由那一格。悬停：编号与尺寸、配置、每条理由全文。"""
    size = r.size + (f" × {r.qty}" if r.qty else "")
    what = "　".join(x for x in (size, r.name or "") if x)
    tip = "\n".join([f"{r.no} · {size}"] + ([r.name] if r.name else []) + reasons_tip(r.reasons))
    return (r.no, what, "" if common else short_reasons(r.reasons, r.status_zh)), tip


def review_missing_title(rv) -> str:
    return f"缺的设备参数（{len(rv.missing)}）"


def capability_title(cap) -> str:
    return f"工厂能不能做：{cap.summary}"


def capability_shown(cap) -> bool:
    """「工厂能不能做」那一组摆不摆（2026-11-17 用户「字太多」）：一种产品都没判、也没有要填的参数时整组不摆——
    原先摆一行空着的「工厂能不能做：判断不了」，什么都没说。"""
    return cap is not None and bool(getattr(cap, "groups", None) or getattr(cap, "missing", None))


def capability_has_problem(cap) -> bool:
    return any(status_problem(g.status) for g in (getattr(cap, "groups", None) or ()))


def capability_cells(g) -> tuple[tuple, str]:
    """工厂能不能做下面一种产品一行：((配置, 结论（N 行）, 理由), 悬停全文)。
    2026-10-15 起 AI 照知识库按产品判：只有产品名、没有逐行尺寸的那种不写「0 行」。"""
    from bll.inbox.capability import STATUS_ZH

    zh = STATUS_ZH.get(g.status, g.status)
    shown = zh + (f"（{g.lines} 行）" if g.lines else "")
    return (g.config, shown, short_reasons(g.reasons, zh)), "\n".join([g.config] + reasons_tip(g.reasons))


def capability_missing_title(cap) -> str:
    return f"缺的设备参数（{len(cap.missing)}）"


def standards_parts(found) -> tuple[str, list, list]:
    """客户加工标准与国标的逐条比对（2026-10-25）：(顶上那一组的名字, 不同的那几条, [(小组名, 那几条)])。
    「国标里没找到对应条文」「与国标一致」两小组缺省收着。"""
    found = list(found or ())
    diff = [d for d in found if d.different]
    unmatched = [d for d in found if d.unmatched]
    same = [d for d in found if not d.different and not d.unmatched]
    subs = [(f"国标里没找到对应条文（{len(unmatched)}）", unmatched), (f"与国标一致（{len(same)}）", same)]
    return f"客户标准与国标不同（{len(diff)}）", diff, [(t, rows) for t, rows in subs if rows]


def standard_cells(d) -> tuple[tuple, str]:
    """一条比对：((哪一项（结论）, 客户原句, 国标出处：国标原句), 悬停全文)。"""
    gb = f"{d.cite}：{d.gb_quote}" if d.gb_quote else (d.cite or "")
    first = f"{d.topic}（{d.verdict}）" if d.topic else d.verdict
    tip = "\n".join(x for x in (d.why, f"《{d.file_name}》" if d.file_name else "") if x)
    return (first, d.quote, gb), tip or d.quote


def standard_tips(d) -> tuple:
    """一条比对三格各自的悬停（电脑版 `InboxPanel._standard_row`）：第一格是差在哪、出自哪份；第二格客户原句；第三格国标那一句。"""
    cells, tip = standard_cells(d)
    return (tip, d.quote, cells[2])


#: 「客户要求与内控标准不同」那一组的名字（不带数）：组的收放按它记（`group_key`）
INTERNAL_GROUP = "客户要求与内控标准不同"


def internal_parts(found) -> tuple[str, list, list]:
    """客户加工要求与内控标准的逐条比对（2026-11-08，`bll/inbox/internal_std`）：(顶上那一组的名字, 不同的那几条,
    [(小组名, 那几条, 缺省展开不展开)])。「内控标准里没写」缺省展开（2026-11-08 真跑之后改的）——客户提了、内控标准没管的（「禁止玻璃留字」
    「不同分架编号不可混装」）正是内控标准自己说的「客户有特殊要求时按客户要求」那一类，内勤要看见；「与内控标准一致」收着。"""
    found = list(found or ())
    diff = [d for d in found if d.different]
    unmatched = [d for d in found if d.unmatched]
    same = [d for d in found if not d.different and not d.unmatched]
    subs = [(f"内控标准里没写（{len(unmatched)}）", unmatched, True), (f"与内控标准一致（{len(same)}）", same, False)]
    return f"{INTERNAL_GROUP}（{len(diff)}）", diff, [s for s in subs if s[1]]


def internal_cells(d) -> tuple[tuple, str]:
    """一条比对：((哪一项（结论）, 客户原句, 内控出处：内控原句), 悬停全文)。"""
    from bll.inbox.internal_std import std_said

    first = f"{d.topic}（{d.verdict_zh}）" if d.topic else d.verdict_zh
    tip = "\n".join(x for x in (d.why, f"《{d.file_name}》" if d.file_name else "") if x)
    return (first, d.quote, std_said(d)), tip or d.quote


def internal_tips(d) -> tuple:
    """一条比对三格各自的悬停：第一格是差在哪、出自哪份；第二格客户原句；第三格内控那一句。"""
    cells, tip = internal_cells(d)
    return (tip, d.quote, cells[2])


# ---------------------------------------------------------------- 右键「问 AI」（2026-11-01 网页版）

#: 页签的名字（问句里说「在哪儿」用）
TAB_NAME = "审单详情"
#: 一行在问句里最多摆多少字（理由、原句很长时截掉后面，不改前面那一截）
_ASK_MARK_MAX = 80


def _ask_text(value) -> str:
    """一格的字摆进问句：换行收成一个空格，别的一个字不动（格子里本来就用全角空格隔开尺寸与配置）。"""
    return " ".join(line.strip() for line in str(value or "").splitlines() if line.strip())


def ask_about(rows, *, order: str = "") -> str:
    """页签右键「问 AI」的问句：只填进明言AI 的输入框，发不发由人（同资源页卡片、核对报告那几处）。

    电脑版这一页签的右键没有「问 AI」，网页版照资源页卡片那一套加的，问句放在这里，两边要用都调这一份。
    `rows` 是浏览器上那几行摆着的样子：清单上的一项交 {name, value}；工艺审核、工厂能不能做、客户标准对国标、说明那几组里的
    一行交 {cells, where}（`where` = 它在哪一组、哪一小组的名字）。**只用这几行上真摆着的字，一个字不编**（铁律 3）；
    认不出一行就回空串（不填）。`order` 是这一单的叫法（`order_ops.order_said`）。"""
    rows = [r for r in (rows or ()) if isinstance(r, dict)]
    marks, where = [], ""
    for r in rows[:3]:
        name = _ask_text(r.get("name"))
        if name:
            value = _ask_text(r.get("value"))
            mark = f"{name}：{value}" if value else name
        else:
            mark = "　".join(c for c in (_ask_text(x) for x in (r.get("cells") or ())) if c)
        if not mark:
            continue
        marks.append(mark if len(mark) <= _ASK_MARK_MAX else mark[:_ASK_MARK_MAX] + "…")
        if not where:
            where = " · ".join(p for p in (_ask_text(x) for x in (r.get("where") or ())) if p)
    if not marks:
        return ""
    head = f"{order}的{TAB_NAME}里" if order else f"{TAB_NAME}里"
    group = f"「{where}」那一组的" if where else ""
    tail = "、".join(f"「{m}」" for m in marks) + ("等" if len(rows) > len(marks) else "")
    return f"{head}{group}{tail}，是什么意思？我该怎么处理？"


# ---------------------------------------------------------------- 网页版：一份结论整份交给浏览器

def temper_pickable(result, res) -> bool:
    """这一行旁边摆不摆「逐片…」（2026-12-07 用户第 12 条，`temper_pick`）：是「钢化」那一行、这一单至少有一种读得出几片
    玻璃的配置、不是只读的（散件审单）。电脑版那棵树与网页版 payload 同一个判据。"""
    from bll.inbox import temper_pick

    if res.spec.key != temper_pick.ITEM_KEY or bool(getattr(result, "loose", False)):
        return False
    return temper_pick.pickable(result)


#: 「钢化」那一行旁边那颗键的名字（打开逐片选的那扇窗）
TEMPER_PICK_NAME = MENU_ZH["temper"]


def _row_json(res, pieces, *, read_only: bool = False, temper_pick: bool = False, loose: bool = False) -> dict:
    d = row_data(res, read_only=read_only, loose=loose)
    if temper_pick and not read_only:
        d["temper_pick"] = True
    item = {
        "key": res.spec.key, "label": row_label(res), "name": res.spec.label, "value": row_value(res),
        "where": row_where(res), "tooltip": tooltip(res), "status": res.status,
        "important_missing": important_missing(res), "problem": row_problem(res),
        "file_id": d["file_id"], "quote": d["quote"],
        "menu": _menu_json(d),
        "double": double_click(d), "kind": res.spec.kind, "shown": res.value or "",
        "can_clear": can_clear(d) and not read_only, "excusable": d["excusable"],
        "inferred": res.value if res.status == "inferred" else "",
        "options": [{"value": o, "label": option_name(o)} for o in res.spec.options],
        "rule_ref": d["rule_ref"],
    }
    if res.status == "conflict":
        # 几份资料各写的什么（2026-12-12，`said_values`）：补答小窗里能挑
        item["said"] = [{"value": s.value, "label": s.label, "source": s.source} for s in said_values(res)]
    heard = [str(x) for x in (getattr(res, "heard", ()) or ()) if str(x)]
    if heard:
        # 这一行此刻文件上写着的几种（归一后，2026-12-12 复核）：浏览器填这一格时原样交回，记进 `seen` 的只认人看见过的
        # （`actions.seen_for`）——后台在他看过之后才读出来的说法照旧和他的答案比冲突
        item["heard"] = heard
    if inline(res) and not read_only:          # 散件审单没有下拉可点（只读）
        picked = choice_values(res)
        entries = cell_entries(res)
        name = next((e["label"] for e in entries if picked and e["value"] == picked[0]), "")
        item["choice"] = {"picked": picked[0] if picked else "", "missing": res.status == "missing",
                          "rest": cell_rest(choice_shown(res), name), "options": entries, "other": OTHER}
    if temper_pick and not read_only:
        item["temper_pick"] = TEMPER_PICK_NAME
    subs = piece_rows(res.spec.key, pieces)
    if subs:
        item["fold_key"] = piece_fold_key(res)
        item["pieces"] = [{"cells": list(cells), "file_id": fid, "quote": quote, "problem": bad, "menu": _menu_json(
            {"piece": True, "file_id": fid})} for cells, fid, quote, bad in subs]
    return item


def _menu_json(d: dict) -> list:
    return [{"key": k, "label": MENU_ZH[k]} for k in menu_keys(d)]


def payload(result, *, ai_said: str = "", read_only: bool | None = None) -> dict:
    """一份结论 → 交给浏览器的那一份（网页版「AI收件箱」页签）。字与先后与电脑版那棵树一样：工艺审核、工厂能不能做、
    客户标准对国标摆在最上面（2026-10-20），再是几组清单、说明。每一组带「缺省展开不展开」。

    2026-11-01 网页版照电脑版那棵树摆成几列：整棵树一行表头（`columns`），每一行三格（`cells`，工艺审核是编号 / 尺寸 × 数量与配置 /
    理由，工厂能不能做是配置 / 结论 / 理由，客户标准对国标是哪一项 / 客户原句 / 国标出处与原句——同电脑版那三列）；
    「说明」那几行跨三列（`span`，电脑版 `setFirstColumnSpanned`）；客户标准那几行三格各有悬停（`tips`）与右键（`menu`）。
    组、小组、展开的那一行各带一个 `key` / `fold_key`：收放按它记，与电脑版重摆时记收放的键一样（`group_key`）。"""
    if result is None:
        return {"summary": "", "groups": [], "columns": list(COLUMNS)}
    # 散件审单（2026-11-08，`bll/inbox/loose.py`）缺省只读：每一行只许打开出处文件；调用方给 `read_only=False`
    # （2026-12-12 起电脑版 AI审单页、网页版「审几个文件」）就能答——只有填写、确认、撤回（`row_data` 的 `loose`）
    loose = bool(getattr(result, "loose", False))
    read_only = loose if read_only is None else bool(read_only)
    groups: list = []
    # 世上没有的玻璃（2026-11-17）摆在最上面、标红（`important`），同电脑版那棵树
    found = list(getattr(result, "nonexistent", None) or ())
    if found:
        from bll.inbox.glass_exists import GROUP

        def gx(f) -> dict:
            cells, tip = exists_cells(f)
            return {"cells": list(cells), "tooltip": tip, "file_id": f.file_id, "quote": f.quote, "important": True,
                    "menu": _menu_json({"piece": True, "file_id": f.file_id})}

        groups.append({"title": exists_title(found), "key": GROUP, "open": True, "kind": "exists", "lead": "",
                       "problem": True, "subs": [], "rows": [gx(f) for f in found]})
    rv = getattr(result, "review", None)
    if rv is not None:
        subs = [{"title": title, "key": zh, "open": opened, "problem": status_problem(rows[0].status),
                 "rows": [{"cells": list(c), "tooltip": tip, "important": status_problem(r.status)}
                          for r, (c, tip) in ((r, review_cells(r, review_common(rows))) for r in rows)]}
                for title, zh, rows, opened in review_groups(rv)]
        if rv.missing:
            subs.append({"title": review_missing_title(rv), "key": group_key(review_missing_title(rv)), "open": False,
                         "rows": [{"cells": [t, "", ""], "tooltip": t} for t in rv.missing]})
        groups.append({"title": review_title(rv), "key": "工艺审核", "open": review_has_problem(rv), "kind": "review",
                       "problem": review_has_problem(rv), "lead": rv.note or "", "subs": subs, "rows": []})
    cap = getattr(result, "capability", None)
    if capability_shown(cap):
        rows = [{"cells": list(c), "tooltip": tip, "important": status_problem(g.status)}
                for g, (c, tip) in ((g, capability_cells(g)) for g in cap.groups)]
        subs = []
        if cap.missing:
            subs.append({"title": capability_missing_title(cap), "key": group_key(capability_missing_title(cap)),
                         "open": False, "rows": [{"cells": [p.title, p.unit, ""], "tooltip": p.ask} for p in cap.missing]})
        groups.append({"title": capability_title(cap), "key": "工厂能不能做", "open": capability_has_problem(cap),
                       "kind": "capability", "problem": capability_has_problem(cap), "lead": "", "subs": subs,
                       "rows": rows})
    found = list(getattr(result, "internal", None) or ())
    if found:
        title, diff, parts = internal_parts(found)

        def ics(d) -> dict:
            cells, tip = internal_cells(d)
            return {"cells": list(cells), "tooltip": tip, "tips": list(internal_tips(d)), "file_id": d.file_id,
                    "quote": d.quote, "important": bool(d.different),
                    "menu": _menu_json({"piece": True, "file_id": d.file_id})}

        # 行的样子同「客户标准与国标不同」那一组（kind 也写 standards：网页版照同一种摆法摆）
        groups.append({"title": title, "key": group_key(title), "open": bool(diff), "kind": "standards", "lead": "",
                       "problem": bool(diff), "rows": [ics(d) for d in diff],
                       "subs": [{"title": t, "key": group_key(t), "open": opened, "rows": [ics(d) for d in rows]}
                                for t, rows, opened in parts]})
    found = list(getattr(result, "standards", None) or ())
    if found:
        title, diff, parts = standards_parts(found)

        def std(d) -> dict:
            cells, tip = standard_cells(d)
            return {"cells": list(cells), "tooltip": tip, "tips": list(standard_tips(d)), "file_id": d.file_id,
                    "quote": d.quote, "important": bool(d.different),
                    "menu": _menu_json({"piece": True, "file_id": d.file_id})}

        groups.append({"title": title, "key": group_key(title), "open": bool(diff), "kind": "standards", "lead": "",
                       "problem": bool(diff), "rows": [std(d) for d in diff],
                       "subs": [{"title": t, "key": group_key(t), "open": False, "rows": [std(d) for d in rows]}
                                for t, rows in parts]})
    pieces = list(getattr(result, "products", None) or ())
    for name, rows in result.groups():
        groups.append({"title": f"{name}（{len(rows)}）", "key": name, "open": not result.folded(name), "kind": "items",
                       "problem": group_problem(name), "lead": "", "subs": [],
                       "items": [_row_json(r, pieces, read_only=read_only, temper_pick=temper_pickable(result, r),
                                           loose=loose) for r in rows], "rows": []})
    notes = list(result.notes) + ([ai_said] if ai_said else [])
    if notes:
        groups.append({"title": NOTES_GROUP, "key": NOTES_GROUP, "open": True, "kind": "notes", "lead": "", "subs": [],
                       "rows": [{"cells": [t, "", ""], "tooltip": t, "span": True} for t in notes]})
    # 顶上那一句只说有问题的几样（2026-11-17 用户「字太多」，`InboxResult.headline`）；完整那一句交 `summary_full`（悬停）
    return {"summary": result.headline(), "summary_full": result.summary(), "columns": list(COLUMNS), "groups": groups,
            "has_items": bool(result.items), "order_id": int(result.order_id),
            "read_only": read_only, "loose": loose, "audit_key": str(getattr(result, "audit_key", "") or "")}


__all__ = [
    "ASKABLE", "COLUMNS", "INLINE", "MENU_ZH", "SHOWS_PICK", "TAB_NAME", "ask_about", "can_clear", "capability_cells",
    "exists_cells", "exists_title", "PROBLEM_GROUPS", "capability_has_problem", "capability_shown", "group_problem",
    "piece_problem", "review_has_problem", "row_problem", "short_reason", "short_reasons", "status_problem",
    "cell_rest", "choice_shown", "choice_values", "choose_plan", "double_click", "draft_state_text", "followup",
    "group_key", "important_missing", "inline", "menu_keys", "option_name", "payload", "piece_fold_key", "piece_quote",
    "piece_rows", "quote_of", "reasons_tip", "review_cells", "review_common", "review_groups", "row_data", "row_label",
    "row_value", "row_where",
    "rule_ref", "sources", "standard_cells", "standard_tips", "standards_parts", "tooltip",
    "INTERNAL_GROUP", "internal_cells", "internal_parts", "internal_tips",
    "OTHER", "OTHER_NAME", "Said", "cell_entries", "manual_value", "said_values",
    "LOOSE_MENU", "pick_dialog",
]
