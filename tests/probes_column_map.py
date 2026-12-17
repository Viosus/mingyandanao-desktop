"""测试里替模型回答「哪一列是什么」「哪一行是什么」（`bll/formats/column_map.ask_model` 的替身，2026-12-15）。

全套测试零联网：`tests/conftest.py` 的 `_never_call_the_real_model` 把 `column_map.ask_model` 换成这里的 `answer`。
两问都答（照提示词认是哪一问）：
- 认表（`column_map.COLUMNS_PROMPT`）：照提示词里摆出来的每张工作表前几行，粗认表头那一行（或上下两行合起来）里编号、宽、高、
  数量……各在哪一列，交回 `{"tables": [...]}`；
- 认行（`table_rows.ROWS_PROMPT`，第三笔）：照每一行打头的几个字粗认分组、小计、合计、附加计费（借 `extra_rows.read_fee_row`）、
  定金余款、备注、技术要求、合同抬头、尺寸档、没写全宽高的玻璃，交回 `{"items": [...]}`。
**只给测试用**：认法是几个粗词（原先程序里那几套词表的样子），产品里哪一列、哪一行是什么只问模型。
要测别的回答（认错、没认出、问不成）的用例自己再打桩。
"""

from __future__ import annotations

import re

from bll.numfmt import size_pair

_SHEET_RE = re.compile(r"^【工作表 (.*)】$")
_ROW_RE = re.compile(r"^(\d+) \| ?(.*)$")
_WS_RE = re.compile(r"[\s　]+")
#: 宽 / 高表头写着米：「宽度/M」「高(m)」「宽（米）」（认表那一问的 `size_unit`，2026-12-18）
_METERS_RE = re.compile(r"(?:[/（(]\s*[Mm]\s*[)）]?|[（(/]\s*米\s*[)）]?)$")
#: 认行那一问每张表的抬头：表头在第几行（续表没有）、各列是什么
_ROWS_HEAD_RE = re.compile(r"^【工作表 (.*?)】(?:表头在第 (\d+) 行|这张没有表头，各列同「.*?」|这张没有玻璃明细表)（(.*)）$")
_ZH_ROLE = {"宽×高": "size", "高×宽": "size", "编号": "glass_no", "标识": "mark", "序号": "seq", "宽": "width_mm", "高": "height_mm", "数量": "qty",
            "配置": "product_config", "单片面积": "piece_area_m2", "面积": "total_area_m2", "单价": "unit_price",
            "金额": "amount", "图号": "drawing_no", "副框图号": "frame_drawing_no", "半径": "radius_mm", "备注": "remark"}


def _sheets(prompt: str) -> list[tuple[str, list[list[str]]]]:
    out: list[tuple[str, list[list[str]]]] = []
    for line in prompt.splitlines():
        m = _SHEET_RE.match(line.strip())
        if m:
            out.append((m.group(1), []))
            continue
        r = _ROW_RE.match(line)
        if r and out:
            out[-1][1].append(r.group(2).split(" | ") if r.group(2) else [])
    return out


def _compact(text: str) -> str:
    return _WS_RE.sub("", text or "")


# ---------------------------------------------------------------- 认表

def _role(cell: str) -> str:
    c = _compact(cell)
    if not c:
        return ""
    if c == "序号":
        return "seq"
    if c == "标识":
        return "mark"
    if "副框" in c:
        return "frame_drawing_no"
    if "图号" in c or "加工图" in c or "图纸编号" in c:
        return "drawing_no"
    if "半径" in c:
        return "" if re.search(r"[角孔]", c) else "radius_mm"
    if "面积" in c or c.startswith("平方"):
        return "piece_area_m2" if any(w in c for w in ("单件", "单片", "单块", "单个", "单樘")) else "total_area_m2"
    if c.startswith(("客户价", "客户单价")):
        return ""                        # 合同价、客户价并排：取合同价（10-19 用户 5A）
    if c.startswith(("实际价", "实际单价")):
        return "unit_price_alt"          # 合同价、实际价并排：取合同价（组10）；没有合同价才用它
    if "单价" in c or c.startswith("合同价"):
        return "unit_price"
    if c.startswith("金额") or c in ("总价", "总金额"):
        return "amount"
    if "备注" in c or "加工要求" in c or "工艺要求" in c:
        return "remark"
    if any(w in c for w in ("配置", "产品名称", "玻璃名称", "规格型号", "品名", "玻璃种类", "玻璃类型")):
        return "product_config"
    if "宽" in c and "高" in c:
        return "size"                    # 「规格(宽×高)」：宽高写在同一格
    if "弧长" in c or "宽" in c:         # 弯玻璃的宽 = 外面那一面的弧长
        return "width_mm"
    if "高" in c:
        return "height_mm"
    if re.search(r"数量|片数|块数|件数|樘数", c) or c == "数":
        return "qty"
    if "编号" in c or c in ("位置", "标签", "使用部位", "安装部位", "使用位置", "安装位置", "窗号", "门窗号"):   # 光秃秃的「部位」写的是玻璃类别
        return "glass_no"
    return ""


def _columns(cells: list[str]) -> dict:
    cols: dict = {}
    for cell in cells:
        role = _role(cell)
        if not role:
            continue
        if role == "total_area_m2" and role in cols and ("总" in cell or "合计" in cell):
            cols[role] = cell.strip()     # 「面积」「总面积」都有：认写明了总的那一列
        if role in ("width_mm", "height_mm", "size") and _METERS_RE.search(_compact(cell)):
            cols["size_unit"] = "米"
        if role in ("width_mm", "height_mm") and role in cols:
            had = cols[role] if isinstance(cols[role], list) else [cols[role]]
            cols[role] = had + [cell.strip()]     # 「宽1」「宽2」：写成一串
            continue
        if role == "glass_no" and role in cols:
            continue                      # 「编号」与「位置」都有：编号那一列
        if role == "size":
            c = _compact(cell)
            cols["size_order"] = "宽高" if c.index("宽") < c.index("高") else "高宽"
        cols.setdefault(role, cell.strip())
    alt = cols.pop("unit_price_alt", None)
    if alt and "unit_price" not in cols:
        cols["unit_price"] = alt
    if "glass_no" not in cols and "seq" in cols:
        cols["glass_no"] = cols.pop("seq")    # 没有编号、没有位置：序号就是编号
    if "height_mm" not in cols:
        long = next((c.strip() for c in cells if "长" in _compact(c) and not _role(c)), "")
        if long:
            cols["height_mm"] = long      # 只写「长」没写高的，长就是高
    return cols


def _merged(top: list[str], bottom: list[str]) -> list[str]:
    n = max(len(top), len(bottom))
    return [(bottom[i] if i < len(bottom) and bottom[i].strip() else (top[i] if i < len(top) else ""))
            for i in range(n)]


def _enough(cols: dict) -> bool:
    """编号 + 宽 + 高；没有编号列的，宽高（或写在同一格的那一列）+ 数量也算（「序号 | 玻璃名称 | 规格(宽×高) | 块数」）。"""
    sized = ("width_mm" in cols and "height_mm" in cols) or "size" in cols
    return sized and ("glass_no" in cols or ("qty" in cols and "size" in cols))


def _table(name: str, rows: list[list[str]]) -> dict | None:
    for i, row in enumerate(rows):
        cols = _columns(row)
        if _enough(cols):
            return {"sheet": name, "header_row": i + 1, "columns": cols}
        if i + 1 < len(rows):
            cols = _columns(_merged(row, rows[i + 1]))
            if _enough(cols):
                return {"sheet": name, "header_row": i + 1, "columns": cols}
    return None


# ---------------------------------------------------------------- 认行

def _col_index(text: str) -> int | None:
    from bll.formats.table_rows import col_index

    return col_index(text)


def _letter(ci: int) -> str:
    from bll.formats.table_rows import col_letter

    return col_letter(ci)


def _row_cells(text: str) -> dict[int, str]:
    out: dict[int, str] = {}
    for part in (text.split(" | ") if text else []):
        col, _sep, value = part.partition("=")
        ci = _col_index(col)
        if ci is not None and value.strip():
            out[ci] = value.strip()
    return out


def _row_sheets(prompt: str) -> list[tuple[str, int, dict[str, list[int]], list[tuple[int, dict[int, str]]]]]:
    out = []
    for line in prompt.splitlines():
        m = _ROWS_HEAD_RE.match(line.strip())
        if m:
            cols: dict[str, list[int]] = {}
            for part in m.group(3).split("，"):
                zh, _sep, col = part.partition("=")
                ci = _col_index(col)
                if zh in _ZH_ROLE and ci is not None:
                    cols.setdefault(_ZH_ROLE[zh], []).append(ci)
            out.append((m.group(1), int(m.group(2) or 0), cols, []))
            continue
        r = _ROW_RE.match(line)
        if r and out:
            out[-1][3].append((int(r.group(1)), _row_cells(r.group(2))))
    return out


def _is_num(text: str | None) -> bool:
    """同程序认一片玻璃的那几格（`numfmt.mark_num`：数后面可以跟抄字写进括号里的记号「1（√）」）。"""
    from bll.numfmt import mark_num

    return bool(text) and mark_num(text) is not None


def _first(cols: dict, role: str) -> int | None:
    got = cols.get(role) or []
    return got[0] if got else None


def _sized(cells: dict, cols: dict) -> tuple[bool, bool]:
    if any(size_pair(cells.get(c) or "") is not None for c in cols.get("size", [])):
        return True, True                     # 宽高写在同一格（「1200×800」）
    return (any(_is_num(cells.get(c)) for c in cols.get("width_mm", [])),
            any(_is_num(cells.get(c)) for c in cols.get("height_mm", [])))


_FIELD_LEADS = (("供方", "supplier"), ("需方", "customer"), ("客户名称", "customer"), ("订货单位", "customer"),
                ("购货单位", "customer"), ("定作方", "customer"), ("甲方", "customer"), ("客户", "customer"),
                ("订货时间", "order_date"), ("订货日期", "order_date"), ("签订日期", "order_date"),
                ("交货时间", "delivery_date"), ("交货日期", "delivery_date"), ("提货方式", "pickup_method"),
                ("加工要求", "requirements"))
#: 抄字里写着括号记号「（划掉）」「（这一行被划掉）」（`ai_convert.HANDWRITTEN_MARKS`）或「作废」的行：模型认成不做了
_CANCELLED_RE = re.compile(r"[（(][^（）()]{0,12}划掉[^（）()]{0,12}[)）]|作废")
_PROJECT_RE = re.compile(r"项目名称[：:]\s*(\S+)")
#: 没写全宽高的玻璃那一格不收的样子（原先 `unsized_rows` 那一段的粗样子）
_NOT_UNSIZED_WORDS = ("合计", "小计", "总计", "共计", "汇总", "总数", "总片数", "运费", "单价", "金额", "定金", "订金", "余款",
                      "备注", "电话", "地址", "日期", "签字", "盖章", "制单", "审核", "批准", "以内", "具体尺寸", "见明细", "见料单")
_NOT_UNSIZED_NO = (re.compile(r"^\d+(?:\.\d+)?(?!号$)(?!(?:[上下左右前后内外中]|[东南西北][侧边面]?)$)[一-龥]{1,2}$"),
                   re.compile(r"^\d+#(?:楼|栋|座|单元)$"), re.compile(r"^-?(?:地下|[Bb])?\d+(?:[Ff]|层)$"),
                   re.compile(r"^第\d+"), re.compile(r"^(?:备片|备用|备品|样片|样品)"),
                   re.compile(r"\d+(?:\.\d+)?(?:个|块|片|米|件|套|根|张)"))


def _fields(name: str, r: int, cells: dict, seen: set, items: list) -> None:
    for c, t in sorted(cells.items()):
        k = _compact(t)
        for lead, kind in _FIELD_LEADS:
            if (k.startswith(lead) and kind not in seen
                    and not (kind in ("supplier", "customer") and "单位" in k and "单位" not in lead)):
                seen.add(kind)
                at = c
                if kind == "pickup_method" and "√" not in t:      # 打了勾的那一项在右边另一格
                    at = next((x for x in sorted(cells) if x > c and "√" in cells[x]), c)
                items.append({"sheet": name, "row": r, "kind": kind, "cell": _letter(at)})
        m = _PROJECT_RE.search(t)
        if m and "project_name" not in seen:
            seen.add("project_name")
            items.append({"sheet": name, "row": r, "kind": "project_name",
                          "cell": {"cell": _letter(c), "text": m.group(1).strip()}})


def _payment(name: str, r: int, cells: dict, items: list) -> bool:
    if not any(w in _compact(t) for t in cells.values() for w in ("定金", "订金")):
        return False
    want = ""
    for c, t in sorted(cells.items()):
        k = _compact(t)
        tail = re.split(r"[：:]", t, maxsplit=1)[-1].strip() if re.search(r"[：:]", t) else ""
        if any(w in k for w in ("定金", "订金")):
            want = "deposit"
        elif any(w in k for w in ("结算", "余款", "余额")):
            want = "balance"
        if want and (_is_num(t) or _is_num(tail)):
            items.append({"sheet": name, "row": r, "kind": want, "cell": _letter(c)})
            want = ""
    return True


def _fee(name: str, r: int, cells: dict, cols: dict, items: list) -> bool:
    from bll.parsers.extra_rows import read_fee_row

    first_c = min(cells)
    price_c, amount_c, qty_c = _first(cols, "unit_price"), _first(cols, "amount"), _first(cols, "qty")
    price_text = cells.get(price_c, "") if price_c is not None else ""
    price_num = price_text if _is_num(price_text) else None
    amount = cells.get(amount_c) if amount_c is not None and _is_num(cells.get(amount_c)) else None
    qty = cells.get(qty_c) if qty_c is not None and _is_num(cells.get(qty_c)) else None
    area_c = _first(cols, "total_area_m2") or _first(cols, "piece_area_m2")
    area = cells.get(area_c) if area_c is not None and _is_num(cells.get(area_c)) else None
    names = [first_c] + [c for c in (_first(cols, "glass_no"), _first(cols, "product_config")) if c is not None]
    for c in names:
        text = cells.get(c, "")
        if not text or _is_num(text):
            continue
        got = read_fee_row(text, price_text="" if price_num else price_text, amount=float(amount) if amount else None,
                           strict=True)
        if got is None:
            got = read_fee_row(text, price_text="" if price_num else price_text,
                               amount=float(amount) if amount else None, qty=float(qty) if qty else None,
                               area=float(area) if area else None,
                               unit_price=float(price_num) if price_num else None, strict=False)
        if got is None:
            continue
        item = {"sheet": name, "row": r, "kind": "fee", "name": _letter(c)}
        q = re.search(r"共计?\s*(\d+(?:\.\d+)?\s*(?:延米|平方米|[一-龥])?)", text) or \
            re.search(r"(\d+(?:\.\d+)?\s*(?:延米|个|只|套|块|片|根|处|箱|米|件))$", text)
        if q:
            item["qty"] = {"cell": _letter(c), "text": q.group(1)}
        elif qty is not None:
            item["qty"] = _letter(qty_c)
        if price_text:
            item["unit_price"] = _letter(price_c)
        if amount is not None:
            item["amount"] = _letter(amount_c)
        items.append(item)
        return True
    return False


def _unsized(cells: dict, cols: dict, *, sized_both: bool) -> bool:
    no_c = _first(cols, "mark") if _first(cols, "mark") is not None and cells.get(_first(cols, "mark")) else \
        _first(cols, "glass_no")
    no = _compact(cells.get(no_c, "")) if no_c is not None else ""
    if not no or not re.search(r"\d", no) or ":" in no or "：" in no or no.startswith("注"):
        return False
    if any(p.search(no) for p in _NOT_UNSIZED_NO):
        return False
    sides = cols.get("width_mm", []) + cols.get("height_mm", [])
    if any(size_pair(cells.get(c) or "") is not None for c in sides):
        return True                      # 抄字把「宽 × 高」并进了一格：是一片玻璃，宽高没照列写
    text = "".join(_compact(t) for c, t in cells.items() if c not in cols.get("width_mm", []) + cols.get("height_mm", []))
    if any(w in text for w in _NOT_UNSIZED_WORDS):
        return False
    if any("元" in t and "/" in t for t in cells.values()):
        return False                     # 单价写「300元/个」：一笔附加计费
    qty_c = _first(cols, "qty")
    qty = cells.get(qty_c) if qty_c is not None else None
    if _is_num(qty):
        return float(qty) >= 1 and float(qty).is_integer()
    return sized_both and not qty


#: 「这份是什么单据」粗认：标题写着「…合同」或抬头写着「供方」的算合同，别的算料单
_CONTRACT_TITLE_RE = re.compile(r"(?:加工承揽|购销|销售|加工)?合同$")


def _doc(sheets) -> str:
    for _name, _header, _cols, rows in sheets:
        for _r, cells in rows[:8]:
            for t in cells.values():
                k = _compact(t)
                if _CONTRACT_TITLE_RE.search(k) or (k.startswith("供方") and "单位" not in k):
                    return "合同"
    return "料单"


#: 分组行打头的几个字（写在表头上面的也是：组7 下料单截图「玻璃配置：…」）
_GROUP_LEADS = ("产品名称", "玻璃配置：", "玻璃配置:")


def _rows_answer(prompt: str) -> dict:
    items: list[dict] = []
    sheets = _row_sheets(prompt)
    for name, header, cols, rows in sheets:
        seen: set = set()
        done = grouped = False
        for r, cells in rows:
            if not cells:
                continue
            _fields(name, r, cells, seen, items)
            first_c = min(cells)
            first = _compact(cells[first_c])
            if header and r <= header and not (r < header and first.startswith(_GROUP_LEADS)):
                _payment(name, r, cells, items)
                continue
            w_ok, h_ok = _sized(cells, cols)
            clean = w_ok and h_ok
            if any(_CANCELLED_RE.search(t) for t in cells.values()):
                items.append({"sheet": name, "row": r, "kind": "cancelled"})
                continue
            if first.startswith("技术要求"):
                items.append({"sheet": name, "row": r, "kind": "end"})
                done = True
                continue
            if first.startswith(_GROUP_LEADS):
                text = cells[first_c]
                tail = re.split(r"[：:]", text, maxsplit=1)[-1].strip() if re.search(r"[：:]", text) else ""
                if tail:
                    ref = {"cell": _letter(first_c), "text": tail}
                else:
                    right = next((c for c in sorted(cells) if c > first_c), None)
                    ref = _letter(right) if right is not None else None
                if ref is not None:
                    items.append({"sheet": name, "row": r, "kind": "group", "config": ref})
                grouped = True
                continue
            if any(w in _compact(t) for t in cells.values() for w in ("定金", "订金")) \
                    and _payment(name, r, cells, items):      # 「合计金额 | 2300 | 预付订金 | 1000 | 应付余额 | 1300」
                continue
            if first.startswith("小计") or first == "总计" or first.startswith(("合计", "总计")):
                kind = "subtotal" if first.startswith("小计") else "total"
                item: dict = {"sheet": name, "row": r, "kind": kind}
                for c, t in sorted(cells.items()):
                    k = _compact(t)
                    if k.startswith("单价") and re.search(r"\d", k):
                        item["unit_price"] = _letter(c)
                    elif re.match(r"^(金额|总额|总金额)[：:]?\d", k) or (k.startswith("合计:") and re.search(r"\d", k)):
                        if kind == "total" and re.match(r"^(总额|总金额)", k):
                            item["amount"] = _letter(c)            # 总计行取连附费在内的那个总数
                        else:
                            item.setdefault("amount", _letter(c))  # 小计行「金额:… | 附费:… | 总额:…」取这一组的金额
                    elif kind == "total" and re.match(r"^(附费|附加费)[：:]?\d", k):   # 小计行上的同一笔不重列
                        items.append({"sheet": name, "row": r, "kind": "fee",
                                      "name": {"cell": _letter(c), "text": re.match(r"^(附费|附加费)", k).group(1)},
                                      "amount": _letter(c)})
                shifted = any(_is_num(cells.get(c)) for c in [*cols.get("width_mm", []), *cols.get("height_mm", [])])
                if kind == "total" and not shifted:   # 数挪到宽高那几列底下的（组2 合同）不照列认，只认带名字的格
                    for key, role in (("qty", "qty"), ("area", "total_area_m2"), ("area", "piece_area_m2"),
                                      ("amount", "amount")):
                        c = _first(cols, role)
                        if key not in item and c is not None and _is_num(cells.get(c)):
                            item[key] = _letter(c)
                if kind == "total":
                    done = True
                items.append(item)
                continue
            if _payment(name, r, cells, items):
                continue
            if first.startswith(("注", "备注")):
                kind = "terms" if first.startswith("备注") and re.search(r"\d", first) else "note"
                items.append({"sheet": name, "row": r, "kind": kind, "cell": _letter(first_c)})
                continue
            if clean and not done:
                continue                  # 一片玻璃：不列
            if not clean and not done and grouped:
                price_c = _first(cols, "unit_price")
                if price_c is not None and _is_num(cells.get(price_c)) and not _is_num(cells[first_c]) \
                        and first_c not in cols.get("unit_price", []) \
                        and re.search(r"以内|以上|以下|米|[mM]", cells[first_c]):     # 「3米以内」这种档
                    items.append({"sheet": name, "row": r, "kind": "tier", "label": _letter(first_c)})
                    continue
            if not clean and not done and _fee(name, r, cells, cols, items):
                continue
            if _unsized(cells, cols, sized_both=w_ok and h_ok):
                items.append({"sheet": name, "row": r, "kind": "unsized"})
                continue
            if done or not clean:
                items.append({"sheet": name, "row": r, "kind": "skip"})   # 模型会把不是一片玻璃的每一行都列出来
    return {"doc": _doc(sheets), "items": items}


def answer(prompt: str) -> dict:
    """认表那一问交回 `{"tables": [...]}`（没有像逐片明细的表交空的）；认行那一问交回 `{"items": [...]}`。"""
    if "不是一片玻璃" in prompt:
        return _rows_answer(prompt)
    tables = [t for name, rows in _sheets(prompt) if (t := _table(name, rows)) is not None]
    return {"tables": tables}


def read(path, **kw):
    """测试里照产品那条路读一份 Excel 料单（`column_map.read_material`，表头、行由上面的替身认），交 MaterialList；
    没读成交一份空的（同原先 `parse_material_list` 读不出时的形状）。`kw` 照传（`with_unsized`、`all_fees`、`conn`……）。
    问法缺省就是这里的 `answer`（模块级 fixture 比 conftest 换替身那一步先跑，不能指望那一步）。"""
    from bll.formats import column_map
    from schemas.order import MaterialList

    kw.setdefault("ask", answer)
    kw.setdefault("ask_rows", answer)
    got = column_map.read_material(path, **kw)
    return got.ml if got.ml is not None else MaterialList(source_file=str(path))


def read_contract(path, **kw):
    """测试里照产品那条路读一份合同 Excel（`xls_contract.parse_contract`，表头、行由上面的替身认）。"""
    from bll.parsers.xls_contract import parse_contract

    kw.setdefault("ask", answer)
    kw.setdefault("ask_rows", answer)
    return parse_contract(str(path), **kw)
