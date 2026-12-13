"""AI 收件箱：一单的结论（2026-09-28）。

`evaluate(conn, oid)` 把几样收成一份 `InboxResult`，**每次现算、不存库**：
零模型取证（`evidence`）+ 模型读到的（`facts_store`，第二段接上）+ 推断（`infer`）+ 人工答案（`answers`）
→ 逐项判定（`checklist`）→ 收件规则与这一单的人工判断（`policy.apply`，只改「算不算缺」）
→ 工厂能不能做（`capability`，第三段接上）。

给界面的三样也在这里算，界面只摆：
- `chip()`：卡片页脚那枚状态片，只写一样最要紧的。优先级：正在读 > 缺 N 项（文件夹里一份文件都没有时写
  「未上传文件」，2026-10-05 用户拍板：没放东西进来，数缺几项没有意义；**缺的里面有「重要」的项时标红**，
  `LEVEL_IMPORTANT`，2026-10-14）> 有冲突 > 需外协 / 部分外协 > 待确认 N 项（只数必答的，可不填的读到了不催）
  > 异形 / 钻铣没问到 > 齐了（N 项不算缺）> 齐了。**「判断不了」不上卡片**——设备参数还没填时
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

#: 状态片的级别（界面按它挑字色，`ui/widgets/card_grid.CardDelegate._STATUS_COLORS`）。2026-10-19 用户定的字色：
#: 红 = 要向客户要的（缺的里有「重要」的项、有冲突）；黄 = 销售 / 营运自己填或自己定的（缺必答的项、待确认、没问到、外协）；
#: 绿 = 只缺可不填的项（不关键）；蓝 = 完单；灰 = 正在读 / 齐了
LEVEL_BUSY = "busy"
LEVEL_MISSING = "warn"
LEVEL_CONFLICT = "error"
LEVEL_OUTSOURCE = "out"
LEVEL_CONFIRM = "wait"
LEVEL_OK = "ok"
#: 缺的里面有「重要」的项（2026-10-14 用户：「用户可以选择哪些需要查的项比较重要，于是缺少的时候需要在资源界面的标签上
#: 就标红」）：字照旧是「缺 N 项」，字色是红
LEVEL_IMPORTANT = "alarm"
#: 必答的都齐了、只缺可不填的项（2026-10-19）：字照旧是「缺 N 项」（只数可不填没收到的），字色是绿
LEVEL_MINOR = "minor"
#: 文件夹「已制合同」那一格里放了成品合同（2026-10-19 用户：「当制好的合同放进去以后，ai收件箱的提示自动显示完单（蓝字）」）：
#: 字是「完单」，蓝字（`card_grid._STATUS_COLORS["done"]` = 主色、不铺底）；压过缺 / 冲突 / 外协 / 正在读——单子已经开完了，
#: 缺几项、读到哪儿都不再是这张卡片要说的事。判据只认 `files.doc_kind = contract_final`（`evidence.OrderData.final_files`）
LEVEL_DONE = "done"
DONE_CHIP = "完单"

#: 「不算缺」与「不用问 / 待定 / 可不填」两组缺省收起（页签按 `InboxResult.folded` 摆；人展开过的照人的来）
EXCUSED_GROUP = "不算缺"
REST_GROUP = "不用问 / 待定 / 可不填"
#: 2026-11-17 起「已收到」也缺省收起（用户「字太多」）：审单详情一打开先看见的是有问题的那几组，收到了的点开再看
FOLDED_GROUPS = (EXCUSED_GROUP, REST_GROUP, "已收到")

#: 被放过之后、工厂能不能做按「没有」判的两项：(项的键, 说的时候叫什么, 按什么判的)。`_judge` 只认有着落的值，
#: 这两项没着落就是 shape=False、drill=False 交给 `capability.judge`
_ASSUMED = (("shape", "异形", "不异形"), ("cnc", "钻铣", "不钻铣"))


def _unasked(items) -> list:
    """被放过的「是否异形」「钻铣」（这一单人工判了不算缺、或按收件规则不算缺）：[(叫什么, 按什么判的), …]。"""
    excused = {r.spec.key for r in items or [] if r.excused_kind}
    return [(word, assumed) for key, word, assumed in _ASSUMED if key in excused]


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
    #: 这一单的每一种产品、每一行尺寸（`bll/inbox/products.Piece`，2026-10-14）：页签上「产品明细」「尺寸」那两行展开的东西
    products: list = field(default_factory=list)
    #: AI 读文件时抄下来的加工要求原句（`ai_read.requirement_lines`，2026-10-15）：交给 `capability_ai` 判工厂能不能做
    requirements: list = field(default_factory=list)
    #: 工厂能不能做由 AI 照知识库判（2026-10-15，`bll/inbox/capability_ai`）：这一单存着的那一份判断（一单一份，没有是 None）、
    #: 该不该交给后台判（没判过 / 文件夹里有它没见过的文件，`capability_ai.needs_judging`）、存着的是不是判成了
    capability_record: dict | None = None
    capability_pending: bool = False
    capability_ok: bool = False
    #: 「已制合同」那一格里的几份（`evidence.OrderData.final_files`，2026-10-19）：非空 = 完单
    final_files: list = field(default_factory=list)
    #: 工艺审核（2026-10-19，`bll/inbox/process_review.Review`）：按知识库读出的参数表逐片判的结论；有产品而没有一行带尺寸时
    #: 是一份只写「没有逐片尺寸」的（2026-10-20），没有产品 / 开关关着是 None
    review: object | None = None
    #: 客户加工标准与国标的逐条比对（`bll/inbox/standards.Diff`，2026-10-25）：这一单文件夹里标成 / 认成客户加工标准的
    #: 那几份存着的比对记录摊开（一条要求一行）；没有是空表。页签「客户标准与国标不同」、临时信息、AI 工具摆的就是它
    standards: list = field(default_factory=list)
    #: 客户加工要求与本厂内控标准的逐条比对（`bll/inbox/internal_std.Diff`，2026-11-08）：这一单文件夹里每份文件存着的
    #: 比对记录摊开（一句要求一行、几份文件里的同一句只摆一次）；没有是空表。页签「客户要求与内控标准不同」、临时信息、AI 工具摆的就是它
    internal: list = field(default_factory=list)
    #: 这一单认出的客户名对客户档案的结果（`bll/inbox/customer_link.Link`，2026-10-25）：逐字对上 / 简写 / 可能是哪几家 /
    #: 散户写法要人确认 / 还没有档案；交结论那一刻按它记别名、建档（`customer_link.sync`）。没有客户名是 None
    customer_link: object | None = None
    #: 散件审单（2026-11-08，`bll/inbox/loose.py`）：几份不属于任何一单的文件的审单键（这几份文件内容的摘要）；有订单的是空串
    audit_key: str = ""
    #: 世界上没有的玻璃规格（2026-11-17，`bll/inbox/glass_exists.Finding`）：一种产品一条（21mm 的单片玻璃、PVB 1.0mm、
    #: 中空层 35mm）。和工艺审核（这家厂能不能做）是两件事：这里只看这种玻璃世上有没有，有产品名就判、零模型。没有是空表
    nonexistent: list = field(default_factory=list)
    #: 审单里逐片、逐层选的钢化（2026-12-07 用户第 12 条，`bll/inbox/temper_pick.State`）：分组、存着的选择、每一片最后算哪一种。
    #: 「钢化」那一项、工艺审核、临时信息里那一段都照它；页签上「逐片…」那扇窗摆的就是它（`temper_pick.dialog_data`）
    temper: object | None = None

    @property
    def loose(self) -> bool:
        """这是几份散件的审单结果（还没放进任何文件夹）：没有订单、带着审单键。交结论时不标状态、不建客户档案、不许补答。"""
        try:
            oid = int(self.order_id or 0)
        except (TypeError, ValueError):
            oid = 0
        return bool(self.audit_key) and oid <= 0

    # ---- 给界面的字
    def excused(self) -> int:
        """被放过（原本算缺、现在不算）的项数：按收件规则的 + 这一单人工判的。"""
        return self.tally.excused_rule + self.tally.excused_manual

    @property
    def done(self) -> bool:
        """这一单已经开出成品合同（文件夹「已制合同」里有文件）。"""
        return bool(self.final_files)

    def chip(self) -> tuple[str, str]:
        t = self.tally
        if self.done:
            # 完单压过一切（含「正在读」）：合同已经开出去了，卡片上只说这一件事
            return DONE_CHIP, LEVEL_DONE
        if self.reading:
            return "正在读", LEVEL_BUSY
        if not self.items:
            return "", ""
        if self.nonexistent:
            # 世上没有的玻璃（2026-11-17）：排在缺项前面、标红——要向客户问清楚的是这一样，问清之前别的都谈不上
            from bll.inbox.glass_exists import GROUP

            return f"{GROUP} {len(self.nonexistent)} 种", LEVEL_IMPORTANT
        if t.missing:
            # 文件夹里一份文件都没有（2026-10-05 用户拍板）：缺的是「文件」，不是 31 项里的哪几项——数出来的
            # 「缺 20 项」只是订单本身那几格之外全空，给不了任何线索。只换这一句，有冲突 / 外协 / 齐了照旧。
            if not self.files:
                return "未上传文件", LEVEL_MISSING
            # 缺的里面有重要的项：标红（2026-10-14）。文件夹一份文件都没有时照旧写「未上传文件」、不标红——
            # 那时重要的项必然都缺，新建的文件夹会一片红，而它缺的是「文件」不是哪一项
            return f"缺 {t.missing} 项", (LEVEL_IMPORTANT if t.important_missing else LEVEL_MISSING)
        if t.conflict:
            return f"有冲突 {t.conflict} 项", LEVEL_CONFLICT
        # 外协：逐片审核（2026-10-19）有数就按片说「外协 N 片」，没有逐片的照按产品判的那一段说「外协 N 种」
        rv = self.review
        if rv is not None and getattr(rv, "chip", ""):
            return rv.chip, LEVEL_OUTSOURCE
        cap = self.capability
        if cap is not None and getattr(cap, "chip", ""):
            return cap.chip, LEVEL_OUTSOURCE
        if t.to_confirm:
            # 只数必答的：可不填的项（加工选项缺省就是）读到了照摆在「可推断」里，不催（2026-10-14）
            return f"待确认 {t.to_confirm} 项", LEVEL_CONFIRM
        # 被放过的项绝不许只写「齐了」（2026-10-04 评审）：异形 / 钻铣被放过时工厂判断是按「没有」算的，不落到「齐了」
        unasked = _unasked(self.items)
        if unasked:
            return f"{' / '.join(w for w, _a in unasked)}没问到", LEVEL_CONFIRM
        # 必答的都齐了、只缺可不填的项：绿字「缺 N 项」（2026-10-19）。N 只数可不填没收到的；被放过的另算「不算缺」，
        # 不进这个数（人或规则明说了不算缺）
        if t.optional_missing:
            return f"缺 {t.optional_missing} 项", LEVEL_MINOR
        if self.excused():
            return f"齐了（{self.excused()} 项不算缺）", LEVEL_OK
        return "齐了", LEVEL_OK

    def summary(self) -> str:
        t = self.tally
        if not self.items:
            return "收件清单没读到，没法核对"
        bits = ["文件夹里还没有文件"] if not self.files else []
        if self.done:
            # 数据：已制合同那一格里有几份（卡片上那句「完单」的依据）
            bits.insert(0, f"{DONE_CHIP}（已制合同 {len(self.final_files)} 份）")
        if self.nonexistent:
            from bll.inbox.glass_exists import summary_text as _exists_said

            bits.append(_exists_said(self.nonexistent))
        bits.append(f"收到 {t.settled}")
        if t.inferred:
            bits.append(f"可推断 {t.inferred}")
        if t.missing:
            bits.append(f"没收到 {t.missing}" + (f"（重要 {t.important_missing}）" if t.important_missing else ""))
        if self.excused():
            how = "、".join(x for x in (f"按规则 {t.excused_rule}" if t.excused_rule else "",
                                        f"人工 {t.excused_manual}" if t.excused_manual else "") if x)
            bits.append(f"不算缺 {self.excused()}（{how}）")
        if t.optional_missing:
            bits.append(f"可不填没收到 {t.optional_missing}")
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
        from bll.inbox import internal_std as _ics
        from bll.inbox import standards as _std

        ics = _ics.summary_text(self.internal)
        if ics:
            text += f"；{ics}"
        std = _std.summary_text(self.standards)
        if std:
            text += f"；{std}"
        # 工艺审核逐片的结论（2026-10-20 用户：「工艺审查的结果并没有显示」——原先只在页签整棵树的最底下，
        # 顶上这一句与卡片悬停里一个字都没有）
        rv = self.review
        if rv is not None and getattr(rv, "summary", ""):
            text += f"；工艺审核：{rv.summary}"
        return text

    def headline(self) -> str:
        """审单详情顶上那一句（2026-11-17 用户：「审单细节可能过于啰嗦了，字太多」）：只说有问题的几样——世上没有的玻璃、
        缺几项、有冲突、外协 / 要确认、与内控标准 / 国标不同、待确认；收到几项、可推断、待定、不用问这些下面各组的标题上都有，
        这里不再数一遍。完整那一句（`summary`）在它的悬停里、卡片悬停与明言AI 照旧用它。"""
        t = self.tally
        if not self.items:
            return self.summary()
        bits = [DONE_CHIP] if self.done else []
        if not self.files:
            bits.append("文件夹里还没有文件")
        if self.nonexistent:
            from bll.inbox.glass_exists import summary_text as _exists_said

            bits.append(_exists_said(self.nonexistent))
        if t.missing:
            bits.append(f"缺 {t.missing} 项" + (f"（重要 {t.important_missing}）" if t.important_missing else ""))
        if t.conflict:
            bits.append(f"有冲突 {t.conflict} 项")
        from bll.inbox.capability import CONFIRM, OUTSOURCE

        rv, cap = self.review, self.capability
        rows = list(getattr(rv, "rows", None) or ())
        if rows:
            for code, word in ((OUTSOURCE, "外协"), (CONFIRM, "要确认")):
                n = sum(1 for r in rows if r.status == code)
                if n:
                    bits.append(f"{word} {n} 片")
        elif cap is not None:
            for code, word in ((OUTSOURCE, "外协"), (CONFIRM, "要确认")):
                n = sum(1 for g in (getattr(cap, "groups", None) or ()) if g.status == code)
                if n:
                    bits.append(f"{word} {n} 种")
        n = sum(1 for d in (self.internal or ()) if getattr(d, "different", False))
        if n:
            bits.append(f"与内控标准不同 {n} 处")
        n = sum(1 for d in (self.standards or ()) if getattr(d, "different", False))
        if n:
            bits.append(f"与国标不同 {n} 处")
        if t.to_confirm:
            bits.append(f"待确认 {t.to_confirm} 项")
        if len(bits) == (1 if self.done else 0) + (0 if self.files else 1):
            # 一样问题都没有：同卡片那一句（可不填的缺几项、几项不算缺照说，数据）
            if t.optional_missing:
                bits.append(f"齐了，可不填的缺 {t.optional_missing} 项")
            elif self.excused():
                bits.append(f"齐了（{self.excused()} 项不算缺）")
            else:
                bits.append("齐了")
        return "、".join(bits)

    def tooltip(self) -> str:
        """卡片悬停里那一行（完整那一句；页签顶上摆的是它的精简版 `headline`，这一句在它的悬停里）。"""
        return f"收件：{self.summary()}" if self.items else ""

    def followup_text(self) -> str:
        """复制追问清单：没收到 + 世上没有的玻璃 + 有冲突，一段能直接发出去的话。什么都没有返回空串。"""
        o = self.order
        head = " · ".join(x for x in (str(o.get("order_no") or ""), str(o.get("project_name") or "")) if x)
        missing = [r for r in self.items if r.counts_as_missing]
        # 重要的排前面、标出来（2026-10-14）：发给业务员的这一段，最要紧的那几项先补
        missing = [r for r in missing if r.spec.important] + [r for r in missing if not r.spec.important]
        conflicts = [r for r in self.items if r.status == CONFLICT]
        from bll.inbox.glass_exists import followup_lines

        exists = followup_lines(self.nonexistent)
        if not missing and not conflicts and not exists:
            return ""
        if self.loose:
            # 散件审单（2026-11-08）：还没有订单，说「这几份文件」
            lines = ["这几份文件还缺下面这几项，麻烦补一下。"]
        else:
            lines = [f"{head}：还缺下面这几项，麻烦补一下。" if head else "这一单还缺下面这几项，麻烦补一下。"]
        if not missing:
            # 什么都不缺、只有世上没有的玻璃 / 写的不一样的：开头那句不说「还缺」（2026-11-17）
            lines[0] = lines[0].replace("还缺下面这几项，麻烦补一下。", "有几样要确认一下。")
        for i, r in enumerate(missing, 1):
            extra = ""
            if r.status == PARTIAL and r.note:
                extra = f"（{r.note}）"
            lines.append(f"{i}. {r.spec.label}{extra}" + ("（重要）" if r.spec.important else ""))
        # 世上没有的玻璃（2026-11-17，`glass_exists.followup_lines`）：一种一行
        lines += exists
        if conflicts:
            lines.append("下面几项几份资料写的不一样，请确认以哪个为准：")
            for r in conflicts:
                # 按规则推的写「按…」；扫描件 / 图纸上读到的（只算可推断、没有推断依据）照原件写的说（2026-10-15）
                bits = [f"{e.source}写「{e.value}」" for e in r.evidences if e.kind != INFERRED or not e.rule]
                bits += [f"按{e.rule}" for e in r.evidences if e.kind == INFERRED and e.rule]
                lines.append(f"- {r.spec.label}：{'；'.join(bits)}")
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

def bring_customer(data, link, names) -> bool:
    """资料里读到的客户名对上了客户资料（逐字 / 简写）、这一单手上还没有客户资料：把那一家带进 `data`（订单与散件同一份，
    2026-12-03 起订单那一路也带；原先只有 `loose.enrich`）。带上了回 True（调用方再判一遍）。零写库：只读客户资料。"""
    if data is None or link is None or names is None or getattr(data, "customer", None) is not None:
        return False
    if str(getattr(link, "kind", "") or "") not in ("exact", "abbrev"):
        return False
    name = str(getattr(link, "customer", "") or "").strip()
    if not name:
        return False
    try:
        cust = names.customer(name)
        if not cust:
            return False
        canon = str(cust.get("name") or name)
        for n in names.match(name) or [name]:
            data.canonical_customer[str(n)] = canon
    except Exception:  # noqa: BLE001 - 客户资料读不出只是少一条兜底
        import logging

        logging.getLogger(__name__).exception("收件箱带客户资料出错")
        return False
    data.customer = cust
    return True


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
    result = InboxResult(order_id=int(order_id), order=data.order, files=data.files,
                         final_files=list(getattr(data, "final_files", None) or []),
                         audit_key=str(getattr(data, "audit_key", "") or ""))
    specs = checklist.load_specs(settings)
    if not specs:
        result.notes.append("收件清单没读到（config/inbox.yaml 与随程序发的模板都没有 items），没法核对")
        return result
    fact_rows: list = []
    # 这一单存着的工厂能力判断跟读后记录同一趟取（`capability_ai.order_key`），不多跑一趟库；没跟着取到的（调用方自己给了
    # model_evidence）由 `_judge_by_knowledge` 自己取。`cap_looked` 是一格元组 = 取过了（里面的 None = 没有）
    from bll.inbox import capability_ai, internal_std, process_review, standards

    # 散件（没有订单、带着审单键，`bll/inbox/loose.py`）的那一份按这几份文件的内容存（`cap-set-…`），有订单的照旧
    cap_key = capability_ai.key_for(order_id, result.audit_key) if (capability_ai.enabled(settings)
                                                                     and judges_capability(specs)) else ""
    # 客户加工标准的比对记录（2026-10-25）也跟这一趟取：一份文件一条，键 `std-<指纹>`
    std_keys = ({standards.record_key(f): standards.SPEC_VERSION for f in data.files}
                if standards.enabled(settings) else {})
    std_recs: list = []
    # 客户加工要求对内控标准的比对记录（2026-11-08）也跟这一趟取：一份文件一条，键 `ics-<指纹>`
    ics_keys = ({internal_std.record_key(f): internal_std.SPEC_VERSION for f in data.files}
                if internal_std.enabled(settings) else {})
    ics_recs: list = []
    # 工艺审核（2026-10-19）用的参数表（知识库读出来的，一库一份）也跟这一趟取，不多跑一趟库
    plant_key = process_review.plant_key() if (cap_key and process_review.enabled(settings)) else ""
    cap_looked: tuple | None = None
    plant_looked: tuple | None = None
    if model_evidence is None:
        from bll.inbox import ai_read

        try:
            extra = {}
            if cap_key:
                extra[cap_key] = capability_ai.SPEC_VERSION
            if plant_key:
                extra[plant_key] = process_review.SPEC_VERSION
            extra.update(std_keys)
            extra.update(ics_keys)
            known = ai_read.known_facts(conn, data, settings, fresh=True,     # 一次 evaluate 取一次，下面三处共用
                                        extra=extra or None)
            if std_keys:
                std_recs = standards.records_in(known, data)
            if ics_keys:
                ics_recs = internal_std.records_in(known, data)
            if cap_key:
                cap_looked = (known.get(cap_key),)
            if plant_key:
                plant_looked = (known.get(plant_key),)
            model_evidence = ai_read.model_evidence(conn, data, settings)
            fact_rows = ai_read.fact_rows(conn, data, settings)       # 不再查库：读后记录在 data.facts 里
        except Exception:  # noqa: BLE001 - 读过的取不出来，就当这一单还没被 AI 读过（只记日志，界面上不说，2026-10-15）
            import logging

            logging.getLogger(__name__).exception("收件箱取读后记录出错")
            model_evidence = []
    result.products = _products(data, fact_rows)
    if std_recs:
        result.standards = standards.diffs(std_recs, data)
        result.notes.extend(standards.notes_of(std_recs, data))
    if ics_recs:
        result.internal = internal_std.diffs(ics_recs, data)
    if fact_rows:
        from bll.inbox import ai_read

        result.requirements = ai_read.requirement_lines(fact_rows)
    # 没有料单时，AI 读到的产品配置也照料单那样推（不带 R 不充气、没镀膜……，2026-10-15）；有料单时 infer 自己不用它
    configs: list = []
    if fact_rows and not data.lines:
        from bll.inbox import ai_read

        try:
            configs = ai_read.product_configs(fact_rows)
        except Exception:  # noqa: BLE001 - 只是少几条推断
            import logging

            logging.getLogger(__name__).exception("收件箱取读到的产品配置出错")
    # 「交货日期」写成「N 天」的：按下单日期往后 N 天换成日子（2026-10-25 用户「提到天数一定是交货日期，直接累加到订货日期」）
    from bll.inbox import delivery_days

    def gather() -> tuple[list, list]:
        got = evidence.collect(data, settings) + list(model_evidence or [])
        got, said = delivery_days.apply(got, data)
        got += infer.infer(data, got, settings, plant, configs=configs)
        return got, said

    found, day_notes = gather()
    # 人工答案随 `evidence.load` 的那一条草稿查询一起读过了；调用方自己造的 OrderData 没带就照旧另读
    ans = data.answers if data.answers is not None else answers_mod.load(conn, order_id)
    # 审单里逐片、逐层选的钢化（2026-12-07，`temper_pick`）：单行 > 组 > 一起选 > 资料；「钢化」那一项的证据在判之前换掉
    from bll.inbox import temper_pick

    picks = data.temper_picks if data.temper_picks is not None else temper_pick.load(conn, order_id)
    result.temper = temper_pick.prepare(result.products, picks, ans)

    temper_spec = next((sp for sp in specs if sp.key == temper_pick.ITEM_KEY), None)

    def resolve() -> list:
        got, answered = temper_pick.rewrite(found, ans, result.temper, spec=temper_spec,
                                            synonyms=settings.get("synonyms") or {},
                                            negations=settings.get("negations") or {})
        items = checklist.resolve(specs, got, answered, settings.get("synonyms") or {},
                                  settings.get("negations") or {})
        temper_pick.mark_manual(items, result.temper)
        # 认出的客户名对客户档案（2026-10-25）：简写 / 还没有档案记在 `customer_link`，散户写法那一行改成「可推断」要人确认
        from bll.inbox import customer_link

        result.customer_link = customer_link.decide(items, names.variants() if names is not None else [],
                                                    answer=ans.get(customer_link.CUSTOMER_KEY) or {})
        return items

    result.items = resolve()
    # 订单上没写客户、资料里读到的客户名对上了客户资料（2026-12-03 用户「读出来客户以后并没有和客户管理功能做关联，
    # 理论上地址、银行账号这些应该都能对应上才对」）：把那一家的客户资料带进来再判一遍——开票信息、电话、地址照客户资料补上
    # （原先只认订单上敲的那个客户名，订单上空着就一样都不带；散件那一路 `loose.enrich` 早就这么做）
    if bring_customer(data, result.customer_link, names):
        found, day_notes = gather()
        result.items = resolve()
    result.notes.extend(day_notes)
    stale = temper_pick.stale_said(result.temper)
    if stale:
        result.notes.append(stale)
    try:
        result.notes.extend(_relax(conn, data, result.items, specs, ans, settings, rules, names))
    except Exception:  # noqa: BLE001 - 收件规则是旁路：套不上就照清单原样判，说一句，别让整份结论出不来
        import logging

        logging.getLogger(__name__).exception("收件箱套收件规则出错")
        result.items = resolve()            # 套到一半的那几格不留：重新判一遍，照清单原样
        result.notes.append("收件规则与这一单标的「不算缺」这一次没套上，按清单原样判")
    result.tally = checklist.tally(result.items)
    if result.customer_link is not None and getattr(result.customer_link, "said", ""):
        result.notes.append(result.customer_link.said)
    result.customer_label = _customer_label(data, result.items)
    result.class_values = _class_values(result.items, settings)
    result.canonical_customer = dict(data.canonical_customer or {})     # 已经查好的，原样留着（不多查一趟）
    if not judges_capability(specs):
        # 「加工」这一项停掉了（2026-10-14 收件检查项：别的行业把随程序发的那份玻璃清单整份停掉）：
        # 工厂能不能做那一段按玻璃的工序与设备判，跟着不判、一句话都不说
        return result
    _check_exists(result, settings)
    _judge_by_knowledge(conn, data, result, settings, looked=cap_looked)
    _review_rows(conn, data, result, settings, looked=plant_looked)
    return result


def _check_exists(result: InboxResult, settings: dict) -> None:
    """世界上没有的玻璃规格（2026-11-17，`bll/inbox/glass_exists`）：每一种产品拆层，21mm 的单片玻璃、PVB 1.0mm、
    中空层 35mm 这类记进 `result.nonexistent`。零模型、不看尺寸、不看哪家厂。出了岔子不拦结论（堆栈进日志）。"""
    from bll.inbox import glass_exists

    if not result.products or not glass_exists.enabled(settings):
        return
    try:
        result.nonexistent = glass_exists.check(result.products, settings)
    except Exception:  # noqa: BLE001 - 旁路：判不了就不摆这一组
        import logging

        logging.getLogger(__name__).exception("收件箱判玻璃规格有没有出错")
        result.nonexistent = []


def _review_rows(conn, data, result: InboxResult, settings: dict, *, looked: tuple | None = None) -> None:
    """工艺审核（2026-10-19，`bll/inbox/process_review`）：拿存着的那份参数表（知识库读出来的，`ensure` 在后台那一轮存）
    逐片判，零模型；参数表还没有就按骨架判（每一片「判断不了」并说清参数表还没读出来）。出了岔子不拦结论。"""
    from bll.inbox import process_review

    if not process_review.enabled(settings) or not result.products:
        return
    try:
        record = looked[0] if looked is not None else process_review.stored(conn)
        result.review = process_review.review(data, result.items, result.products, record, result.capability,
                                              said=result.requirements, tempers=result.temper)
        if result.review is None:
            # 有产品、没有一行带尺寸（只有合同价档、只有产品名）：照实说没有逐片尺寸，别让这一组整个不见（2026-10-20）
            result.review = process_review.Review(summary=process_review.NO_ROWS)
    except Exception:  # noqa: BLE001 - 旁路：堆栈进日志，页签上不摆这一组
        import logging

        logging.getLogger(__name__).exception("收件箱工艺审核出错")
        result.review = None


def _judge_by_knowledge(conn, data, result: InboxResult, settings: dict, *, looked: tuple | None = None) -> None:
    """工厂能不能做（2026-10-15 用户「工厂能不能做是要看知识库中的内容的」→ 拍板「先用 AI 读知识库直接判」）：
    这里**只查这一单存着的那一份判断**（一条查询），不调模型、不读知识库——界面线程上也走这里。没判过的写
    「判断不了」；文件夹里有它没见过的文件时照旧摆它（2026-10-15 起「说明」里不再说那一句）。真去判的是后台
    （`activity/inbox_board.InboxWorker._capability`，`capability_pending` 为真才判）。判法、什么时候重判、花钱的地方
    见 `bll/inbox/capability_ai.py` 文件头。"""
    from bll.inbox import capability_ai

    if not capability_ai.enabled(settings):
        return
    try:
        record = looked[0] if looked is not None else \
            capability_ai.stored_at(conn, capability_ai.key_for(result.order_id, result.audit_key))
        if not isinstance(record, dict):
            record = None
    except Exception:  # noqa: BLE001 - 工厂能不能做是旁路：出了岔子别让整份结论出不来
        import logging

        logging.getLogger(__name__).exception("收件箱取工厂能力判断出错")
        result.notes.append("工厂能不能做这次没取出来")
        return
    has_products = bool(result.products)
    sizes = capability_ai.sizes_of(result.products)
    # 这一单现在的产品名：存着的判断里已经没有的那几种不摆、还没判的写「判断不了」并交给后台补判（2026-10-22）
    names = capability_ai.current_names(result.products) if has_products else None
    verdict = capability_ai.verdict_of(record, has_products=has_products, sizes=sizes, names=names)
    result.capability = verdict
    result.capability_record = record
    result.capability_pending = capability_ai.needs_judging(record, data, has_products=has_products,
                                                            names=names, sizes=sizes, fixed_set=result.loose)
    result.capability_ok = bool(record and record.get("ok"))


def _temper_form_key() -> str:
    from bll.inbox.temper_pick import FORM_KEY

    return FORM_KEY


def _products(data, fact_rows: list) -> list:
    """这一单的每一行产品与尺寸（`bll/inbox/products`）：库里的料单 / 任务单 / 合同价表 + 读后记录里的。
    只是给页签展开看的数据：出了岔子就空着、记日志，结论照出（判缺看的是证据，不是这一份）。"""
    try:
        from bll.inbox import products

        return products.from_order(data) + products.from_fact_rows(fact_rows)
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("收件箱整理产品明细出错")
        return []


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


#: 工厂能不能做那一段只在清单上还有这一项时判（2026-10-14；2026-10-15 起由 AI 照知识库判，`_judge_by_knowledge`）
CAPABILITY_KEY = "process"


def judges_capability(specs) -> bool:
    """这份清单判不判工厂能不能做：「加工」还在就判（2026-10-14：别的行业把随程序发的玻璃清单停掉之后不判）。"""
    return any(getattr(s, "key", "") == CAPABILITY_KEY for s in specs or [])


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
        # 已制合同（2026-10-19）：不在五路并集里（不是客户资料），单独一截——放进去、拿掉都要让这一单重算成「完单」/ 不是；
        # 没有的单一个戳都不加，指纹与原先逐字节相同（升级上来不整批重算）
        for r in conn.execute(f"SELECT order_id, id, sha256 FROM files WHERE order_id IN ({holes}) AND doc_kind = ?",
                              chunk + [customer_overview.FINAL_CONTRACT_KIND]):
            put(r["order_id"], "F", r["id"], r["sha256"])
        # 逐片选的钢化（2026-12-07，`temper_pick`）也算一截：没选过的单没有这一行，指纹与原先逐字节相同
        for r in conn.execute(f"SELECT order_id, form_key, updated_at FROM form_drafts"
                              f" WHERE form_key IN (?, ?, ?, ?) AND order_id IN ({holes})",
                              [answers_mod.FORM_KEY, "order", "contract", _temper_form_key()] + chunk):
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
#: 6 = 2026-10-14 收件箱三条：重要的项缺了卡片标红、可不填的不催（控制项没提到下游不问、「待确认」只数必答的）、
#: 产品明细与尺寸全部读出来（`ai_read.READER_REV` 3：近几天交过这两项的文件与图纸再读一遍）——同样的资料判出来不一样，
#: 本机缓存的状态片带着旧指纹，不加一的话资料没变的单一直挂着旧的「缺 N 项」与旧颜色。
#: 同一版（2026-10-15，还没发出去）又加了：没有料单时 AI 读到的产品配置也拆成加工、膜系……、「膜系、膜面」那一整句按膜系号 / 膜面认
#: ——都在 6 里，不另加一；工厂能不能做改由 AI 照知识库判（`capability_ai`，plant.yaml 不再用）也在 6 里：
#: 判过的一单存一份，只在文件夹里出现了它没见过的文件时重判，不靠这个数。
#: 8 = 2026-10-20 用户报两单工艺审核错审：「/」分层的配置读得出了、尺寸当成配置的那一条不再读出 926mm 厚的玻璃、几份文件里
#: 写的同一片只判一次、按产品判的「判断不了」不再盖过程序逐片判的、存着的判断里比大小说反了的不算——卡片上「外协 N 片」会变。
#: 9 = 2026-10-21 清单照《下单信息表（新）》与《必查-从客户那来的信息》改了（交货日期、原片要求、价格、彩釉、夹层、中空……；
#: 钢化每一种玻璃都问、胶片挂在「夹层」下面、铝条挂在「中空」下面；大字的标重要、小字的可不填）——同样的资料判出来不一样。
#: 10 = 2026-10-22 模型交的「产品明细」是文件名的不算产品、整行带尺寸的只留规格（`products.product_name`）；「工厂能不能做」
#: 只摆这一单现在的产品，存着的判断里没判出来的那几种由后台补判（`capability_ai.unsettled_names`）——卡片上的结论会变。
#: 11 = 2026-10-24 订单状态按阶段重做（`bll/inbox/status_sync`）：每次 evaluate 之后按结论标「信息收集中 / 信息补充中」、
#: 把库里的旧码（draft / confirmed…）改写成新码——资料没变的单指纹不变就永远轮不到，加一让列着的单升级那天整批重算一遍。
#: 13 = 2026-10-28 图纸再读一遍（`ai_read.READER_REV` 5：矢量图纸 PDF 的尺寸、程序清单按表头认、异形与孔 / 门夹）——
#: 资料没变的单指纹不变就轮不到再读，加一让列着的单升级那天整批重算一遍（近几天的图纸跟着再读）。
#: 14 = 2026-11-08 读法补漏（`ai_read.READER_REV` 6：Word 里贴的截图、字画成线条的 PDF 页、图只盖住几成的扫描页、
#: 抄得太短换强一档、千问读不成交给文档解析服务）——同上，加一让列着的单那天整批重算，近几天的 PDF / Word 与读失败过的跟着再读。
#: 15 = 2026-11-08 客户加工要求对内控标准（`bll/inbox/internal_std`、`ai_read.READER_REV` 7：读文件时另抄质量 / 检验 / 包装要求原句）
#: ——同上，加一让列着的单那天整批重算，近几天读成了的文件再读一遍、跟着比内控标准。
#: 16 = 2026-11-16 图纸再读一遍（`ai_read.READER_REV` 8：圆形 / 不写编号的片、弯玻璃的宽、「R1143」不当编号、PDF 上的弧边）——
#: 同 13，加一让列着的单升级那天整批重算一遍（近几天的图纸跟着再读）。
#: 17 = 2026-11-17 审单多判一样「世界上有没有这种玻璃」（`bll/inbox/glass_exists`：21mm 的单片玻璃、PVB 1.0mm、中空层 35mm）
#: ——同样的资料卡片可能从「缺 N 项」变成「不存在的玻璃 N 种」，升级那天列着的单零模型重算一遍
#: 18 = 2026-11-18 压缩包能读了（`bll/archive.py`、`ai_read.READER_REV` 9：原先记成「这是一个压缩包」的读失败记录重读一次）
#: ——同 13，加一让列着的单升级那天整批重算一遍，资料没变的单也轮得到把里面的文件读出来。
#: 19 = 2026-11-24 图纸再读一遍（`ai_read.READER_REV` 10：异形片的宽1、宽2…、高1、高2…）——同 13，加一让列着的单升级那天
#: 整批重算一遍（近几天的图纸跟着再读）。
#: 20 = 2026-11-29 单据格式（知识库里那一类页，`ai_read.READER_REV` 11）：认得上的表格单据逐片由程序读——南玻的生产加工单
#: 原先「尺寸」「产品明细」被闸门丢掉、页签上是没收到。同 13，加一让列着的单升级那天零模型整批重算一遍，
#: 当初丢过这两项的 Excel 跟着再读。
#: 21 = 2026-12-02 客户公司的信息（`ai_read.READER_REV` 12）：解析过的合同 / 料单 / 任务单的抬头落款交给模型读、长开票资料
#: 不再被丢、客户名称简称与全称算同一家不判冲突。同 13，加一让列着的单升级那天零模型整批重算一遍。
#: 22 = 2026-12-03 开票信息由程序认（`bll/inbox/invoice.py`、`ai_read.READER_REV` 13）、按税号 / 账号比不再逐字比；
#: 订单上没写客户而资料里的客户名对上了档案，带上那一家的客户资料判（`bring_customer`）——同样的资料判出来不一样，加一
#: 23 = 2026-12-05 术语库（`bll/terms/library`）：读配置之前先把认得的代号写成标准写法（膜系号认成几银、镀膜，
#: 认得出是哪家写法的基片代号认成颜色）——带这些代号的单「膜系」「钢化」那几项判出来不一样，加一让列着的单
#: 升级那天零模型整批重算一遍。读后记录不重读（`READER_REV` 不动）：提示词多的那一段术语对照只管以后新读的文件。
#: 厂里之后在归一词典里加的词条不进指纹：已经核对过的单要等资料变了、或人点「重新核对」才照新词条算
#: 24 = 2026-12-07 逐片选钢化（用户第 12 条，`temper_pick`）：一种玻璃里几片钢化不一样的（「全钢+半钢」「不钢化+全钢」）
#: 不再按最长包含认成一种（`checklist._combo_norm`）——带这种配置的单「钢化」那一项与跟着问的马克、均质判出来不一样，
#: 加一让列着的单升级那天零模型整批重算一遍
#: 25 = 2026-12-08 读产品名称只经统一拆层器（`bll/quote_core/glass_name`，CLAUDE.md 铁律 14）：层间「＋」「-」、`超白12mm钢化`、
#: 开头的「中空玻璃：」、`PVB1.52`、`12ar` / `12mm氩气`、`（全超白）`、`L0W-E` 读得出了；不是玻璃的那几行（铝单板、副框…）
#: 不再问加工、钢化，也不进工艺审核
#: 26 = 2026-12-12 只跟着单据问的三项（`checklist.ItemSpec.only_with_docs`）：采购计划表上的计划到货时间（按日子比）、
#: 几张提料单合起来的发运地（几张写的不一样不算冲突）、玻璃配置在不在合同范围。文件夹里没有这两种单据的单子这三项整个不摆，
#: 结论一个字不变；有的单子多问这几项——加一让升级那天零模型整批重算一遍
LOGIC_VERSION = 26


def knowledge_version(pages) -> str:
    """公司知识那一截指纹（2026-10-15 工厂能不能做由 AI 照知识库判）：公司共享、已确认的知识页（不含规则）的编号、改动时间、
    正文长度的摘要。知识库改了，列着的单下一轮整批重算（零模型：判过的单照用存着的那一份、不重判，见 `capability_ai`
    文件头）——只有上一次「知识库里一页都挑不出」的单这时会真去判。没有页回空串。"""
    rows = []
    for p in pages or []:
        if getattr(p, "kind", "") == "rule" or getattr(p, "owner", "") or getattr(p, "status", "") != "confirmed":
            continue
        rows.append([str(getattr(p, "id", "")), str(getattr(p, "updated_at", "") or ""),
                     len(str(getattr(p, "body", "") or ""))])
    if not rows:
        return ""
    return _digest(json.dumps(sorted(rows), ensure_ascii=False))


def global_tag(settings: dict, plant: dict, ai_ready: bool, rules_version: str = "", *,
               knowledge: str = "") -> str:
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
    # `standards` 段（2026-10-25 客户标准对国标）只管往后怎么比、存着的记录按文件指纹认：一律不进指纹
    # （升级上来不整批重算——判法版本那一截另算一次；改了它也不整批重算）
    if isinstance(settings, dict) and "standards" in settings:
        settings = {k: v for k, v in settings.items() if k != "standards"}
    # `internal_std` 段（2026-11-08 客户加工要求对内控标准）同上：存着的记录按文件指纹、句子与内控标准那一版认，一律不进指纹
    if isinstance(settings, dict) and "internal_std" in settings:
        settings = {k: v for k, v in settings.items() if k != "internal_std"}
    # `loose` 段（2026-11-08 散件审单，`bll/inbox/loose.py`）只管一次审几份、一批读几份，与哪一单的结论都无关：一律不进指纹
    if isinstance(settings, dict) and "loose" in settings:
        settings = {k: v for k, v in settings.items() if k != "loose"}
    try:
        text = json.dumps([settings, plant], ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        text = ""
    tag = f"{_digest(text)}|{'ai' if ai_ready else 'noai'}|j{LOGIC_VERSION}"
    if rules_version:
        tag = f"{tag}|{rules_version}"
    return f"{tag}|k{knowledge}" if knowledge else tag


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


__all__ = ["InboxResult", "evaluate", "fingerprints", "global_tag", "rules_tag",
           "LEVEL_BUSY", "LEVEL_MISSING", "LEVEL_CONFLICT", "LEVEL_OUTSOURCE", "LEVEL_CONFIRM", "LEVEL_OK",
           "LEVEL_IMPORTANT", "LEVEL_DONE", "DONE_CHIP",
           "EXCUSED_GROUP", "REST_GROUP", "FOLDED_GROUPS", "NOT_NEEDED", "PENDING", "ItemResult"]
