"""一家公司的绘图标准存在哪、怎么取、怎么交一版（2026-12-02，手画图转绘 CAD；2026-12-10 起对内 / 对外两份）。

用户：「绘制的标准我会发给你，先按照我给你的来，以后会有公司需要以其他标准绘制，所以要留一个口子给公司管理。」
拍板：标准**只属于那一家**（不进安装包、不进随包文件与代码字符串）；存公司库，设置页「绘图标准」一组里看、改。
2026-12-10 用户（对内 / 对外两份）：「整理功能的转 dxf 里加对内绘图和对外绘图」——对内照 `SLUG`、对外照 `SLUG_OUT`，
两条各自独立交版、审核、回滚，`which` 传 `in` / `out`。

存法
----
「AI 规矩」里**程序执行的规则**，类型 `drawing_standard`，一家两份（固定 slug `SLUG` / `SLUG_OUT`、公司共享），
参数就是整份标准（`bll/dwg/draw/standard.py` 的那棵字典）。这样零 DDL，版本、审核、回滚、本机快照都是现成的：
有「审核确认」的人交了当场生效，没有的停在待确认（同「图纸的读法」那一类，`bll/dwg/convention_learn`）。
规则的正文只写一句摘要加内容指纹——规则换没换版只看标题与正文，不带指纹的话只改了参数换不了版。

取法
----
`active(which)` 只读本机的规则快照（转一张图不走公司库往返；快照由启动、登录、知识库保存、`save` 之后刷），
按快照文件的签名记住，永不抛；没有已确认的那一条就是 None——这家公司还没配这一份标准，整理页那一条灰着。
交回的是并上中性基线的整份（老标准缺的新键由基线补）。

不进提示词（程序执行的规则本来就不进）、不进规则体检（`audit` 里排除）、不在对话规则助手的类型目录里
（`assistant.catalog` 不摆它）；`tools/copy_company_rules.py` 不抄它（一家的标准不是另一家的）。

零 Qt。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from bll.dwg.draw import standard
from bll.numfmt import fmt_num

log = logging.getLogger(__name__)

#: 规则中心里的类型码、「AI 规矩」页签「用在哪」那一类的键与名字（同 `bll/naming.py`、`bll/dwg/conventions.py` 的做法）
TYPE_CODE = "drawing_standard"
FILTER_KEY = "drawing_std"
CATEGORY_ZH = "绘图标准"
#: 一家一条：固定的位置（对内绘图标准，2026-12-02 起）
SLUG = "drawing-standard"
#: 对外绘图标准（2026-12-10 对内/对外两份标准）：另一条固定的位置
SLUG_OUT = "drawing-standard-out"
#: 哪一份 → 哪条固定位置；`WHICH` 是界面上的先后
SLUGS = {"in": SLUG, "out": SLUG_OUT}
WHICH = ("in", "out")

NOT_SET = "未提供"
SAVED_LIVE = "绘图标准已保存，已生效。"
SAVED_PENDING = "绘图标准已交上，待确认。"
NO_CHANGE = "绘图标准没有改动。"
OUT_SAVED_LIVE = "对外绘图标准已保存，已生效。"
OUT_SAVED_PENDING = "对外绘图标准已交上，待确认。"
OUT_NO_CHANGE = "对外绘图标准没有改动。"

_ACTIVE: dict = {}


def which_zh(which: str = "in") -> str:
    """这一份标准的中文名：对内 = 「绘图标准」，对外 = 「对外绘图标准」。"""
    return "对外绘图标准" if which == "out" else "绘图标准"


def is_standard_rule(page) -> bool:
    """这一条是不是「绘图标准」（程序执行的规则、类型 `drawing_standard`）。"""
    extra = getattr(page, "extra", None) or {}
    return (str(getattr(page, "kind", "") or "") == "rule" and str(extra.get("enforce") or "") == "program"
            and str(extra.get("type_code") or "") == TYPE_CODE)


# ---------------------------------------------------------------- 规则那一边：校验、正文

def validate_params(params: dict) -> list[str]:
    """存进规则之前的校验：就是标准自己的那一份（`standard.problems`）。空列表 = 合法。"""
    if not isinstance(params, dict) or not params:
        return ["绘图标准是空的"]
    return standard.problems(params)[:6]


def _mm(lw) -> str:
    try:
        return f"{int(lw) / 100:.2f}"
    except (TypeError, ValueError):
        return ""


def summary(params: dict) -> str:
    """一行摘要（数据）：线宽两档、标注的几个数、五金预设有哪几个。"""
    d = standard.merged(params if isinstance(params, dict) else {})
    lines = d.get("lines") or {}
    dim = d.get("dim") or {}
    presets = "、".join(str(k) for k in (d.get("hardware") or {})) or "无"
    return (f"玻璃线 {_mm((lines.get('glass') or {}).get('lw'))}，标注线 {_mm((lines.get('dim') or {}).get('lw'))}；"
            f"起止符号 {fmt_num(dim.get('tick'))}，字高 {fmt_num(dim.get('h_overall'))} / "
            f"{fmt_num(dim.get('h_detail'))}；五金预设：{presets}")


def render(params: dict, *, which: str = "in") -> tuple[str, str]:
    """按参数写出（标题, 正文）。正文带内容指纹：参数改了一格，这一版的正文就不一样。"""
    d = params if isinstance(params, dict) else {}
    name = str(d.get("name") or "").strip()
    cat = which_zh(which)
    title = f"{cat}：{name}" if name else cat
    return title, f"照这一份画图（{summary(d)}）。内容指纹 {standard.fingerprint(standard.merged(d))}。"


# ---------------------------------------------------------------- 取：只读本机快照

def _confirmed(pages, slug: str) -> dict | None:
    for page in pages or []:
        if str(getattr(page, "slug", "") or "") != slug:
            continue
        if not is_standard_rule(page) or getattr(page, "status", "") != "confirmed":
            continue
        if str(getattr(page, "owner", "") or ""):
            continue
        params = (page.extra or {}).get("params")
        if isinstance(params, dict) and params and not standard.problems(params):
            return standard.merged(params)
    return None


def active(*, which: str = "in", pages=None) -> dict | None:
    """这家公司现在生效的那一份绘图标准（并上中性基线的整份）；没有就是 None。读本机的规则快照，不连库，永不抛。

    `which`：`in` = 对内（`SLUG`），`out` = 对外（`SLUG_OUT`）。"""
    slug = SLUGS.get(which, SLUG)
    if pages is not None:
        return _confirmed(pages, slug)
    try:
        from bll.knowledge import snapshot

        target = snapshot.path()
        if target is None or not target.is_file():
            return None
        st = target.stat()
        key = (str(target), st.st_mtime_ns, st.st_size)
        if _ACTIVE.get("key") != key:
            got, _taken = snapshot.read()
            _ACTIVE["key"] = key
            for w in WHICH:
                std = _confirmed(got, SLUGS[w])
                _ACTIVE[w] = standard.merged(std) if std is not None else None
        return _ACTIVE.get(which)
    except Exception:  # noqa: BLE001 - 取不到就当没配
        log.exception("绘图标准：读本机快照出错")
        return None


def ready(which: str = "in") -> bool:
    """这家公司配没配这一份绘图标准（整理页「对内绘图 / 对外绘图」亮不亮看它）。"""
    return active(which=which) is not None


# ---------------------------------------------------------------- 交一版、看状态（要连库）

@dataclass
class State:
    """设置页那几行数据。`live` / `pending` 是那一版的参数（没有就是 None）。"""

    rule_ref: str = ""
    live: dict | None = None
    live_no: int = 0
    live_by: str = ""
    live_at: str = ""
    pending: dict | None = None
    pending_ref: str = ""
    pending_by: str = ""
    pending_at: str = ""
    closed: bool = False
    trouble: str = ""

    @property
    def name(self) -> str:
        return str((self.live or {}).get("name") or "").strip()


def state(conn, *, which: str = "in") -> State:
    """公司库里这一条现在什么样。读不了时 `trouble` 是原因。"""
    out = State()
    try:
        from bll.rules import store

        rule = store.find_slot(conn, "", SLUGS.get(which, SLUG))
    except Exception as exc:  # noqa: BLE001
        from bll.errtext import said

        out.trouble = said(exc)
        return out
    if rule is None:
        return out
    out.rule_ref = rule.ref
    out.closed = bool(rule.closed)
    if rule.live is not None and not rule.closed:
        out.live = standard.merged(rule.live.params)
        out.live_no, out.live_by, out.live_at = rule.live.no, rule.live.decided_by or rule.live.created_by, \
            rule.live.decided_at or rule.live.created_at
    if rule.pending is not None:
        out.pending = standard.merged(rule.pending.params)
        out.pending_ref = f"ver:{rule.pending.id}"
        out.pending_by, out.pending_at = rule.pending.created_by, rule.pending.created_at
    return out


def _page(std: dict, by: str, *, which: str = "in"):
    from bll.knowledge.model import Page

    title, body = render(std, which=which)
    return Page(slug=SLUGS.get(which, SLUG), title=title, body=body, kind="rule", feature="format", layout="drawing",
                stage="global", priority=2, owner="", status="pending", source="db", updated_by=by,
                extra={"enforce": "program", "type_code": TYPE_CODE, "params": dict(std)})


def save(conn, std: dict, *, which: str = "in", note: str = "") -> tuple[bool, str]:
    """交一版绘图标准。有「审核确认」的人交了当场生效，没有的停在待确认。返回 (成没成, 那一句)。

    `which`：`in` = 对内，`out` = 对外。`note`：来历（「从文件导入：X」这类），记在提议人后面。
    和现在生效的那一份一字不差就不交。"""
    zh = which_zh(which)
    bad = validate_params(std)
    if bad:
        return False, f"{zh}没存：" + "；".join(bad) + "。"
    from bll.auth import caps
    from bll.knowledge.sources import current_proposer_label, refresh_snapshot
    from bll.rules import store

    who = current_proposer_label()
    by = f"{who}：{note}" if note else who
    try:
        rule = store.find_slot(conn, "", SLUGS.get(which, SLUG))
    except Exception as exc:  # noqa: BLE001
        from bll.errtext import said

        return False, f"{zh}没存：{said(exc)}"
    if (rule is not None and rule.live is not None and not rule.closed and rule.pending is None
            and standard.fingerprint(standard.merged(rule.live.params)) == standard.fingerprint(standard.merged(std))):
        return True, OUT_NO_CHANGE if which == "out" else NO_CHANGE
    ok, said_, ref = store.propose(conn, _page(std, by, which=which), base=rule.ref if rule is not None else None,
                                   updated_by=by)
    if not ok:
        return False, said_
    live = False
    if caps.has(caps.KB_REVIEW):
        live, said2 = store.confirm_now(conn, ref, updated_by=by)
        if not live:
            said_ = said2 or said_
    try:
        refresh_snapshot(conn)
    except Exception:  # noqa: BLE001 - 快照没刷成：下一次刷快照时自然带上
        log.exception("绘图标准：交完刷快照出错")
    _ACTIVE.clear()
    if live:
        return True, OUT_SAVED_LIVE if which == "out" else SAVED_LIVE
    return True, (OUT_SAVED_PENDING if which == "out" else SAVED_PENDING) if not caps.has(caps.KB_REVIEW) else said_
