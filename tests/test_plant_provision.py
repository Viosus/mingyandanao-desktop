# -*- coding: utf-8 -*-
"""工厂能力按公司下发（2026-09-29，`bll/auth/plant_provision.py` + `provision._BUNDLE` 第六份）。

由来：AI 收件箱判「能做还是外协」吃 `plant.yaml`，随包模板里设备尺寸全是 TODO(plant)；一家厂把自己的
《标准加工工艺》填好之后，用户拍板这份数**按公司下发**（与本厂资料同一条路），不进随程序发的模板。

锁：
- 下发时的校验：没有设备那一段、值写成「22米」、负数、厚度表不是一串数、公司标识不是文字——整份拒收；
- 登录时随另外几份一起取；服务器上还没放这一份的公司照常登录，只多一行「还没有」；
- 写了别家的公司标识整份拒收，另外几份照常落盘；
- 已经登录过的机器第一次跑收件箱时顺手取**一次**，取不到的原因跟着收件箱的说明说出来；
- 判定认「不限」（填过了、不设限，不算「还没填」）与「有 / 没有」这类中文写法。

零联网：取件那条路注入 httpx.MockTransport。
"""

from __future__ import annotations

import copy

import httpx
import pytest

from bll.auth.plant_provision import validate_plant_yaml
from bll.inbox import capability
from bll.inbox import config as inbox_config
from bll.inbox.config import plant_settings
from bll.inbox.glass_spec import read
from tests.test_auth_provision import _bundle_transport, home, quiet_validators  # noqa: F401 - 夹具

_BASE = "http://106.15.230.133"
_PLANT = (
    'server_id: "jxqc"\n'
    "raw_glass:\n  thicknesses_mm: [4, 6, 8, 10, 12]\n"
    "equipment:\n"
    "  temper_flat:\n    name: 平钢化炉\n    present: 有\n    params:\n"
    "      max_long: {value: 6000, label: 最大长边, unit: mm}\n"
    "      max_short: {value: 2400, label: 最大短边, unit: mm}\n"
    "  waterjet:\n    name: 水刀\n    present: 没有\n"
    "  laminating:\n    name: 夹胶线\n    present: 有\n    params:\n"
    "      max_plies: {value: 不限, label: 最多合几片}\n"
)


# ---------------------------------------------------------------- 下发时的校验

def test_a_well_formed_plant_file_is_accepted():
    parsed, why = validate_plant_yaml(_PLANT)
    assert parsed is not None, why
    assert parsed["equipment"]["waterjet"]["present"] == "没有"


@pytest.mark.parametrize("text, word", [
    ("server_id: jxqc\n", "设备那一段"),
    ("- a\n- b\n", "字段: 值"),
    ("equipment:\n  cutting:\n    params:\n      max_long: {value: 22米}\n", "22米"),
    ("equipment:\n  cutting:\n    params:\n      max_long: {value: -1}\n", "-1"),
    ("equipment:\n  cutting:\n    present: 大概有\n", "有没有这台设备"),
    ("equipment:\n  cutting: {present: 有}\nraw_glass:\n  thicknesses_mm: [6, 八]\n", "一串正数"),
    ("server_id: 123\nequipment:\n  cutting: {present: 有}\n", "公司标识"),
])
def test_a_malformed_plant_file_is_refused_whole(text, word):
    parsed, why = validate_plant_yaml(text)
    assert parsed is None and word in why, why


# ---------------------------------------------------------------- 登录时随另外几份一起取

def test_the_plant_file_is_the_sixth_piece_of_the_bundle():
    from bll.auth import provision

    assert ("工厂能力", "/erpf-private/plant.yaml", "plant.yaml") in provision._BUNDLE   # noqa: SLF001
    assert provision._validators()["plant.yaml"] is validate_plant_yaml                  # noqa: SLF001


def test_a_company_without_a_plant_file_still_logs_in_and_says_so(home, quiet_validators):  # noqa: F811
    from bll.auth.provision import login_and_provision

    transport, seen = _bundle_transport()
    ok, lines, _sid = login_and_provision("zhang3", "pw", transport=transport)
    assert ok
    assert "/erpf-private/plant.yaml" in seen
    assert any(line.startswith("工厂能力：") and "还没有这一份" in line for line in lines), lines
    assert not (home / "config" / "plant.yaml").exists()


def test_another_companys_plant_file_is_refused():
    from bll.auth import provision

    parsed, _why = validate_plant_yaml(_PLANT.replace("jxqc", "另一家"))
    ok, why = provision._company_ok("plant.yaml", parsed, "jxqc")                        # noqa: SLF001
    assert not ok and "工厂能力" in why and "另一家" in why
    ok, _why = provision._company_ok("plant.yaml", validate_plant_yaml(_PLANT)[0], "jxqc")  # noqa: SLF001
    assert ok


# ---------------------------------------------------------------- 已经登录过的机器顺手取一次

@pytest.fixture
def logged_in(monkeypatch, tmp_path):
    import bll.config as config
    from bll.auth import service

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(service, "current_identity",
                        lambda cfg=None: service.Identity(username="张三", membership="pro",
                                                          via="cloud", server_id="jxqc"))
    monkeypatch.setattr(service, "load_auth_config", lambda: {"base_url": _BASE, "timeout_s": 5})
    monkeypatch.setattr(service, "read_credential", lambda cfg=None: {"session_token": "s" * 40})
    return tmp_path / "config"


def _server(body: str | None, status: int = 200):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.headers.get("X-Token") != "s" * 40:
            return httpx.Response(401)
        if body is None:
            return httpx.Response(404)
        return httpx.Response(status, text=body)

    return httpx.MockTransport(handler), calls


def test_fetching_the_plant_file_installs_it(logged_in):
    from bll.auth.provision import fetch_plant_profile

    transport, calls = _server(_PLANT)
    assert fetch_plant_profile(transport=transport) == (True, "")
    assert calls == ["/erpf-private/plant.yaml"]
    assert (logged_in / "plant.yaml").read_text(encoding="utf-8") == _PLANT


@pytest.mark.parametrize("body, status, word", [
    (None, 404, "还没有放工厂能力"),
    (_PLANT, 403, "登录已经过期"),
    (_PLANT.replace("jxqc", "另一家"), 200, "拒收"),
    ("equipment:\n  cutting:\n    params:\n      max_long: {value: 22米}\n", 200, "22米"),
])
def test_a_failed_plant_fetch_lands_nothing_and_says_why(logged_in, body, status, word):
    from bll.auth.provision import fetch_plant_profile

    transport, _calls = _server(body, status)
    ok, said = fetch_plant_profile(transport=transport)
    assert not ok and word in said, said
    assert not (logged_in / "plant.yaml").exists()


def test_the_company_profile_fetch_still_says_the_same_words(logged_in):
    """本厂资料那条抽成公用的之后，说给人听的话一个字没变。"""
    from bll.auth.provision import fetch_company_profile

    ok, said = fetch_company_profile(transport=_server(None)[0])
    assert not ok and said == "公司服务器上还没有放本厂资料。"


def test_ensure_plant_asks_once_and_the_inbox_no_longer_talks_about_it(monkeypatch, tmp_path):
    """`ensure_plant` 照旧一个进程只试一次；2026-10-15 起收件箱判工厂能不能做看的是知识库（`bll/inbox/capability_ai`），
    不再用 plant.yaml，也就不再说「工厂能力没从公司服务器取到」。"""
    from bll.auth import provision
    import bll.config as config

    calls: list[int] = []

    def fake_fetch():
        calls.append(1)
        return False, "公司服务器上还没有放工厂能力。"

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(inbox_config, "PLANT_FETCH_ENABLED", True)
    monkeypatch.setattr(provision, "fetch_plant_profile", fake_fetch)
    inbox_config.reset_plant_fetch()
    try:
        assert inbox_config.ensure_plant() == "公司服务器上还没有放工厂能力。"
        assert inbox_config.ensure_plant() == "公司服务器上还没有放工厂能力。"
        assert calls == [1], "一个进程只试一次"

        from bll.inbox import service
        from tests.inbox_builders import add_file, add_material, add_order, new_db

        conn = new_db(tmp_path)
        oid = add_order(conn)
        fid = add_file(conn, oid, "料单.xls", doc_kind="material")
        add_material(conn, oid, fid, [("6+12A+6钢化中空", 1200, 800)])
        res = service.evaluate(conn, oid, model_evidence=[], plant=plant_settings({}))
        assert not any("工厂能力没从公司服务器取到" in n for n in res.notes), res.notes
    finally:
        inbox_config.reset_plant_fetch()


def test_a_machine_that_already_has_the_file_does_not_ask(monkeypatch, tmp_path):
    from bll.auth import provision
    import bll.config as config

    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "plant.yaml").write_text(_PLANT, encoding="utf-8")
    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(inbox_config, "PLANT_FETCH_ENABLED", True)
    monkeypatch.setattr(provision, "fetch_plant_profile",
                        lambda: pytest.fail("数据盘上已经有了，不该再去敲服务器"))
    inbox_config.reset_plant_fetch()
    try:
        assert inbox_config.ensure_plant() == ""
    finally:
        inbox_config.reset_plant_fetch()


# ---------------------------------------------------------------- 比最小值还小：要确认，不判外协

def _min_plant() -> dict:
    plant = copy.deepcopy(_company_plant())
    for eq in plant["equipment"].values():
        if eq.get("present") in (None, "TODO(plant)"):
            eq["present"] = "有"
        for p in (eq.get("params") or {}).values():
            if capability.is_todo(p.get("value")):
                p["value"] = "不限"
    plant["equipment"]["temper_flat"]["params"]["min_short"] = {"value": 400, "label": "最小短边", "unit": "mm"}
    plant["equipment"]["cnc"]["params"]["min_short"] = {"value": 300, "label": "最小短边", "unit": "mm"}
    return plant


def test_a_piece_smaller_than_the_minimum_needs_confirming_not_outsourcing():
    """2026-09-29 用户拍板：真合同里厂里接过 254×2639 的钢化片，设备表写钢化炉最小 400。"""
    line = capability.judge_line(read("10钢化"), 2639, 254, _min_plant())
    assert line.status == capability.CONFIRM, (line.status, line.reasons)
    assert any("平钢化炉" in r and "254" in r and "确认" in r for r in line.reasons), line.reasons
    # 超过最大值照旧外协
    line = capability.judge_line(read("10钢化"), 7000, 2000, _min_plant())
    assert line.status == capability.OUTSOURCE


def test_either_machine_only_needing_a_check_makes_the_line_a_check():
    """异形走 CNC 或水刀：CNC 只差最小值（要确认）、水刀没有（外协）→ 整体要确认，不是外协。"""
    line = capability.judge_line(read("10"), 2639, 254, _min_plant(), shape=True)
    assert line.status == capability.CONFIRM, (line.status, line.reasons)
    assert any(r.startswith("异形：") and "CNC" in r for r in line.reasons), line.reasons


# ---------------------------------------------------------------- 判定认「不限」与中文的有 / 没有

def _company_plant() -> dict:
    return plant_settings(validate_plant_yaml(_PLANT)[0])


def test_unlimited_is_filled_not_missing():
    plant = _company_plant()
    missing = {(p.equipment, p.key) for p in capability.missing_params(plant)}
    assert ("laminating", "max_plies") not in missing
    plant = copy.deepcopy(plant)
    plant["equipment"]["temper_flat"]["params"]["max_short"]["value"] = "不限"
    line = capability.judge_line(read("10钢化"), 5000, 3000, plant)
    # 最小尺寸在模板里仍是 TODO，那几句「还没填」是对的；最大短边写了「不限」就一个字都不该提
    assert not any("平钢化炉" in r and ("最大短边" in r or "短边 3000" in r) for r in line.reasons), \
        line.reasons


def test_chinese_present_words_are_read_as_yes_and_no():
    plant = _company_plant()
    assert all(p.equipment != "waterjet" for p in capability.missing_params(plant)), \
        "写了「没有」的设备，它的参数不该再问"
    line = capability.judge_line(read("10钢化"), 7000, 2000, plant)
    assert line.status == capability.OUTSOURCE
    assert any("平钢化炉" in r and "7000" in r for r in line.reasons), line.reasons
    probe = capability._Line()                                                              # noqa: SLF001
    assert capability._machine(probe, plant, "waterjet", 1000, 500) is False                 # noqa: SLF001
    assert probe.status == capability.OUTSOURCE and "没有这台设备" in probe.reasons[0]
