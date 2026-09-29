"""AI 收件箱：一单的结论（2026-09-28）。

`evaluate(conn, oid)` 把几样收成一份 `InboxResult`，**每次现算、不存库**：
零模型取证（`evidence`）+ 模型读到的（`facts_store`，第二段接上）+ 推断（`infer`）+ 人工答案（`answers`）
→ 逐项判定（`checklist`）→ 工厂能不能做（`capability`，第三段接上）。

给界面的三样也在这里算，界面只摆：
- `chip()`：卡片页脚那枚状态片，只写一样最要紧的。优先级：正在读 > 缺 N 项 > 有冲突 > 需外协 / 部分外协
  > 待确认 N 项 > 齐了。**「判断不了」不上卡片**——设备参数还没填时几乎每一单都判断不了，
  摆上去等于每张卡片都挂同一句话，把真要看的「缺几项」挤掉；它只在页签里说。
- `summary()`：页签顶上那一句结论。
- `followup_text()`：「复制追问清单」——没收到 + 有冲突整理成一段能直接发给业务员的话。

`fingerprints(conn, oids)`：一次查齐资源页列着的那些单的指纹（文件 + 订单改动时间 + 人工答案改动时间），
只重算变了的。在后台线程里调，不在资源页 `refresh`（界面线程）里调。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field

from bll.inbox import answers as answers_mod
from bll.inbox import checklist, evidence, infer
from bll.inbox.checklist import (CONFLICT, INFERRED, MISSING, NOT_NEEDED, PARTIAL, PENDING,
                                 SETTLED, ItemResult, Tally)
from bll.inbox.config import inbox_settings, plant_settings

#: 状态片的级别（界面按它挑颜色）：warn 缺东西 / error 有冲突 / out 要外协 / busy 正在读 / wait 待确认 / ok 齐了
LEVEL_BUSY = "busy"
LEVEL_MISSING = "warn"
LEVEL_CONFLICT = "error"
LEVEL_OUTSOURCE = "out"
LEVEL_CONFIRM = "wait"
LEVEL_OK = "ok"


@dataclass
class InboxResult:
    order_id: int
    order: dict
    items: list = field(default_factory=list)          # list[ItemResult]
    tally: Tally = field(default_factory=Tally)
    files: list = field(default_factory=list)
    notes: list = field(default_factory=list)          # 说在明处的话
    capability: object | None = None                   # capability.Verdict（第三段）
    reading: bool = False                              # 模型还在读这一单的文件
    fingerprint: str = ""

    # ---- 给界面的字
    def chip(self) -> tuple[str, str]:
        t = self.tally
        if self.reading:
            return "正在读", LEVEL_BUSY
        if not self.items:
            return "", ""
        if t.missing:
            return f"缺 {t.missing} 项", LEVEL_MISSING
        if t.conflict:
            return f"有冲突 {t.conflict} 项", LEVEL_CONFLICT
        cap = self.capability
        if cap is not None and getattr(cap, "chip", ""):
            return cap.chip, LEVEL_OUTSOURCE
        if t.inferred:
            return f"待确认 {t.inferred} 项", LEVEL_CONFIRM
        return "齐了", LEVEL_OK

    def summary(self) -> str:
        t = self.tally
        if not self.items:
            return "收件清单没读到，没法核对"
        bits = [f"收到 {t.settled}"]
        if t.inferred:
            bits.append(f"可推断 {t.inferred}")
        if t.missing:
            bits.append(f"没收到 {t.missing}")
        if t.conflict:
            bits.append(f"有冲突 {t.conflict}")
        if t.pending:
            bits.append(f"待定 {t.pending}")
        if t.not_needed:
            bits.append(f"不用问 {t.not_needed}")
        text = "、".join(bits)
        cap = self.capability
        if cap is not None and getattr(cap, "summary", ""):
            text += f"；工厂判断：{cap.summary}"
        return text

    def tooltip(self) -> str:
        """卡片悬停里那一行（与页签顶上同一句）。"""
        return f"收件：{self.summary()}" if self.items else ""

    def followup_text(self) -> str:
        """复制追问清单：没收到 + 有冲突，一段能直接发出去的话。什么都不缺返回空串。"""
        o = self.order
        head = " · ".join(x for x in (str(o.get("contract_no") or ""), str(o.get("project_name") or "")) if x)
        missing = [r for r in self.items if r.counts_as_missing]
        conflicts = [r for r in self.items if r.status == CONFLICT]
        if not missing and not conflicts:
            return ""
        lines = [f"{head}：还缺下面这几项，麻烦补一下。" if head else "这一单还缺下面这几项，麻烦补一下。"]
        for i, r in enumerate(missing, 1):
            extra = ""
            if r.status == PARTIAL and r.note:
                extra = f"（{r.note}）"
            lines.append(f"{i}. {r.spec.label}{extra}")
        if conflicts:
            lines.append("下面几项几份资料写的不一样，请确认以哪个为准：")
            for r in conflicts:
                parts = "；".join(f"{e.source}写「{e.value}」" for e in r.evidences if e.kind != INFERRED)
                inferred = [e for e in r.evidences if e.kind == INFERRED]
                if inferred:
                    parts += "；" + "；".join(f"按{e.rule}" for e in inferred)
                lines.append(f"- {r.spec.label}：{parts}")
        return "\n".join(lines)

    # ---- 分组（页签用）
    def groups(self) -> list[tuple[str, list]]:
        buckets = {"missing": [], "conflict": [], "inferred": [], "settled": [], "rest": []}
        for r in self.items:
            if r.status == CONFLICT:
                buckets["conflict"].append(r)
            elif r.status == INFERRED:
                buckets["inferred"].append(r)
            elif r.status in SETTLED:
                buckets["settled"].append(r)
            elif r.status in (MISSING, PARTIAL) and r.spec.required:
                buckets["missing"].append(r)
            else:
                buckets["rest"].append(r)
        names = {"missing": "没收到", "conflict": "有冲突", "inferred": "可推断",
                 "settled": "已收到", "rest": "不用问 / 待定 / 可不填"}
        return [(names[k], v) for k, v in buckets.items() if v]


# ---------------------------------------------------------------- 算

def evaluate(conn: sqlite3.Connection, order_id: int, *, files: list | None = None,
             model_evidence: list | None = None, settings: dict | None = None,
             plant: dict | None = None) -> InboxResult | None:
    """一单的结论。订单不在返回 None。

    `model_evidence`：模型读到的证据（第二段由 `facts_store` 取；这里只收，不在这里调模型）。
    `settings` / `plant`：给了就用（测试），不给就现读配置（铁律 4）。
    """
    settings = settings if settings is not None else inbox_settings()
    plant = plant if plant is not None else plant_settings()
    data = evidence.load(conn, order_id, files=files)
    if data is None:
        return None
    result = InboxResult(order_id=int(order_id), order=data.order, files=data.files)
    specs = checklist.load_specs(settings)
    if not specs:
        result.notes.append("收件清单没读到（config/inbox.yaml 与随程序发的模板都没有 items），没法核对")
        return result
    if model_evidence is None:
        from bll.inbox import ai_read, facts_store

        try:
            model_evidence, said = ai_read.model_evidence(conn, data, settings)
        except Exception:  # noqa: BLE001 - 读过的取不出来，就当这一单还没被 AI 读过
            import logging

            logging.getLogger(__name__).exception("收件箱取 AI 读后记录出错")
            model_evidence, said = [], ["AI 读过的内容这次没取出来，下面只有程序自己读出的"]
        result.notes.extend(said)
        where = facts_store.where()
        if where and model_evidence:
            result.notes.append(where)
    found = evidence.collect(data, settings) + list(model_evidence or [])
    found += infer.infer(data, found, settings, plant)
    ans = answers_mod.load(conn, order_id)
    result.items = checklist.resolve(specs, found, ans, settings.get("synonyms") or {},
                                     settings.get("negations") or {})
    result.tally = checklist.tally(result.items)
    result.capability = _judge(data, result.items, plant)
    if result.capability is None:
        result.notes.append("工厂能不能做这次没判成（plant.yaml 可能写坏了），其余照常")
    elif getattr(result.capability, "missing", None):
        # 工厂能力按公司下发（2026-09-29）：没取到时判到的参数一路「还没填」，得说出是没取到，不是厂里没填
        from bll.inbox.config import plant_fetch_said

        said = plant_fetch_said()
        if said:
            result.notes.append(f"工厂能力没从公司服务器取到：{said}")
    return result


def _judge(data, items: list, plant: dict):
    """工厂能不能做：料单逐行 + 整单的异形 / 钻铣 + 加工要求里有没有「先钢化后镀膜」。"""
    from bll.inbox import capability

    # 只认有着落的（收到 / 人工 / 已确认）：原文「提到了打孔」只是可推断，不拿它去判钻铣设备
    values = {r.spec.key: r.values for r in items if r.status in SETTLED}
    shape = "是（附图纸）" in values.get("shape", ())
    drill = "是（附图纸）" in values.get("cnc", ())
    texts = [str(c.get("requirements_text") or "") for c in data.contracts]
    texts += [str(m.get("notes_json") or "") for m in data.lists]
    texts += [str(ln.get("remark") or "") for ln in data.lines]
    texts += [str(s.get("remark_raw") or "") for s in data.sheets]
    try:
        return capability.judge(data.lines, plant, shape=shape, drill=drill,
                                coat_after_temper=capability.coat_after_temper_in(texts, plant))
    except Exception:  # noqa: BLE001 - 能力配置手改坏了不该让整份收件结论出不来
        import logging

        logging.getLogger(__name__).exception("收件箱判工厂能力出错")
        return None


# ---------------------------------------------------------------- 指纹

_FP_CHUNK = 400


def _digest(value) -> str:
    return hashlib.sha1(str(value if value is not None else "").encode("utf-8")).hexdigest()[:12]


def fingerprints(conn: sqlite3.Connection, order_ids, *, extra: str = "") -> tuple[dict[int, str], dict[int, list]]:
    """资源页列着的那些单的指纹，外加每单的文件行（评估时不用再查一遍）。

    指纹 = `evaluate` 读的**每一样**：五路并集下的文件（id、sha256、单据类型）、订单行、合同行（加工要求、
    订货时间、需方、价表）、料单（表尾备注、行数与最大行号）、任务单（业务员、包装、备注、日期）、客户资料、
    收件箱 / 合同 / 订单三种表单草稿的改动时间；`extra` 是调用方加的全局那一截（配置、模型能不能用）。
    2026-09-28 复核：原先只有文件 + 订单改动时间 + 收件箱草稿，重新解析一份合同（加工要求从精磨改成粗磨）、
    补了客户资料，卡片状态都不变，重启之后也还是旧的。
    """
    from bll.store import customer_overview

    ids = sorted({int(i) for i in order_ids or []})
    if not ids:
        return {}, {}
    files = customer_overview.order_file_marks(conn, ids)
    stamps: dict[int, list] = {oid: [] for oid in ids}

    def put(oid, tag, *vals) -> None:
        if oid is not None and int(oid) in stamps:
            stamps[int(oid)].append((tag, _digest("|".join(str(v) for v in vals))))

    for start in range(0, len(ids), _FP_CHUNK):
        chunk = ids[start:start + _FP_CHUNK]
        holes = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT id, updated_at, customer, project_name, order_date FROM orders"
                              f" WHERE id IN ({holes})", chunk):
            put(r["id"], "o", r["updated_at"], r["customer"], r["project_name"], r["order_date"])
        for r in conn.execute(f"SELECT order_id, form_key, updated_at FROM form_drafts"
                              f" WHERE form_key IN (?, ?, ?) AND order_id IN ({holes})",
                              [answers_mod.FORM_KEY, "order", "contract"] + chunk):
            put(r["order_id"], "d", r["form_key"], r["updated_at"])
        for r in conn.execute(f"SELECT order_id, id, file_id, customer, order_date, requirements_text,"
                              f" price_rows_json FROM contracts WHERE order_id IN ({holes})", chunk):
            put(r["order_id"], "c", r["id"], r["file_id"], r["customer"], r["order_date"],
                r["requirements_text"], r["price_rows_json"])
        for r in conn.execute(f"SELECT ml.order_id AS oid, ml.id AS id, ml.notes_json AS notes,"
                              f" ml.project_name AS project, COUNT(l.id) AS n, MAX(l.id) AS last"
                              f" FROM material_lists ml LEFT JOIN material_lines l ON l.material_list_id = ml.id"
                              f" WHERE ml.order_id IN ({holes})"
                              f" GROUP BY ml.order_id, ml.id, ml.notes_json, ml.project_name", chunk):
            put(r["oid"], "m", r["id"], r["notes"], r["project"], r["n"], r["last"])
        for r in conn.execute(f"SELECT order_id, id, salesman, packaging, remark_raw, customer, order_date"
                              f" FROM task_sheets WHERE order_id IN ({holes})", chunk):
            put(r["order_id"], "t", r["id"], r["salesman"], r["packaging"], r["remark_raw"],
                r["customer"], r["order_date"])
        for r in conn.execute(f"SELECT o.id AS oid, c.updated_at AS at, c.phone AS phone, c.mobile AS mobile,"
                              f" c.address AS address, c.tax_no AS tax, c.salesman AS salesman"
                              f" FROM orders o JOIN customers c ON c.name = o.customer WHERE o.id IN ({holes})",
                              chunk):
            put(r["oid"], "u", r["at"], r["phone"], r["mobile"], r["address"], r["tax"], r["salesman"])
    out: dict[int, str] = {}
    for oid in ids:
        payload = {"f": [(int(f["id"]), str(f.get("sha256") or ""), str(f.get("doc_kind") or ""))
                         for f in files.get(oid, [])],
                   "s": sorted(stamps.get(oid, [])), "x": extra}
        out[oid] = hashlib.sha1(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    return out, files


def global_tag(settings: dict, plant: dict, ai_ready: bool) -> str:
    """指纹里全局的那一截：清单 / 能力配置改了、模型从不能用变成能用了（登录之后），都该让每一单重算一遍。"""
    try:
        text = json.dumps([settings, plant], ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        text = ""
    return f"{_digest(text)}|{'ai' if ai_ready else 'noai'}"


__all__ = ["InboxResult", "evaluate", "fingerprints", "LEVEL_BUSY", "LEVEL_MISSING", "LEVEL_CONFLICT",
           "LEVEL_OUTSOURCE", "LEVEL_CONFIRM", "LEVEL_OK", "NOT_NEEDED", "PENDING", "ItemResult"]
