"""收件检查项：厂里自己往 AI收件箱里加的检查项、停用随程序发的那几项（2026-10-14）。

由来
----
用户先问「让 ai 收件箱不查所有打胶内容，流程是什么」——收件规则只管「没收到算不算缺」，那几项照样核、照样读、
照样会报冲突；规则里也加不了新的检查项（只能改每台电脑数据盘上的 inbox.yaml，别的电脑不跟着变）。
随后用户拍板：**「起码要能自由的加新的检查项，而且最后不能说只用于玻璃行业。」**
所以这里做两件事：

- **新加一项**：名字、类型（填空 / 单选 / 附件）、选项、必答、什么时候问、怎么认（交给读文件的模型的一句话）
  都由人写，程序不预设任何行业的词。AI 读文件时照清单找它（`ai_read._prompt`），人工能填、能确认、能写收件规则。
- **停用随程序发的一项**：那份清单是玻璃厂的问卷（31 项），别的行业整份停掉、换成自己的；玻璃厂也能停掉不想查的
  （「打胶」那两项：封胶、胶深）。停用 = 这一项不在清单上了——不读、不判、不报冲突，和「不算缺」不是一回事。
  停用一项**连带**停掉「什么时候问」里用到它的那几项（问不问要看它，它不在了就判不了），`Layer.followed` 记着。

存在哪
------
规则中心（`bll/rules/store`）里「适用：收件核对」的一行，同收件规则：**公司共享、要审核**——任何人都能交，
有「审核确认」的人在检查项窗里存了当场生效（同格式页「转换规则」小窗那条口径），每一版、谁交的、谁确认的留在历史里。
**零 DDL**。正文第一行以「收件规则」开头（`HEADER`），所以那几道「收件那一类永不进提示词」的闸（`model.is_inbox_rule`、
装配、AI 体检）原样认得它；`bll/inbox/policy` 解析收件规则之前先用 `is_item_body` 把它分出来。
**不受收件规则开关管**（`policy.switch_on` 管的是「不算缺」那一类，2026-10-04 为了等审核人升级才设的）。

两种正文（固定句式，人读得懂、程序解析得出；检查项窗按它写，「AI 规矩」页签里也能手改）：

    收件规则·检查项（只给 AI收件箱用：读文件时照这一项找，不发给对话里的 AI）
    名字：付款方式
    类型：单选
    选项：现金、转账、承兑
    必答：是
    什么时候问：无
    怎么认：合同末尾写的付款方式
    理由：财务要按付款方式开票

    收件规则·检查项（只给 AI收件箱用：读文件时照这一项找，不发给对话里的 AI）
    停用：封胶（sealant）
    理由：本厂不问打胶

第三种（2026-10-14）：**给一项定级别**——重要 / 必答 / 可不填。用户原话：「用户可以选择哪些需要查的项比较重要，于是缺少的
时候需要在资源界面的标签上就标红」+「飞边、充气、以及各种加工选项很多时候都不是必查项目，这些默认是不会提醒没收到的」。
随程序发的与本厂加的都能定；重要 = 必答 + 没收到时卡片状态片标红；可不填 = 没收到不算缺、读到了才写进来、不催。
可不填只许给放得宽的项（判不得的客户名称、产品明细、尺寸、加工……与决定着好几项问不问的，同「不算缺」那一道
`policy.can_relax`）。同一项一条（slug `inbox-level-<键>`），再定一次 = 交一版改法；「恢复」= 撤掉这一条、回到缺省。

    收件规则·检查项（只给 AI收件箱用：读文件时照这一项找，不发给对话里的 AI）
    调整：充气（gas）
    级别：必答
    理由：本厂中空一律问充不充氩

0.20.0 及以前的客户端不认「调整」「级别」两格，读到这种行会在收件箱「说明」里说一句「没用上」，升级就好。

键
--
新加的一项叫 `c<规则编号>`（规则中心里这一条的身份编号）：改名、改选项都不变——人工答案、AI 读后记录、收件规则都按它认。
「什么时候问」只认单选题（同收件规则的条件），写法同收件规则：「加工是中空、夹层中空」，几条用「；」隔开、都成立才问。

怎么生效
--------
`policy.load` 每读一次规则就重建一份 `Layer` 并记在这个进程里（`remember`）；`config.inbox_settings()` 把它盖在
模板 + 数据盘那份清单上（`apply`）——收件箱、补答窗、不算缺小窗、「AI 规矩」页签看到的是同一份清单。
换了检查项（名字、类型、选项、怎么认）之后，近 `ai.auto_read_days` 天的文件会照新清单再交给 AI 读一遍
（`ai_read` 按 `signature` 认读后记录是不是照旧清单读的）；更老的文件沿用旧记录里随程序发的那几项，新加的项要人点
「让 AI 读一遍」。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import threading
from dataclasses import dataclass, field, replace

from bll.inbox import checklist
from bll.inbox.checklist import ItemSpec, norm_text
from bll.knowledge.model import (INBOX_FEATURE, INBOX_MARK, INBOX_SENTINEL, RULE_KIND, Page, first_line,
                                 is_inbox_rule)

#: 正文第一行开头（以「收件规则」开头：认收件规则那几道闸原样认得它）
ITEM_HEAD = f"{INBOX_MARK}·检查项"
HEADER = f"{ITEM_HEAD}（只给 AI收件箱用：读文件时照这一项找，不发给对话里的 AI）"

F_NAME, F_KIND, F_OPTIONS, F_REQUIRED, F_WHEN, F_HINT, F_STOP, F_REASON = (
    "名字", "类型", "选项", "必答", "什么时候问", "怎么认", "停用", "理由")
#: 2026-10-14 级别：「调整：充气（gas）」+「级别：重要 / 必答 / 可不填」
F_ADJUST, F_LEVEL = "调整", "级别"
FIELDS = (F_NAME, F_KIND, F_OPTIONS, F_REQUIRED, F_WHEN, F_HINT, F_STOP, F_ADJUST, F_LEVEL, F_REASON)

#: 一项的三种级别（2026-10-14 用户：「用户可以选择哪些需要查的项比较重要，于是缺少的时候需要在资源界面的标签上就标红」
#: +「飞边、充气、以及各种加工选项很多时候都不是必查项目，这些默认是不会提醒没收到的」）：
#: 重要 = 必答，没收到时卡片状态片标红；必答 = 没收到算缺；可不填 = 没收到不算缺，读到了才写进收件箱、不催
LEVEL_IMPORTANT, LEVEL_REQUIRED, LEVEL_OPTIONAL = "重要", "必答", "可不填"
LEVELS = (LEVEL_IMPORTANT, LEVEL_REQUIRED, LEVEL_OPTIONAL)

KIND_ZH = {"text": "填空", "choice": "单选", "file": "附件"}
_KIND_WORDS = {**{v: k for k, v in KIND_ZH.items()}, **{k: k for k in KIND_ZH}}
_YES = ("是", "必答", "要", "true", "yes")
_NO = ("否", "不必答", "可不填", "不要", "false", "no")

#: 新加的一项的键：c + 规则中心里这一条的身份编号
KEY_PREFIX = "c"
_KEY_RE = re.compile(rf"^{KEY_PREFIX}(\d+)$")
MAX_NAME = 20
MAX_HINT = 80
MAX_OPTIONS = 12
NO_CONDITION = "无"
_NONE_WORDS = ("无", "不限", "恒问", "都问")
_OPT_SPLIT = re.compile(r"[、,，/／\n]+")
_FIELD_LINE = re.compile(r"^\s*([^：:\n]{1,12}?)\s*[：:]\s*(.*)$")
_KEYED = re.compile(r"^(.*?)\s*[（(]\s*([A-Za-z_][A-Za-z0-9_]*)\s*[）)]\s*$")
#: 名字、选项、怎么认里不许有的字：交给模型的清单一行按「｜」分格
_BAD_CHARS = ("｜", "|")


def _squash(text) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def is_item_body(body) -> bool:
    """这一页的正文是不是检查项（第一个非空行以 `ITEM_HEAD` 开头）。"""
    return first_line(body).startswith(ITEM_HEAD)


def is_item_page(page) -> bool:
    """库里的这一行是检查项：收件那一类（`is_inbox_rule`）并且正文是检查项的句式。"""
    return is_inbox_rule(page) and is_item_body(getattr(page, "body", ""))


def item_key(page_id) -> str:
    return f"{KEY_PREFIX}{int(page_id)}" if page_id is not None else ""


# ---------------------------------------------------------------- 数据

@dataclass(frozen=True)
class CustomItem:
    """新加的一项。`conds` = ((控制项的键, (选项, …)), …)，都成立才问（同收件规则的条件）。"""

    label: str
    kind: str = "text"
    options: tuple = ()
    required: bool = True
    conds: tuple = ()
    hint: str = ""
    reason: str = ""
    page_id: int | None = None
    status: str = ""
    title: str = ""
    by: str = ""
    at: str = ""

    @property
    def key(self) -> str:
        return item_key(self.page_id)


@dataclass(frozen=True)
class StopItem:
    """停用随程序发的一项。"""

    key: str
    label: str = ""
    reason: str = ""
    page_id: int | None = None
    status: str = ""
    title: str = ""
    by: str = ""
    at: str = ""


@dataclass(frozen=True)
class LevelItem:
    """给一项定级别（2026-10-14）：随程序发的、本厂加的都能定。存成规则中心里一行，同停用。"""

    key: str
    level: str
    label: str = ""
    reason: str = ""
    page_id: int | None = None
    status: str = ""
    title: str = ""
    by: str = ""
    at: str = ""


@dataclass
class Layer:
    """这家公司在收件清单上改的那一层（`policy.load` 读出来、`apply` 盖上去）。"""

    items: list = field(default_factory=list)        # 已确认、用得上的 CustomItem
    stops: list = field(default_factory=list)        # 已确认的 StopItem
    pending_items: list = field(default_factory=list)
    pending_stops: list = field(default_factory=list)
    notes: list = field(default_factory=list)        # 进收件箱「说明」组的话（哪一条没用上、为什么）
    #: apply 之后才知道的：被连带停掉的项 {键: 带走它的那一项的名字}
    followed: dict = field(default_factory=dict)
    levels: list = field(default_factory=list)       # 已确认的 LevelItem（2026-10-14）
    pending_levels: list = field(default_factory=list)

    def copy(self) -> "Layer":
        return Layer(items=list(self.items), stops=list(self.stops), pending_items=list(self.pending_items),
                     pending_stops=list(self.pending_stops), notes=list(self.notes), followed=dict(self.followed),
                     levels=list(self.levels), pending_levels=list(self.pending_levels))

    @property
    def empty(self) -> bool:
        return not self.items and not self.stops and not self.levels


# ---------------------------------------------------------------- 这个进程记着的那一份

_LOCK = threading.Lock()
_CURRENT: dict = {"layer": None}


def remember(layer: Layer | None) -> None:
    """`policy.load` 读成一份就记下（界面线程与后台线程都调，加锁）。"""
    with _LOCK:
        _CURRENT["layer"] = layer.copy() if layer is not None else None


def current() -> Layer | None:
    with _LOCK:
        got = _CURRENT["layer"]
        return got.copy() if got is not None else None


def reset() -> None:
    """丢掉记着的那一份（测试、换了公司库）。"""
    remember(None)


# ---------------------------------------------------------------- 认清单

def _template_specs() -> dict:
    """随程序发的那份清单（停用只认它里面的项）。读不出返回 {}。"""
    try:
        from bll.config import load_template_yaml

        raw = load_template_yaml("inbox")
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), dict):
        return {}
    return {s.key: s for s in checklist.load_specs(raw)}


def base_settings(settings: dict | None = None) -> dict:
    """没盖这一层之前的清单（模板 + 数据盘那份）。给了盖过的那份就取回它记着的底。"""
    if isinstance(settings, dict):
        got = settings.get("_base")
        return got if isinstance(got, dict) else settings
    from bll.inbox.config import inbox_settings

    return inbox_settings(company=False)


@dataclass
class _Lex:
    builtins: dict                       # 随程序发的 + 数据盘那份清单里的项（停用之前）：键 → ItemSpec
    tmpl: dict                           # 随包模板里的项（停用只认它；读不出 = builtins）
    customs: dict                        # 已确认的新加项（初读那一遍：只有名字、类型、选项）：键 → ItemSpec
    stopped: set                         # 已确认停用的键
    settings: dict

    def active(self) -> dict:
        out = {k: s for k, s in self.builtins.items() if k not in self.stopped}
        out.update(self.customs)
        return out


def _policy_lex(lex: _Lex):
    """借收件规则那一套解析条件（`policy._parse_conds`）：名字表 = 模板项 + 新加的项，选项照这一份清单。"""
    from bll.inbox import policy

    specs = lex.active()
    tmpl = dict(lex.tmpl)
    tmpl.update(lex.customs)
    synonyms = (lex.settings or {}).get("synonyms") or {}
    return policy._Lexicon(specs=specs, tmpl=tmpl, synonyms=synonyms if isinstance(synonyms, dict) else {},  # noqa: SLF001
                           settings=lex.settings)


def _make_lex(base: dict, layer: Layer | None) -> _Lex:
    builtins = {s.key: s for s in checklist.load_specs(base) if not _KEY_RE.match(s.key)}
    tmpl = _template_specs() or dict(builtins)
    customs: dict = {}
    stopped: set = set()
    if layer is not None:
        stopped = {s.key for s in layer.stops}
        for it in layer.items:
            customs[it.key] = _spec_of(it, 0)
    return _Lex(builtins=builtins, tmpl=tmpl, customs=customs, stopped=stopped, settings=base)


def lexicon(settings: dict | None = None, layer: Layer | None = None) -> _Lex:
    """检查项窗、「AI 规矩」页签解析检查项用的那一份（清单底 + 这个进程记着的那一层）。"""
    return _make_lex(base_settings(settings), layer if layer is not None else current())


def _spec_of(it: CustomItem, qno: int) -> ItemSpec:
    return ItemSpec(key=it.key, no=qno, label=it.label, kind=it.kind, options=tuple(it.options),
                    required=bool(it.required), when={c: list(o) for c, o in it.conds},
                    hint=it.hint, custom=True)


# ---------------------------------------------------------------- 解析

def _lines(body: str) -> list:
    return str(body or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _resolve_builtin(text: str, lex: _Lex) -> tuple[str, str]:
    """「封胶」或「封胶（sealant）」→ (键, 问题)。只认随程序发的那份清单与数据盘那份里的项（新加的项删掉就好，不停用）。"""
    t = str(text or "").strip()
    if not t:
        return "", "「停用」后面没写是哪一项"
    m = _KEYED.match(t)
    pool = dict(lex.tmpl)
    pool.update(lex.builtins)
    if m:
        key = m.group(2)
        if key in pool:
            return key, ""
        if _KEY_RE.match(key):
            return "", f"「{t}」是这家厂自己加的项，不用停用，删掉就行"
        return "", f"清单里没有「{t}」这一项"
    want = norm_text(t)
    for spec in pool.values():
        if norm_text(spec.label) == want:
            return spec.key, ""
    for spec in lex.customs.values():
        if norm_text(spec.label) == want:
            return "", f"「{t}」是这家厂自己加的项，不用停用，删掉就行"
    return "", f"清单里没有「{t}」这一项"


def _resolve_any(text: str, lex: _Lex) -> tuple[str, str, str]:
    """「充气」「充气（gas）」「付款方式（c12）」→ (键, 名字, 问题)：随程序发的、数据盘那份里的、本厂加的（已确认的）都认。"""
    t = str(text or "").strip()
    if not t:
        return "", "", f"「{F_ADJUST}」后面没写是哪一项"
    pool = dict(lex.tmpl)
    pool.update(lex.builtins)
    pool.update(lex.customs)
    m = _KEYED.match(t)
    if m:
        spec = pool.get(m.group(2))
        if spec is not None:
            return spec.key, spec.label, ""
        return "", "", f"清单里没有「{t}」这一项"
    want = norm_text(t)
    for spec in pool.values():
        if norm_text(spec.label) == want:
            return spec.key, spec.label, ""
    return "", "", f"清单里没有「{t}」这一项"


def _parse_level(got: dict, reason: str, lex: _Lex) -> tuple:
    """「调整：X」+「级别：…」那一种（2026-10-14）。可不填只许给放得宽的项：判不得的（客户名称、产品明细、尺寸、加工……）
    与决定着好几项问不问的，同收件规则「不算缺」那一道（`policy.can_relax`，判据只此一处）。"""
    problems: list = []
    extra = [name for name in got if name not in (F_ADJUST, F_LEVEL)]
    if extra:
        problems.append(f"写了「{F_ADJUST}」就只能再写「{F_LEVEL}」「{F_REASON}」（多了 {'、'.join(extra)}）")
    n, text = got[F_ADJUST]
    key, label, bad = _resolve_any(text, lex)
    if bad:
        problems.append(f"第 {n} 行{bad}")
    if F_LEVEL not in got:
        problems.append(f"少了「{F_LEVEL}」那一行")
        return None, problems
    ln, level_text = got[F_LEVEL]
    level = _squash(level_text)
    if level not in LEVELS:
        problems.append(f"第 {ln} 行「{F_LEVEL}」写的是「{level_text}」，只认 {' / '.join(LEVELS)}")
    if problems:
        return None, problems
    if level == LEVEL_OPTIONAL:
        from bll.inbox import policy

        ok, why = policy.can_relax(key, list(lex.active().values()), lex.settings)
        if not ok:
            return None, [f"第 {ln} 行：{why}，不许改成{LEVEL_OPTIONAL}"]
    return LevelItem(key=key, level=level, label=label, reason=reason), []


def level_of(raw) -> str:
    """一项（清单里那一格的字典，或 `ItemSpec`）现在是什么级别。"""
    if isinstance(raw, dict):
        important, required = raw.get("important") is True, bool(raw.get("required", True))
    else:
        important, required = bool(getattr(raw, "important", False)), bool(getattr(raw, "required", True))
    if important:
        return LEVEL_IMPORTANT
    return LEVEL_REQUIRED if required else LEVEL_OPTIONAL


def _parse_options(text: str, n: int, problems: list) -> tuple:
    out: list = []
    seen: set = set()
    for piece in _OPT_SPLIT.split(str(text or "")):
        piece = piece.strip().strip("。；;")
        if not piece:
            continue
        if any(c in piece for c in _BAD_CHARS):
            problems.append(f"第 {n} 行「{F_OPTIONS}」里有「｜」")
            return ()
        if len(piece) > MAX_NAME:
            problems.append(f"第 {n} 行「{F_OPTIONS}」里的「{piece}」超过 {MAX_NAME} 个字")
            return ()
        k = norm_text(piece)
        if k and k not in seen:
            seen.add(k)
            out.append(piece)
    if len(out) > MAX_OPTIONS:
        problems.append(f"第 {n} 行「{F_OPTIONS}」超过 {MAX_OPTIONS} 个")
        return ()
    return tuple(out)


def _parse_fields(body: str) -> tuple[dict, list, list]:
    """逐行认「名字：值」。返回 ({格: (行号, 值)}, [理由那几行], [问题])。"""
    lines = _lines(body)
    start = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if start is None:
        return {}, [], ["正文是空的"]
    if not lines[start].strip().startswith(ITEM_HEAD):
        return {}, [], [f"第 {start + 1} 行不是以「{ITEM_HEAD}」开头"]
    got: dict = {}
    reason: list = []
    problems: list = []
    in_reason = False
    for i in range(start + 1, len(lines)):
        n, line = i + 1, lines[i]
        m = _FIELD_LINE.match(line)
        name = _squash(m.group(1)) if m else None
        value = m.group(2).strip() if m else ""
        if in_reason:
            if name in FIELDS:
                problems.append(f"第 {n} 行「{name}」写在了「{F_REASON}」后面（理由后面的行都算理由）")
            else:
                reason.append(line.rstrip())
            continue
        if not line.strip():
            continue
        if name is None:
            problems.append(f"第 {n} 行不是「名字：值」的写法")
            continue
        if name not in FIELDS:
            problems.append(f"第 {n} 行的「{name}」不是检查项里的一格（只认 {' / '.join(FIELDS)}）")
            continue
        if name == F_REASON:
            in_reason = True
            reason.append(value)
            continue
        if name in got:
            problems.append(f"第 {n} 行又写了一次「{name}」（第 {got[name][0]} 行写过）")
            continue
        got[name] = (n, value)
    return got, reason, problems


def parse_body(body: str, lex: _Lex | None = None, *, own_key: str = "", with_conds: bool = True) -> tuple:
    """正文 → (CustomItem / StopItem / None, [问题])。问题点名到第几行；有问题就不回结果。

    `own_key`：这一条自己的键（改一条已有的项时，重名、条件里用到自己都按它认）；
    `with_conds=False`：只认名字、类型、选项（`build_layer` 初读那一遍：条件要等所有新加项的名字都认得了再解析）。"""
    lex = lex if lex is not None else lexicon()
    got, reason_lines, problems = _parse_fields(body)
    if problems and not got:
        return None, problems
    reason = "\n".join(reason_lines).strip()
    if F_STOP in got:
        extra = [name for name in got if name != F_STOP]
        if extra:
            problems.append(f"写了「{F_STOP}」就只能再写「{F_REASON}」（多了 {'、'.join(extra)}）")
        n, text = got[F_STOP]
        key, bad = _resolve_builtin(text, lex)
        if bad:
            problems.append(f"第 {n} 行{bad}")
        if problems:
            return None, problems
        label = (lex.tmpl.get(key) or lex.builtins.get(key)).label
        return StopItem(key=key, label=label, reason=reason), []
    if F_ADJUST in got:
        return _parse_level(got, reason, lex)
    if F_LEVEL in got:
        problems.append(f"第 {got[F_LEVEL][0]} 行：「{F_LEVEL}」只跟「{F_ADJUST}」一起写（新加的项用「{F_REQUIRED}」）")
    for must in (F_NAME, F_KIND):
        if must not in got:
            problems.append(f"少了「{must}」那一行")
    if problems:
        return None, problems
    n, name = got[F_NAME]
    name = str(name or "").strip()
    if not name:
        problems.append(f"第 {n} 行「{F_NAME}」是空的")
    elif len(name) > MAX_NAME:
        problems.append(f"第 {n} 行「{F_NAME}」超过 {MAX_NAME} 个字")
    elif any(c in name for c in _BAD_CHARS):
        problems.append(f"第 {n} 行「{F_NAME}」里有「｜」")
    else:
        want = norm_text(name)
        for spec in list(lex.active().values()):
            if spec.key != own_key and norm_text(spec.label) == want:
                problems.append(f"第 {n} 行「{F_NAME}」和清单里的「{spec.label}」重名")
                break
    n, kind_text = got[F_KIND]
    kind = _KIND_WORDS.get(_squash(kind_text).lower()) or _KIND_WORDS.get(_squash(kind_text))
    if not kind:
        problems.append(f"第 {n} 行「{F_KIND}」写的是「{kind_text}」，只认 {' / '.join(KIND_ZH.values())}")
    options: tuple = ()
    if F_OPTIONS in got:
        n, text = got[F_OPTIONS]
        if kind and kind != "choice" and _squash(text):
            problems.append(f"第 {n} 行：只有单选才写「{F_OPTIONS}」")
        else:
            options = _parse_options(text, n, problems)
    if kind == "choice" and len(options) < 2 and not any(F_OPTIONS in p for p in problems):
        problems.append(f"单选至少要写两个「{F_OPTIONS}」")
    required = True
    if F_REQUIRED in got:
        n, text = got[F_REQUIRED]
        word = _squash(text).lower()
        if word in _YES:
            required = True
        elif word in _NO:
            required = False
        else:
            problems.append(f"第 {n} 行「{F_REQUIRED}」写的是「{text}」，只认 是 / 否")
    hint = ""
    if F_HINT in got:
        n, text = got[F_HINT]
        hint = str(text or "").strip()
        if len(hint) > MAX_HINT:
            problems.append(f"第 {n} 行「{F_HINT}」超过 {MAX_HINT} 个字")
        elif any(c in hint for c in _BAD_CHARS):
            problems.append(f"第 {n} 行「{F_HINT}」里有「｜」")
    conds: tuple = ()
    if with_conds and F_WHEN in got:
        n, text = got[F_WHEN]
        if _squash(text) and _squash(text) not in _NONE_WORDS:
            from bll.inbox import policy

            sub: list = []
            conds = policy._parse_conds([(n, text)], own_key or "\0", _policy_lex(lex), sub)  # noqa: SLF001
            problems.extend(p.replace(f"「{policy.F_COND}」", f"「{F_WHEN}」") for p in sub)
            if own_key and any(c == own_key for c, _o in conds):
                problems.append(f"第 {n} 行「{F_WHEN}」用的是这一项自己")
    if problems:
        return None, problems
    return CustomItem(label=name, kind=kind, options=options, required=required, conds=conds, hint=hint,
                      reason=reason), []


# ---------------------------------------------------------------- 写正文 / 标题 / 页

def _cond_text(conds, lex: _Lex) -> str:
    pool = dict(lex.tmpl)
    pool.update(lex.builtins)
    pool.update(lex.customs)
    out = []
    for ctrl, opts in conds or ():
        spec = pool.get(ctrl)
        out.append(f"{spec.label if spec is not None else ctrl}是{'、'.join(opts)}")
    return "；".join(out)


def format_item_body(item: CustomItem, lex: _Lex | None = None) -> str:
    """新加一项的正文。`parse_body(format_item_body(x))` 往返稳定。"""
    lex = lex if lex is not None else lexicon()
    lines = [HEADER, f"{F_NAME}：{item.label}", f"{F_KIND}：{KIND_ZH.get(item.kind, item.kind)}"]
    if item.kind == "choice":
        lines.append(f"{F_OPTIONS}：{'、'.join(item.options)}")
    lines.append(f"{F_REQUIRED}：{'是' if item.required else '否'}")
    lines.append(f"{F_WHEN}：{_cond_text(item.conds, lex) or NO_CONDITION}")
    if str(item.hint or "").strip():
        lines.append(f"{F_HINT}：{item.hint.strip()}")
    lines.append(f"{F_REASON}：{str(item.reason or '').strip()}")
    return "\n".join(lines)


def format_stop_body(stop: StopItem, lex: _Lex | None = None) -> str:
    lex = lex if lex is not None else lexicon()
    spec = lex.tmpl.get(stop.key) or lex.builtins.get(stop.key)
    label = spec.label if spec is not None else (stop.label or stop.key)
    return "\n".join([HEADER, f"{F_STOP}：{label}（{stop.key}）", f"{F_REASON}：{str(stop.reason or '').strip()}"])


def format_level_body(item: LevelItem, lex: _Lex | None = None) -> str:
    """给一项定级别的正文。`parse_body(format_level_body(x))` 往返稳定。"""
    lex = lex if lex is not None else lexicon()
    pool = dict(lex.tmpl)
    pool.update(lex.builtins)
    pool.update(lex.customs)
    spec = pool.get(item.key)
    label = spec.label if spec is not None else (item.label or item.key)
    return "\n".join([HEADER, f"{F_ADJUST}：{label}（{item.key}）", f"{F_LEVEL}：{item.level}",
                      f"{F_REASON}：{str(item.reason or '').strip()}"])


def title_for(obj) -> str:
    if isinstance(obj, StopItem):
        return f"停用检查项：{obj.label or obj.key}"
    if isinstance(obj, LevelItem):
        return f"检查项级别：{obj.label or obj.key} {obj.level}"
    return f"检查项：{obj.label}"


def slug_for(obj) -> str:
    """库里这一条的 slug：新加的项都叫 inbox-item（身份靠编号），停用、级别按项的键各一条（同一项再交一次 = 一版改法）。"""
    if isinstance(obj, StopItem):
        return f"inbox-stop-{obj.key}"
    if isinstance(obj, LevelItem):
        return f"inbox-level-{obj.key}"
    return "inbox-item"


def readout(obj, lex: _Lex | None = None) -> str:
    """「AI 规矩」页签编辑区下面那一行：程序将来照着办的那一份。"""
    lex = lex if lex is not None else lexicon()
    if isinstance(obj, StopItem):
        return f"停用 {obj.label or obj.key}"
    if isinstance(obj, LevelItem):
        return f"{obj.label or obj.key} 定为{obj.level}"
    bits = [f"新加 {obj.label}", KIND_ZH.get(obj.kind, obj.kind)]
    if obj.options:
        bits.append("、".join(obj.options))
    bits.append("必答" if obj.required else "可不填")
    cond = _cond_text(obj.conds, lex)
    if cond:
        bits.append(f"{cond}时才问")
    return "｜".join(bits)


def make_page(obj, *, updated_by: str = "", lex: _Lex | None = None) -> Page:
    """交成待确认的那一页（列值同收件规则：都是缺省、命中词带记号，`policy.make_page` 的口径）。"""
    lex = lex if lex is not None else lexicon()
    if isinstance(obj, StopItem):
        body = format_stop_body(obj, lex)
    elif isinstance(obj, LevelItem):
        body = format_level_body(obj, lex)
    else:
        body = format_item_body(obj, lex)
    return Page(slug=slug_for(obj), title=title_for(obj), body=body, feature=INBOX_FEATURE, layout="any", stage="global",
                doc_kind="", customer="", match_terms=(INBOX_SENTINEL,), kind=RULE_KIND, priority=2,
                owner="", status="pending", source="db", updated_by=updated_by)


# ---------------------------------------------------------------- 存之前的核对

def check_page(page, lex: _Lex | None = None) -> list:
    """这一页（正文是检查项）存得进去吗：句式、重名、条件。返回问题（空 = 能存）。列值那几格由 `policy.check_page` 查。"""
    lex = lex if lex is not None else lexicon()
    own = item_key(getattr(page, "db_id", None)) if getattr(page, "db_id", None) is not None else ""
    _obj, problems = parse_body(getattr(page, "body", ""), lex, own_key=own)
    return problems


# ---------------------------------------------------------------- 读库之后拼一层

def _meta(page: Page) -> dict:
    return dict(page_id=page.db_id, status=page.status, title=page.title, by=page.updated_by, at=page.updated_at)


def build_layer(pages: list, base: dict) -> Layer:
    """库里收件那一类的几行 → 这家公司在清单上改的那一层。已确认的才生效，待确认的只给检查项窗看。
    没用上的（句式坏了、重名、条件认不出）原因进 `notes`，收件箱「说明」组照它说。"""
    layer = Layer()
    rows = sorted((p for p in pages or [] if is_item_page(p) and not str(p.owner or "")
                   and p.status in ("pending", "confirmed") and p.db_id is not None),
                  key=lambda p: int(p.db_id))
    lex = _make_lex(base, None)
    # 先认停用（只认随程序发的那几项，不看别的行）
    for p in rows:
        if not _stop_like(p.body):
            continue
        obj, bad = parse_body(p.body, lex)
        if not isinstance(obj, StopItem):
            if p.status == "confirmed":
                layer.notes.append(f"检查项「{p.title or p.slug}」（编号 {p.db_id}）没用上：" + "；".join(bad))
            continue
        stop = replace(obj, **_meta(p))
        (layer.stops if p.status == "confirmed" else layer.pending_stops).append(stop)
        if p.status == "confirmed":
            lex.stopped.add(stop.key)
    # 新加的项：先认名字、类型、选项（条件里可能用到别的新加项），再整条解析
    first: dict = {}
    for p in rows:
        if _stop_like(p.body) or _level_like(p.body) or p.status != "confirmed":
            continue
        key = item_key(p.db_id)
        obj, _bad = parse_body(p.body, lex, own_key=key, with_conds=False)
        if isinstance(obj, CustomItem):
            dup = next((k for k, s in first.items() if norm_text(s.label) == norm_text(obj.label)), "")
            if dup:
                continue                    # 重名的后来那一条：下面整条解析时会说
            first[key] = _spec_of(replace(obj, page_id=p.db_id), 0)
    lex.customs = first
    for p in rows:
        if _stop_like(p.body) or _level_like(p.body):
            continue
        key = item_key(p.db_id)
        # 重名的后来那一条不在 `first` 里：整条解析时照「和清单里的 X 重名」说
        obj, bad = parse_body(p.body, lex, own_key=key)
        if not isinstance(obj, CustomItem):
            if p.status == "confirmed":
                layer.notes.append(f"检查项「{p.title or p.slug}」（编号 {p.db_id}）没用上：" + "；".join(bad))
                lex.customs.pop(key, None)
            continue
        item = replace(obj, **_meta(p))
        (layer.items if p.status == "confirmed" else layer.pending_items).append(item)
    # 条件绕成一圈的（A 看 B、B 看 A）：都不用，说一句
    loop = _cycles(layer.items)
    if loop:
        layer.items = [it for it in layer.items if it.key not in loop]
        layer.notes.append("检查项的「什么时候问」绕成了一圈，这几项没用上：" + "、".join(sorted(loop.values())))
        for key in loop:
            lex.customs.pop(key, None)
    # 级别（2026-10-14）：本厂加的项也能定，所以等新加的项都认得了再解析；同一项有几条已确认的，编号最大那条作数
    live_levels: dict = {}
    for p in rows:
        if not _level_like(p.body):
            continue
        obj, bad = parse_body(p.body, lex)
        if not isinstance(obj, LevelItem):
            if p.status == "confirmed":
                layer.notes.append(f"检查项「{p.title or p.slug}」（编号 {p.db_id}）没用上：" + "；".join(bad))
            continue
        level = replace(obj, **_meta(p))
        if p.status == "confirmed":
            live_levels[level.key] = level
        else:
            layer.pending_levels.append(level)
    layer.levels = list(live_levels.values())
    return layer


def _level_like(body) -> bool:
    got, _reason, _problems = _parse_fields(body)
    return F_ADJUST in got


def _stop_like(body) -> bool:
    got, _reason, _problems = _parse_fields(body)
    return F_STOP in got


def is_new_item_body(body) -> bool:
    """新加一项、或给一项定级别的正文（不是停用那一种）：存之前要对着库里现在的那几项查重名、认条件、认得出本厂加的项。"""
    return is_item_body(body) and not _stop_like(body)


def _cycles(items: list) -> dict:
    """条件里互相指着的新加项：{键: 名字}。"""
    by_key = {it.key: it for it in items}
    out: dict = {}
    for it in items:
        seen = {it.key}
        stack = [c for c, _o in it.conds]
        while stack:
            cur = stack.pop()
            if cur == it.key:
                out[it.key] = it.label
                break
            if cur in seen or cur not in by_key:
                continue
            seen.add(cur)
            stack.extend(c for c, _o in by_key[cur].conds)
    return out


# ---------------------------------------------------------------- 盖到清单上

def apply(base: dict, layer: Layer | None) -> dict:
    """清单底（模板 + 数据盘）+ 这一层 → 收件箱用的那一份 settings。不改 `base`。

    - 停用的项拿掉；条件里用到被拿掉的项的，跟着拿掉（`layer.followed` 记着是谁带走的，传递着算）；
    - 新加的项接在后面，题号排在随程序发的那几项之后，控制项排在用它的项前面（逐项判定是按题号走的）；
    - 结果里 `_base` 记着底（`policy.load` 拿到盖过的那一份时取回底），`_company` 记着停了哪几项、带走了哪几项。"""
    if layer is None or layer.empty:
        return base
    out = dict(base)
    items = {k: copy.deepcopy(v) for k, v in (base.get("items") or {}).items() if isinstance(v, dict)}
    removed: dict = {}
    for s in layer.stops:
        if s.key in items:
            removed[s.key] = ""
            items.pop(s.key)
    max_no = 0
    for raw in items.values():
        try:
            max_no = max(max_no, int(raw.get("qno") or 0))
        except (TypeError, ValueError):
            pass
    for i, it in enumerate(_ordered(layer.items), 1):
        items[it.key] = {"qno": max_no + i, "label": it.label, "kind": it.kind, "options": list(it.options),
                         "required": bool(it.required), "when": {c: list(o) for c, o in it.conds},
                         "hint": it.hint, "custom": True}
    labels = {k: str((base.get("items") or {}).get(k, {}).get("label") or k) for k in removed}
    changed = True
    while changed:
        changed = False
        for key, raw in list(items.items()):
            when = raw.get("when") or {}
            gone = [c for c in when if c in removed]
            if gone:
                removed[key] = labels.get(gone[0], gone[0])
                labels[key] = str(raw.get("label") or key)
                items.pop(key)
                changed = True
    followed = {k: by for k, by in removed.items() if by}
    layer.followed = dict(followed)
    # 级别（2026-10-14）：重要 = 必答 + 标红；必答；可不填。停掉的项不管
    leveled: dict = {}
    for lv in layer.levels:
        raw = items.get(lv.key)
        if raw is None:
            continue
        raw = dict(raw)
        raw["required"] = lv.level != LEVEL_OPTIONAL
        raw["important"] = lv.level == LEVEL_IMPORTANT
        items[lv.key] = raw
        leveled[lv.key] = lv.level
    out["items"] = items
    out["_base"] = base
    out["_company"] = {"stopped": sorted(s.key for s in layer.stops), "followed": followed,
                       "custom": [it.key for it in layer.items], "levels": leveled}
    return out


def _ordered(items: list) -> list:
    """控制项在前（按条件拓扑排），其余照编号。"""
    by_key = {it.key: it for it in items}
    done: list = []
    seen: set = set()

    def visit(it, path=()):
        if it.key in seen or it.key in path:
            return
        for c, _o in it.conds:
            dep = by_key.get(c)
            if dep is not None:
                visit(dep, path + (it.key,))
        seen.add(it.key)
        done.append(it)

    for it in sorted(items, key=lambda x: int(x.page_id or 0)):
        visit(it)
    return done


def company_part(settings: dict | None) -> dict:
    """盖过的 settings 里这一层留下的记号（停了哪几项、带走了哪几项、新加了哪几项）。没盖过回空的。"""
    got = (settings or {}).get("_company") if isinstance(settings, dict) else None
    return got if isinstance(got, dict) else {"stopped": [], "followed": {}, "custom": [], "levels": {}}


def signature(settings: dict | None) -> str:
    """新加的那几项（键、名字、类型、选项、怎么认）的摘要：变了 = 读文件要照新清单再读一遍（`ai_read`）。
    没有新加的项是空串（随程序发的那份清单照旧，老的读后记录照用）。"""
    rows = []
    for key, raw in sorted(((settings or {}).get("items") or {}).items()):
        if isinstance(raw, dict) and raw.get("custom"):
            rows.append([str(key), str(raw.get("label") or ""), str(raw.get("kind") or ""),
                         [str(o) for o in raw.get("options") or []], str(raw.get("hint") or "")])
    if not rows:
        return ""
    return hashlib.sha1(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def custom_keys(settings: dict | None) -> set:
    return {str(k) for k, raw in ((settings or {}).get("items") or {}).items()
            if isinstance(raw, dict) and raw.get("custom")}


# ---------------------------------------------------------------- 检查项窗要的几样（读库、交给规则中心）

SOURCE_SHIPPED = "随程序发"
SOURCE_OWN = "本厂加的"
ST_ON, ST_OFF, ST_FOLLOW, ST_OFF_PENDING, ST_NEW_PENDING, ST_EDIT_PENDING = (
    "在用", "停用", "跟着停用", "停用待确认", "待确认", "改法待确认")
#: 级别（2026-10-14）：改过级别（已确认）/ 级别待确认
ST_LEVELED, ST_LEVEL_PENDING = "改过级别", "级别待确认"


@dataclass
class Row:
    """检查项窗上的一行（数据）。`ref` = 规则中心里那一条（新加的项、停用那一条）；`item` = 新加的项本身（改它用）。"""

    key: str
    label: str
    kind: str
    required: bool
    when: str
    source: str
    status: str
    ref: str = ""
    item: CustomItem | None = None
    hint: str = ""
    options: tuple = ()
    followed_by: str = ""
    #: 2026-10-14 级别：现在生效的（重要 / 必答 / 可不填）与规则中心里定级别的那一条（「恢复」撤它）
    level: str = ""
    level_ref: str = ""

    @property
    def custom(self) -> bool:
        return self.source == SOURCE_OWN


def rows_of(base: dict, layer: Layer) -> list:
    """清单底 + 这一层 → 检查项窗上的那几行：随程序发的（在用 / 停用 / 跟着停用 / 停用待确认）在前，
    本厂加的（在用 / 改法待确认 / 待确认 / 跟着停用）在后。纯函数。"""
    lex = _make_lex(base, layer)
    eff_items = (apply(base, layer).get("items") or {})   # 顺手把「被谁带走」记进 layer.followed
    followed = dict(layer.followed)
    stopped = {s.key: s for s in layer.stops}
    pending_stop = {s.key: s for s in layer.pending_stops}
    out: list = []
    for spec in checklist.load_specs(base):
        if _KEY_RE.match(spec.key):
            continue
        status, ref = ST_ON, ""
        if spec.key in stopped:
            status, ref = ST_OFF, f"rule:{stopped[spec.key].page_id}"
        elif spec.key in followed:
            status = ST_FOLLOW
        if spec.key in pending_stop and status == ST_ON:
            status, ref = ST_OFF_PENDING, f"rule:{pending_stop[spec.key].page_id}"
        out.append(Row(key=spec.key, label=spec.label, kind=spec.kind, required=spec.required,
                       when=_cond_text(tuple((c, tuple(v)) for c, v in spec.when.items()), lex),
                       source=SOURCE_SHIPPED, status=status, ref=ref, options=tuple(spec.options),
                       followed_by=followed.get(spec.key, "")))
    live = {it.page_id: it for it in layer.items}
    pend = {it.page_id: it for it in layer.pending_items}
    for pid in sorted(set(live) | set(pend)):
        it = live.get(pid) or pend[pid]
        shown = pend.get(pid) or it
        if pid in live:
            status = ST_EDIT_PENDING if pid in pend else ST_ON
            if it.key in followed:
                status = ST_FOLLOW
        else:
            status = ST_NEW_PENDING
        out.append(Row(key=it.key, label=shown.label, kind=shown.kind, required=shown.required,
                       when=_cond_text(shown.conds, lex), source=SOURCE_OWN, status=status, ref=f"rule:{pid}",
                       item=shown, hint=shown.hint, options=tuple(shown.options),
                       followed_by=followed.get(it.key, "")))
    return _with_levels(out, eff_items, layer)


def _with_levels(rows: list, eff_items: dict, layer: Layer) -> list:
    """每一行摆上现在生效的级别、定级别那一条的编号；在用的行改过级别的写「改过级别」、有待确认的写「级别待确认」。"""
    live = {lv.key: lv for lv in layer.levels}
    pend = {lv.key: lv for lv in layer.pending_levels}
    out = []
    for r in rows:
        raw = eff_items.get(r.key)
        level = level_of(raw) if isinstance(raw, dict) else level_of({"required": r.required})
        got = pend.get(r.key) or live.get(r.key)
        ref = f"rule:{got.page_id}" if got is not None and got.page_id is not None else ""
        status = r.status
        if status == ST_ON and r.key in pend:
            status = ST_LEVEL_PENDING
        elif status == ST_ON and r.key in live:
            status = ST_LEVELED
        out.append(replace(r, level=level, level_ref=ref, status=status))
    return out


def controls_of(base: dict, layer: Layer) -> list:
    """「什么时候问」能挑的那几道单选题：((键, 名字, (选项, …)), …)——在用的随程序发的项 + 已确认的本厂加的项。"""
    eff = apply(base, layer)
    return [(s.key, s.label, tuple(s.options)) for s in checklist.load_specs(eff) if s.kind == "choice" and s.options]


def read_state(conn) -> tuple:
    """检查项窗打开 / 刷新时读一次：(底, 这一层)。走 `policy.load`（同时记进这个进程，之后的收件箱判定就用它）。"""
    from bll.inbox import policy

    base = base_settings(None)
    pol = policy.load(conn, settings=base)
    layer = pol.layer if pol.layer is not None else Layer()
    return base, layer


def _proposer() -> str:
    try:
        from bll.knowledge.sources import current_proposer_label

        return current_proposer_label()
    except Exception:  # noqa: BLE001
        return ""


def _confirm_if_reviewer(conn, ref: str, said: str) -> tuple[bool, str]:
    """有「审核确认」的人存了当场生效（同格式页「转换规则」小窗那条口径）；没有就留在待确认。"""
    try:
        from bll.auth import caps

        reviewer = caps.has(caps.KB_REVIEW)
    except Exception:  # noqa: BLE001
        reviewer = False
    if not reviewer or not ref:
        return False, said
    from bll.rules import store

    live, more = store.confirm_now(conn, ref, updated_by=_proposer())
    return live, (more if live else f"{said} {more}".strip())


#: 一句话写规则（`bll/inbox/plain`）交收件规则之后也走这一道
confirm_if_reviewer = _confirm_if_reviewer


def save_item(conn, item: CustomItem, *, base_ref: str = "") -> tuple[bool, str]:
    """新加一项（`base_ref` 空）或给本厂加的那一项交一份改法（`base_ref` = 「rule:N」）。返回 (成没成, 那一句)。"""
    from bll.rules import store

    lex = lexicon()
    page = make_page(item, updated_by=_proposer(), lex=lex)
    if base_ref:
        _kind, num = _ref_num(base_ref)
        page.db_id = num
    ok, said, ref = store.propose(conn, page, base=base_ref or None, updated_by=_proposer())
    if not ok:
        return False, said
    _live, said = _confirm_if_reviewer(conn, ref, said)
    return True, said


def stop_items(conn, keys, *, reason: str = "") -> tuple[int, str]:
    """停用随程序发的那几项（每一项一条，审核时一条条看）。返回 (交成了几条, 那几句)。"""
    from bll.rules import store

    lex = lexicon()
    done = 0
    said: list = []
    for key in keys or []:
        spec = lex.tmpl.get(key) or lex.builtins.get(key)
        if spec is None:
            said.append(f"清单里没有「{key}」这一项。")
            continue
        page = make_page(StopItem(key=key, label=spec.label, reason=reason), updated_by=_proposer(), lex=lex)
        ok, one, ref = store.propose(conn, page, updated_by=_proposer())
        if ok:
            done += 1
            _live, one = _confirm_if_reviewer(conn, ref, one)
        said.append(one)
    return done, " ".join(s for s in said if s)


def save_levels(conn, picks, level: str, *, reason: str = "") -> tuple[int, str]:
    """给几项定级别（2026-10-14）：`picks` = [(项的键, 那一项现在定级别的那一条「rule:N」或空串), …]。
    每一项一条（审核时一条条看，同停用）；那一项已经有一条了就交一版改法。有「审核确认」的人交了当场生效。
    返回 (交成了几条, 那几句)。"""
    from bll.rules import store

    if level not in LEVELS:
        return 0, f"级别只认 {' / '.join(LEVELS)}。"
    lex = lexicon()
    pool = dict(lex.tmpl)
    pool.update(lex.builtins)
    pool.update(lex.customs)
    done = 0
    said: list = []
    for key, base_ref in picks or []:
        spec = pool.get(key)
        if spec is None:
            said.append(f"清单里没有「{key}」这一项。")
            continue
        item = LevelItem(key=key, level=level, label=spec.label, reason=reason)
        page = make_page(item, updated_by=_proposer(), lex=lex)
        problems = check_page(page, lex)
        if problems:
            said.append(f"「{spec.label}」没定成{level}：" + "；".join(str(p).rstrip("。") for p in problems) + "。")
            continue
        if base_ref:
            page.db_id = _ref_num(base_ref)[1]
        ok, one, ref = store.propose(conn, page, base=base_ref or None, updated_by=_proposer())
        if ok:
            done += 1
            _live, one = _confirm_if_reviewer(conn, ref, one)
        said.append(one)
    return done, " ".join(s for s in said if s)


def withdraw(conn, refs) -> str:
    """删掉本厂加的项、或撤掉一条停用（= 那一项恢复）：交给规则中心删（要「维护 AI 规则」，每一版与审计留着）。"""
    from bll.rules import store

    return store.delete(conn, [r for r in refs or [] if r], updated_by=_proposer())


def _ref_num(ref: str) -> tuple[str, int | None]:
    from bll.rules.model import ref_kind

    return ref_kind(str(ref or ""))


# ---------------------------------------------------------------- 检查项窗上的判据（2026-10-27 网页版第 7 期从
# `ui/widgets/inbox_items_dialog.py` 与 `activity/inbox_items_flow.py` 挪来，电脑版那扇窗与网页版同一份）

#: 那张表的列
ITEM_COLUMNS = ("名字", "类型", "级别", "什么时候问", "来源", "状态")
#: 类型下拉的几项（值, 名字）
KIND_CHOICES = (("text", "填空"), ("choice", "单选"), ("file", "附件"))
#: 「什么时候问」那一格不设条件时写什么
NO_CONDITION = "无"
#: 在用的几种（改过级别、级别待确认也是在用）：能停用、能定级别
LIVE_STATUSES = (ST_ON, ST_LEVELED, ST_LEVEL_PENDING)
#: 「什么时候问」挑了一道题、一个选项都没勾时那一句（存不进去的原因之一）
NO_OPTION_PICKED = "「什么时候问」一个选项都没勾"


def row_cells(r) -> tuple:
    """表上一行的六格：名字 / 类型 / 级别 / 什么时候问 / 来源 / 状态（级别没定过的按「必答 / 可不填」写）。"""
    level = str(getattr(r, "level", "") or "") or ("必答" if r.required else "可不填")
    return (r.label, KIND_ZH.get(r.kind, r.kind), level, r.when or NO_CONDITION, r.source, r.status)


def restore_ref(r) -> str:
    """「恢复」撤哪一条：随程序发的停用了的撤停用；别的撤定过的级别（2026-10-14）。没有可撤的回空串。"""
    if r.source != SOURCE_OWN and r.status in (ST_OFF, ST_OFF_PENDING) and r.ref:
        return r.ref
    return str(getattr(r, "level_ref", "") or "")


def delete_refs(rows) -> list:
    """「删除」交给规则中心删哪几条：本厂加的项那一条，定过级别的连那一条一起删（项都没了，留着那一条只会在说明里报「没用上」）。"""
    own = [r for r in rows or () if r.source == SOURCE_OWN and r.ref]
    return [r.ref for r in own] + [str(r.level_ref) for r in own if getattr(r, "level_ref", "")]


def stop_keys(rows) -> list:
    """「停用」停哪几项：随程序发的、在用的。"""
    return [r.key for r in rows or () if r.source != SOURCE_OWN and r.status in LIVE_STATUSES]


def buttons_for(rows) -> dict:
    """选中这几行时那几颗键亮不亮：{edit, level, stop, restore, delete}（灰着不说为什么，铁律 12）。"""
    rows = list(rows or ())
    own = [r for r in rows if r.source == SOURCE_OWN]
    shipped = [r for r in rows if r.source != SOURCE_OWN]
    return {
        "edit": len(rows) == 1 and bool(own),
        # 定级别：在用的（含改过级别的），本厂加的有改法在等也行；停用了的、还没生效的新项不行
        "level": bool(rows) and all(r.status in LIVE_STATUSES or (r.source == SOURCE_OWN and r.status == ST_EDIT_PENDING)
                                    for r in rows),
        "stop": bool(rows) and not own and all(r.status in LIVE_STATUSES for r in shipped),
        "restore": bool(rows) and all(restore_ref(r) for r in rows),
        "delete": bool(rows) and not shipped and all(r.ref for r in own),
    }


def common_level(rows) -> str:
    """定级别那扇小窗缺省停在哪一个：这几项现在一样的那个级别，不一样就空着（不替人挑）。"""
    now = {str(getattr(r, "level", "") or "") for r in rows or ()}
    return now.pop() if len(now) == 1 else ""


def item_from_draft(draft: dict) -> CustomItem:
    """新加 / 改一项那扇窗里人填的那一份（{label, kind, options, required, conds, hint, reason}）→ 一项。"""
    return CustomItem(label=str(draft.get("label") or "").strip(), kind=str(draft.get("kind") or "text"),
                      options=tuple(str(o) for o in draft.get("options") or ()),
                      required=bool(draft.get("required", True)),
                      conds=tuple((str(k), tuple(str(v) for v in vs)) for k, vs in draft.get("conds") or ()),
                      hint=str(draft.get("hint") or "").strip(), reason=str(draft.get("reason") or "").strip())


def draft_problems(draft: dict, ref: str = "") -> list:
    """这一份存不存得进去（同 store 写入口那一道 `check_page`）：名字空着不查（「保存」本来就灰着）。"""
    item = item_from_draft(draft)
    if not item.label:
        return []
    one = make_page(item)
    one.db_id = _ref_num(ref)[1] if ref else None
    return check_page(one)


__all__ = ["ITEM_HEAD", "HEADER", "KIND_ZH", "CustomItem", "StopItem", "LevelItem", "Layer", "is_item_body",
           "is_item_page", "item_key", "parse_body", "format_item_body", "format_stop_body", "format_level_body",
           "title_for", "slug_for", "readout", "make_page", "check_page", "build_layer", "apply", "remember", "current",
           "reset", "lexicon", "base_settings", "company_part", "signature", "custom_keys", "level_of", "save_levels",
           "LEVELS", "LEVEL_IMPORTANT", "LEVEL_REQUIRED", "LEVEL_OPTIONAL"]
