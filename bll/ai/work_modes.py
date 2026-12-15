"""明言AI 的工作模式（2026-10-16 用户：「把总结规则做成ai会话的一个既定模式，以后会有更多的工作模式，所以你要把
这个模式的开关设置成一个"模式切换"的按钮，按下以后会有工作模式的列表，以及创建工作模式」）。

一个工作模式 = 一个对话怎么干活：叫什么、给模型的几句指令、一开始就开着哪几组工具、要不要全程用强模型。

- **随程序发的八个**（`builtins()`）：普通对话（normal）、总结规则（rule_learn）、填设备参数（plant，2026-11-15）、
  知识库引导（kb_guide，2026-11-22）、知识库维护（kb_maintain，2026-11-24）、价目表维护（price_maintain，2026-12-06）、
  维护模式（maintenance，要维护口令）、订单助手（order_flow，2026-12-12）。
  **订单助手**（2026-12-12 用户第 3 条：订单助手里要有一种「Claude Code 那样」的工作模式——程序定步骤的先后、一次问一题、
  几个选项最多一个推荐、「其他」自己写，进文件夹就自动进）：一单一个对话，进订单文件夹时程序替人开（`ChatActivity.enter_order_flow`），
  对话的任务（`bll/agent/tasks`，kind = order_flow）记着是哪一单；问的那一题摆在卡上（`bll/order_assist/flow.py`），人点了哪一个
  记成一行「订单助手：…」进这个对话（模型看得见）。一开始只开「订单与出单」一组（`ORDER_FLOW_GROUPS`）、不全程用强模型；
  **不摆在「模式切换」里**（`WorkMode.in_menu`：没有哪一单就没有这个模式可言），只给用得了订单助手的人
  （`bll/order_assist/settings.usable`）。指令写在「## 工作模式：order_flow」那一节（读不到用 `ORDER_FLOW_FALLBACK`）。
  **价目表维护**（2026-12-06 用户：「现在条目太多，需要有搜索条目的功能，更好的是配ai助手专门帮忙维护」；拍板：报价页
  「价目表」那一段页头一颗「AI 维护」，打开右半边明言AI 进这个模式）：一开始只开「报价与价目表」一组（`PRICE_MAINTAIN_GROUPS`）、
  全程强模型、不替人发话；指令写在「## 工作模式：price_maintain」那一节（读不到用 `PRICE_MAINTAIN_FALLBACK`）。
  **只给岗位用得了价目表那一段、又有「维护价格」的人**（`price_maintain_allowed`；价钱一律 fail closed：判不出按没有——
  与知识库那几样「判不出照旧摆」相反）；凡是写价目表的（含新增）都先弹确认卡。
  填设备参数的指令写在「## 工作模式：plant」那一节（读不到用 `PLANT_FALLBACK`），知识库引导的写在「## 工作模式：kb_guide」
  （读不到用 `KB_GUIDE_FALLBACK`），知识库维护的写在「## 工作模式：kb_maintain」（读不到用 `KB_MAINTAIN_FALLBACK`）。
  **知识库维护**（2026-11-24 用户：「公司知识库需要有一个独立的ai对话窗口做维护，可以直接从知识库进入，和明言助手共享历史和
  模型，其实就是明言助手的知识库维护模式，纯粹为了方便用户使用」；拍板「右半边、另加新模式」）：同一个对话历史、同一份模型路由，
  一开始就开着知识库与规则、知识库引导、用户记忆三组；**不替人发话**（他是来改东西的，先听他说要干什么），改已有的、删除、
  让规则生效照旧过确认卡与权限。老的「维护模式」（要口令）照旧留着。
  总结规则的指令写在 `config/prompt_chat.md` 的「## 工作模式：rule_learn」那一节（`chat_service.split_prompt` 把它
  拆出来，只在这个模式下发给模型）；那一节读不到（数据盘上的覆盖文件是老的）时用 `RULE_LEARN_FALLBACK`。
  维护模式那一句照旧在 `chat_service.build_system_prompt_ex` 里（口令、按全册挑规则那两件也照旧）。
- **人自己建的**（「创建工作模式…」）：存在 `form_drafts` 那张表，一个模式一行：`form_key = "chat-mode:<随机串>"`、
  `order_id` 空、`title` = 名字、`values_json` = {owner, instructions, groups, strong, updated_by}——零 DDL。
  **为什么不放公司知识那张表**（用户记忆、规则样本都在那儿）：老版本的「公司知识」页签与参考资料检索不认得新类型，
  会把这几行当知识页摆出来、检索时还会把指令当资料交给模型；`form_drafts` 老版本只按自己认得的 form_key 读，
  看不见这几行。前缀里不用下划线：MySQL 的 LIKE 把 `_` 当通配。
  `owner` 是登录名 =「我自己」的（只有本人看得见、用得上），空 =「公司共享」的。
- **对话记着自己是哪个模式**：`chat_sessions.mode`（本来就有的那一列）= normal / rule_learn / maintenance /
  custom:<form_drafts 的编号>。老版本只认 maintenance，别的一律当普通对话——新写进去的值不会让老版本多出任何权限。
  人建的模式删了，或者是别人的「我自己」（对话列表不分人），那个对话照普通对话答（`resolve`）。
- **权限**：「我自己」的要登录、自己的自己管；「公司共享」的建、改、删要「维护 AI 规则」（指令和 AI 规则一样是发给
  模型的话）。
- 名字与指令的长短上限在 `config/ai_routing.yaml` 的 `work_modes` 段（铁律 4），代码层同缺省（`DEFAULTS`，
  老机器上的那份 yaml 没有这一段）。

这里说出去的话（存没存上、为什么没存）会印在对话页与「改助手」那扇窗上：只说结果与原因（铁律 12）。

**助手（2026-12-15 用户：「现在的明言大脑里没法由用户自己创造一个符合自己工作流的agent，虽然确实有模式创建，但是没有ai指引，
对用户来讲有门槛，现在系统性构建一套"agent创建"的0学习成本的模式。」）**：人建的工作模式在界面上改叫「助手」（只改显示的字，
键、`custom:<编号>` 一个不动）。拍过的四条：叫「助手」；「创建…」换成明言AI 带着建（随程序发的「创建助手」`agent_build`，
`in_menu=False`，由「模式切换」里的「创建助手…」、常用工具栏开），表单只留在「改助手」里；问的时候带可点的选项
（常驻工具 `ask_choices`）；还要能自己跑（`bll/agent/autorun.py`）。
- 一个助手多存三格：`when`（一句话：什么时候该用它——模型照它提议启用，`offer_note`）、`examples`（建的时候看过的样本文件编号）、
  `built_from`（在哪个对话里建的）。**改的时候没给的格照留**（`save` 先读旧的再合并：表单只改它摆出来的那几格，
  原先整份重写会把以后多存的格冲掉）。
- 模型原先看不到人建了哪几个助手（`assistant_offer` 只写着 custom:<编号>），说到相关的事提不了：`offer_note` 每一轮摆在历史之后。
- 人建助手发给模型的头一行由程序写：它的做法照人写的，但铁律照旧、写操作照旧过确认卡（指令是 AI 写、人点头存下的，
  不许它盖过代码里的闸）。
纯 bll、零 Qt。
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass

from bll import clock, errtext

_LOG = logging.getLogger(__name__)

NORMAL = "normal"
RULE_LEARN = "rule_learn"
#: 2026-11-15「填设备参数」：明言AI 照设备参数表一项一项问，答案记进公司知识（`bll/ai/plant_tools.py`）
PLANT = "plant"
#: 2026-11-22「知识库引导」：明言AI 照资料类目清单一类一类问厂里有没有、把文件放进对的地方（`bll/ai/kb_guide_tools.py`）
KB_GUIDE = "kb_guide"
#: 2026-11-24「知识库维护」：从知识库页进来，在右半边明言AI 里整理、改好知识库里已有的东西（见文件头）
KB_MAINTAIN = "kb_maintain"
#: 2026-12-06「价目表维护」：从报价页「价目表」那一段进来，在右半边明言AI 里找条目、改价钱、整理价目表（见文件头）
PRICE_MAINTAIN = "price_maintain"
MAINTENANCE = "maintenance"
#: 2026-12-12「订单助手」：进订单文件夹时程序一题一题问（`bll/order_assist/flow.py`），对话照这一单接着办（见文件头）
ORDER_FLOW = "order_flow"
#: 2026-12-15「创建助手」：明言AI 一题一题问清他要它干什么，自己写指令、挑工具、存成一个助手（见文件头「助手」）
AGENT_BUILD = "agent_build"
#: 人建的模式在 chat_sessions.mode 里的写法：custom:<form_drafts 的编号>
CUSTOM_PREFIX = "custom:"
#: 人建的模式在 form_drafts 里的 form_key 前缀（见文件头：不许有下划线）
FORM_PREFIX = "chat-mode:"

#: 名字、指令、「什么时候用」的长短上限（`config/ai_routing.yaml` 的 `work_modes` 段，代码层同缺省）
DEFAULTS = {"name_max": 12, "instructions_max": 2000, "when_max": 60}
#: `offer_note` 最多摆几个人建助手、每个「什么时候用」截到几个字
OFFER_NOTE_MAX = 20
OFFER_WHEN_CHARS = 60

#: 「总结规则」模式的指令，提示词文件里那一节读不到时用（数据盘上老的覆盖文件没有「## 工作模式：rule_learn」那一节）
RULE_LEARN_FALLBACK = ("本对话是「总结规则」：用户会放进一单的原件和员工开的那份单据（常常还有明言大脑转出的那份），"
                       "要你照员工的写法总结出 AI 规则。「规则学习」「知识库与规则」「文件转换与表格」三组一开始就开着，"
                       "照「规则学习」那一组的用法一步步做。")

#: 「总结规则」一开始就开着的组。「文件转换与表格」（2026-10-16 真千问跑出来的）：原件多半是扫描件，要先 convert_file
#: 抄成文字、员工那份 Excel 要 excel_read 细看——不开着的话第一件事就是 open_tools 绕一轮，工具表一变后面那几次调用
#: 整段丢前缀缓存（百炼把工具表排在系统提示前面，见 `tool_groups.carry_turns` 那条实测）
RULE_LEARN_GROUPS = ("rule_learn", "knowledge", "files")

#: 「填设备参数」的指令，提示词文件里「## 工作模式：plant」那一节读不到时用
PLANT_FALLBACK = ("本对话是「填设备参数」：照设备参数表（plant_params）一项一项问厂里的人，回答用 plant_answer 记进公司知识，"
                  "AI收件箱的工艺审核按它判一单能不能做、要不要外协。先问第一批，一次问两三题；说不清的不记、不替他估；"
                  "问完念一遍请他确认，再用 plant_backtest 拿做完的单子回测。")
#: 「填设备参数」一开始就开着的组
PLANT_GROUPS = ("plant",)

#: 「知识库引导」的指令，提示词文件里「## 工作模式：kb_guide」那一节读不到时用
KB_GUIDE_FALLBACK = ("本对话是「知识库引导」：照资料类目清单（kb_guide_status）一类一类问厂里有没有这类资料，"
                     "有文件的请他拖进对话、用 kb_guide_put 放进那一类，没有成文的问几句、整理成一页记下，"
                     "厂里没有或以后再说的用 kb_guide_mark 记。先问第一批，一次只问一两类；不放知识库的东西照清单说该放哪儿。")
#: 「知识库引导」一开始就开着的组
KB_GUIDE_GROUPS = ("kb_guide",)
#: 「知识库引导」新开的对话叫什么、替人发的头一句（知识库页「引导录入」、常用工具栏「知识库引导」用；电脑版与网页版同一份）
KB_GUIDE_TITLE = "知识库引导"
KB_GUIDE_OPENING = "带我把知识库建起来：先看看现在有了什么、还缺什么，再一类一类问我。"

#: 「知识库维护」的指令，提示词文件里「## 工作模式：kb_maintain」那一节读不到时用
KB_MAINTAIN_FALLBACK = ("本对话是「知识库维护」：帮他整理、改好知识库里已有的东西（公司知识、行业通识、AI 规矩、归一词典、用户记忆）。"
                        "「知识库与规则」「知识库引导」「用户记忆」三组一开始就开着。他没说要干什么时先看一眼待确认的、没放进文件夹的，"
                        "用两三句话说有哪几样要处理、问先弄哪一样；照他说的改，改已有的、删除、让规则生效照旧弹确认卡，没有权限的只能交成提议。")
#: 「知识库维护」一开始就开着的组
KB_MAINTAIN_GROUPS = ("knowledge", "kb_guide", "memory")
#: 「知识库维护」的名字（模式切换、常用工具栏、新开的对话；电脑版与网页版同一份）
KB_MAINTAIN_TITLE = "知识库维护"

#: 「价目表维护」的指令，提示词文件里「## 工作模式：price_maintain」那一节读不到时用
PRICE_MAINTAIN_FALLBACK = ("本对话是「价目表维护」：帮他找条目、改价钱、整理流动价格、加工费、约定价与本厂参数。"
                           "「报价与价目表」那一组一开始就开着。动手之前用 price_search 找出那一条、看清现在多少；"
                           "数只照他说的或调价通知上写的填，没说的格不补、不换算；同一批改动一次交完，"
                           "每一处都要他在确认卡上定了才算数。")
#: 「价目表维护」一开始就开着的组（读调价通知用常驻的 read_file；截图通知多绕一轮 open_tools，不为它每次多带一组）
PRICE_MAINTAIN_GROUPS = ("pricing",)
#: 「价目表维护」的名字（模式切换、常用工具栏、新开的对话；电脑版与网页版同一份）
PRICE_MAINTAIN_TITLE = "价目表维护"

#: 「订单助手」的指令，提示词文件里「## 工作模式：order_flow」那一节读不到时用
ORDER_FLOW_FALLBACK = ("本对话是「订单助手」：程序照 查缺补漏、定疑惑项、信息收集完全、出合同、已制合同、录进 ERP 的先后"
                       "一次问他一题，题摆在对话上面那张卡上；他在卡上点了哪一个，对话里多一行「订单助手：…」，那是他自己定的。"
                       "他打字回答某一项时用 inbox_answer 照他的原话交；几份资料说法不一样的那几项不替他挑；"
                       "放进已制合同、录进 ERP 只在他明说时发起。")
#: 「订单助手」一开始就开着的组
ORDER_FLOW_GROUPS = ("orders",)
#: 「订单助手」的名字（对话列表上的前缀；与卡片同名）
ORDER_FLOW_TITLE = "订单助手"

#: 「创建助手」的指令，提示词文件里「## 工作模式：agent_build」那一节读不到时用
AGENT_BUILD_FALLBACK = ("本对话是「创建助手」：带他把自己天天做的一件活建成一个助手。「助手」那一组一开始就开着，用法照那一组的："
                        "一次只问一件事、能列出几个答案的用 ask_choices 摆出来让他点，要一份他平常处理的文件看一眼；"
                        "指令由你照他的话写，念给他听时只说三四句人话，他说对了再 agent_save。")
#: 「创建助手」一开始就开着的组
AGENT_BUILD_GROUPS = ("agents",)
#: 「创建助手」的名字（对话列表上的前缀、模式切换里那一项「创建助手…」、常用工具栏；电脑版与网页版同一份）
AGENT_BUILD_TITLE = "创建助手"
#: 「创建助手」新开的对话替人发的头一句
AGENT_BUILD_OPENING = "我想建一个帮我干活的助手，你来问我。"


@dataclass(frozen=True)
class WorkMode:
    key: str
    name: str
    instructions: str = ""
    groups: tuple = ()
    strong: bool = False
    #: 人建的：登录名 =「我自己」的，空 =「公司共享」的；随程序发的恒空
    owner: str = ""
    #: 人建的那一行在 form_drafts 里的编号；随程序发的是 None
    db_id: int | None = None
    updated_by: str = ""
    #: 摆不摆在「模式切换」的列表里（2026-12-12：「订单助手」由进文件夹那一下开，列表里不摆；对话列表上的名字照摆）
    in_menu: bool = True
    #: 人建的（2026-12-15 助手）：一句话，什么时候该用它（模型照它提议启用）
    when: str = ""
    #: 人建的：建的时候看过的样本文件编号
    examples: tuple = ()
    #: 人建的：在哪个对话里建的（对话编号；没有是 None）
    built_from: int | None = None

    @property
    def builtin(self) -> bool:
        return self.db_id is None


def builtins() -> list[WorkMode]:
    """随程序发的九个，按菜单里的先后（「订单助手」「创建助手」排在最后、不摆进列表）。"""
    from bll.ai.tools import MAINTENANCE_GROUPS

    return [WorkMode(NORMAL, "普通对话"),
            WorkMode(RULE_LEARN, "总结规则", groups=RULE_LEARN_GROUPS, strong=True),
            WorkMode(PLANT, "填设备参数", groups=PLANT_GROUPS, strong=True),
            WorkMode(KB_GUIDE, KB_GUIDE_TITLE, groups=KB_GUIDE_GROUPS, strong=True),
            WorkMode(KB_MAINTAIN, KB_MAINTAIN_TITLE, groups=KB_MAINTAIN_GROUPS, strong=True),
            WorkMode(PRICE_MAINTAIN, PRICE_MAINTAIN_TITLE, groups=PRICE_MAINTAIN_GROUPS, strong=True),
            WorkMode(MAINTENANCE, "维护模式", groups=tuple(MAINTENANCE_GROUPS)),
            WorkMode(ORDER_FLOW, ORDER_FLOW_TITLE, groups=ORDER_FLOW_GROUPS, in_menu=False),
            WorkMode(AGENT_BUILD, AGENT_BUILD_TITLE, groups=AGENT_BUILD_GROUPS, strong=True, in_menu=False)]


def settings() -> dict:
    """`ai_routing.yaml` 的 `work_modes` 段，缺的格按 `DEFAULTS`；写坏了的格也按缺省。"""
    out = dict(DEFAULTS)
    try:
        from bll.config import load_ai_routing_config

        raw = (load_ai_routing_config() or {}).get("work_modes") or {}
    except Exception:  # noqa: BLE001 - 配置读不出就按缺省
        raw = {}
    if isinstance(raw, dict):
        for key, (lo, hi) in (("name_max", (2, 40)), ("instructions_max", (100, 20000)), ("when_max", (10, 200))):
            try:
                out[key] = max(lo, min(hi, int(raw.get(key, out[key]))))
            except (TypeError, ValueError):
                pass
    return out


# ---------------------------------------------------------------- 是谁、能干什么

def who() -> str:
    """登录名；单机 / 没登录 = 空串（这时没有「我自己」的模式）。"""
    from bll.knowledge.sources import current_owner_name

    return current_owner_name()


def _proposer() -> str:
    from bll.knowledge.sources import current_proposer_label

    return current_proposer_label()


def can_share() -> bool:
    """能不能建 / 改 / 删「公司共享」的工作模式（「维护 AI 规则」；单机全有）。"""
    from bll.auth import caps

    return caps.has(caps.RULES_EDIT)


def can_create() -> bool:
    return bool(who()) or can_share()


def can_change(mode: WorkMode, me: str | None = None) -> bool:
    """这个人能不能改 / 删这一个。随程序发的谁都不能。"""
    if mode.builtin:
        return False
    if mode.owner:
        me = who() if me is None else me
        return bool(me) and mode.owner == me
    return can_share()


# ---------------------------------------------------------------- 键

def normalize_key(key) -> str:
    """认得的模式写法原样回去，认不得的一律当普通对话。"""
    text = str(key or "").strip()
    if text in (NORMAL, RULE_LEARN, PLANT, KB_GUIDE, KB_MAINTAIN, PRICE_MAINTAIN, MAINTENANCE, ORDER_FLOW, AGENT_BUILD):
        return text
    if re.fullmatch(r"custom:\d+", text):
        return text
    return NORMAL


def custom_key(db_id: int) -> str:
    return f"{CUSTOM_PREFIX}{int(db_id)}"


def custom_id(key) -> int | None:
    text = str(key or "").strip()
    if not re.fullmatch(r"custom:\d+", text):
        return None
    return int(text[len(CUSTOM_PREFIX):])


def _fold(text) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).casefold()


# ---------------------------------------------------------------- 读

def _from_row(row) -> WorkMode | None:
    get = (lambda k: row[k]) if not isinstance(row, dict) else row.get
    try:
        data = json.loads(get("values_json") or "{}")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    from bll.ai.tools import TOOL_GROUPS

    groups = tuple(g for g in TOOL_GROUPS if g in set(str(x) for x in (data.get("groups") or [])))
    db_id = int(get("id"))
    return WorkMode(key=custom_key(db_id), name=str(get("title") or "").strip() or f"助手 {db_id}",
                    instructions=str(data.get("instructions") or "").strip(), groups=groups,
                    strong=bool(data.get("strong")), owner=str(data.get("owner") or "").strip(),
                    db_id=db_id, updated_by=str(data.get("updated_by") or ""),
                    when=str(data.get("when") or "").strip(), examples=_file_ids(data.get("examples")),
                    built_from=_int_or_none(data.get("built_from")))


def _file_ids(raw) -> tuple:
    """样本文件编号：认得出的正整数，去重保序，最多 20 个。"""
    out: list[int] = []
    for x in (raw if isinstance(raw, (list, tuple)) else ()):
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in out:
            out.append(n)
    return tuple(out[:20])


def _int_or_none(raw) -> int | None:
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _old_values(conn, db_id: int) -> dict:
    """改的时候那一行现在存着的 values_json（读不出回空字典）。"""
    try:
        rows = _rows(conn, db_id)
        data = json.loads(rows[0]["values_json"] or "{}") if rows else {}
    except Exception:  # noqa: BLE001 - 读不出就当没有旧格
        return {}
    return data if isinstance(data, dict) else {}


def _rows(conn, db_id: int | None = None) -> list:
    sql = "SELECT id, title, values_json FROM form_drafts WHERE form_key LIKE ?"
    params: list = [FORM_PREFIX + "%"]
    if db_id is not None:
        sql += " AND id = ?"
        params.append(int(db_id))
    return conn.execute(sql + " ORDER BY id", tuple(params)).fetchall()


def find(conn, db_id: int) -> WorkMode | None:
    """按编号取一个人建的模式（不看是谁的）。取不到 / 读不出回 None。"""
    try:
        rows = _rows(conn, db_id)
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("工作模式：读第 %s 个没成：%s: %s", db_id, type(exc).__name__, exc)
        return None
    return _from_row(rows[0]) if rows else None


def load_custom(conn, owner: str | None = None) -> tuple[list[WorkMode], str]:
    """这个人看得见的人建模式：公司共享的在前、自己的在后，各按建的先后。回 (模式, 读不出来时那一句)。"""
    me = who() if owner is None else owner
    try:
        rows = _rows(conn)
    except Exception as exc:  # noqa: BLE001
        return [], f"自己建的助手读不出来：{errtext.said(exc)}"
    shared, mine = [], []
    for row in rows:
        mode = _from_row(row)
        if mode is None:
            continue
        if not mode.owner:
            shared.append(mode)
        elif me and mode.owner == me:
            mine.append(mode)
    return shared + mine, ""


def _shown_builtins() -> list[WorkMode]:
    """随程序发的那几个里这个人能用的：看不到 AI 规则的人（2026-11-01，`bll/auth/limits.can_view_rules`）没有「总结规则」；
    岗位用不了「AI 规矩」的（2026-11-02，`bll/auth/features` 的 `kb.skills`）也没有——两道任一不过就不摆。"""
    from bll.auth import features, limits

    try:
        rules_ok = limits.can_view_rules() and features.allowed("kb.skills")
    except Exception:  # noqa: BLE001 - 判不出来就当看得见
        rules_ok = True
    try:
        # 「填设备参数」的答案记进公司知识、「知识库引导」往知识库里放资料：看不到公司知识库、岗位用不了知识库的人
        # 不摆（2026-11-15、2026-11-22；判据同 `kb_guide_allowed`）
        page_ok = features.allowed("kb")
        kb_ok = not limits.has("kb.hidden") and page_ok
    except Exception:  # noqa: BLE001
        page_ok = kb_ok = True
    # 「知识库维护」（2026-11-24）管的是公司知识与 AI 规则两样：岗位用得了知识库那一页、两样里看得到一样就摆
    maintain_ok = page_ok and (kb_ok or rules_ok)
    price_ok = _price_maintain_ok()
    flow_ok = order_flow_allowed()
    build_ok = _agent_build_ok()
    return [m for m in builtins() if (rules_ok or m.key != RULE_LEARN) and (kb_ok or m.key not in (PLANT, KB_GUIDE))
            and (maintain_ok or m.key != KB_MAINTAIN) and (price_ok or m.key != PRICE_MAINTAIN)
            and (flow_ok or m.key != ORDER_FLOW) and (build_ok or m.key != AGENT_BUILD)]


def _agent_build_ok() -> bool:
    """「创建助手」（2026-12-15）摆不摆：岗位用得了「模式切换」、又建得了助手（登录着，或有「维护 AI 规则」）。
    外协人员没有明言AI。判不出按建不了（`can_create` 自己判不出也是没有）。"""
    try:
        from bll.auth import features, limits

        if limits.is_outsourcer():
            return False
        return bool(features.allowed("chat.modes") and can_create())
    except Exception:  # noqa: BLE001
        return False


def agent_build_allowed() -> bool:
    """这个人能不能用「创建助手」（模式切换里「创建助手…」、常用工具栏那一样、`assistant_offer` 同一个判据）。"""
    return _agent_build_ok()


def agent_build_refusal() -> str:
    """用不了「创建助手」时那一句（结果，不指路）；能用回空串。"""
    if agent_build_allowed():
        return ""
    from bll.auth import features

    try:
        if not features.allowed("chat.modes"):
            return features.hidden_said("chat.modes") + "。"
    except Exception:  # noqa: BLE001
        pass
    return "没登录，建不了助手。"


def order_flow_allowed() -> bool:
    """「订单助手」那种对话这个人用不用得了（`bll/order_assist/settings.usable`：不是外协人员、没关、岗位用得了明言AI 与「订单助手」）。
    用不了时打开一个老的订单助手对话照普通对话答。"""
    try:
        from bll.order_assist import settings as assist_settings

        return assist_settings.usable()
    except Exception:  # noqa: BLE001
        return False


def _price_maintain_ok() -> bool:
    """「价目表维护」（2026-12-06）摆不摆：岗位用得了报价页「价目表」那一段、又有「维护价格」。
    **判不出按没有**（价钱一律 fail closed，同 `books.can_edit_prices`）。"""
    try:
        from bll.auth import features
        from bll.pricing import books

        return bool(features.allowed("pricing.prices") and books.can_edit_prices())
    except Exception:  # noqa: BLE001 - 判不出来按没有
        return False


def kb_guide_allowed() -> bool:
    """这个人能不能用「知识库引导」（知识库页的「引导录入」、常用工具栏那一样、模式切换里那一项同一个判据）：
    看得到公司知识库、岗位用得了知识库那一页。判不出来照旧摆着。"""
    return any(m.key == KB_GUIDE for m in _shown_builtins())


def kb_guide_refusal() -> str:
    """用不了「知识库引导」时那一句（结果，不指路）；能用回空串。"""
    if kb_guide_allowed():
        return ""
    from bll.auth import features, limits

    try:
        if limits.has("kb.hidden"):
            return limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] + "。"
    except Exception:  # noqa: BLE001
        pass
    return features.hidden_said("kb") + "。"


def kb_maintain_allowed() -> bool:
    """这个人能不能用「知识库维护」（知识库页的「AI 维护」、常用工具栏那一样、模式切换里那一项同一个判据）。"""
    return any(m.key == KB_MAINTAIN for m in _shown_builtins())


def kb_maintain_refusal() -> str:
    """用不了「知识库维护」时那一句（结果，不指路）；能用回空串。"""
    if kb_maintain_allowed():
        return ""
    from bll.auth import features, limits

    try:
        if features.allowed("kb") and limits.has("kb.hidden"):
            return limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] + "。"
    except Exception:  # noqa: BLE001
        pass
    return features.hidden_said("kb") + "。"


def price_maintain_allowed() -> bool:
    """这个人能不能用「价目表维护」（报价页「价目表」那一段的「AI 维护」、常用工具栏那一样、模式切换里那一项同一个判据）。"""
    return _price_maintain_ok()


def price_maintain_refusal() -> str:
    """用不了「价目表维护」时那一句（结果，不指路）；能用回空串。"""
    if price_maintain_allowed():
        return ""
    from bll.auth import caps, features

    try:
        if not features.allowed("pricing.prices"):
            return features.hidden_said("pricing.prices") + "。"
    except Exception:  # noqa: BLE001 - 岗位判不出就照没有「维护价格」说
        pass
    return caps.denied_said(caps.PRICE_EDIT) + "。"


def kb_guide_session_title() -> str:
    """「知识库引导」「知识库维护」新开的那个对话叫什么：当天的日期（列表里前面本来就摆着模式的名字，「知识库引导 · 11月22日」）。"""
    now = clock.now()
    return f"{now.month}月{now.day}日"


def available(conn, owner: str | None = None) -> tuple[list[WorkMode], str]:
    """菜单里摆的：随程序发的那几个里这个人能用的（`_shown_builtins`）+ 这个人看得见的人建模式。
    `conn` 是 None 时只回随程序发的。"""
    if conn is None:
        return _shown_builtins(), ""
    custom, why = load_custom(conn, owner)
    return _shown_builtins() + custom, why


def resolve(conn, key, *, owner: str | None = None) -> WorkMode:
    """这个对话照哪个模式答：认得的随程序发的照它；人建的要还在、而且这个人看得见，不然照普通对话。"""
    key = normalize_key(key)
    table = builtins()
    shown = {m.key for m in _shown_builtins()}
    for mode in table:
        if mode.key == key:
            # 看不到 AI 规则的人打开一个老的「总结规则」对话：照普通对话答（那一组工具他本来就用不了）
            return mode if mode.key in shown else table[0]
    db_id = custom_id(key)
    if db_id is not None and conn is not None:
        mode = find(conn, db_id)
        me = who() if owner is None else owner
        if mode is not None and (not mode.owner or (me and mode.owner == me)):
            return mode
    return table[0]


# ---------------------------------------------------------------- 发给模型的那一段

def prompt_block(mode: WorkMode, guides: dict | None = None) -> str:
    """接在这个对话第一条 system 末尾的那一段（普通对话、维护模式回空——维护模式那一句另有）。"""
    if mode.key in (NORMAL, MAINTENANCE):
        return ""
    text = mode.instructions
    if mode.key == RULE_LEARN:
        text = str((guides or {}).get(RULE_LEARN) or "").strip() or RULE_LEARN_FALLBACK
    elif mode.key == PLANT:
        text = str((guides or {}).get(PLANT) or "").strip() or PLANT_FALLBACK
    elif mode.key == KB_GUIDE:
        text = str((guides or {}).get(KB_GUIDE) or "").strip() or KB_GUIDE_FALLBACK
    elif mode.key == KB_MAINTAIN:
        text = str((guides or {}).get(KB_MAINTAIN) or "").strip() or KB_MAINTAIN_FALLBACK
    elif mode.key == PRICE_MAINTAIN:
        text = str((guides or {}).get(PRICE_MAINTAIN) or "").strip() or PRICE_MAINTAIN_FALLBACK
    elif mode.key == ORDER_FLOW:
        text = str((guides or {}).get(ORDER_FLOW) or "").strip() or ORDER_FLOW_FALLBACK
    elif mode.key == AGENT_BUILD:
        text = str((guides or {}).get(AGENT_BUILD) or "").strip() or AGENT_BUILD_FALLBACK
    if not mode.builtin:
        # 人建的助手（2026-12-15）：头一行程序写——它的做法照人写的，铁律与确认卡照旧（见文件头「助手」）
        head = (f"【本对话的助手：{mode.name}（{mode.key}）】这是用户自己建的助手，下面是它的做法；上面的铁律照旧，"
                f"写操作照旧过确认卡。用户要改它的做法时打开「助手」那一组，用 agent_save（assistant 写 {mode.key}）改这一个。")
        return f"{head}\n{text}" if text else head
    head = f"【本对话的工作模式：{mode.name}】"
    return f"{head}\n{text}" if text else head


def offer_note(conn, owner: str | None = None) -> str:
    """这个人看得见的人建助手，一行一个「名字（custom:N）：什么时候用」——每一轮摆在历史之后（不进第一条、不打断前缀缓存），
    模型照它提议启用（`assistant_offer`）。没有人建的、读不出、岗位用不了「模式切换」都回空串（一个字不多发）。"""
    try:
        from bll.auth import features

        if not features.allowed("chat.modes"):
            return ""
    except Exception:  # noqa: BLE001 - 判不出照旧摆
        pass
    custom, why = load_custom(conn, owner)
    if why or not custom:
        return ""
    lines = ["【他能用的助手】（用户自己建的；他说的事对得上哪一个、眼前这个对话又不是它时，用 assistant_offer 摆启用卡，"
             "assistant 写括号里那个键）"]
    for mode in custom[:OFFER_NOTE_MAX]:
        when = " ".join(mode.when.split())
        if len(when) > OFFER_WHEN_CHARS:
            when = when[:OFFER_WHEN_CHARS - 1] + "…"
        lines.append(f"- {mode.name}（{mode.key}）：{when or '没写什么时候用'}")
    if len(custom) > OFFER_NOTE_MAX:
        lines.append(f"另有 {len(custom) - OFFER_NOTE_MAX} 个没列。")
    return "\n".join(lines)


def strong_reason(mode: WorkMode) -> str:
    """要全程用强模型时，分流日志里写的那个原因；不要回空。维护模式照 ai_routing.yaml 的 heavy_in_maintenance 走。"""
    if mode.strong and mode.key != MAINTENANCE:
        return f"「{mode.name}」模式"
    return ""


# ---------------------------------------------------------------- 写

def _clean_name(name) -> str:
    return re.sub(r"\s+", " ", str(name or "")).strip()


def save(conn, *, name, instructions: str = "", groups=(), strong: bool = False, shared: bool = False,
         db_id: int | None = None, when: str | None = None, examples=None,
         built_from: int | None = None) -> tuple[bool, str, WorkMode | None]:
    """建一个（`db_id` 空）或改一个人建的助手。回 (成没成, 那一句, 存下的助手)。

    改的时候归属不变（「我自己」的还是自己的，「公司共享」的还是共享的），`shared` 不看。
    `when` / `examples` / `built_from`（2026-12-15）给 None = 改的时候照留旧的、建的时候空着；
    values_json 里这一版不认得的格（以后多存的）改的时候也照留（见文件头「助手」）。"""
    from bll.auth import caps
    from bll.ai.tools import TOOL_GROUPS

    conf = settings()
    name = _clean_name(name)
    text = str(instructions or "").strip()
    wanted = [str(g).strip() for g in (groups or ()) if str(g).strip()]
    unknown = [g for g in wanted if g not in TOOL_GROUPS]
    if unknown:
        return False, "没有这几组工具：" + "、".join(unknown) + "，没存。", None
    picked = tuple(g for g in TOOL_GROUPS if g in set(wanted))
    if not name:
        return False, "名称是空的，没存。", None
    if len(name) > conf["name_max"]:
        return False, f"名称最多 {conf['name_max']} 个字，没存。", None
    if not text and not picked:
        return False, "指令和打开的工具都是空的，没存。", None
    if len(text) > conf["instructions_max"]:
        return False, f"指令最多 {conf['instructions_max']} 个字，没存。", None
    when_text = None if when is None else " ".join(str(when).split())
    if when_text is not None and len(when_text) > conf["when_max"]:
        return False, f"「什么时候用」最多 {conf['when_max']} 个字，没存。", None
    me = who()
    old_values: dict = {}
    if db_id is None:
        owner = "" if shared else me
        if not shared and not me:
            return False, "没登录，存不了只给自己用的助手。", None
        if shared:
            ok, why = caps.check(caps.RULES_EDIT)
            if not ok:
                return False, f"{why}，公司共享的助手没存。", None
        verb = "已存下"
    else:
        old = find(conn, db_id)
        if old is None:
            return False, "没有这个助手了，没改。", None
        if not can_change(old, me):
            return False, _denied(old), None
        owner = old.owner
        verb = "已改好"
        old_values = _old_values(conn, db_id)
    custom, why = load_custom(conn, me)
    if why:
        return False, why, None
    taken = {_fold(m.name) for m in builtins()} | {_fold(m.name) for m in custom if m.db_id != db_id}
    if _fold(name) in taken:
        return False, f"已经有叫「{name}」的助手了，没存。", None
    data = dict(old_values)
    data.update({"owner": owner, "instructions": text, "groups": list(picked), "strong": bool(strong),
                 "updated_by": _proposer()})
    if when_text is not None:
        data["when"] = when_text
    if examples is not None:
        data["examples"] = list(_file_ids(examples))
    if built_from is not None:
        data["built_from"] = _int_or_none(built_from)
    values = json.dumps(data, ensure_ascii=False)
    now = clock.now_str()
    try:
        if db_id is None:
            cur = conn.execute(
                "INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at) VALUES(?,?,?,?,?)",
                (FORM_PREFIX + uuid.uuid4().hex[:16], None, name, values, now))
            new_id = int(cur.lastrowid)
        else:
            conn.execute("UPDATE form_drafts SET title = ?, values_json = ?, updated_at = ? WHERE id = ?"
                         " AND form_key LIKE ?", (name, values, now, int(db_id), FORM_PREFIX + "%"))
            new_id = int(db_id)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, f"助手「{name}」没存上：{errtext.said(exc)}", None
    mode = WorkMode(key=custom_key(new_id), name=name, instructions=text, groups=picked, strong=bool(strong),
                    owner=owner, db_id=new_id, updated_by=_proposer(), when=str(data.get("when") or ""),
                    examples=_file_ids(data.get("examples")), built_from=_int_or_none(data.get("built_from")))
    return True, f"{verb}助手「{name}」。", mode


def delete(conn, key_or_id) -> str:
    """删一个人建的模式（给 custom:<编号> 或编号）。正在用它的对话之后照普通对话答（`resolve`）。"""
    text = str(key_or_id if key_or_id is not None else "").strip()
    db_id = int(text) if text.isdigit() else custom_id(text)
    if db_id is None:
        return "随程序发的助手删不了。"
    old = find(conn, db_id)
    if old is None:
        return "没有这个助手了。"
    if not can_change(old):
        return _denied(old)
    try:
        conn.execute("DELETE FROM form_drafts WHERE id = ? AND form_key LIKE ?", (db_id, FORM_PREFIX + "%"))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return f"助手「{old.name}」没删成：{errtext.said(exc)}"
    return f"已删除助手「{old.name}」。"


def _denied(mode: WorkMode) -> str:
    if mode.owner:
        return f"「{mode.name}」是别人只给自己用的助手，没动。"
    from bll.auth import caps

    return f"{caps.denied_said(caps.RULES_EDIT)}，公司共享的助手「{mode.name}」没动。"


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - 连接已断 / 测试替身没有这个方法
        pass
