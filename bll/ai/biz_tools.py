"""明言AI 的业务工具：待办、AI 收件箱、报价与价目表、归一词典（2026-10-14）。

由来
----
用户 2026-10-14 拍板：明言AI（对话里的模型）要能用应用里所有的功能，删除也放开到所有——每一次写 / 删都过对话里的
确认卡片（卡片由 `bll/ai/chat_service` 弹，这里只写处理函数与卡片上那几行字）。工具的登记（名字、描述、参数表）
在 `bll/ai/tools.py`，本模块只交处理函数；`tools.py` 在顶层 import 本模块，所以**本模块绝不在顶层 import tools.py**
（会成环），要用它的看价闸门 `price_allowed` 一律在函数体里延迟导入。

签名一律 `fn(conn, args: dict) -> str`（conn 是 chat_service 开好的库连接，sqlite3 或项目的 MySQL 包装）；
写操作另配一个 `brief_<名字>(conn, args, ctx) -> Brief`（2026-12-06，契约在 `bll/ai/tool_brief.py`）：确认卡与工具条上
「要做的事」那一句与逐项几行——只读、与处理函数共用同一份判法（改价用 `_cost_plan`）、看得见才点名、价过同几道闸，
查不到写「（编号 N，没查到）」。`normalize_add` 还是老的 `preview_normalize_add(conn, args) -> list[str]`（每行以
「动的是：」开头、绝不抛），等它那一段落库再迁。（原先删除类还配一行「删掉之后：找不回来…」，2026-10-15 用户
「检查所有页面上的提醒文字，全删」——确认卡只留问题 + 对象，删了。）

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


def brief_todo_add(conn, args: dict, ctx=None):
    """「记一条待办」那一句（`ToolSpec.brief`，2026-12-06）：内容与提醒时间。认不出的提醒时间照原话摆（执行时说原因）。"""
    from bll.ai.tool_brief import Brief, Row
    from bll.todos import model

    title = str(args.get("title") or "").strip() or "（没给）"
    raw = args.get("remind_at")
    raw_text = "" if raw is None else str(raw).strip()
    try:
        when = model.remind_text(raw_text)
    except ValueError:
        return Brief(said=f"记一条待办「{title}」（提醒时间「{raw_text}」认不出）。",
                     rows=(Row("内容", title), Row("提醒时间", raw_text)))
    said = f"记一条待办「{title}」，" + (f"到 {when} 提醒。" if when else "不提醒。")
    return Brief(said=said, rows=(Row("内容", title), Row("提醒时间", when or "不提醒")))


def brief_todo_update(conn, args: dict, ctx=None):
    """「改待办」那一句：改的是哪一条、内容 / 提醒时间 / 做完没有各改成什么。那一条查不到写「没查到」，不摆它的 key。"""
    from bll.ai.tool_brief import Brief, Row, changed
    from bll.todos import model

    key = str(args.get("key") or "").strip()
    item = None
    if key:
        item, _why = _todo_by_key(key)
    name = f"待办「{_todo_title(item)}」" if item is not None else "待办（没查到）"
    if (item is not None and not item.can_edit() and args.get("title") is not None
            and str(args.get("title") or "").strip() != _todo_title(item)):
        # 同 handler：记录上自动提的那几条只能勾掉、改提醒时间
        return Brief(said=f"改{name}的内容（这一条是会后自动提的，内容改不了）。",
                     rows=(Row("哪一条", _todo_title(item)),))
    bits: list[str] = []
    rows = [Row("哪一条", _todo_title(item) if item is not None else "（没查到）")]
    if args.get("title") is not None:
        title = str(args.get("title") or "").strip() or "（空）"
        bits.append(f"内容改成「{title}」")
        rows.append(Row("内容", changed(_todo_title(item) if item is not None else "", title)))
    if args.get("remind_at") is not None:
        raw = str(args.get("remind_at")).strip()
        try:
            when = model.remind_text(raw)
            bits.append(f"提醒时间改成 {when}" if when else "清掉提醒时间")
        except ValueError:
            when = raw
            bits.append(f"提醒时间改成「{raw}」（认不出）")
        old = ""
        if item is not None:
            old = model.remind_text(item.remind_at) if model.remind_dt(item) is not None else "不提醒"
        rows.append(Row("提醒时间", changed(old, when or "不提醒")))
    only_done = ""
    if args.get("done") is not None:
        done = _flag(args.get("done"))
        if done is not None:
            only_done = "标成做完了" if done else "标成没做完"
            bits.append(only_done)
            rows.append(Row("做完没有", "做完了" if done else "没做完"))
    if not bits:
        return Brief(said=f"改{name}（没给要改的内容）。", rows=tuple(rows))
    if len(bits) == 1 and only_done:
        return Brief(said=f"把{name}{only_done}。", rows=tuple(rows))
    return Brief(said=f"改{name}：" + "，".join(bits) + "。", rows=tuple(rows))


def brief_todo_delete(conn, args: dict, ctx=None):
    """「删除待办」那一句：点名删哪几条；查不到的、会后自动提的（删不了）只报条数，不摆 key。"""
    from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, listed
    from bll.todos import local_store, server_todos

    keys = _str_list(args.get("keys")) or []
    if not keys:
        return Brief(said="删除待办（没给是哪几条）。")
    titles = {t.key: _todo_title(t) for t in local_store.load()}
    if any(server_todos.is_remote_key(k) for k in keys):
        client, _why = _brain()
        if client is not None:
            try:
                items, _why = _remote_todos(client, True)
            finally:
                client.close()
            titles.update({t.key: _todo_title(t) for t in items if t.can_edit()})
    hit = [f"「{titles[k]}」" for k in keys if k in titles]
    miss = len(keys) - len(hit)
    tail = f"另有 {miss} 条没查到或删不了。" if miss else ""
    if not hit:
        return Brief(said=f"删除待办：{miss} 条都没查到或删不了。", unit="条")
    if len(hit) == 1:
        return Brief(said=f"删除待办{hit[0]}。{tail}", unit="条")
    return Brief(said=f"删除 {len(hit)} 条待办：{listed(hit)}。{tail}",
                 lines=tuple(hit) if len(hit) > SHOWN_IN_SAID else (), unit="条")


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
    from bll.pricing.engine import save_quote_versioned

    held = _quote_gate()
    if held:
        return held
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


def _quote_gate() -> str:
    """存报价那两道闸（岗位、看价）：空串 = 都过；否则那一句（同 `quote_save` 开头说的）。
    `quote_save`、它弹卡前的检查、它那一句人话共用。"""
    from bll.ai.role_gate import deny as role_deny

    held = role_deny("pricing.save", "，没有存报价。")      # 岗位硬闸（2026-11-02）
    if held:
        return held
    deny = _price_allowed()
    return f"{deny}没有存报价。" if deny else ""


def precheck_quote_save(conn, args: dict) -> str:
    """弹确认卡之前（2026-12-06）：岗位用不了「存报价」、或没有看价权限，就不弹那张确认了也一定被拒的卡（回原因）。"""
    return _quote_gate()


def brief_quote_save(conn, args: dict, ctx=None):
    """「存一版报价」那一句（`ToolSpec.brief`，2026-12-06）：哪一单、第几版、按哪张价目表、几行、合计。
    与 `quote_save` 同一个 `_quote_for`；过不了岗位 / 看价那两道闸的只说存哪一单，不算、不带金额。"""
    from bll.ai.tool_brief import Brief, Row, order_arg

    order, label = order_arg(conn, args)       # 找单同 handler（`tools.find_order_arg`）；查不到、看不见的不点名
    if order is None:
        return Brief(said=f"给{label}存一版报价。" if label else "存一版报价（没给是哪一单）。")
    rows = [Row("哪一单", label)]
    if _quote_gate():
        return Brief(said=f"给{label}存一版报价。", rows=tuple(rows))
    _order, quote, why = _quote_for(conn, args)
    if quote is None:
        return Brief(said=f"给{label}存一版报价：{why.replace('book_id', '价目表编号')}。", rows=tuple(rows))
    row = conn.execute("SELECT COALESCE(MAX(version), 0) AS v FROM quotes WHERE order_id = ?",
                       (int(order["id"]),)).fetchone()
    version = int(row[0]) + 1
    book = _book_name(conn, quote)
    said = f"给{label}存一版报价：第 {version} 版，按「{book}」算，共 {len(quote.lines)} 行"
    rows += [Row("第几版", f"第 {version} 版"), Row("价目表", book), Row("几行", f"{len(quote.lines)} 行")]
    bad = len(quote.needs_input_lines)
    if bad:
        said += f"，其中 {bad} 行算不出价"
        rows.append(Row("算不出价的", f"{bad} 行"))
    else:
        said += f"，合计金额 {_n(quote.total_amount)} 元"
        rows.append(Row("合计金额", f"{_n(quote.total_amount)} 元"))
    return Brief(said=said + "。", rows=tuple(rows))


def price_books(conn, args: dict) -> str:
    """约定价的价目表（只读）。args：book_id（可空）。不给：列全部价目表——给谁用、现在在不在用、单价与另加的费用各几条；
    给了：列那一张的单价与另加的费用，每条带 id 与「读作」那一句（同约定价页，`bll/pricing/agreed.py`）。

    2026-12-06：先过岗位那道闸；成本模型那本不在这里列（它的 `price_rules` 里住着流动价格表的行、加工费格子、
    「成本模型系数」，各有各的看法与改法：`brand_prices` / `cost_cells` / `cost_params`），原先连内部编号一起列了出来。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing import agreed
    from bll.pricing.cost_model import COST_BOOK_NAME

    held = role_deny("pricing.prices", "。")
    if held:
        return held
    deny = _price_allowed()
    if deny:
        return deny
    snap = agreed.snapshot(conn)
    names = {int(b["id"]): str(b.get("name") or "") for b in snap.books}
    raw = args.get("book_id")
    if raw in (None, ""):
        rows = [{"id": int(b["id"]), "名称": _s(b.get("name")), "给谁用": agreed.book_who(b),
                 "现在": agreed.state_text(b, names), "单价": len(snap.items.get(int(b["id"]), [])),
                 "另加的费用": len(snap.rules.get(int(b["id"]), []))}
                for b in sorted(snap.books, key=lambda b: int(b["id"]))]
        cost = conn.execute("SELECT id FROM price_books WHERE name = ?", (COST_BOOK_NAME,)).fetchone()
        if cost is not None and _admin_ok():
            # 成本模型那本只给有「维护价格」的人看到有这么一本、去哪儿看；里面的行不在这里列
            rows.append({"id": int(cost[0]), "名称": COST_BOOK_NAME,
                         "这一本": "内部成本价，不在这里列（流动价格 brand_prices、加工费 cost_cells、本厂参数 cost_params）"})
        return _dump({"价目表": rows, "张数": len(rows)})
    try:
        book_id = int(raw)
    except (TypeError, ValueError):
        return f"book_id 要是整数（给的是「{raw}」）"
    book = next((b for b in snap.books if int(b["id"]) == book_id), None)
    if book is None:
        row = conn.execute("SELECT name FROM price_books WHERE id = ?", (book_id,)).fetchone()
        if row is None or str(row[0] or "") != COST_BOOK_NAME:
            return f"没有编号为 {book_id} 的价目表"
        if not _admin_ok():
            return "成本模型那本是内部成本价，没有「维护价格」权限看不到。"
        return _dump({"价目表": {"id": book_id, "名称": COST_BOOK_NAME},
                      "这一本不在这里列": "原片、胶片、间隔条、结构胶各家的价在流动价格表（brand_prices），"
                                    "加工费在 cost_cells，本厂参数在 cost_params"})
    items, rules = snap.items.get(book_id, []), snap.rules.get(book_id, [])
    item_rows = [{"id": int(i["id"]), "读作": agreed.item_sentence(i), "配置": i.get("product_config") or "未提供",
                  "配置正则": i.get("config_pattern") or "未提供", "厚度mm": _n(i.get("thickness_mm")),
                  "面积下限㎡": _n(i.get("area_min_m2")), "面积上限㎡": _n(i.get("area_max_m2")),
                  "单价元每㎡": _n(i.get("unit_price")), "最小计费㎡": _n(i.get("min_charge_m2"))}
                 for i in items[:_MAX_ROWS]]
    rule_rows = [{"id": int(r["id"]), "名字": _s(r.get("name")), "读作": agreed.rule_sentence(r),
                  "金额": _n(r.get("amount")), "启用": "是" if int(r.get("enabled") or 0) else "否"}
                 for r in rules[:_MAX_ROWS]]
    out: dict = {"价目表": {"id": book_id, "名称": _s(book.get("name")), "给谁用": agreed.book_who(book),
                         "现在": agreed.state_text(book, names)},
                 "单价": item_rows, "另加的费用": rule_rows}
    over = [f"单价还有 {len(items) - _MAX_ROWS} 条" if len(items) > _MAX_ROWS else "",
            f"另加的费用还有 {len(rules) - _MAX_ROWS} 条" if len(rules) > _MAX_ROWS else ""]
    over = [o for o in over if o]
    if over:
        out["没列出的"] = "、".join(over) + "没列出来"
    return _dump(out)


# ---------------------------------------------------------------- 联动调价台账（2026-12-10；2026-12-12 挪进各厂自己的公司库）
#
# 台账的读写、校验与公式全在 `bll/pricing/price_adjust.py`（load_ledger / add_version / price_for），草案的算法与版式在
# `bll/pricing/wl_draft.py`；这里只管闸门（岗位、看价、维护价格）、把模型交的参数摆成台账里一版的写法、把结果说成一句。
# 三个工具只给库里有台账的厂摆（`ToolSpec.needs_data`，`bll/ai/company_data.py`）。2026-12-12 删了原先每一句结果后面
# 那句「价格数字需人工在某网站核对确认后生效」（2026-10-15「不留提醒」），以及写死在描述与结果里的那一家合同、条款号、
# 价格网站的哪一种出厂价——随包发给每一家厂的字只说「联动调价台账」「原片价 B」。

#: 岗位钥匙：联动调价在报价页「价目表」那一段的权限里（同 price_search / brand_table_edit）
_ADJUST_FEATURE = "pricing.prices"


def _ledger_of(conn, args: dict):
    """按参数取一份台账：(台账, 读不成的原因)。`ledger` = 台账编号，不给 = 公司库里唯一的那一份
    （一份都没有、有好几份、读不出，原因照 `price_adjust.load_ledger` 说）。"""
    from bll.pricing.price_adjust import load_ledger

    raw = args.get("ledger") if isinstance(args, dict) else None
    return load_ledger(conn, raw.strip() if isinstance(raw, str) else "")


def _ledger_name(ledger, args: dict) -> str:
    """说到这份台账时的叫法：合同名，没写合同名用编号，都没有回空串。"""
    if ledger is not None and ledger.contract:
        return ledger.contract
    raw = args.get("ledger") if isinstance(args, dict) else None
    return raw.strip() if isinstance(raw, str) else ""


def _positive(value):
    """模型交来的一个价：大于 0 的数交回 Decimal，别的（没给、不是数、不大于 0）交回 None。"""
    from bll.quote_core.num import D

    got = D(value)
    return got if got is not None and got > 0 else None


def price_lookup(conn, args: dict) -> str:
    """查联动调价台账里的适用单价（只读）。args：order_date（下单日期 YYYY-MM-DD）、spec（规格，照台账写法）、
    ledger（台账编号，公司库里只有一份时不给）。取版与公式全在 `price_adjust.price_for`，数字由程序算、不联网。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing.price_adjust import price_for

    args = args if isinstance(args, dict) else {}
    held = role_deny(_ADJUST_FEATURE, "。")
    if held:
        return held
    deny = _price_allowed()
    if deny:
        return deny
    order_date = str(args.get("order_date") or "").strip()
    if not order_date:
        return "参数缺失：order_date（下单日期 YYYY-MM-DD）"
    ledger, why = _ledger_of(conn, args)
    if ledger is None:
        return why
    spec = str(args.get("spec") or "").strip()
    ans = price_for(ledger, order_date, spec)
    if ans.price is None:
        return ans.basis
    return _dump({"台账": _ledger_name(ledger, args) or "未提供", "规格": spec, "下单日期": order_date,
                  "适用单价（元/㎡）": _n(ans.price, 2), "版次": ans.version, "依据": ans.basis})


def _offer_draft(ctx, path, note: str) -> bool:
    """出好的草案挂到这一轮的产出清单上（对话服务发 file_ready，界面摆一张点得开的卡片），**不登记进库**（2026-12-12 复核）：
    草案上是原合同的每一个单价、价差、新价，还有双方代表的名字与电话——登记成一行没挂单的文件，全公司谁都列得出、读得到
    （资源页「所有文件」、Ctrl+K、明言AI 找文件读文件、网页版按编号下载都不看价），看价那道闸就白设了。
    电脑版卡片照本机路径打开；网页版按这一份发一个只给这个人的一次性下载令牌（同依据表，`web/server/chat._file`）。
    交回放没放进对话。"""
    from pathlib import Path

    outputs = getattr(ctx, "outputs", None)
    if outputs is None:
        return False
    outputs.append({"file_id": None, "name": Path(path).name, "path": str(path), "note": note})
    return True


def wl_price_draft(conn, args: dict, ctx=None) -> str:
    """按一个新的原片价 B 出《价格确认书（草案）》xlsx（只产一份文件，不改库里的台账；不弹确认卡）。

    args：order_date（下单日期）、b_per_crate（原片价 B，元/重箱）、ledger（台账编号，可空）。算法与版式在
    `bll/pricing/wl_draft.py`；文件落 `<data_root>/exports/`，**不登记进库**、只交进对话（`_offer_draft`：草案上的价与电话
    不许成了全公司都读得到的一份文件）。结果句不写本机路径（文件就在对话里那张卡片上）。"""
    from bll import errtext
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing.wl_draft import draft_xlsx_to_exports, new_price_rows, pct_said

    args = args if isinstance(args, dict) else {}
    held = role_deny(_ADJUST_FEATURE, "，没有出草案。")
    if held:
        return held
    deny = _price_allowed()
    if deny:
        return f"{deny}没有出草案。"
    order_date = str(args.get("order_date") or "").strip()
    if not order_date:
        return "参数缺失：order_date（下单日期 YYYY-MM-DD）"
    b = _positive(args.get("b_per_crate"))
    if b is None:
        return f"原片价 B（b_per_crate，元/重箱）要是大于 0 的数，收到的是「{args.get('b_per_crate')}」。"
    ledger, why = _ledger_of(conn, args)
    if ledger is None:
        return why
    try:
        triggered, pct, b_per_ton, rows = new_price_rows(ledger, b, order_date)
        path = draft_xlsx_to_exports(ledger, order_date, b, triggered=triggered, pct=pct,
                                     b_per_ton=b_per_ton, rows=rows)
    except ValueError as exc:
        return f"算不出：{exc}"
    except OSError as exc:
        return f"价格确认书草案存不下：{errtext.said(exc)}"
    head = "超过阈值，按公式调价" if triggered else "没超过阈值，单价调回原合同价"
    said = (f"原片价 B {_n(b, 2)} 元/重箱（{_n(b_per_ton, 2)} 元/吨），涨跌 {pct_said(pct)}，{head}；"
            f"{len(rows)} 个原合同规格的新单价算好了。")
    offered = _offer_draft(ctx, path, said)
    return said + "《价格确认书（草案）》" + ("已经放进对话里了。" if offered else "已经出好了。")


def brief_wl_price_draft(conn, args: dict, ctx=None):
    """「出价格确认书草案」那一句（工具条上摆的，`ToolSpec.brief`）：照哪份台账、按多少的原片价 B、下单日期。
    价过 handler 开头那两道闸（岗位、看价），过不了不带数。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.ai.tool_brief import Brief, Row

    args = args if isinstance(args, dict) else {}
    if role_deny(_ADJUST_FEATURE) or _price_allowed():
        return Brief(said="出价格确认书草案。", unit="份")
    ledger = _ledger_of(conn, args)[0] if conn is not None else None
    name = _ledger_name(ledger, args)
    which = f"联动调价台账「{name}」" if name else "联动调价台账"
    b = _positive(args.get("b_per_crate"))
    b_said = f"{_n(b, 2)} 元/重箱" if b is not None else ""
    date = str(args.get("order_date") or "").strip() if isinstance(args.get("order_date"), str) else ""
    said = (f"照{which}按原片价 B {b_said or '（没给）'}出价格确认书草案"
            f"（下单日期 {date or '没给'}）。")
    return Brief(said, rows=(Row("台账", name), Row("下单日期", date), Row("原片价 B", b_said)), unit="份")


def _adjust_gate(tail: str) -> str:
    """给台账加一版之前那三道闸（handler、弹卡之前、那一句同一份）：岗位、看价、维护价格。空串 = 放行。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing import books

    held = role_deny(_ADJUST_FEATURE, tail)
    if held:
        return held
    deny = _price_allowed()
    if deny:
        return deny.rstrip("。") + tail
    if not _admin_ok():
        return books.NO_PRICE_EDIT
    return ""


def _version_of(args: dict) -> tuple:
    """工具参数 → 台账里一版的写法（`price_adjust.add_version` 收的那个 dict）：(这一版, 拼不成时那一句)。

    items / examples 由「一串对象」换成按规格的表（台账就是这么存的）；规格没写、写了两遍的当场说，不悄悄丢、不悄悄盖。
    数一个不换算、不补：照模型交的原值放进去，校验（编号、日期、B 两栏、核对价照公式重算）全由 `parse_adjust_config` 做。"""
    version: dict = {}
    for key in ("no", "confirm_date", "effective_date", "b_per_crate", "b_per_ton", "note"):
        value = args.get(key)
        if value is not None and not (isinstance(value, str) and not value.strip()):
            version[key] = value.strip() if isinstance(value, str) else value
    formula = args.get("formula")
    if isinstance(formula, dict) and any(v is not None for v in formula.values()):
        version["formula"] = {k: v for k, v in formula.items() if v is not None}
    elif formula not in (None, "", {}) and not isinstance(formula, dict):
        return version, "公式参数（formula）要是一组「名字: 数」"
    elif _flag(args.get("by_formula")):
        version["formula"] = True
    for key, zh, fields in (("items", "单独定价", ("price", "thickness_mm", "note")),
                            ("examples", "核对价", ("price",))):
        raw = args.get(key)
        if raw in (None, "", []):
            continue
        if not isinstance(raw, list):
            return version, f"{zh}（{key}）要是一串，每条一个规格"
        table: dict = {}
        for i, one in enumerate(raw, 1):
            spec = str(one.get("spec") or "").strip() if isinstance(one, dict) else ""
            if not spec:
                return version, f"{zh}里第 {i} 条没写规格"
            if spec in table:
                return version, f"{zh}里规格「{spec}」写了两遍"
            if key == "examples":
                table[spec] = one.get("price")
            else:
                table[spec] = {k: one.get(k) for k in fields if one.get(k) not in (None, "")}
        version[key] = table
    return version, ""


def _ledger_key(args: dict) -> str:
    """参数里的台账编号（不给 = 公司库里唯一的那一份）。"""
    raw = args.get("ledger") if isinstance(args, dict) else None
    return raw.strip() if isinstance(raw, str) else ""


def _not_added(exc) -> str:
    """加一版没加成那一句：`price_adjust` 说的原因，接上「没有加」（它自己说了的不重复）。"""
    said = str(exc).strip()
    return said if "没有加" in said else said.rstrip("。") + "，没有加。"


def price_adjust_add_version(conn, args: dict) -> str:
    """给联动调价台账加一版（写操作，弹确认卡；要「维护价格」）。args 同台账里的一版（见 `_version_of`）外加
    ledger（台账编号，可空）。校验与写都在 `price_adjust.add_version`（校验是 `plan_version`，读了再写、带条件，
    中间被别处改过就不写），结果那一句也是它说的；说不通的原因接上「没有加」。"""
    args = args if isinstance(args, dict) else {}
    why = _adjust_gate("，没有加。")
    if why:
        return why
    version, bad = _version_of(args)
    if bad:
        return f"{bad}，没有加。"
    from bll.pricing.price_adjust import add_version

    try:
        return add_version(conn, _ledger_key(args), version)
    except ValueError as exc:
        return _not_added(exc)


def precheck_price_adjust_add_version(conn, args: dict) -> str:
    """弹卡之前把这一版整个校一遍（2026-12-12 复核：原先只拦闸门、拼不成一版的参数、取不到的台账，核对价对不上、
    生效日期比最新一版早、按公式调却没给 B 这几种照样弹卡，人点了确认才回「没有加」）：过不了闸、参数拼不成一版、
    `price_adjust.plan_version` 说不通（不写库），就不弹卡，原因与 handler 那一句一样。「中间被别处改过」只在写的那一下判。"""
    args = args if isinstance(args, dict) else {}
    why = _adjust_gate("，没有加。")
    if why:
        return why
    version, bad = _version_of(args)
    if bad:
        return f"{bad}，没有加。"
    from bll.pricing.price_adjust import plan_version

    try:
        plan_version(conn, _ledger_key(args), version)
    except ValueError as exc:
        return _not_added(exc)
    return ""


def _param_said(value, unit: str) -> str:
    """公式参数的一个值：数 + 单位（百分号紧跟着，别的单位隔一个空格）。"""
    text = _n(value, 4)
    if unit == "%":
        return f"{text}%"
    return f"{text} {unit}" if unit else text


def brief_price_adjust_add_version(conn, args: dict, ctx=None):
    """「加一版联动调价」那一句（确认卡第一行）：给哪份台账加第几版、哪天起生效、原片价 B、按公式调几个原合同规格、
    公式参数改了几项、单独定价几个规格、带几个核对价；逐项行里公式参数改了的每一格一行「原来的 改成 这一版的」
    （2026-12-12 复核：原先只在「展开原始参数」里看得到，而改了基准 A 就改了这一天起每个原合同规格的价）；
    逐件那几行是单独定价与核对价各一条。版号、公式参数照 `price_adjust.plan_version` 算（handler 写的就是它，同源）；
    这一版说不通（那时不弹卡）退回照参数算版号、不摆公式参数。价过 handler 同三道闸（岗位、看价、维护价格），过不了不带数。"""
    from bll.ai.tool_brief import Brief, Row
    from bll.pricing import price_adjust
    from bll.quote_core.num import D

    args = args if isinstance(args, dict) else {}
    if _adjust_gate(""):
        return Brief(said="给联动调价台账加一版。", unit="条")
    version, bad = _version_of(args)
    ledger = _ledger_of(conn, args)[0] if conn is not None else None
    plan = None
    if conn is not None and not bad:
        try:
            plan = price_adjust.plan_version(conn, _ledger_key(args), version)
        except ValueError:
            plan = None
    name = _ledger_name(ledger, args)
    no = D(version.get("no")) if not isinstance(version.get("no"), bool) else None
    if plan is not None:
        no = D(plan.added.no)
    elif (no is None or no != no.to_integral_value()) and ledger is not None and ledger.versions:
        no = D(max(v.no for v in ledger.versions) + 1)
    no_said = f"第 {int(no)} 版" if no is not None and no == no.to_integral_value() else ""
    changes = price_adjust.formula_changes(plan.before, plan.added) if plan is not None else []
    which = f"联动调价台账「{name}」" if name else "联动调价台账"
    eff = str(version.get("effective_date") or "").strip()
    confirm = str(version.get("confirm_date") or "").strip()
    crate, ton = _positive(version.get("b_per_crate")), _positive(version.get("b_per_ton"))
    if crate is None and ton is not None:
        crate = ton / 20
    if ton is None and crate is not None:
        ton = crate * 20
    b_said = f"{_n(crate, 2)} 元/重箱（{_n(ton, 2)} 元/吨）" if crate is not None else ""
    parts, how = [], []
    if version.get("formula"):
        count = len(ledger.base_specs) if ledger is not None else 0
        parts.append(f"原片价 B {b_said or '（没给）'}，按公式调" + (f" {count} 个原合同规格" if count else "价"))
        how.append("按公式调价")
    if changes:
        parts.append(f"公式参数改了 {len(changes)} 项")
    items = version.get("items") or {}
    if items:
        parts.append(f"单独定价 {len(items)} 个规格")
        how.append("单独定价")
    examples = version.get("examples") or {}
    if examples:
        parts.append(f"带 {len(examples)} 个核对价")
    said = (f"给{which}加{no_said or '一版'}，" + (f"{eff} 起生效" if eff else "生效日期没给")
            + ("：" + "；".join(parts) if parts else "") + "。")
    lines = [f"「{spec}」单独定价 {_n(D(e.get('price')), 2)} 元/㎡" for spec, e in items.items()]
    lines += [f"「{spec}」核对价 {_n(D(price), 2)} 元/㎡" for spec, price in examples.items()]
    rows = (Row("台账", name), Row("第几版", no_said), Row("确认日期", confirm), Row("生效日期", eff),
            Row("原片价 B", b_said if version.get("formula") else ""), Row("怎么调", "、".join(how)),
            *(Row(label, f"{_param_said(old, unit)} 改成 {_param_said(new, unit)}")
              for label, old, new, unit in changes),
            Row("备注", str(version.get("note") or "").strip()))
    return Brief(said, rows=rows, lines=tuple(lines), unit="条")


# ---------------------------------------------------------------- 订单包（2026-12-10；2026-12-12 规则挪进各厂自己的公司库）
#
# 补单 / 送检 / 常规怎么分、结算要附哪几样，是那一家总包、那一个项目自己的约定：读法与判据全在 `bll/parsers/wl_settle.py`
# （load_rules / classify_takeoff / settlement_checklist），规则由种子脚本写进公司库（`form_drafts` 一行）。这里不写任何
# 一个项目的编号；没配规则的厂这三个工具根本不摆（`needs_data`），硬调到了也只说没配。

#: 没配订单包规则时那一句
_NO_RULES = "这家厂的公司库里没有订单包规则，"


def wl_classify_package(conn, args: dict) -> str:
    """给订单包里的一张玻璃提料单分类（只读）：补单 / 送检 / 常规，照公司库里的订单包规则判。
    args：takeoff_no（提料单编号）、application（应用部位），可选 dispatch（发运地）/ remarks（备注）。"""
    from bll.parsers.wl_settle import classify_takeoff, load_rules

    args = args if isinstance(args, dict) else {}
    takeoff_no = str(args.get("takeoff_no") or "").strip()
    application = str(args.get("application") or "").strip()
    if not takeoff_no and not application:
        return "参数缺失：takeoff_no（提料单编号）与 application（应用部位）"
    rules = load_rules(conn)
    if rules is None:
        return _NO_RULES + "分不了类。"
    kind = classify_takeoff(rules, takeoff_no, application, args.get("dispatch"), args.get("remarks"))
    return _dump({"提料单编号": takeoff_no or "未提供", "应用部位": application or "未提供", "分类": kind,
                  "说明": "照公司库里的订单包规则判：编号在补单编号里、或应用部位写着补单记号的是补单；"
                          "编号在送检编号里、或写着送检记号的是送检；其余常规"})


def _glass_key(text) -> str:
    """玻璃编号比较用：全角换半角、去首尾空白、大写（单子上与用户说的写法不一样时也对得上）。"""
    import unicodedata

    return unicodedata.normalize("NFKC", str(text or "")).strip().upper()


def wl_supplement_lookup(conn, args: dict) -> str:
    """补单按玻璃编号反查原单（只读）：在一单的玻璃提料单快照里找这几块玻璃。

    args：order_no（订单号；还没有订单号的单给 order_id）、glass_nos（玻璃编号列表）。这个账号看不见的那一单当找不到
    （`tools.find_order_arg`，与别的按单查的工具同一道）。快照 = 导入时程序读的 `files.parsed_json`（`importer._wl_snapshot`）；
    原单可能不在这一单、或还没解析入库——找不到照实说，不瞎连（铁律 3）。"""
    from bll.ai.tools import name_of
    from bll.store.customer_overview import order_file_rows

    args = args if isinstance(args, dict) else {}
    glass = _str_list(args.get("glass_nos"))
    if not glass:
        return "参数缺失：glass_nos（玻璃编号列表）"
    order, why = _find_order(conn, args)
    if order is None:
        return why
    wanted = {_glass_key(g) for g in glass}
    rows = order_file_rows(conn, int(order["id"]), include_outputs=True,
                           columns="id, order_id, src_path, archive_path, doc_kind, parsed_json, oss_key")
    hits: list[str] = []
    for f in rows:
        if str(f.get("doc_kind") or "") != "glass_takeoff":
            continue
        try:
            snap = json.loads(f.get("parsed_json") or "{}")
        except (TypeError, ValueError):
            continue
        for ln in (snap.get("lines") or []) if isinstance(snap, dict) else []:
            no = str(ln.get("glass_no") or "").strip() if isinstance(ln, dict) else ""
            if no and _glass_key(no) in wanted:
                hits.append(f"《{name_of(f)}》#{ln.get('seq')} {no}：{ln.get('product_config') or '（没写配置）'} "
                            f"{ln.get('qty_total') or 0} 块")
    where = _order_label(order)
    if not hits:
        return f"这几块玻璃在{where}的提料单快照里没找到：原单可能不在这一单、或还没解析入库。"
    return (f"{where}的提料单里找到的行：\n" + "\n".join(hits[:80])
            + ("" if len(hits) <= 80 else "\n（还有，没列全）"))


def wl_settlement_check(conn, args: dict) -> str:
    """办结算要附的资料缺哪几样（只读）：照公司库里订单包规则写的那几样，按一单的文件名查在不在。

    args：order_no（还没有订单号的单给 order_id），看不见的那一单当找不到。判据与那一句说明在
    `wl_settle.settlement_checklist`（只按文件名查，看不出原件还是复印件）。"""
    from bll.ai.tools import name_of
    from bll.parsers.wl_settle import load_rules, settlement_checklist
    from bll.store.customer_overview import order_file_rows

    args = args if isinstance(args, dict) else {}
    order, why = _find_order(conn, args)
    if order is None:
        return why
    rules = load_rules(conn)
    if rules is None:
        return _NO_RULES + "没有查。"
    rows = order_file_rows(conn, int(order["id"]), include_outputs=True,
                           columns="id, order_id, src_path, archive_path, doc_kind, parsed_json, oss_key")
    got = settlement_checklist(rules, [str(name_of(f) or "") for f in rows])
    if not got["configured"]:
        return "这家厂的订单包规则里没配结算要附的资料，没有查。"
    return _dump({"订单": _order_label(order), "缺": got["missing"] or "都在",
                  "找到的": {name: files for name, files in got["matched"].items() if files},
                  "要原件还是复印件": {name: need for name, need in got["need"].items() if need},
                  "说明": got["note"]})


#: 删价目行能删的两张表 → 叫什么
_PRICE_TABLES = {"price_items": "单价", "price_rules": "另加的费用"}


def _price_delete_gate(args: dict):
    """删约定价的条目 / 加工费的格子之前那几道闸（handler 与弹卡之前同一份）：(哪张表, 编号, 过不了时那一句)。"""
    from bll.ai.role_gate import deny as role_deny

    # 岗位硬闸（2026-11-02）：这两张表在报价页「价目表」那一段，归 `pricing.prices` 那把钥匙（2026-12-04 前是 `settings.prices`）
    held = role_deny("pricing.prices", "，没有删。")
    if held:
        return "", [], held
    deny = _price_allowed()
    if deny:
        return "", [], f"{deny}没有删。"
    table = str(args.get("table") or "").strip()
    if table not in _PRICE_TABLES:
        return "", [], ("table 只能是 price_items（约定价的单价）或 price_rules（约定价里另加的费用、加工费的格子），"
                        "没有删。")
    ids = _int_list(args.get("ids"))
    if ids is None:
        return "", [], "参数缺失：ids（要删的编号，整数列表），没有删。"
    return table, ids, ""


def price_rows_delete(conn, args: dict) -> str:
    """删约定价的条目或加工费的格子（写，要「维护价格」）。args：table（price_items 约定价的单价 / price_rules
    约定价里另加的费用、加工费的格子）、ids（编号数组）。流动价格表的类别与品牌、「成本模型系数」那一行、留给还没升级的
    电脑的老格子不经这里删（`engine.delete_price_rows` 一处拒；流动价格表的用 `brand_table_edit`）。"""
    from bll.pricing.engine import delete_price_rows

    table, ids, why = _price_delete_gate(args)
    if why:
        return why
    return delete_price_rows(conn, table, ids)


def _price_rows(conn, table: str, ids: list) -> dict:
    """这几个编号在库里的行：{编号: 行}。`table` 已经按 `_PRICE_TABLES` 核过。"""
    rows: dict = {}
    for chunk in _chunks(ids):
        marks = ",".join("?" * len(chunk))
        if table == "price_items":
            sql = f"SELECT id, product_config, config_pattern, unit_price FROM price_items WHERE id IN ({marks})"
        else:
            sql = f"SELECT id, name, kind, amount, condition_json FROM price_rules WHERE id IN ({marks})"
        for r in conn.execute(sql, chunk):
            rows[int(r["id"])] = dict(r)
    return rows


def precheck_price_rows_delete(conn, args: dict) -> str:
    """弹卡之前（2026-12-06）：过不了闸、没有「维护价格」、或给的编号全是这条路不删的行 / 已经不在的行，就不弹卡——
    确认了也一条都删不掉的卡不让人点。"""
    table, ids, why = _price_delete_gate(args)
    if why:
        return why
    if not _admin_ok():
        return f"没有「维护价格」权限，{_PRICE_TABLES[table]}一条都没有删。"
    rows = _price_rows(conn, table, ids)
    kept = _kept_here(table, rows)
    if any(i in rows and i not in kept for i in ids):
        return ""
    parts = []
    if kept:
        parts.append(f"{len(kept)} 条不在这里删（流动价格表的类别与品牌、「成本模型系数」那一行、留给还没升级的电脑的老格子）")
    missing = [i for i in ids if i not in rows]
    if missing:
        parts.append(f"编号 {_ids_said(missing)} 已经不在了")
    return "；".join(parts) + "，一条都没有删。"


#: 「删除约定价条目」那一句里，两张表的价各叫什么（2026-12-06：报价页「约定价」那一页的叫法）
_PRICE_ROW_SAID = {"price_items": "单价", "price_rules": "另加的费用"}


def _price_row_said(table: str, r: dict) -> str:
    """约定价里的一条在句子里的写法：「6厚钢化」（编号 1），单价 128 元/㎡。价空着就只有名字与编号；单位取不到不编。"""
    called = _PRICE_ROW_SAID[table]
    if table == "price_items":
        what = r.get("product_config") or r.get("config_pattern") or "未提供"
        amount, unit = r.get("unit_price"), "元/㎡"
    else:
        from bll.pricing.books import UNIT_ZH
        from bll.pricing.cost_model import is_cost_cell
        from bll.quote_core.build import RULE_UNIT

        kind = str(r.get("kind") or "")
        what = r.get("name") or "未提供"
        amount, unit = r.get("amount"), RULE_UNIT.get(kind) or UNIT_ZH.get(kind, "")
        if is_cost_cell(r):
            called = "加工费"       # 成本模型价表的格子住在同一张表里，不叫「另加的费用」（同 `engine.delete_price_rows`）
    said = f"「{what}」（编号 {r['id']}）"
    if amount is None:
        return said
    price = f"{_n(amount)}%" if unit == "%" else f"{_n(amount)} {unit}".strip()
    return f"{said}，{called} {price}"


def _kept_here(table: str, rows: dict) -> set:
    """这几条里「删价目行」那条路不删的（流动价格表的行、「成本模型系数」那一行、留给老电脑的格子）：
    判据是执行时的那一份（`bll.pricing.engine._not_deletable_here`）；那一份没有就一条都不算。"""
    if table != "price_rules":
        return set()
    from bll.pricing import engine

    judge = getattr(engine, "_not_deletable_here", None)
    if judge is None:
        return set()
    return {rid for rid, r in rows.items() if judge(r)}


def brief_price_rows_delete(conn, args: dict, ctx=None):
    """「删除约定价条目」那一句（`ToolSpec.brief`，2026-12-06）：点名删哪几条、各是什么价。

    名字与价过 handler 那几道闸（岗位、看价、维护价格），过不了只说删几条。库里没有的写「（编号 N，没查到）」；
    这条路不删的那几种行（见 `_kept_here`）只报条数。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, Row, listed

    title = "删除约定价条目"
    table = str(args.get("table") or "").strip()
    ids = _int_list(args.get("ids")) or []
    if table not in _PRICE_TABLES:
        return Brief(said="删除约定价条目（没说清是单价还是另加的费用）。", title=title, unit="条")
    kind = Row("哪一类", _PRICE_ROW_SAID[table])
    if not ids:
        return Brief(said="删除约定价条目（没给是哪几条）。", rows=(kind,), title=title, unit="条")
    if role_deny("pricing.prices") or not _price_ok() or not _admin_ok():
        return Brief(said=f"删除约定价条目 {len(ids)} 条。", rows=(kind,), title=title, unit="条")
    rows = _price_rows(conn, table, ids)
    kept = _kept_here(table, rows)
    names = [_price_row_said(table, rows[i]) if i in rows else f"（编号 {i}，没查到）" for i in ids if i not in kept]
    tail = f"另有 {len(kept)} 条不在这里删。" if kept else ""
    if not names:
        return Brief(said=f"删除约定价条目：{len(kept)} 条都不在这里删。", rows=(kind,), title=title, unit="条")
    return Brief(said=f"删除约定价条目 {len(names)} 条：{listed(names, sep='；')}。{tail}", rows=(kind,),
                 lines=tuple(names) if len(names) > SHOWN_IN_SAID else (), title=title, unit="条")


def _chunks(ids: list[int]):
    for i in range(0, len(ids), _IN_CHUNK):
        yield ids[i:i + _IN_CHUNK]


# ================================================================ 归一词典

def _norm_status(value) -> str:
    """库里的状态码（老行可能是空串，当生效）。"""
    from bll.store.normalize_dict import CONFIRMED

    return str(value or "").strip() or CONFIRMED


def normalize_list(conn, args: dict) -> str:
    """列归一词典（只读）。args：keyword（可空，按类型 / 哪家的写法 / 别写法 / 标准写法找）、
    status（pending / confirmed / 空=全部）、limit（缺省 50）。

    2026-12-05 起它是行业术语库：本厂的词条（公司库，有 id）在前，随程序发的那一批（没有 id，改不了删不了）在后，
    每条带「哪家的写法」（`bll/terms/library.listing`，与知识库那一页同一份）。按状态筛时只列本厂的。"""
    from bll.store.normalize_dict import CONFIRMED, PENDING, STATUS_ZH
    from bll.terms import library as terms

    status = str(args.get("status") or "").strip().lower()
    if status not in ("", PENDING, CONFIRMED):
        return f"status 只能是 pending（待确认）、confirmed（生效）或空（全部），给的是「{args.get('status')}」"
    try:
        limit = int(args.get("limit") or 50)
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(limit, 500))
    keyword = str(args.get("keyword") or "").strip().casefold()
    own = [dict(r) for r in conn.execute(
        "SELECT id, dict_type, variant, standard, status FROM normalize_dict ORDER BY dict_type, id")]
    rows = terms.listing(own)
    hit = []
    for r in rows:
        shipped = r.get("source") == terms.SHIPPED
        st = _norm_status(r.get("status"))
        if status and (shipped or st != status):
            continue
        if keyword and not any(keyword in str(r.get(k) or "").casefold()
                               for k in ("kind", "scope", "term", "standard")):
            continue
        row = {"类型": _s(r.get("kind")), "别写法": _s(r.get("term")), "标准写法": _s(r.get("standard")),
               "状态": "随程序发" if shipped else STATUS_ZH.get(st, "认不出的状态")}
        if r.get("id"):
            row = {"id": int(r["id"]), **row}
        if r.get("scope"):
            row["哪家的写法"] = _s(r.get("scope"))
        hit.append(row)
    out: dict = {"词条": hit[:limit], "符合条件的": len(hit), "本厂的": len(own),
                 "随程序发的": len(rows) - len(own)}
    if len(hit) > limit:
        out["没列出的"] = f"还有 {len(hit) - limit} 条没列出来（limit 调大才列）"
    return _dump(out)


def normalize_add(conn, args: dict) -> str:
    """新增一条归一词条（写）。args：dict_type、variant、standard，可带 scope（哪家的写法）、after_thickness
    （紧跟在厚度后面才认的代号）。没有「维护 AI 规则」时存成待确认（闸门在 normalize_dict）。"""
    from bll.store import normalize_dict

    _ok, said = normalize_dict.add(conn, args.get("dict_type"), args.get("variant"), args.get("standard"),
                                   scope=str(args.get("scope") or ""),
                                   after_thickness=args.get("after_thickness") is True)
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


def _norm_shown(rows: dict) -> dict:
    """几条归一词条在句子里各怎么写：「别写法」统一写成「标准写法」（类型，编号 N）。类型、别写法、哪家的写法照归一词典那一页
    那一份拆（`bll/terms/library.listing`，上下位写「是…的一种」）；那一份用不上就照库里的原样写。"""
    seen: dict = {}
    is_a = ""
    try:
        from bll.terms import library as terms

        is_a = terms.IS_A_KIND
        seen = {int(r["id"]): r for r in terms.listing(list(rows.values())) if r.get("id")}
    except ImportError:
        pass                                              # 那一份还没有：照库里的原样写，不记日志
    except Exception as exc:  # noqa: BLE001 - 拆不出就照库里的原样写
        _log(f"归一词条没照归一词典那一页拆成：{exc!r}")
    out: dict = {}
    for rid, r in rows.items():
        v = seen.get(rid) or {}
        kind = v.get("kind") or r.get("dict_type") or "未提供"
        term = v.get("term") or r.get("variant") or "未提供"
        standard = v.get("standard") or r.get("standard") or "未提供"
        whose = f"，{v.get('scope')}的写法" if v.get("scope") else ""
        how = f"「{term}」是「{standard}」的一种" if is_a and kind == is_a else f"「{term}」统一写成「{standard}」"
        out[rid] = f"{how}（{kind}{whose}，编号 {rid}）"
    return out


def preview_normalize_add(conn, args: dict) -> list[str]:
    try:
        from bll.auth import caps

        dict_type = str(args.get("dict_type") or "").strip()
        variant = str(args.get("variant") or "").strip()
        standard = str(args.get("standard") or "").strip()
        if not dict_type or not variant or not standard:
            return []
        how = "直接生效" if caps.has(caps.RULES_EDIT) else "存成待确认的提议（没有「维护 AI 规则」权限）"
        scope = str(args.get("scope") or "").strip()
        whose = f"，{scope}的写法" if scope else ""
        return [f"动的是：新加归一词条「{variant}」统一写成「{standard}」（{dict_type}{whose}），{how}"]
    except Exception:  # noqa: BLE001 - 预览绝不抛
        return []


def brief_normalize_delete(conn, args: dict, ctx=None):
    """「删除归一词」那一句（`ToolSpec.brief`，2026-12-06）：点名删哪几条（同 handler：只删词典里还在的）；
    不在词典里的写「（编号 N，没查到）」。"""
    from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, listed

    ids = _int_list(args.get("ids")) or []
    if not ids:
        return Brief(said="删除归一词条（没给是哪几条）。", unit="条")
    rows = _norm_rows(conn, ids)
    shown = _norm_shown(rows)
    hit = [shown[i] for i in ids if i in rows]
    names = hit + [f"（编号 {i}，没查到）" for i in ids if i not in rows]
    if not hit:
        return Brief(said=f"删除归一词条：{listed(names)}。", unit="条")
    return Brief(said=f"删除归一词条 {len(hit)} 条：{listed(names)}。",
                 lines=tuple(names) if len(names) > SHOWN_IN_SAID else (), unit="条")


def brief_normalize_confirm(conn, args: dict, ctx=None):
    """「确认归一词」那一句：点名确认哪几条（同 handler：只确认还待确认的）；本来就生效的、不在词典里的只报条数。"""
    from bll.ai.tool_brief import SHOWN_IN_SAID, Brief, listed
    from bll.store.normalize_dict import PENDING

    ids = _int_list(args.get("ids")) or []
    if not ids:
        return Brief(said="确认归一词条（没给是哪几条）。", unit="条")
    rows = _norm_rows(conn, ids)
    shown = _norm_shown(rows)
    pending = [i for i in ids if i in rows and _norm_status(rows[i].get("status")) == PENDING]
    already = len([i for i in ids if i in rows]) - len(pending)
    missing = len([i for i in ids if i not in rows])
    tail = (f"另有 {already} 条本来就生效。" if already else "") + (f"另有 {missing} 条没查到。" if missing else "")
    if not pending:
        return Brief(said=f"确认归一词条：没有待确认的。{tail}", unit="条")
    hit = [shown[i] for i in pending]
    return Brief(said=f"确认归一词条 {len(hit)} 条：{listed(hit)}。{tail}",
                 lines=tuple(hit) if len(hit) > SHOWN_IN_SAID else (), unit="条")


# ---------------------------------------------------------------- 成本模型价表：看、按调价通知改（2026-12-02）

#: 原片的玻璃叫法 → 价表里写的
_GLASS_ALIAS = {"超白": "超白", "白玻": "白玻", "普白": "白玻", "白": "白玻"}


def _today():
    from bll import clock

    return clock.now().date()


def _charge_code(text):
    """加工费的一类：认码或中文名（`cost_schema.CHARGES`）。(码, 认不出时那一句)。`cost_cells` 与加一格同一份。"""
    from bll.pricing import cost_schema
    from bll.pricing.find import fold

    text = str(text or "").strip()
    if not text:
        return "", "没说是哪一类"
    if text in cost_schema.CHARGES:
        return text, ""
    hits = [code for code, got in cost_schema.CHARGES.items() if fold(got[0]) == fold(text)]
    if len(hits) == 1:
        return hits[0], ""
    have = "、".join(name for _code, name in cost_schema.charge_list())
    return "", f"加工费里没有「{text}」这一类（有：{have}）"


def cost_cells(conn, args: dict) -> str:
    """看成本模型价表的加工费格子（有「维护价格」的人）。args：charge（哪一类，名字或码，如 中空 / insulate）、keyword、supplier。
    2026-12-04：原片、胶片、间隔条、结构胶的价在流动价格表里（`brand_prices`），这里不列它们与退役的老格子。
    2026-12-06：`charge` 也认中文名；给了 `charge` 时每一格多「条件」（这一格各填了什么），另交「这一类可填的格」
    （加一格 `cost_cell_add` 的格名照它写）。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing import cost_schema
    from bll.pricing import price_updates as pu
    from bll.pricing.books import UNIT_ZH
    from bll.quote_core.prices import in_force

    held = role_deny("pricing.prices", "。")
    if held:
        return held
    if not _admin_ok():
        return pu.NOT_ADMIN
    book = pu.cost_book_id(conn)
    if book is None:
        return pu.NO_BOOK
    charge = ""
    if str(args.get("charge") or "").strip():
        charge, why = _charge_code(args.get("charge"))
        if why:
            return why + "。"
        if not cost_schema.shown_in_fees(charge):
            return _dump({"格子": [], "共": 0,
                          "不在这里": f"「{cost_schema.charge_zh(charge)}」的价在流动价格表里（brand_prices）"})
    cells = [c for c in pu.book_cells(conn, book) if cost_schema.shown_in_fees(str(c.get("charge") or ""))]
    live = {c["rule_id"] for c in in_force(cells, _today()) or []}
    keyword = str(args.get("keyword") or "").strip()
    supplier = str(args.get("supplier") or "").strip()
    keys = cost_schema.keys_of(charge) if charge else ()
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
        row = {"rule_id": c["rule_id"], "哪一格": label, "类别": cost_schema.charge_zh(str(c.get("charge") or "")),
               "金额": _n(c.get("amount")), "单位": UNIT_ZH.get(str(c.get("unit") or ""), _s(c.get("unit"))),
               "厂家": c.get("supplier") or "不分厂家",
               "生效日期": pu.date_of(c) or "一直有效", "现在作数": "是" if c["rule_id"] in live else "否",
               "最近改动": hist[0] if hist else "没改过"}
        if charge:
            row["条件"] = {cost_schema.KEY_ZH.get(k, k): c[k] for k in keys if c.get(k) not in (None, "")}
        rows.append(row)
    out: dict = {"格子": rows[:_MAX_ROWS], "共": len(rows)}
    if charge:
        out["这一类可填的格"] = [cost_schema.KEY_ZH.get(k, k) for k in keys] or "这一类不分档，没有可填的格"
    if len(rows) > _MAX_ROWS:
        out["没列出的"] = f"还有 {len(rows) - _MAX_ROWS} 格没列出来，换个 charge / keyword 再查"
    return _dump(out)


def brand_prices(conn, args: dict) -> str:
    """看流动价格表（有「维护价格」的人，2026-12-04）：每一类（原片 / 胶片 / 间隔条 / 结构胶）有哪几家、各多少钱、
    「其他」里包含哪些、缺省用哪家。args：keyword（按类别、种类、品牌名、「其他」的成员名筛，可空；判据同价目表那一页的
    搜索 `bll/pricing/find.py`）。只读。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.pricing import brand_table as bt
    from bll.pricing import find
    from bll.pricing import price_updates as pu

    held = role_deny("pricing.prices", "。")
    if held:
        return held
    if not _admin_ok():
        return pu.NOT_ADMIN
    keyword = str(args.get("keyword") or "").strip()
    want = find.terms(keyword)
    out = []
    for blk in bt.table(conn, _today()):
        lines = []
        for b in blk.brands:
            if not (find.hit([blk.name, blk.kind_zh, b.brand], want)
                    or any(find.hit([blk.name, blk.kind_zh, m], want) for m in b.members)):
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
        if lines or (want and find.hit([blk.name, blk.kind_zh], want)):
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
        from bll.pricing.cost_schema import shown_in_fees

        # 只在加工费那几格里找（2026-12-06 堵洞）：行号指到流动价格表的类别行、留给还没升级的电脑的老格子时
        # 照「没有编号 N 那一格」说，不经这里改（「成本模型系数」那一行没有 charge，`book_cells` 本来就不交）
        cells = [c for c in pu.book_cells(conn, book) if shown_in_fees(str(c.get("charge") or ""))]
        fee_plan = pu.plan(cells, rest, today=_today())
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


#: 改价那几格在句子里的叫法（`_changes` 认不出时那一句是给模型看的，带着参数名）
_CHANGE_KEY_ZH = {"amount": "新价", "delta": "涨跌", "thickness_mm": "厚度"}


def _plan_why_said(why: str) -> str:
    """`_cost_plan` 认不出时那一句（给模型看的，带着参数名）→ 给人看的：第几处、哪一格。别的原因照原话。"""
    why = str(why or "").strip().rstrip("。")
    head = "changes 第 "
    if why.startswith("参数缺失"):
        return "没给要改哪几处"
    if why.startswith(head):
        nth, _sep, rest = why[len(head):].partition(" 条")
        if rest == "不是一格":
            return f"第 {nth} 处认不出是哪一格"
        if rest.startswith("的 ") and rest.endswith(" 不是数"):
            key = rest[2:-len(" 不是数")]
            return f"第 {nth} 处的{_CHANGE_KEY_ZH.get(key, '行号')}不是数"
    return why


def _plan_where(p) -> str:
    """改价计划里的一行在哪张表上：带 `cat` 的是流动价格表的行（`brand_table.NoticeLine`），别的是加工费那一格。"""
    return "流动价格表" if hasattr(p, "cat") else "加工费"


def _plan_units(conn, plans) -> dict:
    """改价计划里每一行的单位（中文，按 `id(行)` 取）：流动价格表的行取它那一类的单位，加工费那一格取它自己的；
    取不到就空着，不编。"""
    from bll.pricing import books
    from bll.pricing import brand_table as bt

    by_cat: dict = {}
    if any(hasattr(p, "cat") for p in plans):
        for r in bt.B.categories(bt.rows(conn)):
            by_cat[str(r.get("cat"))] = bt.B.KINDS.get(str(r.get("kind") or ""), ("", "", ""))[2]
    return {id(p): (by_cat.get(str(p.cat), "") if hasattr(p, "cat")
                    else books.UNIT_ZH.get(str(getattr(p, "unit", "") or ""), "")) for p in plans}


def _plan_said(p, unit: str) -> str:
    """改价计划里做得成的一行 → 那一句（不带句号）：「把流动价格表里「X」的价从 1700 改成 1760 元/吨，2026-12-20 起生效」。"""
    where = _plan_where(p)
    new = f"{_n(p.new)} {unit}".strip()
    when = f"，{p.valid_from} 起生效" if p.valid_from else ""
    if p.action == "new":
        return f"在{where}里给「{p.label}」新加一个价 {new}{when}"
    if p.action == "split":
        return f"把{where}里的「{p.label}」从「其他」单列出来，价 {new}{when}"
    if p.old is None:
        return f"把{where}里「{p.label}」的价填成 {new}{when}"
    return f"把{where}里「{p.label}」的价从 {_n(p.old)} 改成 {new}{when}"


def brief_cost_price_update(conn, args: dict, ctx=None):
    """「改价」那一句（`ToolSpec.brief`，2026-12-06）：照 handler 同一份计划（`_cost_plan`）说。

    - 一处：把哪张表里哪一行的价从多少改成多少、哪天起生效，下面五行（哪一行 / 现在的价 / 改成 / 生效日期 / 备注）；
    - 几处：按哪份通知改几处、各在哪张表上，逐处一行（`line()`，改不了的「X：原因」照摆）；
    - 认不出：把原因说出来（不丢）。
    价过 handler 开头那两道闸（岗位、维护价格），过不了只说改几处、一个数都不摆。单位取得到才带。"""
    from bll.ai.role_gate import deny as role_deny
    from bll.ai.tool_brief import Brief, Row

    raw = args.get("changes")
    count = len(raw) if isinstance(raw, list) else 0
    note = Row("备注", str(args.get("note") or "").strip() or "调价通知")
    if role_deny("pricing.prices") or not _admin_ok():
        return Brief(said=f"改 {count} 处价。" if count else "改价（没给要改哪几处）。", unit="处")
    brand_plan, fee_plan, why = _cost_plan(conn, args)
    if brand_plan is None:
        return Brief(said=f"这一批改价认不出来：{_plan_why_said(why)}。", rows=(note,), unit="处")
    plans = list(brand_plan) + list(fee_plan)
    if not plans:
        return Brief(said="这一批改价里没有要改的。", rows=(note,), unit="处")
    doable = [p for p in plans if p.action]
    units = _plan_units(conn, plans)
    if len(plans) == 1 and doable:
        p, unit = plans[0], units[id(plans[0])]
        rows = (Row("哪一行", f"「{p.label}」（{_plan_where(p)}）"),
                Row("现在的价", f"{_n(p.old)} {unit}".strip() if p.old is not None else "未提供"),
                Row("改成", f"{_n(p.new)} {unit}".strip()),
                Row("生效日期", p.valid_from or "当天"), note)
        return Brief(said=_plan_said(p, unit) + "。", rows=rows, unit="处")
    lines = tuple(p.line() for p in plans)
    if not doable:
        if len(plans) == 1:
            return Brief(said=f"这一处价改不了：{lines[0].rstrip('。')}。", rows=(note,), unit="处")
        return Brief(said=f"按「{note.value}」改价：{len(plans)} 处都改不了。", rows=(note,), lines=lines, unit="处")
    n_brand = len([p for p in doable if hasattr(p, "cat")])
    parts = [f"流动价格表 {n_brand} 行" if n_brand else "",
             f"加工费 {len(doable) - n_brand} 格" if len(doable) > n_brand else ""]
    undone = len(plans) - len(doable)
    said = (f"按「{note.value}」改 {len(doable)} 处价：" + "、".join(x for x in parts if x)
            + (f"；另有 {undone} 处改不了。" if undone else "。"))
    return Brief(said=said, rows=(note,), lines=lines, unit="处")
