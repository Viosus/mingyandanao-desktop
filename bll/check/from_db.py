"""从库里重建核对输入并跑一次核对（用户反馈第 9 条最要命的那一层）。

定位（2026-08-29）：第 9 条有三层，**第一层是「界面上根本没有发起核对的入口」**。
`bll/check/engine.run_checks()` 写好了，但实测**生产调用为 0**——只有
`tools/import_samples.py` 这个 CLI 在导入时顺手跑过一次。用户在核对页看到的
永远是那一次的陈旧结果，既没法重跑，也不知道跑的是什么。

这个模块补的就是「重跑」这条路：库 → CheckContext → run_checks → 落库。
界面按钮与 AI 的 `run_check` 工具都走这里，**口径只有一份**。

三条口径：

1. **先补归属再跑**（`backfill=True`）。任务单的 `order_id` 历史上恒 NULL，
   不补的话 `load_task_sheets(order_id=…)` 一张都取不到，跑出来的发现数会
   凭空少一大截——实测补之前 7 条、补之后 81 条。补录本身是幂等的。
2. **如实交代这一次拿什么跑的**（写进 `check_runs.inputs_json`）：
   有没有合同、几份料单、几张任务单、还有多少张任务单没归属。
   核对结果只有配上输入清单才说得清「为什么没查出问题」——
   很可能是根本没喂进去（铁律 3）。
3. **缺件不拦着跑**。少了合同就少跑几条规则，规则自己会产出 info 级的
   「未提供」说明。这里不替用户判断「材料不齐就别跑了」。
"""

from __future__ import annotations

import json
import sqlite3

from bll.check.engine import CheckContext, run_checks
from bll.store import stores
from schemas.order import CheckReport


def pick_order_id(conn: sqlite3.Connection) -> int | None:
    """没指定订单时挑一个：最新的那个。库里没有订单就返回 None。
    只看标过「信息收集完全」的文件夹的账号（2026-10-20，bll/auth/limits.py）只从他看得见的单里挑。"""
    from bll.auth import limits

    row = conn.execute("SELECT id FROM orders WHERE 1 = 1" + limits.order_clause()
                       + " ORDER BY id DESC LIMIT 1").fetchone()
    return int(row["id"]) if row else None


def context_from_db(conn: sqlite3.Connection,
                    order_id: int | None = None) -> tuple[CheckContext, dict]:
    """把库里的单据还原成核对输入。返回 (上下文, 输入清单)。

    输入清单是给人看的账：这一次到底拿什么跑的。**不做任何猜测性补齐**——
    取不到就是取不到，数字如实记下来。
    """
    docs = _load_documents(conn, order_id)
    return _with_drawings(conn, order_id, docs)


def _load_documents(conn: sqlite3.Connection, order_id: int | None) -> tuple:
    """合同、料单、任务单（不含图纸）。返回 (合同, 料单, 去重丢掉几份, 任务单)。

    与图纸分开取（2026-10-04 卡顿排查实测）：图纸要从云端取件、DWG 要转 DXF、还要整份解析
    （20MB 的编号图 27 秒、+1GB），而一单名下一份单据都没有时核对根本跑不起来——
    `run_check_from_db` 先看这三样，空的就直接说，不去碰图纸。
    """
    contract = stores.load_contract(conn, order_id=order_id) if order_id else None
    material_lists, dropped = dedupe_material_views(
        stores.load_material_lists(conn, order_id=order_id))
    task_sheets = stores.load_task_sheets(conn, order_id=order_id, limit=100000)
    return contract, material_lists, dropped, task_sheets


def _with_drawings(conn: sqlite3.Connection, order_id: int | None,
                   docs: tuple) -> tuple[CheckContext, dict]:
    contract, material_lists, dropped, task_sheets = docs
    drawings, unreadable = load_drawings(conn, order_id)

    unassigned = conn.execute(
        "SELECT COUNT(*) FROM task_sheets WHERE order_id IS NULL").fetchone()[0]
    inputs = {
        "order_id": order_id,
        "has_contract": contract is not None,
        "material_lists": len(material_lists),
        "material_lines": sum(len(s.lines) for ml in material_lists for s in ml.sheets),
        "task_sheets": len(task_sheets),
        "task_lines": sum(len(t.lines) for t in task_sheets),
        "task_sheets_unassigned": int(unassigned),
        "material_views_dropped": dropped,
        "drawings": len(drawings),
        "drawings_unreadable": unreadable,
    }
    ctx = CheckContext(contract=contract, material_lists=material_lists,
                       task_sheets=task_sheets, drawings=drawings)
    return ctx, inputs


def load_drawings(conn: sqlite3.Connection,
                  order_id: int | None, *, automatic: bool = True) -> tuple[list, int]:
    """把库里登记过的图纸文件打开，喂给 drawing-crossref 规则。

    返回 (打开的图纸列表, 其中读不出内容的份数)。

    筛选判据**照抄 `bll/workflow/stages._stage_dwg`**（四条 OR），两处必须一致
    ——否则阶段条说有图纸、核对说没图纸。打不开、读不出的**如实计数**，不假装读到了。

    **取件走 `blobs.materialize`，不再看本机两列**（2026-09-15 用户「qwen3.8 还是没法读 oss
    里面的东西」+「所有链接本地盘的接口全都弃用」）：原先这里 `SELECT src_path, archive_path`
    只取两列、轮流 `is_file()`，正是 CLAUDE.md 点名禁止的「拿两列拼裸 dict」——真库里图纸
    全在 OSS 上、本机没有实体，于是**云端图纸一张都进不了核对**，`drawings=0`，
    `describe_inputs` 接着对模型和核对页说「没有图纸」。用户没点名任何文件、只是让 AI
    核对一单，就被平静地告知没有图纸。AI 的 `run_check` 工具与导入后自动重跑都走这条路。

    **按内容判读法、带上限**（2026-10-04）：每份图纸先按内容判出读法交给 `open_any_drawing`
    （`drawings.drawing_fmt_of`，PDF 走 pdfium 判档，不再走 pdfplumber 的 `detect_format`），
    并按「自动」那条路的上限读（DXF 超过 80MB 不解析、PDF 超过 120 页不读，读不了的照样算进
    「读不出」并在图纸的说明里说一句）。这条路是导入后自动重跑与明言AI 的核对在用，不是人点的转换。
    """
    from bll import drawings as _drawings
    from bll.store import blobs

    where = " WHERE" if order_id is None else " WHERE order_id = ? AND"
    params: list = [] if order_id is None else [order_id]
    # 模式当参数绑，不写字面的 '%dwg%'（2026-11-08）：公司库上参数非空时 PyMySQL 拿 `query % args` 拼语句，
    # 字面的 % 会被当成格式符——带单号那一支（明言AI 的 run_check、导入后自动重跑）在 MySQL 上一调就抛
    rows = conn.execute(
        "SELECT id, src_path, archive_path, oss_key, kind, doc_kind FROM files" + where +
        " (kind LIKE ? OR kind LIKE ? OR kind LIKE ?"
        "  OR doc_kind = 'drawing')", params + ["%dwg%", "%dxf%", "%drawing%"]).fetchall()

    drawings: list = []
    unreadable = 0
    for r in rows:
        path, _why = blobs.materialize(conn, dict(r))
        if not path:
            unreadable += 1
            continue
        # 读法不传：`open_any_drawing` 没给 fmt 时自己按内容判（drawing_fmt_of）。
        # 上限用 automatic_reads 包着，调用形状仍是 open_any_drawing(path)（有用例按这个形状打桩）
        if automatic:
            with _drawings.automatic_reads():
                d = _drawings.open_any_drawing(path)
        else:
            d = _drawings.open_any_drawing(path)
        drawings.append(d)
        if not d.readable:
            unreadable += 1
    return drawings, unreadable


def dedupe_material_views(lists: list) -> tuple[list, int]:
    """同一批玻璃的两个视图只留一份。返回 (保留下来的, 丢掉几份)。

    为什么必须去重（2026-08-29 实测）：一个订单下常同时有「带价料单」和
    「提料分单」——分单就是带价版删掉单价列做出来的，**同一批玻璃两种写法**。
    实测这一单两份料单各 75 行、玻璃编号集合**完全相同**（各 73 个）。
    两份一起喂进核对，每片玻璃会被查两遍（发现翻倍），片数对账更是直接对不上。
    与 v0.2 修掉的报价翻倍、v0.3 修掉的编号图画两遍是同一族根因。

    判据是**逐行「编号 + 宽 + 高 + 数量」的集合相同**，不是「有两份就删一份」——
    一个订单完全可能有几份互不相同的料单（不同楼栋、不同批次），那种情况必须都留下。
    **2026-09-16 之前只比编号集合**：两批玻璃编号一样、尺寸不一样（用户报「两批玻璃虽然
    工艺相同，但是尺寸不同，会被认为成同一批玻璃订单被填写了两次」），第二批会被当成
    「另一种写法」整份丢掉，而界面上只有一句「只算一份」。分单是从带价版**删列**做出来的，
    尺寸与数量本来就逐行相同，加上这两样不影响真正的两个视图去重；不同的那一批则留得下。
    留哪一份：**带价版优先**（它是原始版本，分单是从它删列做出来的），
    口径与 `bll/pricing/engine.pick_material_list` 一致。
    """
    kept: list = []
    dropped = 0
    for ml in sorted(lists, key=lambda m: (not m.has_price,)):
        rows = _view_rows(ml)
        if not rows:
            kept.append(ml)          # 认不出编号的照单收，不擅自丢
            continue
        if any(rows == _view_rows(k) for k in kept):
            dropped += 1
            continue
        kept.append(ml)
    return kept, dropped


def _view_rows(ml) -> frozenset:
    """一份料单「写了哪些行」：(编号, 宽, 高, 数量) 的集合，没编号的行不算。"""
    return frozenset(
        (line.glass_no, line.width_mm, line.height_mm, line.qty)
        for sheet in ml.sheets for line in sheet.lines
        if line.glass_no)


def describe_inputs(inputs) -> str:
    """输入清单 → 中文人话。**缺什么就说缺什么**，不含糊。

    类型守卫：`check_runs.inputs_json` 的建表 DEFAULT 是 '[]'（JSON 数组），
    老记录读出来是 list 不是 dict——真库里 v0.3 之前那条就是。直接 .get 会炸，
    所以先挡一道，老记录如实说「没记录输入清单」。
    """
    if not isinstance(inputs, dict) or not inputs:
        return "这一次没有记录输入清单（v0.3 之前的旧核对记录）"
    bits = []
    bits.append("有合同" if inputs.get("has_contract") else "没有合同")
    n_ml = int(inputs.get("material_lists") or 0)
    bits.append(f"{n_ml} 份料单（{inputs.get('material_lines') or 0} 行）"
                if n_ml else "没有料单")
    n_ts = int(inputs.get("task_sheets") or 0)
    bits.append(f"{n_ts} 张任务单（{inputs.get('task_lines') or 0} 行）"
                if n_ts else "没有任务单")
    n_dwg = int(inputs.get("drawings") or 0)
    bad = int(inputs.get("drawings_unreadable") or 0)
    if n_dwg:
        bits.append(f"{n_dwg} 张图纸" + (f"（其中 {bad} 张读不出文字，没参与图号核对）"
                                        if bad else ""))
    elif bad:
        # 登记了图纸、但一张都没取到（本机没有、云端也没取回来）——这和「没有图纸」是两回事，
        # 原先 n_dwg==0 时直接落到下一支说「没有图纸」，unreadable 算出来却一个字说不出口
        # （2026-09-15 放行前审：图纸明明登记在库里，只是这台机器够不着）
        bits.append(f"{bad} 张图纸取不到（本机没有、云端也没取回来），没参与图号核对")
    elif "drawings" in inputs:
        # 老记录没有这个键——不知道就不说，别把「没记录」说成「没有」
        bits.append("没有图纸")
    said = "、".join(bits)
    dropped = int(inputs.get("material_views_dropped") or 0)
    if dropped:
        # 2026-10-15：后半截解释（「带价料单与提料分单只算一份，否则每片会查两遍」）删了，同按框核对那句
        said += f"（另有 {dropped} 份是同一批玻璃的另一种写法，只算一份）"
    rest = int(inputs.get("task_sheets_unassigned") or 0)
    if rest:
        # 2026-09-24 改版 P6：原先指的是「在订单页选中它们、右键「移动」」——那张任务单表
        # 2026-09-08 起就建着不挂（资源页上看不见；2026-10-04 卡顿与瘦身 D2 连同右键移动一起删了），
        # 照着找只会以为功能没了。今天真走得通的两条：
        # 明言AI 的 assign_to_order（kind=task_sheet，按 id 移），或把原件那份文件归到那一单（连带任务单）
        # 2026-09-28 铁律 12：这句话同时上核对页与回给模型，只留事实与后果；
        # 「请明言AI 把它们移动…之后再跑一次」是下一步，删（模型从事实里照样知道该移哪几张）
        said += f"。另有 {rest} 张任务单还没归到任何订单，这一次没参与核对"
    return said


def run_check_from_db(conn: sqlite3.Connection, order_id: int | None = None, *,
                      backfill: bool = True) -> tuple[int | None, str]:
    """跑一次核对并落库。返回 (check_run_id, 中文人话)。

    `order_id=None` 时自己挑最新的一单。库里一个订单都没有时**不落库**，
    返回 (None, 原因)——存一次空核对没有意义，还会把核对页的历史冲掉。
    """
    backfilled = ""
    if backfill:
        backfilled = stores.backfill_task_sheet_orders(conn)

    if order_id is None:
        order_id = pick_order_id(conn)
    if order_id is None:
        return None, "库里还没有订单，没法核对。"

    docs = _load_documents(conn, order_id)
    contract, material_lists, _dropped, task_sheets = docs
    if not material_lists and not task_sheets and contract is None:
        # 空单先说、不碰图纸（2026-10-04：原先先把这一单的图纸全取回、全解析，再发现没得核）
        from bll.store.order_ops import order_said_of

        return None, (f"{order_said_of(conn, order_id)}名下一份单据都没有，没什么可核对的。"
                      f"{'　' + backfilled if backfilled else ''}")
    ctx, inputs = _with_drawings(conn, order_id, docs)

    report: CheckReport = run_checks(ctx)
    run_id = save_run(conn, report, order_id=order_id, inputs=inputs)
    conn.commit()

    # 数字按**落库并套完忽略签名之后**的口径报（用户忽略过的不算进错误数，
    # 但要如实带一句有几条被忽略了——不许当它们不存在）
    def _n(sev: str) -> int:
        return conn.execute(
            "SELECT COUNT(*) FROM check_findings WHERE check_run_id = ?"
            " AND severity = ? AND dismissed = 0", (run_id, sev)).fetchone()[0]

    n_err, n_warn, n_info = _n("error"), _n("warning"), _n("info")
    from bll.check.dismiss import dismissed_count

    n_ignored = dismissed_count(conn, run_id)
    head = (f"核对完成：{n_err} 个错误、{n_warn} 条提醒、{n_info} 条说明"
            f"（查了 {len(report.checked_rules)} 条规则"
            + (f"；另有 {n_ignored} 条是你之前忽略过的，没再列" if n_ignored else "")
            + "）。")
    return run_id, f"{head}这一次用的是：{describe_inputs(inputs)}。"


def save_run(conn: sqlite3.Connection, report: CheckReport, *,
             order_id: int | None, inputs: dict | None = None) -> int:
    """落库并补上 v0.3 的 `inputs_json`。

    为什么不直接用 `stores.save_check_report`：那个函数不写 `inputs_json`，
    而输入清单是这一版的重点（见文件头口径 2）。这里复用它再补一条 UPDATE，
    而不是另抄一份 INSERT——两份 INSERT 迟早会漏掉新加的列。
    """
    run_id = stores.save_check_report(conn, report, order_id=order_id)
    # 已忽略的签名自动套上（v0.4.1）：重跑核对生成的是全新的行，
    # 不套签名的话用户忽略过的东西一重跑又全冒出来
    from bll.check.dismiss import apply_dismissals

    apply_dismissals(conn, run_id)
    if inputs is not None:
        conn.execute("UPDATE check_runs SET inputs_json = ? WHERE id = ?",
                     (json.dumps(inputs, ensure_ascii=False), run_id))
    return run_id
