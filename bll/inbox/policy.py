"""收件规则：AI收件箱里「这一项没收到 / 没收齐，算不算缺」的公司规则（2026-10-04）。

由来
----
收件箱照问卷《业务员对接信息清单》逐题判缺，厂里自己的习惯（中空一律黑色结构胶、胶深按工艺标准做、
返利另谈）单据上一般不写，于是每一单都报「缺 7 项」。研究阶段问清的两件事：收件箱的检查规则**写在规则库里**
（09-30 定的「规则不独立于 AI 规则存在」）；**是否无关紧要由人判**（用户：「是否无关紧要用户也需要判断」），
程序和模型都不替人判，规则只记人判过的结论。用户 2026-10-04 拍板（四条都按推荐），落在这里的是后两条：

3. 收件规则这一版**只管催不催**：处理只有三种——不算缺 / 没收齐不算缺 / 算缺。不写缺省值、不替单据填任何值；
4. 收件规则有一个**按公司下发的开关**（本厂资料 company.yaml 的 `inbox.rules_enabled`，`switch_on`）。
   原先缺省关、等三位审核人升级后再开；**2026-10-14 用户拍板 1.0 起缺省开**（「改成缺省开」），只有写明 false 才关。
   关着时：不套任何收件规则（`load` 回一份空的）、存不进新的收件规则（store 写入口调 `write_problems`，只说一句事实）、
   「以后都不算缺」与收件规则的编辑骨架不摆。**「这一单不算缺 / 这一单还是要问」不受它管**：那两种存在每一单
   自己那里（form_drafts 那一格的 mode = `WAIVE` / `ASK`），老客户端不认、照旧报缺，无害。

一条收件规则长什么样
--------------------
就是规则库 `erpf_knowledge_pages` 里的一行：kind=rule、feature=inbox（界面叫「收件核对」）、owner 空、
customer 那一格空、版式 / 阶段 / 单据都是缺省、命中词带 `INBOX_SENTINEL`。正文是固定句式，人读得懂、程序解析得出：

    收件规则（只给 AI收件箱判资料缺不缺用，不发给 AI）
    项：胶深（结构胶+铝隔条）（seal_depth）
    处理：不算缺
    客户：所有客户
    条件：加工是中空、夹层中空
    理由：本厂中空一律黑色结构胶、胶深按工艺标准做，单据上一般不写。
    提议：某某（账号） 2026-10-04 10:30（从 JX260101001 那一单）

最后那一行是从收件箱交规则时程序接在理由末尾的（`proposal_line`，理由后面的行都算理由）：确认、改过之后
库里「谁改的」那一格就换了人，提议人与那一单只有正文留得住（2026-10-04 评审，审计那一条）。
句式写在代码里不进 yaml：它是格式定义，不是业务参数；业务上「哪一项不算缺」本身就存在规则库里。
**解析只此一处**（`parse_body`），错一个字不许让条件悄悄掉了——那会把规则放宽到所有单：认不出的「名字：」行、
写在「理由」后面的「客户：」「条件：」行（理由后面的行都算理由，原先会被静默吞掉，评审第 6 条）一律报错、点名第几行。
条件按已知单选题的名字做**最长前缀**匹配（「是否异形是否」「是否异形是是（附图纸）」「钻铣 / 加工中心是否」
按第一个「是」切都会切错），选项**只认随程序发的模板里的选项与同义词**、整格对上（评审第 14 条：一台机器自己加的
写法只在那一台套得上）。

怎么判（`apply`，纯函数、零模型、零查库）
-----------------------------------------
插在 `checklist.resolve` 之后、`tally` 之前。**只改「算不算缺」**（`ItemResult.required` / `partial_ok`），
状态、值、证据、出处一个字不动，也不进任何提示词——`_resolve_one` 整段不读 `spec.required`，改它不会让任何一项、
任何下游项换状态（原型对四单逐项比过）。**只碰没收到 / 没收齐的项**：
- 可推断的不碰：可推断是「原文提到了」，放过它会把该追的图纸、送货地址一起藏掉（评审实跑：放过异形、钻铣、
  运输三项，卡片显示「齐了」，而三样都没给）；
- 不写「不问」这种处理：判一项「不用问」会连带下游一整枝（`checklist._condition`），用户要的只是「别报缺」。

一项怎么定：这一单定了要问（ASK）> 这一单标了不算缺（WAIVE，先过判不得与依赖数）> 已确认的规则。规则要同时
对上项、客户（精确相等）、每一条条件；按具体度（写没写客户，条件条数）从最具体那一档往下找第一个有规则成立的档：
- 那一档里有「算缺」就算缺——**同一档说法相反按「算缺」判**（评审第 5 条：两条都不用，对可不填的开票信息
  等于少报缺），并在「说明」里点名那两条；
- 更具体（或同档）的规则还「先不知道」（控制项没着落）而它可能判「算缺」时，不拿宽的「不算缺」顶上，宁可多报一项缺；
- 「没收齐不算缺」对一点没收到的项不表态，交给别的档。

条件口径（`condition_state`）：控制项每一个取值都要在条件的选项里（多值项按玻璃组算），**往多报缺的方向错**；
条件里的控制项正好是这一项 `when` 的控制项时，只看触发这一项的那几组——控制项取值与这一项 when 取值的交集
（评审第 2 条：「中空 60 行 + 钢化单片 15 行」的单上，「封胶不算缺（加工是中空）」原先永远套不上，
而封胶只是因为中空那几行才问的）。控制项没收齐时按读出的几组算、在悬停里写一句（评审第 1 条）；
没收到 / 待定 / 可推断 / 有冲突 / 对不上问卷选项 = 先不知道；不用问 = 不成立。

**为什么不跟 `checklist._condition` 合成一份**：两边问的不是一件事——`_condition` 问「要不要问」，任一组命中就问，
往多问的方向错；这里问「能不能放宽」，每一组都在条件里才放宽，往多报缺的方向错。共用的只是状态常量与选项。

客户（`customer_names`）：订单客户名、已着落的「客户名称」那一项的值、它们的别名一起比，**归一后精确相等**，
不认包含（「冠鲁达门窗」不许命中「冠鲁」）；一边包含另一边却没套上的写进悬停（评审第 4 条）。

几道闸（规则与这一单的人工判断都管，`can_relax`）
-----------------------------------------------
- **判不得**（`NEVER`：客户名称、项目名称、产品明细、尺寸、加工）与**依赖数**（决定着 `MAX_DEPENDENTS` 项以上
  必答项问不问的，缺省清单里只拦「加工」，它管 13 项）：只拦「不算缺」，**放行「没收齐不算缺」**——那一档不改状态、
  不级联，下游仍按读出的几组判（评审第 1 条：料单里一行空配置就让「加工」恒算缺）。两样都是**代码常量**，
  数据盘的 inbox.yaml 只许往里加（never 取并集、max_dependents 只认更严的，评审第 14 条）；
- **图纸项与控制项**（异形图纸这类、是否异形 / 钻铣 / 马克 / 飞边 / 运输）要在全公司放宽成「不算缺」，
  规则里必须写客户或条件；父项已着落为触发这一项的值（「是（附图纸）」）时，图纸项的放宽规则不生效、悬停写明
  ——答案里写着附图纸而图没来，是真缺（评审第 13 条）。这一单级别的放过仍由人当场判，不受这一道管。

为什么只认公司库里的
--------------------
收件规则只认库里 **owner 为空**的行：个人页能自己建、自己确认（`store._denied` 对自己的页不拦），认了就等于
不经审核，而且每个人看到的「缺几项」不一样；随包文件、本机文件里的页缺省就是已确认（`model.Page`），接了同理。

读库（`load`）
--------------
收件规则**单独查**（kind=rule 且 feature=inbox，或正文首行是标记、或命中词带记号），不走 `store.list_pages`
——那边缺省只取 500 行、待确认的排前面，规则一多已确认的就被截掉（评审第 18 条）。已确认的拿来判，待确认的只写悬停；
被老版编辑器强转成「都适用」的、句式坏了的、这台电脑的清单对不上的、过不了闸的，不用，原因进「说明」。
读不到时**只有「表不存在」不说话**（那种厂本来就存不进规则）；没权限（1142）与别的读错，先用这个进程里上一次
读成的那一份（按库分、**加锁**——界面线程与后台线程都读写它），在「说明」里写原因与「按几点读到的那一份判」；
从没读成过就说「按清单原样判」。版本指纹只算已确认的收件规则（编号、改动时间、正文、适用），开关关着或一条都没有时
是空串——没开收件规则的厂，`service.global_tag` 不因这一截整批重算（判法改了另有 `service.LOGIC_VERSION`）。

交之前当场试一遍（`trial` / `trial_lines`，「不算缺」小窗用）
-------------------------------------------------------------
拿草拟的那一条（还没交）对这一单与资源页列着的单在副本上跑一遍 `apply`：只看这一条自己（人工判断、别的规则都不算），
摆出「这一单套得上 / 套不上：「加工」里还有钢化单片」「这次核对过的另外 N 单里……能套上 M 单」（评审第 2 条：
交出规则的那一单自己都套不上，而人工那一格把它盖住了，提议的人看不出来）。同一份判据，不另写一份。
`lexicon()`：界面一次要解析好几条时把清单读一次共用（`parse_body` / `readout` 的 `lex=`）。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import unicodedata
from dataclasses import dataclass, field, replace

from bll.inbox import checklist
from bll.inbox.checklist import (MANUAL, MISSING, NOT_NEEDED, PARTIAL, RECEIVED, SETTLED, ItemResult,
                                 ItemSpec, norm_text)
from bll.knowledge.model import (FEATURE_ZH, INBOX_FEATURE, INBOX_MARK, INBOX_SENTINEL, RULE_KIND, Page,
                                 first_line, is_inbox_rule)

_LOG = logging.getLogger(__name__)

# ---------------------------------------------------------------- 常量

#: 正文第一行：身份标记 + 一句「不发给 AI」（万一记号被人手删了，模型看到这句也该忽略它）
HEADER = f"{INBOX_MARK}（只给 AI收件箱判资料缺不缺用，不发给 AI）"

#: 三种处理（拍板第 3 条：只管催不催）
EXCUSE = "excuse"            # 不算缺：没收到、没收齐都不算缺
PARTIAL_OK = "partial_ok"    # 没收齐不算缺：只放宽没收齐，一点没收到照清单算
REQUIRE = "require"          # 算缺：改成必答（按客户收回一条全局放宽；模板上可不填的也能让它算缺）
ACTION_ZH = {EXCUSE: "不算缺", PARTIAL_OK: "没收齐不算缺", REQUIRE: "算缺"}
_ACTION_WORDS = {v: k for k, v in ACTION_ZH.items()}

#: 句式里那几格的名字（顺序就是 `format_body` 写出来的顺序）
F_ITEM, F_ACTION, F_CUSTOMER, F_COND, F_REASON = "项", "处理", "客户", "条件", "理由"
FIELDS = (F_ITEM, F_ACTION, F_CUSTOMER, F_COND, F_REASON)
#: 必须有的那几行（理由可以空着：手写时空着也能存，lint 那边提醒一句）。客户、条件两行也要在——
#: 「所有客户」「无」要明写，少一行就当它是不小心删掉的，不当「不限」
_MUST = (F_ITEM, F_ACTION, F_CUSTOMER, F_COND)

ALL_CUSTOMERS = "所有客户"
NO_CONDITION = "无"
_ALL_WORDS = ("所有客户", "全部客户", "全部", "不限")
_NONE_WORDS = ("无", "不限")

#: 这一单的人工判断（form_drafts 那一格的 mode；`bll/inbox/answers.py` 的 fill / confirm 之外的两种）
WAIVE = "waive"              # 这一单不算缺
ASK = "ask"                  # 这一单还是要问

#: 判不得的项：「不算缺」一律不许（规则与这一单的人工判断都管；「没收齐不算缺」不受它管）。**代码常量**：
#: 放在 inbox.yaml 里，一台机器写一行 `relax: {never: []}` 就放行了「加工」（评审第 14 条），
#: 所以数据盘那份只许往里加、取并集（`never_keys`）
NEVER = ("customer", "project_name", "product_detail", "sizes", "process")
#: 决定着这么多项以上（只数必答、算传递，`dependents`）问不问的项不许「不算缺」。数据盘只认更严的
MAX_DEPENDENTS = 3

#: 开关关着时存不进收件规则的那一句（store 用；只说事实，铁律 12）
SWITCH_OFF_SAID = "这家公司还没开收件规则"

#: 条件的三种结论
MET, UNMET, UNKNOWN = "met", "unmet", "unknown"

#: 一条条件「<单选题名>是<选项>、<选项>」里选项之间的分隔
_OPT_SPLIT = re.compile(r"[、,，/／]+")
#: 几条条件之间的分隔（并且）
_CLAUSE_SPLIT = re.compile(r"[；;]+")
#: 「客户」里几个名字之间的分隔
_NAME_SPLIT = re.compile(r"[、,，;；]+")
#: 「名字：值」那一行（名字里允许夹空白，比对时去掉）
_FIELD_LINE = re.compile(r"^\s*([^：:\n]{1,12}?)\s*[：:]\s*(.*)$")
#: 「项」那一格的「名字（键）」写法：最后一对括号里是清单的键
_KEYED = re.compile(r"^(.*?)\s*[（(]\s*([A-Za-z_][A-Za-z0-9_]*)\s*[）)]\s*$")
_PUNCT = "。，,.;；:：、"


def _squash(text) -> str:
    """去掉全部空白（全角空格也算）。"""
    return re.sub(r"\s+", "", str(text or ""))


# ---------------------------------------------------------------- 数据

@dataclass(frozen=True)
class InboxRule:
    """解析出来的一条收件规则。`customers` 是正文里写的原样（显示用），比的时候归一；
    `conds` = ((控制项的键, (选项, …)), …)，几条之间是「并且」。"""

    item: str
    action: str
    customers: tuple = ()
    conds: tuple = ()
    reason: str = ""
    page_id: int | None = None
    title: str = ""
    status: str = ""
    by: str = ""                     # 库里「提议人 / 谁改的」那一格（确认过的就是确认的人）
    at: str = ""                     # 库里的改动时间（确认过的就是确认那一刻）

    @property
    def rank(self) -> tuple:
        """具体度：(写没写客户, 条件条数)。最具体那一档说了算。"""
        return (1 if self.customers else 0, len(self.conds))

    @property
    def slot(self) -> tuple:
        """「是不是同一条」不靠 slug（撞名补 -2），靠这三样：项、客户集合、条件集合。"""
        return (self.item, frozenset(norm_text(c) for c in self.customers),
                frozenset((c, frozenset(o)) for c, o in self.conds))

    @property
    def name(self) -> str:
        return self.title or f"{self.item}{ACTION_ZH.get(self.action, '')}"


@dataclass
class Policy:
    """这一次读到的收件规则。"""

    rules: list = field(default_factory=list)       # 已确认、这台电脑用得上的 InboxRule
    pending: list = field(default_factory=list)     # 待确认、句式对的（只写悬停，不生效）
    notes: list = field(default_factory=list)       # 进收件箱「说明」组的话（哪条没用上、为什么）
    version: str = ""                               # 已确认的收件规则的指纹；没有 = 空串
    enabled: bool = False                           # 这家公司开没开收件规则（`switch_on`）
    read_at: str = ""                               # 这一份是几点读成的（兜底时说）
    #: 2026-10-14 收件检查项（`bll/inbox/custom_items`）：这家公司在清单上改的那一层（新加的项、停用的项），
    #: 与盖上它之后的那一份 settings（`load` 拼好的；收件箱这一轮判定、读文件都用它）。**不受收件规则开关管**
    layer: object = None
    settings: dict | None = None

    @property
    def by_customer(self) -> bool:
        """有没有按客户的规则（有的话，客户名与别名表变了也该重算——那一截由 service 的指纹带）。"""
        return any(r.customers for r in self.rules)

    def copy(self) -> "Policy":
        return Policy(rules=list(self.rules), pending=list(self.pending), notes=list(self.notes),
                      version=self.version, enabled=self.enabled, read_at=self.read_at,
                      layer=self.layer.copy() if self.layer is not None else None,
                      settings=self.settings)


# ---------------------------------------------------------------- 开关

#: 写成这几样之一才算关（YAML 的 false / no / off 读出来本来就是 False，加引号写成字的也认）
_OFF_WORDS = frozenset({"false", "no", "off", "0", "关", "否", "不用"})


def _says_off(value) -> bool:
    if value is False:
        return True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value == 0
    return isinstance(value, str) and value.strip().lower() in _OFF_WORDS


def switch_on(prof: dict | None = None) -> bool:
    """这家公司开没开收件规则（拍板第 4 条）：本厂资料 company.yaml 的 `inbox.rules_enabled`。

    **缺省开**（2026-10-14 用户拍板 1.0 起缺省开；原先「只认 true、缺省关」是为了等三位审核人升级）：
    没这一段、没这一格、读不出本厂资料都算开，只有写明关（false / no / off / 0，或加引号写成「关」这类字）才关。
    没人写过收件规则时开着也不起作用。读法同 `bll/company.profile`：只读本机这一份（登录时随本厂资料按公司下发），
    **不去服务器取**——界面线程上也会调它。`prof` 给了就用它（测试）。"""
    if prof is None:
        try:
            from bll import company

            prof = company.profile()
        except Exception:  # noqa: BLE001 - 读不出本厂资料就按缺省（开）
            return True
    sect = prof.get("inbox") if isinstance(prof, dict) else None
    if not isinstance(sect, dict):
        return True
    return not _says_off(sect.get("rules_enabled", True))


# ---------------------------------------------------------------- 清单与闸门

def _settings(settings: dict | None) -> dict:
    if settings is not None:
        return settings
    from bll.inbox.config import inbox_settings

    return inbox_settings()


def _template() -> dict:
    """随程序发的那份清单原样（条件的选项与同义词只认它，评审第 14 条）。读不出返回 {}。"""
    try:
        from bll.config import load_template_yaml

        got = load_template_yaml("inbox")
    except Exception:  # noqa: BLE001 - 模板读坏了就退回这台电脑的清单
        return {}
    return got if isinstance(got, dict) and isinstance(got.get("items"), dict) and got.get("items") else {}


@dataclass
class _Lexicon:
    specs: dict                 # 这台电脑的清单：键 → ItemSpec
    tmpl: dict                  # 随包模板的清单（读不出 = 这台电脑的）
    synonyms: dict              # 随包模板的同义词（读不出 = 这台电脑的）
    settings: dict


def _lexicon(specs=None, settings: dict | None = None) -> _Lexicon:
    settings = _settings(settings)
    mine = list(specs) if specs is not None else checklist.load_specs(settings)
    tmpl_raw = _template()
    if tmpl_raw:
        tmpl = {s.key: s for s in checklist.load_specs(tmpl_raw)}
        synonyms = tmpl_raw.get("synonyms") or {}
    else:
        tmpl = {s.key: s for s in mine}
        synonyms = settings.get("synonyms") or {}
    # 这家厂自己加的项（2026-10-14 收件检查项）存在公司库里、每台机器都一样：名字与选项照它认，同随包模板里的项
    for s in mine:
        if s.custom:
            tmpl.setdefault(s.key, s)
    return _Lexicon(specs={s.key: s for s in mine}, tmpl=tmpl,
                    synonyms=synonyms if isinstance(synonyms, dict) else {}, settings=settings)


def lexicon(specs=None, settings: dict | None = None) -> _Lexicon:
    """这台电脑的收件清单 + 随包模板的名字与同义词，读一次给几处共用（`parse_body` / `readout` / `title_for` /
    `format_body` / `make_page` / `check_page` 的 `lex=`）。
    界面一次刷新要解析好几条规则（「AI 规矩」页签的表格那几格、编辑区那一行）时用它：不给的话每解析一条就把
    两份清单各读一遍。判据仍只此一处，这里只是把读到的那一份留着。"""
    return _lexicon(specs, settings)


def _relax(settings: dict) -> dict:
    got = (settings or {}).get("relax")
    return got if isinstance(got, dict) else {}


def never_keys(settings: dict | None = None) -> tuple:
    """判不得的项：代码里那几项，并上数据盘写的（只许往里加）。"""
    extra = _relax(_settings(settings)).get("never")
    out = list(NEVER)
    if isinstance(extra, (list, tuple)):
        out += [str(k) for k in extra if isinstance(k, str) and k.strip() and str(k) not in out]
    return tuple(out)


def max_dependents(settings: dict | None = None) -> int:
    """依赖数上限：代码里的 `MAX_DEPENDENTS`；数据盘写了更小的（≥1 的整数）才用它。"""
    got = _relax(_settings(settings)).get("max_dependents")
    if isinstance(got, bool) or not isinstance(got, int) or got < 1:
        return MAX_DEPENDENTS
    return min(MAX_DEPENDENTS, got)


def class_keys(settings: dict | None = None) -> tuple:
    """「以后都不算缺」那扇窗里「条件」一格摆哪几项（inbox.yaml 的 `relax.class_keys`）。"""
    got = _relax(_settings(settings)).get("class_keys")
    if not isinstance(got, (list, tuple)):
        return ("process", "transport")
    return tuple(str(k) for k in got if isinstance(k, str) and k.strip())


def _spec_list(specs) -> list:
    return list(specs.values()) if isinstance(specs, dict) else list(specs or [])


def dependents(specs, key: str) -> list:
    """`key` 决定着哪几项问不问：**只数必答、算传递**（加工 → 马克 → 马克图纸）。返回那几项的键。"""
    children: dict = {}
    for s in _spec_list(specs):
        for ctrl in (s.when or {}):
            children.setdefault(ctrl, []).append(s)
    out: list = []
    seen: set = set()
    stack = [key]
    while stack:
        cur = stack.pop()
        for s in children.get(cur, []):
            if s.key in seen or s.key == key:
                continue
            seen.add(s.key)
            if s.required:
                out.append(s.key)
            stack.append(s.key)
    return out


def controlled(specs, key: str) -> list:
    """直接由 `key` 决定问不问的那几项（不论必答与否）。有 = `key` 是控制项。"""
    return [s for s in _spec_list(specs) if key in (s.when or {})]


def is_drawing(spec: ItemSpec) -> bool:
    """图纸项：要附的资料，而且只在某一项答了某个值时才问（异形图纸、钻铣图纸、马克图纸、飞边图纸）。"""
    return spec.kind == "file" and bool(spec.when)


def can_relax(key: str, specs, settings: dict | None = None, *, partial: bool = False) -> tuple:
    """这一项能不能放宽成「不算缺」：(能不能, 不能时的原因)。

    `partial=True`：放宽的只是「没收齐」（规则写「没收齐不算缺」，或者这一单标不算缺时这一项正没收齐）
    ——判不得与依赖数都不拦它：那一档不改状态、不级联（评审第 1 条）。原因只说为什么，调用方接「没标 / 没存」。"""
    by_key = {s.key: s for s in _spec_list(specs)}
    spec = by_key.get(key)
    if spec is None:
        return False, f"收件清单里没有「{key}」这一项"
    if partial:
        return True, ""
    if key in never_keys(settings):
        return False, f"「{spec.label}」这一项不许放宽"
    deps = dependents(by_key, key)
    if len(deps) >= max_dependents(settings):
        return False, f"「{spec.label}」决定着后面 {len(deps)} 项问不问"
    return True, ""


def waivable(r: ItemResult, specs, settings: dict | None = None) -> tuple:
    """这一单能不能标这一项「不算缺」：(能不能, 只放宽没收齐那一半, 不能时的原因)。
    判不得 / 依赖数超限的项只在它正没收齐时能标，标了也只当「没收齐不算缺」（不改状态、不级联）。"""
    ok, why = can_relax(r.spec.key, specs, settings)
    if ok:
        return True, False, ""
    if r.status == PARTIAL and can_relax(r.spec.key, specs, settings, partial=True)[0]:
        return True, True, ""
    return False, False, why


# ---------------------------------------------------------------- 解析

def parse_body(body: str, specs=None, settings: dict | None = None, *, lex: _Lexicon | None = None) -> tuple:
    """正文 → (InboxRule 或 None, [问题])。问题点名到第几行、哪一格；有问题就不回规则。

    `specs` / `settings`：这台电脑的清单（不给就现读）。项按这台电脑的清单认；条件的选项只认随包模板里的。
    `lex`：`lexicon()` 读好的那一份（给了就不再读清单，一次解析好几条时用）。"""
    return _parse(body, lex if lex is not None else _lexicon(specs, settings))


def _parse(body: str, lex: _Lexicon) -> tuple:
    lines = str(body or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if start is None:
        return None, ["正文是空的"]
    if not lines[start].strip().startswith(INBOX_MARK):
        return None, [f"第 {start + 1} 行不是以「{INBOX_MARK}」开头"]
    problems: list = []
    got: dict = {}                    # 格 → (行号, 值)
    conds: list = []                  # [(行号, 值)]
    reason: list = []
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
            problems.append(f"第 {n} 行的「{name}」不是收件规则里的一格（只认 {' / '.join(FIELDS)}）")
            continue
        if name == F_REASON:
            in_reason = True
            reason.append(value)
            continue
        if name == F_COND:
            conds.append((n, value))
            continue
        if name in got:
            problems.append(f"第 {n} 行又写了一次「{name}」（第 {got[name][0]} 行写过）")
            continue
        got[name] = (n, value)
    for name in _MUST:
        if not (conds if name == F_COND else name in got):
            problems.append(f"少了「{name}」那一行")
    item = _parse_item(got.get(F_ITEM), lex, problems)
    action = _parse_action(got.get(F_ACTION), problems)
    customers = _parse_customers(got.get(F_CUSTOMER), problems)
    parsed_conds = _parse_conds(conds, item, lex, problems)
    if problems:
        return None, problems
    return InboxRule(item=item, action=action, customers=customers, conds=parsed_conds,
                     reason="\n".join(reason).strip()), []


def _parse_item(entry, lex: _Lexicon, problems: list) -> str:
    if entry is None:
        return ""
    n, text = entry
    t = str(text or "").strip()
    if not t:
        problems.append(f"第 {n} 行「{F_ITEM}」是空的")
        return ""
    m = _KEYED.match(t)
    if m:
        name, key = m.group(1).strip(), m.group(2)
        spec = lex.specs.get(key)
        if spec is None:
            shown = lex.tmpl[key].label if key in lex.tmpl else key
            problems.append(f"第 {n} 行「{F_ITEM}」写的是「{t}」，这台电脑的收件清单里没有「{shown}」这一项")
            return ""
        labels = {norm_text(spec.label)}
        if key in lex.tmpl:
            labels.add(norm_text(lex.tmpl[key].label))
        if name and norm_text(name) not in labels:
            problems.append(f"第 {n} 行「{F_ITEM}」里的名字「{name}」和键「{key}」（{spec.label}）对不上")
            return ""
        return key
    if t in lex.specs:
        return t
    # 只写名字时只认随包模板里的名字：规则存在公司库里、每台机器都读，按哪一台自己改过的名字认，
    # 存的那台认得出、别的机器认不出（评审第 14 条那一族）。改过名字的项写成「名字（键）」就认键
    want = norm_text(t)
    for spec in lex.tmpl.values():
        if norm_text(spec.label) == want:
            if spec.key in lex.specs:
                return spec.key
            problems.append(f"第 {n} 行「{F_ITEM}」写的是「{t}」，这台电脑的收件清单里没有这一项")
            return ""
    problems.append(f"第 {n} 行「{F_ITEM}」写的是「{t}」，收件清单里没有这一项")
    return ""


def _parse_action(entry, problems: list) -> str:
    if entry is None:
        return ""
    n, text = entry
    act = _ACTION_WORDS.get(_squash(text))
    if not act:
        problems.append(f"第 {n} 行「{F_ACTION}」写的是「{str(text or '').strip()}」，"
                        f"只认 {' / '.join(ACTION_ZH.values())}")
    return act or ""


def _parse_customers(entry, problems: list) -> tuple:
    if entry is None:
        return ()
    n, text = entry
    t = str(text or "").strip()
    if _squash(t) in _ALL_WORDS or not t:
        return ()
    out: list = []
    seen: set = set()
    for piece in _NAME_SPLIT.split(t):
        piece = piece.strip()
        if not piece:
            continue
        if _squash(piece) in _ALL_WORDS:
            problems.append(f"第 {n} 行「{F_CUSTOMER}」里既写了{ALL_CUSTOMERS}又写了客户名")
            return ()
        key = norm_text(piece)
        if key and key not in seen:
            seen.add(key)
            out.append(piece)
    return tuple(out)


def _name_table(lex: _Lexicon) -> list:
    """条件里认项名用的表：(归一后的名字, ItemSpec)，长的在前（最长前缀匹配）。名字只认随包模板里的（同 `_parse_item`
    那一条的理由），键两边的都认；不是单选题的也收——为了能说出「X 不是单选题」，而不是「认不出」。"""
    table: dict = {}
    for spec in lex.tmpl.values():
        name = norm_text(spec.label)
        if name and name not in table:
            table[name] = spec
    for spec in list(lex.tmpl.values()) + list(lex.specs.values()):
        key = spec.key.casefold()
        if key and key not in table:
            table[key] = spec
    return sorted(table.items(), key=lambda kv: len(kv[0]), reverse=True)


def _option_of(key: str, token: str, lex: _Lexicon) -> str:
    """一个选项写法 → 随包模板里的问卷选项：整格对上选项本身，或整格对上同义词。不走「包含最长那个词」与否定。"""
    spec = lex.tmpl.get(key) or lex.specs.get(key)
    want = norm_text(token)
    if spec is None or not want:
        return ""
    for opt in spec.options:
        if norm_text(opt) == want:
            return opt
    for opt, words in (lex.synonyms.get(key) or {}).items():
        for w in words or []:
            if norm_text(w) == want:
                return str(opt)
    return ""


def _parse_conds(entries: list, item: str, lex: _Lexicon, problems: list) -> tuple:
    real = [(n, v) for n, v in entries if _squash(v) not in _NONE_WORDS and _squash(v)]
    if real and len(real) < len(entries):
        n = next(n for n, v in entries if (n, v) not in real)
        problems.append(f"第 {n} 行「{F_COND}」写着不限条件，另一行又写了条件")
        return ()
    out: list = []
    seen: dict = {}
    table = _name_table(lex)
    for n, value in real:
        for clause in _CLAUSE_SPLIT.split(value):
            clause = clause.strip()
            if not clause:
                continue
            got = _parse_clause(clause, n, item, lex, table, problems)
            if got is None:
                continue
            ctrl, opts = got
            if ctrl in seen:
                problems.append(f"第 {n} 行「{F_COND}」里「{_label(ctrl, lex)}」写了两次（第 {seen[ctrl]} 行写过）")
                continue
            seen[ctrl] = n
            out.append((ctrl, opts))
    return tuple(out)


def _parse_clause(clause: str, n: int, item: str, lex: _Lexicon, table: list, problems: list):
    s = _squash(unicodedata.normalize("NFKC", clause))
    folded = s.casefold()
    hit = None
    for name, spec in table:
        if folded.startswith(name) and folded[len(name):].startswith("是"):
            hit = (spec, len(name))
            break
    if hit is None:
        problems.append(f"第 {n} 行「{F_COND}」里「{clause}」认不出是哪一项")
        return None
    spec, length = hit
    if spec.key == item:
        problems.append(f"第 {n} 行「{F_COND}」用的是这一项自己（「{spec.label}」）")
        return None
    if spec.kind != "choice":
        problems.append(f"第 {n} 行「{F_COND}」里「{spec.label}」不是单选题，条件只认单选题")
        return None
    tokens = [t.strip(_PUNCT) for t in _OPT_SPLIT.split(s[length + 1:])]
    tokens = [t for t in tokens if t]
    if not tokens:
        problems.append(f"第 {n} 行「{F_COND}」里「{spec.label}」后面没写选项")
        return None
    opts: list = []
    bad = False
    tmpl_spec = lex.tmpl.get(spec.key) or spec
    for t in tokens:
        opt = _option_of(spec.key, t, lex)
        if not opt:
            problems.append(f"第 {n} 行「{F_COND}」里「{spec.label}」的「{t}」对不上问卷选项"
                            f"（只认：{'、'.join(tmpl_spec.options)}）")
            bad = True
        elif opt not in opts:
            opts.append(opt)
    return None if bad else (spec.key, tuple(opts))


# ---------------------------------------------------------------- 写正文 / 标题 / 页

def _label(key: str, lex: _Lexicon) -> str:
    """写进正文、标题的项名：**随包模板里的名字优先**——规则存在公司库里、每台机器都读，某台电脑在数据盘上
    改了项名，照它写进去，别的机器按「名字（键）」核对时名字就对不上。模板里没有这一项才用这台电脑的。"""
    spec = lex.tmpl.get(key) or lex.specs.get(key)
    return spec.label if spec is not None else key


def _cond_text(conds, lex: _Lexicon, sep: str = "；") -> str:
    return sep.join(f"{_label(c, lex)}是{'、'.join(o)}" for c, o in conds)


def format_body(rule: InboxRule, specs=None, settings: dict | None = None, *, lex: _Lexicon | None = None) -> str:
    """规则 → 正文（固定句式，小窗与编辑区骨架都用它）。`parse_body(format_body(x))` 往返逐字稳定。"""
    lex = lex if lex is not None else _lexicon(specs, settings)
    return "\n".join([
        HEADER,
        f"{F_ITEM}：{_label(rule.item, lex)}（{rule.item}）",
        f"{F_ACTION}：{ACTION_ZH.get(rule.action, rule.action)}",
        f"{F_CUSTOMER}：{'、'.join(rule.customers) or ALL_CUSTOMERS}",
        f"{F_COND}：{_cond_text(rule.conds, lex) or NO_CONDITION}",
        f"{F_REASON}：{str(rule.reason or '').strip()}",
    ])


def skeleton() -> str:
    """手写一条收件规则时编辑区摆出来的六行（值都空着，铁律 3：不预填猜的值）。"""
    return "\n".join([HEADER, f"{F_ITEM}：", f"{F_ACTION}：", f"{F_CUSTOMER}：{ALL_CUSTOMERS}",
                      f"{F_COND}：{NO_CONDITION}", f"{F_REASON}："])


def title_for(rule: InboxRule, specs=None, settings: dict | None = None, *, lex: _Lexicon | None = None) -> str:
    """「收件：<项名><处理>（<客户，条件>）」。所有客户、不限条件时不带括号。"""
    lex = lex if lex is not None else _lexicon(specs, settings)
    scope = "，".join(x for x in ("、".join(rule.customers), _cond_text(rule.conds, lex)) if x)
    head = f"收件：{_label(rule.item, lex)}{ACTION_ZH.get(rule.action, rule.action)}"
    return f"{head}（{scope}）" if scope else head


def readout(rule: InboxRule, specs=None, settings: dict | None = None, *, lex: _Lexicon | None = None) -> str:
    """审核时摆在编辑区下面那一行的内容：「项 封胶｜不算缺｜所有客户｜加工是中空」——程序将来照着执行的那一份。"""
    lex = lex if lex is not None else _lexicon(specs, settings)
    return "｜".join([f"项 {_label(rule.item, lex)}", ACTION_ZH.get(rule.action, rule.action),
                     "、".join(rule.customers) or ALL_CUSTOMERS,
                     _cond_text(rule.conds, lex, "；") or "不限条件"])


#: 理由那一格末尾记提议人的那一行的开头（`proposal_line`）
PROPOSAL_HEAD = "提议"


def proposal_line(who: str = "", order: str = "", at: str = "") -> str:
    """「提议：某某（账号） 2026-10-04 10:30（从 JX260101001 那一单）」——写在理由那一格的末尾（理由后面的行都算理由，
    `parse_body` 原样收着）。为什么写进正文（2026-10-04 评审）：确认、改过之后库里「谁改的」那一格就换成了确认的人，
    提议人与是从哪一单提的只有正文这一行留得住；导出、导入也带着它。`at` 不给就是现在（北京时间，到分）。"""
    if not str(at or "").strip():
        from bll import clock

        at = clock.now_str()[:16]
    head = " ".join(x for x in (str(who or "").strip() or "本机", str(at).strip()) if x)
    where = f"（从 {str(order).strip()} 那一单）" if str(order or "").strip() else ""
    return f"{PROPOSAL_HEAD}：{head}{where}"


def make_page(rule: InboxRule, specs=None, settings: dict | None = None, *, updated_by: str = "",
              order: str = "", at: str = "", lex: _Lexicon | None = None) -> Page:
    """交成待确认的那一页：列值全是缺省、客户只写在正文里（老版装配按「客户」那一格命中，会把它带进提示词）、
    命中词带记号。slug 用 `inbox-<项键>`，撞名由 store 补 -2——认「是不是同一条」不靠它（`InboxRule.slot`）。

    给了 `updated_by`（谁交的）或 `order`（从哪一单交的，写单号）就在理由末尾接一行 `proposal_line`；
    理由里已经有「提议：」那一行的不再接（同一条规则拼两遍不会出两行）。"""
    lines = str(rule.reason or "").strip().splitlines()
    if (updated_by or order) and not any(ln.strip().startswith(PROPOSAL_HEAD + "：") for ln in lines):
        rule = replace(rule, reason="\n".join(lines + [proposal_line(updated_by, order, at)]))
    lex = lex if lex is not None else _lexicon(specs, settings)
    return Page(slug=f"inbox-{rule.item}", title=title_for(rule, lex=lex),
                body=format_body(rule, lex=lex), feature=INBOX_FEATURE, layout="any", stage="global",
                doc_kind="", customer="", match_terms=(INBOX_SENTINEL,), kind=RULE_KIND, priority=2,
                owner="", status="pending", source="db", updated_by=updated_by)


# ---------------------------------------------------------------- 存之前 / 用之前的核对

def _usable(rule: InboxRule, lex: _Lexicon) -> list:
    """这一条在这台电脑上用不用得上：清单对不对得上、过不过闸。返回问题（空 = 用得上）。"""
    problems: list = []
    spec = lex.specs.get(rule.item)
    if spec is None:
        problems.append(f"这台电脑的收件清单里没有「{_label(rule.item, lex)}」这一项")
        return problems
    for ctrl, opts in rule.conds:
        dep = lex.specs.get(ctrl)
        if dep is None or dep.kind != "choice":
            problems.append(f"这台电脑的收件清单里没有「{_label(ctrl, lex)}」这一道单选题")
            continue
        off = [o for o in opts if o not in dep.options]
        if off:
            problems.append(f"这台电脑的收件清单里「{dep.label}」没有「{'、'.join(off)}」这个选项")
    if rule.action == EXCUSE:
        ok, why = can_relax(rule.item, lex.specs, lex.settings)
        if not ok:
            problems.append(f"{why}，不能写「{ACTION_ZH[EXCUSE]}」")
        elif not rule.customers and not rule.conds:
            kids = controlled(lex.specs, rule.item)
            if is_drawing(spec):
                problems.append(f"「{spec.label}」是图纸，规则里没写客户也没写条件")
            elif kids:
                names = "、".join(s.label for s in kids)
                problems.append(f"「{spec.label}」决定着「{names}」问不问，规则里没写客户也没写条件")
    return problems


def looks_inbox(page) -> bool:
    """这一页带不带收件规则的任一样记号（适用是收件核对、正文首行是标记、命中词里有记号）——**不看类型**：
    写入口要连「适用：收件核对、类型却不是规矩」这种也拦下来，`model.is_inbox_rule` 只认规矩。"""
    feature = str(getattr(page, "feature", "") or "")
    return (feature == INBOX_FEATURE
            or first_line(getattr(page, "body", "")).startswith(INBOX_MARK)
            or INBOX_SENTINEL in tuple(getattr(page, "match_terms", ()) or ()))


def check_page(page, specs=None, settings: dict | None = None, *, lex: _Lexicon | None = None) -> list:
    """这一页若是收件规则，句式与列值对不对。返回问题（空 = 能存）；不带收件规则记号的页一律回空。
    **不管开关**——store 写入口用 `write_problems`（开关 + 这一道），编辑区「程序读到的」那一行可以单用它。"""
    if not looks_inbox(page):
        return []
    feature = str(getattr(page, "feature", "") or "")
    problems: list = []
    if str(getattr(page, "kind", "") or "") != RULE_KIND:
        problems.append("收件规则的「类型」只能是规矩")
    if feature != INBOX_FEATURE:
        problems.append(f"正文是收件规则，「适用」却是「{FEATURE_ZH.get(feature, feature)}」")
    if str(getattr(page, "owner", "") or ""):
        problems.append("收件规则只能是公司共享的，不能归个人")
    if str(getattr(page, "customer", "") or "").strip():
        problems.append("收件规则的客户写在正文「客户：」那一行，「客户」那一格要空着")
    if (str(getattr(page, "layout", "") or "any") not in ("", "any")
            or str(getattr(page, "stage", "") or "global") not in ("", "global")
            or str(getattr(page, "doc_kind", "") or "")):
        problems.append("收件规则的「版式」「阶段」「单据」只能是缺省的")
    from bll.inbox import custom_items

    if custom_items.is_item_body(getattr(page, "body", "")):
        # 收件检查项（2026-10-14）：列值同收件规则（上面那几道），正文是另一种句式
        return problems + custom_items.check_page(page, custom_items.lexicon(settings))
    lex = lex if lex is not None else _lexicon(specs, settings)
    rule, bad = _parse(getattr(page, "body", ""), lex)
    problems.extend(bad)
    if rule is not None:
        problems.extend(_usable(rule, lex))
    return problems


def write_problems(page, specs=None, settings: dict | None = None, *, switch: bool | None = None) -> list:
    """store 写入口（新增、修改、确认）一次问完：不带收件规则记号的页回空；开关关着只回 `SWITCH_OFF_SAID` 那一句
    （拍板第 4 条：关着时存不进收件规则，只说事实）；开着回 `check_page` 的问题。判据只此一处。"""
    if not looks_inbox(page):
        return []
    from bll.inbox import custom_items

    on = switch_on() if switch is None else bool(switch)
    if not on and not custom_items.is_item_body(getattr(page, "body", "")):
        return [SWITCH_OFF_SAID]          # 收件检查项不受这个开关管（2026-10-14，`custom_items` 文件头）
    return check_page(page, specs, settings)


def unknown_customers(rule: InboxRule, conn) -> list:
    """规则里写的客户名，在客户资料和订单（任务单、文件、沟通记录）里都找不到的那几个（保存时点名用，评审第 4 条）。
    读不出就当都找得到（不拦人，也不编一句假话）。"""
    out: list = []
    try:
        from bll.store import customer_overview

        for name in rule.customers:
            if not customer_overview.resolve_customer(conn, name):
                out.append(name)
    except Exception:  # noqa: BLE001
        return []
    return out


# ---------------------------------------------------------------- 读库

#: 进程里上一次读成的那一份（按库分）：{库: Policy}。界面线程与后台线程都读写，所以加锁（评审第 18 条）
_LAST: dict = {}
_LAST_LOCK = threading.Lock()


def _db_key(conn) -> str:
    """连的是哪个库（不含口令）。认不出就用一个固定名。"""
    try:
        from bll.store import dbapi

        if dbapi.is_mysql(conn):
            return f"mysql:{conn.host}/{conn.database}/{conn.prefix}"
        row = conn.execute("PRAGMA database_list").fetchone()
        return f"sqlite:{row[2]}" if row is not None else "sqlite:"
    except Exception:  # noqa: BLE001
        return "default"


def reset_cache() -> None:
    """丢掉进程里上一次读成的那几份（测试用）。"""
    with _LAST_LOCK:
        _LAST.clear()


def _read_pages(conn) -> list:
    """库里的收件规则：公司共享、待确认或已确认（2026-10-09 起在规则中心：生效的那一版、等审的那一版各一行），
    并且 feature=inbox 或正文 / 命中词带标记。**单独查、不设行数上限**（不走列表那 500 行）。读不出就抛，`load` 兜。"""
    from bll.rules import store

    rules = store.load_rules(conn, owners=[""])
    pages = [p for r in rules for p in store.entries_of(r) if p.status in ("pending", "confirmed")]
    return [p for p in pages if is_inbox_rule(p)]


def _version(pages: list) -> str:
    """已确认的收件规则（公司共享的）按（编号, 改动时间, 正文, 适用）排好取 sha1；一条都没有 = 空串。"""
    keys = sorted((int(p.db_id or 0), str(p.updated_at or ""), str(p.body or ""), str(p.feature or ""))
                  for p in pages
                  if p.status == "confirmed" and not str(p.owner or "") and is_inbox_rule(p))
    if not keys:
        return ""
    return hashlib.sha1(json.dumps(keys, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def _rule_of(page: Page, lex: _Lexicon) -> tuple:
    """库里的一行 → (InboxRule 或 None, [没用上的原因])。"""
    if page.feature != INBOX_FEATURE:
        # 被老版编辑器强转过（正文还是收件规则，「适用」成了都适用）：宁可多报缺，不用
        return None, [f"「适用」被改成了「{FEATURE_ZH.get(page.feature, page.feature)}」"]
    rule, bad = _parse(page.body, lex)
    if rule is None:
        return None, bad
    rule = replace(rule, page_id=page.db_id, title=page.title, status=page.status,
                   by=page.updated_by, at=page.updated_at)
    problems = _usable(rule, lex)
    return (None if problems else rule), problems


def build(pages: list, specs=None, settings: dict | None = None) -> Policy:
    """几行收件规则 → 一份 Policy（`load` 读完库调它；测试也直接喂页）。"""
    from bll.inbox import custom_items

    lex = _lexicon(specs, settings)
    pol = Policy(enabled=True, version=_version(pages))
    # 这家公司停掉的项（连带停掉的也算，2026-10-14 收件检查项）：管它们的收件规则不用、也不说——项都不在清单上了
    part = custom_items.company_part(settings)
    gone = set(part.get("stopped") or []) | set((part.get("followed") or {}).keys())
    base_lex = _lexicon(None, custom_items.base_settings(settings)) if gone else None
    for page in sorted(pages, key=lambda p: int(p.db_id or 0)):
        if not is_inbox_rule(page) or str(page.owner or "") or page.status not in ("pending", "confirmed"):
            continue
        if custom_items.is_item_body(page.body):
            continue                        # 收件检查项另拼（`load` → `custom_items.build_layer`），不是「不算缺」那一类
        if gone:
            raw, _bad = _parse(page.body, base_lex)
            if raw is not None and (raw.item in gone or any(c in gone for c, _o in raw.conds)):
                continue
        rule, problems = _rule_of(page, lex)
        if rule is None:
            if page.status == "confirmed":
                pol.notes.append(f"收件规则「{page.title or page.slug}」（编号 {page.db_id}）没用上："
                                 + "；".join(problems))
            continue
        (pol.rules if page.status == "confirmed" else pol.pending).append(rule)
    return pol


def _when(read_at: str) -> str:
    """「10:30」；不是今天读的写「10-03 10:30」。"""
    text = str(read_at or "")
    try:
        from bll import clock

        today = clock.today_str()
    except Exception:  # noqa: BLE001
        today = ""
    if len(text) >= 16:
        return text[11:16] if text[:10] == today else text[5:16]
    return text


def _fallback(key: str, exc: Exception, on: bool = True, base: dict | None = None) -> Policy:
    """读库出错：表不存在不说话；别的错先用这个进程里上一次读成的那一份，说原因与几点读的。
    开关关着时（2026-10-14 起关着也读：收件检查项不受开关管）只留上一次那一份里的检查项，不带规则。"""
    from bll.rules import store
    from bll.store import dbapi

    if store.is_missing_table(exc):
        return Policy(enabled=on, settings=base)
    if not on:
        with _LAST_LOCK:
            last = _LAST.get(key)
            last = last.copy() if last is not None else None
        if last is not None:
            return Policy(enabled=False, layer=last.layer, settings=last.settings)
        return Policy(enabled=False, settings=base)
    if store.is_denied(exc):
        why = store.DENIED_SAID
    elif isinstance(exc, dbapi.DbUnavailable) and str(exc).strip():
        why = str(exc).strip()                      # 它的消息本来就是中文人话
    else:
        _LOG.warning("收件规则没读到：%s: %s", type(exc).__name__, exc)
        why = ""
    head = "收件规则这一次没读到" + (f"：{why.rstrip('。')}" if why else "")
    with _LAST_LOCK:
        last = _LAST.get(key)
        last = last.copy() if last is not None else None
    if last is not None:
        last.notes = [f"{head}，按 {_when(last.read_at)} 读到的那一份判。"] + last.notes
        return last
    return Policy(enabled=True, notes=[f"{head}，按清单原样判。"], settings=base)


def load(conn, specs=None, settings: dict | None = None, *, switch: bool | None = None) -> Policy:
    """这一次判缺用的收件规则与收件检查项。永不抛。

    - 收件规则：开关关着（`switch_on`）一条都不用、一句话都不说；
    - 收件检查项（2026-10-14，`custom_items`）：**开关关着也读**——新加的项、停用的项拼成一层（`Policy.layer`），
      盖在清单上的那一份是 `Policy.settings`，并记进这个进程（`custom_items.remember`），之后 `inbox_settings()` 都带着它。

    `settings`：清单的**底**（模板 + 数据盘那份；给了盖过的那一份也行，取回它记着的底）；不给就现读。
    `specs`：判收件规则用的清单（不给就照盖好的那一份）；`switch`：给了就不读本厂资料（测试、后台一轮只读一次）。"""
    from bll.inbox import custom_items

    on = switch_on() if switch is None else bool(switch)
    base = custom_items.base_settings(settings)
    key = _db_key(conn)
    try:
        pages = _read_pages(conn)
    except Exception as exc:  # noqa: BLE001 - 读不到也不许拖垮收件箱
        return _fallback(key, exc, on, base)
    try:
        layer = custom_items.build_layer(pages, base)
    except Exception:  # noqa: BLE001 - 检查项拼不出来就照清单原样，并说一句
        _LOG.exception("收件检查项解析出错")
        layer = custom_items.Layer(notes=["收件检查项这一次没解析成，按清单原样判。"])
    eff = custom_items.apply(base, layer)
    custom_items.remember(layer)
    if on:
        try:
            pol = build(pages, specs, eff)
        except Exception:  # noqa: BLE001 - 解析出错就当没有规则，并说一句
            _LOG.exception("收件规则解析出错")
            pol = Policy(enabled=True, notes=["收件规则这一次没解析成，按清单原样判。"])
    else:
        pol = Policy(enabled=False)
    pol.layer = layer
    pol.settings = eff
    pol.notes = list(layer.notes) + list(pol.notes)
    try:
        from bll import clock

        pol.read_at = clock.now_str()
    except Exception:  # noqa: BLE001
        pol.read_at = ""
    with _LAST_LOCK:
        _LAST[key] = pol.copy()
    return pol


# ---------------------------------------------------------------- 客户

def customer_names(data, items=None, *, conn=None, match=None) -> tuple:
    """这一单的客户都叫什么：订单客户名、它的标准名与别名（`evidence.load` 已经查好的 `canonical_customer`）、
    已着落的「客户名称」那一项的值（合同需方、任务单客户、人填的），再加上它们各自的别名（给了 `conn` 才查）。
    归一后去重，保留第一次的写法。比的时候**精确相等**（同 `customer_overview.match_names` 的口径）。

    `match`：查别名用的那一个函数（`evidence.CustomerNames.match`：这一轮客户表只扫一趟，判据逐字同
    `match_names`）；不给就照旧 `customer_overview.match_names(conn, …)`，每个名字一趟库。"""
    out: dict = {}

    def add(name) -> None:
        text = str(name or "").strip()
        key = norm_text(text)
        if key and key not in out:
            out[key] = text

    order = getattr(data, "order", None) or {}
    canon = getattr(data, "canonical_customer", None) or {}
    add(order.get("customer"))
    for k, v in canon.items():
        add(k)
        add(v)
    settled: list = []
    for r in items or []:
        if r.spec.key == "customer" and r.status in SETTLED:
            settled += [e.value for e in r.evidences if e.kind in (RECEIVED, MANUAL)]
    for value in settled:
        add(value)
        add(canon.get(value))
        if conn is not None:
            try:
                if match is None:
                    from bll.store import customer_overview

                    got = customer_overview.match_names(conn, str(value))
                else:
                    got = match(str(value))
                for name in got:
                    add(name)
            except Exception:  # noqa: BLE001 - 别名查不出只是少几个写法
                pass
    return tuple(out.values())


def _names_map(names) -> dict:
    if isinstance(names, dict):
        names = list(names.values()) + list(names.keys())
    out: dict = {}
    for n in names or ():
        text = str(n or "").strip()
        key = norm_text(text)
        if key and key not in out:
            out[key] = text
    return out


def _customer_hit(rule: InboxRule, names: dict) -> bool:
    return any(norm_text(c) in names for c in rule.customers)


def _near_miss(rule: InboxRule, names: dict):
    """规则里的客户名与这一单的客户名一边包含另一边、却不相等：(规则里的写法, 这一单的写法)；没有回 None。"""
    for c in rule.customers:
        ck = norm_text(c)
        for nk, shown in names.items():
            if ck and nk and ck != nk and (ck in nk or nk in ck):
                return c, shown
    return None


# ---------------------------------------------------------------- 判

def _cond_one(dep: ItemResult | None, opts, spec: ItemSpec, ctrl: str) -> tuple:
    """一条条件：(MET / UNMET / UNKNOWN, 悬停里的一句)。"""
    if dep is None:
        return UNKNOWN, ""
    if dep.status == NOT_NEEDED:
        return UNMET, ""
    if dep.status not in SETTLED and dep.status != PARTIAL:
        return UNKNOWN, ""                          # 没收到 / 待定 / 可推断 / 有冲突
    vals = list(dep.values)
    if not vals:
        return UNKNOWN, ""
    if dep.spec.kind == "choice" and any(v not in dep.spec.options for v in vals):
        return UNKNOWN, ""                          # 对不上问卷选项：不知道它是哪一种
    wanted = (spec.when or {}).get(ctrl)
    if wanted:
        vals = [v for v in vals if v in wanted]     # 只看触发这一项的那几组（评审第 2 条）
        if not vals:
            return UNKNOWN, ""
    if any(v not in opts for v in vals):
        return UNMET, ""
    if dep.status == PARTIAL:
        said = f"：{dep.note}" if dep.note else ""
        return MET, f"「{dep.spec.label}」没收齐{said}，按读出的几组算"
    return MET, ""


def condition_state(rule: InboxRule, spec: ItemSpec, by_key: dict) -> tuple:
    """一条规则的条件在这一单上成不成立：(MET / UNMET / UNKNOWN, 等的是哪几项（名字）, 悬停里的话)。
    几条之间是「并且」：有一条不成立就不成立；没有不成立的、有先不知道的就是先不知道。"""
    state = MET
    waiting: list = []
    notes: list = []
    for ctrl, opts in rule.conds:
        dep = by_key.get(ctrl)
        st, note = _cond_one(dep, opts, spec, ctrl)
        if st == UNMET:
            return UNMET, [], []
        if st == UNKNOWN:
            state = UNKNOWN
            waiting.append(dep.spec.label if dep is not None else ctrl)
        if note:
            notes.append(note)
    return state, waiting, notes


def _verdict(action: str, status: str) -> str:
    """一条规则对这一项现在的状态怎么说：excuse / require / ""（不表态）。"""
    if action == REQUIRE:
        return "require"
    if action == EXCUSE:
        return "excuse"
    if action == PARTIAL_OK:
        return "excuse" if status == PARTIAL else ""
    return ""


def _drawing_parent(spec: ItemSpec, by_key: dict):
    """图纸项的父项已着落为触发它的值（「是（附图纸）」）：(父项, 那几个值)；不是图纸项或没着落回 None。"""
    if not is_drawing(spec):
        return None
    for ctrl, wanted in (spec.when or {}).items():
        dep = by_key.get(ctrl)
        if dep is not None and dep.status in SETTLED:
            hit = [v for v in dep.values if v in wanted]
            if hit:
                return dep, hit
    return None


def _confirmed_by(rule: InboxRule) -> str:
    bits = [f"编号 {rule.page_id}"] if rule.page_id is not None else []
    who = " ".join(x for x in (str(rule.by or "").strip(), str(rule.at or "")[:10]) if x)
    if who:
        bits.append(f"{who} 确认")
    return f"（{'，'.join(bits)}）" if bits else ""


@dataclass
class _Judged:
    outcome: str = ""                              # "" = 规则不表态 / excuse / require
    deciding: list = field(default_factory=list)   # 定了它的那几条
    waiting: list = field(default_factory=list)    # [(规则, 等的是哪几项)]
    pending: list = field(default_factory=list)    # 对得上、待审核的
    hover: list = field(default_factory=list)
    clash: list = field(default_factory=list)      # 同一档说法相反的那几条（说明组）


def _judge(r: ItemResult, rules: list, pending: list, by_key: dict, names: dict) -> _Judged:
    out = _Judged()
    label = r.spec.label
    cands: list = []                               # (规则, 结论, 条件状态, 等的项, 悬停)
    for rule in rules:
        v = _verdict(rule.action, r.status)
        if not v:
            continue
        if rule.customers and not _customer_hit(rule, names):
            near = _near_miss(rule, names)
            if near:
                out.hover.append(f"规则「{rule.name}」只管「{near[0]}」，这一单客户写的是「{near[1]}」")
            continue
        if v == "excuse":
            parent = _drawing_parent(r.spec, by_key)
            if parent is not None:
                dep, hit = parent
                out.hover.append(f"「{dep.spec.label}」已经定了{'、'.join(hit)}，"
                                 f"规则「{rule.name}」对「{label}」不生效")
                continue
        state, waiting, notes = condition_state(rule, r.spec, by_key)
        if state == UNMET:
            continue
        cands.append((rule, v, state, waiting, notes))
    for rule in pending:
        if not _verdict(rule.action, r.status) or (rule.customers and not _customer_hit(rule, names)):
            continue
        state, _w, _n = condition_state(rule, r.spec, by_key)
        if state != UNMET:
            out.pending.append(rule)
    if not cands:
        return out
    veto = False                                   # 更具体（或同档）的规则还不知道、而它可能判「算缺」
    for rank in sorted({c[0].rank for c in cands}, reverse=True):
        tier = [c for c in cands if c[0].rank == rank]
        unknown = [c for c in tier if c[2] == UNKNOWN]
        met = [c for c in tier if c[2] == MET]
        out.waiting += [(c[0], c[3]) for c in unknown]
        if any(c[1] == "require" for c in unknown):
            veto = True
        if not met:
            continue
        verdicts = {c[1] for c in met}
        if "require" in verdicts:
            out.outcome = "require"
            out.deciding = [c[0] for c in met if c[1] == "require"]
            if "excuse" in verdicts:
                out.clash = [c[0] for c in met]
        elif not veto:
            out.outcome = "excuse"
            out.deciding = [c[0] for c in met]
        for c in met:
            if c[0] in out.deciding:
                out.hover += c[4]
        break
    return out


def _who(cell: dict) -> str:
    """「账号 2026-10-04 10:30」：那一格是谁、几点写的（同 `checklist._answer_source` 的取法）。"""
    who = str(cell.get("by") or "").split("@")[0]
    at = str(cell.get("at") or "")[:16]
    return " ".join(x for x in (who, at) if x)


def _reset(r: ItemResult) -> None:
    r.required = None
    r.partial_ok = False
    r.excused_kind = ""
    r.excused_by = ""
    r.waived_by = ""
    r.asked_by = ""
    r.rule_ids = ()
    r.pending_rules = ()
    r.waiting_rules = ()
    r.excusable = False
    r.rule_notes = ()


def apply(items: list, policy: Policy | None = None, names=(), answers: dict | None = None,
          settings: dict | None = None) -> list:
    """把收件规则与这一单的人工判断套到 `checklist.resolve` 的结果上：**只改算不算缺**（`ItemResult` 新加的那几格），
    状态、值、证据一个字不动。纯函数、零模型、零查库；同一份输入结论逐字一样，调几遍都一样。

    `policy`：`load` 的结果（不给 = 没有规则，只套人工判断——人工判断不受开关管）；
    `names`：这一单的客户都叫什么（`customer_names`）；`answers`：`answers.load` 的结果；
    `settings`：这台电脑的 inbox 配置（判不得、依赖数的数据盘加严那一截）。
    「这一单不算缺」能判的是**人工判断之前算缺的**那一项：照清单必答的，或者被已确认的「算缺」规则收紧成必答的
    （模板上可不填的项，2026-10-04 复核）——两种都过同一道 `waivable`，过了就压过规则。
    返回进「说明」组的话：读规则时没用上的那几条（`policy.notes`），加上这一单上的（同一档说法相反、
    这一单标的不算缺没用上）。"""
    settings = _settings(settings)
    policy = policy if policy is not None else Policy()
    answers = answers or {}
    specs = [r.spec for r in items]
    by_key = {r.spec.key: r for r in items}
    names_map = _names_map(names)
    rules_by: dict = {}
    for rule in policy.rules:
        rules_by.setdefault(rule.item, []).append(rule)
    pending_by: dict = {}
    for rule in policy.pending:
        pending_by.setdefault(rule.item, []).append(rule)
    notes: list = list(policy.notes)
    for r in items:
        _reset(r)
        key, label = r.spec.key, r.spec.label
        open_ = r.status in (MISSING, PARTIAL)
        judged = _judge(r, rules_by.get(key, []), pending_by.get(key, []), by_key, names_map) if open_ else None
        # 人工判断之前这一项算不算缺：照清单，**或者已确认的规则判了「算缺」**（2026-10-04 复核：模板上可不填的项
        # 被「算缺」规则收紧成必答之后，原先只看清单，这一单标的「不算缺」静默不生效，提示条却说已标、菜单还留着
        # 「不算缺…」——同先后「这一单标了不算缺 > 已确认的规则」相反）
        before = open_ and (bool(r.spec.required) or (judged is not None and judged.outcome == "require"))
        cell = answers.get(key) if isinstance(answers.get(key), dict) else {}
        mode = str(cell.get("mode") or "")
        hover: list = []
        manual = False
        if mode == ASK:
            r.asked_by = _who(cell) or "人工"
            hover.append(f"这一单定了要问（{r.asked_by}）")
            if open_:
                r.required, r.partial_ok = True, False
                manual = True
        elif mode == WAIVE:
            r.waived_by = _who(cell) or "人工"
            why = str(cell.get("why") or "").strip()
            tail = f"：{why}" if why else ""
            if before:
                ok, half, reason = waivable(r, specs, settings)
                if ok:
                    if half:
                        r.partial_ok = True                # 判得的只是「没收齐」那一半
                    else:
                        r.required = False
                    r.excused_kind = "manual"
                    who = str(cell.get("by") or "").split("@")[0]
                    r.excused_by = f"人工（{who}）" if who else "人工"
                    hover.append(f"不算缺：这一单人工（{r.waived_by}）{tail}")
                    manual = True
                else:
                    notes.append(f"「{label}」这一单标的不算缺没用上：{reason}")
                    hover.append(f"这一单标过不算缺（{r.waived_by}），没用上：{reason}")
            else:
                hover.append(f"这一单标过不算缺（{r.waived_by}）{tail}")
        if judged is not None:
            hover += judged.hover
            r.rule_ids = tuple(x.page_id for x in judged.deciding if x.page_id is not None)
            r.pending_rules = tuple((x.page_id, x.name) for x in judged.pending)
            r.waiting_rules = tuple((x.page_id, x.name, "、".join(w)) for x, w in judged.waiting)
            for x, w in judged.waiting:
                hover.append(f"规则「{x.name}」要等「{'、'.join(w)}」定下来")
            if judged.clash:
                said = "、".join(f"「{x.name}」{ACTION_ZH.get(x.action, '')}" for x in judged.clash)
                notes.append(f"「{label}」有两条收件规则说法不一样（{said}），按算缺判")
                hover.append(f"收件规则说法不一样（{said}），按算缺判")
            if judged.outcome and manual:
                for x in judged.deciding:
                    hover.append(f"按规则「{x.name}」本来{ACTION_ZH.get(x.action, '')}{_confirmed_by(x)}")
            elif judged.outcome == "require":
                r.required, r.partial_ok = True, False
                for x in judged.deciding:
                    hover.append(f"{ACTION_ZH[REQUIRE]}：按规则「{x.name}」{_confirmed_by(x)}")
                    if x.reason:
                        hover.append(f"理由：{x.reason}")
            elif judged.outcome == "excuse":
                for x in judged.deciding:
                    hover.append(f"{ACTION_ZH[EXCUSE]}：按规则「{x.name}」{_confirmed_by(x)}")
                    if x.reason:
                        hover.append(f"理由：{x.reason}")
                if before:
                    if any(x.action == EXCUSE for x in judged.deciding):
                        r.required = False
                    else:
                        r.partial_ok = True
                    r.excused_kind = "rule"
                    r.excused_by = "按规则" + "、".join(f"「{x.name}」" for x in judged.deciding)
            for x in judged.pending:
                hover.append(f"待审核：规则「{x.name}」（编号 {x.page_id}）")
        r.rule_notes = tuple(dict.fromkeys(hover))
        r.excusable = r.counts_as_missing and not r.asked_by and waivable(r, specs, settings)[0]
    return list(dict.fromkeys(notes))


# ---------------------------------------------------------------- 审核：程序查出来的冲突与重复

def _co_occur(a: InboxRule, b: InboxRule) -> bool:
    """两条规则可不可能套在同一单上：客户有交集（或都不限），同一个控制项的选项有交集。"""
    ca = {norm_text(c) for c in a.customers}
    cb = {norm_text(c) for c in b.customers}
    if ca and cb and not (ca & cb):
        return False
    da, db = dict(a.conds), dict(b.conds)
    return all(set(da[c]) & set(db[c]) for c in set(da) & set(db))


_OPPOSITE = ({EXCUSE, REQUIRE}, {PARTIAL_OK, REQUIRE})


def _clash(a: InboxRule, b: InboxRule) -> tuple:
    """(冲突类型, 一句话)；不冲突回 ("", "")。三种：同槽位同处理 = 重复；同槽位不同处理 = 矛盾
    （「不算缺」对「没收齐不算缺」前者包含后者，算重复）；不同槽位、同样具体、可能同时成立、说法相反 = 矛盾。"""
    if a.item != b.item:
        return "", ""
    za, zb = ACTION_ZH.get(a.action, a.action), ACTION_ZH.get(b.action, b.action)
    if a.slot == b.slot:
        if a.action == b.action:
            return "重复", f"「{a.name}」和「{b.name}」管的是同一项、同一个范围，处理都是{za}"
        if {a.action, b.action} == {EXCUSE, PARTIAL_OK}:
            return "重复", (f"「{a.name}」和「{b.name}」管的是同一项、同一个范围，一条写{za}、一条写{zb}，"
                           f"{ACTION_ZH[EXCUSE]}已经包含{ACTION_ZH[PARTIAL_OK]}")
        return "矛盾", f"「{a.name}」和「{b.name}」管的是同一项、同一个范围，一条写{za}、一条写{zb}"
    if a.rank == b.rank and {a.action, b.action} in _OPPOSITE and _co_occur(a, b):
        return "矛盾", f"「{a.name}」和「{b.name}」同样具体、可能套在同一单上，一条写{za}、一条写{zb}"
    return "", ""


@dataclass
class Conflict:
    """程序查出来的一对收件规则冲突（「AI 规矩」页签冲突列、确认闸用）。2026-10-09 从 `bll/knowledge/conflicts.py`
    搬来：那个模块随旧的 AI 查冲突删了，收件规则之间的冲突一直是程序查、不问模型。"""

    new_id: str        # 待确认那一条的编号（`ver:N`；确认闸里是 `cand:N`）
    old_id: str        # 和它冲突的那一条
    kind: str          # 矛盾 / 重复
    why: str           # 程序拼的那一句
    by: str = "program"


def review_conflicts(pending: list, existing: list, specs=None, settings: dict | None = None) -> list:
    """程序查出来的收件规则冲突（零模型、谁打开都算，`Conflict.by="program"`）：重复 / 矛盾，见 `_clash`。
    `pending` / `existing`：待确认的那几行、已有的那几行；只看其中公司库里、公司共享的收件规则，
    句式坏了的不在这里说（那是「没用上」，`load` 说）。两条都待确认的，「新的」那一格放编号大的。永不抛。"""
    try:
        lex = _lexicon(specs, settings)
        rows: list = []
        seen: set = set()
        for p in list(pending or []) + list(existing or []):
            if (p.db_id is None or p.id in seen or not is_inbox_rule(p) or str(p.owner or "")
                    or p.status not in ("pending", "confirmed")):
                continue
            seen.add(p.id)
            rule, _bad = _parse(p.body, lex)
            if rule is not None:
                rows.append((p, replace(rule, page_id=p.db_id, title=p.title, status=p.status)))
        rows.sort(key=lambda pr: int(pr[0].db_id))
        out: list = []
        for i, (pa, a) in enumerate(rows):
            for pb, b in rows[i + 1:]:
                kind, why = _clash(a, b)
                if not kind:
                    continue
                new, old = (pa, pb) if (pa.status == "pending" and pb.status != "pending") else (pb, pa)
                out.append(Conflict(new.id, old.id, kind, why, by="program"))
        return out
    except Exception:  # noqa: BLE001 - 程序查不出来就当没有，不拖垮列表
        _LOG.exception("程序查收件规则冲突出错")
        return []


def find_same(policy: Policy, rule: InboxRule) -> tuple:
    """交一条之前看一眼：(同一项同一范围、处理也一样的那几条, 同一项同一范围、说法相反的那几条)。
    已确认的与待确认的都看。「不算缺」对「没收齐不算缺」两样都不算（前者包含后者，交上去由审核的人二选一）。"""
    same: list = []
    opposite: list = []
    for r in list(policy.rules) + list(policy.pending):
        if r.slot != rule.slot:
            continue
        if r.action == rule.action:
            same.append(r)
        elif {r.action, rule.action} in _OPPOSITE:
            opposite.append(r)
    return same, opposite


# ---------------------------------------------------------------- 交之前当场试一遍（「不算缺」小窗，2026-10-04）
#
# 评审第 2 条：「中空 60 行 + 钢化单片 15 行」的单上，按「加工是中空」写的规则对不跟着加工走的项套不上——
# 连交出它的那一单也套不上，而小窗缺省勾着「这一单也先不算缺」，人工那一格把这一单盖住了，提议的人看不出规则本身
# 套不上，下一张同类单照样报缺。所以交之前拿草拟的那一条对这一单与资源页列着的单当场跑一遍 `apply`（同一份判据，
# 不另写一份），把「套得上 / 套不上：为什么」「这次核对过的另外 N 单里能套上 M 单」摆给人看（数据）。

#: 试跑时给草拟那一条的编号（库里的编号都是正数，`rule_ids` 里认得出是它）
_TRIAL_ID = -1


def _trigger_values(dep: ItemResult, spec: ItemSpec, ctrl: str) -> list:
    """控制项里真拿来比的那几个值：条件里的控制项正好是这一项 when 的控制项时，只看触发这一项的那几组（同 `_cond_one`）。"""
    vals = list(dep.values)
    wanted = (spec.when or {}).get(ctrl)
    return [v for v in vals if v in wanted] if wanted else vals


def _unknown_why(dep: ItemResult, spec: ItemSpec, ctrl: str) -> str:
    """条件「先不知道」的那一句（控制项的状态、对不上问卷选项……）。"""
    name = dep.spec.label
    if dep.status not in SETTLED and dep.status != PARTIAL:
        return f"「{name}」{checklist.STATUS_ZH.get(dep.status, dep.status)}，要等它定下来"
    vals = list(dep.values)
    off = [v for v in vals if dep.spec.kind == "choice" and v not in dep.spec.options]
    if off:
        return f"「{name}」写的「{'、'.join(off)}」对不上问卷选项"
    if not vals or not _trigger_values(dep, spec, ctrl):
        return f"「{name}」还没有能比的值，要等它定下来"
    return f"要等「{name}」定下来"


def _trial_why(rule: InboxRule, r: ItemResult, by_key: dict, names: dict) -> str:
    """`trial` 套不上时的那一句：照 `_judge` 的先后一样一样看（处理、客户、图纸的父项、条件）。"""
    label = r.spec.label
    verdict = _verdict(rule.action, r.status)
    if not verdict:
        return f"「{label}」一点没收到，{ACTION_ZH.get(rule.action, rule.action)}管不着"
    if rule.customers and not _customer_hit(rule, names):
        near = _near_miss(rule, names)
        if near:
            return f"规则只管「{near[0]}」，这一单客户写的是「{near[1]}」"
        shown = "、".join(list(names.values())[:2])
        return f"这一单客户是「{shown}」" if shown else "这一单没有客户名"
    if verdict == "excuse":
        parent = _drawing_parent(r.spec, by_key)
        if parent is not None:
            dep, hit = parent
            return f"「{dep.spec.label}」已经定了{'、'.join(hit)}，图纸要附"
    for ctrl, opts in rule.conds:
        dep = by_key.get(ctrl)
        state, _note = _cond_one(dep, opts, r.spec, ctrl)
        if state == MET:
            continue
        if dep is None:
            return f"这一单的收件清单里没有「{ctrl}」这一项"
        if state == UNMET:
            if dep.status == NOT_NEEDED:
                return f"「{dep.spec.label}」这一单不用问"
            off = [v for v in _trigger_values(dep, r.spec, ctrl) if v not in opts]
            return f"「{dep.spec.label}」里还有{'、'.join(off)}" if off else f"「{dep.spec.label}」不在条件里"
        return _unknown_why(dep, r.spec, ctrl)
    return "规则没定下这一项"


def trial(rule: InboxRule, items: list, names=(), settings: dict | None = None) -> tuple:
    """草拟的一条规则（还没交）在一单上套不套得上：(True / False / None, 说法)。
    - True：套得上（这一项会按它判），说法空着；
    - False：套不上，说法是原因（「「加工」里还有钢化单片」「「加工」没收到，要等它定下来」「这一单客户是「…」」……）；
    - None：这一项在这一单上不是没收到 / 没收齐（或清单里没有它），规则本来就不碰它，说法是它现在的样子。
    **只看这一条自己**：这一单的人工判断、库里别的规则都不算——问的是「这条规则的范围套不套得上」。
    在副本上跑 `apply`（同一份判据），`items` 一格不动；纯函数、零查库。`names` 同 `apply`（`customer_names`）。"""
    target = next((r for r in items or [] if r.spec.key == rule.item), None)
    if target is None:
        return None, f"这一单的收件清单里没有「{rule.item}」这一项"
    if target.status not in (MISSING, PARTIAL):
        return None, f"这一单「{target.spec.label}」{checklist.STATUS_ZH.get(target.status, target.status)}"
    settings = _settings(settings)
    copies = [replace(r) for r in items]
    probe = replace(rule, page_id=_TRIAL_ID, status="confirmed")
    apply(copies, Policy(rules=[probe], enabled=True), names, {}, settings)
    mine = next(r for r in copies if r.spec.key == rule.item)
    if _TRIAL_ID in mine.rule_ids:
        return True, ""
    return False, _trial_why(probe, mine, {r.spec.key: r for r in copies}, _names_map(names))


def trial_lines(rule: InboxRule, mine: tuple, others=(), settings: dict | None = None) -> list:
    """「不算缺」小窗里摆的试跑结果（数据，一行一句）：
    - 「这一单套得上」/「这一单套不上：…」；
    - 「这次核对过的另外 N 单里，「封胶」没收到或没收齐的 K 单，能套上 M 单」（资源页列着、而且这次打开程序以来
      核对过的另外那几单——结论只在内存里，没核对过的单拿不到结论，不算进 N；原先写「列着的另外 N 单」，
      列着 250 单、核对过 30 单时就成了「另外 30 单」，2026-10-04 复核改成实话）。
    `mine` = (这一单的 items, 客户名)；`others` = [(items, 客户名), …]，不含这一单（调用方挑）。"""
    settings = _settings(settings)
    items, names = mine
    ok, why = trial(rule, items, names, settings)
    lines = ["这一单套得上" if ok else (f"这一单套不上：{why}" if ok is False else why)]
    others = list(others or [])
    if others:
        label = next((r.spec.label for r in items or [] if r.spec.key == rule.item), rule.item)
        open_n = hit_n = 0
        for its, nm in others:
            got, _why = trial(rule, its, nm, settings)
            if got is None:
                continue
            open_n += 1
            hit_n += 1 if got else 0
        if open_n:
            lines.append(f"这次核对过的另外 {len(others)} 单里，「{label}」没收到或没收齐的 {open_n} 单，能套上 {hit_n} 单")
        else:
            lines.append(f"这次核对过的另外 {len(others)} 单里，「{label}」没有一单是没收到或没收齐")
    return lines


__all__ = [
    "HEADER", "EXCUSE", "PARTIAL_OK", "REQUIRE", "ACTION_ZH", "FIELDS", "WAIVE", "ASK", "NEVER", "MAX_DEPENDENTS",
    "SWITCH_OFF_SAID", "MET", "UNMET", "UNKNOWN", "InboxRule", "Policy", "switch_on", "never_keys",
    "max_dependents", "class_keys", "dependents", "controlled", "is_drawing", "can_relax", "waivable", "lexicon",
    "parse_body", "format_body", "skeleton", "title_for", "readout", "PROPOSAL_HEAD", "proposal_line", "make_page",
    "looks_inbox", "check_page", "write_problems",
    "unknown_customers", "build",
    "load", "reset_cache", "customer_names", "condition_state", "apply", "review_conflicts", "find_same",
    "trial", "trial_lines",
]
