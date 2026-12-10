"""勾与手写的操作日志：写、取增量、折成进度（2026-12-02）。

`shop_marks` 只增不改。一条操作长什么样在 `ink.py`；这里管「谁能写、写不写得进、别的客户端怎么拿到」。

写入的先后（`append`）
----
1. 先 `UPDATE shop_sheets SET mark_seq = mark_seq + n` ——**这一句同时是行锁**：同一张单上两个进程（电脑版、网页版）的写
   排着队来，提交的先后就是序号的先后。客户端拿「上一次见到的最大序号」当游标取增量，不会漏掉晚提交的小序号
   （自增 id 做不到这一点）。序号留空档没关系（预留了没用上的）。
2. 按 `client_id` 查重：重发的那几条回 `dup`、不再存（客户端断线重发、以后断网可用的待发队列都靠它）。
3. 逐条照这张单现在这一版的清单与这个人的权限判：图层在不在流程里、他能不能写这一层、这一行 / 这一页还在不在、
   已经勾过再勾是 `noop`（保住第一个勾的人与时间）。不合格的回 `rejected` 和那一句原因，别的照存。
4. 一条 `executemany` 插进去；有勾就重算 `progress_json`（列表上的进度不用读标注表）。

权限判据只在 `access.py`；这里不另写一份。SQL 不用 LIKE、IN 每块不超过 900 个。纯 bll、零 Qt。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from bll.shop import access, ink, manifest as mf, model, store, text
from bll.shop import config as shop_config

OK = "ok"
DUP = "dup"
NOOP = "noop"
REJECTED = "rejected"

_IN_CHUNK = 900


@dataclass
class Appended:
    """一次提交的结果。`found` 为假 = 没有这张单或他看不到（接口回 404）。"""

    found: bool = True
    results: list = field(default_factory=list)      # [{"cid", "status", "seq", "said"}]
    head: dict = field(default_factory=dict)         # 这张单现在的状态、版本、序号


def head_of(sheet) -> dict:
    """一张任务单现在怎样：状态、版本、标注序号、同步时间。客户端每次取增量都带回这一份，变了就知道要重取清单 / 标红。"""
    return {"id": sheet.id, "state": sheet.state, "state_zh": model.STATE_ZH.get(sheet.state, sheet.state),
            "rev": sheet.cur_rev, "mark_seq": sheet.mark_seq, "synced_at": sheet.synced_at}


def _chunks(items, size: int = _IN_CHUNK):
    items = list(items)
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _marks_in(conn, sheet_id: int, column: str, values, *, kinds=None, cols: str = "*") -> list:
    """这张单里 `column IN (values)` 的标注行（分块查）。`column` 只许是代码里写死的列名。"""
    out: list = []
    for chunk in _chunks(sorted(set(values))):
        marks = ",".join("?" * len(chunk))
        sql = f"SELECT {cols} FROM {store.MARKS} WHERE sheet_id = ? AND {column} IN ({marks})"
        params: list = [int(sheet_id), *chunk]
        if kinds:
            sql += " AND kind IN (%s)" % ",".join("?" * len(kinds))
            params.extend(kinds)
        out.extend(dict(r) for r in conn.execute(sql, params).fetchall())
    return out


def _wire(row: dict) -> dict:
    """库里的一行 → 发给客户端的一条。"""
    op = str(row.get("kind") or "")
    out = {"seq": int(row.get("seq") or 0), "cid": str(row.get("client_id") or ""), "op": op,
           "layer": str(row.get("step") or ""), "by": str(row.get("author") or ""),
           "by_name": str(row.get("author_name") or "") or str(row.get("author") or ""),
           "at": str(row.get("created_at") or "")}
    if op in (ink.OP_TICK, ink.OP_UNTICK):
        out["row"] = str(row.get("target") or "")
    elif op == ink.OP_ERASE:
        out["target"] = str(row.get("ref") or "")
        out["page"] = str(row.get("target") or "")
    else:
        try:
            data = json.loads(row.get("data_json") or "{}")
        except (TypeError, ValueError):
            data = {}
        data = data if isinstance(data, dict) else {}
        out.update(page=str(row.get("target") or ""), color=str(data.get("color") or "#000000"),
                   w=int(data.get("w") or ink.PEN_WIDTHS[0]), pts=list(data.get("pts") or []))
    return out


def since(conn, sheet_id, after: int = 0, *, limit: int | None = None) -> tuple:
    """这张单序号大于 `after` 的标注，照序号。交回 (这一批, 下一次从哪儿取, 还有没有)。"""
    cap = int(limit or shop_config.settings()["marks"]["fetch_limit"])
    try:
        got = conn.execute(
            f"SELECT seq, kind, step, target, ref, data_json, author, author_name, client_id, created_at"
            f" FROM {store.MARKS} WHERE sheet_id = ? AND seq > ? ORDER BY seq LIMIT {cap + 1}",
            (int(sheet_id), int(after or 0))).fetchall()
    except Exception as exc:  # noqa: BLE001
        raise store.wrap(exc)
    marks = [_wire(dict(r)) for r in got[:cap]]
    nxt = marks[-1]["seq"] if marks else int(after or 0)
    return marks, nxt, len(got) > cap


def all_marks(conn, sheet_id) -> list:
    """这张单全部标注（照序号）。电脑版打开一张单、算进度表时用。"""
    out: list = []
    after = 0
    while True:
        batch, after, more = since(conn, sheet_id, after)
        out.extend(batch)
        if not more:
            return out


def _tick_rows(conn, sheet_id: int) -> list:
    return [dict(r) for r in conn.execute(
        f"SELECT seq, kind, step, target, author, author_name, created_at FROM {store.MARKS}"
        f" WHERE sheet_id = ? AND kind IN (?, ?)", (int(sheet_id), ink.OP_TICK, ink.OP_UNTICK)).fetchall()]


def tick_state(conn, sheet_id, row_keys=None) -> dict:
    """现在勾着的：{(行键, 工序): {"by", "by_name", "at", "seq"}}。`row_keys` 给了只算还在这一版里的行。"""
    try:
        got = _tick_rows(conn, int(sheet_id))
    except Exception as exc:  # noqa: BLE001
        raise store.wrap(exc)
    last: dict = {}
    for r in sorted(got, key=lambda x: int(x.get("seq") or 0)):
        last[(str(r.get("target") or ""), str(r.get("step") or ""))] = r
    out: dict = {}
    for key, r in last.items():
        if r.get("kind") != ink.OP_TICK or (row_keys is not None and key[0] not in row_keys):
            continue
        out[key] = {"by": str(r.get("author") or ""), "by_name": str(r.get("author_name") or "") or str(r.get("author") or ""),
                    "at": str(r.get("created_at") or ""), "seq": int(r.get("seq") or 0)}
    return out


def progress_of(ticks: dict, flow, row_total: int) -> dict:
    """各道工序勾了几行：{"rows": 行数, "ticks": {工序: 几行}, "last": {工序: {"by_name", "at"}}}。"""
    counts = {str(step): 0 for step in flow or ()}
    last: dict = {}
    for (_row, step), info in (ticks or {}).items():
        if step not in counts:
            continue
        counts[step] += 1
        if step not in last or info["seq"] > last[step]["seq"]:
            last[step] = info
    return {"rows": int(row_total), "ticks": counts,
            "last": {step: {"by_name": info["by_name"], "at": info["at"]} for step, info in last.items()}}


def rebuild_progress(conn, sheet, manifest: dict | None = None) -> dict:
    """照现在的勾重算这张单的进度、写进 `progress_json`（ERP 报的那一半原样留着）。不提交，由调用方提交。"""
    manifest = manifest if manifest is not None else store.manifest_of(conn, sheet.id)
    keys = mf.row_keys(manifest)
    fresh = progress_of(tick_state(conn, sheet.id, keys), sheet.flow, len(keys))
    if "erp" in sheet.progress:
        fresh["erp"] = sheet.progress["erp"]
    conn.execute(f"UPDATE {store.SHEETS} SET progress_json = ? WHERE id = ?",
                 (json.dumps(fresh, ensure_ascii=False, separators=(",", ":")), sheet.id))
    sheet.progress = fresh
    return fresh


def _result(cid: str, status: str, said: str = "", seq: int = 0) -> dict:
    return {"cid": cid, "status": status, "seq": int(seq), "said": said}


def append(conn, v, sheet_id, raw_ops, *, device: str = "") -> Appended:
    """把一批勾与笔迹记进这张单。逐条给结果（ok / dup / noop / rejected + 原因），合格的都存，自己提交。

    `v` 是 `access.viewer(...)` 交回的那个人。没有这张单、或它没分到他：`found=False`，不说有没有这张单。
    **调用前别在这条连接上留着没提交的写**：拿行锁之前会先把手上的事务结掉（见函数里第 1 步）。"""
    from bll.store import dbapi

    try:
        return _append(conn, v, sheet_id, raw_ops, device)
    except dbapi.IntegrityError:
        # 拿着行锁还撞上唯一索引，只可能是同一条编号的重发刚好落在两笔事务的缝里：再来一遍，这回查得到它、记成 dup
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        try:
            return _append(conn, v, sheet_id, raw_ops, device)
        except dbapi.IntegrityError as exc:
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
            raise store.wrap(exc)


def _append(conn, v, sheet_id, raw_ops, device: str) -> Appended:
    from bll.store import dbapi

    conf = shop_config.settings()
    limits = conf["marks"]
    try:
        sheet = store.get_sheet(conn, sheet_id)
        if sheet is None or not access.can_follow(v, sheet):
            return Appended(found=False)
        raw_ops = list(raw_ops or ())
        if len(raw_ops) > limits["max_batch"]:
            said = text.MARK_TOO_MANY.format(limit=limits["max_batch"])
            return Appended(results=[_result(ink.norm_cid((r or {}).get("cid") if isinstance(r, dict) else ""),
                                             REJECTED, said) for r in raw_ops], head=head_of(sheet))
        results: list = [None] * len(raw_ops)
        cleaned: list = []                   # (在这一批里的下标, 规整过的操作)
        for i, raw in enumerate(raw_ops):
            op, why = ink.clean_op(raw, max_points=limits["max_points"], max_bytes=limits["max_bytes"])
            if op is None:
                results[i] = _result(ink.norm_cid(raw.get("cid")) if isinstance(raw, dict) else "", REJECTED, why)
            else:
                cleaned.append((i, op))
        writable = access.layers(v, sheet, conf)
        if cleaned and not writable:
            why = access.why_not_writable(v, sheet)
            for i, op in cleaned:
                results[i] = _result(op["cid"], REJECTED, why)
            cleaned = []
        if not cleaned:
            return Appended(results=[r for r in results if r is not None], head=head_of(sheet))

        # 1. 预留序号 = 拿这张单的行锁。**先把手上这笔事务结掉**：前面读过东西，公司库（可重复读）的快照那一刻就定了，
        #    不结掉的话拿到锁之后查重、读勾的状态，看到的还是锁之前的样子——同一条编号的重发会撞唯一索引，
        #    两个人同一刻勾同一格会各存一条。结掉再拿锁，后面读到的就是排在前面的那几笔提交之后的样子。
        conn.rollback()
        conn.execute(f"UPDATE {store.SHEETS} SET mark_seq = mark_seq + ?, updated_at = datetime('now', '+8 hours')"
                     f" WHERE id = ?", (len(cleaned), sheet.id))
        sheet = store.get_sheet(conn, sheet.id)          # 拿到锁之后重读：状态、版本、序号都是现在的
        if sheet is None or not access.can_follow(v, sheet):
            conn.rollback()
            return Appended(found=False)
        writable = access.layers(v, sheet, conf)
        if not writable:                                 # 等锁的那一下它被撤回 / 走完流程了
            conn.rollback()
            sheet = store.get_sheet(conn, sheet.id) or sheet
            why = access.why_not_writable(v, sheet)
            for i, op in cleaned:
                results[i] = _result(op["cid"], REJECTED, why)
            return Appended(results=[r for r in results if r is not None], head=head_of(sheet))
        top = int(sheet.mark_seq)
        next_seq = top - len(cleaned) + 1

        # 2. 查重
        known = {str(r["client_id"]): int(r["seq"] or 0) for r in _marks_in(
            conn, sheet.id, "client_id", [op["cid"] for _i, op in cleaned], cols="client_id, seq")}

        # 3. 逐条判
        manifest = store.manifest_of(conn, sheet.id)
        row_keys = mf.row_keys(manifest)
        pages = mf.page_sizes(manifest, planner=v.planner)
        every = access.all_layers(sheet, conf)
        writable_set = set(writable)
        tick_rows = [op["row"] for _i, op in cleaned if op["op"] in (ink.OP_TICK, ink.OP_UNTICK)]
        ticked: dict = {}
        for r in sorted(_marks_in(conn, sheet.id, "target", tick_rows, kinds=(ink.OP_TICK, ink.OP_UNTICK),
                                  cols="seq, kind, step, target"), key=lambda x: int(x.get("seq") or 0)):
            ticked[(str(r["target"]), str(r["step"]))] = r["kind"] == ink.OP_TICK
        erase_targets = [op["target"] for _i, op in cleaned if op["op"] == ink.OP_ERASE]
        strokes = {str(r["client_id"]): r for r in _marks_in(
            conn, sheet.id, "client_id", erase_targets, kinds=(ink.OP_STROKE,), cols="client_id, step, target")}
        erased = {str(r["ref"]) for r in _marks_in(conn, sheet.id, "ref", erase_targets, kinds=(ink.OP_ERASE,),
                                                   cols="ref")}
        stroke_pages = [op["page"] for _i, op in cleaned if op["op"] == ink.OP_STROKE]
        live: dict = {}
        for r in _marks_in(conn, sheet.id, "target", stroke_pages, kinds=(ink.OP_STROKE, ink.OP_ERASE),
                           cols="kind, target"):
            live[str(r["target"])] = live.get(str(r["target"]), 0) + (1 if r["kind"] == ink.OP_STROKE else -1)

        rows_to_insert: list = []
        touched_ticks = False
        seen_cids: set = set()
        for i, op in cleaned:
            cid = op["cid"]
            if cid in known or cid in seen_cids:
                results[i] = _result(cid, DUP, text.MARK_DUP, known.get(cid, 0))
                continue
            layer = op["layer"]
            if layer not in every:
                results[i] = _result(cid, REJECTED, text.MARK_BAD_LAYER.format(layer=layer))
                continue
            if layer not in writable_set:
                results[i] = _result(cid, REJECTED, text.MARK_LAYER.format(layers="、".join(writable)))
                continue
            kind = op["op"]
            target, ref, data = "", "", {}
            if kind in (ink.OP_TICK, ink.OP_UNTICK):
                if op["row"] not in row_keys:
                    results[i] = _result(cid, REJECTED, text.MARK_NO_ROW)
                    continue
                want = kind == ink.OP_TICK
                if ticked.get((op["row"], layer), False) == want:
                    results[i] = _result(cid, NOOP, text.MARK_NOOP_TICKED if want else text.MARK_NOOP_UNTICKED)
                    continue
                ticked[(op["row"], layer)] = want
                target = op["row"]
                touched_ticks = True
            elif kind == ink.OP_STROKE:
                size = pages.get(op["page"])
                if size is None:
                    results[i] = _result(cid, REJECTED, text.MARK_NO_PAGE)
                    continue
                if live.get(op["page"], 0) >= limits["max_page_strokes"]:
                    results[i] = _result(cid, REJECTED, text.MARK_PAGE_FULL)
                    continue
                live[op["page"]] = live.get(op["page"], 0) + 1
                target = op["page"]
                data = {"color": op["color"], "w": op["w"], "pts": ink.clamp_to_page(op["pts"], size[0], size[1])}
                strokes[cid] = {"client_id": cid, "step": layer, "target": target}
            else:
                hit = strokes.get(op["target"])
                if hit is None:
                    results[i] = _result(cid, REJECTED, text.MARK_NO_STROKE)
                    continue
                if str(hit["step"]) != layer:
                    results[i] = _result(cid, REJECTED, text.MARK_OTHER_LAYER.format(layer=layer))
                    continue
                if op["target"] in erased:
                    results[i] = _result(cid, NOOP)
                    continue
                erased.add(op["target"])
                target, ref = str(hit["target"]), op["target"]
                live[target] = live.get(target, 0) - 1
            seq = next_seq
            next_seq += 1
            seen_cids.add(cid)
            rows_to_insert.append((sheet.id, seq, sheet.cur_rev, kind, layer, target, ref,
                                   json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                                   v.username, v.name, str(device or "")[:40], cid, str(op.get("at") or "")))
            results[i] = _result(cid, OK, "", seq)

        # 4. 存
        if rows_to_insert:
            conn.executemany(
                f"INSERT INTO {store.MARKS}(sheet_id, seq, rev, kind, step, target, ref, data_json, author, author_name,"
                f" device, client_id, client_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows_to_insert)
        sheet.mark_seq = top
        if touched_ticks:
            rebuild_progress(conn, sheet, manifest)
        conn.commit()
    except (store.ShopUnavailable, dbapi.IntegrityError):
        raise
    except Exception as exc:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        raise store.wrap(exc)
    return Appended(results=[r for r in results if r is not None], head=head_of(sheet))
