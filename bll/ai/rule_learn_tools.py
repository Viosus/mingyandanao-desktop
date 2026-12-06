"""对话里的「规则学习」（2026-10-16）：拿员工开的单据和明言大脑转出的对照，总结规则、试转、回归。

用户：「现在的ai会话框里面可不可以进行我们现在的规则总结，我指通过发给你三份文件，然后自己总结规则」，
答完拍板「这些都做吧，下次有总结工作的时候你和它各跑一遍，看看谁效果好」。照 ALA 那一单的做法拆成五件，
**能算的程序算、判断交给模型、决定交给人**（铁律 1）：

① `contract_diff`（只读）：员工开的加工承揽合同和明言大脑转出的逐格对照（`bll/rules/contract_diff`），交回差异、
   程序本来就怎么做（`assistant.PROGRAM_FACTS`）、本厂资料里配了什么；有原件就在原件的字里给每一行找最像的一句
   ——判「原件里写着的，还是员工自己知道的」的证据，不是结论。
② `rule_trial`（写操作，过确认卡片：要花好几次模型调用）：按草稿把原件重转一遍（`bll/rules/trial`，草稿不进规则库，
   产物不登记、不上云、不进回执），和员工那份对照；再拿样本库里的合同照现有规则、照草稿各转一遍，报新冒出来的与修好了的差异。
③ 把差异分四类（写法 → 起草规则 / 原件没有、员工自己知道的 / 程序或本厂资料管的 / 要人拍板的）：教在
   `config/prompt_chat.md` 的「## 工具组：rule_learn」里，这里只交事实。
④ 草稿里带没带样本单据上的原话（`bll/rules/leak_check`）：`rule_trial` 与 `skill_check` 都查，只提醒不拦。
   `skill_check` 拿的是这段对话里放进来的文件（`session_sample_paths`）。
⑤ 样本库（`bll/rules/samples`）：`rule_sample_add`（写）/ `rule_sample_list`（只读）/ `rule_sample_delete`（删，过确认卡片）。

2026-11-01「优化转换规则」（`bll/rules/optimize.py`）：`rule_trial` 的 drafts 可以留空 = 照现有规则转一份（没有明言大脑转出的
那份时先这样转，不登记进库、不上云）；`contract_diff` 认 `trial_file`（试转出来的那份，按文件名在 `cache/rule_trial/` 里找）；
人工那份、原件、临时信息没写时按 `ctx.rule_task` 与文件的角色挑（用户在「开始优化」那扇窗里分好了，不用模型猜）；
对照与样本回归不再只认加工承揽合同（订单、对账单、订货明细同一套对法，`contract_diff.read_contract`）。

登记在 `bll/ai/tools.TOOLS`（组 `rule_learn`「规则学习」），这里只放处理函数与确认卡 / 工具条上「要做的事」那一句
（`brief_<名字>(conn, args, ctx)`，2026-12-06，契约在 `bll/ai/tool_brief.py`；挑哪几份文件与 handler 共用同一个函数）。
"""

from __future__ import annotations

import json
from pathlib import Path


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _who() -> str:
    """记在「谁存的」那一格：对话里谁在说话（同 `kb_tools._who`）。"""
    try:
        from bll.knowledge.sources import current_proposer_label

        return f"对话（{current_proposer_label()}）"
    except Exception:  # noqa: BLE001
        return "对话"


def _one_id(raw) -> int | None:
    try:
        n = int(str(raw).strip().lstrip("#"))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _id_list(raw) -> list[int]:
    if isinstance(raw, (int, str)):
        raw = [raw]
    out: list[int] = []
    for x in raw or []:
        n = _one_id(x)
        if n is not None and n not in out:
            out.append(n)
    return out


def _truthy(value, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "是", "对")
    return bool(value)


def _conf() -> dict:
    from bll.knowledge.config import settings

    return settings().get("rule_learn") or {}


def _layout_zh(layout: str) -> str:
    from bll.formats.any_export import layout_title  # 版式中文名只此一份（本厂的出单格式写它的名字）

    return layout_title(layout)


def session_sample_paths(conn, ctx, *, cap: int = 6) -> list[str]:
    """这段对话里用户放进来的文件（本机路径，取不回来的跳过；最多 `cap` 份）。`skill_check` 拿它查草稿里的样本原话。"""
    from bll.ai.file_tools import context_ids
    from bll.ai.tools import _library_file  # noqa: PLC2701 - 取件只此一处

    if conn is None or ctx is None:
        return []
    paths: list[str] = []
    for fid in context_ids(ctx, batch_only=False)[:cap]:
        try:
            path, _note, _fid = _library_file(conn, {"file_id": fid})
        except Exception:  # noqa: BLE001 - 取不回来就少查一份
            continue
        if path:
            paths.append(path)
    return paths


def factory_facts() -> dict | str:
    """本厂资料里配了的、程序照着补的那几样（给模型分「程序或本厂资料管的」用）。"""
    try:
        from bll.formats.ai_form import _wording  # noqa: PLC2701 - 本厂话术的读法只此一份

        w = _wording()
    except Exception:  # noqa: BLE001
        return "读不出本厂资料。"
    out: dict = {}
    if str(w.get("price_note") or "").strip():
        out["加工要求末尾的价格说明"] = str(w["price_note"]).strip()
    tail = [str(x).strip() for x in (w.get("tail") or []) if str(x).strip()]
    if tail:
        out["加工要求末尾的固定话术"] = tail
    drop = [str(x).strip() for x in (w.get("drop_when_ship") or []) if str(x).strip()]
    if drop:
        out["提货方式是代办运输时去掉的那一句"] = drop
    try:
        lead = int(w.get("insulated_lead_days") or 0)
    except (TypeError, ValueError):
        lead = 0
    if lead > 0:
        out["中空玻璃原件没写交期时补几天"] = lead
    if w.get("order_date_today") is True:
        out["加工承揽合同的订货时间"] = "填开单当天"
    return out or "本厂资料里没配合同话术、默认交期与订货时间的写法。"


# ---------------------------------------------------------------- ① 对照两份合同

def _human_lines(result: dict, a_name: str = "人工") -> list[str]:
    """对照结果里员工那份独有、或写法不同的那几行（拿去原件里找证据）。"""
    from bll.rules.contract_diff import items_of

    lines: list[str] = []
    for row in items_of(result.get("产品名称不一样的")):
        value = str(row.get(a_name) or "")
        if value and not value.startswith("（"):
            lines.append(value)
    req = result.get("加工要求") or {}
    if isinstance(req, dict):
        lines += [str(row.get(a_name) or "") for row in items_of(req.get("写法不同"))]
        lines += [str(x) for x in items_of(req.get(f"只在{a_name}那份"))]
    return [x for x in dict.fromkeys(lines) if x.strip()]


def _original_evidence(result: dict, paths: list[str], names: list[str]) -> dict:
    from bll.rules import contract_diff, leak_check

    texts, notes = leak_check.texts_of(paths)
    out: dict = {"原件": names}
    if notes:
        out["原件里没查的"] = notes
    if not texts:
        out["原件对照"] = ("原件都没有电子文字（扫描件或图片），程序在原件里找不了；要对照，先用 convert_file"
                       "（target=text）把原件抄成文字再看。")
        return out
    try:
        threshold = float(_conf().get("original_match") or 0.5)
    except (TypeError, ValueError):
        threshold = 0.5
    rows = []
    for line in _human_lines(result):
        best, score = contract_diff.nearest_in(line, texts, threshold)
        rows.append({"人工那一行": line, "原件里最像的一句": best or "（没找到像的）", "像几成": score})
    if rows:
        out["人工那几行在原件里"] = rows
    return out


def _family_zh(layout: str) -> str:
    """一族单据的叫法（不附明细的合同也是合同、不带序号的对账单也是对账单）：样本按这一族挑。"""
    from bll.knowledge.model import LAYOUT_ALIAS, LAYOUT_ZH

    key = LAYOUT_ALIAS.get(layout, layout)
    return LAYOUT_ZH.get(key, key)


def _task_files(ctx) -> tuple:
    """「优化转换规则」对话（`ctx.rule_task`）：用户分好的 (人工做的那份编号, 输入的编号, 临时信息)；别的对话 (None, [], "")。"""
    task = getattr(ctx, "rule_task", None)
    if task is None:
        return None, [], ""
    from bll.rules import optimize

    files = list(getattr(ctx, "context_files", None) or [])
    return optimize.human_id(files), optimize.input_ids(files), str(getattr(task, "notes", "") or "")


def contract_diff(conn, args: dict, ctx=None) -> str:
    """员工开的单据 vs 明言大脑转出的（只读）。`original_file_ids` 不传 = 这段对话里放进来的别的文件。
    明言大脑那份可以是库里的文件（`machine_file_id`），也可以是 `rule_trial` 刚试转出来的（`trial_file`，文件名）。"""
    from bll.ai.file_tools import _fetch, context_ids  # noqa: PLC2701
    from bll.rules import assistant
    from bll.rules import contract_diff as cdiff
    from bll.rules import trial as trial_mod

    task_human, task_inputs, _notes = _task_files(ctx)
    human = _one_id(args.get("human_file_id")) or task_human
    made = _one_id(args.get("machine_file_id"))
    trial_name = str(args.get("trial_file") or "").strip()
    if human is None or (made is None and not trial_name):
        return ("参数缺失：human_file_id（员工开的那份）与 machine_file_id（明言大脑转出的那份）都要；"
                "明言大脑那份是试转出来的，填 trial_file。")
    trial_path = ""
    if made is None:
        trial_path = trial_mod.trial_file(trial_name)
        if not trial_path:
            return f"试转出来的文件里没有「{trial_name}」（只认 rule_trial 结果里「」里那个文件名）。"
    got, why = _fetch(conn, [human] if made is None else [human, made])
    if got is None:
        return why
    from bll.rules.trial import readable_human

    made_path = trial_path or got.paths[1]
    made_name = Path(trial_path).name if trial_path else got.names[1]
    # 员工那份是扫描件时先照原样抄成 Excel 再对（2026-10-16，抄过的记着）
    result = cdiff.diff(cdiff.read_contract(readable_human(got.paths[0]), got.names[0]),
                        cdiff.read_contract(made_path, made_name))
    originals = _id_list(args.get("original_file_ids")) or [i for i in task_inputs if i not in (human, made)]
    if not originals:
        originals = [fid for fid in context_ids(ctx, batch_only=False) if fid not in (human, made)]
    if originals:
        og, why = _fetch(conn, originals, what="original_file_ids")
        if og is None:
            result["原件对照"] = why
        else:
            result.update(_original_evidence(result, og.paths, og.names))
    result["程序本来就怎么做"] = assistant.PROGRAM_FACTS
    result["本厂资料里配了的"] = factory_facts()
    if got.notes:
        result["取件说明"] = got.notes
    return _dump(result)


# ---------------------------------------------------------------- ② 按草稿试转

def _drafts_arg(args: dict) -> list:
    raw = args.get("drafts")
    if isinstance(raw, dict):
        raw = [raw]
    return raw if isinstance(raw, list) else []


def _sample_cases(conn, args: dict, layout: str, original_ids: list[int]) -> tuple[list, list]:
    """回归用哪几份样本 → (trial.Case 几份, 取不回来的那几份说明)。"""
    from bll.ai.file_tools import _fetch  # noqa: PLC2701
    from bll.rules import samples, trial

    listed, why = samples.list_samples(conn, layout=layout)
    if why:
        return [], [{"样本库": why}]
    want = _id_list(args.get("sample_ids"))
    if want:
        missing = [i for i in want if i not in {s.id for s in listed}]
        listed = [s for s in listed if s.id in want]
        notes = [{"样本": f"#{i}", "没跑成": "样本库里没有这一份（或不是这一种单据）"} for i in missing]
    else:
        # 这一单自己的原件不拿来回归（试转那一步已经对过）
        listed = [s for s in listed if set(s.originals) != set(original_ids)][: trial.regress_count()]
        notes = []
    cases = []
    for s in listed:
        title = f"#{s.id}「{s.title}」"
        og, why = _fetch(conn, s.originals, what="样本原件")
        hg, why2 = (_fetch(conn, [s.human], what="样本里员工开的那份") if og is not None else (None, ""))
        if og is None or hg is None:
            notes.append({"样本": title, "没跑成": why or why2})
            continue
        cases.append(trial.Case(key=str(s.id), title=title,
                                layout=s.layout if s.layout in trial.LAYOUTS else layout,
                                originals=og.paths, human=hg.paths[0], human_name=hg.names[0],
                                notes=s.notes))
    return cases, notes


def _trial_plan(args: dict, ctx) -> tuple:
    """这一次试转 (转成哪种单据, 员工开的那份的编号, 原件几份的编号, 临时信息)——`rule_trial` 与它那一句
    `brief_rule_trial` 共用：参数里写了的照参数；没写的按「优化转换规则」对话里用户分好的角色（`_task_files`），
    再不然是这段对话里刚放进来的那几份（去掉员工开的那份）。"""
    from bll.ai.file_tools import context_ids

    layout = str(args.get("layout") or "").strip()
    if not layout:
        task = getattr(ctx, "rule_task", None)
        if task is not None:
            from bll.rules import optimize

            layout = optimize.trial_layout(task)
        else:
            layout = "contract"
    task_human, task_inputs, task_notes = _task_files(ctx)
    human_id = _one_id(args.get("human_file_id")) or task_human
    ids = (_id_list(args.get("file_ids")) or [i for i in task_inputs if i != human_id]
           or [fid for fid in context_ids(ctx) if fid != human_id])
    return layout, human_id, ids, str(args.get("notes") or "").strip() or task_notes


def rule_trial(conn, args: dict, ctx=None) -> str:
    """按草稿规则试转（写操作：花模型调用、落一份试转文件；草稿不进规则库）。"""
    from bll import clock
    from bll.ai.file_tools import _fetch, _offer  # noqa: PLC2701
    from bll.knowledge.sources import current_owner_name, refresh_snapshot
    from bll.rules import drafts, leak_check, trial

    raw = _drafts_arg(args)
    layout, human_id, ids, notes = _trial_plan(args, ctx)
    if layout not in trial.LAYOUTS:
        return f"layout 只能是 {' / '.join(trial.LAYOUTS)}，收到的是「{layout}」。"
    if not ids:
        return "参数缺失：file_ids（原件的文件编号）。"
    owner = current_owner_name()
    if conn is not None:
        try:
            # 试转读的是本机快照（同转格式），先刷成公司库现在的样子；刷不成就照现有那份快照试
            refresh_snapshot(conn, owner)
        except Exception:  # noqa: BLE001
            pass
    edits, problems = drafts.build(conn, raw, owner=owner) if raw else ([], [])
    if problems:
        return "草稿交不上，没有试转：" + "；".join(problems)
    got, why = _fetch(conn, ids)
    if got is None:
        return why
    human = None
    if human_id is not None:
        human, why = _fetch(conn, [human_id], what="human_file_id")
        if human is None:
            return why
    stop = getattr(ctx, "should_stop", None)

    # ④ 草稿里带没带这一单上的原话（只提醒不拦；程序执行的规则正文由程序写，不查）
    leaks: dict = {}
    texts = [(e.label, f"{e.page.title}\n{e.page.body}") for e in edits
             if e.page is not None and (e.page.extra or {}).get("enforce") != "program"]
    if texts:
        leaks, _notes = leak_check.check_drafts(texts, got.paths + (human.paths if human else []),
                                                exclude_ids=[e.target for e in edits if e.target])

    # 回归用的样本先在这个线程里取回来（取件要用这条库连接）；之后试转与回归并着跑，库连接不进别的线程
    regress_said, cases, regress_notes = "", [], []
    # 照现有规则转的那一次（drafts 留空）不回归：没改规则，样本照现有规则转出来的和上一次一样
    if edits and _truthy(args.get("regress"), default=True):
        cases, regress_notes = _sample_cases(conn, args, layout, ids)
        if not cases and not regress_notes:
            regress_said = f"样本库里还没有别的{_family_zh(layout)}样本，这一次没回归。"

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="rule-trial-main") as pool:
        tag = "试转" if edits else "照现有规则"
        main = pool.submit(trial.convert, got.paths, layout, edits, should_stop=stop,
                           out_path=trial.out_dir() / f"{got.stem}_{tag}_{clock.stamp()}.xlsx",
                           notes=notes or None)
        regressed = trial.regress(cases, edits, should_stop=stop) if cases else []
        made = main.result()
    if callable(stop) and stop():
        return "已停下来了，这一次没试完。"
    if made.ok:
        _offer(ctx, file_id=None, name=Path(made.path).name, path=made.path,
               note="按草稿规则试转的，没存进库" if edits else "照现有规则转的，没存进库")
    return _trial_report(layout, edits, made, human, leaks, regress_said, regress_notes + regressed,
                         list(got.notes) + (list(human.notes) if human is not None else []))


def _trial_report(layout: str, edits, made, human, leaks: dict, regress_said: str, regressed: list,
                  fetch_notes: list) -> str:
    """试转的结果写成几行字（写操作的结果印在确认卡上：只说结果与原因，铁律 12；交给模型的也是这一份）。"""
    from bll.rules import contract_diff, trial

    lines = [f"草稿：{'；'.join(e.label for e in edits)}。"] if edits else []
    lines += _routing_notes(layout, edits)
    if not made.ok:
        lines.insert(0, f"没转出来：{made.note}")
    else:
        how = "按草稿试转" if edits else "照现有规则转"
        lines.insert(0, f"{how}了一份《{_layout_zh(layout)}》：「{Path(made.path).name}」，没存进库。")
        if made.asks:
            lines.append("试转时空着、转的时候会问人的几格：" + "、".join(made.asks) + "。")
        if human is not None:
            result = trial.compare(human.paths[0], made.path, human_name=human.names[0],
                                   made_name=Path(made.path).name, names=("人工", "试转"))
            lines += _compare_lines(result, contract_diff)
    for label, bits in leaks.items():
        lines.append(f"带着样本原话的（{label}）：" + "、".join(bits) + "。")
    if regress_said:
        lines.append(regress_said)
    for row in regressed:
        lines += _regress_lines(row)
    if fetch_notes:
        lines.append("取件：" + "；".join(fetch_notes))
    return "\n".join(lines)


def _routing_notes(layout: str, edits) -> list[str]:
    """草稿规则的标题决定转换时交给哪一步（`wording_pass.split_rules`：标题带「配置」的给整理产品名称那一步、带「加工要求」的给
    整理加工要求那一步，别的只在填表那一次带）。管加工要求、产品名称写法的草稿标题里两样都没有，那一处试转多少次都不会变——
    2026-11-02 真模型跑组10：标题叫「…中空那一行胶深写…」，换了四种写法试转四次，「胶深18mm」一次都没变。"""
    from bll.formats import ai_form, wording_pass

    if not ai_form._has_requirements_block(layout):           # noqa: SLF001 - 有加工要求那一栏的单据才分这两步
        return []
    out = []
    for e in edits or ():
        page = getattr(e, "page", None)
        if page is None or getattr(e, "action", "") == "close":
            continue
        if wording_pass.is_config_rule(page) or wording_pass.is_requirements_rule(page):
            continue
        body = str(getattr(page, "body", "") or "")
        if any(w in body for w in ("加工要求", "产品名称", "玻璃配置")):
            out.append(f"草稿「{page.title}」标题里没有「加工要求」也没有「配置」：转换时只在填表那一步带，"
                       "加工要求那几行与产品名称由后面整理写法的那一步定稿，那一步看不到这一条。")
    return out


def _compare_lines(result: dict, contract_diff) -> list[str]:
    if "抬头不一样的" not in result:
        return ["和员工那份没比成：" + "；".join(result.get("说明") or ["有一份没读出来。"])]
    diffs = contract_diff.difference_lines(result, names=("人工", "试转"))
    pieces = result.get("逐片") or {}
    req = result.get("加工要求") or {}
    head = (f"和员工那份比：差 {len(diffs)} 处（逐片对上 {pieces.get('对得上的片数', 0)} 片，"
            f"加工要求一样的 {req.get('一样的行数', 0) if isinstance(req, dict) else 0} 行）"
            + ("。" if not diffs else "："))
    by_program = [f"{row.get('格')}：人工「{row.get('人工')}」，试转「{row.get('试转')}」——{row.get('为什么')}"
                  for row in result.get("程序照本厂资料填的（不算差异）") or []]
    return ([head] + [f"- {x}" for x in diffs] + [f"（{x}）" for x in by_program]
            + [f"（{x}）" for x in result.get("说明") or []])


def _regress_lines(row: dict) -> list[str]:
    if "样本库" in row:
        # 样本库整个列不出来（`_sample_cases` 那一支）：原先照一份样本的样子拼，印成「样本：…差 None 处」
        return [f"样本库读不出来：{row['样本库']}"]
    title = row.get("样本", "")
    if "没跑成" in row:
        return [f"样本{title}没跑成：{row['没跑成']}"]
    new = row.get("新冒出来的")
    fixed = row.get("修好了的")
    new = new if isinstance(new, list) else []
    fixed = fixed if isinstance(fixed, list) else []
    out = [f"样本{title}：照现有规则和员工那份差 {row.get('照现有规则和员工那份差几处')} 处，"
           f"照草稿差 {row.get('照草稿和员工那份差几处')} 处；新冒出来 {len(new)} 处，修好了 {len(fixed)} 处"
           + ("" if not new and not fixed else "：")]
    out += [f"- 新冒出来：{x}" for x in new] + [f"- 修好了：{x}" for x in fixed]
    if row.get("截了"):
        out.append(f"（{row['截了']}）")
    if row.get("照现有规则那一次"):
        out.append(f"（照现有规则那一次{row['照现有规则那一次']}）")
    return out


def _rule_ref_said(conn, ref: str) -> str:
    """草稿里点名的那一条规则在句子里的写法：「标题」（编号 12）；读不到的写「规则（编号 12，没查到）」。
    不按编号认的那几种引用（随程序发的）没有编号可写。"""
    from bll.rules import drafts

    tail = ref.rsplit(":", 1)[-1].strip()
    no = tail if tail.isdigit() else ""
    base, _why = drafts.base_of(conn, ref)
    if base is None:
        return f"规则（编号 {no}，没查到）" if no else "规则（没查到）"
    return f"「{base.title}」" + (f"（编号 {no}）" if no else "")


def brief_rule_trial(conn, args: dict, ctx=None):
    """「按草稿试转」那一句（`ToolSpec.brief`，2026-12-06）：转哪几份、转成哪种单据、带不带草稿。

    下面摆原件、转成哪种、员工开的那份、临时信息；草稿改的是哪几条、要不要拿样本回归每样一行。
    挑文件与单据同 handler（`_trial_plan`）。"""
    from bll.ai.tool_brief import Brief, Row, file_said, listed
    from bll.rules import trial

    layout, human_id, ids, notes = _trial_plan(args, ctx)
    files = [file_said(conn, i) for i in ids]
    what = listed(files, unit="份") or "原件（没给）"
    kind = _layout_zh(layout) if layout in trial.LAYOUTS else f"「{layout}」（认不出这种单据）"
    raw = [d for d in _drafts_arg(args) if isinstance(d, dict)]
    if raw:
        said = f"按 {len(raw)} 份草稿规则把{what}试转成{kind}，草稿不进规则库、转出来的文件不存进库。"
    else:
        said = f"照现有规则把{what}转成{kind}，转出来的文件不存进库。"
    rows = [Row("原件", "、".join(files) or "（没给）"), Row("转成哪种", kind)]
    if human_id is not None:
        rows.append(Row("员工开的那份", file_said(conn, human_id)))
    if notes:
        rows.append(Row("临时信息", notes))
    lines = []
    for d in raw:
        ref = str(d.get("rule_id") or "").strip()
        if not ref:
            lines.append(f"新加「{str(d.get('title') or '').strip() or '没标题'}」")
        elif d.get("close") in (True, "true", "是", 1):
            lines.append(f"这一次不带{_rule_ref_said(conn, ref)}")
        else:
            lines.append(f"改{_rule_ref_said(conn, ref)}")
    if raw and _truthy(args.get("regress"), default=True) and layout in trial.LAYOUTS:
        n = len(_id_list(args.get("sample_ids"))) or trial.regress_count()
        if n:
            lines.append(f"再拿样本库里最多 {n} 份{_family_zh(layout)}照现有规则、照草稿各转一遍对照")
    return Brief(said=said, rows=tuple(rows), lines=tuple(lines))



# ---------------------------------------------------------------- ⑤ 样本库

def rule_sample_list(conn, args: dict) -> str:
    from bll.ai.tools import file_name
    from bll.rules import samples

    listed, why = samples.list_samples(conn, layout=str(args.get("layout") or "").strip())
    if why:
        return why
    if not listed:
        return "样本库里还没有样本。"
    rows = []
    for s in listed:
        row = s.shown()
        row["原件"] = [f"#{i}「{file_name(conn, i) or '无文件名'}」" for i in s.originals]
        if s.human:
            row["人工开的"] = f"#{s.human}「{file_name(conn, s.human) or '无文件名'}」"
        rows.append(row)
    return _dump({"样本": rows})


def _sample_files(args: dict, ctx) -> tuple:
    """存样本时 (原件几份的编号, 员工开的那份的编号)——`rule_sample_add` 与它那一句共用：
    原件没写就是这段对话里刚放进来的那几份（去掉员工开的那份）。"""
    from bll.ai.file_tools import context_ids

    human = _one_id(args.get("human_file_id"))
    return _id_list(args.get("file_ids")) or [fid for fid in context_ids(ctx) if fid != human], human


def rule_sample_add(conn, args: dict, ctx=None) -> str:
    from bll.rules import samples

    originals, human = _sample_files(args, ctx)
    _ok, said, _sid = samples.add(conn, originals=originals, human=human, layout=str(args.get("layout") or "contract"),
                                  title=str(args.get("title") or ""), note=str(args.get("note") or ""),
                                  updated_by=_who(), notes=str(args.get("notes") or ""))
    return said


def brief_rule_sample_add(conn, args: dict, ctx=None):
    """「存一份规则样本」那一句（`ToolSpec.brief`，2026-12-06）：叫什么、原件是哪几份、员工开的是哪一份、哪种单据；
    特别之处与临时信息（回归时要和原件一起交进去的那几句）各占一行。"""
    from bll.ai.tool_brief import Brief, Row, file_said, listed

    originals, human = _sample_files(args, ctx)
    files = [file_said(conn, i) for i in originals]
    staff = file_said(conn, human) if human is not None else "（没给）"
    title = str(args.get("title") or "").strip()
    kind = _layout_zh(str(args.get("layout") or "contract").strip())
    head = "存一份规则样本" + (f"「{title}」" if title else "")
    rows = [Row("样本名", title)] if title else []
    rows += [Row("原件", "、".join(files) or "（没给）"), Row("员工开的", staff), Row("哪种单据", kind)]
    note = str(args.get("note") or "").strip()
    if note:
        rows.append(Row("特别之处", note))
    notes = str(args.get("notes") or "").strip()
    if notes:
        rows.append(Row("临时信息", notes))
    return Brief(said=f"{head}：原件{listed(files, unit='份') or '（没给）'}，员工开的{staff}，单据是{kind}。",
                 rows=tuple(rows))


def rule_sample_delete(conn, args: dict) -> str:
    from bll.rules import samples

    return samples.delete(conn, _id_list(args.get("ids")), updated_by=_who())


def brief_rule_sample_delete(conn, args: dict, ctx=None):
    """「删除规则样本」那一句：点名删哪几份（样本库里没有的写「（编号 N，没查到）」）。"""
    from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, listed
    from bll.rules import samples

    want = _id_list(args.get("ids"))
    if not want:
        return Brief(said="删规则样本（没给是哪几份）。", unit="份")
    got, _why = samples.list_samples(conn)
    names = {s.id: s.title for s in got}
    shown = [f"「{names[i]}」（编号 {i}）" if i in names else f"（编号 {i}，没查到）" for i in want]
    return Brief(said=f"删规则样本{listed(shown, unit='份')}，原件与员工开的那份文件不动。",
                 lines=tuple(shown) if len(shown) > SHOWN_IN_SAID else (), unit="份")
