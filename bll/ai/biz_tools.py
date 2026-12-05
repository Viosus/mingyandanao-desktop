"""明言AI 的业务工具：待办、AI 收件箱、报价与价目表、归一词典（2026-10-14）。

由来
----
用户 2026-10-14 拍板：明言AI（对话里的模型）要能用应用里所有的功能，删除也放开到所有——每一次写 / 删都过对话里的
确认卡片（卡片由 `bll/ai/chat_service` 弹，这里只写处理函数与卡片上那几行字）。工具的登记（名字、描述、参数表）
在 `bll/ai/tools.py`，本模块只交处理函数；`tools.py` 在顶层 import 本模块，所以**本模块绝不在顶层 import tools.py**
（会成环），要用它的看价闸门 `price_allowed` 一律在函数体里延迟导入。

签名一律 `fn(conn, args: dict) -> str`（conn 是 chat_service 开好的库连接，sqlite3 或项目的 MySQL 包装）；
写操作另配一个 `preview_<名字>(conn, args) -> list[str]`，交回确认卡上要摆的几行，每行以「动的是：」开头，
查不到返回空列表、绝不抛。（原先删除类还配一行「删掉之后：找不回来…」，2026-10-15 用户「检查所有页面上的提醒文字，
全删」——确认卡只留问题 + 对象，删了。）

口径
----
- **读的结果给模型看**：`json.dumps(..., ensure_ascii=False)`；**写的结果会印在确认卡上**：按铁律 12 只说结果与原因，
  不接下一步。缺值一律「未提供」（铁律 3），异常类名只进 stderr（铁律 6）。数字写法走 `bll/numfmt.fmt_num`。
- **待办**（2026-11-05 三端互通）：登录着明言大脑就读写服务器上的那一张清单（`bll/todos/server_todos`：记录上的「会后」
  与个人待办，电脑版、网页版、手机同一张），本机文件（`bll/todos/local_store`）里还没传上去的也列；没登录 / 连不上 /
  服务器还不认个人待办时只管本机文件（下一次跟服务器对的时候界面那一侧会把它搬上去）。不碰库，conn 用不上。
  AI 提的（记录上不是手加的）只能勾、改提醒，不改内容、不删（服务器也这么拦）。
  **界面那一侧（`activity/todo_feed.TodoFeed`）把待办缓存在内存里、不会自己重读**，所以这几个写函数做完之后要由调用方
  通知它重读（见 `bll/ai/tools.py` 登记处的说明）。
- **收件箱**只走当场零模型核对那一条路（`service.evaluate(conn, oid, rules=policy.load(conn))`，同资源页进文件夹时
  `orders_activity._inbox_evaluate_in`）：AI 先前读过的内容会算进去，这一下绝不叫模型读文件。
- **报价、价目表**交出单价金额，一律先过看价闸门 `bll.ai.tools.price_allowed`（判不出权限一律拒，同 2026-09-13 那条）。
  报价预览**不存**；存一版走 `engine.save_quote_versioned`（报价页按「保存」时那一条）。删价目行 / 加价规则走
  `engine.delete_price_rows`（报价页「删除选中」也走它）。
- **归一词典**的写一律走 `bll/store/normalize_dict`（它自己有权限闸门：新增没权限降成待确认、删要「维护 AI 规则」、
  确认要「审核确认」），这里只在前后补一句「哪几条已经不在了 / 本来就生效了」。
"""

from __future__ import annotations

import json
import sys
from typing import Any

from bll.numfmt import fmt_num

#: 报价预览 / 价目表一次最多列几行（行数上千的单子全列出来，模型那一侧白烧 token；合计照全部行算）
_MAX_ROWS = 300
#: 删除时 IN 每块几个（Win7 那套 SQLite 上限 999）
_IN_CHUNK = 900


def _log(msg: str) -> None:
    print(f"[biz_tools] {msg}", file=sys.stderr, flush=True)


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _n(value, dec: int = 4) -> str:
    """数 → 给人看的字；缺值「未提供」（铁律 3）。"""
    return fmt_num(value, dec) or "未提供"


def _s(value) -> str:
    text = str(value or "").strip()
    return text or "未提供"


def _flag(value) -> bool | None:
    """模型交来的布尔：真布尔照收，"true" / "false" 这类字也认；认不出 = None。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value or "").strip().lower()
    if text in ("true", "1", "yes", "是", "对"):
        return True
    if text in ("false", "0", "no", "否", "不"):
        return False
    return None


def _int_list(value) -> list[int] | None:
    """整数编号列表（去重、保序）；不是列表、空、有认不出的一律 None。"""
    if not isinstance(value, list) or not value:
        return None
    out: list[int] = []
    for v in value:
        if isinstance(v, bool):
            return None
        try:
            i = int(v)
        except (TypeError, ValueError):
            return None
        if str(v).strip() != str(i) and not isinstance(v, int):
            return None
        if i not in out:
            out.append(i)
    return out


def _str_list(value) -> list[str] | None:
    if not isinstance(value, list) or not value:
        return None
    out: list[str] = []
    for v in value:
        text = str(v or "").strip()
        if text and text not in out:
            out.append(text)
    return out or None


def _ids_said(ids) -> str:
    return "、".join(str(i) for i in ids)


def _price_allowed() -> str:
    """看价闸门：空串 = 放行，否则中文理由。判据只此一份（`bll.ai.tools.price_allowed`），这里只转一手——
    延迟导入：tools.py 在顶层 import 本模块，顶层互相 import 会成环。"""
    from bll.ai.tools import price_allowed

    return price_allowed()


def _admin_ok() -> bool:
    """成本模型那本价表（内部成本价）只给有「维护价格」的人看（2026-10-21 堵外泄；2026-12-03 从「只给管理员」放宽到
    「管理员 + 授权的人」）。判据是 `bll.pricing.books.can_edit_prices`，判不出一律当没有。"""
    try:
        from bll.pricing.books import can_edit_prices

        return bool(can_edit_prices())  # 管理员 + 有「维护价格」的人
    except Exception as exc:  # noqa: BLE001 - 判不出按不是管理员
        _log(f"判管理员权限失败：{exc!r}")
        return False


def _price_ok() -> bool:
    """预览里要不要摆价：判不出就当不能（同闸门口径），绝不抛。"""
    try:
        return _price_allowed() == ""
    except Exception as exc:  # noqa: BLE001 - 预览绝不抛
        _log(f"看价闸门判不出：{exc!r}")
        return False


def _find_order(conn, args: dict) -> tuple[dict | None, str]:
    """按订单号（还没有订单号的单按 order_id）找一单：(订单, 找不到时那一句)。判据在 `tools.find_order_arg`
    （2026-10-23 只用订单号）。"""
    from bll.ai.tools import find_order_arg

    return find_order_arg(conn, args)


def _order_label(order: dict) -> str:
    """说到这一单时的叫法：「订单号「JX…」」，没号的用客户与项目认（`order_ops.order_said`）。"""
    from bll.store.order_ops import order_said

    return order_said(order)


# ================================================================ 待办（2026-11-05 三端互通）

#: 服务器上的待办没取到时交给模型的那一句（后面接原因）
_REMOTE_NOT_READ = "明言大脑服务器上的待办没取到"
#: AI 提的不能改内容、不能删（服务器也这么拦）
_AI_TODO_SAID = "AI 提的待办不能改内容、不能删，可以勾掉、改提醒时间"


def _todo_title(item) -> str:
    return str(getattr(item, "title", "") or "").strip() or "未提供"


def _remind_said(item, now) -> tuple[str, str]:
    """(提醒时间, 到点没有)。"""
    from bll.todos import model

    when = model.remind_dt(item)
    if when is None:
        return "不提醒", "没设提醒"
    return model.remind_text(item.remind_at), ("已到点" if model.is_due(item, now) else "还没到")


def _new_brain_client():
    """按登录状态建明言大脑客户端（判据全在 `BrainClient.from_login`：断网开关、地址白名单、会话）。测试换掉这一个。"""
    from bll.brain.client import BrainClient

    return BrainClient.from_login()


def _brain():
    """(客户端, 连不上的原因)。没会话、断网、地址没配都是 (None, 中文原因)，不抛。"""
    from bll.brain.errors import BrainError

    try:
        return _new_brain_client(), ""
    except BrainError as exc:
        return None, exc.message
    except Exception as exc:  # noqa: BLE001 - 建不成客户端不许把工具拖垮
        print(f"[biz_tools] 建明言大脑客户端出错：{type(exc).__name__}", file=sys.stderr)
        return None, "连不上明言大脑服务器"


def _remote_todos(client, include_done: bool):
    """服务器上的待办（`server_todos.fetch`）；(清单, 没取到的原因)。"""
    from bll.brain.errors import BrainError
    from bll.todos import server_todos

    try:
        return server_todos.fetch(client, done_limit=50 if include_done else 0), ""
    except BrainError as exc:
        return [], exc.message


def _source_of(item) -> str:
    from bll.todos.model import KIND_MANUAL

    if not getattr(item, "remote", False):
        return "这台电脑上（还没传到服务器）"
    if item.kind == KIND_MANUAL:
        return "个人待办"
    return f"会后（{item.detail or '未关联客户'}）"


def todo_list(conn, args: dict) -> str:
    """列待办（只读）：服务器上的（会后与个人待办）+ 本机还没传上去的。args：include_done（缺省 false，true 连做完的一起列）。"""
    from bll import clock
    from bll.todos import local_store

    include_done = _flag(args.get("include_done")) is True
    local = local_store.load()
    note = local_store.last_note()
    client, why = _brain()
    remote: list = []
    if client is not None:
        try:
            remote, why = _remote_todos(client, include_done)
        finally:
            client.close()
    items = remote + local
    now = clock.now()
    rows = []
    for t in items:
        if t.done and not include_done:
            continue
        when, due = _remind_said(t, now)
        rows.append({"key": t.key, "内容": _todo_title(t), "提醒时间": when, "到点没有": due,
                     "做完没有": "做完了" if t.done else "没做完", "来源": _source_of(t),
                     "能改内容": "能" if t.can_edit() else "不能（AI 提的，只能勾、改提醒）"})
    out: dict = {"待办": rows, "条数": len(rows)}
    hidden = sum(1 for t in local if t.done) if not include_done else 0
    if hidden:
        out["没列出的"] = f"做完了的待办没列（include_done=true 才列）"
    if why:
        out["说明"] = f"{_REMOTE_NOT_READ}：{why}；上面只有这台电脑上的"
    if note:
        out["读文件时"] = note
    return _dump(out)


def todo_add(conn, args: dict) -> str:
    """加一条待办（写）。args：title（必填）、remind_at（可空，「YYYY-MM-DD HH:MM」北京时间）。
    登录着就加到服务器上（个人待办，电脑版、网页版、手机都看得见）；加不上记在这台电脑上，连上之后自动传上去。"""
    from bll.brain.errors import BrainError
    from bll.todos import local_store, server_todos

    title = str(args.get("title") or "").strip()
    if not title:
        return "参数缺失：title（待办内容），没有加。"
    remind = "" if args.get("remind_at") is None else str(args.get("remind_at"))
    try:
        probe = local_store.new_item(title, remind)
    except ValueError as exc:
        return f"{exc}没有加。"
    when = f"，到 {probe.remind_at} 提醒" if probe.remind_at else ""
    extra = ""
    client, _why = _brain()
    if client is not None:
        try:
            item = server_todos.add(client, probe.title, probe.remind_at)
        except BrainError as err:
            if server_todos.unsupported(err):
                extra = "（明言大脑服务器还不能存个人待办，先记在这台电脑上）"
            elif err.kind in ("invalid", "forbidden", "conflict", "cancelled"):
                return f"待办没加上：{err.message}"
            elif err.maybe_sent:
                return f"不确定这条待办加上没有：{err.message}"
            else:
                extra = f"（连不上明言大脑服务器，先记在这台电脑上，连上之后自动传上去：{err.message}）"
        else:
            return f"已记下待办「{item.title}」{when}。"
        finally:
            client.close()
    item = local_store.add(title, remind)
    said = f"已记下待办「{item.title}」{when}。{extra}"
    note = local_store.last_note()
    return f"{said}{note}" if note else said


def _check_todo_key(key: str) -> str:
    if not key:
        return "参数缺失：key（待办的 key），没有改。"
    return ""


def _todo_by_key(key: str):
    """(那一条, 没找到时的原因)：本机文件里的直接找；服务器上的（`meeting:` 开头）取一次清单找。"""
    from bll.todos import local_store, server_todos

    if not server_todos.is_remote_key(key):
        return next((t for t in local_store.load() if t.key == key), None), ""
    client, why = _brain()
    if client is None:
        return None, why
    try:
        items, why = _remote_todos(client, True)
    finally:
        client.close()
    return next((t for t in items if t.key == key), None), why


def todo_update(conn, args: dict) -> str:
    """改一条待办（写）。args：key（必填）、title / remind_at / done（给了哪个改哪个；remind_at 传空串 = 清掉提醒）。
    服务器上的写服务器；AI 提的只能勾、改提醒。"""
    from bll.todos import local_store, model, server_todos

    key = str(args.get("key") or "").strip()
    bad = _check_todo_key(key)
    if bad:
        return bad
    # 给了 null 当没给（模型常把没打算改的参数也带上、值是 null）；remind_at 给空串才是清掉提醒
    has_title, has_remind, has_done = (args.get(k) is not None for k in ("title", "remind_at", "done"))
    if not (has_title or has_remind or has_done):
        return "没有给要改的内容（title / remind_at / done），没有改。"
    # 先把要写的全部验一遍，再动文件 / 服务器：不许改了一半再报错
    new_title = None
    if has_title:
        new_title = str(args.get("title") or "").strip()
        if not new_title:
            return f"{local_store.EMPTY_TITLE_MSG}没有改。"
    new_remind = None
    if has_remind:
        raw = args.get("remind_at")
        try:
            new_remind = model.remind_text(str(raw))
        except ValueError as exc:
            return f"{exc}没有改。"
    done = None
    if has_done:
        done = _flag(args.get("done"))
        if done is None:
            return f"done 要是 true 或 false（给的是「{args.get('done')}」），没有改。"
    before, why = _todo_by_key(key)
    if before is None:
        if why:
            return f"{_REMOTE_NOT_READ}，没有改：{why}"
        note = local_store.last_note()
        return f"没有这条待办（{key}）。{note}" if note else f"没有这条待办（{key}）。"
    if new_title is not None and new_title != _todo_title(before) and not before.can_edit():
        return f"{_AI_TODO_SAID}，没有改。"
    old_title = _todo_title(before)
    if server_todos.is_remote_key(key):
        said = _update_remote(before, new_title, new_remind, done)
        if said:
            return said
        notes: list[str] = []
    else:
        notes = []
        if new_title is not None or new_remind is not None:
            if not local_store.update(key, title=new_title, remind_at=new_remind):
                return f"没有这条待办（{key}）。"
            notes.append(local_store.last_note())
        if done is not None:
            local_store.set_done(key, done)
            notes.append(local_store.last_note())
    bits = []
    if new_title is not None and new_title != old_title:
        bits.append(f"内容改成「{new_title}」")
    if new_remind is not None:
        bits.append(f"提醒时间改成 {new_remind}" if new_remind else "清掉了提醒时间")
    if done is not None:
        bits.append("标成做完了" if done else "标成没做完")
    said = f"待办「{old_title}」" + ("：" + "，".join(bits) + "。" if bits else "没有变化。")
    tail = "；".join(n for n in notes if n)
    return f"{said}{tail}" if tail else said


def _update_remote(item, new_title, new_remind, done) -> str:
    """写服务器上的那一条；成了回空串，没成回一句原因。"""
    from bll.brain.errors import BrainError
    from bll.todos import server_todos

    client, why = _brain()
    if client is None:
        return f"待办没改成：{why}"
    try:
        if (new_title is not None and new_title != item.title) or new_remind is not None:
            server_todos.update(client, item, title=new_title if new_title != item.title else None,
                                remind_at=new_remind)
        if done is not None:
            server_todos.set_done(client, item, done)
    except BrainError as err:
        return f"待办没改成：{err.message}"
    finally:
        client.close()
    return ""


def todo_delete(conn, args: dict) -> str:
    """删待办（写）。args：keys（key 的数组）。服务器上的删服务器上的；AI 提的删不了。"""
    from bll.brain.errors import BrainError
    from bll.todos import local_store, server_todos

    keys = _str_list(args.get("keys"))
    if keys is None:
        return "参数缺失：keys（要删的待办 key 列表），没有删。"
    remote_keys = [k for k in keys if server_todos.is_remote_key(k)]
    keys = [k for k in keys if not server_todos.is_remote_key(k)]
    titles = {t.key: _todo_title(t) for t in local_store.load()}
    gone: list[str] = []
    missing: list[str] = []
    refused: list[str] = []
    notes: list[str] = []
    for k in keys:
        if k not in titles:
            missing.append(k)
            continue
        if local_store.remove(k):
            gone.append(titles[k])
        else:
            missing.append(k)
        note = local_store.last_note()
        if note and note not in notes:
            notes.append(note)
    failed = ""
    if remote_keys:
        client, why = _brain()
        if client is None:
            failed = why
        else:
            try:
                items, why = _remote_todos(client, True)
                if why:
                    failed = why
                else:
                    by_key = {t.key: t for t in items}
                    for k in remote_keys:
                        t = by_key.get(k)
                        if t is None:
                            missing.append(k)
                        elif not t.can_edit():
                            refused.append(_todo_title(t))
                        else:
                            try:
                                server_todos.remove(client, t)
                                gone.append(_todo_title(t))
                            except BrainError as err:
                                if err.kind == "not_found":
                                    missing.append(k)
                                else:
                                    failed = err.message
                                    break
            finally:
                client.close()
    parts = []
    if gone:
        parts.append(f"已删除 {len(gone)} 条待办：" + "、".join(f"「{t}」" for t in gone) + "。")
    if missing:
        parts.append(f"这几条不在了：{'、'.join(missing)}。")
    if refused:
        parts.append(f"{_AI_TODO_SAID}：" + "、".join(f"「{t}」" for t in refused) + "。")
    if failed:
        parts.append(f"服务器上的待办没删成：{failed}。")
    if not gone:
        parts.append("一条都没有删。")
    return "".join(parts) + "；".join(notes)


def preview_todo_add(conn, args: dict) -> list[str]:
    try:
        from bll.todos import model

        title = str(args.get("title") or "").strip()
        if not title:
            return []
        raw = args.get("remind_at")
        when = model.remind_text("" if raw is None else str(raw))
        return [f"动的是：新加一条待办「{title}」，" + (f"到 {when} 提醒" if when else "不提醒")]
    except Exception:  # noqa: BLE001 - 预览绝不抛
        return []


def preview_todo_update(conn, args: dict) -> list[str]:
    try:
        from bll.todos import model

        key = str(args.get("key") or "").strip()
        if _check_todo_key(key):
            return []
        item, _why = _todo_by_key(key)
        if item is None:
            return []
        bits = []
        if args.get("title") is not None:
            title = str(args.get("title") or "").strip()
            if not title or (title != _todo_title(item) and not item.can_edit()):
                return []                      # 执行时会拒（空的 / AI 提的不改内容），卡片上不摆一句假的
            bits.append(f"内容改成「{title}」")
        if args.get("remind_at") is not None:
            when = model.remind_text(str(args.get("remind_at")))
            bits.append(f"提醒时间改成 {when}" if when else "清掉提醒时间")
        if args.get("done") is not None:
            done = _flag(args.get("done"))
            if done is not None:
                bits.append("标成做完了" if done else "标成没做完")
        if not bits:
            return []
        return [f"动的是：改待办「{_todo_title(item)}」：" + "，".join(bits)]
    except Exception:  # noqa: BLE001 - 预览绝不抛（认不出的提醒时间也到这里：执行时再说原因）
        return []


def preview_todo_delete(conn, args: dict) -> list[str]:
    try:
        from bll.todos import local_store, server_todos

        keys = _str_list(args.get("keys")) or []
        titles = {t.key: _todo_title(t) for t in local_store.load()}
        if any(server_todos.is_remote_key(k) for k in keys):
            client, _why = _brain()
            if client is not None:
                try:
                    items, _why = _remote_todos(client, True)
                finally:
                    client.close()
                titles.update({t.key: _todo_title(t) for t in items if t.can_edit()})
        hit = [titles[k] for k in keys if k in titles]
        if not hit:
            return []
        return ["动的是：删除待办" + "、".join(f"「{t}」" for t in hit)]
    except Exception:  # noqa: BLE001 - 预览绝不抛
        return []


# ================================================================ AI 收件箱（只读、零模型）

def _evidence_said(e) -> str:
    from bll.inbox.checklist import INFERRED

    if e.kind == INFERRED:
        return f"按{e.rule or '推断'}推断「{e.value}」" if e.value else f"按{e.rule or '推断'}推断"
    return f"{e.source or '某份资料'}写「{e.value}」"


def _cap_said(cap) -> dict | None:
    if cap is None:
        return None
    from bll.inbox import capability

    zh = dict(capability.STATUS_ZH)
    zh.update({"partial": "部分外协", "none": "判断不了"})
    out: dict = {"结论": _s(getattr(cap, "summary", "")),
                 "状态": zh.get(str(getattr(cap, "status", "") or ""), "判断不了")}
    groups = []
    for g in getattr(cap, "groups", None) or []:
        groups.append({"玻璃配置": _s(getattr(g, "config", "")),
                       "结论": zh.get(str(getattr(g, "status", "") or ""), "判断不了"),
                       "行数": getattr(g, "lines", 0),
                       "原因": [str(r) for r in (getattr(g, "reasons", None) or [])]})
    if groups:
        out["各组"] = groups
    missing = [getattr(p, "title", "") for p in (getattr(cap, "missing", None) or [])]
    if missing:
        out["还没填的设备参数"] = [m for m in missing if m]
    return out


#: 收件箱工具回给模型的尺寸最多几行（一单几百行全给，模型的上下文就被尺寸占满了）
_INBOX_SIZE_ROWS = 60


def inbox_status(conn, args: dict) -> str:
    """一单的收件核对结论（只读、零模型）。args：order_no（订单号；还没有订单号的单给 order_id）。"""
    from bll.inbox import policy, service
    from bll.inbox.checklist import INFERRED, STATUS_ZH

    order, why = _find_order(conn, args)
    if order is None:
        return why
    oid = int(order["id"])
    res = service.evaluate(conn, oid, rules=policy.load(conn))
    if res is None:
        return f"没有找到{_order_label(order)}"
    chip, _level = res.chip()
    out: dict = {"订单号": _s(order.get("order_no")), "订单 id": oid,
                 "客户": _s(order.get("customer")), "项目": _s(order.get("project_name")),
                 "文件夹里的文件": len(res.files or []),
                 "结论": res.summary(), "卡片上写的": chip or "未提供"}
    for name, items in res.groups():
        rows = []
        for r in items:
            label = r.spec.label + ("（重要）" if getattr(r.spec, "important", False) else "")
            if name == "没收到":
                rows.append({"项": label, "说明": r.note or "没收到"})
            elif name == "有冲突":
                rows.append({"项": label, "各处写的": [_evidence_said(e) for e in r.evidences]})
            elif name == "可推断":
                rules = [e.rule for e in r.evidences if e.kind == INFERRED and e.rule]
                rows.append({"项": label, "推断的值": _s(r.value), "依据": "；".join(rules) or "未提供",
                             "注意": "这是推断，还没人确认"})
            elif name == "已收到":
                srcs = [e.source for e in r.evidences if e.source]
                rows.append({"项": label, "值": _s(r.value), "怎么来的": STATUS_ZH.get(r.status, "已收到"),
                             "出处": "；".join(dict.fromkeys(srcs)) or "未提供"})
            elif name == service.EXCUSED_GROUP:
                rows.append({"项": label, "怎么定的": _s(r.excused_by)})
            else:
                rows.append({"项": label, "状态": STATUS_ZH.get(r.status, "未提供"), "说明": r.note or "未提供"})
        out[name] = rows
    # 世界上没有的玻璃规格（2026-11-17，`bll/inbox/glass_exists`）：一种产品一条
    gx = list(getattr(res, "nonexistent", None) or ())
    if gx:
        out["不存在的玻璃"] = [{"玻璃配置": f.config, "没有的那几层": list(f.layers), "为什么": list(f.why),
                            "出处": f.source or "未提供"} for f in gx]
    # 客户加工要求与本厂内控标准的逐条比对（2026-11-08，`bll/inbox/internal_std`）
    from bll.inbox.internal_std import std_said

    ics = list(getattr(res, "internal", None) or ())
    if ics:
        out["客户要求与内控标准"] = [{"项": d.topic, "客户要求": d.quote, "结论": d.verdict_zh,
                                "内控标准": std_said(d) or "未提供", "差在哪": d.why or "未提供",
                                "文件": d.file_name or "未提供"} for d in ics]
    # 客户加工标准与国标的逐条比对（2026-10-25，`bll/inbox/standards`）
    found = list(getattr(res, "standards", None) or ())
    if found:
        out["客户标准与国标"] = [{"项": d.topic, "客户要求": d.quote, "结论": d.verdict,
                              "国标": f"{d.cite}：{d.gb_quote}" if d.gb_quote else "未提供",
                              "差在哪": d.why or "未提供", "文件": d.file_name or "未提供"} for d in found]
    # 产品明细与尺寸逐行（2026-10-14，同页签那两行展开的；只给产品、尺寸、数量，不给价）
    from bll.inbox import products as pm

    if res.products:
        out["产品"] = [{"产品": c[0], "行数与片数": c[1] or "未提供", "出处": c[2]}
                      for c in (pm.product_cells(p) for p in pm.products(res.products))]
        sized = pm.sized(res.products)
        out["尺寸"] = [{"编号": c[0], "尺寸": c[1], "出处": c[2]}
                      for c in (pm.size_cells(i, p) for i, p in enumerate(sized[:_INBOX_SIZE_ROWS], 1))]
        if len(sized) > _INBOX_SIZE_ROWS:
            out["尺寸还有"] = f"{len(sized) - _INBOX_SIZE_ROWS} 行没列出"
    # 工艺审核逐片（2026-10-19，`bll/inbox/process_review`）：哪几片能做、哪几片外协 / 要确认 / 判断不了
    from bll.inbox.process_review import review_said

    rv = review_said(getattr(res, "review", None))
    if rv is not None:
        out["工艺审核"] = rv
    cap = _cap_said(res.capability)
    if cap is not None:
        out["工厂能不能做"] = cap
    if res.notes:
        out["说明"] = list(res.notes)
    out["怎么算的"] = "当场零模型核对：AI 先前读过的内容算进去了，这一次没有叫模型读文件"
    return _dump(out)


# ================================================================ 报价与价目表（要看价权限）

def _quote_for(conn, args: dict, *, brands: dict | None = None, overrides: dict | None = None):
    """(订单, 报价, 找不到 / 算不了时那一句)。按 order_no 找单，book_id 给了就按那一张价目表算。"""
    from bll.pricing import engine

    order, why = _find_order(conn, args)
    if order is None:
        return None, None, why
    book_id = None
    raw = args.get("book_id")
    if raw not in (None, ""):
        try:
            book_id = int(raw)
        except (TypeError, ValueError):
            return order, None, f"book_id 要是整数（给的是「{raw}」）"
        if engine.load_price_book(conn, book_id) is None:
            return order, None, f"没有编号为 {book_id} 的价目表"
    quote = engine.quote_for_order(conn, int(order["id"]), price_book_id=book_id, brands=brands or None,
                                   overrides=overrides or None)
    if quote.material_list_id is None or not quote.lines:
        return order, None, f"{_order_label(order)}还没有料单明细，没法报价"
    return order, quote, ""


def _book_name(conn, quote) -> str:
    from bll.pricing import engine
    from bll.pricing.cost_model import COST_BOOK_NAME

    if quote.price_book_id:
        book = engine.load_price_book(conn, int(quote.price_book_id))
        return _s(book.get("name") if book else "")
    return COST_BOOK_NAME if quote.priced_lines else "没有可用的价目表"


def _quote_dict(conn, order: dict, quote) -> dict:
    rows = []
    for ln in quote.lines[:_MAX_ROWS]:
        row = {"玻璃编号": _s(ln.glass_no), "配置": _s(ln.product_config), "宽mm": _n(ln.width_mm),
               "高mm": _n(ln.height_mm), "数量": _n(ln.qty)}
        if ln.needs_input:
            row["算不出"] = _s(ln.reason)
        else:
            row.update({"计费面积㎡": _n(ln.charge_area_m2), "单价元每㎡": _n(ln.base_unit_price),
                        "加价元": _n(ln.extra_amount), "金额元": _n(ln.amount)})
        rows.append(row)
    bad = len(quote.needs_input_lines)
    out: dict = {"订单号": _s(order.get("order_no")), "价目表": _book_name(conn, quote),
                 "行数": len(quote.lines), "算不出的行": bad, "明细": rows}
    if len(quote.lines) > _MAX_ROWS:
        out["没列出的"] = f"还有 {len(quote.lines) - _MAX_ROWS} 行没列出来（合计照全部行算）"
    if quote.order_extras:
        out["整单加价"] = [{"名称": _s(s.label), "金额元": _n(s.value), "说明": _s(s.detail)}
                       for s in quote.order_extras]
    total = quote.total_amount
    if bad:
        out["合计面积㎡"] = f"{_n(quote.total_area_m2)}（只算了算得出的 {len(quote.lines) - bad} 行）"
        out["合计金额元"] = f"不给出：有 {bad} 行算不出价"
    else:
        out["合计面积㎡"] = _n(quote.total_area_m2)
        out["合计金额元"] = _n(total)
    return out


def _brand_args(conn, args: dict) -> tuple[dict, dict, str]:
    """模型交的 brands（{类别名或类别键: 品牌名}）与 profit → ({类别键: 品牌}, overrides, 认不出时那一句）。2026-12-04。"""
    from bll.pricing import brand_table as bt

    picks: dict = {}
    raw = args.get("brands")
    if raw not in (None, "", {}):
        if not isinstance(raw, dict):
            return {}, {}, "brands 要是 {材料类别: 品牌}"
        cats = bt.choices(bt.rows(conn))
        for name, brand in raw.items():
            key = str(name or "").strip()
            hit = [c for c in cats if key in (c["cat"], c["name"])] or [c for c in cats if key == c["kind_zh"]]
            if len(hit) != 1:
                have = "、".join(c["name"] for c in cats) or "（流动价格表还没建）"
                return {}, {}, f"流动价格表里认不出「{key}」这一类（有：{have}）"
            brand = str(brand or "").strip()
            if brand and brand not in hit[0]["brands"]:
                return {}, {}, f"「{hit[0]['name']}」里没有「{brand}」（有：{'、'.join(hit[0]['brands'])}）"
            picks[hit[0]["cat"]] = brand
    overrides: dict = {}
    profit = args.get("profit")
    if profit not in (None, ""):
        from bll.quote_core.num import D

        v = D(str(profit))
        if v is None or not 0 < v <= 1:
            return {}, {}, "profit（利润系数）要是大于 0、不大于 1 的数"
        overrides["coef:profit"] = str(v)
    return picks, overrides, ""


def quote_preview(conn, args: dict) -> str:
    """按报价页的算法算一遍这一单的报价，不存（只读）。args：order_no（订单号；没号的单给 order_id）、
    book_id（可空，不给按报价页的挑法）、brands（可空，{材料类别: 品牌}）、profit（可空，利润系数）。"""
    deny = _price_allowed()
    if deny:
        return deny
    picks, overrides, why = _brand_args(conn, args)
    if why:
        return why + "，没有算。"
    order, quote, why = _quote_for(conn, args, brands=picks, overrides=overrides)
    if quote is None:
        return why
    out = _quote_dict(conn, order, quote)
    if picks:
        out["选的品牌"] = {k: v or "缺省" for k, v in picks.items()}
    if overrides:
        out["利润系数"] = overrides["coef:profit"]
    out["存没存"] = "没有存，只是算了一遍"
    kb = _quote_knowledge(conn, order, quote)
    if kb:
        out["本厂报价知识"] = kb
    return _dump(out)


def quote_from_text(conn, args: dict) -> str:
    """照一段规格试算报价，不存、不建单（只读，2026-12-03 用户：明言AI 原先只能算库里的单，散单规格算不了）。

    args：text（规格，一行一种：配置 尺寸 片数，孔、门夹、弯钢半径照写；同报价页「规格」那一格的读法
    `bll/quote/inputs.items_from_sources`）、customer（可空：按这家客户挑价目表、看上次报价）、
    brands（可空，{材料类别: 品牌}）、profit（可空，利润系数，2026-12-04）。算法同报价页（`quote/service.compute`）。"""
    deny = _price_allowed()
    if deny:
        return deny
    text = str(args.get("text") or "").strip()
    if not text:
        return "没给规格，没有算。"
    picks, overrides, why = _brand_args(conn, args)
    if why:
        return why + "，没有算。"
    from bll.quote import inputs, service

    try:
        items, problems = inputs.items_from_sources([], text)
    except Exception as exc:  # noqa: BLE001 - 读不出说人话
        _log(f"读规格失败：{exc!r}")
        return "规格没读出来，没有算。"
    if not items:
        why = "；".join(problems[:3]) if problems else ""
        return f"规格里没读出一条玻璃{('：' + why) if why else ''}。"
    customer = str(args.get("customer") or "").strip()
    doc = service.new_from_items(items, source="text", customer=customer)
    doc.brands = {k: v for k, v in picks.items() if v}
    doc.overrides.update(overrides)
    computed = service.compute(conn, doc)
    ledger = computed.ledger
    rows = []
    for item, key in list(zip(doc.items, ledger.items))[:_MAX_ROWS]:
        node = ledger.nodes.get(key)
        unit = ledger.nodes.get(f"{key}:unit_price")
        area = ledger.nodes.get(f"{key}:area")
        row = {"配置": _s(item.config), "宽mm": _n(item.width_mm), "高mm": _n(item.height_mm), "数量": _n(item.qty)}
        for word, attr in (("孔", "holes"), ("门夹", "clamps"), ("弯钢半径mm", "bend_radius")):
            if getattr(item, attr, None):
                row[word] = _n(getattr(item, attr))
        if node is None or node.value is None:
            row["算不出"] = _s((node.missing if node is not None else "") or (unit.missing if unit is not None else ""))
        else:
            row.update({"计费面积㎡": _n(area.display() if area is not None else None),
                        "单价元每㎡": _n(unit.display() if unit is not None else None, 2),
                        "小计元": _n(node.display(), 2)})
            if unit is not None and unit.note:
                row["说明"] = unit.note
        rows.append(row)
    out: dict = {"条数": len(doc.items), "明细": rows,
                 "合计元": _n(ledger.total, 2) if ledger.total is not None else "不给出：有算不出的条目",
                 "存没存": "没有存，只是照规格算了一遍"}
    if len(doc.items) > _MAX_ROWS:
        out["没列出的"] = f"还有 {len(doc.items) - _MAX_ROWS} 条没列出来（合计照全部条算）"
    if problems:
        out["读规格时"] = problems[:5]
    if customer:
        out["客户"] = customer
    if picks:
        out["选的品牌"] = {k: v or "缺省" for k, v in picks.items()}
    if overrides:
        out["利润系数"] = overrides["coef:profit"]
    return _dump(out)


def _quote_knowledge(conn, order: dict, quote) -> str:
    """这一单用得上的报价知识页（公司知识里标了「报价」的，`bll/quote/knowledge.py`，2026-10-22），接在试算结果后面交给模型：
    说起步价、运费、付款这些口径时照着说，钱照试算出来的说。只给模型看（这是只读工具，结果不上屏）；读不出就不接。"""
    try:
        from bll.quote import knowledge

        customer = _s(order.get("customer"))
        probe = " ".join([_s(order.get("project_name"))] + [_s(ln.product_config) for ln in quote.lines])
        got = knowledge.load(conn, customer=customer, probe=probe)
        return knowledge.for_model(got, customer=customer, probe=probe)
    except Exception as exc:  # noqa: BLE001 - 知识读不出不拦试算
        _log(f"读报价知识失败：{exc!r}")
        return ""


def quote_save(conn, args: dict) -> str:
    """算出这一单的报价并存一版（写）。args：order_no（订单号；没号的单给 order_id）、book_id（可空）。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing.engine import save_quote_versioned

    held = role_deny("pricing.save", "，没有存报价。")      # 岗位硬闸（2026-11-02）
    if held:
        return held
    deny = _price_allowed()
    if deny:
        return f"{deny}没有存报价。"
    order, quote, why = _quote_for(conn, args)
    if quote is None:
        return f"{why}，没有存。"
    _qid, version = save_quote_versioned(conn, quote)
    bad = len(quote.needs_input_lines)
    label = _order_label(order)
    if bad:
        return (f"{label}已存为第 {version} 版报价：共 {len(quote.lines)} 行，"
                f"其中 {bad} 行算不出价，合计未给出。")
    return (f"{label}已存为第 {version} 版报价：共 {len(quote.lines)} 行，"
            f"合计面积 {_n(quote.total_area_m2)} ㎡，合计金额 {_n(quote.total_amount)} 元。")


def preview_quote_save(conn, args: dict) -> list[str]:
    try:
        order, quote, _why = _quote_for(conn, args)
        if quote is None:
            return []
        row = conn.execute("SELECT COALESCE(MAX(version), 0) AS v FROM quotes WHERE order_id = ?",
                           (int(order["id"]),)).fetchone()
        version = int(row[0]) + 1
        line = (f"动的是：给{_order_label(order)}存一版报价（第 {version} 版，"
                f"按「{_book_name(conn, quote)}」算，共 {len(quote.lines)} 行")
        bad = len(quote.needs_input_lines)
        if bad:
            line += f"，其中 {bad} 行算不出价"
        elif _price_ok():
            line += f"，合计金额 {_n(quote.total_amount)} 元"
        return [line + "）"]
    except Exception as exc:  # noqa: BLE001 - 预览绝不抛
        _log(f"预览存报价出错：{exc!r}")
        return []


def _kind_zh(kind) -> str:
    from bll.pricing.engine import RULE_KINDS, rule_kind_zh

    kind = str(kind or "")
    return rule_kind_zh(kind) if kind in RULE_KINDS else "认不出的计价方式"


def _rule_trigger(rule: dict) -> str:
    try:
        cond = json.loads(rule.get("condition_json") or "{}")
    except ValueError:
        return "未提供"
    if not isinstance(cond, dict):
        return "未提供"
    words = cond.get("remark_contains") or []
    if isinstance(words, list) and words:
        return "备注含：" + "、".join(str(w) for w in words)
    return "每一行都加" if not cond else "有其他条件"


def price_books(conn, args: dict) -> str:
    """价目表（只读）。args：book_id（可空）。不给列全部价目表；给了列那一张的价目行与加价规则（带 id，删除要用）。"""
    from bll.pricing.cost_model import COST_BOOK_NAME, is_cost_cell

    deny = _price_allowed()
    if deny:
        return deny
    admin = _admin_ok()
    raw = args.get("book_id")
    if raw in (None, ""):
        books = [dict(r) for r in conn.execute(
            "SELECT b.id, b.name, COALESCE(c.name, '') AS customer, b.enabled,"
            " (SELECT COUNT(*) FROM price_items i WHERE i.price_book_id = b.id) AS n_items,"
            " (SELECT COUNT(*) FROM price_rules r WHERE r.price_book_id = b.id) AS n_rules"
            " FROM price_books b LEFT JOIN customers c ON c.id = b.customer_id ORDER BY b.id")]
        if not admin:
            books = [b for b in books if b.get("name") != COST_BOOK_NAME]
        rows = [{"id": int(b["id"]), "名称": _s(b.get("name")), "客户": b.get("customer") or "通用",
                 "启用": "是" if int(b.get("enabled") or 0) else "否",
                 "价目行": int(b.get("n_items") or 0), "加价规则": int(b.get("n_rules") or 0)} for b in books]
        return _dump({"价目表": rows, "张数": len(rows)})
    try:
        book_id = int(raw)
    except (TypeError, ValueError):
        return f"book_id 要是整数（给的是「{raw}」）"
    book = conn.execute(
        "SELECT b.id, b.name, COALESCE(c.name, '') AS customer, b.enabled FROM price_books b"
        " LEFT JOIN customers c ON c.id = b.customer_id WHERE b.id = ?", (book_id,)).fetchone()
    if book is None:
        return f"没有编号为 {book_id} 的价目表"
    book = dict(book)
    if not admin and book.get("name") == COST_BOOK_NAME:
        return "成本模型那本是内部成本价，只有管理员看得到。"
    items = [dict(r) for r in conn.execute(
        "SELECT id, product_config, config_pattern, thickness_mm, area_min_m2, area_max_m2,"
        " unit_price, min_charge_m2 FROM price_items WHERE price_book_id = ? ORDER BY id", (book_id,))]
    rules = [dict(r) for r in conn.execute(
        "SELECT id, name, kind, amount, condition_json, enabled FROM price_rules"
        " WHERE price_book_id = ? ORDER BY seq, id", (book_id,))]
    if not admin:
        rules = [r for r in rules if not is_cost_cell(r)]
    item_rows = [{"id": int(i["id"]), "配置": i.get("product_config") or "未提供",
                  "配置正则": i.get("config_pattern") or "未提供", "厚度mm": _n(i.get("thickness_mm")),
                  "面积下限㎡": _n(i.get("area_min_m2")), "面积上限㎡": _n(i.get("area_max_m2")),
                  "单价元每㎡": _n(i.get("unit_price")), "最小计费㎡": _n(i.get("min_charge_m2"))}
                 for i in items[:_MAX_ROWS]]
    rule_rows = []
    for r in rules[:_MAX_ROWS]:
        row = {"id": int(r["id"]), "规则名": _s(r.get("name")), "金额": _n(r.get("amount")),
               "启用": "是" if int(r.get("enabled") or 0) else "否"}
        if is_cost_cell(r):
            row["计价方式"] = "成本模型价表格子"
        else:
            row["计价方式"] = _kind_zh(r.get("kind"))
            row["触发条件"] = _rule_trigger(r)
        rule_rows.append(row)
    out: dict = {"价目表": {"id": book_id, "名称": _s(book.get("name")), "客户": book.get("customer") or "通用",
                         "启用": "是" if int(book.get("enabled") or 0) else "否"},
                 "价目行": item_rows, "加价规则": rule_rows}
    over = [f"价目行还有 {len(items) - _MAX_ROWS} 行" if len(items) > _MAX_ROWS else "",
            f"加价规则还有 {len(rules) - _MAX_ROWS} 条" if len(rules) > _MAX_ROWS else ""]
    over = [o for o in over if o]
    if over:
        out["没列出的"] = "、".join(over) + "没列出来"
    return _dump(out)


#: 删价目行能删的两张表 → 叫什么
_PRICE_TABLES = {"price_items": "价目行", "price_rules": "加价规则"}


def price_rows_delete(conn, args: dict) -> str:
    """删价目行或加价规则（写）。args：table（price_items 价目行 / price_rules 加价规则）、ids（编号数组）。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing.engine import delete_price_rows

    # 岗位硬闸（2026-11-02）：价目行 / 加价规则在报价页「价目表」那一段，归 `pricing.prices` 那把钥匙（2026-12-04 前是 `settings.prices`）
    held = role_deny("pricing.prices", "，没有删。")
    if held:
        return held
    deny = _price_allowed()
    if deny:
        return f"{deny}没有删。"
    table = str(args.get("table") or "").strip()
    if table not in _PRICE_TABLES:
        return "table 只能是 price_items（价目行）或 price_rules（加价规则），没有删。"
    ids = _int_list(args.get("ids"))
    if ids is None:
        return "参数缺失：ids（要删的编号，整数列表），没有删。"
    return delete_price_rows(conn, table, ids)


def preview_price_rows_delete(conn, args: dict) -> list[str]:
    try:
        table = str(args.get("table") or "").strip()
        ids = _int_list(args.get("ids"))
        if table not in _PRICE_TABLES or not ids:
            return []
        show_price = _price_ok()
        found: list[str] = []
        for chunk in _chunks(ids):
            marks = ",".join("?" * len(chunk))
            if table == "price_items":
                sql = (f"SELECT id, product_config, config_pattern, unit_price FROM price_items"
                       f" WHERE id IN ({marks}) ORDER BY id")
            else:
                sql = f"SELECT id, name, kind, amount FROM price_rules WHERE id IN ({marks}) ORDER BY id"
            for r in conn.execute(sql, chunk):
                r = dict(r)
                if table == "price_items":
                    what = r.get("product_config") or r.get("config_pattern") or "未提供"
                    price = f"，单价 {_n(r.get('unit_price'))} 元/㎡" if show_price else ""
                else:
                    what = r.get("name") or "未提供"
                    price = f"，金额 {_n(r.get('amount'))}" if show_price else ""
                found.append(f"#{r['id']}「{what}」{price}")
        if not found:
            return []
        return [f"动的是：删除{_PRICE_TABLES[table]} " + "；".join(found)]
    except Exception as exc:  # noqa: BLE001 - 预览绝不抛
        _log(f"预览删价目行出错：{exc!r}")
        return []


def _chunks(ids: list[int]):
    for i in range(0, len(ids), _IN_CHUNK):
        yield ids[i:i + _IN_CHUNK]


# ================================================================ 归一词典

def _norm_status(value) -> str:
    """库里的状态码（老行可能是空串，当生效）。"""
    from bll.store.normalize_dict import CONFIRMED

    return str(value or "").strip() or CONFIRMED


def normalize_list(conn, args: dict) -> str:
    """列归一词典（只读）。args：keyword（可空，按类型 / 别写法 / 标准写法找）、status（pending / confirmed / 空=全部）、
    limit（缺省 50）。"""
    from bll.store.normalize_dict import CONFIRMED, PENDING, STATUS_ZH

    status = str(args.get("status") or "").strip().lower()
    if status not in ("", PENDING, CONFIRMED):
        return f"status 只能是 pending（待确认）、confirmed（生效）或空（全部），给的是「{args.get('status')}」"
    try:
        limit = int(args.get("limit") or 50)
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(limit, 500))
    keyword = str(args.get("keyword") or "").strip().casefold()
    rows = [dict(r) for r in conn.execute(
        "SELECT id, dict_type, variant, standard, status FROM normalize_dict ORDER BY dict_type, id")]
    hit = []
    for r in rows:
        st = _norm_status(r.get("status"))
        if status and st != status:
            continue
        if keyword and not any(keyword in str(r.get(k) or "").casefold()
                               for k in ("dict_type", "variant", "standard")):
            continue
        hit.append({"id": int(r["id"]), "类型": _s(r.get("dict_type")), "别写法": _s(r.get("variant")),
                    "标准写法": _s(r.get("standard")), "状态": STATUS_ZH.get(st, "认不出的状态")})
    out: dict = {"词条": hit[:limit], "符合条件的": len(hit), "词典一共": len(rows)}
    if len(hit) > limit:
        out["没列出的"] = f"还有 {len(hit) - limit} 条没列出来（limit 调大才列）"
    return _dump(out)


def normalize_add(conn, args: dict) -> str:
    """新增一条归一词条（写）。args：dict_type、variant、standard。没有「维护 AI 规则」时存成待确认（闸门在 normalize_dict）。"""
    from bll.store import normalize_dict

    _ok, said = normalize_dict.add(conn, args.get("dict_type"), args.get("variant"), args.get("standard"))
    return said


def _norm_rows(conn, ids: list[int]) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for chunk in _chunks(ids):
        marks = ",".join("?" * len(chunk))
        for r in conn.execute(
                f"SELECT id, dict_type, variant, standard, status FROM normalize_dict WHERE id IN ({marks})",
                chunk):
            out[int(r["id"])] = dict(r)
    return out


def normalize_delete(conn, args: dict) -> str:
    """删归一词条（写）。args：ids（编号数组）。要「维护 AI 规则」（闸门在 normalize_dict）。"""
    from bll.store import normalize_dict

    ids = _int_list(args.get("ids"))
    if ids is None:
        return "参数缺失：ids（要删的词条编号，整数列表），没有删。"
    rows = _norm_rows(conn, ids)
    there = [i for i in ids if i in rows]
    missing = [i for i in ids if i not in rows]
    if not there:
        return f"编号 {_ids_said(missing)} 不在词典里，没有删。"
    said = normalize_dict.delete(conn, there)
    if missing:
        said += f"编号 {_ids_said(missing)} 本来就不在词典里。"
    return said


def normalize_confirm(conn, args: dict) -> str:
    """确认待确认的归一词条（写）。args：ids（编号数组）。要「审核确认」（闸门在 normalize_dict）。"""
    from bll.store import normalize_dict

    ids = _int_list(args.get("ids"))
    if ids is None:
        return "参数缺失：ids（要确认的词条编号，整数列表），没有确认。"
    rows = _norm_rows(conn, ids)
    pending = [i for i in ids if i in rows and _norm_status(rows[i].get("status")) == normalize_dict.PENDING]
    already = [i for i in ids if i in rows and i not in pending]
    missing = [i for i in ids if i not in rows]
    tail = ""
    if already:
        tail += f"编号 {_ids_said(already)} 本来就生效。"
    if missing:
        tail += f"编号 {_ids_said(missing)} 不在词典里。"
    if not pending:
        return f"没有待确认的词条要确认。{tail}"
    return normalize_dict.confirm(conn, pending) + tail


def _norm_line(r: dict) -> str:
    return f"#{r['id']}「{r.get('variant') or '未提供'}」统一写成「{r.get('standard') or '未提供'}」（{r.get('dict_type') or '未提供'}）"


def preview_normalize_add(conn, args: dict) -> list[str]:
    try:
        from bll.auth import caps

        dict_type = str(args.get("dict_type") or "").strip()
        variant = str(args.get("variant") or "").strip()
        standard = str(args.get("standard") or "").strip()
        if not dict_type or not variant or not standard:
            return []
        how = "直接生效" if caps.has(caps.RULES_EDIT) else "存成待确认的提议（没有「维护 AI 规则」权限）"
        return [f"动的是：新加归一词条「{variant}」统一写成「{standard}」（{dict_type}），{how}"]
    except Exception:  # noqa: BLE001 - 预览绝不抛
        return []


def preview_normalize_delete(conn, args: dict) -> list[str]:
    try:
        ids = _int_list(args.get("ids")) or []
        rows = _norm_rows(conn, ids) if ids else {}
        hit = [_norm_line(rows[i]) for i in ids if i in rows]
        if not hit:
            return []
        return ["动的是：删除归一词条 " + "；".join(hit)]
    except Exception:  # noqa: BLE001 - 预览绝不抛
        return []


def preview_normalize_confirm(conn, args: dict) -> list[str]:
    try:
        from bll.store.normalize_dict import PENDING

        ids = _int_list(args.get("ids")) or []
        rows = _norm_rows(conn, ids) if ids else {}
        hit = [_norm_line(rows[i]) for i in ids if i in rows and _norm_status(rows[i].get("status")) == PENDING]
        if not hit:
            return []
        # 2026-10-15：后面那半句「，确认之后核对时生效」是后果说明，确认卡只留问题 + 对象，删了
        return ["动的是：确认归一词条 " + "；".join(hit)]
    except Exception:  # noqa: BLE001 - 预览绝不抛
        return []


# ---------------------------------------------------------------- 成本模型价表：看、按调价通知改（2026-12-02）

#: 原片的玻璃叫法 → 价表里写的
_GLASS_ALIAS = {"超白": "超白", "白玻": "白玻", "普白": "白玻", "白": "白玻"}


def _today():
    from bll import clock

    return clock.now().date()


def cost_cells(conn, args: dict) -> str:
    """看成本模型价表的加工费格子（有「维护价格」的人）。args：charge（哪一类，如 insulate / hole）、keyword、supplier。
    2026-12-04：原片、胶片、间隔条、结构胶的价在流动价格表里（`brand_prices`），这里不列它们与退役的老格子。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing import price_updates as pu
    from bll.quote_core.prices import in_force

    held = role_deny("pricing.prices", "。")
    if held:
        return held
    if not _admin_ok():
        return pu.NOT_ADMIN
    book = pu.cost_book_id(conn)
    if book is None:
        return pu.NO_BOOK
    from bll.pricing.cost_schema import shown_in_fees

    cells = [c for c in pu.book_cells(conn, book) if shown_in_fees(str(c.get("charge") or ""))]
    live = {c["rule_id"] for c in in_force(cells, _today()) or []}
    charge = str(args.get("charge") or "").strip()
    keyword = str(args.get("keyword") or "").strip()
    supplier = str(args.get("supplier") or "").strip()
    rows = []
    for c in cells:
        if charge and c.get("charge") != charge:
            continue
        label = pu.label_of(c)
        if keyword and keyword not in label and keyword not in str(c.get("name") or ""):
            continue
        if supplier and str(c.get("supplier") or "") != supplier:
            continue
        hist = pu.history_lines(c)
        rows.append({"rule_id": c["rule_id"], "哪一格": label, "类别": c.get("charge"), "金额": _n(c.get("amount")),
                     "单位": _s(c.get("unit")), "厂家": c.get("supplier") or "不分厂家",
                     "生效日期": pu.date_of(c) or "一直有效", "现在作数": "是" if c["rule_id"] in live else "否",
                     "最近改动": hist[0] if hist else "没改过"})
    out = {"格子": rows[:_MAX_ROWS], "共": len(rows)}
    if len(rows) > _MAX_ROWS:
        out["没列出的"] = f"还有 {len(rows) - _MAX_ROWS} 格没列出来，换个 charge / keyword 再查"
    return _dump(out)


def brand_prices(conn, args: dict) -> str:
    """看流动价格表（有「维护价格」的人，2026-12-04）：每一类（原片 / 胶片 / 间隔条 / 结构胶）有哪几家、各多少钱、
    「其他」里包含哪些、缺省用哪家。args：keyword（按类别或品牌名筛，可空）。只读。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing import brand_table as bt
    from bll.pricing import price_updates as pu

    held = role_deny("pricing.prices", "。")
    if held:
        return held
    if not _admin_ok():
        return pu.NOT_ADMIN
    keyword = str(args.get("keyword") or "").strip()
    out = []
    for blk in bt.table(conn, _today()):
        lines = []
        for b in blk.brands:
            if keyword and keyword not in blk.name and keyword not in b.brand and not any(keyword in m for m in b.members):
                continue
            row = {"rule_id": b.rule_id, "品牌": b.brand, "价": _n(b.amount) if b.amount is not None else "未提供",
                   "缺省": "是" if b.is_default else "否"}
            if b.members:
                row["其他里包含"] = list(b.members)
            if b.valid_from:
                row["生效日期"] = b.valid_from
            if b.later:
                row["以后生效"] = [f"{d} 起 {_n(v)}" for d, v in b.later]
            if b.history:
                row["最近改动"] = b.history[0]
            lines.append(row)
        if lines or (keyword and keyword in blk.name):
            out.append({"类别": blk.name, "种类": blk.kind_zh, "单位": blk.unit, "品牌": lines})
    if not out:
        return "流动价格表还没建。" if not keyword else f"流动价格表里没有含「{keyword}」的类别或品牌。"
    return _dump({"流动价格表": out})


def _changes(args: dict):
    """模型交来的 changes → (Change 列表, 认不出时的一句)。"""
    from bll.pricing.price_updates import Change

    raw = args.get("changes")
    if not isinstance(raw, list) or not raw:
        return None, "参数缺失：changes（要改的几格）"
    out = []
    for i, d in enumerate(raw, 1):
        if not isinstance(d, dict):
            return None, f"changes 第 {i} 条不是一格"

        def num(key, d=d):
            v = d.get(key)
            if v in (None, ""):
                return None
            try:
                return float(v)
            except (TypeError, ValueError):
                raise ValueError(key) from None
        try:
            rid = None if d.get("rule_id") in (None, "") else int(d.get("rule_id"))
            amount, delta, thick = num("amount"), num("delta"), num("thickness_mm")
        except ValueError as exc:
            return None, f"changes 第 {i} 条的 {exc} 不是数"
        glass = _GLASS_ALIAS.get(str(d.get("glass") or "").strip(), str(d.get("glass") or "").strip())
        out.append(Change(rule_id=rid, charge=str(d.get("charge") or "").strip(), glass=glass, thickness_mm=thick,
                          supplier=str(d.get("supplier") or "").strip(), amount=amount, delta=delta,
                          valid_from=str(d.get("valid_from") or "").strip(), text=str(d.get("text") or "").strip()))
    return out, ""


def _cost_plan(conn, args: dict):
    """(流动价格表那几行怎么改, 加工费那几格怎么改, 认不出时那一句)。2026-12-04：原片（玻璃颜色 + 厚度）与流动价格表的行号
    改到流动价格表（`brand_table.plan_notice`）；别的行号照旧改成本模型那本的加工费格子。"""
    from bll.pricing import brand_table as bt
    from bll.pricing import price_updates as pu

    changes, why = _changes(args)
    if changes is None:
        return None, None, why
    rows = bt.rows(conn)
    brand_ids = {r["rule_id"]: r for r in rows if r.get("charge") == bt.B.MAT_PRICE}
    by_text = [c for c in changes if c.rule_id is None and c.glass]
    by_brand = [c for c in changes if c.rule_id in brand_ids]
    rest = [c for c in changes if c not in by_text and c not in by_brand]
    brand_plan = bt.plan_notice(rows, by_text, today=_today()) if by_text else []
    for c in by_brand:
        row = brand_ids[c.rule_id]
        cat_row = next((r for r in bt.B.categories(rows) if str(r.get("cat")) == str(row.get("cat"))), {})
        label = f"{bt.B.category_name(cat_row)} {row.get('brand')}"
        old = row.get("amount")
        new = c.amount if c.amount is not None else (None if old is None or c.delta is None else old + c.delta)
        line = bt.NoticeLine(text=c.text, label=label, rule_id=c.rule_id, cat=str(row.get("cat")),
                             brand=str(row.get("brand") or ""), old=old, new=new, valid_from=c.valid_from)
        if new is None:
            line.why = "现在没有价，涨跌多少算不出新价"
        else:
            line.action = "dated" if c.valid_from and c.valid_from > _today().isoformat() else "update"
        brand_plan.append(line)
    fee_plan = []
    if rest:
        book = pu.cost_book_id(conn)
        if book is None:
            return None, None, pu.NO_BOOK
        fee_plan = pu.plan(pu.book_cells(conn, book), rest, today=_today())
    return brand_plan, fee_plan, ""


def cost_price_update(conn, args: dict) -> str:
    """改价（写，有「维护价格」的人）。args：changes（[{rule_id 或 glass + thickness_mm (+ supplier)，
    amount 新价 或 delta 涨跌，valid_from 从哪天起}]）、note（来由，如「河北南玻 12-10 调价通知」）。
    原片与流动价格表的行改流动价格表（2026-12-04），别的行号改加工费那几格。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing import books
    from bll.pricing import price_updates as pu

    held = role_deny("pricing.prices", "，没有改。")
    if held:
        return held
    if not _admin_ok():
        return f"{pu.NOT_ADMIN}没有改。"
    brand_plan, fee_plan, why = _cost_plan(conn, args)
    if brand_plan is None:
        return f"{why}，没有改。"
    note = str(args.get("note") or "").strip() or "调价通知"
    said = []
    if [p for p in brand_plan if p.action]:
        said.append(books.apply_notice(conn, brand_plan, note=note)[1])
    if [p for p in fee_plan if p.action]:
        said.append(pu.apply(conn, fee_plan, source=pu.SOURCE_AI, note=note)[1])
    return "\n".join((said or ["没有要改的。"]) + [p.line() for p in brand_plan + fee_plan])


def preview_cost_price_update(conn, args: dict) -> list[str]:
    try:
        brand_plan, fee_plan, why = _cost_plan(conn, args)
        if brand_plan is None:
            return [why] if why else []
        return ["动的是：" + p.line() for p in brand_plan + fee_plan]
    except Exception as exc:  # noqa: BLE001 - 预览绝不抛
        _log(f"改价预览失败：{exc!r}")
        return []
