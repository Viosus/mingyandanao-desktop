"""收件齐了，后台先转一份合同草稿（2026-10-21）。

来历：用户让调研黑湖科技（blacklake.cn），它的平台页写「订单进入系统后，Agent 已经开始工作」——资料一进来就读、
就出第一版结果，人打开时结果已经等着。用户 2026-10-21 拍板「可以全做」，这一条问过两句：每单多一次强模型调用、
文件由程序自己生成没经过人点（贴着铁律 2 的边）——选了 **「做，草稿不登记」**：
必答项齐了就在后台转一份加工承揽合同，放本机缓存、摆在文件夹「AI收件箱」页签上；人点「存进本单」才登记进档案、上云。
没存的草稿不算交付、不让卡片变「完单」（完单只认人放进「已制合同」的那一份）。

定位
----
纯 bll、零 Qt。界面那一层（`activity/contract_drafts.py`）在后台线程里调 `make`，摆草稿时只读本机那份说明（`read_meta`）。

口径（别退回去）
----------------
- **转法就是整理页那一条**：`any_export.plan_docs_with_layout` + `render_plan`，规则、闸门、程序算价、写法整理、
  落地前核对一样不少；几份委外单照旧一份委外单一份合同。缺漏确认窗当人一路按「照这样出」——程序规则预填的本厂写法、
  「我的记忆」照填（同每日合同分析的试转 `bll/rules/trial.convert`），别的空着；`plan.asks` 留着，人点「存进本单」时
  界面再问一次缺的那几格（人补的优先，铁律 2）。
- **不登记、不上云、不碰库里任何一行**：`render_plan(conn=None)`，落 `<data_root>/cache/contract_drafts/<库>/<单>/`。
  同一单的原件没变（指纹 = 原件的编号、sha256、大小 + 版式 + `LOGIC_VERSION`）就不再转；变了就重转、旧的换掉。
- 原件 = 这一单文件夹里的客户资料（`customer_overview.order_file_rows`，缺省就不含本系统的产物与已制合同），
  去掉客户资料表（不是这一单的单据）。图纸照带（电动门那一单的孔与门夹就在 DWG 上）。
- **省着花**：只转最近 `recent_days` 天里来过资料的单；人已经在这些原件之后自己转过（这一单名下有更新的转格式产物
  或已制合同）就不转；模型用不上就不转、不说话。参数在 `formats.yaml` 的 `contract_draft` 段，代码层 `DEFAULTS` 同值
  （升级机器读不到新增配置段那个坑）。**不放进 inbox.yaml**：那一份整份进收件箱指纹，加一段就让每台机器列着的单整批重算。
- 草稿只在这台机器上（不进公司库）：两台机器都开着时同一单可能各转一次。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

#: 判法改了（挑原件的口径、转法），把它加一，已经转好的草稿下一轮重转
LOGIC_VERSION = 1

#: 代码层缺省（formats.yaml 的 contract_draft 段读不到时照这份）
DEFAULTS = {"enabled": True, "layout": "contract", "recent_days": 14, "retry_hours": 6}

#: 测试与自检关掉（同 `activity/inbox_board.AUTO`）：关着时界面那一层不排、不起线程
AUTO = True

#: 收件箱状态片的这几种级别 = 必答项都齐了（齐了 / 只缺可不填的），见 `bll/inbox/service` 的 LEVEL_*
READY_LEVELS = ("ok", "minor")

_META = "draft.json"


def _log(msg: str) -> None:
    print(f"[contract_draft] {msg}", file=sys.stderr, flush=True)


def settings(cfg: dict | None = None) -> dict:
    """现在生效的参数（formats.yaml 的 contract_draft 段盖在代码缺省上；每次现读，铁律 4）。"""
    if cfg is None:
        try:
            from bll.formats.content import load_formats_config

            cfg = load_formats_config() or {}
        except Exception:  # noqa: BLE001 - 读不出配置照缺省
            cfg = {}
    got = cfg.get("contract_draft") if isinstance(cfg, dict) else None
    got = got if isinstance(got, dict) else {}
    out = dict(DEFAULTS)
    if "enabled" in got:
        out["enabled"] = bool(got.get("enabled"))
    layout = str(got.get("layout") or "").strip()
    if layout:
        out["layout"] = layout
    try:
        days = int(got.get("recent_days", DEFAULTS["recent_days"]))
    except (TypeError, ValueError):
        days = DEFAULTS["recent_days"]
    out["recent_days"] = max(0, min(days, 3650))
    try:
        hours = float(got.get("retry_hours", DEFAULTS["retry_hours"]))
    except (TypeError, ValueError):
        hours = DEFAULTS["retry_hours"]
    out["retry_hours"] = hours if 0 <= hours <= 24 * 30 else DEFAULTS["retry_hours"]
    return out


def ready(level: str) -> bool:
    """这一单的收件状态够不够出草稿（必答项都齐了）。"""
    return str(level or "") in READY_LEVELS


# ---------------------------------------------------------------- 落在哪、说明

def draft_dir(order_id: int) -> Path:
    from bll.config import data_path
    from bll.store.db_identity import db_key

    key = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(db_key() or "local"))[:80] or "local"
    return Path(data_path("cache", "contract_drafts", key, str(int(order_id))))


def read_meta(order_id: int) -> dict | None:
    """这一单现有草稿的说明（只读本机一个小文件）。没有、坏了、草稿文件已经不在了都回 None。"""
    path = draft_dir(order_id) / _META
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    files = [f for f in (meta.get("files") or []) if isinstance(f, dict) and Path(str(f.get("path") or "")).is_file()]
    if not files and meta.get("status") != "failed":
        return None
    meta["files"] = files
    return meta


def _write_meta(order_id: int, meta: dict) -> None:
    d = draft_dir(order_id)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / (_META + ".tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, d / _META)


def forget(order_id: int) -> None:
    """草稿存进本单之后（或人不要了）：草稿与说明一起删掉。删不掉只进日志。"""
    d = draft_dir(order_id)
    try:
        for p in d.iterdir():
            try:
                p.unlink()
            except OSError as exc:
                _log(f"删不掉 {p}: {exc!r}")
    except OSError:
        return


# ---------------------------------------------------------------- 挑原件、指纹

def originals(conn, order_id: int) -> list[dict]:
    """拿去转的原件：这一单文件夹里的客户资料（不含本系统的产物、已制合同），去掉客户资料表。按编号升序。"""
    from bll.store.customer_overview import order_file_rows

    return [r for r in order_file_rows(conn, int(order_id))
            if str(r.get("doc_kind") or "") != "customer_list"]


def fingerprint(rows: list[dict], layout: str) -> str:
    parts = [f"v{LOGIC_VERSION}", str(layout)]
    for r in sorted(rows, key=lambda r: int(r.get("id") or 0)):
        parts.append(f"{r.get('id')}:{r.get('sha256') or ''}:{r.get('size_bytes') or ''}")
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:32]


def _parse(ts) -> datetime | None:
    text = str(ts or "").strip()[:19].replace("T", " ")
    for fmt, width in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(text[:width], fmt)
        except ValueError:
            continue
    return None


def recent_enough(rows: list[dict], days: int, now: datetime | None = None) -> bool:
    """最近 `days` 天里来过资料没有（看最新那份原件的登记时间；0 = 不限）。登记时间认不出的当是新的。"""
    if days <= 0:
        return True
    from bll import clock

    now = now or clock.now().replace(tzinfo=None)
    stamps = [_parse(r.get("created_at")) for r in rows]
    if any(s is None for s in stamps):
        return True
    return max(stamps) >= now - timedelta(days=days)


def made_by_hand_after(conn, order_id: int, rows: list[dict]) -> bool:
    """人在这些原件之后自己转过 / 放过已制合同没有（这一单名下有编号更大的转格式产物或已制合同）。"""
    newest = max((int(r.get("id") or 0) for r in rows), default=0)
    got = conn.execute(
        "SELECT MAX(id) FROM files WHERE order_id = ? AND doc_kind IN ('converted', 'contract_final')",
        (int(order_id),)).fetchone()
    top = got[0] if got is not None else None
    try:
        return top is not None and int(top) > newest
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------- 转

@dataclass
class Made:
    """一单这一轮的结果。`status`：ready（有草稿）/ failed（没转成，`why` 是原因）/ skipped（没轮到转，不摆）。"""

    order_id: int
    status: str = "skipped"
    why: str = ""
    meta: dict | None = None
    plans: list = field(default_factory=list)        # DocPlan（只在这一进程里留着，存进本单时问缺的那几格）


def _order_no(conn, order_id: int) -> str:
    """这一单的订单号（2026-10-23 只用订单号）；没有回空串。印进草稿上「合同号」那一格、也拿来起文件名。"""
    from bll.store.order_ops import order_no_of

    return order_no_of(conn, order_id)


def _file_tag(no: str) -> str:
    """草稿文件名里那一截：订单号；没有写「无订单号」。"""
    return re.sub(r'[\\/:*?"<>|\s]+', "_", str(no or "").strip())[:60] or "无订单号"


def make(conn, order_id: int, *, cfg: dict | None = None, should_stop=None, force: bool = False,
         now: datetime | None = None) -> Made:
    """给这一单出（或认回）草稿。永不抛：出错一律 `failed` + 中文原因（细节进日志）。

    `force=True`（人点「重新转」）：不看指纹、不看最近几天、不看人转过没有，照现在的原件重转。"""
    out = Made(order_id=int(order_id))
    conf = settings(cfg)
    if not conf["enabled"] and not force:
        return out
    try:
        rows = originals(conn, order_id)
    except Exception as exc:  # noqa: BLE001
        _log(f"列原件出错 {order_id}: {exc!r}")
        out.status, out.why = "failed", "读不出这一单的文件。"
        return out
    if not rows:
        return out
    layout = conf["layout"]
    fp = fingerprint(rows, layout)
    old = read_meta(order_id)
    when = now or _now()
    if not force:
        if (old is not None and old.get("fp") == fp
                and not (old.get("status") == "failed" and _retry_due(old, when))):
            return _reuse(out, old)
        if old is not None and old.get("fail_fp") == fp and not _retry_due(old, when):
            # 上一回照这份原件重转没成：冷却期内不再花钱，摆着的还是之前那份（2026-10-21 复核）
            return _reuse(out, old)
        if old is not None and any(edited_since_made(f) for f in old.get("files") or []):
            # 人在 Excel 页改过这份草稿：后台不覆盖（复核实跑过：原先补一份原件就把人改的整份盖掉）。
            # 原件变了，界面上标「原件变了」（`is_stale`）；要按新原件再转由人点「重新转」
            return _reuse(out, old)
        if not recent_enough(rows, conf["recent_days"], now):
            return out
        try:
            if made_by_hand_after(conn, order_id, rows):
                return out
        except Exception as exc:  # noqa: BLE001
            _log(f"查转格式产物出错 {order_id}: {exc!r}")
            return out
    # 合同带单价金额：没有看价权限的账号出不了（渲染那一步本来也拦），在调模型之前先拦，别白花一次钱
    from bll.exports_contract import require_price_permission

    try:
        require_price_permission()
    except PermissionError as exc:
        if force:
            out.status, out.why = "failed", str(exc)
        return out
    from bll.ai.availability import llm_available

    ok, why = llm_available()
    if not ok:
        if force:
            out.status, out.why = "failed", why
        return out
    if callable(should_stop) and should_stop():
        return out
    from bll import clock
    from bll.ai.file_tools import _fetch  # noqa: PLC2701 - 取件（含云端）的写法只此一份
    from bll.formats import any_export

    got, why = _fetch(conn, [int(r["id"]) for r in rows], what="原件")
    if got is None:
        out.status, out.why = "failed", why or "取不回原件。"
        return _remember_failed(out, fp, layout, old, when, conf, transient=True)
    order_no = _order_no(conn, order_id)
    try:
        plans = any_export.plan_docs_with_layout(got.paths, layout_key=layout, should_stop=should_stop,
                                                 order_no=order_no)
    except Exception as exc:  # noqa: BLE001 - 一单转不出不该拖垮别的单
        _log(f"转合同出错 {order_id}: {exc!r}")
        out.status, out.why = "failed", "转这份合同的时候出错了。"
        return _remember_failed(out, fp, layout, old, when, conf, transient=True)
    if callable(should_stop) and should_stop():
        return Made(order_id=int(order_id))
    d = draft_dir(order_id)
    d.mkdir(parents=True, exist_ok=True)
    no = _file_tag(order_no)
    files, notes, landed = [], [], []
    good = [p for p in plans if getattr(p, "ok", False)]
    for i, plan in enumerate(good, 1):
        tag = f"_{getattr(plan, 'outsource_no', '') or i}" if len(good) > 1 else ""
        name = f"合同草稿_{no}{tag}.xlsx"
        filled = {**dict(getattr(plan, "factory", {}) or {}), **dict(getattr(plan, "remembered", {}) or {})}
        tmp = d / (name + ".part.xlsx")
        try:
            path, said = any_export.render_plan(plan, conn=None, out_path=tmp, filled=filled or None)
        except Exception as exc:  # noqa: BLE001
            _log(f"落草稿出错 {order_id}: {exc!r}")
            path, said = "", "写这份合同的时候出错了。"
        if not path:
            notes.append(said)
            continue
        final = d / name
        os.replace(path, final)
        # 原文带图纸、程序数出了孔或门夹时，`render_plan` 在临时名旁边放了一份编号对照图（`bll/dwg/bubbles`）：跟着改名
        bubbles = _move_companion(path, final)
        asks = [label for key, label, value in getattr(plan, "asks", [])
                if not str(filled.get(key) or value or "").strip()]
        files.append({"name": name, "path": str(final), "asks": asks, "mtime": _mtime(final),
                      "bubbles": bubbles})
        landed.append(plan)         # 与 files 一一对应（复核：原先交的是全部 ok 的 plan，有一份没落成就配错）
    if not files:
        reason = next((str(getattr(p, "note", "") or "") for p in plans if str(getattr(p, "note", "") or "")), "")
        out.status, out.why = "failed", reason or (notes[0] if notes else "没填出这份合同。")
        return _remember_failed(out, fp, layout, old, when, conf)
    # 旧草稿里这一轮没再出的那几份删掉（委外单少了一张之类）
    keep = {f["name"] for f in files} | {Path(f["bubbles"]).name for f in files if f.get("bubbles")}
    for p in list(d.glob("合同草稿_*.xlsx")) + list(d.glob("合同草稿_*.pdf")):
        if p.name not in keep:
            try:
                p.unlink()
            except OSError:
                pass
    meta = {"fp": fp, "layout": layout, "status": "ready", "made_at": clock.now_str(), "files": files,
            "sources": [int(r["id"]) for r in rows]}
    try:
        _write_meta(order_id, meta)
    except OSError as exc:
        _log(f"写不下说明 {order_id}: {exc!r}")
    out.status, out.meta, out.plans = "ready", meta, landed
    return out


def _now() -> datetime:
    from bll import clock

    return clock.now().replace(tzinfo=None)


def _reuse(out: Made, old: dict) -> Made:
    out.status = str(old.get("status") or "ready")
    out.why = str(old.get("why") or old.get("fail_why") or "")
    out.meta = old
    return out


def _retry_due(meta: dict, now: datetime) -> bool:
    """没转成记下的那一笔过了冷却期没有（`retry_at` 认不出当是到了）。"""
    at = _parse(meta.get("retry_at"))
    return at is None or now >= at


def is_stale(meta: dict | None, current_ids) -> bool:
    """这份草稿是不是照之前那几份原件转的（这一单文件夹里的原件变了）。`current_ids` 给不出（None）就不判。"""
    if not meta or current_ids is None or not meta.get("files"):
        return False
    try:
        then = {int(x) for x in meta.get("sources") or []}
        now_ids = {int(x) for x in current_ids}
    except (TypeError, ValueError):
        return False
    return bool(then) and then != now_ids


def companion_of(path) -> str:
    """这一份草稿旁边的编号对照图（没有回空串）。"""
    try:
        from bll.dwg.bubbles import companion_of as _of

        return _of(path)
    except Exception:  # noqa: BLE001
        return ""


def _move_companion(tmp, final) -> str:
    """临时名旁边那份编号对照图挪到正式名旁边。没有回空串。"""
    try:
        from bll.dwg.bubbles import companion_path
    except Exception:  # noqa: BLE001
        return ""
    src, dest = companion_path(tmp), companion_path(final)
    if not src.is_file():
        try:
            if dest.is_file():
                dest.unlink()           # 这一份没出对照图：上一回那份说的是上一回的草稿
        except OSError:
            pass
        return ""
    try:
        os.replace(src, dest)
    except OSError as exc:
        _log(f"挪不动编号对照图 {src}: {exc!r}")
        return ""
    return str(dest)


def _mtime(path) -> float:
    try:
        return float(Path(str(path)).stat().st_mtime)
    except OSError:
        return 0.0


def edited_since_made(f: dict) -> bool:
    """这一份草稿转好之后有人改过没有（在 Excel 页里存过）。改过的存进本单时照人改的那份原样存，
    **不再按模型那一份重新渲染**——那会把人改的东西盖掉。量不出（老说明里没记）当是改过的：宁可少问一次缺的几格。"""
    made = f.get("mtime")
    if made in (None, ""):
        return True
    try:
        return abs(_mtime(f.get("path")) - float(made)) > 1.0
    except (TypeError, ValueError):
        return True


def _remember_failed(out: Made, fp: str, layout: str, old: dict | None, now: datetime, conf: dict, *,
                     transient: bool = False) -> Made:
    """没转成也记一笔，`retry_hours` 小时之内同样的原件不再花钱（填不出、写不出这种，重来多半一样；人点「重新转」照转）。

    `transient`（原件一时取不回、模型调用中途出错）：**不记**——下一次触发就再试（同收件箱「一时没读成不记」，
    2026-10-21 复核实跑过：原先网断一下就被记死、网好了也不再转）。

    **上一份转好的草稿不删**（2026-10-21 复核实跑过：原先先把整个目录删光，网断一下好草稿就没了，而且记死不再重试）：
    有上一份时只在它的说明里记一句这一回没成，草稿照旧摆着（界面上「没转成：原因」后面照样列那几份）。"""
    from bll import clock

    if transient:
        if old is not None and old.get("files"):
            out.meta = dict(old, status="failed", why=out.why)    # 只在内存里：上一份草稿照旧列着
        else:
            out.meta = {"fp": fp, "layout": layout, "status": "failed", "why": out.why,
                        "made_at": clock.now_str(), "files": []}
        return out
    retry_at = (now + timedelta(hours=float(conf.get("retry_hours", DEFAULTS["retry_hours"])))).strftime(
        "%Y-%m-%d %H:%M:%S")
    if old is not None and old.get("files"):
        meta = dict(old)
        meta.update({"status": "failed", "why": out.why, "fail_fp": fp, "fail_why": out.why,
                     "retry_at": retry_at})
    else:
        meta = {"fp": fp, "layout": layout, "status": "failed", "why": out.why, "made_at": clock.now_str(),
                "files": [], "retry_at": retry_at}
    try:
        _write_meta(out.order_id, meta)
    except OSError as exc:
        _log(f"写不下说明 {out.order_id}: {exc!r}")
    out.meta = meta
    return out
