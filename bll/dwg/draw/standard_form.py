"""绘图标准逐项编辑器的判据：摆哪几格、人敲的字怎么读成这一格的值、改一格落不落（2026-12-02，手画图转绘 CAD）。

设置页「绘图标准」那一组（`activity/drawing_standard_panel.py`）一件业务都不做，只摆这里交的东西、把人的改动交回来。
纯函数、零 Qt、不读库。

口径
----
- **控件照字段目录生成**（`standard.FIELDS`）：这里只管「这一格显示成什么字」「人敲的字读成什么值」；
  值对不对**只问 `standard.problems`**——读不成这一格的类型时把人敲的原样交过去，由它说那一句，这里不另写一份判据。
- **改一格**（`set_field`）：新值引出了问题就不落（交回原来那一份与原因），眼前这份标准不变。
  「这一格引出的问题」= 新的一份有、而这一格换成基线的值时没有的那几条——不靠问题句子的开头去认是哪一格
  （「朝向说明」是「朝向说明 字高」的开头）。
- **五金预设**是「名字 → {族, 尺寸}」的一张表，尺寸是一家厂自己的事、程序不替人填（铁律 3）：新加的预设、换了族的预设
  尺寸是空的，要人一格一格填——所以这一组**许有填到一半的样子**，`said` 交回还差什么（`hardware.presets_problem` 的原话），
  存的时候由 `company.save` 拦。单个尺寸本身不对（不是数、小于 0）照样不落。
- 多行文字（朝向说明、彩釉说明）：编辑框里一行一条；一条要分几行写的，行与行之间用「/」隔开
  （同 `schemas.sketch.SketchSpec.front` 的写法）。
- 导入的文件要是一份合法的标准才收（坏的逐条说，一格都不收）；导出就是 `standard.dumps`。
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path

from bll.dwg.draw import company, hardware, standard
from bll.dwg.draw.standard import Field
from bll.numfmt import fmt_num, parse_num

#: 一条分几行写时，行与行之间的记号（显示时两边各留一个空格）
LINE_SEP = "/"
#: 新加的预设缺省叫什么（后面接序号）
NEW_PRESET = "预设"
#: 导入的文件最大多少字节（一份标准几千字；再大就不是它）
MAX_FILE_BYTES = 2 * 1024 * 1024

CLOSED = "已关掉"
NO_SUCH_FIELD = "没有这一格。"
NO_SUCH_PRESET = "五金预设里没有「{name}」。"
PRESET_TAKEN = "五金预设里已经有「{name}」。"
FILE_TOO_BIG = "这份文件太大，读不成绘图标准。"
FILE_UNREADABLE = "这份文件读不出来：{why}"
FILE_BAD = "这份文件里的标准有 {n} 处不对，没有导入：{what}。"
EXPORT_FAILED = "没写成：{why}"
EXPORTED = "已导出到 {path}。"
IMPORTED = "已读进「{name}」，还没保存。"
NEW_MADE = "已新建一份，还没保存。"

HISTORY_COLUMNS = ("版本", "状态", "名称", "时间", "交的人")
LIVE_NOW = "现在生效"

#: 只为借 `hardware.presets_problem` 核名字与个数的一行（它先核名字、再核这一行）
_OK_ROW = {"family": "slot", "params": {"w": 1.0, "depth": 1.0}}


@dataclass(frozen=True)
class Edit:
    """改一下的结果。`changed` 为假时 `std` 就是交进来的那一份、`said` 是没落的原因；
    为真时 `said` 是空的（五金预设那一组：还差什么）。"""

    std: dict
    said: str = ""
    changed: bool = False


# ---------------------------------------------------------------- 摆哪几格

def groups() -> tuple[str, ...]:
    """左边那一列的分组（先后照 `standard.GROUPS`）。"""
    return tuple(standard.GROUPS)


def fields_of(group: str) -> list[Field]:
    """这一组的字段（五金预设那一格不在里面：它是一张表，另摆）。"""
    return [f for f in standard.FIELDS if f.group == group and f.kind != "hardware"]


def is_hardware_group(group: str) -> bool:
    return any(f.group == group and f.kind == "hardware" for f in standard.FIELDS)


@dataclass(frozen=True)
class Block:
    """编辑器里的一块。`heads` 空 = 一格一行（`rows` 只有一行、一格，名字就是这一格的名字）；
    不空 = 一张小表：`heads` 是各列的名字，`rows` 每行是（行名, 这一行的几格）。"""

    heads: tuple[str, ...]
    rows: tuple[tuple[str, tuple[Field, ...]], ...]


def blocks_of(group: str) -> list[Block]:
    """这一组怎么摆。名字写成「甲 乙」的几格，连着几行的「乙」都一样（「玻璃线 图层 / 颜色 / 线宽」「水切线 图层 / …」）
    就并成一张小表——行是「甲」、列是「乙」；别的一格一行。"""
    runs: list[tuple[str, list[tuple[str, Field]]]] = []
    for f in fields_of(group):
        head, _sep, tail = f.label.partition(" ")
        if tail and runs and runs[-1][0] == head and runs[-1][1][0][0]:
            runs[-1][1].append((tail, f))
        else:
            runs.append((head, [(tail, f)]))
    out: list[Block] = []
    i = 0
    while i < len(runs):
        tails = tuple(t for t, _f in runs[i][1])
        j = i
        if len(tails) >= 2:
            while j < len(runs) and tuple(t for t, _f in runs[j][1]) == tails:
                j += 1
        if j - i >= 2:
            out.append(Block(tails, tuple((runs[k][0], tuple(f for _t, f in runs[k][1])) for k in range(i, j))))
            i = j
            continue
        out.extend(Block((), ((f.label, (f,)),)) for _t, f in runs[i][1])
        i += 1
    return out


def choices_of(f: Field) -> list[tuple[object, str]]:
    """下拉里摆什么：(键, 名字)。线宽是那几档，显示成毫米数。"""
    if f.kind == "lw":
        return [(lw, lw_text(lw)) for lw in standard.LINEWEIGHTS]
    if f.kind == "choice":
        return [(k, zh) for k, zh in f.choices]
    return []


def lw_text(lw) -> str:
    """线宽（百分之一毫米）显示成毫米数：40 → 「0.40」。"""
    try:
        return f"{int(lw) / 100:.2f}"
    except (TypeError, ValueError):
        return ""


def lines_text(value) -> str:
    """多行文字那一格 → 编辑框里的字：一行一条，一条里的几行用「 / 」接。"""
    out = []
    for row in value if isinstance(value, list) else []:
        parts = row if isinstance(row, (list, tuple)) else [row]
        out.append(f" {LINE_SEP} ".join(str(s) for s in parts))
    return "\n".join(out)


def shown(std: dict, f: Field):
    """这一格现在的值显示成什么：勾选框交真假，下拉交键，别的交一段字。"""
    value = standard.get(std, f.path)
    if f.kind == "bool":
        return bool(value) if isinstance(value, bool) else False
    if f.kind in ("lw", "choice"):
        return value
    if f.kind in ("num", "int", "color"):
        if isinstance(value, bool):
            return ""
        return fmt_num(value) if isinstance(value, (int, float)) else str(value or "")
    if f.kind == "lines":
        return lines_text(value)
    return "" if value is None else str(value)


# ---------------------------------------------------------------- 人敲的字 → 这一格的值

def _lines(raw) -> list:
    out: list = []
    for line in str(raw or "").replace("\r", "").split("\n"):
        parts = [p.strip() for p in line.split(LINE_SEP) if p.strip()]
        if not parts:
            continue
        out.append(parts[0] if len(parts) == 1 else parts)
    return out


def parse(f: Field, raw):
    """人敲的（或勾的、选的）→ 这一格的值。读不成这种类型时**原样交回**，由 `standard.problems` 说那一句。"""
    if f.kind == "bool":
        return raw
    if f.kind == "choice":
        for key, zh in f.choices:
            if raw == key or (isinstance(raw, str) and raw.strip() == zh and zh):
                return key
        return raw
    if f.kind == "lw":
        if isinstance(raw, str):
            num = parse_num(raw)
            if num is None:
                return raw
            # 敲的是毫米数（0.40）就换成百分之一毫米；敲的本来就是那几档里的整数就照它
            return int(round(num)) if num.is_integer() and int(num) in standard.LINEWEIGHTS else int(round(num * 100))
        return raw
    if f.kind in ("num", "int", "color"):
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, int):
            return raw
        num = parse_num(raw)
        if num is None:
            return raw if isinstance(raw, str) else str(raw)
        if f.kind == "num":
            return num
        return int(num) if num.is_integer() else num
    if f.kind == "lines":
        return _lines(raw)
    return str(raw if raw is not None else "").strip()


def _same(a, b) -> bool:
    if isinstance(a, bool) != isinstance(b, bool):
        return False
    return a == b


def caused(std: dict, path: str, value) -> str:
    """把这一格改成 `value` 引出来的头一个问题（人话，不带句号）；没有回空串。

    比的是「这一格换成新值」与「这一格换成基线的值」两份各自的问题清单：新的一份多出来的才算这一格的。"""
    after = standard.problems(standard.put(std, path, value))
    if not after:
        return ""
    base = set(standard.problems(standard.put(std, path, copy.deepcopy(standard.get(standard.BASELINE, path)))))
    for why in after:
        if why not in base:
            return why
    return ""


def set_field(std: dict, path: str, raw) -> Edit:
    """改一格。值不对就不落：交回原来那一份与原因。"""
    f = standard.field(path)
    if f is None or f.kind == "hardware":
        return Edit(std, NO_SUCH_FIELD)
    value = parse(f, raw)
    if _same(standard.get(std, path), value):
        return Edit(std)
    why = caused(std, path, value)
    if why:
        return Edit(std, f"{why}。")
    return Edit(standard.put(std, path, copy.deepcopy(value)), "", True)


# ---------------------------------------------------------------- 五金预设

def family_choices() -> list[tuple[str, str]]:
    return [(fam.key, fam.zh) for fam in hardware.FAMILIES.values()]


def presets(std: dict) -> dict:
    got = standard.get(std, "hardware")
    return got if isinstance(got, dict) else {}


def preset_names(std: dict) -> list[str]:
    return [str(k) for k in presets(std)]


def preset_family(std: dict, name: str) -> str:
    row = presets(std).get(name)
    return str(row.get("family") or "") if isinstance(row, dict) else ""


def param_rows(std: dict, name: str) -> list[tuple[str, str, str]]:
    """这个预设的每个尺寸：(参数名, 中文名, 现在的值——没填是空串)。认不出族的回空。"""
    row = presets(std).get(name)
    fam = hardware.FAMILIES.get(str(row.get("family") or "")) if isinstance(row, dict) else None
    if fam is None:
        return []
    params = row.get("params") if isinstance(row.get("params"), dict) else {}
    out = []
    for key, zh in fam.params:
        v = params.get(key)
        out.append((key, zh, fmt_num(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else ""))
    return out


def hardware_said(std: dict) -> str:
    """五金预设那一组现在还差什么（一句，带句号）；不差回空串。"""
    why = hardware.presets_problem(presets(std))
    return f"{why}。" if why else ""


def _with_presets(std: dict, table: dict) -> Edit:
    new = standard.put(std, "hardware", table)
    return Edit(new, hardware_said(new), True)


def _names_problem(names) -> str:
    """名字与个数对不对（借 `hardware.presets_problem`：它先核个数与名字）。"""
    return hardware.presets_problem({n: _OK_ROW for n in names})


def add_preset(std: dict, name: str = "") -> tuple[Edit, str]:
    """加一个预设：族先取第一种、尺寸全空着等人填。返回 (结果, 新预设的名字)。不给名字就叫「预设 N」。"""
    table = dict(presets(std))
    name = str(name or "").strip()
    if not name:
        k = len(table) + 1
        while f"{NEW_PRESET} {k}" in table:
            k += 1
        name = f"{NEW_PRESET} {k}"
    if name in table:
        return Edit(std, PRESET_TAKEN.format(name=name)), ""
    why = _names_problem([*table, name])
    if why:
        return Edit(std, f"{why}。"), ""
    table[name] = {"family": family_choices()[0][0], "params": {}}
    return _with_presets(std, table), name


def remove_preset(std: dict, name: str) -> Edit:
    table = dict(presets(std))
    if name not in table:
        return Edit(std, NO_SUCH_PRESET.format(name=name))
    del table[name]
    return _with_presets(std, table)


def rename_preset(std: dict, old: str, new: str) -> Edit:
    """改名（先后不变）。空的、重名的、太长的不落。"""
    table = presets(std)
    new = str(new or "").strip()
    if old not in table:
        return Edit(std, NO_SUCH_PRESET.format(name=old))
    if new == old:
        return Edit(std)
    if new in table:
        return Edit(std, PRESET_TAKEN.format(name=new))
    why = _names_problem([new])
    if why:
        return Edit(std, f"{why}。")
    return _with_presets(std, {(new if k == old else k): copy.deepcopy(v) for k, v in table.items()})


def set_family(std: dict, name: str, family: str) -> Edit:
    """换一种五金：尺寸按新的那一种重置成空的（两种的尺寸不是一回事，不照搬）。"""
    table = presets(std)
    if name not in table:
        return Edit(std, NO_SUCH_PRESET.format(name=name))
    if family not in hardware.FAMILIES:
        return Edit(std, hardware.presets_problem({name: {"family": family}}) + "。")
    if preset_family(std, name) == family:
        return Edit(std)
    new = {k: copy.deepcopy(v) for k, v in table.items()}
    new[name] = {"family": family, "params": {}}
    return _with_presets(std, new)


def set_param(std: dict, name: str, key: str, raw) -> Edit:
    """改一个尺寸。空着 = 没填（把这一格拿掉）；不是数、小于 0 的不落。"""
    table = presets(std)
    row = table.get(name)
    fam = hardware.FAMILIES.get(str(row.get("family") or "")) if isinstance(row, dict) else None
    if fam is None:
        return Edit(std, NO_SUCH_PRESET.format(name=name))
    zh = dict(fam.params).get(key)
    if zh is None:
        return Edit(std, NO_SUCH_FIELD)
    params = dict(row.get("params") or {}) if isinstance(row.get("params"), dict) else {}
    text = str(raw if raw is not None else "").strip()
    if not text:
        if key not in params:
            return Edit(std)
        params.pop(key)
    else:
        num = parse_num(text)
        # 单看这一个数对不对：借 `hardware.params_problem` 的那两句（读不成数的按「要是大于 0 的数」说）
        one = hardware.Family("", fam.zh, fam.where, ((key, zh),))
        why = hardware.params_problem(one, {key: num if num is not None else -1.0})
        if why:
            return Edit(std, f"五金预设「{name}」：{why}。")
        if _same(params.get(key), num):
            return Edit(std)
        params[key] = num
    new = {k: copy.deepcopy(v) for k, v in table.items()}
    new[name] = {"family": fam.key, "params": params}
    return _with_presets(std, new)


# ---------------------------------------------------------------- 新建、导入、导出

def new_standard(which: str = "in") -> dict:
    """从中性基线起一份。对外那一份从公共格式起（`public_format`，2026-12-13），带上本厂对内标准里的说法与五金预设、
    本厂资料里的厂名（都没有就只是公共格式本身）。"""
    if which != "out":
        return standard.merged({})
    from bll import company as factory
    from bll.dwg.draw import company
    from bll.dwg.draw.public_format import public_standard

    return public_standard(company.active(which="in"), factory.value_of("name"))


def load_text(text: str) -> tuple[dict | None, str]:
    """文件里的字 → (标准, 没收的原因)。要是一份合法的标准才收。"""
    std, bad = standard.loads(text)
    if std is None:
        return None, "；".join(bad) + "。"
    if bad:
        return None, FILE_BAD.format(n=len(bad), what="；".join(bad[:6]))
    return std, ""


def load_file(path) -> tuple[dict | None, str]:
    """从文件读一份标准（JSON / YAML；带 BOM 的、GBK 存的也认）。"""
    from bll.errtext import said

    target = Path(str(path))
    try:
        if target.stat().st_size > MAX_FILE_BYTES:
            return None, FILE_TOO_BIG
        data = target.read_bytes()
    except OSError as exc:
        return None, FILE_UNREADABLE.format(why=said(exc))
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("gbk", errors="replace")
    return load_text(text)


def export_name(std: dict) -> str:
    """导出时缺省的文件名。"""
    name = "".join(c for c in str(standard.get(std, "name") or "").strip() if c not in '\\/:*?"<>|\r\n\t')
    return f"绘图标准-{name}.json" if name else "绘图标准.json"


def save_file(std: dict, path) -> tuple[bool, str]:
    """导出成 JSON 文件。返回 (成没成, 那一句)。"""
    from bll.errtext import said

    target = Path(str(path))
    try:
        target.write_text(standard.dumps(std), encoding="utf-8")
    except OSError as exc:
        return False, EXPORT_FAILED.format(why=said(exc))
    return True, EXPORTED.format(path=target)


def same(a: dict | None, b: dict | None) -> bool:
    """两份标准内容一样不一样（按内容指纹）。"""
    if a is None or b is None:
        return a is b
    return standard.fingerprint(a) == standard.fingerprint(b)


# ---------------------------------------------------------------- 设置页上那几行数据、历史

def state_rows(state) -> list[tuple[str, str]]:
    """上半那几行数据（`company.State` → [(名字, 值)]）：现用的是哪一版、谁交的、什么时候；有没有等审的改法。"""
    if state.live is not None:
        live = "　".join(s for s in (state.name, f"第 {state.live_no} 版" if state.live_no else "",
                                    str(state.live_by or ""), str(state.live_at or "")) if s)
    else:
        live = CLOSED if state.closed else company.NOT_SET
    rows = [("现用标准", live or company.NOT_SET)]
    if state.pending is not None:
        name = str((state.pending or {}).get("name") or "").strip()
        rows.append(("待确认", "　".join(s for s in (name, str(state.pending_by or ""), str(state.pending_at or ""))
                                     if s) or "有一份"))
    return rows


@dataclass(frozen=True)
class HistoryRow:
    version_id: int
    cells: tuple[str, ...]
    can_rollback: bool


def history_rows(versions, live_version_id, *, review: bool) -> list[HistoryRow]:
    """历史窗里的每一行（新的在上）。生效过、又不是现在生效的那一版能回滚（要「审核确认」）。"""
    from bll.rules.model import DECISION_ZH

    out = []
    for v in sorted(versions or [], key=lambda x: (x.no, x.id or 0), reverse=True):
        live = live_version_id is not None and v.id == live_version_id
        state = LIVE_NOW if live else DECISION_ZH.get(v.decision, str(v.decision or ""))
        name = str((v.params or {}).get("name") or "").strip()
        who = v.created_by or v.decided_by or ""
        when = v.decided_at or v.created_at or ""
        out.append(HistoryRow(int(v.id), (f"第 {v.no} 版", state, name, str(when), str(who)),
                              bool(review and not live and v.decision in ("confirmed", "superseded"))))
    return out
