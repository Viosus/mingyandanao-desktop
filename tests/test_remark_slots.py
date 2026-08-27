"""槽位抽取与种子入库测试（正则口径对照探索归纳的真实话术样例）。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.remarks.seed import collect_entries, seed_templates
from bll.remarks.slots import extract_slots
from bll.store import db
from schemas.order import TaskSheet


def test_slots_drilling() -> None:
    slots = extract_slots("打孔", "见图纸，孔φ=16mm")
    assert slots["孔径"] == "16"
    assert slots["见图纸"] == "见图纸"
    slots2 = extract_slots("打孔", "打孔开夹见图纸，GMT门夹，拉手孔φ=12；去角的地方倒角R=20；")
    assert slots2["门夹"] == "GMT门夹"
    assert slots2["拉手孔"] == "12"
    assert slots2["倒角R"] == "20"
    assert slots2["开夹"] == "开夹"


def test_slots_tempering() -> None:
    slots = extract_slots("钢化", '打"CCC"标+代码；室内面右下角(平行于宽边）50*50位置，室外看为正标。')
    assert slots["打标"] == '打"CCC"标+代码'
    assert slots["标位尺寸"] == "50*50"
    assert slots["正反标"] == "正标"
    slots2 = extract_slots("钢化", "正弯，半径R800，打\"CCC\"+代码；位置见图纸；宽边进炉")
    assert slots2["钢化态"] == "正弯"
    assert slots2["进炉方向"] == "宽边进炉"


def test_slots_insulating() -> None:
    slots = extract_slots(
        "中空", "折弯泰诺风暖边，黑色结构胶，冲氩气，胶深8mm。氩气含量≥95%；")
    assert slots["充氩"] == "冲氩气"
    assert slots["氩气含量"] == "95"
    assert slots["胶深"] == "8"


def test_slots_glaze_and_film() -> None:
    slots = extract_slots("彩釉", "满版彩釉，信号白油墨，彩釉面在室外看第七面。")
    assert slots["满釉"] == "满版彩釉"
    assert slots["釉面位置"] == "七"
    slots2 = extract_slots("膜系", "双银膜系为XDTN0080，膜面在室外看第2面")
    assert slots2["膜系号"] == "XDTN0080"
    assert slots2["膜面"] == "2"


def test_slots_packing_and_ref() -> None:
    slots = extract_slots("包装", "木箱包装（共19块，共2个木箱，按楼层编号顺序装箱）")
    assert slots["容器"] == "木箱"
    assert slots["分箱"] == "19"
    assert slots["箱数"] == "2"
    slots2 = extract_slots("切割", "使用JX260714007同厂家同批次原片")
    assert slots2["引用单号"] == "JX260714007"


def test_slots_missing_stays_absent() -> None:
    """匹配不到的槽位缺省不出现（不猜、不给空值）。"""
    slots = extract_slots("磨边", "精磨四边；")
    assert slots == {"磨法": "精磨四边"}


def _sheet(task_no: str, remark: str) -> TaskSheet:
    return TaskSheet(task_no=task_no, remark_raw=remark)


def test_seed_templates_idempotent(tmp_path) -> None:
    conn = db.connect(str(tmp_path / "seed_test.db"))
    sheets = [
        _sheet("JX260801001.1", "切割：使用同厂家同批次原片；\n磨边：精磨四边；"),
        _sheet("JX260801002.1", "切割：使用同厂家同批次原片；\n包装：铁架、裸片"),
    ]
    stats = seed_templates(conn, sheets)
    assert stats["unique"] == 3
    assert stats["inserted"] == 3
    row = conn.execute(
        "SELECT seen_count, status, source_ref FROM remark_templates"
        " WHERE process = '切割'").fetchone()
    assert row["seen_count"] == 2  # 两张单都出现
    assert row["status"] == "seed"
    assert row["source_ref"] == "JX260801001.1"
    # 重跑幂等：不重复插入
    stats2 = seed_templates(conn, sheets)
    assert stats2["inserted"] == 0
    assert conn.execute("SELECT COUNT(1) n FROM remark_templates").fetchone()["n"] == 3
    conn.close()


def test_collect_entries_counts() -> None:
    counter, first_ref = collect_entries([
        _sheet("JX1.1", "磨边：精磨四边；"),
        _sheet("JX2.1", "磨边：精磨四边；"),
        _sheet("JX3.1", "磨边：精磨不抛光；"),
    ])
    assert counter[("磨边", "精磨四边；")] == 2
    assert counter[("磨边", "精磨不抛光；")] == 1
    assert first_ref[("磨边", "精磨四边；")] == "JX1.1"
