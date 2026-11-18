"""公司自己的 ERP：本厂资料里的地址 → Edge 独立窗口（2026-10-15，`bll/erp_web.py`）。

用户：「我设想的情况是员工可以直接在这个客户端里面登录公司自己的 erp」，拍板先做 Edge 独立窗口。
这里锁的是：地址只从本厂资料来、不像网址的一律不打开（它会被拼进一条命令行）、每个登录账号一份 Edge 档案、
找不到 Edge 交给默认浏览器并照实说、测试与自检恒不起外部程序。

全程不起真进程：`_popen` / `_startfile` 换成记账的假件，conftest 会话级把 `LAUNCH_ENABLED` 关着，
要看命令的用例自己打开。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import erp_web  # noqa: E402

URL = "https://erp.example.com/"


def _prof(url=URL) -> dict:
    return {"erp": {"url": url}}


@pytest.fixture
def calls(monkeypatch):
    """打开外部程序：只记账、不起进程。"""
    got = {"popen": [], "start": []}
    monkeypatch.setattr(erp_web, "LAUNCH_ENABLED", True)
    monkeypatch.setattr(erp_web, "_popen", lambda cmd: got["popen"].append(list(cmd)))
    monkeypatch.setattr(erp_web, "_startfile", lambda url: got["start"].append(url))
    monkeypatch.setattr(erp_web, "account_name", lambda: "czxx")
    return got


# ---- 地址 ----

@pytest.mark.parametrize("prof, want", [
    ({}, ""),
    ({"erp": None}, ""),
    ({"erp": "https://x.example.com"}, ""),             # 不是一段就当没写
    ({"erp": {"url": ""}}, ""),
    ({"erp": {"url": "TODO(plant) 公司 ERP 网址"}}, ""),
    ({"erp": {"url": "  https://x.example.com/  "}}, "https://x.example.com/"),
])
def test_the_address_only_comes_from_the_company_profile(prof, want) -> None:
    assert erp_web.configured_url(prof) == want


@pytest.mark.parametrize("url", [
    "https://bjxx.lkderp.com/", "http://192.168.1.20:8080/erp", "https://erp.example.com/Index/doLogin?a=1&b=2",
])
def test_ordinary_web_addresses_pass(url) -> None:
    assert erp_web.check_url(url) == ""


@pytest.mark.parametrize("url", [
    "", "ftp://erp.example.com/", "file:///C:/Windows/system32/calc.exe", "javascript:alert(1)",
    "https://user:pw@erp.example.com/", "https://erp.example.com/a b", "https:///no-host",
    "--remote-debugging-port=9222", "erp.example.com", "https://erp.example.com/\n--x",
    "https://" + "a" * 3000 + ".com/",
])
def test_anything_that_is_not_a_plain_web_address_is_refused(url) -> None:
    assert erp_web.check_url(url) != ""


def test_a_bad_address_is_said_and_nothing_is_started(calls) -> None:
    ok, said = erp_web.open_erp(_prof("file:///C:/x.exe"))
    assert not ok and said == "本厂资料里的 ERP 地址不对：不是 http 或 https 开头。"
    assert calls == {"popen": [], "start": []}


def test_no_address_is_said_and_nothing_is_started(calls) -> None:
    ok, said = erp_web.open_erp({})
    assert not ok and said == "本厂资料里没有 ERP 地址。"
    assert calls == {"popen": [], "start": []}


# ---- 起 Edge ----

def test_edge_opens_an_app_window_with_its_own_profile_per_account(calls, monkeypatch) -> None:
    monkeypatch.setattr(erp_web, "find_edge", lambda: r"C:\Edge\msedge.exe")
    ok, said = erp_web.open_erp(_prof())
    assert ok and said == "已打开 ERP。"
    assert calls["start"] == []
    [cmd] = calls["popen"]
    profile = erp_web.profile_dir("czxx")
    assert cmd == [r"C:\Edge\msedge.exe", f"--app={URL}", f"--user-data-dir={profile}",
                   "--no-first-run", "--no-default-browser-check"]
    # 档案落在数据盘（测试里是沙箱）erp_web/<账号>，并且先建好
    from bll.config import data_path

    assert profile == data_path("erp_web", "czxx") and profile.is_dir()


def test_the_command_is_an_argument_list_not_a_shell_line() -> None:
    url = "https://erp.example.com/a?x=1&y=2"
    cmd = erp_web.edge_command("msedge.exe", url, Path("D:/数据/erp_web/甲"))
    assert isinstance(cmd, list) and cmd[1] == f"--app={url}"      # & 原样在一个参数里，不经过 shell


@pytest.mark.parametrize("account, folder", [
    ("czzyf", "czzyf"), ("本机", "本机"), ("未登录", "未登录"),
    ("a/b\\c:d", "a_b_c_d"), ("..", "本机"), ("", "本机"), ("..x", "x"),
])
def test_profile_folders_are_safe_names(account, folder) -> None:
    from bll.config import data_path

    assert erp_web.profile_dir(account) == data_path("erp_web", folder)


def test_two_accounts_never_share_a_profile() -> None:
    assert erp_web.profile_dir("czaa") != erp_web.profile_dir("czbb")


def test_without_edge_the_default_browser_opens_it_and_says_so(calls, monkeypatch) -> None:
    monkeypatch.setattr(erp_web, "find_edge", lambda: "")
    ok, said = erp_web.open_erp(_prof())
    assert ok and said == "没找到 Edge，用默认浏览器打开了 ERP。"
    assert calls["popen"] == [] and calls["start"] == [URL]


def test_when_edge_will_not_start_the_default_browser_takes_over(calls, monkeypatch) -> None:
    monkeypatch.setattr(erp_web, "find_edge", lambda: r"C:\Edge\msedge.exe")

    def broken(cmd):
        raise OSError("拒绝访问")

    monkeypatch.setattr(erp_web, "_popen", broken)
    ok, said = erp_web.open_erp(_prof())
    assert ok and said == "Edge 没起来，用默认浏览器打开了 ERP。"
    assert calls["start"] == [URL]


def test_when_nothing_can_open_it_the_reason_is_human(calls, monkeypatch) -> None:
    monkeypatch.setattr(erp_web, "find_edge", lambda: "")

    def broken(url):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(erp_web, "_startfile", broken)
    ok, said = erp_web.open_erp(_prof())
    assert not ok and said.startswith("没打开 ERP：")
    assert "Errno" not in said and "PermissionError" not in said


def test_launching_is_off_in_tests_unless_a_test_turns_it_on(monkeypatch) -> None:
    started = []
    monkeypatch.setattr(erp_web, "_popen", lambda cmd: started.append(cmd))
    monkeypatch.setattr(erp_web, "_startfile", lambda url: started.append(url))
    assert erp_web.LAUNCH_ENABLED is False                       # conftest 会话级关着
    ok, said = erp_web.open_erp(_prof())
    assert not ok and started == [] and said == "这次没有打开 ERP：外部程序关着。"


def test_selftest_isolation_turns_launching_off() -> None:
    src = (ROOT / "main.py").read_text(encoding="utf-8")
    body = src.split("def _isolate_db_for_selftest", 1)[1].split("\ndef ", 1)[0]
    assert "_erp_web.LAUNCH_ENABLED = False" in body


def test_find_edge_prefers_the_registry_then_known_places(monkeypatch, tmp_path) -> None:
    reg = tmp_path / "reg" / "msedge.exe"
    known = tmp_path / "known" / "msedge.exe"
    known.parent.mkdir()
    known.write_bytes(b"x")
    monkeypatch.setattr(erp_web, "_registry_edge", lambda: [reg])          # 登记了但文件不在
    monkeypatch.setattr(erp_web, "_known_edge", lambda: [known])
    assert erp_web.find_edge() == str(known)
    reg.parent.mkdir()
    reg.write_bytes(b"x")
    assert erp_web.find_edge() == str(reg)
    monkeypatch.setattr(erp_web, "_registry_edge", lambda: [])
    monkeypatch.setattr(erp_web, "_known_edge", lambda: [tmp_path / "nowhere.exe"])
    assert erp_web.find_edge() == ""


# ---- 随包的模板 ----

def test_the_shipped_template_has_an_empty_erp_address() -> None:
    """随包发给每一家：哪一家的 ERP 地址都不许写进模板；空着 = 侧栏不摆。"""
    tpl = yaml.safe_load((ROOT / "config" / "company.example.yaml").read_text(encoding="utf-8"))
    assert tpl["erp"]["url"] == ""
    # 2026-11-17 直连录订单多了几格：订单缺省值、发货方式对照是各家 ERP 自己的码，模板里一样不写
    assert tpl["erp"]["order_defaults"] == {} and tpl["erp"]["delivery_fh"] == {} and tpl["erp"]["order_prefix"] == ""
    assert erp_web.configured_url(tpl) == ""


def test_a_delivered_profile_with_an_erp_section_still_passes_provisioning() -> None:
    """本厂资料按公司下发时整份过校验：多一段 erp 不许让整份被拒收。"""
    from bll.auth.company_provision import validate_company_yaml

    tpl = (ROOT / "config" / "company.example.yaml").read_text(encoding="utf-8")
    text = (tpl.replace('url: ""', f'url: "{URL}"')
            .replace('name: "TODO(plant) 公司全称（与营业执照一致）"', 'name: "某某玻璃有限公司"'))
    assert f'url: "{URL}"' in text and 'name: "某某玻璃有限公司"' in text
    parsed, why = validate_company_yaml(text)
    assert parsed is not None, why
    assert erp_web.configured_url(parsed) == URL
