# -*- coding: utf-8 -*-
"""客户名怎么对上客户档案（2026-10-25，`bll/store/customer_match.py`）。

用户原话：「在识别客户名称的时候自动从客户的数据库里找对应，找不到名字就先推测是否是某个客户的简写，不是简写就自动新建客户。」
「散户的名称格式是地区+姓名，遇到这个格式的输入时自动问用户这是不是客户名称。」

锁的：逐字对上 > 简写（核心字是某一家名字里的一截，反过来也认）> 对上几家不替人挑 > 散户写法（地名 + 两到四个字的姓名）
> 新客户；像测试单、没汉字、去掉公司字样只剩一个字的不是客户名；配置缺省与模板逐格相等。纯函数，不连库。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.store import customer_match as cm  # noqa: E402

P = cm.load_params({})
VARIANTS = [
    ("山东冠鲁建设集团有限公司", {"山东冠鲁建设集团有限公司"}),
    ("北京金昌达幕墙装饰工程有限公司", {"北京金昌达幕墙装饰工程有限公司", "金昌达"}),
    ("青岛沐鑫家居有限公司", {"青岛沐鑫家居有限公司"}),
    ("北京江河幕墙股份有限公司", {"北京江河幕墙股份有限公司"}),
]


def test_defaults_match_the_template() -> None:
    got = yaml.safe_load((ROOT / "config" / "app.example.yaml").read_text(encoding="utf-8"))["customer_match"]
    assert got == cm.DEFAULTS


def test_exact_beats_everything_and_aliases_count() -> None:
    assert cm.resolve("金昌达", VARIANTS, P).kind == cm.EXACT
    assert cm.resolve("北京金昌达幕墙装饰工程有限公司", VARIANTS, P).customer == "北京金昌达幕墙装饰工程有限公司"
    # 全角空格、大小写不碍事
    assert cm.resolve("金昌达　", VARIANTS, P).kind == cm.EXACT


def test_abbreviation_is_the_core_of_a_known_name() -> None:
    got = cm.resolve("冠鲁", VARIANTS, P)
    assert (got.kind, got.customer) == (cm.ABBREV, "山东冠鲁建设集团有限公司")
    assert cm.resolve("山东冠鲁玻璃", VARIANTS, P).customer == "山东冠鲁建设集团有限公司"   # 地名与公司字样去掉再比
    assert cm.resolve("青岛沐鑫", VARIANTS, P).customer == "青岛沐鑫家居有限公司"
    # 反过来：档案里只记了简称，资料上写全称
    short = [("冠鲁", {"冠鲁"})]
    assert cm.resolve("山东冠鲁建设集团有限公司", short, P).customer == "冠鲁"


def test_several_candidates_are_listed_not_picked() -> None:
    both = VARIANTS + [("冠鲁", {"冠鲁"})]
    got = cm.resolve("山东冠鲁", both, P)
    assert got.kind == cm.AMBIGUOUS and set(got.candidates) == {"山东冠鲁建设集团有限公司", "冠鲁"}
    assert not got.customer


def test_walkin_pattern_is_place_plus_a_short_name_whatever_the_surname() -> None:
    assert cm.walkin_pattern("保定代丽", P) == ("保定", "代丽")
    assert cm.walkin_pattern("沧州多智军", P) == ("沧州", "多智军")        # 2026-10-26 真跑：「多」不是常见姓也要问
    assert cm.walkin_pattern("沧州市李强", P) == ("沧州市", "李强")      # 地名后面的「市」连着算地名
    assert cm.walkin_pattern("青县王明", P) == ("青县", "王明")          # 不在地名表里、带「县」也认
    assert cm.walkin_pattern("石家庄欧阳明", P) == ("石家庄", "欧阳明")  # 复姓打头的四个字
    # 地名加两个字的公司简称也会被问一句（代价说在 `walkin_pattern` 文件头）
    assert cm.walkin_pattern("廊坊顺捷", P) == ("廊坊", "顺捷")
    for name in ("北京江河幕墙", "保定玻璃", "代丽", "保定", "保定代丽丽丽丽", "沧州恒远建材", "保定多智军明"):
        assert cm.walkin_pattern(name, P) == ("", ""), name
    got = cm.resolve("保定代丽", VARIANTS, P)
    assert got.kind == cm.WALKIN and "保定" in got.why and "代丽" in got.why
    # 档案里已经有的散户逐字对上，不再问；对得上某一家简写的也先算简写
    assert cm.resolve("保定代丽", VARIANTS + [("保定代丽", {"保定代丽"})], P).kind == cm.EXACT
    assert cm.resolve("北京江河", VARIANTS, P).kind == cm.ABBREV


def test_new_customer_and_junk() -> None:
    assert cm.resolve("廊坊顺捷门窗有限公司", VARIANTS, P).kind == cm.NEW
    assert cm.resolve("廊坊顺捷", VARIANTS, P).kind == cm.WALKIN
    for name, why in (("测试客户", "测试"), ("ABC", "汉字"), ("玻璃公司A", "不到两个字"), ("", "空")):
        got = cm.resolve(name, VARIANTS, P)
        assert got.kind == cm.JUNK and why in got.why, (name, got.why)
    # 本厂自己不是客户
    assert cm.resolve("锦绣前程玻璃有限责任公司", VARIANTS, P, own=["锦绣前程玻璃有限责任公司"]).kind == cm.JUNK
    assert cm.resolve("锦绣前程", VARIANTS, P, own=["锦绣前程玻璃有限责任公司"]).kind == cm.JUNK


def test_switch_off_only_matches_exactly() -> None:
    params = cm.load_params({"customer_match": {"enabled": False}})
    assert cm.resolve("金昌达", VARIANTS, params).kind == cm.EXACT
    assert cm.resolve("冠鲁", VARIANTS, params).kind == cm.NEW


def test_extra_places_from_config_are_honoured() -> None:
    params = cm.load_params({"customer_match": {"extra_places": ["流河镇"]}})
    assert cm.walkin_pattern("流河镇赵刚", params) == ("流河镇", "赵刚")
    assert cm.core("流河镇恒远玻璃", params) == "恒远"


def test_add_alias_writes_once(tmp_path) -> None:
    from bll.store import db

    conn = db.connect(tmp_path / "c.db")
    conn.execute("INSERT INTO customers(name, short_name, aliases_json) VALUES(?,?,?)", ("山东冠鲁建设集团有限公司", "冠鲁", "[]"))
    conn.commit()
    assert cm.add_alias(conn, "山东冠鲁建设集团有限公司", "山东冠鲁玻璃") is True
    assert cm.add_alias(conn, "山东冠鲁建设集团有限公司", "山东冠鲁玻璃") is False     # 已经有了
    assert cm.add_alias(conn, "山东冠鲁建设集团有限公司", "冠鲁") is False           # 就是简称
    assert cm.add_alias(conn, "没有这一家", "x") is False
    row = conn.execute("SELECT aliases_json FROM customers").fetchone()
    assert row[0] == '["山东冠鲁玻璃"]'
