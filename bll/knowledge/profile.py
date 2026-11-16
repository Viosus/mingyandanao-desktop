"""后台按使用记录总结「使用画像」，直接存进用户记忆（2026-10-08）。

用户原话：「常用功能这个库直接删掉，用户的操作习惯可以 ai 总结直接存进个人记忆。以及现在需要开发在不和 ai 窗口
对话的时候就可以通过用户的使用日志判断用户的使用习惯，通过其做的工作判断 ta 的画像。这个总结在后台自动做，
频率不能太高，占用必须极小，花费最好能控制一下。」

**这是「AI 永远不能自己悄悄记」（`memory.py` 文件头，2026-10-06）唯一的例外，是用户这次明说的**：画像由程序在后台
定期总结、直接存成这个人「已确认」的一条用户记忆，不弹确认卡片。为了让这个例外不变成「AI 往记忆里塞东西」，
收得很窄：
- **只有一条、位置固定**（slug `mem-profile-auto`）：每次总结覆盖它，不另起；人能在「用户记忆」页签里看到、改、删。
  正文第一句是「使用画像：」开头的那一句概括（2026-10-15 起不再写「AI 按本人的使用记录自动总结，可能不准」——
  用户：界面上不说 AI 怎么干的活、不留提醒，铁律 12 延伸；库里已经存着的老画像照样认得出那个老开头，`HEADS`）。
- **只用在对话**（feature = chat），**不进整理**：整理那条路的记忆是「写法意见」，画像不是写法。
- **只能是偏好那种形状**：正文永远不是「格：…/值：…」，所以绝不会被当成常用值去补合同上的格（`memory.value_of`）。
- **交给模型的只有统计数字**（`use_log` 只记做了哪类事，没有文件名、客户、金额、原话），模型回的每个数字都要
  在那份统计里逐字找得到，找不到那一句丢掉（铁律 1：数不由模型编）。
- 人改过那一条（`updated_by` 不是程序），下一次总结把人的说法当作上一版交给模型、并要它保留——不拿统计盖掉人写的话。
  **光靠提示词不够**（2026-10-14 真跑：人加的「我主要负责华东区客户的对账」那一行，flash 照样丢了，下一次总结
  连「本人改过」的记号都没了，那一行就此没了）：程序记着自己上一次写的正文（本机 `profile_state.json` 的
  `last_body`），人改过时，上一次程序没写过的那几行就是人的话（`human_lines`），每次总结都原样接在开头那句后面；
  人自己删掉的那几行不再补回。本机没记着上一次写的什么（别的电脑写的、升级前写的）时只靠提示词。

**省**：
- 频率：同一个人在同一台机器上至少隔 `min_hours`（缺省 24）小时、并且这期间新攒了 `min_new_events`（缺省 30）条
  记录才总结一次；没成（模型连不上、回的不是 JSON）隔 `retry_hours`（缺省 6）小时才再试。
- 占用：壳层每 `check_every_min`（缺省 60）分钟看一眼本机一个小 JSON（`quick_due`，只比时间），到点了才起一条
  最低优先级的后台线程读日志、问模型；日志最多约 3MB。
- 花费：一次只发一份几百字的统计 + 上一版画像，走快模型（`ai_routing.yaml` 的 `fast_model`，没配就是 text 段），
  思考链关。按 qwen3.8-flash 算，一天一次不到两千 token。
- mock / 没配模型 / 没登录 / 关掉（`knowledge.yaml` 的 `profile.enabled: false`）一律不跑、不记。

纯 bll、零 Qt。写库只经 `store`。
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

#: 代码层缺省（升级上来的机器上 knowledge.yaml 没有 `profile` 这一段；覆盖安装不合并配置）
DEFAULTS: dict = {
    "enabled": True,
    "min_hours": 24,          # 两次总结至少隔多少小时
    "min_new_events": 30,     # 这期间至少新攒多少条使用记录
    "retry_hours": 6,         # 没成之后隔多少小时再试
    "check_every_min": 60,    # 壳层多久看一眼该不该总结（只读本机一个小文件）
    "window_days": 30,        # 统计最近多少天的记录
    "max_chars": 300,         # 画像正文最多多少字
    "max_habits": 5,
    "model": "",              # 留空 = ai_routing.yaml 的 fast_model，再空 = llm.yaml 的 text 段
}

SLUG = "mem-profile-auto"
TITLE = "使用画像（自动总结）"
HEAD = "使用画像："
#: 2026-10-15 之前写的开头（库里已经存着的老画像、人改过的老画像都还是它）：认人写的那几行时照样剥掉
OLD_HEAD = "使用画像（AI 按本人的使用记录自动总结，可能不准）："
HEADS = (OLD_HEAD, HEAD)
#: 程序写这一条时记的「谁改的」——不是它就是人改过
WRITER = "明言AI（自动总结）"
STATE_NAME = "profile_state.json"

#: 测试与自检置 False：壳层不起定时器（conftest 会话级兜底）
AUTO = True

_TS = "%Y-%m-%d %H:%M:%S"


def settings(cfg: dict | None = None) -> dict:
    """`knowledge.yaml` 的 `profile` 段，逐项盖在代码缺省上；数字越界夹回去。"""
    out = dict(DEFAULTS)
    try:
        from bll.knowledge.config import settings as _knowledge_settings

        got = (_knowledge_settings(cfg) or {}).get("profile") or {}
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        got = {}
    if isinstance(got, dict):
        for key in DEFAULTS:
            if key in got and got[key] is not None:
                out[key] = got[key]
    out["enabled"] = out.get("enabled") is True or str(out.get("enabled")).strip().lower() == "true"
    for key, lo, hi in (("min_hours", 1, 24 * 30), ("min_new_events", 1, 100000), ("retry_hours", 1, 24 * 30),
                        ("check_every_min", 5, 24 * 60), ("window_days", 1, 365), ("max_chars", 60, 1000),
                        ("max_habits", 1, 10)):
        try:
            value = float(out[key])
            if value != value:      # NaN
                raise ValueError
            out[key] = int(min(max(value, lo), hi))
        except (TypeError, ValueError, OverflowError):
            out[key] = DEFAULTS[key]
    out["model"] = str(out.get("model") or "").strip()
    return out


# ---------- 本机状态（上一次总结 / 上一次试） ----------

def _state_path() -> Path | None:
    """按库分开（2026-11-15）：画像写进的是这家公司的库，上一次写的正文、上一次试的时间也跟着这家走。"""
    try:
        from bll.knowledge import snapshot

        d = snapshot.shared_dir()
        return d / STATE_NAME if d is not None else None
    except Exception:  # noqa: BLE001
        return None


def _read_state() -> dict:
    path = _state_path()
    try:
        if path is not None and path.is_file():
            got = json.loads(path.read_text(encoding="utf-8-sig"))
            return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        pass
    return {}


def _write_state(owner: str, **values) -> None:
    path = _state_path()
    if path is None or not owner:
        return
    try:
        state = _read_state()
        mine = state.get(owner) if isinstance(state.get(owner), dict) else {}
        mine.update(values)
        state[owner] = mine
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        print(f"[profile] 状态记不下来: {exc!r}", file=sys.stderr, flush=True)


def _parse(ts) -> datetime | None:
    try:
        return datetime.strptime(str(ts or ""), _TS)
    except ValueError:
        return None


def quick_due(owner: str, *, now: datetime | None = None, cfg: dict | None = None) -> bool:
    """只看本机那个小文件里的时间：到没到该总结的钟点。**不读日志、不连库、不联网**——壳层定时器在界面线程上问它。"""
    if not AUTO or not owner:
        return False
    conf = settings(cfg)
    if not conf["enabled"]:
        return False
    from bll import clock

    now = now or clock.now()
    mine = _read_state().get(owner) or {}
    last_run, last_try = _parse(mine.get("last_run")), _parse(mine.get("last_try"))
    if last_run is not None and now - last_run < timedelta(hours=conf["min_hours"]):
        return False
    if last_try is not None and now - last_try < timedelta(hours=conf["retry_hours"]):
        return False
    return True


# ---------- 统计 ----------

def _part_of_day(hour: int) -> str:
    if hour < 6:
        return "夜里"
    if hour < 12:
        return "上午"
    if hour < 18:
        return "下午"
    return "晚上"


def _top(counter: Counter, n: int = 6) -> str:
    return "、".join(f"{k} {v}" for k, v in counter.most_common(n))


def digest(rows: list[dict]) -> str:
    """一堆使用记录 → 几行统计（交给模型的就是这一段，几百字）。没有记录回空串。"""
    if not rows:
        return ""
    days, parts, weekdays = set(), Counter(), Counter()
    pages, converts, checks, docs, tools = Counter(), Counter(), Counter(), Counter(), Counter()
    imports = import_files = chats = 0
    for row in rows:
        when = _parse(row.get("时间"))
        if when is not None:
            days.add(when.date())
            parts[_part_of_day(when.hour)] += 1
            weekdays["周末" if when.weekday() >= 5 else "工作日"] += 1
        kind = row.get("事")
        if kind == "page" and row.get("page"):
            pages[str(row["page"])] += 1
        elif kind == "convert":
            what = str(row.get("target") or "转换")
            if row.get("option"):
                what += f"·{row['option']}"
            converts[what] += 1
        elif kind == "check":
            checks["AI 核对" if row.get("mode") == "ai" else "按模块核对"] += 1
        elif kind == "import":
            imports += 1
            try:
                import_files += int(row.get("files") or 0)
            except (TypeError, ValueError):
                pass
        elif kind == "export" and row.get("doc"):
            docs[str(row["doc"])] += 1
        elif kind == "chat":
            chats += 1
            for t in row.get("tools") or []:
                tools[str(t)] += 1
    total = sum(parts.values()) or len(rows)
    lines = [f"有使用记录的天数：{len(days)}；记录条数：{len(rows)}。"]
    if parts:
        lines.append("时段（条数）：" + _top(parts, 4) + "。")
    if weekdays:
        lines.append("工作日 / 周末（条数）：" + _top(weekdays, 2) + "。")
    if pages:
        lines.append("常去的页面（次数）：" + _top(pages, 8) + "。")
    if converts:
        lines.append("整理里做的转换（次数）：" + _top(converts, 6) + "。")
    if checks:
        lines.append("核对（次数）：" + _top(checks, 2) + "。")
    if imports:
        lines.append(f"导入文件：{imports} 次，共 {import_files} 份。")
    if docs:
        lines.append("导出的单据（次数）：" + _top(docs, 5) + "。")
    if chats:
        line = f"明言AI 对话：{chats} 轮"
        if tools:
            line += "；常让它做的事（次数）：" + _top(tools, 6)
        lines.append(line + "。")
    del total
    return "\n".join(lines)


# ---------- 问模型 ----------

_PROMPT = """你在给一位玻璃深加工厂的员工写「使用画像」，存进他自己的用户记忆，之后他和明言AI 对话时 AI 会看到它。
下面是这个人最近在桌面应用里做事的统计（只有做了哪类事、多少次，没有任何单据内容），以及上一版画像。

要求：
1. 只回一个 JSON：{"profile": "一两句：看起来主要负责什么工作", "habits": ["一条习惯", ...]}。
2. profile 不超过 60 字；habits 最多 {max_habits} 条，每条不超过 40 字，写他常做的事、常用的做法、常在什么时段做事，
   这些能帮 AI 更快明白他要什么。
3. 只根据统计说话，拿不准的写「看起来」；不要猜名字、客户、金额、单号，不要写建议或评价。
4. 统计里没出现的数字一个都不要写。
5. 上一版画像里和这次统计不矛盾的说法保留；如果上一版标明是本人改过的，本人写的说法优先保留。
6. 全用中文，不要出现英文代号、页面 key、工具名，不要用 emoji 和 Markdown。
"""


def _model_name(conf: dict) -> str:
    if conf.get("model"):
        return str(conf["model"])
    try:
        from bll.config import load_ai_routing_config

        routing = load_ai_routing_config() or {}
        if routing.get("enabled", True):
            return str(routing.get("fast_model") or "").strip()
    except Exception:  # noqa: BLE001
        pass
    return ""


def _numbers_ok(text: str, source: str) -> bool:
    return all(n in source for n in re.findall(r"\d+(?:\.\d+)?", text))


def _clean_text(text) -> str:
    from bll.ai.sanitize import sanitize_reply

    return " ".join(sanitize_reply(str(text or "")).split())


def build_body(obj: dict, source: str, conf: dict) -> tuple[str, int]:
    """模型回的那份 JSON → 画像正文。返回 (正文, 丢掉了几句)。正文空 = 这一次不存。

    闸门：数字要在统计里逐字找得到；超长截掉；去掉 emoji 与 Markdown。"""
    dropped = 0
    profile = _clean_text((obj or {}).get("profile"))[:60]
    if profile and not _numbers_ok(profile, source):
        profile, dropped = "", dropped + 1
    habits: list[str] = []
    raw = (obj or {}).get("habits")
    for item in raw if isinstance(raw, list) else []:
        text = _clean_text(item)[:40]
        if not text:
            continue
        if not _numbers_ok(text, source):
            dropped += 1
            continue
        if text not in habits:
            habits.append(text)
        if len(habits) >= conf["max_habits"]:
            break
    if not profile and not habits:
        return "", dropped
    lines = [HEAD + (profile or "")]
    lines += [f"- {h}" for h in habits]
    body = "\n".join(lines)
    while len(body) > conf["max_chars"] and len(lines) > 1:
        lines.pop()
        body = "\n".join(lines)
    return body[:conf["max_chars"]], dropped


def human_lines(old_body: str, last_auto: str, carried: list) -> list[str]:
    """人在这一条里自己写的那几行：上一次程序写的正文里没有的行（开头那句除外）。

    `carried` 是上一次已经认出来、接着保留的；人这次把其中哪几行删掉了，就不再算（人删掉的不补回）。
    不知道上一次程序写的什么（`last_auto` 空）时一行都不认——认不准就不认，交给提示词那一句。"""
    if not str(last_auto or "").strip():
        return []
    auto = {ln.strip() for ln in str(last_auto).splitlines()}
    carried = {str(x).strip() for x in carried or ()}
    out: list[str] = []
    for ln in (x.strip() for x in str(old_body or "").splitlines()):
        if not ln or (ln in auto and ln not in carried):
            continue
        head = next((h for h in HEADS if ln.startswith(h)), "")
        if head:                         # 开头那句里的概括被人改了：留改过的那一截，开头由程序每次重写
            ln = ln[len(head):].strip()
        if ln and ln not in out:
            out.append(ln)
    return out


def merge_human(body: str, keep: list, conf: dict) -> str:
    """把人的那几行接在开头那句后面，模型写的里面跟它们重复的去掉；超长先去模型写的，人写的不去。"""
    if not body or not keep:
        return body
    head, *rest = body.splitlines()
    rest = [ln for ln in rest if ln.strip() not in keep]
    out = [head, *keep, *rest]
    while len("\n".join(out)) > conf["max_chars"] and len(out) > 1 + len(keep):
        out.pop()
    return "\n".join(out)


def _current(conn, owner: str):
    """库里这个人现在那一条画像（store 的行）；没有 / 表没建回 None。"""
    from bll.knowledge import store

    try:
        row = conn.execute(f"SELECT * FROM {store.TABLE} WHERE owner = ? AND slug = ?",
                           (owner, SLUG)).fetchone()
    except Exception:  # noqa: BLE001 - 表没建：存的那一步再说
        return None
    return store.row_to_page(row) if row is not None else None


def _save(conn, owner: str, body: str, old) -> tuple[bool, str]:
    from bll import clock
    from bll.knowledge import store
    from bll.knowledge.model import MEMORY_KIND, Page
    from bll.knowledge.sources import refresh_snapshot

    page = Page(slug=SLUG, title=TITLE, body=body, kind=MEMORY_KIND, owner=owner, status="confirmed",
                feature="chat", layout="any", source_ref=f"使用记录自动总结（{clock.today_str()}）")
    if old is not None and old.db_id is not None:
        ok, said = store.update_page(conn, int(old.db_id), page, updated_by=WRITER)
        if ok:
            # `update_page` 一律退回待确认；自己的记忆当场确认回去（同 memory.save）
            ok, said = store.confirm_now(conn, int(old.db_id), updated_by=WRITER)
    else:
        ok, said = store.add_page(conn, page, updated_by=WRITER)
    if ok:
        refresh_snapshot(conn, owner)
    return ok, said


def run(owner: str, *, conn=None, should_stop=None, cfg: dict | None = None, llm_cfg: dict | None = None,
        now: datetime | None = None) -> tuple[bool, str]:
    """总结一次（后台线程上调）。返回 (存没存, 一句给日志看的话)。**一个字都不上屏**，绝不抛。

    够不上条件（记录太少、刚总结过）不问模型、不改状态；问了模型没成记一笔「试过了」，隔 retry_hours 再试。"""
    try:
        return _run(owner, conn=conn, should_stop=should_stop, cfg=cfg, llm_cfg=llm_cfg, now=now)
    except Exception as exc:  # noqa: BLE001
        print(f"[profile] 出错：{exc!r}", file=sys.stderr, flush=True)
        _write_state(owner, last_try=_now_str(now))
        return False, "出错了"


def _now_str(now: datetime | None) -> str:
    from bll import clock

    return (now or clock.now()).strftime(_TS)


def _run(owner, *, conn, should_stop, cfg, llm_cfg, now) -> tuple[bool, str]:
    from bll import clock, use_log
    from bll.ai import llm_client

    conf = settings(cfg)
    if not owner:
        return False, "没登录"
    if not conf["enabled"]:
        return False, "关掉了"
    now = now or clock.now()
    mine = _read_state().get(owner) or {}
    last_run = str(mine.get("last_run") or "")
    if not quick_due(owner, now=now, cfg=cfg):
        return False, "还没到时候"
    fresh = use_log.read_rows(owner, since=last_run)
    if len(fresh) < conf["min_new_events"]:
        return False, f"新记录只有 {len(fresh)} 条"
    llm_cfg = llm_cfg if llm_cfg is not None else llm_client.load_llm_config()
    if llm_cfg.get("mock"):
        return False, "模型是演示模式"
    since = (now - timedelta(days=conf["window_days"])).strftime(_TS)
    stats = digest(use_log.read_rows(owner, since=since))
    if not stats:
        return False, "没有记录"

    own_conn = conn is None
    if own_conn:
        from bll.store import db

        conn = db.connect()
    try:
        old = _current(conn, owner)
        before = "（还没有）"
        if old is not None and str(old.body or "").strip():
            mark = "（本人改过）" if str(old.updated_by or "") not in ("", WRITER) else ""
            before = f"{mark}{old.body.strip()}"
        user = f"【最近 {conf['window_days']} 天的统计】\n{stats}\n\n【上一版画像】\n{before}"
        if should_stop is not None and should_stop():
            return False, "停下了"
        try:
            result = llm_client.chat(
                [{"role": "system", "content": _PROMPT.replace("{max_habits}", str(conf["max_habits"]))},
                 {"role": "user", "content": user}],
                cfg=llm_cfg, model=_model_name(conf), temperature=0.2, thinking=False,
                should_stop=should_stop)
        except llm_client.LlmError as exc:
            _write_state(owner, last_try=now.strftime(_TS))
            return False, f"模型没问成：{exc}"
        if result.stopped:
            return False, "停下了"
        obj = llm_client.extract_json_object(result.content or "")
        # 统计里的数与上一版画像里的数都算「交过去的」：保留上一版里的说法时数字照样过得去
        body, dropped = build_body(obj or {}, stats + "\n" + before, conf)
        if not body:
            _write_state(owner, last_try=now.strftime(_TS))
            return False, "模型没回出能用的画像"
        # 人写的那几行由程序接着带上（光靠提示词，模型会丢）；人没改过时照上一次认出来的接着带
        keep = list(mine.get("human_lines") or [])
        if old is not None and str(old.updated_by or "") not in ("", WRITER):
            keep = human_lines(old.body, str(mine.get("last_body") or ""), keep)
        body = merge_human(body, keep, conf)
        ok, said = _save(conn, owner, body, old)
        if not ok:
            _write_state(owner, last_try=now.strftime(_TS))
            return False, f"没存进去：{said}"
        _write_state(owner, last_run=now.strftime(_TS), last_try=now.strftime(_TS), last_body=body,
                     human_lines=keep)
        return True, f"画像已更新（丢掉 {dropped} 句数字对不上的）" if dropped else "画像已更新"
    finally:
        if own_conn:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
