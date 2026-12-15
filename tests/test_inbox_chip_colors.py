"""收件箱状态片的字色按「谁来补」分四种（2026-10-19）。用户原话：「现在对于ai收件箱相关的ai规矩已经可以用自然语言书写了。
但是依然没有根据缺项的严重度区分“缺？项”的字体颜色，现在加上隔壁在做的“完单”蓝字，应该需要黄色（需要销售或者营运自己填）、
绿色（缺少一些不关键的项）、红色（需要从客户那边获取）。你不需要自动区分每一项的重要程度，只要设计字色。」

哪一项算哪一档照旧由人在「检查项」窗定级别（重要 / 必答 / 可不填），程序不自己判；这里只锁字色与先后：
- 红 = 缺的里有重要的项 / 有冲突（`LEVEL_IMPORTANT` / `LEVEL_CONFLICT`，字 state.error 压 state.errorSoft）；
- 黄 = 缺必答的项 / 待确认 / 没问到 / 外协（`LEVEL_MISSING` / `LEVEL_CONFIRM` / `LEVEL_OUTSOURCE`，字 state.warn）；
- 绿 = 必答的都齐了、只缺可不填的项（新档 `LEVEL_MINOR`，字 state.minor——界面上唯一的绿，不进 QSS）；
- 蓝 = 完单（`LEVEL_DONE`，另一笔做的）；灰 = 正在读 / 齐了。
库是临时 SQLite，零模型。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.inbox import answers, custom_items, policy, service  # noqa: E402
from bll.inbox.checklist import INFERRED, Tally  # noqa: E402
from bll.widgets import theme  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, new_db  # noqa: E402
from tests.every_row import every_row

_ACTOR = "czac@PC-1"


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    custom_items.reset()
    yield
    policy.reset_cache()
    custom_items.reset()


def _hollow(tmp_path):
    """一张中空单：合同 + 料单，加工要求里没提飞边、充气、封胶、胶深、均质——缺省可不填的那几项于是都没收到。"""
    conn = new_db(tmp_path)
    oid = add_order(conn, order_no="JX261019001", customer="某某门窗", project="某小区一期")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="某某门窗有限公司", order_date="2026.10.1",
                 requirements="1、精磨四边\n2、铁架裸片\n3、客户自提")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", 900, 1500)], project="某小区一期")
    return conn, oid


def _evaluate(conn, oid):
    return service.evaluate(conn, oid, model_evidence=[], plant={})


def _settle_required(conn, oid):
    """把必答的都补上：没收到的人工填、可推断的点确认，几轮下来只剩可不填的项没收到。"""
    for _ in range(4):
        res = _evaluate(conn, oid)
        touched = False
        for r in res.items:
            if r.counts_as_missing:
                answers.fill(conn, oid, r.spec.key, "有", actor=_ACTOR)
                touched = True
            elif r.status == INFERRED and r.effective_required:
                answers.confirm(conn, oid, r.spec.key, r.value, actor=_ACTOR)
                touched = True
        if not touched:
            return res
    return _evaluate(conn, oid)


def _result(**tally):
    """只为试 `chip()` 的先后：一条假的项（`_unasked` 只看 excused_kind），计数直接给。"""
    res = service.InboxResult(order_id=1, order={}, tally=Tally(**tally), files=["f"])
    res.items = [SimpleNamespace(spec=SimpleNamespace(key="x", important=False), excused_kind="")]
    return res


# ======================================================================= 绿那一档：只缺可不填的项

def test_only_optional_items_missing_turns_the_chip_green(tmp_path):
    conn, oid = _hollow(tmp_path)
    res = _settle_required(conn, oid)
    t = res.tally
    assert t.missing == 0 and t.conflict == 0 and t.to_confirm == 0
    assert t.optional_missing >= 1                                   # 缺省可不填的加工选项没提到
    assert res.chip() == (f"缺 {t.optional_missing} 项", service.LEVEL_MINOR)
    assert f"可不填没收到 {t.optional_missing}" in res.summary()      # 悬停 / 页签顶上那一句说得出为什么是「缺」
    assert res.tooltip().startswith("收件：")


def test_required_missing_still_outranks_the_green(tmp_path):
    conn, oid = _hollow(tmp_path)
    res = _evaluate(conn, oid)
    assert res.tally.missing and res.tally.optional_missing
    text, level = res.chip()
    assert text == f"缺 {res.tally.missing} 项"                      # 数的是必答的，不把可不填的加进去
    assert level in (service.LEVEL_MISSING, service.LEVEL_IMPORTANT)


def test_green_comes_after_everything_else_and_excused_items_are_not_in_its_count():
    assert _result(optional_missing=3).chip() == ("缺 3 项", service.LEVEL_MINOR)
    assert _result(optional_missing=3, missing=1).chip() == ("缺 1 项", service.LEVEL_MISSING)
    assert _result(optional_missing=3, missing=1, important_missing=1).chip() == ("缺 1 项", service.LEVEL_IMPORTANT)
    assert _result(optional_missing=3, conflict=2).chip() == ("有冲突 2 项", service.LEVEL_CONFLICT)
    assert _result(optional_missing=3, inferred=1, to_confirm=1).chip() == ("待确认 1 项", service.LEVEL_CONFIRM)
    # 被放过的（人或规则明说了不算缺）另算，不进绿那个数；一项可不填的都没缺时照旧「齐了（N 项不算缺）」
    assert _result(optional_missing=3, excused_rule=2).chip() == ("缺 3 项", service.LEVEL_MINOR)
    assert _result(excused_rule=2).chip() == ("齐了（2 项不算缺）", service.LEVEL_OK)
    assert _result().chip() == ("齐了", service.LEVEL_OK)


# ======================================================================= 卡片上的字色

def test_the_card_paints_each_level_in_the_agreed_colour():
    from ui.widgets.card_grid import CardDelegate

    colours = CardDelegate._STATUS_COLORS
    red = ("state.error", "state.errorSoft", 255)
    yellow = ("state.warn", "state.warn", 40)
    assert colours[service.LEVEL_IMPORTANT] == red and colours[service.LEVEL_CONFLICT] == red
    assert colours[service.LEVEL_MISSING] == yellow and colours[service.LEVEL_CONFIRM] == yellow
    assert colours[service.LEVEL_OUTSOURCE] == yellow
    assert colours[service.LEVEL_MINOR] == ("state.minor", "state.minor", 40)
    assert colours[service.LEVEL_BUSY][0] == "text.secondary" and colours[service.LEVEL_OK][0] == "text.hint"
    # 蓝从此只有「完单」一个意思（那一档由另一笔产生）：别的级别一个都不许再拿主色 / state.info 当字色
    blue = {"accent.primary", "state.info"}
    done = getattr(service, "LEVEL_DONE", "done")
    for level, (fg, _bg, _alpha) in colours.items():
        assert (fg in blue) == (level == done), level


def _contrast(a: str, b: str) -> float:
    def lum(h):
        r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
        f = lambda c: c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _is_green(hex_color: str) -> bool:
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return g > r + 40 and g > b + 30


@every_row("mode", ["light", "dark"])
def test_state_minor_is_a_green_that_reads_on_the_card(mode):
    t = theme.tokens(mode)
    assert _is_green(t["state.minor"])
    assert _contrast(t["state.minor"], t["bg.card"]) >= 4.5
    # 不是强调色，也不和警示黄 / 错误红撞色
    assert t["state.minor"].lower() not in {t["accent.primary"].lower(), t["state.warn"].lower(),
                                            t["state.error"].lower()}


def test_the_green_is_the_ant_design_scale_and_stays_out_of_qss():
    assert theme._ANT_GREEN[7] == "#237804" and theme._ANT_GREEN_DARK[7] == "#8FD460"
    assert theme.tokens("light")["state.minor"] == "#237804"
    assert theme.tokens("dark")["state.minor"] == "#8FD460"
    # 2026-10-04 D15「界面上不用绿」只在这一枚状态片上放开：QSS 里一处都不许引用它
    for path in (ROOT / "ui" / "styles").rglob("*.qss"):
        assert "state.minor" not in path.read_text(encoding="utf-8"), path.name
