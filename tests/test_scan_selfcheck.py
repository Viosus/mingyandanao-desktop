"""手绘/拍照料单的确定性自检（纯 bll，零 LLM）。

用户 2026-08-28 的原话：「可否施加硬约束，写一个检查逻辑的 prompt 或者脚本，
让它自己检查错误」。这套测试就是那些硬约束的规格。

**每一条断言都构造一个「AI 会犯的错」，然后要求自检抓住它**。
「挡不住什么」那两条反过来——诚实地记录**它挡不住什么**（把 1200 抄成 1300 这类自洽的错），
免得下一个人以为有了自检就可以不人工核对了。

2026-10-04 起末尾那一组锁「面积容差分两条路」：Excel 逐格读出来的行（verbatim）与核对规则
area-formula 同一句判据、同一组容差，逐个例子比着两边的结论；视觉识别 / 手写的行照旧宽松
（相对容差 `scan.area_relative_tol` 进了配置，代码层同值缺省）。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.parsers.scan_selfcheck import selfcheck  # noqa: E402
from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


def _row(index: int, *, total: bool = False, **cells) -> ScanRow:
    row = ScanRow(index=index, is_total=total)
    for key, value in cells.items():
        row.cells[key] = ScanCell(key=key, raw=str(value))
    return row


def _table(*rows) -> ScanTable:
    return ScanTable(source_path="手绘料单.jpg", rows=list(rows))


def _good_row(index=0, **override) -> ScanRow:
    """一行算得平的数据：1000×2000 = 2㎡/片 × 3 片 = 6㎡。"""
    data = {"glass_no": f"BL-{index + 101}", "product_config": "6厚钢化",
            "width_mm": "1000", "height_mm": "2000", "qty": "3",
            "piece_area_m2": "2", "total_area_m2": "6"}
    data.update({k: str(v) for k, v in override.items()})
    return _row(index, **data)


# ---------------------------------------------------------------- 护栏本身

def test_confidence_is_never_high():
    """模型自报的置信度不可信——结构上就不给 high 这个取值。"""
    cell = ScanCell(key="width_mm", raw="1000")
    assert cell.confidence in ("low", "medium")
    assert cell.needs_review is True


def test_clean_rows_still_need_review():
    """**算得平不等于对**。自检过了的行仍然要人逐格核对。"""
    table = selfcheck(_table(_good_row()))
    assert table.problem_rows == []
    row = table.detail_rows[0]
    assert all(c.needs_review for c in row.cells.values())
    # 2026-10-15：那句「仍需逐格对着原图核对——识别结果不能直接入库」的提醒连同 summary_text 删了（闸门照旧）
    assert not hasattr(table, "summary_text")


def test_problem_rows_are_never_selected():
    """有问题的行默认不勾选——不勾选就不入库。"""
    table = selfcheck(_table(_good_row(0, width_mm="abc")))
    row = table.detail_rows[0]
    assert row.issues
    assert row.selected is False
    row.selected = True
    row.sync_selection()
    assert row.selected is False        # 强行勾也会被打回


# ---------------------------------------------------------------- 格式

def test_non_numeric_size_is_caught():
    table = selfcheck(_table(_good_row(0, width_mm="一千")))
    assert any("不是纯数字" in t for t in table.detail_rows[0].issues)


def test_missing_size_is_caught():
    table = selfcheck(_table(_good_row(0, width_mm="")))
    assert any("没读出来" in t for t in table.detail_rows[0].issues)


def test_non_integer_qty_is_caught():
    for bad in ("2.5", "-3", "0"):
        table = selfcheck(_table(_good_row(0, qty=bad)))
        assert any("正整数" in t or "不是数字" in t
                   for t in table.detail_rows[0].issues), bad


# ---------------------------------------------------------------- 量纲

def test_centimeters_mistaken_for_millimeters():
    """手写单上「120」有时是 cm。给的提示要具体到这个怀疑，不是笼统的「超范围」。"""
    table = selfcheck(_table(_good_row(0, width_mm="12", piece_area_m2="0.024",
                                       total_area_m2="0.072")))
    issues = " ".join(table.detail_rows[0].issues)
    assert "单位可疑" in issues
    assert "cm" not in issues, "2026-10-15：后面那句猜测「是不是把 cm 当 mm 读了？」删了（不留提醒）"


def test_out_of_range_size_is_caught():
    table = selfcheck(_table(_good_row(0, width_mm="9000", piece_area_m2="18",
                                       total_area_m2="54")))
    assert any("超过常见上限" in t for t in table.detail_rows[0].issues)

    table = selfcheck(_table(_good_row(0, width_mm="50", piece_area_m2="0.1",
                                       total_area_m2="0.3")))
    assert any("小于常见下限" in t or "单位可疑" in t
               for t in table.detail_rows[0].issues)


# ---------------------------------------------------------------- 算术

def test_piece_area_mismatch_is_caught():
    """AI 把面积看串行——最常见的错之一。"""
    table = selfcheck(_table(_good_row(0, piece_area_m2="3")))   # 应当是 2
    issues = " ".join(table.detail_rows[0].issues)
    assert "单件面积对不上" in issues and "2.0000" in issues


def test_total_area_mismatch_is_caught():
    table = selfcheck(_table(_good_row(0, total_area_m2="9")))   # 应当是 6
    assert any("总面积对不上" in t for t in table.detail_rows[0].issues)


def test_total_verified_from_size_when_piece_area_absent():
    """图上没写单件面积时，用宽高×数量照样能验总面积。"""
    row = _good_row(0)
    row.cells.pop("piece_area_m2")
    row.cells["total_area_m2"] = ScanCell("total_area_m2", raw="7")
    table = selfcheck(_table(row))
    assert any("总面积对不上" in t for t in table.detail_rows[0].issues)


def test_correct_arithmetic_passes():
    table = selfcheck(_table(_good_row()))
    assert table.detail_rows[0].issues == []


# ---------------------------------------------------------------- 唯一性

def test_duplicate_glass_no_is_caught():
    """AI 抄重了一行——手绘单上编号连着写很容易看串。"""
    a = _good_row(0, glass_no="BL-101")
    b = _good_row(1, glass_no="BL-101")
    table = selfcheck(_table(a, b))
    assert any("重复" in t for t in table.detail_rows[1].issues)


def test_missing_glass_no_is_caught():
    table = selfcheck(_table(_good_row(0, glass_no="")))
    assert any("玻璃编号没读出来" in t for t in table.detail_rows[0].issues)


# ---------------------------------------------------------------- 合计对账

def test_total_row_catches_a_wrong_detail_line():
    """**最有效的一条**：手写单几乎都写总数，抄错单行立刻暴露。"""
    rows = [_good_row(i) for i in range(3)]           # 每行 6㎡，共 18
    # 第 2 行的总面积被抄成 8（且它自身算术也对不上，这里只看合计那条）
    rows[1].cells["total_area_m2"] = ScanCell("total_area_m2", raw="8")
    total = _row(3, total=True, total_area_m2="18", qty="9")

    table = selfcheck(_table(*rows, total))
    assert any("合计面积对不上" in t for t in table.issues)
    joined = " ".join(table.issues)
    assert "20.00" in joined and "18" in joined
    assert "某一行抄错了或漏了一行" not in joined, "2026-10-15：那句猜测删了，只说对不上多少"


def test_total_row_catches_a_dropped_line():
    """AI 漏抄了一行——合计对不上就露馅。"""
    rows = [_good_row(i) for i in range(2)]           # 只抄到 2 行 = 12㎡
    total = _row(2, total=True, total_area_m2="18")   # 原单是 3 行 18㎡
    table = selfcheck(_table(*rows, total))
    assert any("合计面积对不上" in t for t in table.issues)


def test_total_qty_mismatch_is_caught():
    rows = [_good_row(i) for i in range(3)]           # 9 片
    total = _row(3, total=True, total_area_m2="18", qty="12")
    table = selfcheck(_table(*rows, total))
    assert any("合计数量对不上" in t for t in table.issues)


def test_matching_total_passes():
    rows = [_good_row(i) for i in range(3)]
    total = _row(3, total=True, total_area_m2="18", qty="9")
    table = selfcheck(_table(*rows, total))
    assert table.issues == []


def test_unreadable_detail_blocks_reconciliation_honestly():
    """有行读不出总面积时如实说没法对账，**不拿剩下的凑一个合计**。"""
    rows = [_good_row(i) for i in range(3)]
    rows[1].cells["total_area_m2"] = ScanCell("total_area_m2", raw="")
    total = _row(3, total=True, total_area_m2="18")
    table = selfcheck(_table(*rows, total))
    assert any("没法跟合计对账" in t for t in table.issues)
    assert not any("合计面积对不上" in t for t in table.issues)


# ---------------------------------------------------------------- 枚举与库内

def test_odd_thickness_is_flagged():
    table = selfcheck(_table(_good_row(0, product_config="7厚钢化")))
    assert any("不在常见档位" in t for t in table.detail_rows[0].issues)


def test_thickness_options_are_quoted_as_configured(monkeypatch):
    """档位照配置原样写（2026-10-04）：原先 `str(int(档位))`，配一个 2.28（夹胶片）就被说成「2」。"""
    import bll.parsers.scan_selfcheck as sc

    monkeypatch.setattr(sc, "load_check_rules", lambda: {"scan": {"thickness_options": [5, 6, 2.28]}})
    issues = " ".join(selfcheck(_table(_good_row(0, product_config="7厚钢化"))).detail_rows[0].issues)
    assert "（5/6/2.28）" in issues, issues


def test_unknown_config_is_flagged_against_db(tmp_path):
    """库里查无此名 = 高度可疑（那个编造的公司名就是这么露馅的）。"""
    conn = db_mod.connect(str(tmp_path / "t.db"))
    conn.execute("INSERT INTO material_lists(id, project_name) VALUES(1,'x')")
    conn.execute(
        "INSERT INTO material_lines(material_list_id, glass_no, product_config)"
        " VALUES(1, 'BL-1', '6超白（双银Low-E）+12Ar+6超白（单银Low-E）+12Ar+6钢化双中空玻璃')")
    conn.commit()

    # 库里有的配置（换个写法）→ 不报
    known = _good_row(0, product_config="6mm超白双银Low-E钢化+12Ar（结）+"
                                        "6mm超白Low-E钢化+12Ar（结）+6mm超白钢化")
    table = selfcheck(_table(known), conn=conn)
    assert not any("库里没见过" in t for t in table.detail_rows[0].issues)

    # 库里没有的 → 报可疑，但措辞是「没见过」不是「错了」
    unknown = _good_row(0, product_config="19厚彩虹色魔法玻璃")
    table = selfcheck(_table(unknown), conn=conn)
    issues = " ".join(table.detail_rows[0].issues)
    assert "库里没见过" in issues
    assert "可能是新配置" not in issues and "请对着原件确认" not in issues   # 2026-10-15：只说没见过，不留提醒
    conn.close()


def test_empty_db_skips_the_comparison(tmp_path):
    conn = db_mod.connect(str(tmp_path / "empty.db"))
    table = selfcheck(_table(_good_row()), conn=conn)
    assert not any("库里没见过" in t for t in table.detail_rows[0].issues)
    conn.close()


# ---------------------------------------------------------------- 报告

def test_report_points_at_the_suspicious_rows():
    """产出不是「全部待核」，而是把注意力引到可疑的行上。

    2026-10-04 第五波合并那一笔：原先断言的是 `report_text()` 拼出来的那段字——它从建起来就只有这条用例在调
    （格式页的自检走 `selfcheck` + 逐格标记），删了；这里改查活数据：总结那一句与有问题的那几行本身。"""
    rows = [_good_row(i) for i in range(3)]
    rows[2].cells["width_mm"] = ScanCell("width_mm", raw="abc")
    table = selfcheck(_table(*rows))

    bad = table.problem_rows
    assert [r.get("glass_no") for r in bad] == ["BL-103"]
    assert any("不是纯数字" in i for i in bad[0].issues), bad[0].issues
    assert not bad[0].selected, "有问题的行默认不勾"
    # 2026-10-15：`summary_text`（那句「仍需逐格对着原图核对——识别结果不能直接入库」）删了，生产代码里本来没人调
    assert not hasattr(table, "summary_text")


def test_empty_table_has_no_rows_to_select():
    """空表：一行可勾的都没有（2026-10-15 起 `summary_text` 那句话随提醒一起删了）。"""
    table = selfcheck(_table())
    assert table.detail_rows == [] and table.problem_rows == []


# ---------------------------------------------------------------- 挡不住什么

def test_self_consistent_transcription_error_is_NOT_caught():
    """**诚实记录局限**：把 1200 抄成 1300 且面积也跟着改，自检抓不住。

    这一行算得平、量纲对、编号唯一——所有硬约束都过。只有合计对账能间接暴露它
    （见下一条），以及逐格人工核对。写这条测试是为了防止下一个人以为
    「有自检就可以不人工核对了」。
    """
    # 原单是 1200×2000，AI 抄成 1300×2000 并且面积也一致地算成了 2.6
    table = selfcheck(_table(_good_row(
        0, width_mm="1300", piece_area_m2="2.6", total_area_m2="7.8")))
    assert table.detail_rows[0].issues == [], "这种错自检确实抓不住——这是已知局限"


def test_but_the_total_row_does_catch_it():
    """合计对账是抓上面那种错的唯一自动手段——所以它最关键。"""
    rows = [_good_row(i) for i in range(3)]
    rows[0].cells["width_mm"] = ScanCell("width_mm", raw="1300")
    rows[0].cells["piece_area_m2"] = ScanCell("piece_area_m2", raw="2.6")
    rows[0].cells["total_area_m2"] = ScanCell("total_area_m2", raw="7.8")
    total = _row(3, total=True, total_area_m2="18")   # 原单合计

    table = selfcheck(_table(*rows, total))
    assert any("合计面积对不上" in t for t in table.issues)


# ---------------------------------------------------------------- 面积容差分两条路（2026-10-04 第五波）

def _area_row(w: str, h: str, piece: str, *, qty: str = "1", total=None) -> ScanRow:
    """一行只用来看面积算术的数据（编号、配置都正常）。"""
    if total is None:
        total = str(round(float(piece) * int(qty), 6))
    return _row(0, glass_no="BL-101", product_config="6厚钢化", width_mm=w, height_mm=h,
                qty=qty, piece_area_m2=piece, total_area_m2=total)


def test_verbatim_rows_use_the_check_rules_own_area_tolerance():
    """Excel 逐格读出来的行：2000×2000 写成 4.03（差 0.03㎡，不到 1%）。核对规则 area-formula 判它错误
    （料单单件容差 0.001㎡），自检原先按 max(0.01㎡, 1%) 放过、默认勾上、能直接存成本单料单——
    存进去核对页再报「单件面积与宽×高不符」。自检的文件头还写着「复用核对引擎的公式」。"""
    table = selfcheck(_table(_area_row("2000", "2000", "4.03")), verbatim=True)
    row = table.detail_rows[0]
    assert any("单件面积对不上" in t for t in row.issues), row.issues
    assert row.selected is False


def test_vision_rows_keep_the_looser_relative_tolerance():
    """视觉识别 / 手写那条路照旧是 max(0.01㎡, 1%)：手写单的面积常常只写两位小数，
    按 0.001 判会把大半行都标出来。差在 1% 以内的照样算平。"""
    for w, h, piece in (("2000", "2000", "4.03"), ("1234", "1234", "1.52"), ("1500", "1200", "1.81")):
        table = selfcheck(_table(_area_row(w, h, piece)))
        row = table.detail_rows[0]
        assert row.issues == [], (w, h, piece, row.issues)
        row.selected = True                       # 人逐格核过、勾上：自检不把它打回去
        row.sync_selection()
        assert row.selected is True


def _rule_flags(w: float, h: float, piece: float, qty: int, total: float) -> bool:
    """同一行交给核对规则 area-formula（模板里那组容差）判，有没有发现。"""
    from types import SimpleNamespace

    import yaml

    from bll.check.rules import check_area_formula
    from schemas.order import MaterialLine, MaterialList, MaterialSheet

    ml = MaterialList(source_file="料单.xlsx")
    sheet = MaterialSheet(sheet_name="1")
    sheet.lines.append(MaterialLine(seq=1, glass_no="BL-101", width_mm=w, height_mm=h, qty=qty,
                                    piece_area_m2=piece, total_area_m2=total))
    ml.sheets.append(sheet)
    ctx = SimpleNamespace(material_lists=[ml], task_sheets=[])
    tpl = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    return bool(check_area_formula(ctx, dict(tpl["rules"]["area-formula"])))


@pytest.mark.parametrize("w, h, piece, qty, total", [
    (2000, 2000, 4.03, 1, 4.03), (1500, 1200, 1.81, 1, 1.81), (600, 400, 0.25, 1, 0.25),
    (1234, 1234, 1.52, 1, 1.52), (1234, 1234, 1.523, 1, 1.523), (3000, 2400, 7.25, 1, 7.25),
    (2000, 2000, 4.0, 3, 12.1), (2000, 2000, 4.0, 3, 12.0), (1000, 2000, 2.0, 3, 6.0),
    (2000, 2000, 4.0005, 1, 4.0005),
])
def test_the_verbatim_selfcheck_and_the_check_rule_say_the_same(w, h, piece, qty, total):
    """自检放过的行，核对页不该再报错误；反过来也一样。两边是同一句判据（`rules.area_off`）、同一组容差。"""
    def text(v) -> str:
        return str(int(v)) if float(v).is_integer() else str(v)

    row = _area_row(text(w), text(h), text(piece), qty=str(qty), total=text(total))
    table = selfcheck(_table(row), verbatim=True)
    flagged = any("面积对不上" in t for t in table.detail_rows[0].issues)
    assert flagged == _rule_flags(w, h, piece, qty, total), table.detail_rows[0].issues


def test_relative_tolerance_is_a_config_key_with_the_same_code_default(monkeypatch):
    """1% 原先写死在代码里（铁律 4）。现在是 `scan.area_relative_tol`，代码层有同值缺省
    （升级上来的机器上那份 check_rules.yaml 没有这一格，照缺省查）。"""
    import yaml

    import bll.parsers.scan_selfcheck as sc

    tpl = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    assert tpl["scan"]["area_relative_tol"] == sc._FALLBACK["area_relative_tol"] == 0.01   # noqa: SLF001

    monkeypatch.setattr(sc, "load_check_rules", lambda: {"scan": {}})            # 老机器：没有这一格
    assert selfcheck(_table(_area_row("2000", "2000", "4.03"))).detail_rows[0].issues == []
    monkeypatch.setattr(sc, "load_check_rules", lambda: {"scan": {"area_relative_tol": 0}})
    issues = selfcheck(_table(_area_row("2000", "2000", "4.03"))).detail_rows[0].issues
    assert any("单件面积对不上" in t for t in issues), "改了这一格要当场生效"


def test_verbatim_tolerance_follows_the_check_rule_config(monkeypatch):
    """Excel 那条路读的是核对规则那一段：厂里把 material_piece_tol 放宽，两边一起放宽。"""
    import bll.parsers.scan_selfcheck as sc

    loose = {"rules": {"area-formula": {"material_piece_tol": 0.05, "line_total_tol": 0.05}}}
    monkeypatch.setattr(sc, "load_check_rules", lambda: loose)
    table = selfcheck(_table(_area_row("2000", "2000", "4.03")), verbatim=True)
    assert table.detail_rows[0].issues == []


def test_fullwidth_comma_is_a_thousands_separator_like_the_halfwidth_one():
    """「1,000」原先过格式检查而「1，000」被说成「不是纯数字」——而两边读出来都是 1000。
    判「纯数字」与读数现在用同一份归一（`numfmt.clean_text`），判成纯数字的一定读得出来。"""
    for raw in ("1,000", "1，000", "１０００"):
        table = selfcheck(_table(_good_row(0, width_mm=raw)))
        assert table.detail_rows[0].issues == [], (raw, table.detail_rows[0].issues)
    table = selfcheck(_table(_good_row(0, width_mm="1000mm")))
    assert any("不是纯数字" in t for t in table.detail_rows[0].issues)


# ---------------------------------------------------------------- 没有单件面积那一格（2026-10-04 复核）

def _template_area_params() -> dict:
    import yaml

    tpl = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    return dict(tpl["rules"]["area-formula"])


def _no_piece_row(w, h, qty, total) -> ScanRow:
    """订单版式那样的一行：只有宽、高、数量与行总面积（订单上叫「平方米」），没有单件面积那一格。"""
    def text(v) -> str:
        return str(int(v)) if float(v).is_integer() else str(v)

    return _row(0, glass_no="BL-101", product_config="6厚钢化", width_mm=text(w), height_mm=text(h),
                qty=str(qty), total_area_m2=text(total))


@pytest.mark.parametrize("w, h, qty", [(1234, 1234, 50), (1111, 1111, 40), (1500, 1333, 30)])
def test_a_row_the_rule_accepts_also_passes_without_its_piece_column(w, h, qty):
    """客户料单按 3 位小数写单件（核对规则自己的「料单 3 位小数口径」）：1234×1234 写 1.523、50 片、
    行总面积 76.15，核对规则放过。ERPF 从它导出的订单只有「平方米」= 行总面积、没有单件那一列；读回格式页，
    第一版自检拿 宽×高×数量 = 76.1378 按 line_total_tol 0.01 一格判，差 0.0122 标成「总面积对不上」——
    勾不上、转不出去，而核对规则对这一行一个字都不说（它要单件面积那一格）。"""
    piece = round(w * h / 1e6, 3)
    total = round(piece * qty, 4)
    assert not _rule_flags(w, h, piece, qty, total)            # 有单件那一格：核对规则放过
    row = selfcheck(_table(_no_piece_row(w, h, qty, total)), verbatim=True).detail_rows[0]
    assert not any("面积对不上" in t for t in row.issues), row.issues
    assert row.issues == [], row.issues


@pytest.mark.parametrize("w, h, qty, total", [
    (1234, 1234, 50, 76.15), (1111, 1111, 40, 49.36), (2000, 2000, 3, 12.012),
    (3130, 1415, 2, 8.90), (2000, 2000, 3, 12.1), (2000, 2000, 3, 12.02), (1111, 1111, 40, 49.30),
])
def test_without_a_piece_column_it_flags_exactly_what_no_piece_value_could_save(w, h, qty, total):
    """反过来也一样：Excel 那条路上没有单件面积的行，自检标出来的正是「单件面积不管写成多少，核对规则
    都放不过」的那些。拿最有利的那个单件面积（宽×高 加减 material_piece_tol 以内、离 行总面积 ÷ 数量
    最近的那个）交给规则判，两边结论相同——容差 line_total_tol + 数量 × material_piece_tol 就是这么来的。"""
    m = float(_template_area_params()["material_piece_tol"])
    exact = w * h / 1e6
    best = min(max(total / qty, exact - m), exact + m)
    row = selfcheck(_table(_no_piece_row(w, h, qty, total)), verbatim=True).detail_rows[0]
    flagged = any("面积对不上" in t for t in row.issues)
    assert flagged == _rule_flags(w, h, best, qty, total), row.issues


def test_vision_rows_without_a_piece_column_keep_the_relative_tolerance():
    """视觉识别 / 手写那条路的这一句照旧是 max(0.01㎡, 1%)：2000×2000×3 = 12㎡ 写成 12.1，差 0.1 在 1% 以内。
    Excel 那条路同一行标出来（12.1 对 12 差 0.1，规则有单件那一格时最多放过 0.013）。"""
    vision = selfcheck(_table(_no_piece_row(2000, 2000, 3, 12.1))).detail_rows[0]
    assert vision.issues == [], vision.issues
    verbatim = selfcheck(_table(_no_piece_row(2000, 2000, 3, 12.1)), verbatim=True).detail_rows[0]
    assert any("总面积对不上" in t for t in verbatim.issues), verbatim.issues


def test_area_formula_code_defaults_are_the_template_values():
    """`AREA_FORMULA_DEFAULTS` 是升级机器读不到那一段时自检用的缺省，写着「与模板同值」就得真同值。"""
    from bll.check.rules import AREA_FORMULA_DEFAULTS

    tpl = _template_area_params()
    assert AREA_FORMULA_DEFAULTS == {k: tpl[k] for k in AREA_FORMULA_DEFAULTS}


@pytest.mark.parametrize("cfg", [["x"], "写坏了", {"scan": ["x"]}, {"rules": ["x"]},
                                 {"rules": {"area-formula": ["x"]}}])
def test_a_broken_config_falls_back_instead_of_raising(monkeypatch, cfg):
    """check_rules.yaml 哪一层写坏了（不是字典），自检按代码缺省照查，不整个抛异常（2026-10-04 复核：
    第一版把 `.get("scan")` 挪到了 try 外面，顶层是列表就当场 AttributeError）。"""
    import bll.parsers.scan_selfcheck as sc

    monkeypatch.setattr(sc, "load_check_rules", lambda: cfg)
    assert selfcheck(_table(_area_row("2000", "2000", "4.03"))).detail_rows[0].issues == []   # 1% 缺省
    issues = selfcheck(_table(_area_row("2000", "2000", "4.03")), verbatim=True).detail_rows[0].issues
    assert any("单件面积对不上" in t for t in issues), issues                                    # 0.001 缺省


@pytest.mark.parametrize("key, raw", [
    ("width_mm", "6451．5"), ("width_mm", "１２３４．５"), ("width_mm", "1234.5"), ("width_mm", "1，234"),
    ("width_mm", "１２３４"), ("height_mm", "1999．9"), ("qty", "3．0"), ("qty", "３"), ("qty", "3"),
])
def test_a_cell_judged_a_number_reads_the_same_on_every_exit(key, raw):
    """判成数的那一格，几条出口读出来要一样：存成料单（`to_order`）、转 DXF 编号图（`ScanRow.number`）、
    自检自己（`parse_num`）。2026-10-04 复核：第一版放宽了「纯数字」（全角小数点也算），而 `ScanRow.number`
    还不认全角小数点——「6451．5」那一行勾上、存进料单是 6451.5，转编号图却说「宽未提供」。"""
    from bll.formats.to_order import _num as save_num
    from bll.numfmt import parse_num

    row = selfcheck(_table(_good_row(0, **{key: raw}))).detail_rows[0]
    if any(("不是纯数字" in t) or ("不是数字" in t) for t in row.issues):
        return                                 # 判成不是数：勾不上，哪条出口都到不了
    got = row.number(key)
    assert got is not None and got == save_num(raw) == parse_num(raw), (key, raw, got, row.issues)


def test_a_fullwidth_point_is_a_number_on_every_exit():
    """2026-10-04 合并那一笔：`ScanRow.number`（转 DXF 编号图那条出口）换成 `numfmt.parse_num` 之后，
    「6451．5」「1999．9」这种全角小数点的格子不再被判成「不是纯数字」——原先它不认全角小数点，自检只好
    把这一格挡下（勾不上、哪条出口都到不了）。三条出口读出来都是同一个数。"""
    from bll.formats.to_order import _num as save_num

    row = selfcheck(_table(_good_row(0, width_mm="1451．5", height_mm="1999．9",
                                     piece_area_m2="2.9029", total_area_m2="8.7087"))).detail_rows[0]
    assert row.issues == [], row.issues
    assert row.number("width_mm") == save_num("1451．5") == 1451.5
    assert row.number("height_mm") == 1999.9
    assert ScanRow(index=0, cells={"qty": ScanCell("qty", raw="nan")}).number("qty") is None


def test_the_same_glass_no_in_different_boxes_is_not_a_duplicate():
    """2026-11-29：一箱一行的加工单，同一个编号在几个箱里各一行不标；箱号一样、或有一行没写箱号照旧标。"""
    from bll.parsers.format_sheet import BOX_MARK

    rows = [_good_row(0, glass_no="BL-101", remark=f"弓高：67；{BOX_MARK}2608110998"),
            _good_row(1, glass_no="BL-101", remark=f"弓高：67；{BOX_MARK}2608110999"),
            _good_row(2, glass_no="BL-101", remark=f"{BOX_MARK}2608110998"),
            _good_row(3, glass_no="BL-101", remark="弓高：67")]
    table = selfcheck(_table(*rows))
    assert not any("重复" in t for t in table.detail_rows[1].issues), "另一箱的那一行不是重复"
    assert any("跟第 1 行重复了" in t for t in table.detail_rows[2].issues), "同一个箱号写了两行照旧标"
    assert any("跟第 1 行重复了" in t for t in table.detail_rows[3].issues), "没写箱号的分不出，照旧标"
