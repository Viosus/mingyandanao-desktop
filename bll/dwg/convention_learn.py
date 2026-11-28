"""认不出的图纸：问模型「这张图的约定」、核过、照着读、交进「AI 规矩」（2026-11-28，读图回归网第四步）。

判据、核法、读法都在 `bll/dwg/conventions.py`（零模型）；这里只有会打网、会写库的那两样：
- `ask`：把普查（`bll/dwg/census.py`）交给模型，要回那份 JSON（提示词 `config/prompt_dwg_conventions.md`）。
- `learn`：一张程序什么都没读出来的图（`conventions.blank`）→ 普查值得问（`Census.worth_asking`）→ 问 → 核 →
  人关掉 / 驳回过的那几条拿掉 → 照着读（`service.apply_conventions`）→ 读出了玻璃的那几条交进「AI 规矩」
  （公司共享、程序执行的规则；有「审核确认」的当场生效、没有的待确认；同一条读法已经在了不再交）。

只在人自己点的读图里调（整理页「图纸清单」、整理页 / 明言AI 读图纸那几条：`drawing_sheets.export_sheet_index_xlsx(learn=True)`、
`content.read_content(drawing_dims=True)`），在后台线程上；收件箱、核对框这些自动的路不问模型（记下的照样用，见 `service`）。
**永不抛**：模型没配、没回、答的核不过、库写不进去，这张图照旧（读不出的照旧读不出），原因只进日志。

**同一份普查问过一次就不再问**（本机 `<data_root>/cache/dwg_conventions/`，按普查 + 提示词 + 模型名的指纹记）：
没得到能用的读法的记一笔（参数化加工图、组框图这些本来就没有玻璃的图，每转一次图纸清单都问一遍只是白等）；
得到了的记下核过、读出了玻璃的那几条，同一张图再读照着用（交进「AI 规矩」的还待确认时，换一次读法不用再花一次模型）。
人在「AI 规矩」里关掉、驳回过的照旧不用。模型没回、按了停止的不记（下一次再问）。
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field

from bll.dwg import conventions
from bll.dwg.census import Census

log = logging.getLogger(__name__)

#: 交规则时「提议人」那一格的开头（后面接谁登录着、哪份图纸）
PROPOSED_BY = "读图纸时"


@dataclass
class Learned:
    """这一次学到的。"""

    used: list[str] = field(default_factory=list)       # 照着读、读出了玻璃的那几条（标题）
    saved: list[str] = field(default_factory=list)      # 交进「AI 规矩」的，各一句结果
    asked: bool = False                                  # 真问了模型
    why: str = ""                                        # 没问 / 没成的原因（只进日志）


def _prompt(census: Census) -> str:
    from bll.config import load_prompt_text

    rules, _where = load_prompt_text("prompt_dwg_conventions.md")
    if not rules.strip():
        rules = ("认出这张 CAD 图上哪一组块属性、哪一种字写着玻璃的编号、宽、高、数量；只从下面的东西里挑、原样抄，不要给数。"
                 '只输出 {"blocks": [{"block", "glass_no", "width", "height", "qty", "config", "drawing_no", "note"}],'
                 ' "numbers": [], "lines": [{"template", "example"}], "none": ""}。')
    return rules.strip() + "\n\n" + census.render()


def _model(params: dict) -> str:
    name = str(params.get("model") or "").strip()
    if name:
        return name
    try:
        from bll.ai.router import pick_route

        return str(pick_route("", strong="认这张图纸的写法").model or "")
    except Exception:  # noqa: BLE001 - 分流配置读不出就用 llm.yaml 的 text 段
        return ""


def _memo_path(census: Census, params: dict):
    """这一份普查问过之后记在哪儿（本机缓存）。取不到数据盘就是 None。"""
    try:
        from bll.config import data_root

        key = hashlib.sha1(json.dumps([_prompt(census), _model(params)], ensure_ascii=False).encode("utf-8")).hexdigest()
        return data_root() / "cache" / "dwg_conventions" / f"{key[:24]}.json"
    except Exception:  # noqa: BLE001
        return None


def _asked_before(census: Census, params: dict) -> list[conventions.Part] | None:
    """问过这一份普查：回当时核过、读出了玻璃的那几条（没得到能用的就是空表）；没问过回 None。"""
    path = _memo_path(census, params)
    try:
        if path is None or not path.is_file():
            return None
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    parts = got.get("parts") if isinstance(got, dict) else None
    return [conventions.Part(params=dict(x)) for x in parts or []
            if isinstance(x, dict) and not conventions.validate_params(x)]


def _remember(census: Census, params: dict, parts: list[conventions.Part], why: str = "") -> None:
    path = _memo_path(census, params)
    if path is None:
        return
    try:
        from bll import clock

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"at": clock.now_str(), "why": why, "name": census.name,
                                    "parts": [pt.params for pt in parts]}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def ask(census: Census, *, cfg: dict | None = None, should_stop=None,
        params: dict | None = None) -> tuple[dict | None, str]:
    """问一次模型。回 (答的 JSON, 没成的原因)。**会打网**，只在后台线程里调。"""
    from bll.knowledge.rule_keys import model_ready

    ok, why = model_ready(cfg)
    if not ok:
        return None, why
    p = conventions.load_params(params)
    from bll.ai import llm_client

    try:
        result = llm_client.chat([{"role": "user", "content": _prompt(census)}], cfg=cfg, json_mode=True,
                                 temperature=0.0, thinking=False, model=_model(p), should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 模型那头的错：这张图照旧
        return None, f"没问成模型（{str(exc).strip().splitlines()[0][:60] if str(exc).strip() else '出错了'}）"
    if getattr(result, "finish_reason", "") == "stopped":
        return None, "按了停止"
    if getattr(result, "truncated", False):
        return None, "模型答到一半断了"
    obj = llm_client.extract_json_object(str(getattr(result, "content", "") or ""))
    if not isinstance(obj, dict):
        return None, "模型答的不是那份 JSON"
    return obj, ""


def _turned_down(conn, slug: str) -> bool:
    """这一条读法人关掉过、驳回过（「AI 规矩」里）：这一次也不用、不再交。"""
    if conn is None:
        return False
    try:
        from bll.rules import store

        rule = store.find_slot(conn, "", slug)
        if rule is not None:
            return bool(getattr(rule, "closed", False))
        row = conn.execute("SELECT 1 FROM change_log WHERE action = ? AND note LIKE ? LIMIT 1",
                           (store.REJECT_ACTION, f"%slug {slug}%")).fetchone()
        return row is not None
    except Exception:  # noqa: BLE001 - 查不了就当没关过（读这一张照旧用、交的时候库会再拦）
        log.exception("conventions：查「AI 规矩」里有没有关掉过出错")
        return False


def _page(part: conventions.Part, by: str):
    from bll.knowledge.model import Page

    title, body = conventions.render(part.params)
    return Page(slug=conventions.slug_of(part.params), title=title, body=body, kind="rule", feature="format",
                layout="drawing", stage="global", priority=2, owner="", status="pending", source="db",
                updated_by=by,
                extra={"enforce": "program", "type_code": conventions.TYPE_CODE, "params": dict(part.params)})


def _save(conn, parts: list[conventions.Part], name: str) -> list[str]:
    """读出了玻璃的那几条交进「AI 规矩」。回每一条的结果句。同一条读法已经在了（不论什么状态）不再交。"""
    if conn is None or not parts:
        return []
    from bll.auth import caps
    from bll.knowledge.sources import current_proposer_label, refresh_snapshot
    from bll.rules import store

    who = current_proposer_label()
    by = f"{PROPOSED_BY}（{who}）：{name}" if name else f"{PROPOSED_BY}（{who}）"
    out: list[str] = []
    confirmed = False
    for part in parts:
        slug = conventions.slug_of(part.params)
        try:
            if store.find_slot(conn, "", slug) is not None:
                continue
            ok, said, ref = store.propose(conn, _page(part, by), updated_by=by)
            if not ok:
                log.warning("conventions：交规则没成：%s", said)
                continue
            if caps.has(caps.KB_REVIEW):
                live, said2 = store.confirm_now(conn, ref, updated_by=by)
                confirmed = confirmed or live
                said = said.replace("待确认", "已生效") if live else said2 or said
            out.append(said)
        except Exception:  # noqa: BLE001
            log.exception("conventions：交规则出错")
    if out:
        try:
            refresh_snapshot(conn)
        except Exception:  # noqa: BLE001 - 快照没刷成：下一次刷快照时自然带上
            log.exception("conventions：交完规则刷快照出错")
    return out


def learn(read, ezdoc, *, name: str = "", src: str = "", conn=None, cfg: dict | None = None,
          should_stop=None, params: dict | None = None) -> Learned:
    """见文件头。`read` 是 `service.DrawingRead`（照约定读出来的直接改在它身上），`ezdoc` 是解析好的文档。永不抛。"""
    out = Learned()
    try:
        p = conventions.load_params(params)
        if not p.get("enabled", True):
            out.why = "关着"
            return out
        if ezdoc is None or not conventions.blank(read):
            return out
        from bll.dwg import census as census_mod

        census = census_mod.build(read, ezdoc, name=name)
        if not census.worth_asking():
            out.why = "图上没有像编号的东西"
            return out
        memo = _asked_before(census, p)
        if memo is not None and not memo:
            out.why = "这张图问过了，没得到能用的读法"
            return out
        if memo is not None:
            candidates, none_said = memo, ""              # 同一张图问过、答过能用的：照着用，不再问
        else:
            obj, why = ask(census, cfg=cfg, should_stop=should_stop, params=params)
            out.asked = True
            if obj is None:
                out.why = why
                return out
            got = conventions.check(obj, census, params)
            for d in got.dropped:
                log.info("conventions：没收：%s", d)
            candidates, none_said = got.parts, got.none_said
        own = conn
        opened = False
        if own is None:
            try:
                from bll.store import db

                own = db.connect()
                opened = True
            except Exception:  # noqa: BLE001 - 连不上库：照样读这一张，只是记不下
                own = None
        try:
            parts = [pt for pt in candidates if not _turned_down(own, conventions.slug_of(pt.params))]
            if not parts:
                out.why = none_said or "答的读法核不过"
                if memo is None:
                    _remember(census, p, [], out.why)
                return out
            from bll.dwg.service import apply_conventions

            used = apply_conventions(read, ezdoc, src or name, parts, params=params)
            if not used:
                out.why = "照答的读法读不出玻璃"
                if memo is None:
                    _remember(census, p, [], out.why)
                return out
            out.used = used
            useful = [pt for pt in parts if conventions.render(pt.params)[0] in used]
            if memo is None:
                _remember(census, p, useful)
            out.saved = _save(own, useful, name)
        finally:
            if opened and own is not None:
                try:
                    own.close()
                except Exception:  # noqa: BLE001
                    pass
    except Exception:  # noqa: BLE001 - 学不成：这张图照旧
        log.exception("conventions：学这张图的读法出错")
    return out
