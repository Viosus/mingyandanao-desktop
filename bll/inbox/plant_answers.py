# -*- coding: utf-8 -*-
"""「填设备参数」问卷的答案：记在公司知识的一页里，工艺审核读它（2026-11-15）。

由来
----
用户：「ai引导填设备参数的工作是要做的，只是现在根本不知道有哪些参数是要问客户要的」→ 先做了联网调查
（`docs/设备参数调研/reports/玻璃深加工厂设备参数调研.md`），用户对报告的拍板：**问卷答案存知识页**；估计值就是估计值
（精确数字没那么重要，照常判）；软上限每台设备都有；超出 3C 证书范围判要确认；订单上不记外协（厂里有外协专用单）。

答案记在哪、为什么另起一页
-----------------------
记在公司共享的一页「本厂设备参数（问卷记下的）」（slug `plant-questionnaire`），**不往《设备与加工能力》那一页里改**：
知识页一改就整页退回「待确认」（`store.update_page`），往那一页里写一个数会让它整页失效到有人审核为止；另起一页，
答案还没确认时工艺审核照旧按那一页判。两页说的不一样时**以问卷这一页为准**（页首一句写明，给人和模型看）。

写法是规整的「名字：值」（`render`）：一台设备一行（「- 平钢化炉：有；最大长边：22000；能做半钢化：能」），设备以外的
一格一行（「- 单片最大重量：3800 公斤」「- 3C 证书：有」），没有的设备并成一行「- 厂里没有：水刀、数码打印」。
读回来用同一个解析器（`plant_parse.parse(slots=)` 认「名字：值」），**写出去什么读回来什么**（测试逐格往返）。
这一页的值由程序从人的回答写出、读回，不经模型——工艺审核把它**直接盖在**知识库读出的参数表上，不走逐组复核
（`process_review.overlay`）；复核是为了防程序把散文读错，规整写法用不着。

权限照公司知识的口径：第一次新建这一页人人可（没有「审核确认」的存成待确认）；改这一页要「维护知识库」；
有「审核确认」的存完当场确认、马上生效，没有的等审核。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import logging
import re
import unicodedata

_log = logging.getLogger(__name__)

SLUG = "plant-questionnaire"
TITLE = "本厂设备参数（问卷记下的）"
#: 页首那一句（给人和按产品判的模型看）；不提任何设备名，免得被当成设备那一行
HEAD = "这一页由明言AI「填设备参数」照厂里的回答记下，尺寸单位毫米；和别的知识页写的不一样时以这一页为准。"
#: 参数清空的说法（这一格不算答过，照「还没填」）
_CLEAR_WORDS = ("清掉", "清空", "删掉", "不知道", "不确定", "说不清", "没填", "未提供", "还没填")
_YES = ("能", "是", "有", "可以", "行", "会", "yes", "true", "y")
_NO = ("不能", "否", "没有", "无", "不行", "不可以", "做不了", "不会", "不是", "no", "false", "n")
NUM = r"\d+(?:\.\d+)?"
#: 一格的值换成表上的单位（毫米 / 公斤 / 平方米）：(单位写法, 乘几, 只对哪种单位的格)
_UNIT_RULES = (
    (("毫米", "mm"), 1, "mm"),
    (("厘米", "公分", "cm"), 10, "mm"),
    (("米", "m"), 1000, "mm"),
    (("公斤", "千克", "kg"), 1, "kg"),
    (("吨", "t"), 1000, "kg"),
    (("平方米", "平米", "㎡", "m2", "m²"), 1, "㎡"),
)
REMOVE = object()


def slots() -> list:
    """参数表（工艺审核那一份骨架：`process_review.catalog`）。"""
    from bll.inbox import process_review

    return process_review.catalog()


def is_answer_page(page) -> bool:
    return (str(getattr(page, "slug", "") or "") == SLUG and not str(getattr(page, "owner", "") or "")
            and str(getattr(page, "kind", "") or "") != "rule")


# ---------------------------------------------------------------- 值

def _num_text(v) -> str:
    from bll.numfmt import fmt_num

    return fmt_num(float(v), None) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def coerce(slot, raw):
    """人（模型转述）给的一格值 → 表上的值。回 (值, 说不通时的原因)；值是 `REMOVE` = 这一格清掉（照还没填）。

    数接受带单位：毫米 / 厘米 / 米、公斤 / 吨、平方米，换成这一格的单位；「不限」照收；负数不收。
    是 / 否接受能 / 不能、有 / 没有、可以 / 不行这些说法。列表接受「3、4、6」或一串数。"""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return REMOVE, ""
    if isinstance(raw, str) and unicodedata.normalize("NFKC", raw).strip() in _CLEAR_WORDS:
        return REMOVE, ""
    kind = getattr(slot, "kind", "number")
    title = getattr(slot, "title", "")
    if kind == "flag":
        if isinstance(raw, bool):
            return raw, ""
        text = unicodedata.normalize("NFKC", str(raw)).strip().lower().rstrip("。.!！")
        if text in _NO:
            return False, ""
        if text in _YES:
            return True, ""
        return None, f"{title}只能答能 / 不能（有 / 没有），收到的是「{raw}」"
    if isinstance(raw, str) and unicodedata.normalize("NFKC", raw).strip().startswith(("不限", "无限制", "不限制")):
        if kind == "list":
            return None, f"{title}要一串数，收到的是「{raw}」"
        return "不限", ""
    if kind == "list":
        items = raw if isinstance(raw, list) else re.findall(NUM, unicodedata.normalize("NFKC", str(raw)))
        out = []
        for item in items:
            got, why = _number(slot, item)
            if why:
                return None, why
            out.append(got)
        if not out:
            return None, f"{title}要一串数，收到的是「{raw}」"
        return sorted(set(out)), ""
    return _number(slot, raw)


#: 估计值的说法（2026-11-15 用户拍板「估计值就是估计值，说明精确数字没那么重要」）：数前后带着这些照收那个数。
#: 2026-11-16 真跑撞到：「大概 15 平方米」原先被当成「要一个数」拒掉，模型只好去掉「大概」再交一次、人多点一张确认卡
_ESTIMATE_HEAD = ("大概是", "大约是", "差不多是", "估计是", "应该是", "大概", "大约", "差不多", "估计", "约", "大致")
_ESTIMATE_TAIL = ("左右吧", "左右", "上下", "吧", "的样子", "那样")
#: 照着问法答的界限说法（「5 毫米及以下算薄玻璃」「超过 18 米以上要确认」）：这一格本来就是那条界，照收那个数。
#: 2026-11-16 第二遍真跑撞到：「5毫米及以下」原先被当成单位对不上拒掉
_BOUND_TAIL = ("及以下", "及以上", "以下", "以上", "以内", "之内")


def _strip_estimate(text: str) -> str:
    """数前后的「大概」「左右」这类估计词去掉（只去头尾那几个说法，数与单位一个字不动）。"""
    for head in _ESTIMATE_HEAD:
        if text.startswith(head):
            text = text[len(head):].lstrip()
            break
    text = text.rstrip("。.!！")
    for tails in (_ESTIMATE_TAIL, _BOUND_TAIL):
        for tail in tails:
            if text.endswith(tail):
                text = text[: -len(tail)].rstrip()
                break
    return text


def _number(slot, raw):
    title = getattr(slot, "title", "")
    unit = getattr(slot, "unit", "")
    if isinstance(raw, bool):
        return None, f"{title}要一个数，收到的是「{raw}」"
    if isinstance(raw, (int, float)):
        value = float(raw)
    else:
        text = _strip_estimate(unicodedata.normalize("NFKC", str(raw)).strip().replace(",", ""))
        m = re.match(rf"^({NUM})\s*(.*?)\s*$", text)
        if not m:
            return None, f"{title}要一个数，收到的是「{raw}」"
        value = float(m.group(1))
        said = m.group(2).lower().rstrip("。.")
        if said:
            rule = next((r for r in _UNIT_RULES if said in r[0]), None)
            if rule is None or rule[2] != unit:
                return None, f"{title}的单位是{unit or '个数'}，收到的是「{raw}」"
            value *= rule[1]
    if value < 0:
        return None, f"{title}不能是负数"
    return (int(value) if value == int(value) else round(value, 4)), ""


def shown(slot, value) -> str:
    """一格的值写成人看的样子（页上、确认卡上、工具结果里同一种写法）。"""
    if value is None:
        return "还没填"
    if isinstance(value, bool):
        title = str(getattr(slot, "title", "") or "")
        if "有没有" in title or "证书" in title or str(getattr(slot, "path", "")).endswith(".present"):
            return "有" if value else "没有"
        if "是不是" in title:
            return "是" if value else "否"
        return "能" if value else "不能"
    if isinstance(value, list):
        return "、".join(_num_text(v) for v in value)
    if value == "不限":
        return "不限"
    unit = {"kg": " 公斤", "㎡": " ㎡"}.get(getattr(slot, "unit", ""), "")
    return _num_text(value) + unit


# ---------------------------------------------------------------- 写出、读回

def _device_of(path: str) -> str:
    parts = path.split(".")
    return parts[1] if parts[:1] == ["equipment"] and len(parts) >= 2 else ""


def render(values: dict, table: list | None = None) -> str:
    """答案 → 页面正文（规整的「名字：值」，`read` 原样读回）。`values`：{path: 值}，只写这里面有的格。"""
    from bll.inbox import process_review

    table = table if table is not None else slots()
    plant = process_review.template_plant()
    names = {k: str((v or {}).get("name") or k) for k, v in (plant.get("equipment") or {}).items() if isinstance(v, dict)}
    lines = [HEAD]
    absent: list[str] = []
    by_dev: dict[str, list[str]] = {}
    order: list[str] = []
    for slot in table:
        if slot.path not in values:
            continue
        dev = _device_of(slot.path)
        if not dev:
            continue
        if dev not in order:
            order.append(dev)
        if slot.path.endswith(".present"):
            if values[slot.path] is False:
                absent.append(names.get(dev, dev))
            continue
        by_dev.setdefault(dev, []).append(f"{slot.label}：{shown(slot, values[slot.path])}")
    for dev in order:
        if names.get(dev, dev) in absent:
            continue
        lines.append(f"- {names.get(dev, dev)}：" + "；".join(["有"] + by_dev.get(dev, [])))
    if absent:
        lines.append("- 厂里没有：" + "、".join(absent))
    for slot in table:
        if slot.path in values and not _device_of(slot.path):
            lines.append(f"- {slot.label}：{shown(slot, values[slot.path])}")
    return "\n".join(lines)


def read(body: str, table: list | None = None) -> tuple[dict, dict]:
    """页面正文 → ({path: 值}, {path: 出自哪一句})。"""
    from bll.inbox import plant_parse

    table = table if table is not None else slots()
    parsed = plant_parse.parse(body or "", [s.path for s in table], slots=table)
    values = dict(parsed.values)
    # 设备那一行写了「有」才算有这台设备：解析器见到设备那一行就记「有」，这里就是那一句（不另造）
    return values, dict(parsed.quotes)


# ---------------------------------------------------------------- 取、存

def effective(pages, table: list | None = None) -> tuple[dict, dict, str]:
    """已经生效的答案（公司共享、已确认的那一页）：({path: 值}, {path: 原句}, 版本)。没有那一页回 ({}, {}, "")。"""
    for page in pages or []:
        if is_answer_page(page) and str(getattr(page, "status", "") or "") == "confirmed":
            values, quotes = read(str(getattr(page, "body", "") or ""), table)
            version = f"{getattr(page, 'id', '')}|{getattr(page, 'updated_at', '')}|{len(str(page.body or ''))}"
            return values, quotes, version
    return {}, {}, ""


def latest(conn):
    """这一页在公司库里的那一行（不论确认没有；没有回 None）与它的 ({path: 值})。查不成抛出去由调用方说原因。"""
    from bll.knowledge import store

    page, said = store.find_by_slug(conn, "", SLUG)
    if said:
        raise RuntimeError(said)
    if page is None:
        return None, {}
    values, _quotes = read(page.body)
    return page, values


def _says_clear(raw) -> bool:
    """人明说要清掉（「清掉」「删掉」这类），不是「不知道」「没填」——后者问卷里本来没有就不用说什么。"""
    text = unicodedata.normalize("NFKC", str(raw or "")).strip()
    return text in ("清掉", "清空", "删掉")


def merge(current: dict, answers, table: list | None = None) -> tuple[dict, list, list]:
    """把这一批回答并进现有的答案。回 (并完的, 改了哪几格 [(slot, 原值, 新值)], 说不通的几句)。

    设备答了「没有」：它的参数一起清掉（没有这台设备就不问它的参数）；答了某台设备的参数而「有没有」还空着：记成有。"""
    table = table if table is not None else slots()
    by_path = {s.path: s for s in table}
    out = dict(current)
    changes: list = []
    problems: list = []
    for item in answers or []:
        if not isinstance(item, dict):
            problems.append("有一项不是「path + value」")
            continue
        path = str(item.get("path") or "").strip()
        slot = by_path.get(path)
        if slot is None:
            problems.append(f"「{path or '（空）'}」不在设备参数表里")
            continue
        value, why = coerce(slot, item.get("value"))
        if why:
            problems.append(why)
            continue
        old = out.get(path)
        if value is REMOVE:
            if path in out:
                out.pop(path)
                changes.append((slot, old, None))
            elif _says_clear(item.get("value")):
                # 要清的那一格问卷里本来就没记（现在的值多半来自别的知识页）：照实说，别回「和已经记下的一样」
                # （2026-11-16 真跑：人说知识库里那个数不对，模型交「清掉」，原先回的是「没有改动」那一句）
                problems.append(f"{getattr(slot, 'title', path)}问卷里本来就没记，没有清")
            continue
        if old != value:
            out[path] = value
            changes.append((slot, old, value))
    for slot, _old, new in list(changes):
        dev = _device_of(slot.path)
        if not dev:
            continue
        present = f"equipment.{dev}.present"
        if slot.path == present and new is False:
            for path in [p for p in out if _device_of(p) == dev and p != present]:
                changes.append((by_path[path], out.pop(path), None))
        elif slot.path != present and new is not None and present not in out and present in by_path:
            out[present] = True
            changes.append((by_path[present], None, True))
    return out, changes, problems


def change_lines(changes) -> list[str]:
    return [f"{slot.title}：{shown(slot, old)} 改成 {shown(slot, new)}" if old is not None
            else f"{slot.title}：{shown(slot, new)}" for slot, old, new in changes]


def save(conn, answers, *, updated_by: str = "") -> tuple[bool, str]:
    """记下这一批回答（写公司库那一页）。回 (成没成, 一句话)。"""
    from bll.auth import caps
    from bll.knowledge import store
    from bll.knowledge.model import Page

    table = slots()
    try:
        row, current = latest(conn)
    except Exception as exc:  # noqa: BLE001
        from bll.errtext import said

        return False, f"没记下：{said(exc)}"
    merged, changes, problems = merge(current, answers, table)
    bad = "；".join(problems)
    if not changes:
        return False, (f"没有记：{bad}。" if bad else "这几项和已经记下的一样，没有改动。")
    body = render(merged, table)
    page = Page(slug=SLUG, title=TITLE, body=body, kind="doc", feature="any", priority=2, owner="", status="confirmed")
    if row is None:
        ok, said = store.add_page(conn, page, updated_by=updated_by)
        page_id = page.db_id
    else:
        ok, said = store.update_page(conn, int(row.db_id), page, updated_by=updated_by)
        page_id = row.db_id
    if not ok:
        return False, said
    live = False
    if page_id is not None and caps.has(caps.KB_REVIEW):
        live, _said = store.confirm_now(conn, int(page_id), updated_by=updated_by)
    done = "、".join(change_lines(changes))
    tail = "已生效。" if live else "等有「审核确认」的人确认之后生效（之前照知识库原来写的判）。"
    out = f"已记进公司知识「{TITLE}」：{done}。{tail}"
    if bad:
        out += f"另有没记的：{bad}。"
    return True, out


__all__ = ["SLUG", "TITLE", "HEAD", "REMOVE", "slots", "is_answer_page", "coerce", "shown", "render", "read",
           "effective", "latest", "merge", "change_lines", "save"]
