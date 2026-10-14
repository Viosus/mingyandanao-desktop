"""AI 收件箱：一单的结论（2026-09-28）。

`evaluate(conn, oid)` 把几样收成一份 `InboxResult`，**每次现算、不存库**：
零模型取证（`evidence`）+ 模型读到的（`facts_store`，第二段接上）+ 推断（`infer`）+ 人工答案（`answers`）
→ 逐项判定（`checklist`）→ 收件规则与这一单的人工判断（`policy.apply`，只改「算不算缺」）
→ 工厂能不能做（`capability`，第三段接上）。

给界面的三样也在这里算，界面只摆：
- `chip()`：卡片页脚那枚状态片，只写一样最要紧的。优先级：正在读 > 缺 N 项（文件夹里一份文件都没有时写
  「未上传文件」，2026-10-05 用户拍板：没放东西进来，数缺几项没有意义）> 有冲突 > 需外协 / 部分外协
  > 待确认 N 项 > 异形 / 钻铣没问到 > 齐了（N 项不算缺）> 齐了。**「判断不了」不上卡片**——设备参数还没填时
  几乎每一单都判断不了，摆上去等于每张卡片都挂同一句话，把真要看的「缺几项」挤掉；它只在页签里说。
- `summary()`：页签顶上那一句结论。
- `followup_text()`：「复制追问清单」——没收到 + 有冲突整理成一段能直接发给业务员的话。

`fingerprints(conn, oids)`：一次查齐资源页列着的那些单的指纹（文件 + 订单改动时间 + 人工答案改动时间），
只重算变了的。在后台线程里调，不在资源页 `refresh`（界面线程）里调。

收件规则与「这一单不算缺 / 还是要问」（2026-10-04 用户拍板，判法全在 `bll/inbox/policy.py`）
--------------------------------------------------------------------------------------
- **插在哪**：`checklist.resolve` 之后、`tally` 之前调 `policy.apply`（`evaluate(rules=…)`）：后台一轮读一次规则、
  交给这一轮的每一次 evaluate（`activity/inbox_board`）；界面线程那条（`_inbox_evaluate_now`）不传，由这里现读——
  **同一个函数**，所以界面线程与后台对同一个库给出同一个结论。读规则、套规则出了岔子就照清单原样判、在「说明」里说一句
  （收件规则是旁路，不许让整份结论出不来）。
- **被放过的项不许让卡片只写「齐了」**（2026-10-04 评审：同 09-28 记过的「卡片还说齐了」一类）：有被放过的项时
  状态片写「齐了（N 项不算缺）」；被放过的里有「是否异形」「钻铣」时更糟——工厂能不能做只认有着落的值（`_judge`），
  它们没问到就等于按「不异形、不钻铣」判完了——所以工厂判断那一行接一句「异形 / 钻铣没问到，按不异形、不钻铣判的」，
  状态片写「异形 / 钻铣没问到」、不落到「齐了」。
- **下游行说人话**：控制项（是否异形、运输……）这一单整项不算缺之后，下游那一行（异形图纸、送货地址）照旧是待定，
  原先写的是「先要知道「是否异形」」——可那一项已经判了不追了，说明改成「「是否异形」这一单不算缺，这一项跟着不问」
  （`_follow_excused`；状态一个字不动，只换那一句）。
- **交上去的规则后来被驳回 / 关掉**（评审第 12 条）：「不算缺」那一格记着同一个窗里交的规则编号时，悬停与「说明」
  照 `answers.rule_fates` 说一句「交的规则……已驳回」——审核的人的判断要回得到提议的那一单。
- **指纹**：`global_tag` 多一截 `rules_tag`——已确认的收件规则的版本，有按客户的规则时再并上客户名与别名表的摘要
  （客户资料补了一个别名，套不套得上就变了，而 `fingerprints` 那一路只按 `c.name = o.customer` 连，连不上别名）。
  没有收件规则时那一截是空串；这一版新加的 `relax` 那一段等于代码缺省时也不进指纹
  （2026-10-04 复核：原先整份 settings 照哈希，每一家厂升级后列着的单都要重算一遍）：加配置项不让列着的单整批重算。
  **判法改了另算**（同日用户拍板「升级当天重算」）：`LOGIC_VERSION` 并进尾巴，0.13.0 升上来那天整批重算一遍
  ——料单纯说明行不再算缺，不重算的话卡片一直挂着 0.12.0 的缺项数。
- 给「不算缺」小窗的三样数据：`customer_label`（「只这家」写的客户）、`class_values`（「条件」那一格能摆的已着落值）、
  `canonical_customer`（订单客户名的几种写法，`evidence.load` 查好的原样留着：小窗拿草拟的规则对列着的几单当场试跑时，
  `policy.customer_names(结论, 结论.items)` 拿它认客户，不再逐单查库）。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field, replace

from bll.inbox import answers as answers_mod
from bll.inbox import checklist, evidence, infer, policy
from bll.inbox.checklist import (CONFLICT, INFERRED, MANUAL, MISSING, NOT_NEEDED, PARTIAL, PENDING,
                                 RECEIVED, SETTLED, ItemResult, Tally)
from bll.inbox.config import inbox_settings, plant_settings

#: 状态片的级别（界面按它挑颜色）：warn 缺东西 / error 有冲突 / out 要外协 / busy 正在读 / wait 待确认 / ok 齐了
LEVEL_BUSY = "busy"
LEVEL_MISSING = "warn"
LEVEL_CONFLICT = "error"
LEVEL_OUTSOURCE = "out"
LEVEL_CONFIRM = "wait"
LEVEL_OK = "ok"

#: 「不算缺」与「不用问 / 待定 / 可不填」两组缺省收起（页签按 `InboxResult.folded` 摆；人展开过的照人的来）
EXCUSED_GROUP = "不算缺"
REST_GROUP = "不用问 / 待定 / 可不填"
FOLDED_GROUPS = (EXCUSED_GROUP, REST_GROUP)

#: 被放过之后、工厂能不能做按「没有」判的两项：(项的键, 说的时候叫什么, 按什么判的)。`_judge` 只认有着落的值，
#: 这两项没着落就是 shape=False、drill=False 交给 `capability.judge`
_ASSUMED = (("shape", "异形", "不异形"), ("cnc", "钻铣", "不钻铣"))


def _unasked(items) -> list:
    """被放过的「是否异形」「钻铣」（这一单人工判了不算缺、或按收件规则不算缺）：[(叫什么, 按什么判的), …]。"""
    excused = {r.spec.key for r in items or [] if r.excused_kind}
    return [(word, assumed) for key, word, assumed in _ASSUMED if key in excused]


def unasked_said(items) -> str:
    """「异形 / 钻铣没问到，按不异形、不钻铣判的」；没有被放过的这两项回空串。"""
    got = _unasked(items)
    if not got:
        return ""
    return f"{' / '.join(w for w, _a in got)}没问到，按{'、'.join(a for _w, a in got)}判的"


@dataclass
class InboxResult:
    order_id: int
    order: dict
    items: list = field(default_factory=list)          # list[ItemResult]
    tally: Tally = field(default_factory=Tally)
    files: list = field(default_factory=list)
    notes: list = field(default_factory=list)          # 说在明处的话
    capability: object | None = None                   # capability.Verdict（第三段）
    reading: bool = False                              # 模型还在读这一单的文件
    fingerprint: str = ""
    # ---- 给「不算缺」小窗的数据（2026-10-04）
    customer_label: str = ""                           # 「只这家」那一格写的客户（订单客户的标准名；订单没写就用着落的客户名称）
    class_values: dict = field(default_factory=dict)   # 「条件」那一格能摆的：{项的键: (这一单已着落的问卷选项, …)}
    #: 订单客户名的几种写法 → 标准名（`evidence.load` 已经查好的那一份，原样留着）。小窗拿草拟的规则对列着的几单
    #: 当场试跑时，`policy.customer_names(结论, 结论.items)` 拿它认客户（结论本身就有 `order` 与这一格）——试跑不再逐单查库
    canonical_customer: dict = field(default_factory=dict)

    # ---- 给界面的字
    def excused(self) -> int:
        """被放过（原本算缺、现在不算）的项数：按收件规则的 + 这一单人工判的。"""
        return self.tally.excused_rule + self.tally.excused_manual

    def chip(self) -> tuple[str, str]:
        t = self.tally
        if self.reading:
            return "正在读", LEVEL_BUSY
        if not self.items:
            return "", ""
        if t.missing:
            # 文件夹里一份文件都没有（2026-10-05 用户拍板）：缺的是「文件」，不是 31 项里的哪几项——数出来的
            # 「缺 20 项」只是订单本身那几格之外全空，给不了任何线索。只换这一句，有冲突 / 外协 / 齐了照旧。
            if not self.files:
                return "未上传文件", LEVEL_MISSING
            return f"缺 {t.missing} 项", LEVEL_MISSING
        if t.conflict:
            return f"有冲突 {t.conflict} 项", LEVEL_CONFLICT
        cap = self.capability
        if cap is not None and getattr(cap, "chip", ""):
            return cap.chip, LEVEL_OUTSOURCE
        if t.inferred:
            return f"待确认 {t.inferred} 项", LEVEL_CONFIRM
        # 被放过的项绝不许只写「齐了」（2026-10-04 评审）：异形 / 钻铣被放过时工厂判断是按「没有」算的，不落到「齐了」
        unasked = _unasked(self.items)
        if unasked:
            return f"{' / '.join(w for w, _a in unasked)}没问到", LEVEL_CONFIRM
        if self.excused():
            return f"齐了（{self.excused()} 项不算缺）", LEVEL_OK
        return "齐了", LEVEL_OK

    def summary(self) -> str:
        t = self.tally
        if not self.items:
            return "收件清单没读到，没法核对"
        bits = ["文件夹里还没有文件"] if not self.files else []
        bits.append(f"收到 {t.settled}")
        if t.inferred:
            bits.append(f"可推断 {t.inferred}")
        if t.missing:
            bits.append(f"没收到 {t.missing}")
        if self.excused():
            how = "、".join(x for x in (f"按规则 {t.excused_rule}" if t.excused_rule else "",
                                        f"人工 {t.excused_manual}" if t.excused_manual else "") if x)
            bits.append(f"不算缺 {self.excused()}（{how}）")
        if t.conflict:
            bits.append(f"有冲突 {t.conflict}")
        if t.pending:
            bits.append(f"待定 {t.pending}")
        if t.not_needed:
            bits.append(f"不用问 {t.not_needed}")
        text = "、".join(bits)
        cap = self.capability
        if cap is not None and getattr(cap, "summary", ""):
            text += f"；工厂判断：{cap.summary}"
        return text

    def tooltip(self) -> str:
        """卡片悬停里那一行（与页签顶上同一句）。"""
        return f"收件：{self.summary()}" if self.items else ""

    def followup_text(self) -> str:
        """复制追问清单：没收到 + 有冲突，一段能直接发出去的话。什么都不缺返回空串。"""
        o = self.order
        head = " · ".join(x for x in (str(o.get("contract_no") or ""), str(o.get("project_name") or "")) if x)
        missing = [r for r in self.items if r.counts_as_missing]
        conflicts = [r for r in self.items if r.status == CONFLICT]
        if not missing and not conflicts:
            return ""
        lines = [f"{head}：还缺下面这几项，麻烦补一下。" if head else "这一单还缺下面这几项，麻烦补一下。"]
        for i, r in enumerate(missing, 1):
            extra = ""
            if r.status == PARTIAL and r.note:
                extra = f"（{r.note}）"
            lines.append(f"{i}. {r.spec.label}{extra}")
        if conflicts:
            lines.append("下面几项几份资料写的不一样，请确认以哪个为准：")
            for r in conflicts:
                parts = "；".join(f"{e.source}写「{e.value}」" for e in r.evidences if e.kind != INFERRED)
                inferred = [e for e in r.evidences if e.kind == INFERRED]
                if inferred:
                    parts += "；" + "；".join(f"按{e.rule}" for e in inferred)
                lines.append(f"- {r.spec.label}：{parts}")
        return "\n".join(lines)

    # ---- 分组（页签用）
    def groups(self) -> list[tuple[str, list]]:
        """没收到 / 有冲突 / 可推断 / 已收到 / 不算缺 / 不用问·待定·可不填。「没收到」按**有效必答**认
        （`counts_as_missing`：收件规则改过的、这一单判过的都算进去），被放过的另起「不算缺」一组、排在已收到之后。"""
        buckets = {"missing": [], "conflict": [], "inferred": [], "settled": [], "excused": [], "rest": []}
        for r in self.items:
            if r.status == CONFLICT:
                buckets["conflict"].append(r)
            elif r.status == INFERRED:
                buckets["inferred"].append(r)
            elif r.status in SETTLED:
                buckets["settled"].append(r)
            elif r.counts_as_missing:
                buckets["missing"].append(r)
            elif r.excused_kind and r.status in (MISSING, PARTIAL):
                buckets["excused"].append(r)
            else:
                buckets["rest"].append(r)
        names = {"missing": "没收到", "conflict": "有冲突", "inferred": "可推断",
                 "settled": "已收到", "excused": EXCUSED_GROUP, "rest": REST_GROUP}
        return [(names[k], v) for k, v in buckets.items() if v]

    @staticmethod
    def folded(name: str) -> bool:
        """这一组缺省收起吗（「不算缺」与「不用问 / 待定 / 可不填」）。"""
        return name in FOLDED_GROUPS


# ---------------------------------------------------------------- 算

def evaluate(conn: sqlite3.Connection, order_id: int, *, files: list | None = None,
             model_evidence: list | None = None, settings: dict | None = None,
             plant: dict | None = None, rules=None, data=None, names=None) -> InboxResult | None:
    """一单的结论。订单不在返回 None。

    `data`：调用方已经 `evidence.load` 过的那一份（后台那一单读文件前后两次 evaluate 共用一份，2026-10-04
    卡顿与瘦身）；不给就这里读。读后记录（`ai_read.known_facts`）不随它走旧的：**每次 evaluate 现取一次**。
    `names`：这一轮的客户写法表（`evidence.CustomerNames`，后台一轮一份）；不给就这一次现建一份，
    `evidence.load` 与按客户的收件规则共用（客户表这一次只扫一趟）。

    `model_evidence`：模型读到的证据（第二段由 `facts_store` 取；这里只收，不在这里调模型）。
    `settings` / `plant`：给了就用（测试），不给就现读配置（铁律 4）。
    `rules`：这一次用的收件规则（`policy.load` 的结果；后台一轮读一次交进来）。不给就现读——界面线程那条走这里，
    与后台是同一个函数、同一个库，结论逐字一样。开关关着时读到的是一份空的，只套这一单的人工判断。
    """
    if settings is None:
        # 收件检查项（2026-10-14）：清单 = 模板 + 数据盘 + 这家公司在规则中心里加的 / 停的（`policy.load` 拼好的那一份）。
        # 规则还没读就先读：读规则那一下同时拼出这一层，后面判定、读文件、套规则用的是同一份清单
        if rules is None:
            rules = policy.load(conn)
        settings = rules.settings if getattr(rules, "settings", None) else inbox_settings()
    plant = plant if plant is not None else plant_settings()
    if names is None:
        names = evidence.CustomerNames(conn)
    if data is None:
        data = evidence.load(conn, order_id, files=files, names=names)
    if data is None:
        return None
    result = InboxResult(order_id=int(order_id), order=data.order, files=data.files)
    specs = checklist.load_specs(settings)
    if not specs:
        result.notes.append("收件清单没读到（config/inbox.yaml 与随程序发的模板都没有 items），没法核对")
        return result
    if model_evidence is None:
        from bll.inbox import ai_read, facts_store

        try:
            ai_read.known_facts(conn, data, settings, fresh=True)     # 一次 evaluate 取一次，下面两处共用
            model_evidence, said = ai_read.model_evidence(conn, data, settings)
        except Exception:  # noqa: BLE001 - 读过的取不出来，就当这一单还没被 AI 读过
            import logging

            logging.getLogger(__name__).exception("收件箱取 AI 读后记录出错")
            model_evidence, said = [], ["AI 读过的内容这次没取出来，下面只有程序自己读出的"]
        result.notes.extend(said)
        where = facts_store.where()
        if where and model_evidence:
            result.notes.append(where)
    found = evidence.collect(data, settings) + list(model_evidence or [])
    found += infer.infer(data, found, settings, plant)
    # 人工答案随 `evidence.load` 的那一条草稿查询一起读过了；调用方自己造的 OrderData 没带就照旧另读
    ans = data.answers if data.answers is not None else answers_mod.load(conn, order_id)

    def resolve() -> list:
        return checklist.resolve(specs, found, ans, settings.get("synonyms") or {},
                                 settings.get("negations") or {})

    result.items = resolve()
    try:
        result.notes.extend(_relax(conn, data, result.items, specs, ans, settings, rules, names))
    except Exception:  # noqa: BLE001 - 收件规则是旁路：套不上就照清单原样判，说一句，别让整份结论出不来
        import logging

        logging.getLogger(__name__).exception("收件箱套收件规则出错")
        result.items = resolve()            # 套到一半的那几格不留：重新判一遍，照清单原样
        result.notes.append("收件规则与这一单标的「不算缺」这一次没套上，按清单原样判")
    result.tally = checklist.tally(result.items)
    result.customer_label = _customer_label(data, result.items)
    result.class_values = _class_values(result.items, settings)
    result.canonical_customer = dict(data.canonical_customer or {})     # 已经查好的，原样留着（不多查一趟）
    if not judges_capability(specs):
        # 「加工」这一项停掉了（2026-10-14 收件检查项：别的行业把随程序发的那份玻璃清单整份停掉）：
        # 工厂能不能做那一段按玻璃的工序与设备判，跟着不判、一句话都不说
        return result
    result.capability = _judge(data, result.items, plant)
    if result.capability is None:
        result.notes.append("工厂能不能做这次没判成（plant.yaml 可能写坏了），其余照常")
    elif getattr(result.capability, "missing", None):
        # 工厂能力按公司下发（2026-09-29）：没取到时判到的参数一路「还没填」，得说出是没取到，不是厂里没填
        from bll.inbox.config import plant_fetch_said

        said = plant_fetch_said()
        if said:
            result.notes.append(f"工厂能力没从公司服务器取到：{said}")
    return result


def _relax(conn, data, items: list, specs: list, ans: dict, settings: dict, rules, names=None) -> list:
    """收件规则与这一单的人工判断（`policy.apply`：只改算不算缺），再补两句人话：下游行的说明（`_follow_excused`）、
    交上去的规则后来怎样了（`_rule_fates`）。返回进「说明」组的话。

    客户名（`customer_names`，要查一趟客户资料）只在规则里真有按客户写的时候才取：开关关着、没有按客户的规则时
    一趟都不多查。"""
    pol = rules if rules is not None else policy.load(conn, specs, settings)
    by_customer = any(r.customers for r in list(pol.rules) + list(pol.pending))
    match = names.match if names is not None else None
    found = policy.customer_names(data, items, conn=conn, match=match) if by_customer else ()
    notes = policy.apply(items, pol, found, ans, settings)
    _follow_excused(items)
    return notes + _rule_fates(conn, items, ans)


def _follow_excused(items: list) -> None:
    """控制项这一单整项不算缺之后，下游那一行（异形图纸、送货地址）照旧是待定、不算缺，只是原先那句
    「先要知道「是否异形」」不对了——那一项已经判了不追。换成「「是否异形」这一单不算缺，这一项跟着不问」
    （按规则放过的写「按收件规则不算缺」）。**只换说明，状态一个字不动**；只认整项不算缺的（「没收齐不算缺」只放宽了
    没收齐那一半，下游照旧要先知道读不出的那几行）。哪一项把它卡在待定，判据就是 `checklist._condition` 本身：
    逐个控制项问一遍，第一个答「待定」的那一个。"""
    by_key = {r.spec.key: r for r in items}
    for r in items:
        if r.status != PENDING:
            continue
        for ctrl, wanted in (r.spec.when or {}).items():
            gate, _why = checklist._condition(replace(r.spec, when={ctrl: wanted}), by_key)  # noqa: SLF001
            if not gate:
                continue
            dep = by_key.get(ctrl)
            if gate == PENDING and dep is not None and dep.excused_kind and dep.required is False:
                how = "这一单" if dep.excused_kind == "manual" else "按收件规则"
                r.note = f"「{dep.spec.label}」{how}不算缺，这一项跟着不问"
            break


def _rule_fates(conn, items: list, ans: dict) -> list:
    """这一单「不算缺」那几格是跟一条收件规则一起交的、那条后来被驳回 / 关掉 / 删掉了：那一行的悬停接一句
    「交的规则……已驳回」，「说明」里也说一句（评审第 12 条：审核的人的判断要回得到提议的那一单）。"""
    fates = answers_mod.rule_fates(conn, ans)
    if not fates:
        return []
    notes: list = []
    for r in items:
        got = fates.get(r.spec.key)
        if got is None:
            continue
        line = answers_mod.fate_said(*got)
        r.rule_notes = tuple(dict.fromkeys(tuple(r.rule_notes) + (line,)))
        notes.append(f"「{r.spec.label}」这一单标过不算缺，{line}")
    return notes


def _customer_label(data, items: list) -> str:
    """「只这家」那一格写的客户：订单上的客户（建了客户资料就用标准名）；订单没写客户时用已着落的「客户名称」那一项
    （合同需方、任务单客户、人填的）。都没有回空串——小窗那边就只摆「所有客户」，不替人编一个客户名（评审第 4 条）。
    写进规则的这个名字，`policy.customer_names` 在这一单上认得出来（订单客户名、标准名、着落的客户名称都在里面）。"""
    name = str((data.order or {}).get("customer") or "").strip()
    if name:
        return str((data.canonical_customer or {}).get(name) or name)
    for r in items:
        if r.spec.key == "customer" and r.status in SETTLED:
            if r.value and "；" not in r.value:
                return str(r.value)
            got = [str(e.value).strip() for e in r.evidences if e.kind in (RECEIVED, MANUAL) and str(e.value).strip()]
            return max(got, key=len) if got else ""
    return ""


def _class_values(items: list, settings: dict) -> dict:
    """「以后都不算缺」那扇窗里「条件」一格能摆的：`relax.class_keys` 那几项（缺省加工、运输）这一单已着落的问卷选项
    （没收齐的按读出的几组，同 `policy.condition_state` 的口径）。有一个值对不上问卷选项就不摆这一项——
    条件只认问卷选项，摆出来交上去，这一单自己反倒套不上。"""
    by_key = {r.spec.key: r for r in items}
    out: dict = {}
    for key in policy.class_keys(settings):
        r = by_key.get(key)
        if r is None or r.spec.kind != "choice" or not r.values:
            continue
        if r.status not in SETTLED and r.status != PARTIAL:
            continue
        if any(v not in r.spec.options for v in r.values):
            continue
        out[key] = tuple(r.values)
    return out


#: 工厂能不能做那一段只在清单上还有这一项时判：它的工序与设备都是按玻璃深加工写的（`capability`、plant.yaml）
CAPABILITY_KEY = "process"


def judges_capability(specs) -> bool:
    """这份清单判不判工厂能不能做：「加工」还在就判（2026-10-14：别的行业把随程序发的玻璃清单停掉之后不判）。"""
    return any(getattr(s, "key", "") == CAPABILITY_KEY for s in specs or [])


def _judge(data, items: list, plant: dict):
    """工厂能不能做：料单逐行 + 整单的异形 / 钻铣 + 加工要求里有没有「先钢化后镀膜」。

    「是否异形」「钻铣」被放过（这一单不算缺 / 按收件规则不算缺）时，它们没着落，下面就是按「不异形、不钻铣」判的——
    判过料单的，工厂判断那一行接一句「异形 / 钻铣没问到，按不异形、不钻铣判的」（2026-10-04 评审），别让人以为问过了。"""
    from bll.inbox import capability

    # 只认有着落的（收到 / 人工 / 已确认）：原文「提到了打孔」只是可推断，不拿它去判钻铣设备
    values = {r.spec.key: r.values for r in items if r.status in SETTLED}
    shape = "是（附图纸）" in values.get("shape", ())
    drill = "是（附图纸）" in values.get("cnc", ())
    texts = [str(c.get("requirements_text") or "") for c in data.contracts]
    texts += [str(m.get("notes_json") or "") for m in data.lists]
    texts += [str(ln.get("remark") or "") for ln in data.lines]
    texts += [str(s.get("remark_raw") or "") for s in data.sheets]
    try:
        verdict = capability.judge(data.lines, plant, shape=shape, drill=drill,
                                   coat_after_temper=capability.coat_after_temper_in(texts, plant))
    except Exception:  # noqa: BLE001 - 能力配置手改坏了不该让整份收件结论出不来
        import logging

        logging.getLogger(__name__).exception("收件箱判工厂能力出错")
        return None
    said = unasked_said(items)
    if said and verdict.total and verdict.status != "none":
        verdict.summary = f"{verdict.summary}，{said}"
    return verdict


# ---------------------------------------------------------------- 指纹

_FP_CHUNK = 400


def _digest(value) -> str:
    return hashlib.sha1(str(value if value is not None else "").encode("utf-8")).hexdigest()[:12]


def fingerprints(conn: sqlite3.Connection, order_ids, *, extra: str = "") -> tuple[dict[int, str], dict[int, list]]:
    """资源页列着的那些单的指纹，外加每单的文件行（评估时不用再查一遍）。

    指纹 = `evaluate` 读的**每一样**：五路并集下的文件（id、sha256、单据类型）、订单行、合同行（加工要求、
    订货时间、需方、价表）、料单（表尾备注、行数与最大行号）、任务单（业务员、包装、备注、日期）、客户资料、
    收件箱 / 合同 / 订单三种表单草稿的改动时间；`extra` 是调用方加的全局那一截（配置、模型能不能用）。
    2026-09-28 复核：原先只有文件 + 订单改动时间 + 收件箱草稿，重新解析一份合同（加工要求从精磨改成粗磨）、
    补了客户资料，卡片状态都不变，重启之后也还是旧的。
    """
    from bll.store import customer_overview

    ids = sorted({int(i) for i in order_ids or []})
    if not ids:
        return {}, {}
    files = customer_overview.order_file_marks(conn, ids)
    stamps: dict[int, list] = {oid: [] for oid in ids}

    def put(oid, tag, *vals) -> None:
        if oid is not None and int(oid) in stamps:
            stamps[int(oid)].append((tag, _digest("|".join(str(v) for v in vals))))

    for start in range(0, len(ids), _FP_CHUNK):
        chunk = ids[start:start + _FP_CHUNK]
        holes = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT id, updated_at, customer, project_name, order_date FROM orders"
                              f" WHERE id IN ({holes})", chunk):
            put(r["id"], "o", r["updated_at"], r["customer"], r["project_name"], r["order_date"])
        for r in conn.execute(f"SELECT order_id, form_key, updated_at FROM form_drafts"
                              f" WHERE form_key IN (?, ?, ?) AND order_id IN ({holes})",
                              [answers_mod.FORM_KEY, "order", "contract"] + chunk):
            put(r["order_id"], "d", r["form_key"], r["updated_at"])
        for r in conn.execute(f"SELECT order_id, id, file_id, customer, order_date, requirements_text,"
                              f" price_rows_json FROM contracts WHERE order_id IN ({holes})", chunk):
            put(r["order_id"], "c", r["id"], r["file_id"], r["customer"], r["order_date"],
                r["requirements_text"], r["price_rows_json"])
        for r in conn.execute(f"SELECT ml.order_id AS oid, ml.id AS id, ml.notes_json AS notes,"
                              f" ml.project_name AS project, COUNT(l.id) AS n, MAX(l.id) AS last"
                              f" FROM material_lists ml LEFT JOIN material_lines l ON l.material_list_id = ml.id"
                              f" WHERE ml.order_id IN ({holes})"
                              f" GROUP BY ml.order_id, ml.id, ml.notes_json, ml.project_name", chunk):
            put(r["oid"], "m", r["id"], r["notes"], r["project"], r["n"], r["last"])
        for r in conn.execute(f"SELECT order_id, id, salesman, packaging, remark_raw, customer, order_date"
                              f" FROM task_sheets WHERE order_id IN ({holes})", chunk):
            put(r["order_id"], "t", r["id"], r["salesman"], r["packaging"], r["remark_raw"],
                r["customer"], r["order_date"])
        for r in conn.execute(f"SELECT o.id AS oid, c.updated_at AS at, c.phone AS phone, c.mobile AS mobile,"
                              f" c.address AS address, c.tax_no AS tax, c.salesman AS salesman"
                              f" FROM orders o JOIN customers c ON c.name = o.customer WHERE o.id IN ({holes})",
                              chunk):
            put(r["oid"], "u", r["at"], r["phone"], r["mobile"], r["address"], r["tax"], r["salesman"])
    out: dict[int, str] = {}
    for oid in ids:
        payload = {"f": [(int(f["id"]), str(f.get("sha256") or ""), str(f.get("doc_kind") or ""))
                         for f in files.get(oid, [])],
                   "s": sorted(stamps.get(oid, [])), "x": extra}
        out[oid] = hashlib.sha1(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    return out, files


#: 判法的版本：同样的资料、新版判出来的结论与旧版不一样时加一（只改配置模板、加配置项那种升级不动它）。
#: 并进 `global_tag` 的尾巴，升级上来的机器上列着的单就整批重算一遍（零模型为主，受 `scan.max_orders` 限速，
#: 分几轮跑完）。不加的话，卡片挂着旧版的结论，点进文件夹那一遍才按新判法算——同一单两处说的不一样。
#: 1 = 0.13.0（2026-10-04 用户拍板「升级当天重算」）：料单里编号、配置、宽高、数量全空的纯说明行
#: 不再算「没写配置 / 没写宽高」（d0790cf）。0.12.0 及以前的尾巴上没有这一截。
#: 2 = 0.13.1（2026-10-05）：0.13.0 以前存的「没读成」（没有 `final`）要自动再读一次——可补读只在那一单重算时发生，
#: 而升级上来资料没变的单指纹不变、永远轮不到（独立复查查出）；加一让列着的单整批重算一遍，「接着排」会自己排完。
#: 3 = 0.13.2（2026-10-05）：文件夹里一份文件都没有的单，状态片从「缺 N 项」改写「未上传文件」——本机缓存的那句
#: 带着旧指纹，不加一的话资料没变的空文件夹会一直挂着「缺 N 项」。
#: 4 = 2026-10-11：图纸（DWG / DXF、矢量图纸 PDF）也交给 AI 读了（`ai_read.read_drawings_on`）——有图纸、资料没变的单
#: 指纹不变就永远轮不到读图纸；加一让列着的单整批重算一遍，`pending_files` 把图纸排进去读。
#: 5 = 2026-10-14：读文件先自动摆正（PDF 逐页、图片），没有文字层的矢量图纸 PDF 交给视觉模型认（`ai_read.READER_REV` 2）
#: ——近 `auto_read_days` 天、照老读法读过的 PDF 与图片要再读一遍；资料没变的单指纹不变就轮不到，加一让列着的单整批重算。
LOGIC_VERSION = 5


def global_tag(settings: dict, plant: dict, ai_ready: bool, rules_version: str = "") -> str:
    """指纹里全局的那一截：清单 / 能力配置改了、模型从不能用变成能用了（登录之后）、判法改了（`LOGIC_VERSION`），
    都该让每一单重算一遍。
    `rules_version`（`rules_tag`）：收件规则确认 / 改 / 关掉之后版本就变，列着的单下一轮整批重算（零模型，
    受 `scan.max_orders` 限速，分几轮跑完）。**空串时不加这一截**：没开收件规则的厂不因它整批重算。

    **`relax` 那一段等于代码缺省时不算进来**（2026-10-04 复核，旧版与新版各跑一轮对过）：那一段是这一版新加的
    （`INBOX_DEFAULTS` 与随包模板都有），整份 settings 照哈希的话，升级上来的每一家厂——开关关着、一条收件规则都没有的
    也算——列着的单全要重算一遍，与上面那句相反。数据盘上把它改严了（`never` 多几项、`max_dependents` 更小，人工标的
    不算缺可能就不生效了）才算进来，那时该重算。"""
    from bll.inbox.config import INBOX_DEFAULTS

    # 收件检查项（2026-10-14）盖在清单上之后，settings 里还带着底（`_base`）与几样记号（`_company`）：
    # 新加 / 停用的项已经在 items 里了，那两格不进指纹（底与 items 重复，记号是 items 算出来的）
    if isinstance(settings, dict) and any(str(k).startswith("_") for k in settings):
        settings = {k: v for k, v in settings.items() if not str(k).startswith("_")}
    if isinstance(settings, dict) and settings.get("relax") == INBOX_DEFAULTS.get("relax"):
        settings = {k: v for k, v in settings.items() if k != "relax"}
    # `ai.max_file_mb`（2026-10-04 卡顿与瘦身新加）同理：等于代码缺省时不进指纹，升级上来的厂不整批重算
    ai = settings.get("ai") if isinstance(settings, dict) else None
    if isinstance(ai, dict) and "max_file_mb" in ai:
        from bll.inbox.ai_read import MAX_FILE_MB

        if ai.get("max_file_mb") == MAX_FILE_MB:
            settings = dict(settings, ai={k: v for k, v in ai.items() if k != "max_file_mb"})
    # `ai.max_chunks_per_file`（2026-10-07 长文件分段读）只管**往后**怎么读一份文件，已经存下的读后记录不变、
    # 每一单的结论不变：一律不进指纹（升级上来不整批重算，改了它也不整批重算）
    # `ai.auto_orient` / `ai.orient_scan_pages`（2026-10-14 读之前自动摆正）同理：只管往后怎么读
    ai = settings.get("ai") if isinstance(settings, dict) else None
    _later = ("max_chunks_per_file", "auto_orient", "orient_scan_pages")
    if isinstance(ai, dict) and any(k in ai for k in _later):
        settings = dict(settings, ai={k: v for k, v in ai.items() if k not in _later})
    # `scan` 段 0.13.1 新加的两格（接着排停几秒、一时没读成冷却多久）只管调度、不影响任何一单的结论：
    # 一律不进指纹——升级上来不整批重算，改了它们也不整批重算。`max_orders` 0.13.0 就在指纹里，照旧（拿掉也会整批重算一次）
    scan = settings.get("scan") if isinstance(settings, dict) else None
    if isinstance(scan, dict) and ("continue_after_s" in scan or "retry_after_min" in scan):
        settings = dict(settings, scan={k: v for k, v in scan.items()
                                        if k not in ("continue_after_s", "retry_after_min")})
    try:
        text = json.dumps([settings, plant], ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        text = ""
    tag = f"{_digest(text)}|{'ai' if ai_ready else 'noai'}|j{LOGIC_VERSION}"
    return f"{tag}|{rules_version}" if rules_version else tag


def rules_tag(conn, pol) -> str:
    """指纹里收件规则那一截：已确认的收件规则的版本（`policy.Policy.version`）；有按客户写的规则时再并上
    客户名与别名表的摘要——客户资料补了一个别名，那几单套不套得上就变了，而 `fingerprints` 那一路只按
    `c.name = o.customer` 连客户资料，连不上别名（2026-10-04 评审第 4 条）。
    没有收件规则（开关关着、一条都没确认）是空串。读不出客户表就只用规则版本（最坏是补别名之后要等下一次改动才重算）。"""
    version = str(getattr(pol, "version", "") or "")
    if not version:
        return ""
    if getattr(pol, "by_customer", False):
        try:
            rows = conn.execute("SELECT name, short_name, aliases_json FROM customers ORDER BY name, id").fetchall()
            version += "+" + _digest(json.dumps([[str(r["name"] or ""), str(r["short_name"] or ""),
                                                  str(r["aliases_json"] or "")] for r in rows], ensure_ascii=False))
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).warning("收件箱指纹取客户名表没取成", exc_info=True)
    return version


__all__ = ["InboxResult", "evaluate", "fingerprints", "global_tag", "rules_tag", "unasked_said",
           "LEVEL_BUSY", "LEVEL_MISSING", "LEVEL_CONFLICT", "LEVEL_OUTSOURCE", "LEVEL_CONFIRM", "LEVEL_OK",
           "EXCUSED_GROUP", "REST_GROUP", "FOLDED_GROUPS", "NOT_NEEDED", "PENDING", "ItemResult"]
