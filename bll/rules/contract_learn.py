"""每天后台拿「已制合同」改转合同的规则（2026-10-19）。

用户：「专门设计一个放已经制好的合同的地方，每天自动对已经完成的合同进行分析，以此改进转合同功能的ai规矩上的不足。」

**做法照 10-16 比对组那一套，只是没人在场**：员工把开好的成品合同放进订单文件夹「已制合同」那一格
（`files.doc_kind = contract_final`，`bll/store/customer_overview.FINAL_CONTRACT_KIND`）；这里每天看一遍，
对每一张还没分析过的单：

1. 拿这一单文件夹里的客户资料（`customer_overview.order_file_rows`：合同、料单、下单资料……不含图纸）当原件，
   **照现在生效的规则**走整理页同一条路转一份加工承揽合同（`bll/rules/trial.convert`，不带草稿；产物落
   `cache/rule_trial/`、不登记、不进回执）——这是「今天的规则会开出什么」；
2. 程序逐格对照员工那份与试转那份（`bll/rules/contract_diff`，判差异的是程序）；没有差异就只存一份样本；
3. 有差异时问一次强模型（`config/prompt_contract_learn.md`）：把差异分四类（写法 → 起草规则；员工自己知道的；
   程序或本厂资料管的；要人拍板的），只对第一类起草规则——**模型起草、程序把关、人确认**：
   起草的每一条要点名依据哪几行差异（逐字是程序对出来的那几行）、改的是哪一条要是库里真有的规则（随程序发的程序规则
   改不了，照 `store.propose` 的闸）；交上去一律**待确认**（铁律 2：数字与规矩不由模型静默落地），
   提议人写「每日合同分析（谁登录着）」，依据（`source_text`）写明订单号、对照的两份、差异几处，审核的人在
   「AI 规矩」页签里看得见；草稿里带着这一单原话的（`bll/rules/leak_check`）也写进依据；
4. 把这一单存成规则样本（`bll/rules/samples`：原件 + 员工那份）——之后试任何规则都拿它回归，
   **它同时就是「这一份已制合同分析过了」的记号**（公司共享：另一台机器不再重分析）。

**频率与花钱**：壳层定时器（`activity/contract_learn_task.py`）启动后 `FIRST_DELAY_MIN` 分钟看第一眼、之后每
`check_every_min` 分钟看一眼本机一个小 JSON；一天最多跑一次（`min_hours`），一次最多 `max_orders` 单，每单
一次试转（填表 + 复查，一到三次模型调用）+ 一次起草调用；没有新的已制合同一个模型都不调。
模型是演示模式、没配齐、连不上库：不跑、不改状态，下次再看。

**不做的**：不自动确认任何规则；不替人删差异；不碰成品合同本身。一个字都不上屏（铁律 12：不是人刚做的事）。
纯 bll、零 Qt。
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

#: 测试与自检置 False：壳层不起定时器（conftest 会话级兜底）
AUTO = True
#: 提议人 / 存样本的人那一格的开头（后面接「（谁登录着）」）
WRITER = "每日合同分析"
STATE_NAME = "contract_learn_state.json"
#: 读已制合同的读法改过一次就换一个（2026-12-12：Word、压缩包、别家模板起读得出了）：本机记着的「读不出、不再读」那一串作废一次，
#: 原先读不出的再试一回（还读不出的、没有原件的照旧记回去，那一步不调模型）
READ_REV = "2026-12-12"
_TS = "%Y-%m-%d %H:%M:%S"
#: 这一路只认加工承揽合同（成品合同就是它）
LAYOUT = "contract"
#: 对照两边怎么叫（同 `rule_learn_tools` 的试转：差异行才比得上）
NAMES = ("人工", "试转")
#: 兜底提示词（`config/prompt_contract_learn.md` 读不到时用；随包那份才是正本）
FALLBACK_PROMPT = ("你是玻璃深加工厂的营运主管。下面是程序对照出来的差异（员工开的合同 vs 按现有规则转出的合同）。"
                   "只把属于「写法」的差异起草成规则，员工自己知道的、程序管的、要人拍板的不写。"
                   '只输出一个 JSON：{"proposals": [{"rule_id": "", "title": "", "body": "", "lines": []}], "skipped": []}')

DEFAULTS: dict = {
    "enabled": True,
    "min_hours": 20,          # 两次之间至少隔这么久（一天一次）
    "retry_hours": 6,         # 没跑成之后隔多久再试
    "check_every_min": 60,    # 壳层多久看一眼本机那个小 JSON
    "max_orders": 3,          # 一次最多分析几单（每单一次试转 + 一次起草）
    "max_originals": 6,       # 一单最多拿几份原件去转
    "max_proposals": 3,       # 一单最多交几条规则
    "lookback_days": 90,      # 只看最近多少天放进去的已制合同
    "model": "",              # 起草用的模型；留空 = ai_routing.yaml 的强模型（heavy_model），再空 = llm.yaml text 段
}


# ---------------------------------------------------------------- 配置

def _int(conf: dict, key: str, default: int, lo: int, hi: int) -> int:
    try:
        value = float(conf.get(key) if conf.get(key) is not None else default)
        if value != value:          # NaN
            raise ValueError
    except (TypeError, ValueError, OverflowError):
        value = default
    return int(max(lo, min(hi, value)))


def settings(cfg: dict | None = None) -> dict:
    """`knowledge.yaml` 的 `rule_learn.daily` 段，逐项盖在代码缺省上；数字越界夹回去。"""
    out = dict(DEFAULTS)
    try:
        from bll.knowledge.config import settings as _knowledge_settings

        got = ((_knowledge_settings(cfg) or {}).get("rule_learn") or {}).get("daily") or {}
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        got = {}
    if not isinstance(got, dict):
        got = {}
    enabled = got.get("enabled", DEFAULTS["enabled"])
    out["enabled"] = enabled is True or str(enabled).strip().lower() in ("true", "yes", "on", "1")
    out["min_hours"] = _int(got, "min_hours", DEFAULTS["min_hours"], 1, 24 * 30)
    out["retry_hours"] = _int(got, "retry_hours", DEFAULTS["retry_hours"], 1, 24 * 30)
    out["check_every_min"] = _int(got, "check_every_min", DEFAULTS["check_every_min"], 5, 24 * 60)
    out["max_orders"] = _int(got, "max_orders", DEFAULTS["max_orders"], 1, 50)
    out["max_originals"] = _int(got, "max_originals", DEFAULTS["max_originals"], 1, 20)
    out["max_proposals"] = _int(got, "max_proposals", DEFAULTS["max_proposals"], 0, 10)
    out["lookback_days"] = _int(got, "lookback_days", DEFAULTS["lookback_days"], 1, 3650)
    out["model"] = str(got.get("model") or "").strip()
    return out


# ---------------------------------------------------------------- 本机状态（上一次跑 / 上一次试，按连的是哪个库分开）

def _state_path() -> Path | None:
    try:
        from bll.config import data_root

        root = data_root()
        return root / "knowledge" / STATE_NAME if root.is_dir() else None
    except Exception:  # noqa: BLE001
        return None


def _db_key() -> str:
    try:
        from bll.store.db_identity import db_key

        return db_key()
    except Exception:  # noqa: BLE001
        return "db"


def _read_state() -> dict:
    path = _state_path()
    try:
        if path is not None and path.is_file():
            got = json.loads(path.read_text(encoding="utf-8-sig"))
            return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        pass
    return {}


def _local_done(mine: dict) -> list[int]:
    """本机记着「读不出、不再读」的那几份（读法改过之后作废，见 `READ_REV`）。"""
    if mine.get("rev") != READ_REV:
        return []
    return [int(x) for x in (mine.get("done") or []) if str(x).isdigit()]


def _write_state(key: str, **values) -> None:
    path = _state_path()
    if path is None or not key:
        return
    try:
        state = _read_state()
        mine = state.get(key) if isinstance(state.get(key), dict) else {}
        mine.update(values)
        state[key] = mine
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        print(f"[contract_learn] 状态记不下来: {exc!r}", file=sys.stderr, flush=True)


def _parse(ts) -> datetime | None:
    try:
        return datetime.strptime(str(ts or ""), _TS)
    except ValueError:
        return None


def _now_str(now: datetime | None) -> str:
    from bll import clock

    return (now or clock.now()).strftime(_TS)


def quick_due(*, now: datetime | None = None, cfg: dict | None = None) -> bool:
    """只看本机那个小文件里的时间：到没到该看一遍的钟点。**不读库、不联网**——壳层定时器在界面线程上问它。"""
    if not AUTO:
        return False
    conf = settings(cfg)
    if not conf["enabled"]:
        return False
    from bll import clock

    now = now or clock.now()
    mine = _read_state().get(_db_key()) or {}
    last_run, last_try = _parse(mine.get("last_run")), _parse(mine.get("last_try"))
    if last_run is not None and now - last_run < timedelta(hours=conf["min_hours"]):
        return False
    if last_try is not None and now - last_try < timedelta(hours=conf["retry_hours"]):
        return False
    return True


# ---------------------------------------------------------------- 找活

@dataclass
class Candidate:
    order_id: int
    #: 这一单的订单号（2026-10-23 只用订单号；原先这里是合同号）；没有就空串
    order_no: str
    human_id: int
    human_name: str


@dataclass
class Outcome:
    order_id: int
    order_no: str = ""
    human_id: int = 0
    diff_lines: list = field(default_factory=list)
    proposed: list = field(default_factory=list)      # 交上去的那几版的编号（ver:N）
    sample_id: int | None = None
    note: str = ""                                     # 给日志看的一句
    skipped: str = ""                                  # 没分析的原因（空 = 分析了）
    retry: bool = False                                # 一时没成（取不到件、模型没回）：不记、下次再来


def _case(cand: Candidate) -> str:
    """日志里说这一单：订单号；没有订单号时用已制合同的编号认。"""
    return f"订单号 {cand.order_no}" if cand.order_no else f"已制合同 #{cand.human_id}"


def analyzed_human_ids(conn) -> set[int]:
    """样本库里已经有的「员工那份」（= 分析过的已制合同），公司共享。读不出当空（最坏是多分析一遍）。"""
    from bll.rules import samples

    try:
        listed, _why = samples.list_samples(conn)
    except Exception:  # noqa: BLE001
        return set()
    return {int(s.human) for s in listed if s.human}


def candidates(conn, *, cfg: dict | None = None, now: datetime | None = None) -> list[Candidate]:
    """还没分析过的已制合同（每单只看最新那一份），新的在前，最多 `max_orders` 单。"""
    from bll import clock
    from bll.ai.tools import name_of
    from bll.auth import limits
    from bll.store.customer_overview import FINAL_CONTRACT_KIND

    conf = settings(cfg)
    now = now or clock.now()
    since = (now - timedelta(days=conf["lookback_days"])).strftime("%Y-%m-%d")
    rows = conn.execute(
        "SELECT f.id AS fid, f.order_id AS oid, f.src_path, f.archive_path, f.oss_key, f.created_at,"
        " o.order_no FROM files f JOIN orders o ON o.id = f.order_id"
        " WHERE f.doc_kind = ? AND f.order_id IS NOT NULL AND (f.created_at IS NULL OR f.created_at >= ?)"
        # 只看标过「信息收集完全」的文件夹的账号登录着的机器（2026-10-20，bll/auth/limits.py）：只分析他看得见的单——
        # 交上去的规则提议里写着订单号
        + limits.order_clause("o")
        + " ORDER BY f.id DESC", (FINAL_CONTRACT_KIND, since)).fetchall()
    done = analyzed_human_ids(conn)
    # 订单助手放进来、人在预览上一格没改过的那几份（2026-12-09，`bll/order_assist/finalize`）：就是整理功能自己填的，
    # 当「人工的标准答案」会把 AI 的错锁成对的——不当样本。人改过格子的照收
    try:
        from bll.order_assist.finalize import unedited_assist_ids

        done = set(done) | unedited_assist_ids(conn, {r["oid"] for r in rows})
    except Exception:  # noqa: BLE001 - 读不出来源就照旧
        pass
    mine = _read_state().get(_db_key()) or {}
    local_done = set(_local_done(mine))
    out: list[Candidate] = []
    seen_orders: set[int] = set()
    for r in rows:
        oid = int(r["oid"])
        if oid in seen_orders:
            continue                       # 一单只看最新那一份已制合同
        seen_orders.add(oid)
        fid = int(r["fid"])
        if fid in done or fid in local_done:
            continue
        out.append(Candidate(order_id=oid, order_no=str(r["order_no"] or "").strip(), human_id=fid,
                             human_name=name_of(dict(r)) or f"#{fid}"))
        if len(out) >= conf["max_orders"]:
            break
    return out


def originals_of(conn, order_id: int, *, cfg: dict | None = None) -> list[dict]:
    """拿去转的原件：这一单文件夹里的客户资料（不含本系统的产物，自然也不含已制合同），去掉图纸与客户资料表
    （CAD 要转 DXF、读清单，几分钟；客户资料表不是这一单的单据），新的在前、最多 `max_originals` 份。"""
    from bll.store.customer_overview import order_file_rows

    conf = settings(cfg)
    rows = order_file_rows(conn, order_id)
    keep = []
    for r in rows:
        kind = str(r.get("kind") or "").lower()
        doc_kind = str(r.get("doc_kind") or "")
        if doc_kind in ("drawing", "customer_list") or kind in ("dwg", "dxf"):
            continue
        keep.append(r)
    keep.sort(key=lambda r: -int(r["id"]))
    return keep[: conf["max_originals"]]


# ---------------------------------------------------------------- 问模型、把关

def _model_name(conf: dict) -> str:
    """起草用哪个模型：配了就用；没配用对话分流的强模型（起草规则是长难活，同规则助手）；再没有就 llm.yaml 的缺省。"""
    if conf.get("model"):
        return str(conf["model"])
    try:
        from bll.config import load_ai_routing_config

        routing = load_ai_routing_config() or {}
        return str(routing.get("heavy_model") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _fold(text) -> str:
    from bll.rules.contract_diff import line_fold

    return line_fold(str(text or ""))


def current_rules_text(conn) -> str:
    """现在转合同会带的规则（发给模型的那几条，程序执行的不在里面）：编号 + 标题 + 正文，给起草的模型看。"""
    try:
        from bll.knowledge.assemble import Context, is_program, rules_for

        lines = rules_for(Context(feature="format", layout=LAYOUT), conn=conn)
    except Exception:  # noqa: BLE001
        return "（读不出现有规则）"
    out = []
    for ln in lines:
        page = ln.page
        if not ln.carried or is_program(page):
            continue
        ref = page.id if str(page.id or "").startswith("rule:") else "（随程序发，改不了）"
        out.append(f"[{ref}]「{page.title}」：{page.body}")
    return "\n".join(out) or "（现在没有一条本厂规则）"


def _parse_proposals(obj, diff_lines: list[str]) -> tuple[list[dict], list[str]]:
    """模型回的 JSON → 过得了关的草稿。每条要有标题、正文，依据的差异行要**逐字**是程序对出来的那几行（去空白、全半角）；
    对不上的行丢掉，一行都对不上的整条丢。回 (草稿, 丢掉的原因)。"""
    folded = {_fold(x): x for x in diff_lines}
    kept: list[dict] = []
    dropped: list[str] = []
    raw = (obj or {}).get("proposals") if isinstance(obj, dict) else None
    if not isinstance(raw, list):
        return [], ["模型没交出 proposals 这一格"]
    for n, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            dropped.append(f"第 {n} 条不是一份参数")
            continue
        title = str(item.get("title") or "").strip()
        body = str(item.get("body") or "").strip()
        if not title or not body:
            dropped.append(f"第 {n} 条缺标题或正文")
            continue
        if len(title) > 60 or len(body) > 800:
            dropped.append(f"第 {n} 条「{title[:20]}」太长")
            continue
        lines_raw = item.get("lines")
        if isinstance(lines_raw, str):
            lines_raw = [lines_raw]
        hits = [folded[_fold(x)] for x in (lines_raw or []) if _fold(x) in folded]
        if not hits:
            dropped.append(f"第 {n} 条「{title[:20]}」没有一行依据是程序对出来的差异")
            continue
        kept.append({"title": title, "body": body, "rule_id": str(item.get("rule_id") or "").strip(),
                     "lines": list(dict.fromkeys(hits))})
    return kept, dropped


def _base_of(conn, ref: str) -> tuple[str, str]:
    """改的是库里哪一条 → (交给 propose 的 base, 认不出时的一句)。随程序发的、认不出的一律当新提一条。"""
    from bll.rules import store as rules_store
    from bll.rules.model import ref_kind

    kind, num = ref_kind(ref)
    if kind != "rule" or num is None:
        return "", (f"模型指的「{ref}」不是库里的规则，当新提一条" if ref else "")
    try:
        page = rules_store.page_of(conn, f"rule:{num}")
    except Exception:  # noqa: BLE001
        page = None
    if page is None:
        return "", f"库里没有编号为 {num} 的规则，当新提一条"
    return f"rule:{num}", ""


def _already_proposed(conn, title: str) -> bool:
    """同一个标题、每日分析交的、还等审的——不再交第二份。"""
    from bll.rules import store as rules_store

    try:
        pages, _why = rules_store.list_entries(conn, owner="", status="pending", layout=LAYOUT, limit=500)
    except Exception:  # noqa: BLE001
        return False
    want = _fold(title)
    return any(_fold(p.title) == want and str(p.updated_by or "").startswith(WRITER) for p in pages)


def _ask_model(prompt_user: str, conf: dict, llm_cfg: dict, should_stop) -> tuple[dict | None, str]:
    """问一次。回 (JSON, 没成的原因)。"""
    from bll.ai import llm_client
    from bll.config import load_prompt_text

    system, _where = load_prompt_text("prompt_contract_learn.md")
    system = system.strip() or FALLBACK_PROMPT
    try:
        result = llm_client.chat([{"role": "system", "content": system}, {"role": "user", "content": prompt_user}],
                                 cfg=llm_cfg, model=_model_name(conf), temperature=0.1, thinking=False,
                                 should_stop=should_stop)
    except llm_client.LlmError as exc:
        return None, f"模型没问成：{exc}"
    if result.stopped:
        return None, "停下了"
    if result.truncated:
        return None, result.truncated_note
    obj = llm_client.extract_json_object(result.content or "")
    if not isinstance(obj, dict):
        return None, "模型这一次没有按格式回答"
    return obj, ""


def _user_prompt(cand: Candidate, diff_lines: list[str], evidence: dict, rules_text: str) -> str:
    from bll.ai.rule_learn_tools import factory_facts
    from bll.rules.assistant import PROGRAM_FACTS

    parts = [f"【这一单】订单号 {cand.order_no or '未提供'}；员工开的合同《{cand.human_name}》；"
             f"对照的另一份是程序按现在生效的规则从这一单的原件转出来的。",
             "【程序对出来的差异（每行一处，原文照抄进 lines）】"]
    parts += [f"- {x}" for x in diff_lines]
    parts.append("【员工那几行在原件里】" + json.dumps(evidence, ensure_ascii=False))
    parts.append("【现在转合同会带的规则】\n" + rules_text)
    parts.append("【程序本来就怎么做】" + json.dumps(PROGRAM_FACTS, ensure_ascii=False))
    parts.append("【本厂资料里配了的】" + json.dumps(factory_facts(), ensure_ascii=False, default=str))
    return "\n".join(parts)


# ---------------------------------------------------------------- 一单

def analyze(conn, cand: Candidate, *, cfg: dict | None = None, llm_cfg: dict | None = None,
            should_stop=None, who: str = "") -> Outcome:
    """分析一单（后台线程上调；永不抛，抛了算一时没成）。见文件头四步。"""
    out = Outcome(order_id=cand.order_id, order_no=cand.order_no, human_id=cand.human_id)
    try:
        return _analyze(conn, cand, out, cfg=cfg, llm_cfg=llm_cfg, should_stop=should_stop, who=who)
    except Exception as exc:  # noqa: BLE001
        print(f"[contract_learn] {_case(cand)} 分析出错：{exc!r}", file=sys.stderr, flush=True)
        out.skipped, out.retry = "出错了", True
        return out


def _analyze(conn, cand: Candidate, out: Outcome, *, cfg, llm_cfg, should_stop, who: str) -> Outcome:
    from bll.ai.file_tools import _fetch  # noqa: PLC2701 - 取件（含云端）的写法只此一份
    from bll.ai.rule_learn_tools import _original_evidence  # noqa: PLC2701 - 员工那几行在原件里的证据，同对话那一路
    from bll.rules import contract_diff, leak_check, samples, trial
    from bll.rules import store as rules_store

    conf = settings(cfg)
    originals = originals_of(conn, cand.order_id, cfg=cfg)
    if not originals:
        out.skipped = "文件夹里没有能当原件的客户资料"
        return out
    human, why = _fetch(conn, [cand.human_id], what="已制合同")
    if human is None:
        out.skipped, out.retry = f"取不到已制合同：{why}", True
        return out
    human_path = trial.readable_human(human.paths[0], should_stop=should_stop)
    human_doc = contract_diff.read_contract(human_path, human.names[0])
    if not human_doc.ok:
        out.skipped = "已制合同读不出逐格内容：" + "；".join(human_doc.notes)
        return out                          # 不是一时的：记在本机，别每天再读一遍
    got, why = _fetch(conn, [int(r["id"]) for r in originals], what="原件")
    if got is None:
        out.skipped, out.retry = f"取不到原件：{why}", True
        return out
    if callable(should_stop) and should_stop():
        out.skipped, out.retry = "停下了", True
        return out
    # 1. 照现在生效的规则转一份（试转：不登记、不进回执）
    made = trial.convert(got.paths, LAYOUT, (), should_stop=should_stop)
    if not made.ok:
        out.skipped, out.retry = f"按现有规则没转出来：{made.note}", True
        return out
    # 2. 程序逐格对照
    result = contract_diff.diff(human_doc, contract_diff.read_contract(made.path, Path(made.path).name),
                                cfg, names=NAMES, cap=0)
    if "抬头不一样的" not in result:
        out.skipped = "对照没比成：" + "；".join(result.get("说明") or [])
        return out
    lines = contract_diff.difference_lines(result, NAMES)
    out.diff_lines = lines
    # 别的机器可能这几分钟里已经分析完了这一份：存样本之前再看一眼，有了就不交规则、不另存
    if cand.human_id in analyzed_human_ids(conn):
        out.skipped = "这一份别的机器刚分析过"
        return out
    by = f"{WRITER}（{who}）" if who else WRITER
    head = (f"每日合同分析：订单号 {cand.order_no or '未提供'}，已制合同《{cand.human_name}》对照按现有规则转出的那一份，"
            f"差异 {len(lines)} 处")
    if not lines:
        ok, said, sid = samples.add(conn, originals=[int(r["id"]) for r in originals], human=cand.human_id,
                                    layout=LAYOUT, title=f"{cand.order_no or cand.human_name}（每日分析）",
                                    note=f"{head}：与按现有规则转出的一致。", updated_by=by)
        out.sample_id, out.note = (sid if ok else None), ("没有差异；" + ("已存样本" if ok else f"样本没存成：{said}"))
        return out
    # 3. 模型分类、起草；程序把关
    proposed_titles: list[str] = []
    dropped: list[str] = []
    if conf["max_proposals"] > 0:
        evidence = _original_evidence(result, got.paths, got.names)
        obj, why = _ask_model(_user_prompt(cand, lines, evidence, current_rules_text(conn)), conf,
                              llm_cfg or {}, should_stop)
        if obj is None:
            out.skipped, out.retry = why, True
            return out
        drafts, dropped = _parse_proposals(obj, lines)
        for d in drafts[: conf["max_proposals"]]:
            if _already_proposed(conn, d["title"]):
                dropped.append(f"「{d['title']}」已经有一份等审的，没再交")
                continue
            base, base_note = _base_of(conn, d["rule_id"])
            leaks, _notes = leak_check.check_drafts([(d["title"], f"{d['title']}\n{d['body']}")],
                                                    got.paths + [human.paths[0]],
                                                    exclude_ids=[base] if base else ())
            bits = [head + "。", "依据：" + "；".join(d["lines"]) + "。"]
            if base_note:
                bits.append(base_note + "。")
            for _label, words in leaks.items():
                bits.append("草稿里带着这一单的原话：" + "、".join(words) + "。")
            page = _draft_page(d["title"], d["body"])
            ok, said, ref = rules_store.propose(conn, page, base=base or None, updated_by=by,
                                                source_text=" ".join(bits), order_id=cand.order_id)
            if ok:
                out.proposed.append(ref)
                proposed_titles.append(d["title"])
            else:
                dropped.append(f"「{d['title']}」没交上：{said}")
    # 4. 存样本（= 这一份分析过了）
    note = head + "；" + (f"交了 {len(out.proposed)} 条规则待确认：" + "、".join(proposed_titles) if out.proposed
                        else "没有交规则")
    if dropped:
        note += "；没采用：" + "；".join(dropped)
    ok, said, sid = samples.add(conn, originals=[int(r["id"]) for r in originals], human=cand.human_id,
                                layout=LAYOUT, title=f"{cand.order_no or cand.human_name}（每日分析）",
                                note=note[:2000], updated_by=by)
    out.sample_id = sid if ok else None
    out.note = note if ok else f"{note}；样本没存成：{said}"
    return out


def _draft_page(title: str, body: str):
    from bll.knowledge.model import Page

    return Page(slug="", title=title, body=body, kind="rule", feature="format", layout=LAYOUT, stage="global",
                priority=2, owner="", status="pending")


# ---------------------------------------------------------------- 一轮

def run(*, conn=None, should_stop=None, cfg: dict | None = None, llm_cfg: dict | None = None,
        now: datetime | None = None) -> tuple[bool, str]:
    """跑一轮（后台线程上调）。返回 (干了活没有, 一句给日志看的话)。**一个字都不上屏**，绝不抛。"""
    try:
        return _run(conn=conn, should_stop=should_stop, cfg=cfg, llm_cfg=llm_cfg, now=now)
    except Exception as exc:  # noqa: BLE001
        print(f"[contract_learn] 出错：{exc!r}", file=sys.stderr, flush=True)
        _write_state(_db_key(), last_try=_now_str(now))
        return False, "出错了"


def _run(*, conn, should_stop, cfg, llm_cfg, now) -> tuple[bool, str]:
    from bll import clock
    from bll.ai import llm_client
    from bll.knowledge.rule_keys import model_ready
    from bll.knowledge.sources import current_proposer_label

    conf = settings(cfg)
    if not conf["enabled"]:
        return False, "关掉了"
    now = now or clock.now()
    if not quick_due(now=now, cfg=cfg):
        return False, "还没到时候"
    llm_cfg = llm_cfg if llm_cfg is not None else llm_client.load_llm_config()
    ready, why = model_ready(llm_cfg)
    if not ready:
        return False, why
    key = _db_key()
    own_conn = conn is None
    if own_conn:
        from bll.store import db

        conn = db.connect()
    try:
        todo = candidates(conn, cfg=cfg, now=now)
        if not todo:
            _write_state(key, last_run=now.strftime(_TS), last_try=now.strftime(_TS))
            return False, "没有新的已制合同"
        who = current_proposer_label()
        mine = _read_state().get(key) or {}
        local_done = _local_done(mine)
        said: list[str] = []
        stopped = False
        for cand in todo:
            if callable(should_stop) and should_stop():
                stopped = True
                break
            got = analyze(conn, cand, cfg=cfg, llm_cfg=llm_cfg, should_stop=should_stop, who=who)
            if got.skipped:
                said.append(f"{_case(cand)}：{got.skipped}")
                if not got.retry:
                    local_done.append(cand.human_id)
            else:
                said.append(f"{_case(cand)}：{got.note}")
            print(f"[contract_learn] {said[-1]}", file=sys.stderr, flush=True)
        values = {"last_try": now.strftime(_TS), "done": local_done[-200:], "rev": READ_REV}
        if not stopped:
            values["last_run"] = now.strftime(_TS)
        _write_state(key, **values)
        return True, "；".join(said) + ("；停下了" if stopped else "")
    finally:
        if own_conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass


__all__ = ["AUTO", "WRITER", "DEFAULTS", "Candidate", "Outcome", "settings", "quick_due", "candidates",
           "originals_of", "analyze", "run", "current_rules_text", "analyzed_human_ids"]
