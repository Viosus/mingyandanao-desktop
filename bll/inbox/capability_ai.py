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
  （不许因为它被拿掉就落到更轻的结论上）。漏判的产品记成「判断不了」。
- 结果恒是 **AI 判断、要人核**，不进任何写库的判定。2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）
  ——页签上「AI 按知识库判的，需人工核对」、「判断不了（AI 还没按知识库判 / AI 这次没判成：…）」括号里那半截、
  理由格里「AI 给的依据核不上本厂资料」「AI 没说为什么」「AI 没判这一种」、「说明」里「用到的公司知识」「没带上的公司知识」
  「AI 给的有 N 条没过核对」「有 N 份文件是判之后才加的」都删了；闸门、存着的那几格（pages / omitted / dropped）照旧。

花钱的地方与怎么省（用户点名「比较耗 token」，**费用高了回来改这里**）
------------------------------------------------------------------
- 一单一次模型调用（`model`，缺省同读文件那一档 `ai.model`），只在**后台**跑（`activity/inbox_board.InboxWorker`），界面线程只查存着的；
- **一单存一份**（`facts_store`，键 `cap-order-<库>-<订单>`，与读后记录同一张表、公司共享），记着判的时候这一单有哪几份文件
  （2026-10-15 用户「只有文件夹里新加了文件再重新判，已经判过的保存就行」）：**只有文件夹里出现了它没见过的文件才重判**，
  而且要等新文件读完；读完之后交给模型的那一段一个字没变（新文件里没有新东西）也不问模型、只记下见过它。
  补答、AI 重读文件、知识库改页、换模型都不重判；人点「让 AI 读一遍」才整单重判。文件删了不重判；
  **存着的判断里没判出来的那几种自动补判、只补那几种、每种只补一次**（2026-10-22，`unsettled_names` / `merge_partial`）；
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
#: `review_rows`（2026-10-19 工艺审核，`bll/inbox/process_review`）：AI 把知识库读成参数表、程序逐片判；同 `process_review.DEFAULTS`
DEFAULTS = {"enabled": True, "model": "", "max_rows_per_product": 30, "knowledge_chars": 8000, "review_rows": True,
            "review_model": "", "review_runs": 2}
#: 这几项是订单本身的信息，不交给模型判工厂能不能做
_NOT_PROCESS = ("salesman", "order_date", "customer", "project_name", "contact_phone", "invoice_info",
                "product_detail", "sizes", "rebate", "transport", "delivery_address", "packaging",
                # 2026-10-21 下单信息表（新）加的：交期、价格不是加工要求
                "delivery_date", "price")
#: 理由配的原文最长多少字（提示词里说 80；真跑模型常抄一整句一百来字，逐字对得上就收，
#: 再长就是把一整段资料抄过来当依据，说明不了哪一句是理由）
_QUOTE_MAX = 150
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
#: 一条理由（why）最长多少字（提示词说 40）。2026-10-15 真跑：思考链关着时 flash 会把一整段推理写进 why（一条两千多字），
#: 那不是理由，不收
_WHY_MAX = 120
#: 比大小的说法（2026-10-20 用户报新华强一单：模型写「最长边6809超过双室钢化炉限制」，原文是「双室不超过 9000」——
#: 6809 根本不超过 9000）。程序拿这一单的尺寸与原文里的上下限核一遍，说反了的那一条不收（`false_comparison`）
#: 前面带着「不 / 未 / 没 / 没有 / 无」的不算（「不超过 3600」「没有小于」是说没超，不是说超了）
_NOT_BEFORE = r"(?<![不未没无])(?<!没有)"
_OVER_WORDS = _NOT_BEFORE + r"(?:超过|超出|超长|超宽|超限|大于|高于|长于|宽于)"
_UNDER_WORDS = _NOT_BEFORE + r"(?:小于|不足|低于|短于|窄于)"
_OVER_RE = re.compile(_OVER_WORDS)
_UNDER_RE = re.compile(_UNDER_WORDS)
_BIG_NUM = r"(\d{3,}(?:\.\d+)?)"
#: 理由里自己写明了两个数：「6809 超过 9000」「短边 250 小于最小 300」
_PAIR_OVER_RE = re.compile(_BIG_NUM + r"[^\d，。；,;]{0,16}?(?:" + _OVER_WORDS + r")[^\d，。；,;]{0,16}?" + _BIG_NUM)
_PAIR_UNDER_RE = re.compile(_BIG_NUM + r"[^\d，。；,;]{0,16}?(?:" + _UNDER_WORDS + r")[^\d，。；,;]{0,16}?" + _BIG_NUM)
#: 原文里写着的上限 / 下限（只认这几种写法；认不全时少认几个——少认只会让说反了的漏过去，不会把说对了的错删）
_UPPER_RES = (re.compile(r"(?:不超过|不大于|不得超过|不能超过|不可超过|最大|最长|最宽|上限|至多|超过)\s*" + _BIG_NUM),
              re.compile(_BIG_NUM + r"\s*(?:mm|毫米)?\s*(?:以内|以下|之内)"),
              re.compile(r"\d+(?:\.\d+)?\s*(?:mm)?\s*[～~至]\s*" + _BIG_NUM),
              re.compile(r"(?:最大|最长|版面)\s*\d+(?:\.\d+)?\s*[×xX*＊]\s*" + _BIG_NUM))
_LOWER_RES = (re.compile(r"(?:不小于|不低于|不少于|不得小于|最小|最短|最窄|下限|至少)\s*" + _BIG_NUM),
              re.compile(_BIG_NUM + r"\s*(?:mm|毫米)?\s*(?:以上|之上)"),
              re.compile(_BIG_NUM + r"\s*(?:mm)?\s*[～~至]\s*\d"),
              re.compile(r"最小\s*\d+(?:\.\d+)?\s*[×xX*＊]\s*" + _BIG_NUM))
_DATE_RE = re.compile(r"\d{4}\s*[-./年]\s*\d{1,2}\s*[-./月]\s*\d{1,2}\s*日?")
#: 还没判过的那一单页签上写的（2026-10-15 起不带「（AI 还没按知识库判）」）
NOT_YET = "判断不了"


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
    sizes: list = field(default_factory=list)          # 这一单逐行的宽、高（闸门核比大小用，2026-10-20）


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


def current_names(pieces) -> list[str]:
    """这一单现在有哪几种产品（`product_groups` 的名字，同交给模型的那几种）。"""
    return [g["name"] for g in product_groups(pieces)]


def payload_text(data, items, pieces, settings: dict, said=(), *, only=None) -> tuple[str, list, dict]:
    """「这一单的产品」那一段：每种产品、行数片数、最长边 / 最短边、逐行尺寸（有上限），这一单着落的加工要求，加工要求原文。
    返回 (正文, 产品名表, {产品名: 行数})。`only`：只摆这几种产品（补判没判出来的那几种，2026-10-22）。"""
    cap = params(settings)["max_rows_per_product"]
    groups = product_groups(pieces)
    if only is not None:
        wanted = {norm_text(n) for n in only}
        groups = [g for g in groups if norm_text(g["name"]) in wanted]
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


def prepare(data, items, pieces, settings: dict, *, conn=None, pages=None, said=(), only=None) -> Job | None:
    """这一单要交给模型判的东西；没有产品、或知识库里一页都挑不出时回 None（调用方各说各的原因，不调模型）。
    `said`：AI 读文件时抄下的加工要求原句（`InboxResult.requirements`）。`only`：只判这几种产品（`unsettled_names`）。"""
    if not pieces:
        return None
    payload, names, counts = payload_text(data, items, pieces, settings, said, only=only)
    if not names:
        return None
    knowledge, included, omitted = knowledge_for(payload, conn=conn, pages=pages,
                                                 budget=params(settings)["knowledge_chars"])
    if not knowledge:
        return Job(key="", payload=payload, knowledge="", products=names, lines=counts, sizes=sizes_of(pieces))
    model = str(params(settings).get("model") or (settings.get("ai") or {}).get("model") or "")
    sig = hashlib.sha1(json.dumps([SPEC_VERSION, model, _prompt_rules(), payload, knowledge],
                                  ensure_ascii=False).encode("utf-8")).hexdigest()
    return Job(key=f"{KEY_PREFIX}{sig}", payload=payload, knowledge=knowledge, products=names, lines=counts,
               pages=included, omitted=omitted, sizes=sizes_of(pieces))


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
            if verdict in (CONFIRM, OUTSOURCE) and false_comparison(why, quote, job.sizes):
                # 比大小说反了（「6809 超过 9000」）：这一条不收，也不当成「核不上」把这种产品拖成判断不了
                dropped.append(f"「{name}」：「{why}」比大小说反了")
                continue
            reasons.append({"verdict": verdict, "why": why, "quote": quote})
        if not given and said is None:
            dropped.append(f"「{name}」的结论「{item.get('verdict')}」认不出")
            continue
        worst = max((_RANK[r["verdict"]] for r in reasons), default=-1)
        if lost_worst > worst:
            # 说得更重的那一条核不上：不能就此当它没说过，也不能照它说的定。补一条没有理由的「判断不了」
            # （2026-10-15 起理由格空着，不写「AI 给的依据核不上」；为什么记在 dropped 里）
            reasons.append({"verdict": UNKNOWN, "why": "", "quote": ""})
            dropped.append(f"「{name}」最要紧的那一条依据核不上，改成判断不了")
        if not reasons:
            reasons = [{"verdict": UNKNOWN, "why": "", "quote": ""}]
        top = max(reasons, key=lambda r: _RANK[r["verdict"]])["verdict"]
        kept[name] = {"product": name, "verdict": top, "reasons": reasons}
    for name in job.products:
        if name not in kept:
            kept[name] = {"product": name, "verdict": UNKNOWN, "reasons": [{"verdict": UNKNOWN, "why": "", "quote": ""}]}
    return [kept[n] for n in job.products], dropped


#: 结论的轻重（产品的结论取站得住的理由里最重的那一档；`verdict_of` 排序也用它）
_RANK = {OK: 0, CONFIRM: 1, UNKNOWN: 2, OUTSOURCE: 3}
_VERDICT_ZH = {code: zh for zh, code in VERDICT_CODES.items()}


def _bounds(text: str, patterns) -> list[float]:
    text = _DATE_RE.sub(" ", str(text or ""))
    out: list[float] = []
    for rx in patterns:
        for m in rx.finditer(text):
            try:
                out.append(float(m.group(1)))
            except (TypeError, ValueError):
                continue
    return out


def false_comparison(why: str, quote: str, sizes) -> bool:
    """这一条理由比大小说反了没有（2026-10-20）。`sizes` = 这一单逐行的宽、高（毫米）。

    只核**说得出两个数**的：理由里那个数得是这一单的一个尺寸（不然不知道它在比什么）；
    「A 超过 / 大于 B」理由里自己写了 B 就拿 A 与 B 比，没写就拿原文里写着的上限比——**A 一个上限都不超过**才算说反了
    （取最小的那个上限比：认错一个数只会让这里少删，不会把说对了的删掉）。「小于 / 不足」反过来对下限。"""
    why = _DATE_RE.sub(" ", str(why or ""))
    dims = set()
    for s in sizes or ():
        try:
            dims.add(round(float(s), 1))
        except (TypeError, ValueError):
            continue
    if not dims:
        return False

    def is_dim(n: str) -> bool:
        try:
            return round(float(n), 1) in dims
        except ValueError:
            return False

    for m in _PAIR_OVER_RE.finditer(why):
        if is_dim(m.group(1)) and not is_dim(m.group(2)) and float(m.group(1)) <= float(m.group(2)):
            return True
    for m in _PAIR_UNDER_RE.finditer(why):
        if is_dim(m.group(1)) and not is_dim(m.group(2)) and float(m.group(1)) >= float(m.group(2)):
            return True
    said = [float(n) for n in re.findall(r"\d{3,}(?:\.\d+)?", why) if is_dim(n)]
    if not said:
        return False
    if _OVER_RE.search(why) and not _PAIR_OVER_RE.search(why):
        uppers = [u for u in _bounds(f"{why}\n{quote}", _UPPER_RES) if round(u, 1) not in dims]
        if uppers and max(said) <= min(uppers):
            return True
    if _UNDER_RE.search(why) and not _PAIR_UNDER_RE.search(why):
        lowers = [lo for lo in _bounds(f"{why}\n{quote}", _LOWER_RES) if round(lo, 1) not in dims]
        if lowers and min(said) >= max(lowers):
            return True
    return False


def sizes_of(pieces) -> list[float]:
    """这一单逐行的宽、高（毫米，`false_comparison` 用）。"""
    out: list[float] = []
    for p in pieces or []:
        for v in (getattr(p, "width", ""), getattr(p, "height", "")):
            n = pm._num(v)                                    # noqa: SLF001 - 同一份读法
            if n is not None:
                out.append(n)
    return out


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


#: 散件审单（2026-11-08 用户「随便放进去几个文件也应该能审」，`bll/inbox/loose.py`）：几份不属于任何一单的文件判出来的那一份
#: 按这几份文件的内容存（`cap-set-<库>-<这几份的审单键>`）——同样几份文件再审不再判；放进新建的文件夹、全数搬进去时抄给那一单
SET_PREFIX = "cap-set-"


def set_key(audit_key: str) -> str:
    from bll.store.db_identity import db_key

    return f"{SET_PREFIX}{db_key()}-{str(audit_key)}"


def key_for(order_id, audit_key: str = "") -> str:
    """一份判断存在哪个键：有订单的照旧 `cap-order-…`；散件（没有订单、带着审单键）→ `cap-set-…`；两样都没有 → 空串（不存不取）。
    **订单编号 ≤ 0 绝不拼成 `cap-order-…-0`**：那样所有散件会共用一份判断。"""
    try:
        oid = int(order_id) if order_id is not None else 0
    except (TypeError, ValueError):
        oid = 0
    if oid > 0:
        return order_key(oid)
    return set_key(audit_key) if str(audit_key or "") else ""


def stored_at(conn, key: str) -> dict | None:
    """这个键下存着的那一份判断（没有 / 键是空串回 None）。一条查询，永不抛。"""
    if not key:
        return None
    try:
        from bll.inbox import facts_store

        got = facts_store.get(conn, key, SPEC_VERSION)
    except Exception:  # noqa: BLE001
        _log.exception("收件箱取工厂能力判断出错")
        return None
    return got if isinstance(got, dict) else None


def store_at(conn, key: str, record: dict, settings: dict) -> str:
    """存到这个键下。返回存在哪儿（「公司库」/「本机」/ 空串 = 没存成；键是空串不存）。"""
    if not key:
        return ""
    from bll.inbox import facts_store

    model = str(params(settings).get("model") or (settings.get("ai") or {}).get("model") or "")
    return facts_store.put(conn, key, record, model=model, spec_version=SPEC_VERSION)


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
    """这一单存着的那一份判断（没有回 None）。一条查询，永不抛。没有订单（None、≤ 0 的散件）回 None。"""
    try:
        if order_id is None or int(order_id) <= 0:
            return None
    except (TypeError, ValueError):
        return None
    return stored_at(conn, order_key(order_id))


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


def needs_judging(record: dict | None, data, *, has_products: bool, names=None, sizes=None,
                  fixed_set: bool = False) -> bool:
    """该不该交给后台判：没有产品不判；没判过、文件夹里有新文件才整单判；
    存着的判断里有几种产品没判出来（`unsettled_names`，2026-10-22）只补判那几种。
    **补答、AI 重读文件、知识库改了页、换了模型都不重判**（用户 2026-10-15），要整单重判由人点「让 AI 读一遍」。
    上次知识库里一页都挑不出（`no_knowledge_record`，没问模型）的照「没判过」算：知识库补上之后就判。
    `names` / `sizes`：这一单现在的产品名与逐行宽高（不给就不看补判那一条）。
    `fixed_set`：散件审单（`cap-set-…`，按这几份文件的内容存）——那一份判断就是这几份文件的，不看「新文件」那一条
    （同样内容换了编号登记也是同一份）。"""
    if not has_products:
        return False
    if record is None or record.get("no_knowledge"):
        return True
    if not fixed_set and new_files(record, data):
        return True
    return names is not None and bool(unsettled_names(record, names, sizes))


# ---------------------------------------------------------------- 只补判没判出来的那几种（2026-10-22）
#
# 用户 2026-10-22：「可以有自动重判，但不是全盘重判，只重判没判出来的可以嘛？」。起因：新华强一单存着的判断是「6809 超过 9000」
# 判的外协，比大小那道闸门（`false_comparison`）之后摆不出来、只剩一句没有理由的「判断不了」；西安 miumiu 一单的产品名原先是
# 文件名与整行尺寸（`products.product_name` 收拾过之后名字变了），存着的判断里找不到这几种。
# 「没判出来」= 这一单现在有、存着的判断里没有的；或者判了「判断不了」却一句理由都没有的（闸门补的、比大小说反了删光的）。
# 模型自己说了「判断不了」并给了理由的（「本厂资料里没写…」）是判出来了，不补——再问一遍还是那句。
# 每种只补一次（`retried`），补完还没判出来的等文件夹里有新文件整单重判、或人点「让 AI 读一遍」，不来回问。

def _norm(name) -> str:
    return norm_text(str(name or "")) or str(name or "")


def _effective(p: dict, sizes) -> tuple[str, list]:
    """存着的一种产品摆出来是什么结论、哪几条理由：比大小说反了的理由不算，结论按剩下的重算（同 `verdict_of`）。"""
    status = p.get("verdict") if p.get("verdict") in _RANK else UNKNOWN
    rows = [r for r in p.get("reasons") or [] if isinstance(r, dict)]
    if sizes:
        kept = [r for r in rows if not (r.get("verdict") in (CONFIRM, OUTSOURCE)
                                        and false_comparison(str(r.get("why") or ""), str(r.get("quote") or ""),
                                                             sizes))]
        if len(kept) != len(rows):
            rows = kept or [{"verdict": UNKNOWN, "why": "", "quote": ""}]
            status = max((r.get("verdict") for r in rows if r.get("verdict") in _RANK),
                         key=lambda s: _RANK[s], default=UNKNOWN)
    return status, rows


def _said_unknown(rows) -> bool:
    """理由里有没有模型自己说的「判断不了」（带一句理由的）。"""
    for r in rows:
        why = str(r.get("why") or "").strip()
        if r.get("verdict") == UNKNOWN and why and why not in _OLD_PLACEHOLDER_WHYS:
            return True
    return False


def unsettled_names(record: dict | None, names, sizes=None) -> list[str]:
    """这一单现在的产品里，存着的那份判断没判出来的那几种（见上）。只看判成了的那一份；补过一次的不再补。"""
    if not isinstance(record, dict) or not record.get("ok") or record.get("no_knowledge"):
        return []
    stored = {_norm(p.get("product")): p for p in record.get("products") or [] if isinstance(p, dict)}
    retried = {_norm(n) for n in record.get("retried") or []}
    out: list[str] = []
    for name in names or []:
        key = _norm(name)
        if key in retried or name in out:
            continue
        p = stored.get(key)
        if p is None:
            out.append(name)
            continue
        status, rows = _effective(p, sizes)
        if status == UNKNOWN and not _said_unknown(rows):
            out.append(name)
    return out


def merge_partial(record: dict, got: dict | None, attempted) -> dict:
    """补判的结果并进存着的那一份：补判成了的那几种换上新的，别的原样；补过的记进 `retried`（成没成都记，不来回问）。
    `got` 是 `judge` 交回的那一份（没按格式回答、被截断的那种 `ok` 是假：只记下补过）。"""
    out = dict(record)
    products = {_norm(p.get("product")): p for p in record.get("products") or [] if isinstance(p, dict)}
    order = list(products)
    if isinstance(got, dict) and got.get("ok"):
        for p in got.get("products") or []:
            if not isinstance(p, dict):
                continue
            key = _norm(p.get("product"))
            if key not in products:
                order.append(key)
            products[key] = p
        out["dropped"] = list(record.get("dropped") or []) + list(got.get("dropped") or [])
        out["pages"] = list(dict.fromkeys(list(record.get("pages") or []) + list(got.get("pages") or [])))
    out["products"] = [products[k] for k in order]
    out["retried"] = sorted({_norm(n) for n in record.get("retried") or []} | {_norm(n) for n in attempted or []})
    return out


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
    """存这一单的判断。返回存在哪儿（「公司库」/「本机」/ 空串 = 没存成）。没有订单（None、≤ 0 的散件）不存——散件走 `store_at`。"""
    try:
        if order_id is None or int(order_id) <= 0:
            return ""
    except (TypeError, ValueError):
        return ""
    return store_at(conn, order_key(order_id), record, settings)


# ---------------------------------------------------------------- 变成页签上那一组

def verdict_of(record: dict | None, *, has_products: bool = True, sizes=None, names=None) -> Verdict:
    """存着的判断 → `capability.Verdict`（页签、卡片、AI 工具照旧摆）。没判过的、没判成的都写「判断不了」。
    `sizes`（这一单逐行的宽、高）给了的话，存着的理由里比大小说反了的不摆（2026-10-20：比大小那道闸门之前存下的判断
    照样要核；这种产品的结论按剩下那几条重算，一条都不剩写「判断不了」）。
    `names`（这一单现在的产品名）给了的话，只摆这几种：存着的判断里有、这一单已经没有的不摆（原先当成产品的文件名、整行尺寸），
    这一单有、存着的判断里还没有的写「判断不了」（后台补判，2026-10-22）。"""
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
        v.status, v.summary = UNKNOWN, NOT_YET           # 没判成的原因记在 note 里，界面上不说（2026-10-15）
        return v
    lines = record.get("lines") if isinstance(record.get("lines"), dict) else {}
    counts = {OK: 0, OUTSOURCE: 0, UNKNOWN: 0, CONFIRM: 0}
    groups = []
    stored = [p for p in record.get("products") or [] if isinstance(p, dict)]
    if names is not None:
        by_name = {_norm(p.get("product")): p for p in stored}
        stored = [by_name.get(_norm(n)) or {"product": n, "verdict": UNKNOWN, "reasons": []} for n in names]
        v.total = len(stored)
    for p in stored:
        status, rows = _effective(p, sizes)
        counts[status] += 1
        # 一种产品下的理由结论不一样时（能做的尺寸 + 外协的工序），每条前面写它自己的结论
        mixed = len({r.get("verdict") for r in rows if r.get("verdict")}) > 1
        items = [(r.get("verdict"), t) for r, t in ((r, _reason_text(r, mixed)) for r in rows) if t]
        reasons = [t for _v, t in items]
        try:
            n_lines = int(lines.get(p.get("product"), 0) or 0)
        except (TypeError, ValueError):
            n_lines = 0
        groups.append(GroupVerdict(str(p.get("product") or ""), status, n_lines, reasons, items))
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


#: 2026-10-15 之前闸门补的那几条没有理由的「判断不了」，理由格写的是这几句（讲 AI 怎么回事）；存着的老判断照旧摆，
#: 这几句不摆
_OLD_PLACEHOLDER_WHYS = frozenset({"AI 给的依据核不上本厂资料", "AI 没说为什么", "AI 没判这一种"})


def _reason_text(r: dict, mixed: bool) -> str:
    """一条理由摆成的字：「（结论：）理由（依据：原文）」。没有理由也没有原文的（闸门补的「判断不了」）只在几种结论混着时
    写它的结论；什么都没有回空串（不摆）。"""
    why = str(r.get("why") or "")
    if why in _OLD_PLACEHOLDER_WHYS:
        why = ""
    body = f"{why}（依据：{r['quote']}）" if r.get("quote") else why
    zh = _VERDICT_ZH.get(r.get("verdict"), "") if mixed else ""
    if zh and body:
        return f"{zh}：{body}"
    return zh or body


__all__ = ["Job", "prepare", "judge", "gate", "store", "stored_for", "verdict_of", "params", "enabled",
           "product_groups", "payload_text", "knowledge_for", "needs_judging", "new_files", "file_ids", "finish",
           "no_knowledge_record", "order_key", "NOT_YET", "NO_KNOWLEDGE_SAID", "KEY_PREFIX", "ORDER_PREFIX",
           "DEFAULTS", "false_comparison", "sizes_of", "current_names", "unsettled_names", "merge_partial",
           "SET_PREFIX", "set_key", "key_for", "stored_at", "store_at"]
