"""AI 收件箱：工厂能不能做，由 AI 照知识库判（2026-10-15）。

由来
----
原先「工厂能不能做」由程序照 `plant.yaml`（按公司下发的设备参数表，`bll/inbox/capability.py`）逐行判，那一份在应用里看不见、
改不了，和知识库里那一页「设备与加工能力」同源两份、改了一边要记得改另一边；知识库里写成一句话的限制（「单室钢化炉长不超过 18000，
超过的要跟车间确认」「没有自有镀膜线，先钢后镀外协」）参数表里装不下。用户 2026-10-15：「工厂能不能做是要看知识库中的内容的」，
在三种做法里拍板 **「先用 AI 读知识库直接判的方法，这个方法比较耗 token，后续如果费用过高再想怎么改进。这些要写进工程文件里」**。

分工（铁律 1：AI 判，程序把关）
------------------------------
- **程序**整理这一单的产品（`products`：料单 / 任务单 / 合同价表 / AI 读到的，同名的并成一种）、每种的行数片数、**最长边 / 最短边**
  （比大小这一步程序先算好，模型不用自己从几十行尺寸里找）、这一单着落的加工要求（值，不带状态；订单信息与包装运输送货不交）、
  合同 / 料单 / 任务单上的加工要求原文、读文件时 AI 抄下的加工要求原句（`ai_read.requirement_lines`：「需水刀切割圆弧」这种话只在原句里）；
  从知识库挑页（`bll/knowledge/assemble`，只要**公司共享、已确认的知识页**——规则、国标全文、个人页、用户记忆一律不带，
  `Context(feature="chat", owner="")`：「都适用」的页恒带，作业指导书那种「对话」页按命中词带；字数上限另给一档
  `knowledge_chars`，对话那一档 3000 字会把「设备与加工能力」挤掉）。
- **模型**（`config/prompt_inbox_capability.md`）逐种产品交几条理由，每条带自己的结论（能做 / 外协 / 要确认 / 判断不了）
  与一句知识库原文；这种产品的结论由**程序**取站得住的理由里最重的那一档（外协 > 判断不了 > 要确认 > 能做）。
- **闸门**（`gate`，代码层）：产品要是给它的那几种之一；能做 / 外协 / 要确认的理由，原文要**逐字**在给它的本厂资料里、不超过 150 字（提示词里说 80），
  理由里的数要在本厂资料或这一单的产品里写着、理由不超过 120 字；说得更重的那一条核不上，这种产品就降成「判断不了」
  （不许因为它被拿掉就落到更轻的结论上）。漏判的产品写「判断不了：AI 没判这一种」。
- 结果恒是 **AI 判断、需人工核对**（页签上那一组的标题与「说明」里写着），不进任何写库的判定。

花钱的地方与怎么省（用户点名「比较耗 token」，**费用高了回来改这里**）
------------------------------------------------------------------
- 一单一次模型调用（`model`，缺省同读文件那一档 `ai.model`），只在**后台**跑（`activity/inbox_board.InboxWorker`），界面线程只查存着的；
- **一单存一份**（`facts_store`，键 `cap-order-<库>-<订单>`，与读后记录同一张表、公司共享），记着判的时候这一单有哪几份文件
  （2026-10-15 用户「只有文件夹里新加了文件再重新判，已经判过的保存就行」）：**只有文件夹里出现了它没见过的文件才重判**，
  而且要等新文件读完；读完之后交给模型的那一段一个字没变（新文件里没有新东西）也不问模型、只记下见过它。
  补答、AI 重读文件、知识库改页、换模型都不重判；人点「让 AI 读一遍」才整单重判。文件删了不重判；
- 每种产品的逐行尺寸最多摆 `max_rows_per_product` 行（缺省 30），最长边 / 最短边照全部行算；公司知识最多 `knowledge_chars` 字（缺省 8000）；
- 量账：`对话用量记录.log` 照旧记每一次调用（`llm_client` 那一层）。真跑（2026-10-15，qwen3.8-flash 四单）每单输入 2.8k～4.0k token、
  输出 180～580、4～9 秒；换 qwen3.8-max 用量差不多、结论不更好，缺省仍是 flash。详见代码地图 24。
- 以后要省：收小 `knowledge_chars`；或退回「AI 只把知识库读成参数表、程序判」（当时的另两种做法之一）。

`plant.yaml` 从这一天起收件箱不再用来判（文件与下发照旧在，`capability.py` 的程序判法留着，没人调）。
纯 bll、零 Qt；模型调用只在 `judge` 里。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import sys
from dataclasses import dataclass, field

from bll.inbox import products as pm
from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN, GroupVerdict, Verdict
from bll.inbox.checklist import norm_text

_log = logging.getLogger(__name__)

#: 结论四种（模型交的中文 → capability 那一套状态码）
VERDICT_CODES = {"能做": OK, "外协": OUTSOURCE, "要确认": CONFIRM, "判断不了": UNKNOWN}
#: 读后记录那张表里这一种记录的键前缀（与文件指纹分开）
KEY_PREFIX = "cap-"
#: 存进去的版本（提示词 / 交给模型的格式改了、老的判断要作废时加一）
SPEC_VERSION = 1
#: 设置的代码层缺省（`config/inbox.example.yaml` 的 `capability` 段同值；升级机器读不到新增段那个坑）
DEFAULTS = {"enabled": True, "model": "", "max_rows_per_product": 30, "knowledge_chars": 8000}
#: 这几项是订单本身的信息，不交给模型判工厂能不能做
_NOT_PROCESS = ("salesman", "order_date", "customer", "project_name", "contact_phone", "invoice_info",
                "product_detail", "sizes", "rebate", "transport", "delivery_address", "packaging")
#: 理由配的原文最长多少字（提示词里说 80；真跑模型常抄一整句一百来字，逐字对得上就收，
#: 再长就是把一整段资料抄过来当依据，说明不了哪一句是理由）
_QUOTE_MAX = 150
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
#: 一条理由（why）最长多少字（提示词说 40）。2026-10-15 真跑：思考链关着时 flash 会把一整段推理写进 why（一条两千多字），
#: 那不是理由，不收
_WHY_MAX = 120
NOT_YET = "判断不了（AI 还没按知识库判）"
REVIEW_SAID = "AI 按知识库判的，需人工核对"


def params(settings: dict | None) -> dict:
    got = (settings or {}).get("capability") if isinstance(settings, dict) else None
    out = dict(DEFAULTS)
    if isinstance(got, dict):
        out.update({k: v for k, v in got.items() if v is not None})
    for key in ("max_rows_per_product", "knowledge_chars"):
        try:
            out[key] = max(1, int(out.get(key) or DEFAULTS[key]))
        except (TypeError, ValueError, OverflowError):
            out[key] = DEFAULTS[key]
    return out


def enabled(settings: dict | None) -> bool:
    val = params(settings).get("enabled", True)
    if isinstance(val, str):
        return val.strip().lower() not in ("false", "0", "no", "off", "否", "关")
    return bool(val)


# ---------------------------------------------------------------- 交给模型的那一段（程序整理）

@dataclass
class Job:
    """这一单要判的东西（程序整理好的），`key` 是存判断用的指纹。`products` = 给模型的那几种产品名（闸门认它）。"""

    key: str
    payload: str
    knowledge: str
    products: list = field(default_factory=list)
    lines: dict = field(default_factory=dict)          # 产品名 → 行数（汇总「外协 N 种」时用）
    pages: list = field(default_factory=list)          # 带了哪几页公司知识（说给人听）
    omitted: list = field(default_factory=list)


def _fmt(v) -> str:
    from bll.numfmt import fmt_num

    return fmt_num(v, 2)


def product_groups(pieces) -> list[dict]:
    """同名的产品并成一种（料单与合同价表说的是同一批货，分开摆模型会判两遍）。保持第一次出现的顺序。"""
    out: dict = {}
    for p in pieces or []:
        name = str(p.name or "").strip() or "（没写产品名）"
        g = out.setdefault(norm_text(name) or name, {"name": name, "rows": [], "tiers": [], "sources": []})
        if p.source not in g["sources"]:
            g["sources"].append(p.source)
        if p.tier:
            g["tiers"].append(p.tier if not p.area else f"{p.tier} {p.area}㎡")
        elif p.row:
            g["rows"].append(p)
    return list(out.values())


def _sizes(rows) -> tuple:
    longs, shorts = [], []
    for p in rows:
        w, h = pm._num(p.width), pm._num(p.height)        # noqa: SLF001 - 同一份读法
        if w is None or h is None:
            continue
        longs.append(max(w, h))
        shorts.append(min(w, h))
    return longs, shorts


def payload_text(data, items, pieces, settings: dict, said=()) -> tuple[str, list, dict]:
    """「这一单的产品」那一段：每种产品、行数片数、最长边 / 最短边、逐行尺寸（有上限），这一单着落的加工要求，加工要求原文。
    返回 (正文, 产品名表, {产品名: 行数})。"""
    cap = params(settings)["max_rows_per_product"]
    groups = product_groups(pieces)
    lines: list = ["【这一单的产品】"]
    names: list = []
    counts: dict = {}
    for i, g in enumerate(groups, 1):
        names.append(g["name"])
        rows = g["rows"]
        counts[g["name"]] = len(rows)
        lines.append(f"{i}. 产品：{g['name']}")
        if rows:
            qtys = [pm._num(p.qty) for p in rows]                # noqa: SLF001
            pieces_said = f"{_fmt(sum(qtys))} 片" if all(q is not None for q in qtys) else "片数没写全"
            lines.append(f"   行数：{len(rows)}；{pieces_said}")
            longs, shorts = _sizes(rows)
            if longs:
                lines.append(f"   尺寸（毫米）：最长边 {_fmt(max(longs))}，最短边 {_fmt(min(shorts))}，"
                             f"短边最大 {_fmt(max(shorts))}")
            bare = sum(1 for p in rows if not p.has_size)
            if bare:
                lines.append(f"   有 {bare} 行没写宽高")
            shown = [f"{p.width}×{p.height}" + (f"×{p.qty}" if p.qty else "") for p in rows[:cap] if p.has_size]
            if shown:
                lines.append("   逐行（宽×高×片）：" + "；".join(shown)
                             + (f"；还有 {len(rows) - cap} 行没列" if len(rows) > cap else ""))
        else:
            lines.append("   没有逐行尺寸")
        if g["tiers"]:
            lines.append("   合同价档：" + "；".join(g["tiers"]))
    asked = []
    quotes_seen: list = []
    for r in items or []:
        if r.spec.key in _NOT_PROCESS or r.spec.kind == "file" or not str(r.value or "").strip():
            continue
        if r.status in ("not_needed", "pending"):
            continue
        asked.append(f"{r.spec.label}：{r.value}")
        quotes_seen += [str(getattr(ev, "quote", "") or "").strip() for ev in r.evidences or []]
    if asked:
        lines += ["", "【这一单的加工要求（程序从文件与人工答案里读到的，「可推断」的也在）】"] + asked
    texts = [str(c.get("requirements_text") or "").strip() for c in data.contracts]
    texts += [str(s.get("remark_raw") or "").strip() for s in data.sheets]
    from bll.inbox.evidence import note_lines

    for m in data.lists:
        texts += note_lines(m.get("notes_json"))
    texts = [t for t in dict.fromkeys(texts) if t]
    body = "\n".join(texts)[:_TEXT_MAX]
    if body:
        lines += ["", "【合同 / 料单 / 任务单上写的加工要求原文】", body]
    # 上面那几项的值是归过一的（「是否异形：是」），「怎么个异形、用什么做、先做哪一步」只在原句里——2026-10-15 真跑：
    # 「需水刀切割圆弧」「先钢化后镀膜」只写在一份文字下单资料里，不摆原句模型就只看得到「是否异形：是」，判不出要外协。
    # 原句两种来源：读文件时模型专门抄下的加工要求原句（`said`，`ai_read.requirement_lines`）、上面那几项证据带的那一句，
    # 都逐字在原文里（过了读文件的闸门）；已经在上面原文里的不再摆。
    quotes = _quotes([str(x or "").strip() for x in said or ()] + quotes_seen, body)
    if quotes:
        lines += ["", "【文件里写这些加工要求的原句】"] + quotes
    return "\n".join(lines), names, counts


#: 加工要求原文、原句两段各自最多摆这么多字（`payload_text`）
_TEXT_MAX = 2000


def _quotes(said: list, body: str) -> list[str]:
    """读文件时留下的原句：去重、去掉被别的原句或上面原文整句包住的，按出现顺序，总长到 `_TEXT_MAX` 为止。"""
    flat = _squash(body)
    uniq = [q for q in dict.fromkeys(said) if q and _squash(q) not in flat]
    squashed = [_squash(q) for q in uniq]
    out: list = []
    total = 0
    for i, q in enumerate(uniq):
        if any(j != i and squashed[i] in squashed[j] and (squashed[i] != squashed[j] or j < i)
               for j in range(len(uniq))):
            continue
        if total + len(q) > _TEXT_MAX:
            break
        out.append(q)
        total += len(q)
    return out


def knowledge_for(probe: str, *, conn=None, pages=None, budget: int | None = None) -> tuple[str, list, list]:
    """本厂资料：公司共享、已确认的知识页（不带规则）。返回 (正文, 带了哪几页的标题, 裁掉的那几页的标题)。永不抛。

    挑哪几页照对话那一档（`Context(feature="chat")`），**字数上限另给**（`budget`，`capability.knowledge_chars`）：
    对话那一档 3000 字，按命中词挑上的作业指导书排在「都适用」的页前面，2026-10-15 真跑把「设备与加工能力」整页挤掉了。"""
    try:
        from bll.knowledge import config as kcfg
        from bll.knowledge.assemble import Context, assemble

        if pages is None:
            from bll.knowledge.sources import load_pages

            pages, _status = load_pages(conn, owner="")
        cfg = None
        if budget:
            cfg = kcfg.settings()
            cfg["budget_chars"] = dict(cfg.get("budget_chars") or {}, chat=int(budget))
        got = assemble(Context(feature="chat", owner="", text_probe=probe), conn=conn, pages=pages, cfg=cfg)
    except Exception:  # noqa: BLE001 - 知识层出错就当没有（调用方说「知识库里没有」）
        _log.exception("收件箱取知识库出错")
        return "", [], []
    text = str(got.knowledge_text or "").strip()
    by_id = {str(p.id): str(p.title or p.id) for p in pages or []}
    included = [by_id.get(str(i)) or str(i) for i in got.included or []]
    return text, included, [by_id.get(str(i)) or str(i) for i in got.omitted or []]


def _prompt_rules() -> str:
    from bll.config import load_prompt_text

    rules, _where = load_prompt_text("prompt_inbox_capability.md")
    if not rules.strip():
        rules = ("对照本厂资料逐种产品判断工厂能不能做（能做 / 外协 / 要确认 / 判断不了），每条理由配一句本厂资料原文。"
                 '只输出 {"products": [{"product", "reasons": [{"verdict", "why", "quote"}]}]}。')
    return rules.strip()


def prepare(data, items, pieces, settings: dict, *, conn=None, pages=None, said=()) -> Job | None:
    """这一单要交给模型判的东西；没有产品、或知识库里一页都挑不出时回 None（调用方各说各的原因，不调模型）。
    `said`：AI 读文件时抄下的加工要求原句（`InboxResult.requirements`）。"""
    if not pieces:
        return None
    payload, names, counts = payload_text(data, items, pieces, settings, said)
    if not names:
        return None
    knowledge, included, omitted = knowledge_for(payload, conn=conn, pages=pages,
                                                 budget=params(settings)["knowledge_chars"])
    if not knowledge:
        return Job(key="", payload=payload, knowledge="", products=names, lines=counts)
    model = str(params(settings).get("model") or (settings.get("ai") or {}).get("model") or "")
    sig = hashlib.sha1(json.dumps([SPEC_VERSION, model, _prompt_rules(), payload, knowledge],
                                  ensure_ascii=False).encode("utf-8")).hexdigest()
    return Job(key=f"{KEY_PREFIX}{sig}", payload=payload, knowledge=knowledge, products=names, lines=counts,
               pages=included, omitted=omitted)


# ---------------------------------------------------------------- 闸门

def _squash(text) -> str:
    import unicodedata

    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def gate(raw, job: Job) -> tuple[list[dict], list[str]]:
    """模型交回来的 → 站得住的那几条（逐种产品）与丢掉的原因。见文件头「闸门」。

    **每条理由自己带结论**（2026-10-15 真跑：flash 在一种产品下写了一条「先钢化后镀膜要外协」，结论却交「要确认」）：
    这种产品的结论由程序按**站得住的**那几条里最重的算（外协 > 判断不了 > 要确认 > 能做），不照模型交的那一格；
    理由没写结论的照这种产品那一格。说得更重的那一条没过核对，这种产品就不许落到更轻的结论上——补一条「判断不了」。"""
    known = {norm_text(n): n for n in job.products}
    knowledge = _squash(job.knowledge)
    numbers_ok = _squash(job.payload)
    kept: dict = {}
    dropped: list[str] = []
    for item in (raw.get("products") if isinstance(raw, dict) else None) or []:
        if not isinstance(item, dict):
            continue
        name = known.get(norm_text(item.get("product")))
        if name is None:
            dropped.append(f"「{item.get('product')}」不是这一单的产品")
            continue
        if name in kept:
            continue
        said = VERDICT_CODES.get(str(item.get("verdict") or "").strip())
        reasons: list = []
        lost_worst = -1                      # 没过核对的理由里最重的那一档
        given = 0
        for r in item.get("reasons") or []:
            if not isinstance(r, dict):
                continue
            why = str(r.get("why") or "").strip()
            quote = str(r.get("quote") or "").strip()
            if not why:
                continue
            given += 1
            verdict = VERDICT_CODES.get(str(r.get("verdict") or "").strip()) or said
            if verdict is None:
                dropped.append(f"「{name}」：「{why[:40]}」的结论认不出")
                continue
            why_not = _reason_problem(why, quote, verdict, knowledge, numbers_ok)
            if why_not:
                dropped.append(f"「{name}」：{why_not}")
                lost_worst = max(lost_worst, _RANK[verdict])
                continue
            reasons.append({"verdict": verdict, "why": why, "quote": quote})
        if not given and said is None:
            dropped.append(f"「{name}」的结论「{item.get('verdict')}」认不出")
            continue
        worst = max((_RANK[r["verdict"]] for r in reasons), default=-1)
        if lost_worst > worst:
            # 说得更重的那一条核不上：不能就此当它没说过，也不能照它说的定
            reasons.append({"verdict": UNKNOWN, "why": "AI 给的依据核不上本厂资料", "quote": ""})
            dropped.append(f"「{name}」最要紧的那一条依据核不上，改成判断不了")
        if not reasons:
            reasons = [{"verdict": UNKNOWN, "why": "AI 没说为什么", "quote": ""}]
        top = max(reasons, key=lambda r: _RANK[r["verdict"]])["verdict"]
        kept[name] = {"product": name, "verdict": top, "reasons": reasons}
    for name in job.products:
        if name not in kept:
            kept[name] = {"product": name, "verdict": UNKNOWN,
                          "reasons": [{"verdict": UNKNOWN, "why": "AI 没判这一种", "quote": ""}]}
    return [kept[n] for n in job.products], dropped


#: 结论的轻重（产品的结论取站得住的理由里最重的那一档；`verdict_of` 排序也用它）
_RANK = {OK: 0, CONFIRM: 1, UNKNOWN: 2, OUTSOURCE: 3}
_VERDICT_ZH = {code: zh for zh, code in VERDICT_CODES.items()}


def _reason_problem(why: str, quote: str, verdict: str, knowledge: str, numbers_ok: str) -> str:
    """一条理由站不站得住；站不住回原因（空串 = 站得住）。判断不了可以不配原文（「本厂资料里没写……」）。"""
    if len(why) > _WHY_MAX:
        return f"有一条理由太长（{len(why)} 字），不像一句理由"
    if verdict == UNKNOWN and not quote:
        return ""
    sq = _squash(quote)
    if not sq or sq not in knowledge:
        return f"「{why}」配的原文在本厂资料里找不到"
    if len(sq) > _QUOTE_MAX:
        return f"「{why}」配的原文太长"
    bad = [n for n in _NUM_RE.findall(why) if n not in sq and n not in knowledge and n not in numbers_ok]
    if bad:
        return f"「{why}」里的数 {'、'.join(bad)} 本厂资料与这一单里都没有"
    return ""


# ---------------------------------------------------------------- 问模型、存、取

def judge(job: Job, settings: dict, *, should_stop=None, cfg: dict | None = None) -> tuple[dict | None, str, bool]:
    """问一次模型、过闸门。返回 (要存的那一份, 没成时的说明, 没成是不是一时的)。一时没成的不存（下一轮再判）。"""
    from bll.ai.llm_client import LlmError, chat, extract_json_object

    model = str(params(settings).get("model") or (settings.get("ai") or {}).get("model") or "")
    prompt = (f"{_prompt_rules()}\n\n【本厂资料】\n{job.knowledge}\n\n{job.payload}\n\n"
              "再说一遍：只依据本厂资料，每条理由配本厂资料逐字原文，只输出那一个 JSON。")
    try:
        result = chat([{"role": "user", "content": prompt}], cfg=cfg, json_mode=True, temperature=0.0, model=model,
                      thinking=bool((settings.get("ai") or {}).get("thinking", False)), should_stop=should_stop,
                      stream_cb=lambda _piece: None)
    except LlmError as exc:
        return None, str(exc), getattr(exc, "retryable", True)
    if result.stopped:
        return None, "已停下来了", True
    if result.truncated:
        return {"ok": False, "note": result.truncated_note}, result.truncated_note, False
    obj = extract_json_object(result.content)
    if not isinstance(obj, dict) or not isinstance(obj.get("products"), list):
        print(f"[inbox] 工厂能力判断不是约定的 JSON: {result.content[:200]!r}", file=sys.stderr, flush=True)
        return {"ok": False, "note": "模型这次没有按格式回答"}, "模型这次没有按格式回答", False
    kept, dropped = gate(obj, job)
    return {"ok": True, "products": kept, "dropped": dropped, "pages": list(job.pages)}, "", False


# ---------------------------------------------------------------- 一单存一份、什么时候重判（2026-10-15）

#: 一单的判断存在读后记录那张表里（`facts_store`，公司共享；表不在退回本机）的键：`cap-order-<连的是哪个库>-<订单编号>`。
#: 用户 2026-10-15：「只有文件夹里新加了文件再重新判，已经判过的保存就行。每次重判token消耗感觉很严重」——原先按「交给模型的
#: 那一整段」的指纹存，人补答一格、AI 重读一份文件、知识库改一页，那一段就变了、整单再判一次。现在一单一份，**只有文件夹里
#: 出现了这份判断没见过的文件才重判**；带上库的摘要（`db_identity.db_key`），换到别家库的同号订单不认错。
ORDER_PREFIX = "cap-order-"
NO_KNOWLEDGE_SAID = "知识库里没有挑得出的公司知识，判断不了"
_NO_KNOWLEDGE_NOTE = "知识库里没有挑得出的公司知识"


def order_key(order_id) -> str:
    from bll.store.db_identity import db_key

    return f"{ORDER_PREFIX}{db_key()}-{int(order_id)}"


def file_ids(data) -> list[int]:
    """这一单文件夹里的客户资料的编号（`evidence.load` 列的那几份：导出文书、台账、转格式产物本来就不在里面）。"""
    out: set = set()
    for f in getattr(data, "files", None) or []:
        try:
            out.add(int(f.get("id")))
        except (TypeError, ValueError, AttributeError):
            continue
    return sorted(out)


def stored_for(conn, order_id) -> dict | None:
    """这一单存着的那一份判断（没有回 None）。一条查询，永不抛。"""
    if order_id is None:
        return None
    try:
        from bll.inbox import facts_store

        got = facts_store.get(conn, order_key(order_id), SPEC_VERSION)
    except Exception:  # noqa: BLE001
        _log.exception("收件箱取工厂能力判断出错")
        return None
    return got if isinstance(got, dict) else None


def new_files(record: dict | None, data) -> list[int]:
    """文件夹里有、存着的那份判断没见过的文件（判的时候还没读完的那几份也算没见过）。没有判断回空表。"""
    if not isinstance(record, dict):
        return []
    seen: set = set()
    for x in record.get("files") or []:
        try:
            seen.add(int(x))
        except (TypeError, ValueError):
            continue
    return [i for i in file_ids(data) if i not in seen]


def needs_judging(record: dict | None, data, *, has_products: bool) -> bool:
    """该不该交给后台判：没有产品不判；没判过、文件夹里有新文件才判。
    **补答、AI 重读文件、知识库改了页、换了模型都不重判**（用户 2026-10-15），要重判由人点「让 AI 读一遍」。
    上次知识库里一页都挑不出（`no_knowledge_record`，没问模型）的照「没判过」算：知识库补上之后就判。"""
    if not has_products:
        return False
    if record is None or record.get("no_knowledge"):
        return True
    return bool(new_files(record, data))


def finish(record: dict, job: Job | None, data, *, unsettled=(), judged_at: str = "") -> dict:
    """要存的那一份：判断本身 + 判的时候这一单有哪几份文件（还没读完的不算进去：读完了照「新文件」再判）、
    交给模型的那一段的指纹（新文件读完、交给模型的那一段一个字没变时不再问模型，只记下见过它）、产品名与行数、判的时间。"""
    from bll import clock

    skip = set()
    for i in unsettled or ():
        try:
            skip.add(int(i))
        except (TypeError, ValueError):
            continue
    out = {k: v for k, v in dict(record).items()
           if k not in ("files", "key", "names", "lines", "omitted", "judged_at")}
    out["files"] = [i for i in file_ids(data) if i not in skip]
    out["key"] = job.key if job is not None else ""
    out["names"] = list(job.products) if job is not None else []
    out["lines"] = dict(job.lines) if job is not None else {}
    out["omitted"] = list(job.omitted) if job is not None else []
    out["judged_at"] = judged_at or clock.now_str()
    return out


def no_knowledge_record(job: Job, data) -> dict:
    """知识库里一页都挑不出时存的那一份（后台整理交给模型的那一段时才知道，不问模型）：界面线程那条照它说「知识库里没有…」，
    与后台交的一字不差；知识库补上之后照「没判过」判（`needs_judging`）。"""
    return finish({"ok": False, "no_knowledge": True, "note": _NO_KNOWLEDGE_NOTE}, job, data)


def store(conn, order_id, record: dict, settings: dict) -> str:
    """存这一单的判断。返回存在哪儿（「公司库」/「本机」/ 空串 = 没存成）。"""
    from bll.inbox import facts_store

    model = str(params(settings).get("model") or (settings.get("ai") or {}).get("model") or "")
    return facts_store.put(conn, order_key(order_id), record, model=model, spec_version=SPEC_VERSION)


# ---------------------------------------------------------------- 变成页签上那一组

def verdict_of(record: dict | None, *, has_products: bool = True) -> Verdict:
    """存着的判断 → `capability.Verdict`（页签、卡片、AI 工具照旧摆）。没判过的写「判断不了（AI 还没按知识库判）」。"""
    v = Verdict()
    if record is None:
        if not has_products:
            v.status, v.summary = "none", "没有产品明细，判断不了"
        else:
            v.status, v.summary = UNKNOWN, NOT_YET
        return v
    if record.get("no_knowledge"):
        v.status, v.summary = "none", NO_KNOWLEDGE_SAID
        return v
    v.total = len(record.get("names") or record.get("products") or [])
    if not record.get("ok"):
        v.status, v.summary = UNKNOWN, f"判断不了（AI 这次没判成：{record.get('note') or '没说原因'}）"
        return v
    lines = record.get("lines") if isinstance(record.get("lines"), dict) else {}
    counts = {OK: 0, OUTSOURCE: 0, UNKNOWN: 0, CONFIRM: 0}
    groups = []
    for p in record.get("products") or []:
        if not isinstance(p, dict):
            continue
        status = p.get("verdict") if p.get("verdict") in counts else UNKNOWN
        counts[status] += 1
        rows = [r for r in p.get("reasons") or [] if isinstance(r, dict)]
        # 一种产品下的理由结论不一样时（能做的尺寸 + 外协的工序），每条前面写它自己的结论
        mixed = len({r.get("verdict") for r in rows if r.get("verdict")}) > 1
        reasons = [(f"{_VERDICT_ZH.get(r.get('verdict'), '')}：" if mixed and r.get("verdict") in _VERDICT_ZH else "")
                   + (f"{r['why']}（依据：{r['quote']}）" if r.get("quote") else str(r.get("why") or ""))
                   for r in rows]
        try:
            n_lines = int(lines.get(p.get("product"), 0) or 0)
        except (TypeError, ValueError):
            n_lines = 0
        groups.append(GroupVerdict(str(p.get("product") or ""), status, n_lines, reasons))
    v.groups = sorted(groups, key=lambda g: -_RANK.get(g.status, 0))
    total = len(groups)
    if counts[OUTSOURCE]:
        v.status = OUTSOURCE if counts[OUTSOURCE] == total else "partial"
        v.summary = "需外协" if counts[OUTSOURCE] == total else f"部分外协（{counts[OUTSOURCE]} 种产品）"
        v.chip = "需外协" if counts[OUTSOURCE] == total else f"外协 {counts[OUTSOURCE]} 种"
        if counts[UNKNOWN]:
            v.summary += f"，另有 {counts[UNKNOWN]} 种判断不了"
    elif counts[UNKNOWN]:
        v.status = UNKNOWN
        v.summary = f"判断不了（{counts[UNKNOWN]} 种产品）"
    elif counts[CONFIRM]:
        v.status = CONFIRM
        v.summary = f"要确认（{counts[CONFIRM]} 种产品）"
    else:
        v.status = OK
        v.summary = "工厂能做"
    return v


def notes_of(record: dict | None, fresh=()) -> list[str]:
    """「说明」组里那几句（数据）：什么时候按哪几页公司知识判的、哪几页因为太长没带、AI 给的哪几条没过核对、
    文件夹里有几份文件是判过之后才加的（还没按它们重判）。"""
    out: list[str] = []
    if record is None:
        return out
    if record.get("ok"):
        when = str(record.get("judged_at") or "")[:16]
        pages = record.get("pages") or []
        head = f"工厂能不能做是 {REVIEW_SAID}" + (f"（{when} 判的）" if when else "")
        out.append(head + (f"；用到的公司知识：{'、'.join(str(p) for p in pages)}" if pages else ""))
        omitted = record.get("omitted") or []
        if omitted:
            out.append(f"工厂能不能做那次没带上的公司知识（太长装不下）：{'、'.join(str(p) for p in omitted)}")
        dropped = record.get("dropped") or []
        if dropped:
            out.append(f"工厂能不能做里 AI 给的有 {len(dropped)} 条没过核对、没采用："
                       + "；".join(dropped[:3]) + ("……" if len(dropped) > 3 else ""))
    if fresh and not record.get("no_knowledge"):
        out.append(f"文件夹里有 {len(fresh)} 份文件是判工厂能不能做之后才加的，还没按它们重判")
    return out


__all__ = ["Job", "prepare", "judge", "gate", "store", "stored_for", "verdict_of", "notes_of", "params", "enabled",
           "product_groups", "payload_text", "knowledge_for", "needs_judging", "new_files", "file_ids", "finish",
           "no_knowledge_record", "order_key", "NOT_YET", "NO_KNOWLEDGE_SAID", "KEY_PREFIX", "ORDER_PREFIX",
           "DEFAULTS"]
