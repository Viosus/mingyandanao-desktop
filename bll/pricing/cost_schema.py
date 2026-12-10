"""成本模型价表有哪几类格子、每一类有哪几格（2026-12-03 工厂自己在设置里加新的一格）。

用户 2026-12-03：「工厂不能自己改不了各种价格」。原先已有的格子能改价、能导调价单，但**新的一档 / 新的一类加不了**
（16A 中空、带料 SGP……只能靠我写种子文件 `config/cost_model.yaml` 导入），新公司第一次建成本模型也一样。
这里是「加一格」那扇窗（电脑版 `ui/widgets/cost_cell_dialog.py`、网页版设置页同一份）用的目录：
每一类（`charge`）叫什么、单位、有哪几格可填、每一格叫什么、是数还是字；**认法本身（算价时哪一类怎么用）在
`bll/quote_core/cost.py` / `fees.py`，这里只是把它们认的键摆成表单**——加了算法不认的类或键等于没加，所以只列算法认的。

纯标准库、零 Qt。
"""

from __future__ import annotations

#: 每一格的名字
KEY_ZH = {
    "glass": "玻璃", "thickness_mm": "厚度mm", "thickness_min": "厚度下限mm", "thickness_max": "厚度上限mm",
    "supplier": "厂家", "length_min_m": "长边下限（米）", "length_max_m": "长边上限（米）",
    "length_min_mm": "长边下限mm", "length_max_mm": "长边上限mm", "width_min_m": "短边下限（米）",
    "width_max_m": "短边上限（米）", "add_ton": "另加（元/吨）", "coat": "镀膜", "origin": "产地",
    "film_mm": "胶片厚度mm", "spacer_mm": "间隔条mm", "gas": "气体", "direction": "弯向", "where": "打在哪",
    "dia_min_mm": "孔径下限mm", "dia_max_mm": "孔径上限mm", "kind": "种类", "polished": "抛光（1 是 0 否）",
    "r_min_mm": "半径下限mm", "r_max_mm": "半径上限mm", "removed": "除膜（1 是 0 否）", "sides": "几面",
    "shape": "形状", "long_add_mm": "长边加mm", "short_add_mm": "短边加mm", "sheets": "胶片几张（1 单层 2 双层）",
}
#: 是数的那几格（别的是字）
NUMERIC = frozenset({"thickness_mm", "thickness_min", "thickness_max", "length_min_m", "length_max_m",
                     "length_min_mm", "length_max_mm", "width_min_m", "width_max_m", "add_ton", "film_mm",
                     "spacer_mm", "dia_min_mm", "dia_max_mm", "polished", "r_min_mm", "r_max_mm", "removed",
                     "sides", "long_add_mm", "short_add_mm", "sheets"})
#: 字的那几格可以挑的几种（价表里已有的也会摆进下拉，这里是缺省的几种）
SUGGEST = {
    "glass": ("白玻", "超白"), "coat": ("单银", "双银", "三银"), "origin": ("国产", "进口"), "gas": ("Ar",),
    "direction": ("正弯", "反弯"), "where": ("单片", "中空"), "kind": ("常规", "双孔", "合页"),
    "shape": ("圆形", "三角形", "平行四边形", "直梯", "梯形", "异形"),
}
_L_M = ("length_min_m", "length_max_m")
_L_MM = ("length_min_mm", "length_max_mm")

#: 每一类：(名字, 单位, 有哪几格)。单位码同 `bll/pricing/books.UNIT_ZH`
CHARGES = {
    "raw_glass": ("原片价", "per_ton", ("glass", "thickness_mm", "supplier")),
    "raw_float": ("原片长度上浮", "percent", ("thickness_min",) + _L_M + ("add_ton", "supplier")),
    "coating": ("镀膜", "per_m2", ("coat", "thickness_min", "thickness_max") + _L_MM),
    "coating_far": ("远厂镀膜", "per_m2", ("coat", "supplier", "thickness_mm") + _L_MM),
    "pvb": ("PVB 胶片", "per_layer_m2", _L_M),
    "sgp": ("SGP 胶片", "per_m2", ("origin", "film_mm") + _L_M + ("width_min_m", "width_max_m")),
    "supplied_sgp": ("带料 SGP 胶片", "per_m2", ("origin", "film_mm") + _L_M + ("width_min_m", "width_max_m")),
    "insulate": ("中空", "per_m2", ("spacer_mm",) + _L_M),
    "insulate_gas": ("中空充气", "per_m2", ("gas",)),
    "insulate_warm": ("中空暖边", "per_m2", ("origin",)),
    "insulate_bent": ("弯钢中空上浮", "per_m2", _L_M),
    "sealant_import": ("进口结构胶", "per_m2", ()),
    "homogenize": ("均质", "per_mm_m2", _L_M),
    "fire": ("防火", "per_m2", ("thickness_mm",) + _L_M),
    "bend": ("弯钢", "per_mm_m2", ("glass", "direction") + _L_M),
    "vacuum": ("抽真空", "per_m2", ()),
    "supplied_temper": ("带料钢化", "per_m2", ("glass", "thickness_mm")),
    "supplied_laminate": ("带料夹胶（PVB）", "per_layer_m2", ()),
    "bend_arc": ("调弧费", "per_arc", ()),
    "hole": ("打孔", "per_hole", ("where", "dia_min_mm", "dia_max_mm")),
    "hole_polished": ("孔内抛光", "per_hole", ("where", "dia_min_mm", "dia_max_mm")),
    "clamp": ("门夹", "per_clamp", ("kind",)),
    "corner": ("倒圆角", "per_corner", ("polished", "r_min_mm", "r_max_mm")),
    "bevel_edge": ("八字边", "per_m", _L_M),
    "angle_edge": ("角度切边", "per_m", _L_M),
    "fly_black": ("飞边涂黑", "per_cm_m", ("removed",)),
    "frame": ("粘副框", "per_m", _L_M),
    "film": ("覆膜", "per_m2", ("sides",) + _L_M),
    "shape_allowance": ("异形计费加量", "mm", ("shape", "long_add_mm", "short_add_mm")),
    # 胶片拼接（2026-12-04 用户：有一条边超过 2400mm 胶片要拼接加钱，分单层 / 双层；按片收、每一层胶片各收一份）
    "film_splice": ("胶片拼接", "per_piece", ("sheets",)),
}

#: 2026-12-04 起算价不读的几类：原片、PVB、SGP、暖边、进口结构胶改由流动价格表按品牌取价（`bll/quote_core/brands.py`），
#: 利润系数表改成报价框。格子留在库里给还没升级的电脑用，「加工费」表不摆、「加一格」不给选。
RETIRED = frozenset({"raw_glass", "pvb", "sgp", "insulate_warm", "sealant_import"})
#: 流动价格表那两种行（不在「加工费」里摆）
MATERIAL_CHARGES = frozenset({"mat_cat", "mat_price"})


def shown_in_fees(charge: str) -> bool:
    """这一类在「价目表」→「加工费」那张表里摆不摆。"""
    return charge not in RETIRED and charge not in MATERIAL_CHARGES


def charge_zh(charge: str) -> str:
    got = CHARGES.get(str(charge or ""))
    return got[0] if got else str(charge or "")


def keys_of(charge: str) -> tuple[str, ...]:
    got = CHARGES.get(str(charge or ""))
    return got[2] if got else ()


def unit_of(charge: str) -> str:
    got = CHARGES.get(str(charge or ""))
    return got[1] if got else "per_m2"


def charge_list() -> list[tuple[str, str]]:
    """加一格那扇窗「哪一类」下拉：(码, 名字)，照这里的先后（不再读的几类不给选）。"""
    return [(c, v[0]) for c, v in CHARGES.items() if c not in RETIRED]


def suggestions(charge: str, key: str, cells: list[dict] | None = None) -> list[str]:
    """一格字的下拉：缺省那几种 + 价表里这一类已经写过的（照出现先后、不重复）。"""
    out = list(SUGGEST.get(key, ()))
    for c in cells or []:
        if c.get("charge") == charge and c.get(key) not in (None, ""):
            v = str(c[key])
            if v not in out:
                out.append(v)
    return out
