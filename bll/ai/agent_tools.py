"""「助手」那一组工具与常驻的「摆选项」（2026-12-15，见 `bll/ai/work_modes.py` 文件头「助手」）。

用户原话：「现在的明言大脑里没法由用户自己创造一个符合自己工作流的agent，虽然确实有模式创建，但是没有ai指引，对用户来讲有门槛，
现在系统性构建一套"agent创建"的0学习成本的模式。」拍过的四条：叫「助手」；明言AI 带着建（表单只留在「改助手」里）；
问的时候带可点的选项；还要能自己跑。

**模型自己写、程序核**（用户 2026-12-14「死板是最大的问题」）：指令、挑哪几组、起名、「什么时候用」都由模型照人的话写；
程序只做确定性的几件——名字 / 长度 / 重名 / 组认得（`work_modes.save`）、剥 emoji 与箭头、看得见才改得了、写操作过确认卡：
- `agent_catalog`（只读）：这个人的岗位能用的功能组、已有的助手、上限、能不能建公司共享的、能不能自己跑；
- `agent_get`（只读）：一个人建助手的全文与它自己跑的设置；
- `agent_save`（写）：建 / 改。**新建「我自己」的直接做**（只新增一条，铁律 2）；新建公司共享的（存下就对全公司生效）、
  改已有的弹卡，用户这一句要求了的可带 `user_said`（`chat_service._user_asked`）；
- `agent_delete`（删，进 `tools.DELETERS`，恒弹卡）；
- `agent_trigger_set`（写）：设「自己跑」（`bll/agent/autorun.py`）。新设直接做，改与关弹卡；
- `ask_choices`（常驻、只读）：在对话里摆几颗可点的选项（`ui/widgets/choice_card.py`），点一颗 = 那几个字当他的下一句发出去。
纯 bll、零 Qt。
"""

from __future__ import annotations

import json

from bll.ai import work_modes

#: 一次最多摆几个选项、每个最多几个字
CHOICES_MAX = 6
CHOICE_CHARS = 30
QUESTION_CHARS = 80

_TARGET = {"type": "string",
           "description": "哪一个助手：custom:<编号>（【他能用的助手】那一段、agent_catalog 里写着）或它的名字；"
                          "不给 = 眼前这个对话的助手"}

PROPS_GET = {"assistant": _TARGET}

PROPS_SAVE = {
    "assistant": {"type": "string",
                  "description": "改哪一个（custom:<编号> 或名字；改眼前这个对话的助手也要写它的键）。新建不给"},
    "name": {"type": "string", "description": "名字（「X助手」这种，照他的叫法；改的时候不给 = 不改）"},
    "instructions": {"type": "string",
                     "description": "它的做法，照他的话写：这件事是什么、什么时候开始、一步步怎么做（编号）、交出什么、"
                                    "哪几处必须问他、不许做的。只写 agent_catalog 里真有的本事。改的时候给整份新的"},
    "groups": {"type": "array", "items": {"type": "string"},
               "description": "一开始就开着的功能组（agent_catalog 交回的 key），用得到的才开，拿不准的不开"},
    "strong": {"type": "boolean", "description": "全程用强模型（要读图纸、多步核对、写长东西的开）"},
    "when": {"type": "string", "description": "一句话：他说到什么事的时候该用它（给以后提议启用用）"},
    "shared": {"type": "boolean", "description": "同事也要用：存成公司共享的（要「维护 AI 规则」权限）。缺省只给他自己"},
    "example_file_ids": {"type": "array", "items": {"type": "integer"},
                         "description": "建的时候看过的样本文件编号（他拖进来的那几份）"},
}

PROPS_DELETE = {"assistant": {"type": "string", "description": "删哪一个（custom:<编号> 或名字）"}}

PROPS_TRIGGER = {
    "assistant": _TARGET,
    "kind": {"type": "string",
             "description": "daily 每天定时 / weekly 每周几定时 / files 订单文件夹里有新文件进来 / off 不再自己跑"},
    "at": {"type": "string", "description": "几点（HH:MM，北京时间；daily / weekly 要）"},
    "weekdays": {"type": "array", "items": {"type": "integer"}, "description": "weekly：周几（1 = 周一 … 7 = 周日）"},
    "customer": {"type": "string", "description": "files：只看客户名里含这几个字的单（可空）"},
    "doc_kind": {"type": "string", "description": "files：只看这一种单据（料单、合同、图纸…；可空）。"
                                                  "没分类的文件也会交给它，它先看是不是这一种"},
}

PROPS_CHOICES = {
    "question": {"type": "string", "description": "问的那一句（和你这一轮说的那句一样，短）"},
    "options": {"type": "array", "items": {"type": "string"},
                "description": f"2～{CHOICES_MAX} 个答案，每个不超过 {CHOICE_CHARS} 个字，照他的叫法写；"
                               "「其他」不用写（他可以直接打字）"},
}


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _clean(text) -> str:
    """模型写的字剥掉 emoji、箭头与 Markdown 记号（指令会摆在「改助手」那一扇上，也是发给模型的话）。"""
    from bll.ai.sanitize import sanitize_reply

    return sanitize_reply(str(text or "")).strip()


def _groups_said(keys) -> str:
    from bll.ai.tools import group_label

    return "、".join(group_label(k) for k in keys) or "不预先开"


def _target(conn, args: dict, ctx=None) -> tuple[work_modes.WorkMode | None, str]:
    """参数里点名的那个人建助手（看得见的才算）；没点名就是眼前这个对话的助手。回 (助手, 找不到时那一句)。"""
    want = str((args or {}).get("assistant") or "").strip()
    if not want:
        want = str(getattr(ctx, "mode", "") or "")
        if work_modes.custom_id(want) is None:
            return None, "没说是哪一个助手。"
    custom, why = work_modes.load_custom(conn)
    if why:
        return None, why
    if work_modes.custom_id(want) is not None:
        found = next((m for m in custom if m.key == want), None)
    else:
        fold = work_modes._fold(want)                       # noqa: SLF001 - 名字比法只此一份
        found = next((m for m in custom if work_modes._fold(m.name) == fold), None)   # noqa: SLF001
    if found is None:
        return None, f"没有「{want}」这个助手（或者看不见）。"
    return found, ""


# ---------------------------------------------------------------- 只读

def agent_catalog(conn, args: dict, ctx=None) -> str:  # noqa: ARG001
    """建助手之前看一眼：这个人能用的功能组、已有的助手、上限、能不能建共享的、能不能自己跑。"""
    from bll.agent import autorun
    from bll.ai import tools as tools_mod

    conf = work_modes.settings()
    groups = [{"key": k, "名字": tools_mod.TOOL_GROUPS[k][0], "能干什么": tools_mod.TOOL_GROUPS[k][1]}
              for k in tools_mod.allowed_groups() if k != "agents"]
    shipped = [{"名字": m.name, "键": m.key} for m in work_modes._shown_builtins()        # noqa: SLF001
               if m.key not in (work_modes.NORMAL, work_modes.MAINTENANCE, work_modes.AGENT_BUILD)]
    custom, why = work_modes.load_custom(conn)
    me = work_modes.who()
    mine = []
    for m in custom:
        trig = autorun.find(conn, m.key, me) if me else None
        mine.append({"名字": m.name, "键": m.key, "什么时候用": m.when or "（没写）",
                     "归属": "公司共享" if not m.owner else "只给自己", "改得了": work_modes.can_change(m, me),
                     "自己跑": trig.describe() if trig is not None and trig.enabled else "不自己跑"})
    out = {"能用的功能组": groups,
           "常驻就有的": "查库、查订单、查文件、全库找文件、读文件、查国标与资料、联网查、开页面、查软件用法",
           "随程序发的助手": shipped, "人建的助手": mine,
           "上限": {"名字": conf["name_max"], "指令": conf["instructions_max"], "什么时候用": conf["when_max"]},
           "能建公司共享的": work_modes.can_share(), "能建只给自己的": bool(me),
           "能自己跑": autorun.allowed() or autorun.refusal()}
    if why:
        out["人建的助手读不出"] = why
    return _dump(out)


def agent_get(conn, args: dict, ctx=None) -> str:
    """一个人建助手的全文与它自己跑的设置。"""
    from bll.agent import autorun

    mode, why = _target(conn, args, ctx)
    if mode is None:
        return why
    me = work_modes.who()
    trig = autorun.find(conn, mode.key, me) if me else None
    return _dump({"名字": mode.name, "键": mode.key, "什么时候用": mode.when or "（没写）", "做法": mode.instructions,
                  "一开始开着的组": list(mode.groups), "全程强模型": mode.strong,
                  "归属": "公司共享" if not mode.owner else "只给自己", "改得了": work_modes.can_change(mode, me),
                  "样本文件编号": list(mode.examples),
                  "自己跑": trig.describe() if trig is not None and trig.enabled else "不自己跑"})


# ---------------------------------------------------------------- 写：建 / 改

def _save_plan(conn, args: dict, ctx=None) -> tuple[dict | None, work_modes.WorkMode | None, str]:
    """`agent_save` 这一次要存成什么（handler 与 brief 同一份）：回 (交给 work_modes.save 的几格, 改的是哪一个, 做不了时那一句)。
    **改的只认参数里点了名的**（`assistant`）——判弹不弹卡的 `agent_save_asks` 拿不到对话，不许「没点名 = 改眼前这个」
    让一次改动绕过确认卡。"""
    args = args if isinstance(args, dict) else {}
    old = None
    if str(args.get("assistant") or "").strip():
        old, why = _target(conn, args, ctx)
        if old is None:
            return None, None, why
    groups = args.get("groups")
    if groups is not None and not isinstance(groups, (list, tuple)):
        groups = [groups]
    draft = {
        "name": str(args.get("name") or "").strip() or (old.name if old else ""),
        "instructions": _clean(args["instructions"]) if args.get("instructions") is not None
        else (old.instructions if old else ""),
        "groups": [str(g).strip() for g in groups] if groups is not None else (list(old.groups) if old else []),
        "strong": bool(args["strong"]) if args.get("strong") is not None else (old.strong if old else False),
        "when": _clean(args["when"]) if args.get("when") is not None else None,
        "examples": args.get("example_file_ids") if args.get("example_file_ids") is not None else None,
        "shared": bool(args.get("shared")),
    }
    if old is None:
        draft["built_from"] = getattr(ctx, "session_id", None) or None
    return draft, old, ""


def agent_save_asks(conn, args: dict) -> bool:
    """弹不弹确认卡：改已有的、新建公司共享的（存下就对全公司生效）弹；新建只给自己的直接做。"""
    args = args if isinstance(args, dict) else {}
    return bool(str(args.get("assistant") or "").strip()) or bool(args.get("shared"))


def agent_save(conn, args: dict, ctx=None) -> str:
    draft, old, why = _save_plan(conn, args, ctx)
    if draft is None:
        return why + "没存。"
    shared = draft.pop("shared")
    ok, said, saved = work_modes.save(conn, db_id=old.db_id if old else None, shared=shared, **draft)
    if not ok or saved is None:
        return said
    tail = "" if old else f"它的键是 {saved.key}。"
    return f"{said}{tail}"


def brief_agent_save(conn, args: dict, ctx=None):
    """「建助手 / 改助手」那一句（`ToolSpec.brief`）：名字、什么时候用、开哪几组、归属；指令全文进一行（截短、全文悬停）。"""
    from bll.ai.tool_brief import Brief, Row

    draft, old, why = _save_plan(conn, args, ctx)
    if draft is None:
        return Brief(said=f"改助手（{why.rstrip('。')}）。", title="改助手")
    rows = [Row("名字", draft["name"] or "（没给）")]
    if draft.get("when"):
        rows.append(Row("什么时候用", draft["when"]))
    rows.append(Row("做法", draft["instructions"] or "（空）"))
    rows.append(Row("一开始开着", _groups_said(draft["groups"])))
    if draft["strong"]:
        rows.append(Row("全程强模型", "是"))
    if old is not None:
        if old.name != draft["name"]:
            rows.insert(0, Row("原名", old.name))
        return Brief(said=f"改助手「{old.name}」的做法。", rows=tuple(rows), title="改助手")
    owner = "公司共享" if draft["shared"] else "只给自己"
    rows.append(Row("归属", owner))
    return Brief(said=f"建一个助手「{draft['name']}」，{owner}。", rows=tuple(rows), title="建助手")


# ---------------------------------------------------------------- 删

def _named(conn, args: dict) -> tuple[work_modes.WorkMode | None, str]:
    """删只认参数里点了名的那一个（不拿眼前这个对话的助手兜）。"""
    want = str((args or {}).get("assistant") or "").strip()
    if not want:
        return None, "没说是哪一个助手。"
    return _target(conn, {"assistant": want})


def agent_delete(conn, args: dict, ctx=None) -> str:  # noqa: ARG001
    from bll.agent import autorun

    mode, why = _named(conn, args)
    if mode is None:
        return why + "没删。"
    said = work_modes.delete(conn, mode.key)
    if said.startswith("已删除"):
        autorun.turn_off(conn, mode.key)                    # 他给它设的自己跑一起关掉
    return said


def brief_agent_delete(conn, args: dict, ctx=None):  # noqa: ARG001
    from bll.ai.tool_brief import Brief, Row

    mode, why = _named(conn, args)
    if mode is None:
        return Brief(said=f"删除助手（{why.rstrip('。')}）。", title="删除助手")
    return Brief(said=f"删除助手「{mode.name}」，用它的对话以后照普通对话答。",
                 rows=(Row("归属", "公司共享" if not mode.owner else "只给自己"),), title="删除助手")


# ---------------------------------------------------------------- 写：自己跑

def agent_trigger_set_asks(conn, args: dict) -> bool:
    """新设直接做；改已有的、关掉弹卡。判不出（没登录、没给助手）按弹卡。"""
    from bll.agent import autorun

    args = args if isinstance(args, dict) else {}
    if str(args.get("kind") or "").strip().lower() == "off":
        return True
    want = str(args.get("assistant") or "").strip()
    if not want:
        return True                                         # 要看是哪个对话：判不出，问人
    mode, _why = _target(conn, args, None)
    if mode is None:
        return True
    trig = autorun.find(conn, mode.key)
    return trig is not None and trig.enabled


def agent_trigger_set(conn, args: dict, ctx=None) -> str:
    from bll.agent import autorun

    args = args if isinstance(args, dict) else {}
    why = autorun.refusal()
    if why:
        return why + "没设。"
    mode, why = _target(conn, args, ctx)
    if mode is None:
        return why + "没设。"
    if str(args.get("kind") or "").strip().lower() == "off":
        return autorun.turn_off(conn, mode.key)[1]
    _ok, said, _trig = autorun.set_trigger(conn, mode_key=mode.key, name=mode.name, kind=args.get("kind"),
                                           at=args.get("at") or "", weekdays=args.get("weekdays") or (),
                                           customer=args.get("customer") or "", doc_kind=args.get("doc_kind") or "")
    return said


def brief_agent_trigger_set(conn, args: dict, ctx=None):
    from bll.agent import autorun
    from bll.ai.tool_brief import Brief, Row

    args = args if isinstance(args, dict) else {}
    mode, why = _target(conn, args, ctx)
    who = f"「{mode.name}」" if mode is not None else "助手"
    if str(args.get("kind") or "").strip().lower() == "off":
        return Brief(said=f"{who}不再自己跑。", title="关掉自己跑")
    got, bad = autorun.check(args.get("kind"), args.get("at") or "", args.get("weekdays") or (), args.get("doc_kind") or "")
    if got is None:
        return Brief(said=f"给{who}设自己跑（{bad.rstrip('。')}）。", title="设自己跑")
    probe = autorun.Trigger(owner="", mode_key="", kind=got["kind"], at=got["at"], weekdays=got["weekdays"],
                            customer=" ".join(str(args.get("customer") or "").split()), doc_kind=got["doc_kind"])
    old = autorun.find(conn, mode.key) if mode is not None else None
    rows = [Row("怎么跑", probe.describe())]
    if old is not None and old.enabled:
        rows.insert(0, Row("原来", old.describe()))
    return Brief(said=f"让{who}{probe.describe()}自己跑。", rows=tuple(rows), title="设自己跑")


# ---------------------------------------------------------------- 常驻：摆选项

def ask_choices(conn, args: dict, ctx=None) -> str:  # noqa: ARG001
    """在对话里摆几颗可点的选项（点一颗 = 那几个字当他的下一句发出去）。核：2～6 个、每个不超过 30 个字、去重去空。"""
    args = args if isinstance(args, dict) else {}
    raw = args.get("options")
    raw = raw if isinstance(raw, (list, tuple)) else [raw]
    options: list[str] = []
    for item in raw:
        text = " ".join(_clean(item).split())
        if text and text not in options:
            options.append(text[:CHOICE_CHARS])
    if len(options) < 2:
        return "选项不到两个，没有摆。"
    options = options[:CHOICES_MAX]
    question = " ".join(_clean(args.get("question")).split())[:QUESTION_CHARS]
    outputs = getattr(ctx, "outputs", None)
    if outputs is None:
        return "这里摆不了选项。"
    outputs.append({"choices": {"question": question, "options": options}})
    return f"已在对话里摆出 {len(options)} 个选项，他点一个就是他的回答，也可以自己打字。"


__all__ = ["agent_catalog", "agent_get", "agent_save", "agent_save_asks", "brief_agent_save", "agent_delete",
           "brief_agent_delete", "agent_trigger_set", "agent_trigger_set_asks", "brief_agent_trigger_set",
           "ask_choices", "PROPS_GET", "PROPS_SAVE", "PROPS_DELETE", "PROPS_TRIGGER", "PROPS_CHOICES"]
