"""P5「并页」里 AI 契约文字与交付页那几处（2026-09-24 明言大脑电脑版改版）。

改版把侧栏换成首页 / 资源 / 明言AI / 整理 / 核对 / 知识库 / 设置，报价与交付收进资源、
词典与话术库收进知识库、关于收进设置。**页面 key 一个没改**（AI 侧的对外契约），改的只是
对人、对模型说的名字。这里锁住五件事，每一件都是「名字改了一半」最容易漏的地方：

1. `open_page` 的工具描述：用新名字、说清哪几页收在哪儿、列全 `KNOWN_PAGES`、不再有 `dwg`
   （图纸页 2026-09-05 就裁了，写着它只会让模型去开一个不存在的页、被 resolve 拒掉）。
   名字与归属都**照 `activity/nav_map` 比**，不在这里另抄一份——侧栏改名时这条会红。
2. `focus_dict` 说「知识库」；其他工具描述里不再出现退休的页名（模型会照着转述给人）。
3. `config/prompt_chat.md` 的工具注释换了新名字，而铁律一（先调工具再答）一个字没动。
4. 眼睛引导文案（`config/ui.example.yaml` 的 `eye.tips`）：键不变、不留旧页名、三句以内、纯文字。
5. 交付页：「导出带价料单」灰着时悬停说为什么；「生成合同文书」带上资源里当前那一单的 id。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

#: 2026-09-24 起退休的页名（规划 §4.3 那张清单）；再加几处同族写法
_RETIRED = ("接单页", "格式页", "词典页", "对话栏", "索引栏", "阶段条",
            "订单页", "词典与话术库页", "关于页")


def _mentions(text: str, key: str) -> bool:
    """`key` 作为一个完整的英文词出现（`form` 不许靠 `format` 蒙混过关）。"""
    return re.search(rf"(?<![A-Za-z_]){re.escape(key)}(?![A-Za-z_])", text) is not None


def _all_descriptions(spec) -> str:
    """工具本身的描述 + 每个参数的描述，拼成一段（模型看到的就是这些）。"""
    parts = [spec.description or ""]

    def walk(node) -> None:
        if isinstance(node, dict):
            desc = node.get("description")
            if isinstance(desc, str):
                parts.append(desc)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(spec.parameters)
    return "\n".join(parts)


# ================================================================ 1. open_page

def test_open_page_lists_every_real_key_and_no_dwg() -> None:
    from activity.ui_actions import KNOWN_PAGES
    from bll.ai.tools import _ACTION_PAGES, TOOLS

    text = _all_descriptions(TOOLS["open_page"])
    missing = [k for k in (*KNOWN_PAGES, *_ACTION_PAGES) if not _mentions(text, k)]
    assert not missing, f"open_page 的描述漏了这些页面 key：{missing}"
    assert not _mentions(text, "dwg"), "图纸页早就裁了，描述里不该再有 dwg"
    for name in ("资源", "整理", "核对", "知识库", "明言AI"):
        assert name in text, f"open_page 的描述里没有新页名「{name}」"


def test_open_page_names_match_the_sidebar_and_say_where_folded_pages_live() -> None:
    """名字照侧栏说、收进去的页说清收在哪一项里——都从 nav_map 取，不另抄。"""
    from activity.nav_map import FOLDED_OWNER, SIDEBAR_KEYS, TRANSIENT, label_of
    from activity.ui_actions import KNOWN_PAGES
    from bll.ai.tools import TOOLS

    param = TOOLS["open_page"].parameters["properties"]["page"]["description"]
    for key in KNOWN_PAGES:
        if key in SIDEBAR_KEYS:
            assert f"{key} {label_of(key)}" in param, f"{key} 该叫「{label_of(key)}」"
        elif key in FOLDED_OWNER:
            owner = label_of(FOLDED_OWNER[key])
            seg = param.split(f"{key} ", 1)[1].split(" / ", 1)[0]
            assert f"在{owner}里" in seg, f"{key} 没说它收在「{owner}」里：{seg}"
        elif key in TRANSIENT:
            seg = param.split(f"{key} ", 1)[1].split(" / ", 1)[0]
            assert "按需打开" in seg, f"{key} 没说它是按需打开的：{seg}"


def test_focus_dict_points_at_the_knowledge_base() -> None:
    from bll.ai.tools import TOOLS

    spec = TOOLS["focus_dict"]
    assert "知识库" in spec.description
    for tab in ("话术库", "归一词典", "AI 规矩"):
        assert tab in spec.description, tab
    assert "词典与话术库页" not in spec.description
    # resolve 认 skills，描述里原先漏了它：模型就不知道能把人带去 AI 规矩那一栏
    assert _mentions(spec.parameters["properties"]["tab"]["description"], "skills")


def test_other_tool_texts_drop_dwg_and_retired_page_names() -> None:
    from bll.ai.tools import _ACTION_PAGES, TOOLS
    from bll.skills.store import VALID_STAGES

    kb_page = TOOLS["kb_add"].parameters["properties"]["page"]["description"]
    assert not _mentions(kb_page, "dwg")
    assert all(_mentions(kb_page, k) for k in _ACTION_PAGES), kb_page

    stage = TOOLS["skill_propose"].parameters["properties"]["stage"]["description"]
    listed = re.findall(r"\b([a-z]+) ", stage)
    assert listed and set(listed) <= set(VALID_STAGES), f"写着 store 不认的阶段：{listed}"

    offenders = [f"{name}：{word}" for name, spec in TOOLS.items()
                 for word in _RETIRED if word in _all_descriptions(spec)]
    assert not offenders, "工具描述里还有退休的页名：" + "、".join(offenders)
    assert "资源" in TOOLS["open_order"].description


# ================================================================ 2. 提示词

def test_prompt_glosses_use_the_new_names_and_rule_one_stays() -> None:
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    assert "open_order（打开资源页" in text
    assert "focus_dict（打开知识库里的话术库、归一词典、AI 规矩" in text
    for word in _RETIRED:
        assert word not in text, f"提示词里还有退休的页名「{word}」"
    # CLAUDE.md「改提示词时不要削弱这一条」：铁律一原句与它在第一条的位置都不许动
    rule_one = "一、**凡是涉及库里数据的问题，必须先调工具，拿到返回再回答。**"
    assert rule_one in text
    assert text.index(rule_one) < text.index("二、**工具没返回的内容 = 不存在的内容。**")
    assert "宁可多调一次工具，也不许编一个字。" in text


# ================================================================ 3. 眼睛引导文案

def _tips() -> dict:
    import yaml

    data = yaml.safe_load((ROOT / "config" / "ui.example.yaml").read_text(encoding="utf-8"))
    return (data.get("eye") or {}).get("tips") or {}


def test_eye_tips_keep_their_keys_and_drop_retired_names() -> None:
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in

    tips = _tips()
    assert set(tips) == {"format", "deliver", "dict", "kb", "pricing", "check", "settings"}
    for key, tip in tips.items():
        tip = str(tip)
        for word in _RETIRED:
            assert word not in tip, f"eye.tips.{key} 还写着「{word}」"
        assert not _pictograph_in(tip), f"eye.tips.{key} 里有图形记号"
        assert not any(m in tip for m in _MARKDOWN_MARKERS), f"eye.tips.{key} 里有 Markdown 记号"
        assert tip.count("。") <= 3, f"eye.tips.{key} 超过三句"


def test_eye_tips_use_the_new_names() -> None:
    tips = {k: str(v) for k, v in _tips().items()}
    assert "整理" in tips["format"]
    assert "资源" in tips["deliver"] and "资源" in tips["pricing"]
    assert "知识库" in tips["dict"] and "知识库" in tips["kb"]
    assert "Ctrl+K" in tips["kb"], "常用功能的去处是侧栏「搜索」（Ctrl+K），索引栏已退休"
    assert "明言AI" in tips["check"]
    assert "关于" in tips["settings"]
    # 设置页「高级」里的导出目录选择器 2026-09-15 就删了，文案不许再叫人去那儿改
    assert "高级」里改" not in tips["deliver"]


# ================================================================ 4. 生成的规矩文件头

def test_skill_md_header_points_at_the_knowledge_base_without_an_arrow() -> None:
    from bll.skills.render import _HEADER_NOTICE
    from tests.test_plain_text_ui import _pictograph_in

    assert "「知识库」" in _HEADER_NOTICE and "AI 规矩" in _HEADER_NOTICE
    assert "词典与话术库" not in _HEADER_NOTICE
    assert not _pictograph_in(_HEADER_NOTICE)


# ================================================================ 5. 交付页

@pytest.fixture
def deliver_page(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    import bll.exports as exports_mod
    from activity.deliver_activity import DeliverActivity

    # refresh 会问导出落点，而 export_root 会在真数据盘上 mkdir——测试里指到临时目录
    monkeypatch.setattr(exports_mod, "export_root", lambda: tmp_path)
    return DeliverActivity()


def _deny(monkeypatch, identity) -> None:
    import bll.auth.service as svc

    monkeypatch.setattr(svc, "can_see_price", lambda *a, **k: False)
    monkeypatch.setattr(svc, "current_identity", lambda *a, **k: identity)


def test_disabled_priced_button_says_why_not_logged_in(monkeypatch, deliver_page) -> None:
    from bll.auth.service import Identity

    why = "登录已过期，或本机的验签密钥与账号对不上。请到设置页「账号与权限」重新登录。"
    _deny(monkeypatch, Identity(username="", membership="basic", via="cache", why_not=why))
    deliver_page.refresh()
    btn = deliver_page._priced_btn                                    # noqa: SLF001
    assert not btn.isEnabled()
    assert btn.toolTip().startswith("没有看价权限（") and why in btn.toolTip()
    assert "无权限" in btn.text(), "按钮文字上的后缀留着"


def test_disabled_priced_button_says_the_level_is_too_low(monkeypatch, deliver_page) -> None:
    from bll.auth.service import Identity

    _deny(monkeypatch, Identity(username="小王", membership="basic", via="cloud"))
    deliver_page.refresh()
    tip = deliver_page._priced_btn.toolTip()                          # noqa: SLF001
    assert tip.startswith("没有看价权限（") and "「基础」" in tip and "「专业」" in tip


def test_priced_button_says_so_when_the_auth_module_is_broken(monkeypatch, deliver_page) -> None:
    monkeypatch.setitem(sys.modules, "bll.auth.service", None)       # 导入链坏掉
    deliver_page._sync_price_permission()                             # noqa: SLF001
    btn = deliver_page._priced_btn                                    # noqa: SLF001
    assert not btn.isEnabled(), "判不出权限按无权限处理（fail closed）"
    assert "判不出" in btn.toolTip()
    assert not btn.toolTip().startswith("没有看价权限"), "判不出不等于没有，别说成没有"


def test_priced_button_state_is_set_even_when_the_database_is_down(monkeypatch, deliver_page) -> None:
    """权限不看库：库打不开时带价那颗也得灰着并说为什么（原先要列完历史才同步）。"""
    import bll.store.db as db_mod
    from bll.auth.service import Identity

    _deny(monkeypatch, Identity(username="", membership="basic", via="cache", why_not="还没登录。"))

    def _down(*_a, **_k):
        raise OSError("连不上")

    monkeypatch.setattr(db_mod, "connect", _down)
    deliver_page.refresh()
    assert not deliver_page._priced_btn.isEnabled()                  # noqa: SLF001
    assert "还没登录。" in deliver_page._priced_btn.toolTip()          # noqa: SLF001


def test_contract_button_carries_the_current_order_id(deliver_page) -> None:
    got: list = []
    deliver_page.navigate.connect(lambda key, params: got.append((key, params)))
    deliver_page.context_provider = lambda: {"order_id": 7, "order_no": "LS260924001"}
    deliver_page._sync_contract_target()                              # noqa: SLF001
    assert "LS260924001" in deliver_page._contract_btn.toolTip()      # noqa: SLF001

    deliver_page._contract_btn.click()                                # noqa: SLF001
    assert got == [("form", {"form": "contract", "order_id": 7})]
    assert "LS260924001" in deliver_page._hint.text()                 # noqa: SLF001


def test_contract_button_without_a_current_order_says_what_it_will_prefill(deliver_page) -> None:
    got: list = []
    deliver_page.navigate.connect(lambda key, params: got.append((key, params)))
    deliver_page.context_provider = lambda: {"order_id": None, "order_no": ""}
    deliver_page._contract_btn.click()                                # noqa: SLF001
    assert got == [("form", {"form": "contract"})], "没有当前单就照旧打开，不编一个 id"
    assert "最新建的那一单" in deliver_page._hint.text()               # noqa: SLF001


def test_the_form_page_really_uses_the_order_id_it_is_given(monkeypatch) -> None:
    """下游确实吃这个参数：表单页把它交给 open_form（按这一单预填、存草稿、读出面板）。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.form_activity import FormActivity

    page = FormActivity()
    seen: list = []
    monkeypatch.setattr(page, "open_form", lambda form, oid=None: seen.append((form, oid)) or "ok")
    page.apply_params({"form": "contract", "order_id": 7})
    assert seen == [("contract", 7)]


def test_deliver_page_text_is_plain_and_the_export_dir_button_does_not_lie(deliver_page) -> None:
    """交付页不在 test_plain_text_ui 的页面名单里，这里补扫一遍（含悬停）。"""
    from PySide6.QtWidgets import QPushButton

    from tests.test_plain_text_ui import _offenders, _visible_texts

    deliver_page.context_provider = lambda: {}
    deliver_page._sync_price_permission()                             # noqa: SLF001
    deliver_page._sync_contract_target()                              # noqa: SLF001
    bad = _offenders(_visible_texts(deliver_page))
    assert not bad, "\n".join(bad)
    texts = [b.text() for b in deliver_page.findChildren(QPushButton)]
    assert "改导出目录" not in texts, "导出目录 2026-09-15 起就改不了了"
    tips = " ".join(b.toolTip() for b in deliver_page.findChildren(QPushButton))
    assert "「高级」组里选" not in tips
