"""订单包规则：总包订单包里的提料单怎么分补单 / 送检 / 常规、结算要附哪几样资料（2026-12-10 起）。

一个订单包是总包发来的「批次采购计划表 + 玻璃提料单 + 加工图」（读法在 `procure_plan.py` / `glass_takeoff.py`）。
哪几张提料单是破损补单、哪一张是送检样片、办结算要附哪几样资料，**是那一家总包、那一个项目自己的约定**：
2026-12-10 中融驻场时那一笔（GitHub 6a211fae）照一个项目的人工核对把补单编号系列、送检单号、「破损」「送检」
两个记号、合同上结算那一条要附的四样资料**写死在代码里**，别的项目、别的厂装上就照着那个项目判。

2026-12-12 细化（用户拍板「细化中融那一笔」）：这几样挪进**公司库一行**——`form_drafts`，`form_key = "order-package"`、
`order_id` 空（零 DDL，同 `bll/knowledge/guide.py` 记引导状态那一行）：
- 一家厂一份、公司共享；由 `tools/seed_order_package.py`（连台账一起）或 `tools/seed_order_package_rules.py`（只写规则）
  从一份 YAML 写进去（缺省只列计划，`--apply` 才写；`--db` 必给，不往这台电脑现在连着的库里写），
  那一家的种子跟着它的资料走（中融那一份在 `docs/案例1-五局-正奇未来城/中融知识库种子/订单包规则.yaml`，不随包发）；
- **没配就不分**：`classify_takeoff` 回空串、`settlement_checklist` 一样都不查——不拿哪一家的约定顶上（铁律 3）；
- 判据照旧只认三样：编号在补单编号里（或应用部位写着补单记号）→ 补单；编号在送检编号里（或应用部位 / 发运地 /
  备注写着送检记号）→ 送检；其余一律「常规」。补单在前（同一单不会两样都算）。同样的规则判出来与原先一字不差
  （只多认一样：全角写的编号原先整串丢掉、判成常规，现在照认）。
- 编号先归一再比：全角换半角、只留字母数字、大写，再按先后去掉配着的前缀（每个最多去一次）；规则里写的编号
  照同一个办法归一，所以写「BLT221」「221」都认。
- 写的时候（`save_rules`）认不得的项、不是文字的编号（YAML 里不加引号的 003 读出来是数字 3）一律拒收，
  说清哪一项；读的时候（`load_rules`）只跳过认不得的项（新版本多写了一项，老版本照旧读得出），
  别的读不出就当没配。

口径：
- load / save / has 之外全是纯函数：不查库、不联网、不写文件；读不出就留空，不编数（铁律 3）。
- 结算清单只按文件名查在不在（关键词包含），看不出原件还是复印件，那一句如实写在 `note` 里。
- 补单与原单的「补片」关联**没进** bll/store/links.py（见模块底部注释）。
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

#: 公司库里那一行（`form_drafts.form_key`，`order_id` 空）
RULES_KEY = "order-package"
_TITLE = "订单包规则"

#: 结算资料要的是原件还是复印件（空 = 不论）
NEEDS = ("原件", "复印件", "")

#: 规则里认得的项 → 说错的时候怎么叫它
_LABELS = {
    "prefixes": "编号前缀",
    "supplement_nos": "补单编号",
    "sample_nos": "送检编号",
    "break_marks": "补单记号",
    "sample_marks": "送检记号",
    "settlement_items": "结算要附的资料",
    "basis": "依据",
}
_ITEM_KEYS = ("name", "keys", "need")


@dataclass(frozen=True)
class SettlementItem:
    """结算要附的一样资料：叫什么、文件名里认哪几个词、要原件还是复印件。"""

    name: str
    keys: Tuple[str, ...]
    need: str = ""


@dataclass(frozen=True)
class PackageRules:
    """一家厂的订单包规则。编号照写的样子留着（去首尾空白），比的时候再归一（见 `_norm_no`）。"""

    prefixes: Tuple[str, ...] = ()
    supplement_nos: Tuple[str, ...] = ()
    sample_nos: Tuple[str, ...] = ()
    break_marks: Tuple[str, ...] = ()
    sample_marks: Tuple[str, ...] = ()
    settlement_items: Tuple[SettlementItem, ...] = ()
    basis: str = ""

    def to_dict(self) -> dict:
        """存进公司库的样子（`parse_rules` 读回来一模一样）。"""
        return {
            "prefixes": list(self.prefixes),
            "supplement_nos": list(self.supplement_nos),
            "sample_nos": list(self.sample_nos),
            "break_marks": list(self.break_marks),
            "sample_marks": list(self.sample_marks),
            "settlement_items": [{"name": it.name, "keys": list(it.keys), "need": it.need}
                                 for it in self.settlement_items],
            "basis": self.basis,
        }


# ---------------------------------------------------------------- 编号归一

def _alnum(text) -> str:
    """全角换半角、只留字母数字、大写。"""
    return re.sub(r"[^0-9A-Za-z]", "", unicodedata.normalize("NFKC", str(text or ""))).upper()


def _norm_no(text, prefixes) -> str:
    """提料单编号归一：`_alnum` 之后按先后去掉配着的前缀（每个最多去一次）。

    前缀配 [AB, CD] 时：「AB-CD-101」/「CD221」/「551」→「101」/「221」/「551」；
    「AB-CD-YT-003」→「YT003」（不会撞上「003」）。"""
    s = _alnum(text)
    for p in prefixes:
        head = _alnum(p)
        if head and s.startswith(head):
            s = s[len(head):]
    return s


def _join(value) -> str:
    """str / 列表 / None → 一段文字（提料单各行的发运地、备注拼起来判）。"""
    if isinstance(value, (list, tuple)):
        return " ".join(str(v) for v in value)
    return str(value or "")


# ---------------------------------------------------------------- 读规则（校验）

def _texts(raw, key: str) -> List[str]:
    """一项写成一串文字（单个文字当一串只有一个）；空的跳过，不是文字的拒收。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        raise ValueError(f"订单包规则「{_LABELS[key]}」写的不是一串文字。")
    out: List[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise ValueError(f"订单包规则「{_LABELS[key]}」里的 {item!r} 不是文字"
                             "（YAML 里不加引号的编号读成了数字，前面的 0 会丢）。")
        text = item.strip()
        if text and text not in out:
            out.append(text)
    return out


def _items(raw, strict: bool) -> Tuple[SettlementItem, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, (list, tuple)):
        raise ValueError("订单包规则「结算要附的资料」写的不是一串（每一样是名字、认哪几个词、要原件还是复印件）。")
    out: List[SettlementItem] = []
    for item in raw:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, Mapping):
            raise ValueError(f"订单包规则「结算要附的资料」里的 {item!r} 认不出是哪一样。")
        extra = [str(k) for k in item if k not in _ITEM_KEYS]
        if extra and strict:
            raise ValueError(f"订单包规则「结算要附的资料」里有认不得的项：{'、'.join(extra)}。")
        name = item.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("订单包规则「结算要附的资料」里有一样没写名字。")
        name = name.strip()
        keys = _texts(item.get("keys"), "settlement_items") or [name]
        need = item.get("need")
        need = "" if need is None else need
        if not isinstance(need, str) or need.strip() not in NEEDS:
            raise ValueError(f"订单包规则「结算要附的资料」里「{name}」要的是 {need!r}，"
                             "只认「原件」「复印件」或不写。")
        if any(it.name == name for it in out):
            raise ValueError(f"订单包规则「结算要附的资料」里「{name}」写了两遍。")
        out.append(SettlementItem(name=name, keys=tuple(keys), need=need.strip()))
    return tuple(out)


def parse_rules(raw, strict: bool = True) -> PackageRules:
    """把一份配置读成规则；说不通就抛 ValueError（中文，说清哪一项）。

    `strict`：认不得的项拒收（写的时候）；False 时跳过（读的时候：新版本多写的项老版本不认，照旧读得出）。"""
    if isinstance(raw, PackageRules):
        return raw
    if not isinstance(raw, Mapping):
        raise ValueError("订单包规则不是「项: 值」的样子。")
    extra = [str(k) for k in raw if k not in _LABELS]
    if extra and strict:
        raise ValueError(f"订单包规则里有认不得的项：{'、'.join(extra)}。")
    prefixes = _texts(raw.get("prefixes"), "prefixes")
    for p in prefixes:
        if not _alnum(p):
            raise ValueError(f"订单包规则「编号前缀」里的「{p}」去掉符号之后什么都不剩。")
    nos = {}
    for key in ("supplement_nos", "sample_nos"):
        nos[key] = _texts(raw.get(key), key)
        for no in nos[key]:
            if not _norm_no(no, prefixes):
                raise ValueError(f"订单包规则「{_LABELS[key]}」里的「{no}」去掉前缀和符号之后什么都不剩。")
    both = ({_norm_no(n, prefixes) for n in nos["supplement_nos"]}
            & {_norm_no(n, prefixes) for n in nos["sample_nos"]})
    if both:
        raise ValueError(f"订单包规则里 {'、'.join(sorted(both))} 既写在补单编号里、又写在送检编号里。")
    basis = raw.get("basis")
    basis = "" if basis is None else basis
    if not isinstance(basis, str):
        raise ValueError(f"订单包规则「依据」写的不是一句话：{basis!r}。")
    rules = PackageRules(
        prefixes=tuple(prefixes),
        supplement_nos=tuple(nos["supplement_nos"]),
        sample_nos=tuple(nos["sample_nos"]),
        break_marks=tuple(_texts(raw.get("break_marks"), "break_marks")),
        sample_marks=tuple(_texts(raw.get("sample_marks"), "sample_marks")),
        settlement_items=_items(raw.get("settlement_items"), strict),
        basis=basis.strip(),
    )
    if not (rules.supplement_nos or rules.sample_nos or rules.break_marks or rules.sample_marks
            or rules.settlement_items):
        raise ValueError("订单包规则一样都没写（补单、送检、结算要附的资料都空着）。")
    return rules


def _as_rules(rules) -> Optional[PackageRules]:
    if rules is None or isinstance(rules, PackageRules):
        return rules
    return parse_rules(rules)


# ---------------------------------------------------------------- 公司库那一行

def load_rules(conn) -> Optional[PackageRules]:
    """这家厂的订单包规则；没配、那一行读不出都回 None。库读不成照抛（调用方说原因）。"""
    row = conn.execute("SELECT values_json FROM form_drafts WHERE form_key = ? AND order_id IS NULL",
                       (RULES_KEY,)).fetchone()
    if row is None:
        return None
    try:
        raw = json.loads(row["values_json"] or "{}")
        return parse_rules(raw, strict=False)
    except (TypeError, ValueError):
        return None


def save_rules(conn, cfg: dict) -> None:
    """写这家厂的订单包规则（整份换掉）：先校验（说不通抛 ValueError，一个字不写），再写、提交。"""
    rules = parse_rules(cfg)
    from bll import clock

    payload = json.dumps(rules.to_dict(), ensure_ascii=False)
    now = clock.now_str()
    try:
        row = conn.execute("SELECT id FROM form_drafts WHERE form_key = ? AND order_id IS NULL",
                           (RULES_KEY,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at)"
                         " VALUES(?,?,?,?,?)", (RULES_KEY, None, _TITLE, payload, now))
        else:
            conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ? WHERE id = ?",
                         (_TITLE, payload, now, int(row["id"])))
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001 - 回滚不成照抛原来那一个
            pass
        raise


def has_rules(conn) -> bool:
    """这家厂配了订单包规则没有（那一行在、而且读得出）。"""
    return load_rules(conn) is not None


# ---------------------------------------------------------------- 分类与结算清单

def classify_takeoff(rules, takeoff_no: str, application: str, dispatch: Any = "", remarks: Any = "") -> str:
    """一张提料单是「补单」「送检」还是「常规」；没配规则回空串（分不了，不猜）。

    `rules`：`load_rules` 读出来的（也收一份配置字典，照 `parse_rules` 读）。判据顺序即优先级：
    1. 补单：编号在补单编号里，或应用部位写着补单记号（编号不在系列里、应用部位写着「破损」的也算）；
    2. 送检：编号在送检编号里，或应用部位 / 发运地 / 备注写着送检记号；
    3. 其余：常规。
    `dispatch` / `remarks` 可以传各行拼成的一串（逐行收集后整单判）。"""
    rules = _as_rules(rules)
    if rules is None:
        return ""
    no = _norm_no(takeoff_no, rules.prefixes)
    app = str(application or "")
    if no and no in {_norm_no(n, rules.prefixes) for n in rules.supplement_nos}:
        return "补单"
    if any(m in app for m in rules.break_marks):
        return "补单"
    if no and no in {_norm_no(n, rules.prefixes) for n in rules.sample_nos}:
        return "送检"
    texts = (app, _join(dispatch), _join(remarks))
    if any(m in t for m in rules.sample_marks for t in texts):
        return "送检"
    return "常规"


def _checklist_note(rules: Optional[PackageRules]) -> str:
    if rules is None or not rules.settlement_items:
        return "没配结算要附的资料。"
    originals = [it.name for it in rules.settlement_items if it.need == "原件"]
    copies = [it.name for it in rules.settlement_items if it.need == "复印件"]
    needs = "，".join(x for x in (
        f"{'、'.join(originals)}要原件" if originals else "",
        f"{'、'.join(copies)}要复印件" if copies else "") if x)
    note = "只按文件名查了在不在" + (f"，看不出是原件还是复印件（{needs}）" if needs else "") + "。"
    if rules.basis:
        note += f"依据：{rules.basis}。"
    return note


def settlement_checklist(rules, file_names) -> dict:
    """按文件名查结算要附的资料缺哪几样。没配规则时一样都不查（`configured` 为 False）。

    返回：
    - configured：配没配结算要附的资料；
    - present：每一样在不在；matched：每一样命中的文件名（命中几份全列）；
    - missing：缺的几样（照规则里写的先后）；need：每一样要原件还是复印件（空 = 不论）；
    - basis：依据；note：一句说明（只按文件名查，看不出原件还是复印件）。"""
    rules = _as_rules(rules)
    items = rules.settlement_items if rules is not None else ()
    names = [str(n) for n in (file_names or [])]
    present: dict = {}
    matched: dict = {}
    for it in items:
        hit = [n for n in names if any(k in n for k in it.keys)]
        present[it.name] = bool(hit)
        matched[it.name] = hit
    return {
        "configured": bool(items),
        "present": present,
        "matched": matched,
        "missing": [it.name for it in items if not present[it.name]],
        "need": {it.name: it.need for it in items},
        "basis": rules.basis if rules is not None else "",
        "note": _checklist_note(rules),
    }


# ---------------------------------------------------------------- 补片关联留待 DDL 窗口
# 「补片」关联（补单提料单 → 原单提料单）2026-12-10 拍板不进 bll/store/links.py：
# links.py 的关联类型全是「一行 → 它所属的文件」（_FINDERS 走库里现成的外键列，零 DDL 就能解析），
# 而补片关联是「提料单 → 提料单」。库里没有提料单表，也没有通用关联表（bll/store/db.py 的表单里
# 没有能挂这类关联的表），要落库必须新增表 / 列，属于 DDL 窗口的事，等提料单进库那一期一起做。
# 这之前补单与原单只靠玻璃编号在提料单快照（files.parsed_json）里反查；原单查不到就报缺、不瞎连。
