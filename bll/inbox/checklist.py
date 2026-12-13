"""收件箱清单：每一项的出现条件与状态判定（2026-09-28）。

清单本身在 `config/inbox.example.yaml`（问卷 31 题，铁律 4）；这里只做判定，全部确定性（铁律 1）。

一项的状态（`STATUS_ZH`）：
- received  已收到：某份文件 / 库里某一格逐字写着
- manual    人工填写：有人在收件箱里手填的（最可信，但与原文对不上照样判冲突，不盖掉原文）
- confirmed 已确认：可推断的值被人点了确认
- inferred  可推断：由写明的规则从已收到的推出来，请确认
- partial   没收齐：收到了一半（写了 Low-E 没写膜面、写了 PVB 没写国产进口）
- missing   没收到
- conflict  有冲突：两个来源对不上，两边原样摆出来，不替人挑
- not_needed 不用问：按问卷条件这一单不问（不是夹层就不问胶片）
- pending   待定：决定它问不问的那一项自己还不知道

几条判据（别退回去）：
- **兜底推断（fallback）只在没有更硬的来源时才用**，不与别的来源比冲突——客户资料里的电话是公司电话，
  这一单的联系人另有其人是常事，那不叫冲突。按工艺标准推的（`12A` → 不充气）不是兜底，
  它与原文对不上就是真冲突（配置写 12A、加工要求写充氩——营运要去问）。
- **multi 项按玻璃配置分组**：中空 60 行、钢化单片 15 行是两种玻璃，不是冲突；整单口径的说法（`scope=""`）
  与每一组都比。
- **文字项一边包含另一边不算冲突**（「冠鲁」对「山东冠鲁玻璃」、项目名多写了「一期」），真不一样才算。

收件规则（2026-10-04）：`resolve` 之后由 `bll/inbox/policy.apply` 再走一遍，**只改「算不算缺」**
（`ItemResult.required` / `partial_ok` 那几格），状态、值、证据一个字不动；`_resolve_one` 与 `_condition`
不为规则改——它们问的是「要不要问」，规则问的是「没收到算不算缺」，两件事（2026-10-14 `_condition` 多了一条与规则无关的：
可不填的控制项没提到时下游不问，见下）。`counts_as_missing` 按有效必答算，
没套规则时与原先逐字相同。

级别（2026-10-14 用户三条里的两条）：
- **重要**（`ItemSpec.important`）：只影响卡片状态片的颜色——算缺的里面有重要的，`Tally.important_missing` 不为零，
  `service.InboxResult.chip` 标红。状态、算不算缺一格不动。
- **可不填**（`required: false`）：没收到不算缺（原先就是）；**可推断的也不催**（`Tally.to_confirm` 只数有效必答的，
  「待确认 N 项」不数它们，它们照旧摆在「可推断」那一组）；**控制项可不填又没提到时，下游跟着不问**（`_condition`：
  没提飞边就不问飞边图纸，原先挂在待定里）。加工选项缺省可不填，见 `config/inbox.example.yaml` 文件头。

「否 / 是」与「具体」（2026-10-21 用户照《下单信息表（新）》与《必查-从客户那来的信息》：「更改为可直接勾选的是/否，
是则跳出填空框或其它选项的选择」）：
- `ItemSpec.no_option`：单选题里「否」那一个选项（`no_option` 没写、选项里有「否」就是它）。有它的项在页签上摆「是 / 否」两颗键；
  `yes_options` = 其余几个。
- `ItemSpec.detail`：选了这几个选项要再写一句具体的（「其他」写是什么、「特殊包装」写怎么包、「原片要求：是」写哪家的）。
  人工答案那一格多一个 `detail`，证据也带（`Evidence.detail`），**值照旧是那个选项**——归一、比冲突、判下游问不问都只看选项，
  显示的时候接上「：具体」（`_display`）。具体那一句不进 `match_option`：「其他：不打标」里的「不」会被当成否定。
- `Evidence.blank`：「没写钢不钢」「配置读不出」这种占位的证据（没收齐）不和别的说法比冲突——原先人在页签上答一句「全钢」，
  就和「没写」那条比成了「有冲突」。
- `follow_ups(specs, key, option)`：选了这一项的这一个选项之后跟着问的那几项（`when` 里写着它、并且这一个选项落在条件里），
  再往下一层（马克 → 马克位置）也算；附件类不算（图要人放进文件夹）。页签上点「是」弹的那扇小窗照它摆。

只跟着某几种单据问的项、几份资料合起来的项、日子（2026-12-12，订单包那三项照这三格写，见 `config/inbox.example.yaml`）：
- `ItemSpec.only_with_docs`（单据类型码）：这一单的文件夹里一份这几种单据都没有，这一项**整个不摆**——不进结论、不算缺、
  不算可不填没收到、不进「不用问」的数、不上卡片、不进追问清单，与清单上没有这一项逐字一样（别家厂没有这几种单据，结论一个字不变）；
  依赖它的项照「这一单不用问，跟着不用问」走。这一单有哪几种单据由 `evidence.collect` 交一串记号（`DOC_KINDS_KEY`），
  `resolve` 只拿它判这一格——判定一份单子的那几样（`service.evaluate`）一个字不用改。
- `ItemSpec.merge`：几份资料各写一部分（几张提料单各写各的发运地、模型逐张读出来的也是一张一个），几条说法**合起来**就是这一项的值，
  不比冲突；摆的时候拆成一个个写法、去重、照先后用「、」接起来（`merge_parts`）。
- `ItemSpec.date`：这一项是个日子，几种写法按日子比（「2026/05/15」与「2026-05-15」是同一天，不算冲突）。只管写了它的项，
  别的日子项照旧（改它们会让别的单的结论变）。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

RECEIVED = "received"
MANUAL = "manual"
#: 「尺寸」那一项按行报的侧面（「4 / 5 行有宽高」「1 行没写宽高」「1 行没写数量」）。带这个侧面的「没收齐」说的是
#: **某一份单据里的某几行**，别的文件（合同 PDF 上模型读出的几行尺寸）读得再全也填不上那几行——`_covered` 对它恒回 False
#: （2026-10-19 用户：「不能出现 5 片中只有一片缺失参数，但是由于其他 4 片有，就没有核查出来」；探针实见料单「1 行没写宽高」
#: 被同一单合同 PDF 上模型读出的「3 行尺寸」盖成了「已收到」）。只有人工答一句（MANUAL）才算补上。
ROWS_ASPECT = "rows"
CONFIRMED = "confirmed"
INFERRED = "inferred"
PARTIAL = "partial"
MISSING = "missing"
CONFLICT = "conflict"
NOT_NEEDED = "not_needed"
PENDING = "pending"

STATUS_ZH = {
    RECEIVED: "已收到", MANUAL: "人工填写", CONFIRMED: "已确认", INFERRED: "可推断",
    PARTIAL: "没收齐", MISSING: "没收到", CONFLICT: "有冲突",
    NOT_NEEDED: "不用问", PENDING: "待定",
}

#: 算「有着落」的状态
SETTLED = (RECEIVED, MANUAL, CONFIRMED)

#: 「这一单的文件夹里有哪几种单据」的记号（2026-12-12，`ItemSpec.only_with_docs`）：`evidence.collect` 照文件夹里每一种单据类型
#: 各交一条这个键的证据（值 = 单据类型码），`resolve` 只拿它判带 `only_with_docs` 的项问不问。清单上没有这个键，
#: 它不是哪一项的证据，判定、摆证据都碰不到它
DOC_KINDS_KEY = "@doc_kinds"


@dataclass
class ItemSpec:
    key: str
    no: int
    label: str
    kind: str = "text"                 # text / choice / file
    options: tuple = ()
    required: bool = True
    when: dict = field(default_factory=dict)
    multi: bool = False
    #: 2026-10-14 收件检查项（`bll/inbox/custom_items.py`）：交给读文件的模型的那一句「怎么认」；`custom` = 这家厂自己加的项
    hint: str = ""
    custom: bool = False
    #: 2026-10-14 重要：这一项算缺时卡片状态片标红（`service.LEVEL_IMPORTANT`）。级别在「检查项」窗里按公司改
    important: bool = False
    #: 2026-10-21 「否」那一个选项（空 = 这一项不是「否 / 是」题）；选了要再写一句具体的那几个选项
    no_option: str = ""
    detail: tuple = ()
    #: 2026-12-12 只在文件夹里有这几种单据（单据类型码）时才问；空 = 恒问（见文件头）
    only_with_docs: tuple = ()
    #: 2026-12-12 几份资料各写一部分，合起来是这一项的值、不比冲突（见文件头）
    merge: bool = False
    #: 2026-12-12 这一项是个日子：几种写法按日子比（见文件头）
    date: bool = False

    @property
    def yes_options(self) -> tuple:
        """「是」那一边的几个选项（不是「否 / 是」题时回空）。"""
        if not self.no_option:
            return ()
        return tuple(o for o in self.options if o != self.no_option)


@dataclass
class Evidence:
    """一条证据：某一项在某处写着什么。"""

    key: str
    value: str
    kind: str = RECEIVED               # received / inferred / manual
    source: str = ""                   # 出处（「合同《…》· 加工要求」「料单 · 玻璃配置」「客户资料」）
    quote: str = ""                    # 原文片段
    rule: str = ""                     # 推断依据（inferred 才有）
    file_id: int | None = None
    scope: str = ""                    # "" = 整单；否则是一种玻璃配置（multi 项按它分组）
    lines: int = 0                     # 这种配置有几行
    partial: str = ""                  # 只收到一半时还缺什么
    fallback: bool = False             # 兜底推断：有更硬的来源就不用它
    by_model: bool = False             # 模型读出来的
    off_option: bool = False           # 单选题归不上问卷选项
    norm: str = ""                     # 归一值（比冲突用；空 = 用 value 归一）
    aspect: str = ""                   # 同一项的哪个侧面（铝条：宽度 / 类型）；不同侧面之间不比冲突
    needs: tuple = ()                  # 只收到一半时缺哪几个侧面：((侧面, 名字)…)；都补上了才算收齐
    detail: str = ""                   # 选项后面那一句具体的（「其他：手工打标」里的「手工打标」，2026-10-21）
    blank: bool = False                # 占位（「没写钢不钢」「配置读不出」）：只说缺，不和别的说法比冲突


@dataclass
class ItemResult:
    spec: ItemSpec
    status: str
    value: str = ""
    evidences: list = field(default_factory=list)
    note: str = ""                     # 为什么待定 / 不用问 / 缺什么
    values: tuple = ()                 # 归一后的取值（给别的项判条件用）
    # ---- 下面几格只由 `bll/inbox/policy.apply` 写（2026-10-04 收件规则）：**只改「算不算缺」**，
    # 上面的状态、值、证据、说明一个字不动（`_resolve_one` 整段不读 `spec.required`，改它不会让任何一项换状态）
    required: bool | None = None       # 有效必答：None = 照清单；收件规则 / 这一单的人工判断改过就是 True / False
    partial_ok: bool = False           # 没收齐不算缺（只放宽没收齐，一点没收到仍按必答算）
    excused_kind: str = ""             # 原本算缺、现在不算：rule = 按收件规则，manual = 这一单人工判的
    excused_by: str = ""               # 「从哪来」那一格：按规则「…」/ 人工（谁）
    waived_by: str = ""                # 这一单标过不算缺（谁 时间）——人工那一格还在就有，生没生效都写
    asked_by: str = ""                 # 这一单定了要问（谁 时间）
    rule_ids: tuple = ()               # 定了这一项算不算缺的收件规则编号
    pending_rules: tuple = ()          # ((编号, 标题), …) 对得上这一项、还没审核的
    waiting_rules: tuple = ()          # ((编号, 标题, 等的是哪一项), …) 条件还定不下来、没用上的
    excusable: bool = False            # 现在能不能标「这一单不算缺」（算缺、判得、依赖数没超限）
    rule_notes: tuple = ()             # 悬停里的几行：按哪条规则、理由、在等什么（都是数据）
    # 文件与订单资料上写着的几种值（归一后，人工那一条不算；`_resolve_one` 写）。人在页签上填一格时把这一份记进那一格
    # （`answers` 的 `seen`）：人看着这几种说法定下的，这几种从此不和他比冲突（2026-12-07）
    heard: tuple = ()
    # 文件与订单资料上写着的几种说法，按归一值并成一种一条（2026-12-12，人工那一条不算；`_resolve_one` 写）：
    # ((归一值, 摆出来的字, 出处, 原文片段), …)。摆出来的字：单选题是选项原文（几片不一样的「全钢+半钢」照写），
    # 填空题是第一份资料上的原文。有冲突时页签下拉、订单助手卡、问人的那一句都照它摆「几份资料各写的什么」
    # （`bll/inbox/view.said_values`，一份判据）；出处几份并在一起用「；」接，照规则推出来的写「按〈规则〉」
    said: tuple = ()

    @property
    def effective_required(self) -> bool:
        """有效必答：收件规则 / 这一单的人工判断改过就按改过的，否则照清单（`spec.required`）。"""
        return self.spec.required if self.required is None else bool(self.required)

    @property
    def counts_as_missing(self) -> bool:
        """算不算进「缺 N 项」：有效必答，并且没收到、或者没收齐而又不是「没收齐不算缺」。
        没套过收件规则时（`required` 为 None、`partial_ok` 为假）与原先逐字相同。"""
        if not self.effective_required:
            return False
        if self.status == MISSING:
            return True
        return self.status == PARTIAL and not self.partial_ok


# ---------------------------------------------------------------- 清单

def load_specs(settings: dict) -> list[ItemSpec]:
    """按配置里的顺序（问卷题号）列出清单。坏格子跳过，不让一格写错拖垮整份。"""
    out: list[ItemSpec] = []
    for key, raw in (settings.get("items") or {}).items():
        if not isinstance(raw, dict):
            continue
        try:
            no = int(raw.get("qno") or 0)       # 不叫 no：YAML 会把 no 读成布尔值「否」
        except (TypeError, ValueError):
            no = 0
        when = raw.get("when") or {}
        options = tuple(str(o) for o in (raw.get("options") or []))
        no_option = str(raw.get("no_option") or ("否" if "否" in options else "")).strip()
        if no_option not in options:
            no_option = ""
        if "detail" in raw:
            detail = tuple(str(o) for o in (raw.get("detail") or []) if str(o) in options)
        else:
            detail = tuple(o for o in options if o.startswith("其他"))
        out.append(ItemSpec(
            key=str(key), no=no, label=str(raw.get("label") or key),
            kind=str(raw.get("kind") or "text"),
            options=options,
            required=bool(raw.get("required", True)),
            when={str(k): [str(v) for v in (vs or [])] for k, vs in when.items()} if isinstance(when, dict) else {},
            multi=bool(raw.get("multi", False)),
            hint=str(raw.get("hint") or "").strip(), custom=bool(raw.get("custom", False)),
            important=raw.get("important") is True, no_option=no_option, detail=detail,
            only_with_docs=_doc_kinds(raw.get("only_with_docs")),
            merge=raw.get("merge") is True, date=raw.get("date") is True))
    out.sort(key=lambda s: s.no)          # 稳定排序：同题号（第 3 题三格）保持配置里的先后
    return out


def _doc_kinds(raw) -> tuple:
    """`only_with_docs` 那一格：单据类型码的列表（写成一个字也认）。空的、不是字的格子跳过。"""
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(dict.fromkeys(str(k).strip() for k in raw if isinstance(k, str) and str(k).strip()))


def asked_for(spec: ItemSpec, doc_kinds) -> bool:
    """这一项这一单问不问（`only_with_docs`）：没写这一格的恒问；写了的，文件夹里有其中一种单据才问。"""
    return not spec.only_with_docs or bool(set(spec.only_with_docs) & set(doc_kinds or ()))


def follow_ups(specs, key: str, option: str, *, depth: int = 2) -> list:
    """选了 `key` 这一项的 `option` 之后跟着问的那几项（`when` 里写着 `key`、`option` 落在条件里），再往下 `depth - 1` 层
    （下一层不看选的是哪个：那一层还没答）。附件类不算（图要放进文件夹，填不了）。按清单的先后。"""
    out: list = []
    level = [(key, option)]
    seen = {key}
    for _ in range(max(1, depth)):
        nxt: list = []
        for ctrl, picked in level:
            for s in specs or []:
                if s.key in seen or ctrl not in (s.when or {}):
                    continue
                wanted = s.when.get(ctrl) or []
                if picked is not None and picked not in wanted:
                    continue
                seen.add(s.key)
                if s.kind != "file":
                    out.append(s)
                nxt.append((s.key, None))
        level = nxt
        if not level:
            break
    order = {s.key: i for i, s in enumerate(specs or [])}
    return sorted(out, key=lambda s: order.get(s.key, 0))


# ---------------------------------------------------------------- 归一

def norm_text(text: str) -> str:
    """比较用：NFKC、去空白、casefold、去掉首尾标点。"""
    s = unicodedata.normalize("NFKC", str(text or ""))
    s = re.sub(r"\s+", "", s).casefold()
    return s.strip("。，,.;；:：、")


#: 一格值里带着否定（「不充氩气」「返利：无」「不需要钻孔」「无需均质」）。先剥掉「是否」——那是问法不是否定
_NEG_IN_VALUE = re.compile(r"不|无|非|未|没有|否")


def match_option(spec: ItemSpec, raw: str, synonyms: dict, negations: dict | None = None) -> str:
    """单选题：原文 → 问卷选项。先整格比；再看带没带否定（带了就是这一项的否定选项，`negations`）；
    最后找原文里包含的最长那个词。归不上返回空串。

    否定那一步是 2026-09-28 复核补的：只按「最长包含」认，「不充氩气」里最长的词是「充氩气」→ 氩气，
    「返利：无」→ 是（提供价格），一个明明白白的「否」被记成「是」——比没收到糟得多。
    """
    text = norm_text(raw)
    if not text:
        return ""
    table: list[tuple[str, str]] = []            # (归一后的写法, 选项)
    for opt in spec.options:
        table.append((norm_text(opt), opt))
    for opt, words in ((synonyms or {}).get(spec.key) or {}).items():
        for w in words or []:
            table.append((norm_text(w), str(opt)))
    for word, opt in table:
        if word and text == word:
            return opt
    neg = (negations or {}).get(spec.key)
    if neg and _NEG_IN_VALUE.search(text.replace("是否", "")):
        return str(neg)
    best = ("", "")
    for word, opt in table:
        if word and word in text and len(word) > len(best[0]):
            best = (word, opt)
    return best[1]


def option_parts(spec: ItemSpec, value) -> tuple:
    """一格值是几个选项拼的（「全钢+半钢」：一种玻璃里几片钢化程度不一样，2026-12-07）就拆成那几个选项；
    不是就回 (值,)，空回 ()。判条件（`_condition`）、下拉摆不摆一个选项（`view.choice_values`）都按拆开的看。"""
    v = str(value or "")
    if spec.kind == "choice" and "+" in v:
        parts = tuple(p for p in v.split("+") if p)
        if len(parts) > 1 and all(p in spec.options for p in parts):
            return parts
    return (v,) if v else ()


def _combo_norm(spec: ItemSpec, raw, synonyms: dict, negations: dict | None) -> str:
    """multi 单选题里「全钢+半钢」这种（`evidence.config_evidence` 把一种玻璃各片的钢化程度用「+」接起来）：每一截都归得上
    问卷选项的，按选项的先后收成「全钢+半钢」；只有一种就是那一种。原先整格交给 `match_option`，按最长包含认成第一个
    （「全钢+半钢」→ 全钢、「不钢化+全钢」→ 不钢化），几片不一样的钢化在页签上只剩一种（2026-12-07 用户第 12 条）。
    有一截归不上（「钢化+均质」「6mm钢化+12A」）回空串，照原先整格认。"""
    if not spec.multi:
        return ""
    text = str(raw or "")
    if "+" not in text and "＋" not in text:
        return ""
    parts = [p.strip() for p in re.split(r"[+＋]", text) if p.strip()]
    if len(parts) < 2:
        return ""
    got = set()
    for p in parts:
        opt = match_option(spec, p, synonyms, negations)
        if not opt:
            return ""
        got.add(opt)
    return "+".join(o for o in spec.options if o in got)


def evidence_norm(spec: ItemSpec, ev: Evidence, synonyms: dict, negations: dict | None = None) -> str:
    if ev.norm:
        return ev.norm
    if spec.date:
        # 日子按日子比（2026-12-12）：模型从表格里抄的是「2026/05/15」，程序从快照里读的是「2026-05-15」，是同一天
        from bll.inbox.evidence import norm_date

        day = norm_date(ev.value)
        if day:
            return day
    if spec.kind == "choice":
        combo = _combo_norm(spec, ev.value, synonyms, negations)
        if combo:
            return combo
        opt = match_option(spec, ev.value, synonyms, negations)
        if opt:
            return opt
    return norm_text(ev.value)


# ---------------------------------------------------------------- 判定

#: 按「是不是同一家公司」比的项（2026-12-02 用户报「审单详情出现多次提及了客户公司的信息以后没有采集到」：
#: 合同写全称、聊天写简称、开票资料写带地名的全称，原先逐字比判成有冲突，客户名称这一项就成了冲突、哪一种都不算收到）
_SAME_COMPANY_KEYS = ("customer",)


def _same_company(a: str, b: str) -> bool:
    """两种写法是不是同一家：核心字（去掉开头的地名、去掉公司字样，`bll/store/customer_match.core`）都够两个字、
    一边包含另一边。「山东冠鲁建设集团有限公司」对「冠鲁」对「冠鲁建设」都算同一家；「冠鲁」对「金昌达」不算。"""
    try:
        from bll.store import customer_match

        params = customer_match.load_params()
        floor = int(params.get("min_core_chars") or 2)
        ca, cb = customer_match.core(a, params), customer_match.core(b, params)
    except Exception:  # noqa: BLE001 - 认不出就照逐字比
        return False
    return len(ca) >= floor and len(cb) >= floor and (ca in cb or cb in ca)


#: 客户开票信息按税号 / 账号比（2026-12-03）：合同里抄的、开票资料截图上的、客户资料里存的写法各不一样
#: （「税号 …；开户行 …」对「纳税人识别号：…」），逐字比全成了有冲突；同一个税号就是同一家，税号不一样才是真冲突
_INVOICE_KEY = "invoice_info"


def _same_invoice(a: str, b: str) -> bool | None:
    """两句开票信息是不是同一家：都写了税号比税号、都写了账号比账号；没有同一种号可比当同一家（不算冲突）。拆不开回 None。"""
    try:
        from bll.inbox import invoice

        got = invoice.same(a, b)
    except Exception:  # noqa: BLE001 - 拆不开就照逐字比
        return None
    return True if got is None else got


def _disagree(spec: ItemSpec, a: str, b: str, *, loose: bool = False) -> bool:
    """`loose`：有一边是只收到一半的（配置里写了 SGP 没写国产进口），一边包含另一边就算一致——
    「国产SGP」对「SGP」不是冲突，「PVB」对「国产SGP」才是。客户名称按「是不是同一家」比（`_same_company`）。"""
    if a == b:
        return False
    if spec.key == _INVOICE_KEY:
        same = _same_invoice(a, b)
        if same is not None:
            return not same
    if spec.kind == "choice" and ("+" in a or "+" in b):
        # 一种玻璃几片钢化不一样（「全钢+半钢」）对整单写的「全钢」：一边是另一边的一部分不算冲突（2026-12-07；
        # 原先两边都被认成「全钢」，同样不算冲突）
        pa, pb = set(option_parts(spec, a)), set(option_parts(spec, b))
        if pa and pb and (len(pa) > 1 or len(pb) > 1) and (pa <= pb or pb <= pa):
            return False
    a, b = norm_text(a), norm_text(b)       # 选项名是原样（「国产SGP」），比之前两边都归一
    if a == b:
        return False
    if (loose or spec.kind != "choice") and a and b and (a in b or b in a):
        return False                        # 文字项一边包含另一边不算冲突（见文件头）
    if spec.key in _SAME_COMPANY_KEYS and a and b and _same_company(a, b):
        return False
    return True


def _overlap(a: Evidence, b: Evidence) -> bool:
    return not a.scope or not b.scope or a.scope == b.scope


#: 合起来的项（`ItemSpec.merge`）一句值里几个写法之间的分隔（不拿空格分：「现场 库房」这种带空格的地名是一个）
_MERGE_SPLIT = re.compile(r"[、，,；;／/\r\n]+")


def merge_parts(values) -> list[str]:
    """几句值拆成一个个写法，按归一去重、照先后排（「AZ、GC」「GC」「KF」→ AZ、GC、KF）。`merge` 的项摆值、
    `evidence.collect` 拼几张提料单的发运地都用它，一份拆法。"""
    out: list[str] = []
    seen: set = set()
    for value in values or ():
        for part in _MERGE_SPLIT.split(str(value or "")):
            part = part.strip()
            key = norm_text(part)
            if part and key and key not in seen:
                seen.add(key)
                out.append(part)
    return out


def _conflicts(spec: ItemSpec, evs: list[Evidence], norms: dict[int, str]) -> bool:
    if spec.kind == "file" or spec.merge:
        # 附件类只看有没有：「合同价表 2 档」与「料单 3 行」是两份来源，不是两种说法；
        # 合起来的项（`merge`）几份资料各写一部分，也不是两种说法
        return False
    evs = [e for e in evs if not e.blank]
    for i, a in enumerate(evs):
        for b in evs[i + 1:]:
            if spec.multi and not _overlap(a, b):
                continue
            if a.aspect != b.aspect:
                continue
            if spec.key == _INVOICE_KEY:
                # 开票信息拿原文比（归一过的值去掉了冒号，「纳税人识别号」贴着前面的字认不出标签）
                same = _same_invoice(str(a.value or ""), str(b.value or ""))
                if same is not None:
                    if not same:
                        return True
                    continue
            if _disagree(spec, norms[id(a)], norms[id(b)], loose=bool(a.partial or b.partial)):
                return True
    return False


def _display(spec: ItemSpec, evs: list[Evidence], synonyms: dict | None = None,
             negations: dict | None = None) -> str:
    """把几条证据的值收成一句：同一个意思只写一次（按归一值去重，留第一次的原文写法）；
    multi 项按配置分组的把行数加起来写「全钢（3 行）」，整单口径的不写行数。合起来的项（`merge`）拆成一个个写法照先后
    用「、」接起来（`merge_parts`）。"""
    if spec.merge:
        return "、".join(merge_parts(ev.value for ev in evs))
    order: list[str] = []
    shown: dict[str, str] = {}
    lines: dict[str, int] = {}
    whole: set[str] = set()
    for ev in evs:
        text = str(ev.value or "").strip()
        if not text:
            continue
        norm = evidence_norm(spec, ev, synonyms or {}, negations)
        if spec.kind == "choice" and (norm in spec.options or len(option_parts(spec, norm)) > 1):
            text = norm                     # 单选题写问卷上的选项名（几片不一样的写「全钢+半钢」），原文碎词进出处与原文片段
        detail = str(ev.detail or "").strip()
        if detail:
            text = f"{text}：{detail}"      # 「其他：手工打标」（2026-10-21）；归一、比冲突只看选项
        key = f"{ev.aspect}|{norm}|{detail}"
        if key not in shown:
            order.append(key)
            shown[key] = text
            lines[key] = 0
        if spec.multi and ev.scope and ev.lines:
            lines[key] += int(ev.lines)
        else:
            whole.add(key)
    if spec.kind != "choice":
        # 文字项一边包含另一边算同一个意思（见文件头），只留长的那个
        norms = {k: k.split("|")[1] for k in order}
        order = [k for k in order if not any(
            o != k and o.split("|")[0] == k.split("|")[0] and norms[k] and norms[k] in norms[o]
            and len(norms[o]) > len(norms[k]) for o in order)]
        if spec.key in _SAME_COMPANY_KEYS:
            # 同一家公司的几种写法只摆最长的那个（全称）
            order = [k for k in order if not any(
                o != k and o.split("|")[0] == k.split("|")[0] and len(norms[o]) > len(norms[k])
                and _same_company(norms[k], norms[o]) for o in order)]
        if spec.key == _INVOICE_KEY:
            # 同一家的开票信息（税号 / 账号对得上）几种写法只摆最全的那句（2026-12-03）
            order = [k for k in order if not any(
                o != k and o.split("|")[0] == k.split("|")[0] and len(shown[o]) > len(shown[k])
                and _same_invoice(shown[k], shown[o]) for o in order)]
    out = []
    for key in order:
        n = lines[key]
        out.append(f"{shown[key]}（{n} 行）" if n and key not in whole else shown[key])
    return "；".join(out)


def _condition(spec: ItemSpec, done: dict[str, ItemResult]) -> tuple[str, str]:
    """出现条件。返回 (状态, 说明)：状态为空 = 要问；NOT_NEEDED / PENDING = 不问 / 待定。"""
    for ctrl, wanted in (spec.when or {}).items():
        dep = done.get(ctrl)
        if dep is None:
            continue                        # 配置里没有这一项：当恒问
        label = dep.spec.label
        if dep.status == NOT_NEEDED:
            return NOT_NEEDED, f"「{label}」这一单不用问，这一项跟着不用问"
        if dep.status == MISSING and not dep.spec.required:
            # 控制项是可不填的、文件里又一个字没提（2026-10-14 用户：加工选项「默认是不会提醒没收到的」）：
            # 没提飞边就不问飞边图纸。待定会挂在「待定 N」里，等一个没人会答的问题
            return NOT_NEEDED, f"「{label}」没提到，这一项跟着不问"
        if dep.status in (MISSING, PENDING) or not dep.values:
            return PENDING, f"先要知道「{label}」"
        # 下面三种都**不许判「不用问」**（2026-09-28 复核）：那会把要问的项悄悄藏掉，卡片还可能说「齐了」
        if dep.status == INFERRED:
            return PENDING, f"先要确认「{label}」"
        off = [v for v in dep.values if dep.spec.kind == "choice" and v not in dep.spec.options]
        if off:
            return PENDING, f"「{label}」写的是「{'、'.join(off)}」，对不上问卷选项，要先确认"
        hit = [v for v in dep.values if v in wanted]
        if not hit:
            if dep.status == PARTIAL:
                return PENDING, f"「{label}」还有几行没读出，要先知道"
            got = "、".join(dep.values)
            return NOT_NEEDED, f"「{label}」是{got}，不用问"
    return "", ""


def resolve(specs: list[ItemSpec], evidences: list[Evidence], answers: dict,
            synonyms: dict | None = None, negations: dict | None = None) -> list[ItemResult]:
    """按题号逐项判定。`answers` = `answers.load()` 的结果（{键: {"mode", "value", ...}}）。
    `negations`：带否定的值归到哪个选项（inbox.yaml 的 `negations`）。

    带 `only_with_docs` 的项，这一单的文件夹里一份那几种单据都没有（`DOC_KINDS_KEY` 那串记号里没有）：**不进返回的结论**
    （与清单上没有这一项逐字一样，见文件头）；它在 `done` 里记成「不用问」，依赖它的项照「跟着不用问」走。"""
    synonyms = synonyms or {}
    by_key: dict[str, list[Evidence]] = {}
    for ev in evidences:
        by_key.setdefault(ev.key, []).append(ev)
    kinds = {str(ev.value) for ev in by_key.get(DOC_KINDS_KEY, ())}
    done: dict[str, ItemResult] = {}
    out: list[ItemResult] = []
    for spec in specs:
        if not asked_for(spec, kinds):
            done[spec.key] = ItemResult(spec, NOT_NEEDED, "", [], "这一单没有要这一项的单据", ())
            continue
        res = _resolve_one(spec, by_key.get(spec.key, []), answers.get(spec.key) or {},
                           synonyms, done, negations or {})
        done[spec.key] = res
        out.append(res)
    return out


_LINES_RE = re.compile(r"（\d+ 行）")


def _same_shown(a: str, b: str) -> bool:
    """确认时看到的值与现在的值是不是同一个意思：行数不算（同一种配置又来了一行，「否（2 行）」变成
    「否（3 行）」，值没变，确认不该失效）。"""
    return _LINES_RE.sub("", str(a or "")).strip() == _LINES_RE.sub("", str(b or "")).strip()


def _said(spec: ItemSpec, evs: list[Evidence], norms: dict[int, str]) -> tuple:
    """几份资料各写的什么（`ItemResult.said`）：按归一值并成一种一条，照先后排。人工那一条、占位的不在这里（调用方先挑掉）。"""
    order: list[str] = []
    text: dict[str, str] = {}
    srcs: dict[str, list] = {}
    quote: dict[str, str] = {}
    for e in evs:
        n = norms.get(id(e)) or ""
        raw = str(e.value or "").strip()
        if not n or not raw:
            continue
        if n not in text:
            order.append(n)
            choice = spec.kind == "choice" and (n in spec.options or len(option_parts(spec, n)) > 1)
            text[n] = n if choice else raw
            srcs[n] = []
            quote[n] = ""
        src = f"按{e.rule}" if (e.kind == INFERRED and e.rule) else str(e.source or "")
        if src and src not in srcs[n]:
            srcs[n].append(src)
        if not quote[n] and str(e.quote or "").strip():
            quote[n] = str(e.quote).strip()
    return tuple((n, text[n], "；".join(srcs[n]), quote[n]) for n in order)


def _resolve_one(spec: ItemSpec, evs: list[Evidence], answer: dict, synonyms: dict,
                 done: dict[str, ItemResult], negations: dict | None = None) -> ItemResult:
    gate, why = _condition(spec, done)
    mode = str(answer.get("mode") or "")
    answered = str(answer.get("value") or "").strip()

    evs = list(evs)
    if mode == "fill" and answered:
        detail = str(answer.get("detail") or "").strip()
        evs.append(Evidence(key=spec.key, value=answered, kind=MANUAL, source=_answer_source(answer),
                            detail=detail if spec.kind == "choice" else "",
                            norm=answered if (detail and spec.kind == "choice" and answered in spec.options) else ""))

    strong = [e for e in evs if e.kind in (RECEIVED, MANUAL)]
    rules = [e for e in evs if e.kind == INFERRED and not e.fallback]
    fallback = [e for e in evs if e.kind == INFERRED and e.fallback]
    used = strong + rules if (strong or rules) else fallback
    norms = {id(e): evidence_norm(spec, e, synonyms, negations) for e in used}
    # 取值按拆开的选项记（「全钢+半钢」→ 全钢、半钢）：给别的项判条件用，判条件只认问卷上的选项（2026-12-07）
    values = tuple(dict.fromkeys(p for v in (norms[id(e)] for e in used if not e.partial) if v
                                 for p in option_parts(spec, v)))
    if spec.merge:
        # 合起来的项按一个个写法记（「az、gc」→ az、gc）
        values = tuple(norm_text(p) for p in merge_parts(norms[id(e)] for e in used if not e.partial))
    heard = tuple(dict.fromkeys(norms[id(e)] for e in used if e.kind != MANUAL and not e.blank and norms[id(e)]))
    said = _said(spec, [e for e in used if e.kind != MANUAL and not e.blank], norms)

    def show(evs_: list[Evidence]) -> str:
        return _display(spec, evs_, synonyms, negations)

    def result(*args) -> ItemResult:
        out = ItemResult(*args)
        out.heard = heard
        out.said = said
        return out

    if gate:
        # 不问的项也把手上的证据留着给人看，但不算缺、不算冲突
        return result(spec, gate, show(used), used, why, values)
    if not used:
        return ItemResult(spec, MISSING, "", [], "", ())
    manual = [e for e in used if e.kind == MANUAL]
    if len(used) > 1 and _conflicts(spec, used, norms):
        # 人看着文件上的几种说法定下的（那一格记着 `seen`）：那几种不再和他比冲突，他的答案作数——图纸上画着附框、
        # 实际不粘，人选「否」原先照旧是有冲突、下拉上什么都不摆，看着像没选上（2026-12-07）。他填了之后才出来的
        # 新说法（`seen` 里没有的）照旧和他比，对不上还是有冲突（「人工填的最可信但不盖原文」管的是这一种）
        seen = {str(v) for v in (answer.get("seen") or ()) if str(v)} if manual else set()
        fresh = [e for e in used if e.kind == MANUAL or norms[id(e)] not in seen]
        if seen and not (len(fresh) > 1 and _conflicts(spec, fresh, norms)):
            mine = tuple(dict.fromkeys(p for e in manual if norms[id(e)] for p in option_parts(spec, norms[id(e)])))
            return result(spec, MANUAL, show(manual), used, "", mine)
        return result(spec, CONFLICT, show(used), used, "", values)
    if manual:
        return result(spec, MANUAL, show(manual), used, "", values)
    if strong:
        whole = [e for e in strong if not e.partial]
        loose: list[Evidence] = []
        notes: list[str] = []
        covered: set[int] = set()
        for e in strong:
            if not e.partial:
                continue
            if e.needs:
                # 缺的是这一项的哪几个侧面（写了双银 Low-E，膜系号、膜面各算各的）
                remaining = [lbl for aspect, lbl in e.needs if not any(w.aspect == aspect for w in whole)]
                if remaining:
                    loose.append(e)
                    notes.append("、".join(remaining) + "没写")
                else:
                    covered.add(id(e))
            elif _covered(e, whole):
                covered.add(id(e))
            else:
                loose.append(e)
                notes.append(e.partial)
        if loose:
            shown = show([e for e in used if not (e.partial and id(e) in covered and not e.needs)])
            return result(spec, PARTIAL, shown, used, "；".join(dict.fromkeys(notes)), values)
        # 半截的都被盖住了：只写完整的，外加「缺的侧面都补上了」的那几条（它们带着自己那一格的值）
        shown = show([e for e in used if not e.partial or e.needs])
        return result(spec, RECEIVED, shown, used, "", values)
    shown = show(used)
    if mode == "confirm" and _same_shown(str(answer.get("value") or ""), shown):
        return result(spec, CONFIRMED, shown, used, _answer_source(answer), values)
    return result(spec, INFERRED, shown, used, "", values)


def _covered(partial: Evidence, whole: list[Evidence]) -> bool:
    """只收到一半的这一条，是不是已经被完整的盖住了：整单口径的原文专门说过**这一侧面**（「国产1.52SGP」
    盖住配置里只写的「SGP」），或同一组配置里有完整的同一侧面。**别的玻璃组里的完整值盖不住它**——
    中空那几行写了全钢，不等于夹层那一行也写了。**按行报的（`ROWS_ASPECT`）谁都盖不住**：那是某一份单据里某几行
    的空格，另一份文件上读出的几行尺寸填不了它们（2026-10-19）。"""
    if partial.aspect == ROWS_ASPECT:
        return False
    for w in whole:
        if not w.scope and (not w.aspect or not partial.aspect or w.aspect == partial.aspect):
            return True
        if w.aspect == partial.aspect and (not partial.scope or w.scope == partial.scope):
            return True
    return False


def _answer_source(answer: dict) -> str:
    who = str(answer.get("by") or "").split("@")[0]
    at = str(answer.get("at") or "")[:16]
    tail = " ".join(x for x in (who, at) if x)
    return f"人工（{tail}）" if tail else "人工"


# ---------------------------------------------------------------- 统计

@dataclass
class Tally:
    missing: int = 0            # 必答里没收到 / 没收齐（套过收件规则之后的「有效必答」）
    conflict: int = 0
    inferred: int = 0           # 可推断、还没确认
    settled: int = 0            # 收到 / 人工 / 已确认
    not_needed: int = 0         # 不用问
    pending: int = 0            # 待定（先要知道 / 确认另一项）——**不叫「不用问」**：它们多半是要问的
    optional_missing: int = 0   # 非必答没收到
    excused_rule: int = 0       # 原本算缺、按收件规则不算缺（2026-10-04）
    excused_manual: int = 0     # 原本算缺、这一单人工判了不算缺
    important_missing: int = 0  # 算缺的里面「重要」的那几项（2026-10-14：有就把卡片状态片标红）
    to_confirm: int = 0         # 可推断里有效必答的那几项：卡片上「待确认 N 项」只数它们（可不填的读到了照摆、不催）


def tally(results: list[ItemResult]) -> Tally:
    t = Tally()
    for r in results:
        if r.status in SETTLED:
            t.settled += 1
        elif r.status == CONFLICT:
            t.conflict += 1
        elif r.status == INFERRED:
            t.inferred += 1
            if r.effective_required:
                t.to_confirm += 1
        elif r.status == NOT_NEEDED:
            t.not_needed += 1
        elif r.status == PENDING:
            t.pending += 1
        elif r.counts_as_missing:
            t.missing += 1
            if r.spec.important:
                t.important_missing += 1
        elif r.excused_kind == "rule":
            t.excused_rule += 1
        elif r.excused_kind == "manual":
            t.excused_manual += 1
        else:
            t.optional_missing += 1
    return t
