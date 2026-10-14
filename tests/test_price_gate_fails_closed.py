"""看价门控必须 fail closed：判不出权限就拒绝，绝不放行（2026-09-13）。

背景
----
`can_see_price()` 管着 6 个门：AI 查回款/应收/发票逐笔明细、AI 导带价料单、
带价合同文书、报价页、交付页带价按钮。其中三处原先写的是

    try:
        from bll.auth.service import can_see_price
        allowed = can_see_price()
    except ImportError:
        allowed = True          # 「账号模块未就绪 = 单机模式，全功能可用」

那句注释的前提是错的：**单机模式的信号是 `auth.yaml` 的 `enabled: false`**，
而 `can_see_price()` 自己已经处理了它（`via == "standalone"` 直接 True）；
`bll.auth.service` 在本仓一直存在。所以这条分支只在**导入链真的坏掉**时触发——
而它一触发就是静默放行：价格、金额、逐笔财务明细全部给出去，没有任何提示。
账号系统正在上线（2026-09-12 起 `bll/auth/` 新增了 auth_provision 的导入链），
打包环境少一个依赖就可能真的 ImportError。

判不出权限是「缺值」不是「无限制」，按铁律 3 该如实说不确定并拒绝。
写法对齐 `activity/deliver_activity._sync_price_permission`——**那一处本来就是对的**
（`except Exception: allowed = False`「按保守处理」），这次是把另外三处补齐到同一口径。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai.tools import TOOLS, price_allowed  # noqa: E402


def _break_auth_import(monkeypatch):
    """让 `from bll.auth.service import can_see_price` 抛 ImportError。

    sys.modules 里放 None 是 Python 自己的「这个模块导入被中止」信号，
    比造一个假模块更贴近真实的导入链坏掉。
    """
    monkeypatch.setitem(sys.modules, "bll.auth.service", None)


def _auth_raises(monkeypatch, exc=RuntimeError("配置读坏了")):
    """模块导得进来，但 can_see_price() 自己抛（比如 auth.yaml 坏了）。"""
    import bll.auth.service as svc

    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: (_ for _ in ()).throw(exc))


# ---------------------------------------------------------------- AI 看价闸门（2026-10-14 起报价、价目表那几个工具用；原先给若依财务工具用）

def test_price_gate_refuses_when_auth_module_cannot_be_imported(monkeypatch) -> None:
    _break_auth_import(monkeypatch)
    said = price_allowed()
    assert said, "判不出权限时必须返回拒绝理由，返回空串就是放行"
    assert "判不出" in said and "权限" in said
    assert "异常" not in said and "Error" not in said     # 铁律 6：不给用户看异常类名


def test_price_gate_refuses_when_can_see_price_raises(monkeypatch) -> None:
    _auth_raises(monkeypatch)
    assert price_allowed(), "can_see_price 自己抛时也必须拒绝"


def test_price_gate_allows_when_permission_really_granted(monkeypatch) -> None:
    import bll.auth.service as svc

    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: True)
    assert price_allowed() == "", "真有权限时不该被这次改动误伤"


# ---------------------------------------------------------------- AI 导带价料单

def test_priced_material_export_refuses_when_auth_broken(monkeypatch, tmp_path) -> None:
    from bll.store import db

    _break_auth_import(monkeypatch)
    conn = db.connect(str(tmp_path / "t.db"))
    try:
        said = TOOLS["export_material_list"].handler(conn, {"with_price": True})
    finally:
        conn.close()
    assert "判不出" in said
    assert "with_price" in said, "要告诉用户还能导不含单价的那一份（铁律 6 给出路）"


def test_unpriced_material_export_is_not_gated(monkeypatch, tmp_path) -> None:
    """下车间提料分单按定义不含价格，任何人可导——别被这次改动连坐。"""
    from bll.store import db

    _break_auth_import(monkeypatch)
    conn = db.connect(str(tmp_path / "t2.db"))
    try:
        said = TOOLS["export_material_list"].handler(conn, {"with_price": False})
    finally:
        conn.close()
    assert "判不出" not in said, "不带价的导出根本不该问权限"


# ---------------------------------------------------------------- 带价合同文书

def test_priced_contract_raises_when_auth_broken(monkeypatch) -> None:
    from bll.exports_contract import render_contract_docx

    _break_auth_import(monkeypatch)
    with pytest.raises(PermissionError) as got:
        render_contract_docx(None, 1, {})
    assert "判不出" in str(got.value)


# ---------------------------------------------------------------- 全仓护栏

#: 所有把 can_see_price 当闸门用的地方
_GATE_FILES = ("bll/ai/tools.py", "bll/exports_contract.py",
               "activity/deliver_activity.py", "activity/pricing_activity.py")


def test_no_gate_site_swallows_import_error_into_allow() -> None:
    """闸门附近不许再出现「导不进来就放行」。

    盯的是这个形状：`from bll.auth.service import can_see_price` 之后紧跟的 except 块里
    出现 True / pass —— 那等于把「导入链坏了」翻译成「全功能放行」。
    """
    bad: list[str] = []
    for rel in _GATE_FILES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for m in re.finditer(r"from bll\.auth\.service import can_see_price", text):
            window = text[m.end():m.end() + 400]
            block = re.search(r"except [^\n]*:\n((?:[ \t]+[^\n]*\n)+)", window)
            if block and re.search(r"=\s*True\b|^\s*pass\s*$", block.group(1), re.M):
                bad.append(f"{rel}:{text[:m.start()].count(chr(10)) + 1}")
    assert not bad, ("这些闸门把导入失败当成了放行（判不出权限是缺值不是无限制，铁律 3）：" + "、".join(bad))
