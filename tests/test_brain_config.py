# -*- coding: utf-8 -*-
"""明言大脑接口配置：模板 = 代码缺省、坏值退回缺省、不许程序写、不许指向本机目录（2026-09-25 P8a）。"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "config" / "brain.example.yaml"


def _example() -> dict:
    return yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))


def test_example_yaml_equals_the_code_defaults() -> None:
    """升级上来的机器读不到新增段（本仓第八回防这个坑）：代码缺省必须逐项等于模板。"""
    from bll.brain.settings import _DEFAULTS

    assert _example() == _DEFAULTS


def test_defaults_are_what_the_page_authors_expect() -> None:
    from bll.brain.settings import defaults

    s = defaults()
    assert s.base_url == "http://106.15.230.133/sales"
    assert (s.connect_s, s.read_s) == (5.0, 20.0)
    assert s.customer_page_size == 50 and s.search_debounce_ms == 400 and s.timeline_limit == 20
    assert s.recap_meetings is None
    assert s.company_types == ("工程公司", "门窗厂", "装饰公司", "散客", "其他")
    assert s.contact_roles[0] == "决策者" and len(s.enterprise_natures) == 5
    assert s.meeting_page_size == 50 and s.poll_interval_s == 8.0 and s.poll_max_minutes == 30.0
    assert s.audio_cache_max_mb == 1024 and s.attachment_cache_max_mb == 256
    assert s.visit_purposes[0] == "初次拜访" and s.conversation_kinds == ("business", "social", "mixed")
    assert s.todo_max_customers == 30 and s.todo_refresh_minutes == 15.0


def test_load_settings_reads_the_brain_yaml_through_bll_config(monkeypatch) -> None:
    import bll.config as cfg
    from bll.brain.settings import load_settings

    monkeypatch.setattr(cfg, "load_brain_config",
                        lambda: {"customers": {"page_size": 20}, "timeout": {"read_s": 7}})
    s = load_settings()
    assert s.customer_page_size == 20 and s.read_s == 7.0
    assert s.meeting_page_size == 50            # 没写的照缺省


@pytest.mark.parametrize("bad", [True, False, 0, -3, "50", None, 2.5, float("nan"),
                                 float("inf"), [50], {"n": 50}])
def test_bad_page_size_falls_back(bad, capsys) -> None:
    from bll.brain.settings import settings_from

    s = settings_from({"customers": {"page_size": bad}})
    assert s.customer_page_size == 50
    assert "page_size" in capsys.readouterr().err        # 记了一行，说清是哪一格


@pytest.mark.parametrize("bad", [True, 0, -1, "20", float("nan"), float("inf"), None])
def test_bad_timeout_falls_back(bad) -> None:
    from bll.brain.settings import settings_from

    s = settings_from({"timeout": {"read_s": bad, "connect_s": bad}})
    assert (s.read_s, s.connect_s) == (20.0, 5.0)
    assert math.isfinite(s.read_s)


def test_whole_sections_written_wrong_fall_back(capsys) -> None:
    from bll.brain.settings import defaults, settings_from

    assert settings_from({"customers": "不是一段", "meetings": [1, 2], "timeout": 5}) == defaults()
    assert settings_from("整份写坏了") == defaults()
    assert settings_from(None) == defaults()
    assert "整段按缺省" in capsys.readouterr().err


def test_bad_lists_fall_back_and_duplicates_collapse() -> None:
    from bll.brain.settings import settings_from

    s = settings_from({"customers": {"company_types": [], "contact_roles": ["决策者", 3],
                                     "enterprise_natures": ["国企", "国企", " 民企 "]}})
    assert s.company_types[0] == "工程公司"
    assert s.contact_roles[0] == "决策者" and len(s.contact_roles) == 6
    assert s.enterprise_natures == ("国企", "民企")


def test_recap_meetings_null_means_server_default() -> None:
    from bll.brain.settings import settings_from

    assert settings_from({"customers": {"recap_meetings": None}}).recap_meetings is None
    assert settings_from({"customers": {"recap_meetings": 8}}).recap_meetings == 8
    assert settings_from({"customers": {"recap_meetings": True}}).recap_meetings is None
    assert settings_from({"customers": {"recap_meetings": 0}}).recap_meetings is None


def test_base_url_empty_is_kept_as_not_configured_but_wrong_types_fall_back() -> None:
    from bll.brain.settings import settings_from

    assert settings_from({"base_url": ""}).base_url == ""
    assert settings_from({"base_url": "http://106.15.230.133/sales/"}).base_url \
        == "http://106.15.230.133/sales"
    assert settings_from({"base_url": None}).base_url == "http://106.15.230.133/sales"
    assert settings_from({"base_url": 42}).base_url == "http://106.15.230.133/sales"


def test_brain_is_not_writable_by_the_program() -> None:
    """地址改了等于换一台主机收凭证：只许人手工改。"""
    import bll.config as cfg

    assert "brain" not in cfg._WRITABLE
    with pytest.raises(PermissionError):
        cfg._save_yaml("brain", {"base_url": "http://evil.example"})


def test_no_key_points_at_a_local_directory() -> None:
    """「指向本地目录的配置全不留」（2026-09-15 用户拍板）：缓存目录由 data_root 推出来，不进配置。"""
    text = EXAMPLE.read_text(encoding="utf-8")
    flat = []

    def walk(node, path=""):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{path}.{k}" if path else str(k))
        else:
            flat.append((path, node))

    walk(_example())
    for key, value in flat:
        low = key.lower()
        assert not any(w in low for w in ("dir", "path", "root", "folder")), key
        if isinstance(value, str):
            assert not (len(value) > 2 and value[1] == ":" and value[2] in "/\\"), (key, value)
    assert "cache" not in [k for k, _v in flat]
    assert "D:/" not in text and "D:\\" not in text


def test_example_holds_no_secret() -> None:
    """模板随安装包发出去：没有密钥类的键，也不点名令牌放在哪个字段。"""
    data = _example()
    text = EXAMPLE.read_text(encoding="utf-8").lower()
    for word in ("password", "secret", "api_key", "session_token", "x-token"):
        assert word not in text, word
    assert set(data) == {"base_url", "timeout", "customers", "meetings", "todos"}


# ── 2026-09-25 复核（R1#8 + R3#4）：每一个数字项都有上限 ──────────────────────

_NUMERIC_KEYS = [
    ("timeout", "connect_s", "connect_s"), ("timeout", "read_s", "read_s"),
    ("customers", "page_size", "customer_page_size"),
    ("customers", "search_debounce_ms", "search_debounce_ms"),
    ("customers", "timeline_limit", "timeline_limit"),
    ("customers", "created_slack_s", "created_slack_s"),
    ("meetings", "page_size", "meeting_page_size"),
    ("meetings", "poll_interval_s", "poll_interval_s"),
    ("meetings", "poll_max_minutes", "poll_max_minutes"),
    ("meetings", "audio_cache_max_mb", "audio_cache_max_mb"),
    ("meetings", "attachment_cache_max_mb", "attachment_cache_max_mb"),
    # 首页待办栏（2026-09-27 S5 #5）
    ("todos", "max_customers", "todo_max_customers"),
    ("todos", "refresh_minutes", "todo_refresh_minutes"),
]


def test_every_numeric_key_has_an_upper_bound() -> None:
    from bll.brain.settings import _UPPER

    for section, key, _field in _NUMERIC_KEYS:
        assert (section, key) in _UPPER, (section, key)
    assert ("customers", "recap_meetings") in _UPPER


@pytest.mark.parametrize(("section", "key", "field"), _NUMERIC_KEYS)
def test_too_big_falls_back_to_the_default(section, key, field, capsys) -> None:
    from bll.brain.settings import _UPPER, defaults, settings_from

    upper = _UPPER[(section, key)]
    for huge in (2 ** 31, 3_000_000_000, 10 ** 400, float(upper) + 1):
        s = settings_from({section: {key: huge}})
        assert getattr(s, field) == getattr(defaults(), field), (key, huge)
    assert "上限" in capsys.readouterr().err
    at_limit = settings_from({section: {key: upper}})
    assert getattr(at_limit, field) == upper                 # 正好等于上限的收


def test_server_side_caps_are_respected() -> None:
    """服务器：会话记录一页 1～500、「上次这家」最多 20 场（routers/meetings.py、customers.py）。"""
    from bll.brain.settings import _UPPER, settings_from

    assert _UPPER[("meetings", "page_size")] <= 500 and _UPPER[("customers", "timeline_limit")] <= 500
    assert _UPPER[("todos", "max_customers")] <= 500           # 会后待办翻客户列表也按这一页的顶收
    assert settings_from({"customers": {"recap_meetings": 20}}).recap_meetings == 20
    assert settings_from({"customers": {"recap_meetings": 21}}).recap_meetings is None
    assert settings_from({"customers": {"recap_meetings": 2 ** 31}}).recap_meetings is None


def test_the_customers_page_listens_to_created_slack_s(monkeypatch) -> None:
    """「刷新列表」认「刚才建的」的余量进了配置（铁律 4，第二轮复核 C10）：客户页读的是这一格，
    没有这一格的升级机器照代码缺省 600 走（与模板同值）。"""
    from activity import customers_activity as ca
    from bll.brain import settings as st

    assert st.defaults().created_slack_s == ca._CREATED_SLACK_S == 600
    # 页面在构造时才 `from bll.brain.settings import load_settings`，所以打在 settings 模块上
    monkeypatch.setattr(st, "load_settings",
                        lambda: st.settings_from({"customers": {"created_slack_s": 90}}))
    page = ca.CustomersActivity()
    assert page._created_slack_s() == 90                     # noqa: SLF001


def test_millisecond_values_stay_inside_a_qt_timer() -> None:
    """交给 QTimer 的毫秒数超过 2³¹-1，PySide 当场抛 OverflowError（实测整个程序起不来）。"""
    from bll.brain.settings import _UPPER, QT_MAX_MS

    assert _UPPER[("customers", "search_debounce_ms")] <= QT_MAX_MS
    for key in ("poll_interval_s",):
        assert _UPPER[("meetings", key)] * 1000 <= QT_MAX_MS
    assert _UPPER[("meetings", "poll_max_minutes")] * 60 * 1000 <= QT_MAX_MS
    assert _UPPER[("todos", "refresh_minutes")] * 60 * 1000 <= QT_MAX_MS
    for key in ("connect_s", "read_s"):
        assert _UPPER[("timeout", key)] * 1000 <= QT_MAX_MS
